#!/usr/bin/env python3
"""Build the deterministic client quiz and server-side answer key from gold data."""
from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GOLD_PATH = ROOT / "data" / "gold" / "quiz_gold_v1.0.json"
CONTENT_PATH = ROOT / "data" / "processed" / "quiz_content_v1.json"
KEY_PATH = ROOT / "data" / "processed" / "quiz_key_v1.json"
MANIFEST_PATH = ROOT / "data" / "processed" / "quiz_MANIFEST.json"
SHUFFLE_SEED = 42


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build() -> None:
    gold = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    questions = gold["questions"]

    if len(questions) != 25:
        raise ValueError("quiz gold must contain exactly 25 questions")

    rng = random.Random(SHUFFLE_SEED)
    content_questions: list[dict[str, object]] = []
    displayed_order: dict[str, list[str]] = {}
    key_records: list[dict[str, object]] = []

    for question in questions:
        question_id = question["question_id"]
        options = question["options"]
        if len(options) != 5:
            raise ValueError(f"{question_id} must contain exactly 5 options")

        option_ids = [str(option["answer"]) for option in options]
        rng.shuffle(option_ids)
        option_text = {
            str(option["answer"]): str(option["text"])
            for option in options
        }

        content_questions.append(
            {
                "question_id": question_id,
                "scenario": question["scenario"],
                "options": [
                    {"option_id": option_id, "text": option_text[option_id]}
                    for option_id in option_ids
                ],
            }
        )
        displayed_order[question_id] = option_ids

        trait_id = question["trait_id"]
        for option in options:
            key_records.append(
                {
                    "question_id": question_id,
                    "option_id": str(option["answer"]),
                    "trait_id": trait_id,
                    "gold_value": option["gold_value"],
                }
            )

    content = {
        "shuffle_seed": SHUFFLE_SEED,
        "displayed_option_order": displayed_order,
        "questions": content_questions,
    }

    CONTENT_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONTENT_PATH.write_text(
        json.dumps(content, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    KEY_PATH.write_text(
        json.dumps(key_records, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    manifest = {
        "version": "1.0",
        "hash_algorithm": "SHA-256",
        "files": {
            "data/gold/quiz_gold_v1.0.json": sha256(GOLD_PATH),
            "data/processed/quiz_content_v1.json": sha256(CONTENT_PATH),
            "data/processed/quiz_key_v1.json": sha256(KEY_PATH),
        },
    }
    MANIFEST_PATH.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    build()