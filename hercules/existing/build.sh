#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: build.sh [--refresh] SHA OUT. Build five local images from a committed archive, with Docker BuildKit.
# Set HERCULES_LANE=go for hercules-go image tags. The default tags use hercules.
# OUT must be outside the checkout. It receives the build logs, timings and image IDs.
# Builds are offline. Base images are the local images in `bases` below, each the pinned index named by the
# Dockerfile default it replaces (the backend's is the recorded backend runtime). build.sh checks each image ID with
# docker image inspect before anything builds, passes plain tags with --build-arg, needs the docker driver (whose image
# store holds them) and never pulls. Plain tags only: BuildKit asks the registry about any digest reference, local or
# not. Packages and Go modules come from BuildKit's cache; the lockfile verification records of web, admin and live come
# from hercules-check/pnpm-verified (default lane) or hercules-go-check/pnpm-verified (Go lane) under
# ${XDG_CACHE_HOME:-$HOME/.cache}. Every step that could download goes through a
# dead proxy, and the pnpm fetch steps also get COREPACK_ENABLE_NETWORK=0 and NODE_USE_ENV_PROXY=1 so Corepack cannot
# bypass it. The predefined proxy arguments do not enter BuildKit's cache keys, so layers built with network stay
# usable; `docker build --network=none` would change every RUN key. The package install and build steps run with RUN
# --network=none in the Dockerfiles. The backend copies the candidate's source onto the recorded backend runtime (its
# package layers miss the offline cache after a source change) and refuses a candidate whose backend dependency inputs
# differ from that runtime's or that deleted a backend file. A step that needs something uncached fails.
# --refresh is available only in the default lane and is untested: it builds every image from its Dockerfile with the stock
# base references, fills the caches and writes new verification records. Use it only after a lockfile, base image or
# package-step change, and only where network access is approved.
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/../checks/lane.sh"
network=()
for name in HTTP_PROXY http_proxy HTTPS_PROXY https_proxy ALL_PROXY all_proxy; do
    network+=(--build-arg "$name=http://127.0.0.1:1")
done
network+=(--build-arg NO_PROXY= --build-arg no_proxy=)
refresh=false
if [[ ${1:-} == --refresh ]]; then
    [[ $lane_prefix != hgo ]] || { echo "error: --refresh is unavailable in the offline Go lane" >&2; exit 2; }
    refresh=true network=()
    shift
