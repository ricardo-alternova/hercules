#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""W1 baseline fixture: admin, workspace, project, work item, page, module, cycle, view, image, export.
stdlib only. Usage: BASELINE_PASSWORD=<password> fixture.py BASE_URL RUN_TAG   (set by run.sh; same tag => same names; prints IDS, TIMINGS and SUMMARY)."""
import hashlib
import http.cookiejar
import io
import json
import os
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
import zlib

BASE = sys.argv[1].rstrip("/")
TAG = sys.argv[2]
EMAIL, PW = "admin@hercules.test", os.environ["BASELINE_PASSWORD"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


jar = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), NoRedirect)


def csrf():
    r = op.open(BASE + "/auth/get-csrf-token/", timeout=10)
    return json.load(r)["csrf_token"]


def req(method, path, data=None, form=None):
    h = {"Referer": BASE + "/", "Origin": BASE}
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    elif data is not None:
        body = json.dumps(data).encode()
        h["Content-Type"] = "application/json"
    for c in jar:
        if c.name == "csrftoken":
            h["X-CSRFToken"] = c.value
    q = urllib.request.Request(BASE + path, data=body, method=method, headers=h)
    try:
        r = op.open(q, timeout=10)
        code, b, loc = r.status, r.read(), r.headers.get("Location")
    except urllib.error.HTTPError as e:
        code, b, loc = e.code, e.read(), e.headers.get("Location")
    try:
        j = json.loads(b)
    except Exception:
        j = None
    return code, j, b, loc


def ok(step, code, expect):
    print(f"{step}: {code}")
    if code != expect:
        sys.exit(f"FAIL at {step}")


def png():
    def ch(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"".join(bytes([(x * 4) % 256, (y * 4) % 256, 128]) for x in range(64)) for y in range(64))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b"")


def png_pixels(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG image")
    pos, idat, width, height = 8, bytearray(), None, None
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind, chunk = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, color, *_ = struct.unpack(">IIBBBBB", chunk)
            if depth != 8 or color != 2:
                raise ValueError("unsupported PNG format")
        elif kind == b"IDAT":
            idat += chunk
        elif kind == b"IEND":
            break
    raw, stride, pixels, prev, pos = zlib.decompress(bytes(idat)), width * 3, bytearray(), bytearray(width * 3), 0
    for _ in range(height):
        filt = raw[pos]
        row = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        for i in range(stride):
            left, above, corner = row[i - 3] if i >= 3 else 0, prev[i], prev[i - 3] if i >= 3 else 0
            if filt == 1:
                predict = left
            elif filt == 2:
                predict = above
            elif filt == 3:
                predict = (left + above) >> 1
            elif filt == 4:
                p = left + above - corner
                pa, pb, pc = abs(p - left), abs(p - above), abs(p - corner)
                predict = left if pa <= pb and pa <= pc else above if pb <= pc else corner
            elif filt == 0:
                predict = 0
            else:
                raise ValueError("unsupported PNG filter")
            row[i] = (row[i] + predict) & 255
        pixels += row
        prev = row
    return bytes(pixels)


IMG = png()
IMG_SHA = hashlib.sha256(png_pixels(IMG)).hexdigest()
out = {"image_sha256": IMG_SHA}

timings = {}
started = last_step = time.monotonic()


def mark(step):
    global last_step
    now = time.monotonic()
    timings[step] = round((now - last_step) * 1000)
    last_step = now


# 1 instance admin
tok = csrf()
c, j, b, loc = req("POST", "/api/instances/admins/sign-up/", form=dict(
    email=EMAIL, password=PW, first_name="Hercules", last_name="Admin", company_name="W1",
    is_telemetry_enabled="false", csrfmiddlewaretoken=tok))
ok("admin sign-up", c, 302)
if urllib.parse.urlsplit(loc or "").path != "/god-mode/general/":
    sys.exit("FAIL at admin sign-up redirect")
mark("admin_signup")
# 2 sign in to the app
tok = csrf()
c, j, b, loc = req("POST", "/auth/sign-in/", form=dict(email=EMAIL, password=PW, csrfmiddlewaretoken=tok, next_path=""))
ok("sign-in", c, 302)
c, me, *_ = req("GET", "/api/users/me/")
ok("users/me", c, 200)
c, *_ = req("PATCH", "/api/users/me/onboard/", data={"is_onboarded": True})
ok("onboard", c, 200)
c, *_ = req("PATCH", "/api/users/me/profile/", data={"is_onboarded": True, "onboarding_step": {"profile_complete": True, "workspace_create": True, "workspace_invite": True, "workspace_join": True}, "role": "Engineer", "use_case": "w1"})
ok("profile", c, 200)

mark("sign_in")

slug = f"w1-{TAG}"
c, ws, *_ = req("POST", "/api/workspaces/", data={"name": f"W1 {TAG}", "slug": slug, "organization_size": "2-10"})
ok("workspace", c, 201)
mark("workspace")
c, pr, *_ = req("POST", f"/api/workspaces/{slug}/projects/", data={"name": f"Proj {TAG}", "identifier": "WONE", "network": 2})
ok("project", c, 201)
mark("project")
pid = pr["id"]
base_p = f"/api/workspaces/{slug}/projects/{pid}"
c, st, *_ = req("GET", f"{base_p}/states/")
ok("states", c, 200)
c, iss, *_ = req("POST", f"{base_p}/issues/", data={"name": f"Item {TAG}", "description_html": "<p>fixture item</p>"})
ok("work item", c, 201)
mark("work_item")
c, cm, *_ = req("POST", f"{base_p}/issues/{iss['id']}/comments/", data={"comment_html": f"<p>Comment {TAG}</p>"})
ok("comment", c, 201)
c, cms, *_ = req("GET", f"{base_p}/issues/{iss['id']}/comments/")
ok("comment list", c, 200)
out["comment_listed"] = any(f"Comment {TAG}" in (x.get("comment_html") or "") for x in (cms if isinstance(cms, list) else (cms or {}).get("results", [])))
if not out["comment_listed"]:
    sys.exit("FAIL at comment list")
mark("comment")
c, cy, *_ = req("POST", f"{base_p}/cycles/", data={"name": f"Cycle {TAG}", "start_date": "2026-12-28", "end_date": "2027-01-10", "project_id": pid})
ok("cycle", c, 201)
mark("cycle")
c, mo, *_ = req("POST", f"{base_p}/modules/", data={"name": f"Module {TAG}", "status": "backlog"})
ok("module", c, 201)
mark("module")
c, vw, *_ = req("POST", f"{base_p}/views/", data={"name": f"View {TAG}", "filters": {}, "display_filters": {"layout": "list"}, "display_properties": {}, "access": 1})
ok("view", c, 201)
mark("view")
c, pg, *_ = req("POST", f"{base_p}/pages/", data={"name": f"Page {TAG}", "description_html": "<p>page body</p>", "access": 0})
ok("page", c, 201)
mark("page")
page_id = pg["id"]

# image: presigned upload to object storage, then confirm, then embed in page
c, up, *_ = req("POST", f"/api/assets/v2/workspaces/{slug}/projects/{pid}/", data={"name": "fixture.png", "type": "image/png", "size": len(IMG), "entity_type": "PAGE_DESCRIPTION", "entity_identifier": page_id})
ok("asset presign", c, 200)
ud = up["upload_data"]
bnd = "----w1" + uuid.uuid4().hex
parts = b""
for k, v in ud["fields"].items():
    parts += f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
parts += f'--{bnd}\r\nContent-Disposition: form-data; name="file"; filename="fixture.png"\r\nContent-Type: image/png\r\n\r\n'.encode() + IMG + f"\r\n--{bnd}--\r\n".encode()
q = urllib.request.Request(ud["url"], data=parts, method="POST", headers={"Content-Type": f"multipart/form-data; boundary={bnd}"})
with urllib.request.urlopen(q, timeout=10) as response:
    ok("object upload", response.status, 204)
aid = up["asset_id"]
c, *_ = req("PATCH", f"/api/assets/v2/workspaces/{slug}/projects/{pid}/{aid}/", data={})
ok("asset confirm", c, 204)
html = f'<p>page body</p><image-component src="{aid}" width="64" height="64"></image-component>'
c, r2, b2, _ = req("PATCH", f"{base_p}/pages/{page_id}/", data={"description_html": html})
ok("page description patch", c, 200)
c, pg2, *_ = req("GET", f"{base_p}/pages/{page_id}/")
ok("page get", c, 200)
embedded = aid in (pg2.get("description_html") or "")
print("page html embeds asset id:", embedded)
# render: fetch the asset through the app route and compare bytes
c, _, body, loc = req("GET", f"/api/assets/v2/workspaces/{slug}/projects/{pid}/{aid}/")
ok("asset download redirect", c, 302)
with urllib.request.urlopen(urllib.parse.urljoin(BASE, loc), timeout=10) as response:
    ok("asset download", response.status, 200)
    out["image_roundtrip_sha256"] = hashlib.sha256(png_pixels(response.read())).hexdigest()
out["image_match"] = out["image_roundtrip_sha256"] == IMG_SHA
if not embedded or not out["image_match"]:
    sys.exit("FAIL at image round-trip")
mark("image")

# export
c, ex, bx, _ = req("POST", f"/api/workspaces/{slug}/export-issues/", data={"provider": "csv", "multiple": False, "project": [pid]})
ok("export request", c, 200)
url = None
for _ in range(30):
    time.sleep(2)
    c, lst, bl, _ = req("GET", f"/api/workspaces/{slug}/export-issues/?per_page=10&cursor=10:0:0")
    ok("export list", c, 200)
    rows = (lst or {}).get("results", [])
    if rows and rows[0].get("status") == "completed":
        url = rows[0].get("url")
        break
if not url:
    sys.exit("FAIL at export completion")
with urllib.request.urlopen(urllib.parse.urljoin(BASE, url), timeout=10) as response:
    ok("export download", response.status, 200)
    with zipfile.ZipFile(io.BytesIO(response.read())) as archive:
        out["export_has_item"] = any(f"Item {TAG}" in archive.read(name).decode() for name in archive.namelist())
if not out["export_has_item"]:
    sys.exit("FAIL at CSV contents")
mark("export")
timings["total"] = round((time.monotonic() - started) * 1000)
out.update(slug=slug, counts=dict(item=bool(iss), cycle=bool(cy), module=bool(mo), view=bool(vw), page=bool(pg), page_embeds_image=embedded))
out["ids"]=dict(workspace=slug, project=pid, page=page_id, asset=aid)
print("IDS", json.dumps(out.pop("ids")))
print("TIMINGS", json.dumps(timings, sort_keys=True))
print("SUMMARY", json.dumps(out, sort_keys=True))
