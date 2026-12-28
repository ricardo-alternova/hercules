#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: roundtrip.sh WORK (with WORK/images/images.txt from build.sh).
# Needs Docker Compose, GNU tools, curl, Python 3 and the stopped synthetic w2 fixture.
# Uses ports 8388/8743 on loopback. Only disposable copies receive writes.
# Build the images from the current HEAD first: build.sh $(git rev-parse HEAD) WORK/images.
# Stop the kept fixture first: fixture.sh ~/.local/state/hercules/fixture stop.
# PASS proves, on a disposable copy of the synthetic w2 fixture, that Plane v1.5.3, Hercules and
# Plane v1.5.3 in turn keep schema, ledger and objects and read earlier writes. It proves nothing
# about the real installation (I5/I6); backup and restore are only for drills and disaster recovery.
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/switch.sh"
[[ $# == 1 ]] || die "Usage: roundtrip.sh WORK"
root=$(git -C "$existing" rev-parse --show-toplevel)
work=$(realpath -- "$1")
[[ $work != *[[:space:]]* ]] || die "WORK path '$1' contains whitespace; pass a path without spaces"
[[ $work != / && $work != "$root" && $work/ != "$root/"* && $root/ != "$work/"* ]] || die "WORK $1 must be outside the checkout $root"
[[ -f $work/images/images.txt ]] || die "missing $work/images/images.txt; run build.sh for the current HEAD first"
sha=$(git -C "$root" rev-parse HEAD)
export HERCULES_TAG=${sha:0:12}
http_port=8388 https_port=8743
base=http://localhost:$http_port
source_project=hercules-fixture
fixture=$HOME/.local/state/hercules/fixture
state=$work/state
project=hercules-w22-$$
exec 8>>"/tmp/hercules-roundtrip-$UID.lock"
flock -n 8 || die "another round trip holds the port lock; wait for it to finish"
[[ ! -e $state ]] || die "WORK/state already exists; rerun with a fresh WORK directory"
umask 077
mkdir -- "$state"
exec > >(tee "$work/roundtrip.log") 2>&1

source "$existing/copy.sh"

stack_started=
cleanup() {
    local result=$?
    trap - EXIT
    if [[ -n $stack_started ]]; then dc plane down -v || result=1; fi
    if (( ${#copied[@]} )); then docker volume rm "${copied[@]}" || result=1; fi
    rm -f -- "$state/plane.env" "$state/password" "$state/plane.env.keep" "$state/plane.env.test" "$work/site/plane.env" || result=1
    if ((result)); then echo "FAIL: round trip (exit $result), evidence in $work" >&2; fi
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

prepare_copy

switch() {
    if [[ $1 != stop ]]; then check_config "$1"; fi
    bash "$existing/switch.sh" "$state" "$1"
}
checkpoint() { python3 -B "$existing/parity.py" checkpoint --detail "$project" "$work/$1"; }
compare() { python3 -B "$existing/parity.py" compare "$work/$1" "$work/$2" > "$work/compare-$1-$2.txt"; }
preflight() { python3 "$existing/preflight.py" "$project" "${1:-$existing/v1.5.3.txt}"; }

ready() {
    local deadline=$((SECONDS + 300)) code
    until code=$(curl --noproxy '*' -sS --max-time 2 -o /dev/null -w '%{http_code}' "$base/api/instances/" 2>/dev/null) && [[ $code == 200 ]]; do
        ((SECONDS < deadline)) || die "API unavailable after 300 s at $base/api/instances/ (HTTP ${code:-none})"
        sleep 2
    done
}
services_healthy() {
    local service cid status health
    for service in "${apps[@]}"; do
        cid=$(dc plane ps -q "$service")
        [[ -n $cid ]] || return 1
        status=$(docker inspect --format '{{.State.Status}}' "$cid") || return 1
        [[ $status == running ]] || return 1
        health=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$cid")
        [[ $health == healthy || $health == none ]] || return 1
    done
}
wait_quiet() {
    local deadline=$((SECONDS + 180)) quiet=10 last="" quiet_since=$SECONDS service cid snapshot line last_service=unknown last_line=none
    while true; do
        if services_healthy; then
            snapshot=$(for service in "${apps[@]}" plane-db; do
                cid=$(dc plane ps -q "$service")
                [[ -n $cid ]] && docker logs --since "$since" "$cid" 2>&1
            done | sha256sum)
            if [[ $snapshot != "$last" ]]; then
                last=$snapshot
                quiet_since=$SECONDS
            fi
            (( SECONDS - quiet_since >= quiet )) && return 0
        else
            last=""
            quiet_since=$SECONDS
        fi
        if (( SECONDS >= deadline )); then
            for service in plane-db "${apps[@]}"; do
                cid=$(dc plane ps -q "$service")
                [[ -n $cid ]] || continue
                line=$(docker logs --since "$since" --tail 1 "$cid" 2>&1 | tail -1)
                [[ -n $line ]] && { last_service=$service; last_line=$line; }
            done
            die "logs did not go quiet within 180 s; last line from $last_service: $last_line"
        fi
        sleep 1
    done
}
write_service_ips() {
    docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}} {{index .Config.Labels "com.docker.compose.service"}}' \
        $(dc plane ps -q "${apps[@]}")
}
read_start_writes() {
    local ips=$1 worker_log=${2:-/dev/null}
    docker logs --since "$since" "$db" 2>&1 | python3 -c '
import collections, datetime, re, sys

ips = dict(line.split() for line in open(sys.argv[1]))
worker_log = sys.argv[2]
writes = []
for line in sys.stdin:
    match = re.match(
        r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d+)?) \S+ (\S+) LOG:  (?:statement|execute [^:]*): (.*)", line
    )
    if not match:
        continue
    stamp, ip, sql = match.groups()
    if ip == "[local]" and sql.strip().rstrip(";") == "UPDATE instances SET instance_name = instance_name WHERE false":
        # The read-only preflight must independently prove this exact probe was rejected.
        continue
    if sql.strip().upper() in {"BEGIN", "COMMIT", "ROLLBACK"}:
        continue
    service = ips.get(ip, ip)
    statement = re.match(r"(UPDATE|INSERT INTO|DELETE FROM) \"([a-z0-9_]+)\"", sql, re.I)
    if not statement:
        sys.exit(f"FAIL: unexpected logged statement from {service} during the audit window")
    operation, table = statement.groups()
    when = datetime.datetime.fromisoformat(stamp)
    writes.append((when, service, operation, table))
latest = max((when for when, _, _, _ in writes), default=datetime.datetime.min)

intervals = []
open_tasks = {}
try:
    lines = open(worker_log, encoding="utf-8", errors="replace").read().splitlines()
except OSError:
    lines = []
for line in lines:
    match = re.search(
        r"\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}): [^\]]+\] Task ([^\s\[]+)\[([^\]]+)\] (received|succeeded|failed|raised unexpected)",
        line,
    )
    if not match:
        continue
    stamp, name, task_id, event = match.groups()
    when = datetime.datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S,%f")
    if event == "received":
        open_tasks[task_id] = (name, when, None)
    elif task_id in open_tasks:
        name, start, _ = open_tasks.pop(task_id)
        intervals.append((name, start, when))
for name, start, _ in open_tasks.values():
    intervals.append((name, start, max(latest, start)))

counts = collections.Counter()
tasks = collections.Counter()
for when, service, operation, table in writes:
    if service == "worker":
        names = sorted({name for name, start, end in intervals if start <= when <= end})
        if names:
            tasks[",".join(names), operation, table] += 1
            continue
    if not (service == "beat-worker" and operation == "UPDATE" and table.startswith("django_celery_beat_")):
        sys.exit(f"FAIL: unexpected startup write from {service} during the audit window: {operation} {table}")
    counts[service, operation, table] += 1
for (task, operation, table), count in sorted(tasks.items()):
    print("worker-task", task, operation, table, count)
for (service, operation, table), count in sorted(counts.items()):
    print(service, operation, table, count)
for service in ips.values():
    print(service, sum(count for (writer, _, _), count in counts.items() if writer == service), "writes")
if not any(service == "beat-worker" for service, _, _ in counts):
    sys.exit("FAIL: no beat-worker schedule updates seen during the audit window")
' "$ips" "$worker_log"
}
# Rows of the content tables whose text, JSON or Y.js binary holds a work-item embed (ruling 170).
embed_rows() {
    psql "SELECT t || ' ' || id FROM (
        SELECT 'issues' t, x.id, x::text r FROM issues x UNION ALL
        SELECT 'issue_comments', x.id, x::text FROM issue_comments x UNION ALL
        SELECT 'issue_description_versions', x.id, x::text FROM issue_description_versions x UNION ALL
        SELECT 'descriptions', x.id, x::text FROM descriptions x UNION ALL
        SELECT 'pages', x.id, x::text FROM pages x UNION ALL
        SELECT 'page_versions', x.id, x::text FROM page_versions x) s
        WHERE r LIKE '%issue-embed-component%' OR r LIKE '%69737375652d656d6265642d636f6d706f6e656e74%' ORDER BY 1"
}
write_step() {
    local step=$1 mode=$2
    RT_PASSWORD=$(<"$state/password") python3 -E "$existing/roundtrip.py" "$base" "$step" "$work/ledger.json"
    switch stop > "$work/fence-$step.txt" 2>&1
    checkpoint "$mode"
}

stack_started=1
dc plane up -d --no-deps "${data[@]}"
deadline=$((SECONDS + 60))
until [[ $(psql 'SELECT 1' 2>/dev/null) == 1 ]] &&
      dc plane exec -T plane-mq rabbitmq-diagnostics -q ping >/dev/null 2>&1; do
    ((SECONDS < deadline)) ||
        die "project $project: data services not ready after 60 s (psql SELECT 1 on plane-db and rabbitmq ping on plane-mq); logs: docker compose -p $project --env-file $state/plane.env -f $state/docker-compose.yml -f $state/copy.yml logs plane-db plane-mq"
    sleep 2
done
checkpoint c0
switch plane
ready
check_copy_hosts
write_step p1 c1
embed_rows | LC_ALL=C sort > "$work/embeds-c1.txt"

migrator=$(dc plane ps -aq migrator)
migrator_start=$(docker inspect --format '{{.State.StartedAt}}' "$migrator")
since=$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)
switch hercules > "$work/preflight-before-hercules.txt" 2>&1
ready
check_copy_hosts
[[ $(dc plane ps -aq migrator) == "$migrator" &&
   $(docker inspect --format '{{.State.StartedAt}}' "$migrator") == "$migrator_start" ]]
