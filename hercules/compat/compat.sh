#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: compat.sh WORK plane|hercules [--record] [SOURCE_PROJECT]
# --record (default lane, plane only): after a deliberate recorder change, write new expected-w3.txt and
# expected-w2.provenance without comparing; refused with Hercules images. Ordinary plane compares.
# WORK is outside the checkout and fresh: use one WORK per side (stock and Hercules runs).
# Needs Linux, Docker Compose v2, git, python3, curl, ss, flock, openssl and free loopback ports
# 8488/8843 in the default lane or 9548/9553 with HERCULES_LANE=go. The hercules side on the
# fixture also needs Node 22 and npm. The default lane can fetch npm packages and Chromium on
# first use. The Go lane requires cached npm packages and a pinned Chromium. Browser caches
# live under ${XDG_CACHE_HOME:-$HOME/.cache}/hercules-check or hercules-go-check, respectively.
# Copies a stopped fixture to disposable volumes in about 2 min per side. build.sh SHA OUT
# adds about 5 min and makes the hercules or hercules-go images for that SHA. Writes only copy volumes and WORK
# (mode 700); source volumes stay read-only. Even reads write sessions and activity, so never
# target a running installation. "plane" records stock v1.5.3 (pinned images) as expected-w2.txt;
# Fixture runs record agent.txt after the matrix; stock reproduces the agent oracle.
# "hercules" compares the images built for the current HEAD (or HERCULES_TAG=<tag>).
# expected-w2.txt and targets-w2.json are fixture data: do not edit them by hand.
# PASS proves only that both sides return the same status and row count for the probes and
# principals in the targets file on this disposable copy; it proves nothing about the installation.
# SI-4 (Hercules side): turns telemetry on in the copy, runs every scheduled task, fails on any vendor
# connection; result in si4.txt. It runs after the closing parity checkpoint, so its jobs are not compared.
# Installation rehearsal (I7/I8): export COMPAT_SOURCE_STATE as the state directory of a stopped
# copy of the installation (it holds plane.env), and export the password variable named in
# WORK/targets-installation.json, with that password already set on the copy.
# targets-installation.json keys: workspaces [north, south]; principals owner, admin, member,
# viewer, guest, pending (emails); password_variable; projects ATL, BOR, CIN, DEL with identifier,
# workspace and optional fixture_name (omit: lowest sequence_id, then name).
# Roles as in targets-w2.json (20 admin, 15 member, 5 guest): owner instance admin, north 20
# south 20, admin of all four; admin north 20, ATL 20 BOR 20; member north 15 south 20, ATL 15
# CIN 20 DEL 20, not BOR; viewer north 15, ATL 5 BOR 15; guest north 5 south 15, ATL 5 BOR 5
# DEL 5; pending invited to north at 15, never signed in.
# Use one WORK per side: plane records STOCK_WORK/matrix.txt; copy it to
# HERCULES_WORK/expected-installation.txt. Hercules also reads this checkout's deltas.txt.
# WORK detail files hold real identifiers and emails: keep them in WORK (mode 700) on the copy host.
# WORK/before-boot.sql is a negative control: it runs on the disposable copy before boot, then the
# run prints CONTROL: <n> differences and exits 3, never PASS. n > 0 shows the guard noticed it.
set -euo pipefail
compat=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
source "$compat/../existing/switch.sh"
[[ $# -ge 2 && $# -le 4 ]] || die "Usage: compat.sh WORK plane|hercules [--record] [SOURCE_PROJECT] (see script header)"
side=$2
[[ $side == plane || $side == hercules ]] || die "side must be plane (stock v1.5.3) or hercules (built SHA); see the header"
record=false
source_project=
for arg in "${@:3}"; do
    case $arg in
        --record)
            $record && die "--record was given twice; see the script header"
            record=true ;;
        --*)
            die "unknown option $arg; see the script header" ;;
        *)
            [[ -z $source_project ]] || die "only one source project may be given; see the script header"
            source_project=$arg ;;
    esac
