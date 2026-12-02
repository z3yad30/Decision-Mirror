"""Client-safe quiz content loading."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


_ROOT = Path(__file__).resolve().parents[3]
_CONTENT_PATH = _ROOT / "data" / "processed" / "quiz_content_v1.json"


def load_quiz() -> list[dict[str, Any]]:
    """Load the 25 client-safe questions without answer-key or gold data."""
    payload = json.loads(_CONTENT_PATH.read_text(encoding="utf-8"))
    questions = payload["questions"]

    safe_questions: list[dict[str, Any]] = []
    for question in questions:
        safe_questions.append(
            {
                "question_id": question["question_id"],
                "scenario": question["scenario"],
                "options": [
                    {
                        "option_id": option["option_id"],
                        "text": option["text"],
                    }
                    for option in question["options"]
                ],
            }
        )
    return safe_questions
