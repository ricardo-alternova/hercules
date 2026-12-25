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
    local browser=$1 cache browsers got_browser
    local browser_pin=d6871e9f442f34d188aed246ae145e86d6f8f49661e3eb1ffb8a33ceedbab507
    local source_dir
    source_dir=$(dirname -- "${BASH_SOURCE[0]}")
    shift
    mkdir -p -- "$browser" || return
    cp -- "$source_dir"/{package.json,package-lock.json} "$@" "$browser/" || return
    (cd "$browser" && npm ci) || return
    cache=${XDG_CACHE_HOME:-$HOME/.cache}/hercules-check
    browsers=$cache/playwright-browsers
    mkdir -p -- "$cache" || return
    if [[ ! -d $browsers ]]; then
        (cd "$browser" && PLAYWRIGHT_BROWSERS_PATH="$browsers" npx playwright-core install --only-shell chromium) || return
    fi
    got_browser=$(browser_digest "$browsers") || return
    [[ $got_browser == "$browser_pin" ]] || { printf '%s\n' "error: Playwright browser checksum $got_browser, expected $browser_pin; the cached browser under $browsers was altered or incomplete" >&2; return 1; }
    rm -rf -- "$browser/browsers" || return
    cp -a -- "$browsers" "$browser/browsers" || return
    got_browser=$(browser_digest "$browser/browsers") || return
    [[ $got_browser == "$browser_pin" ]] || { printf '%s\n' "error: Playwright browser copy checksum $got_browser, expected $browser_pin" >&2; return 1; }
    export PLAYWRIGHT_BROWSERS_PATH="$browser/browsers"
}
