#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise the stdio adapter on a disposable fixture copy with MCP_PASSWORD and MCP_PROJECT
(the compose project name, for the page JSON and editor-lock checks)."""
import base64
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import time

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


def invoke(exchange, tool, args, expected=None):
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
    return result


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
        require(len({tool["name"] for tool in tools}) == 33 and all(
            tool.get("description") and tool["inputSchema"]["type"] == tool["outputSchema"]["type"] == "object"
            for tool in tools
        ), "tool descriptions or schemas missing")
        passed("33 tools with descriptions and input and output schemas")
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
        invoke(other, "get_page", page_scope)
        other_item = invoke(other, "get_work_item", item_scope)
        memberships = http(owner, "GET", path + "/members/")
        membership = next(row for row in memberships if row["member"] == member_id)
        http(owner, "PATCH", path + f"/members/{membership['id']}/", {"role": 5})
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
