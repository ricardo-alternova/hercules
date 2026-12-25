#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""W2 synthetic populated fixture for hercules-fixture (stdlib only).
Run through fixture.sh STATE seed TAG; it supplies SEED_PASSWORD. Any other BASE_URL is refused.
Same TAG gives the same names and counts; a rerun creates nothing. CREATED counts writes made this run; SEEN counts get-by-name hits left unchanged."""
import http.cookiejar
import json
import os
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib

BASE, TAG = sys.argv[1].rstrip("/"), sys.argv[2]
if BASE != "http://localhost:8288":
    sys.exit("error: run seed.py through fixture.sh against the loopback fixture")
PW = os.environ["SEED_PASSWORD"]
DOMAIN = "hercules.test"
created, seen = [], []


def pause(seconds):
    time.sleep(seconds)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar), NoRedirect)

    def req(self, method, path, data=None, form=None, headers=None):
        h = {"Referer": BASE + "/", "Origin": BASE, **(headers or {})}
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
        q = urllib.request.Request(BASE + path, data=body, method=method, headers=h)
        try:
            r = self.op.open(q, timeout=20)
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
            sys.exit(f"FAIL {method} {path}: HTTP {code} {str(j)[:300]}")
        return j


def rows(j):
    if isinstance(j, list):
        return j
    if isinstance(j, dict):
        r = j.get("results")
        if isinstance(r, list):
            return r
        if isinstance(r, dict):  # grouped issue lists
            return [x for g in r.values() for x in (g.get("results", []) if isinstance(g, dict) else g)]
    return []


def ensure(client, label, list_path, payload, key="name", create_path=None, extra_lists=()):
    """Get-by-key across list_path (and archived lists); create only when absent."""
    for path in (list_path, *extra_lists):
        hit = next((x for x in rows(client.ok("GET", path)) if x.get(key) == payload[key]), None)
        if hit:
            seen.append(label)
            return hit
    j = client.ok("POST", create_path or list_path, payload)
    created.append(label)
    return j


def sign_in(email, admin_signup=False):
    c = Client()
    code, _, loc = c.req("POST", "/auth/sign-in/", form={"email": email, "password": PW, "next_path": ""})
    if code == 302 and "error_code" not in loc:
        return c, False
    if admin_signup:
        code, _, loc = c.req("POST", "/api/instances/admins/sign-up/", form={
            "email": email, "password": PW, "first_name": "Seed", "last_name": "Admin",
            "company_name": "Hercules", "is_telemetry_enabled": "false"})
        if code != 302 or "error_code" in loc:
            sys.exit(f"FAIL admin sign-up: {code} {loc}")
        code, _, loc = c.req("POST", "/auth/sign-in/", form={"email": email, "password": PW, "next_path": ""})
    else:
        code, _, loc = c.req("POST", "/auth/sign-up/", form={"email": email, "password": PW})
    if code != 302 or "error_code" in loc:
        sys.exit(f"FAIL sign-in {email}: {code} {loc}")
    c.ok("PATCH", "/api/users/me/onboard/", {"is_onboarded": True})
    c.ok("PATCH", "/api/users/me/profile/", {"is_onboarded": True, "onboarding_step": {
        "profile_complete": True, "workspace_create": True, "workspace_invite": True, "workspace_join": True}})
    created.append(f"user {email}")
    return c, True


def png(w, seed):
    def ch(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"".join(bytes([(x * seed) % 256, (y * 5) % 256, 64]) for x in range(w)) for y in range(w))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, w, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b"")


def upload(client, presign_path, meta, data, ctype, confirm_path):
    up = client.ok("POST", presign_path, {**meta, "type": ctype, "size": len(data)}, expect=(200, 201))
    ud, bnd = up["upload_data"], "----seed" + uuid.uuid4().hex
    parts = b"".join(f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in ud["fields"].items())
    parts += f'--{bnd}\r\nContent-Disposition: form-data; name="file"; filename="{meta["name"]}"\r\nContent-Type: {ctype}\r\n\r\n'.encode() + data + f"\r\n--{bnd}--\r\n".encode()
    q = urllib.request.Request(ud["url"], data=parts, method="POST", headers={"Content-Type": f"multipart/form-data; boundary={bnd}"})
    with urllib.request.urlopen(q, timeout=20) as r:
        if r.status != 204:
            sys.exit(f"FAIL object upload {meta['name']}: {r.status}")
    client.ok("PATCH", confirm_path.format(asset=up["asset_id"]), {})
    created.append(f"asset {meta['name']}")
    return up["asset_id"]


# ---- dataset ---------------------------------------------------------------
U = {k: f"{k}.{TAG}@{DOMAIN}" for k in ("owner", "admin", "member", "viewer", "guest")}
WORKSPACES = {
    f"{TAG}-north": {"name": f"North {TAG}", "roles": {"admin": 20, "member": 15, "viewer": 15, "guest": 5},
                     "pending": [(f"pending.{TAG}@{DOMAIN}", 15), (f"pending-guest.{TAG}@{DOMAIN}", 5)]},
    f"{TAG}-south": {"name": f"South {TAG}", "roles": {"member": 20, "guest": 15}, "pending": []},
}
# project: (workspace, identifier, network, project roles, features)
PROJECTS = {
    "Atlas": (f"{TAG}-north", "ATL", 2, {"admin": 20, "member": 15, "viewer": 5, "guest": 5}, {"intake", "deploy", "estimate"}),
    "Borealis": (f"{TAG}-north", "BOR", 0, {"admin": 20, "viewer": 15, "guest": 5}, {"estimate"}),
    "Cinder": (f"{TAG}-north", "CIN", 2, {"member": 20}, {"estimate"}),
    "Delta": (f"{TAG}-south", "DEL", 2, {"member": 20, "guest": 5}, {"estimate"}),
}

t0 = time.monotonic()
owner, _ = sign_in(U["owner"], admin_signup=True)
users = {"owner": owner}

for slug, ws in WORKSPACES.items():
    code, _, _ = owner.req("GET", f"/api/workspaces/{slug}/")
    if code != 200:
        owner.ok("POST", "/api/workspaces/", {"name": ws["name"], "slug": slug, "organization_size": "2-10"})
        created.append(f"workspace {slug}")
    deadline = time.monotonic() + 60
    while not rows(owner.ok("GET", f"/api/workspaces/{slug}/projects/")):
        if time.monotonic() >= deadline:
            sys.exit(f"FAIL workspace {slug}: onboarding project not created within 60 s")
        pause(1)
    members = {m["member"]["email"] for m in rows(owner.ok("GET", f"/api/workspaces/{slug}/members/"))}
    invites = rows(owner.ok("GET", f"/api/workspaces/{slug}/invitations/"))
    for who, role in list(ws["roles"].items()) + [(e, r) for e, r in ws["pending"]]:
        email = U.get(who, who)
        if email in members:
            continue
        inv = next((i for i in invites if i.get("email") == email), None)
        if not inv:
            owner.ok("POST", f"/api/workspaces/{slug}/invitations/", {"emails": [{"email": email, "role": role}]})
            created.append(f"invite {slug} {email}")
            invites = rows(owner.ok("GET", f"/api/workspaces/{slug}/invitations/"))
            inv = next(i for i in invites if i.get("email") == email)
        if who in U:
            if who not in users:
                users[who], _ = sign_in(email)
            users[who].ok("POST", f"/api/workspaces/{slug}/invitations/{inv['id']}/join/", {"token": inv["token"], "accepted": True})
            created.append(f"join {slug} {who}")
for who in U:
    if who not in users:
        users[who], _ = sign_in(U[who])
ids = {who: users[who].ok("GET", "/api/users/me/")["id"] for who in U}

P = {}
for name, (slug, ident, network, roles, feats) in PROJECTS.items():
    proj = ensure(owner, f"project {ident}", f"/api/workspaces/{slug}/projects/", {"name": name, "identifier": ident, "network": network})
    pid = proj["id"]
    bp = f"/api/workspaces/{slug}/projects/{pid}"
    P[name] = (slug, pid, bp)
    pm = rows(owner.ok("GET", f"{bp}/members/"))
    have = {(x["member"]["id"] if isinstance(x.get("member"), dict) else x.get("member")): x.get("role") for x in pm}
    for who, role in roles.items():
        if have.get(ids[who]) != role:
            owner.ok("POST", f"{bp}/members/", {"members": [{"member_id": ids[who], "role": role}]})
            created.append(f"project member {ident} {who}")
    if "intake" in feats and not proj.get("inbox_view"):
        owner.ok("PATCH", f"{bp}/", {"inbox_view": True})
        created.append(f"intake {ident}")

# states, labels, estimates per project
S = {}
for name, (slug, pid, bp) in P.items():
    ensure(owner, f"state {name} review", f"{bp}/states/", {"name": "In Review", "color": "#00aaff", "group": "started"})
    S[name] = {s["group"] + ":" + s["name"]: s["id"] for s in rows(owner.ok("GET", f"{bp}/states/"))}
    parent = ensure(owner, f"label {name} area", f"{bp}/issue-labels/", {"name": "area", "color": "#888888"})
    for lab, color in (("bug", "#ff0000"), ("feature", "#00aa00")):
        ensure(owner, f"label {name} {lab}", f"{bp}/issue-labels/", {"name": lab, "color": color, "parent": parent["id"]})
    if "estimate" in PROJECTS[name][4]:
        if not any(e.get("name") == "Points" for e in rows(owner.ok("GET", f"{bp}/estimates/"))):
            owner.ok("POST", f"{bp}/estimates/", {"estimate": {"name": "Points", "type": "points", "last_used": True},
                                                 "estimate_points": [{"key": i, "value": v} for i, v in enumerate(("1", "2", "3", "5", "8"), 1)]})
            created.append(f"estimate {name}")

# work items
def state(name, group):
    return next(v for k, v in S[name].items() if k.startswith(group + ":"))


ITEMS = {"Atlas": 12, "Borealis": 6, "Cinder": 3, "Delta": 4}
I = {}
for name, n in ITEMS.items():
    slug, pid, bp = P[name]
    labels = {x["name"]: x["id"] for x in rows(owner.ok("GET", f"{bp}/issue-labels/"))}
    lists = (f"{bp}/issues/?per_page=500", f"{bp}/archived-issues/?per_page=500")
    for k in range(1, n + 1):
        payload = {"name": f"{name} item {k:02d}", "description_html": f"<p>{name} work item {k} <strong>bold</strong></p><ul><li>one</li><li>two</li></ul>",
                   "priority": ("urgent", "high", "medium", "low", "none")[k % 5], "state_id": state(name, ("backlog", "unstarted", "started")[k % 3]),
                   "label_ids": [labels["bug" if k % 2 else "feature"]], "assignee_ids": [ids["member"]] if name in ("Atlas", "Cinder") and k % 2 else []}
        if k in (2, 3) and f"{name}:1" in I:
            payload["parent_id"] = I[f"{name}:1"]
        I[f"{name}:{k}"] = ensure(owner, f"item {name} {k}", lists[0], payload, create_path=f"{bp}/issues/", extra_lists=lists[1:])["id"]

# Every probed project carries the objects the matrix probes: comments, links,
# modules and cycles with items, attachments and pages (rich, private, archived).
for name in ("Atlas", "Borealis", "Cinder", "Delta"):
    slug, pid, bp = P[name]
    first = I[f"{name}:1"]
    fourth = I.get(f"{name}:4", first)
    comment_plan = [("owner", "First comment")]
    if name == "Atlas":
        comment_plan.append(("member", "Reply from member"))
    for who, text in comment_plan:
        cl = rows(users[who].ok("GET", f"{bp}/issues/{first}/comments/"))
        if not any(text in (c.get("comment_html") or "") for c in cl):
            html = f'<p>{text} <mention-component entity_identifier="{ids["admin"]}" entity_name="user_mention"></mention-component></p>'
            if name != "Atlas":
                html = f"<p>{text}</p>"
            users[who].ok("POST", f"{bp}/issues/{first}/comments/", {"comment_html": html})
            created.append(f"comment {name} {text}")
        cl = rows(users[who].ok("GET", f"{bp}/issues/{first}/comments/"))
        body = next((c.get("comment_html") or "" for c in cl if text in (c.get("comment_html") or "")), "")
        if text not in body or (name == "Atlas" and ("mention-component" not in body or ids["admin"] not in body)):
            sys.exit(f"FAIL comment {name} {text}: mention missing")
    ensure(owner, f"link {name}", f"{bp}/issues/{first}/issue-links/", {"title": "Spec", "url": "https://docs.hercules.test/spec"}, key="title")
    if name == "Atlas":
        if not rows(owner.ok("GET", f"{bp}/issues/{first}/reactions/")):
            owner.ok("POST", f"{bp}/issues/{first}/reactions/", {"reaction": "128077"})
            created.append("reaction")
        rel = owner.ok("GET", f"{bp}/issues/{first}/issue-relation/")
        a4, a5, a6 = (I[f"Atlas:{k}"] for k in (4, 5, 6))
        created_relations = False
        if a4 not in {x["id"] for x in rel.get("blocked_by", [])}:
            owner.ok("POST", f"{bp}/issues/{first}/issue-relation/", {"relation_type": "blocked_by", "issues": [a4]})
            created_relations = True
        if a5 not in {x["id"] for x in rel.get("relates_to", [])}:
            owner.ok("POST", f"{bp}/issues/{first}/issue-relation/", {"relation_type": "relates_to", "issues": [a5]})
            created_relations = True
        rel = owner.ok("GET", f"{bp}/issues/{a6}/issue-relation/")
        if a5 not in {x["id"] for x in rel.get("duplicate", [])}:
            owner.ok("POST", f"{bp}/issues/{a6}/issue-relation/", {"relation_type": "duplicate", "issues": [a5]})
            created_relations = True
        if created_relations:
            created.append("relations")
        if owner.ok("GET", f"{bp}/issues/{first}/")["priority"] != "urgent":
            owner.ok("PATCH", f"{bp}/issues/{first}/", {"priority": "urgent", "state_id": state("Atlas", "started")})
            created.append("history")
    mod = ensure(owner, f"module {name}", f"{bp}/modules/", {"name": "Launch", "status": "in-progress"})
    if name == "Atlas":
        ensure(owner, "module2", f"{bp}/modules/", {"name": "Hardening", "status": "planned"})
        ensure(owner, "module link", f"{bp}/modules/{mod['id']}/module-links/", {"title": "Plan", "url": "https://docs.hercules.test/plan"}, key="title")
    if mod["id"] not in (owner.ok("GET", f"{bp}/issues/{first}/").get("module_ids") or []):
        owner.ok("POST", f"{bp}/issues/{first}/modules/", {"modules": [mod["id"]]})
        created.append(f"module item {name}")
    cyc = ensure(owner, f"cycle {name}", f"{bp}/cycles/", {"name": "Sprint 1", "start_date": "2026-12-28", "end_date": "2027-01-10", "project_id": pid})
    if name == "Atlas":
        ensure(owner, "cycle2", f"{bp}/cycles/", {"name": "Sprint 2", "start_date": "2027-01-11", "end_date": "2027-01-24", "project_id": pid})
    if not rows(owner.ok("GET", f"{bp}/cycles/{cyc['id']}/cycle-issues/")):
        owner.ok("POST", f"{bp}/cycles/{cyc['id']}/cycle-issues/", {"issues": [first, fourth]})
        created.append(f"cycle issues {name}")
    ensure(owner, f"view {name}", f"{bp}/views/", {"name": "Urgent items", "filters": {"priority": ["urgent"]}, "display_filters": {"layout": "list"}, "display_properties": {}, "access": 1})
    if not rows(owner.ok("GET", f"{bp}/issues/{first}/issue-attachments/")):
        upload(owner, f"/api/assets/v2/workspaces/{slug}/projects/{pid}/issues/{first}/attachments/", {"name": "spec.pdf"},
               b"%PDF-1.4\nsynthetic attachment\n%%EOF\n", "application/pdf",
               f"/api/assets/v2/workspaces/{slug}/projects/{pid}/issues/{first}/attachments/{{asset}}/")
    last = I[f"{name}:{ITEMS[name]}"]
    if last not in {x["id"] for x in rows(owner.ok("GET", f"{bp}/archived-issues/?per_page=500"))}:
        owner.ok("PATCH", f"{bp}/issues/{last}/", {"state_id": state(name, "completed")})
        owner.ok("POST", f"{bp}/issues/{last}/archive/")
        created.append(f"archive item {name}")
    pages = (f"{bp}/pages/", f"{bp}/pages/?type=archived")
    rich = ensure(owner, f"page rich {name}", pages[0], {"name": "Handbook", "description_html": f"<h1>{name} Handbook</h1><p>start</p>", "access": 0}, extra_lists=pages[1:])
    ensure(owner, f"page private {name}", pages[0], {"name": "Private notes", "description_html": "<p>private</p>", "access": 1}, extra_lists=pages[1:])
    arch = ensure(owner, f"page archived {name}", pages[0], {"name": "Old plan", "description_html": "<p>old</p>", "access": 0}, extra_lists=pages[1:])
    if not arch.get("archived_at"):
        owner.ok("POST", f"{bp}/pages/{arch['id']}/archive/")
        created.append(f"page archive {name}")
    aid = None
    if "image-component" not in (owner.ok("GET", f"{bp}/pages/{rich['id']}/").get("description_html") or ""):
        img = png(32, 3)
        aid = upload(owner, f"/api/assets/v2/workspaces/{slug}/projects/{pid}/", {"name": "diagram.png", "entity_type": "PAGE_DESCRIPTION", "entity_identifier": rich["id"]},
                     img, "image/png", f"/api/assets/v2/workspaces/{slug}/projects/{pid}/{{asset}}/")
        html = (f"<h1>{name} Handbook</h1><h2>Goals</h2><p>Plain <strong>bold</strong> <em>italic</em> <code>code</code></p>"
                "<ul><li>alpha</li><li>beta</li></ul><ol><li>first</li></ol><blockquote><p>quote</p></blockquote>"
                f'<p><mention-component entity_identifier="{ids["member"]}" entity_name="user_mention"></mention-component></p>'
                f'<image-component src="{aid}" width="32" height="32"></image-component>')
        owner.ok("PATCH", f"{bp}/pages/{rich['id']}/", {"description_html": html})
        created.append(f"page rich body {name}")
    page_html = owner.ok("GET", f"{bp}/pages/{rich['id']}/").get("description_html") or ""
    if ("image-component" not in page_html or "mention-component" not in page_html
            or ids["member"] not in page_html or (aid is not None and aid not in page_html)):
        sys.exit(f"FAIL page Handbook {name}: image-component or mention missing")
    if name == "Atlas":
        atlas_mod, atlas_cycle, atlas_rich = mod, cyc, rich

slug, pid, bp = P["Atlas"]
mod, cyc, rich = atlas_mod, atlas_cycle, atlas_rich
a1, a5 = I["Atlas:1"], I["Atlas:5"]
ensure(owner, "workspace view", f"/api/workspaces/{slug}/views/", {"name": "All open", "filters": {}, "display_filters": {"layout": "spreadsheet"}, "display_properties": {}, "access": 1})

# intake: one request per status; a rerun repairs an existing request left with other fields
def intake_matches(row, name):
    for key in ("issue_detail", "issue"):
        value = row.get(key)
        if isinstance(value, dict) and value.get("name") == name:
            return True
    return row.get("name") == name


def issue_identifier(row):
    issue = row.get("issue")
    if isinstance(issue, dict) and issue.get("id"):
        return issue["id"]
    if isinstance(issue, str) and issue:
        return issue
    if row.get("issue_id"):
        return row["issue_id"]
    detail = row.get("issue_detail")
    if isinstance(detail, dict) and detail.get("id"):
        return detail["id"]
    return row["id"]


STATUSES = {"pending": -2, "rejected": -1, "snoozed": 0, "accepted": 1, "duplicate": 2}
ii = rows(owner.ok("GET", f"{bp}/intake-issues/?status=-2,-1,0,1,2&per_page=100"))
for label, st in STATUSES.items():
    nm = f"Intake {label}"
    hit = next((x for x in ii if intake_matches(x, nm)), None)
    if hit is None:
        r = owner.ok("POST", f"{bp}/intake-issues/", {"issue": {"name": nm, "description_html": f"<p>{label} request</p>"}})
        hit = {"id": issue_identifier(r), "status": -2}
        created.append(f"intake {label}")
    iid = issue_identifier(hit)
    patch = {"status": st}
    needs = hit.get("status") != st
    if st == 0:
        patch["snoozed_till"] = "2030-01-01T00:00:00Z"
        needs = needs or not str(hit.get("snoozed_till") or "").startswith("2030-01-01T00:00:00")
    elif hit.get("snoozed_till"):
        patch["snoozed_till"] = None
        needs = True
    if st == 2:
        patch["duplicate_to"] = a5
        needs = needs or hit.get("duplicate_to") != a5
    elif hit.get("duplicate_to"):
        patch["duplicate_to"] = None
        needs = True
    if needs:
        owner.ok("PATCH", f"{bp}/intake-issues/{iid}/", patch)
        if hit.get("status") is not None and not any(c.startswith(f"intake {label}") for c in created):
            created.append(f"intake repair {label}")
    hit.update(patch)

# publishing (decision D): deploy board with intake
intake_rows = rows(owner.ok("GET", f"{bp}/intakes/"))
intake_id = intake_rows[0].get("id") if intake_rows and isinstance(intake_rows[0], dict) else None
if not (owner.ok("GET", f"{bp}/project-deploy-boards/") or {}).get("anchor"):
    owner.ok("POST", f"{bp}/project-deploy-boards/", {"is_comments_enabled": True, "is_reactions_enabled": True, "intake": intake_id})
    created.append("deploy board")

# workspace-level objects
for slug in WORKSPACES:
    ensure(owner, f"analytic view {slug}", f"/api/workspaces/{slug}/analytic-view/", {"name": "Analytics overview", "description": "", "query_dict": {"x_axis": "priority", "y_axis": "issue_count"}})
    ensure(owner, f"sticky {slug}", f"/api/workspaces/{slug}/stickies/", {"name": f"Sticky {slug}", "description_html": "<p>note</p>", "color": "#ffe08a"})
    pid0 = next(v[1] for v in P.values() if v[0] == slug)
    ensure(owner, f"draft {slug}", f"/api/workspaces/{slug}/draft-issues/", {"name": f"Draft {slug}", "description_html": "<p>draft</p>", "project_id": pid0})
    ensure(owner, f"webhook {slug}", f"/api/workspaces/{slug}/webhooks/", {"url": f"https://hooks.{DOMAIN}/{slug}", "project": True, "issue": True, "issue_comment": True, "cycle": True, "module": True}, key="url")
favs = rows(owner.ok("GET", f"/api/workspaces/{P['Atlas'][0]}/user-favorites/"))
for etype, eid, nm in (("project", pid, "Atlas"), ("issue", a1, "Atlas item 01"), ("cycle", cyc["id"], "Sprint 1"), ("module", mod["id"], "Launch"), ("page", rich["id"], "Handbook")):
    if not any(f.get("entity_identifier") == eid for f in favs):
        owner.ok("POST", f"/api/workspaces/{P['Atlas'][0]}/user-favorites/", {"entity_type": etype, "entity_identifier": eid, "name": nm, "project_id": pid})
        created.append(f"favorite {etype}")
for who in ("owner", "member"):
    toks = rows(users[who].ok("GET", "/api/users/api-tokens/"))
    if not any(t.get("label") == f"seed-{who}" for t in toks):
        users[who].ok("POST", "/api/users/api-tokens/", {"label": f"seed-{who}"})
        created.append(f"api token {who}")

# notifications are produced by the worker from the member assignments and mentions; wait until they exist
for _ in range(30):
    n = rows(users["member"].ok("GET", f"/api/workspaces/{P['Atlas'][0]}/users/notifications/?type=assigned"))
    if len(n) == 20:
        break
    pause(2)
print(f"notifications(member,assigned): {len(n)} (expected 20)")
if len(n) != 20:
    sys.exit(f"FAIL notifications(member,assigned) {len(n)}, expected 20: expected count not reached; worker may be down (docker compose -p hercules-fixture logs worker)")
print("CREATED", len(created), json.dumps(created))
print("SEEN", len(seen))
print(f"SEED_SECONDS {time.monotonic() - t0:.1f}")
