# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Reduce completed check outputs to failure keys and write the gate verdict."""

from collections import Counter
import json
from pathlib import Path
import re
import sys
from time import monotonic


UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
UUID_FRAGMENT = re.compile(r"\b[0-9a-fA-F][0-9a-fA-F-]{3,}\.\.\.[0-9a-fA-F][0-9a-fA-F-]{1,}\b")
ADDRESS = re.compile(r"\b0x[0-9a-fA-F]+\b")
TIMING = re.compile(r"\b\d+(?:\.\d+)?\s?(?:ms|µs|us|ns|s)\b")


def escape_key(key):
    return key.replace("\\", "\\\\").replace("#", "\\#")


def parse_known(line):
    raw = []
    escaped = False
    for char in line:
        if escaped:
            raw.extend(("\\", char))
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "#":
            break
        else:
            raw.append(char)
    if escaped:
        raw.append("\\")
    key = "".join(raw).strip()
    result = []
    index = 0
    while index < len(key):
        if key[index] == "\\" and index + 1 < len(key) and key[index + 1] in "\\#":
            result.append(key[index + 1])
            index += 2
        else:
            result.append(key[index])
            index += 1
    return "".join(result)


def normalize(text):
    text = UUID.sub("<uuid>", text)
    text = UUID_FRAGMENT.sub("<uuid>", text)
    text = ADDRESS.sub("<addr>", text)
    text = TIMING.sub("<time>", text)
    return re.sub(r"\s+", " ", text).strip()


def api(logs):
    log = (logs / "api.log").read_text()
    summary = re.search(r"^api-tests-1\s+\| =+ (?:(\d+) failed, )?(\d+) passed\b([^\n]*)", log, re.M)
    if not summary:
        raise ValueError("missing pytest summary")
    failed, passed = (int(value or 0) for value in summary.groups()[:2])
    if not passed or re.search(r"\b\d+ errors?\b", summary[3]):
        raise ValueError("pytest did not complete without runner errors")
    collected = re.findall(r"^api-tests-1\s+\| (?:collecting \.\.\. )?(?:collected (\d+) items|\d+ workers \[(\d+) items\])", log, re.M)
    if len(collected) != 1:
        raise ValueError("missing pytest collection count")
    counts = {"collected": int("".join(collected[0])), "passed": passed}
    for kind in ("skipped", "xfailed", "xpassed", "deselected"):
        found = re.search(rf"\b(\d+) {kind}\b", summary[3])
        counts[kind] = int(found[1]) if found else 0
    ids = re.findall(r"^api-tests-1\s+\| FAILED (\S+)", log, re.M)
    if len(ids) != failed:
        raise ValueError("pytest failure count does not match its node IDs")
    if not failed:
        return [], f"passed={passed} failed=0 egress=none internal=true", counts
    lines = []
    for raw in log.splitlines():
        match = re.match(r"^api-tests-1\s+\|\s?(.*)$", raw)
        if match:
            lines.append(match.group(1).rstrip())
    try:
        start = next(i for i, line in enumerate(lines) if re.match(r"^=+ FAILURES =+$", line))
    except StopIteration:
        raise ValueError("missing pytest failures section") from None
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if re.match(r"^=+ (?:warnings summary|short test summary info) =+$", lines[i]):
            end = i
            break
    blocks = []
    for line in lines[start + 1:end]:
        header = re.match(r"^_+ (.+?) _+$", line)
        if header:
            blocks.append((header.group(1).strip(), []))
        elif blocks:
            blocks[-1][1].append(line)
    keys = []
    for node in ids:
        names = node.split("::")[1:]
        labels = {".".join(names[i:]) for i in range(len(names))} | {names[-1]}
        matches = [block for block in blocks if block[0] in labels]
        if len(matches) != 1:
            raise ValueError(f"missing failure details for {node}")
        blines = matches[0][1]
        exception = None
        for line in blines:
            location = re.match(r"^[^:]+\.py:\d+: (\w+)$", line)
            if location:
                exception = location.group(1)
        text_lines = []
        for line in blines:
            if re.match(r"^E(?:\s|$)", line):
                content = line[1:].strip()
                if content and not content.startswith("+"):
                    text_lines.append(normalize(content))
        if not exception or not text_lines:
            raise ValueError(f"missing failure signature for {node}")
        signature = " ".join(text_lines)
        if not signature.startswith(exception):
            signature = f"{exception}: {signature}"
        keys.append(f"api {node} | {normalize(signature)}")
    return keys, f"passed={passed} failed={failed} egress=none internal=true", counts


