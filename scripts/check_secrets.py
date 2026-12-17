#!/usr/bin/env python3
"""Scan tracked repository files for credentials without printing their values."""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

# Cloudflare API tokens are 40 characters of [A-Za-z0-9_-] with no prefix, so
# the bare pattern demands mixed case and a digit to stay specific, and it only
# counts on a line that says what the value is.
CLOUDFLARE_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_-])(?=[A-Za-z0-9_-]{40}(?![A-Za-z0-9_-]))"
    r"(?=[A-Za-z0-9_-]*[a-z])(?=[A-Za-z0-9_-]*[A-Z])(?=[A-Za-z0-9_-]*[0-9])"
    r"[A-Za-z0-9_-]{40}"
)
# Cloudflare account ids are 32 hex characters.
CLOUDFLARE_ACCOUNT = re.compile(
    r"(?<![0-9a-fA-F])(?=[0-9a-fA-F]{32}(?![0-9a-fA-F]))[0-9a-fA-F]{32}"
)
PATTERNS = (
    ("Groq API key", re.compile(r"gsk_[A-Za-z0-9]{20,}")),
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    (
        "non-empty GROQ_API_KEY",
        re.compile(r"(?im)^[ \t]*GROQ_API_KEY[ \t]*=[ \t]*([^#\s].*?)[ \t]*$"),
    ),
    (
        "non-empty CLOUDFLARE_API_TOKEN",
        re.compile(
            r"(?im)^[ \t]*CLOUDFLARE_API_TOKEN[ \t]*=[ \t]*([^#\s].*?)[ \t]*$"
        ),
    ),
    (
        "non-empty CLOUDFLARE_ACCOUNT_ID",
        re.compile(
            r"(?im)^[ \t]*CLOUDFLARE_ACCOUNT_ID[ \t]*=[ \t]*([^#\s].*?)[ \t]*$"
        ),
    ),
)
# A bare Cloudflare value only counts when the same line says what it is:
# hashes in lock files and sample payloads look the same otherwise.
CLOUDFLARE_CONTEXT = re.compile(r"(?i)cloudflare|workers[ _-]?ai|api[ _-]?token|account[ _-]?id")
PLACEHOLDER_VALUE = re.compile(
    r"(?i)^(?:your_.+|<[^>]+>|placeholder|replace_me|changeme|example|dummy)$"
)
ENV_ASSIGNMENT = re.compile(
    r"^\s*(?:GROQ_API_KEY|CLOUDFLARE_API_TOKEN|CLOUDFLARE_ACCOUNT_ID)"
    r"\s*=\s*(.*?)\s*$",
    re.IGNORECASE,
)


REVIEWED_PAYLOADS = Path("docs/review/payloads")


def payload_paths(root: Path) -> list[Path]:
    """Every file under docs/review/payloads, tracked or not."""
    folder = root / REVIEWED_PAYLOADS
    if not folder.is_dir():
        return []
    return sorted(path for path in folder.rglob("*") if path.is_file())


def tracked_paths(root: Path) -> list[Path]:
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"],
        check=True,
        capture_output=True,
    )
    return [
        root / item.decode("utf-8", errors="surrogateescape")
        for item in result.stdout.split(b"\0")
        if item
    ]


def _scan_text(relative: str, content: bytes) -> str | None:
    if b"\0" in content:
        return None
    text = content.decode("utf-8", errors="replace")
    if relative == ".env.example":
        retained_lines = []
        for line in text.splitlines():
            assignment = ENV_ASSIGNMENT.match(line)
            value = assignment.group(1).strip().strip("\"'") if assignment else None
            if assignment and (not value or PLACEHOLDER_VALUE.fullmatch(value)):
                continue
            retained_lines.append(line)
        text = "\n".join(retained_lines)
    return text


def scan(root: Path) -> list[str]:
    findings: list[str] = []
    seen: set[Path] = set()
    candidates = tracked_paths(root) + payload_paths(root)
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        relative = path.relative_to(root).as_posix()
        if relative == ".env" or (relative.startswith(".env.") and relative != ".env.example"):
            findings.append(f"{relative}:1: tracked environment file")
            continue
        if not path.is_file():
            continue
        try:
            content = path.read_bytes()
        except OSError:
            findings.append(f"{relative}:1: unreadable tracked file")
            continue
        text = _scan_text(relative, content)
        if text is None:
            continue
        for label, pattern in PATTERNS:
            for match in pattern.finditer(text):
                line_number = text.count("\n", 0, match.start()) + 1
                findings.append(f"{relative}:{line_number}: possible {label}")
                break
        for line_number, line in enumerate(text.splitlines(), start=1):
            if not CLOUDFLARE_CONTEXT.search(line):
                continue
            for label, pattern in (
                ("Cloudflare API token", CLOUDFLARE_TOKEN),
                ("Cloudflare account id", CLOUDFLARE_ACCOUNT),
            ):
                if pattern.search(line):
                    findings.append(f"{relative}:{line_number}: possible {label}")
    return findings


def main(argv: list[str] | None = None) -> int:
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
