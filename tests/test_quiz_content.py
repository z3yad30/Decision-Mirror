"""Regression tests for the WP6 Wave 1 quiz content and key."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "data" / "gold" / "quiz_gold_v1.0.json"
CONTENT = ROOT / "data" / "processed" / "quiz_content_v1.json"
KEY = ROOT / "data" / "processed" / "quiz_key_v1.json"
MANIFEST = ROOT / "data" / "processed" / "quiz_MANIFEST.json"
BUILDER = ROOT / "scripts" / "build_quiz_content.py"

FORBIDDEN_CONTENT_KEYS = {
    "trait_id",
    "gold",
    "gold_value",
    "evidence",
    "confidence",
    "value",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_quiz_content_structure_and_forbidden_fields() -> None:
    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    content = json.loads(CONTENT.read_text(encoding="utf-8"))

    assert len(content["questions"]) == 25
    for question in content["questions"]:
        assert set(question) == {"question_id", "scenario", "options"}
        assert len(question["options"]) == 5
        for option in question["options"]:
            assert set(option) == {"option_id", "text"}

    forbidden = []

    def visit(value: object) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                lowered = str(key).lower()
                if (
                    lowered in FORBIDDEN_CONTENT_KEYS
                    or lowered.startswith("gold")
                    or lowered == "trait"
                ):
                    forbidden.append(str(key))
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(content)
    assert forbidden == []

    trait_names = {
        trait["name"].lower()
        for trait in gold["metadata"]["traits"].values()
    }
    text = json.dumps(content).lower()
    assert not any(name in text for name in trait_names)


def test_key_covers_every_gold_answer_exactly() -> None:
    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    key = json.loads(KEY.read_text(encoding="utf-8"))

    gold_records = {
        (question["question_id"], str(option["answer"])): (
            question["trait_id"],
            option["gold_value"],
        )
        for question in gold["questions"]
        for option in question["options"]
    }
    key_records = {
        (record["question_id"], record["option_id"]): (
            record["trait_id"],
            record["gold_value"],
        )
        for record in key
    }

    assert len(key) == 125
    assert key_records == gold_records


def test_option_order_is_shuffled_and_recorded() -> None:
    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    content = json.loads(CONTENT.read_text(encoding="utf-8"))

    anchored_order = []
    for question in gold["questions"]:
        anchored_order.append(
            [str(option["answer"]) for option in question["options"]]
        )
    original_is_correlated = all(
        order == ["A", "B", "C", "D", "E"]
        for order in anchored_order
    )

    assert original_is_correlated
    assert content["shuffle_seed"] == 42
    assert set(content["displayed_option_order"]) == {
        question["question_id"] for question in gold["questions"]
    }
    for question in content["questions"]:
        displayed = [option["option_id"] for option in question["options"]]
        assert content["displayed_option_order"][question["question_id"]] == displayed
        assert set(displayed) == {"A", "B", "C", "D", "E"}


def test_manifest_hashes_are_correct() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    files = manifest["files"]

    assert manifest["hash_algorithm"] == "SHA-256"
    assert files["data/gold/quiz_gold_v1.0.json"] == sha256(GOLD)
    assert files["data/processed/quiz_content_v1.json"] == sha256(CONTENT)
    assert files["data/processed/quiz_key_v1.json"] == sha256(KEY)


def test_builder_is_deterministic(tmp_path: Path) -> None:
    run1 = tmp_path / "run1"
    run2 = tmp_path / "run2"
    subprocess.run(
        [sys.executable, str(BUILDER), "--output-dir", str(run1)],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(
        [sys.executable, str(BUILDER), "--output-dir", str(run2)],
        cwd=ROOT,
        check=True,
    )

    for filename, committed in (
        ("quiz_content_v1.json", CONTENT),
        ("quiz_key_v1.json", KEY),
        ("quiz_MANIFEST.json", MANIFEST),
    ):
        assert (run1 / filename).read_bytes() == (run2 / filename).read_bytes()
        assert (run1 / filename).read_bytes() == committed.read_bytes()