def trivy(logs):
    data = json.loads((logs / "trivy.json").read_text())
    keys = []
    counts = Counter()
    for result in data["Results"]:
        target = result["Target"]
        for vuln in result.get("Vulnerabilities") or []:
            if vuln["Severity"] not in ("HIGH", "CRITICAL"):
                continue
            keys.append(f"trivy {vuln['VulnerabilityID']} {vuln['PkgName']}@{vuln['InstalledVersion']} {target}")
            counts[vuln["Severity"].lower()] += 1
        for secret in result.get("Secrets") or []:
            keys.append(f"trivy secret:{secret['RuleID']} {target}")
            counts["secret"] += 1
        for license_ in result.get("Licenses") or []:
            keys.append(f"trivy license:{license_['Name']} {license_.get('PkgName', '')} {target}")
            counts["license"] += 1
    return keys, " ".join(f"{kind}={counts[kind]}" for kind in ("high", "critical", "secret", "license"))


def semgrep(logs, rules):
    data = json.loads((logs / "semgrep.json").read_text())
    scanned = data["paths"]["scanned"]
    if data["errors"] or not scanned:
        raise ValueError("Semgrep did not scan cleanly")
    prefix = str(rules).strip("/").replace("/", ".") + "."
    counts = Counter(result["extra"]["severity"] for result in data["results"])
    keys = [
        f"semgrep {result['check_id'].removeprefix(prefix)} {result['path']}"
        for result in data["results"]
    ]
    return keys, f"error={counts['ERROR']} warning={counts['WARNING']} targets={len(scanned)}"


def headers(logs, tree):
    plane = "Copyright (c) 2023-present Plane Software, Inc. and contributors"
    hercules = "Copyright (c) 2026 the Hercules contributors"
    spdx = "SPDX-License-Identifier: AGPL-3.0-only"
    keys = []
    added = set((logs / "added.txt").read_text().split("\0"))
    for name in (logs / "tracked.txt").read_text().split("\0"):
        if not name:
            continue
        path = tree / name
        suffix = path.suffix
        if name.startswith("hercules/") or name == ".husky/pre-push":
            if suffix in {".json", ".txt"}:
                continue
            if suffix not in {".sh", ".py", ".mjs", ".js", ".ts", ".yml", ".yaml", ".provenance"} and name.startswith("hercules/"):
                keys.append("headers unclassified " + name)
                continue
            required = (hercules, spdx)
        elif suffix == ".py" and "migrations" not in Path(name).parts:
            required = (hercules, spdx) if name in added else (plane,)
        elif suffix in {".ts", ".tsx"} and not name.endswith((".config.ts", ".d.ts")):
            required = (hercules, spdx) if name in added else (plane,)
        else:
            continue
        with path.open() as source:
            first_lines = "".join(next(source, "") for _ in range(3))
        if not all(line in first_lines for line in required):
            keys.append("headers missing " + name)
    return keys, f"missing={sum(key.startswith('headers missing ') for key in keys)}"


def turbo_details(logs, name):
    log = re.sub(r"\x1b\[[0-9;]*m", "", (logs / f"{name}.log").read_text())
    tasks = re.search(r"Tasks:\s+(\d+) successful, (\d+) total", log)
    details = f"tasks={tasks[1]}/{tasks[2]}" if tasks else ""
    if name == "unit":
        counts = Counter()
        for summary in re.findall(r":\s+Tests\s+(.*)", log):
            for count, kind in re.findall(r"(\d+) (passed|failed|skipped|todo)", summary):
                counts[kind] += int(count)
        details += " " + " ".join(f"{kind}={counts[kind]}" for kind in ("passed", "failed", "skipped"))
    return details


def unit_counts(logs):
    """The :test tasks turbo ran (not its ^build dependencies), the skipped and todo tests, and each package's passed
    tests from the unit log."""
    log = re.sub(r"\x1b\[[0-9;]*m", "", (logs / "unit.log").read_text())
    if not re.search(r"Tasks:\s+\d+ successful, \d+ total", log):
        raise ValueError("missing turbo task summary")
    counts = Counter({"test-tasks": len(set(re.findall(r"^(\S+?):test:", log, re.M)))})
    for package, summary in re.findall(r"^(\S+?):test:\s+Tests\s+(.*)$", log, re.M):
        for count, kind in re.findall(r"(\d+) (passed|skipped|todo)", summary):
            counts[package if kind == "passed" else "skipped"] += int(count)
    counts.setdefault("skipped", 0)
    return counts


