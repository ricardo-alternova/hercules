#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Shared rehearsal setup, sourced after switch.sh. The caller owns cleanup.
names=(pgdata redisdata uploads logs_api logs_worker logs_beat-worker logs_migrator rabbitmq_data proxy_config proxy_data silo_data)
declare -A sources
copied=()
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
    local fixture_lock silo volume name dest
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
    cat > "$state/copy.yml" <<YAML
include:
  - pin.yml
x-hosts: &hosts
  extra_hosts: ["telemetry.plane.so:127.0.0.1", "api.github.com:127.0.0.1", "hooks.hercules.test:127.0.0.1", "docs.hercules.test:127.0.0.1"]
  networks: [rehearsal]
x-isolated: &isolated
  networks: [rehearsal]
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
hosts = {"telemetry.plane.so", "api.github.com", "hooks.hercules.test", "docs.hercules.test"}
required = {"api", "worker", "beat-worker", "live", "web", "space", "admin", "proxy", "plane-db", "plane-redis", "plane-mq", "plane-minio"}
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
