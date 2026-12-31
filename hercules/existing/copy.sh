#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Shared rehearsal setup, sourced after switch.sh. The caller owns cleanup.
names=(pgdata redisdata uploads logs_api logs_worker logs_beat-worker logs_migrator rabbitmq_data proxy_config proxy_data silo_data)
declare -A sources
copied=()
data+=(collector)
# The SI-4 collector answers as each of these vendor hosts; check_vendor_hosts fails when built code names another.
vendor_hosts=(telemetry.plane.so api.github.com plane.so api.plane.so app.plane.so cdn.plane.so developers.plane.so
    docs.plane.so forum.plane.so go.plane.so mailer.plane.so media.docs.plane.so sites.plane.so smtp.plane.so status.plane.so)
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
    [[ -n $backend ]] || die "no api image in $state/pin.yml (the SI-4 collector runs that image); recreate WORK from a clean run"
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
    ulimits: {nofile: 70000}
    networks:
      rehearsal:
        aliases: [$(IFS=,; echo "${vendor_hosts[*]}")]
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
  edge:
    driver_opts: {com.docker.network.bridge.enable_ip_masquerade: "false"}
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
vendors = set(sys.argv[3].split())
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
for name in sorted(edge):
    if (networks[name].get("driver_opts") or {}).get("com.docker.network.bridge.enable_ip_masquerade") != "false":
        sys.exit(f"error: {file} must set com.docker.network.bridge.enable_ip_masquerade=false on {name}, or the proxy can reach outside")
for name, service in services.items():
    attached = set(service.get("networks") or {})
    if name == "proxy":
        if not (attached & internal) or not (attached & edge):
            sys.exit(f"error: {file} must attach proxy to the internal and edge networks")
    elif not attached or attached - internal:
        sys.exit(f"error: {file} must attach {name} only to the internal network")
collector_networks = services["collector"]["networks"]
missing = " ".join(sorted(vendors - set(next(iter(collector_networks.values())).get("aliases") or [])))
if len(collector_networks) != 1:
    missing = " ".join(sorted(vendors))
if missing:
    sys.exit(f"error: {file} must give collector the aliases {missing} on the internal network, or vendor traffic is not caught")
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
' "$state/copy.yml" "$state/plane.env" "${vendor_hosts[*]}"
}

check_copy_hosts() {
    local collector service
    collector=$(dc plane ps -q collector)
    [[ -z $collector ]] || collector=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$collector")
    [[ -n $collector ]] || die "collector is not running in $project; see: docker compose -p $project logs collector"
    for service in "${apps[@]}"; do
        dc plane exec -T "$service" sh -ec '
            collector=$1 vendors=" $2 "
            shift 2
            for host; do
                expected=127.0.0.1
                case "$vendors" in *" $host "*) expected=$collector;; esac
                addresses=$(getent hosts "$host" | awk "{print \$1}" | sort -u)
                test "$addresses" = "$expected" || {
                    echo "unexpected addresses for $host: $addresses (expected $expected)" >&2
                    exit 1
                }
            done' _ "$collector" "${vendor_hosts[*]}" "${vendor_hosts[@]}" hooks.hercules.test docs.hercules.test ||
            die "$service has an unexpected vendor or fixture host mapping"
    done
}

collector_log() {
    local logs
    logs=$(dc plane logs --no-color --no-log-prefix collector) || return
    sed -n '/^CONNECT /p' <<< "$logs"
}

