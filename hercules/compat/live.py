# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Usage: live.py http://localhost:8488 TARGETS PLANE_ENV LIVE_CONTAINER (compat.sh, after the parity checkpoint).

The live image ships production dependencies only. The walks reach its collaboration socket; this reaches the rest:
health, document conversion (both variants, and a refused wrong secret), PDF export of a fixture page with an image
(with and without assets) and of a new page without a stored binary, and sharp's native image path. The page gets a document binary through the app's own
description endpoint first, as the editor would, so this writes to the disposable copy. Prints LIVE PASS or LIVE FAIL.
"""
import http.cookiejar
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

SHARP = (
    'import sharp from "sharp"; const png = await sharp({create: {width: 64, height: 48, channels: 4, '
    'background: "#3366ff"}}).png().toBuffer(); const m = await sharp(await sharp(png).resize(32).jpeg().toBuffer())'
    '.metadata(); console.log(m.format, m.width, m.height)'
)
HTML = (
    "<h1>Heading</h1><p><strong>bold</strong> <em>italic</em> <code>code</code></p><ul><li><p>one</p></li></ul>"
    '<pre><code class="language-python">print(1)</code></pre><table><tbody><tr><td><p>c</p></td></tr></tbody></table>'
)


def main(base, targets_path, env_path, container):
    if base != "http://localhost:8488":
        raise SystemExit("LIVE FAIL (live.py runs only against the compat.sh loopback stack at http://localhost:8488)")
    targets = json.loads(Path(targets_path).read_text(encoding="utf-8"))
    lines = Path(env_path).read_text(encoding="utf-8").splitlines()
    env = dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar))

    def req(method, path, data=None, form=None, headers=None):
        h = {"Referer": base + "/", "Origin": base, **(headers or {})}
        body = None
        if form is not None:
            token = json.load(op.open(base + "/auth/get-csrf-token/", timeout=10))["csrf_token"]
            body = urllib.parse.urlencode({**form, "csrfmiddlewaretoken": token}).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        elif data is not None:
            body, h["Content-Type"] = json.dumps(data).encode(), "application/json"
        for c in jar:
            if c.name == "csrftoken":
                h["X-CSRFToken"] = c.value
        try:
            r = op.open(urllib.request.Request(base + path, data=body, method=method, headers=h), timeout=120)
            return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    checks = []

    def check(name, ok, detail=""):
        checks.append(ok)
        print(f"{'PASS' if ok else 'FAIL'} {name}{': ' + detail if detail else ''}", flush=True)

    code, body, _ = req("GET", "/live/health")
    check("health", code == 200 and json.loads(body).get("status") is not None, f"HTTP {code}")
    secret = {"live-server-secret-key": env["LIVE_SERVER_SECRET_KEY"]}
    for variant in ("rich", "document"):
        code, body, _ = req("POST", "/live/convert-document/", {"description_html": HTML, "variant": variant}, headers=secret)
        out = json.loads(body) if code == 200 else {}
        check(f"convert {variant}", code == 200 and out.get("description_json", {}).get("type") == "doc"
              and bool(out.get("description_binary")), f"HTTP {code}")
    code, _, _ = req("POST", "/live/convert-document/", {"description_html": HTML, "variant": "rich"},
                     headers={"live-server-secret-key": "wrong"})
    check("convert refuses a wrong secret", code == 401, f"HTTP {code}")

    code, _, _ = req("POST", "/auth/sign-in/", form={"email": targets["principals"]["owner"],
                                                     "password": os.environ[targets["password_variable"]], "next_path": ""})
    page = None
    for slug in targets["workspaces"]:
        code, body, _ = req("GET", f"/api/workspaces/{slug}/projects/")
        for project in json.loads(body):
            code, body, _ = req("GET", f"/api/workspaces/{slug}/projects/{project['id']}/pages/")
            for p in json.loads(body) if code == 200 else []:
                # the list leaves out the description; the detail has it
                code, body, _ = req("GET", f"/api/workspaces/{slug}/projects/{project['id']}/pages/{p['id']}/")
                html = json.loads(body).get("description_html") or "" if code == 200 else ""
                if "image-component" in html:
                    page = (slug, project["id"], p["id"], html)
                    break
            if page:
                break
        if page:
            break
    check("fixture page with an image", page is not None)
    if page:
        slug, project, page_id, html = page
        code, body, _ = req("POST", "/live/convert-document/", {"description_html": html, "variant": "document"}, headers=secret)
        binary = json.loads(body)["description_binary"] if code == 200 else ""
        code, _, _ = req("PATCH", f"/api/workspaces/{slug}/projects/{project}/pages/{page_id}/description/",
                         {"description_binary": binary, "description_html": html})
        check("page binary stored", code == 200, f"HTTP {code}")
        for no_assets in (False, True):
            code, body, headers = req("POST", "/live/pdf-export/", {"pageId": page_id, "workspaceSlug": slug,
                                                                    "projectId": project, "noAssets": no_assets})
            pages = len(re.findall(rb"/Type /Page[^s]", body)) if code == 200 else 0
            check(f"PDF export {'without' if no_assets else 'with'} assets",
                  code == 200 and headers.get("Content-Type", "").startswith("application/pdf")
                  and body.startswith(b"%PDF-") and pages >= 1, f"HTTP {code}, {pages} page(s), {len(body)} bytes")
        # A page never edited has no stored binary (the API answers an empty body): its PDF is an empty document
        code, body, _ = req("POST", f"/api/workspaces/{slug}/projects/{project}/pages/", {"name": "LIVE page without a binary"})
        empty_id = json.loads(body).get("id") if code == 201 else None
        code, body, headers = req("POST", "/live/pdf-export/", {"pageId": empty_id, "workspaceSlug": slug,
                                                                "projectId": project, "noAssets": True})
        pages = len(re.findall(rb"/Type /Page[^s]", body)) if code == 200 else 0
        check("PDF export of a page without a binary", empty_id is not None and code == 200 and body.startswith(b"%PDF-")
              and pages >= 1, f"HTTP {code}, {pages} page(s)")
    run = subprocess.run(["docker", "exec", "-w", "/app/apps/live", container, "node", "--input-type=module", "-e", SHARP],
                         capture_output=True, text=True, timeout=60)
    check("sharp resizes an image", run.returncode == 0 and run.stdout.split() == ["jpeg", "32", "24"],
          (run.stdout or run.stderr).strip()[:200])
    passed = sum(checks)
    print(f"LIVE {'PASS' if all(checks) else 'FAIL'} ({passed} of {len(checks)} checks)")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(__doc__.splitlines()[0])
    sys.exit(main(*sys.argv[1:]))
