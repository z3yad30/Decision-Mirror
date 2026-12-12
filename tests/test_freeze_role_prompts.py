"""Freezing a role prompt after the F3 review.

The registry, the prompt files and the review sheets are all built in a
temporary directory here, so the real prompts are never touched by a test.
"""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from decision_mirror.advisory.prompt_registry import (
    PromptRegistryError,
    load_prompt,
)

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "freeze_role_prompts.py"
ROLES = ("elicitation", "advisor", "describer")


def _load():
    spec = importlib.util.spec_from_file_location("freeze_role_prompts", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def freezer():
    return _load()


@pytest.fixture
def prompts_root(tmp_path):
    root = tmp_path / "prompts"
    for role in ROLES:
        directory = root / role
        directory.mkdir(parents=True)
        text = f"{role} prompt text, draft one\n"
        (directory / "v0.1.md").write_text(text, encoding="utf-8")
        (directory / "registry.json").write_text(
            json.dumps(
                {
                    "role": role,
                    "prompts": [
                        {
                            "version": "v0.1",
                            "file": "v0.1.md",
                            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                            "status": "draft",
                            "parent": None,
                            "created": "2026-12-12",
                            "placeholder": False,
                            "summary": "test prompt",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        (directory / "CHANGELOG.md").write_text(f"# {role} changelog\n", encoding="utf-8")
    return root


def write_run(
    runs_dir: Path, role: str, *, filled: bool, client: str = "groq"
) -> Path:
    run_dir = runs_dir / f"f3-{role}__fake-client__synthetic__abcd1234__fake"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps({"role": role, "client": client, "planned": 2}), encoding="utf-8"
    )
    columns = [
        "sample_id",
        "role",
        "kind",
        "source",
        "session_id",
        "reviewer_slot",
        "reviewer_name",
        "item_1",
        "item_2",
        "item_3",
        "item_4",
        "item_5",
        "item_6",
        "item_7",
        "item_8",
        "verdict",
        "review_status",
    ]
    with (run_dir / "review_sheet.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for slot in ("reviewer_1", "reviewer_2"):
            writer.writerow(
                {
                    "sample_id": "f3-elicitation-syn_f3_s01-q1",
                    "role": role,
                    "kind": "question",
                    "source": "synthetic",
                    "session_id": "SYN_F3_S01",
                    "reviewer_slot": slot,
                    "reviewer_name": "Reviewer" if filled else "",
                    "item_1": "Yes" if filled else "",
                    "item_2": "Yes" if filled else "",
                    "item_3": "Yes" if filled else "",
                    "item_4": "Yes" if filled else "",
                    "item_5": "Yes" if filled else "",
                    "item_6": "Yes" if filled else "",
                    "item_7": "Yes" if filled else "",
                    "item_8": "Yes" if filled else "",
                    "verdict": "PASS" if filled else "",
                    "review_status": "DONE" if filled else "PENDING",
                }
            )
    return run_dir


def read_registry(prompts_root: Path, role: str) -> dict:
    return json.loads((prompts_root / role / "registry.json").read_text(encoding="utf-8"))


def test_freezing_is_refused_while_a_review_is_unfilled(freezer, prompts_root, tmp_path):
    runs_dir = tmp_path / "runs"
    write_run(runs_dir, "advisor", filled=False)
    with pytest.raises(PromptRegistryError, match="still unfilled"):
        freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)
    entry = read_registry(prompts_root, "advisor")["prompts"][0]
    assert entry["status"] == "draft"


def test_a_half_filled_row_does_not_count_as_reviewed(freezer, prompts_root, tmp_path):
    """Every deciding item must be answered, not just one of them."""
    runs_dir = tmp_path / "runs"
    run_dir = write_run(runs_dir, "advisor", filled=True)
    path = run_dir / "review_sheet.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    for row in rows:
        row["item_8"] = ""
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(PromptRegistryError, match="still unfilled"):
        freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)


def test_the_deciding_items_match_the_generator(freezer):
    """The freeze step and the sheet must agree on what decides pass."""
    spec = importlib.util.spec_from_file_location(
        "generate_role_samples_for_freeze",
        SCRIPT.parent / "generate_role_samples.py",
    )
    generator = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = generator
    spec.loader.exec_module(generator)
    assert {
        kind: tuple(items) for kind, items in generator.DECIDING_ITEMS.items()
    } == freezer.DECIDING_ITEMS


def test_no_review_sheet_means_no_freeze(freezer, prompts_root, tmp_path):
    with pytest.raises(PromptRegistryError, match="no review sheet"):
        freezer.freeze(
            "advisor", prompts_root=prompts_root, runs_dir=tmp_path / "runs"
        )


def test_freezing_records_the_hash_and_flips_the_status(freezer, prompts_root, tmp_path):
    runs_dir = tmp_path / "runs"
    run_dir = write_run(runs_dir, "advisor", filled=True)
    sha256 = freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)

    entry = read_registry(prompts_root, "advisor")["prompts"][0]
    assert entry["status"] == "frozen"
    assert entry["sha256"] == sha256
    assert entry["review_runs"] == [run_dir.name]
    assert entry["review_rows"] == 2
    assert entry["review_complete"] is True
    assert entry["frozen_at"]

    loaded = load_prompt("advisor", prompts_root=prompts_root)
    assert loaded.status == "frozen"
    assert loaded.sha256 == sha256
    assert loaded.matches_registry

    changelog = (prompts_root / "advisor" / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "frozen" in changelog and sha256 in changelog


def test_a_frozen_prompt_is_never_rewritten(freezer, prompts_root, tmp_path):
    runs_dir = tmp_path / "runs"
    write_run(runs_dir, "describer", filled=True)
    first = freezer.freeze("describer", prompts_root=prompts_root, runs_dir=runs_dir)
    with pytest.raises(PromptRegistryError, match="already frozen"):
        freezer.freeze("describer", prompts_root=prompts_root, runs_dir=runs_dir)
    assert read_registry(prompts_root, "describer")["prompts"][0]["sha256"] == first


def test_force_freezes_and_records_that_the_review_was_incomplete(
    freezer, prompts_root, tmp_path
):
    runs_dir = tmp_path / "runs"
    write_run(runs_dir, "elicitation", filled=False)
    freezer.freeze(
        "elicitation", prompts_root=prompts_root, runs_dir=runs_dir, force=True
    )
    entry = read_registry(prompts_root, "elicitation")["prompts"][0]
    assert entry["status"] == "frozen"
    assert entry["review_complete"] is False
    assert "forced with rows unfilled" in (
        prompts_root / "elicitation" / "CHANGELOG.md"
    ).read_text(encoding="utf-8")


def test_dry_run_writes_nothing(freezer, prompts_root, tmp_path):
    runs_dir = tmp_path / "runs"
    write_run(runs_dir, "advisor", filled=True)
    before = (prompts_root / "advisor" / "registry.json").read_text(encoding="utf-8")
    sha256 = freezer.freeze(
        "advisor", prompts_root=prompts_root, runs_dir=runs_dir, dry_run=True
    )
    assert sha256
    assert (prompts_root / "advisor" / "registry.json").read_text(encoding="utf-8") == before


def test_check_reports_a_changed_draft_file(freezer, prompts_root, capsys):
    assert freezer.check(prompts_root) == 0
    capsys.readouterr()
    (prompts_root / "advisor" / "v0.1.md").write_text("changed\n", encoding="utf-8")
    assert freezer.check(prompts_root) == 1
    out = capsys.readouterr().out
    assert "HASH MISMATCH" in out


def test_a_fake_run_cannot_freeze_a_prompt(freezer, prompts_root, tmp_path):
    """A --fake run is a smoke test; its sheet is not the F3 review."""
    runs_dir = tmp_path / "runs"
    write_run(runs_dir, "advisor", filled=True, client="fake")
    with pytest.raises(PromptRegistryError, match="real run"):
        freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)
    assert read_registry(prompts_root, "advisor")["prompts"][0]["status"] == "draft"
