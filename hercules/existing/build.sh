#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: build.sh [--refresh] SHA OUT. Build five local images from a committed archive, with Docker BuildKit.
# OUT must be outside the checkout. It receives the build logs, timings and image IDs.
# Builds are offline: packages, base layers and Go modules come from BuildKit's cache, the lockfile verification
# records of web, admin and live from $XDG_CACHE_HOME/hercules-check/pnpm-verified (default ~/.cache), and every step
# that could download goes through a dead proxy. The predefined proxy arguments do not enter BuildKit's cache keys, so
# layers built with network stay usable; `docker build --network=none` would change every RUN key. The package
# install and build steps run with RUN --network=none in the Dockerfiles. A step that needs something uncached fails.
# --refresh is the one networked build: it fills those caches and writes new verification records. Use it only after
# a lockfile, base image or package-step change, and only where network access is approved.
set -euo pipefail
network=()
for name in HTTP_PROXY http_proxy HTTPS_PROXY https_proxy ALL_PROXY all_proxy; do
    network+=(--build-arg "$name=http://127.0.0.1:1")
done
network+=(--build-arg NO_PROXY= --build-arg no_proxy=)
refresh=false
if [[ ${1:-} == --refresh ]]; then
    refresh=true network=()
    shift
fi
[[ $# == 2 ]] || { echo "Usage: build.sh [--refresh] SHA OUT" >&2; exit 1; }
root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
sha=$(git -C "$root" rev-parse --verify "$1^{commit}")
tag=${sha:0:12}
out=$(realpath -m -- "$2")
records=${XDG_CACHE_HOME:-$HOME/.cache}/hercules-check/pnpm-verified
[[ $out != *[[:space:]]* ]] || { echo "error: OUT path '$2' contains whitespace; pass a path without spaces" >&2; exit 1; }
[[ $out != / && $out != "$root" && $out/ != "$root/"* && $root/ != "$out/"* ]] || { echo "error: OUT $2 must be outside the checkout $root" >&2; exit 1; }
mkdir -p -- "$out" "$records"/{web,admin,live}
mkdir -- "$out/src"
git -C "$root" archive "$sha" | tar -x -C "$out/src"
cd "$out/src"
build() {
    local name=$1 context=$2 dockerfile=$3 start=$SECONDS verified=()
    shift 3
    [[ ! -d $records/$name ]] || verified=(--build-context "pnpm-verified=$records/$name")
    if ! (
        if ! $refresh && [[ ${#verified[@]} -gt 0 && ! -s $records/$name/lockfile-verified.jsonl ]]; then
            printf 'missing lockfile verification record: %s\n' "$records/$name/lockfile-verified.jsonl" >&2
            exit 1
        fi
        docker build "${network[@]}" "${verified[@]}" --load --label "org.opencontainers.image.revision=$sha" \
            -t "hercules/$name:$tag" -f "$dockerfile" "$@" "$context"
    ) > "$out/build-$name.log" 2>&1; then
        if ! $refresh; then
            echo "error: the $name image needs something BuildKit has not cached (log: $out/build-$name.log); after a lockfile, base image or package-step change run build.sh --refresh where network access is approved" >&2
        fi
        return 1
    fi
    if $refresh && [[ ${#verified[@]} -gt 0 ]]; then
        docker build "${verified[@]}" --target pnpm-record --output "type=local,dest=$records/$name" \
            -f "$dockerfile" "$@" "$context" >> "$out/build-$name.log" 2>&1 || return
    fi
    printf '%s %s seconds\n' "$name" "$((SECONDS - start))" >> "$out/timings.txt"
}
join() {
    local status=0 pid
    for pid; do wait "$pid" || status=1; done
    return "$status"
}
start=$SECONDS
build backend apps/api apps/api/Dockerfile.api --build-arg "APP_VERSION=hercules-$tag"
build proxy apps/proxy apps/proxy/Dockerfile.ce &
proxy=$!
build live . apps/live/Dockerfile.live &
join "$proxy" "$!"
build web . apps/web/Dockerfile.web &
web=$!
build admin . apps/admin/Dockerfile.admin &
join "$web" "$!"
for name in backend proxy live web admin; do
    ref=hercules/$name:$tag
    read -r id revision < <(docker image inspect --format '{{.Id}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "$ref")
    [[ $revision == "$sha" ]]
    printf '%s %s %s %s\n' "$name" "$ref" "$id" "$revision"
done > "$out/images.txt"
printf 'total %s seconds\n' "$((SECONDS - start))" >> "$out/timings.txt"
