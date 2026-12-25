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
[[ $work != *[[:space:]]* && $work/ != "$root/"* ]] || die "WORK must be outside the checkout and contain no whitespace"
[[ -f $work/images/images.txt ]] || die "missing $work/images/images.txt; run build.sh for the current HEAD first"
sha=$(git -C "$root" rev-parse HEAD)
export HERCULES_TAG=${sha:0:12}
base=http://localhost:8388
fixture=$HOME/.local/state/hercules/fixture
state=$work/state
project=hercules-w22-$$
exec 8>>"/tmp/hercules-roundtrip-$UID.lock"
flock -n 8 || die "another round trip holds the port lock; wait for it to finish"
[[ ! -e $state ]] || die "WORK/state already exists; rerun with a fresh WORK directory"
umask 077
mkdir -- "$state"
exec > >(tee "$work/roundtrip.log") 2>&1

fixture_stopped() {
    [[ -z $(docker ps -q --filter label=com.docker.compose.project=hercules-fixture) ]] ||
        die "the kept fixture is running; stop it with: fixture.sh $fixture stop"
}

names=(pgdata redisdata uploads logs_api logs_worker logs_beat-worker logs_migrator rabbitmq_data proxy_config proxy_data silo_data)
declare -A sources
copied=()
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

fixture_lock=/tmp/hercules-fixture-$UID.lock
exec 7>>"$fixture_lock"
flock -n 7 || die "the kept fixture is locked by another run; wait for it to finish"
fixture_stopped
[[ -z $(ss -H -ltn '( sport = :8388 or sport = :8743 )') ]] || die "ports 8388 and 8743 must be free"
for volume in "${names[@]}"; do sources[$volume]=hercules-fixture_$volume; done
silo=$(docker ps -aq --filter label=com.docker.compose.project=hercules-fixture --filter label=com.docker.compose.service=plane-minio)
[[ -n $silo && $silo != *$'\n'* ]] || die "expected one kept fixture object store"
sources[silo_data]=$(docker inspect --format '{{range .Mounts}}{{if and (eq .Type "volume") (eq .Destination "/data")}}{{.Name}}{{end}}{{end}}' "$silo")
docker volume inspect "${sources[@]}" >/dev/null

