#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: bash hercules/checks/test.sh
# Runs the gate's own tests: compare.py fixtures, setup and hook refusals, and the unit lane's cleanup.
set -uo pipefail
unset HERCULES_LANE
# The gate holds fd 9 for its flock; close the inherited copy so nested checker runs can lock.
exec 9>&- 2>/dev/null || true
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
root=$(git -C "$here" rev-parse --show-toplevel)
checker=$here/check.sh
compare=$here/compare.py
known=$here/known-failures.txt
prepush=$root/.husky/pre-push
tmp=$(mktemp -d "${TMPDIR:-/tmp}/hercules-checks-tests.XXXXXX")
cleanup() {
    rm -rf -- "$tmp"
}
trap cleanup EXIT
result=0
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1"; result=1; }

python3 - "$compare" "$known" "$tmp/compare" "$here/expected-counts.txt" <<'PY'
import json
import shutil
import subprocess
import sys
from pathlib import Path

COMPARE, KNOWN, SCRATCH, COUNTS = map(Path, sys.argv[1:5])
SCRATCH.mkdir(parents=True, exist_ok=True)
failures = 0


def check(name, condition, output=""):
    global failures
    print(f"{'PASS' if condition else 'FAIL'} {name}")
    if not condition:
        failures += 1
        if output:
            print("\n".join(str(output).splitlines()[:12]))


def run(name, checks, files=None, known_text="", tree_files=None, rules="/r/rules", added=(), counts_text=""):
    case = SCRATCH / name
    if case.exists():
        shutil.rmtree(case)
    logs = case / "logs"
    tree = case / "tree"
    logs.mkdir(parents=True)
    tree.mkdir()
    (logs / "checks.txt").write_text("".join(checks) if isinstance(checks, list) else checks)
    for rel, content in (files or {}).items():
        path = logs / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    tracked = []
    for rel, content in (tree_files or {}).items():
        path = tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        tracked.append(rel)
    (logs / "tracked.txt").write_text("".join(f"{rel}\0" for rel in tracked))
    (logs / "added.txt").write_text("".join(f"{rel}\0" for rel in added))
    known_file = case / "known.txt"
    known_file.write_text(known_text)
    counts_file = case / "counts.txt"
    counts_file.write_text(counts_text)
    proc = subprocess.run(
        [sys.executable, str(COMPARE), str(logs), str(tree), rules, str(known_file), str(counts_file)],
        capture_output=True, text=True, timeout=60,
    )
    return proc.returncode, proc.stdout + proc.stderr


def api_log(node="tests/test_x.py::TestA::test_a", failed=1, passed=10, errors="",
            text="assert 1 == 2", blocks=1, extra_ids=(), extra_block_lines=None, collected=None, tail=""):
    lines = [f"api-tests-1 | collected {failed + passed if collected is None else collected} items"]
    if not failed:
        lines.append(f"api-tests-1 | ============ {passed} passed{tail}{errors} in 1.00s ============")
        return "\n".join(lines) + "\n"
    lines.append("api-tests-1 | =========================== FAILURES ============================")
    for _ in range(blocks):
        lines += [
            "api-tests-1 | _ test_a _",
            "api-tests-1 | test_x.py:10: AssertionError",
            f"api-tests-1 | E   {text}",
        ]
        if extra_block_lines:
            lines += [f"api-tests-1 | {line}" for line in extra_block_lines]
    lines.append("api-tests-1 | ================== short test summary info ==================")
    for item in (node,) + tuple(extra_ids):
        lines.append(f"api-tests-1 | FAILED {item}")
    lines.append(f"api-tests-1 | ============ {failed} failed, {passed} passed{errors} in 1.00s ============")
    return "\n".join(lines) + "\n"


def line(name, verdict="ok", detail=""):
    return f"{name} {verdict} 1s tool=1 | {detail}\n"


def trivy_case(name, results):
    return run(name, [line("trivy")], {"trivy.json": json.dumps({"Results": results})})


# API parsing and record differences
node = "tests/test_x.py::TestA::test_a"
key = "api tests/test_x.py::TestA::test_a | AssertionError: assert 1 == 2"
rc, out = run("api-unchanged", [line("api")], {"api.log": api_log()}, f"{key} # HERC-TEST\n")
check("API known failure passes", rc == 0 and "verdict PASS" in out and "known=1 new=0 fixed=0" in out, out)

rc, out = run("api-new", [line("api")], {"api.log": api_log()})
check("API new failure fails with action line",
      rc == 1 and "NEW api " in out and "verdict FAIL" in out
      and "new failure: fix it, or add its key to hercules/checks/known-failures.txt only if the failure is deliberate and reviewed" in out, out)

rc, out = run("api-changed", [line("api")], {"api.log": api_log(text="assert 3 == 4")}, f"{key} # HERC-TEST\n")
check("changed assertion on known id is NEW and FAIL",
      rc == 1 and "NEW api " in out and "assert 3 == 4" in out and "verdict FAIL" in out, out)

rc, out = run("api-fixed", [line("api")], {"api.log": api_log()},
              f"{key} # one\napi tests/absent.py::test_absent | AssertionError: absent # two\n")
check("FIXED uses the action wording",
      rc == 1 and "FIXED api " in out
      and "known failure no longer occurs: remove its line from hercules/checks/known-failures.txt in the same commit" in out, out)

rc, out = run("api-hash-backslash", [line("api")], {"api.log": api_log(text=r"path C:\tmp\x #tag")})
new_lines = [item[4:] for item in out.splitlines() if item.startswith("NEW api ") and "tag" in item]
check("escaped hash and backslash in NEW", rc == 1 and len(new_lines) == 1 and r"\#" in new_lines[0] and r"\\tmp\\x" in new_lines[0], out)
if len(new_lines) == 1:
    rc2, out2 = run("api-hash-roundtrip", [line("api")], {"api.log": api_log(text=r"path C:\tmp\x #tag")},
                    f"{new_lines[0]} # review\n")
    check("escaped hash and backslash round-trip", rc2 == 0 and "verdict PASS" in out2, out2)
else:
    check("escaped hash and backslash round-trip", False, out)

trailing_key = "api tests/test_x.py::TestA::test_a | AssertionError: trailing \\"
rc, out = run("api-trailing-backslash", [line("api")], {"api.log": api_log(text="trailing \\")},
              "api tests/test_x.py::TestA::test_a | AssertionError: trailing \\")
check("trailing backslash known key passes", rc == 0 and "verdict PASS" in out, out)

rc, out = run("api-normalize", [line("api")], {
    "api.log": api_log(text="uuid 123e4567-e89b-12d3-a456-426614174000 frag abcd...1234 at 0xdeadbeef after 12ms spaced   text")
}, "api tests/test_x.py::TestA::test_a | AssertionError: uuid <uuid> frag <uuid> at <addr> after <time> spaced text # norm\n")
check("UUID address timing and whitespace normalize",
      rc == 0 and "verdict PASS" in out and "known=1 new=0 fixed=0" in out, out)

rc, out = run("api-not-passed", [line("api")], {"api.log": api_log(failed=1, passed=0)})
check("zero passed pytest is PENDING", rc == 1 and "check api PENDING " in out and "pytest did not complete without runner errors" in out, out)

rc, out = run("api-runner-error", [line("api")], {"api.log": api_log(errors=", 1 error")})
check("pytest runner errors are PENDING", rc == 1 and "check api PENDING " in out and "pytest did not complete without runner errors" in out, out)

rc, out = run("api-id-count", [line("api")], {"api.log": api_log(failed=2, passed=10)})
check("pytest failed count mismatch is PENDING", rc == 1 and "check api PENDING " in out and "failure count does not match" in out, out)

rc, out = run("api-duplicate-block", [line("api")], {"api.log": api_log(blocks=2)})
check("pytest duplicate failure blocks is PENDING", rc == 1 and "check api PENDING " in out and "missing failure details" in out, out)

rc, out = run("api-unknown-prefix", [], {}, "bogus key # test\n")
check("unknown known-failure prefix is rejected", rc != 0 and "unknown check in known failures" in out, out)

# Semgrep parsing
rules = "/r/rules"
semgrep_ok = {"paths": {"scanned": ["file.py"]}, "errors": [], "results": [
    {"check_id": "r.rules.python.rule", "path": "file.py", "extra": {"severity": "WARNING"}}
]}
rc, out = run("semgrep-pass", [line("semgrep")], {"semgrep.json": json.dumps(semgrep_ok)},
              "semgrep python.rule file.py # test\n", rules=rules)
check("Semgrep key strips rules prefix and counts",
      rc == 0 and "verdict PASS" in out and "error=0 warning=1 targets=1" in out, out)

semgrep_error = dict(semgrep_ok, errors=["parse failure"])
rc, out = run("semgrep-error", [line("semgrep")], {"semgrep.json": json.dumps(semgrep_error)}, rules=rules)
check("Semgrep errors are PENDING", rc == 1 and "check semgrep PENDING " in out and "Semgrep did not scan cleanly" in out, out)

# Trivy parsing: all severities for secrets and licences, vulnerabilities filtered to HIGH and CRITICAL
rc, out = trivy_case("trivy-secret", [{"Target": "fake.txt", "Secrets": [{"RuleID": "sendgrid-api-token", "Severity": "MEDIUM"}]}])
check("Trivy secret key is emitted and fails",
      rc == 1 and "NEW trivy secret:sendgrid-api-token fake.txt" in out and "secret=1" in out and "verdict FAIL" in out, out)

rc, out = trivy_case("trivy-license", [{"Target": "pkg/package-lock.json", "Licenses": [{"Name": "MPL-2.0", "PkgName": "pkg", "Severity": "MEDIUM"}]}])
check("Trivy licence key is emitted and fails",
      rc == 1 and "NEW trivy license:MPL-2.0 pkg pkg/package-lock.json" in out and "license=1" in out and "verdict FAIL" in out, out)

trivy_vulns = [{"Target": "lock.yaml", "Vulnerabilities": [
    {"VulnerabilityID": "CVE-LOW", "PkgName": "low", "InstalledVersion": "1", "Severity": "MEDIUM"},
    {"VulnerabilityID": "CVE-HIGH", "PkgName": "high", "InstalledVersion": "2", "Severity": "HIGH"},
    {"VulnerabilityID": "CVE-CRIT", "PkgName": "crit", "InstalledVersion": "3", "Severity": "CRITICAL"},
]}]
rc, out = trivy_case("trivy-vulns", trivy_vulns)
check("Trivy keeps only HIGH and CRITICAL vulnerabilities and counts them",
      rc == 1 and "NEW trivy CVE-HIGH high@2 lock.yaml" in out and "NEW trivy CVE-CRIT crit@3 lock.yaml" in out
      and "CVE-LOW" not in out and "high=1 critical=1 secret=0 license=0" in out, out)

# Headers
header_ok = "# Copyright (c) 2026 the Hercules contributors\n# SPDX-License-Identifier: AGPL-3.0-only\n"
rc, out = run("headers-missing-line", [line("headers")], tree_files={"hercules/missing.sh": "# Copyright (c) 2026 the Hercules contributors\n"})
check("header needs every required line", rc == 1 and "NEW headers missing hercules/missing.sh" in out and "verdict FAIL" in out, out)

rc, out = run("headers-ok", [line("headers")], tree_files={"hercules/ok.sh": header_ok})
check("complete Hercules header passes", rc == 0 and "verdict PASS" in out, out)

rc, out = run("headers-exempt-data", [line("headers")], tree_files={"hercules/data.json": "{}\n", "hercules/note.txt": "text\n"})
check("json and txt under hercules are exempt", rc == 0 and "verdict PASS" in out, out)

rc, out = run("headers-husky", [line("headers")], tree_files={".husky/pre-push": "#!/bin/sh\n"})
check("husky pre-push needs the Hercules header", rc == 1 and "NEW headers missing .husky/pre-push" in out, out)

rc, out = run("headers-exempt-upstream", [line("headers")], tree_files={
    "apps/api/apps/x/migrations/0001.py": "x = 1\n",
    "apps/web/next.config.ts": "export default {};\n",
})
check("migrations and config ts are exempt", rc == 0 and "verdict PASS" in out, out)

plane_py = "# Copyright (c) 2023-present Plane Software, Inc. and contributors\n# SPDX-License-Identifier: AGPL-3.0-only\n"
rc, out = run("headers-added-hercules", [line("headers")], added=["apps/api/plane/mcp/new.py", "apps/web/new.tsx"],
              tree_files={"apps/api/plane/mcp/new.py": header_ok, "apps/web/new.tsx": header_ok.replace("#", "//"),
                          "apps/api/plane/old.py": plane_py})
check("files added after 940e27cb pass with the Hercules header", rc == 0 and "verdict PASS" in out, out)

rc, out = run("headers-added-plane", [line("headers")], added=["apps/api/plane/mcp/new.py", "apps/web/new.ts"],
              tree_files={"apps/api/plane/mcp/new.py": plane_py, "apps/web/new.ts": plane_py.replace("#", "//")})
check("files added after 940e27cb with Plane's header fail",
      rc == 1 and "NEW headers missing apps/api/plane/mcp/new.py" in out
      and "NEW headers missing apps/web/new.ts" in out and "verdict FAIL" in out, out)

rc, out = run("headers-upstream-hercules", [line("headers")], tree_files={"apps/api/plane/old.py": header_ok})
check("upstream files keep Plane's header", rc == 1 and "NEW headers missing apps/api/plane/old.py" in out, out)

rc, out = run("headers-provenance-ok", [line("headers")], tree_files={
    "hercules/compat/expected-w2.provenance": header_ok + "image api makeplane/api@sha256:aaa\n",
})
check("provenance file header passes", rc == 0 and "verdict PASS" in out, out)

rc, out = run("headers-provenance-missing-line", [line("headers")], tree_files={
    "hercules/compat/expected-w2.provenance": "# Copyright (c) 2026 the Hercules contributors\n",
})
check("provenance file missing header line fails",
      rc == 1 and "NEW headers missing hercules/compat/expected-w2.provenance" in out and "verdict FAIL" in out, out)

# Turbo detail formatting and verdict precedence
unit_file = {
    "unit.log": " Tasks:    16 successful, 17 total\n@plane/blocks:test:       Tests  10 passed | 1 failed | 3 skipped (14)\n",
    "format.log": " Tasks:    15 successful, 15 total\n",
}
rc, out = run("turbo-details", [line("unit"), line("format", "FAIL"), line("install", "PENDING")], unit_file)
check("turbo details show tasks and unit counts",
      rc == 1 and "tasks=16/17 passed=10 failed=1 skipped=3" in out and "verdict FAIL" in out, out)

rc, out = run("pending-check-line", [line("ruff"), line("install", "PENDING")])
check("non-ok check line stays non-ok", rc == 1 and "check install PENDING " in out, out)

rc, out = run("failed-parser-stays", [line("api", "FAIL", "original")], {"api.log": api_log()})
check("failed parsed check keeps its line", rc == 1 and "check api FAIL " in out and "| original" in out, out)

# Exact test counts (expected-counts.txt): a shrinking collection, a lost conftest, a dropped package script, a new
# skip or xfail and an unregistered package each fail; a skip with its reason listed passes.
API_COUNTS = "api collected 12\napi passed 12\napi skipped 0\napi xfailed 0\n"
UNIT_LOG = (" Tasks:    3 successful, 3 total\n@plane/a:test:       Tests  5 passed (5)\n"
            "live:test:       Tests  4 passed (4)\n")
UNIT_COUNTS = "unit test-tasks 2\nunit skipped 0\nunit @plane/a 5\nunit live 4\n"
ACTION = "test count changed: fix the lost tests, or update hercules/checks/expected-counts.txt in the commit that adds or removes them"
rc, out = run("counts-exact", [line("api"), line("unit")], {"api.log": api_log(failed=0, passed=12), "unit.log": UNIT_LOG},
              counts_text=API_COUNTS + UNIT_COUNTS)
check("exact API and unit counts pass, zero API failures parse", rc == 0 and "verdict PASS" in out and out.count("counts=exact") == 2, out)
xdist = api_log(failed=0, passed=12).replace("collected 12 items", "4 workers [12 items]")
serial = api_log(failed=0, passed=12).replace("collected 12 items", "collecting ... collected 12 items")
for label, text in (("xdist", xdist), ("serial", serial)):
    rc, out = run(f"counts-{label}", [line("api")], {"api.log": text}, counts_text=API_COUNTS)
    check(f"{label} collection line is counted", rc == 0 and "counts=exact" in out, out)
rc, out = run("counts-shrunk", [line("api")], {"api.log": api_log(failed=0, passed=11)}, counts_text=API_COUNTS)
check("shrunk collection fails", rc == 1 and "COUNT api collected expected 12 got 11" in out and ACTION in out, out)
rc, out = run("counts-lost-conftest", [line("api")], {"api.log": api_log(failed=0, passed=9, errors=", 3 errors")},
              counts_text=API_COUNTS)
check("lost conftest (collection errors) is not a pass", rc == 1 and "check api PENDING" in out, out)
rc, out = run("counts-new-skip", [line("api")], {"api.log": api_log(failed=0, passed=11, collected=12, tail=", 1 skipped")},
              counts_text=API_COUNTS)
check("new API skip fails", rc == 1 and "COUNT api skipped expected 0 got 1" in out, out)
rc, out = run("counts-new-xfail", [line("api")], {"api.log": api_log(failed=0, passed=11, collected=12, tail=", 1 xfailed")},
              counts_text=API_COUNTS)
check("new API xfail fails", rc == 1 and "COUNT api xfailed expected 0 got 1" in out, out)
rc, out = run("counts-listed-skip", [line("api")], {"api.log": api_log(failed=0, passed=11, collected=12, tail=", 1 skipped")},
              counts_text="api collected 12\napi passed 11\napi skipped 1 # needs a GPU\n")
check("skip listed with its reason passes", rc == 0 and "verdict PASS" in out, out)
rc, out = run("counts-skip-no-reason", [line("api")], {"api.log": api_log(failed=0, passed=11, tail=", 1 skipped")},
              counts_text="api collected 12\napi passed 11\napi skipped 1\n")
check("skip count without a reason is refused", rc != 0 and "expected count line without a reason" in out, out)
dropped = " Tasks:    2 successful, 2 total\n@plane/a:test:       Tests  5 passed (5)\n"
rc, out = run("counts-dropped-script", [line("unit")], {"unit.log": dropped}, counts_text=UNIT_COUNTS)
check("dropped package test script fails",
      rc == 1 and "COUNT unit test-tasks expected 2 got 1" in out and "COUNT unit live expected 4 got 0" in out, out)
# Build dependencies are not tests: a workspace dependency added or removed (one ^build task more or fewer) passes.
more = UNIT_LOG.replace(" Tasks:    3 successful, 3 total", " Tasks:    4 successful, 4 total") + "@plane/dep:build: cache hit, replaying logs 1\n"
fewer = UNIT_LOG.replace(" Tasks:    3 successful, 3 total", " Tasks:    2 successful, 2 total")
for label, text in (("more", more), ("fewer", fewer)):
    rc, out = run(f"counts-build-{label}", [line("unit")], {"unit.log": text}, counts_text=UNIT_COUNTS)
    check(f"one build task {label} keeps the unit counts exact", rc == 0 and "counts=exact" in out, out)
skipped = UNIT_LOG.replace("Tests  4 passed (4)", "Tests  1 passed | 3 skipped (4)")
rc, out = run("counts-unit-skip", [line("unit")], {"unit.log": skipped}, counts_text=UNIT_COUNTS)
check("environment-gated unit skip fails", rc == 1 and "COUNT unit skipped expected 0 got 3" in out, out)
extra = UNIT_LOG.replace(" Tasks:    3 successful, 3 total", " Tasks:    4 successful, 4 total") + "new:test:       Tests  2 passed (2)\n"
rc, out = run("counts-new-package", [line("unit")], {"unit.log": extra}, counts_text=UNIT_COUNTS)
check("unregistered test package fails", rc == 1 and "COUNT unit new expected 0 got 2" in out, out)
real = COUNTS.read_text()
names = {tuple(raw.split("#")[0].split()[:2]) for raw in real.splitlines() if raw.split("#")[0].strip()}
required = {("api", n) for n in ("collected", "passed", "skipped", "xfailed")} | {("unit", n) for n in ("test-tasks", "skipped")}
check("expected-counts.txt pins API and unit counts and every package",
      required <= names and sum(1 for kind, n in names if kind == "unit" and n not in ("test-tasks", "skipped")) >= 7, real)

sys.exit(1 if failures else 0)
PY
[[ $? == 0 ]] || result=1

# Checker source invariants
trivy_cmd=$(sed -n '/run trivy /,/--output "\$rec\/trivy.json" .$/p' "$checker")
if [[ -n $trivy_cmd ]] && ! grep -q -- '--severity' <<< "$trivy_cmd"; then pass "check.sh scans Trivy at every severity"; else fail "check.sh scans Trivy at every severity"; fi
if grep -q -- '--scanners vuln,secret,license' "$checker"; then pass "check.sh scans vuln, secret and license"; else fail "check.sh scans vuln, secret and license"; fi
if grep -q 'ss, openssl, and free loopback ports' "$checker"; then pass "supported host line names ss and openssl"; else fail "supported host line names ss and openssl"; fi

# Synthetic repository for checker setup errors and hook tests.
hook_tmp=$tmp/hook
mkdir -p "$hook_tmp"
repo=$hook_tmp/repo
git init -q -b main "$repo" 2>/dev/null || { git init -q "$repo"; git -C "$repo" symbolic-ref HEAD refs/heads/main; }
git -C "$repo" config user.name test
git -C "$repo" config user.email test@hercules.test
printf 'base\n' > "$repo/README"
git -C "$repo" add README
git -C "$repo" commit -q -m base
A=$(git -C "$repo" rev-parse HEAD)
mkdir -p "$repo/hercules/checks" "$repo/.husky"
cp "$checker" "$repo/hercules/checks/check.sh"
cp "$prepush" "$repo/.husky/pre-push"
chmod +x "$repo/hercules/checks/check.sh" "$repo/.husky/pre-push"
git -C "$repo" add hercules/checks/check.sh .husky/pre-push
git -C "$repo" commit -q -m gate
B=$(git -C "$repo" rev-parse HEAD)
printf 'head\n' >> "$repo/README"
git -C "$repo" add README
git -C "$repo" commit -q -m head
C=$(git -C "$repo" rev-parse HEAD)
ln -sf ../../.husky/pre-push "$repo/.git/hooks/pre-push"
zero=0000000000000000000000000000000000000000

git -C "$repo" worktree add -q --detach "$hook_tmp/alt" "$C"
printf '#!/usr/bin/env bash\necho "pushed-checker marker" >&2\nexit 0\n' > "$hook_tmp/alt/hercules/checks/check.sh"
chmod +x "$hook_tmp/alt/hercules/checks/check.sh"
git -C "$hook_tmp/alt" add hercules/checks/check.sh
git -C "$hook_tmp/alt" commit -q -m alt-checker
ALT=$(git -C "$hook_tmp/alt" rev-parse HEAD)
git -C "$repo" update-ref refs/heads/alt "$ALT"

# Setup errors and messages.
{
    cd "$repo" || exit 1
    XDG_STATE_HOME="$hook_tmp/state-setup" bash "$checker" "$hook_tmp/work-space x" "$C" "$B" > "$hook_tmp/space.out" 2>&1; rc_space=$?
    XDG_STATE_HOME="$hook_tmp/state-setup" bash "$checker" "$repo/inside" "$C" "$B" > "$hook_tmp/inside.out" 2>&1; rc_inside=$?
    XDG_STATE_HOME="$hook_tmp/state-setup" bash "$checker" "$hook_tmp/work,comma" "$C" "$B" > "$hook_tmp/comma.out" 2>&1; rc_comma=$?
    XDG_STATE_HOME="$hook_tmp/state-setup" bash "$checker" "$hook_tmp/work\"quote" "$C" "$B" > "$hook_tmp/quote.out" 2>&1; rc_quote=$?
    XDG_STATE_HOME="$hook_tmp/state-setup" bash "$checker" "$hook_tmp/work-bad-base" "$B" "$C" > "$hook_tmp/bad-base.out" 2>&1; rc_base=$?
    XDG_STATE_HOME="$hook_tmp/state-setup" bash "$checker" "$hook_tmp/work-equal-base" "$C" "$C" > "$hook_tmp/equal-base.out" 2>&1; rc_equal=$?
    unreachable=$(git -C "$repo" commit-tree "${B}^{tree}" -p "$B" -m unreachable)
    XDG_STATE_HOME="$hook_tmp/state-setup" bash "$checker" "$hook_tmp/work-unreach" "$unreachable" "$B" > "$hook_tmp/unreach.out" 2>&1; rc_unreach=$?
    XDG_STATE_HOME="$hook_tmp/state-setup" bash "$checker" "$hook_tmp/work-diff" "$ALT" "$C" > "$hook_tmp/diff.out" 2>&1; rc_diff=$?
}
grep -q "error: WORK path '$hook_tmp/work-space x' contains whitespace; pass a path without spaces" "$hook_tmp/space.out" && [[ $rc_space == 2 ]] && grep -q 'FAILED at setup (exit 2); no checks ran' "$hook_tmp/space.out" && pass "WORK whitespace error" || fail "WORK whitespace error"
# Ruling 235 (1): the API lane bind-mounts WORK with --mount, whose CSV syntax cannot carry a comma or a double quote.
for case in comma quote; do
    [[ $case == comma ]] && bad="$hook_tmp/work,comma" rc=$rc_comma || bad="$hook_tmp/work\"quote" rc=$rc_quote
    grep -qF "error: WORK path '$bad' contains a comma or a double quote, which docker --mount cannot carry; pass a path without them" "$hook_tmp/$case.out" &&
        [[ $rc == 2 ]] && [[ ! -e $bad ]] && pass "WORK $case error" || fail "WORK $case error"
done
grep -qF "error: WORK $repo/inside must be outside the checkout $repo" "$hook_tmp/inside.out" && [[ $rc_inside == 2 ]] && pass "WORK inside checkout error" || fail "WORK inside checkout error"
grep -q "error: BASE $C is not an ancestor of SHA $B; pass the remote head you are pushing to" "$hook_tmp/bad-base.out" && [[ $rc_base == 2 ]] && pass "bad BASE error" || fail "bad BASE error"
grep -qF "error: BASE $C equals SHA $C; pass the base commit you are pushing from (the current remote head)" "$hook_tmp/equal-base.out" && [[ $rc_equal == 2 ]] && pass "BASE equal to SHA error" || fail "BASE equal to SHA error"
grep -q "error: SHA $unreachable is not reachable from any branch, tag or HEAD" "$hook_tmp/unreach.out" && [[ $rc_unreach == 2 ]] && pass "unreachable SHA error" || fail "unreachable SHA error"
grep -qF "error: this check.sh differs from $ALT; run hercules/checks/check.sh from that commit" "$hook_tmp/diff.out" && [[ $rc_diff == 2 ]] && pass "differing check.sh error" || fail "differing check.sh error"

# Hook record and refusal tests. Each case has its own scratch HOME, because the hook reads records only from
# $HOME/.local/state/hercules/checks; XDG_STATE_HOME is unset so the caller's cannot leak in.
unset XDG_STATE_HOME
gate_checks=$(bash -c 'eval "$(sed -n "/^checks=(/p" "$1")"; printf "%s\n" "${checks[@]}"' _ "$checker")
make_state() {
    local name=$1 sha=$2 base=$3 tree=$4 checker_blob=$5 verdict=$6 check_line=$7 check
    local dir=$hook_tmp/state-$name/.local/state/hercules/checks/$sha
    mkdir -p "$dir"
    {
        printf 'sha %s\nbase %s\ntree %s\nchecker %s\n' "$sha" "$base" "$tree" "$checker_blob"
        printf 'started 2026-12-24T00:00:00Z finished 2026-12-24T00:00:01Z host cores=1 mem=1MiB elapsed=1s\n'
        printf 'logs %s\n' "$dir"
        for check in $gate_checks; do
            if [[ $check == "$(cut -d' ' -f2 <<< "$check_line")" ]]; then
                printf '%s\n' "$check_line"
            elif [[ $check == lint-diff ]]; then
                printf 'check lint-diff ok 1s oxlint=1.51.0 | base=%s\n' "$base"
            else
                printf 'check %s ok 1s version=1 |\n' "$check"
            fi
        done
        printf '%s\n' "$verdict"
    } > "$dir/record.txt"
}
tree_C=$(git -C "$repo" rev-parse "$C^{tree}")
checker_C=$(git -C "$repo" rev-parse "$C:hercules/checks/check.sh")
tree_ALT=$(git -C "$repo" rev-parse "$ALT^{tree}")
checker_ALT=$(git -C "$repo" rev-parse "$ALT:hercules/checks/check.sh")
ok_line="check unit ok 45s turbo=2.10.11 |"
make_state valid "$C" "$B" "$tree_C" "$checker_C" "verdict PASS" "$ok_line"
make_state equal_base "$C" "$C" "$tree_C" "$checker_C" "verdict PASS" "$ok_line"
make_state wrong_checker "$C" "$B" "$tree_C" "$zero" "verdict PASS" "$ok_line"
make_state wrong_tree "$C" "$B" "$zero" "$checker_C" "verdict PASS" "$ok_line"
make_state fail_check "$C" "$B" "$tree_C" "$checker_C" "verdict PASS" "check unit FAIL 45s turbo=2.10.11 |"
make_state missing_lint "$C" "$B" "$tree_C" "$checker_C" "verdict PASS" "$ok_line"
sed -i '/^check lint-diff /d' "$hook_tmp/state-missing_lint/.local/state/hercules/checks/$C/record.txt"
# Ruling 214 (1): a record that names only some checks is refused, whichever are missing.
make_state only_lint "$C" "$B" "$tree_C" "$checker_C" "verdict PASS" "$ok_line"
sed -i '/^check /{/^check lint-diff /!d}' "$hook_tmp/state-only_lint/.local/state/hercules/checks/$C/record.txt"
make_state no_lanes "$C" "$B" "$tree_C" "$checker_C" "verdict PASS" "$ok_line"
sed -i -E '/^check (api|compat|baseline) /d' "$hook_tmp/state-no_lanes/.local/state/hercules/checks/$C/record.txt"
make_state no_semgrep "$C" "$B" "$tree_C" "$checker_C" "verdict PASS" "$ok_line"
sed -i '/^check semgrep /d' "$hook_tmp/state-no_semgrep/.local/state/hercules/checks/$C/record.txt"
# Ruling 214 (3): a record in a scratch XDG_STATE_HOME is not read, and the refusal says where it is.
mkdir -p "$hook_tmp/scratch-xdg/hercules/checks"
cp -R "$hook_tmp/state-valid/.local/state/hercules/checks/$C" "$hook_tmp/scratch-xdg/hercules/checks/"
make_state pending_check "$C" "$B" "$tree_C" "$checker_C" "verdict PASS" "check unit PENDING 0s version= | Docker unavailable"
make_state verdict_fail "$C" "$B" "$tree_C" "$checker_C" "verdict FAIL" "$ok_line"
make_state verdict_pending "$C" "$B" "$tree_C" "$checker_C" "verdict PENDING" "$ok_line"
make_state missing "$C" "$B" "$tree_C" "$checker_C" "verdict PASS" "$ok_line"
sed -i "s/^sha $C$/sha ${C}extra/" "$hook_tmp/state-missing/.local/state/hercules/checks/$C/record.txt"
make_state alt "$ALT" "$C" "$tree_ALT" "$checker_ALT" "verdict PASS" "$ok_line"
make_state unreadable "$C" "$B" "$tree_C" "$checker_C" "verdict PASS" "$ok_line"
chmod 000 "$hook_tmp/state-unreadable/.local/state/hercules/checks/$C/record.txt"