for service in "${apps[@]}"; do
    name=$service
    case $service in api|worker|beat-worker) name=backend;; esac
    expected_id=$(awk -v name="$name" -v sha="$sha" '$1==name && $4==sha {print $3}' "$work/images/images.txt")
    read -r actual ref < <(docker inspect --format '{{.Image}} {{.Config.Image}}' "$(dc plane ps -q "$service")")
    [[ $actual == "$expected_id" && $ref == "hercules/$name:$HERCULES_TAG" ]] || die "unexpected image for $service"
    printf '%s %s %s\n' "$service" "$actual" "$ref"
done > "$work/running-images.txt"

# Wait until every service is healthy and quiet, then read the whole startup window.
db=$(dc plane ps -q plane-db)
wait_quiet
worker_cid=$(dc plane ps -q worker)
docker logs --since "$since" "$worker_cid" > "$work/worker-log-startup.txt" 2>&1
write_service_ips > "$work/service-ips.txt"
read_start_writes "$work/service-ips.txt" "$work/worker-log-startup.txt" > "$work/start-writes-hercules.txt"
write_step h c2
# The Hercules step's only new embed is the integration's v1-API write: nothing Hercules writes holds one.
embed_rows | LC_ALL=C sort > "$work/embeds-c2.txt"
v1_item=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["h"]["item"])' "$work/ledger.json")
new_embeds=$(LC_ALL=C comm -13 "$work/embeds-c1.txt" "$work/embeds-c2.txt")
[[ -n $new_embeds ]] || die "the v1-API embed was not found in stored content"
while read -r table id; do
    [[ $(psql "SELECT x::text LIKE '%$v1_item%' FROM $table x WHERE id='$id'") == t ]] ||
        die "Hercules stored a work-item embed outside the v1-API write: $table $id"
