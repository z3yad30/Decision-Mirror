from collections import Counter
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from decision_mirror.common.config import Settings


ROOT = Path(__file__).resolve().parents[1]


def test_defaults():
    settings = Settings()
    assert settings.t06_min_usable == 4
    assert settings.t06_strong_at == 8
    assert settings.reminder_days == 7
    assert settings.situational_weight == 0.5
    assert settings.quiz_weight == 0.5
    assert settings.quiz_confidence == 0.30
    assert settings.confidence_k == 1.0
    assert settings.recency_half_life_days is None
    assert settings.shift_window == 3
    assert settings.shift_threshold == 0.15


@pytest.mark.parametrize(
    ("env_name", "raw_value", "field", "expected"),
    [
        ("DM_T06_MIN_USABLE", "3", "t06_min_usable", 3),
        ("DM_T06_STRONG_AT", "10", "t06_strong_at", 10),
        ("DM_REMINDER_DAYS", "14", "reminder_days", 14),
        ("DM_SITUATIONAL_WEIGHT", "0.25", "situational_weight", 0.25),
        ("DM_QUIZ_WEIGHT", "0.75", "quiz_weight", 0.75),
        ("DM_QUIZ_CONFIDENCE", "0.40", "quiz_confidence", 0.40),
        ("DM_CONFIDENCE_K", "2.0", "confidence_k", 2.0),
        ("DM_RECENCY_HALF_LIFE_DAYS", "45.5", "recency_half_life_days", 45.5),
        ("DM_RECENCY_HALF_LIFE_DAYS", "none", "recency_half_life_days", None),
        ("DM_RECENCY_HALF_LIFE_DAYS", "NONE", "recency_half_life_days", None),
        ("DM_SHIFT_WINDOW", "2", "shift_window", 2),
        ("DM_SHIFT_THRESHOLD", "0.20", "shift_threshold", 0.20),
    ],
)
def test_environment_override_every_field(monkeypatch, env_name, raw_value, field, expected):
    monkeypatch.setenv(env_name, raw_value)
    assert getattr(Settings(), field) == expected


def test_shift_window_requires_one_decision():
    with pytest.raises(ValidationError):
        Settings(shift_window=0)
    assert Settings(shift_window=1).shift_window == 1


def test_t06_strong_at_must_not_be_below_min_usable():
    with pytest.raises(ValidationError):
        Settings(t06_min_usable=6, t06_strong_at=5)
    assert Settings(t06_min_usable=6, t06_strong_at=6).t06_strong_at == 6


def test_recency_half_life_accepts_none_and_positive():
    assert Settings(recency_half_life_days=None).recency_half_life_days is None
    assert Settings(recency_half_life_days="None").recency_half_life_days is None
    assert Settings(recency_half_life_days=30).recency_half_life_days == 30


@pytest.mark.parametrize("value", [0, -1, -30])
def test_recency_half_life_rejects_non_positive_numbers(value):
    with pytest.raises(ValidationError):
        Settings(recency_half_life_days=value)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DM_T06_MIN_USABLE", "-1"),
        ("DM_T06_MIN_USABLE", "9"),
        ("DM_T06_STRONG_AT", "-1"),
        ("DM_T06_STRONG_AT", "3"),
        ("DM_REMINDER_DAYS", "-1"),
        ("DM_SITUATIONAL_WEIGHT", "1.1"),
        ("DM_QUIZ_WEIGHT", "-0.1"),
        ("DM_QUIZ_CONFIDENCE", "-0.1"),
        ("DM_CONFIDENCE_K", "0"),
        ("DM_RECENCY_HALF_LIFE_DAYS", "-2"),
        ("DM_SHIFT_WINDOW", "0"),
        ("DM_SHIFT_THRESHOLD", "1.5"),
    ],
)
def test_invalid_override_is_rejected(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings()


def test_aggregation_policy_property_b_inequality_holds_for_defaults():
    gold = json.loads((ROOT / "data" / "gold" / "quiz_gold_v1.0.json").read_text(encoding="utf-8"))
    per_trait = Counter(q["trait_id"] for q in gold["questions"])
    n_quiz_per_trait = max(per_trait.values())
    settings = Settings()
    assert n_quiz_per_trait * settings.quiz_confidence * settings.quiz_weight < 3 * 0.5