mkdir -p "$hook_tmp/remotes" "$hook_tmp/tmppush"
for name in valid tags wrong_checker wrong_tree fail_check pending_check verdict_fail verdict_pending no_record missing missing_checker stale existing delete alt scratch_xdg; do
    git init -q --bare "$hook_tmp/remotes/$name.git"
done
seed_objects() {
    local remote=$1
    git -C "$hook_tmp/remotes/$remote.git" fetch -q "$repo" refs/heads/main:refs/heads/seed
    git -C "$hook_tmp/remotes/$remote.git" update-ref -d refs/heads/seed
}
for name in stale existing delete; do seed_objects "$name"; done
git -C "$hook_tmp/remotes/stale.git" update-ref refs/heads/main "$A"
git -C "$hook_tmp/remotes/existing.git" update-ref refs/heads/main "$A"
git -C "$hook_tmp/remotes/delete.git" update-ref refs/heads/victim "$C"
git -C "$repo" tag -f hook-annot -m hook "$C" >/dev/null
git -C "$repo" tag -f hook-light "$C" >/dev/null
git -C "$repo" tag -f alt-tag -m alt "$ALT" >/dev/null

TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-valid" \
    git -C "$repo" push "$hook_tmp/remotes/valid.git" "${C}:refs/heads/main" > "$hook_tmp/valid.out" 2>&1; r_valid=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-valid" \
    git -C "$repo" push "$hook_tmp/remotes/tags.git" refs/tags/hook-annot refs/tags/hook-light > "$hook_tmp/tags.out" 2>&1; r_tags=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-wrong_checker" \
    git -C "$repo" push "$hook_tmp/remotes/wrong_checker.git" "${C}:refs/heads/main" > "$hook_tmp/wrong_checker.out" 2>&1; r_wc=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-wrong_tree" \
    git -C "$repo" push "$hook_tmp/remotes/wrong_tree.git" "${C}:refs/heads/main" > "$hook_tmp/wrong_tree.out" 2>&1; r_wt=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-fail_check" \
    git -C "$repo" push "$hook_tmp/remotes/fail_check.git" "${C}:refs/heads/main" > "$hook_tmp/fail_check.out" 2>&1; r_fc=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-pending_check" \
    git -C "$repo" push "$hook_tmp/remotes/pending_check.git" "${C}:refs/heads/main" > "$hook_tmp/pending_check.out" 2>&1; r_pc=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-verdict_fail" \
    git -C "$repo" push "$hook_tmp/remotes/verdict_fail.git" "${C}:refs/heads/main" > "$hook_tmp/verdict_fail.out" 2>&1; r_vf=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-verdict_pending" \
    git -C "$repo" push "$hook_tmp/remotes/verdict_pending.git" "${C}:refs/heads/main" > "$hook_tmp/verdict_pending.out" 2>&1; r_vp=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-empty" \
    git -C "$repo" push "$hook_tmp/remotes/no_record.git" "${C}:refs/heads/main" > "$hook_tmp/no_record.out" 2>&1; r_nr=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-empty" \
    git -C "$repo" push "$hook_tmp/remotes/existing.git" "${C}:refs/heads/main" > "$hook_tmp/existing.out" 2>&1; r_ex=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-empty" \
    git -C "$repo" push "$hook_tmp/remotes/missing_checker.git" "${A}:refs/heads/old" > "$hook_tmp/missing_checker.out" 2>&1; r_mc=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-valid" \
    git -C "$repo" push "$hook_tmp/remotes/stale.git" "${C}:refs/heads/main" > "$hook_tmp/stale.out" 2>&1; r_st=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-empty" \
    git -C "$repo" push "$hook_tmp/remotes/delete.git" ":refs/heads/victim" > "$hook_tmp/delete.out" 2>&1; r_del=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-alt" \
    git -C "$repo" push "$hook_tmp/remotes/alt.git" "${ALT}:refs/heads/alt" > "$hook_tmp/alt.out" 2>&1; r_alt=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-missing" \
    git -C "$repo" push "$hook_tmp/remotes/missing.git" "${C}:refs/heads/main" > "$hook_tmp/missing.out" 2>&1; r_mis=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-unreadable" \
    git -C "$repo" push "$hook_tmp/remotes/existing.git" "${C}:refs/heads/main" > "$hook_tmp/unreadable.out" 2>&1; r_unr=$?
TMPDIR="$hook_tmp/tmppush" HOME="$hook_tmp/state-empty" XDG_STATE_HOME="$hook_tmp/scratch-xdg" \
    git -C "$repo" push "$hook_tmp/remotes/scratch_xdg.git" "${C}:refs/heads/main" > "$hook_tmp/scratch_xdg.out" 2>&1; r_sx=$?

[[ $r_valid == 0 ]] && grep -qF "push $C -> refs/heads/main: tested, record" "$hook_tmp/valid.out" && pass "valid push accepted through pushed checker" || fail "valid push accepted through pushed checker"
[[ $r_tags == 0 ]] && grep -q 'refs/tags/hook-annot' "$hook_tmp/tags.out" && grep -q 'refs/tags/hook-light' "$hook_tmp/tags.out" && pass "annotated and lightweight tags allowed" || fail "annotated and lightweight tags allowed"
[[ $r_wc != 0 ]] && grep -q 'has checker 0000.*, expected .*; rerun the gate from that commit: bash hercules/checks/check.sh WORK' "$hook_tmp/wrong_checker.out" && pass "wrong checker refused" || fail "wrong checker refused"
[[ $r_wt != 0 ]] && grep -q 'has tree 0000.*, expected .*; rerun the gate from that commit: bash hercules/checks/check.sh WORK' "$hook_tmp/wrong_tree.out" && pass "wrong tree refused" || fail "wrong tree refused"
if [[ $r_fc != 0 ]] && grep -q "has check line 'check unit FAIL .*', expected ok" "$hook_tmp/fail_check.out" &&
    ! (cd "$repo" && printf 'refs/heads/main %s refs/heads/main %s\n' "$C" "$B" |
        HOME="$hook_tmp/state-missing_lint" bash "$checker" --pre-push) > "$hook_tmp/missing_lint.out" 2>&1 &&
    grep -q 'lacks a passing lint-diff check' "$hook_tmp/missing_lint.out"; then
    pass "FAIL or missing lint-diff check line refused"
else
    fail "FAIL or missing lint-diff check line refused"
fi
incomplete_record() {
    (cd "$repo" && printf 'refs/heads/main %s refs/heads/main %s\n' "$C" "$B" |
        HOME="$hook_tmp/state-$1" bash "$checker" --pre-push) > "$hook_tmp/$1.out" 2>&1 && return 1
    grep -q "lacks a passing $2 check" "$hook_tmp/$1.out"
}
if incomplete_record only_lint trivy && incomplete_record no_lanes baseline && incomplete_record no_semgrep semgrep; then
    pass "a record that omits any check the gate writes is refused"
else
    fail "a record that omits any check the gate writes is refused"
fi
if [[ $r_sx != 0 ]] && grep -qF "refused: no record for $C at $hook_tmp/state-empty/.local/state/hercules/checks/$C/record.txt; a record exists at $hook_tmp/scratch-xdg/hercules/checks/$C/record.txt, but the hook reads records only from $hook_tmp/state-empty/.local/state/hercules/checks" "$hook_tmp/scratch_xdg.out"; then
    pass "a record in a scratch XDG_STATE_HOME is refused and named"
else
    fail "a record in a scratch XDG_STATE_HOME is refused and named"
fi
[[ $r_pc != 0 ]] && grep -q "has check line 'check unit PENDING .*', expected ok" "$hook_tmp/pending_check.out" && pass "PENDING check line refused" || fail "PENDING check line refused"
[[ $r_vf != 0 ]] && grep -q "ends with 'verdict FAIL', not 'verdict PASS'" "$hook_tmp/verdict_fail.out" && pass "FAIL verdict refused" || fail "FAIL verdict refused"
[[ $r_vp != 0 ]] && grep -q "ends with 'verdict PENDING', not 'verdict PASS'" "$hook_tmp/verdict_pending.out" && pass "PENDING verdict refused" || fail "PENDING verdict refused"
[[ $r_nr != 0 ]] && grep -qF "refused: no record for $C at $hook_tmp/state-empty/.local/state/hercules/checks/$C/record.txt on this machine; run: bash hercules/checks/check.sh WORK $C <remote-head-sha>" "$hook_tmp/no_record.out" && pass "missing record names path and command" || fail "missing record names path and command"
[[ $r_ex != 0 ]] && grep -qF "refused: no record for $C at $hook_tmp/state-empty/.local/state/hercules/checks/$C/record.txt on this machine; run: bash hercules/checks/check.sh WORK $C $A" "$hook_tmp/existing.out" && pass "existing branch hint uses remote head" || fail "existing branch hint uses remote head"
[[ $r_mc != 0 ]] && grep -q 'has no hercules/checks/check.sh; only commits that include the gate can be pushed' "$hook_tmp/missing_checker.out" && pass "missing checker refused without exit 127" || fail "missing checker refused without exit 127"
[[ $r_st != 0 ]] && grep -qF "was tested against base $B, but refs/heads/main is now at $A; run: bash hercules/checks/check.sh WORK $C $A" "$hook_tmp/stale.out" && pass "stale base names record and command" || fail "stale base names record and command"
[[ $r_del != 0 ]] && grep -q 'refused: deleting refs/heads/victim is not allowed; push a commit instead' "$hook_tmp/delete.out" && pass "deleting a ref refused" || fail "deleting a ref refused"
[[ $r_alt == 0 ]] && grep -q 'pushed-checker marker' "$hook_tmp/alt.out" && pass "non-HEAD push uses pushed tree and checker" || fail "non-HEAD push uses pushed tree and checker"
[[ $r_mis != 0 ]] && grep -qF "does not name $C" "$hook_tmp/missing.out" && pass "record sha line is matched exactly" || fail "record sha line is matched exactly"
[[ $r_unr != 0 ]] && grep -qF "refused: no record for $C" "$hook_tmp/unreadable.out" && pass "unreadable record is refused" || fail "unreadable record is refused"
if find "$hook_tmp/tmppush" -name 'hercules-pre-push.*' | grep -q .; then fail "pre-push cleans its temporary checker"; else pass "pre-push cleans its temporary checker"; fi

# Direct checker --pre-push cases: deletion, tag peeling, non-branch base, no trailing newline.
(
    cd "$repo" || exit 1
    printf 'refs/heads/victim %s refs/heads/victim %s\n' "$zero" "$C" |
        HOME="$hook_tmp/state-empty" bash "$checker" --pre-push > "$hook_tmp/direct-delete.out" 2>&1
    printf 'refs/heads/main %s refs/heads/main %s' "$C" "$zero" |
        HOME="$hook_tmp/state-valid" bash "$checker" --pre-push > "$hook_tmp/direct-no-newline.out" 2>&1
    tag_obj=$(git -C "$repo" rev-parse refs/tags/hook-annot)
    printf 'refs/tags/hook-annot %s refs/tags/hook-annot %s\n' "$tag_obj" "$zero" |
        HOME="$hook_tmp/state-valid" bash "$checker" --pre-push > "$hook_tmp/direct-tag.out" 2>&1
    printf 'refs/tags/alt-tag %s refs/tags/alt-tag %s\n' "$ALT" "$A" |
        HOME="$hook_tmp/state-alt" bash "$checker" --pre-push > "$hook_tmp/direct-tag-base.out" 2>&1
    printf 'refs/heads/main %s refs/heads/main %s\n' "$C" "$zero" |
        HOME="$hook_tmp/state-equal_base" bash "$checker" --pre-push > "$hook_tmp/direct-equal-base.out" 2>&1
)
grep -q 'refused: deleting refs/heads/victim is not allowed; push a commit instead' "$hook_tmp/direct-delete.out" && pass "direct checker refuses deletion" || fail "direct checker refuses deletion"
grep -qF "push $C -> refs/heads/main: tested, record" "$hook_tmp/direct-no-newline.out" && pass "direct checker handles a last line without newline" || fail "direct checker handles a last line without newline"
grep -qF "push $C -> refs/tags/hook-annot: tested, record" "$hook_tmp/direct-tag.out" && pass "direct checker peels annotated tags" || fail "direct checker peels annotated tags"
grep -qF "push $ALT -> refs/tags/alt-tag: tested, record" "$hook_tmp/direct-tag-base.out" && pass "tag updates ignore branch base" || fail "tag updates ignore branch base"
grep -q "refused: record for $C .* tested against base $C equal to SHA" "$hook_tmp/direct-equal-base.out" && pass "hook refuses BASE equal to SHA" || fail "hook refuses BASE equal to SHA"

# The unit lane's valkey: removed on a normal return and when a signal reaches the gate's process group while the
# tests run, and run() still records the step as unit (ruling 276 (2)). The HERC-UNIT-001 retry is gone (276 (3)).
unit_tmp=$tmp/unit
mkdir -p "$unit_tmp"
cat > "$unit_tmp/gate.sh" <<EOF
set -uo pipefail
lane_prefix=\${UNIT_PREFIX:-hercules}
sha=0123456789abcdef0123456789abcdef01234567 rec=\$1 SLEEP=\$2 valkey_image=valkey-test
mkdir -p "\$rec"
echo \$\$ > "\$rec/pgid"
docker() {
    printf '%s\n' "\$*" >> "\$rec/docker"
    case \$1 in port) echo 127.0.0.1:6390;; exec) echo PONG;; esac
}
stub_pnpm() { echo turbo-start >> "\$rec/events"; sleep "\$SLEEP"; echo turbo-end >> "\$rec/events"; }
pnpm=(stub_pnpm)
$(sed -n '/^status() {$/,/^}$/p; /^run() {$/,/^}$/p' "$checker")
$(awk '/^unit_tests\(\) \($/{c=1} c{print} c && /^\)$/{exit}' "$checker")
trap 'exit 1' INT TERM
run unit "turbo=test" "" unit_tests
EOF
unit_name=hercules-check-unit-0123456789ab
removed() { grep -qx "rm -f $unit_name" "$1/docker" && grep -qx "network rm $unit_name" "$1/docker"; }
out=$(bash "$unit_tmp/gate.sh" "$unit_tmp/normal" 0 2>&1)
if [[ $out == "unit ok" && $(cut -d' ' -f1-2 "$unit_tmp/normal/unit.status") == "unit ok" ]] && removed "$unit_tmp/normal" &&
    [[ $(grep -c "^network rm $unit_name$" "$unit_tmp/normal/docker") == 1 ]]; then
    pass "unit lane removes its valkey on return and records the step as unit"
else
    fail "unit lane removes its valkey on return and records the step as unit"
fi
setsid bash "$unit_tmp/gate.sh" "$unit_tmp/term" 30 > /dev/null 2>&1 &
unit_gate=$!
for _ in {1..100}; do grep -qs turbo-start "$unit_tmp/term/events" && break; sleep 0.1; done
kill -TERM -- "-$(cat "$unit_tmp/term/pgid")" 2>/dev/null
wait "$unit_gate"
for _ in {1..50}; do removed "$unit_tmp/term" && break; sleep 0.1; done
if grep -qs turbo-start "$unit_tmp/term/events" && ! grep -qs turbo-end "$unit_tmp/term/events" && removed "$unit_tmp/term"; then
    pass "SIGTERM to the gate's process group during the unit tests removes the valkey"
else
    fail "SIGTERM to the gate's process group during the unit tests removes the valkey"
fi
if ! grep -qE 'unit_retry|unit_flake_only|unit-retry' "$checker"; then pass "no HERC-UNIT-001 unit retry"; else fail "no HERC-UNIT-001 unit retry"; fi

compat_test() (
    local home=$tmp/compat-home out
    mkdir -p "$home"
    export HOME=$home
    source <(sed -n '/^compat_doc_only() {/,/^}/p; /^compat_lane() {/,/^}/p' "$checker")
    base=base sha=sha docker_version=test docker_ready=true work=/w rec=/r
    status() { printf '%s %s %s %s | %s\n' "$@"; }
    run() { printf 'ran %s | %s\n' "$1" "$3"; }
    git() {
        [[ $1 == diff && $2 == --name-only && $3 == base && $4 == sha ]] || return 2
        printf '%s' "$git_stderr" >&2
        printf '%s' "$changed"
        return "$diff_status"
    }
    changed= diff_status=0 git_stderr=
    [[ $(compat_lane) == *'compat FAIL '*"empty diff between BASE base and SHA sha; an empty diff is not docs-only; pass the base commit you are pushing from" ]] || return 1
    changed=$'README.md\nCOPYRIGHT.txt'
    [[ $(compat_lane) == *"skipped: only docs and licence files changed since BASE" ]] || return 1
    changed=$'docs/deep/README.md\ndocs/deep/NOTICE'
    [[ $(compat_lane) == *"skipped: only docs and licence files changed since BASE" ]] || return 1
    changed=$'README.MD\nNOTICE'
    [[ $(compat_lane) == *"skipped: only docs and licence files changed since BASE" ]] || return 1
    changed=pnpm-lock.yaml
    [[ $(compat_lane) == *'compat PENDING '*"kept fixture unavailable at $home/.local/state/hercules/fixture; ask the release fixture owner to restore the stopped fixture" ]] || return 1
    changed=hercules/baseline/pin.yml
    [[ $(compat_lane) == *'compat PENDING '*"kept fixture unavailable at $home/.local/state/hercules/fixture"* ]] || return 1
    changed=$'README.md\npnpm-lock.yaml'
    [[ $(compat_lane) == *'compat PENDING '*"kept fixture unavailable"* ]] || return 1
    docker_ready=false
    changed=hercules/compat/matrix.py
    [[ $(compat_lane) == *'compat PENDING '*"Docker unavailable" ]] || return 1
    docker_ready=true
    mkdir -p "$home/.local/state/hercules/fixture"
    for name in manifest.txt plane.env password; do
        echo fixture > "$home/.local/state/hercules/fixture/$name"
    done
    changed=hercules/compat/matrix.py
    for name in manifest.txt plane.env password; do
        rm "$home/.local/state/hercules/fixture/$name"
        out=$(compat_lane)
        [[ $out == *'compat PENDING '*"kept fixture unavailable at $home/.local/state/hercules/fixture; ask the release fixture owner to restore the stopped fixture" ]] || return 1
        echo fixture > "$home/.local/state/hercules/fixture/$name"
    done
    [[ $(compat_lane) == "ran compat | SI-1 fixture matrix, agent calls, MCP workflow, W3 exit test, SI-4 collector and live checks; details in /r/compat/ (compare-matrix.txt, compare-agent.txt, mcp.txt, exit.txt, si4.txt, faults.txt, live.txt, compare-parity.txt); run output in compat.log" ]] || return 1
    diff_status=1 git_stderr="simulated git error"
    out=$(compat_lane)
    [[ $out == *'compat FAIL '*"could not determine changed paths: git diff base..sha failed (simulated git error); run: git diff --name-only base sha" ]]
)
if compat_test; then pass "compat lane fails safe and selection"; else fail "compat lane fails safe and selection"; fi

compat_build_test() (
    local dir=$tmp/compat-build build_fail=
    mkdir -p "$dir/work" "$dir/rec"
    cd "$dir" || exit 1
    source <(sed -n '/^compat_build_and_run() {/,/^}/p' "$checker")
    bash() {
        case $1 in
            *build.sh) [[ -z $build_fail ]];;
            *compat.sh)
                touch "$work/compat-called"
                mkdir -p "$work/compat"
                printf '%s\n' "$COMPAT_RESULT" > "$work/compat/compare-matrix.txt"
                printf '%s\n' "$AGENT_RESULT" > "$work/compat/compare-agent.txt"
                printf '%s\n' "$MCP_RESULT" > "$work/compat/mcp.txt"
                printf '%s\n' "$EXIT_RESULT" > "$work/compat/exit.txt"
                printf '%s\n' "$SI4_RESULT" > "$work/compat/si4.txt"
                printf '%s\n' 'fault walk: blocked: []' > "$work/compat/faults.txt"
                printf '%s\n' "$LIVE_RESULT" > "$work/compat/live.txt"
                printf '%s\n' 'parity PASS' > "$work/compat/compare-parity.txt"
                ! ${compat_failed:-false}
                ;;
            *) return 1;;
        esac
    }
    work=$dir/work sha=abc123 rec=$dir/rec
    COMPAT_RESULT='SI-1 PASS (1 lines compared, 0 listed deltas)'
    AGENT_RESULT='AGENT PASS (1 facts compared, 0 listed deltas)'
    MCP_RESULT='MCP PASS (10 cases)'
    EXIT_RESULT='EXIT PASS (synthetic, 12 steps)'
    SI4_RESULT='SI-4 PASS: telemetry on, 10 scheduled tasks ran, 0 vendor connections; planted test connections received 2 of 2'
    LIVE_RESULT='LIVE PASS (9 of 9 checks)'
    compat_build_and_run || return 1
    for name in compare-matrix.txt compare-agent.txt mcp.txt exit.txt si4.txt faults.txt live.txt compare-parity.txt; do
        cmp -s "$work/compat/$name" "$rec/compat/$name" || return 1
    done
    rm -r "$work/compat" "$rec/compat"
    compat_failed=true
    if compat_build_and_run; then return 1; fi
    [[ $(cat "$rec/compat/exit.txt") == "$EXIT_RESULT" ]] || return 1
    compat_failed=false
    COMPAT_RESULT='SI-1 FAIL (1 lines compared, 0 listed deltas)'
    if compat_build_and_run; then return 1; fi
    COMPAT_RESULT='SI-1 PASS (1 lines compared, 0 listed deltas)'
    AGENT_RESULT=''
    if compat_build_and_run; then return 1; fi
    AGENT_RESULT='AGENT PASS (1 facts compared, 0 listed deltas)'
    MCP_RESULT=''
    if compat_build_and_run; then return 1; fi
    MCP_RESULT='MCP PASS (10 cases)'
    EXIT_RESULT=''
    if compat_build_and_run; then return 1; fi
    EXIT_RESULT='EXIT PASS (synthetic, 12 steps)'
    SI4_RESULT=''
    if compat_build_and_run; then return 1; fi
    SI4_RESULT='SI-4 PASS: telemetry on, 10 scheduled tasks ran, 0 vendor connections; planted test connections received 2 of 2'
    LIVE_RESULT='LIVE FAIL (8 of 9 checks)'
    ! compat_build_and_run
    build_fail=1
    rm -f "$work/compat-called"
    if compat_build_and_run; then return 1; fi
    [[ ! -e $work/compat-called ]]
)
if compat_build_test; then pass "compat_build_and_run requires SI-1, AGENT, MCP, EXIT, SI-4 and LIVE PASS and keeps them, the fault walk and the parity comparison with the record, and does not start compat after a failed build"; else fail "compat_build_and_run requires SI-1, AGENT, MCP, EXIT, SI-4 and LIVE PASS and keeps them, the fault walk and the parity comparison with the record, and does not start compat after a failed build"; fi

if grep -q '^    internal: true$' "$checker" && grep -qF '$internal == true ]]' "$checker"; then
    pass "the API suite runs on an internal network and the gate checks it"
else
    fail "the API suite runs on an internal network and the gate checks it"