fi
[[ $# == 2 ]] || { echo "Usage: build.sh [--refresh] SHA OUT" >&2; exit 1; }
root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
sha=$(git -C "$root" rev-parse --verify "$1^{commit}")
tag=${sha:0:12}
out=$(realpath -m -- "$2")
records=$lane_cache/pnpm-verified
[[ $out != *[[:space:]]* ]] || { echo "error: OUT path '$2' contains whitespace; pass a path without spaces" >&2; exit 1; }
[[ $out != / && $out != "$root" && $out/ != "$root/"* && $root/ != "$out/"* ]] || { echo "error: OUT $2 must be outside the checkout $root" >&2; exit 1; }
mkdir -p -- "$out" "$records"/{web,admin,live}
mkdir -- "$out/src"
git -C "$root" archive "$sha" | tar -x -C "$out/src"
cd "$out/src"
base_hint="restore it from local blobs"
if [[ $lane_prefix == hgo ]]; then
    input_hint="verify the pinned local build inputs and cache for this revision, or request a forward-sync review"
    cache_hint=$input_hint
else
    input_hint="run build.sh --refresh where network access is approved"
    cache_hint="after a lockfile, base image or package-step change $input_hint"
    base_hint+=", or $input_hint"
fi
# Local base images: tag, image ID and the Dockerfile argument it fills. Each ID is the index digest pinned in that
# argument's default. The backend base is the gated backend runtime; its revision label names the commit it carries.
bases=(
    "hercules-base/node-index:22-alpine sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400 NODE_IMAGE"
    "hercules-base/caddy-builder:2.11.7-alpine sha256:95a5e7e2692b5eb9545aadc5b90a39f6f509bee59c9508a493f83ee902eaef63 CADDY_BUILDER_IMAGE"
    "hercules-base/caddy-index:2.11.4-alpine sha256:6aeddd44c3078b0f9a35206472a11420648a79c184603ef95957d0a20044cb2b CADDY_IMAGE"
    "hercules-base/backend:1e494959c150 sha256:500c338e8b8601c2662551966c96d3fab5be74796ecb2a8f510c4d477f95af38 -"
)
backend_base=hercules-base/backend:1e494959c150
if ! $refresh; then
    driver=$(docker buildx inspect | awk '$1 == "Driver:" {print $2; exit}')
    [[ $driver == docker ]] ||
        { echo "error: the selected builder uses the '$driver' driver; build.sh needs the docker driver, whose image store holds the local base images" >&2; exit 1; }
    for line in "${bases[@]}"; do
        read -r base id arg <<< "$line"
        [[ $(docker image inspect --format '{{.Id}}' "$base" 2>/dev/null) == "$id" ]] ||
            { echo "error: base image $base ($id) is not in the local image store; build.sh never pulls: $base_hint" >&2; exit 1; }
        [[ $arg == - ]] || network+=(--build-arg "$arg=$base")
    done
    network+=(--build-arg COREPACK_ENABLE_NETWORK=0 --build-arg NODE_USE_ENV_PROXY=1)
    # The candidate's source on the recorded backend runtime, with the steps that follow the source copy in
    # Dockerfile.api.
    revision=$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$backend_base")
    git -C "$root" cat-file -e "$revision^{commit}" 2>/dev/null ||
        { echo "error: commit $revision of the backend base $backend_base is not in $root" >&2; exit 1; }
    # The base revision's Dockerfile.api named its bases by tag only; digests are ignored.
    for file in Dockerfile.api pyproject.toml uv.lock; do
        cmp -s <(git -C "$root" show "$revision:apps/api/$file" | sed -E 's/@sha256:[0-9a-f]{64}//') \
            <(sed -E 's/@sha256:[0-9a-f]{64}//' "apps/api/$file") ||
            { echo "error: apps/api/$file differs from the backend base's ($revision); $input_hint" >&2; exit 1; }
    done
    deleted=$(git -C "$root" diff --no-renames --name-only --diff-filter=D "$revision" "$sha" -- apps/api)
    [[ -z $deleted ]] ||
        { printf 'error: files deleted under apps/api since the backend base (%s) would stay in the image; %s:\n%s\n' "$revision" "$input_hint" "$deleted" >&2; exit 1; }
    cat > "$out/Dockerfile.backend" <<DOCKERFILE
FROM $backend_base
COPY manage.py manage.py
COPY plane plane/
COPY templates templates/
COPY ./bin ./bin/
RUN --network=none mkdir -p /code/plane/logs && chmod +x ./bin/* && chmod -R 777 /code
ARG APP_VERSION
ENV APP_VERSION=\${APP_VERSION}
DOCKERFILE
fi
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
            -t "$lane_images/$name:$tag" -f "$dockerfile" "$@" "$context"
    ) > "$out/build-$name.log" 2>&1; then
        if ! $refresh; then
            echo "error: the $name image needs something BuildKit has not cached (log: $out/build-$name.log); $cache_hint" >&2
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
if $refresh; then
    build backend apps/api apps/api/Dockerfile.api --build-arg "APP_VERSION=hercules-$tag"
else
    build backend apps/api "$out/Dockerfile.backend" --build-arg "APP_VERSION=hercules-$tag"
fi
build proxy apps/proxy apps/proxy/Dockerfile.ce &
proxy=$!
build live . apps/live/Dockerfile.live &
join "$proxy" "$!"
build web . apps/web/Dockerfile.web &
web=$!
build admin . apps/admin/Dockerfile.admin &
join "$web" "$!"
for name in backend proxy live web admin; do
    ref=$lane_images/$name:$tag
    read -r id revision < <(docker image inspect --format '{{.Id}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "$ref")
    [[ $revision == "$sha" ]]
    printf '%s %s %s %s\n' "$name" "$ref" "$id" "$revision"
done > "$out/images.txt"
printf 'total %s seconds\n' "$((SECONDS - start))" >> "$out/timings.txt"
