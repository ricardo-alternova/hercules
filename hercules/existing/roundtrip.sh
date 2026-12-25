#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: roundtrip.sh WORK (with WORK/images/images.txt from build.sh).
# Needs Docker Compose, GNU tools, curl, Python 3 and the stopped synthetic w2 fixture.
# Uses ports 8388/8743 on loopback. Only disposable copies receive writes.
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/switch.sh"
[[ $# == 1 ]] || die "Usage: roundtrip.sh WORK"
root=$(git -C "$existing" rev-parse --show-toplevel)
work=$(realpath -- "$1")
[[ $work != *[[:space:]]* && $work/ != "$root/"* ]] || die "WORK must be outside the checkout and contain no whitespace"
sha=$(git -C "$root" rev-parse HEAD)
export HERCULES_TAG=${sha:0:12}
base=http://localhost:8388
fixture=$HOME/.local/state/hercules/fixture
state=$work/state
project=hercules-w22-$$
umask 077
mkdir -- "$state"
exec > >(tee "$work/roundtrip.log") 2>&1

fixture_stopped() {
    [[ -z $(docker ps -q --filter label=com.docker.compose.project=hercules-fixture) ]] ||
        die "the kept fixture is running"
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
    rm -f -- "$state/plane.env" "$state/password" || result=1
    if ((result)); then echo "FAIL: round trip (exit $result), evidence in $work" >&2; fi
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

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

cp -- "$root"/deployments/cli/community/{docker-compose.yml,variables.env} "$state/"
install -m 600 "$fixture/password" "$state/password"
install -m 600 "$fixture/plane.env" "$state/plane.env"
sed -i -E "s@^(WEB_URL|CORS_ALLOWED_ORIGINS)=.*@\1=$base@; s/^LISTEN_HTTP_PORT=.*/LISTEN_HTTP_PORT=8388/; s/^LISTEN_HTTPS_PORT=.*/LISTEN_HTTPS_PORT=8743/" "$state/plane.env"
printf '%s\n' "$project" > "$state/project"
cat > "$state/copy.yml" <<'YAML'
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

switch() { bash "$existing/switch.sh" "$state" "$1"; }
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

# Wait for beat's startup transaction before taking the write log. Log operation and
# relation only, so task payloads and credentials never make it into evidence.
deadline=$((SECONDS + 45))
db=$(dc plane ps -q plane-db)
until docker logs --since "$since" "$db" 2>&1 | grep 'UPDATE "django_celery_beat_periodictask"' >/dev/null; do
    ((SECONDS < deadline)) || die "beat startup schedule writes were not observed"
    sleep 1
done
docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}} {{index .Config.Labels "com.docker.compose.service"}}' \
    $(dc plane ps -q "${apps[@]}") > "$work/service-ips.txt"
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
        sys.exit(f"FAIL: unexpected logged statement from {service}")
    operation, table = statement.groups()
    if not ((service == "beat-worker" and operation == "UPDATE" and table.startswith("django_celery_beat_"))
            or (service == "worker" and operation == "INSERT INTO" and table == "webhook_logs")):
        sys.exit(f"FAIL: unexpected startup write from {service}: {operation} {table}")
    counts[service, operation, table] += 1
for (service, operation, table), count in sorted(counts.items()):
    print(service, operation, table, count)
for service in ips.values():
    print(service, sum(count for (writer, _, _), count in counts.items() if writer == service), "writes")
if not any(service == "beat-worker" for service, _, _ in counts):
    sys.exit("FAIL: no attributed beat startup writes")
' "$work/service-ips.txt" > "$work/start-writes-hercules.txt"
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
write_control "UPDATE instances SET current_version='1.5.2'"
reject older-instance instance
write_control "UPDATE instances SET current_version='1.5.3'"
write_control "INSERT INTO django_migrations(app,name,applied) VALUES ('db','0126_negative_control',now())"
reject extra-applied migrations
write_control "DELETE FROM django_migrations WHERE app='db' AND name='0126_negative_control'"
write_control "CREATE INDEX negative_control_idx ON issues(name)"
reject added-index schema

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
echo "PASS: Plane -> Hercules -> Plane round trip"
