#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Record the agent call surface on a disposable fixture copy.

Usage: calls.py run BASE OUT    (BASE http://localhost:<port> or http://127.0.0.1:<port>;
                                AGENT_PASSWORD and AGENT_STORAGE_KEY required; compat.sh sets both)
       calls.py compare EXPECTED ACTUAL DELTAS
One output line per fact: <case> <field> <json value>; no comments (expected-w3.txt is all facts).
Placeholders: <id:n> numbered UUID; <ts> timestamp; <signed> upload field except Content-Type;
<present> header present; <int> Retry-After seconds; <random> server-picked icon; <bytes> non-JSON body.
URLs keep scheme, host and path; query values and userinfo are masked, including inside strings.
"""
import argparse
import base64
import http.cookiejar
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
TS = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?")
URL = re.compile(r"""(?<![:/\w])(?:https?:)?//(?:[^\\\s"'<>()]|<[A-Za-z][A-Za-z0-9:_-]*>)+""")
HEADERS = ("Content-Type", "Retry-After", "Location", "ETag", "X-RateLimit-Remaining", "X-RateLimit-Reset")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Client:
    def __init__(self, base, key=None):
        self.base, self.key, self.jar = base, key, http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar), NoRedirect)

    def req(self, method, path, data=None, form=None):
        h = {"Referer": self.base + "/", "Origin": self.base}
        if self.key:
            h["X-Api-Key"] = self.key
        body = None
        if form is not None:
            body, h["Content-Type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
        elif data is not None:
            body, h["Content-Type"] = json.dumps(data).encode(), "application/json"
        for c in self.jar:
            if c.name == "csrftoken":
                h["X-CSRFToken"] = c.value
        q = urllib.request.Request(self.base + path, data=body, method=method, headers=h)
        try:
            r = self.op.open(q, timeout=30)
            code, b, hdr = r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            code, b, hdr = e.code, e.read(), e.headers
        try:
            j = json.loads(b) if b else None
        except ValueError:
            j = binary_body(b)
        return code, j, hdr

    def login(self, email, pw):
        _, tok, _ = self.req("GET", "/auth/get-csrf-token/")
        self.req("POST", "/auth/sign-in/", form={"email": email, "password": pw, "csrfmiddlewaretoken": tok["csrf_token"], "next_path": ""})


def binary_body(body):
    return {"<bytes>": base64.b64encode(body).decode() if len(body) <= 256 else f"{len(body)} bytes"}


class RecordingError(ValueError):
    pass


def required_env(name):
    value = os.environ.get(name)
    if not value:
        raise KeyError(name)
    return value


def mask_query(query):
    if not query:
        return query
    parts = []
    for part in query.split("&"):
        key, sep, _ = part.partition("=")
        parts.append(f"{key}=<signed>" if sep else part)
    return "&".join(parts)


def reject_secrets(facts, password, storage_key, *tokens):
    markers = [("copy password", password), ("storage access key", storage_key),
               ("API token marker", "plane_api_"), *[("API token marker", token) for token in tokens]]
    for kind, marker in markers:
        if marker and marker in facts:
            raise RecordingError(f"agent recording contains the {kind}; nothing written")
    for match in URL.finditer(facts):
        if "@" in urllib.parse.urlsplit(match[0]).netloc:
            raise RecordingError("agent recording contains the URL userinfo; nothing written")


class Recorder:
    def __init__(self):
        self.ids, self.lines = {}, []

    def plain(self, text):
        text = UUID.sub(lambda m: self.ids.setdefault(m[0], f"<id:{len(self.ids) + 1}>"), text)
        return TS.sub("<ts>", text)

    def url(self, url):
        parts = urllib.parse.urlsplit(url)
        netloc = self.plain(parts.netloc)
        _, at, hostport = netloc.rpartition("@")
        if at:
            netloc = f"<userinfo>@{hostport}"
        return urllib.parse.urlunsplit((parts.scheme, netloc, self.plain(parts.path),
                                        mask_query(parts.query), self.plain(parts.fragment)))

    def norm(self, v):
        if isinstance(v, str):
            out, pos = [], 0
            for match in URL.finditer(v):
                out.extend((self.plain(v[pos:match.start()]), self.url(match[0])))
                pos = match.end()
            out.append(self.plain(v[pos:]))
            return "".join(out)
        return v

    def flat(self, case, prefix, v):
        if prefix.endswith(".upload_data.fields") and isinstance(v, dict):
            v = {k: (x if k == "Content-Type" else "<signed>") for k, x in v.items()}
        if isinstance(v, dict):
            if not v:
                self.lines.append(f"{case} {prefix} {{}}")
            for k in sorted(v):
                self.flat(case, f"{prefix}.{k}", v[k])
        elif isinstance(v, list):
            self.lines.append(f"{case} {prefix}.length {len(v)}")
            for i, x in enumerate(v):
                self.flat(case, f"{prefix}[{i}]", x)
        elif prefix.endswith((".logo_props.icon.name", ".logo_props.icon.color")):
            # random on project create: apps/api/plane/api/serializers/project.py:151-159
            self.lines.append(f"{case} {prefix} \"<random>\"")
        else:
            self.lines.append(f"{case} {prefix} {json.dumps(self.norm(v), ensure_ascii=False)}")

    def call(self, case, client, method, path, data=None, template=None):
        code, j, hdr = client.req(method, path, data)
        self.lines.append(f"{case} request {json.dumps(method + ' ' + (template or path))}")
        if data is not None:
            self.flat(case, "request.body", data)
        self.lines.append(f"{case} status {code}")
        for h in HEADERS:
            val = hdr.get(h)
            self.lines.append(f"{case} header.{h} {json.dumps(None if val is None else ('<present>' if h in ('Location', 'X-RateLimit-Reset', 'X-RateLimit-Remaining') else val))}")
        self.flat(case, "body", j)
        return code, j


def wait_for_seed(k, owner, slug, seconds=120, interval=1):
    """A new workspace is seeded by the worker (workspace_seed): a demo project whose cycle and module
    counts grow until its pages, the last step, exist. Record only after that, so ids and counts are stable."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        code, j, _ = k.req("GET", f"/api/v1/workspaces/{slug}/projects/")
        if code == 200 and j.get("results"):
            code, pages, _ = owner.req("GET", f"/api/workspaces/{slug}/projects/{j['results'][0]['id']}/pages/")
            if code == 200 and pages:
                return
        time.sleep(interval)
    raise RecordingError(f"the new workspace's demo seed did not finish within {seconds} s; check the worker log")


def run(base, out):
    if not re.fullmatch(r"http://(?:localhost|127\.0\.0\.1):[0-9]+", base):
        raise RecordingError("agent recording requires http://localhost:<port> or http://127.0.0.1:<port>")
    if not 1 <= urllib.parse.urlsplit(base).port <= 65535:
        raise RecordingError("agent recording requires a port between 1 and 65535")
    pw = required_env("AGENT_PASSWORD")
    storage_key = required_env("AGENT_STORAGE_KEY")
    rec = Recorder()
    owner = Client(base)
    owner.login("owner.w2@hercules.test", pw)
    slug = "w3-agent"
    code, ws, _ = owner.req("POST", "/api/workspaces/", {"name": "W3 Agent", "slug": slug, "organization_size": "2-10"})
    if code != 201:
        raise RecordingError(f"agent setup could not create workspace (HTTP {code})")
    code, tok, _ = owner.req("POST", "/api/users/api-tokens/", {"label": "w3-agent"})
    k = Client(base, tok["token"])
    code, tok2, _ = owner.req("POST", "/api/users/api-tokens/", {"label": "w3-agent-throttle"})
    kt = Client(base, tok2["token"])
    W = f"/api/v1/workspaces/{slug}"
    wait_for_seed(k, owner, slug)
    code, proj, _ = k.req("POST", f"{W}/projects/", {"name": "Agent Fixture", "identifier": "AGT", "logo_props": {"in_use": "icon", "icon": {"name": "star", "color": "#02b5ed"}}})
    if code != 201:
        raise RecordingError(f"agent setup could not create project (HTTP {code})")
    pid = proj["id"]
    rec.norm(pid)
    P = f"{W}/projects/{pid}"
    T = "/api/v1/workspaces/{slug}/projects/{project_id}"

    rec.call("listProjects", k, "GET", f"{W}/projects/", template="/api/v1/workspaces/{slug}/projects/")
    _, st = rec.call("listStates", k, "GET", f"{P}/states/", template=T + "/states/")
    states = {s["name"]: s["id"] for s in st["results"]}
    rec.call("listProjectMembers", k, "GET", f"{P}/members/", template=T + "/members/")
    body = {"name": "Agent item one", "description_html": "<p>First synthetic item</p>", "state": states["Todo"]}
    _, w1 = rec.call("createWorkItem", k, "POST", f"{P}/work-items/", body, T + "/work-items/")
    rec.call("createWorkItem.retry", k, "POST", f"{P}/work-items/", body, T + "/work-items/")
    k.req("POST", f"{P}/work-items/", {"name": "Agent item three", "description_html": "<p>third</p>", "state": states["Backlog"]})
    I = f"{P}/work-items/{w1['id']}"
    IT = T + "/work-items/{work_item_id}"
    rec.call("getWorkItem", k, "GET", f"{I}/", template=IT + "/")
    rec.call("updateWorkItem.state", k, "PATCH", f"{I}/", {"state": states["In Progress"]}, IT + "/")
    rec.call("updateWorkItem.description", k, "PATCH", f"{I}/", {"description_html": "<p>Edited <strong>synthetic</strong> text</p>"}, IT + "/")
    embed = f'<p>see</p><issue-embed-component entity_name="issue" entity_identifier="{w1["id"]}" project_identifier="AGT" workspace_identifier="{slug}"></issue-embed-component>'
    rec.call("updateWorkItem.embed", k, "PATCH", f"{I}/", {"description_html": embed}, IT + "/")
    rec.call("addComment", k, "POST", f"{I}/comments/", {"comment_html": "<p>Synthetic agent comment</p>"}, IT + "/comments/")
    rec.call("listComments", k, "GET", f"{I}/comments/", template=IT + "/comments/")
    q = "?per_page=2&order_by=-created_at&fields=id,name,state,sequence_id"
    _, page1 = rec.call("listWorkItems", k, "GET", f"{P}/work-items/{q}", template=T + "/work-items/" + q)
    cq = q + "&cursor=" + page1["next_cursor"]
    rec.call("listWorkItems.next", k, "GET", f"{P}/work-items/{cq}", template=T + "/work-items/" + cq)
    rec.call("getWorkItem.unknown", k, "GET", f"{P}/work-items/{uuid.uuid4()}/", template=IT + "/")
    rec.call("image.description.v1", k, "POST", f"{W}/assets/", {"name": "shot.png", "type": "image/png", "size": 70, "project_id": pid, "entity_type": "ISSUE_DESCRIPTION", "entity_identifier": w1["id"]}, "/api/v1/workspaces/{slug}/assets/")
    rec.call("image.page.v2", k, "POST", f"/api/assets/v2/workspaces/{slug}/projects/{pid}/", {"name": "shot.png", "type": "image/png", "size": 70, "entity_type": "PAGE_DESCRIPTION"}, "/api/assets/v2/workspaces/{slug}/projects/{project_id}/")
    rec.call("page.list.v1", k, "GET", f"{P}/pages/", template=T + "/pages/")
    # pages exist only on the session API: record the stale binary and the embed strip there
    A = f"/api/workspaces/{slug}/projects/{pid}/pages"
    AT = "/api/workspaces/{slug}/projects/{project_id}/pages"
    code, pg, _ = owner.req("POST", f"{A}/", {"name": "Agent page", "access": 0})
    if code != 201:
        raise RecordingError(f"agent setup could not create page (HTTP {code})")
    rec.norm(pg["id"])
    PG, PGT = f"{A}/{pg['id']}", AT + "/{page_id}"
    rec.call("page.binary", owner, "PATCH", f"{PG}/description/", {"description_binary": base64.b64encode(b"BINARY-V0").decode(), "description_html": "<p>v0</p>", "description_json": {}}, PGT + "/description/")
    rec.call("page.html", owner, "PATCH", f"{PG}/", {"description_html": "<p>v1 html</p>"}, PGT + "/")
    code, raw, _ = owner.req("GET", f"{PG}/description/")
    rec.lines.append(f"page.binary.after_html body {json.dumps(raw)}")
    rec.call("page.embed", owner, "PATCH", f"{PG}/", {"description_html": embed}, PGT + "/")
    code, g, _ = owner.req("GET", f"{PG}/")
    rec.lines.append(f"page.embed.read description_html {json.dumps(rec.norm(g.get('description_html')))}")
    # 60 requests per minute per key: the 61st is refused
    seq = []
    for _ in range(61):
        code, j, hdr = kt.req("GET", f"{P}/states/")
        seq.append(code)
    rec.lines.append(f"rateLimit statuses {json.dumps(f'200x{seq.count(200)} then ' + ','.join(str(c) for c in seq[60:]))}")
    rec.lines.append(f"rateLimit body {json.dumps(j)}")
    rec.lines.append(f"rateLimit header.Retry-After {json.dumps('<int>' if (hdr.get('Retry-After') or '').isdigit() else hdr.get('Retry-After'))}")
    facts = "\n".join(rec.lines) + "\n"
    reject_secrets(facts, pw, storage_key, k.key, kt.key)
    Path(out).write_text(facts, encoding="utf-8")
    print(f"{len(rec.lines)} lines, {len(rec.ids)} distinct ids")


FACT_KEY = r"[A-Za-z0-9_.]+ [^\s]+"
JSON = json.JSONDecoder()


def value_end(text, start):
    if text.startswith("<missing>", start):
        return start + len("<missing>")
    return JSON.raw_decode(text, start)[1]


def valid_value(value):
    try:
        return value_end(value, 0) == len(value)
    except ValueError:
        return False


def facts(path):
    result = {}
    path = Path(path)
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        match = re.fullmatch(rf"({FACT_KEY}) (.+)", line)
        if not match or match[1] in result or match[2] == "<missing>" or not valid_value(match[2]):
            raise ValueError(f"{path.name}: line {number}: invalid or duplicate agent fact")
        result[match[1]] = match[2]
    if not result:
        raise ValueError(f"{path.name}: empty agent facts")
    return result


def compare(expected_path, actual_path, deltas_path):
    expected, actual = facts(expected_path), facts(actual_path)
    listed = set()
    path = Path(deltas_path)
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        match = re.fullmatch(rf"({FACT_KEY}) (.+)", line)
        if match:
            values = match[2]
            try:
                end = value_end(values, 0)
                boundary = value_end(values, end + 4)
                change = line[:match.start(2) + boundary]
                if (values[end:end + 4] == " -> " and values[boundary:boundary + 3] == " # "
                        and values[boundary + 3:].strip() and change not in listed):
                    listed.add(change)
                    continue
            except ValueError:
                pass
        raise ValueError(f"{path.name}: line {number}: expected '<case> <field> <old> -> <new> # <Task>, ruling <n>'")

    seen, failed = set(), False
    for key in sorted(expected.keys() | actual.keys()):
        old, new = expected.get(key, "<missing>"), actual.get(key, "<missing>")
        if old == new:
            continue
        change = f"{key} {old} -> {new}"
        seen.add(change)
        print(("DELTA " if change in listed else "NEW ") + change)
        failed |= change not in listed
    for unused in sorted(listed - seen):
        print("UNUSED " + unused)
        failed = True
    print(f"AGENT {'FAIL' if failed else 'PASS'} ({len(expected)} facts compared, {len(listed)} listed deltas)")
    if failed:
        print("NEW: fix the regression or list it in hercules/agent/deltas.txt with a Task and ruling; UNUSED: remove that line from hercules/agent/deltas.txt")
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    record = commands.add_parser("run")
    record.add_argument("base")
    record.add_argument("out")
    replay = commands.add_parser("compare")
    replay.add_argument("expected")
    replay.add_argument("actual")
    replay.add_argument("deltas")
    args = parser.parse_args()
    if args.command == "compare":
        try:
            return compare(args.expected, args.actual, args.deltas)
        except (ValueError, OSError) as error:
            parser.exit(1, f"AGENT FAIL: {error}\n")
    try:
        run(args.base, args.out)
    except RecordingError as error:
        parser.exit(1, f"AGENT FAIL: {error}\n")
    except KeyError as error:
        parser.exit(1, f"AGENT FAIL: {error.args[0]} is not set or empty; compat.sh sets AGENT_PASSWORD and AGENT_STORAGE_KEY from the fixture\n")
    except (OSError, TypeError, AttributeError, ValueError) as error:
        parser.exit(1, f"AGENT FAIL: could not record fixture calls ({type(error).__name__}: {error}); check the fixture and loopback API\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
