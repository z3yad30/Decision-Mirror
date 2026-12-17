"""Every registered prompt version is the file on disk, and the log names it.

A registry entry is the promise that a version's text is what it says it is. If
a prompt file is edited without its registry entry changing, the recorded hash
is a lie: the frozen text a run reports is no longer the text the model read.
The loader checks the version it loads; these tests check every version in every
role registry, so an older version cannot drift unnoticed either.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from decision_mirror.advisory.prompt_registry import ROLES

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "prompts"


def _entries(role: str, prompts_root: Path) -> list[dict]:
    stored = json.loads((prompts_root / role / "registry.json").read_text(encoding="utf-8"))
    return list(stored.get("prompts") or [])


def _mismatches(prompts_root: Path) -> list[str]:
    """Every registered version whose file is missing or has a different hash."""
    problems: list[str] = []
    for role in ROLES:
        for entry in _entries(role, prompts_root):
            path = prompts_root / role / entry["file"]
            if not path.is_file():
                problems.append(f"{role} {entry['version']}: missing {entry['file']}")
                continue
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            if actual != entry["sha256"]:
                problems.append(
                    f"{role} {entry['version']}: registry says {entry['sha256']}, "
                    f"{entry['file']} is {actual}"
                )
    return problems


def test_every_registered_prompt_version_matches_its_file():
    problems = _mismatches(PROMPTS)
    assert not problems, (
        "a prompt file changed without updating its registry entry: "
        + "; ".join(problems)
    )


def test_every_registered_version_is_in_its_changelog():
    missing: list[str] = []
    for role in ROLES:
        changelog = (PROMPTS / role / "CHANGELOG.md").read_text(encoding="utf-8")
        for entry in _entries(role, PROMPTS):
            if entry["version"] not in changelog:
                missing.append(f"{role} {entry['version']}")
    assert not missing, "versions with no CHANGELOG line: " + ", ".join(missing)


def test_editing_a_prompt_without_the_registry_fails_the_check(tmp_path):
    # The check above is only worth its keep if it fails on the thing it exists
    # for: a prompt file edited with its registry left alone.
    for role in ROLES:
        shutil.copytree(PROMPTS / role, tmp_path / role)

    edited = tmp_path / "advisor" / "v1.1.md"
    edited.write_text(
        edited.read_text(encoding="utf-8") + "\nOne more rule, added by hand.\n",
        encoding="utf-8",
    )

    problems = _mismatches(tmp_path)

    assert len(problems) == 1
    assert problems[0].startswith("advisor v1.1:")


def test_the_check_passes_on_the_copied_tree_until_something_changes(tmp_path):
    # The same tree, unedited, is clean: the failure above comes from the edit
    # and not from copying the files somewhere else.
    for role in ROLES:
        shutil.copytree(PROMPTS / role, tmp_path / role)

    assert _mismatches(tmp_path) == []


@pytest.mark.parametrize("role", sorted(ROLES))
def test_each_role_registry_lists_its_own_files_only(role):
    for entry in _entries(role, PROMPTS):
        assert (PROMPTS / role / entry["file"]).is_file(), f"{role}/{entry['file']}"
        assert "/" not in entry["file"] or entry["file"].startswith("legacy/"), entry["file"]


def test_no_role_prompt_has_a_carriage_return():
    # A Windows checkout with autocrlf on would rewrite these files and break
    # every recorded hash. .gitattributes pins the role folders to LF; this test
    # catches the case where a file arrived with CR bytes anyway, so the drift
    # test above can never fail for a reason nobody can see.
    offenders: list[str] = []
    for role in ROLES:
        for entry in _entries(role, PROMPTS):
            path = PROMPTS / role / entry["file"]
            if not path.is_file():
                continue
            if b"\r" in path.read_bytes():
                offenders.append(f"{role}/{entry['file']}")
    assert not offenders, "these role prompts have CR bytes: " + ", ".join(offenders)


def test_every_role_prompt_is_pinned_to_lf_in_gitattributes():
    import subprocess

    attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    for role in ROLES:
        assert f"prompts/{role}/** text eol=lf" in attributes, role
    # The whole folder, so a version added later cannot be missed.
    for role in ROLES:
        listed = subprocess.run(
            ["git", "ls-files", "--eol", f"prompts/{role}"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        ).stdout.splitlines()
        for line in listed:
            if not line.strip():
                continue
            assert "attr/text eol=lf" in line, line
            assert "w/crlf" not in line, line
