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
    ROLES as REGISTRY_ROLES,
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
    for role in REGISTRY_ROLES:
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


def prompt_sha(prompts_root: Path, role: str) -> str:
    text = (prompts_root / role / "v0.1.md").read_text(encoding="utf-8")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_run(
    runs_dir: Path,
    role: str,
    *,
    filled: bool,
    client: str = "groq",
    samples: int = 16,
    failed: int = 0,
    without_model: int = 0,
    rejected: int = 0,
    reject_rows: bool = True,
    prompt_sha256: str | None = None,
    prompts_root: Path | None = None,
    sheet: bool = True,
    run_name: str | None = None,
) -> Path:
    run_dir = runs_dir / (
        run_name or f"f3-{role}__fake-client__synthetic__abcd1234__fake"
    )
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "manifest.json").write_text(
        json.dumps({"role": role, "client": client, "planned": samples + failed}),
        encoding="utf-8",
    )
    sha = prompt_sha256
    if sha is None:
        assert prompts_root is not None, "pass the prompt hash or the prompts root"
        sha = prompt_sha(prompts_root, role)
    prefix = f"f3-{role}" if run_name is None else run_name.split("__")[0] + "-b"
    records = [
        {
            "sample_id": f"{prefix}-sample-{index:02d}",
            "role": role,
            "status": "ok",
            "prompt_version": "v0.1",
            "prompt_sha256": sha,
            "model_called": index >= without_model,
        }
        for index in range(samples)
    ] + [
        {
            "sample_id": f"{prefix}-rejected-{index:02d}",
            "role": role,
            "status": "rejected",
            "prompt_version": "v0.1",
            "prompt_sha256": sha,
            "model_called": True,
            "errors": ["the validator refused this reply"],
        }
        for index in range(rejected)
    ] + [
        {
            "sample_id": f"{prefix}-failed-{index:02d}",
            "role": role,
            "status": "error",
            "prompt_version": "v0.1",
            "prompt_sha256": sha,
        }
        for index in range(failed)
    ]
    (run_dir / "samples.jsonl").write_text(
        "\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8"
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
    if not sheet:
        return run_dir
    with (run_dir / "review_sheet.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        sheet_ids = [f"{prefix}-sample-{index:02d}" for index in range(samples)]
        if reject_rows:
            sheet_ids += [
                f"{prefix}-rejected-{index:02d}" for index in range(rejected)
            ]
        for sample_id in sheet_ids:
            for slot in ("reviewer_1", "reviewer_2"):
                writer.writerow(
                    {
                    "sample_id": sample_id,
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
    write_run(runs_dir, "advisor", filled=False, prompts_root=prompts_root)
    with pytest.raises(PromptRegistryError, match="still unfilled"):
        freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)
    entry = read_registry(prompts_root, "advisor")["prompts"][0]
    assert entry["status"] == "draft"


def test_a_half_filled_row_does_not_count_as_reviewed(freezer, prompts_root, tmp_path):
    """Every deciding item must be answered, not just one of them."""
    runs_dir = tmp_path / "runs"
    run_dir = write_run(runs_dir, "advisor", filled=True, prompts_root=prompts_root)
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
    """Enough real samples but nobody rated them: still no freeze."""
    runs_dir = tmp_path / "runs"
    write_run(runs_dir, "advisor", filled=True, prompts_root=prompts_root, sheet=False)
    with pytest.raises(PromptRegistryError, match="no review sheet"):
        freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)


def test_no_runs_at_all_means_no_freeze(freezer, prompts_root, tmp_path):
    with pytest.raises(PromptRegistryError, match="at least 15"):
        freezer.freeze(
            "advisor", prompts_root=prompts_root, runs_dir=tmp_path / "runs"
        )


def test_a_thin_review_cannot_freeze_a_prompt(freezer, prompts_root, tmp_path):
    """One reviewed sample is not the F3 review, however complete it looks."""
    runs_dir = tmp_path / "runs"
    write_run(
        runs_dir, "advisor", filled=True, prompts_root=prompts_root, samples=1
    )
    with pytest.raises(PromptRegistryError, match="only 1 finished"):
        freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)
    assert read_registry(prompts_root, "advisor")["prompts"][0]["status"] == "draft"


def test_failed_samples_do_not_count_towards_the_fifteen(
    freezer, prompts_root, tmp_path
):
    runs_dir = tmp_path / "runs"
    write_run(
        runs_dir,
        "advisor",
        filled=True,
        prompts_root=prompts_root,
        samples=14,
        failed=4,
    )
    with pytest.raises(PromptRegistryError, match="only 14 finished"):
        freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)