done <<< "$new_embeds"
echo "ok embeds: $(wc -l <<< "$new_embeds") new stored rows with an embed, all the v1-API work item $v1_item"
python3 "$existing/preflight.py" "$project" "$existing/v1.5.3.txt" "hercules/backend:$HERCULES_TAG" > "$work/preflight-after-hercules.txt"
diff -u "$work/c1/instance.txt" "$work/c2/instance.txt"

switch plane
ready
check_copy_hosts
write_step p2 c3
preflight > "$work/preflight-after-plane.txt"
switch hercules
ready
check_copy_hosts
RT_PASSWORD=$(<"$state/password") python3 -E "$existing/roundtrip.py" "$base" read "$work/ledger.json" > "$work/readback-hercules.txt"
switch stop > "$work/fence-read.txt" 2>&1
compare c0 c1
compare c1 c2
compare c2 c3
compare c0 c3

python3 -E - "$work" <<'PY'
from collections import Counter
import json
from pathlib import Path
import sys

work = Path(sys.argv[1])
ledger = json.loads((work / "ledger.json").read_text())
required = {"issues": 1, "issue_comments": 1, "file_assets": 2}
incidental = {"descriptions": 1, "issue_activities": 3, "issue_description_versions": 1,
              "issue_sequences": 1, "issue_subscribers": 1, "user_recent_visits": 1}
