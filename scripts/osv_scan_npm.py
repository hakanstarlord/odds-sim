"""Fail CI when an npm dependency in package-lock.json has an OSV advisory.

UCUNCU KILIT (ADR-001 eylem 4): iki Python kilidinin (requirements.lock +
requirements-ci.lock) yanina webui/package-lock.json gelir. npm zinciri
BUILD-TIME'dir — uretim sunucusunda Node calismaz — ama build makinesi de
tedarik zinciridir ve ayni kapidan gecer.

`npm audit` yerine OSV: mevcut Python tarayicisiyla AYNI kaynagi ve ayni
'--allow' semantigini kullanir, agdan tek toplu sorgu atar ve npm
kaydinin kendi puanlamasina bagimli kalmaz.
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path

OSV_URL = "https://api.osv.dev/v1/querybatch"


def packages(lock: Path) -> list[tuple[str, str]]:
    data = json.loads(lock.read_text(encoding="utf-8"))
    if int(data.get("lockfileVersion", 0)) < 2:
        raise SystemExit("lockfileVersion >= 2 gerekli (npm 7+)")
    out: list[tuple[str, str]] = []
    for yol, meta in data.get("packages", {}).items():
        # kok girdi ("") projenin kendisidir; link'ler yerel dosya yolu
        if not yol or meta.get("link"):
            continue
        ad = meta.get("name") or yol.split("node_modules/")[-1]
        surum = meta.get("version")
        if ad and surum:
            out.append((ad, surum))
    return sorted(set(out))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("lock", type=Path)
    parser.add_argument("--allow", action="append", default=[])
    args = parser.parse_args()
    pkgs = packages(args.lock)
    payload = json.dumps({"queries": [
        {"package": {"ecosystem": "npm", "name": ad}, "version": surum}
        for ad, surum in pkgs
    ]}).encode("utf-8")
    request = urllib.request.Request(
        OSV_URL, data=payload,
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed HTTPS host
        results = json.load(response).get("results", [])
    allowed = set(args.allow)
    findings = []
    for (ad, surum), result in zip(pkgs, results):
        for vuln in result.get("vulns", []):
            vuln_id = vuln.get("id", "UNKNOWN")
            if vuln_id not in allowed:
                findings.append((ad, surum, vuln_id))
    if findings:
        for ad, surum, vuln_id in findings:
            print(f"OSV(npm): {ad}@{surum}: {vuln_id}")
        return 1
    print(f"OSV(npm) OK: {len(pkgs)} paket tarandi")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