fi
cpu_overlay=$(sed -n '/^x-yield: &yield$/,/^    build:$/p' "$checker")
if [[ $cpu_overlay == 'x-yield: &yield
  cpu_shares: 256
services:
  test-db: *yield
  test-redis: *yield
  test-mq: *yield
  test-minio: *yield
  api-tests:
    <<: *yield
    build:' ]]; then
    pass "all five API containers yield CPU to compat"
else
    fail "all five API containers yield CPU to compat"
fi
faults=$root/hercules/agent/faults.mjs
if node - "$faults" <<'JS'
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");

const source = readFileSync(process.argv[2], "utf8");
const helpers = source.slice(source.indexOf("async function load("), source.indexOf('if (cases.includes("editorchunk"))'));

async function replay(consumer, options) {
  const page = new EventEmitter();
  const { throttled, firstLoad, early, appLoads, restartThrottled, recoveryLoad } = options;
  const responses = [throttled ? 429 : 200, appLoads > 0 ? 200 : null];
  if (restartThrottled) responses[1] = 429;
  const budgetWaits = [];
  const navigate = (completed) => {
    page.emit("domcontentloaded");
    if (completed) page.emit("load");
  };
  let starts = 0;
  let recoveries = 0;
  let chunkRoute;
  page.goto = async (url, { waitUntil }) => {
    assert.match(url, consumer === "editor" ? /\/issues\// : /\/cycles\//);
    assert.equal(waitUntil, "domcontentloaded");
    navigate(++starts > 1 || firstLoad);
  };
  page.reload = async ({ waitUntil }) => {
    assert.equal(waitUntil, "domcontentloaded");
    recoveries++;
    navigate(recoveryLoad);
  };
  page.waitForResponse = async (predicate, { timeout }) => {
    assert.equal(timeout, 15000);
    const status = responses.shift();
    if (status === null) return null;
    const response = { url: () => "http://localhost/api/instances/", status: () => status };
    assert.ok(predicate(response));
    return response;
  };
  page.route = async (chunk, handler) => {
    assert.equal(chunk, consumer);
    chunkRoute = handler;
  };
  const box = {
    filter: () => box,
    first: () => box,
    getByRole: () => box,
    isVisible: async () => true,
    waitFor: async () => {
      await chunkRoute({ fulfill: async ({ status }) => assert.equal(status, 404) });
      if (early) navigate(true);
    },
    click: async () => {
      if (restartThrottled && appLoads === 0) navigate(false);
      for (let i = 0; i < appLoads; i++) navigate(true);
    },
  };
  page.getByText = () => box;
  page.getByRole = (_role, { name } = {}) => name === "Reload" ? { isVisible: async () => false } : box;

  // Run each actual chunkFailure call with its own opener and page-kept assertions.
  const call = source.match(new RegExp(`await chunkFailure\\(\\n    p,\\n    ${consumer}Chunk,[\\s\\S]*?\\n  \\);`))[0];
  const result = await runInNewContext(helpers + `\n(async () => { return ${call} })()`, {
    p: page, URL,
    editorChunk: "editor", chartChunk: "chart",
    base: "http://localhost", WS: "ws", P: "project", ISSUE: "issue", CYCLE: "cycle",
    until: async (check) => check(),
    waitForAuthBudget: async (response) => budgetWaits.push(response.status()),
  });
  assert.equal(starts, throttled ? 2 : 1);
  assert.equal(recoveries, restartThrottled ? 1 : 0);
  assert.deepEqual(budgetWaits, Array(Number(throttled) + Number(restartThrottled)).fill(429));
  assert.deepEqual({ ...result }, {
    lazyRequest: true,
    inBox: true,
    pageKept: true,
    reloadsBeforeRetry: Number(early),
    reloadsAfterRetry: Number(early) + appLoads,
    inBoxAfterReload: appLoads > 0,
  });
}

(async () => {
  for (const consumer of ["editor", "chart"]) {
    for (const [throttled, firstLoad] of [[false, true], [true, true], [true, false]]) {
      for (const [restartThrottled, recoveryLoad] of [[false, false], [true, true], [true, false]]) {
        for (const [early, appLoads] of [[false, 0], [false, 1], [false, 2], [true, 1]]) {
          const options = { throttled, firstLoad, early, appLoads, restartThrottled, recoveryLoad };
          try {
            await replay(consumer, options);
          } catch (error) {
            throw new Error(`${consumer} ${JSON.stringify(options)}`, { cause: error });
          }
        }
      }
    }
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
JS
then
    pass "editor and chart count app reloads across both instances throttles"
else
    fail "editor and chart count app reloads across both instances throttles"
fi
# Ship-check mutant 5 (ruling 251): the SI-4 step checks the proxy's compression with the bundle hosts.
if grep -q '^        check_bundle_hosts "\$lane_images"/{web,admin}:"\$HERCULES_TAG" && check_compression "\$base" && run_si4; }' "$root/hercules/compat/compat.sh"; then
    pass "compat checks the proxy's compression before SI-4"
else
    fail "compat checks the proxy's compression before SI-4"
fi

# Ship-check mutant 5 (ruling 251): a lint policy change is written to the lint-diff record line.
lint_policy_record_test() (
    rec=$tmp/lint-policy-record
    mkdir -p "$rec"
    printf 'lint-diff ok 0 oxlint=1 base=b\n' > "$rec/lint-diff.status"
    printf 'lint-config=.oxlintrc.json\n' > "$rec/lint-policy.txt"
    eval "$(sed -n '/^        if \[\[ -s \$rec\/lint-policy.txt \]\]; then$/,/^        fi$/p' "$checker")"
    [[ $(<"$rec/lint-diff.status") == 'lint-diff ok 0 oxlint=1 base=b lint-config=.oxlintrc.json' ]]
)
if lint_policy_record_test; then pass "lint-diff record line names the lint policy change"; else fail "lint-diff record line names the lint policy change"; fi

# Ship-check mutant 5 (ruling 251): the API lane stops before building when a test-image base is missing or has
# another ID, and says the gate never pulls.
api_base_test() (
    local loop
    loop=$(sed -n '/^    for base in "hercules-base\/uv-index:/,/^    done$/p' "$checker")
    [[ -n $loop ]] || return 1
    status() { printf '%s\n' "$*"; }
    begin=$SECONDS docker_version=1
    ids='sha256:a7aed3216253ee804de3e2d8afa5073baa1a177335345d43845cd4165e43b711 sha256:bb5d0ac04679d78a1258e7dfacdb4d9bdefe9a10480eaf9b4bb09445d076369f'
    docker() { case $5 in *uv-index*) echo "${ids% *}";; *python-index*) echo "${ids#* }";; esac; }
    out=$(eval "$loop"; echo built)
    [[ $out == built ]] || return 1
    ids='sha256:a7aed3216253ee804de3e2d8afa5073baa1a177335345d43845cd4165e43b711 sha256:0000'
    out=$(eval "$loop"; echo built)
    [[ $out == "api FAIL "[0-9]*" compose=1 base image hercules-base/python-index:3.12.5-alpine (sha256:bb5d0ac04679d78a1258e7dfacdb4d9bdefe9a10480eaf9b4bb09445d076369f) is not in the local image store; the gate never pulls: restore it from verified local blobs" ]]
)
if api_base_test; then pass "API lane refuses a missing or different test-image base before building"; else fail "API lane refuses a missing or different test-image base before building"; fi

# Ship-check mutant 6 (ruling 251): live.py against a stub live server and API, each weakened in one way, fails.
# W8.1: a PDF with assets that lacks the raster, one without assets that has it, or a mention without the name fails.
# Ruling 268: a non-JSON members answer fails with its status and type while every other check still runs, and two
# members sharing a display name each need their own printed mention.
live_stub_test() {
    python3 -I - "$root/hercules/compat/live.py" "$tmp/live-stub" <<'PY'
import importlib.util
import io
import json
import os
import subprocess
import sys
import urllib.error
from pathlib import Path

LIVE, SCRATCH = sys.argv[1], Path(sys.argv[2])
SCRATCH.mkdir(parents=True, exist_ok=True)
(SCRATCH / "targets.json").write_text(json.dumps({"principals": {"owner": "owner@example.test"},
                                                  "password_variable": "LIVE_STUB_PASSWORD", "workspaces": ["north"]}))
(SCRATCH / "plane.env").write_text("LIVE_SERVER_SECRET_KEY=stub-secret\n")
os.environ["LIVE_STUB_PASSWORD"] = "stub"
spec = importlib.util.spec_from_file_location("live", LIVE)
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)
BASE = "http://localhost:8488"


def pdf(text, image):
    """A one-page PDF whose font maps codes 0, 1, 2 to @, a, b (as the live server's subset fonts do), with an optional raster."""
    shown = "".join({"@": "0000", "a": "0001", "b": "0002"}[c] for c in text).encode()
    parts = [b"%PDF-1.7", b"1 0 obj << /Type /Page /Parent 2 0 R /Resources << /Font << /F1 3 0 R >> >> >> endobj",
             b"3 0 obj << /Type /Font /ToUnicode 4 0 R >> endobj",
             b"4 0 obj << >> stream\nbeginbfrange <0000> <0002> [<0040> <0061> <0062>] endbfrange\nendstream endobj",
             b"5 0 obj << >> stream\n/F1 12 Tf [<" + shown + b">] TJ\nendstream endobj"]
    if image:
        parts.append(b"6 0 obj << /Type /XObject /Subtype /Image >> endobj")
    return b"\n".join(parts) + b"\n"


class Response:
    def __init__(self, status, body, headers=None):
        self.status, self.body, self.headers = status, body, headers or {}

    def read(self):
        return self.body


def server(mode):
    def answer(method, path, headers, data):
        if path == "/live/health":
            return 200, {"status": "ok"}
        if path == "/live/convert-document/":
            if headers.get("Live-server-secret-key") != "stub-secret" and mode != "secret":
                return 401, {}
            return 200, {"description_json": {"type": "paragraph" if mode == "doctype" else "doc"}, "description_binary": "AQ=="}
        if path == "/auth/get-csrf-token/":
            return 200, {"csrf_token": "t"}
        if path == "/auth/sign-in/":
            return 200, {}
        if path == "/api/workspaces/north/projects/":
            return 200, [{"id": "p1"}]
        if path == "/api/workspaces/north/projects/p1/pages/":
            return (201, {"id": "empty"}) if method == "POST" else (200, [{"id": "g1"}])
        if path == "/api/workspaces/north/projects/p1/pages/g1/":
            second = '<mention-component entity_identifier="u2" entity_name="user_mention"></mention-component>'
            return 200, {"description_html": '<image-component src="a"></image-component><mention-component '
                                             'entity_identifier="u1" entity_name="user_mention"></mention-component>'
                                             + (second if mode == "samename" else "")}
        if path == "/api/workspaces/north/members/":
            if mode == "members503":
                return 503, b"<html>unavailable</html>"
            return 200, [{"id": "m1", "member": {"id": "u1", "display_name": "ab"}},
                         {"id": "m2", "member": {"id": "u2", "display_name": "ab"}}]
        if path.endswith("/description/"):
            return 200, {}
        if path == "/live/pdf-export/":
            page, no_assets = json.loads(data)["pageId"], json.loads(data)["noAssets"]
            if page == "empty" and mode == "empty":
                return 500, {}
            no_pages = (page, mode) in (("g1", "pages"), ("empty", "emptypages"))
            image = mode == "noassetsraster" if no_assets else mode != "raster"
            text = "" if page == "empty" else "@ba" if mode == "mention" else "@ab@ba" if mode == "samename" else "@ab"
            body = pdf(text, page == "g1" and image)
            return 200, body.replace(b"/Type /Page ", b"") if no_pages else body
        return 404, {}

    class Opener:
        def open(self, request, timeout=None):
            if isinstance(request, str):
                method, url, headers, data = "GET", request, {}, None
            else:
                method, url, headers, data = request.get_method(), request.full_url, dict(request.header_items()), request.data
            code, body = answer(method, url[len(BASE):], headers, data)
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            kind = "application/json" if not isinstance(body, bytes) else "text/html" if body.startswith(b"<") else "application/pdf"
            hdrs = {"Content-Type": kind}
            if code >= 400:
                raise urllib.error.HTTPError(url, code, "stub", hdrs, io.BytesIO(raw))
            return Response(code, raw, hdrs)

    return Opener()


def run(mode, base=BASE):
    live.urllib.request.build_opener = lambda *handlers: server(mode)
    sharp = "jpeg 64 48" if mode == "sharp" else "jpeg 32 24"
    live.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 0, sharp + "\n", "")
    out = io.StringIO()
    stdout, sys.stdout = sys.stdout, out
    try:
        live.main(base, str(SCRATCH / "targets.json"), str(SCRATCH / "plane.env"), "stub-live")
    except SystemExit as exit_:
        print(exit_.code)
    finally:
        sys.stdout = stdout
    return [line for line in out.getvalue().splitlines() if line.startswith(("LIVE ", "FAIL "))]


modes = ("ok", "secret", "doctype", "pages", "emptypages", "sharp", "empty", "raster", "noassetsraster", "mention",
         "members503", "samename")
results = {mode: run(mode) for mode in modes}
results["loopback"] = run("ok", "http://127.0.0.2:8488")
ok = results.pop("ok") == ["LIVE PASS (15 of 15 checks)"] and all(
    lines and lines[-1].startswith("LIVE FAIL") for lines in results.values()) and (
    "FAIL fixture page mentions a member: HTTP 503, text/html" in results["members503"]
    and results["members503"][-1].endswith(" of 15 checks)"))
if not ok:
    print(results)
sys.exit(0 if ok else 1)
PY
}
if live_stub_test; then
    pass "live.py fails on a wrong secret accepted, a non-doc conversion, an empty PDF, wrong sharp output, a page without a binary, a missing or extra raster, a mention without its name, a non-JSON members answer, a shared display name with one mention unresolved, or a non-loopback base"
else
    fail "live.py fails on a wrong secret accepted, a non-doc conversion, an empty PDF, wrong sharp output, a page without a binary, a missing or extra raster, a mention without its name, a non-JSON members answer, a shared display name with one mention unresolved, or a non-loopback base"
fi

exit_flow=$root/hercules/agent/exit_flow.py
if output=$(python3 -I "$exit_flow" http://example.test:8488 2>&1) ||
    [[ $output != "EXIT FAIL (refused http://example.test:8488: not a loopback compat copy; run it through compat.sh WORK hercules)" ]]; then
    fail "exit flow refuses a non-loopback base"
else
    pass "exit flow refuses a non-loopback base"
fi
if output=$(python3 -I "$exit_flow" 2>&1) ||
    [[ $output != "Usage: exit_flow.py http://localhost:PORT (loopback compat copy only); run it through compat.sh WORK hercules, which sets EXIT_PASSWORD, MCP_PROJECT and the browser" ]]; then
    fail "exit flow usage names compat.sh"
else
    pass "exit flow usage names compat.sh"
fi

# Ruling 92 (3) and 93 (1, 2): exit_flow.main with Redis and the flow replaced by canned results.
PYTHONDONTWRITEBYTECODE=1 python3 -I - "$root/hercules/agent" <<'PY' || result=1
import contextlib
import io
import os
import sys
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
os.environ.update(EXIT_PASSWORD="x", MCP_PROJECT="w34-test")
import exit_flow as X


def main(redis, run=lambda *a: None, load=lambda *a: 275):
    replies = iter(redis)
    X.F.docker_exec = lambda *a, **k: next(replies)
    X.run, X.load = run, load
    sys.argv = ["exit_flow.py", "http://localhost:8488"]
    out = io.StringIO()
    code = 0
    browser_env = {"PLAYWRIGHT_BROWSERS_PATH": "/scratch/browser/browsers"}
    browser_result = X.subprocess.CompletedProcess([], 0, "PASS synthetic SI-6 stub\nSI-6 PASS\n")
    with (contextlib.redirect_stdout(out),
          patch.dict(os.environ, browser_env),
          patch.object(X.subprocess, "run", return_value=browser_result)):
        try:
            X.main()
        except SystemExit as exc:
            code = 1
            print(exc)
    return code, out.getvalue()


failed = False


def check(name, ok, detail):
    global failed
    print(f"PASS {name}" if ok else f"FAIL {name}\n{detail}")
    failed = failed or not ok


# used_memory grows by about 2 MiB of unrelated keys; MCP keys grow by 275 keys and 85,525 bytes.
code, out = main(["900000 0 0 0 0", "1000000 0 0 0 0", "3100000 1 275 85525 0"])
check("unrelated Redis keys do not move the projection", code == 0
      and "REDIS after_load mcp_keys 275 mcp_bytes 85525 no_ttl 0 (info: used_memory 3100000 db0_keys 1)" in out
      and "REDIS writes 275 mcp_bytes_per_write 311.00 (limit 1024) projection 102.50 MiB for 4 agents at 60/min for 24 h (limit 256)" in out
      and "EXIT PASS" in out, out)
code, out = main(["0 0 0 0 0", "0 0 0 0 0", "0 0 275 330000 0"])
check("MCP bytes over the per-write limit name the product cause", code == 1
      and "EXIT FAIL (Redis load: MCP idempotency records average 1200.00 B per write, limit 1024: product change in apps/api/plane/mcp/idempotency.py; do not raise the limit without a ruling)" in out, out)
code, out = main(["0 0 0 0 0", "0 0 0 0 0", "0 0 275 275000 0"])
check("MCP projection over 256 MiB names the product cause", code == 1
      and "MCP idempotency records project to 329.59 MiB for 4 agents at 60/min for 24 h, limit 256 MiB" in out, out)
code, out = main(["0 0 0 0 0", "0 0 0 0 0", "0 0 270 80000 0"])
check("MCP key count mismatch names the product cause", code == 1
      and "MCP keys grew by 270 for 275 writes: some writes stored no idempotency record or stored extra ones (product)" in out, out)
code, out = main(["0 0 3 900 2"])
check("MCP keys without TTL name the product defect", code == 1
      and "2 MCP keys in Redis db 1 have no TTL: product defect; every idempotency key must expire within 24 h" in out, out)
code, out = main(["0 0 0 0 0", "0 0 0 0 0", "0 0 280 85000 0"])
check("more MCP keys than writes names the product cause", code == 1
      and "MCP keys grew by 280 for 275 writes: some writes stored no idempotency record or stored extra ones (product)" in out, out)

# The Redis snippet itself, run by sh against a stub redis-cli: TTL -1 (no expiry) counts, a positive TTL does not.
import subprocess
import tempfile

with tempfile.TemporaryDirectory() as stub:
    with open(os.path.join(stub, "redis-cli"), "w") as cli:
        cli.write("""#!/bin/sh
[ "$1" = -n ] && shift 2
case "$1" in
  INFO) printf 'used_memory:4096\\r\\n' ;;
  DBSIZE) echo 7 ;;
  --scan) echo hercules:mcp:idem:a; echo hercules:mcp:idem:b ;;
  MEMORY) echo 150 ;;
  TTL) case "$2" in *a) echo 86000 ;; *) echo "$STUB_TTL_B" ;; esac ;;
esac
""")
    os.chmod(os.path.join(stub, "redis-cli"), 0o755)

    def local_exec(container, *command):
        env = {**os.environ, "PATH": stub + os.pathsep + os.environ["PATH"]}
        return subprocess.run(command, env=env, capture_output=True, text=True, check=True).stdout

    X.F.docker_exec = local_exec
    outcomes = []
    for ttl in ("59", "-1"):
        os.environ["STUB_TTL_B"] = ttl
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                outcomes.append(X.redis_report("p", "stub"))
        except X.F.FlowError as exc:
            outcomes.append(str(exc))
check("Redis snippet counts keys without TTL from redis-cli",
      outcomes == [(300, 2), "1 MCP keys in Redis db 1 have no TTL: product defect; every idempotency key must expire within 24 h"],
      outcomes)


def missing_browser(*args):
    raise KeyError("PLAYWRIGHT_BROWSERS_PATH")


code, out = main(["0 0 0 0 0"], run=missing_browser)
check("exit failure other than FlowError names type and message",
      code == 1 and "EXIT FAIL (Redis after MCP workflow: KeyError 'PLAYWRIGHT_BROWSERS_PATH')" in out, out)
sys.exit(1 if failed else 0)
PY

exit_block_test() (
    local dir=$tmp/exit-block
    mkdir -p "$dir/agent"
    printf '%s\n' 'import sys' 'print("PASS 1 planted", flush=True)' \
        'sys.exit("EXIT FAIL (planted: browser did not confirm edit; human.mjs error above)")' > "$dir/agent/exit_flow.py"
    agent=$dir/agent work=$dir base=http://localhost:8488 project=p COMPAT_PASSWORD=x
    die() { printf 'error: %s\n' "$*" >&2; return 1; }
    eval "$(sed -n '/^        EXIT_PASSWORD=\$COMPAT_PASSWORD/,/die "exit test failed/p' "$root/hercules/compat/compat.sh")" 2>/dev/null &&
        return 1
    [[ $(<"$dir/exit.txt") == $'PASS 1 planted\nEXIT FAIL (planted: browser did not confirm edit; human.mjs error above)' ]]
)
if exit_block_test; then pass "a planted exit failure lands in exit.txt with its message"; else fail "a planted exit failure lands in exit.txt with its message"; fi

compat_early_tools_test() (
    local farm=$tmp/no-node output tool
    mkdir -p "$farm"
    for tool in bash dirname git realpath; do ln -sf "$(command -v "$tool")" "$farm/$tool"; done
    if output=$(PATH=$farm bash "$root/hercules/compat/compat.sh" "$tmp/compat-no-node" hercules 2>&1); then return 1; fi
    [[ $output == "error: node and npm are required for the fixture exit test (hercules side); install Node 22 and rerun" &&
       ! -e $tmp/compat-no-node ]]
)
if compat_early_tools_test; then pass "compat without node or npm fails before copying"; else fail "compat without node or npm fails before copying"; fi

# Ruling 92 (1): SI-1 and AGENT comparisons are written and printed before the MCP workflow and exit test.
compat_order_test() {
    local file=$root/hercules/compat/compat.sh matrix agent_cmp mcp browser
    matrix=$(grep -n 'matrix.py" compare "$expected" "$work/matrix.txt" "$deltas" > ' "$file" | cut -d: -f1)
    agent_cmp=$(grep -n 'calls.py" compare ' "$file" | cut -d: -f1)
    mcp=$(grep -n 'mcp_flow.py' "$file" | cut -d: -f1)
    browser=$(grep -n 'setup_browser ' "$file" | cut -d: -f1)
    [[ $matrix =~ ^[0-9]+$ && $agent_cmp =~ ^[0-9]+$ && $mcp =~ ^[0-9]+$ && $browser =~ ^[0-9]+$ ]] &&
        ((matrix < mcp && agent_cmp < mcp && mcp < browser))
}
if compat_order_test; then pass "compat compares SI-1 and AGENT before the MCP workflow and exit test"; else fail "compat compares SI-1 and AGENT before the MCP workflow and exit test"; fi

# Ruling 92 (2): two concurrent cold installs share one locked, verified install.
browser_race_test() (
    local dir=$tmp/browser-race pin first
    mkdir -p "$dir/src/chromium"
    printf 'fake chromium\n' > "$dir/src/chromium/shell"
    source "$root/hercules/baseline/browser.sh"
    pin=$(browser_digest "$dir/src")
    # The same script with the pin of the fake browser, beside the real package files.
    mkdir -p "$dir/baseline" "$dir/checks"
    cp -- "$here/lane.sh" "$dir/checks/"
    cp -- "$root"/hercules/baseline/{package.json,package-lock.json} "$dir/baseline/"
    sed "s/browser_pin=[0-9a-f]*/browser_pin=$pin/" "$root/hercules/baseline/browser.sh" > "$dir/baseline/browser.sh"
    source "$dir/baseline/browser.sh"
    export XDG_CACHE_HOME=$dir/cache FAKE_SRC=$dir/src
    npm() { [[ $* == ci ]]; }
    npx() {
        # Install slowly so the second caller arrives while the first is installing.
        mkdir -p -- "$PLAYWRIGHT_BROWSERS_PATH/chromium"
        sleep 1
        cp -- "$FAKE_SRC/chromium/shell" "$PLAYWRIGHT_BROWSERS_PATH/chromium/shell"
    }
    ( setup_browser "$dir/a" "$root/hercules/agent/human.mjs" > "$dir/a.log" 2>&1 ) & first=$!
    sleep 0.3
    setup_browser "$dir/b" "$root/hercules/agent/human.mjs" > "$dir/b.log" 2>&1 || return 1
    wait "$first" || return 1
    [[ $(browser_digest "$dir/a/browsers") == "$pin" && $(browser_digest "$dir/b/browsers") == "$pin" ]] || return 1
    grep -q "waiting for the browser cache lock at $dir/cache/hercules-check/playwright-browsers.lock" "$dir/b.log" || return 1
    [[ -z $(find "$dir/cache/hercules-check" -maxdepth 1 -name 'playwright-browsers.tmp.*') ]] || return 1
    # A failed first install names the next step and leaves no cache behind.
    export XDG_CACHE_HOME=$dir/offline
    npx() { mkdir -p -- "$PLAYWRIGHT_BROWSERS_PATH/partial"; return 1; }
    setup_browser "$dir/c" "$root/hercules/agent/human.mjs" > "$dir/c.log" 2>&1 && return 1
    grep -q "error: could not install the pinned Chromium into $dir/offline/hercules-check/playwright-browsers; the first install needs network; see the npx output above" "$dir/c.log" &&
        [[ ! -e $dir/offline/hercules-check/playwright-browsers &&
           -z $(find "$dir/offline/hercules-check" -maxdepth 1 -name 'playwright-browsers.tmp.*') ]]
)
if browser_race_test; then pass "two concurrent cold browser installs both end with the verified browser"; else fail "two concurrent cold browser installs both end with the verified browser"; fi
browser_offline_test() (
    source "$root/hercules/baseline/browser.sh"
    local dir=$tmp/browser-offline
    export XDG_CACHE_HOME=$dir/cache
    mkdir -p "$dir"
    npm() { echo "npm $*" >> "$dir/calls"; }
    npx() { echo "npx $*" >> "$dir/calls"; return 1; }
    HERCULES_LANE=go setup_browser "$dir/go" > "$dir/go.log" 2>&1 && return 1
    grep -Fxq "error: missing pinned offline browser cache $dir/cache/hercules-go-check/playwright-browsers" "$dir/go.log" || return 1
    [[ $(<"$dir/calls") == 'npm ci --offline' ]] || return 1
    : > "$dir/calls"
    setup_browser "$dir/release" > "$dir/release.log" 2>&1 && return 1
    [[ $(<"$dir/calls") == $'npm ci\nnpx playwright-core install --only-shell chromium' ]]
)
if browser_offline_test; then pass "Go browser setup runs npm ci offline and release keeps the cold install"; else fail "Go browser setup runs npm ci offline and release keeps the cold install"; fi

if output=$(env -u EXIT_PASSWORD python3 -I "$exit_flow" http://localhost:8488 2>&1) ||
    [[ $output != *"EXIT_PASSWORD is required"* ]]; then
    fail "exit flow requires a password"
else
    pass "exit flow requires a password"
fi

browser_pin_test() (
    export XDG_CACHE_HOME=$tmp/altered-cache
    mkdir -p "$XDG_CACHE_HOME/hercules-check/playwright-browsers"
    printf 'altered\n' > "$XDG_CACHE_HOME/hercules-check/playwright-browsers/browser"
    # Let run.sh reach the pin check without touching Compose, ports or npm.
    git() {
        if [[ $* == *"status --porcelain"* ]]; then return 0; fi
        command git "$@"
    }
    docker() { [[ $* == "compose -p hercules-baseline down -v --remove-orphans" ]]; }
    ss() { return 0; }
    npm() { [[ $* == ci ]]; }
    export -f git docker ss npm
    local output
    if output=$(bash "$root/hercules/baseline/run.sh" "$tmp/altered-browser" 1 2>&1); then
        return 1
    fi
    [[ $output == *"error: Playwright browser checksum "* &&
       $output == *"the cached browser under $XDG_CACHE_HOME/hercules-check/playwright-browsers was altered or incomplete; remove $XDG_CACHE_HOME/hercules-check/playwright-browsers and rerun to reinstall the pinned browser"* ]]
)
if browser_pin_test; then pass "baseline refuses an altered browser cache"; else fail "baseline refuses an altered browser cache"; fi

matrix=$root/hercules/compat/matrix.py
printf 'R ATL.issues viewer 200 n=0\nR ATL.issues admin 200 n=5\n' > "$tmp/matrix-stock"
printf 'R ATL.issues viewer 200 n=12\nR ATL.issues admin 200 n=5\n' > "$tmp/matrix-changed"
printf '# legend comment\n\nR ATL.issues viewer 200 n=0 -> 200 n=12 # Test delta, ruling 54\nbeat some.task task=a enabled=true -> task=b enabled=true # Test, ruling 58\n' > "$tmp/matrix-deltas"
if output=$(python3 "$matrix" compare "$tmp/matrix-stock" "$tmp/matrix-changed" /dev/null) ||
    [[ $output != *'NEW R ATL.issues viewer 200 n=0 -> 200 n=12'* ]] ||
    [[ $output != *'NEW: fix the regression or list it in deltas.txt with a ruling; UNUSED: remove the line from deltas.txt'* ]]; then
    fail "unlisted matrix change fails"
else
    pass "unlisted matrix change fails"
fi
if output=$(python3 "$matrix" compare "$tmp/matrix-stock" "$tmp/matrix-stock" "$tmp/matrix-deltas") ||
    [[ $output != *'UNUSED R ATL.issues viewer 200 n=0 -> 200 n=12'* ]] ||
    [[ $output != *'UNUSED: remove the line from deltas.txt'* ]]; then
    fail "unobserved matrix delta fails"
else
    pass "unobserved matrix delta fails"
fi
if output=$(python3 "$matrix" compare "$tmp/matrix-stock" "$tmp/matrix-changed" "$tmp/matrix-deltas") &&
    [[ $output == *'DELTA R ATL.issues viewer 200 n=0 -> 200 n=12'* && $output == *'SI-1 PASS'* ]]; then
    pass "observed listed matrix delta passes"
else
    fail "observed listed matrix delta passes"
fi
printf 'R ATL.issues viewer 200 n=0 -> n=12 # bad\n' > "$tmp/matrix-bad-delta"
if output=$(python3 "$matrix" compare "$tmp/matrix-stock" "$tmp/matrix-changed" "$tmp/matrix-bad-delta" 2>&1); then
    fail "malformed matrix delta names its line"
elif [[ $output != *'FAILED: matrix compare: matrix-bad-delta: line 1: expected'* ]]; then
    fail "malformed matrix delta names its line"
else
    pass "malformed matrix delta names its line"
fi
printf 'R ATL.issues viewer 200 n=0 -> 200 n=12 # \n' > "$tmp/matrix-empty-reason"
if output=$(python3 "$matrix" compare "$tmp/matrix-stock" "$tmp/matrix-changed" "$tmp/matrix-empty-reason" 2>&1); then
    fail "matrix delta empty reason refused"
elif [[ $output != *"FAILED: matrix compare: matrix-empty-reason: line 1: expected '<probe> <outcome> -> <outcome> # <Task>, ruling <n>'"* ]]; then
    fail "matrix delta empty reason refused"
else
    pass "matrix delta empty reason refused"
fi
printf 'R ATL.issues viewer 200 n=0\nR ATL.issues viewer 200 n=0\n' > "$tmp/matrix-dup"
if output=$(python3 "$matrix" compare "$tmp/matrix-stock" "$tmp/matrix-dup" /dev/null 2>&1); then
    fail "duplicate matrix line names file and line"
elif [[ $output != *'FAILED: matrix compare: matrix-dup: line 2: invalid or duplicate matrix line'* ]]; then
    fail "duplicate matrix line names file and line"
else
    pass "duplicate matrix line names file and line"
fi
printf 'R ATL.issues viewer 200 n=0\nbad matrix line\n' > "$tmp/matrix-invalid"
if output=$(python3 "$matrix" compare "$tmp/matrix-stock" "$tmp/matrix-invalid" /dev/null 2>&1); then
    fail "invalid matrix line names file and line"
elif [[ $output != *'FAILED: matrix compare: matrix-invalid: line 2: invalid or duplicate matrix line'* ]]; then
    fail "invalid matrix line names file and line"
else
    pass "invalid matrix line names file and line"
fi
printf 'R ATL.issues viewer 200 n=0\nW ATL.issue.archive admin not-created\nR ATL.public.comments anon 200 n=0\nW ATL.page.embed owner 200 stripped\nR ATL.page-private owner absent\n' > "$tmp/matrix-outcomes-stock"
printf 'R ATL.issues viewer failed\nW ATL.issue.archive admin not-created\nR ATL.public.comments anon 200 n=1\nW ATL.page.embed owner 200 kept\nR ATL.page-private owner absent\n' > "$tmp/matrix-outcomes-actual"
if output=$(python3 "$matrix" compare "$tmp/matrix-outcomes-stock" "$tmp/matrix-outcomes-actual" /dev/null); then
    fail "new matrix outcome words parse"
elif [[ $output != *'NEW R ATL.issues viewer 200 n=0 -> failed'* ]] ||
    [[ $output != *'NEW W ATL.page.embed owner 200 stripped -> 200 kept'* ]]; then
    fail "new matrix outcome words parse"
else
    pass "new matrix outcome words parse"
fi
if grep -q ' not-created$' "$root/hercules/compat/expected-w2.txt" &&
    ! grep -q ' uncreated$' "$root/hercules/compat/expected-w2.txt"; then
    pass "denied prerequisite recorded as not-created"
else
    fail "denied prerequisite recorded as not-created"
fi
if grep -q '^R north\.analytics ' "$root/hercules/compat/expected-w2.txt" &&
    grep -q '^R south\.analytic-view ' "$root/hercules/compat/expected-w2.txt" &&
    grep -q '^R ATL\.public\.board anon ' "$root/hercules/compat/expected-w2.txt" &&
    grep -q '^R ATL\.public\.issues anon ' "$root/hercules/compat/expected-w2.txt"; then
    pass "oracle covers analytics and public board"
else
    fail "oracle covers analytics and public board"
fi
if output=$(python3 - "$matrix" <<'PY'
import importlib.util
import sys
spec = importlib.util.spec_from_file_location("matrix", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
try:
    module.require_target("BOR", "page", None)
except module.MissingTarget as error:
    assert str(error) == "missing seeded target BOR.page; reseed the fixture", error
else:
    raise SystemExit("missing target accepted")
try:
    module.target(True, "BOR", "page", None)
except module.MissingTarget:
    pass
else:
    raise SystemExit("fixture missing target accepted")
assert module.target(False, "BOR", "page", None) is None
assert module.target(True, "BOR", "page", "id1") == "id1"
assert module.target(False, "BOR", "page", "id1") == "id1"
print("missing seeded target refused; installation mode records absent")
PY
); then
    pass "missing seeded target fails"
else
    fail "missing seeded target fails"
fi

# Parity: digest defaults, detail option, and listed beat deltas.
parity=$root/hercules/existing/parity.py
if output=$(python3 - "$parity" <<'PY'
import importlib.util
import sys
spec = importlib.util.spec_from_file_location("parity", sys.argv[1])
module = importlib.util.module_from_spec(spec)
sys.path.insert(0, str(__import__("pathlib").Path(sys.argv[1]).parent))
spec.loader.exec_module(module)
raw_ids = "issues 123e4567-e89b-12d3-a456-426614174000\nauth_permission 1"
digested = module.digest_ids(raw_ids)
assert "123e4567" not in digested and "issues h:" in digested, digested
raw_perms = "\n".join([
    "wsm 40b9e378-980e-4b9a-9c08-b4362c979d47 153fe767-4c76-4371-816a-a31909b7b557 15 true true",
    "inv 40b9e378-980e-4b9a-9c08-b4362c979d47 owner@hercules.test 15 " + "a" * 32,
    "hook 123e4567-e89b-12d3-a456-426614174000 https://hooks.example.test/secret " + "b" * 32,
    "asset 123e4567-e89b-12d3-a456-426614174000 47050bc3-a5c4-4c1c-ae94-db75a74f31e4-spec.pdf true true",
])
hidden = module.digest_perms(raw_perms)
for secret in ("40b9e378", "owner@hercules.test", "https://", "hooks.example.test", "a" * 32, "47050bc3", "spec.pdf"):
    assert secret not in hidden, (secret, hidden)
assert "wsm h:" in hidden and "inv h:" in hidden
print("parity digests hide identifiers")
PY
); then
    pass "parity digests hide identifiers"
else
    fail "parity digests hide identifiers"
fi
grep -q 'checkpoint --detail' "$root/hercules/existing/roundtrip.sh" && pass "roundtrip keeps detail mode" || fail "roundtrip keeps detail mode"
parity_tmp=$tmp/parity
mkdir -p "$parity_tmp/a" "$parity_tmp/b"
for name in schema ledger ledger-applied ids fk objects perms counts live links instance page_versions; do : > "$parity_tmp/a/$name.txt"; : > "$parity_tmp/b/$name.txt"; done
printf 'beat test.task task=a enabled=true\n' > "$parity_tmp/a/beat.txt"
printf 'beat test.task task=b enabled=true\n' > "$parity_tmp/b/beat.txt"
printf 'fk sample_table sample_fk 0\n' > "$parity_tmp/a/fk.txt"
printf 'fk sample_table sample_fk 0\n' > "$parity_tmp/b/fk.txt"
printf 'beat test.task task=a enabled=true -> task=b enabled=true # Test, ruling 58\n' > "$parity_tmp/beat-delta"
printf '# legend\nbeat test.task task=a enabled=true\n' > "$parity_tmp/beat-delta-bad"
printf 'R ATL.issues viewer 200 n=0 -> 200 n=12 # Test, ruling 54\n' > "$parity_tmp/matrix-only-delta"
printf 'beat test.task task=a enabled=true -> task=b enabled=true\n' > "$parity_tmp/beat-delta-no-comment"
if output=$(python3 "$parity" compare "$parity_tmp/a" "$parity_tmp/b") ||
    [[ $output != *'FAIL beat: schedule definitions changed'* ]]; then
    fail "parity unlisted beat change fails"
else
    pass "parity unlisted beat change fails"
fi
if output=$(python3 "$parity" compare --deltas "$parity_tmp/beat-delta" "$parity_tmp/a" "$parity_tmp/b") &&
    [[ $output == *'DELTA beat test.task'* && $output == *'ok beat:'* ]]; then
    pass "parity listed beat delta accepted"
else
    fail "parity listed beat delta accepted"
fi
if output=$(python3 "$parity" compare --deltas "$parity_tmp/beat-delta" "$parity_tmp/a" "$parity_tmp/a") ||
    [[ $output != *'UNUSED beat test.task'* ]] || [[ $output != *'FAIL beat:'* ]]; then
    fail "parity unused beat delta rejected"
else
    pass "parity unused beat delta rejected"
fi
if output=$(python3 "$parity" compare --deltas "$parity_tmp/beat-delta-bad" "$parity_tmp/a" "$parity_tmp/b" 2>&1) ||
    [[ $output != *"expected 'beat <name> <old definition> -> <new definition> # <Task>, ruling <n>'"* ]]; then
    fail "parity malformed beat delta named"
else
    pass "parity malformed beat delta named"
fi
if output=$(python3 "$parity" compare --deltas "$parity_tmp/beat-delta-no-comment" "$parity_tmp/a" "$parity_tmp/b" 2>&1) ||
    [[ $output != *"expected 'beat <name> <old definition> -> <new definition> # <Task>, ruling <n>'"* ]]; then
    fail "parity beat delta without comment refused"
else
    pass "parity beat delta without comment refused"
fi
if output=$(python3 "$parity" compare --deltas "$parity_tmp/matrix-only-delta" "$parity_tmp/a" "$parity_tmp/a") &&
    [[ $output == *'ok beat:'* ]]; then
    pass "parity skips matrix delta lines"
else
    fail "parity skips matrix delta lines"
fi
parity_pair() {
    local d=$1 name
    mkdir -p "$d/a" "$d/b"
    for name in schema ledger ledger-applied ids fk objects perms counts live links instance page_versions; do
        : > "$d/a/$name.txt"
        : > "$d/b/$name.txt"
    done
    printf 'fk sample_table sample_fk 0\n' > "$d/a/fk.txt"
    printf 'fk sample_table sample_fk 0\n' > "$d/b/fk.txt"
    printf 'beat test.task task=a enabled=true\n' > "$d/a/beat.txt"
    printf 'beat test.task task=b enabled=true\n' > "$d/b/beat.txt"
}
for name in schema ledger ledger-applied; do
    parity_pair "$parity_tmp/fail-$name"
    echo changed >> "$parity_tmp/fail-$name/b/$name.txt"
    if output=$(python3 "$parity" compare "$parity_tmp/fail-$name/a" "$parity_tmp/fail-$name/b") ||
        [[ $output != *"FAIL $name:"* ]]; then
        fail "parity fails on changed $name"
    else
        pass "parity fails on changed $name"
    fi
done
parity_pair "$parity_tmp/fail-ids"
printf 'issues id1\nissues id2\n' > "$parity_tmp/fail-ids/a/ids.txt"
printf 'issues id1\n' > "$parity_tmp/fail-ids/b/ids.txt"
if output=$(python3 "$parity" compare "$parity_tmp/fail-ids/a" "$parity_tmp/fail-ids/b"); then
    fail "parity fails on lost IDs"
elif [[ $output != *'FAIL identity:'* ]]; then
    fail "parity fails on lost IDs"
else
    pass "parity fails on lost IDs"
fi
parity_pair "$parity_tmp/fail-fk"
printf 'fk sample_table sample_fk 1\n' > "$parity_tmp/fail-fk/b/fk.txt"
if output=$(python3 "$parity" compare "$parity_tmp/fail-fk/a" "$parity_tmp/fail-fk/b"); then
    fail "parity fails on orphan foreign keys"
elif [[ $output != *'FAIL fk closure:'* ]]; then
    fail "parity fails on orphan foreign keys"
else
    pass "parity fails on orphan foreign keys"
fi
parity_pair "$parity_tmp/fail-objects"
printf 'object key1 hash1\n' > "$parity_tmp/fail-objects/a/objects.txt"
if output=$(python3 "$parity" compare "$parity_tmp/fail-objects/a" "$parity_tmp/fail-objects/b"); then
    fail "parity fails on missing object"
elif [[ $output != *'FAIL objects:'* ]]; then
    fail "parity fails on missing object"
else
    pass "parity fails on missing object"
fi
printf 'beat test.task task=a enabled=true -> task=wrong enabled=true # Test, ruling 58\n' > "$parity_tmp/beat-new-wrong"
if output=$(python3 "$parity" compare --deltas "$parity_tmp/beat-new-wrong" "$parity_tmp/a" "$parity_tmp/b") ||
    [[ $output != *'FAIL beat: schedule definitions changed'* ]] || [[ $output == *'DELTA beat test.task'* ]]; then
    fail "parity listed beat delta checks new definition"
else
    pass "parity listed beat delta checks new definition"
fi
printf 'beat test.task task=wrong enabled=true -> task=b enabled=true # Test, ruling 58\n' > "$parity_tmp/beat-old-wrong"
if output=$(python3 "$parity" compare --deltas "$parity_tmp/beat-old-wrong" "$parity_tmp/a" "$parity_tmp/b") ||
    [[ $output != *'FAIL beat: schedule definitions changed'* ]] || [[ $output == *'DELTA beat test.task'* ]]; then
    fail "parity listed beat delta checks old definition"
else
    pass "parity listed beat delta checks old definition"
fi
parity_pair "$parity_tmp/beat-keep"
printf 'beat keep.task task=k enabled=true\nbeat test.task task=a enabled=true\n' > "$parity_tmp/beat-keep/a/beat.txt"
printf 'beat keep.task task=k enabled=true\nbeat test.task task=b enabled=true\n' > "$parity_tmp/beat-keep/b/beat.txt"
if output=$(python3 "$parity" compare --deltas "$parity_tmp/beat-delta" "$parity_tmp/beat-keep/a" "$parity_tmp/beat-keep/b") &&
    [[ $output == *'DELTA beat test.task'* && $output == *'ok beat: 2 schedule definitions, 1 listed deltas'* ]]; then
    pass "parity accepts unchanged beat definition beside a listed delta"
else
    fail "parity accepts unchanged beat definition beside a listed delta"
fi
parity_equal=$parity_tmp/equal
mkdir -p "$parity_equal/base"
for name in schema ledger ledger-applied beat ids fk objects perms counts live links instance page_versions; do
    printf '%s one two\n' "$name" > "$parity_equal/base/$name.txt"
done
cp -a "$parity_equal/base" "$parity_equal/same"
if output=$(python3 "$parity" equal "$parity_equal/base" "$parity_equal/same") &&
    [[ $output == *'PASS: checkpoint facts identical'* ]]; then
    pass "parity equal accepts identical checkpoints"
else
    fail "parity equal accepts identical checkpoints"
fi
for name in schema ledger ledger-applied beat ids fk objects perms counts live links instance page_versions; do
    rm -rf "$parity_equal/mod"
    cp -a "$parity_equal/base" "$parity_equal/mod"
    printf 'three\n' >> "$parity_equal/mod/$name.txt"
    if output=$(python3 "$parity" equal "$parity_equal/base" "$parity_equal/mod") ||
        [[ $output != *"FAIL equal $name:"* ]] || [[ $output != *"FAIL: checkpoint facts differ: $name"* ]]; then
        fail "parity equal fails on $name difference"
    else
        pass "parity equal fails on $name difference"
    fi
done
# Parity: page_version rows removed by stock cleanup are reported separately; other losses still fail.
parity_pair "$parity_tmp/page-pruned"
printf 'beat test.task task=a enabled=true\n' > "$parity_tmp/page-pruned/b/beat.txt"
for minute in $(seq 1 25); do
    stamp=$(printf '2026010100%02d00' "$minute")
    printf 'page_versions v%02d\n' "$minute" >> "$parity_tmp/page-pruned/a/ids.txt"
    printf 'pv page1 %s v%02d\n' "$stamp" "$minute" >> "$parity_tmp/page-pruned/a/page_versions.txt"
done
printf 'issues keep\n' >> "$parity_tmp/page-pruned/a/ids.txt"
printf 'issues keep\n' >> "$parity_tmp/page-pruned/b/ids.txt"
for minute in $(seq 6 25); do
    stamp=$(printf '2026010100%02d00' "$minute")
    printf 'page_versions v%02d\n' "$minute" >> "$parity_tmp/page-pruned/b/ids.txt"
    printf 'pv page1 %s v%02d\n' "$stamp" "$minute" >> "$parity_tmp/page-pruned/b/page_versions.txt"
done
if output=$(python3 "$parity" compare "$parity_tmp/page-pruned/a" "$parity_tmp/page-pruned/b") &&
    [[ $output == *'page_version rows removed by stock cleanup: 5 (expected, not an identity loss)'* &&
       $output == *'ok identity:'* && $output == *'PASS: schema and ledger unchanged'* ]]; then
    pass "parity reports stock-pruned page versions without an identity loss"
else
    fail "parity reports stock-pruned page versions without an identity loss"
fi
parity_pair "$parity_tmp/page-newest-lost"
cp -a "$parity_tmp/page-pruned/a/." "$parity_tmp/page-newest-lost/a/"
cp -a "$parity_tmp/page-pruned/a/." "$parity_tmp/page-newest-lost/b/"
sed -i '/page_versions v25$/d; /pv page1 .* v25$/d; /page_versions v02$/d; /pv page1 .* v02$/d' "$parity_tmp/page-newest-lost/b/ids.txt" "$parity_tmp/page-newest-lost/b/page_versions.txt"
if output=$(python3 "$parity" compare "$parity_tmp/page-newest-lost/a" "$parity_tmp/page-newest-lost/b") ||
    [[ $output != *'FAIL identity:'* ]]; then
    fail "parity fails on a newer page version lost below the keep window"
else
    pass "parity fails on a newer page version lost below the keep window"
fi
parity_pair "$parity_tmp/page-short-lost"
printf 'beat test.task task=a enabled=true\n' > "$parity_tmp/page-short-lost/b/beat.txt"
for minute in $(seq 1 5); do
    stamp=$(printf '2026010100%02d00' "$minute")
    printf 'page_versions v%02d\n' "$minute" >> "$parity_tmp/page-short-lost/a/ids.txt"
    printf 'pv page1 %s v%02d\n' "$stamp" "$minute" >> "$parity_tmp/page-short-lost/a/page_versions.txt"
done
for minute in $(seq 2 5); do
    stamp=$(printf '2026010100%02d00' "$minute")
    printf 'page_versions v%02d\n' "$minute" >> "$parity_tmp/page-short-lost/b/ids.txt"
    printf 'pv page1 %s v%02d\n' "$stamp" "$minute" >> "$parity_tmp/page-short-lost/b/page_versions.txt"
done
if output=$(python3 "$parity" compare "$parity_tmp/page-short-lost/a" "$parity_tmp/page-short-lost/b") ||
    [[ $output != *'FAIL identity:'* ]]; then
    fail "parity fails on a page version lost below 20 survivors"
else
    pass "parity fails on a page version lost below 20 survivors"
fi

if python3 - "$root/hercules/existing/preflight.py" "$tmp/preflight" <<'PY'
import contextlib
import importlib.util
import io
import subprocess
import sys
import types
from pathlib import Path

PATH, SCRATCH = sys.argv[1], Path(sys.argv[2])
SCRATCH.mkdir(parents=True, exist_ok=True)
failures = 0


def check(name, condition, output=""):
    global failures
    print(f"{'PASS' if condition else 'FAIL'} {name}")
    if not condition:
        failures += 1
        if output:
            print("\n".join(str(output).splitlines()[:15]))


def load():
    spec = importlib.util.spec_from_file_location("preflight_unit", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


expected = SCRATCH / "expected.txt"
expected.write_text("migration app 0001\nmigration app 0002\npostgres 15\n"
                    "instance 1.5.3 PLANE_COMMUNITY\nschema deadbeef\nbucket uploads\n")
env_ok = SCRATCH / "plane.env"
env_ok.write_text("SECRET_KEY=real1\nLIVE_SERVER_SECRET_KEY=real2\n"
                  "AWS_ACCESS_KEY_ID=real3\nAWS_SECRET_ACCESS_KEY=real4\n")


def scenario(**over):
    module = load()
    envfile = Path(over.get("envfile", str(env_ok)))
    ledger = over.get("ledger", "app 0001\napp 0002")
    schema = over.get("schema", ("deadbeef", 2))
    pg_major = over.get("pg", "150007")
    instance = over.get("instance", "1.5.3 PLANE_COMMUNITY")
    running = over.get("running", [])
    image_migrations = over.get("image_migrations")
    connections = over.get("connections", "0")
    bucket_rc = over.get("bucket_rc", 0)
    bucket_out = over.get("bucket_out", "/export/uploads/x:\nxl.meta\n")
    assets = over.get("assets", "")
    minio_count = over.get("minio_count", 1)
    module.container = lambda project, service: "db"
    module.read_only = lambda db: None
    module.environment_file = lambda db: envfile

    def cids(project, service):
        if service == "plane-db":
            return ["db"]
        if service == "plane-minio":
            return ["minio"] * minio_count
        return ["c1"] if service in running else []

    module.container_ids = cids

    def query(db, sql):
        if "pg_stat_activity" in sql:
            return connections
        if "server_version_num" in sql:
            return pg_major
        if "current_version" in sql:
            return instance
        if "django_migrations" in sql:
            return ledger
        if "SELECT asset" in sql:
            return assets
        return "x"

    module.query = query
    module.schema_fingerprint = lambda db: schema
    orig_run, orig_co = subprocess.run, subprocess.check_output

    def fake_run(cmd, **kw):
        return types.SimpleNamespace(returncode=bucket_rc, stdout=bucket_out, stderr="")

    def fake_co(cmd, **kw):
        return image_migrations if image_migrations is not None else "app 0001\napp 0002\n"

    subprocess.run, subprocess.check_output = fake_run, fake_co
    try:
        image = "img" if image_migrations is not None else None
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            rc = module.preflight("proj", str(expected), image)
        return rc, buffer.getvalue()
    finally:
        subprocess.run, subprocess.check_output = orig_run, orig_co


def expect_refused(name, check_name, **over):
    rc, out = scenario(**over)
    check(f"preflight refuses {name}", rc == 2 and f"REFUSED {check_name}:" in out and "REFUSED:" in out, out)


rc, out = scenario()
check("preflight passes compatible target", rc == 0 and "PASS: compatible" in out, out)
expect_refused("image migrations", "image", image_migrations="app 0001\n")
bad_env = SCRATCH / "bad.env"
bad_env.write_text("SECRET_KEY=change-this-key-on-deployment\nLIVE_SERVER_SECRET_KEY=real2\n"
                   "AWS_ACCESS_KEY_ID=real3\nAWS_SECRET_ACCESS_KEY=real4\n")
expect_refused("missing or default secrets", "secrets", envfile=str(bad_env))
expect_refused("running writer", "writers", running=["api"])
expect_refused("other connection", "connections", connections="1")
expect_refused("Postgres major", "postgres", pg="160000")
expect_refused("instance version", "instance", instance="1.5.2 PLANE_COMMUNITY")
expect_refused("missing migration", "migrations", ledger="app 0001")
expect_refused("extra migration", "migrations", ledger="app 0001\napp 0002\napp 0003")
expect_refused("schema mismatch", "schema", schema=("bad", 2))
expect_refused("missing bucket", "bucket", bucket_rc=1)
expect_refused("missing MinIO container", "bucket", minio_count=0)
expect_refused("missing object", "objects", assets="missing-key")

module = load()
vals = {"SECRET_KEY": "change-this-key-on-deployment", "LIVE_SERVER_SECRET_KEY": "r2",
        "AWS_ACCESS_KEY_ID": "r3", "AWS_SECRET_ACCESS_KEY": "r4"}
check("bad_secrets catches default required secret", "SECRET_KEY" in module.bad_secrets(vals))
vals["SECRET_KEY"] = "r1"
vals["MINIO_ROOT_USER"] = "access-key"
check("bad_secrets catches default MinIO secret", "MINIO_ROOT_USER" in module.bad_secrets(vals))
check("bad_secrets catches missing secret",
      "SECRET_KEY" in module.bad_secrets({k: v for k, v in vals.items() if k != "SECRET_KEY"}))
orig_psql = module.psql
try:
    module.psql = lambda db, sql: types.SimpleNamespace(returncode=0, stderr="")
    try:
        module.read_only("db")
        check("read_only refuses writable database", False, "accepted")
    except ValueError:
        check("read_only refuses writable database", True)
    module.psql = lambda db, sql: types.SimpleNamespace(returncode=1, stderr="cannot execute UPDATE in a read-only transaction")
    try:
        module.read_only("db")
        check("read_only accepts refused probe", True)
    except ValueError as error:
        check("read_only accepts refused probe", False, error)
finally:
    module.psql = orig_psql
module = load()
module.container_ids = lambda project, service: []
try:
    module.container("proj", "plane-db")
    check("container error gives next command", False, "accepted")
except ValueError as error:
    check("container error gives next command", "docker compose -p proj ps" in str(error), error)
sys.exit(1 if failures else 0)
PY
then :; else result=1; fi

env_tmp=$tmp/env
mkdir -p "$env_tmp"
cat > "$env_tmp/template.env" <<'EOF'
APP_RELEASE=
WEB_URL=
CORS_ALLOWED_ORIGINS=
LISTEN_HTTP_PORT=
LISTEN_HTTPS_PORT=
WEBHOOK_ALLOWED_HOSTS=
AUTHENTICATION_RATE_LIMIT=10/minute
SECRET_KEY=change-this-key-on-deployment
EOF
env_run() {
    local out=$1
    shift
    env SECRET_KEY=sk LIVE_SERVER_SECRET_KEY=lsk AWS_ACCESS_KEY_ID=ak AWS_SECRET_ACCESS_KEY=ask \
        POSTGRES_PASSWORD=pg RABBITMQ_PASSWORD=mq \
        python3 -I "$root/hercules/baseline/env.py" v1.5.3 http://localhost:8288 "$env_tmp/template.env" "$out" "$@"
}
if env_run "$env_tmp/out.env" LISTEN_HTTP_PORT=8288 LISTEN_HTTPS_PORT=8643 \
        WEBHOOK_ALLOWED_HOSTS=hooks.hercules.test AUTHENTICATION_RATE_LIMIT=100/minute &&
    grep -qx 'WEBHOOK_ALLOWED_HOSTS=hooks.hercules.test' "$env_tmp/out.env" &&
    grep -qx 'AUTHENTICATION_RATE_LIMIT=100/minute' "$env_tmp/out.env"; then
    pass "env.py accepts fixture-only overrides"
else
    fail "env.py accepts fixture-only overrides"
fi
if output=$(env_run "$env_tmp/bad.env" EMAIL_HOST=example.com 2>&1); then
    fail "env.py refuses unsupported override"
elif [[ $output != *'error: unsupported non-secret override: EMAIL_HOST'* ]]; then
    fail "env.py refuses unsupported override"
else
    pass "env.py refuses unsupported override"
fi

rw_tmp=$tmp/readwrites
mkdir -p "$rw_tmp"
: > "$rw_tmp/empty-worker.log"
awk '/^read_start_writes\(\) \{/{capture=1} capture{print} capture && /^\}$/{exit}' \
    "$root/hercules/existing/roundtrip.sh" > "$rw_tmp/fn.sh"
printf '10.0.0.2 beat-worker\n10.0.0.3 worker\n10.0.0.4 api\n' > "$rw_tmp/ips.txt"
rw_case() {
    local name=$1 logfile=$2 worker_log=${3:-$rw_tmp/empty-worker.log}
    (
        cd "$rw_tmp" || exit 1
        since=start db=dbid
        docker() { cat "$logfile"; }
        source "$rw_tmp/fn.sh"
        read_start_writes "$rw_tmp/ips.txt" "$worker_log"
    ) > "$rw_tmp/$name.out" 2>&1
}
cat > "$rw_tmp/allowed.log" <<'EOF'
2026-01-01 00:00:00.000 UTC 10.0.0.2 LOG:  statement: UPDATE "django_celery_beat_periodictask" SET enabled = true
2026-01-01 00:00:00.300 UTC 10.0.0.3 LOG:  statement: INSERT INTO "webhook_logs" (id) VALUES (1)
2026-01-01 00:00:00.000 UTC 10.0.0.4 LOG:  statement: BEGIN
2026-01-01 00:00:00.000 UTC [local] LOG:  statement: UPDATE instances SET instance_name = instance_name WHERE false
2026-01-01 00:00:00.000 UTC 10.0.0.4 LOG:  statement: COMMIT
EOF
cat > "$rw_tmp/allowed-worker.log" <<'EOF'
[2026-01-01 00:00:00,100: INFO/MainProcess] Task plane.bgtasks.webhook_task.webhook_activity[abc] received
[2026-01-01 00:00:00,500: INFO/MainProcess] Task plane.bgtasks.webhook_task.webhook_activity[abc] succeeded in 0.4s: None
EOF
if rw_case allowed "$rw_tmp/allowed.log" "$rw_tmp/allowed-worker.log" &&
    grep -q 'beat-worker UPDATE django_celery_beat_periodictask 1' "$rw_tmp/allowed.out" &&
    grep -q 'worker-task plane.bgtasks.webhook_task.webhook_activity INSERT INTO webhook_logs 1' "$rw_tmp/allowed.out" &&
    grep -q '^worker 0 writes$' "$rw_tmp/allowed.out"; then
    pass "startup write audit accepts beat schedules, attributed worker tasks and the read-only probe"
else
    fail "startup write audit accepts beat schedules, attributed worker tasks and the read-only probe"
fi
cat > "$rw_tmp/beat-task.log" <<'EOF'
2026-01-01 00:00:00.000 UTC 10.0.0.2 LOG:  statement: UPDATE "django_celery_beat_periodictask" SET enabled = true
2026-01-01 00:00:00.300 UTC 10.0.0.3 LOG:  statement: UPDATE "intake_issues" SET status = 0 WHERE status = -1
EOF
cat > "$rw_tmp/beat-task-worker.log" <<'EOF'
worker-1  | [2026-01-01 00:00:00,200: INFO/MainProcess] Task plane.bgtasks.issue_automation_task.unsnooze_expired_intake_issues[def] received
worker-1  | {"levelname": "INFO", "asctime": "2026-01-01 00:00:00,200", "message": "Task plane.bgtasks.issue_automation_task.unsnooze_expired_intake_issues[def] received"}
worker-1  | [2026-01-01 00:00:00,500: INFO/MainProcess] Task plane.bgtasks.issue_automation_task.unsnooze_expired_intake_issues[def] succeeded in 0.3s: 0
EOF
if rw_case beat-task "$rw_tmp/beat-task.log" "$rw_tmp/beat-task-worker.log" &&
    grep -q 'worker-task plane.bgtasks.issue_automation_task.unsnooze_expired_intake_issues UPDATE intake_issues 1' "$rw_tmp/beat-task.out" &&
    grep -q '^worker 0 writes$' "$rw_tmp/beat-task.out"; then
    pass "startup write audit attributes beat-scheduled worker task writes by name"
else
    fail "startup write audit attributes beat-scheduled worker task writes by name"
fi
cat > "$rw_tmp/unattributed.log" <<'EOF'
2026-01-01 00:00:00.000 UTC 10.0.0.2 LOG:  statement: UPDATE "django_celery_beat_periodictask" SET enabled = true
2026-01-01 00:00:00.300 UTC 10.0.0.3 LOG:  statement: UPDATE "intake_issues" SET status = 0 WHERE status = -1
EOF
if rw_case unattributed "$rw_tmp/unattributed.log"; then
    fail "startup write audit rejects an unattributed worker write"
elif [[ $(cat "$rw_tmp/unattributed.out") != *'FAIL: unexpected startup write from worker during the audit window: UPDATE intake_issues'* ]]; then
    fail "startup write audit rejects an unattributed worker write"
else
    pass "startup write audit rejects an unattributed worker write"
fi
cat > "$rw_tmp/bad-write.log" <<'EOF'
2026-01-01 00:00:00.000 UTC 10.0.0.2 LOG:  statement: UPDATE "django_celery_beat_periodictask" SET enabled = true
2026-01-01 00:00:00.000 UTC 10.0.0.4 LOG:  statement: UPDATE "users" SET is_active = is_active WHERE false
EOF
if rw_case bad-write "$rw_tmp/bad-write.log"; then
    fail "startup write audit rejects an api write"
elif [[ $(cat "$rw_tmp/bad-write.out") != *'FAIL: unexpected startup write from api during the audit window: UPDATE users'* ]]; then
    fail "startup write audit rejects an api write"
else
    pass "startup write audit rejects an api write"
fi
cat > "$rw_tmp/bad-statement.log" <<'EOF'
2026-01-01 00:00:00.000 UTC 10.0.0.2 LOG:  statement: UPDATE "django_celery_beat_periodictask" SET enabled = true
2026-01-01 00:00:00.000 UTC 10.0.0.4 LOG:  statement: CREATE INDEX x ON issues(name)
EOF
if rw_case bad-statement "$rw_tmp/bad-statement.log"; then
    fail "startup write audit rejects other statements"
elif [[ $(cat "$rw_tmp/bad-statement.out") != *'FAIL: unexpected logged statement from api during the audit window'* ]]; then
    fail "startup write audit rejects other statements"
else
    pass "startup write audit rejects other statements"
fi
cat > "$rw_tmp/no-beat.log" <<'EOF'
2026-01-01 00:00:00.300 UTC 10.0.0.3 LOG:  statement: INSERT INTO "webhook_logs" (id) VALUES (1)
EOF
if rw_case no-beat "$rw_tmp/no-beat.log" "$rw_tmp/allowed-worker.log"; then
    fail "startup write audit requires beat schedule updates"
elif [[ $(cat "$rw_tmp/no-beat.out") != *'FAIL: no beat-worker schedule updates seen during the audit window'* ]]; then
    fail "startup write audit requires beat schedule updates"
else
    pass "startup write audit requires beat schedule updates"
fi

# Provenance: pinned stock images, fixture manifest and matrix hash.
prov_tmp=$tmp/provenance
mkdir -p "$prov_tmp"
cat > "$prov_tmp/pin.yml" <<'YAML'
x-block: &block
  extra_hosts:
    - "vendor:127.0.0.1"
services:
  web: {<<: *block, image: "makeplane/web@sha256:aaa"}
  api: {<<: *block, image: "makeplane/api@sha256:bbb"}
YAML
printf 'api makeplane/api@sha256:bbb\nweb makeplane/web@sha256:aaa\n' > "$prov_tmp/images.txt"
if ( source "$root/hercules/compat/provenance.sh"; die() { printf 'error: %s\n' "$*" >&2; exit 1; }
    write_provenance "$prov_tmp/pin.yml" "$prov_tmp/images.txt" "$prov_tmp/expected-w2.provenance" "manifest123" "matrix456" "agent789" ) &&
    printf '%s\n' '# Copyright (c) 2026 the Hercules contributors' '# SPDX-License-Identifier: AGPL-3.0-only' \
        '# Stock Plane v1.5.3 oracle provenance for hercules/compat/expected-w2.txt, recorded by' \
        | cmp - <(head -4 "$prov_tmp/expected-w2.provenance" | head -3) &&
    grep -q '^image api makeplane/api@sha256:bbb$' "$prov_tmp/expected-w2.provenance" &&
    grep -q '^fixture_manifest manifest123$' "$prov_tmp/expected-w2.provenance" &&
    grep -q '^matrix matrix456$' "$prov_tmp/expected-w2.provenance" &&
    grep -q '^agent agent789$' "$prov_tmp/expected-w2.provenance" &&
    grep -q 'failed lookups' "$prov_tmp/expected-w2.provenance"; then
    pass "provenance writes legend and pins"
else
    fail "provenance writes legend and pins"
fi
prov_check() {
    ( source "$root/hercules/compat/provenance.sh"; die() { printf 'error: %s\n' "$*" >&2; exit 1; }
      source "$here/lane.sh"
      source <(sed -n '/^oracle_recovery=/,/^)/p' "$root/hercules/compat/compat.sh")
      check_fixture_provenance "$prov_tmp/pin.yml" "$1" "$2" "$3" "${4:-agent789}" )
}
if prov_check "$prov_tmp/expected-w2.provenance" manifest123 matrix456; then
    pass "provenance matching passes"
else
    fail "provenance matching passes"
fi
sed 's/api@sha256:bbb/api@sha256:ccc/' "$prov_tmp/expected-w2.provenance" > "$prov_tmp/bad-images"
if output=$(prov_check "$prov_tmp/bad-images" manifest123 matrix456 2>&1) ||
    [[ $output != *'expected-w2.provenance does not match pinned stock images; only after a deliberate recorder change re-record: bash hercules/compat/compat.sh WORK plane --record'* ]]; then
    fail "provenance image mismatch refused"
else
    pass "provenance image mismatch refused"
fi
if output=$(prov_check "$prov_tmp/expected-w2.provenance" changed manifest456 2>&1) ||
    [[ $output != *'expected-w2.provenance does not match fixture manifest; only after a deliberate recorder change re-record: bash hercules/compat/compat.sh WORK plane --record'* ]]; then
    fail "provenance fixture mismatch refused"
else
    pass "provenance fixture mismatch refused"
fi
if output=$(prov_check "$prov_tmp/expected-w2.provenance" manifest123 changed 2>&1) ||
    [[ $output != *'expected-w2.provenance does not match matrix.py hash; only after a deliberate recorder change re-record: bash hercules/compat/compat.sh WORK plane --record'* ]]; then
    fail "provenance matrix mismatch refused"
else
    pass "provenance matrix mismatch refused"
fi

if output=$(prov_check "$prov_tmp/expected-w2.provenance" manifest123 matrix456 changed 2>&1) ||
    [[ $output != *'expected-w2.provenance does not match agent/calls.py hash; only after a deliberate recorder change re-record: bash hercules/compat/compat.sh WORK plane --record'* ]]; then
    fail "provenance agent mismatch refused"
else
    pass "provenance agent mismatch refused"
fi
if output=$(HERCULES_LANE=go prov_check "$prov_tmp/expected-w2.provenance" manifest123 changed 2>&1) ||
    [[ $output != 'error: expected-w2.provenance does not match matrix.py hash; verify the pinned stock inputs and request a forward-sync review' ]]; then
    fail "Go provenance mismatch gives offline recovery advice"
else
    pass "Go provenance mismatch gives offline recovery advice"
fi


if python3 -I - "$root/hercules/agent/calls.py" <<'PY_AGENT'
import base64
import runpy
import sys

calls = runpy.run_path(sys.argv[1])
rec = calls["Recorder"]()
first = "0ea328b8-3c6e-4098-9de5-f3869cae54cf"
second = "a2e7416b-7d5c-43ef-9491-0cd40c17e2b0"
assert rec.norm(f"{first} 2026-12-25T14:20:00.000000Z {second} {first}") == "<id:1> <ts> <id:2> <id:1>"
assert rec.norm(f"http://localhost:8488/uploads/{first}?X-Amz-Signature=deadbeef") == "http://localhost:8488/uploads/<id:1>?X-Amz-Signature=<signed>"
assert rec.norm("https://bucket.example/key/object") == "https://bucket.example/key/object"
assert rec.norm("//cdn.example/share?token=abc&sig=def") == "//cdn.example/share?token=<signed>&sig=<signed>"
assert rec.norm("http://alice:s3cret@example.com/share?token=abc") == "http://<userinfo>@example.com/share?token=<signed>"
assert rec.norm('<p><a href="http://alice:s3cret@example.com/share?token=abc">click</a> CABINET-CRED-9f3a7c</p>') == '<p><a href="http://<userinfo>@example.com/share?token=<signed>">click</a> CABINET-CRED-9f3a7c</p>'
assert rec.norm('<p><img src="https://bucket.example/key?X-Amz-Credential=AKIAEXAMPLE&X-Amz-Signature=deadbeef"></p>') == '<p><img src="https://bucket.example/key?X-Amz-Credential=<signed>&X-Amz-Signature=<signed>"></p>'
rec.flat("case", "body.upload_data.fields", {"key": "object", "x-amz-credential": "access", "Content-Type": "image/png"})
rec.flat("case", "body.logo_props.icon", {"name": "star", "color": "blue", "shape": "square"})
assert rec.lines == [
    'case body.upload_data.fields.Content-Type "image/png"',
    'case body.upload_data.fields.key "<signed>"',
    'case body.upload_data.fields.x-amz-credential "<signed>"',
    'case body.logo_props.icon.color "<random>"',
    'case body.logo_props.icon.name "<random>"',
    'case body.logo_props.icon.shape "square"',
]
assert calls["binary_body"](b"x" * 256) == {"<bytes>": base64.b64encode(b"x" * 256).decode()}
assert calls["binary_body"](b"x" * 257) == {"<bytes>": "257 bytes"}
guard = calls["reject_secrets"]
guard("clean facts", "fixture-password", "fixture-access-key")
def refused(facts, kind, *tokens):
    try:
        guard(facts, "fixture-password", "fixture-access-key", *tokens)
    except calls["RecordingError"] as error:
        return str(error) == f"agent recording contains the {kind}; nothing written"
    return False
assert refused("case body fixture-password", "copy password")
assert refused("case body fixture-access-key", "storage access key")
assert refused("case body plane_api_synthetic", "API token marker")
assert refused("case body fixture-token", "API token marker", "fixture-token")
assert refused('case body "<p>http://alice:s3cret@example.com/x</p>"', "URL userinfo")
assert refused('case body "http://<userinfo>@example.com/x"', "URL userinfo")
assert refused('case body "//<userinfo>@example.com/x"', "URL userinfo")
PY_AGENT
then
    pass "agent normalization and credential guard"
else
    fail "agent normalization and credential guard"
fi

if grep -q '^image.description.v1 body.upload_data.url "http://localhost:8488/' "$root/hercules/agent/expected-w3.txt" &&
    grep -q 'AGENT_PASSWORD and AGENT_STORAGE_KEY required; compat.sh sets both' "$root/hercules/agent/calls.py" &&
    grep -q 'URLs keep scheme, host and path; query values and userinfo are masked, including inside strings.' "$root/hercules/agent/calls.py" &&
    grep -q '^# <Task> is the task that changed it; <n> is the coordinator ruling that approved it.$' "$root/hercules/agent/deltas.txt" &&
    grep -q '^# Usage: compat.sh WORK plane|hercules \[--record\] \[SOURCE_PROJECT\]$' "$root/hercules/compat/compat.sh"; then
    pass "agent oracle origin, header and legend wording"
else
    fail "agent oracle origin, header and legend wording"
fi

agent_missing=$tmp/agent-missing
mkdir -p "$agent_missing"
if output=$(env -u AGENT_PASSWORD -u AGENT_STORAGE_KEY python3 -I "$root/hercules/agent/calls.py" run http://127.0.0.1:1 "$agent_missing/out.txt" 2>&1) ||
    [[ $output != *'AGENT FAIL: AGENT_PASSWORD is not set or empty; compat.sh sets AGENT_PASSWORD and AGENT_STORAGE_KEY from the fixture'* ]] ||
    [[ -e $agent_missing/out.txt ]]; then
    fail "calls.py refuses without AGENT_PASSWORD"
else
    pass "calls.py refuses without AGENT_PASSWORD"
fi
if output=$(AGENT_PASSWORD= AGENT_STORAGE_KEY=key python3 -I "$root/hercules/agent/calls.py" run http://127.0.0.1:1 "$agent_missing/out.txt" 2>&1) ||
    [[ $output != *'AGENT FAIL: AGENT_PASSWORD is not set or empty'* ]]; then
    fail "calls.py refuses with empty AGENT_PASSWORD"
else
    pass "calls.py refuses with empty AGENT_PASSWORD"
fi
if output=$(AGENT_PASSWORD=pw env -u AGENT_STORAGE_KEY python3 -I "$root/hercules/agent/calls.py" run http://127.0.0.1:1 "$agent_missing/out.txt" 2>&1) ||
    [[ $output != *'AGENT FAIL: AGENT_STORAGE_KEY is not set or empty; compat.sh sets AGENT_PASSWORD and AGENT_STORAGE_KEY from the fixture'* ]]; then
    fail "calls.py refuses without AGENT_STORAGE_KEY"
else
    pass "calls.py refuses without AGENT_STORAGE_KEY"
fi
if output=$(AGENT_PASSWORD=pw AGENT_STORAGE_KEY= python3 -I "$root/hercules/agent/calls.py" run http://127.0.0.1:1 "$agent_missing/out.txt" 2>&1) ||
    [[ $output != *'AGENT FAIL: AGENT_STORAGE_KEY is not set or empty'* ]]; then
    fail "calls.py refuses with empty AGENT_STORAGE_KEY"
else
    pass "calls.py refuses with empty AGENT_STORAGE_KEY"
fi

if output=$(bash "$root/hercules/compat/compat.sh" "$tmp/compat-record" hercules --record 2>&1) ||
    [[ $output != *'--record is stock plane only and is refused with Hercules images'* ]]; then
    fail "compat --record refused with Hercules images"
else
    pass "compat --record refused with Hercules images"
fi

agent_dir=$tmp/agent
mkdir -p "$agent_dir"
agent_compare() {
    python3 -I "$root/hercules/agent/calls.py" compare "$agent_dir/expected" "$agent_dir/actual" "$agent_dir/deltas"
}
printf '%s\n' 'test status 404' 'test body null' > "$agent_dir/expected"
printf '%s\n' 'test status 502' > "$agent_dir/actual"
: > "$agent_dir/deltas"
if output=$(agent_compare) ||
    [[ $output != *'NEW test status 404 -> 502'* || $output != *'NEW test body null -> <missing>'* ||
       $output != *'NEW: fix the regression or list it in hercules/agent/deltas.txt with a Task and ruling; UNUSED: remove that line from hercules/agent/deltas.txt'* ]]; then
    fail "agent reports new and missing facts"
else
    pass "agent reports new and missing facts"
fi
printf '%s\n' 'test status 404 -> 502 # Synthetic control, ruling 66' \
    'test body null -> <missing> # Synthetic control, ruling 66' > "$agent_dir/deltas"
if output=$(agent_compare) &&
    [[ $output == *'DELTA test status 404 -> 502'* && $output == *'AGENT PASS (2 facts compared, 2 listed deltas)'* ]]; then
    pass "agent accepts listed deltas"
else
    fail "agent accepts listed deltas"
fi
cp "$agent_dir/expected" "$agent_dir/actual"
if output=$(agent_compare) || [[ $output != *'UNUSED test status 404 -> 502'* ]]; then
    fail "agent rejects unused deltas"
else
    pass "agent rejects unused deltas"
fi
printf '%s\n' '# Legend' 'test status 404 -> bad # Synthetic control, ruling 66' > "$agent_dir/deltas"
if output=$(agent_compare 2>&1) || [[ $output != *'deltas: line 2:'* ]]; then
    fail "agent names malformed delta file and line"
else
    pass "agent names malformed delta file and line"
fi

if python3 -I - "$root/hercules/mcp/stdio.py" <<'PYTEST'
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import subprocess
import sys
from threading import Thread

requests = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        requests.append((self.path, self.headers["MCP-Protocol-Version"], msg["method"]))
        if "id" not in msg:
            self.send_response(202)
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        if msg["method"] == "bad":
            self.wfile.write(b"Invalid server reply")
            return
        self.wfile.write(json.dumps({
            "jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": "2025-06-18"},
        }).encode())


def drive(url, frames):
    env = {**os.environ, "HERCULES_URL": url, "HERCULES_API_KEY": "synthetic-test",
           "NO_PROXY": "127.0.0.1"}
    output = subprocess.run(
        ["python3", "-I", sys.argv[1]], executable=sys.executable, env=env,
        input="".join(json.dumps(frame) + "\n" for frame in frames),
        text=True, capture_output=True, check=True, timeout=15,
    )
    return [json.loads(line) for line in output.stdout.splitlines()]


with HTTPServer(("127.0.0.1", 0), Handler) as server:
    base = f"http://127.0.0.1:{server.server_port}"
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        responses = drive(base, [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "bad"},
        ])
    finally:
        server.shutdown()
        thread.join()

assert [reply["id"] for reply in responses] == [1, 2, 3]
assert all(path == "/api/v1/mcp/" for path, _, _ in requests)
assert [version for _, version, _ in requests] == [None, "2025-06-18", "2025-06-18", "2025-06-18"]
assert responses[-1]["error"]["data"] == {"code": "transport", "http_status": 200, "retryable": False}
broken = subprocess.run(
    ["python3", "-I", sys.argv[1]], executable=sys.executable,
    env={**os.environ, "HERCULES_URL": base, "HERCULES_API_KEY": "synthetic-test"},
    input="not json\n", text=True, capture_output=True, check=True, timeout=15,
)
parse_error = json.loads(broken.stdout)["error"]
assert parse_error == {"code": -32700, "message": "Pass a valid JSON-RPC message.",
                       "data": {"code": "invalid_request", "http_status": 0, "retryable": False}}, parse_error
offline, = drive(base, [{"jsonrpc": "2.0", "id": 4, "method": "ping"}])
assert offline["error"]["data"] == {"code": "transport", "http_status": 0, "retryable": True}
assert base + "/api/v1/mcp/" in offline["error"]["message"]
for missing in (["HERCULES_URL"], ["HERCULES_API_KEY"], ["HERCULES_URL", "HERCULES_API_KEY"]):
    env = {**os.environ, "HERCULES_URL": "http://127.0.0.1:1", "HERCULES_API_KEY": "synthetic-test"}
    for name in missing:
        env.pop(name)
    result = subprocess.run(
        ["python3", "-I", sys.argv[1]], executable=sys.executable, env=env,
        input='{"jsonrpc": "2.0", "id": 5, "method": "ping"}\n',
        text=True, capture_output=True, timeout=15,
    )
    assert result.returncode == 2 and result.stdout == "", result
    assert "stdio.py: set " in result.stderr and all(name in result.stderr for name in missing), result.stderr
PYTEST
then pass "stdio framing, parse error, negotiation, missing variables and transport failures"; else fail "stdio framing, parse error, negotiation, missing variables and transport failures"; fi

if grep -q 'Page history is now written on every live save' "$root/hercules/existing/existing.yml" &&
    grep -q 'Abandoned MCP uploads leave <key>.upload objects' "$root/hercules/existing/existing.yml" &&
    grep -q 'Page history is now written on every live save' "$root/hercules/existing/preflight.py" &&
    grep -q 'Abandoned MCP uploads leave <key>.upload objects' "$root/hercules/existing/preflight.py"; then
    pass "existing-instance notes state page history and staging objects"
else
    fail "existing-instance notes state page history and staging objects"
fi
if grep -q 'typeof versionDetails?.description_html !== "string"' "$root/apps/web/components/pages/version/main-content.tsx" &&
    ! grep -q '?? "<p></p>"' "$root/apps/web/components/pages/version/main-content.tsx"; then
    pass "version restore waits for details and never falls back to an empty paragraph"
else
    fail "version restore waits for details and never falls back to an empty paragraph"
fi

# Ruling 125 (1): no comment control can make a comment public; the access prop chain and quick action are gone.
comments=$root/apps/web/components/comments
if ! grep -rq 'showAccessSpecifier' "$root/apps/web" &&
    ! grep -rq 'EIssueCommentAccessSpecifier.EXTERNAL\|project.anchor' "$comments" \
        "$root/apps/web/components/issues/issue-detail/issue-activity"; then
    pass "no comment control sets EXTERNAL access"
else
    fail "no comment control sets EXTERNAL access"
fi

# Ruling 127 (1): a stored Intake notification shows the message; any other notification keeps the work-item peek.
pane=$root/apps/web/components/workspace-notifications/root.tsx
if awk '{ sub(/^[ \t]+/, "") } prev == ") : is_inbox_issue ? (" && $0 == "<EmptyStateCompact title={t(\"notification.intake.not_included\")} />" { found = 1 } { prev = $0 } END { exit !found }' "$pane" &&
    grep -q '<PeekOverviewComponent embedIssue' "$pane" &&
    [[ $(grep -l '"not_included":' "$root"/packages/i18n/src/locales/*/notification.json | wc -l) == \
       $(ls -d "$root"/packages/i18n/src/locales/*/ | wc -l) ]]; then
    pass "a stored Intake notification shows the Intake message in every locale"
else
    fail "a stored Intake notification shows the Intake message in every locale"
fi

# Ruling 127 (3): a sidebar reorder never reuses the stored rank of a hidden Stickies or Analytics entry.
if output=$(node --no-warnings --experimental-strip-types --input-type=module -e '
const { ranksSkippingHidden } = await import(process.argv[1]);
const cases = [
  [2, { stickies: { sort_order: 0 }, your_work: { sort_order: 1 }, drafts: { sort_order: 2 } }, [1, 2]],
  [2, { views: { sort_order: 0 }, analytics: { sort_order: 1 }, archives: { sort_order: 2 } }, [0, 2]],
  [2, { stickies: { sort_order: 1 }, analytics: { sort_order: 0 } }, [2, 3]],
  [2, { stickies: { sort_order: 125535 }, analytics: { sort_order: 85535 } }, [0, 1]],
  [2, {}, [0, 1]],
];
for (const [count, stored, want] of cases) {
  const got = ranksSkippingHidden(count, stored);
  if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`got ${got} want ${want}`);
}
console.log("ok");
' "$root/apps/web/helpers/navigation-rank.helper.ts" 2>&1) && [[ $output == ok ]] &&
    [[ $(grep -c 'sort_order: ranks\[index\]' "$root/apps/web/hooks/use-navigation-preferences.ts") == 2 ]] &&
    ! grep -q 'sort_order: item.sortOrder' "$root/apps/web/hooks/use-navigation-preferences.ts"; then
    pass "a sidebar reorder keeps hidden entries' ranks free"
else
    fail "a sidebar reorder keeps hidden entries' ranks free"
    printf '%s\n' "$output" | head -5
fi

# Ruling 129 (3): dragging into a hidden entry's rank chooses a free rank.
if output=$(node --no-warnings --experimental-strip-types --input-type=module -e '
const { rankAvoidingHidden } = await import(process.argv[1]);
const stored = { stickies: { sort_order: 15000 }, analytics: { sort_order: 30000 } };
const cases = [
  [15000, 20000, stored, 17500],
  [12500, 15000, stored, 12500],
  [30000, 40000, stored, 35000],
  [15000, 25000, stored, 20000],
  [15000, 25000, {}, 15000],
];
for (const [rank, below, prefs, want] of cases) {
  const got = rankAvoidingHidden(rank, below, prefs);
  if (got !== want) throw new Error(`got ${got} want ${want}`);
}
console.log("ok");
' "$root/apps/web/helpers/navigation-rank.helper.ts" 2>&1) && [[ $output == ok ]] &&
    grep -q 'rankAvoidingHidden(' "$root/apps/web/app/(all)/[workspaceSlug]/(projects)/extended-sidebar.tsx"; then
    pass "a sidebar drag skips hidden entries' ranks"
else
    fail "a sidebar drag skips hidden entries' ranks"
    printf '%s\n' "$output" | head -5
fi

# Ruling 136 (1): between nearly equal neighbours, a drag onto a hidden rank still lands above the destination.
if output=$(node --no-warnings --experimental-strip-types --input-type=module -e '
const { rankAvoidingHidden } = await import(process.argv[1]);
const above = 10000, below = 10000.000000000004, midpoint = (above + below) / 2;
const rank = rankAvoidingHidden(midpoint, below, { stickies: { sort_order: midpoint } });
const order = [["above", above], ["destination", below], ["dragged", rank]].sort((a, b) => a[1] - b[1]).map(([key]) => key);
if (!(above < rank && rank < below) || order.join() !== "above,dragged,destination") throw new Error(`rank ${rank} order ${order}`);
console.log("ok");
' "$root/apps/web/helpers/navigation-rank.helper.ts" 2>&1) && [[ $output == ok ]]; then
    pass "a sidebar drag between nearly equal ranks keeps the dropped order"
else
    fail "a sidebar drag between nearly equal ranks keeps the dropped order"
    printf '%s\n' "$output" | head -5
fi

if grep -q 'HERCULES_LIVE_URL: http://live:3000' "$root/hercules/existing/existing.yml" &&
    ! grep -q 'LIVE_BASE_URL' "$root/hercules/existing/existing.yml" &&
    grep -q 'os.environ.get("HERCULES_LIVE_URL")' "$root/apps/api/plane/mcp/revision.py"; then
    pass "MCP page conversion uses the Hercules-only live URL variable"
else
    fail "MCP page conversion uses the Hercules-only live URL variable"
fi

si4_config_test() (
    local state=$tmp/si4-config
    mkdir -p "$state"
    cat > "$state/plane.env" <<'ENV_SI4'
SITE_ADDRESS=:80
CERT_EMAIL=
CERT_ACME_CA=http://127.0.0.1:1/directory
CERT_ACME_DNS=
ENABLE_SMTP=0
ENV_SI4
    source <(sed -n '/^check_config() {/,/^}/p;/^vendor_hosts=/,/)$/p' "$root/hercules/existing/copy.sh")
    dc() { cat "$state/config.json"; }
    python3 - "$1" "${vendor_hosts[*]}" > "$state/config.json" <<'PY_SI4'
import json
import sys

services = {}
for name in ("api", "worker", "beat-worker", "live", "web", "space", "admin", "proxy"):
    services[name] = {
        "extra_hosts": ["hooks.hercules.test=127.0.0.1", "docs.hercules.test=127.0.0.1"],
        "networks": {"rehearsal": {}},
    }
for name in ("plane-db", "plane-redis", "plane-mq", "plane-minio"):
    services[name] = {"networks": {"rehearsal": {}}}
services["proxy"]["networks"]["edge"] = {}
services["proxy"]["environment"] = {
    "SITE_ADDRESS": ":80",
    "CERT_EMAIL": "",
    "CERT_ACME_CA": "http://127.0.0.1:1/directory",
    "CERT_ACME_DNS": "",
}
services["collector"] = {
    "networks": {"rehearsal": {"aliases": sys.argv[2].split()}},
}
match sys.argv[1]:
    case "vendor":
        services["api"]["extra_hosts"].append("telemetry.plane.so=127.0.0.1")
    case "missing":
        del services["collector"]
    case "edge":
        services["collector"]["networks"]["edge"] = {}
    case "alias":
        services["collector"]["networks"]["rehearsal"]["aliases"].remove("docs.plane.so")
edge = {"driver_opts": {"com.docker.network.bridge.enable_ip_masquerade": "false"}}
if sys.argv[1] == "masquerade":
    edge = {}
print(json.dumps({"services": services, "networks": {"rehearsal": {"internal": True}, "edge": edge}}))
PY_SI4
    check_config plane
)

if si4_config_test valid; then pass "SI-4 accepts isolated collector with vendor aliases"; else fail "SI-4 accepts isolated collector with vendor aliases"; fi
for case_name in vendor missing edge alias masquerade; do
    case $case_name in
        masquerade) expected='must set com.docker.network.bridge.enable_ip_masquerade=false on edge, or the proxy can reach outside';;
        vendor) expected='must not map vendor host telemetry.plane.so';;
        missing) expected='missing service collector';;
        edge) expected='must attach collector only to the internal network';;
        alias) expected='must give collector the aliases docs.plane.so on the internal network, or vendor traffic is not caught';;
    esac
    if output=$(si4_config_test "$case_name" 2>&1) || [[ $output != *"$expected"* ]]; then
        fail "SI-4 rejects collector config: $case_name"
    else
        pass "SI-4 rejects collector config: $case_name"
    fi
done

source <(sed -n '/^si4_verdict() {/,/^}/p' "$root/hercules/existing/copy.sh")
project=hercules-compat-test
planted_one='CONNECT port=443 from=10.0.0.2 host=telemetry.plane.so planted=yes'
planted_two='CONNECT port=8443 from=10.0.0.2 host=api.github.com planted=yes'
unsolicited='CONNECT port=443 from=10.0.0.3 host=api.github.com planted=no'
si4_case() {
    local name=$1 want=$2 output code=0
    output=$(si4_verdict "$3" "$4" 10.0.0.2 10) || code=$?
    local want_code=1
    [[ $want == 'SI-4 PASS: '* ]] && want_code=0
    if [[ $output == *"$want"* ]] && (( (code != 0) == want_code )); then
        pass "$name"
    else
        fail "$name"
        printf '%s\n' "$output"
    fi
}
si4_case "SI-4 accepts both planted connections and no vendor connection" \
    'SI-4 PASS: telemetry on, 10 scheduled tasks ran, 0 vendor connections; planted test connections received 2 of 2' \
    "" "$planted_one"$'\n'"$planted_two"
for bad_log in "" "$planted_one" "$planted_two"; do
    si4_case "SI-4 fails as harness when planted connections are missing" \
        "SI-4 FAIL harness: planted connections reached the collector $(grep -c . <<< "$bad_log" || :) of 2; Hercules not judged, check the collector (docker compose -p hercules-compat-test logs collector)" \
        "" "$bad_log"
done
si4_case "SI-4 fails as product on an unsolicited connection" \
    'SI-4 FAIL product: 1 vendor connections from Hercules (sources below); a Hercules service reports out, do not push' \
    "" "$unsolicited"$'\n'"$planted_one"$'\n'"$planted_two"
si4_case "SI-4 fails as product on an unsolicited connection seen before the planted ones" \
    'SI-4 FAIL product: connection to api.github.com:443 from 10.0.0.3' \
    "$unsolicited" "$planted_one"$'\n'"$planted_two"
si4_case "SI-4 fails as product on a connection to an unusual port" \
    'SI-4 FAIL product: connection to telemetry.plane.so:31337 from 10.0.0.3' \
    "" 'CONNECT port=31337 from=10.0.0.3 host=telemetry.plane.so planted=no'$'\n'"$planted_one"$'\n'"$planted_two"
si4_case "SI-4 fails as product on a connection to a newly mapped vendor name" \
    'SI-4 FAIL product: connection to docs.plane.so:443 from 10.0.0.3' \
    "" 'CONNECT port=443 from=10.0.0.3 host=docs.plane.so planted=no'$'\n'"$planted_one"$'\n'"$planted_two"
si4_case "SI-4 fails as product on a planted-looking connection from another source" \
    'SI-4 FAIL product: connection to telemetry.plane.so:443 from 10.0.0.9' \
    "" 'CONNECT port=443 from=10.0.0.9 host=telemetry.plane.so planted=yes'$'\n'"$planted_one"$'\n'"$planted_two"

vendor_hosts_test() (
    local work=$tmp/vendor-hosts-$1
    mkdir -p "$work"
    source <(sed -n '/^check_vendor_hosts() {/,/^}/p;/^vendor_hosts=/,/)$/p' "$root/hercules/existing/copy.sh")
    docker() {
        [[ $1 == run && " $* " == *' --network none '* ]] || return 1
        case "$VENDOR_CASE:${*: -3:1}" in
            broken:hercules/live:t) return 125 ;;
            *:hercules/web:t) printf '%s\n' '/usr/share/caddy/html/a.js:docs.plane.so' '/usr/share/caddy/html/b.js:"Plane.so' '/usr/share/caddy/html/c.js:/Docs.plane.so' ;;
            unmapped:hercules/live:t) printf '%s\n' '/app/dist/x.js:api.github.com' '/app/dist/y.js:newreport.plane.so' ;;
            *:hercules/live:t) printf '%s\n' '/app/dist/x.js:api.github.com' ;;
            *) return 1 ;;
        esac
    }
    VENDOR_CASE=$1 check_vendor_hosts hercules/web:t hercules/live:t
)
if output=$(vendor_hosts_test mapped) && [[ $output == 'SI-4 vendor hosts in the built images: 3 names, all answered by the collector' ]]; then
    pass "SI-4 accepts built images whose vendor hosts are all mapped"
