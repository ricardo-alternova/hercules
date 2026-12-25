#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: run.sh WORK [RUNS=2]. WORK is created if missing, outside a clean checkout, and may be reused.
# Needs Linux (ss, flock, GNU realpath), Docker Compose, Node 22, python3, openssl, curl; ~4.7 GB images, ~2.1 GiB RAM.
# Each run takes about 3 minutes once images are pulled. A pass means every compare matched (fixture summary and rendered image) and egress was blocked.
set -euo pipefail

fail() { printf '%s\n' "$*" >&2; exit 1; }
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
step=setup

[[ $# -ge 1 && $# -le 2 && ${2:-2} =~ ^[1-9][0-9]*$ ]] || fail "Usage: run.sh WORK [RUNS=2]; see the header comment"
runs=${2:-2}
baseline=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
root=$(git -C "$baseline" rev-parse --show-toplevel)
[[ -z $(git -C "$root" status --porcelain --untracked-files=all) ]] || fail "Checkout must be clean"
work=$(realpath -m -- "$1")
case "$work/" in "$root/"*) fail "WORK must be outside the checkout";; esac
base=http://localhost:8088
release=v1.5.3
tag=r1
browser_pin=d6871e9f442f34d188aed246ae145e86d6f8f49661e3eb1ffb8a33ceedbab507
commit=$(git -C "$root" rev-parse HEAD)
umask 077
mkdir -p -- "$work"
# Serialize invocations through setup, both boots, and teardown.
exec 9>>"/tmp/hercules-baseline-$UID.lock"
flock -n 9 || fail "A baseline invocation is already running"
docker compose -p hercules-baseline down -v --remove-orphans >/dev/null 2>&1 || true
listeners=$(ss -H -ltn '( sport = :8088 or sport = :8443 )')
[[ -z "$listeners" ]] || fail "Ports 8088 and 8443 must be free"

stack=$work/stack
browser=$work/browser
env_file=$work/plane.env
mkdir -p -- "$stack" "$browser"
cp -- "$root"/deployments/cli/community/{docker-compose.yml,variables.env} "$stack/"
cp -- "$baseline/pin.yml" "$stack/"
cp -- "$baseline"/{package.json,package-lock.json,render.mjs} "$browser/"

dc() (
    # Compose normally gives inherited variables precedence over --env-file.
    while IFS== read -r key _; do
        if [[ $key =~ ^[A-Z][A-Z0-9_]*$ ]]; then unset "$key"; fi
    done < "$stack/variables.env"
    docker compose -p hercules-baseline --env-file "$env_file" \
        -f "$stack/docker-compose.yml" -f "$stack/pin.yml" "$@"
)

sampler=
stop_sampler() {
    if [[ -n "$sampler" ]]; then
        touch -- "$out/sampler.stop"
        wait "$sampler"
        sampler=
    fi
}

boot_started=
cleanup() {
    local status=$?
    trap - EXIT
    set +e
    stop_sampler || status=1
    if [[ -n "$boot_started" ]]; then dc down -v --remove-orphans || status=1; fi
    if [[ -f "$env_file" ]]; then rm -- "$env_file" || status=1; fi
    if [[ $status -ne 0 ]]; then printf 'FAILED at %s (exit %s); stack and plane.env removed; outputs in %s\n' "$step" "$status" "$work" >&2; fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

secret_key=$(openssl rand -hex 32)
live_server_secret_key=$(openssl rand -hex 32)
aws_access_key_id=$(openssl rand -hex 8)
aws_secret_access_key=$(openssl rand -hex 24)
postgres_password=$(openssl rand -hex 16)
rabbitmq_password=$(openssl rand -hex 16)
SECRET_KEY=$secret_key LIVE_SERVER_SECRET_KEY=$live_server_secret_key \
AWS_ACCESS_KEY_ID=$aws_access_key_id AWS_SECRET_ACCESS_KEY=$aws_secret_access_key \
POSTGRES_PASSWORD=$postgres_password RABBITMQ_PASSWORD=$rabbitmq_password \
python3 -I - "$release" "$base" "$stack/variables.env" "$env_file" <<'PY'
import os
import sys

release, base, src, dst = sys.argv[1:]
overrides = {
    "APP_RELEASE": release,
    "LISTEN_HTTP_PORT": "8088",
    "LISTEN_HTTPS_PORT": "8443",
    "WEB_URL": base,
    "CORS_ALLOWED_ORIGINS": base,
    "SECRET_KEY": os.environ["SECRET_KEY"],
    "LIVE_SERVER_SECRET_KEY": os.environ["LIVE_SERVER_SECRET_KEY"],
    "AWS_ACCESS_KEY_ID": os.environ["AWS_ACCESS_KEY_ID"],
    "AWS_SECRET_ACCESS_KEY": os.environ["AWS_SECRET_ACCESS_KEY"],
    "POSTGRES_PASSWORD": os.environ["POSTGRES_PASSWORD"],
    "RABBITMQ_PASSWORD": os.environ["RABBITMQ_PASSWORD"],
}
with open(src) as template, open(dst, "w") as out:
    for line in template:
        key = line.partition("=")[0]
        out.write(f"{key}={overrides[key]}\n" if key in overrides else line)
PY

(cd "$browser" && npm ci)
cache=${XDG_CACHE_HOME:-$HOME/.cache}/hercules-check
browsers=$cache/playwright-browsers
mkdir -p -- "$cache"
if [[ ! -d $browsers ]]; then
    (cd "$browser" && PLAYWRIGHT_BROWSERS_PATH="$browsers" npx playwright-core install --only-shell chromium)
fi
got_browser=$(browser_digest "$browsers")
[[ $got_browser == "$browser_pin" ]] || fail "error: Playwright browser checksum $got_browser, expected $browser_pin; the cached browser under $browsers was altered or incomplete"
rm -rf -- "$work/browsers"
cp -a -- "$browsers" "$work/browsers"
got_browser=$(browser_digest "$work/browsers")
[[ $got_browser == "$browser_pin" ]] || fail "error: Playwright browser copy checksum $got_browser, expected $browser_pin"
export PLAYWRIGHT_BROWSERS_PATH="$work/browsers"

record=$work/record.txt
{
    printf 'commit: %s\nAPP_RELEASE: %s\n' "$commit" "$release"
    (cd "$stack" && sha256sum docker-compose.yml variables.env pin.yml) |
        awk '{print $2 "_sha256: " $1}'
    awk -F ': ' '/^model name/ {print "cpu: " $2; exit}' /proc/cpuinfo
    printf 'cores: %s\n' "$(nproc)"
    awk '/^MemTotal:/ {print "ram_kib: " $2}' /proc/meminfo
    printf 'kernel: %s\n' "$(uname -sr)"
    printf 'docker: %s\n' "$(docker version --format '{{.Client.Version}} (client), {{.Server.Version}} (server)')"
    printf 'compose: %s\nnode: %s\npython: %s\n' "$(docker compose version --short)" "$(node --version)" "$(python3 --version)"
    (cd "$browser" && node - <<'NODE'
const { chromium } = require('playwright-core');
(async () => {
    const browser = await chromium.launch();
    try {
        const { revision } = require('./node_modules/playwright-core/browsers.json').browsers.find(b => b.name === 'chromium-headless-shell');
        console.log(`playwright: ${require('playwright-core/package.json').version}\nbrowser: ${browser.version()} (revision ${revision})`);
    } finally {
        await browser.close();
    }
})();
NODE
    )
} > "$record"

boot_started=1
BASELINE_PASSWORD=$(openssl rand -hex 24)
export BASELINE_PASSWORD
for ((n=1; n<=runs; n++)); do
    out=$work/run-$n
    mkdir -p -- "$out"
    rm -f -- "$out/sampler.stop"
    step="run $n: boot"
    dc down -v --remove-orphans
    t0=$SECONDS
    dc up -d
    last_code=
    until [[ ${last_code:-} == 200 ]]; do
        last_code=$(curl -s --max-time 2 -o /dev/null -w '%{http_code}' "$base/api/instances/" || true)
        if [[ $last_code == 200 ]]; then break; fi
        (( SECONDS - t0 < 300 )) || fail "Run $n: API readiness timed out after 300 s at $base/api/instances/ (last HTTP code ${last_code:-none})"
        sleep 5
    done
    printf 'boot_s_run%s: %s\n' "$n" "$((SECONDS - t0))" >> "$record"

    ids=$(dc ps -q)
    (
        mapfile -t containers <<< "$ids"
        while [[ ! -e "$out/sampler.stop" ]]; do
            docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' "${containers[@]}"
            printf '\n'
            sleep 3
        done
    ) > "$out/mem.txt" &
    sampler=$!
    step="run $n: fixture"
    python3 -I "$baseline/fixture.py" "$base" "$tag" > "$out/fixture.txt"
    python3 -I - "$out/fixture.txt" <<'PY' > "$out/render-args.txt"
import json
import sys
with open(sys.argv[1]) as fixture:
    ids = json.loads(next(line[4:] for line in fixture if line.startswith("IDS ")))
for key in ("workspace", "project", "page", "asset"):
    print(ids[key])
PY
    mapfile -t render_args < "$out/render-args.txt"
    step="run $n: render"
    node "$browser/render.mjs" "$base" "${render_args[@]}" > "$out/render.txt"

    step="run $n: egress check"
    for svc in web space admin live proxy api worker beat-worker; do
        for host in telemetry.plane.so api.github.com; do
            resolved=$(dc exec -T "$svc" getent hosts "$host" | awk '{print $1}' | sort -u)
            [[ "$resolved" == 127.0.0.1 ]] || fail "Run $n: $svc $host resolved to '${resolved:-none}', expected 127.0.0.1 only"
        done
    done
    migrator=$(dc ps -a -q migrator)
    extra_hosts=$(docker inspect --format '{{range .HostConfig.ExtraHosts}}{{println .}}{{end}}' "$migrator" | grep -v '^$' | sort | paste -sd ' ')
    [[ "$extra_hosts" == "api.github.com:127.0.0.1 telemetry.plane.so:127.0.0.1" ]] || fail "Run $n: migrator extra_hosts were '${extra_hosts:-none}', expected both vendor hosts at 127.0.0.1"
    # "Successfully pushed" is logged even when refused; only logged IP destinations are evidence.
    for svc in web space admin live proxy api worker beat-worker migrator; do
        dc logs --no-color "$svc" > "$out/egress-$svc.txt"
    done
    python3 -I - "$out" "$n" <<'PY'
import ipaddress
import pathlib
import re
import sys
import urllib.parse

out, run = pathlib.Path(sys.argv[1]), sys.argv[2]
patterns = (
    (4, re.compile(r"\bipv4:([0-9.]+)")),
    (6, re.compile(r"\bipv6:(?:%5B([0-9A-Fa-f:.]+)%5D|\[([0-9A-Fa-f:.]+)\]|([0-9A-Fa-f:]+))")),
)
found, bad = set(), []
for service in ("web", "space", "admin", "live", "proxy", "api", "worker", "beat-worker", "migrator"):
    text = (out / f"egress-{service}.txt").read_text(errors="replace")
    for version, pattern in patterns:
        for match in pattern.finditer(text):
            raw = next(group for group in match.groups() if group is not None)
            try:
                address = ipaddress.ip_address(raw)
            except ValueError:
                bad.append(f"{service}:{match.group(0)}")
                continue
            if address.version != version or not address.is_loopback:
                bad.append(f"{service}:{match.group(0)}")
            found.add(f"ipv{version}:{address}")
if bad or not found:
    shown = " ".join(sorted(found | set(bad))) or "none"
    sys.exit(f"Run {run}: export addresses were '{shown}', expected loopback only")
print("egress addresses: " + " ".join(sorted(found)))
PY
    telemetry=$(dc exec -T plane-db psql -h /var/run/postgresql -w -U plane -d plane -tA -c 'SELECT is_telemetry_enabled FROM instances')
    [[ "$telemetry" == f ]] || fail "Run $n: telemetry is not disabled"
    printf 'egress_run%s: blocked (loopback only)\n' "$n" >> "$record"
    stop_sampler

    python3 -I - "$out" "$n" "$record" <<'PY'
import json
from pathlib import Path
import sys

out = Path(sys.argv[1])
run = sys.argv[2]
fixture = (out / "fixture.txt").read_text().splitlines()
summary = next(line for line in fixture if line.startswith("SUMMARY "))
timings = next(line[8:] for line in fixture if line.startswith("TIMINGS "))
render = json.loads((out / "render.txt").read_text().removeprefix("RENDER "))
seconds = render.pop("seconds")
del render["sign_in"]
(out / "result.txt").write_text(summary + "\nRENDER " + json.dumps(render, sort_keys=True) + "\n")

to_mib = {"B": 1 / 1024**2, "KiB": 1 / 1024, "MiB": 1, "GiB": 1024}
samples = []
for block in (out / "mem.txt").read_text().strip().split("\n\n"):
    usage = []
    for line in block.splitlines():
        name, used, *_ = line.split()
        unit = next(unit for unit in reversed(to_mib) if used.endswith(unit))
        usage.append((float(used.removesuffix(unit)) * to_mib[unit], name))
    if usage:
        samples.append((sum(value for value, _ in usage), sorted(usage, reverse=True)[:4]))
peak, top = max(samples)
with open(sys.argv[3], "a") as record:
    print(f"fixture_ms_run{run}: {timings}", file=record)
    print(f"render_s_run{run}: {seconds}", file=record)
    print(f"peak_mem_mib_run{run}: {peak:.1f}", file=record)
    print(f"top_mem_mib_run{run}: " + ", ".join(f"{name}={value:.1f}" for value, name in top), file=record)
PY
    dc down -v --remove-orphans
done

printf 'is_telemetry_enabled: false\n' >> "$record"
images=$(dc config --images | sort -u)
while IFS= read -r image; do
    size=$(docker image inspect --format '{{.Size}}' "$image")
    printf 'image_bytes: %s %s\n' "$image" "$size" >> "$record"
done <<< "$images"

compare() {
    local outcome=identical
    cmp -s "$work/run-1/result.txt" "$2" || outcome=DIFFERENT
    printf 'compare run-1 %s: %s\n' "$1" "$outcome" | tee -a "$record"
    [[ "$outcome" == identical ]]
}

step=comparison
matched=1
for ((n=2; n<=runs; n++)); do
    compare "run-$n" "$work/run-$n/result.txt" || matched=0
done
compare expected "$baseline/expected.txt" || matched=0
(( matched )) || fail "Comparison failed; see the DIFFERENT line above"
printf 'PASS: runs matched each other and expected.txt (fixture summary and rendered image). Record: %s\n' "$record"