old_roles = {"p1": 5, "h": None, "p2": 20}


def facts(checkpoint, name):
    return set((work / f"c{checkpoint}" / f"{name}.txt").read_text().splitlines())


def counts(checkpoint, name):
    return {key: int(value) for key, value in (row.rsplit(" ", 1) for row in facts(checkpoint, name))}


for index, (step, entry) in enumerate(ledger.items(), 1):
    before = index - 1
    new_ids = facts(index, "ids") - facts(before, "ids")
    added = Counter(row.split()[0] for row in new_ids)
    files = [key for key in ("attachment", "image", "mcp_attachment", "mcp_image") if key in entry]
    mcp = "mcp_page" in entry
    expected_rows = {**required, "file_assets": len(files)}
    if mcp:
        # The Hercules step's MCP writes: one page, its project link and the agent's API token.
        expected_rows.update(pages=1, project_pages=1, api_tokens=1)
        assert f"pages {entry['mcp_page']}" in new_ids, (step, "mcp page")
    for table, identity in [("issues", entry["item"]), ("issue_comments", entry["comment"])] + [
            ("file_assets", entry[key]) for key in files]:
        assert f"{table} {identity}" in new_ids, (step, table, identity)
    limits = {**expected_rows, **incidental}
    if step == "h":
        limits.update(project_members=1, project_user_properties=1)
        assert added["project_members"] == 1, (step, added)
    if mcp:
        # issue_activities: four from the MCP writes and one from the v1-API embed write (ruling 170)
        limits.update(api_activity_logs=12, issue_activities=5, page_versions=2, page_logs=2, user_favorites=1)
    assert all(added[table] == n for table, n in expected_rows.items()), (step, added)
    assert all(table == "webhook_logs" or count <= limits.get(table, 0) for table, count in added.items()), (step, added)

    for name in ("counts", "live"):
        old, new = counts(before, name), counts(index, name)
        assert old.keys() == new.keys(), (step, name)
        for key, value in old.items():
            kind, table = key.split()
            delta = new[key] - value
            if table == "sessions":
                expected = int(kind == "count")
            elif table == "webhook_logs" and kind == "count":
                assert delta >= 0, (step, key, delta)
                continue
            else:
                expected = added[table] if kind == "count" else 0
            assert delta == expected, (step, name, key, delta, expected)

    old, new = facts(before, "perms"), facts(index, "perms")
    member = f"pm {entry['project']} {entry['member']}"
    removed = set() if old_roles[step] is None else {f"{member} {old_roles[step]} true true"}
    assert old - new == removed, (step, old - new)
    additions = new - old
    assets = {row for row in additions if row.split()[0] == "asset"}
    tokens = {row for row in additions if row.split()[0] == "token"}
    assert len(tokens) == int(mcp), (step, tokens)
    assert additions - assets - tokens == {f"{member} {entry['role']} true true"}, (step, additions)
    objects = facts(index, "objects") - facts(before, "objects")
    expected_objects = set()
    for key in files:
        asset, = [row for row in assets if row.split()[1] == entry[key]]
        assert asset.endswith(" true true"), (step, asset)
        expected_objects.add(f"object {asset.split()[2]} {entry[key + '_sha256']}")
    assert len(assets) == len(files) and objects == expected_objects, (step, assets, objects)
    print(f"ok {step} exact membership, asset, object and allowed row deltas"
          + (" including the MCP page, attachment and page image" if mcp else ""))