# Every vendor hostname in the built images must be one the collector answers as (ruling 104).
check_vendor_hosts() {
    local image line name path result=0 found=$work/vendor-hosts
    local -A pids=() seen=()
    mkdir -p -- "$found"
    for image; do
        docker run --rm --pull never --network none --entrypoint sh "$image" -c '
            for dir in /*; do case $dir in /proc|/sys|/dev) ;; *) set -- "$@" "$dir";; esac; done
            grep -rliF -e plane.so -e api.github.com "$@" 2>/dev/null |
                xargs -r grep -IioE "(^|[^a-z0-9.-])(([a-z0-9-]+\.)*plane\.so|api\.github\.com)" 2>/dev/null
            exit 0' > "$found/${image//[\/:]/_}.txt" &
        pids[$image]=$!
    done
    for image in "${!pids[@]}"; do
        wait "${pids[$image]}" || { echo "SI-4 FAIL harness: could not search $image for vendor hosts; Hercules not judged"; result=1; }
    done
    ((result == 0)) || return 1
    for image; do
        while IFS= read -r line; do
            name=${line##*:} path=${line%:*}
            name=${name,,} name=${name##*[^a-z0-9.-]}
            [[ -z ${seen[$name]:-} ]] || continue
            seen[$name]="$image $path"
            if [[ " ${vendor_hosts[*]} " != *" $name "* ]]; then
                echo "SI-4 FAIL harness: vendor host $name found in $image $path is not mapped to the collector; add it to the collector aliases (vendor_hosts in hercules/existing/copy.sh)"
                result=1
            fi
        done < "$found/${image//[\/:]/_}.txt"
    done
    ((result == 0)) || return 1
    echo "SI-4 vendor hosts in the built images: ${#seen[@]} names, all answered by the collector"
}

# Scan only the browser bundles, including their dependency data.
check_bundle_hosts() {
    local image hits line name path app
    for image; do
        hits=$(docker run --rm --pull never --network none --entrypoint sh "$image" -c '
            cd /usr/share/caddy/html || exit 2
            grep -rioE "cdn\.jsdelivr\.net|github\.githubassets\.com|unpkg\.com|cdnjs\.cloudflare\.com|fonts\.(googleapis|gstatic)\.com" .
            result=$?
            [ "$result" -le 1 ]') ||
            { echo "SI-4 FAIL harness: could not search $image for bundle hosts; Hercules not judged"; return 1; }
        if [[ -n $hits ]]; then
            line=${hits%%$'\n'*}
            name=${line##*:} path=${line%:*}
            app=${image#hercules/}
            echo "SI-4 FAIL product: the ${app%%:*} bundle names $name (${path#./}); a third-party image or data host would load in the browser, do not push"
            return 1
        fi
    done
    echo "SI-4 bundle hosts: web and admin bundles name no CDN host"
}

# W7.2: through the proxy, the web and admin apps' text files arrive compressed as the browser asks; a range, an
# image and the API (Django's own gzip) are left as they were. Every answer must be the app's 200, not a 404 or a 502.
check_compression() {
    local base=$1 prefix index entry css h web_entry=
    headers() { curl --noproxy '*' -sS --max-time 10 -o /dev/null -D - "${@:2}" "$base$1" | tr -d '\r' | tr '[:upper:]' '[:lower:]'; }
    ok() { [[ $h =~ ^http/[0-9.]+\ 200 ]]; }
    encoded() { h=$(headers "$1" -H "Accept-Encoding: $3") && ok && grep -qxE "content-encoding: $2" <<< "$h"; }
    for prefix in '' /god-mode; do
        index=$(curl --noproxy '*' -fsS --max-time 10 "$base$prefix/") || { echo "compression FAIL harness: no index at $base$prefix/"; return 1; }
        entry=$(grep -oE "$prefix/assets/entry\.client-[A-Za-z0-9_-]+\.js" <<< "$index" | head -1)
        css=$(grep -oE "$prefix/assets/root-[A-Za-z0-9_-]+\.css" <<< "$index" | head -1)
        [[ -n $entry && -n $css ]] || { echo "compression FAIL harness: $prefix/ names no entry script or stylesheet"; return 1; }
        encoded "$entry" zstd 'zstd, gzip' || { echo "compression FAIL product: $entry is not served with zstd"; return 1; }
        encoded "$entry" gzip gzip || { echo "compression FAIL product: $entry is not served with gzip to a gzip-only browser"; return 1; }
        encoded "$css" '(zstd|gzip)' 'zstd, gzip' || { echo "compression FAIL product: $css is not compressed"; return 1; }
        web_entry=${web_entry:-$entry}
    done
    h=$(headers "$web_entry" -H 'Accept-Encoding: zstd, gzip' -H 'Range: bytes=0-99')
    [[ $h =~ ^http/[0-9.]+\ 206 && $h == *'content-range: bytes 0-99/'* && $h != *content-encoding:* ]] ||
        { echo "compression FAIL product: a range request for $web_entry is not a plain 206"; return 1; }
    h=$(headers /icons/icon-192x192.png -H 'Accept-Encoding: zstd, gzip')
    ok && [[ $h != *content-encoding:* ]] ||
        { echo "compression FAIL product: an already-compressed image is compressed again or not served"; return 1; }
    h=$(headers /api/instances/ -H 'Accept-Encoding: zstd, gzip')
    ok && [[ $h != *'content-encoding: zstd'* ]] ||
        { echo "compression FAIL product: the API is compressed outside Django or not served"; return 1; }
    echo "compression: web and admin scripts and styles zstd or gzip as asked; ranges, images and the API unchanged"
}

si4_verdict() {
    local before=$1 after=$2 peer=$3 count=$4 planted real line port host from received
    planted=$(printf '%s\n' "CONNECT port=443 from=$peer host=telemetry.plane.so planted=yes" \
        "CONNECT port=8443 from=$peer host=api.github.com planted=yes" | LC_ALL=C sort)
    # after already holds the lines seen before; add any before line it lacks, never count one twice.
    real=$({ printf '%s\n' "$after"; grep -Fxv -f <(printf '%s\n' "$after") <<< "$before"; } |
        grep -Fxv -f <(printf '%s\n' "$planted") | sed '/^$/d' || :)
    if [[ -n $real ]]; then
        echo "SI-4 FAIL product: $(wc -l <<< "$real") vendor connections from Hercules (sources below); a Hercules service reports out, do not push"
        while IFS= read -r line; do
            port=${line#*port=} port=${port%% *} host=${line#*host=} host=${host%% *} from=${line#*from=} from=${from%% *}
            echo "SI-4 FAIL product: connection to $host:$port from $from"
        done <<< "$real"
        return 1
    fi
    received=$(grep -Fx -f <(printf '%s\n' "$planted") <<< "$after" | LC_ALL=C sort || :)
    if [[ $received != "$planted" ]]; then
        echo "SI-4 FAIL harness: planted connections reached the collector $(grep -c . <<< "$received" || :) of 2; Hercules not judged, check the collector (docker compose -p $project logs collector)"
        return 1
    fi
    echo "SI-4 PASS: telemetry on, $count scheduled tasks ran, 0 vendor connections; planted test connections received 2 of 2"
}

run_si4() {
    local task tasks expected_count id ids=() names=() index deadline logs activity before after peer service address
    dc plane exec -T plane-db psql -h /var/run/postgresql -w -U plane -d plane -XqtA -v ON_ERROR_STOP=1 \
        -c 'UPDATE instances SET is_telemetry_enabled=true' || return
    tasks=$(dc plane exec -T api python -c 'from plane.celery import app; print(*sorted({entry["task"] for entry in app.conf.beat_schedule.values()}), sep="\n")') || return
    [[ -n $tasks ]] || { echo "SI-4 FAIL harness: no scheduled tasks found; Hercules not judged, see compat.log"; return 1; }
    expected_count=$(wc -l <<< "$tasks")
    while IFS= read -r task; do
        id=$(dc plane exec -T api celery -A plane call "$task" </dev/null) || return
        [[ $id =~ ^[0-9a-f-]{36}$ ]] || { echo "SI-4 FAIL harness: no task ID for $task; Hercules not judged, see compat.log"; return 1; }
        ids+=("$id")
        names+=("$task")
        printf 'SI-4 dispatched %s %s\n' "$task" "$id"
    done <<< "$tasks"
    printf 'SI-4 dispatched all %s scheduled tasks\n' "$expected_count"
    deadline=$((SECONDS + 90))
    while :; do
        logs=$(dc plane logs --no-color --no-log-prefix worker) || return
        for index in "${!ids[@]}"; do
            if [[ $logs != *"[${ids[$index]}] received"* ]]; then
                if ((SECONDS >= deadline)); then
                    echo "SI-4 FAIL harness: worker did not receive task ${names[$index]} within 90 s; Hercules not judged, see compat.log"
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
            echo "SI-4 FAIL harness: worker did not finish its tasks within 90 s; Hercules not judged, see compat.log"
            return 1
        fi
        sleep 1
    done
    before=$(collector_log) || return
    peer=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$(dc plane ps -q worker)") || return
    dc plane exec -T worker python - <<'PY_CONTROL' || return
import socket

# The second goes to an unusual port, so every run proves the collector hears any TCP port.
for host, port in (("telemetry.plane.so", 443), ("api.github.com", 8443)):
    with socket.create_connection((host, port), timeout=5) as conn:
        conn.sendall(f"hercules-si4-planted {host}".encode())
        conn.shutdown(socket.SHUT_WR)
        conn.recv(1)
PY_CONTROL
    after=$(collector_log) || return
    if si4_verdict "$before" "$after" "$peer" "$expected_count"; then
        return 0
    fi
    for service in "${apps[@]}" migrator; do
        id=$(dc plane ps -aq "$service")
        [[ -n $id ]] || continue
        address=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$id")
        if [[ -n $address && $after == *"from=$address "* ]]; then
            printf 'SI-4 source %s = %s\n' "$address" "$service"
        fi
    done
    return 1
}
