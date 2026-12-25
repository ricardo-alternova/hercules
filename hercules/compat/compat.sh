#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: compat.sh WORK plane|hercules [SOURCE_PROJECT]
# WORK is outside the checkout. The rehearsal copies a stopped fixture and uses loopback
# ports 8488/8843. Even reads can write sessions and activity, so never target an installation.
# Record stock with "plane". Build the current SHA with existing/build.sh before "hercules".
# An installation rehearsal uses its stopped source copy, WORK/targets-installation.json,
# COMPAT_SOURCE_STATE/plane.env and the password variable named in the targets file.
# Set the two workspace slugs, the workspace and identifier for each project alias
# (ATL, BOR, CIN and DEL), and six principal emails.
# Omit fixture_name to choose the first target by sequence or name.
# For its Hercules comparison, put the stock copy's output in WORK/expected-installation.txt.
# A before-boot.sql file runs only on the disposable copy and can never produce a PASS.
set -euo pipefail
compat=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
source "$compat/../existing/switch.sh"
[[ $# == 2 || $# == 3 ]] || die "Usage: compat.sh WORK plane|hercules [SOURCE_PROJECT]"
side=$2
[[ $side == plane || $side == hercules ]] || die "choose plane or hercules"
root=$(git -C "$compat" rev-parse --show-toplevel)
work=$(realpath -m -- "$1")
[[ $work != / && $work != *[[:space:]]* && $work/ != "$root/"* && $root/ != "$work/"* ]] ||
    die "WORK must be outside the checkout and contain no whitespace"
source_project=${3:-hercules-fixture}
[[ $source_project =~ ^[a-z0-9][a-z0-9_-]*$ ]] || die "invalid compose source project"
source_project_is_fixture=false
if [[ $source_project == hercules-fixture ]]; then
    source_project_is_fixture=true
    fixture=$HOME/.local/state/hercules/fixture
    targets=$compat/targets-w2.json
    expected=$compat/expected-w2.txt
    deltas=$compat/deltas.txt
else
    fixture=${COMPAT_SOURCE_STATE:?set COMPAT_SOURCE_STATE to the stopped source copy state directory}
    targets=$work/targets-installation.json
    expected=$work/expected-installation.txt
    deltas=/dev/null
fi
[[ -r $targets && -r $fixture/plane.env ]] || die "missing targets or source copy plane.env"
if [[ $side == hercules ]]; then
    [[ -s $expected ]] || die "missing stock matrix: record a stock run first"
    sha=$(git -C "$root" rev-parse HEAD)
    export HERCULES_TAG=${HERCULES_TAG:-${sha:0:12}}
fi
http_port=8488 https_port=8843
base=http://localhost:$http_port
state=$work/state
project=hercules-compat-$$
exec 8>>"/tmp/hercules-compat-$UID.lock"
flock -n 8 || die "another compatibility run holds the port lock"
umask 077
mkdir -p -- "$work"
[[ ! -e $work/matrix.txt && ! -e $state ]] || die "rerun with a fresh WORK directory"
mkdir -- "$state"
source "$existing/copy.sh"
stack_started=
cleanup() {
    local result=$?
    trap - EXIT
    if [[ -n $stack_started ]]; then dc plane down -v >> "$work/cleanup.log" 2>&1 || result=1; fi
    if (( ${#copied[@]} )); then docker volume rm "${copied[@]}" >> "$work/cleanup.log" 2>&1 || result=1; fi
    rm -f -- "$state/plane.env" "$state/password" || result=1
    if ((result)); then echo "FAILED: compatibility run (exit $result), evidence in $work" >&2; fi
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
prepare_copy
check_config plane
check_config "$side"
stack_started=1
dc plane up -d --no-deps "${data[@]}" > "$work/data.log" 2>&1
deadline=$((SECONDS + 90))
until [[ $(psql 'SELECT 1' 2>/dev/null || true) == 1 ]] &&
    dc plane exec -T plane-mq rabbitmq-diagnostics -q ping >/dev/null 2>&1; do
    ((SECONDS < deadline)) || die "data services unavailable after 90 s"
    sleep 2
done
checkpoint() { python3 -B "$existing/parity.py" checkpoint "$project" "$work/$1"; }
checkpoint c0 > "$work/checkpoint-c0.txt"
control=$work/before-boot.sql
if [[ -f $control ]]; then
    dc plane exec -T plane-db psql -h /var/run/postgresql -w -U plane -d plane -XqtA -v ON_ERROR_STOP=1 \
        < "$control" > "$work/control.txt"
fi
bash "$existing/switch.sh" "$state" "$side" > "$work/switch.txt" 2>&1
deadline=$((SECONDS + 300))
until code=$(curl --noproxy '*' -sS --max-time 2 -o /dev/null -w '%{http_code}' "$base/api/instances/" 2>/dev/null) && [[ $code == 200 ]]; do
    ((SECONDS < deadline)) || die "API unavailable after 300 s at $base/api/instances/ (HTTP ${code:-none})"
    sleep 2
done
for service in "${apps[@]}"; do
    dc plane exec -T "$service" sh -ec '
        for host; do
            addresses=$(getent hosts "$host" | awk "{print \$1}" | sort -u)
            test "$addresses" = 127.0.0.1 || exit 1
        done' _ telemetry.plane.so api.github.com hooks.hercules.test docs.hercules.test ||
        die "$service has an unexpected vendor or fixture host mapping"
    read -r id ref revision < <(docker inspect --format '{{.Image}} {{.Config.Image}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "$(dc plane ps -q "$service")")
    if [[ $side == hercules ]]; then
        name=$service
        case $service in api|worker|beat-worker) name=backend;; esac
        [[ $ref == "hercules/$name:$HERCULES_TAG" && $revision == "$sha" ]] ||
            die "unexpected image for $service; run build.sh for $sha"
    fi
    printf '%s %s %s %s\n' "$service" "$ref" "$id" "$revision" >> "$work/images.txt"
done
if $source_project_is_fixture; then export COMPAT_PASSWORD=$(<"$state/password"); fi
python3 -I "$compat/matrix.py" run "$base" "$targets" "$work/matrix.txt"
unset COMPAT_PASSWORD
bash "$existing/switch.sh" "$state" stop > "$work/fence.txt" 2>&1
checkpoint c1 > "$work/checkpoint-c1.txt"
python3 -B "$existing/parity.py" compare "$work/c0" "$work/c1" > "$work/compare-parity.txt"
dc plane down -v > "$work/cleanup.log" 2>&1
stack_started=
docker volume rm "${copied[@]}" >> "$work/cleanup.log"
copied=()
rm -- "$state/plane.env"
if $source_project_is_fixture; then rm -- "$state/password"; fi
if [[ -f $control ]]; then
    comparison=$(python3 -I "$compat/matrix.py" compare "$expected" "$work/matrix.txt" "$deltas") || :
    sed -n '/^NEW /p' <<< "$comparison" | tee "$work/compare-matrix.txt"
    echo "CONTROL: $(grep -c '^NEW ' "$work/compare-matrix.txt" || :) differences"
    exit 3
fi
if [[ $side == plane ]]; then
    echo "Recorded stock Plane v1.5.3 matrix at $work/matrix.txt"
else
    result=0
    python3 -I "$compat/matrix.py" compare "$expected" "$work/matrix.txt" "$deltas" > "$work/compare-matrix.txt" || result=$?
    cat "$work/compare-matrix.txt"
    ((result == 0)) || exit "$result"
    if $source_project_is_fixture; then
        echo "PASS: Hercules matches Plane v1.5.3 on the w2 fixture"
    else
        echo "PASS: Hercules matches Plane v1.5.3 on the installation copy"
    fi
fi