mcp_page = ledger["h"]["mcp_page"]
staging = [row for row in facts(3, "objects") if row.split()[1].endswith(".upload")]
versions = [row for row in facts(3, "page_versions") if row.split()[1] == mcp_page]
print(f"MCP staging objects left after the final Plane step: {len(staging)}")
print(f"page_versions rows for the MCP page after the final Plane step: {len(versions)}")
assert not staging, staging
PY

reject() {
    local name=$1 check=$2 expected=${3:-$existing/v1.5.3.txt} code=0
    local before after
    before=$(dc plane ps -aq "${apps[@]}" migrator)
    preflight "$expected" > "$work/refused-$name.txt" 2>&1 || code=$?
    [[ $code == 2 ]] && grep -q "^REFUSED $check:" "$work/refused-$name.txt" ||
        die "control $name did not refuse $check with exit 2 (exit $code)"
    after=$(dc plane ps -aq "${apps[@]}" migrator)
    [[ $before == "$after" ]] || die "control $name changed the application containers"
    echo "ok negative control $name refused $check (exit 2)"
}

expected=$existing/v1.5.3.txt
sed '/^migration db 0125/d' "$expected" > "$work/expected-missing.txt"
reject expected-missing migrations "$work/expected-missing.txt"
{ cat "$expected"; echo "migration db 0126_future"; } > "$work/expected-extra.txt"
reject expected-extra migrations "$work/expected-extra.txt"
sed 's/^schema .*/schema unknown/' "$expected" > "$work/expected-schema.txt"
reject expected-schema schema "$work/expected-schema.txt"

# Negative inputs below are limited to this disposable project and run after C3.
dc plane up -d --no-deps api
# Probe inside the deliberately lone API container. The proxy remains fenced.
deadline=$((SECONDS + 300))
until dc plane exec -T api python -c '
from http.client import HTTPConnection
connection = HTTPConnection("127.0.0.1", 8000, timeout=2)
connection.request("GET", "/api/instances/")
raise SystemExit(connection.getresponse().status != 200)
' >/dev/null 2>&1; do
    ((SECONDS < deadline)) || die "stock API control unavailable after 300 s"
    sleep 2
done
reject stock-api writers
switch stop > "$work/fence-control.txt" 2>&1
write_control() {
    dc plane exec -T plane-db psql -h /var/run/postgresql -w -U plane -d plane -Xq -v ON_ERROR_STOP=1 -c "$1"
}
control_query() {
    dc plane exec -T plane-db psql -h /var/run/postgresql -w -U plane -d plane -XqtA -v ON_ERROR_STOP=1 -c "$1"
}
write_control "UPDATE instances SET current_version='1.5.2'"
reject older-instance instance
write_control "UPDATE instances SET current_version='1.5.3'"
write_control "INSERT INTO django_migrations(app,name,applied) VALUES ('db','0126_negative_control',now())"
reject extra-applied migrations
write_control "DELETE FROM django_migrations WHERE app='db' AND name='0126_negative_control'"
write_control "CREATE INDEX negative_control_idx ON issues(name)"
reject added-index schema
write_control "DROP INDEX negative_control_idx"

write_control "ALTER TABLE api_activity_logs ALTER COLUMN method TYPE varchar(20)"
reject column-width schema
write_control "ALTER TABLE api_activity_logs ALTER COLUMN method TYPE varchar(10)"
write_control "ALTER TABLE issue_activities ALTER COLUMN attachments TYPE text[] USING attachments::text[]"
reject array-type schema
write_control "ALTER TABLE issue_activities ALTER COLUMN attachments TYPE character varying(200)[] USING attachments::character varying(200)[]"
write_control "ALTER TABLE auth_group ALTER COLUMN id SET GENERATED ALWAYS"
reject identity-generation schema
write_control "ALTER TABLE auth_group ALTER COLUMN id SET GENERATED BY DEFAULT"