done
if $record && [[ $lane_prefix == hgo ]]; then
    die "--record is unavailable in the Go lane"
fi
if $record && [[ $side != plane ]]; then
    die "--record is stock plane only and is refused with Hercules images; run: bash hercules/compat/compat.sh WORK hercules"
fi
root=$(git -C "$compat" rev-parse --show-toplevel)
work=$(realpath -m -- "$1")
[[ $work != *[[:space:]]* ]] || die "WORK path '$1' contains whitespace; pass a path without spaces"
[[ $work != / && $work != "$root" && $work/ != "$root/"* && $root/ != "$work/"* ]] || die "WORK $1 must be outside the checkout $root"
source_project=${source_project:-hercules-fixture}
[[ $source_project =~ ^[a-z0-9][a-z0-9_-]*$ ]] || die "invalid compose source project"
source_project_is_fixture=false
if [[ $source_project == hercules-fixture ]]; then
    source_project_is_fixture=true
    fixture=$HOME/.local/state/hercules/fixture
    targets=$compat/targets-w2.json
    expected=$compat/expected-w2.txt
    if [[ $side == hercules ]] && ! { command -v node && command -v npm; } >/dev/null; then
        die "node and npm are required for the fixture exit test (hercules side); install Node 22 and rerun"
    fi
else
    [[ -n ${COMPAT_SOURCE_STATE:-} ]] ||
        die "missing COMPAT_SOURCE_STATE; export COMPAT_SOURCE_STATE to the stopped source copy state directory"
    fixture=$COMPAT_SOURCE_STATE
    targets=$work/targets-installation.json
    expected=$work/expected-installation.txt
fi
if $record && ! $source_project_is_fixture; then
    die "--record writes the fixture oracle and is refused with an installation source; omit --record: bash hercules/compat/compat.sh WORK plane $source_project"
fi
deltas=$compat/deltas.txt
agent=$compat/../agent
agent_expected=$agent/expected-w3.txt
[[ -r $targets ]] || die "missing $targets; see the header for the targets file"
[[ -r $fixture/plane.env ]] ||
    die "missing $fixture/plane.env; export COMPAT_SOURCE_STATE to the stopped source copy state directory"
sha=
if [[ $side == hercules ]]; then
    [[ -s $expected ]] ||
        die "missing $expected; for an installation record stock in its own WORK and copy its matrix.txt here; for the fixture restore expected-w2.txt"
    sha=$(git -C "$root" rev-parse HEAD)
    export HERCULES_TAG=${HERCULES_TAG:-${sha:0:12}}
fi
read -r http_port https_port <<< "${lane_compat_ports[*]}"
base=http://localhost:$http_port
state=$work/state
project=$lane_prefix-compat-$$
oracle() {
    local file=$1
    shift
    if [[ $lane_prefix != hgo ]]; then
        python3 -I "$file" "$@"
        return
    fi
    python3 -I - "$base" "${lane_compat_ports[0]}" "$compat" "$file" "$@" <<'PYTHON'
from hashlib import sha256
from pathlib import Path
import sys

base, port, compat, file, *args = sys.argv[1:]
paths = {
    str(Path(compat) / "matrix.py"): (2, "c0242c60861d6c67efc6df10f9ba288d488bc7ca6c78ed37f78f0b0c1dcb67da"),
    str(Path(compat) / "live.py"): (3, "343c9cce6321650e1d8be25e62925a314106e3eb8a5470e3900d28d2b74e4cb4"),
}
if file not in paths:
    raise SystemExit("refused: unknown stock oracle")
origin_args = args[:2] if file.endswith("/matrix.py") else args[:1]
wanted_args = ["run", base] if file.endswith("/matrix.py") else [base]
if not 9500 <= int(port) <= 9699 or base != f"http://localhost:{port}" or origin_args != wanted_args:
    raise SystemExit("refused: stock oracle requires the isolated compat origin")
original = b"http://localhost:8488"
src = Path(file).read_bytes()
count, digest = paths[file]
if src.count(original) != count or src.count(b"8488") != count or sha256(src).hexdigest() != digest:
    raise SystemExit("stock oracle guard changed; forward-sync review needed")
sys.argv = [file, *args]
exec(compile(src.replace(original, base.encode("ascii")), file, "exec"), {"__name__": "__main__", "__file__": file})
PYTHON
}

