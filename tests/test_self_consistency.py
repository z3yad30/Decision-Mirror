from decimal import Decimal
import json
import re
from datetime import date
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
    decision_date=None,
):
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
                    SituationalFactor(category="external_constraint", description="constraint")
                    if situational
                    else None
                ),
                context_notes="No evidence for this trait." if score is None else "context",
                source=Source.DECISION,
            )
        )
    return DecisionRecord(
        decision_id=decision_id,
        user_id="U001",
        session_id=f"S{decision_id}",
        decision_text="Synthetic decision",
        decision_date=decision_date or date(2026, 1, 1),
        status=SessionStatus(status),
        observations=observations,
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="model-1",
        synthetic=True,
    )


def test_compute_t06_hidden_below_four_and_tier_boundaries():
    settings = Settings()
    below = [make_decision(f"D{i}", scores={"T01": 0.5}) for i in range(3)]
    at_four = [make_decision(f"D{i}", scores={"T01": 0.5}) for i in range(4)]
    at_eight = [make_decision(f"D{i}", scores={"T01": 0.5}) for i in range(8)]

    assert compute_t06(below, settings)[TraitId.T01].tier == "hidden"
    assert compute_t06(below, settings)[TraitId.T01].value is None
    assert compute_t06(at_four, settings)[TraitId.T01].tier == "moderate"
    assert compute_t06(at_eight, settings)[TraitId.T01].tier == "strong"


def test_compute_t06_excludes_situational_pending_rejected_and_null():
    settings = Settings()
    decisions = [
        make_decision("D1", scores={"T01": 0.2}),
        make_decision("D2", scores={"T01": 0.4}, situational=True),
        make_decision("D3", status="pending", scores={"T01": 0.6}),
        make_decision("D4", status="rejected", scores={"T01": 0.8}),
        make_decision("D5", scores={"T01": None}),
        make_decision("D6", scores={"T01": 0.5}),
    ]
    state = compute_t06(decisions, settings)[TraitId.T01]
    assert state.usable_count == 2
    assert state.tier == "hidden"


def test_compute_t06_shift_and_stable_history():
    settings = Settings(shift_window=2, shift_threshold=0.10)
    shifted = [
        make_decision(f"D{i}", scores={"T01": score})
        for i, score in enumerate([0.4, 0.4, 0.7, 0.7])
    ]
    stable = [
        make_decision(f"D{i}", scores={"T01": score})
        for i, score in enumerate([0.5, 0.5, 0.5, 0.5])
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


def test_shift_flag_exact_decimal_threshold_equality():
    assert shift_flag([0.40, 0.40, 0.50, 0.50], 2, Decimal("0.10"))


def test_shift_flag_just_below_threshold():
    assert not shift_flag([0.40, 0.40, 0.499, 0.499], 2, Decimal("0.10"))


def test_shift_flag_just_above_threshold():
    assert shift_flag([0.40, 0.40, 0.501, 0.501], 2, Decimal("0.10"))


def test_shift_flag_requires_two_complete_windows():
    assert not shift_flag([0.20, 0.80], 2, Decimal("0.10"))


def test_shift_window_must_be_positive():
    with pytest.raises(ValueError):
        shift_flag([0.2, 0.8], 0, Decimal("0.10"))
