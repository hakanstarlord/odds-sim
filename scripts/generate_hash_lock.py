"""Generate a CPython 3.12/Linux x86_64 hash-locked requirements file."""

from __future__ import annotations

import argparse
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path


PIN_RE = re.compile(r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)(?:\s+\\)?$")
GLIBC_MAX = (2, 39)  # Ubuntu 24.04 uretim hedefi


def compatible_wheel(filename: str) -> bool:
    lower = filename.lower()
    if not lower.endswith(".whl"):
        return False
    if lower.endswith("-none-any.whl"):
        return True
    if "manylinux" not in lower or "x86_64" not in lower:
        return False
    # Alpine/musl tekerleri Ubuntu'da kullanilamaz. Ayrica hedef sunucunun
    # glibc 2.39'undan daha yeni bir manylinux etiketi kabul edilmez.
    policies = [tuple(map(int, match)) for match in re.findall(
        r"manylinux_(\d+)_(\d+)_x86_64", lower)]
    legacy_policy = any(tag in lower for tag in (
        "manylinux1_x86_64", "manylinux2010_x86_64", "manylinux2014_x86_64"))
    if not legacy_policy and not any(policy <= GLIBC_MAX for policy in policies):
        return False

    if "-cp312-cp312-" in lower or "-cp312-none-" in lower or "-py3-none-" in lower:
        return True
    abi3 = re.search(r"-cp(\d{2,3})-abi3-", lower)
    return bool(abi3 and int(abi3.group(1)) <= 312)


def hashes(name: str, version: str) -> list[str]:
    url = "https://pypi.org/pypi/{}/{}/json".format(
        urllib.parse.quote(name), urllib.parse.quote(version))
    with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310 - fixed HTTPS host
        data = json.load(response)
    values = sorted({
        item["digests"]["sha256"]
        for item in data.get("urls", [])
        if compatible_wheel(item.get("filename", "")) and item.get("digests", {}).get("sha256")
    })
    if not values:
        raise RuntimeError(f"CPython 3.12/Linux x86_64 wheel bulunamadi: {name}=={version}")
    return values


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    pins = []
    for raw in args.input.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if (not line or line.startswith("#") or line.startswith("--")
                or line.startswith("--hash=")):
            continue
        match = PIN_RE.fullmatch(line)
        if not match:
            raise SystemExit(f"Yalniz tam pin kabul edilir: {line}")
        pins.append(match.groups())

    output = [
        "# HASH KILIDI - scripts/generate_hash_lock.py ile uretilir.",
        "# Hedef: CPython 3.12, Linux x86_64; sdist kurulumu yasaktir.",
        "--index-url https://pypi.org/simple",
        "--only-binary=:all:",
        "--require-hashes",
        "",
    ]
    for name, version in pins:
        values = hashes(name, version)
        output.append(f"{name}=={version} \\")
        for index, value in enumerate(values):
            suffix = " \\" if index < len(values) - 1 else ""
            output.append(f"    --hash=sha256:{value}{suffix}")
    args.output.write_text("\n".join(output) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
