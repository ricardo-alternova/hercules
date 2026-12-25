#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Oracle provenance helpers for compat.sh. Source after switch.sh (which defines die).
# The provenance file records the pinned stock images, the fixture manifest hash captured
# under the copy lock and the matrix.py and agent/calls.py hashes of the recording commit.

pin_images() {
    python3 -I - "$1" <<'PY'
import re
import sys

current = None
images = {}
for line in open(sys.argv[1], encoding="utf-8"):
    match = re.match(r"^  ([a-z][a-z0-9-]*):(?:\s*\{.*)?\s*$", line)
    if match:
        current = match.group(1)
    match = re.search(r'image:\s*"([^"]+)"', line)
    if match and current:
        images[current] = match.group(1)
for name in sorted(images):
    print(name, images[name])
PY
}

write_provenance() {
    local pin=$1 images=$2 out=$3 manifest=$4 matrix=$5 agent=$6 actual expected tmp
    actual=$(LC_ALL=C sort -- "$images")
    expected=$(pin_images "$pin")
    [[ $actual == "$expected" ]] || die "stock images do not match $pin"
    tmp=$(mktemp -- "$(dirname -- "$out")/.provenance.XXXXXX")
    {
        printf '%s\n' '# Copyright (c) 2026 the Hercules contributors'
        printf '%s\n' '# SPDX-License-Identifier: AGPL-3.0-only'
        printf '%s\n' '# Stock Plane v1.5.3 oracle provenance for hercules/compat/expected-w2.txt, recorded by' \
            '# bash hercules/compat/compat.sh WORK plane (fixture tag w2); do not edit by hand.' \
            '# Legend: image <service> <pinned stock digest from hercules/baseline/pin.yml>;' \
            '# fixture_manifest <sha256 of the stopped fixture manifest captured under the copy lock>;' \
            '# matrix <sha256 of hercules/compat/matrix.py>;' \
            '# agent <sha256 of hercules/agent/calls.py>.' \
            '# Output words in expected-w2.txt: n=<rows in a 200 response>; kept|stripped (page embed);' \
            '# not-created (the create this write depends on was refused); failed lookups are recorded as' \
            '# their status code or failed; a missing seeded target fails with' \
            '# FAILED: missing seeded target <project>.<kind>; reseed the fixture.'
        pin_images "$pin" | sed 's/^/image /'
        printf 'fixture_manifest %s\n' "$manifest"
        printf 'matrix %s\n' "$matrix"
        printf 'agent %s\n' "$agent"
    } > "$tmp"
    chmod 644 -- "$tmp"
    mv -- "$tmp" "$out"
}

check_provenance() {
    local pin=$1 prov=$2 manifest=$3 matrix=$4 agent=$5 actual expected recorded
    [[ -r $prov ]] || die "missing $prov; only after a deliberate recorder change re-record: bash hercules/compat/compat.sh WORK plane --record"
    actual=$(grep '^image ' "$prov" | LC_ALL=C sort || true)
    expected=$(pin_images "$pin" | LC_ALL=C sort | sed 's/^/image /')
    [[ $actual == "$expected" ]] ||
        die "expected-w2.provenance does not match pinned stock images; only after a deliberate recorder change re-record: bash hercules/compat/compat.sh WORK plane --record"
    recorded=$(sed -n 's/^fixture_manifest //p' "$prov")
    [[ $recorded == "$manifest" ]] ||
        die "expected-w2.provenance does not match fixture manifest; only after a deliberate recorder change re-record: bash hercules/compat/compat.sh WORK plane --record"
    recorded=$(sed -n 's/^matrix //p' "$prov")
    [[ $recorded == "$matrix" ]] ||
        die "expected-w2.provenance does not match matrix.py hash; only after a deliberate recorder change re-record: bash hercules/compat/compat.sh WORK plane --record"
    recorded=$(sed -n 's/^agent //p' "$prov")
    [[ $recorded == "$agent" ]] ||
        die "expected-w2.provenance does not match agent/calls.py hash; only after a deliberate recorder change re-record: bash hercules/compat/compat.sh WORK plane --record"
}