def test_a_sample_the_model_never_answered_does_not_count(freezer, prompts_root, tmp_path):
    """A ready signal answered without a model call is not model output."""
    runs_dir = tmp_path / "runs"
    write_run(
        runs_dir,
        "advisor",
        filled=True,
        prompts_root=prompts_root,
        samples=15,
        without_model=1,
    )
    with pytest.raises(PromptRegistryError, match="only 14 finished"):
        freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)


@pytest.mark.parametrize("role", ROLES)
def test_filling_only_the_ok_rows_lets_every_role_freeze(
    freezer, prompts_root, tmp_path, role
):
    """A rejected reply has no output to rate, so its blank row must not block."""
    runs_dir = tmp_path / "runs"
    write_run(
        runs_dir,
        role,
        filled=True,
        prompts_root=prompts_root,
        samples=15,
        rejected=2,
    )
    sha256 = freezer.freeze(role, prompts_root=prompts_root, runs_dir=runs_dir)
    entry = read_registry(prompts_root, role)["prompts"][0]
    assert entry["status"] == "frozen"
    assert entry["sha256"] == sha256
    assert entry["review_complete"] is True
    # The blank rows for the rejected samples exist and were ignored.
    assert entry["review_rows"] == 30


def test_a_row_for_a_rejected_sample_is_not_counted_as_open(
    freezer, prompts_root, tmp_path
):
    runs_dir = tmp_path / "runs"
    write_run(
        runs_dir, "advisor", filled=False, prompts_root=prompts_root, samples=15
    )
    with pytest.raises(PromptRegistryError, match="still unfilled"):
        freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)


def test_fifteen_finished_samples_across_runs_are_enough(
    freezer, prompts_root, tmp_path
):
    runs_dir = tmp_path / "runs"
    write_run(runs_dir, "advisor", filled=True, prompts_root=prompts_root, samples=10)
    other = write_run(
        runs_dir,
        "advisor",
        filled=True,
        prompts_root=prompts_root,
        samples=5,
        run_name="f3-advisor__fake-client__synthetic__efgh5678__fake",
    )
    assert other.exists()
    sha256 = freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)
    entry = read_registry(prompts_root, "advisor")["prompts"][0]
    assert entry["sha256"] == sha256
    assert entry["review_samples"] == 15


def test_samples_from_another_prompt_cannot_freeze_this_one(
    freezer, prompts_root, tmp_path
):
    """A fabricated or stale hash means the review was of some other text."""
    runs_dir = tmp_path / "runs"
    write_run(
        runs_dir,
        "advisor",
        filled=True,
        prompts_root=prompts_root,
        prompt_sha256="deadbeef" * 8,
    )
    with pytest.raises(PromptRegistryError, match="were not made from") as error:
        freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)
    message = str(error.value)
    assert "deadbeef" in message
    assert prompt_sha(prompts_root, "advisor") in message
    assert read_registry(prompts_root, "advisor")["prompts"][0]["status"] == "draft"


def test_freezing_records_the_hash_and_flips_the_status(freezer, prompts_root, tmp_path):
    runs_dir = tmp_path / "runs"
    run_dir = write_run(runs_dir, "advisor", filled=True, prompts_root=prompts_root)
    sha256 = freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)

    entry = read_registry(prompts_root, "advisor")["prompts"][0]
    assert entry["status"] == "frozen"
    assert entry["sha256"] == sha256
    assert entry["review_runs"] == [run_dir.name]
    assert entry["review_rows"] == 32
    assert entry["review_samples"] == 16
    assert entry["prompt_identity_checked"] is True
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
    write_run(runs_dir, "describer", filled=True, prompts_root=prompts_root)
    first = freezer.freeze("describer", prompts_root=prompts_root, runs_dir=runs_dir)
    with pytest.raises(PromptRegistryError, match="already frozen"):
        freezer.freeze("describer", prompts_root=prompts_root, runs_dir=runs_dir)
    assert read_registry(prompts_root, "describer")["prompts"][0]["sha256"] == first


def test_force_freezes_and_records_that_the_review_was_incomplete(
    freezer, prompts_root, tmp_path
):
    runs_dir = tmp_path / "runs"
    write_run(runs_dir, "elicitation", filled=False, prompts_root=prompts_root)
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
    write_run(runs_dir, "advisor", filled=True, prompts_root=prompts_root)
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
    write_run(runs_dir, "advisor", filled=True, client="fake", prompts_root=prompts_root)
    with pytest.raises(PromptRegistryError, match="real run"):
        freezer.freeze("advisor", prompts_root=prompts_root, runs_dir=runs_dir)
    assert read_registry(prompts_root, "advisor")["prompts"][0]["status"] == "draft"
