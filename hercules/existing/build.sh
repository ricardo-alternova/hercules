#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: build.sh SHA OUT. Build six local images from a committed archive, with Docker BuildKit.
# OUT must be outside the checkout. It receives the build logs, timings and image IDs.
set -euo pipefail
[[ $# == 2 ]] || { echo "Usage: build.sh SHA OUT" >&2; exit 1; }
root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
sha=$(git -C "$root" rev-parse --verify "$1^{commit}")
tag=${sha:0:12}
out=$(realpath -m -- "$2")
[[ $out != *[[:space:]]* ]] || { echo "error: OUT path '$2' contains whitespace; pass a path without spaces" >&2; exit 1; }
[[ $out != / && $out != "$root" && $out/ != "$root/"* && $root/ != "$out/"* ]] || { echo "error: OUT $2 must be outside the checkout $root" >&2; exit 1; }
mkdir -p -- "$out"
mkdir -- "$out/src"
git -C "$root" archive "$sha" | tar -x -C "$out/src"
cd "$out/src"
build() {
    local name=$1 context=$2 dockerfile=$3 start=$SECONDS
    shift 3
    docker build --load --label "org.opencontainers.image.revision=$sha" -t "hercules/$name:$tag" \
        -f "$dockerfile" "$@" "$context" > "$out/build-$name.log" 2>&1 || return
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
build space . apps/space/Dockerfile.space &
space=$!
build admin . apps/admin/Dockerfile.admin &
join "$web" "$space" "$!"
for name in backend proxy live web space admin; do
    ref=hercules/$name:$tag
    read -r id revision < <(docker image inspect --format '{{.Id}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "$ref")
    [[ $revision == "$sha" ]]
    printf '%s %s %s %s\n' "$name" "$ref" "$id" "$revision"
done > "$out/images.txt"
printf 'total %s seconds\n' "$((SECONDS - start))" >> "$out/timings.txt"
