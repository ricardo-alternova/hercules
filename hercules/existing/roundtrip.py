#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Round-trip writes and read-backs on the isolated copy (stdlib only).
Usage: RT_PASSWORD=... roundtrip.py BASE STEP LEDGER.json   (STEP: p1, h, p2)
Each step reads back every earlier step's writes, then writes its own: a work item with a comment
and a PDF attachment, a page paragraph with an uploaded image, and one membership change. The Hercules
step also writes through MCP: a page with content and an inline image, and a PDF attachment, which the
later Plane step reads through stock views. It also stores a work-item embed through the v1 API, which the later
Plane steps read back unchanged, and checks that MCP refuses a new embed (ruling 170)."""
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib

if len(sys.argv) != 4:
    sys.exit("Usage: roundtrip.py BASE STEP LEDGER.json (run through roundtrip.sh)")
BASE, STEP, LEDGER = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3]
if BASE != "http://localhost:8388" or STEP not in ("p1", "h", "p2", "read"):
    sys.exit("error: run roundtrip.py through roundtrip.sh against the loopback copy")
LEDGER = Path(LEDGER)
PW = os.environ["RT_PASSWORD"]
SLUG = "w2-north"
MEMBERSHIP = {"p1": ("ATL", "viewer.w2@hercules.test", 15), "h": ("CIN", "viewer.w2@hercules.test", 15), "p2": ("DEL", "member.w2@hercules.test", 15)}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def object_url(location):
    url = urllib.parse.urljoin(BASE, location)
    if urllib.parse.urlsplit(url)[:2] != urllib.parse.urlsplit(BASE)[:2]:
        sys.exit("error: asset URL must stay on the loopback rehearsal instance")
    return url


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar), NoRedirect)

    def req(self, method, path, data=None, form=None):
        h = {"Referer": BASE + "/", "Origin": BASE}
        body = None
        if form is not None:
            r = self.op.open(BASE + "/auth/get-csrf-token/", timeout=10)
            form = {**form, "csrfmiddlewaretoken": json.load(r)["csrf_token"]}
            body, h["Content-Type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
        elif data is not None:
            body, h["Content-Type"] = json.dumps(data).encode(), "application/json"
        for c in self.jar:
            if c.name == "csrftoken":
                h["X-CSRFToken"] = c.value
        try:
            r = self.op.open(urllib.request.Request(BASE + path, data=body, method=method, headers=h), timeout=20)
            code, b, loc = r.status, r.read(), r.headers.get("Location") or ""
        except urllib.error.HTTPError as e:
            code, b, loc = e.code, e.read(), e.headers.get("Location") or ""
        try:
            j = json.loads(b)
        except ValueError:
            j = None
        return code, j, loc

    def ok(self, method, path, data=None, expect=(200, 201, 204)):
        code, j, _ = self.req(method, path, data=data)
        if code not in expect:
            sys.exit(f"FAIL {STEP} {method} {path}: HTTP {code} {str(j)[:300]}")
        return j

    def raw(self, path):
        try:
            with self.op.open(urllib.request.Request(BASE + path, headers={"Referer": BASE + "/"}), timeout=20) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def fetch(self, path):
        """Follow the asset redirect to the object and return its bytes."""
        code, _, loc = self.req("GET", path)
        if code not in (301, 302) or not loc:
            sys.exit(f"FAIL {STEP} asset {path}: HTTP {code}")
        url = object_url(loc)
        with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open(url, timeout=20) as r:
            return r.read()


def rows(j):
    if isinstance(j, list):
        return j
    r = (j or {}).get("results")
    return r if isinstance(r, list) else []


def pdf(step):
    stream = f"BT /F1 12 Tf 20 50 Td (Round trip {step}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
    ]
    document = bytearray(b"%PDF-1.4\n")
    offsets = [b"0000000000 65535 f \n"]
    for number, content in enumerate(objects, 1):
        offsets.append(b"%010d 00000 n \n" % len(document))
        document.extend(b"%d 0 obj\n%s\nendobj\n" % (number, content))
    xref = len(document)
    document.extend(b"xref\n0 %d\n" % len(offsets) + b"".join(offsets))
    document.extend(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(offsets), xref))
    return bytes(document)


def png(w, seed):
    def ch(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"".join(bytes([(x * seed) % 256, (y * 7) % 256, 99]) for x in range(w)) for y in range(w))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, w, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b"")


def post_object(ud, name, data, ctype):
    bnd = "----rt" + uuid.uuid4().hex
    parts = b"".join(f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in ud["fields"].items())
    parts += f'--{bnd}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: {ctype}\r\n\r\n'.encode() + data + f"\r\n--{bnd}--\r\n".encode()
    url = object_url(ud["url"])
    q = urllib.request.Request(url, data=parts, method="POST", headers={"Content-Type": f"multipart/form-data; boundary={bnd}"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open(q, timeout=20) as r:
        if r.status != 204:
            sys.exit(f"FAIL {STEP} object upload: {r.status}")


def upload(c, presign, meta, data, ctype, confirm):
    up = c.ok("POST", presign, {**meta, "type": ctype, "size": len(data)}, expect=(200, 201))
    post_object(up["upload_data"], meta["name"], data, ctype)
    c.ok("PATCH", confirm.format(asset=up["asset_id"]), {})
    return up["asset_id"]


def mcp(key, name, args, refused=False):
    """Call one Hercules MCP tool over HTTP with an agent API key; exit on any tool error, or on success when refused."""
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    q = urllib.request.Request(BASE + "/api/v1/mcp/", data=json.dumps(message).encode(), method="POST", headers={
        "Content-Type": "application/json", "X-Api-Key": key, "MCP-Protocol-Version": "2025-11-25"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open(q, timeout=60) as r:
        result = json.loads(r.read())["result"]
    if result["isError"] != refused:
        sys.exit(f"FAIL {STEP} MCP {name}: {json.dumps(result['structuredContent'])[:300]}")
    return result["structuredContent"]


def v1(key, method, path, data):
    """One v1 API call with an API key, the way an integration writes."""
    q = urllib.request.Request(BASE + path, data=json.dumps(data).encode(), method=method, headers={
        "Content-Type": "application/json", "X-Api-Key": key})
    with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open(q, timeout=20) as r:
        return json.loads(r.read())


def mcp_upload(key, scope, target, target_id, name, data, ctype):
    started = mcp(key, "create_upload", {**scope, "target": target, "target_id": target_id, "name": name,
                                         "content_type": ctype, "size": len(data),
                                         "sha256": hashlib.sha256(data).hexdigest(), "idempotency_key": f"rt-{name}"})
    post_object(started["upload"], name, data, ctype)
    done = mcp(key, "finalize_upload", {**scope, "asset_id": started["asset_id"], "idempotency_key": f"rt-{name}-final"})
    if not done["file"]["uploaded"]:
        sys.exit(f"FAIL {STEP} MCP upload {name} not finished")
    return started["asset_id"], done["file"]["inline_html"]


ledger = json.loads(LEDGER.read_text()) if LEDGER.exists() else {}
prior = {"p1": [], "h": ["p1"], "p2": ["p1", "h"], "read": ["p1", "h", "p2"]}
if list(ledger) != prior[STEP]:
    sys.exit(f"error: unexpected ledger steps for {STEP}: {list(ledger)}")
c = Client()
code, _, loc = c.req("POST", "/auth/sign-in/", form={"email": "owner.w2@hercules.test", "password": PW, "next_path": ""})
if code != 302 or "error_code" in loc:
    sys.exit(f"FAIL {STEP} sign-in: HTTP {code}")


def user_id(ws, email):
    return next(x["member"]["id"] for x in rows(c.ok("GET", f"/api/workspaces/{ws}/members/")) if x["member"]["email"] == email)


def project_members(ws, proj, email):
    uid = user_id(ws, email)
    out = []
    for x in rows(c.ok("GET", f"/api/workspaces/{ws}/projects/{proj}/members/")):
        m = x.get("member")
        if (m.get("id") if isinstance(m, dict) else m or x.get("member_id")) == uid:
            out.append(x)
    return out


projects = {p["identifier"]: p["id"] for p in rows(c.ok("GET", f"/api/workspaces/{SLUG}/projects/"))}
south = {p["identifier"]: p["id"] for p in rows(c.ok("GET", "/api/workspaces/w2-south/projects/"))}
pid = projects["ATL"]
bp = f"/api/workspaces/{SLUG}/projects/{pid}"
handbook = next(p for p in rows(c.ok("GET", f"{bp}/pages/")) if p["name"] == "Handbook")

# Read back every earlier step.
html = c.ok("GET", f"{bp}/pages/{handbook['id']}/").get("description_html") or ""
for step, w in ledger.items():
    item = c.ok("GET", f"{bp}/issues/{w['item']}/")
    assert item["name"] == f"Round trip {step}", item["name"]
    comments = rows(c.ok("GET", f"{bp}/issues/{w['item']}/comments/"))
    assert any(x["id"] == w["comment"] and f"comment {step}" in x["comment_html"] for x in comments), comments
    atts = rows(c.ok("GET", f"{bp}/issues/{w['item']}/issue-attachments/"))
    assert sorted(a["id"] for a in atts) == sorted(filter(None, [w["attachment"], w.get("mcp_attachment")])), atts
    got = hashlib.sha256(c.fetch(f"/api/assets/v2/workspaces/{SLUG}/projects/{pid}/issues/{w['item']}/attachments/{w['attachment']}/")).hexdigest()
    assert got == w["attachment_sha256"], (got, w["attachment_sha256"])
    assert f"paragraph {step}" in html and w["image"] in html and f'<image-component src="{w["image"]}"' in html, f"page lacks {step} or its image-component"
    got = hashlib.sha256(c.fetch(f"/api/assets/v2/workspaces/{SLUG}/projects/{pid}/{w['image']}/")).hexdigest()
    assert got == w["image_sha256"], (got, w["image_sha256"])
    ident, email, role = MEMBERSHIP[step]
    proj = projects.get(ident) or south[ident]
    ws = SLUG if ident in projects else "w2-south"
    roles = {x.get("role") for x in project_members(ws, proj, email)}
    assert roles == {role}, (step, ident, email, roles)
    print(f"READ {STEP} sees {step}: item, comment, attachment bytes, page paragraph and image bytes, {ident} {email} role {role}")
    if "mcp_page" in w:
        page = c.ok("GET", f"{bp}/pages/{w['mcp_page']}/?track_visit=false")
        assert f"mcp paragraph {step}" in page["description_html"], page["description_html"]
        assert f'<image-component src="{w["mcp_image"]}"' in page["description_html"], page["description_html"]
        code, binary = c.raw(f"{bp}/pages/{w['mcp_page']}/description/")
        assert code == 200 and binary and hashlib.sha256(binary).hexdigest() == w["mcp_binary_sha256"], code
        got = hashlib.sha256(c.fetch(f"/api/assets/v2/workspaces/{SLUG}/projects/{pid}/{w['mcp_image']}/")).hexdigest()
        assert got == w["mcp_image_sha256"], (got, w["mcp_image_sha256"])
        atts = {a["id"] for a in rows(c.ok("GET", f"{bp}/issues/{w['item']}/issue-attachments/"))}
        assert w["mcp_attachment"] in atts, atts
        got = hashlib.sha256(c.fetch(f"/api/assets/v2/workspaces/{SLUG}/projects/{pid}/issues/{w['item']}/attachments/{w['mcp_attachment']}/")).hexdigest()
        assert got == w["mcp_attachment_sha256"], (got, w["mcp_attachment_sha256"])
        print(f"READ {STEP} sees {step} MCP writes: page HTML, live binary and image bytes, attachment bytes")
    if "v1_embed_html" in w:
        stored = item["description_html"]
        assert stored == w["v1_embed_html"], (stored, w["v1_embed_html"])
        page = c.ok("GET", f"{bp}/pages/{w['mcp_page']}/?track_visit=false")["description_html"]
        assert "issue-embed-component" not in page, page
        print(f"READ {STEP} sees {step}'s v1-API embed stored unchanged and no embed in the MCP page")

if STEP == "read":
    print(f"READ {STEP}: final read-only read-back complete; no writes made")
    sys.exit(0)

# Write this step.
item = c.ok("POST", f"{bp}/issues/", {"name": f"Round trip {STEP}", "description_html": f"<p>written by {STEP}</p>", "project_id": pid})
comment = c.ok("POST", f"{bp}/issues/{item['id']}/comments/", {"comment_html": f"<p>comment {STEP}</p>"})
attachment = pdf(STEP)
att = upload(c, f"/api/assets/v2/workspaces/{SLUG}/projects/{pid}/issues/{item['id']}/attachments/", {"name": f"rt-{STEP}.pdf"}, attachment, "application/pdf",
             f"/api/assets/v2/workspaces/{SLUG}/projects/{pid}/issues/{item['id']}/attachments/{{asset}}/")
img = png(16, {"p1": 3, "h": 5, "p2": 9}[STEP])
image = upload(c, f"/api/assets/v2/workspaces/{SLUG}/projects/{pid}/", {"name": f"rt-{STEP}.png", "entity_type": "PAGE_DESCRIPTION", "entity_identifier": handbook["id"]},
               img, "image/png", f"/api/assets/v2/workspaces/{SLUG}/projects/{pid}/{{asset}}/")
html += f'<p>paragraph {STEP}</p><image-component src="{image}" width="16" height="16"></image-component>'
c.ok("PATCH", f"{bp}/pages/{handbook['id']}/", {"description_html": html})
ident, email, role = MEMBERSHIP[STEP]
proj = projects.get(ident) or south[ident]
ws = SLUG if ident in projects else "w2-south"
hit = project_members(ws, proj, email)
if hit:
    c.ok("PATCH", f"/api/workspaces/{ws}/projects/{proj}/members/{hit[0]['id']}/", {"role": role})
else:
    c.ok("POST", f"/api/workspaces/{ws}/projects/{proj}/members/", {"members": [{"member_id": user_id(ws, email), "role": role}]})
ledger[STEP] = {"item": item["id"], "comment": comment["id"], "attachment": att,
                "attachment_sha256": hashlib.sha256(attachment).hexdigest(),
                "project": proj, "member": user_id(ws, email), "role": role,
                "image": image, "image_sha256": hashlib.sha256(img).hexdigest()}
if STEP == "h":
    key = c.ok("POST", "/api/users/api-tokens/", {"label": "round trip MCP"}, expect=(200, 201))["token"]
    scope = {"workspace": SLUG, "project_id": pid}
    page = mcp(key, "create_page", {**scope, "name": "Round trip MCP page", "description_html": "<p>mcp paragraph h</p>",
                                    "idempotency_key": "rt-mcp-page"})["page"]
    mcp_pdf, mcp_png = pdf("h via MCP"), png(16, 11)
    attachment_id, _ = mcp_upload(key, scope, "work_item_attachment", item["id"], "rt-h-mcp.pdf", mcp_pdf, "application/pdf")
    image_id, inline = mcp_upload(key, scope, "page_image", page["id"], "rt-h-mcp.png", mcp_png, "image/png")
    current = mcp(key, "get_page", {**scope, "page_id": page["id"]})
    mcp(key, "update_page", {**scope, "page_id": page["id"], "revision": current["revision"],
                             "description_html": f"<p>mcp paragraph h</p>{inline}", "idempotency_key": "rt-mcp-page-image"})
    # Ruling 170: an integration's v1-API embed is kept as stored content; a new embed from an agent is refused.
    embed = (f'<issue-embed-component entity_name="issue" entity_identifier="{ledger["p1"]["item"]}" '
             f'project_identifier="ATL" workspace_identifier="{SLUG}"></issue-embed-component>')
    v1_embed_html = v1(key, "PATCH", f"/api/v1/workspaces/{SLUG}/projects/{pid}/work-items/{item['id']}/",
                       {"description_html": f"<p>written by {STEP}</p>{embed}"})["description_html"]
    if embed not in v1_embed_html:
        sys.exit(f"FAIL {STEP} v1-API embed not stored: {v1_embed_html[:300]}")
    current = mcp(key, "get_page", {**scope, "page_id": page["id"]})
    error = mcp(key, "update_page", {**scope, "page_id": page["id"], "revision": current["revision"],
                                     "description_html": f"<p>mcp paragraph h</p>{inline}{embed}",
                                     "idempotency_key": "rt-mcp-page-embed"}, refused=True)["error"]
    if error.get("code") != "invalid_argument" or "Link the work item's url instead" not in error.get("message", ""):
        sys.exit(f"FAIL {STEP} MCP embed not refused as ruled: {json.dumps(error)[:300]}")
    print(f"WROTE {STEP}: v1-API embed stored in item {item['id']}; MCP refused a new embed")
    code, binary = c.raw(f"{bp}/pages/{page['id']}/description/")
    if code != 200 or not binary:
        sys.exit(f"FAIL {STEP} MCP page has no live binary: HTTP {code}")
    ledger[STEP].update(mcp_page=page["id"], mcp_binary_sha256=hashlib.sha256(binary).hexdigest(),
                        mcp_attachment=attachment_id, mcp_attachment_sha256=hashlib.sha256(mcp_pdf).hexdigest(),
                        mcp_image=image_id, mcp_image_sha256=hashlib.sha256(mcp_png).hexdigest(),
                        v1_embed_html=v1_embed_html)
    print(f"WROTE {STEP} through MCP: page {page['id']} with image {image_id}, attachment {attachment_id}")
LEDGER.write_text(json.dumps(ledger, indent=2) + "\n")
print(f"WROTE {STEP}: item {item['id']}, comment, attachment {att}, page image {image}, {ident} {email} role {role}")
