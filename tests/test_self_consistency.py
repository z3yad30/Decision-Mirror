from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import re
from pathlib import Path

import pytest

from decision_mirror.common.config import Settings
from decision_mirror.common.models import (
    DecisionRecord,
    SessionStatus,
    SituationalFactor,
    Source,
    TraitId,
    TraitObservation,
)
from decision_mirror.profiling.self_consistency import compute_t06, shift_flag


def make_decision(
    decision_id,
    status="approved",
    scores=None,
    situational=False,
    factor_category="external_constraint",
    decision_date=None,
):
    resolved_date = decision_date or datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    if status in ("pending", "rejected"):
        observations = []
        approval_date = None
    else:
        observations = []
        scores = scores or {}
        for trait_id in ("T01", "T02", "T03", "T04", "T05"):
            score = scores.get(trait_id)
            observations.append(
                TraitObservation(
                    trait_id=trait_id,
                    score=score,
                    confidence=0.0 if score is None else 0.8,
                    evidence=[] if score is None else ["evidence"],
                    situational_factor=(
                        SituationalFactor(category=factor_category, description="constraint")
                        if situational
                        else None
                    ),
                    context_notes="No evidence for this trait." if score is None else "context",
                    source=Source.DECISION,
                )
            )
        approval_date = resolved_date
    return DecisionRecord(
        decision_id=decision_id,
        user_id="U001",
        session_id=f"S{decision_id}",
        decision_text="Synthetic decision",
        decision_date=resolved_date,
        approval_date=approval_date,
        status=SessionStatus(status),
        observations=observations,
        synthetic=True,
    )


def test_compute_t06_hidden_below_min_and_tier_boundaries():
    settings = Settings()
    below = [make_decision(f"D{i}", scores={"T01": 0.5}) for i in range(settings.t06_min_usable - 1)]
    at_min = [make_decision(f"D{i}", scores={"T01": 0.5}) for i in range(settings.t06_min_usable)]
    at_strong = [make_decision(f"D{i}", scores={"T01": 0.5}) for i in range(settings.t06_strong_at)]

    assert compute_t06(below, settings)[TraitId.T01].tier == "hidden"
    assert compute_t06(below, settings)[TraitId.T01].value is None
    assert compute_t06(at_min, settings)[TraitId.T01].tier == "moderate"
    assert compute_t06(at_strong, settings)[TraitId.T01].tier == "strong"


def test_compute_t06_excludes_no_choice_factors_pending_rejected_and_null():
    settings = Settings()
    decisions = [
        make_decision("D1", scores={"T01": 0.2}),
        {
            "id": "D2",
            "status": "approved",
            "date": "2026-01-01",
            "traits": {
                "T01": {
                    "score": 0.4,
                    "situational_factor": {"category": "coercion", "description": "coerced"},
                }
            },
            "situational_factor": None,
        },
        make_decision("D3", status="pending"),
        make_decision("D4", status="rejected"),
        {"id": "D4b", "status": "pending", "date": "2026-01-02", "traits": {"T01": {"score": 0.9}}, "situational_factor": None},
        make_decision("D5", scores={"T01": None}),
        make_decision("D6", scores={"T01": 0.5}),
    ]
    state = compute_t06(decisions, settings)[TraitId.T01]
    assert state.usable_count == 2
    assert state.tier == "hidden"


def test_compute_t06_shift_and_stable_history():
    settings = Settings()
    base = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    n_needed = settings.shift_window + 2
    shifted_scores = [0.4] * 2 + [0.7] * settings.shift_window
    stable_scores = [0.5] * n_needed

    shifted = [
        make_decision(
            f"D{i}",
            scores={"T01": score},
            decision_date=base + timedelta(days=i),
        )
        for i, score in enumerate(shifted_scores)
    ]
    stable = [
        make_decision(
            f"D{i}",
            scores={"T01": score},
            decision_date=base + timedelta(days=i),
        )
        for i, score in enumerate(stable_scores)
    ]
    assert compute_t06(shifted, settings)[TraitId.T01].shift_flag
    assert not compute_t06(stable, settings)[TraitId.T01].shift_flag


def _omar_scenario():
    scenario_path = Path(
        "docs/tasks/task-5-profile-engine/source/omar_reference_scenario.md"
    )
    text = scenario_path.read_text(encoding="utf-8")
    match = re.search(r"```json\n(.*?)\n```", text, re.DOTALL)
    assert match
    return json.loads(match.group(1))


