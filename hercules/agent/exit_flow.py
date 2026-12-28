#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic W3 exit test on the compat copy, through MCP stdio and headless Chromium."""
import base64
import hashlib
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_flow as F  # noqa: E402
from calls import Client  # noqa: E402


def pdf_bytes():
    return (b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Count 0 /Kids [] >>\nendobj\n"
            b"trailer\n<< /Root 1 0 R >>\n%%EOF\n")


def run(base, password, project, step, passed):
    users = {}
    for role in ("admin", "owner"):
        users[role] = Client(base)
        users[role].login(f"{role}.w2@hercules.test", password)
    tok_a = F.http(users["admin"], "POST", "/api/users/api-tokens/", {"label": "w34-agent-a"})
    tok_b = F.http(users["owner"], "POST", "/api/users/api-tokens/", {"label": "w34-agent-b"})
    north = {"workspace": "w2-north"}
    with F.adapter(base, tok_a["token"]) as A, F.adapter(base, tok_b["token"]) as B:
        step("read seeded screenshot")
        projects = F.invoke(B, "list_projects", north)["items"]
        project_id = next(row["id"] for row in projects if row["identifier"] == "ATL")
        scope = {**north, "project_id": project_id}
        # The preceding SI-1 matrix removes admin.w2 from ATL to test access revocation.
        admin_id = F.http(users["admin"], "GET", "/api/users/me/")["id"]
        F.http(users["owner"], "POST", f"/api/workspaces/w2-north/projects/{project_id}/members/",
               {"members": [{"member_id": admin_id, "role": 20}]})
        F.require(any(row["id"] == project_id for row in F.invoke(A, "list_projects", north)["items"]),
                  "agent A cannot list ATL")
        hb = next(p for p in F.invoke(A, "list_pages", scope)["items"] if p["name"] == "Handbook")
        hb = F.invoke(A, "get_page", {**scope, "page_id": hb["id"]})["page"]
        shot_id = re.search(r'<image-component[^>]+src="([^"]+)"', hb["description_html"])[1]
        resp = A("tools/call", {"name": "read_image", "arguments": {**scope, "asset_id": shot_id}})
        img = [c for c in resp["result"]["content"] if c["type"] == "image"]
        F.require(len(img) == 1 and img[0]["mimeType"] == "image/png"
                  and base64.b64decode(img[0]["data"], validate=True).startswith(b"\x89PNG\r\n\x1a\n"),
                  "seeded screenshot did not return PNG bytes")
        passed()
        step("update work item and replay")
        states = F.invoke(A, "list_states", scope)["items"]
        items = F.invoke(A, "list_work_items", {**scope, "limit": 5})["items"]
        item = F.invoke(A, "get_work_item", {**scope, "id": items[0]["id"]})
        iscope = {**scope, "id": item["work_item"]["id"]}
        new_state = next(s["id"] for s in states if s["id"] != item["work_item"]["state"])
        upd = {**iscope, "state_id": new_state, "description_html": "<p>W34 agent description</p>",
               "revision": item["revision"], "idempotency_key": "w34-item-upd"}
        u1 = F.invoke(A, "update_work_item", upd)
        u2 = F.invoke(A, "update_work_item", upd)
        F.require(u2.get("replayed") is True and u2["revision"] == u1["revision"],
                  "work item retry did not replay the same revision")
        passed()
        step("add comment and replay")
        c = {**iscope, "comment_html": "<p>W34 agent comment</p>", "idempotency_key": "w34-comment"}
        F.invoke(A, "add_comment", c)
        F.require(F.invoke(A, "add_comment", c).get("replayed") is True, "comment retry did not replay")
        passed()
        step("upload PDF and finalize once")
        pdf = pdf_bytes()
        name = "w34-informe.pdf"
        up = {**scope, "target": "work_item_attachment", "target_id": iscope["id"], "name": name,
              "content_type": "application/pdf", "size": len(pdf), "sha256": hashlib.sha256(pdf).hexdigest(),
              "idempotency_key": "w34-pdf"}
        form = F.invoke(A, "create_upload", up)
        fin = {**scope, "asset_id": form["asset_id"], "idempotency_key": "w34-pdf-fin"}
        F.invoke(A, "finalize_upload", {**fin, "idempotency_key": "w34-pdf-early"}, ("upload_missing", 409))
        F.require(F.post_file(base, form["upload"], pdf) == 204, "PDF POST did not return 204")
        F.invoke(A, "finalize_upload", fin)
        F.require(F.invoke(A, "finalize_upload", fin).get("replayed") is True, "finalize retry did not replay")
        F.invoke(A, "finalize_upload", {**fin, "idempotency_key": "w34-pdf-fin2"}, ("already_finalized", 409))
        F.require(F.invoke(A, "create_upload", up)["asset_id"] == form["asset_id"], "upload retry changed asset")
        passed("upload_missing, POST 204, replay, already_finalized, same asset")
        step("create page with inline image and work item link")
        pg = F.invoke(A, "create_page", {**scope, "name": "W34 exit page", "idempotency_key": "w34-page"})
        pscope = {**scope, "page_id": pg["page"]["id"]}
        png = F.png()
        pu = {**scope, "target": "page_image", "target_id": pscope["page_id"], "name": "w34-shot.png",
              "content_type": "image/png", "size": len(png), "sha256": hashlib.sha256(png).hexdigest(),
              "idempotency_key": "w34-png"}
        pf = F.invoke(A, "create_upload", pu)
        F.require(F.post_file(base, pf["upload"], png) == 204, "PNG POST did not return 204")
        pfile = F.invoke(A, "finalize_upload", {**scope, "asset_id": pf["asset_id"], "idempotency_key": "w34-png-fin"})["file"]
        cur = F.invoke(A, "get_page", pscope)
        html = f'<p>W34 agent paragraph <a href="{item["url"]}">linked item</a></p>{pfile["inline_html"]}'
        written = F.invoke(A, "update_page", {**pscope, "revision": cur["revision"], "description_html": html, "idempotency_key": "w34-page-body"})
        stale_rev = written["revision"]
        F.require(item["url"] in written["page"]["description_html"]
                  and pf["asset_id"] in written["page"]["description_html"], "page link or image missing")
        passed()
        step("person downloads PDF, sees description and image, then edits the page")
        human_script = Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"]).parent / "human.mjs"
        page_url = f'{base}/w2-north/projects/{scope["project_id"]}/pages/{pscope["page_id"]}/'
        pdf_path = (f'/api/assets/v2/workspaces/w2-north/projects/{scope["project_id"]}/issues/{iscope["id"]}'
                    f'/attachments/{form["asset_id"]}/')
        with subprocess.Popen(
            ["node", str(human_script), base, item["url"], page_url, name, pdf_path, hashlib.sha256(pdf).hexdigest()],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        ) as human:
            try:
                F.require(bool(select.select([human.stdout], [], [], 150)[0]), "browser edit timed out after 150 s; human.mjs error above")
                F.require(human.stdout.readline().strip() == "EDITED", "browser did not confirm edit; human.mjs error above")
                passed("PDF sha256 equal, image 64x64")
                step("editor open refuses stale and fresh writes")
                channel = f'hocuspocus:{pscope["page_id"]}'
                F.require(F.subscriber_count(project, channel) == 1, "expected one live subscriber")
                edit = {**pscope, "revision": stale_rev, "description_html": "<p>W34 stale agent write</p>",
                        "idempotency_key": "w34-stale-open"}
                F.invoke(A, "update_page", edit, ("stale_revision", 412))
                fresh = F.invoke(A, "get_page", pscope)
                locked = F.invoke(A, "update_page", {
                    **pscope, "revision": fresh["revision"], "idempotency_key": "w34-fresh-open",
                    "description_html": fresh["page"]["description_html"] + "<p>W34 agent follow-up</p>",
                }, ("page_open_in_editor", 409))
                F.require(locked.get("retry_after") == 30, "editor refusal lacks retry_after 30")
                bread = F.invoke(B, "get_page", pscope)["page"]["description_html"]
                F.require("human words" in bread and "follow-up" not in bread, "B saw wrong page with editor open")
                passed("stale_revision, page_open_in_editor, retry_after 30")
                step("person closes browser and live subscriber clears")
            finally:
                if human.poll() is None:
                    try:
                        human.stdin.write("close\n")
                        human.stdin.flush()
                    except BrokenPipeError:
                        pass
                # EOF also releases the browser if an assertion fails or the child exits first.
                human.stdin.close()
                try:
                    human.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    human.kill()
                    human.wait(timeout=5)
                    raise
        F.require(human.returncode == 0, "browser closed with an error; human.mjs error above")
        deadline = time.monotonic() + 15
        while F.subscriber_count(project, channel) and time.monotonic() < deadline:
            select.select([], [], [], 0.2)
        F.require(F.subscriber_count(project, channel) == 0, "live subscriber did not clear")
        passed()
        step("stale write keeps human edit and re-read write succeeds")
        st = F.invoke(A, "update_page", {**pscope, "revision": stale_rev, "description_html": "<p>W34 stale agent write</p>", "idempotency_key": "w34-stale"}, ("stale_revision", 412))
        kept = st["current"]["page"]["description_html"]
        F.require("human words" in kept and pf["asset_id"] in kept, "stale response lost human words or image")
        fu = F.invoke(A, "update_page", {
            **pscope, "revision": st["current"]["revision"], "idempotency_key": "w34-followup",
            "description_html": kept + "<p>W34 agent follow-up</p>",
        })
        F.require(all(value in fu["page"]["description_html"] for value in ("human words", "follow-up", pf["asset_id"])),
                  "re-read write lost content")
        passed("stale_revision kept human words and image; re-read write stored")
        step("agent B reads page, files, work item and comment")
        page_b = F.invoke(B, "get_page", pscope)["page"]["description_html"]
        F.require(all(value in page_b for value in ("human words", "W34 agent paragraph", "follow-up", pf["asset_id"])),
                  "B saw incomplete page")
        F.invoke(B, "read_image", {**scope, "asset_id": pf["asset_id"]}, image=png)
        att = F.invoke(B, "list_attachments", {**scope, "work_item_id": iscope["id"]})["items"]
        mine = [asset for asset in att if asset["asset_id"] == form["asset_id"]]
        link = F.invoke(B, "get_file", {**scope, "asset_id": form["asset_id"]})
        status, body, _ = F.storage_request(base, link["download_url"])
        F.require(len(mine) == 1 and status == 200 and body == pdf, "B saw duplicate attachment or different PDF bytes")
        wi = F.invoke(B, "get_work_item", iscope)["work_item"]
        F.require(wi["state"] == new_state and "W34 agent description" in wi["description_html"],
                  "B saw wrong state or description")
        comments = F.invoke(B, "list_comments", iscope)["items"]
        F.require(sum("W34 agent comment" in c.get("comment_html", "") for c in comments) == 1,
                  "B did not see exactly one agent comment")
        passed("image and PDF byte-equal")

        step("database counts")
        counts = F.docker_exec(
            f"{project}-plane-db-1", "psql", "-h", "/var/run/postgresql", "-w", "-U", "plane",
            "-d", "plane", "-XqtA", "-v", "ON_ERROR_STOP=1", "-c",
            """SELECT
               (SELECT count(*) FROM pages WHERE name='W34 exit page' AND deleted_at IS NULL),
               (SELECT count(*) FROM file_assets WHERE attributes->>'name'='w34-informe.pdf' AND deleted_at IS NULL),
               (SELECT count(*) FROM issue_comments WHERE comment_html LIKE '%W34 agent comment%' AND deleted_at IS NULL)""",
            options=("-e", "PGOPTIONS=-c default_transaction_read_only=on"),
        ).strip()
        F.require(counts == "1|1|1", "duplicate page, PDF or comment")
        passed("page 1, PDF 1, comment 1")

        step("unknown work item and revoked token")
        F.invoke(A, "get_work_item", {**scope, "id": "00000000-0000-4000-8000-000000000000"}, ("not_found", 404))
        F.http(users["admin"], "DELETE", f"/api/users/api-tokens/{tok_a['id']}/")
        status, body, _ = Client(base, tok_a["token"]).req(
            "POST", "/api/v1/mcp/", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        F.require(status == 401 and body["error"]["data"]["code"] == "unauthenticated",
                  "wrong revoked token error")
        passed("not_found 404, unauthenticated 401")


def redis_report(project, point):
    output = F.docker_exec(
        f"{project}-plane-redis-1", "sh", "-ec", r"""
        redis-cli INFO memory | awk -F: '/^used_memory:/ { sub(/\r$/, "", $2); print $2 }'
        redis-cli DBSIZE
        n=0; bytes=0; no_ttl=0
        for key in $(redis-cli -n 1 --scan --pattern 'hercules:mcp:*'); do
            n=$((n + 1))
            usage=$(redis-cli -n 1 MEMORY USAGE "$key")
            bytes=$((bytes + usage))
            ttl=$(redis-cli -n 1 TTL "$key")
            if [ "$ttl" -lt 0 ]; then no_ttl=$((no_ttl + 1)); fi
        done
        printf '%s %s %s\n' "$n" "$bytes" "$no_ttl"
        """,
    )
    used, db0, keys, key_bytes, no_ttl = map(int, output.split())
    print(f"REDIS {point} mcp_keys {keys} mcp_bytes {key_bytes} no_ttl {no_ttl} "
          f"(info: used_memory {used} db0_keys {db0})", flush=True)
    F.require(no_ttl == 0, f"{no_ttl} MCP keys in Redis db 1 have no TTL: product defect; "
              "every idempotency key must expire within 24 h")
    return key_bytes, keys


def load(base, password):
    owner = Client(base)
    owner.login("owner.w2@hercules.test", password)
    keys = [F.token(owner) for _ in range(5)]
    workspace = {"workspace": "w2-north"}
    for index, key in enumerate(keys):
        with F.adapter(base, key) as agent:
            projects = F.invoke(agent, "list_projects", workspace)["items"]
            scope = {**workspace, "project_id": next(p["id"] for p in projects if p["identifier"] == "BOR")}
            item = F.invoke(agent, "list_work_items", {**scope, "limit": 1})["items"][0]
            for number in range(55):
                F.invoke(agent, "add_comment", {
                    **scope, "id": item["id"], "comment_html": f"<p>W34 load {index}-{number}</p>",
                    "idempotency_key": f"w34-load-{index}-{number}",
                })
    return 55 * len(keys)


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: exit_flow.py http://localhost:PORT (loopback compat copy only); run it through "
                 "compat.sh WORK hercules, which sets EXIT_PASSWORD, MCP_PROJECT and the browser")
    if not re.fullmatch(r"http://(?:localhost|127\.0\.0\.1):[0-9]+", sys.argv[1]):
        sys.exit(f"EXIT FAIL (refused {sys.argv[1][:100]}: not a loopback compat copy; "
                 "run it through compat.sh WORK hercules)")
    current = "setup"
    count = 0

    def step(name):
        nonlocal current
        current = name

    def passed(detail=""):
        nonlocal count
        count += 1
        suffix = f" ({detail})" if detail else ""
        print(f"PASS {count} {current}{suffix}", flush=True)

    try:
        password = os.environ.get("EXIT_PASSWORD")
        F.require(bool(password), "EXIT_PASSWORD is required")
        project = F.require_project()
        base = sys.argv[1]
        step("Redis after MCP workflow")
        redis_report(project, "after_mcp_flow")
        run(base, password, project, step, passed)
        step("Redis load")
        before, before_keys = redis_report(project, "after_exit")
        writes = load(base, password)
        after, after_keys = redis_report(project, "after_load")
        growth = max(0, after - before) / writes
        projection = 4 * 60 * 1440 * growth
        print(f"REDIS writes {writes} mcp_bytes_per_write {growth:.2f} (limit 1024) projection "
              f"{projection / 2**20:.2f} MiB for 4 agents at 60/min for 24 h (limit 256)")
        F.require(after_keys - before_keys == writes,
                  f"MCP keys grew by {after_keys - before_keys} for {writes} writes: some writes stored "
                  "no idempotency record or stored extra ones (product)")
        F.require(growth <= 1024, f"MCP idempotency records average {growth:.2f} B per write, limit 1024: "
                  "product change in apps/api/plane/mcp/idempotency.py; do not raise the limit without a ruling")
        F.require(projection <= 256 * 2**20,
                  f"MCP idempotency records project to {projection / 2**20:.2f} MiB for 4 agents at 60/min "
                  "for 24 h, limit 256 MiB: product change in apps/api/plane/mcp/idempotency.py; "
                  "do not raise the limit without a ruling")
        step("SI-6 private state across two people, two origins and a restart")
        si6_script = Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"]).parent / "si6.mjs"
        si6 = subprocess.run(["node", str(si6_script), base], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, timeout=150)
        print(si6.stdout, end="", flush=True)
        F.require(si6.returncode == 0 and si6.stdout.rstrip().endswith("\nSI-6 PASS"),
                  "SI-6 browser checks failed; see output above")
        passed()
    except (F.FlowError, OSError, KeyError, ValueError, TypeError, StopIteration, subprocess.SubprocessError) as exc:
        reason = str(exc) if isinstance(exc, F.FlowError) else f"{type(exc).__name__} {exc}"[:200]
        sys.exit(f"EXIT FAIL ({current}: {reason})")
    print(f"EXIT PASS (synthetic, {count} steps)")


if __name__ == "__main__":
    main()