derive_agent_expected() {
    python3 -I - "$base" "${lane_compat_ports[0]}" "$1" "$2" <<'PYTHON'
from hashlib import sha256
from pathlib import Path
import sys

base, port, source, target = sys.argv[1:]
if not 9500 <= int(port) <= 9699 or base != f"http://localhost:{port}":
    raise SystemExit("refused: agent expectation requires the isolated compat origin")
data = Path(source).read_bytes()
line = b'image.description.v1 body.upload_data.url "http://localhost:8488/uploads"'
if (data.count(b"localhost") != 1 or data.count(b"8488") != 1 or line not in data.splitlines()
        or sha256(data).hexdigest() != "b13f36946cb6b191f3645b120410b627e776d302c84f0192c6e522281370dfb4"):
    raise SystemExit("stock agent origin changed; forward-sync review needed")
derived = data.replace(line, line.replace(b"http://localhost:8488", base.encode("ascii")))
if sum(old != new for old, new in zip(data.splitlines(), derived.splitlines(), strict=True)) != 1:
    raise SystemExit("refused: expected exactly one agent origin change")
Path(target).write_bytes(derived)
PYTHON
}

exec 8>>"/tmp/hercules-compat-$UID.lock"
flock -n 8 || die "another compatibility run holds the port lock"
umask 077
mkdir -p -- "$work"
[[ ! -e $work/matrix.txt && ! -e $state ]] ||
    die "$work already has matrix.txt or state; rerun with a new WORK directory (one per side)"
mkdir -- "$state"
chmod 700 -- "$work" "$state"
source "$existing/copy.sh"
source "$compat/provenance.sh"
oracle_recovery="only after a deliberate recorder change re-record: bash hercules/compat/compat.sh WORK plane --record"
if [[ $lane_prefix == hgo ]]; then
    oracle_recovery="verify the pinned stock inputs and request a forward-sync review"
