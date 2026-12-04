"""Tests for profiling/aggregation.py (WP3).

The oracle cases in tests/fixtures/aggregation_oracle.json were computed by
hand from docs/design/aggregation_policy.md; these tests check the code
against them (tolerance 1e-9). Property-style tests use the standard
library only (seeded ``random``), no new dependency.
"""
from __future__ import annotations

import copy
import json
import random
from pathlib import Path

import pytest

from decision_mirror.common.config import Settings
from decision_mirror.common.models import (
    SituationalCategory,
    SituationalFactor,
    TraitId,
    TraitObservation,
)
from decision_mirror.profiling.aggregation import (
    AGGREGATED_TRAITS,
    TraitState,
    compute_profile,
    compute_trait_state,
)

ROOT = Path(__file__).resolve().parents[1]
ORACLE = json.loads(
    (ROOT / "tests" / "fixtures" / "aggregation_oracle.json").read_text(encoding="utf-8")
)
TOL = ORACLE["_meta"]["tolerance"]


def make_obs(trait_id, score, confidence, source="decision", category=None):
    return TraitObservation(
        trait_id=trait_id,
        score=score,
        confidence=confidence,
        evidence=[] if score is None else ["quoted evidence"],
        situational_factor=(
            None if category is None else SituationalFactor(category=category, description="d")
        ),
        context_notes="note",
        source=source,
    )


def from_raw(raw):
    factor = raw["situational_factor"]
    category = None if factor is None else factor["category"]
    return make_obs(
        raw["trait_id"], raw["score"], raw["confidence"], raw["source"], category
    )


def settings_for(overrides=None):
    return Settings(**{**ORACLE["default_settings"], **(overrides or {})})


def assert_state(state: TraitState, expected: dict):
    assert state.status == expected["status"]
    if expected["score"] is None:
        assert state.score is None
    else:
        assert state.score == pytest.approx(expected["score"], abs=TOL)
    assert state.confidence == pytest.approx(expected["confidence"], abs=TOL)
    for key in ("n_observations_used", "n_quiz", "n_decision"):
        if key in expected:
            assert getattr(state, key) == expected[key]


# ---------------------------------------------------------------- oracle ---

def test_oracle_has_at_least_12_cases():
    assert len(ORACLE["cases"]) >= 12


@pytest.mark.parametrize("case", ORACLE["cases"], ids=lambda c: c["name"])
def test_oracle_case_trait_state(case):
    settings = settings_for(case["settings"])
    own = [from_raw(o) for o in case["observations"] if o["trait_id"] == case["trait_id"]]
    assert_state(compute_trait_state(own, settings), case["expected"])


@pytest.mark.parametrize("case", ORACLE["cases"], ids=lambda c: c["name"])
def test_oracle_case_through_compute_profile(case):
    settings = settings_for(case["settings"])
    observations = [from_raw(o) for o in case["observations"]]
    profile = compute_profile(observations, settings)
    assert_state(profile[TraitId(case["trait_id"])], case["expected"])


@pytest.mark.parametrize("case", ORACLE["profile_cases"], ids=lambda c: c["name"])
def test_oracle_profile_case(case):
    profile = compute_profile(
        [from_raw(o) for o in case["observations"]], settings_for(case["settings"])
    )
    assert set(profile) == set(AGGREGATED_TRAITS)
    assert TraitId.T06 not in profile
    for trait_key, expected in case["expected_profile"].items():
        assert_state(profile[TraitId(trait_key)], expected)


# ------------------------------------------------------ purity / settings ---

def sample_history():
    return [
        make_obs("T01", 0.6, 0.8),
        make_obs("T01", None, 0.0),
        make_obs("T01", 0.9, 0.7, category="other"),
        make_obs("T01", 0.3, 0.3, source="quiz"),
        make_obs("T02", 0.5, 0.6),
    ]


def test_input_list_is_not_modified():
    history = sample_history()
    before = copy.deepcopy(history)
    compute_profile(history, settings_for())
    compute_trait_state([o for o in history if o.trait_id == TraitId.T01], settings_for())
    assert history == before


def test_determinism_same_input_twice():
    history = sample_history()
    assert compute_profile(history, settings_for()) == compute_profile(history, settings_for())


def test_order_of_observations_does_not_matter():
    history = sample_history()
    reversed_history = list(reversed(history))
    a = compute_profile(history, settings_for())[TraitId.T01]
    b = compute_profile(reversed_history, settings_for())[TraitId.T01]
    assert a.score == pytest.approx(b.score, abs=TOL)
    assert a.confidence == pytest.approx(b.confidence, abs=TOL)


