#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: bash hercules/checks/check.sh WORK SHA BASE
# WORK is reusable scratch space outside the checkout (about 3 GB per run).
# SHA is the full commit to test. BASE is the full SHA of the remote branch head.
# Requires Linux x86_64, Docker with Compose v2, git, Python 3.12+, uv, curl, tar,
# flock, and free loopback ports 8088 and 8443. Allow 3 GiB RAM for containers,
# about 5 GB of images on first use, and 13–19 minutes per warm run.
# PASS proves the exact SHA completed every check with the committed baseline.
# To activate the hook once in a checkout without Husky's core.hooksPath, run
# ln -s ../../.husky/pre-push .git/hooks/pre-push from the repository root.
set -euo pipefail

state=${XDG_STATE_HOME:-$HOME/.local/state}/hercules/checks
if [[ ${1:-} == --pre-push ]]; then
    while read -r local_ref sha remote_ref remote_sha; do
        if [[ $sha =~ ^0+$ ]]; then
            echo "refused: deletion of $remote_ref" >&2
            exit 1
        fi
        record=$state/$sha/record.txt
        if [[ ! -r $record ]] || ! grep -Fxq "sha $sha" "$record" ||
            [[ $(tail -n1 "$record") != 'verdict PASS' ]]; then
            echo "refused: $sha has no PASS record" >&2
            exit 1
        fi
        base=$(sed -n 's/^base //p' "$record")
        if [[ $remote_ref == refs/heads/* && ! $remote_sha =~ ^0+$ && $base != "$remote_sha" ]]; then
            echo "refused: $sha tested against base $base, remote is at $remote_sha; rerun check.sh WORK $sha $remote_sha" >&2
            exit 1
        fi
        echo "push $sha -> $remote_ref: tested, record $record"
    done
    exit 0
fi

node_pin=22.22.0
node_hash=9aa8e9d2298ab68c600bd6fb86a6c13bce11a4eca1ba9b39d79fa021755d7c37
trivy_pin=0.77.0
trivy_hash=c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6
semgrep_pin=1.190.0
rules_pin=bcee624f7732fd29d7fea9a3256a4aa9d3a9bbe3
uv_pin=0.12.21

if [[ $# != 3 || ! $2 =~ ^[0-9a-f]{40}$ || ! $3 =~ ^[0-9a-f]{40}$ ]]; then
    echo "usage: bash hercules/checks/check.sh WORK SHA BASE (see script header)" >&2
    exit 2
fi
sha=$2 base=$3
root=$(git rev-parse --show-toplevel) || exit 2
work=$(realpath -m -- "$1")
work_parent=$work
while [[ ! -d $work_parent && $work_parent != / ]]; do
    work_parent=$(dirname "$work_parent")
done
step=setup
started=$(date -u +%FT%TZ)
start_seconds=$SECONDS
api_pid=
finish() {
    local status=$?
    trap - EXIT
    if [[ -n $api_pid ]]; then
        wait "$api_pid" || :
    fi
    if (( status != 0 )); then
        echo "FAILED at $step (exit $status); containers removed; outputs in $work" >&2
    fi
    if [[ $step == setup ]]; then
        exit 2
    fi
    exit "$status"
}
trap finish EXIT
trap 'exit 1' INT TERM

if [[ $work == / || $work == "$root" || $work == "$root/"* ]] ||
    git -C "$work_parent" rev-parse --is-inside-work-tree 2>/dev/null | grep -qx true; then
    echo "WORK must be outside the checkout" >&2
    exit 2
fi
git -C "$root" merge-base --is-ancestor "$base" "$sha"
[[ -n $(git -C "$root" for-each-ref --contains "$sha" --format='%(refname)' refs/heads refs/tags refs/remotes) ||
   $(git -C "$root" rev-parse HEAD) == "$sha" ]]
exec 9>"/tmp/hercules-check-$UID.lock"
flock -n 9
mkdir -p "$work" "$state/$sha"
work=$(mktemp -d "$work/run.XXXXXXXX")
record=$state/$sha/record.txt
rec=$(mktemp -d "$state/$sha/run.XXXXXXXX")
: > "$record"
src=$work/src
scan=$work/scan
api=$work/api
git clone -q --no-local --no-checkout "$root" "$src"
git -C "$src" -c advice.detachedHead=false checkout -q --detach "$sha"
[[ $(git -C "$src" rev-parse HEAD) == "$sha" && -z $(git -C "$src" status --porcelain --ignored) ]]
cmp -s "$0" "$src/hercules/checks/check.sh" || { echo "run check.sh from the commit under test" >&2; exit 2; }
mkdir "$scan" "$api"
git -C "$root" archive "$sha" > "$work/tree.tar"
[[ $(git get-tar-commit-id < "$work/tree.tar") == "$sha" ]]
tar -xf "$work/tree.tar" -C "$scan"
tar -xf "$work/tree.tar" -C "$api"
git -C "$root" ls-tree -rz --name-only "$sha" > "$rec/tracked.txt"

tools=${XDG_CACHE_HOME:-$HOME/.cache}/hercules-check
mkdir -p "$tools"
cd "$tools"
fetch() {
    if [[ ! -f $1 ]]; then
        curl -fsSL "$2" -o "$1.download"
        mv "$1.download" "$1"
    fi
}
fetch node.tar.xz "https://nodejs.org/dist/v$node_pin/node-v$node_pin-linux-x64.tar.xz"
echo "$node_hash  node.tar.xz" | sha256sum -c -
if [[ ! -x node/bin/node ]]; then
    mkdir -p node
    tar -xJf node.tar.xz --strip-components=1 -C node
fi
fetch trivy.tgz "https://github.com/aquasecurity/trivy/releases/download/v$trivy_pin/trivy_${trivy_pin}_Linux-64bit.tar.gz"
echo "$trivy_hash  trivy.tgz" | sha256sum -c -
if [[ ! -x trivy/trivy ]]; then
    mkdir -p trivy
    tar -xzf trivy.tgz -C trivy trivy
fi
fetch rules.tgz "https://codeload.github.com/semgrep/semgrep-rules/tar.gz/$rules_pin"
[[ $(gzip -dc rules.tgz | git get-tar-commit-id) == "$rules_pin" ]]
rules=$tools/semgrep-rules
if [[ ! -d $rules ]]; then
    mkdir "$rules"
    tar -xzf rules.tgz --strip-components=1 -C "$rules"
fi
trivy=$tools/trivy/trivy
if [[ ! -f $tools/trivycache/db/trivy.db ]]; then
    "$trivy" image --download-db-only --cache-dir "$tools/trivycache" --db-repository mirror.gcr.io/aquasec/trivy-db:2 --disable-telemetry
fi
trivy_version=$("$trivy" --cache-dir "$tools/trivycache" version)
[[ $(awk '/^Version:/ {print $2}' <<< "$trivy_version") == "$trivy_pin" ]]
db=$(awk '/UpdatedAt:/ {print $2 "T" substr($3,1,8) "Z"}' <<< "$trivy_version")
[[ -n $db ]]
mkdir "$work/shims"
"$tools/node/bin/node" "$tools/node/bin/corepack" enable --install-directory "$work/shims" pnpm
export PATH="$work/shims:$tools/node/bin:$PATH"
export TURBO_TELEMETRY_DISABLED=1 COREPACK_ENABLE_DOWNLOAD_PROMPT=0
[[ $(cat "$src/.node-version") == "$node_pin" && $(node --version) == "v$node_pin" ]]
pnpm=(corepack pnpm)
uv=(uvx --from "uv==$uv_pin" uv)
semgrep=(uvx --from "semgrep==$semgrep_pin" semgrep)
cd "$src"
pnpm_version=$("${pnpm[@]}" --version)
host_python=$(python3 --version)
docker_version=$(docker compose version --short 2>/dev/null || :)
docker_ready=false
docker info > "$rec/docker.log" 2>&1 && docker_ready=true

status() {
    printf '%s %s %ss %s | %s\n' "$1" "$2" "$3" "$4" "${5:-}" > "$rec/$1.status"
}

run() {
    local name=$1 versions=$2 details=$3 begin=$SECONDS verdict=ok
    shift 3
    ( "$@" ) > "$rec/$name.log" 2>&1 || verdict=FAIL
    status "$name" "$verdict" "$((SECONDS-begin))" "$versions" "$details"
    printf '%s %s\n' "$name" "$verdict"
}

api_lane() (
    begin=$SECONDS
    if ! $docker_ready; then
        status api PENDING 0 "compose=$docker_version" "Docker unavailable"
        exit 0
    fi
    cd "$api"
    cp apps/api/.env.example apps/api/.env
    cat > "$work/api-egress.yml" <<'YML'
services:
  api-tests:
    extra_hosts:
      - "telemetry.plane.so:127.0.0.1"
      - "api.github.com:127.0.0.1"
YML
    project=hercules-check-${sha:0:12}
    compose=(docker compose -p "$project" -f docker-compose-test.yml -f "$work/api-egress.yml")
    image=$project-api-tests
    cleanup_api() {
        local result=0
        "${compose[@]}" down -v --remove-orphans || result=1
        if docker image inspect "$image" >/dev/null 2>&1; then
            docker run --rm --network none -v "$api/apps/api:/code" --entrypoint chown \
                "$image" -R "$(id -u):$(id -g)" /code || result=1
            docker image rm "$image" || result=1
        fi
        return "$result"
    }
    trap 'cleanup_api >> "$rec/api-cleanup.log" 2>&1' EXIT
    verdict=PENDING
    versions="compose=$docker_version"
    detail="API build, versions, pytest exit or network checks did not complete"
    if "${compose[@]}" build api-tests > "$rec/api-build.log" 2>&1 &&
        "${compose[@]}" run --rm --no-deps --entrypoint sh api-tests \
            -c 'python --version && uv --version && pytest --version' > "$rec/api-versions.log" 2>&1; then
        versions+=" $(awk '/^(Python|uv|pytest) / {print tolower($1) "=" $2}' "$rec/api-versions.log" | paste -sd ' ')"
        api_exit=0
        "${compose[@]}" up --build --abort-on-container-exit --exit-code-from api-tests > "$rec/api.log" 2>&1 || api_exit=$?
        container=$("${compose[@]}" ps -aq api-tests)
        hosts=$(docker inspect --format '{{.HostConfig.ExtraHosts}}' "$container" 2>/dev/null || :)
        internal=$(docker network inspect --format '{{.Internal}}' "${project}_test_env" 2>/dev/null || :)
        "${compose[@]}" ps -aq | xargs -r docker inspect --format '{{.Name}} {{.Image}}' > "$rec/api-images.txt"
        if [[ $api_exit -le 1 && $hosts == *telemetry.plane.so:127.0.0.1* &&
              $hosts == *api.github.com:127.0.0.1* && $internal == false ]]; then
            verdict=ok
        fi
    fi
    if ! cleanup_api >> "$rec/api-cleanup.log" 2>&1; then
        verdict=FAIL
        detail="API teardown failed"
    else
        trap - EXIT
    fi
    status api "$verdict" "$((SECONDS-begin))" "$versions" "$detail"
)

hardcoded() {
    local output result=0
    output=$("${pnpm[@]}" --filter=@plane/i18n check:hardcoded --base "$base" 2>&1) || result=$?
    printf '%s\n' "$output"
    [[ $result == 0 && $output != *Skipping* ]]
}

migration_guard() {
    local changes
    changes=$(git diff --name-status --diff-filter=MDR "$base" "$sha" -- 'apps/api/*/migrations/*.py') || return
    printf '%s\n' "$changes"
    [[ -z $changes ]]
}

host_lane() {
    local begin=$SECONDS name turbo_version py_versions django_version semgrep_version
    cd "$scan"
    run trivy "trivy=$trivy_pin db=$db" "" "$trivy" fs --cache-dir "$tools/trivycache" --skip-db-update \
        --offline-scan --skip-version-check --disable-telemetry --scanners vuln,secret,license \
        --severity HIGH,CRITICAL --ignorefile .trivyignore --format json --output "$rec/trivy.json" .
    if semgrep_version=$("${semgrep[@]}" --version 2>"$rec/semgrep-version.log") && [[ $semgrep_version == "$semgrep_pin" ]]; then
        run semgrep "semgrep=$semgrep_version rules=$rules_pin" "" "${semgrep[@]}" scan --metrics=off --disable-version-check \
            --severity ERROR --severity WARNING --exclude pnpm-lock.yaml --config "$rules/python" \
            --config "$rules/typescript" --config "$rules/javascript" --config "$rules/dockerfile" --json --output "$rec/semgrep.json"
    else
        status semgrep PENDING 0 "semgrep=$semgrep_pin rules=$rules_pin" "pinned Semgrep version unavailable"
    fi
    for name in trivy semgrep; do
        sed -i "s/^$name FAIL /$name PENDING /" "$rec/$name.status"
    done
    status headers ok 0 "python=${host_python#Python }"
    cd "$src"
    run install "node=$node_pin pnpm=$pnpm_version" "" "${pnpm[@]}" install --frozen-lockfile
    if [[ $(cut -d' ' -f2 "$rec/install.status") == ok ]]; then
        turbo_version=$("${pnpm[@]}" turbo --version)
        run format "turbo=$turbo_version" "" "${pnpm[@]}" turbo run check:format
        run lint "turbo=$turbo_version" "" "${pnpm[@]}" turbo run check:lint
        run types "turbo=$turbo_version" "" "${pnpm[@]}" turbo run check:types
        run unit "turbo=$turbo_version" "" "${pnpm[@]}" turbo run test
        run build "turbo=$turbo_version" "" "${pnpm[@]}" turbo run build
        run i18n-sync "pnpm=$pnpm_version" "" "${pnpm[@]}" --filter=@plane/i18n check:sync
        run i18n-scanner "pnpm=$pnpm_version" "" "${pnpm[@]}" --filter=@plane/i18n test:hardcoded
        run i18n-hardcoded "pnpm=$pnpm_version" "base=$base" hardcoded
    else
        for name in format lint types unit build i18n-sync i18n-scanner i18n-hardcoded; do
            status "$name" PENDING 0 "pnpm=$pnpm_version" "install failed"
        done
    fi
    cd "$src/apps/api"
    if "${uv[@]}" sync --locked > "$rec/uv-sync.log" 2>&1; then
        py_versions="uv=$uv_pin python=$(.venv/bin/python --version | cut -d' ' -f2)"
        run ruff "ruff=$(.venv/bin/ruff --version | cut -d' ' -f2) $py_versions" "" "${uv[@]}" run --no-sync ruff check .
        django_version="$(.venv/bin/python -m django --version)"
        export DJANGO_SETTINGS_MODULE=plane.settings.production SECRET_KEY=local-migration-check
        export REDIS_URL=redis://127.0.0.1:6379/0 DATABASE_URL=postgresql://ci:ci@127.0.0.1:5432/ci
        run django-check "django=$django_version $py_versions" "" "${uv[@]}" run --no-sync python manage.py check
        run migrations "django=$django_version $py_versions" "" "${uv[@]}" run --no-sync python manage.py makemigrations --check --dry-run
    else
        status ruff FAIL 0 "uv=$uv_pin" "uv sync failed"
        status django-check PENDING 0 "uv=$uv_pin" "uv sync failed"
        status migrations PENDING 0 "uv=$uv_pin" "uv sync failed"
    fi
    cd "$src"
    run migration-guard "git=$(git version | cut -d' ' -f3)" "base=$base" migration_guard
    if $docker_ready; then
        run baseline "compose=$docker_version playwright=1.65.0 node=$node_pin" "" bash hercules/baseline/run.sh "$work/baseline" 1
        if [[ $(cut -d' ' -f2 "$rec/baseline.status") == ok ]]; then
            sed -i 's/| $/| compare=identical render=64x64/' "$rec/baseline.status"
        fi
    else
        status baseline PENDING 0 "compose=$docker_version" "Docker unavailable"
    fi
    printf '%s\n' "$((SECONDS-begin))" > "$rec/host-seconds.txt"
}

step=checks
api_lane & api_pid=$!
host_lane
wait "$api_pid" || :
api_pid=

checks=(trivy semgrep headers install format lint types unit build i18n-sync i18n-scanner i18n-hardcoded ruff django-check migrations migration-guard baseline api)
for name in "${checks[@]}"; do
    if [[ ! -s $rec/$name.status ]]; then
        status "$name" PENDING 0 "version=unavailable" "check did not finish"
    fi
    cat "$rec/$name.status"
done > "$rec/checks.txt"
step=verdict
elapsed=$((SECONDS-start_seconds))
budget=
(( elapsed <= 1500 )) || budget=' regression=over-25min'
{
    printf 'sha %s\nbase %s\ntree %s\nchecker %s\n' "$sha" "$base" \
        "$(git rev-parse "$sha^{tree}")" "$(git rev-parse "$sha:hercules/checks/check.sh")"
    printf 'started %s finished %s host cores=%s mem=%sMiB elapsed=%ss%s\n' "$started" \
        "$(date -u +%FT%TZ)" "$(nproc)" "$(awk '/MemTotal:/ {printf "%d", $2/1024}' /proc/meminfo)" "$elapsed" "$budget"
    printf 'logs %s\n' "$rec"
} > "$rec/record.txt"
result=0
python3 "$src/hercules/checks/compare.py" "$rec" "$scan" "$rules" "$src/hercules/checks/known-failures.txt" \
    >> "$rec/record.txt" || result=$?
verdict=$(tail -n1 "$rec/record.txt")
case $verdict in
    'verdict PASS'|'verdict FAIL'|'verdict PENDING') ;;
    *) verdict='verdict PENDING'; printf '%s\n' "$verdict" >> "$rec/record.txt"; result=1 ;;
esac
cp "$rec/record.txt" "$rec/publish.txt"
mv "$rec/publish.txt" "$record"
step=${verdict#verdict }
if (( result == 0 )); then
    echo "PASS: $sha Record: $record"
else
    echo "FAIL: $sha Record: $record"
fi
exit "$result"