def parse_expected(path):
    """expected-counts.txt: '<check> <name> <count>' lines; a nonzero skipped or xfailed count carries its reason after #."""
    expected = {}
    for raw in path.read_text().splitlines():
        text, _, reason = raw.partition("#")
        if not text.strip():
            continue
        check, name, count = text.split()
        if check not in ("api", "unit") or (check, name) in expected:
            raise ValueError(f"bad expected count line: {raw}")
        if name in ("skipped", "xfailed", "xpassed") and int(count) and not reason.strip():
            raise ValueError(f"expected count line without a reason: {raw}")
        expected[(check, name)] = int(count)
    return expected


def count_differences(check, actual, expected):
    """Exact per-name differences for a check the counts file names; test.sh pins that the file names api and unit."""
    if not any(kind == check for kind, _ in expected):
        return []
    names = {name for kind, name in expected if kind == check} | {name for name, value in actual.items() if value}
    return [
        f"COUNT {check} {name} expected {expected.get((check, name), 0)} got {actual.get(name, 0)}"
        for name in sorted(names)
        if actual.get(name, 0) != expected.get((check, name), 0)
    ]


def main():
    logs, tree, rules, known_file, counts_file = map(Path, sys.argv[1:])
    expected_counts = parse_expected(counts_file)
    counted = {}
    parsers = {
        "api": lambda: api(logs),
        "trivy": lambda: trivy(logs),
        "semgrep": lambda: semgrep(logs, rules),
        "headers": lambda: headers(logs, tree),
    }
    known = Counter()
    for line in known_file.read_text().splitlines():
        key = parse_known(line)
        if key:
            if key.split()[0] not in parsers:
                raise ValueError(f"unknown check in known failures: {key}")
            known[key] += 1

    all_keys = []
    differences = []
    verdicts = []
    for status in (logs / "checks.txt").read_text().splitlines():
        name, verdict, duration, metadata = status.split(" ", 3)
        versions, _, details = metadata.partition("|")
        if verdict == "ok" and name in parsers:
            try:
                begin = monotonic()
                keys, details, *extra = parsers[name]()
                if extra:
                    counted[name] = extra[0]
                if name == "headers":
                    duration = f"{monotonic()-begin:.2f}s"
            except (OSError, ValueError, TypeError, KeyError) as error:
                verdict, details = "PENDING", str(error).replace("\n", " ")
            else:
                all_keys.extend(keys)
                actual = Counter(keys)
                expected = Counter({key: count for key, count in known.items() if key.startswith(name + " ")})
                new, fixed = actual - expected, expected - actual
                for label, counts in (("NEW", new), ("FIXED", fixed)):
                    differences.extend(f"{label} {escape_key(key)}" for key in sorted(counts.elements()))
                if new:
                    differences.append("new failure: fix it, or add its key to hercules/checks/known-failures.txt only if the failure is deliberate and reviewed")
                if fixed:
                    differences.append("known failure no longer occurs: remove its line from hercules/checks/known-failures.txt in the same commit")
                if new or fixed:
                    verdict = "FAIL"
                details += f" known={sum((actual & expected).values())} new={sum(new.values())} fixed={sum(fixed.values())}"
        if name in {"format", "lint", "types", "unit", "build"} and verdict != "PENDING":
            computed = turbo_details(logs, name)
            details = f"{computed} {details.strip()}".strip()
        if name == "unit" and verdict == "ok":
            try:
                counted[name] = unit_counts(logs)
            except (OSError, ValueError) as error:
                verdict, details = "PENDING", str(error)
        if name in counted and verdict != "PENDING":
            mismatches = count_differences(name, counted[name], expected_counts)
            if mismatches:
                differences.extend(mismatches)
                differences.append("test count changed: fix the lost tests, or update hercules/checks/expected-counts.txt in the commit that adds or removes them")
                verdict = "FAIL"
            details += f" counts={'differ' if mismatches else 'exact'}"
        verdicts.append(verdict)
        print(f"check {name} {verdict} {duration} {versions.strip()} | {details.strip()}")

    (logs / "actual-failures.txt").write_text("".join(f"{escape_key(key)}\n" for key in sorted(all_keys)))
    for difference in differences:
        print(difference)
    verdict = "FAIL" if "FAIL" in verdicts else "PENDING" if "PENDING" in verdicts else "PASS"
    print(f"verdict {verdict}")
    return int(verdict != "PASS")


if __name__ == "__main__":
    sys.exit(main())
