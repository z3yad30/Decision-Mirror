"""Server-side lookup scoring for the fixed-anchor sign-up quiz."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping

from decision_mirror.common.config import settings
from decision_mirror.common.models import Source, TraitId, TraitObservation


ROOT = Path(__file__).resolve().parents[3]
KEY_PATH = ROOT / "data" / "processed" / "quiz_key_v1.json"
CONTENT_PATH = ROOT / "data" / "processed" / "quiz_content_v1.json"


def _load_key() -> dict[tuple[str, str], dict[str, object]]:
    """Load the answer key on the server only."""
    try:
        records = json.loads(KEY_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Quiz answer key not found: {KEY_PATH}") from exc

    if not isinstance(records, list):
        raise ValueError("Quiz answer key must be a list")
    key: dict[tuple[str, str], dict[str, object]] = {}
    for record in records:
        try:
            pair = (str(record["question_id"]), str(record["option_id"]))
            trait_id = str(record["trait_id"])
            anchor = float(record["gold_value"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Malformed quiz answer-key record") from exc
        if pair in key:
            raise ValueError(f"Duplicate quiz answer-key record: {pair}")
        if trait_id == TraitId.T06.value:
            raise ValueError("Quiz answer key must not score T06")
        try:
            TraitId(trait_id)
        except ValueError as exc:
            raise ValueError(f"Unknown trait id in quiz answer key: {trait_id}") from exc
        if not 0.0 <= anchor <= 1.0:
            raise ValueError(f"Quiz anchor out of range for {pair}")
        key[pair] = {
            "trait_id": trait_id,
            "gold_value": anchor,
        }
    return key


def _load_option_texts() -> dict[tuple[str, str], str]:
    """Read public option text so evidence records the selected wording."""
    payload = json.loads(CONTENT_PATH.read_text(encoding="utf-8"))
    questions = payload.get("questions")
    if not isinstance(questions, list):
        raise ValueError("Quiz content must contain a 'questions' list")
    texts: dict[tuple[str, str], str] = {}
    for question in questions:
        for option in question["options"]:
            texts[(str(question["question_id"]), str(option["option_id"]))] = str(
                option["text"]
            )
    return texts


def score_answers(
    answers: Mapping[str, str],
) -> list[TraitObservation]:
    """Convert submitted question/option IDs into one observation per answer.

    An empty or partial mapping is valid and produces zero or fewer observations.
    Unknown question IDs and options are rejected.
    """
    if not isinstance(answers, Mapping):
        raise TypeError("answers must be a mapping of question_id to option_id")

    key = _load_key()
    option_texts = _load_option_texts()
    observations: list[TraitObservation] = []

    for question_id, option_id in answers.items():
        if not isinstance(question_id, str) or not isinstance(option_id, str):
            raise ValueError("question_id and option_id must be strings")
        pair = (question_id, option_id)
        record = key.get(pair)
        if record is None:
            known_questions = {qid for qid, _ in key}
            if question_id not in known_questions:
                raise ValueError(f"Unknown quiz question_id: {question_id}")
            raise ValueError(
                f"Unknown option_id {option_id!r} for question_id {question_id!r}"
            )

        text = option_texts.get(pair)
        if text is None:
            raise ValueError(f"Selected option has no public text: {pair}")

        observations.append(
            TraitObservation(
                trait_id=TraitId(str(record["trait_id"])),
                score=float(record["gold_value"]),
                confidence=settings.quiz_confidence,
                evidence=[text],
                context_notes="Initial trait observation from the sign-up quiz.",
                source=Source.QUIZ,
            )
        )

    return observations
