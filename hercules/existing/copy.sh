#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Shared rehearsal setup, sourced after switch.sh. The caller owns cleanup.
names=(pgdata redisdata uploads logs_api logs_worker logs_beat-worker logs_migrator rabbitmq_data proxy_config proxy_data silo_data)
declare -A sources
copied=()
data+=(collector)
fixture_manifest_hash=
fixture_stopped() {
    local running
    running=$(docker ps -q --filter "label=com.docker.compose.project=$source_project")
    if [[ -n $running ]]; then
        if [[ $source_project == hercules-fixture ]]; then
            die "the kept fixture is running; stop it with: fixture.sh $fixture stop"
        fi
        die "source $source_project is running; stop it before copying"
    fi
}

# Use the cached pinned Postgres image's filesystem utilities in a disconnected container.
utility=$(sed -n 's/.*image: "\(postgres:[^"]*\)".*/\1/p' "$existing/../baseline/pin.yml")
fingerprint() {
    fixture_stopped
    if [[ $source_project == hercules-fixture ]]; then sha256sum "$fixture/manifest.txt"; fi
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
prepare_copy() {
    local fixture_lock silo volume name dest backend
    fixture_lock=/tmp/$source_project-$UID.lock
    exec 7>>"$fixture_lock"
    flock -n 7 || die "source $source_project is locked by another run; wait for it to finish"
    fixture_stopped
    if [[ $source_project == hercules-fixture ]]; then
        fixture_manifest_hash=$(sha256sum "$fixture/manifest.txt" | awk '{print $1}')
    fi
    local listeners
    listeners=$(ss -H -ltn "( sport = :$http_port or sport = :$https_port )")
    [[ -z $listeners ]] || die "ports $http_port and $https_port must be free"
    for volume in "${names[@]}"; do sources[$volume]=${source_project}_$volume; done
    silo=$(docker ps -aq --filter label=com.docker.compose.project=$source_project --filter label=com.docker.compose.service=plane-minio)
    [[ -n $silo && $silo != *$'\n'* ]] || die "expected one object store for source $source_project"
    sources[silo_data]=$(docker inspect --format '{{range .Mounts}}{{if and (eq .Type "volume") (eq .Destination "/data")}}{{.Name}}{{end}}{{end}}' "$silo")
    docker volume inspect "${sources[@]}" >/dev/null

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
    cp -- "$existing/../baseline/pin.yml" "$state/pin.yml"
    if [[ $source_project == hercules-fixture ]]; then install -m 600 "$fixture/password" "$state/password"; fi
    install -m 600 "$fixture/plane.env" "$state/plane.env"
    python3 -I - "$state/plane.env" "$base" "$http_port" "$https_port" <<'PY'
import sys
path, base, http_port, https_port = sys.argv[1:]
forced = {
    "WEB_URL": base, "CORS_ALLOWED_ORIGINS": base,
    "LISTEN_HTTP_PORT": http_port, "LISTEN_HTTPS_PORT": https_port,
    "SITE_ADDRESS": ":80", "CERT_EMAIL": "", "CERT_ACME_DNS": "",
    # Caddy's acme_ca directive rejects an empty argument; point it at unreachable loopback so a
    # domain-configured copy never uses its old CA or contacts ACME.
    "CERT_ACME_CA": "http://127.0.0.1:1/directory",
}
lines = open(path, encoding="utf-8").read().splitlines()
seen = set()
out = []
for line in lines:
    key = line.partition("=")[0]
    if key in forced:
        out.append(f"{key}={forced[key]}")
        seen.add(key)
    elif key.startswith("EMAIL_") or key in ("ENABLE_SMTP", "DEFAULT_FROM_EMAIL"):
        out.append("ENABLE_SMTP=0" if key == "ENABLE_SMTP" else f"{key}=")
        seen.add(key)
    else:
        out.append(line)
for key, value in forced.items():
    if key not in seen:
        out.append(f"{key}={value}")
if "ENABLE_SMTP" not in seen:
    out.append("ENABLE_SMTP=0")
with open(path, "w", encoding="utf-8") as f:
    f.write("\n".join(out) + "\n")
PY
    printf '%s\n' "$project" > "$state/project"
    backend=$(sed -n 's/^  api: .*image: "\([^"]*\)".*/\1/p' "$state/pin.yml")
    [[ -n $backend ]] || die "missing backend image in $state/pin.yml"
    cat > "$state/copy.yml" <<YAML
include:
  - pin.yml
x-hosts: &hosts
  extra_hosts: !override ["hooks.hercules.test:127.0.0.1", "docs.hercules.test:127.0.0.1"]
  networks: [rehearsal]
x-isolated: &isolated
  networks: [rehearsal]
services:
  collector:
    image: "$backend"
    entrypoint: ["python", "-u", "/collector.py"]
    volumes: ["$existing/collector.py:/collector.py:ro"]
    networks:
      rehearsal:
        aliases: [telemetry.plane.so, api.github.com]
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
    networks: [rehearsal, edge]
    ports: !override
      - {target: 80, published: $http_port, host_ip: 127.0.0.1, protocol: tcp, mode: host}
      - {target: 443, published: $https_port, host_ip: 127.0.0.1, protocol: tcp, mode: host}
  plane-db:
    <<: *isolated
    command: postgres -c max_connections=1000 -c log_statement=mod -c "log_line_prefix=%m %h "
  plane-redis: *isolated
  plane-mq: *isolated
  plane-minio:
    <<: *isolated
    volumes: ["silo_data:/data"]
networks:
  rehearsal:
    internal: true
  edge: {}
volumes:
YAML
    for name in "${names[@]}"; do
        printf '  %s: {external: true, name: %s_%s}\n' "$name" "$project" "$name" >> "$state/copy.yml"
    done
    flock -u 7
}

check_config() {
    dc "$1" config --format json | python3 -c '
import json, sys
file, env_file = sys.argv[1], sys.argv[2]
data = json.load(sys.stdin)
services = data["services"]
vendors = {"telemetry.plane.so", "api.github.com"}
hosts = {"hooks.hercules.test", "docs.hercules.test"}
required = {"collector", "api", "worker", "beat-worker", "live", "web", "space", "admin", "proxy", "plane-db", "plane-redis", "plane-mq", "plane-minio"}
for name in sorted(required):
    if name not in services:
        sys.exit(f"error: {file} is missing service {name}")
for name in ("api", "worker", "beat-worker", "live", "web", "space", "admin", "proxy", "migrator"):
    if name not in services:
        continue
    mappings = dict(host.split("=", 1) for host in services[name].get("extra_hosts", []))
    for host in sorted(hosts):
        if mappings.get(host) != "127.0.0.1":
            sys.exit(f"error: {file} must map {host} to 127.0.0.1 on {name}")
for name, service in services.items():
    mappings = dict(host.split("=", 1) for host in service.get("extra_hosts", []))
    for host in sorted(vendors & mappings.keys()):
        sys.exit(f"error: {file} must not map vendor host {host} in extra_hosts on {name}")
networks = data.get("networks", {})
internal = {name for name, cfg in networks.items() if cfg.get("internal")}
edge = set(networks) - internal
if not internal or not edge:
    sys.exit(f"error: {file} must define an internal rehearsal network and an edge network")
for name, service in services.items():
    attached = set(service.get("networks") or {})
    if name == "proxy":
        if not (attached & internal) or not (attached & edge):
            sys.exit(f"error: {file} must attach proxy to the internal and edge networks")
    elif not attached or attached - internal:
        sys.exit(f"error: {file} must attach {name} only to the internal network")
collector_networks = services["collector"]["networks"]
if len(collector_networks) != 1 or not vendors <= set(
    next(iter(collector_networks.values())).get("aliases", [])
):
    sys.exit(f"error: {file} must give collector both vendor aliases on the internal network")
for name, service in services.items():
    for port in service.get("ports", []):
        ip = port.get("host_ip")
        if name != "proxy":
            sys.exit(f"error: {file} must publish ports only on proxy, found one on {name}")
        if ip != "127.0.0.1":
            sys.exit(f"error: {file} must publish ports on 127.0.0.1, found {ip} on {name}")
proxy_env = services["proxy"].get("environment") or {}
for key, want in (("SITE_ADDRESS", ":80"), ("CERT_EMAIL", ""), ("CERT_ACME_CA", "http://127.0.0.1:1/directory"), ("CERT_ACME_DNS", "")):
    if str(proxy_env.get(key) or "") != want:
        sys.exit(f"error: {file} must set {key}={want!r} on proxy, found {proxy_env.get(key)!r}")
env = {}
for line in open(env_file, encoding="utf-8").read().splitlines():
    if "=" in line and not line.startswith("#"):
        key, value = line.split("=", 1)
        env[key.strip()] = value
for key, want in (("SITE_ADDRESS", ":80"), ("CERT_EMAIL", ""), ("CERT_ACME_CA", "http://127.0.0.1:1/directory"), ("CERT_ACME_DNS", ""), ("ENABLE_SMTP", "0")):
    if env.get(key) != want:
        sys.exit(f"error: {env_file} must set {key}={want!r}, found {env.get(key)!r}")
for key, value in env.items():
    if key.startswith(("EMAIL_", "DEFAULT_FROM_EMAIL")) and value:
        sys.exit(f"error: {env_file} must clear {key}")
' "$state/copy.yml" "$state/plane.env"
}

check_copy_hosts() {
    local collector service
    collector=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$(dc plane ps -q collector)")
    [[ -n $collector ]] || die "collector has no internal address"
    for service in "${apps[@]}"; do
        dc plane exec -T "$service" sh -ec '
            collector=$1
            shift
            for host; do
                expected=127.0.0.1
                case "$host" in telemetry.plane.so|api.github.com) expected=$collector;; esac
                addresses=$(getent hosts "$host" | awk "{print \$1}" | sort -u)
                test "$addresses" = "$expected" || {
                    echo "unexpected addresses for $host: $addresses (expected $expected)" >&2
                    exit 1
                }
            done' _ "$collector" telemetry.plane.so api.github.com hooks.hercules.test docs.hercules.test ||
            die "$service has an unexpected vendor or fixture host mapping"
    done
}