fi
check_fixture_provenance() (
    if [[ $lane_prefix == hgo ]]; then
        # Keep the shared provenance checks and replace their release-only recovery advice.
        die() { printf 'error: %s; %s\n' "${1%%; only after a deliberate recorder change*}" "$oracle_recovery" >&2; exit 1; }
    fi
    check_provenance "$@"
)
stack_started=
control_planted=false
cleanup() {
    local result=$?
    trap - EXIT
    if [[ -n $stack_started ]]; then dc plane down -v >> "$work/cleanup.log" 2>&1 || result=1; fi
    if (( ${#copied[@]} )); then docker volume rm "${copied[@]}" >> "$work/cleanup.log" 2>&1 || result=1; fi
    rm -f -- "$state/plane.env" "$state/password" || result=1
    if ((result == 3)) && $control_planted; then
        echo "CONTROL: the planted before-boot.sql changes above are not a pass; evidence in $work" >&2
    elif ((result)); then
        echo "FAILED: compatibility run (exit $result), evidence in $work" >&2
    fi
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
prepare_copy
# The walks load the web app faster than a person does, and the web service limits static-asset requests per client
# (WEB_ASSET_RATE_LIMIT, 3000 by default in apps/web/caddy/Caddyfile; HTTP 429 above it). The disposable copy gets its own
# budget in copy.yml, so every start, switch and restart of its web service keeps it; the product default is unchanged.
compat_asset_budget=20000
sed -i "s|^  web: \*hosts\$|  web: {<<: *hosts, environment: {WEB_ASSET_RATE_LIMIT: \"$compat_asset_budget\"}}|" "$state/copy.yml"
grep -Fxq "  web: {<<: *hosts, environment: {WEB_ASSET_RATE_LIMIT: \"$compat_asset_budget\"}}" "$state/copy.yml" ||
    die "could not set the copy's web asset budget in $state/copy.yml (expected the line '  web: *hosts' from copy.sh)"
pin=$existing/../baseline/pin.yml
matrix_hash=$(sha256sum "$compat/matrix.py" | awk '{print $1}')
if $source_project_is_fixture; then
    agent_hash=$(sha256sum "$agent/calls.py" | awk '{print $1}')
fi
if $source_project_is_fixture && [[ $side == hercules || $lane_prefix == hgo ]]; then
    check_fixture_provenance "$pin" "$compat/expected-w2.provenance" "$fixture_manifest_hash" "$matrix_hash" "$agent_hash"
fi
if $source_project_is_fixture && [[ $lane_prefix == hgo ]]; then
    derive_agent_expected "$agent_expected" "$work/expected-w3.txt"
    sha256sum "$compat/matrix.py" "$compat/live.py" "$agent/calls.py" "$agent_expected" "$work/expected-w3.txt" > "$work/oracle-sha256.txt"
    agent_expected=$work/expected-w3.txt
fi
check_config plane
check_config "$side"
stack_started=1
pull=()
if [[ $lane_prefix == hgo ]]; then pull=(--pull never); fi
dc plane up -d "${pull[@]}" --no-deps "${data[@]}" > "$work/data.log" 2>&1
deadline=$((SECONDS + 90))
until [[ $(psql 'SELECT 1' 2>/dev/null || true) == 1 ]] &&
    dc plane exec -T plane-mq rabbitmq-diagnostics -q ping >/dev/null 2>&1; do
    ((SECONDS < deadline)) ||
        die "project $project: data services not ready after 90 s (psql SELECT 1 on plane-db and rabbitmq ping on plane-mq); logs: docker compose -p $project --env-file $state/plane.env -f $state/docker-compose.yml -f $state/copy.yml logs plane-db plane-mq"
    sleep 2
done
checkpoint() { python3 -B "$existing/parity.py" checkpoint "$project" "$work/$1"; }
checkpoint c0 > "$work/checkpoint-c0.txt"
control=$work/before-boot.sql
if [[ -f $control ]]; then
    dc plane exec -T plane-db psql -h /var/run/postgresql -w -U plane -d plane -XqtA -v ON_ERROR_STOP=1 \
        < "$control" > "$work/control.txt"
    control_planted=true
fi
api_ready() {
    local deadline=$((SECONDS + 300)) code=
    until code=$(curl --noproxy '*' -sS --max-time 2 -o /dev/null -w '%{http_code}' "$base/api/instances/" 2>/dev/null) && [[ $code == 200 ]]; do
        ((SECONDS < deadline)) || die "API unavailable after 300 s at $base/api/instances/ (HTTP ${code:-none})"
        sleep 2
    done
    check_copy_hosts
}
bash "$existing/switch.sh" "$state" "$side" > "$work/switch.txt" 2>&1
api_ready
for service in "${apps[@]}"; do
    read -r id ref revision < <(docker inspect --format '{{.Image}} {{.Config.Image}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "$(dc plane ps -q "$service")")
    if [[ $side == hercules ]]; then
        name=$service
        case $service in api|worker|beat-worker) name=backend;; esac
        [[ $ref == "$lane_images/$name:$HERCULES_TAG" && $revision == "$sha" ]] ||
            die "unexpected image for $service; run build.sh for $sha"
    fi
    printf '%s %s %s %s\n' "$service" "$ref" "$id" "$revision" >> "$work/images.txt"
done
if [[ $side == plane ]]; then
    : > "$work/stock-images.txt"
    while read -r service expected_ref; do
        cid=$(dc plane ps -aq "$service")
        [[ -n $cid && $cid != *$'\n'* ]] || die "expected one $service container for the stock image check"
        read -r image_id ref < <(docker inspect --format '{{.Image}} {{.Config.Image}}' "$cid")
        [[ $ref == "$expected_ref" ]] ||
            die "unexpected stock image for $service: $ref, expected $expected_ref from $pin"
        printf '%s %s\n' "$service" "$ref" >> "$work/stock-images.txt"
    done < <(pin_images "$pin")
    LC_ALL=C sort -o "$work/stock-images.txt" "$work/stock-images.txt"
fi
if $source_project_is_fixture; then export COMPAT_PASSWORD=$(<"$state/password"); fi
oracle "$compat/matrix.py" run "$base" "$targets" "$work/matrix.txt"
if $source_project_is_fixture; then
    storage_key=$(sed -n 's/^AWS_ACCESS_KEY_ID=//p' "$state/plane.env")
    [[ -n $storage_key ]] || die "missing storage access key for the agent credential check"
    AGENT_PASSWORD=$COMPAT_PASSWORD AGENT_STORAGE_KEY=$storage_key \
        python3 -I "$agent/calls.py" run "$base" "$work/agent.txt"
    unset storage_key
fi
# Compare before the MCP workflow and exit test, so a later failure never hides these results.
compare_result=0
if [[ $side == hercules ]] && ! $control_planted; then
    python3 -I "$compat/matrix.py" compare "$expected" "$work/matrix.txt" "$deltas" > "$work/compare-matrix.txt" ||
        compare_result=$?
    cat "$work/compare-matrix.txt"
    if $source_project_is_fixture; then
        python3 -I "$agent/calls.py" compare "$agent_expected" "$work/agent.txt" "$agent/deltas.txt" \
            > "$work/compare-agent.txt" || { agent_result=$?; ((compare_result)) || compare_result=$agent_result; }
        cat "$work/compare-agent.txt"
    fi
fi
if $source_project_is_fixture; then
    if [[ $side == hercules ]] && ! $control_planted; then
        MCP_PASSWORD=$COMPAT_PASSWORD MCP_PROJECT=$project python3 -I "$agent/mcp_flow.py" "$base" > "$work/mcp.txt" ||
            die "MCP workflow failed; inspect $work/mcp.txt"
        cat "$work/mcp.txt"
        source "$compat/../baseline/browser.sh"
        setup_browser "$work/browser" "$agent/human.mjs" "$agent/si6.mjs" "$agent/faults.mjs" "$agent/stored-urls.txt" > "$work/browser.txt" 2>&1 ||
            die "browser setup failed; inspect $work/browser.txt"
        EXIT_PASSWORD=$COMPAT_PASSWORD MCP_PROJECT=$project \
            python3 -I "$agent/exit_flow.py" "$base" > "$work/exit.txt" 2>&1 ||
            die "exit test failed; inspect $work/exit.txt"
        cat "$work/exit.txt"
    fi
else
    echo "agent: skipped (fixture oracle only)"
fi
if [[ $side == plane ]]; then
    api_ip=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$(dc plane ps -q api)")
    stock_connections=$(collector_log)
    count=$(grep -Fc "from=$api_ip host=api.github.com planted=no" <<< "$stock_connections" || :)
    ((count > 0)) || die "SI-4 FAIL harness: stock Plane made no api.github.com connection, so the detector is not proven; check the collector"
    echo "SI-4 CONTROL stock: $count vendor connections (detector works)"
fi
unset COMPAT_PASSWORD
bash "$existing/switch.sh" "$state" stop > "$work/fence.txt" 2>&1
# The closing checkpoint comes before SI-4: its retention jobs may delete expired rows (ruling 105).
checkpoint c1 > "$work/checkpoint-c1.txt"
if [[ $side == hercules ]] && ! $control_planted; then
    bash "$existing/switch.sh" "$state" hercules > "$work/switch-si4.txt" 2>&1
    api_ready
    { check_vendor_hosts "$lane_images"/{backend,web,admin,live}:"$HERCULES_TAG" &&
        check_bundle_hosts "$lane_images"/{web,admin}:"$HERCULES_TAG" && check_compression "$base" && run_si4; } > "$work/si4.txt" 2>&1 ||
        { cat "$work/si4.txt"; die "SI-4 FAIL; cause above, details in $work/si4.txt"; }
    cat "$work/si4.txt"
    # The fault walk writes synthetic text and attachments after the parity checkpoint.
    if $source_project_is_fixture; then
        COMPAT_PASSWORD=$(<"$state/password") DB="$(dc plane ps -q plane-db)" \
            node "$work/browser/faults.mjs" "$base" > "$work/faults.txt" 2>&1 ||
            die "browser fault walk failed; inspect $work/faults.txt"
        cat "$work/faults.txt"
        # The live server's conversion, PDF and image paths, which no walk reaches (production-only image).
        COMPAT_PASSWORD=$(<"$state/password") oracle "$compat/live.py" "$base" "$targets" "$state/plane.env" \
            "$(dc plane ps -q live)" > "$work/live.txt" 2>&1 ||
            { cat "$work/live.txt"; die "LIVE FAIL; cause above, details in $work/live.txt"; }
        cat "$work/live.txt"
    fi
    bash "$existing/switch.sh" "$state" stop > "$work/fence-si4.txt" 2>&1
fi
if [[ $side == hercules ]]; then
    python3 -B "$existing/parity.py" compare --deltas "$deltas" "$work/c0" "$work/c1" > "$work/compare-parity.txt"
else
    python3 -B "$existing/parity.py" compare "$work/c0" "$work/c1" > "$work/compare-parity.txt"
fi
dc plane down -v > "$work/cleanup.log" 2>&1
stack_started=
docker volume rm "${copied[@]}" >> "$work/cleanup.log"
copied=()
rm -- "$state/plane.env"
if $source_project_is_fixture; then rm -- "$state/password"; fi
if $control_planted; then
    comparison=$(python3 -I "$compat/matrix.py" compare "$expected" "$work/matrix.txt" "$deltas") || :
    sed -n '/^NEW /p' <<< "$comparison" | tee "$work/compare-matrix.txt"
    echo "CONTROL: $(grep -c '^NEW ' "$work/compare-matrix.txt" || :) differences (planted change; 0 means not detected; exit 3, never PASS)"
    exit 3
fi
if [[ $side == plane ]]; then
    echo "Recorded stock Plane v1.5.3 matrix at $work/matrix.txt"
    if $source_project_is_fixture; then
        if $record; then
            cp -- "$work/agent.txt" "$agent/expected-w3.txt"
            echo "Recorded stock Plane v1.5.3 agent oracle at $agent/expected-w3.txt"
        elif [[ $lane_prefix == hgo || -e $agent_expected ]]; then
            cmp -s "$agent_expected" "$work/agent.txt" ||
                die "stock agent recording differs from expected-w3.txt; inspect $work/agent.txt; $oracle_recovery"
        fi
        if [[ $lane_prefix != hgo ]]; then
            write_provenance "$pin" "$work/stock-images.txt" "$compat/expected-w2.provenance" "$fixture_manifest_hash" "$matrix_hash" "$agent_hash"
        fi
    fi
else
    ((compare_result == 0)) || exit "$compare_result"
    if $source_project_is_fixture; then
        echo "PASS: Hercules matches Plane v1.5.3 on a disposable copy of the w2 fixture; this does not prove the installation"
    else
        echo "PASS: Hercules matches Plane v1.5.3 on the installation copy; this does not prove the installation"
    fi
fi
