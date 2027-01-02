# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

browser_digest() {
    python3 -I - "$1" <<'PY'
import hashlib
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
digest = hashlib.sha256()
for path in sorted(root.rglob("*")):
    rel = path.relative_to(root)
    if path.is_file() and ".links" not in rel.parts:
        digest.update(str(rel).encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
print(digest.hexdigest())
PY
}

setup_browser() {
    local browser=$1 cache browsers got_browser staging cache_hint
    local npm_args=(ci)
    local browser_pin=d6871e9f442f34d188aed246ae145e86d6f8f49661e3eb1ffb8a33ceedbab507
    local source_dir
    source_dir=$(dirname -- "${BASH_SOURCE[0]}")
    shift
    source "$source_dir/../checks/lane.sh" || return
    cache=$lane_cache
    mkdir -p -- "$browser" || return
    cp -- "$source_dir"/{package.json,package-lock.json} "$@" "$browser/" || return
    [[ $lane_prefix != hgo ]] || npm_args+=(--offline)
    (cd "$browser" && npm "${npm_args[@]}") || return
    browsers=$cache/playwright-browsers
    mkdir -p -- "$cache" || return
    # One installer or reader at a time; a fresh install becomes visible only after its checksum matches.
    (
        exec 7>>"$browsers.lock" || exit
        if ! flock -n 7; then
            printf '%s\n' "waiting for the browser cache lock at $browsers.lock (another gate or compat run is installing)" >&2
            flock 7 || exit
        fi
        if [[ ! -d $browsers ]]; then
            [[ $lane_prefix != hgo ]] || { printf 'error: missing pinned offline browser cache %s\n' "$browsers" >&2; exit 1; }
            staging=$(mktemp -d "$browsers.tmp.XXXXXX") || exit
            if ! (cd "$browser" && PLAYWRIGHT_BROWSERS_PATH="$staging" npx playwright-core install --only-shell chromium); then
                rm -rf -- "$staging"
                printf '%s\n' "error: could not install the pinned Chromium into $browsers; the first install needs network; see the npx output above" >&2
                exit 1
            fi
            got_browser=$(browser_digest "$staging") || exit
            if [[ $got_browser != "$browser_pin" ]]; then
                rm -rf -- "$staging"
                printf '%s\n' "error: Playwright browser checksum $got_browser, expected $browser_pin; the fresh install was discarded; rerun to reinstall the pinned browser" >&2
                exit 1
            fi
            mv -T -- "$staging" "$browsers" || exit
        fi
        got_browser=$(browser_digest "$browsers") || exit
        cache_hint="remove $browsers and rerun to reinstall the pinned browser"
        if [[ $lane_prefix == hgo ]]; then
            cache_hint="restore the pinned browser cache from a verified local copy"
        fi
        [[ $got_browser == "$browser_pin" ]] || { printf '%s\n' "error: Playwright browser checksum $got_browser, expected $browser_pin; the cached browser under $browsers was altered or incomplete; $cache_hint" >&2; exit 1; }
        rm -rf -- "$browser/browsers" || exit
        cp -a -- "$browsers" "$browser/browsers" || exit
        got_browser=$(browser_digest "$browser/browsers") || exit
        [[ $got_browser == "$browser_pin" ]] || { printf '%s\n' "error: Playwright browser copy checksum $got_browser, expected $browser_pin; the copy in $browser/browsers differs from the verified cache; check free disk space and rerun" >&2; exit 1; }
    ) || return
    export PLAYWRIGHT_BROWSERS_PATH="$browser/browsers"
}