@pytest.mark.parametrize("checkpoint", ["4", "9"])
def test_omar_scenario_checkpoints_loaded_from_json(checkpoint):
    scenario = _omar_scenario()
    decisions = scenario["decisions"][:int(checkpoint)]
    state = compute_t06(decisions, Settings())
    expected = scenario["checkpoints"][checkpoint]["traits"]

    for trait_id, trait_expected in expected.items():
        trait = TraitId(trait_id)
        assert state[trait].usable_count == trait_expected["usable_count"]
        assert state[trait].value == pytest.approx(trait_expected["value"], abs=0.005)
        assert state[trait].shift_flag is trait_expected["shift_flag"]


def test_shift_flag_exact_decimal_threshold_equality():
    settings = Settings()
    threshold = Decimal(str(settings.shift_threshold))
    base = Decimal("0.50")
    scores = [base] * 2 + [base + threshold] * settings.shift_window
    assert shift_flag(scores, settings.shift_window, threshold, min_usable=settings.t06_min_usable)


def test_shift_flag_just_below_and_above_threshold():
    settings = Settings()
    threshold = Decimal(str(settings.shift_threshold))
    delta = Decimal("0.001")
    base = Decimal("0.50")
    below = [base] * 2 + [base + threshold - delta] * settings.shift_window
    above = [base] * 2 + [base + threshold + delta] * settings.shift_window
    assert not shift_flag(below, settings.shift_window, threshold, min_usable=settings.t06_min_usable)
    assert shift_flag(above, settings.shift_window, threshold, min_usable=settings.t06_min_usable)


def test_shift_flag_eligibility_boundaries():
    settings = Settings()
    # Exactly t06_min_usable, but with default shift_window=3 only 1 earlier decision (< 2) -> False
    if settings.t06_min_usable < settings.shift_window + 2:
        at_min = [0.20] + [0.80] * (settings.t06_min_usable - 1)
        assert not shift_flag(
            at_min,
            settings.shift_window,
            Decimal(str(settings.shift_threshold)),
            min_usable=settings.t06_min_usable,
        )

    # Fewer than 2 earlier decisions (shift_window + 1) -> False even with large jump
    one_earlier = [0.10] + [0.90] * settings.shift_window
    assert not shift_flag(one_earlier, settings.shift_window, Decimal("0.10"), min_usable=1)

    # Exactly 2 earlier decisions (shift_window + 2) and >= t06_min_usable -> eligible
    two_earlier = [0.10, 0.10] + [0.90] * settings.shift_window
    assert shift_flag(
        two_earlier,
        settings.shift_window,
        Decimal(str(settings.shift_threshold)),
        min_usable=settings.t06_min_usable,
    )

    # Below t06_min_usable -> False even if 2 earlier decisions exist when window=1
    assert not shift_flag(
        [0.10, 0.10, 0.90],
        1,
        Decimal(str(settings.shift_threshold)),
        min_usable=settings.t06_min_usable,
    )


def test_shift_flag_compares_against_all_earlier_decisions():
    settings = Settings()
    # Earlier decisions are ALL decisions before last shift_window:
    # Earlier = [0.20, 0.20, 0.50, 0.50] (mean 0.35), recent = [0.50, 0.50, 0.50] (mean 0.50)
    # Diff against all earlier is 0.15 (>= 0.15 -> True), whereas diff against only last-3-before-recent
    # [0.20, 0.50, 0.50] (mean 0.40) would be 0.10 (< 0.15 -> False).
    scores = [Decimal("0.20"), Decimal("0.20"), Decimal("0.50"), Decimal("0.50")] + [
        Decimal("0.50")
    ] * settings.shift_window
    assert shift_flag(
        scores,
        settings.shift_window,
        Decimal(str(settings.shift_threshold)),
        min_usable=settings.t06_min_usable,
    )


