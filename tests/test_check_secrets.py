"""The secret scanner must catch a planted provider credential.

Each test builds a throwaway git repository, plants a fake credential, and
expects the scanner to fail on it. The planted values are invented here.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_secrets  # noqa: E402

# Built from parts so this file never contains a credential-shaped literal.
FAKE_CLOUDFLARE_TOKEN = "Zx9Qw2Er7Ty4Ui6" + "Op8As3Df5Gh1Jk0Lm2Nb4Vc6X"
FAKE_CLOUDFLARE_ACCOUNT = "9f2c7b1a4d6e8f0a" + "2b3c4d5e6f7a8b9c"
FAKE_GROQ_KEY = "gsk_" + "A1b2C3d4E5f6G7h8I9j0" + "K1l2M3n4O5p6Q7r8"


def make_repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)
    return tmp_path


def write_and_track(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    subprocess.run(["git", "add", name], cwd=root, check=True)


def test_a_planted_cloudflare_token_in_a_tracked_file_fails(tmp_path):
    root = make_repo(tmp_path)
    write_and_track(root, "notes.md", f"cloudflare token {FAKE_CLOUDFLARE_TOKEN}\n")

    findings = check_secrets.scan(root)

    assert findings
    assert any("Cloudflare API token" in finding for finding in findings)


def test_a_planted_cloudflare_account_id_in_a_tracked_file_fails(tmp_path):
    root = make_repo(tmp_path)
    write_and_track(root, "notes.md", f"CLOUDFLARE_ACCOUNT_ID={FAKE_CLOUDFLARE_ACCOUNT}\n")

    findings = check_secrets.scan(root)

    assert any("Cloudflare account id" in finding for finding in findings)


def test_a_planted_token_in_an_untracked_payload_file_fails(tmp_path):
    root = make_repo(tmp_path)
    payload = root / "docs/review/payloads/run.json"
    payload.parent.mkdir(parents=True, exist_ok=True)
    payload.write_text(f'{{"note": "cloudflare token {FAKE_CLOUDFLARE_TOKEN}"}}', encoding="utf-8")

    findings = check_secrets.scan(root)

    assert any("payloads/run.json" in finding for finding in findings)


def test_a_planted_groq_key_still_fails(tmp_path):
    root = make_repo(tmp_path)
    write_and_track(root, "notes.md", f"key {FAKE_GROQ_KEY}\n")

    findings = check_secrets.scan(root)

    assert any("Groq API key" in finding for finding in findings)


def test_a_hash_with_no_provider_context_is_not_a_finding(tmp_path):
    root = make_repo(tmp_path)
    write_and_track(
        root,
        "package-lock.json",
        '{"integrity": "sha512-'
        + FAKE_CLOUDFLARE_TOKEN
        + '", "id": "'
        + FAKE_CLOUDFLARE_ACCOUNT
        + '"}\n',
    )

    assert check_secrets.scan(root) == []


def test_an_empty_placeholder_in_the_env_example_is_not_a_finding(tmp_path):
    root = make_repo(tmp_path)
    write_and_track(
        root,
        ".env.example",
        "CLOUDFLARE_API_TOKEN= # your token\nCLOUDFLARE_ACCOUNT_ID=\n",
    )

    assert check_secrets.scan(root) == []


def test_the_repository_itself_is_clean():
    assert check_secrets.scan(ROOT) == []