write_control "ALTER INDEX accounts_user_id_7f1e1f1e RENAME TO accounts_user_id_renamed_idx"
preflight > "$work/preflight-renamed-index.txt" || die "renamed index did not pass preflight (exit $?)"
grep -q '^PASS: ' "$work/preflight-renamed-index.txt" || die "renamed index did not print PASS"
write_control "DROP INDEX accounts_user_id_renamed_idx"
write_control "CREATE INDEX accounts_user_id_renamed_idx ON accounts(provider)"
reject changed-index-definition schema
write_control "DROP INDEX accounts_user_id_renamed_idx"
write_control "CREATE INDEX accounts_user_id_7f1e1f1e ON accounts(user_id)"
echo "ok negative control renamed-index passed; changed-index-definition refused schema"

beat_control() {
    local name=$1 change=$2 restore=$3 code
    write_control "$change"
    checkpoint "negbeat-$name"
    set +e
    python3 -B "$existing/parity.py" compare "$work/c3" "$work/negbeat-$name" > "$work/compare-negbeat-$name.txt" 2>&1
    code=$?
    set -e
    [[ $code == 1 ]] && grep -qx 'FAIL beat: schedule definitions changed' "$work/compare-negbeat-$name.txt" &&
        grep -q '^beat digest ' "$work/compare-negbeat-$name.txt" ||
        die "beat control $name not detected by parity (exit $code)"
    write_control "$restore"
    echo "ok negative control beat-$name detected by parity"
}
minute=$(control_query "SELECT minute FROM django_celery_beat_crontabschedule WHERE id=2")
beat_control crontab-minute "UPDATE django_celery_beat_crontabschedule SET minute='*/9' WHERE id=2" \
    "UPDATE django_celery_beat_crontabschedule SET minute='$minute' WHERE id=2"
every=$(control_query "SELECT every FROM django_celery_beat_intervalschedule WHERE id=1")
beat_control interval-every "UPDATE django_celery_beat_intervalschedule SET every=12345 WHERE id=1" \
    "UPDATE django_celery_beat_intervalschedule SET every=$every WHERE id=1"
period=$(control_query "SELECT period FROM django_celery_beat_intervalschedule WHERE id=1")
beat_control interval-period "UPDATE django_celery_beat_intervalschedule SET period='minutes' WHERE id=1" \
    "UPDATE django_celery_beat_intervalschedule SET period='$period' WHERE id=1"
args=$(control_query "SELECT args FROM django_celery_beat_periodictask WHERE name='celery.backend_cleanup'")
beat_control task-args "UPDATE django_celery_beat_periodictask SET args='[1]' WHERE name='celery.backend_cleanup'" \
    "UPDATE django_celery_beat_periodictask SET args='$args' WHERE name='celery.backend_cleanup'"
beat_control enabled "UPDATE django_celery_beat_periodictask SET enabled=false WHERE name='celery.backend_cleanup'" \
    "UPDATE django_celery_beat_periodictask SET enabled=true WHERE name='celery.backend_cleanup'"

write_control "CREATE TABLE negative_control_live(id int primary key, is_deleted boolean NOT NULL DEFAULT false)"
write_control "INSERT INTO negative_control_live VALUES (1,false),(2,true)"
checkpoint neg-live
grep -qx 'count negative_control_live 1' "$work/neg-live/live.txt" || die "is_deleted-only live count wrong"
grep -qx 'deleted negative_control_live 1' "$work/neg-live/live.txt" || die "is_deleted-only deleted count wrong"
write_control "DROP TABLE negative_control_live"
echo "ok negative control is_deleted-only live predicate"

