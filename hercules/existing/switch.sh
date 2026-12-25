#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: switch.sh STATE stop|plane|hercules
# STATE holds project (compose project name), docker-compose.yml and variables.env (stock
# community stack), plane.env and copy.yml (site or rehearsal overlay). Set HERCULES_TAG
# to the local source image tag for Hercules. Fence before switching. Data services stay up.
# Stop prints the queue and exit state. Hercules requires preflight PASS before starting.
set -euo pipefail

existing=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
apps=(api worker beat-worker live web space admin proxy)
data=(plane-db plane-redis plane-mq plane-minio)
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

dc() (
    local mode=$1 key
    shift
    while IFS== read -r key _; do
        if [[ $key =~ ^[A-Z][A-Z0-9_]*$ && $key != HERCULES_TAG ]]; then unset "$key"; fi
    done < "$state/variables.env"
    unset COMPOSE_PROFILES
    local files=(-f "$state/docker-compose.yml" -f "$existing/../baseline/pin.yml" -f "$state/copy.yml")
    if [[ $mode == hercules ]]; then files+=(-f "$existing/existing.yml"); fi
    docker compose -p "$project" --env-file "$state/plane.env" "${files[@]}" "$@"
)

psql() {
    dc plane exec -T -e PGOPTIONS='-c default_transaction_read_only=on' plane-db \
        psql -h /var/run/postgresql -w -U plane -d plane -XqtA -v ON_ERROR_STOP=1 -c "$1"
}

connections() {
    psql "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid() AND backend_type='client backend'"
}

fenced() {
    [[ -z $(dc plane ps -q "${apps[@]}" migrator) ]] && [[ $(connections) == 0 ]]
}

check_config() {
    dc "$1" config --format json | python3 -c '
import json, sys
services = json.load(sys.stdin)["services"]
hosts = {"telemetry.plane.so", "api.github.com", "hooks.hercules.test", "docs.hercules.test"}
for name in ("api", "worker", "beat-worker", "live", "web", "space", "admin", "proxy", "migrator"):
    if name not in services and name == "migrator":
        continue
    mappings = dict(host.split("=", 1) for host in services[name].get("extra_hosts", []))
    if any(mappings.get(host) != "127.0.0.1" for host in hosts):
        sys.exit(f"error: missing loopback host mapping on {name}")
for name, service in services.items():
    for port in service.get("ports", []):
        if port.get("host_ip") != "127.0.0.1":
            sys.exit(f"error: non-loopback port on {name}")
'
}

queue() {
    dc plane exec -T plane-mq sh -ec 'rabbitmqctl -q list_queues -p "$RABBITMQ_DEFAULT_VHOST" name messages_ready messages_unacknowledged consumers'
}

stop_celery() {
    local service=$1 pattern=$2 stopper signal=0
    dc plane stop -t 120 "$service" &
    stopper=$!
    # Docker must register the stop before the child exits under the always-restart policy.
    sleep 0.5
    dc plane exec -T "$service" sh -ec 'pid=$(pgrep -f "$1" | head -1); test -n "$pid"; kill -TERM "$pid"' _ "$pattern" || signal=$?
    wait "$stopper"
    return "$signal"
}

stop_apps() {
    local svc cid restarts info
    local -A ids=() before=()
    for svc in "${apps[@]}"; do
        cid=$(dc plane ps -q "$svc")
        if [[ -n $cid ]]; then
            ids[$svc]=$cid
            before[$svc]=$(docker inspect --format '{{.RestartCount}}' "$cid")
        fi
    done
    echo "queue before (name ready unacked consumers)"
    queue
    dc plane stop proxy web space admin
    dc plane stop -t 70 live
    if [[ -n ${ids[beat-worker]:-} ]]; then stop_celery beat-worker '^.*[c]elery -A plane beat'; fi
    if [[ -n ${ids[worker]:-} ]]; then
        local deadline=$((SECONDS + 60)) active
        while true; do
            active=$(dc plane exec -T worker celery -A plane inspect --timeout=5 --json active)
            if python3 -c 'import json,sys; r=json.load(sys.stdin); sys.exit(not (r and all(v == [] for v in r.values())))' <<< "$active"; then
                break
            fi
            (( SECONDS < deadline )) || die "worker still has active tasks after 60 s"
        done
        stop_celery worker '^.*[c]elery -A plane worker'
    fi
    dc plane stop -t 70 api
    for svc in "${!ids[@]}"; do
        info=$(docker inspect --format '{{.State.Status}} {{.State.ExitCode}} {{.RestartCount}}' "${ids[$svc]}")
        restarts=${before[$svc]}
        printf '%s %s (restart count before %s)\n' "$svc" "$info" "$restarts"
        [[ $info == "exited 0 $restarts" ]] || die "$svc did not stop cleanly"
    done
    fenced || die "writer fence failed"
    echo "0 other client connections"
    echo "queue after (name ready unacked consumers)"
    queue
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    [[ $# == 2 ]] || die "Usage: switch.sh STATE stop|plane|hercules"
    state=$(realpath -- "$1")
    project=$(<"$state/project")
    [[ $project =~ ^[a-z0-9][a-z0-9_-]+$ && $project != hercules-fixture && $project != hercules-baseline ]] ||
        die "invalid or reserved project name"
    exec 9>"$state/switch.lock"
    flock -n 9 || die "a switch is already running"
    case $2 in
        stop) stop_apps ;;
        plane)
            fenced || die "stop the current writers before starting Plane"
            python3 "$existing/preflight.py" "$project" "$existing/v1.5.3.txt"
            check_config plane
            dc plane up -d --no-deps migrator
            migrator=$(dc plane ps -a -q migrator)
            [[ $(docker wait "$migrator") == 0 ]] || die "stock migrator failed"
            dc plane up -d --no-deps "${apps[@]}"
            ;;
        hercules)
            : "${HERCULES_TAG:?set the source image tag}"
            python3 "$existing/preflight.py" "$project" "$existing/v1.5.3.txt" "hercules/backend:$HERCULES_TAG"
            check_config hercules
            dc hercules up -d --pull never --no-deps "${apps[@]}"
            ;;
        *) die "Usage: switch.sh STATE stop|plane|hercules" ;;
    esac
fi