@pytest.mark.parametrize(
    "override",
    [{"quiz_weight": 1.0}, {"situational_weight": 1.0}, {"confidence_k": 2.0}],
    ids=["quiz_weight", "situational_weight", "confidence_k"],
)
def test_changing_a_setting_changes_the_result(override):
    history = [o for o in sample_history() if o.trait_id == TraitId.T01]
    base = compute_trait_state(history, settings_for())
    changed = compute_trait_state(history, settings_for(override))
    assert (changed.score, changed.confidence) != (base.score, base.confidence)


def test_situational_category_does_not_change_weight():
    categories = [c.value for c in SituationalCategory]
    results = {
        compute_trait_state(
            [make_obs("T01", 0.2, 0.8), make_obs("T01", 0.8, 0.8, category=c)], settings_for()
        )
        for c in categories
    }
    assert len(results) == 1


def test_t06_observations_are_ignored():
    with_t06 = [make_obs("T01", 0.8, 0.7), make_obs("T06", 0.9, 0.9)]
    profile = compute_profile(with_t06, settings_for())
    assert TraitId.T06 not in profile
    assert profile[TraitId.T01] == compute_trait_state([with_t06[0]], settings_for())


def test_mixed_traits_in_compute_trait_state_raises():
    with pytest.raises(ValueError):
        compute_trait_state([make_obs("T01", 0.5, 0.5), make_obs("T02", 0.5, 0.5)], settings_for())


def test_recency_is_not_implemented_in_v1():
    with pytest.raises(NotImplementedError):
        compute_trait_state([make_obs("T01", 0.5, 0.5)], settings_for({"recency_half_life_days": 30}))


# ---------------------------------------------- confidence (a)-(d) properties ---

def conf(observations, settings=None):
    return compute_trait_state(observations, settings or settings_for()).confidence


def random_observation(rng):
    score = None if rng.random() < 0.2 else round(rng.random(), 3)
    return make_obs(
        "T01",
        score,
        0.0 if score is None else round(rng.random(), 3),
        rng.choice(["quiz", "decision"]),
        rng.choice([None, None, "other", "low_stakes", "family_pressure"]),
    )


def test_property_a_no_data_gives_zero_confidence():
    for history in ([], [make_obs("T01", None, 0.0)] * 3, [make_obs("T01", 0.6, 0.0)]):
        state = compute_trait_state(history, settings_for())
        assert state.confidence == 0.0
        assert state.score is None
        assert state.status == "insufficient"


def test_property_b_quiz_only_is_lower_than_three_or_more_moderate_decisions():
    settings = settings_for()
    quiz_only = [make_obs("T01", s, settings.quiz_confidence, "quiz") for s in (0.2, 0.4, 0.5, 0.7, 0.9)]
    quiz_conf = conf(quiz_only, settings)
    for n_decisions in range(3, 11):
        for c in (0.5, 0.6, 0.7, 0.8, 0.9, 1.0):
            decisions = [make_obs("T01", 0.5, c) for _ in range(n_decisions)]
            assert conf(decisions, settings) > quiz_conf


def test_property_c_adding_a_consistent_observation_never_lowers_confidence():
    rng = random.Random(20261128)
    settings = settings_for()
    for _ in range(200):
        history = [random_observation(rng) for _ in range(rng.randint(0, 6))]
        current = compute_trait_state(history, settings)
        centre = 0.5 if current.score is None else current.score
        consistent = make_obs(
            "T01",
            min(1.0, max(0.0, round(centre + rng.uniform(-0.05, 0.05), 3))),
            round(rng.random(), 3),
            rng.choice(["quiz", "decision"]),
            rng.choice([None, "other"]),
        )
        assert conf(history + [consistent], settings) >= current.confidence


def test_property_c_holds_for_any_added_observation_too():
    rng = random.Random(7)
    settings = settings_for()
    history = []
    previous = 0.0
    for _ in range(100):
        history.append(random_observation(rng))
        now = conf(history, settings)
        assert now >= previous
        previous = now


def test_property_d_confidence_and_score_are_always_in_range():
    rng = random.Random(42)
    for _ in range(300):
        history = [random_observation(rng) for _ in range(rng.randint(0, 15))]
        settings = settings_for(
            {
                "quiz_weight": rng.choice([0.0, 0.5, 1.0]),
                "situational_weight": rng.choice([0.0, 0.5, 1.0]),
                "confidence_k": rng.choice([0.5, 1.5, 10.0]),
            }
        )
        state = compute_trait_state(history, settings)
        assert 0.0 <= state.confidence <= 1.0
        if state.score is not None:
            assert 0.0 <= state.score <= 1.0
