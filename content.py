"""Load the client-safe quiz questions.

This module deliberately does not import or read the server-side answer key.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
CONTENT_PATH = ROOT / "data" / "processed" / "quiz_content_v1.json"


def load_quiz() -> list[dict[str, Any]]:
    """Return the client-safe quiz questions, without answer-key metadata."""
    try:
        payload = json.loads(CONTENT_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            f"Quiz content file not found: {CONTENT_PATH}"
        ) from exc

    questions = payload.get("questions")
    if not isinstance(questions, list):
        raise ValueError("Quiz content must contain a 'questions' list")

    # Return only the public question fields; never expose top-level metadata.
    safe_questions: list[dict[str, Any]] = []
    for question in questions:
        if not isinstance(question, dict):
            raise ValueError("Each quiz question must be an object")
        if set(question) != {"question_id", "scenario", "options"}:
            raise ValueError("Quiz question contains unexpected or missing fields")
        safe_options = []
        for option in question["options"]:
            if not isinstance(option, dict) or set(option) != {"option_id", "text"}:
                raise ValueError("Quiz option contains unexpected or missing fields")
            safe_options.append(
                {"option_id": option["option_id"], "text": option["text"]}
            )
        safe_questions.append(
            {
                "question_id": question["question_id"],
                "scenario": question["scenario"],
                "options": safe_options,
            }
        )
    return safe_questions