cp -p -- "$state/plane.env" "$state/plane.env.keep"
chmod 600 "$state/plane.env.keep"
secret_control() {
    local key=$1 mode=$2 value=$3 code=0 before after
    case $mode in
        missing) grep -v "^$key=" "$state/plane.env.keep" > "$state/plane.env.test" ;;
        empty) { grep -v "^$key=" "$state/plane.env.keep"; printf '%s=\n' "$key"; } > "$state/plane.env.test" ;;
        default) { grep -v "^$key=" "$state/plane.env.keep"; printf '%s=%s\n' "$key" "$value"; } > "$state/plane.env.test" ;;
    esac
    chmod 600 "$state/plane.env.test"
    cp -- "$state/plane.env.test" "$state/plane.env"
    before=$(dc plane ps -aq "${apps[@]}" migrator)
    preflight > "$work/refused-secret-$key-$mode.txt" 2>&1 || code=$?
    [[ $code == 2 ]] && grep -q "^REFUSED secrets: missing or default in plane.env: .*$key" "$work/refused-secret-$key-$mode.txt" ||
        die "secret control $key $mode preflight did not refuse naming $key (exit $code)"
    code=0
    bash "$existing/switch.sh" "$state" hercules > "$work/refused-switch-secret-$key-$mode.txt" 2>&1 || code=$?
    [[ $code == 2 ]] && grep -q "^REFUSED secrets: missing or default in plane.env: .*$key" "$work/refused-switch-secret-$key-$mode.txt" ||
        die "secret control $key $mode switch did not refuse naming $key (exit $code)"
    after=$(dc plane ps -aq "${apps[@]}" migrator)
    [[ $before == "$after" ]] || die "secret control $key $mode changed the application containers"
    rm -f -- "$state/plane.env.test"
    echo "ok negative control secret $key $mode refused by preflight and switch (exit 2)"
}
for spec in "SECRET_KEY change-this-key-on-deployment" "LIVE_SERVER_SECRET_KEY change-this-key-on-deployment" \
            "AWS_ACCESS_KEY_ID access-key" "AWS_SECRET_ACCESS_KEY secret-key"; do
    read -r key default <<< "$spec"
    secret_control "$key" missing ""
    secret_control "$key" empty ""
    secret_control "$key" default "$default"
done
cp -p -- "$state/plane.env.keep" "$state/plane.env"
chmod 600 "$state/plane.env"
rm -f -- "$state/plane.env.keep"

cp -p -- "$state/copy.yml" "$state/copy.yml.keep"
sed -i 's|"hooks.hercules.test:127.0.0.1"|"telemetry.plane.so:127.0.0.1", &|' "$state/copy.yml"
code=0
check_config plane > "$work/refused-config-host.txt" 2>&1 || code=$?
[[ $code != 0 ]] && grep -qF "error: $state/copy.yml must not map vendor host telemetry.plane.so in extra_hosts on admin" "$work/refused-config-host.txt" ||
    die "rehearsal overlay host control not refused as expected"
cp -p -- "$state/copy.yml.keep" "$state/copy.yml"
sed -i '0,/host_ip: 127.0.0.1/s//host_ip: 0.0.0.0/' "$state/copy.yml"
code=0
check_config plane > "$work/refused-config-port.txt" 2>&1 || code=$?
[[ $code != 0 ]] && grep -qF "error: $state/copy.yml must publish ports on 127.0.0.1, found 0.0.0.0 on proxy" "$work/refused-config-port.txt" ||
    die "rehearsal overlay port control not refused as expected"
cp -p -- "$state/copy.yml.keep" "$state/copy.yml"
rm -f -- "$state/copy.yml.keep"
echo "ok negative control rehearsal overlay host mapping and loopback port checks"

# A site-style overlay has no fixture hosts and may bind non-loopback ports; switch accepts it
# and reaches preflight. Preflight is made to refuse with a disposable migration row.
mkdir -p -- "$work/site"
cp -- "$state"/{docker-compose.yml,variables.env} "$work/site/"
install -m 600 "$state/plane.env" "$work/site/plane.env"
printf '%s\n' "$project" > "$work/site/project"
cat > "$work/site/copy.yml" <<'YAML'
services:
  proxy:
    ports: !override
      - {target: 80, published: 80, host_ip: 0.0.0.0, protocol: tcp, mode: host}
      - {target: 443, published: 443, host_ip: 0.0.0.0, protocol: tcp, mode: host}
