#!/usr/bin/env python3
"""Scan tracked repository files for credentials without printing secret values."""
from __future__ import annotations
import argparse
import re
import subprocess
import sys
from pathlib import Path
PATTERNS = (("Groq API key", re.compile(r"gsk_[A-Za-z0-9]{20,}")), ("private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")), ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")), ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")), ("non-empty GROQ_API_KEY", re.compile(r"(?im)^\s*GROQ_API_KEY\s*=\s*([^#\s].*?)\s*$")))
def tracked_paths(root: Path) -> list[Path]:
    result = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], check=True, capture_output=True)
    return [root / item.decode("utf-8") for item in result.stdout.split(b"\0") if item]
def scan(root: Path) -> list[str]:
    findings = []
    for path in tracked_paths(root):
        relative = path.relative_to(root).as_posix()
        if relative == ".env" or (relative.startswith(".env.") and relative != ".env.example"):
            findings.append(f"{relative}: tracked environment file")
            continue
        if not path.is_file():
            continue
        try:
            content = path.read_bytes()
        except OSError:
            findings.append(f"{relative}: unreadable tracked file")
            continue
        if b"\0" in content[:8192]:
            continue
        text = content.decode("utf-8", errors="replace")
        if relative == ".env.example":
            text = "\n".join(line for line in text.splitlines() if not re.match(r"\s*GROQ_API_KEY\s*=", line, re.I))
        for label, pattern in PATTERNS:
            if pattern.search(text):
                findings.append(f"{relative}: possible {label}")
    return findings
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    try:
        findings = scan(args.root.resolve())
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"secret scan could not complete: {type(exc).__name__}", file=sys.stderr)
        return 2
    if findings:
        for finding in findings:
            print(f"FAIL: {finding}")
        return 1
    print("Secret scan passed: no supported credential patterns in tracked files.")
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