else
    fail "SI-4 accepts built images whose vendor hosts are all mapped"
fi
if output=$(vendor_hosts_test unmapped) ||
    [[ $output != 'SI-4 FAIL harness: vendor host newreport.plane.so found in hercules/live:t /app/dist/y.js is not mapped to the collector; add it to the collector aliases (vendor_hosts in hercules/existing/copy.sh)' ]]; then
    fail "SI-4 fails on a vendor host in the built images that the collector does not answer"
else
    pass "SI-4 fails on a vendor host in the built images that the collector does not answer"
fi
if output=$(vendor_hosts_test broken) || [[ $output != *'SI-4 FAIL harness: could not search hercules/'* ]]; then
    fail "SI-4 fails when a built image cannot be searched"
else
    pass "SI-4 fails when a built image cannot be searched"
fi

si4_dispatch_test() (
    source <(sed -n '/^run_si4() {/,/^}/p' "$root/hercules/existing/copy.sh")
    dc() {
        case "$*" in
            'plane exec -T plane-db psql '*) ;;
            'plane exec -T api python '*) printf '%s\n' task.one task.two task.three ;;
            'plane exec -T api celery -A plane call '*)
                # Compose exec drains stdin. Give each call a distinct ID and stop before polling.
                cat >/dev/null
                case "${!#}" in
                    task.one) echo 00000000-0000-0000-0000-000000000001 ;;
                    task.two) echo 00000000-0000-0000-0000-000000000002 ;;
                    task.three) echo 00000000-0000-0000-0000-000000000003 ;;
                    *) return 1 ;;
                esac ;;
            'plane logs --no-color --no-log-prefix worker') return 42 ;;
            *) return 1 ;;
        esac
    }
    local output code=0
    output=$(run_si4) || code=$?
    [[ $code == 42 && $output == *'SI-4 dispatched all 3 scheduled tasks' &&
        $(grep -c '^SI-4 dispatched task\.' <<< "$output") == 3 ]]
)
if si4_dispatch_test; then
    pass "SI-4 dispatches every task when Compose consumes stdin"
