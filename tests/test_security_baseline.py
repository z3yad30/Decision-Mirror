"""Regression tests for the repository secret scanner."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCANNER = Path(__file__).resolve().parents[1] / "scripts" / "check_secrets.py"
REPOSITORY = Path(__file__).resolve().parents[1]


def _track(root: Path, relative: str, content: bytes | str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(root), "add", "--", relative],
        check=True,
        capture_output=True,
    )


def _scan(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCANNER), "--root", str(root)],
        check=False,
        capture_output=True,
        text=True,
    )


def _git_repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, capture_output=True)
    return tmp_path


def test_clean_repository_and_placeholder_example_pass(tmp_path: Path) -> None:
    root = _git_repo(tmp_path)
    _track(root, ".env.example", "GROQ_API_KEY=your_groq_api_key_here\n")
    _track(root, "README.md", "No credentials here.\n")

    result = _scan(root)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Secret scan passed" in result.stdout


def test_nonplaceholder_credential_in_env_example_is_reported_safely(
    tmp_path: Path,
) -> None:
    root = _git_repo(tmp_path)
    value = "gsk_" + "F" * 24
    _track(root, ".env.example", f"GROQ_API_KEY={value}\n")

    result = _scan(root)

    assert result.returncode == 1
    assert "Groq API key" in result.stdout
    assert value not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("secret", "label"),
    [
        ("gsk_" + "A" * 24, "Groq API key"),
        ("ghp_" + "B" * 30, "GitHub token"),
        ("github_pat_" + "C" * 24, "GitHub token"),
        ("AKIA" + "1" * 16, "AWS access key"),
        ("-----BEGIN " + "PRIVATE KEY-----", "private key"),
    ],
)
def test_supported_credential_patterns_fail_without_echoing_value(
    tmp_path: Path, secret: str, label: str
) -> None:
    root = _git_repo(tmp_path)
    _track(root, "config.txt", f"credential={secret}\n")

    result = _scan(root)

    assert result.returncode == 1
    assert label in result.stdout
    assert secret not in result.stdout + result.stderr


def test_nonempty_groq_environment_assignment_fails_without_echoing_value(
    tmp_path: Path,
) -> None:
    root = _git_repo(tmp_path)
    value = "private-value-that-must-not-be-printed"
    _track(root, "settings.env", f"GROQ_API_KEY={value}\n")

    result = _scan(root)

    assert result.returncode == 1
    assert "non-empty GROQ_API_KEY" in result.stdout
    assert value not in result.stdout + result.stderr


def test_empty_groq_assignment_followed_by_prose_is_not_reported(
    tmp_path: Path,
) -> None:
    root = _git_repo(tmp_path)
    _track(
        root,
        "docs/brief.md",
        "GROQ_API_KEY=\nThis is documentation, not a credential.\n",
    )

    result = _scan(root)

    assert result.returncode == 0, result.stdout + result.stderr

def test_tracked_env_file_fails_without_echoing_contents(tmp_path: Path) -> None:
    root = _git_repo(tmp_path)
    value = "do-not-print-this-env-content"
    _track(root, ".env", f"GROQ_API_KEY={value}\n")

    result = _scan(root)

    assert result.returncode == 1
    assert "tracked environment file" in result.stdout
    assert value not in result.stdout + result.stderr


def test_untracked_secret_file_is_outside_tracked_file_scan(tmp_path: Path) -> None:
    root = _git_repo(tmp_path)
    value = "gsk_" + "D" * 24
    (root / "local.txt").write_text(value, encoding="utf-8")

    result = _scan(root)

    assert result.returncode == 0, result.stdout + result.stderr


def test_binary_tracked_file_is_skipped(tmp_path: Path) -> None:
    root = _git_repo(tmp_path)
    _track(root, "fixture.bin", b"binary\x00gsk_" + b"E" * 24)

    result = _scan(root)

    assert result.returncode == 0, result.stdout + result.stderr


def test_repository_secret_scan_passes() -> None:
    result = _scan(REPOSITORY)

    assert result.returncode == 0, result.stdout + result.stderr


def test_env_is_ignored() -> None:
    gitignore = (REPOSITORY / ".gitignore").read_text(encoding="utf-8")

    assert ".env" in gitignore.splitlines()


def test_env_example_has_empty_groq_assignment() -> None:
    example = (REPOSITORY / ".env.example").read_text(encoding="utf-8")

    assignment = next(
        (line for line in example.splitlines() if line.strip().startswith("GROQ_API_KEY=")),
        None,
    )
    assert assignment is not None
    value = assignment.split("=", 1)[1].split("#", 1)[0].strip()
    assert value == ""
