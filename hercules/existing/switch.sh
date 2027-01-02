#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: switch.sh STATE stop|plane|hercules
# STATE holds project (compose project name), docker-compose.yml and variables.env (stock
# community stack), plane.env and copy.yml (site or rehearsal overlay).
# Order: stop first (drains and stops the running version; data services stay up), then plane
# (starts stock Plane v1.5.3) or hercules (runs preflight, then starts Hercules without
# migrator or bootstrap). Only one version may write at a time. Switch back with stop then plane.
# Switching never migrates, restores or copies data; backup and restore are only for drills and
# disaster recovery. Set HERCULES_TAG to the <sha12> tag build.sh printed. Stop prints the queue
# and exit state. Hercules requires preflight PASS before starting.
set -euo pipefail

existing=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
source "$existing/../checks/lane.sh"
apps=(api worker beat-worker live web admin proxy)
# Stock Plane also runs the public Spaces app, which Hercules does not have; stop, fence and start it for Plane only.
stock_only=(space)
data=(plane-db plane-redis plane-mq plane-minio)
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

go_overlay() {
    local original=$existing/existing.yml rendered
    rendered=$(sed 's|"hercules/|"hercules-go/|' "$original") || return
    [[ $(grep -c '"hercules/' "$original") == 8 &&
       $(grep -c '"hercules-go/' <<< "$rendered") == 8 ]] &&
        sed 's|"hercules-go/|"hercules/|' <<< "$rendered" | cmp -s "$original" - ||
        die "expected exactly eight image namespace changes in $original"
    printf '%s\n' "$rendered" > "$1"
}

dc() (
    local mode=$1 key
    shift
    while IFS== read -r key _; do
        if [[ $key =~ ^[A-Z][A-Z0-9_]*$ && $key != HERCULES_TAG ]]; then unset "$key"; fi
    done < "$state/variables.env"
    unset COMPOSE_PROFILES
    local files=(-f "$state/docker-compose.yml" -f "$state/copy.yml")
    if [[ $mode == hercules ]]; then
        local overlay=$existing/existing.yml
        if [[ $lane_prefix == hgo ]]; then
            overlay=$state/existing.yml
            go_overlay "$overlay" || exit
        fi
        files+=(-f "$overlay")
    fi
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
    [[ -z $(dc plane ps -q "${apps[@]}" "${stock_only[@]}" migrator) ]] && [[ $(connections) == 0 ]]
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
    for svc in "${apps[@]}" "${stock_only[@]}"; do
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
        read -r status exit_code restarts <<< "$info"
        before_restarts=${before[$svc]}
        printf '%s exit %s, restarts %s (before %s)\n' "$svc" "$exit_code" "$restarts" "$before_restarts"
        [[ $status == exited && $exit_code == 0 && $restarts == "$before_restarts" ]] || die "$svc did not stop cleanly"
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
    [[ $project =~ ^[a-z0-9][a-z0-9_-]+$ && $project != hercules-fixture && $project != hercules-baseline && $project != hgo-baseline ]] ||
        die "project name '$project' in $state/project is invalid or reserved (hercules-fixture and hercules-baseline belong to the fixture tools)"
    [[ $lane_prefix != hgo || $project == hgo-* ]] || die "the Go lane requires an hgo project"
    lock=/tmp/hercules-switch-$project-$UID.lock
    exec 9>>"$lock"
    flock -n 9 || die "another switch holds the lock for project $project ($lock); wait for it to finish"
    pull=()
    if [[ $lane_prefix == hgo ]]; then pull=(--pull never); fi
    case $2 in
        stop) stop_apps ;;
        plane)
            fenced || die "writers are still running; run: switch.sh $state stop"
            python3 "$existing/preflight.py" "$project" "$existing/v1.5.3.txt"
            dc plane up -d "${pull[@]}" --no-deps migrator
            migrator=$(dc plane ps -a -q migrator)
            [[ $(docker wait "$migrator") == 0 ]] || die "stock Plane migrator failed; logs: docker logs ${project}-migrator-1"
            dc plane up -d "${pull[@]}" --no-deps "${apps[@]}" "${stock_only[@]}"
            ;;
        hercules)
            : "${HERCULES_TAG:?run build.sh for this commit and set HERCULES_TAG to the <sha12> tag it printed}"
            python3 "$existing/preflight.py" "$project" "$existing/v1.5.3.txt" "$lane_images/backend:$HERCULES_TAG"
            dc hercules up -d --pull never --no-deps "${apps[@]}"
            ;;
        *) die "Usage: switch.sh STATE stop|plane|hercules" ;;
    esac
fi