else
    fail "SI-4 dispatches every task when Compose consumes stdin"
fi

# Ruling 105: the closing parity checkpoint is fenced before SI-4 restarts Hercules and dispatches jobs.
compat_order=$(grep -nE '^checkpoint c1 |^    bash "\$existing/switch.sh" "\$state" hercules |run_si4' "$root/hercules/compat/compat.sh" | cut -d: -f1 | tr '\n' ' ')
read -r c1_line restart_line si4_line extra <<< "$compat_order"
if [[ -n $si4_line && -z $extra ]] && ((c1_line < restart_line && restart_line < si4_line)); then
    pass "compat takes the closing parity checkpoint before SI-4 dispatches jobs"
else
    fail "compat takes the closing parity checkpoint before SI-4 dispatches jobs"
fi

if git -C "$root" grep -qE 'INSTANCE_CHANGELOG_URL|GRPC_DEFAULT_SSL_ROOTS_FILE_PATH' -- 'apps/api/Dockerfile*'; then
    fail "API images set no vendor changelog URL and no gRPC roots"
else
    pass "API images set no vendor changelog URL and no gRPC roots"
fi

# Ruling 103 and 104: human.mjs, run against a stub browser, fails on any non-loopback request that is
# not stored fixture content, including context.request redirects, and never fetches one.
browser_guard_test() (
    local dir=$tmp/browser-guard-$1
    mkdir -p "$dir/node_modules/playwright-core"
    cp -- "$root/hercules/agent/human.mjs" "$root/hercules/agent/stored-urls.txt" "$dir/"
    printf '{"name":"playwright-core","type":"module","exports":"./index.mjs"}\n' > "$dir/node_modules/playwright-core/package.json"
    cat > "$dir/node_modules/playwright-core/index.mjs" <<'JS_STUB'
const WALK_CASES = ["restore-first", "inert-focus", "drag-handle", "phone-inert", "properties-load"];
const stored = "https://images.unsplash.com/photo-1691230995681-480d86cbc135?auto=format&fit=crop&q=80&ixlib=rb-4.0.3&ixid=M3wxMjA3fDB8MHxwaG90by1wYWdlfHx8fGVufDB8fHx8fA%3D%3D&w=870&q=80";
const listeners = [];
const noop = async () => {};
// Each locator carries the chain that built it; GUARD_CASE turns one walk check into a product failure.
let inertEditors = 0;
const count = (desc) => {
  const guard = process.env.GUARD_CASE;
  if (desc === "role=button:Go back") return 0;
  if (desc.includes("[inert] :focus")) return Number(guard === "inert-focus");
  if (desc.includes("#drag-handle")) return Number(guard === "drag-handle");
  if (desc.includes("role=button:Restore") && desc.includes(":focus")) return Number(guard !== "restore-first");
  if (desc === "[inert] .ProseMirror") return Number(!(guard === "phone-inert" && ++inertEditors === 2));
  return 1;
};
const make = (desc) => {
  const locator = { first: () => locator, locator: (selector) => make(`${desc} ${selector}`), filter: () => locator,
    and: (other) => make(`${desc} & ${other.desc}`), getByRole: (role, options) => make(`${desc} role=${role}:${options?.name}`),
    count: async () => count(desc), evaluate: noop, focus: noop, press: noop, waitFor: noop, click: noop, tap: noop, elementHandle: noop,
    boundingBox: async () => ({ x: 0, y: 0 }),
    getAttribute: async () => "/p?version=v", desc };
  return locator;
};
const page = {
  goto: noop, waitForURL: noop, url: () => "http://127.0.0.1:1/p", getByText: (text) => make(`text=${text}`),
  getByRole: (role, options) => make(`role=${role}:${options?.name}`), locator: (selector) => make(selector),
  waitForFunction: noop, waitForTimeout: noop, route: noop, unroute: noop, reload: noop,
  keyboard: { press: noop, type: noop, insertText: noop }, mouse: { click: noop },
  evaluate: async (fn, theme) => fn.toString().includes("work-item-properties") ? process.env.GUARD_CASE === "properties-load"
    : fn.toString().includes("shareCalls") ? [
    { title: "Handbook", url: "http://127.0.0.1:1/p" },
  ] : typeof theme === "string" && theme.endsWith("_collapsed") ? null : typeof theme === "string" && theme.startsWith("custom")
    ? { "--txt-tertiary": process.env.GUARD_CASE === "low-custom" && theme === "custom-dark" ? 3.1 : 4.6 }
    : theme
    ? { "--border-subtle-1 (non-text)": process.env.GUARD_CASE === "low-contrast" ? 2.9 : 3.1 }
    : { title: "Hercules", text: "Synthetic" },
};
const response = (status, headers = {}, body = {}) => ({ status: () => status, headers: () => headers, json: async () => body, body: async () => Buffer.alloc(0) });
const fetched = (url) => {
  if (!url.startsWith("http://127.0.0.1:1/")) console.log(`FETCHED ${url}`);
};
const context = {
  setDefaultTimeout() {},
  addInitScript: noop,
  newCDPSession: async () => ({ send: noop }),
  cookies: async () => [],
  close: noop,
  on(event, callback) {
    if (event === "request") listeners.push(callback);
  },
  async route() {},
  request: {
    async get(url, options) {
      fetched(url);
      if (options?.maxRedirects !== 0) console.log("UNGUARDED REDIRECTS");
      if (url.endsWith("/modules/")) return response(200, {}, [{ id: "m" }]);
      if (url.endsWith("/archived-issues/")) return response(200, {}, { results: [{ id: "archived-item" }] });
      if (url.startsWith("http://127.0.0.1:1/api/workspaces/")) {
        if (process.env.GUARD_CASE === "page-unread") return response(404);
        return response(200, {}, { description_html: "<p>and human words and a human edit</p>" });
      }
      if (process.env.GUARD_CASE === "redirect" && url.endsWith("/auth/get-csrf-token/")) {
        return response(302, { location: "https://outside.example/redirect" });
      }
      return response(200, {}, { csrf_token: "t" });
    },
    async post(url) {
      fetched(url);
      return response(302);
    },
  },
  async newPage() {
    const url = { page: "https://outside.example/beacon", stored }[process.env.GUARD_CASE];
    if (url) for (const callback of listeners) callback({ url: () => url });
    if (["contrast", "low-contrast", "low-custom", "page-unread", ...WALK_CASES].includes(process.env.GUARD_CASE)) return page;
    throw new Error("stub browser stops here");
  },
};
export const chromium = { launch: async () => ({ newContext: async () => context, close: async () => {} }) };
JS_STUB
    (cd "$dir" && GUARD_CASE=$1 node human.mjs http://127.0.0.1:1 http://127.0.0.1:1/i http://127.0.0.1:1/p a.pdf /a e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 < /dev/null 2>&1)
)
for guard_case in page redirect; do
    url=https://outside.example/beacon
    [[ $guard_case == redirect ]] && url=https://outside.example/redirect
    if output=$(browser_guard_test "$guard_case") || [[ $output == *FETCHED* || $output == *UNGUARDED* ||
        $output != *"EXIT FAIL product: the browser requested $url (not loopback, not in hercules/agent/stored-urls.txt); remove the request or list it with a reason"* ]]; then
        fail "exit test browser fails on a non-loopback request: $guard_case"
        printf '%s\n' "$output" | head -5
    else
        pass "exit test browser fails on a non-loopback request: $guard_case"
    fi
done
if output=$(browser_guard_test stored); [[ $output == *'stub browser stops here'* && $output != *'EXIT FAIL product'* && $output != *FETCHED* ]]; then
    pass "exit test browser tolerates stored fixture content listed in stored-urls.txt"
else
    fail "exit test browser tolerates stored fixture content listed in stored-urls.txt"
fi


if output=$(browser_guard_test contrast) && [[ $output == *'CONTRAST dark-contrast'* && $output == *'CONTRAST custom-dark'* &&
    $output == *'PASS archived work-item Properties overlay keyboard walk'* && $output == *EDITED* ]]; then
    pass "exit browser accepts passing contrast in four themes and two custom themes"
else
    fail "exit browser accepts passing contrast in four themes and two custom themes"
    printf '%s\n' "$output"
fi
# Ship-check mutant 3: each keyboard-walk check fails the walk when its condition is met.
for spec in "restore-first:Restore is not the first Tab stop in the version panel" \
    "inert-focus:focus entered inert content" "drag-handle:the editor's drag handle is a Tab stop" \
    "phone-inert:the editor under the phone Outline pane is not inert" \
    "properties-load:live Properties is open on load at 768"; do
    if output=$(browser_guard_test "${spec%%:*}") || [[ $output != *"EXIT FAIL product: ${spec#*:}"* ]]; then
        fail "exit browser fails the keyboard walk: ${spec%%:*}"
        printf '%s\n' "$output" | tail -3
    else
        pass "exit browser fails the keyboard walk: ${spec%%:*}"
    fi
done
# W7.4a: the page edit is awaited by reading the stored page, never a fixed delay; an unreadable page fails at once.
if output=$(browser_guard_test page-unread) || [[ $output != *'EXIT FAIL product: page read returned HTTP 404'* || $output == *EDITED* ]]; then
    fail "exit browser fails when the edited page cannot be read back"
    printf '%s\n' "$output" | tail -3
else
    pass "exit browser fails when the edited page cannot be read back"
fi
if output=$(browser_guard_test low-contrast) || [[ $output != *'EXIT FAIL product: contrast light --border-subtle-1 (non-text) 2.9'* ]]; then
    fail "exit browser rejects insufficient control border contrast"
else
    pass "exit browser rejects insufficient control border contrast"
fi
if output=$(browser_guard_test low-custom) || [[ $output != *'EXIT FAIL product: contrast custom-dark --txt-tertiary 3.10'* ]]; then
    fail "exit browser rejects insufficient custom-theme contrast"
else
    pass "exit browser rejects insufficient custom-theme contrast"
fi

# Ruling 140 (6): the collector marks only compat's own payload as planted; a real telemetry request is planted=no.
if output=$(python3 -I - "$root/hercules/existing/collector.py" <<'PY'
import socket
import sys

source, found, _ = open(sys.argv[1], encoding="utf-8").read().partition("\nlisteners = ")
assert found, "collector.py layout changed: record() must come before the listeners"
namespace = {}
exec(compile(source, sys.argv[1], "exec"), namespace)
for payload in (b"hercules-si4-planted telemetry.plane.so",
                b"POST /api/v1/instances/ HTTP/1.1\r\nHost: telemetry.plane.so\r\n\r\n{}"):
    ours, theirs = socket.socketpair()
    ours.sendall(payload)
    namespace["record"](theirs, 443, "10.0.0.9")
    ours.close()
PY
) && [[ $output == $'CONNECT port=443 from=10.0.0.9 host=telemetry.plane.so planted=yes\nCONNECT port=443 from=10.0.0.9 host=telemetry.plane.so planted=no' ]]; then
    pass "SI-4 collector marks only the planted payload as planted"
else
    fail "SI-4 collector marks only the planted payload as planted"
    printf '%s\n' "$output" | head -5
fi

# Ruling 139 (1): the agent recorder waits for the new workspace's demo seed to finish, bounded.
if output=$(python3 -I - "$root/hercules/agent/calls.py" <<'PY'
import importlib.util
import sys

spec = importlib.util.spec_from_file_location("calls", sys.argv[1])
calls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(calls)
calls.time.sleep = lambda _: None


class Fake:
    def __init__(self, replies):
        self.replies = list(replies)

    def req(self, method, path):
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


k = Fake([(200, {"results": []}, {}), (200, {"results": [{"id": "p"}]}, {}), (200, {"results": [{"id": "p"}]}, {})])
owner = Fake([(200, [], {}), (200, [{"id": "page"}], {})])
calls.wait_for_seed(k, owner, "w3-agent")
assert len(k.replies) == 1 and len(owner.replies) == 1, "returned before the seeded pages were listed"
try:
    calls.wait_for_seed(Fake([(200, {"results": []}, {})]), owner, "w3-agent", seconds=0)
except calls.RecordingError as e:
    print(e)
PY
) && [[ $output == "the new workspace's demo seed did not finish within 0 s; check the worker log" ]]; then
    pass "agent recorder waits for the new workspace's demo seed, bounded"
else
    fail "agent recorder waits for the new workspace's demo seed, bounded"
    printf '%s\n' "$output" | head -5
fi

# Ruling 139 (2): the round-trip site-overlay control compares only its own compose project's containers.
if [[ $(grep -c 'docker ps -aq --filter "label=com.docker.compose.project=$project" | sort' "$root/hercules/existing/roundtrip.sh") == 2 ]] &&
    ! grep -q 'docker ps -aq |' "$root/hercules/existing/roundtrip.sh"; then
    pass "round-trip site-overlay control ignores other projects' containers"
else
    fail "round-trip site-overlay control ignores other projects' containers"
fi

# Ruling 139 (3): the baseline render logs every failed request and does not count page-cancelled ones.
render=$root/hercules/baseline/render.mjs
if grep -q 'console.error(`REQUESTFAILED ${error} ${r.url()}`);' "$render" &&
    grep -q 'if (error !== "net::ERR_ABORTED") failed.push(r.url());' "$render"; then
    pass "baseline render logs failed requests and ignores page-cancelled ones"
else
    fail "baseline render logs failed requests and ignores page-cancelled ones"
fi

# Ruling 140 (3): setup.sh finds every service's .env.example and exits 0.
setup_dir=$tmp/setup
mkdir -p "$setup_dir/bin"
cp -- "$root/setup.sh" "$setup_dir/"
while IFS= read -r env_example; do
    mkdir -p "$setup_dir/$(dirname -- "$env_example")"
    cp -- "$root/$env_example" "$setup_dir/$env_example"
done < <(git -C "$root" ls-files -- .env.example 'apps/*/.env.example')
printf '#!/bin/sh\nexit 0\n' > "$setup_dir/bin/corepack"
cp -- "$setup_dir/bin/corepack" "$setup_dir/bin/pnpm"
chmod +x "$setup_dir/bin/corepack" "$setup_dir/bin/pnpm"
if output=$(cd "$setup_dir" && PATH=$setup_dir/bin:$PATH bash setup.sh 2>&1); then
    pass "setup.sh copies every service's env file and exits 0"
else
    fail "setup.sh copies every service's env file and exits 0"
    grep -a 'Error\|✗' <<< "$output" | head -3
fi

vendor_hosts='plane\.so|plane\.sh|github\.com/makeplane|planepowers|mailinblue\.com|imagekit\.io|plane-marketing\.s3|fonts\.(googleapis|gstatic)\.com|bootstrapcdn\.com|code\.jquery\.com|cdn\.jsdelivr\.net'
vendor_matches() {
    git -C "$1" grep -nIE "$vendor_hosts" HEAD -- apps packages turbo.json \
        ':!**/tests/**' ':!**/__tests__/**' ':!**/*.test.*' ':!apps/api/plane/tests/**'
}

if vendor_matches "$root"; then
    fail "shipped code names no vendor host"
elif [[ $? == 1 ]]; then
    pass "shipped code names no vendor host"
else
    fail "shipped code names no vendor host"
fi

vendor_fixture=$tmp/vendor
mkdir -p "$vendor_fixture/apps"
if git -C "$vendor_fixture" init -q &&
    printf '%s\n' 'https://forum.plane.so' > "$vendor_fixture/apps/vendor.txt" &&
    git -C "$vendor_fixture" add apps/vendor.txt &&
    git -C "$vendor_fixture" -c user.name=Synthetic -c user.email=fixture@example.com commit -qm fixture &&
    vendor_matches "$vendor_fixture" > "$tmp/vendor.out" &&
    grep -qF 'apps/vendor.txt:1:https://forum.plane.so' "$tmp/vendor.out"; then
    pass "vendor host guard detects the committed fixture"
else
    fail "vendor host guard detects the committed fixture"
fi

visible_copy() {
    python3 - "$1" <<'PY_COPY'
import json
from pathlib import Path
import re
import sys

def values(node, path=()):
    if isinstance(node, dict):
        for key, child in node.items():
            yield from values(child, (*path, key))
    elif isinstance(node, list):
        for index, child in enumerate(node):
            yield from values(child, (*path, str(index)))
    elif isinstance(node, str):
        yield path, node

root = Path(sys.argv[1])
bad = False
files = sorted(root.glob("*/*.json"))
if not files:
    sys.exit("No translation files found")
for file in files:
    for key, value in values(json.loads(file.read_text())):
        if file.stem == "notification" and key == ("notification", "intake", "not_included"):
            continue
        if re.search(r"\bPlane\b", value):
            print(f"{file.relative_to(root)}: {'.'.join(key)}")
            bad = True
sys.exit(bad)
PY_COPY
}

if output=$(visible_copy "$root/packages/i18n/src/locales"); then
    pass "visible copy says Hercules"
else
    fail "visible copy says Hercules"
    printf '%s\n' "$output"
fi

mkdir -p "$tmp/visible-copy/en"
printf '%s\n' '{"brand":{"greeting":"Welcome to Plane"}}' > "$tmp/visible-copy/en/common.json"
if output=$(visible_copy "$tmp/visible-copy") || [[ $output != 'en/common.json: brand.greeting' ]]; then
    fail "visible copy guard detects the planted translation"
else
    pass "visible copy guard detects the planted translation"
fi

if python3 - "$root" <<'PY_ICONS'
import json
from pathlib import Path
import struct
import sys

root = Path(sys.argv[1])
for app, name in (("web", "Hercules"), ("admin", "Hercules Admin")):
    public = root / "apps" / app / "public"
    manifest = json.loads((public / "site.webmanifest.json").read_text())
    assert manifest["name"] == manifest["short_name"] == name, app
    variants = set()
    for icon in manifest["icons"]:
        src = icon["src"]
        assert ":" not in src and not src.startswith("//") and ".." not in Path(src).parts, src
        with (public / src.lstrip("/")).open("rb") as file:
            header = file.read(24)
        assert header[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR", src
        width, height = struct.unpack(">II", header[16:])
        assert icon["sizes"] == f"{width}x{height}", src
        variants.add((icon.get("purpose", "any"), width))
    expected = {("any", 192), ("any", 512)}
    if app == "web":
        expected |= {("maskable", 192), ("maskable", 512), ("monochrome", 512)}
    assert variants == expected and len(manifest["icons"]) == len(expected), app
PY_ICONS
then
    pass "manifest icons have their declared sizes and purposes"
else
    fail "manifest icons have their declared sizes and purposes"
fi

# The stub runs the guard's own container script against a planted bundle tree, so every listed host is exercised.
bundle_hosts_test() (
    source <(sed -n '/^check_bundle_hosts() {/,/^}/p' "$root/hercules/existing/copy.sh")
    trees=$(mktemp -d "$tmp/bundle.XXXXXX")
    mkdir -p "$trees/web/assets" "$trees/admin/assets"
    printf 'fetch("/api/instances/")\n' | tee "$trees/web/assets/editor.js" > "$trees/admin/assets/index.js"
    if [[ -n $1 ]]; then printf 'const u = "https://%s/x";\n' "$1" > "$trees/web/assets/editor.js"; fi
    docker() {
        [[ $* == *'--pull never --network none'* ]] || return 2
        local script=${!#} app=admin
        [[ $* == *hercules/web:t* ]] && app=web
        sh -c "${script//\/usr\/share\/caddy\/html/$trees/$app}"
    }
    check_bundle_hosts hercules/web:t hercules/admin:t
)
bundle_missed=
for host in cdn.jsdelivr.net github.githubassets.com unpkg.com cdnjs.cloudflare.com fonts.googleapis.com fonts.gstatic.com; do
    if output=$(bundle_hosts_test "$host") ||
        [[ $output != "SI-4 FAIL product: the web bundle names $host (assets/editor.js); a third-party image or data host would load in the browser, do not push" ]]; then
        bundle_missed+=" $host"
    fi
done
if [[ -z $bundle_missed ]]; then
    pass "SI-4 rejects each listed CDN hostname in a browser bundle"
else
    fail "SI-4 rejects each listed CDN hostname in a browser bundle (missed:$bundle_missed)"
fi
if output=$(bundle_hosts_test "") && [[ $output == 'SI-4 bundle hosts: web and admin bundles name no CDN host' ]]; then
    pass "SI-4 accepts browser bundles without CDN hosts"
else
    fail "SI-4 accepts browser bundles without CDN hosts"
fi

# The stub answers like the proxy in front of the web and admin Caddies; each case breaks one property the check requires.
compression_test() (
    source <(sed -n '/^check_compression() {/,/^}/p' "$root/hercules/existing/copy.sh")
    curl() {
        local url=${!#} encoding= status='200 OK' prefix=
        [[ $url == */god-mode/* ]] && prefix=/god-mode
        [[ $* == *' -D '* ]] || { printf '<script type="module">import "%s/assets/entry.client-Ab1.js";</script><link href="%s/assets/root-Cd2.css">' "$prefix" "$prefix"; return; }
        [[ $* == *'Accept-Encoding: gzip'* ]] && encoding=gzip
        [[ $* == *'Accept-Encoding: zstd, gzip'* ]] && encoding=zstd
        [[ $url == */api/* ]] && encoding=gzip
        [[ $url == *.png ]] && encoding=
        [[ $* == *'Range: '* ]] && { status='206 Partial Content'; encoding=; }
        case $COMPRESSION_CASE:$url in
            nozstd:*.js) [[ $encoding == zstd ]] && encoding=gzip ;;
            nogzip:*.js) [[ $encoding == gzip ]] && encoding= ;;
            nocss:*.css) encoding= ;;
            range:*.js) [[ $status == 206* ]] && encoding=zstd ;;
            image:*.png) encoding=zstd ;;
            api:*/api/*) encoding=zstd ;;
            admin:*/god-mode/assets/*) encoding= ;;
            image404:*.png) status='404 Not Found' ;;
            api502:*/api/*) status='502 Bad Gateway' encoding= ;;
            js404:*/assets/entry*) status='404 Not Found' ;;
        esac
        printf 'HTTP/1.1 %s\r\n' "$status"
        [[ $status == 206* ]] && printf 'Content-Range: bytes 0-99/5000\r\n'
        [[ -n $encoding ]] && printf 'Content-Encoding: %s\r\nVary: Accept-Encoding\r\n' "$encoding"
        printf '\r\n'
    }
    check_compression http://localhost:1
)
compression_missed=
for case in nozstd nogzip nocss range image api admin image404 api502 js404; do
    if COMPRESSION_CASE=$case compression_test > "$tmp/compression-$case.txt"; then compression_missed+=" $case"; fi
    grep -q '^compression FAIL product: ' "$tmp/compression-$case.txt" || compression_missed+=" $case(message)"
done
if [[ -z $compression_missed ]]; then
    pass "the compression check rejects a missing encoding on web or admin, an encoded range, a recompressed image, API compression outside Django and a 404 or 502 answer"
else
    fail "the compression check rejects a missing encoding on web or admin, an encoded range, a recompressed image, API compression outside Django and a 404 or 502 answer (missed:$compression_missed)"
fi
if output=$(COMPRESSION_CASE= compression_test) &&
    [[ $output == 'compression: web and admin scripts and styles zstd or gzip as asked; ranges, images and the API unchanged' ]]; then
    pass "the compression check accepts the web and admin apps' encodings"
else
    fail "the compression check accepts the web and admin apps' encodings"
fi

if python3 - "$root" <<'PY_HINTS'
import re
import sys
from pathlib import Path

web = Path(sys.argv[1]) / "apps/web/components"
items = (web / "navigation/use-navigation-items.ts").read_text()
commands = (web / "power-k/config/navigation/commands.ts").read_text()
sidebar = (web / "workspace/sidebar/project-navigation.tsx").read_text()
ids = re.findall(r'commandId: "([^"]+)"', items)
assert len(set(ids)) == len(ids) == 5
for command in ids:
    assert re.search(rf'id: "{re.escape(command)}"(?:(?!\bid:).)*?\bkeySequence:', commands, re.S), command
assert re.search(r"import \{ useNavigationItems \} from", sidebar)
PY_HINTS
then
    pass "the sidebar shares the five area commands and they all have sequences"
else
    fail "the sidebar shares the five area commands and they all have sequences"
fi

deactivated_copy_test() {
    local helper
    for helper in apps/web/helpers/authentication.helper.tsx 'apps/admin/app/(all)/(home)/auth-helpers.tsx'; do
        grep -qF 'auth.deactivated.contact_email' "$root/$helper" &&
            grep -qF 'auth.deactivated.contact_admin' "$root/$helper" &&
            ! grep -qF 'Your account is deactivated' "$root/$helper" || return 1
    done
}
if deactivated_copy_test; then
    pass "both deactivated-account helpers translate their message"
else
    fail "both deactivated-account helpers translate their message"
fi

# Ruling 156 and 158: sidebar key hints only on the project Power K resolves; the area filter is not
# memoized away from the project roles.
if python3 - "$root" <<'PY_SCOPE'
import re
import sys
from pathlib import Path

web = Path(sys.argv[1]) / "apps/web/components"
sidebar = (web / "workspace/sidebar/project-navigation.tsx").read_text()
items = (web / "navigation/use-navigation-items.ts").read_text()
assert "shortcut={showKeyHint ? keyHint : undefined}" in sidebar
assert re.search(r"showKeyHints = \(projectIdFromRoute\?\.toString\(\) \?\? workItem\?\.project_id\) === projectId", sidebar)
assert "showKeyHint={showKeyHints}" in sidebar
assert "useMemo" not in items
PY_SCOPE
then
    pass "sidebar key hints follow the resolved project and areas follow project roles"
else
    fail "sidebar key hints follow the resolved project and areas follow project roles"
fi

# Ruling 159: the shortcuts list shows only what works here; the drag handle is no Tab stop; the search
# field shows focus.
if python3 - "$root" <<'PY_KEYS'
import sys
from pathlib import Path

root = Path(sys.argv[1])
shortcuts = (root / "apps/web/components/power-k/ui/modal/shortcuts-root.tsx").read_text()
handle = (root / "packages/editor/src/plugins/drag-handle.ts").read_text()
search = (root / "apps/web/components/navigation/top-nav-power-k.tsx").read_text()
assert ".getVisibleCommands(context)" in shortcuts and "command.isEnabled(context)" in shortcuts
assert "getAllCommandsWithShortcuts" not in shortcuts
assert "dragHandleElement.tabIndex = -1;" in handle and 'setAttribute("aria-hidden", "true")' in handle
assert "focus-within:border-accent-strong focus-within:ring-2" in search
PY_KEYS
then
    pass "shortcuts list, drag handle and search focus follow ruling 159"
else
    fail "shortcuts list, drag handle and search focus follow ruling 159"
fi

# Ruling 156: every pnpm RUN in the image Dockerfiles keeps Corepack's pnpm in a BuildKit cache, and pnpm's
# update check (pnpm_config_update_notifier) is off, so image builds after the first fetch nothing for Corepack.
corepack_cache_test() {
    local file run
    for file in apps/web/Dockerfile.web apps/admin/Dockerfile.admin apps/live/Dockerfile.live; do
        grep -qx 'ENV COREPACK_HOME=/corepack' "$1/$file" && grep -qx 'ENV pnpm_config_update_notifier=false' "$1/$file" || return 1
        while IFS= read -r run; do
            [[ $run == *pnpm* && $run != 'RUN corepack enable pnpm' ]] || continue
            [[ $run == *'--mount=type=cache,id=corepack,target=/corepack'* ]] || return 1
        done < <(grep '^RUN ' "$1/$file")
    done
}
corepack_dir=$tmp/corepack
mkdir -p "$corepack_dir/apps/web" "$corepack_dir/apps/admin" "$corepack_dir/apps/live"
for file in apps/web/Dockerfile.web apps/admin/Dockerfile.admin apps/live/Dockerfile.live; do
    sed 's|--mount=type=cache,id=corepack,target=/corepack pnpm turbo|pnpm turbo|' "$root/$file" > "$corepack_dir/$file"
done
if corepack_cache_test "$root" && ! corepack_cache_test "$corepack_dir"; then
    pass "image Dockerfiles cache Corepack's pnpm on every pnpm RUN"
else
    fail "image Dockerfiles cache Corepack's pnpm on every pnpm RUN"
fi

# W5.3: attachments stay in the app and the sidebar does not echo its initial state.
if grep -rq 'window\.open(' "$root/apps/web/components/issues/attachment"; then
    fail "attachment previews never open a new tab"
else
    pass "attachment previews never open a new tab"
fi
if grep -q 'onCollapsedChange' "$root/apps/web/app/(all)/[workspaceSlug]/(projects)/_sidebar.tsx"; then
    fail "workspace sidebar does not echo its initial collapse state"
else
    pass "workspace sidebar does not echo its initial collapse state"
fi

if grep -Fq 'Extensions = [WorkItemEmbedExtensionConfig]' "$root/packages/editor/src/extensions/core/without-props.ts"; then
    pass "the editor codec schema keeps work-item embeds"
else
    fail "the editor codec schema keeps work-item embeds"
fi
# While Plane v1.5.3 is the restore fallback nothing Hercules writes holds a new embed (ruling 170).
if grep -A3 '^def check_embeds(' "$root/apps/api/plane/mcp/files.py" |
    grep -Fq 'if any(signature not in existing for signature in embeds):'; then
    pass "MCP refuses new work-item embeds and keeps stored ones"
else
    fail "MCP refuses new work-item embeds and keeps stored ones"
fi
paste_missing=
for editor in apps/web/components/editor/rich-text/editor.tsx apps/web/components/editor/lite-text/editor.tsx \
    apps/web/components/pages/editor/editor-body.tsx; do
    grep -Fq 'editorProps={{ transformPastedHTML }}' "$root/$editor" || paste_missing+=" $editor"
done
if [[ -z $paste_missing ]]; then
    pass "every editable editor turns a pasted work-item embed into a link"
else
    fail "every editable editor turns a pasted work-item embed into a link (missing in:$paste_missing)"
fi

# W6.1 A, SI-6: nothing keeps page content in IndexedDB, every start deletes what an earlier version left, and
# sign-out clears the origin's storage. The SI-6 browser case in the EXIT flow proves the behaviour.
# Tracked and untracked source only: ignored build output (packages/*/dist) is not shipped source.
indexeddb_users() {
    git -C "$1" grep -nIl --untracked -e 'y-indexeddb' -e 'IndexeddbPersistence' -- apps packages pnpm-workspace.yaml pnpm-lock.yaml
}
if indexeddb_users "$root" > "$tmp/idb.out"; then
    fail "nothing imports y-indexeddb"
    head -3 "$tmp/idb.out"
else
    pass "nothing imports y-indexeddb"
fi
mkdir -p "$tmp/idb-plant/packages/editor"
git init -q "$tmp/idb-plant"
printf 'import { IndexeddbPersistence } from "y-indexeddb";\n' > "$tmp/idb-plant/packages/editor/use.ts"
if indexeddb_users "$tmp/idb-plant" > /dev/null; then
    pass "y-indexeddb guard detects the planted import"
else
    fail "y-indexeddb guard detects the planted import"
fi
if grep -Fq 'indexedDB.deleteDatabase(name)' "$root/apps/web/app/entry.client.tsx" &&
    grep -Fq "response[\"Clear-Site-Data\"] = '\"storage\"'" "$root/apps/api/plane/authentication/views/app/signout.py"; then
    pass "web start deletes leftover databases and sign-out clears site storage"
else
    fail "web start deletes leftover databases and sign-out clears site storage"
fi

# W6.1 B: install surfaces. Manifests with id and scope in the canvas colour, the service worker that only removes
# itself and its caches, one viewport meta per app, theme-color for light and dark, and no app HTML for missing files.
if python3 - "$root" <<'PY_INSTALL'
import json
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
light, dark = re.search(r'THEME_COLOR = \{ light: "(#[0-9a-f]{6})", dark: "(#[0-9a-f]{6})" \}',
                        (root / "packages/constants/src/metadata.ts").read_text()).groups()
for app, path in (("web", "/"), ("admin", "/god-mode/")):
    manifest = json.loads((root / "apps" / app / "public/site.webmanifest.json").read_text())
    assert (manifest["id"], manifest["start_url"], manifest["scope"]) == (path, path, path), app
    assert manifest["theme_color"] == manifest["background_color"] == light, app
    root_tsx = (root / "apps" / app / "app/root.tsx").read_text()
    for value, scheme in (("light", "light"), ("dark", "dark")):
        meta = f'<meta name="theme-color" content={{THEME_COLOR.{value}}} media="(prefers-color-scheme: {scheme})" />'
        assert meta in root_tsx, (app, scheme)
    viewports = [f for f in (root / "apps" / app / "app").rglob("*.tsx") if re.search(r"name[=:] *\"viewport\"", f.read_text())]
    assert viewports == [root / "apps" / app / "app/root.tsx"], (app, viewports)
public = root / "apps/web/public"
worker = (public / "sw.js").read_text()
assert "self.registration.unregister()" in worker and "caches.delete(key)" in worker, "sw.js"
assert not re.search(r'addEventListener\("fetch"|importScripts|precache', worker), "sw.js serves or imports"
assert not list(public.glob("workbox-*")) and not (public / "sw.js.map").exists(), "workbox files"
caddy = (root / "apps/web/caddy/Caddyfile").read_text()
assert caddy.index("@missing_file {") < caddy.index("try_files {path} /index.html"), "Caddy missing-file rule"
assert "path *.json *.js *.map *.ico *.txt *.xml *.webmanifest" in caddy, "Caddy missing-file paths"
PY_INSTALL
then
    pass "install surfaces: manifests, unregistering service worker, one viewport, theme-color, missing files"
else
    fail "install surfaces: manifests, unregistering service worker, one viewport, theme-color, missing files"
fi

# The all-in-one image serves the web app through apps/proxy/Caddyfile.aio.ce: a missing file gets 404 there too.
if python3 - "$root" <<'PY_AIO'
import sys
from pathlib import Path

caddy = (Path(sys.argv[1]) / "apps/proxy/Caddyfile.aio.ce").read_text()
web = caddy[caddy.index("handle_path /* {"):]
web = web[:web.index("\n    }\n")]
assert "root * /app/web" in web, "web block"
rule = web.index("@missing_file {")
assert rule < web.index("try_files {path} {path}/ /index.html"), "missing-file rule after the SPA fallback"
matcher = web[rule:web.index("}", rule)]
assert "path *.json *.js *.map *.ico *.txt *.xml *.webmanifest" in matcher and "not file" in matcher, matcher
assert "handle @missing_file {" in web and "respond 404" in web, "missing-file handler"
PY_AIO
then
    pass "all-in-one proxy: a missing web file gets 404, not the app"
else
    fail "all-in-one proxy: a missing web file gets 404, not the app"
fi

# W6.2: standalone ergonomics. In an installed app a link with target="_blank" leaves the app (a browser view on a
# phone), so app routes open in place. target="_blank" stays only on external or file URLs and on controls labelled
# «Open in new tab». ControlLink's default only serves Ctrl/Cmd-click (a plain tap is routed in the app).
links_guard() {
    python3 - "$1" <<'PY_LINKS'
import pathlib, re, sys
root = pathlib.Path(sys.argv[1]) / "apps/web"
# href expressions that hold someone's external link or a stored file, never an app route
external = {"linkDetail.url", "link.url", "`${activity.new_value}`", "`${activity.old_value}`", "href", "rowData?.url",
            "service?.url", "assetDownloadSrc"}
bad = []
for path in sorted(p for d in ("app", "components", "hooks", "layouts", "lib") for p in (root / d).rglob("*.tsx")):
    text = path.read_text()
    for m in re.finditer(r'target(=|: )(\{[^}\n]*)?"_blank"', text):
        start = max(text.rfind("<", 0, m.start()), text.rfind("{ label", 0, m.start()))
        end = text.find(">", m.end())
        tag = text[start:end if end > 0 else m.end() + 400]
        if "open_in_new_tab" in tag:
            continue
        href = re.search(r'href(?:=\{|: )(`[^`]*`|[^\s},]+)', tag)
        expr = href.group(1) if href else None
        if expr not in external:
            bad.append(f"{path.relative_to(root.parent.parent)}:{text.count(chr(10), 0, m.start()) + 1} href={expr}")
print("\n".join(bad))
sys.exit(1 if bad else 0)
PY_LINKS
}
if links_guard "$root" > "$tmp/links.out"; then
    pass "internal links open in the app (no target=_blank on app routes)"
else
    fail "internal links open in the app (no target=_blank on app routes)"
    head -5 "$tmp/links.out"
fi
mkdir -p "$tmp/links-plant/apps/web/components"
printf '<a href={`/${workspaceSlug}/projects/`} target="_blank" rel="noopener noreferrer">x</a>\n' > "$tmp/links-plant/apps/web/components/plant.tsx"
if links_guard "$tmp/links-plant" > /dev/null; then
    fail "internal-link guard detects a planted target=_blank on an app route"
else
    pass "internal-link guard detects a planted target=_blank on an app route"
fi
# Safe areas and the keyboard: the shell and Propel's fixed overlays keep out of the notch and home indicator, Chrome
# resizes the page above the keyboard, nothing inside the shell is sized to the whole screen, and no picker forces the camera.
if python3 - "$root" <<'PY_STANDALONE'
import pathlib, re, sys
web = pathlib.Path(sys.argv[1]) / "apps/web"
root_tsx = (web / "app/root.tsx").read_text()
assert "viewport-fit=cover" in root_tsx and "interactive-widget=resizes-content" in root_tsx, "viewport meta"
css = (web / "styles/globals.css").read_text()
shell = css[css.index("[data-app-shell] {"):]
assert "var(--app-height, 100dvh)" in shell.split("}")[0] and "env(safe-area-inset-bottom)" in shell.split("}")[0], "shell rule"
assert '[data-base-ui-portal] > .fixed.inset-0:has(> [role="dialog"], > [role="alertdialog"])' in css, "dialog insets"
assert '[data-base-ui-portal] > [role="region"][aria-live]' in css, "toast insets"
assert "data-app-shell" in (web / "app/layout.tsx").read_text(), "shell marker"
full = [f"{p.relative_to(web)}:{n}" for d in ("app", "components", "layouts", "lib") for p in (web / d).rglob("*.tsx")
        for n, line in enumerate(p.read_text().splitlines(), 1)
        if re.search(r'(?<![:\w-])(h-screen|w-screen)\b', line)]
assert not full, f"full-screen size inside the shell: {full}"
capture = [str(p) for d in ("apps/web", "packages/editor/src") for p in (pathlib.Path(sys.argv[1]) / d).rglob("*.tsx") if re.search(r'\bcapture[=:]', p.read_text())]
assert not capture, f"forced camera capture: {capture}"
PY_STANDALONE
then
    pass "standalone: viewport cover and resizes-content, safe-area shell and overlays, no full-screen boxes, no forced capture"
else
    fail "standalone: viewport cover and resizes-content, safe-area shell and overlays, no full-screen boxes, no forced capture"
fi

# Ruling 187 (1): the states React renders instead of the app shell (the prerendered loading screen, the root error page,
# and the instance loading, maintenance and not-ready screens) take the shell's size and safe-area padding through the
# same data-app-shell rule, instead of a full-screen class or a height that collapses under an unsized body.
outside_shell_guard() {
    python3 - "$1" <<'PY_OUTSIDE_SHELL'
import pathlib, re, sys
web = pathlib.Path(sys.argv[1]) / "apps/web"
root_tsx = (web / "app/root.tsx").read_text()
wrapper = (web / "lib/wrappers/instance-wrapper.tsx").read_text()
missing = [name for name in ("HydrateFallback", "ErrorBoundary")
           if "data-app-shell" not in root_tsx.split(f"export function {name}(")[1].split("\nexport ")[0]]
missing += [name for name in ("LogoSpinner", "MaintenanceView", "InstanceNotReady")
            if not re.search(r"<div data-app-shell[^>]*>\s*<" + name + r"\b", wrapper)]
print(" ".join(missing))
sys.exit(1 if missing else 0)
PY_OUTSIDE_SHELL
}
if outside_shell_guard "$root" > "$tmp/outside-shell.out"; then
    pass "states shown instead of the shell take its size and safe-area padding"
else
    fail "states shown instead of the shell take its size and safe-area padding: $(<"$tmp/outside-shell.out")"
fi
mkdir -p "$tmp/outside-shell-plant/apps/web/app" "$tmp/outside-shell-plant/apps/web/lib/wrappers"
cp -- "$root/apps/web/app/root.tsx" "$tmp/outside-shell-plant/apps/web/app/"
sed 's|<div data-app-shell>|<div>|' "$root/apps/web/lib/wrappers/instance-wrapper.tsx" \
    > "$tmp/outside-shell-plant/apps/web/lib/wrappers/instance-wrapper.tsx"
if outside_shell_guard "$tmp/outside-shell-plant" > /dev/null; then
    fail "outside-shell guard detects a planted maintenance screen without the shell sizing"
else
    pass "outside-shell guard detects a planted maintenance screen without the shell sizing"
fi

# Ruling 188: compat.sh gives the disposable copy's web service an explicit static-asset budget in copy.yml (so every
# start, switch and restart keeps it), right after prepare_copy writes copy.yml and before any service starts; it fails
# when copy.yml has no web line to change; the product default in the Caddyfile stays 3000.
compat_budget_test() (
    local dir=$tmp/compat-budget file=$root/hercules/compat/compat.sh block prepare budget up
    mkdir -p "$dir"
    block=$(sed -n '/^compat_asset_budget=/,/die "could not set/p' "$file")
    prepare=$(grep -n '^prepare_copy$' "$file" | cut -d: -f1)
    budget=$(grep -n '^compat_asset_budget=' "$file" | cut -d: -f1)
    up=$(grep -n '^dc plane up ' "$file" | head -1 | cut -d: -f1)
    [[ $prepare =~ ^[0-9]+$ && $budget =~ ^[0-9]+$ && $up =~ ^[0-9]+$ ]] && ((prepare < budget && budget < up)) || return 1
    grep -Fxq '  web: *hosts' "$root/hercules/existing/copy.sh" || return 1
    grep -Fq 'events {$WEB_ASSET_RATE_LIMIT:3000}' "$root/apps/web/caddy/Caddyfile" || return 1
    state=$dir
    die() { printf 'error: %s\n' "$*" >&2; return 1; }
    printf 'services:\n  web: *hosts\n  admin: *hosts\n' > "$dir/copy.yml"
    eval "$block" || return 1
    [[ $(<"$dir/copy.yml") == $'services:\n  web: {<<: *hosts, environment: {WEB_ASSET_RATE_LIMIT: "20000"}}\n  admin: *hosts' ]] || return 1
    printf 'services:\n  admin: *hosts\n' > "$dir/copy.yml"
    ! eval "$block" 2>/dev/null
)
if compat_budget_test; then
    pass "compat sets the copy's web asset budget before any service starts; the product default stays 3000"
else
    fail "compat sets the copy's web asset budget before any service starts; the product default stays 3000"
fi

workspace_spinner_guard() {
    grep -Fq 'allWorkspaces === undefined || (loader && !currentWorkspaceInfo)' "$1"
}
wrapper=$root/apps/web/layouts/auth-layout/workspace-wrapper.tsx
sed 's/(loader \&\& !currentWorkspaceInfo)/loader/' "$wrapper" > "$tmp/spinner-control.tsx"
if workspace_spinner_guard "$wrapper" && ! workspace_spinner_guard "$tmp/spinner-control.tsx"; then
    pass "workspace spinner appears only before the first permission answer"
else
    fail "workspace spinner appears only before the first permission answer"
fi

# The web views use the optional header adapter, with the MCP store unchanged.
idem_path=apps/api/plane/mcp/idempotency.py
if grep -Fq 'return idempotent_create(' "$root/apps/api/plane/app/views/issue/comment.py" &&
   grep -Fq 'return idempotent_create(' "$root/apps/api/plane/app/views/issue/base.py" &&
   git -C "$root" show "44c7e3c5c93107e118fbb644acedb786ec585744:$idem_path" | cmp -s - "$root/$idem_path"; then
    pass "web creates use the unchanged MCP idempotency store"
else
    fail "web creates use the unchanged MCP idempotency store"
fi

draft_storage_guard() {
    grep -Eq '\b(localStorage|sessionStorage|indexedDB)\b' "$@"
    [[ $? -eq 1 ]]
}
printf 'localStorage.setItem("draft", "synthetic");\n' > "$tmp/draft-storage-control.ts"
if draft_storage_guard "$root/apps/web/lib/session.ts" "$root/apps/web/lib/unsaved-work.ts" \
   "$root/apps/web/components/auth-screens/session-expired-dialog.tsx" &&
   ! draft_storage_guard "$tmp/draft-storage-control.ts"; then
    pass "session drafts are kept in memory"
else
    fail "session drafts are kept in memory"
fi

# W7.4a, ruling 213 (1): the walks wait for the event each case asserts. A fixed sleep stays only for one of two
# reasons, named first in its «kept:» note on its line or the line above: «window» (nothing may happen in it) or
# «no marker» (the precondition has nothing to wait for). «poll:» marks a bounded wait's interval or ceiling (ruling
# 215); until()'s poll interval is the one other sleep.
unmarked_sleeps() {
    awk '/sleep\(|waitForTimeout\(/ && !/^ *await sleep\(100\);$/ && !/^const sleep =/ {
            note = /kept:|poll:/ ? $0 : prev
            if (note !~ /kept: (window|no marker):|poll:/) print FILENAME ":" FNR ": " $0
        }
        {prev = $0}' "$@"
}
printf '%s\n' 'await sleep(2500);' 'await page.waitForTimeout(13000);' 'await sleep(500); // kept: no end event' \
    '// kept: the window matters' 'await sleep(900);' 'await sleep(1); // kept: window: ok' \
    '// kept: no marker: ok' 'await sleep(2);' 'await sleep(3); // poll: ok' > "$tmp/unmarked-sleep.mjs"
if [[ -z $(unmarked_sleeps "$root/hercules/agent/faults.mjs" "$root/hercules/agent/si6.mjs" "$root/hercules/agent/human.mjs") &&
      $(unmarked_sleeps "$tmp/unmarked-sleep.mjs" | cut -d: -f2 | paste -sd ' ') == '1 2 3 5' ]]; then
    pass "walks wait for events; every fixed sleep left is kept for a named reason (window or no marker)"
else
    fail "walks wait for events; every fixed sleep left is kept for a named reason (window or no marker)"
    unmarked_sleeps "$root/hercules/agent/faults.mjs" "$root/hercules/agent/si6.mjs" "$root/hercules/agent/human.mjs" "$tmp/unmarked-sleep.mjs" | head -8
fi

# HERC-COMPAT-005 (ruling 250 (8)): origin B's two loads around the guest sign-in wait for the app's route away
# from «/», bounded, never for network idle.
si6_b=$(sed -n '/^  \/\/ 6. Origin B:/,/^  await sleep(1500);/p' "$root/hercules/agent/si6.mjs")
if [[ $(grep -c 'bAfter.goto(B + .*waitUntil: "domcontentloaded" })' <<< "$si6_b") == 2 &&
      $(grep -c 'await until(() => bAfter.evaluate(() => location.pathname !== "/"), 15000);' <<< "$si6_b") == 2 &&
      $(grep -c networkidle <<< "$si6_b") == 0 ]]; then
    pass "SI-6 origin B waits for the route away from / around the guest sign-in, not for network idle"
else
    fail "SI-6 origin B waits for the route away from / around the guest sign-in, not for network idle"
fi

# Ruling 215 (2): SI-6 times the sibling's socket close that follows the sign-out click; a close before the click (an
# editor reconnect) is ignored, and the replacement socket's close is the one timed.
if output=$(node --input-type=module -e "
const handlers = {};
const sibling = { on: (event, handler) => { handlers[event] = handler; } };
$(sed -n '/^  let opened = false;$/,/^  await sibling.goto/p' "$root/hercules/agent/si6.mjs" | sed '$d')
const socket = () => {
  const on = {};
  return { url: () => 'ws://127.0.0.1/live/x', on: (event, handler) => { on[event] = handler; }, close: () => on.close() };
};
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const first = socket();
handlers.websocket(first);
first.close();
await pause(30);
const second = socket();
handlers.websocket(second);
afterClick = Date.now();
await pause(20);
second.close();
await closing;
const closedIn = browserClosedAt - afterClick;
console.log(opened && closedIn >= 15 && closedIn <= 1000 ? 'ok' : 'closedIn=' + closedIn);
" 2>&1) && [[ $output == ok ]]; then
    pass "SI-6 times the socket close after the sign-out click, not a reconnect before it"
else
    fail "SI-6 times the socket close after the sign-out click, not a reconnect before it"
    printf '%s\n' "$output" | head -5
fi

# W7.4a: the lane schedule. compat starts with the API lane, before the host lane ends; the gate waits for both
# background lanes before the verdict.
schedule_test() (
    local log=$tmp/schedule.log
    : > "$log"
    note() { printf '%s\n' "$1" >> "$log"; }
    api_lane() { note api-start; sleep 0.3; note api-end; }
    compat_lane() { note compat-start; sleep 0.6; note compat-end; }
    rec=$tmp/schedule-rec; mkdir -p "$rec"
    host_lane() { note host-start; sleep 0.1; note host-end; }
    eval "$(sed -n '/^step=checks$/,/^compat_pid=$/p' "$checker")"
    note verdict
    cat "$log"
)
order=$(schedule_test | tr '\n' ' ')
pos() { local i=0 w; for w in $order; do [[ $w == "$1" ]] && { echo "$i"; return; }; i=$((i+1)); done; echo 99; }
if (( $(pos compat-start) < $(pos host-end) && $(pos api-end) < $(pos verdict) && $(pos compat-end) < $(pos verdict) )); then
    pass "compat runs beside the API lane; the verdict waits for both"
else
    fail "compat runs beside the API lane; the verdict waits for both"
    echo "$order"
fi

# The baseline shares test.sh's lock. Both background results must be ready when the host lane ends.
host_jobs_test() (
    local slow=$1 level=${2:-0} renice_fails=${3:-0}
    local src=$tmp/host-jobs-$slow-$level-$renice_fails
    local scan=$src rec=$src/record docker_ready=true host_python=Python
    local trivy_pin= db= trivy= tools= node_pin= pnpm_version= uv_pin= base=
    local pnpm=(false) uv=(false)
    mkdir -p "$rec" "$src/apps/api"
    eval "$(sed -n '/^status() {$/,/^}/p; /^host_lane() ($/,/^)/p' "$checker")"
    ps() { [[ $1 == -o && $2 == ni= && $3 == -p ]] && printf '%s\n' "$level"; }
    renice() {
        [[ $* == "-n 10 -p $BASHPID" ]] || return 1
        touch "$rec/reniced"
        (( ! renice_fails ))
    }
    run() {
        if (( level < 10 )); then
            [[ -f $rec/reniced ]] || return 1
        else
            [[ ! -e $rec/reniced ]] || return 1
        fi
        if [[ $1 == install ]]; then
            status "$1" PENDING 0 "stub"
        else
            if [[ $1 == trivy ]]; then sleep 0.2; fi
            [[ $1 != tests ]] || sleep 0.1
            status "$1" ok 0 "stub"
        fi
    }
    semgrep_job() {
        [[ -s $rec/trivy.status ]] || return 1
        [[ $slow != semgrep ]] || sleep 0.5
        status semgrep ok 0 "stub"
    }
    baseline_job() {
        [[ -s $rec/tests.status ]] || return 1
        [[ $slow != baseline ]] || sleep 0.5
        status baseline ok 0 "stub"
    }
    set -e
    host_lane
    set +e
    grep -q '^semgrep ok ' "$rec/semgrep.status" && grep -q '^baseline ok ' "$rec/baseline.status"
)
host_jobs_test semgrep 0; h1=$?
host_jobs_test baseline 0; h2=$?
host_jobs_test semgrep 15; h3=$?
host_jobs_test baseline 15; h4=$?
host_jobs_test semgrep 0 1; h5=$?
if (( h1 == 0 && h2 == 0 && h3 == 0 && h4 == 0 && h5 == 0 )); then
    pass "host checks raise niceness to 10 when lower, keep 15, never fail on renice, run Semgrep after Trivy, start baseline after test.sh and wait for both background results"
else
    fail "host checks raise niceness to 10 when lower, keep 15, never fail on renice, run Semgrep after Trivy, start baseline after test.sh and wait for both background results"
fi

semgrep_demote_test() (
    local rec=$tmp/semgrep-demote semgrep_pin=1.190.0 rules_pin=rules rules=$tmp/semgrep-rules
    local -a semgrep=(semgrep_stub)
    mkdir -p "$rec"
    semgrep_stub() { printf '%s\n' "$semgrep_pin"; }
    status() { printf '%s %s %ss %s | %s\n' "$1" "$2" "$3" "$4" "${5:-}" > "$rec/$1.status"; }
    run() { printf 'semgrep FAIL 1s semgrep=1.190.0 | stub failure\n' > "$rec/semgrep.status"; }
    eval "$(sed -n '/^semgrep_job() {$/,/^}$/p' "$checker")"
    semgrep_job
    [[ $(cut -d' ' -f1-2 "$rec/semgrep.status") == "semgrep PENDING" ]] &&
        grep -q '| stub failure' "$rec/semgrep.status"
)
if semgrep_demote_test; then
    pass "Semgrep failures are demoted to PENDING"
else
    fail "Semgrep failures are demoted to PENDING"
fi

baseline_interrupt_test() (
    local sig=$1 dir=$tmp/baseline-interrupt-$1 log lock gate
    log=$dir/log
    lock=/tmp/hercules-baseline-$UID.lock
    mkdir -p "$dir/rec" "$dir/hercules/baseline"
    cat > "$dir/hercules/baseline/run.sh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
exec 9>>"/tmp/hercules-baseline-$UID.lock"
flock -n 9 || exit 1
cleanup() { trap - EXIT; echo cleanup-begin >> "$LOG"; sleep 0.4; echo cleanup-done >> "$LOG"; }
trap cleanup EXIT
trap 'echo runsh-INT >> "$LOG"; exit 130' INT
trap 'echo runsh-TERM >> "$LOG"; exit 143' TERM
echo runsh-start >> "$LOG"
sleep 3
echo runsh-completed >> "$LOG"
SH
    cat > "$dir/gate.sh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
dir=$1 checker=$2
export LOG=$dir/log
echo $$ > "$dir/pgid"
cd "$dir"
rec=$dir/rec work=$dir step=checks api_pid= compat_pid= docker_version=stub node_pin=stub
status() { printf '%s %s %ss %s | %s\n' "$1" "$2" "$3" "$4" "${5:-}" > "$rec/$1.status"; }
run() {
    local name=$1 versions=$2 details=$3 verdict=ok
    shift 3
    ( "$@" ) > "$rec/$name.log" 2>&1 || verdict=FAIL
    printf '%s %s %ss %s | %s\n' "$name" "$verdict" 0 "$versions" "$details" > "$rec/$name.status"
}
eval "$(sed -n '/^finish() {$/,/^}$/p; /^baseline_job() {$/,/^}$/p' "$checker")"
trap finish EXIT
trap 'exit 1' INT TERM
host_lane() (
    local baseline_pid=
    trap 'wait ${baseline_pid:+"$baseline_pid"} || :; echo host-waited >> "$LOG"' EXIT
    baseline_job &
    baseline_pid=$!
    sleep 10
)
host_lane
echo main-after-host >> "$LOG"
SH
    setsid env --default-signal=INT --default-signal=TERM bash "$dir/gate.sh" "$dir" "$checker" 2>>"$log" &
    gate=$!
    for _ in {1..200}; do
        [[ -s $dir/pgid && -s $log ]] && grep -q '^runsh-start$' "$log" && break
        sleep 0.02
    done
    kill -"$sig" -- "-$(cat "$dir/pgid")" 2>/dev/null
    wait "$gate" || :
    grep -q '^FAILED at checks ' "$log" || return 1
    awk '/^cleanup-done$/{c=NR} /^FAILED at checks /{r=NR} END{exit !(c && r && c < r)}' "$log" || return 1
    if [[ $sig == INT ]]; then
        grep -q '^runsh-INT$' "$log" && ! grep -q '^runsh-completed$' "$log" || return 1
    else
        grep -q '^runsh-TERM$' "$log" || return 1
    fi
    exec 8>>"$lock"
    flock -n 8
)
if baseline_interrupt_test TERM && baseline_interrupt_test INT; then
    pass "an interrupted gate waits for the baseline to release its lock and finish cleanup before reporting; Ctrl-C stops the baseline"
else
    fail "an interrupted gate waits for the baseline to release its lock and finish cleanup before reporting; Ctrl-C stops the baseline"
fi

# W7.4a: lint-diff lints every file added, changed or renamed in BASE..SHA (new path), never a deleted file or one
# outside the range, and calls no linter for an empty list (oxlint with no paths would lint the whole tree).
lint_diff_test() (
    local repo=$tmp/lint-diff
    git init -q "$repo" && cd "$repo" || exit 1
    git config user.email t@example.test && git config user.name t
    printf 'a\n' > keep.ts && printf 'b\n' > gone.ts && printf 'c\n' > move.ts && printf 'd\n' > outside.ts && printf 'e\n' > notes.md
    git add -A && git commit -qm base
    base=$(git rev-parse HEAD)
    printf 'a2\n' > keep.ts && git rm -q gone.ts && git mv move.ts moved.mjs && printf 'n\n' > new.tsx && printf 'e2\n' > notes.md
    git add -A && git commit -qm change
    sha=$(git rev-parse HEAD)
    root=$repo rec=$tmp/lint-diff-rec
    mkdir -p "$rec"
    pnpm=(stub_pnpm)
    stub_pnpm() { printf '%s\n' "$*" >> "$tmp/lint-diff.args"; }
    eval "$(sed -n '/^lint_diff() {$/,/^}$/p' "$checker")"
    : > "$tmp/lint-diff.args"
    lint_diff
    base=$sha
    lint_diff
    cat "$tmp/lint-diff.args"
)
lint_out=$(lint_diff_test 2>&1)
if [[ $lint_out == $'files=3\nfiles=0\nexec oxlint --deny-warnings -- keep.ts moved.mjs new.tsx' ]]; then
    pass "lint-diff lints added, changed and renamed files in BASE..SHA only"
else
    fail "lint-diff lints added, changed and renamed files in BASE..SHA only"
    printf '%s\n' "$lint_out"
fi

# Ruling 215 (1): with the remote head as BASE, a merge or an ancestry-preserving rebase of upstream brings upstream's
# files into BASE..SHA. lint-diff lints only files Hercules commits touched (commits not reachable from the upstream
# remote or an upstream-* tag), so an upstream warning passes and a Hercules warning still fails. Without upstream
# refs the merge lints the upstream file and fails (the control). Ruling 214 (2): the record names every lint config
# changed in the range and every disable comment added to a linted file. The stub linter fails on a WARN marker.
lint_history_test() (
    local repo=$tmp/lint-history
    git init -q -b main "$repo" && cd "$repo" || exit 1
    git config user.email t@example.test && git config user.name t
    printf 'export const a = 1;\n' > initial.ts && printf '{}\n' > .oxlintrc.json
    git add -A && git commit -qm initial
    initial=$(git rev-parse HEAD)
    git switch -qc up
    printf 'WARN\n// eslint-disable-next-line\n' > upstream.ts && git add -A && git commit -qm upstream
    upstream=$(git rev-parse HEAD)
    git switch -q main
    printf 'export const c = 3;\n' > candidate.ts && git add -A && git commit -qm candidate
    git branch candidate
    git merge -q --no-ff up -m merge
    merged=$(git rev-parse HEAD)
    printf 'WARN\n' > hercules.ts && git add -A && git commit -qm hercules-warning
    warned=$(git rev-parse HEAD)
    git switch -q candidate && git rebase -q up
    rebased=$(git rev-parse HEAD)
    printf '{"rules": {}}\n' > .oxlintrc.json && mkdir pkg && printf '{}\n' > pkg/.oxlintrc.json
    printf '// oxlint-disable-next-line no-unused-vars\nexport const c = 3;\n' > candidate.ts
    git add -A && git commit -qm policy
    policy=$(git rev-parse HEAD)
    git switch -q --detach
    git branch -qD up candidate
    root=$repo rec=$tmp/lint-history-rec
    mkdir -p "$rec"
    pnpm=(stub_pnpm)
    stub_pnpm() { shift 4; printf '%s\n' "$*"; ! grep -qs WARN -- "$@"; }
    eval "$(sed -n '/^lint_diff() {$/,/^}$/p' "$checker")"
    case_() { local rc=0; base=$2 sha=$3; git checkout -q --detach "$sha"; ( lint_diff ) > "$rec/$1.out" 2>&1 || rc=$?
        printf '%s rc=%s %s policy=%s\n' "$1" "$rc" "$(tail -n1 "$rec/$1.out")" "$(cat "$rec/lint-policy.txt")"; }
    case_ no-upstream-ref "$initial" "$merged"
    git update-ref refs/remotes/upstream/main "$upstream"
    case_ merge "$initial" "$merged"
    case_ hercules-warning "$initial" "$warned"
    git update-ref -d refs/remotes/upstream/main
    git tag upstream-v9 "$upstream"
    case_ rebase "$initial" "$rebased"
    case_ policy "$initial" "$policy"
)
lint_history=$(lint_history_test 2>&1)
expected_history='no-upstream-ref rc=1 candidate.ts upstream.ts policy=disable-comments=upstream.ts(1)
merge rc=0 candidate.ts policy=
hercules-warning rc=1 candidate.ts hercules.ts policy=
rebase rc=0 candidate.ts policy=
policy rc=0 candidate.ts policy=lint-config=.oxlintrc.json,pkg/.oxlintrc.json disable-comments=candidate.ts(1)'
if [[ $lint_history == "$expected_history" ]]; then
    pass "lint-diff passes an upstream merge or rebase, fails a Hercules warning and names lint policy changes"
else
    fail "lint-diff passes an upstream merge or rebase, fails a Hercules warning and names lint policy changes"
    printf '%s\n' "$lint_history"
fi

# W7.4a, HERC-SEMGREP-001: the scan gives each rule 30 s per file, so host load cannot leave it unclean.
if grep -Eq -- '--timeout 30 --severity ERROR' "$checker"; then
    pass "semgrep allows each rule 30 s per file"
else
    fail "semgrep allows each rule 30 s per file"
fi


# W7.4b: the repository's build path is offline. build.sh checks the docker driver and every local base image by ID
# before building, passes the bases as plain tags, gives every build a dead proxy (predefined proxy arguments keep
# BuildKit's cache keys), Corepack's offline switches and web, admin and live the gate cache's lockfile verification
# records, and builds the backend from the candidate's source on the recorded backend runtime; --refresh is the one
# networked build, uses the stock Dockerfiles and exports new records; a failed offline build names --refresh.
offline_build_test() (
    local dir=$tmp/offline-build sha calls name line arg
    mkdir -p "$dir/bin" "$dir/cache/hercules-check/pnpm-verified/"{web,admin,live}
    for name in web admin live; do
        printf '{}\n' > "$dir/cache/hercules-check/pnpm-verified/$name/lockfile-verified.jsonl"
    done
    sha=$(git -C "$root" rev-parse HEAD)
    sed -n 's/^    "\(hercules-base\/[^ ]*\) \(sha256:[0-9a-f]*\) .*"$/\1 \2/p' "$root/hercules/existing/build.sh" > "$dir/bases.txt"
    [[ $(wc -l < "$dir/bases.txt") == 4 ]] || return 1
    cat > "$dir/bin/docker" <<'FAKE'
#!/usr/bin/env bash
if [[ $1 == buildx ]]; then echo "Driver: ${FAKE_DRIVER:-docker}"; exit 0; fi
if [[ $1 == image ]]; then
    case $4 in
        '{{.Id}}') [[ $5 != "${FAKE_MISSING:-}" ]] && awk -v ref="$5" '$1 == ref {print $2; f=1} END {exit !f}' "$FAKE_BASES" ;;
        '{{index .Config.Labels "org.opencontainers.image.revision"}}') echo "$FAKE_REVISION" ;;
        *) echo "sha256:fake $FAKE_SHA" ;;
    esac
    exit
fi
printf '%s\n' "$*" >> "$FAKE_LOG"
[[ -z ${FAKE_FAIL:-} || " $* " != *" -t "${FAKE_IMAGES:-hercules}"/$FAKE_FAIL:"* ]]
FAKE
    chmod +x "$dir/bin/docker"
    export FAKE_SHA=$sha FAKE_REVISION=$sha FAKE_BASES=$dir/bases.txt FAKE_LOG=$dir/calls.txt XDG_CACHE_HOME=$dir/cache PATH=$dir/bin:$PATH
    bash "$root/hercules/existing/build.sh" HEAD "$dir/out1" > "$dir/out1.log" 2>&1 || return 1
    calls=$(<"$dir/calls.txt")
    [[ $(grep -c '^build ' <<< "$calls") == 5 ]] || return 1
    while IFS= read -r line; do
        for arg in HTTP_PROXY=http://127.0.0.1:1 http_proxy=http://127.0.0.1:1 HTTPS_PROXY=http://127.0.0.1:1 \
            https_proxy=http://127.0.0.1:1 ALL_PROXY=http://127.0.0.1:1 all_proxy=http://127.0.0.1:1 NO_PROXY= no_proxy= \
            NODE_IMAGE=hercules-base/node-index:22-alpine CADDY_BUILDER_IMAGE=hercules-base/caddy-builder:2.11.7-alpine \
            CADDY_IMAGE=hercules-base/caddy-index:2.11.4-alpine COREPACK_ENABLE_NETWORK=0 NODE_USE_ENV_PROXY=1; do
            [[ $line == *"--build-arg $arg "* ]] || return 1
        done
        [[ $line != *--network* && $line != *@sha256:* ]] || return 1
    done <<< "$calls"
    for name in web admin live; do
        grep -q -- "--build-context pnpm-verified=$dir/cache/hercules-check/pnpm-verified/$name .* -t hercules/$name:" <<< "$calls" || return 1
    done
    ! grep -E -- '-t hercules/(backend|proxy):' <<< "$calls" | grep -q pnpm-verified || return 1
    grep -q -- "-t hercules/backend:${sha:0:12} -f $dir/out1/Dockerfile.backend .*APP_VERSION=hercules-${sha:0:12} apps/api\$" <<< "$calls" || return 1
    [[ $(head -n1 "$dir/out1/Dockerfile.backend") == 'FROM hercules-base/backend:1e494959c150' ]] || return 1
    : > "$dir/calls.txt"
    bash "$root/hercules/existing/build.sh" --refresh HEAD "$dir/out2" > "$dir/out2.log" 2>&1 || return 1
    calls=$(<"$dir/calls.txt")
    ! grep -Eq '127.0.0.1:1|hercules-base|COREPACK_ENABLE_NETWORK' <<< "$calls" || return 1
    grep -q -- '-t hercules/backend:.* -f apps/api/Dockerfile.api ' <<< "$calls" || return 1
    [[ $(grep -c -- "--target pnpm-record --output type=local,dest=$dir/cache/hercules-check/pnpm-verified/" <<< "$calls") == 3 ]] || return 1
    : > "$dir/calls.txt"
    ! FAKE_FAIL=live bash "$root/hercules/existing/build.sh" HEAD "$dir/out3" > "$dir/out3.log" 2>&1 || return 1
    grep -q "error: the live image needs something BuildKit has not cached (log: $dir/out3/build-live.log).*build.sh --refresh" "$dir/out3.log" || return 1
    # A missing base or another builder driver stops build.sh before any build, naming the base or the driver.
    : > "$dir/calls.txt"
    ! FAKE_MISSING=hercules-base/caddy-index:2.11.4-alpine bash "$root/hercules/existing/build.sh" HEAD "$dir/out5" > "$dir/out5.log" 2>&1 || return 1
    grep -q '^error: base image hercules-base/caddy-index:2.11.4-alpine (sha256:6aeddd44[0-9a-f]*) is not in the local image store; build.sh never pulls' "$dir/out5.log" || return 1
    ! FAKE_DRIVER=docker-container bash "$root/hercules/existing/build.sh" HEAD "$dir/out6" > "$dir/out6.log" 2>&1 || return 1
    grep -q "^error: the selected builder uses the 'docker-container' driver; build.sh needs the docker driver" "$dir/out6.log" || return 1
    [[ ! -s $dir/calls.txt ]] || return 1
    # The backend guards: a dependency input that differs from the base runtime's commit, or a deleted backend file.
    git clone -q --shared "$root" "$dir/repo"
    cp "$root/hercules/existing/build.sh" "$dir/repo/hercules/existing/build.sh"
    git -C "$dir/repo" -c user.name=t -c user.email=t@t commit -q --allow-empty -m base
    FAKE_REVISION=$(git -C "$dir/repo" rev-parse HEAD)
    printf '\n' >> "$dir/repo/apps/api/pyproject.toml"
    git -C "$dir/repo" -c user.name=t -c user.email=t@t commit -qm dependency apps/api/pyproject.toml
    ! bash "$dir/repo/hercules/existing/build.sh" HEAD "$dir/out7" > "$dir/out7.log" 2>&1 || return 1
    grep -q "^error: apps/api/pyproject.toml differs from the backend base's ($FAKE_REVISION); run build.sh --refresh" "$dir/out7.log" || return 1
    git -C "$dir/repo" reset -q "$FAKE_REVISION" && git -C "$dir/repo" checkout -q -- apps/api
    git -C "$dir/repo" rm -q apps/api/manage.py
    git -C "$dir/repo" -c user.name=t -c user.email=t@t commit -qm deleted
    ! bash "$dir/repo/hercules/existing/build.sh" HEAD "$dir/out8" > "$dir/out8.log" 2>&1 || return 1
    grep -q "^error: files deleted under apps/api since the backend base ($FAKE_REVISION) would stay in the image" "$dir/out8.log" &&
        grep -qx 'apps/api/manage.py' "$dir/out8.log" || return 1
    [[ ! -s $dir/calls.txt ]] || return 1
    FAKE_REVISION=$sha
    : > "$dir/cache/hercules-check/pnpm-verified/live/lockfile-verified.jsonl"
    ! bash "$root/hercules/existing/build.sh" HEAD "$dir/out4" > "$dir/out4.log" 2>&1 || return 1
    grep -q "build-live.log).*build.sh --refresh" "$dir/out4.log" || return 1
    grep -q "missing lockfile verification record" "$dir/out4/build-live.log" || return 1
    ! grep -q -- '-t hercules/live:' "$dir/calls.txt" || return 1
    mkdir -p "$dir/cache/hercules-go-check"
    cp -R "$dir/cache/hercules-check/pnpm-verified" "$dir/cache/hercules-go-check/"
    printf '{}\n' > "$dir/cache/hercules-go-check/pnpm-verified/live/lockfile-verified.jsonl"
    : > "$dir/calls.txt"
    HERCULES_LANE=go bash "$root/hercules/existing/build.sh" HEAD "$dir/go" > "$dir/go.log" 2>&1 || return 1
    calls=$(<"$dir/calls.txt")
    [[ $(grep -c -- ' -t hercules-go/' <<< "$calls") == 5 ]] || return 1
    for name in web admin live; do
        grep -q -- "--build-context pnpm-verified=$dir/cache/hercules-go-check/pnpm-verified/$name .* -t hercules-go/$name:" <<< "$calls" || return 1
    done
    ! grep -Eq ' -t hercules/|/hercules-check/' <<< "$calls" || return 1
    ! HERCULES_LANE=go FAKE_MISSING=hercules-base/caddy-index:2.11.4-alpine \
        bash "$root/hercules/existing/build.sh" HEAD "$dir/go-base" > "$dir/go-base.log" 2>&1 || return 1
    ! HERCULES_LANE=go FAKE_FAIL=live FAKE_IMAGES=hercules-go \
        bash "$root/hercules/existing/build.sh" HEAD "$dir/go-build" > "$dir/go-build.log" 2>&1 || return 1
    grep -q 'restore it from local blobs$' "$dir/go-base.log" &&
        grep -q 'verify the pinned local build inputs and cache for this revision' "$dir/go-build.log" &&
        ! grep -q -- '--refresh' "$dir"/go-{base,build}.log
)
if offline_build_test; then
    pass "build.sh checks local bases and the driver first, builds offline with plain base tags and the backend recipe, guards the backend's inputs, refreshes only on request and names --refresh on failure"
else
    fail "build.sh checks local bases and the driver first, builds offline with plain base tags and the backend recipe, guards the backend's inputs, refreshes only on request and names --refresh on failure"
fi

# W7.4b: base images are digest-pinned registry references in the Dockerfiles' defaults (stock builds unchanged) and
# local images of exactly those indexes in build.sh and the API lane; no remote Dockerfile frontend; no digest
# reference to a hercules/* or hercules-base/* image anywhere, since BuildKit asks the registry about it (ruling 234
# (3)); the package install and build steps never reach the network, and every other pnpm, Corepack or npm step either
# gets build.sh's offline switches or is the cached builder step `pnpm add -g turbo` (ruling 240 (2)). The backend
# recipe supplies the runtime bash layer.
dockerfile_offline_test() {
    local file line ref arg default stage armed
    declare -A pins=()
    for file in apps/api/Dockerfile.api apps/api/Dockerfile.dev apps/proxy/Dockerfile.ce apps/web/Dockerfile.web \
        apps/admin/Dockerfile.admin apps/live/Dockerfile.live; do
        ! grep -q '^# syntax=' "$1/$file" || return 1
        while IFS='=' read -r arg default; do
            arg=${arg#ARG }
            [[ $default =~ ^[a-z0-9./-]+:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}$ && $default != hercules* ]] || return 1
            [[ -z ${pins[$arg]:-} || ${pins[$arg]} == "$default" ]] || return 1
            pins[$arg]=$default
        done < <(sed -n '1,/^FROM /{/^ARG [A-Z_]*_IMAGE=/p}' "$1/$file")
        while read -r _ ref _; do
            if [[ $ref =~ ^\$\{([A-Z_]+)\}$ ]]; then
                [[ -n ${pins[${BASH_REMATCH[1]}]:-} ]] || return 1
            else
                [[ $ref == *@sha256:* || $ref == scratch ]] || grep -Eq "^FROM .* AS $ref\$" "$1/$file" || return 1
            fi
        done < <(grep '^FROM ' "$1/$file")
        while IFS= read -r line; do
            [[ $line == 'RUN --network=none '* ]] || return 1
        done < <(grep -E '^RUN .*pnpm (install|turbo)' "$1/$file")
        stage='' armed=0
        while IFS= read -r line; do
            case $line in
                'FROM '*) armed=0 ;;
                'ARG COREPACK_ENABLE_NETWORK') armed=$((armed | 1)) ;;
                'ARG NODE_USE_ENV_PROXY') armed=$((armed | 2)) ;;
                'RUN '*)
                    [[ $line =~ (^|[[:space:]\&\;\|])(pnpm|corepack|npm|npx)[[:space:]] ]] || continue
                    [[ $line == 'RUN --network=none '* || $armed == 3 || $line == 'RUN corepack enable' ||
                        $line == 'RUN corepack enable pnpm' || $line == *' pnpm add -g turbo@'* ]] || return 1 ;;
            esac
        done < "$1/$file"
    done
    [[ ${pins[NODE_IMAGE]} == *@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400 ]] || return 1
    # Each local base's recorded ID is the index digest its argument's default pins.
    while read -r _ id arg; do
        [[ $arg == - || ${pins[$arg]#*@} == "$id" ]] || return 1
    done < <(sed -n 's/^    "\(hercules-base\/[^ ]*\) \(sha256:[0-9a-f]*\) \([A-Z_-]*\)"$/\1 \2 \3/p' "$1/hercules/existing/build.sh")
    for arg in UV_IMAGE PYTHON_IMAGE; do
        grep -q "${pins[$arg]#*@}" "$1/hercules/checks/check.sh" || return 1
    done
    ! grep -rEq 'hercules(-base)?/[^[:space:]"'\'']*@sha256:' "$1/apps" "$1/hercules/existing/build.sh" "$1/hercules/checks/check.sh" || return 1
    # The backend recipe keeps the existing runtime's bash layer (no package step after the source copy).
    ! sed -n '/^FROM \$backend_base$/,/^DOCKERFILE$/p' "$1/hercules/existing/build.sh" | grep -q 'apk '
}
offline_dir=$tmp/dockerfile-offline
for case in tag argtag network corepack digest record apk; do
    mkdir -p "$offline_dir/$case"
    git -C "$root" archive HEAD apps/api apps/proxy apps/web/Dockerfile.web apps/admin/Dockerfile.admin \
        apps/live/Dockerfile.live hercules/existing/build.sh hercules/checks/check.sh | tar -x -C "$offline_dir/$case"
done
sed -i 's|^FROM python:3.12.12-alpine@sha256:[0-9a-f]*|FROM python:3.12.12-alpine|' "$offline_dir/tag/apps/api/Dockerfile.api"
sed -i 's|^\(ARG NODE_IMAGE=node:22-alpine\)@sha256:[0-9a-f]*|\1|' "$offline_dir/argtag/apps/web/Dockerfile.web"
sed -i 's|^RUN --network=none \(.*pnpm turbo\)|RUN \1|' "$offline_dir/network/apps/live/Dockerfile.live"
sed -i '/^ARG COREPACK_ENABLE_NETWORK$/d' "$offline_dir/corepack/apps/admin/Dockerfile.admin"
sed -i 's|^FROM \$backend_base$|FROM hercules-base/backend:1e494959c150@sha256:500c338e8b8601c2662551966c96d3fab5be74796ecb2a8f510c4d477f95af38|' \
    "$offline_dir/digest/hercules/existing/build.sh"
sed -i 's|^\(    "hercules-base/caddy-index:2.11.4-alpine sha256:\)6aeddd44|\1040e9f74|' "$offline_dir/record/hercules/existing/build.sh"
sed -i 's|^\(RUN --network=none mkdir -p /code/plane/logs\)|RUN apk --no-cache add curl\n\1|' "$offline_dir/apk/hercules/existing/build.sh"
offline_ok=true
dockerfile_offline_test "$root" || offline_ok=false
for case in tag argtag network corepack digest record apk; do
    ! dockerfile_offline_test "$offline_dir/$case" || { offline_ok=false; echo "mutant $case survived"; }
done
if $offline_ok; then
    pass "image Dockerfiles pin bases by digest in their defaults, build.sh and the API lane name local copies of exactly those indexes by plain tag, package steps stay offline and the backend recipe keeps the runtime's bash layer"
else
    fail "image Dockerfiles pin bases by digest in their defaults, build.sh and the API lane name local copies of exactly those indexes by plain tag, package steps stay offline and the backend recipe keeps the runtime's bash layer"
fi

# W7.4b: the live image ships production dependencies only.
if grep -q 'pnpm install --offline --frozen-lockfile --prod --ignore-scripts --config.modules-cache-max-age=0' "$root/apps/live/Dockerfile.live"; then
    pass "the live image relinks production dependencies only"
else
    fail "the live image relinks production dependencies only"
fi

# W7.4b: the gate's API test image builds through the dead proxy with uv offline, and the API and baseline stacks
# run with masquerade off.
api_overlay=$(sed -n "/cat > \"\$work\/api-egress.yml\" <<'YML'/,/^YML/p" "$checker")
if grep -q 'HTTPS_PROXY: http://127.0.0.1:1' <<< "$api_overlay" && grep -q 'UV_OFFLINE: "1"' <<< "$api_overlay" &&
    grep -q 'enable_ip_masquerade: "false"' <<< "$api_overlay" &&
    grep -q 'com.docker.network.bridge.enable_ip_masquerade: "false"' "$root/hercules/baseline/pin.yml"; then
    pass "API test image and stacks stay offline"
else
    fail "API test image and stacks stay offline"
fi

# N2.0 Go lane tests. The release cases above still run with the selector unset.
lane_test() (
    export HOME=$tmp/lane-home
    unset XDG_CACHE_HOME
    source "$here/lane.sh"
    [[ $lane_prefix == hercules && $lane_images == hercules && $lane_cache == "$HOME/.cache/hercules-check" &&
       ${lane_baseline_ports[*]} == '8088 8443' && ${lane_compat_ports[*]} == '8488 8843' ]] || return 1
    HERCULES_LANE=go
    source "$here/lane.sh"
    [[ $lane_prefix == hgo && $lane_images == hercules-go && $lane_cache == "$HOME/.cache/hercules-go-check" &&
       ${lane_baseline_ports[*]} == '9508 9543' && ${lane_compat_ports[*]} == '9548 9553' ]] || return 1
    local code=0
    ( HERCULES_LANE=x; source "$here/lane.sh" ) > "$tmp/unknown-lane.out" 2>&1 || code=$?
    [[ $code == 2 ]]
)
if lane_test; then pass "lane selects isolated resources and refuses unknown values"; else fail "lane selects isolated resources and refuses unknown values"; fi

go_hook_test() (
    local name=$1 message=$2 head=$B ref=go-backend home=$hook_tmp/state-go-$1
    local remote=$hook_tmp/remotes/go-$name.git record rel
    git clone -q --bare "$repo" "$remote" || return 1
    [[ $name != stale ]] || head=$A
    [[ $name != branch ]] || ref=main
    git -C "$remote" update-ref "refs/heads/$ref" "$head" || return 1
    make_state "go-$name" "$C" "$B" "$tree_C" "$checker_C" "verdict PASS" "$ok_line" || return 1
    rel=$home/.local/state/hercules/checks
    record=$home/.local/state/hercules-go/checks/$C/record.txt
    mkdir -p "${record%/*}" || return 1
    case $name in
        release) ;;
        xdg)
            export XDG_STATE_HOME=$home/xdg
            mkdir -p "$XDG_STATE_HOME/hercules-go/checks/$C"
            sed '1a lane go' "$rel/$C/record.txt" > "$XDG_STATE_HOME/hercules-go/checks/$C/record.txt"
            rm "$rel/$C/record.txt" ;;
        *)
            mv "$rel/$C/record.txt" "$record" || return 1
            [[ $name == lane ]] || sed -i '1a lane go' "$record"
            case $name in
                tree) sed -i "s/^tree .*/tree $zero/" "$record" ;;
                checker) sed -i "s/^checker .*/checker $zero/" "$record" ;;
                compat) sed -i '/^check compat /d' "$record" ;;
                pending) sed -i 's/^verdict PASS$/verdict PENDING/' "$record" ;;
            esac ;;
    esac
    local spec=$C:refs/heads/$ref code=0 expected=$head
    [[ $name != delete ]] || spec=:refs/heads/$ref
    if [[ $name == valid ]]; then expected=$C; fi
    HOME=$home TMPDIR=$hook_tmp/tmppush git -C "$repo" push "$remote" "$spec" > "$home/push.out" 2>&1 || code=$?
    [[ $(git -C "$remote" rev-parse "refs/heads/$ref") == "$expected" ]] || return 1
    grep -Fq -- "$message" "$home/push.out" || return 1
    if [[ $name == valid ]]; then ((code == 0)); else ((code != 0)); fi
)
while IFS='|' read -r name message; do
    if go_hook_test "$name" "$message"; then pass "Go hook $name"; else fail "Go hook $name"; fi
