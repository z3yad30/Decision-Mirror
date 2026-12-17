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
