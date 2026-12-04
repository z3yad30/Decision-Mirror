#!/usr/bin/env python3
"""Build the deterministic client quiz and server-side answer key from gold data."""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GOLD_PATH = ROOT / "data" / "gold" / "quiz_gold_v1.0.json"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "processed"
SHUFFLE_SEED = 42


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_lf(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8", newline="\n")


def build(output_dir: Path | None = None) -> None:
    target_dir = output_dir if output_dir is not None else DEFAULT_OUTPUT_DIR
    content_path = target_dir / "quiz_content_v1.json"
    key_path = target_dir / "quiz_key_v1.json"
    manifest_path = target_dir / "quiz_MANIFEST.json"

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

    content_path.parent.mkdir(parents=True, exist_ok=True)
    _write_lf(
        content_path,
        json.dumps(content, indent=2, ensure_ascii=False) + "\n",
    )
    _write_lf(
        key_path,
        json.dumps(key_records, indent=2, ensure_ascii=False) + "\n",
    )

    manifest = {
        "version": "1.0",
        "hash_algorithm": "SHA-256",
        "files": {
            "data/gold/quiz_gold_v1.0.json": sha256(GOLD_PATH),
            "data/processed/quiz_content_v1.json": sha256(content_path),
            "data/processed/quiz_key_v1.json": sha256(key_path),
        },
    }
    _write_lf(
        manifest_path,
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build deterministic client quiz content, key, and manifest."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Output directory (default: data/processed).",
    )
    args = parser.parse_args(argv)
    build(output_dir=args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
