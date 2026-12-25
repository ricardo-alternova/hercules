#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: drill.sh WORK
# Backup and restore safety drill on a disposable copy of the stopped synthetic w2 fixture; never part of the switch.
# Needs Linux, Docker Compose v2, git, python3, flock, ss and the stopped fixture. WORK is outside the checkout,
# fresh and mode 700. Uses free loopback ports 8588/8943 for the copy overlay.
# Fences the copy, dumps PostgreSQL and copies the object store, restores into a fresh isolated project,
# and proves strict equality of counts, IDs, foreign keys, permissions, object hashes and links with
# hercules/existing/parity.py equal. PASS proves the synthetic drill only; the installation check I9 is pending.
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/switch.sh"
[[ $# == 1 ]] || die "Usage: drill.sh WORK (see script header)"
root=$(git -C "$existing" rev-parse --show-toplevel)
work=$(realpath -m -- "$1")
[[ $work != *[[:space:]]* ]] || die "WORK path '$1' contains whitespace; pass a path without spaces"
[[ $work != / && $work != "$root" && $work/ != "$root/"* && $root/ != "$work/"* ]] || die "WORK $1 must be outside the checkout $root"
http_port=8588 https_port=8943
base=http://localhost:$http_port
source_project=hercules-fixture
fixture=$HOME/.local/state/hercules/fixture
state=$work/state
project=hercules-drill-$$
restored_project=${project}-restore
restored_state=$work/restored-state
declare -a restored_volumes=()
exec 8>>"/tmp/hercules-drill-$UID.lock"
flock -n 8 || die "another drill holds the lock; wait for it to finish"
umask 077
[[ ! -e $state && ! -e $restored_state && ! -e $work/db.dump ]] ||
    die "$work already has drill state; rerun with a fresh WORK directory"
mkdir -p -- "$state" "$restored_state"
chmod 700 -- "$work" "$state" "$restored_state"
exec > >(tee "$work/drill.log") 2>&1

source "$existing/copy.sh"
stack_started=
restored_started=
cleanup() {
    local result=$?
    trap - EXIT
    if [[ -n $restored_started ]]; then dc_restored down -v >> "$work/cleanup.log" 2>&1 || result=1; fi
    if [[ -n $stack_started ]]; then dc plane down -v >> "$work/cleanup.log" 2>&1 || result=1; fi
    if (( ${#copied[@]} )); then docker volume rm "${copied[@]}" >> "$work/cleanup.log" 2>&1 || result=1; fi
    if (( ${#restored_volumes[@]} )); then docker volume rm "${restored_volumes[@]}" >> "$work/cleanup.log" 2>&1 || result=1; fi
    rm -f -- "$state/plane.env" "$state/password" "$restored_state/plane.env" "$restored_state/password" || result=1
    if ((result)); then echo "FAIL: backup and restore drill (exit $result), evidence in $work" >&2; fi
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

prepare_copy
check_config plane

dc_restored() (
    local key
    while IFS== read -r key _; do
        if [[ $key =~ ^[A-Z][A-Z0-9_]*$ ]]; then unset "$key"; fi
    done < "$restored_state/variables.env"
    unset COMPOSE_PROFILES
    docker compose -p "$restored_project" --env-file "$restored_state/plane.env" \
        -f "$restored_state/docker-compose.yml" -f "$restored_state/copy.yml" "$@"
)

data_ready() {
    [[ $(dc_restored exec -T plane-db psql -h /var/run/postgresql -w -U plane -d plane -XqtA -c 'SELECT 1' 2>/dev/null) == 1 ]] &&
        dc_restored exec -T plane-minio ls /export >/dev/null 2>&1
}

stack_started=1
dc plane up -d --no-deps "${data[@]}"
deadline=$((SECONDS + 90))
until [[ $(psql 'SELECT 1' 2>/dev/null) == 1 ]] &&
      dc plane exec -T plane-mq rabbitmqctl -q list_queues >/dev/null 2>&1 &&
      dc plane exec -T plane-minio ls /export >/dev/null 2>&1; do
    ((SECONDS < deadline)) ||
        die "project $project: data services not ready after 90 s (psql SELECT 1 on plane-db, rabbitmq list_queues on plane-mq, ls /export on plane-minio); logs: docker compose -p $project --env-file $state/plane.env -f $state/docker-compose.yml -f $state/copy.yml logs plane-db plane-mq plane-minio"
    sleep 2
done
bash "$existing/switch.sh" "$state" stop > "$work/fence-source.txt" 2>&1
python3 -B "$existing/parity.py" checkpoint --detail "$project" "$work/source" > "$work/checkpoint-source.txt"
dc plane exec -T plane-db pg_dump -h /var/run/postgresql -w -U plane -d plane --format=custom --no-owner > "$work/db.dump"

for file in docker-compose.yml variables.env pin.yml; do cp -- "$state/$file" "$restored_state/$file"; done
install -m 600 "$state/plane.env" "$restored_state/plane.env"
install -m 600 "$state/password" "$restored_state/password"
printf '%s\n' "$restored_project" > "$restored_state/project"
sed "s/${project}_/${restored_project}_/g" "$state/copy.yml" > "$restored_state/copy.yml"
for name in "${names[@]}"; do
    volume=${restored_project}_$name
    docker volume create "$volume" >/dev/null
    restored_volumes+=("$volume")
done
for volume in uploads silo_data; do
    docker run --rm --pull never --network none --entrypoint sh \
        --mount "type=volume,source=${project}_$volume,target=/source,readonly" \
        --mount "type=volume,source=${restored_project}_$volume,target=/copy" "$utility" -ec 'cp -a /source/. /copy/'
done

restored_started=1
dc_restored up -d --no-deps "${data[@]}"
deadline=$((SECONDS + 120))
until data_ready; do
    ((SECONDS < deadline)) ||
        die "restored project $restored_project: data services not ready after 120 s (psql SELECT 1 on plane-db and ls /export on plane-minio); logs: docker compose -p $restored_project --env-file $restored_state/plane.env -f $restored_state/docker-compose.yml -f $restored_state/copy.yml logs plane-db plane-minio"
    sleep 2
done
dc_restored exec -T plane-db pg_restore -h /var/run/postgresql -w -U plane -d plane --no-owner --exit-on-error \
    < "$work/db.dump" > "$work/restore.txt" 2>&1
python3 -B "$existing/parity.py" checkpoint --detail "$restored_project" "$work/restored" > "$work/checkpoint-restored.txt"
if ! python3 -B "$existing/parity.py" equal "$work/source" "$work/restored" > "$work/equal.txt" 2>&1; then
    cat "$work/equal.txt"
    die "restored copy differs from source; see $work/equal.txt"
fi
cat "$work/equal.txt"
echo "PASS: backup and restore drill restored every count, ID, foreign key, permission, object hash and link into a fresh isolated project; this does not prove the installation (I9 pending)"