# Use the cached pinned Postgres image's filesystem utilities in a disconnected container.
utility=$(sed -n 's/.*image: "\(postgres:[^"]*\)".*/\1/p' "$existing/../baseline/pin.yml")
fingerprint() {
    fixture_stopped
    sha256sum "$fixture/manifest.txt"
    local name hash
    for name in "${names[@]}"; do
        hash=$(docker run --rm --pull never --network none --entrypoint sh \
            --mount "type=volume,source=${sources[$name]},target=/source,readonly" "$utility" -ec '
            cd /source
            find . -exec stat -c "%n %f %u %g %Y" {} \; | LC_ALL=C sort
            find . -type l -exec ls -ld {} \; | LC_ALL=C sort
            find . -type f -exec sha256sum {} \; | LC_ALL=C sort' | sha256sum)
        printf '%s %s %s\n' "$name" "${sources[$name]}" "${hash%% *}"
    done
}
fingerprint > "$work/fixture-before.txt"
for name in "${names[@]}"; do
    dest=${project}_$name
    if docker volume inspect "$dest" >/dev/null 2>&1; then die "copy volume already exists: $dest"; fi
    docker volume create "$dest" >/dev/null
    copied+=("$dest")
    docker run --rm --pull never --network none --entrypoint sh \
        --mount "type=volume,source=${sources[$name]},target=/source,readonly" \
        --mount "type=volume,source=$dest,target=/copy" "$utility" -ec 'cp -a /source/. /copy/'
done
fingerprint > "$work/fixture-after-copy.txt"
diff -u "$work/fixture-before.txt" "$work/fixture-after-copy.txt"
flock -u 7

cp -- "$root"/deployments/cli/community/{docker-compose.yml,variables.env} "$state/"
cp -- "$existing/../baseline/pin.yml" "$state/pin.yml"
install -m 600 "$fixture/password" "$state/password"
install -m 600 "$fixture/plane.env" "$state/plane.env"
sed -i -E "s@^(WEB_URL|CORS_ALLOWED_ORIGINS)=.*@\1=$base@; s/^LISTEN_HTTP_PORT=.*/LISTEN_HTTP_PORT=8388/; s/^LISTEN_HTTPS_PORT=.*/LISTEN_HTTPS_PORT=8743/" "$state/plane.env"
printf '%s\n' "$project" > "$state/project"
cat > "$state/copy.yml" <<'YAML'
include:
  - pin.yml
x-hosts: &hosts
  extra_hosts: ["telemetry.plane.so:127.0.0.1", "api.github.com:127.0.0.1", "hooks.hercules.test:127.0.0.1", "docs.hercules.test:127.0.0.1"]
services:
  api: *hosts
  worker: *hosts
  beat-worker: *hosts
  live: *hosts
  web: *hosts
  space: *hosts
  admin: *hosts
  migrator: *hosts
  proxy:
    <<: *hosts
    ports: !override
      - {target: 80, published: 8388, host_ip: 127.0.0.1, protocol: tcp, mode: host}
      - {target: 443, published: 8743, host_ip: 127.0.0.1, protocol: tcp, mode: host}
  plane-db:
    command: postgres -c max_connections=1000 -c log_statement=mod -c "log_line_prefix=%m %h "
  plane-minio:
    volumes: ["silo_data:/data"]
volumes:
YAML
for name in "${names[@]}"; do
    printf '  %s: {external: true, name: %s_%s}\n' "$name" "$project" "$name" >> "$state/copy.yml"
done

check_config() {
    dc "$1" config --format json | python3 -c '
import json, sys
file = sys.argv[1]
services = json.load(sys.stdin)["services"]
hosts = {"telemetry.plane.so", "api.github.com", "hooks.hercules.test", "docs.hercules.test"}
for name in ("api", "worker", "beat-worker", "live", "web", "space", "admin", "proxy", "migrator"):
    if name not in services:
        continue
    mappings = dict(host.split("=", 1) for host in services[name].get("extra_hosts", []))
    for host in sorted(hosts):
        if mappings.get(host) != "127.0.0.1":
            sys.exit(f"error: {file} must map {host} to 127.0.0.1 on {name}")
for name, service in services.items():
    for port in service.get("ports", []):
        ip = port.get("host_ip")
        if ip != "127.0.0.1":
            sys.exit(f"error: {file} must publish ports on 127.0.0.1, found {ip} on {name}")
' "$state/copy.yml"
}
switch() {
    if [[ $1 != stop ]]; then check_config "$1"; fi
    bash "$existing/switch.sh" "$state" "$1"
}
checkpoint() { python3 -B "$existing/parity.py" checkpoint "$project" "$work/$1"; }
compare() { python3 -B "$existing/parity.py" compare "$work/$1" "$work/$2" > "$work/compare-$1-$2.txt"; }
preflight() { python3 "$existing/preflight.py" "$project" "${1:-$existing/v1.5.3.txt}"; }

ready() {
    local deadline=$((SECONDS + 300)) code
    until code=$(curl --noproxy '*' -sS --max-time 2 -o /dev/null -w '%{http_code}' "$base/api/instances/" 2>/dev/null) && [[ $code == 200 ]]; do
        ((SECONDS < deadline)) || die "API unavailable after 300 s at $base/api/instances/ (HTTP ${code:-none})"
        sleep 2
    done
}
hosts() {
    local name
    for name in "${apps[@]}"; do
        dc plane exec -T "$name" sh -ec '
            for host; do
                addresses=$(getent hosts "$host" | awk "{print \$1}" | sort -u)
                test "$addresses" = 127.0.0.1 || { echo "unexpected addresses for $host: $addresses"; exit 1; }
            done' _ telemetry.plane.so api.github.com hooks.hercules.test docs.hercules.test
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
    local ips=$1
    docker logs --since "$since" "$db" 2>&1 | python3 -c '
import collections, re, sys
ips = dict(line.split() for line in open(sys.argv[1]))
counts = collections.Counter()
for line in sys.stdin:
    match = re.match(r"\S+ \S+ \S+ (\S+) LOG:  (?:statement|execute [^:]*): (.*)", line)
    if not match:
        continue
    ip, sql = match.groups()
    if ip == "[local]" and sql.strip().rstrip(";") == "UPDATE instances SET instance_name = instance_name WHERE false":
        # The read-only preflight must independently prove this exact probe was rejected.
        continue
    if sql.strip().upper() in {"BEGIN", "COMMIT", "ROLLBACK"}:
        continue
    statement = re.match(r"(UPDATE|INSERT INTO|DELETE FROM) \"([a-z0-9_]+)\"", sql, re.I)
    service = ips.get(ip, ip)
    if not statement:
        sys.exit(f"FAIL: unexpected logged statement from {service} during the audit window")
    operation, table = statement.groups()
    if not ((service == "beat-worker" and operation == "UPDATE" and table.startswith("django_celery_beat_"))
            or (service == "worker" and operation == "INSERT INTO" and table == "webhook_logs")):
        sys.exit(f"FAIL: unexpected startup write from {service} during the audit window: {operation} {table}")
    counts[service, operation, table] += 1
for (service, operation, table), count in sorted(counts.items()):
    print(service, operation, table, count)
for service in ips.values():
    print(service, sum(count for (writer, _, _), count in counts.items() if writer == service), "writes")
if not any(service == "beat-worker" for service, _, _ in counts):
    sys.exit("FAIL: no beat-worker schedule updates seen during the audit window")
' "$ips"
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
    ((SECONDS < deadline)) || die "data services unavailable after 60 s"
    sleep 2
done
checkpoint c0
switch plane
ready
hosts
write_step p1 c1

migrator=$(dc plane ps -aq migrator)
migrator_start=$(docker inspect --format '{{.State.StartedAt}}' "$migrator")
since=$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)
switch hercules > "$work/preflight-before-hercules.txt" 2>&1
ready
hosts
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
write_service_ips > "$work/service-ips.txt"
read_start_writes "$work/service-ips.txt" > "$work/start-writes-hercules.txt"
write_step h c2
python3 "$existing/preflight.py" "$project" "$existing/v1.5.3.txt" "hercules/backend:$HERCULES_TAG" > "$work/preflight-after-hercules.txt"
diff -u "$work/c1/instance.txt" "$work/c2/instance.txt"

switch plane
ready
hosts
write_step p2 c3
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
    for table, identity in (("issues", entry["item"]), ("issue_comments", entry["comment"]), ("file_assets", entry["attachment"]),
                            ("file_assets", entry["image"])):
        assert f"{table} {identity}" in new_ids, (step, table, identity)
    limits = {**required, **incidental}
    if step == "h":
        limits.update(project_members=1, project_user_properties=1)
        assert added["project_members"] == 1, (step, added)
    assert all(added[table] == n for table, n in required.items()), (step, added)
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
    assert additions - assets == {f"{member} {entry['role']} true true"}, (step, additions)
    objects = facts(index, "objects") - facts(before, "objects")
    expected_objects = set()
    for key in ("attachment", "image"):
        asset, = [row for row in assets if row.split()[1] == entry[key]]
        assert asset.endswith(" true true"), (step, asset)
        expected_objects.add(f"object {asset.split()[2]} {entry[key + '_sha256']}")
    assert len(assets) == 2 and objects == expected_objects, (step, assets, objects)
    print(f"ok {step} exact membership, asset, object and allowed row deltas")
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
sed -i 's/"hooks.hercules.test:127.0.0.1", //' "$state/copy.yml"
code=0
check_config plane > "$work/refused-config-host.txt" 2>&1 || code=$?
[[ $code != 0 ]] && grep -qF "error: $state/copy.yml must map hooks.hercules.test to 127.0.0.1 on api" "$work/refused-config-host.txt" ||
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
containers_before=$(docker ps -aq | sort)
bash "$existing/switch.sh" "$work/site" stop > "$work/site-stop.txt" 2>&1 || die "site overlay stop was refused"
write_control "INSERT INTO django_migrations(app,name,applied) VALUES ('db','0126_site_control',now())"
code=0
bash "$existing/switch.sh" "$work/site" hercules > "$work/site-preflight.txt" 2>&1 || code=$?
write_control "DELETE FROM django_migrations WHERE app='db' AND name='0126_site_control'"
[[ $code == 2 ]] && grep -q '^REFUSED migrations:' "$work/site-preflight.txt" &&
    ! grep -q 'must map\|must publish' "$work/site-preflight.txt" ||
    die "site overlay switch did not reach preflight refusal as expected (exit $code)"
containers_after=$(docker ps -aq | sort)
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
hosts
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
write_service_ips > "$work/service-ips-negative-audit.txt"
code=0
read_start_writes "$work/service-ips-negative-audit.txt" > "$work/start-writes-negative-audit.txt" 2>&1 || code=$?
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
