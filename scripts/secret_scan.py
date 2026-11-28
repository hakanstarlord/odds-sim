"""Small fail-closed secret scanner for Git-tracked source files."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "private-key": re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "github-token": re.compile(rb"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b"),
    "aws-access-key": re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "slack-token": re.compile(rb"\bxox[baprs]-[A-Za-z0-9-]{20,}\b"),
    "generic-secret": re.compile(
        rb"(?im)^\s*[A-Z0-9_]*(?:API_KEY|TOKEN|SECRET|PASSWORD)\s*=\s*['\"]?([A-Za-z0-9_./+=-]{20,})"
    ),
}
PLACEHOLDERS = (b"example", b"placeholder", b"sentinel", b"not_a_real", b"changeme")


def main() -> int:
    git = shutil.which("git")
    if not git:
        raise SystemExit("git bulunamadi")
    raw = subprocess.run(  # noqa: S603 - fixed read-only Git command
        [git, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT, check=True, capture_output=True
    ).stdout
    findings = []
    for item in raw.split(b"\0"):
        if not item:
            continue
        name = item.decode("utf-8")
        path = ROOT / name
        if not path.is_file() or path.stat().st_size > 5 * 1024 * 1024:
            continue
        data = path.read_bytes()
        if b"\0" in data:
            continue
        for label, pattern in PATTERNS.items():
            for match in pattern.finditer(data):
                value = match.group(1).lower() if match.lastindex else match.group(0).lower()
                if any(marker in value for marker in PLACEHOLDERS):
                    continue
                line = data.count(b"\n", 0, match.start()) + 1
                findings.append((name, line, label))
    for name, line, label in findings:
        print(f"SECRET: {name}:{line}: {label}")
    if findings:
        return 1
    print("SECRET SCAN OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
