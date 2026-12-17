"""The model gateway is the only door to a provider (SIDE TASK P1).

Nothing outside `common/gateway.py` may import a provider SDK, name a provider
URL or read a provider key, and the frontend may not mention a provider at all.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GATEWAY = ROOT / "src" / "decision_mirror" / "common" / "gateway.py"

# Files allowed to name a provider or its key, and why.
ALLOWED = {
    GATEWAY: "the gateway itself",
    # A secret scanner has to know the names of the secrets it looks for.
    ROOT / "scripts" / "check_secrets.py": "the secret scanner's pattern list",
    # The security tests write .env fixtures for that scanner, so they name the
    # key they are testing; they never call a provider.
    ROOT / "tests" / "test_security_baseline.py": "the secret scanner's tests",
}

FORBIDDEN = [
    (re.compile(r"^\s*(?:from|import)\s+groq\b", re.MULTILINE), "imports the Groq SDK"),
    (re.compile(r"^\s*(?:from|import)\s+openai\b", re.MULTILINE), "imports the OpenAI SDK"),
    (re.compile(r"api\.groq\.com"), "names the Groq URL"),
    (re.compile(r"api\.cloudflare\.com"), "names the Cloudflare URL"),
    (re.compile(r"GROQ_API_KEY"), "reads a Groq key"),
    (re.compile(r"CLOUDFLARE_API_TOKEN"), "reads a Cloudflare key"),
    (re.compile(r"CLOUDFLARE_ACCOUNT_ID"), "reads a Cloudflare account id"),
]


def _production_files():
    """Everything that runs for a person: the package and the scripts."""
    for base in ("src", "scripts"):
        yield from (ROOT / base).rglob("*.py")


def _all_python_files():
    for base in ("src", "scripts", "tests"):
        yield from (ROOT / base).rglob("*.py")


def test_no_production_file_imports_a_provider_or_reads_a_key():
    offenders = []
    for path in _production_files():
        if path in ALLOWED or path == Path(__file__).resolve():
            continue
        text = path.read_text(encoding="utf-8")
        for pattern, reason in FORBIDDEN:
            if pattern.search(text):
                offenders.append(f"{path.relative_to(ROOT)} {reason}")
    assert not offenders, offenders


def test_no_test_file_imports_a_provider_sdk():
    """A test may fake a provider error; it may not import the provider."""
    offenders = []
    for path in _all_python_files():
        if path == Path(__file__).resolve():
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"^\s*(?:from|import)\s+(?:groq|openai)\b", text, re.MULTILINE):
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, offenders


def test_the_frontend_names_no_provider_url_or_key():
    """The privacy notice names both providers on purpose; nothing else does."""
    offenders = []
    for path in (ROOT / "frontend" / "src").rglob("*"):
        if not path.is_file() or path.suffix not in {".ts", ".tsx", ".css", ".html"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore").lower()
        for needle in ("api.groq.com", "api.cloudflare.com", "gsk_"):
            if needle in text:
                offenders.append(f"{path.relative_to(ROOT)} contains {needle}")
        if path.name != "PrivacyNotice.tsx":
            for word in ("groq", "cloudflare", "workers ai"):
                if word in text:
                    offenders.append(f"{path.relative_to(ROOT)} names {word}")
    assert not offenders, offenders


def test_the_gateway_module_is_the_only_one_that_imports_http_for_a_provider():
    importers = []
    for path in _production_files():
        if path in ALLOWED or path == Path(__file__).resolve():
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"^\s*import httpx\b|^\s*from httpx\b", text, re.MULTILINE):
            importers.append(str(path.relative_to(ROOT)))
    # The retry layer reads httpx error types only, which is not a provider call.
    assert set(importers) <= {"src/decision_mirror/common/llm_retry.py"}, importers
