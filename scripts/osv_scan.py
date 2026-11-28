"""Fail CI when a pinned PyPI dependency has an unignored OSV advisory."""

from __future__ import annotations

import argparse
import json
import re
import urllib.request
from pathlib import Path


PIN_RE = re.compile(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)")
OSV_URL = "https://api.osv.dev/v1/querybatch"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("lock", type=Path)
    parser.add_argument("--allow", action="append", default=[])
    args = parser.parse_args()
    packages = []
    for line in args.lock.read_text(encoding="utf-8").splitlines():
        match = PIN_RE.match(line.strip())
        if match:
            packages.append(match.groups())
    payload = json.dumps({"queries": [
        {"package": {"ecosystem": "PyPI", "name": name}, "version": version}
        for name, version in packages
    ]}).encode("utf-8")
    request = urllib.request.Request(
        OSV_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed HTTPS host
        results = json.load(response).get("results", [])
    allowed = set(args.allow)
    findings = []
    for (name, version), result in zip(packages, results):
        for vuln in result.get("vulns", []):
            vuln_id = vuln.get("id", "UNKNOWN")
            if vuln_id not in allowed:
                findings.append((name, version, vuln_id))
    if findings:
        for name, version, vuln_id in findings:
            print(f"OSV: {name}=={version}: {vuln_id}")
        return 1
    print(f"OSV OK: {len(packages)} tam pin tarandi")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