done <<'CASES'
valid|-> refs/heads/go-backend: tested, record
lane|is not a go-lane record
release|refused: no record
xdg|refused: no record
branch|refused: no record
stale|but refs/heads/go-backend is now at
tree|has tree 0000
checker|has checker 0000
compat|lacks a passing compat check
pending|ends with 'verdict PENDING'
delete|refused: deleting refs/heads/go-backend
CASES

go_resources_test() (
    export HERCULES_LANE=go
    source "$root/hercules/existing/switch.sh"
    local dir=$tmp/go-resources code=0
    mkdir -p "$dir"
    export BASELINE_STUB_LOG=$dir/baseline
    docker() { printf '%s\n' "$*" >> "$BASELINE_STUB_LOG"; }
    ss() { printf '%s\n' "$*" >> "$BASELINE_STUB_LOG"; echo occupied; }
    git() { if [[ $* == *"status --porcelain"* ]]; then return 0; fi; command git "$@"; }
    export -f docker ss git
    bash "$root/hercules/baseline/run.sh" "$dir/stack" 1 > "$dir/stop" 2>&1 || code=$?
    [[ $code != 0 && $(<"$BASELINE_STUB_LOG") == $'compose -p hgo-baseline down -v --remove-orphans\n-H -ltn ( sport = :9508 or sport = :9543 )' ]] || return 1
    grep -Fxq 'Ports 9508 and 9543 must be free' "$dir/stop" || return 1
    go_overlay "$dir/existing.yml" || return 1
    [[ $(diff "$existing/existing.yml" "$dir/existing.yml" | grep -c '^> ') == 8 ]] || return 1
    UNIT_PREFIX=hgo bash "$unit_tmp/gate.sh" "$dir/unit" 0 > "$dir/unit.log" 2>&1 || return 1
    grep -qx 'rm -f hgo-check-unit-0123456789ab' "$dir/unit/docker" &&
        ! grep -q 'hercules-check-unit' "$dir/unit/docker" || return 1

    export HOME=$dir/home XDG_STATE_HOME=$dir/wrong
    sha=$(git -C "$root" rev-parse HEAD)
    lane_setup=$(sed -n '/^export HERCULES_LANE=go$/,/^exec 9>/p' "$checker" | sed '$d')
    eval "$lane_setup" || return 1
    [[ $state == "$HOME/.local/state/hercules-go/checks" && $lane_prefix == hgo ]]
)
if go_resources_test; then pass "Go baseline, switch overlay, unit and record use isolated resources"; else fail "Go baseline, switch overlay, unit and record use isolated resources"; fi