collector_log() {
    local logs
    logs=$(dc plane logs --no-color --no-log-prefix collector) || return
    sed -n '/^CONNECT /p' <<< "$logs"
}

si4_verdict() {
    local before=$1 after=$2 peer=$3 expected
    expected=$(printf '%s\n' "CONNECT port=443 from=$peer host=api.github.com control=yes" \
        "CONNECT port=443 from=$peer host=telemetry.plane.so control=yes")
    if [[ -z $before && $(LC_ALL=C sort <<< "$after") == "$expected" ]]; then
        echo "SI-4 PASS (0 vendor connections; control 2 of 2)"
    else
        echo "SI-4 FAIL (expected no vendor connections and exactly two worker controls)"
        printf '%s\n' "$after"
        return 1
    fi
}

run_si4() {
    local task tasks expected_count id ids=() deadline logs activity before after peer service address
    dc plane exec -T plane-db psql -h /var/run/postgresql -w -U plane -d plane -XqtA -v ON_ERROR_STOP=1 \
        -c 'UPDATE instances SET is_telemetry_enabled=true' || return
    tasks=$(dc plane exec -T api python -c 'from plane.celery import app; print(*sorted({entry["task"] for entry in app.conf.beat_schedule.values()}), sep="\n")') || return
    [[ -n $tasks ]] || { echo "SI-4 FAIL (no scheduled tasks found)"; return 1; }
    expected_count=$(wc -l <<< "$tasks")
    while IFS= read -r task; do
        id=$(dc plane exec -T api celery -A plane call "$task" </dev/null) || return
        [[ $id =~ ^[0-9a-f-]{36}$ ]] || { echo "SI-4 FAIL (no task ID for $task)"; return 1; }
        ids+=("$id")
        printf 'SI-4 dispatched %s %s\n' "$task" "$id"
    done <<< "$tasks"
    if (( ${#ids[@]} != expected_count )); then
        printf 'SI-4 FAIL (dispatched %s of %s scheduled tasks)\n' "${#ids[@]}" "$expected_count"
        return 1
    fi
    printf 'SI-4 dispatched all %s scheduled tasks\n' "$expected_count"
    deadline=$((SECONDS + 90))
    while :; do
        logs=$(dc plane logs --no-color --no-log-prefix worker) || return
        for id in "${ids[@]}"; do
            if [[ $logs != *"[$id] received"* ]]; then
                if ((SECONDS >= deadline)); then
                    echo "SI-4 FAIL (worker did not receive task $id)"
                    return 1
                fi
                sleep 1
                continue 2
            fi
        done
        activity=$(dc plane exec -T worker celery -A plane inspect active --json) || return
        if python3 -c 'import json,sys; workers=json.load(sys.stdin); sys.exit(not workers or any(workers.values()))' <<< "$activity"; then
            break
        fi
        if ((SECONDS >= deadline)); then
            echo "SI-4 FAIL (worker did not become idle)"
            return 1
        fi
        sleep 1
    done
    before=$(collector_log) || return
    peer=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$(dc plane ps -q worker)") || return
    dc plane exec -T worker python - <<'PY_CONTROL' || return
import socket

for host in ("telemetry.plane.so", "api.github.com"):
    with socket.create_connection((host, 443), timeout=5) as conn:
        conn.sendall(f"hercules-si4-control {host}".encode())
        conn.shutdown(socket.SHUT_WR)
        conn.recv(1)
PY_CONTROL
    after=$(collector_log) || return
    if si4_verdict "$before" "$after" "$peer"; then
        return 0
    fi
    for service in "${apps[@]}" migrator; do
        id=$(dc plane ps -aq "$service")
        [[ -n $id ]] || continue
        address=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$id")
        if [[ -n $address && $after == *"from=$address "* ]]; then
            printf 'SI-4 peer %s = %s\n' "$address" "$service"
        fi
    done
    return 1
}
