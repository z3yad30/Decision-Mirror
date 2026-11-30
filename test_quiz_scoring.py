"""Regression tests for WP6 Wave 2 quiz loading and scoring."""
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
CONTENT = ROOT / "data" / "processed" / "quiz_content_v1.json"
KEY = ROOT / "data" / "processed" / "quiz_key_v1.json"


def test_load_quiz_returns_only_client_safe_questions() -> None:
    questions = load_quiz()
    assert len(questions) == 25
    assert all(set(q) == {"question_id", "scenario", "options"} for q in questions)
    assert all(
        set(option) == {"option_id", "text"}
        for q in questions
        for option in q["options"]
    )
    serialized = json.dumps(questions).lower()
    assert "trait_id" not in serialized
    assert "gold_value" not in serialized
    assert "confidence" not in serialized


def test_all_125_answers_map_to_exact_gold_anchors() -> None:
    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    answers = {
        question["question_id"]: str(option["answer"])
        for question in gold["questions"]
        for option in question["options"][:1]
    }
    # Exercise every option, including all five options for each question.
    for question in gold["questions"]:
        for option in question["options"]:
            observations = score_answers({question["question_id"]: str(option["answer"])})
            observation = observations[0]
            assert observation.trait_id.value == question["trait_id"]
            assert observation.score == option["gold_value"]
            assert observation.source == Source.QUIZ
            assert observation.confidence == Settings().quiz_confidence
            assert observation.evidence == [next(
                item["text"]
                for q in load_quiz() if q["question_id"] == question["question_id"]
                for item in q["options"] if item["option_id"] == str(option["answer"])
            )]
            assert observation.trait_id != TraitId.T06


def test_multiple_answers_return_one_observation_per_answer() -> None:
    questions = load_quiz()
    answers = {
        question["question_id"]: question["options"][0]["option_id"]
        for question in questions
    }
    assert len(score_answers(answers)) == 25


def test_partial_and_empty_answer_sets_are_supported() -> None:
    questions = load_quiz()
    q = questions[0]
    answer = {q["question_id"]: q["options"][0]["option_id"]}
    assert len(score_answers(answer)) == 1
    assert score_answers({}) == []


def test_unknown_question_id_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unknown quiz question_id"):
        score_answers({"not-a-question": "A"})


def test_unknown_option_id_is_rejected() -> None:
    question = load_quiz()[0]
    with pytest.raises(ValueError, match="Unknown option_id"):
        score_answers({question["question_id"]: "NOT-AN-OPTION"})


def test_changed_quiz_confidence_changes_observations(monkeypatch: pytest.MonkeyPatch) -> None:
    before = score_answers({"Q01": "A"})[0]
    monkeypatch.setattr(scoring, "settings", Settings(quiz_confidence=0.77))
    after = score_answers({"Q01": "A"})[0]
    assert before.confidence == 0.30
    assert after.confidence == 0.77


def test_content_module_does_not_reference_server_answer_key() -> None:
    source = (ROOT / "src" / "decision_mirror" / "quiz" / "content.py").read_text(
        encoding="utf-8"
    )
    assert "quiz_key_v1.json" not in source
    assert "scoring" not in source
