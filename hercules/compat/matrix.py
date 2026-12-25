#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Record or compare the compatibility matrix on a copy created by compat.sh."""
import http.cookiejar
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request


OUTCOME = r"(?:[0-9]{3,4}(?: n=[0-9]+| (?:kept|stripped))?|absent|not-created|none|missing|failed)"
PROBE = r"[RSW] [a-zA-Z0-9_.-]+ [a-zA-Z0-9_:-]+"
ROW = re.compile(rf"({PROBE}) ({OUTCOME})")


class MissingTarget(ValueError):
    """A seeded target the probe needs is absent from the target dataset."""


def require_target(project, kind, value):
    if value is None:
        raise MissingTarget(f"missing seeded target {project}.{kind}; reseed the fixture")
    return value


def target(fixture, project, kind, value):
    if value is None and fixture:
        return require_target(project, kind, value)
    return value


def outcomes(path):
    result = {}
    path = Path(path)
    for number, line in enumerate(path.read_text().splitlines(), 1):
        match = ROW.fullmatch(line)
        if not match or match[1] in result:
            raise ValueError(f"{path.name}: line {number}: invalid or duplicate matrix line")
        result[match[1]] = match[2]
    if not result:
        raise ValueError(f"{path.name}: empty matrix")
    return result


def compare(expected_path, actual_path, deltas_path):
    expected, actual = outcomes(expected_path), outcomes(actual_path)
    deltas = set()
    name = Path(deltas_path).name
    for number, line in enumerate(Path(deltas_path).read_text().splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        change, comment, reason = line.partition(" # ")
        if change.startswith("beat "):
            continue
        if not comment or not reason.strip() or change in deltas or not re.fullmatch(
            rf"{PROBE} {OUTCOME} -> {OUTCOME}", change
        ):
            raise ValueError(f"{name}: line {number}: expected '<probe> <outcome> -> <outcome> # <Task>, ruling <n>'")
        deltas.add(change)
    failed = False
    observed = set()
    for probe in sorted(expected.keys() | actual.keys()):
        old, new = expected.get(probe, "missing"), actual.get(probe, "missing")
        if old == new:
            continue
        change = f"{probe} {old} -> {new}"
        observed.add(change)
        if change in deltas:
            print(f"DELTA {change}")
        else:
            print(f"NEW {change}")
            failed = True
    for unused in sorted(deltas - observed):
        print(f"UNUSED {unused}")
        failed = True
    print(f"SI-1 {'FAIL' if failed else 'PASS'} ({len(expected)} lines compared, {len(deltas)} listed deltas)")
    if failed:
        print("NEW: fix the regression or list it in deltas.txt with a ruling; UNUSED: remove the line from deltas.txt")
    return int(failed)


def rows(j):
    if isinstance(j, list):
        return j
    if isinstance(j, dict):
        r = j.get("results")
        if isinstance(r, list):
            return r
        if isinstance(r, dict):
            return [x for g in r.values() for x in (g.get("results", []) if isinstance(g, dict) else g)]
    return None


def run(base, targets_path, out):
    if base != "http://localhost:8488":
        raise ValueError("matrix requires the compat.sh loopback stack at http://localhost:8488")
    targets = json.loads(Path(targets_path).read_text())
    NORTH, SOUTH = targets["workspaces"]
    PROJECTS = targets["projects"]
    WHO = ("owner", "admin", "member", "viewer", "guest")
    PW = os.environ[targets["password_variable"]]
    DOMAIN = "hercules.test"
    lines = []

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None


    class Client:
        def __init__(self, key=None):
            self.key, self.jar = key, http.cookiejar.CookieJar()
            self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar), NoRedirect)

        def req(self, method, path, data=None, form=None):
            h = {"Referer": base + "/", "Origin": base}
            if self.key:
                h["X-Api-Key"] = self.key
            body = None
            if form is not None:
                r = self.op.open(base + "/auth/get-csrf-token/", timeout=10)
                form = {**form, "csrfmiddlewaretoken": json.load(r)["csrf_token"]}
                body, h["Content-Type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
            elif data is not None:
                body, h["Content-Type"] = json.dumps(data).encode(), "application/json"
            for c in self.jar:
                if c.name == "csrftoken":
                    h["X-CSRFToken"] = c.value
            q = urllib.request.Request(base + path, data=body, method=method, headers=h)
            try:
                r = self.op.open(q, timeout=30)
                code, b, loc = r.status, r.read(), r.headers.get("Location") or ""
            except urllib.error.HTTPError as e:
                code, b, loc = e.code, e.read(), e.headers.get("Location") or ""
            try:
                j = json.loads(b)
            except ValueError:
                j = None
            return code, j, loc


    def sign_in(who):
        c = Client()
        code, _, loc = c.req("POST", "/auth/sign-in/", form={"email": targets["principals"][who], "password": PW, "next_path": ""})
        return c, code, loc


    def record(phase, probe, principal, code, j=None):
        n = rows(j) if code == 200 else None
        lines.append(f"{phase} {probe} {principal} {code}" + (f" n={len(n)}" if n is not None else ""))


    # ---- resolve names to ids with the owner session (ids never reach the output) ----
    owner, code, loc = sign_in("owner")
    assert code == 302 and "error_code" not in loc

    def get(path):
        code, j, _ = owner.req("GET", path)
        assert code == 200, (path, code)
        return j

    def lookup(path):
        code, j, _ = owner.req("GET", path)
        return code, j

    projects = {}
    for slug in (NORTH, SOUTH):
        projects[slug] = {p["identifier"]: p["id"] for p in rows(get(f"/api/workspaces/{slug}/projects/"))}

    def target_id(records, name, *, private=False):
        if name is not None:
            return next((record["id"] for record in records if record["name"] == name), None)
        ordered = sorted(records, key=lambda record: (record.get("sequence_id") or 0, record["name"]))
        return next((record["id"] for record in ordered if (record.get("access") == 1) == private), None)

    fixture = any(project.get("fixture_name") for project in PROJECTS.values())
    analytic_ids, analytic_failure = {}, {}
    for slug in (NORTH, SOUTH):
        code, data = lookup(f"/api/workspaces/{slug}/analytic-view/")
        if code == 200:
            view = target_id(rows(data), "Analytics overview" if fixture else None)
            analytic_ids[slug] = target(fixture, slug, "analytic-view", view)
        else:
            analytic_failure[slug] = code

    X = {}
    for ident in ("ATL", "BOR", "CIN", "DEL"):
        project = PROJECTS[ident]
        slug = project["workspace"]
        pid = projects[slug][project["identifier"]]
        bp = f"/api/workspaces/{slug}/projects/{pid}"
        name = project.get("fixture_name")
        pages = rows(get(f"{bp}/pages/"))
        item = target(fixture, ident, "item", target_id(rows(get(f"{bp}/issues/?per_page=500")), f"{name} item 01" if name else None))
        cycle = target(fixture, ident, "cycle", target_id(rows(get(f"{bp}/cycles/")), "Sprint 1" if name else None))
        module = target(fixture, ident, "module", target_id(rows(get(f"{bp}/modules/")), "Launch" if name else None))
        page = target(fixture, ident, "page", target_id(pages, "Handbook" if name else None))
        private = target(fixture, ident, "page-private", target_id(pages, "Private notes" if name else None, private=True))
        att = rows(get(f"{bp}/issues/{item}/issue-attachments/")) if item else []
        asset = target(fixture, ident, "asset", att[0]["id"] if att else None)
        comments = rows(get(f"{bp}/issues/{item}/comments/")) if item else []
        comment = target(fixture, ident, "comment", comments[0]["id"] if comments else None)
        estimates = rows(get(f"{bp}/estimates/"))
        estimate = target(fixture, ident, "estimate", estimates[0]["id"] if estimates else None)
        states = rows(get(f"{bp}/states/"))
        completed = target(fixture, ident, "state", next((row["id"] for row in states if row["group"] == "completed"), None))
        X[ident] = {
            "slug": slug, "pid": pid, "bp": bp, "item": item, "cycle": cycle, "module": module,
            "page": page, "private": private, "asset": asset, "comment": comment,
            "estimate": estimate, "completed": completed,
        }

    # ---- principals: sessions and API keys (keys are created on the disposable copy) ----
    sessions = {"anon": Client()}
    keys = {}
    for who in WHO:
        c, code, loc = sign_in(who) if who != "owner" else (owner, 302, "")
        assert code == 302 and "error_code" not in loc
        sessions[who] = c
        code, j, _ = c.req("POST", "/api/users/api-tokens/", {"label": f"compat-{who}"})
        assert code == 201, (who, code, j)
        keys[who] = Client(key=j["token"])
    keys["bogus"] = Client(key="plane_api_" + "0" * 32)
    _, _, loc = Client().req("POST", "/auth/sign-in/", form={"email": targets["principals"]["pending"], "password": PW, "next_path": ""})
    lines.append("R auth.sign-in pending " + (urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query).get("error_code", ["none"])[0]))

    def project_reads(ident):
        x = X[ident]
        bp, it = x["bp"], x["item"]
        def dep(value, path):
            return path if value is not None else "absent"
        r = [("issues", f"{bp}/issues/?per_page=500"), ("issue", dep(it, f"{bp}/issues/{it}/")),
             ("comments", dep(it, f"{bp}/issues/{it}/comments/")), ("links", dep(it, f"{bp}/issues/{it}/issue-links/")),
             ("relations", dep(it, f"{bp}/issues/{it}/issue-relation/")), ("sub-issues", dep(it, f"{bp}/issues/{it}/sub-issues/")),
             ("attachments", dep(it, f"{bp}/issues/{it}/issue-attachments/")), ("history", dep(it, f"{bp}/issues/{it}/history/")),
             ("archived-issues", f"{bp}/archived-issues/"), ("modules", f"{bp}/modules/"), ("cycles", f"{bp}/cycles/"),
             ("views", f"{bp}/views/"), ("states", f"{bp}/states/"), ("labels", f"{bp}/issue-labels/"),
             ("estimates", f"{bp}/estimates/"), ("members", f"{bp}/members/"), ("pages", f"{bp}/pages/"),
             ("intake", f"{bp}/intake-issues/?status=-2,-1,0,1,2"), ("deploy-board", f"{bp}/project-deploy-boards/"),
             ("cycle-issues", dep(x["cycle"], f"{bp}/cycles/{x['cycle']}/cycle-issues/")),
             ("module-issues", dep(x["module"], f"{bp}/modules/{x['module']}/issues/")),
             ("page", dep(x["page"], f"{bp}/pages/{x['page']}/")), ("page-private", dep(x["private"], f"{bp}/pages/{x['private']}/")),
             ("asset", dep(x["asset"], f"/api/assets/v2/workspaces/{x['slug']}/projects/{x['pid']}/issues/{it}/attachments/{x['asset']}/") if it else "absent"),
             ("advance-analytics", f"/api/workspaces/{x['slug']}/projects/{x['pid']}/advance-analytics/"),
             ("advance-analytics-stats", f"/api/workspaces/{x['slug']}/projects/{x['pid']}/advance-analytics-stats/?type=work-items"),
             ("advance-analytics-charts", f"/api/workspaces/{x['slug']}/projects/{x['pid']}/advance-analytics-charts/?type=work-items")]
        return [(f"{ident}.{k}", p) for k, p in r]

    def v1_reads(ident):
        x = X[ident]; bp = f"/api/v1/workspaces/{x['slug']}/projects/{x['pid']}"
        comments = f"{bp}/issues/{x['item']}/comments/" if x["item"] is not None else "absent"
        return [(f"{ident}.v1.project", f"{bp}/"), (f"{ident}.v1.issues", f"{bp}/issues/"),
                (f"{ident}.v1.comments", comments)]

    def ws_reads(slug, tag):
        w = f"/api/workspaces/{slug}"
        reads = [(f"{tag}.{k}", f"{w}/{p}") for k, p in (
            ("workspace", ""), ("projects", "projects/"), ("members", "members/"), ("invitations", "invitations/"),
            ("views", "views/"), ("favorites", "user-favorites/"), ("drafts", "draft-issues/"),
            ("notifications", "users/notifications/"), ("webhooks", "webhooks/"), ("exports", "export-issues/?per_page=100&cursor=100:0:0"),
            ("search", "search/?search=item"), ("stickies", "stickies/"))]
        aid = analytic_ids.get(slug)
        if aid is not None:
            detail, saved = f"{w}/analytic-view/{aid}/", f"{w}/saved-analytic-view/{aid}/"
        elif slug in analytic_ids:
            detail = saved = "absent"
        else:
            detail = saved = analytic_failure.get(slug, "failed")
        reads += [
            (f"{tag}.analytics", f"{w}/analytics/?x_axis=priority&y_axis=issue_count"),
            (f"{tag}.analytic-views", f"{w}/analytic-view/"),
            (f"{tag}.analytic-view", detail),
            (f"{tag}.saved-analytic-view", saved),
            (f"{tag}.default-analytics", f"{w}/default-analytics/"),
            (f"{tag}.project-stats", f"{w}/project-stats/"),
            (f"{tag}.advance-analytics", f"{w}/advance-analytics/"),
            (f"{tag}.advance-analytics-stats", f"{w}/advance-analytics-stats/?type=work-items"),
            (f"{tag}.advance-analytics-charts", f"{w}/advance-analytics-charts/?type=projects"),
        ]
        return reads

    READS = [p for i in ("ATL", "BOR", "CIN", "DEL") for p in project_reads(i)] + ws_reads(NORTH, "north") + ws_reads(SOUTH, "south")
    READS += [("user.me", "/api/users/me/"), ("user.tokens", "/api/users/api-tokens/")]
    V1 = [p for i in ("ATL", "BOR", "CIN", "DEL") for p in v1_reads(i)] + [("north.v1.projects", f"/api/v1/workspaces/{NORTH}/projects/"), ("south.v1.projects", f"/api/v1/workspaces/{SOUTH}/projects/")]

    # Anonymous public Spaces board (decision D) on the published Atlas board.
    public_names = ["ATL.public.board", "ATL.public.issues", "ATL.public.issue", "ATL.public.comments",
                    "ATL.public.reactions", "ATL.public.comment-reactions", "ATL.public.votes"]
    code, board = lookup(f"{X['ATL']['bp']}/project-deploy-boards/")
    if code == 200:
        anchor = target(fixture, "ATL", "board", board.get("anchor") if isinstance(board, dict) else None)
        it, comment = X["ATL"]["item"], X["ATL"]["comment"]
        if anchor is None:
            PUBLIC = [(probe, "absent") for probe in public_names]
        else:
            pub = f"/api/public/anchor/{anchor}"
            def board_path(dep, suffix):
                return f"{pub}/{suffix}" if dep is not None else "absent"
            PUBLIC = list(zip(public_names, (
                f"{pub}/settings/", f"{pub}/issues/", board_path(it, f"issues/{it}/"),
                board_path(it, f"issues/{it}/comments/"), board_path(it, f"issues/{it}/reactions/"),
                board_path(comment, f"comments/{comment}/reactions/"), board_path(it, f"issues/{it}/votes/"))))
    else:
        PUBLIC = [(probe, code) for probe in public_names]

    def read_matrix(phase, who_list, key_list):
        for who in who_list:
            for probe, path in READS:
                if isinstance(path, str) and path.startswith("/"):
                    code, j, _ = sessions[who].req("GET", path)
                    record(phase, probe, who, code, j)
                else:
                    record(phase, probe, who, path)
        for who in key_list:
            for probe, path in V1:
                if isinstance(path, str) and path.startswith("/"):
                    code, j, _ = keys[who].req("GET", path)
                    record(phase, probe, "key:" + who, code, j)
                else:
                    record(phase, probe, "key:" + who, path)
        if phase == "R":
            for probe, path in PUBLIC:
                if isinstance(path, str) and path.startswith("/"):
                    code, j, _ = sessions["anon"].req("GET", path)
                    record("R", probe, "anon", code, j)
                else:
                    record("R", probe, "anon", path)

    read_matrix("R", ["anon", *WHO], [*WHO, "bogus"])

    # ---- S: access changes made by the owner, then the affected principals re-read ----
    cin, atl = X["CIN"], X["ATL"]
    ids = {who: sessions[who].req("GET", "/api/users/me/")[1]["id"] for who in WHO}
    def pm_id(bp, uid):
        for m in rows(owner.req("GET", f"{bp}/members/")[1]):
            mid = m["member"]["id"] if isinstance(m.get("member"), dict) else m.get("member")
            if mid == uid:
                return m["id"]
    code, _, _ = owner.req("PATCH", f"{cin['bp']}/members/{pm_id(cin['bp'], ids['member'])}/", {"role": 5})
    lines.append(f"S change.reduce-member-CIN-20-to-5 owner {code}")
    code, _, _ = owner.req("DELETE", f"{atl['bp']}/members/{pm_id(atl['bp'], ids['admin'])}/")
    lines.append(f"S change.remove-admin-from-ATL owner {code}")
    c = sessions["member"]
    code, j, _ = c.req("POST", "/api/users/api-tokens/", {"label": "compat-revoked"})
    revoked = Client(key=j["token"])
    code, _, _ = c.req("DELETE", f"/api/users/api-tokens/{j['id']}/")
    lines.append(f"S change.revoke-member-token member {code}")
    keys["revoked"] = revoked
    read_matrix("S", ["admin", "member"], ["admin", "member", "revoked"])

    # ---- W: one create per object type and principal, on the disposable copy only ----
    def writes(ident):
        x = X[ident]
        bp, it = x["bp"], x["item"]
        return [
            (f"{ident}.issue.create", "POST", f"{bp}/issues/", {"name": "compat write", "project_id": x["pid"], "state_id": x["completed"]}, x["completed"] is not None),
            (f"{ident}.sub-issue.create", "POST", f"{bp}/issues/", {"name": "compat sub", "project_id": x["pid"], "parent_id": it}, it is not None),
            (f"{ident}.comment.create", "POST", f"{bp}/issues/{it}/comments/", {"comment_html": "<p>compat</p>"}, it is not None),
            (f"{ident}.link.create", "POST", f"{bp}/issues/{it}/issue-links/", {"title": "compat", "url": "https://docs.hercules.test/compat"}, it is not None),
            (f"{ident}.issue.update", "PATCH", f"{bp}/issues/{it}/", {"priority": "low"}, it is not None),
            (f"{ident}.attachment.presign", "POST", f"/api/assets/v2/workspaces/{x['slug']}/projects/{x['pid']}/issues/{it}/attachments/", {"name": "c.txt", "type": "text/plain", "size": 3}, it is not None),
            (f"{ident}.state.create", "POST", f"{bp}/states/", {"name": "compat", "color": "#123456", "group": "started"}, True),
            (f"{ident}.label.create", "POST", f"{bp}/issue-labels/", {"name": "compat", "color": "#123456"}, True),
            (f"{ident}.module.create", "POST", f"{bp}/modules/", {"name": "compat"}, True),
            (f"{ident}.cycle.create", "POST", f"{bp}/cycles/", {"name": "compat", "project_id": x["pid"]}, True),
            (f"{ident}.view.create", "POST", f"{bp}/views/", {"name": "compat", "filters": {}}, True),
            (f"{ident}.page.create", "POST", f"{bp}/pages/", {"name": "compat", "access": 0}, True),
            (f"{ident}.member.add-self-20", "POST", f"{bp}/members/", None, True),
            (f"{ident}.intake.create", "POST", f"{bp}/intake-issues/", {"issue": {"name": "compat intake"}}, True),
        ]
    def write(client, probe, who, method, path, body=None):
        code, data, _ = client.req(method, path, body)
        record("W", probe, who, code)
        return code, data

    for who in WHO:
        c = sessions[who]
        for ident in ("ATL", "BOR", "DEL"):
            project = X[ident]
            bp, item = project["bp"], project["item"]
            created = {}
            for probe, method, path, body, ready in writes(ident):
                if not ready:
                    record("W", probe, who, "not-created")
                    continue
                if body is None:
                    body = {"members": [{"member_id": ids[who], "role": 20}]}
                code, data = write(c, probe, who, method, path, body)
                if code == 201 and isinstance(data, dict) and "id" in data:
                    created[probe] = data["id"]
            new_item = created.get(f"{ident}.issue.create")
            new_sub = created.get(f"{ident}.sub-issue.create")
            for action, method, path, body, needed in (
                ("issue.archive", "POST", f"issues/{new_item}/archive/", {}, new_item),
                ("issue.restore", "DELETE", f"issues/{new_item}/archive/", None, new_item),
                ("relation.create", "POST", f"issues/{item}/issue-relation/", {"relation_type": "relates_to", "issues": [new_item]}, new_item if item is not None else None),
                ("module.add", "POST", f"modules/{project['module']}/issues/", {"issues": [new_item]}, new_item if project["module"] is not None else None),
                ("cycle.add", "POST", f"cycles/{project['cycle']}/cycle-issues/", {"issues": [new_item]}, new_item if project["cycle"] is not None else None),
                ("issue.delete", "DELETE", f"issues/{new_sub}/", None, new_sub),
            ):
                probe = f"{ident}.{action}"
                if needed:
                    write(c, probe, who, method, f"{bp}/{path}", body)
                else:
                    record("W", probe, who, "not-created")
            if project["comment"] is not None:
                write(c, f"{ident}.comment.react", who, "POST", f"{bp}/comments/{project['comment']}/reactions/", {"reaction": "128077"})
            else:
                record("W", f"{ident}.comment.react", who, "not-created")
            if project["estimate"] is not None:
                write(c, f"{ident}.estimate-point.create", who, "POST", f"{bp}/estimates/{project['estimate']}/estimate-points/",
                      {"key": 10 + WHO.index(who), "value": str(10 + WHO.index(who))})
            else:
                record("W", f"{ident}.estimate-point.create", who, "not-created")
            if ident == "ATL" and who == "owner":
                write(c, "ATL.intakes.create", who, "POST", f"{bp}/intakes/", {"name": "Compatibility intake"})
                if created.get("ATL.page.create"):
                    page = f"{bp}/pages/{created['ATL.page.create']}/"
                    embed = f'<issue-embed-component entity_identifier="{item}" entity_name="issue"></issue-embed-component>'
                    code, _, _ = c.req("PATCH", page, {"description_html": f"<p>compat</p>{embed}"})
                    read_code, data, _ = c.req("GET", page)
                    assert read_code == 200
                    kept = "issue-embed-component" in (data["description_html"] or "")
                    lines.append(f"W ATL.page.embed owner {code} {'kept' if kept else 'stripped'}")
                else:
                    record("W", "ATL.page.embed", who, "not-created")
        for slug, tag in ((NORTH, "north"), (SOUTH, "south")):
            w = f"/api/workspaces/{slug}"
            for probe, method, path, body in (
                (f"{tag}.invite.create", "POST", f"{w}/invitations/", {"emails": [{"email": f"compat.{who}@{DOMAIN}", "role": 15}]}),
                (f"{tag}.webhook.create", "POST", f"{w}/webhooks/", {"url": f"https://hooks.{DOMAIN}/compat-{who}", "project": True}),
                (f"{tag}.draft.create", "POST", f"{w}/draft-issues/", {"name": "compat draft"}),
                (f"{tag}.export.create", "POST", f"{w}/export-issues/", {"provider": "csv", "project": []}),
                (f"{tag}.favorite.create", "POST", f"{w}/user-favorites/", {"entity_type": "project", "entity_identifier": X["ATL" if tag == "north" else "DEL"]["pid"], "project_id": X["ATL" if tag == "north" else "DEL"]["pid"]}),
            ):
                code, data = write(c, probe, who, method, path, body)
                if probe.endswith(".webhook.create") and code == 201:
                    write(c, f"{tag}.webhook.update", who, "PATCH", f"{path}{data['id']}/", {"issue": True})
                if probe.endswith(".invite.create") and code in (200, 201):
                    invitations = rows(get(f"{w}/invitations/")) or []
                    invite = next(row for row in invitations if row["email"] == body["emails"][0]["email"])
                    write(c, f"{tag}.invite.delete", who, "DELETE", f"{path}{invite['id']}/")
            if who == "member" and slug == NORTH:
                notifications = rows(c.req("GET", f"{w}/users/notifications/?type=assigned")[1])
                assert notifications
                write(c, f"{tag}.notification.mark-read", who, "POST", f"{w}/users/notifications/{notifications[0]['id']}/read/", {})
        code, token, _ = c.req("POST", "/api/users/api-tokens/", {"label": f"compat-delete-{who}"})
        assert code == 201
        write(c, "user.token.delete", who, "DELETE", f"/api/users/api-tokens/{token['id']}/")
    for who in WHO:
        code, _, _ = keys[who].req("POST", f"/api/v1/workspaces/{X['ATL']['slug']}/projects/{X['ATL']['pid']}/issues/", {"name": "compat key write"})
        record("W", "ATL.v1.issue.create", "key:" + who, code)
    code, _, _ = keys["revoked"].req("POST", f"/api/v1/workspaces/{X['CIN']['slug']}/projects/{X['CIN']['pid']}/issues/", {"name": "x"})
    record("W", "CIN.v1.issue.create", "key:revoked", code)

    with open(out, "x", encoding="utf-8") as f:
        f.write("\n".join(sorted(lines)) + "\n")
    print(f"probes {len(lines)} -> {out}")


if __name__ == "__main__":
    try:
        if len(sys.argv) != 5 or sys.argv[1] not in {"run", "compare"}:
            sys.exit("Usage: matrix.py run BASE TARGETS OUT | compare EXPECTED ACTUAL DELTAS")
        command = run if sys.argv[1] == "run" else compare
        sys.exit(command(*sys.argv[2:]))
    except MissingTarget as error:
        sys.exit(f"FAILED: {error}")
    except (AssertionError, KeyError, OSError, StopIteration, TypeError, ValueError) as error:
        # Requests/OSError text can contain target URLs or credentials; our own ValueError messages are safe.
        if sys.argv[1] == "compare":
            sys.exit(f"FAILED: matrix compare: {error}")
        if isinstance(error, KeyError) and error.args:
            sys.exit(f"FAILED: matrix run: missing {error.args[0]} in targets or environment")
        if isinstance(error, ValueError):
            sys.exit(f"FAILED: matrix run: {error}")
        sys.exit(f"FAILED: matrix run ({type(error).__name__}); check targets and stack readiness")