YAML
containers_before=$(docker ps -aq --filter "label=com.docker.compose.project=$project" | sort)
bash "$existing/switch.sh" "$work/site" stop > "$work/site-stop.txt" 2>&1 || die "site overlay stop was refused"
write_control "INSERT INTO django_migrations(app,name,applied) VALUES ('db','0126_site_control',now())"
code=0
bash "$existing/switch.sh" "$work/site" hercules > "$work/site-preflight.txt" 2>&1 || code=$?
write_control "DELETE FROM django_migrations WHERE app='db' AND name='0126_site_control'"
[[ $code == 2 ]] && grep -q '^REFUSED migrations:' "$work/site-preflight.txt" &&
    ! grep -q 'must map\|must publish' "$work/site-preflight.txt" ||
    die "site overlay switch did not reach preflight refusal as expected (exit $code)"
containers_after=$(docker ps -aq --filter "label=com.docker.compose.project=$project" | sort)
[[ $containers_before == "$containers_after" ]] || die "site overlay control started containers"
echo "ok negative control site-style overlay accepted for stop and preflight (no start)"

mkdir -- "$work/state2"
printf '%s\n' "$project" > "$work/state2/project"
switch_lock=/tmp/hercules-switch-$project-$UID.lock
( exec 9>>"$switch_lock"; flock -n 9 || exit 1; sleep 3 ) &
holder=$!
sleep 0.5
for st in "$state" "$work/state2"; do
    code=0
    bash "$existing/switch.sh" "$st" stop > "$work/refused-lock-$(basename "$st").txt" 2>&1 || code=$?
    [[ $code == 1 ]] &&
        grep -qF "error: another switch holds the lock for project $project ($switch_lock); wait for it to finish" \
            "$work/refused-lock-$(basename "$st").txt" ||
        die "project lock control refused wrongly for $(basename "$st") (exit $code)"
done
wait "$holder"
echo "ok negative control project lock refused two STATE folders on $project"

since=$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)
switch hercules > "$work/preflight-negative-audit.txt" 2>&1
ready
check_copy_hosts
db=$(dc plane ps -q plane-db)
deadline=$((SECONDS + 90))
until docker logs --since "$since" "$db" 2>&1 | grep 'UPDATE "django_celery_beat_periodictask"' >/dev/null; do
    ((SECONDS < deadline)) || die "beat schedule updates not seen in negative audit control"
    sleep 1
done
dc plane exec -T api python -c '
import os, psycopg
with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as connection:
    print("rows", connection.execute("""UPDATE "users" SET is_active = is_active WHERE false""").rowcount)
' > "$work/negative-audit-write.txt"
wait_quiet
worker_cid=$(dc plane ps -q worker)
docker logs --since "$since" "$worker_cid" > "$work/worker-log-negative-audit.txt" 2>&1
write_service_ips > "$work/service-ips-negative-audit.txt"
code=0
read_start_writes "$work/service-ips-negative-audit.txt" "$work/worker-log-negative-audit.txt" > "$work/start-writes-negative-audit.txt" 2>&1 || code=$?
[[ $code != 0 ]] && grep -q 'FAIL: unexpected startup write from api during the audit window: UPDATE users' \
    "$work/start-writes-negative-audit.txt" ||
    die "late api write was not reported during the audit window (exit $code)"
echo "ok negative control late startup write reported during the audit window"
switch stop > "$work/fence-negative-audit.txt" 2>&1

diff -u \
    <(docker run --rm --pull never --network none --entrypoint tail "hercules/backend:$HERCULES_TAG" -1 bin/docker-entrypoint-api.sh) \
    <(grep 'exec gunicorn' "$existing/existing.yml" | sed 's/^ *//; s/\$\$/$/g')
dc plane down -v
stack_started=
docker volume rm "${copied[@]}"
copied=()
rm -- "$state/plane.env" "$state/password"
fingerprint > "$work/fixture-after.txt"
diff -u "$work/fixture-before.txt" "$work/fixture-after.txt"
echo "PASS: Plane -> Hercules -> Plane round trip on a copy of the synthetic w2 fixture; this does not prove the installation"
