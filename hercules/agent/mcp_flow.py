#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise the stdio adapter on a disposable fixture copy with MCP_PASSWORD and MCP_PROJECT
(the compose project name, for the page JSON and editor-lock checks)."""
import base64
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request
from uuid import UUID, uuid4
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from calls import Client  # noqa: E402

PROJECT = os.environ.get("MCP_PROJECT", "")
if PROJECT and not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", PROJECT):
    sys.exit("MCP FAIL (MCP_PROJECT is not a compose project name)")


class FlowError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise FlowError(message)


def http(client, method, path, data=None):
    status, body, _ = client.req(method, path, data)
    require(200 <= status < 300, f"{method} {path} returned HTTP {status}")
    return body


def token(client):
    return http(client, "POST", "/api/users/api-tokens/", {"label": "w3-mcp"})["token"]


def docker_exec(container, *args, options=()):
    result = subprocess.run(
        ["docker", "exec", *options, container, *args], capture_output=True, text=True, timeout=30
    )
    require(result.returncode == 0, f"docker exec {container} failed: {result.stderr.strip()[:200]}")
    return result.stdout


def require_project():
    require(bool(PROJECT), "MCP_PROJECT is required for the page JSON and editor-lock checks")
    return PROJECT


def stored_page_content(page_id, phrase):
    project = require_project()
    query = (
        f"SELECT (description_html LIKE '%{phrase}%' AND description_json::text LIKE '%{phrase}%' "
        f"AND octet_length(description_binary) > 0)::text FROM pages WHERE id='{page_id}'"
    )
    output = docker_exec(
        f"{project}-plane-db-1",
        "psql", "-h", "/var/run/postgresql", "-w", "-U", "plane", "-d", "plane",
        "-XqtA", "-v", "ON_ERROR_STOP=1", "-c", query,
        options=("-e", "PGOPTIONS=-c default_transaction_read_only=on"),
    )
    return output.strip() == "true"


def subscriber_count(project, channel):
    output = docker_exec(f"{project}-plane-redis-1", "redis-cli", "PUBSUB", "NUMSUB", channel)
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return int(lines[-1]) if len(lines) >= 2 and lines[-1].isdigit() else 0


@contextmanager
def editor_subscriber(page_id):
    project = require_project()
    channel = f"hocuspocus:{page_id}"
    process = subprocess.Popen(
        ["docker", "exec", f"{project}-plane-redis-1", "redis-cli", "--raw", "SUBSCRIBE", channel],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    lines = []
    for _ in range(3):
        line = process.stdout.readline()
        if not line:
            break
        lines.append(line.strip())
    require(lines == ["subscribe", channel, "1"], f"editor subscriber did not subscribe: {lines}")
    try:
        yield
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        docker_exec(
            f"{project}-plane-redis-1", "sh", "-ec",
            f"pkill -f '[r]edis-cli --raw SUBSCRIBE {channel}' || true",
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and subscriber_count(project, channel) > 0:
            select.select([], [], [], 0.1)
        require(subscriber_count(project, channel) == 0, "editor subscriber was not released")


@contextmanager
def adapter(base, key):
    env = {**os.environ, "HERCULES_URL": base, "HERCULES_API_KEY": key, "NO_PROXY": "localhost,127.0.0.1"}
    with subprocess.Popen(
        ["python3", "-I", str(HERE.parent / "mcp/stdio.py")], executable=sys.executable, env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    ) as process:
        sequence = 0

        def exchange(method, params=None, notify=False):
            nonlocal sequence
            sequence += 1
            message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
            if not notify:
                message["id"] = sequence
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()
            if notify:
                return None
            line = process.stdout.readline()
            require(bool(line), "stdio adapter closed its response stream")
            reply = json.loads(line)
            require(reply.get("id") == sequence and reply.get("jsonrpc") == "2.0", "invalid stdio response framing")
            return reply

        try:
            initialized = exchange("initialize", {"protocolVersion": "2025-06-18"})
            require(initialized.get("result", {}).get("protocolVersion") == "2025-06-18", "protocol negotiation failed")
            exchange("notifications/initialized", notify=True)
            yield exchange
        finally:
            process.stdin.close()
            process.wait(timeout=65)


def invoke(exchange, tool, args, expected=None, *, image=None):
    response = exchange("tools/call", {"name": tool, "arguments": args})
    if "error" in response:
        error = response["error"].get("data", {})
        if expected is not None and (error.get("code"), error.get("http_status")) == expected:
            return error
        raise FlowError(f"{tool} protocol error {error.get('code', response['error']['code'])}")
    result = response["result"]["structuredContent"]
    if response["result"]["isError"]:
        error = result["error"]
        require((error["code"], error["http_status"]) == expected,
                f"{tool} returned {error['code']} ({error['http_status']})")
        return error
    require(expected is None, f"{tool} unexpectedly succeeded")
    if image is not None:
        content = response["result"]["content"]
        require(len(content) == 2 and content[1]["type"] == "image"
                and base64.b64decode(content[1]["data"]) == image
                and json.loads(content[0]["text"]) == result, "MCP image bytes or response format differed")
    return result


def storage_request(base, url, data=None, headers=None):
    target = urlsplit(url)
    origin = urlsplit(base)
    require(target.scheme == origin.scheme and target.hostname in ("localhost", "127.0.0.1")
            and target.port == origin.port and target.username is None and target.password is None,
            "storage URL left the loopback copy")
    try:
        with Client(base).op.open(Request(url, data=data, headers=headers or {}), timeout=30) as response:
            return response.status, response.read(), response.headers
    except HTTPError as exc:
        return exc.code, b"", exc.headers


def post_file(base, form, payload, *, direct=False):
    boundary = uuid4().hex
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        for name, value in form["fields"].items()
    ]
    parts.extend([
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="fixture"\r\n\r\n'.encode(),
        payload, f"\r\n--{boundary}--\r\n".encode(),
    ])
    body = b"".join(parts)
    content_type = f"multipart/form-data; boundary={boundary}"
    if direct:
        # The proxy's stock limit includes multipart overhead. Exercise the exact
        # object limit against the same isolated storage endpoint as the API.
        script = (
            "import os, requests, sys; "
            "url = os.environ.get('AWS_S3_ENDPOINT_URL') or os.environ['MINIO_ENDPOINT_URL']; "
            "r = requests.post(url.rstrip('/') + '/' + os.environ['AWS_S3_BUCKET_NAME'], "
            "data=sys.stdin.buffer.read(), headers={'Content-Type': sys.argv[1]}, timeout=20); print(r.status_code)"
        )
        result = subprocess.run(
            ["docker", "exec", "-i", f"{require_project()}-api-1", "python", "-c", script, content_type],
            input=body, capture_output=True, timeout=30,
        )
        require(result.returncode == 0, "storage POST inside fixture failed")
        return int(result.stdout)
    return storage_request(base, form["url"], body, {"Content-Type": content_type})[0]


def png():
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    pixels = (b"\0" + bytes((65, 125, 185)) * 64) * 64
    return b"\x89PNG\r\n\x1a\n" + b"".join((
        chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0)),
        chunk(b"IDAT", zlib.compress(pixels)),
        chunk(b"IEND", b""),
    ))


def file_workflow(base, owner, agent, other, scope, page_scope, page_path, item_scope, item, passed):
    def begin(target, target_id, name, media_type, payload, key):
        args = {**scope, "target": target, "target_id": target_id, "name": name, "content_type": media_type,
                "size": len(payload), "sha256": hashlib.sha256(payload).hexdigest(), "idempotency_key": key}
        upload = invoke(agent, "create_upload", args)
        require(upload["upload"]["expires_in"] == 900, "upload form lifetime changed")
        return args, upload, {**scope, "asset_id": upload["asset_id"]}

    def finish(asset, key, expected=None):
        return invoke(agent, "finalize_upload", {**asset, "idempotency_key": key}, expected)

    north = {"workspace": "w2-north"}
    projects = invoke(agent, "list_projects", north)["items"]
    atlas = {**north, "project_id": next(row["id"] for row in projects if row["identifier"] == "ATL")}
    existing = next(row for row in invoke(agent, "list_pages", atlas)["items"] if row["name"] == "Handbook")
    existing = invoke(agent, "get_page", {**atlas, "page_id": existing["id"]})["page"]
    existing_id = re.search(r'<image-component[^>]+src="([^"]+)"', existing["description_html"])
    require(existing_id is not None, "seeded screenshot missing")
    require(invoke(agent, "read_image", {**atlas, "asset_id": existing_id[1]})["file"]["content_type"] == "image/png",
            "seeded screenshot metadata changed")
    passed("agent reads existing web-uploaded screenshot")

    image = png()
    page_args, upload, page_asset = begin("page_image", page_scope["page_id"], "shot.png", "image/png", image, "png")
    require(post_file(base, upload["upload"], image[:-1]) == 400
            and post_file(base, upload["upload"], image + b"x") == 400, "upload form allowed a different size")
    form = upload["upload"]
    wrong_type = {**form, "fields": {**form["fields"], "Content-Type": "image/jpeg"}}
    require(post_file(base, wrong_type, image) == 403, "upload form allowed a different content type")
    require(post_file(base, form, image) == 204, "PNG upload failed")
    page_file = finish(page_asset, "png-finish")["file"]
    require(finish(page_asset, "png-finish")["replayed"], "finalize replay missing")
    finish(page_asset, "png-again", ("already_finalized", 409))
    retry = invoke(agent, "create_upload", page_args)
    require(retry["replayed"] and retry["asset_id"] == page_asset["asset_id"], "create replay made another upload")
    require(post_file(base, upload["upload"], bytes(len(image))) == 204, "old form POST failed")
    invoke(agent, "read_image", page_asset, image=image)
    passed("PNG upload, retry and immutable finished bytes")

    jpeg = base64.b64decode(
        "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAx"
        "NDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIy"
        "MjIyMjIyMjL/wAARCAAwADADASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAT/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QA"
        "FgEBAQEAAAAAAAAAAAAAAAAAAAUG/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAwDAQACEQMRAD8AhAaRAAAAAAAAAAAAAAAAAf/Z"
    )
    _, upload, item_asset = begin("work_item_image", item_scope["id"], "photo.jpg", "image/jpeg", jpeg, "jpeg")
    finish(item_asset, "jpeg-finish", ("upload_missing", 409))
    require(post_file(base, upload["upload"], bytes(len(jpeg))) == 204, "wrong-byte POST failed")
    finish(item_asset, "jpeg-finish", ("checksum_mismatch", 409))
    require(post_file(base, upload["upload"], jpeg) == 204, "JPEG upload failed")
    item_file = finish(item_asset, "jpeg-finish")["file"]
    passed("JPEG upload resumes after missing bytes and a checksum mismatch")

    pdf = b"%PDF-1.4\n"
    offsets = [0]
    for index, obj in enumerate((
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] >>",
    ), 1):
        offsets.append(len(pdf))
        pdf += f"{index} 0 obj\n{obj}\nendobj\n".encode()
    xref = len(pdf)
    pdf += b"xref\n0 4\n0000000000 65535 f \n"
    pdf += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets[1:])
    pdf += f"trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    _, upload, attachment = begin("work_item_attachment", item_scope["id"], "informe-café-研究.pdf",
                                   "application/pdf", pdf, "pdf")
    require(post_file(base, upload["upload"], pdf) == 204, "PDF upload failed")
    finish(attachment, "pdf-finish")
    link = invoke(agent, "get_file", attachment)
    status, payload, headers = storage_request(base, link["download_url"])
    require(status == 200 and payload == pdf and "filename*=UTF-8''informe-caf%C3%A9-%E7%A0%94%E7%A9%B6.pdf"
            in headers.get("Content-Disposition", ""), "PDF download bytes or UTF-8 filename differed")
    listed = invoke(agent, "list_attachments", {**scope, "work_item_id": item_scope["id"]})["items"]
    require([row["asset_id"] for row in listed] == [attachment["asset_id"]], "attachment list differed")
    passed("PDF attachment list and download with Unicode filename")

    page = invoke(agent, "get_page", page_scope)
    html = f'<p>agent text <a href="{item["url"]}">Synthetic MCP item</a></p>{page_file["inline_html"]}'
    update = {**page_scope, "revision": page["revision"], "idempotency_key": "page-image"}
    page = invoke(agent, "update_page", {**update, "description_html": html})
    require(stored_page_content(page_scope["page_id"], page_asset["asset_id"]), "page image representation missing")
    require(stored_page_content(page_scope["page_id"], "Synthetic MCP item"), "page link representation missing")
    invoke(agent, "update_page", {**update, "description_html": "<issue-embed-component></issue-embed-component>",
           "idempotency_key": "page-embed"}, ("invalid_argument", 400))
    http(owner, "PATCH", page_path, {"description_html": html.replace("agent text", "agent text and a human edit")})
    stale = invoke(agent, "update_page", {**update, "description_html": html, "revision": page["revision"],
                   "idempotency_key": "stale-file-page"}, ("stale_revision", 412))
    kept = stale["current"]["page"]["description_html"]
    require("a human edit" in kept and page_asset["asset_id"] in kept, "stale edit lost human text or image")
    invoke(agent, "update_work_item", {**item_scope, "revision": item["revision"], "idempotency_key": "item-image",
           "description_html": f'<p>agent text</p>{item_file["inline_html"]}'})
    passed("inline page image and work-item link, embed refused, stale edit preserves human change")
    invoke(other, "read_image", page_asset, image=image)
    passed("second agent reads the image bytes")

    limit = 5 * 1024 * 1024
    invoke(agent, "create_upload", {**page_args, "size": limit + 1, "idempotency_key": "over"}, ("too_large", 413))
    large = bytes(limit)
    _, upload, large_asset = begin("page_image", page_scope["page_id"], "large.png", "image/png", large, "limit")
    require(post_file(base, upload["upload"], large, direct=True) == 204, "limit-size upload failed")
    finish(large_asset, "limit-finish")
    invoke(agent, "read_image", large_asset, ("too_large", 413))
    passed("upload size limit and image response cap")

    api = f"{require_project()}-api-1"
    primary_key = str(UUID(large_asset["asset_id"]))
    common = (
        "from plane.db.models import FileAsset; from plane.settings.storage import S3Storage; "
        "from django.test import RequestFactory; "
        f"s = S3Storage(request=RequestFactory().get('/', HTTP_HOST={urlsplit(base).netloc!r})); "
    )
    docker_exec(api, "python", "manage.py", "shell", "-c", common
                + f"row = FileAsset.objects.get(pk={primary_key!r}); "
                + "s.s3_client.delete_object(Bucket=s.aws_storage_bucket_name, Key=row.asset.name)")
    invoke(agent, "get_file", large_asset, ("file_missing", 404))
    http(owner, "DELETE", f"/api/assets/v2/workspaces/{scope['workspace']}/projects/{scope['project_id']}/{primary_key}/")
    passed("missing object refused and missing-object row cleaned up")

    require(link["expires_in"] == 300, "download lifetime changed")
    primary_key = str(UUID(attachment["asset_id"]))
    short_link = docker_exec(api, "python", "manage.py", "shell", "-c", common
                             + f"row = FileAsset.objects.get(pk={primary_key!r}); "
                             + "print(s.generate_presigned_url(row.asset.name, expiration=1))").strip().splitlines()[-1]
    select.select([], [], [], 3)
    require(storage_request(base, short_link)[0] == 403, "storage accepted an expired URL")
    passed("300-second links and real storage expiry")
    return attachment["asset_id"]


def run(base, password):
    cases = 0

    def passed(message):
        nonlocal cases
        cases += 1
        print(f"PASS {message}")

    users = {}
    for role in ("owner", "member", "viewer"):
        users[role] = Client(base)
        users[role].login(f"{role}.w2@hercules.test", password)
    owner = users["owner"]
    slug = "w3-mcp"
    workspace_path = f"/api/workspaces/{slug}"
    http(owner, "POST", "/api/workspaces/", {"name": "MCP Fixture", "slug": slug, "organization_size": "2-10"})
    owner_key = token(owner)
    v1 = Client(base, owner_key)
    project = http(v1, "POST", f"/api/v1/workspaces/{slug}/projects/", {"name": "MCP Project", "identifier": "MCP"})
    project_id = project["id"]
    path = f"{workspace_path}/projects/{project_id}"
    http(owner, "PATCH", path + "/", {"module_view": True, "cycle_view": True, "issue_views_view": True})
    for role in ("member", "viewer"):
        email = f"{role}.w2@hercules.test"
        http(owner, "POST", workspace_path + "/invitations/", {"emails": [{"email": email, "role": 15}]})
        invites = http(owner, "GET", workspace_path + "/invitations/")
        invite = next(invite for invite in invites if invite["email"] == email)
        http(users[role], "POST", workspace_path + f"/invitations/{invite['id']}/join/",
             {"token": invite["token"], "accepted": True})
        if role == "member":
            member_id = http(users[role], "GET", "/api/users/me/")["id"]
            http(owner, "POST", path + "/members/", {"members": [{"member_id": member_id, "role": 15}]})
    workspace = {"workspace": slug}
    scope = {**workspace, "project_id": project_id}

    with ExitStack() as sessions:
        agent = sessions.enter_context(adapter(base, owner_key))
        other = sessions.enter_context(adapter(base, token(users["member"])))
        outsider = sessions.enter_context(adapter(base, token(users["viewer"])))
        tools = agent("tools/list")["result"]["tools"]
        require(len({tool["name"] for tool in tools}) == 38 and all(
            tool.get("description") and tool["inputSchema"]["type"] == tool["outputSchema"]["type"] == "object"
            for tool in tools
        ), "tool descriptions or schemas missing")
        passed("38 tools with descriptions and input and output schemas")
        workspaces = invoke(agent, "list_workspaces", {})["items"]
        projects = invoke(agent, "list_projects", workspace)["items"]
        states = invoke(agent, "list_states", scope)["items"]
        members = invoke(agent, "list_members", scope)["items"]
        require(any(row["slug"] == slug for row in workspaces)
                and any(item["id"] == project_id for item in projects) and len(states) > 1 and len(members) >= 2,
                "context incomplete")
        passed("list_workspaces and project, state and member context")
        create = {**scope, "name": "Synthetic MCP item", "idempotency_key": "item"}
        item = invoke(agent, "create_work_item", create)["work_item"]
        replay = invoke(agent, "create_work_item", create)
        require(replay["work_item"]["id"] == item["id"] and replay["replayed"], "work item replay diverged")
        item_scope = {**scope, "id": item["id"]}
        old_item = invoke(agent, "get_work_item", item_scope)
        state = next(entry["id"] for entry in states if entry["id"] != item["state"])
        new_item = invoke(agent, "update_work_item", {
            **item_scope, "state_id": state, "revision": old_item["revision"], "idempotency_key": "item-state",
        })
        require(new_item["work_item"]["state"] == state and new_item["revision"] != old_item["revision"], "state was not updated")
        invoke(agent, "add_comment", {**item_scope, "comment_html": "<p>Synthetic comment</p>", "idempotency_key": "comment"})
        require(len(invoke(agent, "list_comments", item_scope)["items"]) == 1, "comment missing")
        passed("work item replay, state update and comment")
        create_page = {**scope, "name": "Synthetic MCP page", "idempotency_key": "page"}
        page = invoke(agent, "create_page", create_page)
        require(invoke(agent, "create_page", create_page)["replayed"], "page replay missing")
        page_scope = {**scope, "page_id": page["page"]["id"]}
        page_path = f"{path}/pages/{page_scope['page_id']}/"
        page = invoke(agent, "update_page", {
            **page_scope, "description_html": "<p>Synthetic live editor text</p>", "revision": page["revision"],
            "idempotency_key": "page-content",
        })
        binary = http(owner, "GET", page_path + "description/")
        require("Synthetic live editor text" in page["page"]["description_html"]
                and b"Synthetic live editor text" in base64.b64decode(binary["<bytes>"]), "page representations differ")
        require(stored_page_content(page_scope["page_id"], "Synthetic live editor text"),
                "stored description_json or binary missing")
        with editor_subscriber(page_scope["page_id"]):
            locked = invoke(agent, "update_page", {
                **page_scope, "description_html": "<p>Locked edit</p>", "revision": page["revision"],
                "idempotency_key": "page-locked",
            }, ("page_open_in_editor", 409))
            require(locked["retry_after"] == 30, "editor lock retry guidance missing")
            require("Locked edit" not in invoke(agent, "get_page", page_scope)["page"]["description_html"],
                    "editor-locked edit changed the page")
        http(owner, "PATCH", page_path, {"description_html": "<p>Synthetic human edit</p>"})
        stale = invoke(agent, "update_page", {
            **page_scope, "description_html": "<p>Old edit</p>", "revision": page["revision"], "idempotency_key": "old-edit",
        }, ("stale_revision", 412))
        require("Synthetic human edit" in stale["current"]["page"]["description_html"], "stale edit lost human change")
        passed("page replay, stored HTML/JSON/binary, editor lock, stale edit preserves human change")
        with adapter(base, token(owner)) as file_agent:
            attachment = file_workflow(base, owner, file_agent, other, scope, page_scope, page_path, item_scope, new_item, passed)
        invoke(other, "get_page", page_scope)
        other_item = invoke(other, "get_work_item", item_scope)
        old_download = invoke(other, "get_file", {**scope, "asset_id": attachment})["download_url"]
        memberships = http(owner, "GET", path + "/members/")
        membership = next(row for row in memberships if row["member"] == member_id)
        http(owner, "PATCH", path + f"/members/{membership['id']}/", {"role": 5})
        invoke(other, "get_file", {**scope, "asset_id": attachment}, ("not_found", 404))
        require(storage_request(base, old_download)[0] == 200, "previously issued link expired early")
        require(users["member"].req("GET", f"/api/assets/v2/workspaces/{slug}/projects/{project_id}/{attachment}/")[0]
                == 403, "guest retained session asset access")
        invoke(other, "update_work_item", {**item_scope, "name": "Refused guest edit",
               "revision": other_item["revision"], "idempotency_key": "guest-edit"}, ("not_found", 404))
        invoke(other, "create_work_item", {**create, "idempotency_key": "guest"}, ("forbidden", 403))
        invoke(outsider, "get_work_item", item_scope, ("forbidden", 403))
        passed("second agent reads, guest and non-member refusals")

        for kind in ("module", "cycle", "view"):
            data = {**scope, "name": f"Synthetic {kind}", "idempotency_key": kind}
            created = invoke(agent, f"create_{kind}", data)
            retry = invoke(agent, f"create_{kind}", data)
            pk = created[kind]["id"]
            require(retry["replayed"] and retry[kind]["id"] == pk, f"{kind} replay diverged")
            detail = {**scope, f"{kind}_id": pk}
            current = invoke(agent, f"get_{kind}", detail)
            patch = {**detail, "name": f"Edited {kind}", "revision": current["revision"], "idempotency_key": kind + "-edit"}
            updated = invoke(agent, f"update_{kind}", patch)
            require(updated[kind]["name"] == patch["name"], f"{kind} update missing")
            invoke(agent, f"update_{kind}", {**patch, "idempotency_key": kind + "-stale"}, ("stale_revision", 412))
            result = invoke(agent, f"list_{kind}s", {**scope, "query": patch["name"]})
            require([entry["id"] for entry in result["items"]] == [pk], f"{kind} list filter failed")
            passed(f"{kind} read, create, replay, update, stale refusal and filtered list")
        invoke(agent, "create_work_item", {**create, "name": "Second synthetic item", "idempotency_key": "second"})
        first = invoke(agent, "list_work_items", {**scope, "limit": 1})
        inserted = invoke(agent, "create_work_item", {**create, "name": "Inserted synthetic item", "idempotency_key": "insert"})
        second = invoke(agent, "list_work_items", {**scope, "cursor": first["next_cursor"], "limit": 1})
        require([row["id"] for row in second["items"]] == [item["id"]]
                and inserted["work_item"]["id"] != item["id"] and second["next_cursor"] is None, "cursor shifted after insert")
        passed("keyset traversal across insert")

    with adapter(base, token(owner)) as throttled:
        # Initialize and the notification consumed two requests on this token.
        for _ in range(58):
            require("result" in throttled("ping"), "throttle refused before request 61")
        error = throttled("ping")["error"]["data"]
        require(error["code"] == "rate_limited" and error["http_status"] == 429 and error["retry_after"] > 0,
                "request 61 did not carry retry guidance")
    passed("request 61 throttled with retry_after")
    print(f"MCP PASS ({cases} cases)")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not re.fullmatch(r"http://(?:localhost|127\.0\.0\.1):[0-9]+", sys.argv[1]):
        sys.exit("Usage: mcp_flow.py http://localhost:PORT (MCP_PASSWORD and MCP_PROJECT required)")
    try:
        require(bool(os.environ.get("MCP_PASSWORD")), "MCP_PASSWORD is required")
        run(sys.argv[1], os.environ["MCP_PASSWORD"])
    except (FlowError, OSError, KeyError, ValueError, StopIteration, subprocess.SubprocessError) as exc:
        sys.exit(f"MCP FAIL ({exc})" if isinstance(exc, FlowError) else f"MCP FAIL ({type(exc).__name__})")
