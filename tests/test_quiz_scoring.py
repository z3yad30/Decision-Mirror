"""Regression tests for WP6 Wave 2 quiz scoring."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from decision_mirror.common.config import Settings
from decision_mirror.common.models import Source, TraitId
from decision_mirror.quiz.content import load_quiz
from decision_mirror.quiz.scoring import score_answers
import decision_mirror.quiz.scoring as scoring


ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "data" / "gold" / "quiz_gold_v1.0.json"


def test_all_125_answer_records_match_gold_anchors() -> None:
    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    questions = {question["question_id"]: question for question in load_quiz()}

    record_count = 0
    for question in gold["questions"]:
        question_id = question["question_id"]
        for option in question["options"]:
            option_id = str(option["answer"])
            observation = score_answers({question_id: option_id})[0]
            assert observation.trait_id == TraitId(question["trait_id"])
            assert observation.score == option["gold_value"]
            assert observation.source == Source.QUIZ
            assert observation.confidence == Settings().quiz_confidence
            assert observation.trait_id != TraitId.T06

            selected_text = next(
                item["text"]
                for item in questions[question_id]["options"]
                if item["option_id"] == option_id
            )
            assert observation.evidence == [selected_text]
            record_count += 1

    assert record_count == 125


def test_partial_answer_set_returns_one_observation_per_answer() -> None:
    observations = score_answers({"Q01": "A", "Q02": "C"})
    assert len(observations) == 2
    assert [item.trait_id for item in observations] == [TraitId.T01, TraitId.T01]
    assert score_answers({}) == []


def test_unknown_question_id_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unknown quiz question_id"):
        score_answers({"not-a-question": "A"})


def test_unknown_option_id_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unknown option_id"):
        score_answers({"Q01": "NOT-AN-OPTION"})


def test_changed_quiz_confidence_changes_observations(monkeypatch: pytest.MonkeyPatch) -> None:
    before = score_answers({"Q01": "A"})[0]
    monkeypatch.setattr(scoring, "settings", Settings(quiz_confidence=0.77))
    after = score_answers({"Q01": "A"})[0]
    assert before.confidence == 0.30
    assert after.confidence == 0.77


def test_load_quiz_exposes_only_client_safe_fields() -> None:
    questions = load_quiz()
    assert len(questions) == 25
    serialized = json.dumps(questions).lower()
    assert "trait_id" not in serialized
    assert "gold_value" not in serialized
    assert "quiz_key" not in serialized
