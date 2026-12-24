# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Reduce completed check outputs to failure keys and write the gate verdict."""

from collections import Counter
import json
from pathlib import Path
import re
import sys
from time import monotonic


def api(logs):
    log = (logs / "api.log").read_text()
    summary = re.search(r"^api-tests-1\s+\| =+ (?:(\d+) failed, )?(\d+) passed\b([^\n]*)", log, re.M)
    if not summary:
        raise ValueError("missing pytest summary")
    failed, passed = (int(value or 0) for value in summary.groups()[:2])
    if not passed or re.search(r"\b\d+ errors?\b", summary[3]):
        raise ValueError("pytest did not complete without runner errors")
    ids = re.findall(r"^api-tests-1\s+\| FAILED (\S+)", log, re.M)
    if len(ids) != failed:
        raise ValueError("pytest failure count does not match its node IDs")
    return ["api " + node for node in ids], f"passed={passed} failed={failed} egress=loopback internal=false"


def trivy(logs):
    data = json.loads((logs / "trivy.json").read_text())
    keys = []
    counts = Counter()
    for result in data["Results"]:
        target = result["Target"]
        for vuln in result.get("Vulnerabilities") or []:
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
    for name in (logs / "tracked.txt").read_text().split("\0"):
        if not name:
            continue
        path = tree / name
        suffix = path.suffix
        if name.startswith("hercules/") or name == ".husky/pre-push":
            if suffix in {".json", ".txt"}:
                continue
            if suffix not in {".sh", ".py", ".mjs", ".js", ".ts", ".yml", ".yaml"} and name.startswith("hercules/"):
                keys.append("headers unclassified " + name)
                continue
            required = (hercules, spdx)
        elif suffix == ".py" and "migrations" not in Path(name).parts:
            required = (plane,)
        elif suffix in {".ts", ".tsx"} and not name.endswith((".config.ts", ".d.ts")):
            required = (plane,)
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
            for count, kind in re.findall(r"(\d+) (passed|failed|skipped)", summary):
                counts[kind] += int(count)
        details += " " + " ".join(f"{kind}={counts[kind]}" for kind in ("passed", "failed", "skipped"))
    return details


def main():
    logs, tree, rules, known_file = map(Path, sys.argv[1:])
    parsers = {
        "api": lambda: api(logs),
        "trivy": lambda: trivy(logs),
        "semgrep": lambda: semgrep(logs, rules),
        "headers": lambda: headers(logs, tree),
    }
    known = Counter()
    for line in known_file.read_text().splitlines():
        key = line.partition("#")[0].strip()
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
                keys, details = parsers[name]()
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
                    differences.extend(f"{label} {key}" for key in sorted(counts.elements()))
                if fixed:
                    differences.append("known failure no longer occurs: remove this line from hercules/checks/known-failures.txt in the same commit")
                if new or fixed:
                    verdict = "FAIL"
                details += f" known={sum((actual & expected).values())} new={sum(new.values())} fixed={sum(fixed.values())}"
        if name in {"format", "lint", "types", "unit", "build"} and verdict != "PENDING":
            details = turbo_details(logs, name)
        verdicts.append(verdict)
        print(f"check {name} {verdict} {duration} {versions.strip()} | {details.strip()}")

    (logs / "actual-failures.txt").write_text("".join(f"{key}\n" for key in sorted(all_keys)))
    for difference in differences:
        print(difference)
    verdict = "FAIL" if "FAIL" in verdicts else "PENDING" if "PENDING" in verdicts else "PASS"
    print(f"verdict {verdict}")
    return int(verdict != "PASS")


if __name__ == "__main__":
    sys.exit(main())
