#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: bash hercules/checks/check.sh WORK SHA BASE
# WORK is reusable scratch space outside the checkout (about 3 GB per run).
# SHA is the full commit to test. BASE is the remote head being pushed to (git rev-parse origin/main), an ancestor of SHA.
# The diff checks (i18n-hardcoded, migration-guard, lint-diff) compare BASE..SHA, so a stale or equal BASE passes them without testing the change.
# Supported host: Linux x86_64 with GNU tools, Docker Compose v2, git, Python 3.12+, uv, curl, tar, flock, ss, openssl, and free loopback ports 8088 and 8443 (baseline), 8488 and 8843 (compat).
# Allow 6 GiB RAM for containers (the compat copy runs beside the API suite and the baseline), about 5 GB of images on
# first use, and about 20 minutes per warm run.
# PASS proves the exact SHA completed every check with the committed baseline; PENDING means missing evidence, never a pass.
# Record: ~/.local/state/hercules/checks/<SHA>/record.txt on this machine only; another machine must run the gate there.
# The pre-push hook reads records only from that folder; a run with XDG_STATE_HOME set writes evidence elsewhere.
# To activate the hook once in a checkout without Husky's core.hooksPath, run
# ln -s ../../.husky/pre-push .git/hooks/pre-push from the repository root.
set -euo pipefail