def test_compute_t06_out_of_order_and_same_date_tie_break():
    settings = Settings()
    d0 = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
    d1 = datetime(2026, 1, 2, 10, 0, 0, tzinfo=timezone.utc)
    # Two decisions share d0; tie broken ascending by decision_id ("D01" < "D02")
    ordered = [
        make_decision("D01", scores={"T01": 0.20}, decision_date=d0),
        make_decision("D02", scores={"T01": 0.20}, decision_date=d0),
        make_decision("D03", scores={"T01": 0.70}, decision_date=d1),
        make_decision("D04", scores={"T01": 0.70}, decision_date=d1 + timedelta(hours=1)),
        make_decision("D05", scores={"T01": 0.70}, decision_date=d1 + timedelta(hours=2)),
    ]
    shuffled = [ordered[3], ordered[1], ordered[4], ordered[0], ordered[2]]
    assert compute_t06(shuffled, settings) == compute_t06(ordered, settings)


def test_shift_window_must_be_positive():
    with pytest.raises(ValueError):
        shift_flag([0.2, 0.8], 0, Decimal("0.10"))


# --- Situational factors: only "no real choice" categories remove a decision ---


def _dict_decision(decision_id, score, factor=None, date="2026-01-01"):
    """A raw decision dict, the shape the JSON scenarios and stored payloads use."""
    return {
        "id": decision_id,
        "status": "approved",
        "date": date,
        "traits": {"T01": {"score": score, "situational_factor": factor}},
        "situational_factor": None,
    }


def test_no_choice_factor_category_removes_the_decision():
    settings = Settings()
    for category in settings.t06_excluding_factor_categories:
        decisions = [
            _dict_decision("D1", 0.4),
            _dict_decision(
                "D2", 0.4, {"category": category, "description": "no real choice"}
            ),
        ]
        assert compute_t06(decisions, settings)[TraitId.T01].usable_count == 1, category


def test_context_only_factor_category_keeps_the_decision():
    settings = Settings()
    for category in (
        "external_deadline",
        "external_constraint",
        "low_stakes",
        "family_pressure",
        "limited_alternatives",
        "social_influence",
        "financial_dependency",
        "other",
    ):
        decisions = [
            make_decision("D1", scores={"T01": 0.4}),
            make_decision(
                "D2", scores={"T01": 0.4}, situational=True, factor_category=category
            ),
        ]
        state = compute_t06(decisions, settings)[TraitId.T01]
        assert state.usable_count == 2, category


def test_null_factor_keeps_the_decision():
    settings = Settings()
    decisions = [
        make_decision("D1", scores={"T01": 0.4}),
        make_decision("D2", scores={"T01": 0.6}),
    ]
    assert compute_t06(decisions, settings)[TraitId.T01].usable_count == 2


def test_factor_without_a_readable_category_keeps_the_decision():
    settings = Settings()
    factors = [
        "external_constraint",
        "coercion",
        {"description": "No category on this factor"},
        {"category": None, "description": "Null category"},
        {"category": "", "description": "Empty category"},
    ]
    for factor in factors:
        decisions = [
            {
                "id": "D1",
                "status": "approved",
                "date": "2026-01-01",
                "traits": {"T01": {"score": 0.4}},
                "situational_factor": None,
            },
            {
                "id": "D2",
                "status": "approved",
                "date": "2026-01-02",
                "traits": {"T01": {"score": 0.4, "situational_factor": factor}},
                "situational_factor": None,
            },
        ]
        state = compute_t06(decisions, settings)[TraitId.T01]
        assert state.usable_count == 2, factor


def test_excluding_categories_are_configurable():
    decisions = [
        make_decision("D1", scores={"T01": 0.4}),
        make_decision(
            "D2", scores={"T01": 0.4}, situational=True, factor_category="low_stakes"
        ),
    ]
    default = compute_t06(decisions, Settings())[TraitId.T01]
    custom = compute_t06(
        decisions, Settings(t06_excluding_factor_categories=("low_stakes",))
    )[TraitId.T01]
    assert default.usable_count == 2
    assert custom.usable_count == 1


def test_excluding_categories_accept_a_comma_separated_setting():
    settings = Settings(t06_excluding_factor_categories="emergency, Coercion ,no_choice")
    assert settings.t06_excluding_factor_categories == (
        "emergency",
        "Coercion",
        "no_choice",
    )
    decisions = [
        _dict_decision("D1", 0.4),
        _dict_decision("D2", 0.4, {"category": "coercion", "description": "coerced"}),
    ]
    assert compute_t06(decisions, settings)[TraitId.T01].usable_count == 1
