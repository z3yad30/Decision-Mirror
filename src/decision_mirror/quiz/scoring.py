"""Fixed-anchor quiz scoring."""

from __future__ import annotations

import json
from pathlib import Path

from decision_mirror.common.config import settings
from decision_mirror.common.models import Source, TraitId, TraitObservation
from decision_mirror.quiz.content import load_quiz


_ROOT = Path(__file__).resolve().parents[3]
_KEY_PATH = _ROOT / "data" / "processed" / "quiz_key_v1.json"


def _load_key() -> dict[tuple[str, str], dict[str, object]]:
    records = json.loads(_KEY_PATH.read_text(encoding="utf-8"))
    return {
        (str(record["question_id"]), str(record["option_id"])): record
        for record in records
    }


def score_answers(
    answers: dict[str, str],
) -> list[TraitObservation]:
    """Score each supplied answer once.

    Partial answer sets return one observation per answered question, preserving
    the insertion order of ``answers``. An empty mapping returns an empty list.
    Unknown question IDs and unknown question/option pairs raise ``ValueError``.
    """
    questions = {question["question_id"]: question for question in load_quiz()}
    key = _load_key()
    observations: list[TraitObservation] = []

    for question_id, option_id in answers.items():
        if question_id not in questions:
            raise ValueError(f"Unknown quiz question_id: {question_id}")

        key_record = key.get((question_id, str(option_id)))
        if key_record is None:
            raise ValueError(
                f"Unknown option_id '{option_id}' for quiz question_id '{question_id}'"
            )

        trait_id = TraitId(str(key_record["trait_id"]))
        if trait_id == TraitId.T06:
            raise ValueError("Quiz scoring must never produce T06")

        selected_text = next(
            (
                option["text"]
                for option in questions[question_id]["options"]
                if option["option_id"] == str(option_id)
            ),
            None,
        )
        if selected_text is None:
            raise ValueError(
                f"Unknown option_id '{option_id}' for quiz question_id '{question_id}'"
            )

        observations.append(
            TraitObservation(
                trait_id=trait_id,
                score=float(key_record["gold_value"]),
                confidence=settings.quiz_confidence,
                evidence=[selected_text],
                context_notes=None,
                source=Source.QUIZ,
            )
        )

    return observations