state=${XDG_STATE_HOME:-$HOME/.local/state}/hercules/checks
# Every check the gate writes to a record; the pre-push hook requires each of them ok.
checks=(trivy semgrep headers tests install format lint lint-diff types unit build i18n-sync i18n-scanner i18n-hardcoded ruff django-check migrations migration-guard baseline api compat)
if [[ ${1:-} == --pre-push ]]; then
    # The hook reads records only from the default state folder, so a record kept in a scratch XDG_STATE_HOME is not one.
    other_state=$state
    state=$HOME/.local/state/hercules/checks
    while read -r local_ref sha remote_ref remote_sha || [[ -n ${local_ref:-} ]]; do
        [[ -n ${local_ref:-} ]] || continue
        if [[ $sha =~ ^0+$ ]]; then
            echo "refused: deleting $remote_ref is not allowed; push a commit instead" >&2
            exit 1
        fi
        if ! commit=$(git rev-parse --verify --quiet "${sha}^{commit}"); then
            echo "refused: $sha does not point to a commit" >&2
            exit 1
        fi
        if ! pushed_checker=$(git rev-parse --verify --quiet "$commit:hercules/checks/check.sh" 2>/dev/null); then
            echo "refused: $commit has no hercules/checks/check.sh; only commits that include the gate can be pushed" >&2
            exit 1
        fi
        sha=$commit
        record=$state/$sha/record.txt
        hint=$remote_sha
        if [[ $remote_ref != refs/heads/* || $remote_sha =~ ^0+$ ]]; then
            hint='<remote-head-sha>'
        fi
        if [[ ! -r $record ]]; then
            if [[ $other_state != "$state" && -e $other_state/$sha/record.txt ]]; then
                echo "refused: no record for $sha at $record; a record exists at $other_state/$sha/record.txt, but the hook reads records only from $state; run the gate without XDG_STATE_HOME: bash hercules/checks/check.sh WORK $sha $hint" >&2
                exit 1
            fi
            echo "refused: no record for $sha at $record on this machine; run: bash hercules/checks/check.sh WORK $sha $hint" >&2
            exit 1
        fi
        if ! grep -Fxq "sha $sha" "$record"; then
            echo "refused: record for $sha at $record does not name $sha; run: bash hercules/checks/check.sh WORK $sha $hint" >&2
            exit 1
        fi
        if [[ $(tail -n1 "$record") != 'verdict PASS' ]]; then
            echo "refused: record for $sha at $record ends with '$(tail -n1 "$record")', not 'verdict PASS'; see its failing checks" >&2
            exit 1
        fi
        tree=$(git rev-parse "$sha^{tree}")
        record_tree=$(sed -n 's/^tree //p' "$record")
        if [[ $record_tree != "$tree" ]]; then
            echo "refused: record for $sha at $record has tree $record_tree, expected $tree; rerun the gate from that commit: bash hercules/checks/check.sh WORK $sha $hint" >&2
            exit 1
        fi
        record_checker=$(sed -n 's/^checker //p' "$record")
        if [[ $record_checker != "$pushed_checker" ]]; then
            echo "refused: record for $sha at $record has checker $record_checker, expected $pushed_checker; rerun the gate from that commit: bash hercules/checks/check.sh WORK $sha $hint" >&2
            exit 1
        fi
        bad_check=$(awk '$1 == "check" && $3 != "ok" {print; exit}' "$record")
        if [[ -n $bad_check ]]; then
            echo "refused: record for $sha at $record has check line '$bad_check', expected ok; rerun the gate from that commit: bash hercules/checks/check.sh WORK $sha $hint" >&2
            exit 1
        fi
        for name in "${checks[@]}"; do
            if ! grep -q "^check $name ok " "$record"; then
                echo "refused: record for $sha at $record lacks a passing $name check; rerun the gate from that commit: bash hercules/checks/check.sh WORK $sha $hint" >&2
                exit 1
            fi
        done
        base=$(sed -n 's/^base //p' "$record")
        if [[ $base == "$sha" ]]; then
            echo "refused: record for $sha at $record was tested against base $base equal to SHA; rerun the gate with the explicit base: bash hercules/checks/check.sh WORK $sha $hint" >&2
            exit 1
        fi
        if [[ $remote_ref == refs/heads/* && ! $remote_sha =~ ^0+$ && $base != "$remote_sha" ]]; then
            echo "refused: $sha was tested against base $base, but $remote_ref is now at $remote_sha; run: bash hercules/checks/check.sh WORK $sha $remote_sha" >&2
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
rules_hash=608db49226f57d2dc3ac0cf31ddfe1f1c7f45a2f42cf109388d8c8a6d6466ac4
db_pin=3ee410dea8ab8075fbace72bcb86d348564ba12bc0fa7b7807fcf22ccef51b1c
db_hash=24a731d6bb3f6f90591e8adbd2279b15ed5256466fb316421388d9320a8038ff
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
api_pid= compat_pid=
finish() {
    local status=$?
    trap - EXIT
    if [[ -n $api_pid ]]; then
        wait "$api_pid" || :
    fi
    if [[ -n $compat_pid ]]; then
        wait "$compat_pid" || :
    fi
    if (( status != 0 )); then
        if [[ $step == setup ]]; then
            echo "FAILED at setup (exit $status); no checks ran" >&2
        else
            echo "FAILED at $step (exit $status); containers removed; outputs in $work" >&2
        fi
    fi
    if [[ $step == setup ]]; then
        exit 2
    fi
    exit "$status"
}
trap finish EXIT
trap 'exit 1' INT TERM

if [[ $1 =~ [[:space:]] || $work =~ [[:space:]] ]]; then
    echo "error: WORK path '$1' contains whitespace; pass a path without spaces" >&2
    exit 2
fi
if [[ $work == *[,\"]* ]]; then
    echo "error: WORK path '$1' contains a comma or a double quote, which docker --mount cannot carry; pass a path without them" >&2
    exit 2
fi
if [[ $work == / || $work == "$root" || $work == "$root/"* ]] ||
    git -C "$work_parent" rev-parse --is-inside-work-tree 2>/dev/null | grep -qx true; then
    echo "error: WORK $1 must be outside the checkout $root" >&2
    exit 2
fi
[[ $base != "$sha" ]] ||
    { echo "error: BASE $base equals SHA $sha; pass the base commit you are pushing from (the current remote head)" >&2; exit 2; }
git -C "$root" merge-base --is-ancestor "$base" "$sha" ||
    { echo "error: BASE $base is not an ancestor of SHA $sha; pass the remote head you are pushing to" >&2; exit 2; }
[[ -n $(git -C "$root" for-each-ref --contains "$sha" --format='%(refname)' refs/heads refs/tags refs/remotes) ||
   $(git -C "$root" rev-parse HEAD) == "$sha" ]] ||
    { echo "error: SHA $sha is not reachable from any branch, tag or HEAD" >&2; exit 2; }
git -C "$root" show "$sha:hercules/checks/check.sh" 2>/dev/null | cmp -s "$0" - ||
    { echo "error: this check.sh differs from $sha; run hercules/checks/check.sh from that commit" >&2; exit 2; }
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
mkdir "$scan" "$api"
git -C "$root" archive "$sha" > "$work/tree.tar"
[[ $(git get-tar-commit-id < "$work/tree.tar") == "$sha" ]]
tar -xf "$work/tree.tar" -C "$scan"
tar -xf "$work/tree.tar" -C "$api"
git -C "$root" ls-tree -rz --name-only "$sha" > "$rec/tracked.txt"
# Files Hercules added after the pinned upstream commit carry the Hercules header, never Plane's.
git -C "$root" diff -z --no-renames --name-only --diff-filter=A 940e27cb8a31c153d9a96cc17934235c0149c9c8 "$sha" > "$rec/added.txt"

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
fetch trivy.tgz "https://github.com/aquasecurity/trivy/releases/download/v$trivy_pin/trivy_${trivy_pin}_Linux-64bit.tar.gz"
echo "$trivy_hash  trivy.tgz" | sha256sum -c -
fetch rules.tgz "https://codeload.github.com/semgrep/semgrep-rules/tar.gz/$rules_pin"
echo "$rules_hash  rules.tgz" | sha256sum -c -
run_tools=$work/tools
mkdir -p "$run_tools/node" "$run_tools/trivy" "$run_tools/semgrep-rules"
tar -xJf node.tar.xz --strip-components=1 -C "$run_tools/node"
tar -xzf trivy.tgz -C "$run_tools/trivy" trivy
rules=$run_tools/semgrep-rules
tar -xzf rules.tgz --strip-components=1 -C "$rules"
trivy=$run_tools/trivy/trivy
cache_db=$tools/trivycache/db/trivy.db
if [[ ! -f $cache_db ]]; then
    mkdir -p "$tools/trivycache/db" "$work/trivy-db"
    curl -fsSL "https://mirror.gcr.io/v2/aquasec/trivy-db/blobs/sha256:$db_pin" -o "$work/trivy-db.tar.gz"
    got_layer=$(sha256sum "$work/trivy-db.tar.gz" | cut -d' ' -f1)
    if [[ $got_layer != "$db_pin" ]]; then
        echo "error: Trivy DB layer sha256 $got_layer, expected $db_pin; update the db pin in hercules/checks/check.sh" >&2
        exit 2
    fi
    tar -xzf "$work/trivy-db.tar.gz" -C "$work/trivy-db" trivy.db metadata.json
    mv "$work/trivy-db/trivy.db" "$cache_db"
    mv "$work/trivy-db/metadata.json" "$tools/trivycache/db/metadata.json"
fi
got_db=$(sha256sum "$cache_db" | cut -d' ' -f1)
if [[ $got_db != "$db_hash" ]]; then
    echo "error: Trivy DB sha256 $got_db, expected $db_hash; refresh the database and update the db pin in hercules/checks/check.sh" >&2
    exit 2
fi
trivy_version=$("$trivy" --cache-dir "$tools/trivycache" version)
[[ $(awk '/^Version:/ {print $2}' <<< "$trivy_version") == "$trivy_pin" ]]
db=$(awk '/UpdatedAt:/ {print $2 "T" substr($3,1,8) "Z"}' <<< "$trivy_version")
[[ -n $db ]]
mkdir "$work/shims"
"$run_tools/node/bin/node" "$run_tools/node/bin/corepack" enable --install-directory "$work/shims" pnpm
export PATH="$work/shims:$run_tools/node/bin:$PATH"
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
    while IFS== read -r key _; do
        if [[ $key =~ ^[A-Z][A-Z0-9_]*$ ]]; then unset "$key"; fi
    done < deployments/cli/community/variables.env
    cp apps/api/.env.example apps/api/.env
    # The test image's bases are local images named by plain tag (BuildKit asks the registry about any digest
    # reference), each the index digest pinned in Dockerfile.dev's default for that argument; the gate never pulls.
    for base in "hercules-base/uv-index:0.12.21 sha256:a7aed3216253ee804de3e2d8afa5073baa1a177335345d43845cd4165e43b711" \
        "hercules-base/python-index:3.12.5-alpine sha256:bb5d0ac04679d78a1258e7dfacdb4d9bdefe9a10480eaf9b4bb09445d076369f"; do
        if [[ $(docker image inspect --format '{{.Id}}' "${base% *}" 2>/dev/null) != "${base#* }" ]]; then
            status api FAIL "$((SECONDS-begin))" "compose=$docker_version" "base image ${base% *} (${base#* }) is not in the local image store; the gate never pulls: restore it from local blobs, or run build.sh --refresh where network access is approved"
            exit 0
        fi
    done
    # The test image builds from BuildKit's cache: a dead proxy (predefined proxy arguments keep the cache keys)
    # stops any step that would download. The tests reach nothing outside the host.
    cat > "$work/api-egress.yml" <<'YML'
services:
  api-tests:
    build:
      args:
        HTTP_PROXY: http://127.0.0.1:1
        http_proxy: http://127.0.0.1:1
        HTTPS_PROXY: http://127.0.0.1:1
        https_proxy: http://127.0.0.1:1
        ALL_PROXY: http://127.0.0.1:1
        all_proxy: http://127.0.0.1:1
        NO_PROXY: ""
        no_proxy: ""
        UV_IMAGE: hercules-base/uv-index:0.12.21
        PYTHON_IMAGE: hercules-base/python-index:3.12.5-alpine
    environment:
      UV_OFFLINE: "1"
    extra_hosts:
      - "telemetry.plane.so:127.0.0.1"
      - "api.github.com:127.0.0.1"
networks:
  test_env:
    internal: true
    driver_opts:
      com.docker.network.bridge.enable_ip_masquerade: "false"
YML
    project=hercules-check-${sha:0:12}
    compose=(docker compose -p "$project" -f docker-compose-test.yml -f "$work/api-egress.yml")
    image=$project-api-tests
    cleanup_api() {
        local result=0
        "${compose[@]}" down -v --remove-orphans || result=1
        if docker image inspect "$image" >/dev/null 2>&1; then
            docker run --rm --pull never --network none --mount "type=bind,src=$api/apps/api,dst=/code" --entrypoint chown \
                "$image" -R "$(id -u):$(id -g)" /code || result=1
            docker image rm "$image" || result=1
        fi
        return "$result"
    }
    trap 'cleanup_api >> "$rec/api-cleanup.log" 2>&1' EXIT
    verdict=PENDING
    versions="compose=$docker_version workers=${API_TEST_WORKERS:-4}"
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
              $hosts == *api.github.com:127.0.0.1* && $internal == true ]]; then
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

# The pre-commit hook lints staged files with oxlint --deny-warnings; a commit made with --no-verify skips it.
# The gate applies the same rule to every file added, changed or renamed in BASE..SHA by a Hercules commit, so the
# record carries it. Commits reachable from the checkout's upstream remote or an upstream-* tag are Plane's: a merge
# or rebase of upstream brings their files into the range with upstream's warnings. A merge commit counts for the
# files it resolved (diff-tree --cc). The range's own lint policy applies, so lint-policy.txt names every lint config
# changed in the range and every disable comment added to a linted file; the check's record line carries it.
lint_diff() {
    local files=() linted=() commits=() touched=() commit path configs=() disables
    local -A hercules=()
    mapfile -t commits < <(git -C "$root" rev-list "$base..$sha" --not --remotes=upstream --tags='upstream-*')
    wait "$!" || return
    for commit in "${commits[@]}"; do
        mapfile -d '' touched < <(git -C "$root" diff-tree -z -r --cc --no-commit-id --name-only "$commit")
        wait "$!" || return
        for path in "${touched[@]}"; do hercules[$path]=1; done
    done
    mapfile -d '' files < <(git -C "$root" diff -z --name-only --diff-filter=ACMRT "$base" "$sha" -- \
        '*.js' '*.jsx' '*.ts' '*.tsx' '*.cjs' '*.mjs' '*.cts' '*.mts')
    wait "$!" || return
    for path in "${files[@]}"; do
        [[ -z ${hercules[$path]+x} ]] || linted+=("$path")
    done
    mapfile -d '' files < <(git -C "$root" diff -z --no-renames --name-only "$base" "$sha")
    wait "$!" || return
    for path in "${files[@]}"; do
        case ${path##*/} in .oxlintrc.json|oxlint.config.*|.eslintignore) configs+=("$(printf '%q' "$path")") ;; esac
    done
    disables=
    if (( ${#linted[@]} )); then
        disables=$(git -C "$root" --literal-pathspecs diff -U0 --no-color "$base" "$sha" -- "${linted[@]}" | awk '
            /^diff --git / {hunk = 0} /^\+\+\+ / {file = substr($0, 7)} /^@@/ {hunk = 1}
            hunk && /^\+/ && /(oxlint|eslint)-disable/ {if (!(file in n)) order[++k] = file; n[file]++}
            END {for (i = 1; i <= k; i++) printf "%s%s(%d)", (i > 1 ? "," : ""), order[i], n[order[i]]}') || return
    fi
    {
        (( ${#configs[@]} == 0 )) || printf 'lint-config=%s' "$(IFS=,; printf '%s' "${configs[*]}")"
        (( ${#configs[@]} == 0 )) || [[ -z $disables ]] || printf ' '
        [[ -z $disables ]] || printf 'disable-comments=%s' "$disables"
    } > "$rec/lint-policy.txt"
    printf 'files=%s\n' "${#linted[@]}"
    (( ${#linted[@]} == 0 )) || "${pnpm[@]}" exec oxlint --deny-warnings -- "${linted[@]}"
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
        --ignorefile .trivyignore.yaml --format json --output "$rec/trivy.json" .
    if semgrep_version=$("${semgrep[@]}" --version 2>"$rec/semgrep-version.log") && [[ $semgrep_version == "$semgrep_pin" ]]; then
        # HERC-SEMGREP-001: under host load a rule can pass Semgrep's 5 s per-file default, leaving the scan unclean
        # (PENDING). 30 s absorbs load; on a quiet host every rule finishes well inside 5 s, so the findings are the same.
        run semgrep "semgrep=$semgrep_version rules=$rules_pin" "" "${semgrep[@]}" scan --metrics=off --disable-version-check \
            --timeout 30 --severity ERROR --severity WARNING --exclude pnpm-lock.yaml --config "$rules/python" \
            --config "$rules/typescript" --config "$rules/javascript" --config "$rules/dockerfile" --json --output "$rec/semgrep.json"
    else
        status semgrep PENDING 0 "semgrep=$semgrep_pin rules=$rules_pin" "pinned Semgrep version unavailable"
    fi
    for name in trivy semgrep; do
        sed -i "s/^$name FAIL /$name PENDING /" "$rec/$name.status"
    done
    status headers ok 0 "python=${host_python#Python }"
    cd "$src"
    run tests "python=${host_python#Python } git=$(git version | cut -d' ' -f3)" "" bash hercules/checks/test.sh
    run install "node=$node_pin pnpm=$pnpm_version" "" "${pnpm[@]}" install --frozen-lockfile
    if [[ $(cut -d' ' -f2 "$rec/install.status") == ok ]]; then
        turbo_version=$("${pnpm[@]}" turbo --version)
        run format "turbo=$turbo_version" "" "${pnpm[@]}" turbo run check:format
        run lint "turbo=$turbo_version" "" "${pnpm[@]}" turbo run check:lint
        run lint-diff "oxlint=$("${pnpm[@]}" exec oxlint --version | awk '{print $NF}')" "base=$base" lint_diff
        if [[ -s $rec/lint-policy.txt ]]; then
            printf '%s %s\n' "$(<"$rec/lint-diff.status")" "$(<"$rec/lint-policy.txt")" > "$rec/lint-diff.status"
        fi
        run types "turbo=$turbo_version" "" "${pnpm[@]}" turbo run check:types
        # HERC-UNIT-001: the @plane/blocks tests time out under image-build load, so unit starts once compat's images exist.
        until [[ -e $rec/compat-images.done ]]; do sleep 1; done
        run unit "turbo=$turbo_version valkey=$valkey_image" "" unit_tests
        run build "turbo=$turbo_version" "" "${pnpm[@]}" turbo run build
        run i18n-sync "pnpm=$pnpm_version" "" "${pnpm[@]}" --filter=@plane/i18n check:sync
        run i18n-scanner "pnpm=$pnpm_version" "" "${pnpm[@]}" --filter=@plane/i18n test:hardcoded
        run i18n-hardcoded "pnpm=$pnpm_version" "base=$base" hardcoded
    else
        for name in format lint lint-diff types unit build i18n-sync i18n-scanner i18n-hardcoded; do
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

# The unit tests run with the test compose's valkey on a loopback port, so hocuspocus-v3's Redis cases run (ruling 272
# (1)); expected-counts.txt pins unit skipped at 0.
valkey_image=$(sed -n '/^  test-redis:$/,/^    image:/s/^    image: *//p' docker-compose-test.yml 2>/dev/null || :)
unit_tests() {
    local name=hercules-check-unit-${sha:0:12} port= result=0 try
    docker network create -o com.docker.network.bridge.enable_ip_masquerade=false "$name" > /dev/null &&
        docker run -d --rm --pull never --name "$name" --network "$name" -p 127.0.0.1::6379 "$valkey_image" > /dev/null &&
        port=$(docker port "$name" 6379/tcp | head -n1) || result=1
    for try in {1..60}; do
        (( result == 0 )) || break
        docker exec "$name" valkey-cli ping 2>/dev/null | grep -qx PONG && break
        sleep 0.5
    done
    if (( result == 0 )) && docker exec "$name" valkey-cli ping 2>/dev/null | grep -qx PONG; then
        TEST_REDIS_URL=redis://$port "${pnpm[@]}" turbo run test || result=$?
    else
        echo "valkey for the unit tests did not start (image $valkey_image)" >&2
        result=1
    fi
    docker rm -f "$name" > /dev/null 2>&1 || :
    docker network rm "$name" > /dev/null || result=1
    return "$result"
}

compat_build_and_run() {
    local result=0 name
    bash hercules/existing/build.sh "$sha" "$work/compat-images" || result=$?
    touch "$rec/compat-images.done"
    (( result == 0 )) || return "$result"
    HERCULES_TAG=${sha:0:12} bash hercules/compat/compat.sh "$work/compat" hercules || result=$?
    # The work tree is disposable; keep the results with the record, also after a failure.
    mkdir -p "$rec/compat"
    for name in compare-matrix.txt compare-agent.txt mcp.txt exit.txt si4.txt faults.txt live.txt compare-parity.txt; do
        if [[ -f $work/compat/$name ]]; then cp -- "$work/compat/$name" "$rec/compat/$name"; fi
    done
    (( result == 0 )) || return "$result"
    grep -qE '^SI-1 PASS ' "$rec/compat/compare-matrix.txt" &&
        grep -qE '^AGENT PASS ' "$rec/compat/compare-agent.txt" &&
        grep -qE '^MCP PASS ' "$rec/compat/mcp.txt" &&
        grep -qE '^EXIT PASS ' "$rec/compat/exit.txt" &&
        grep -qE '^SI-4 PASS: ' "$rec/compat/si4.txt" &&
        grep -qE '^LIVE PASS ' "$rec/compat/live.txt"
}

compat_doc_only() {
    local path name
    while IFS= read -r path; do
        [[ -n $path ]] || continue
        name=${path##*/}
        case ${name,,} in
            *.md|licen[cs]e|licen[cs]e.txt|copyright|copyright.txt|notice|notice.txt) ;;
            *) return 1;;
        esac
    done
    return 0
}

compat_lane() {
    local version=compose=$docker_version fixture=$HOME/.local/state/hercules/fixture match diff_error detail
    diff_error=$(mktemp)
    if ! match=$(git diff --name-only "$base" "$sha" 2>"$diff_error"); then
        detail=$(tr '\n' ' ' < "$diff_error")
        rm -f -- "$diff_error"
        status compat FAIL 0 "$version" "could not determine changed paths: git diff $base..$sha failed (${detail:-no error text}); run: git diff --name-only $base $sha"
    elif [[ -z $match ]]; then
        rm -f -- "$diff_error"
        status compat FAIL 0 "$version" "empty diff between BASE $base and SHA $sha; an empty diff is not docs-only; pass the base commit you are pushing from"
    elif compat_doc_only <<< "$match"; then
        rm -f -- "$diff_error"
        status compat ok 0 "$version" "skipped: only docs and licence files changed since BASE"
    elif ! $docker_ready; then
        rm -f -- "$diff_error"
        status compat PENDING 0 "$version" "Docker unavailable"
    elif [[ ! -s $fixture/manifest.txt || ! -s $fixture/plane.env || ! -s $fixture/password ]]; then
        rm -f -- "$diff_error"
        status compat PENDING 0 "$version" "kept fixture unavailable; rebuild: fixture.sh ~/.local/state/hercules/fixture destroy, up, seed w2, verify"
    else
        rm -f -- "$diff_error"
        run compat "$version" "SI-1 fixture matrix, agent calls, MCP workflow, W3 exit test, SI-4 collector and live checks; details in $rec/compat/ (compare-matrix.txt, compare-agent.txt, mcp.txt, exit.txt, si4.txt, faults.txt, live.txt, compare-parity.txt); run output in compat.log" compat_build_and_run
    fi
}

unit_flake_only() {
    local log=$rec/unit.log plain=$rec/unit-plain.log tasks
    [[ -f $log ]] || return 1
    sed -E 's/\x1b\[[0-9;]*m//g' "$log" > "$plain" || return 1
    tasks=$(grep -E '^[[:space:]]*Tasks:[[:space:]]+[0-9]+ successful, [0-9]+ total$' "$plain" || :)
    [[ $(grep -c '^[[:space:]]*Tasks:' "$plain" || :) == 1 ]] || return 1
    [[ $tasks =~ ^[[:space:]]*Tasks:[[:space:]]+([0-9]+)\ successful,\ ([0-9]+)\ total$ ]] || return 1
    (( BASH_REMATCH[2] == BASH_REMATCH[1] + 1 )) || return 1
    [[ $(grep -c '^ *Failed: *@plane/blocks#test$' "$plain" || :) == 1 ]] || return 1
    [[ $(grep '^ *Failed:' "$plain" | grep -vcE '^ *Failed: *@plane/blocks#test$' || :) == 0 ]] || return 1
    [[ $(grep -cE ':[[:space:]]+FAIL[[:space:]]' "$plain" || :) == 1 ]] || return 1
    grep -qE '^@plane/blocks:test:[[:space:]]+FAIL.*src/select/select\.test\.tsx > .* > selects a row the keyboard walked past the rendered window$' "$plain" || return 1
    grep -qF 'Error: Test timed out in 5000ms.' "$plain" || return 1
    grep -qE 'Test Files[[:space:]]+1 failed' "$plain" || return 1
    grep -qE 'Tests[[:space:]]+1 failed' "$plain" || return 1
}

unit_retry() (
    [[ $(cut -d' ' -f2 "$rec/unit.status" 2>/dev/null) == FAIL ]] || return 0
    unit_flake_only || return 0
    local begin=$SECONDS outcome=failed verdict=FAIL detail name old_verdict old_duration old_versions rest retry_seconds
    cd "$src"
    if "${pnpm[@]}" --filter=@plane/blocks test > "$rec/unit-retry.log" 2>&1; then
        outcome=passed verdict=ok
    fi
    retry_seconds=$((SECONDS-begin))
    detail="flake HERC-UNIT-001: @plane/blocks select.test.tsx timed out in 5000ms (original failure), retried ${retry_seconds}s, $outcome"
    read -r name old_verdict old_duration old_versions rest < "$rec/unit.status"
    status unit "$verdict" "$(( ${old_duration%s} + retry_seconds ))" "$old_versions" "$detail"
)

step=checks
# Three lanes at once: the API suite and the compat copy (its own ports 8488/8843, its own lock) run beside the host
# checks, whose baseline uses 8088/8443. The HERC-UNIT-001 retry still waits for the API lane only.
api_lane & api_pid=$!
# The lane marks its image build done on every path (skipped, PENDING, failed), so the unit check never waits forever.
( trap '[[ -e $rec/compat-images.done ]] || touch "$rec/compat-images.done"' EXIT; compat_lane ) & compat_pid=$!
host_lane
wait "$api_pid" || :
api_pid=
unit_retry
wait "$compat_pid" || :
compat_pid=

for name in "${checks[@]}"; do
    if [[ ! -s $rec/$name.status ]]; then
        status "$name" PENDING 0 "version=unavailable" "check did not finish"
    fi
    cat "$rec/$name.status"
done > "$rec/checks.txt"
step=verdict
elapsed=$((SECONDS-start_seconds))
budget=
(( elapsed <= 1350 )) || budget=' regression=over-25min'
{
    printf 'sha %s\nbase %s\ntree %s\nchecker %s\n' "$sha" "$base" \
        "$(git rev-parse "$sha^{tree}")" "$(git rev-parse "$sha:hercules/checks/check.sh")"
    printf 'started %s finished %s host cores=%s mem=%sMiB elapsed=%ss%s\n' "$started" \
        "$(date -u +%FT%TZ)" "$(nproc)" "$(awk '/MemTotal:/ {printf "%d", $2/1024}' /proc/meminfo)" "$elapsed" "$budget"
    printf 'logs %s\n' "$rec"
} > "$rec/record.txt"
result=0
python3 "$src/hercules/checks/compare.py" "$rec" "$scan" "$rules" "$src/hercules/checks/known-failures.txt" \
    "$src/hercules/checks/expected-counts.txt" \
    >> "$rec/record.txt" || result=$?
verdict=$(tail -n1 "$rec/record.txt")
case $verdict in
    'verdict PASS'|'verdict FAIL'|'verdict PENDING') ;;
    *) verdict='verdict PENDING'; printf '%s\n' "$verdict" >> "$rec/record.txt"; result=1 ;;
esac
cp "$rec/record.txt" "$rec/publish.txt"
mv "$rec/publish.txt" "$record"
step=${verdict#verdict }
word=${verdict#verdict }
if [[ $word == PENDING ]]; then
    echo "PENDING: $sha (missing evidence, not a pass) Record: $record"
else
    echo "$word: $sha Record: $record"
fi
exit "$result"