go_oracle_test() (
    local dir=$tmp/go-oracle
    mkdir -p "$dir"
    # The Python heredoc also contains a closing brace at column one.
    source <(sed -n '/^oracle() {/,/^exec 8>/{ /^exec 8>/!p; }' "$root/hercules/compat/compat.sh")
    local compat=$dir lane_prefix=hgo base=http://localhost:8488 lane_compat_ports=(9548 9553)
    local agent_expected=$root/hercules/agent/expected-w3.txt
    cp "$root/hercules/compat/matrix.py" "$dir/matrix.py"
    ! oracle "$dir/matrix.py" run "$base" > "$dir/old" 2>&1 &&
        grep -q 'requires the isolated compat origin' "$dir/old" || return 1
    ! oracle "$root/hercules/compat/matrix.py" run "$base" > "$dir/path" 2>&1 &&
        grep -q 'unknown stock oracle' "$dir/path" || return 1
    base=http://localhost:9700
    ! oracle "$dir/matrix.py" run "$base" > "$dir/outside" 2>&1 &&
        grep -q 'requires the isolated compat origin' "$dir/outside" || return 1
    base=http://localhost:9548
    ! oracle "$dir/matrix.py" run http://localhost:9553 > "$dir/wrong" 2>&1 &&
        grep -q 'requires the isolated compat origin' "$dir/wrong" || return 1
    echo '# 8488' >> "$dir/matrix.py"
    ! oracle "$dir/matrix.py" run "$base" > "$dir/drift" 2>&1 &&
        grep -q 'stock oracle guard changed' "$dir/drift" || return 1
    derive_agent_expected "$agent_expected" "$dir/expected" || return 1
    [[ $(diff "$agent_expected" "$dir/expected" | grep -c '^> ') == 1 ]] &&
        grep -Fxq 'image.description.v1 body.upload_data.url "http://localhost:9548/uploads"' "$dir/expected" || return 1
    cp "$agent_expected" "$dir/drift-agent"
    echo '8488' >> "$dir/drift-agent"
    ! derive_agent_expected "$dir/drift-agent" "$dir/invalid" > "$dir/agent-err" 2>&1 &&
        grep -q 'stock agent origin changed' "$dir/agent-err" && [[ ! -e $dir/invalid ]]
)
if go_oracle_test; then pass "Go oracle guards reject drift and adapt exactly one recorded origin"; else fail "Go oracle guards reject drift and adapt exactly one recorded origin"; fi

exit $result
