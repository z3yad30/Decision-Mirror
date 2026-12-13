import pytest

from decision_mirror.app import services
from decision_mirror.app.schemas import T06Profile, TraitProfile
from decision_mirror.common.config import Settings
from decision_mirror.common.models import (
    ExtractionResult,
    ExtractionTrait,
    ExtractionValidation,
    SituationalFactor,
    Source,
    TraitId,
    TraitObservation,
    TRAIT_NAMES,
)
from decision_mirror.common.synthetic import (
    build_synthetic_users,
    refuse_unlabelled,
)
from decision_mirror.profiling.aggregation import compute_profile
from decision_mirror.profiling.self_consistency import compute_t06
from decision_mirror.storage.sqlite_store import SQLiteStore


def _persist_synthetic_user(store, user):
    user_id = user["user_id"]
    store.create_user(user_id, "2026-12-01T10:00:00Z")

    for quiz_observation in user["quiz_observations"]:
        response_id = quiz_observation["observation_id"]
        store.save_quiz_response(
            user_id,
            response_id,
            quiz_observation["question_id"],
            "SYNTHETIC_ANSWER",
        )
        store.append_observation(
            user_id,
            None,
            response_id,
            TraitObservation(
                trait_id=TraitId(quiz_observation["trait_id"]),
                score=quiz_observation["score"],
                confidence=quiz_observation["confidence"],
                evidence=["Synthetic quiz observation."],
                situational_factor=None,
                context_notes="Synthetic quiz data.",
                source=Source.QUIZ,
            ),
            "2026-12-01T10:01:00Z",
        )

    for decision in user["decisions"]:
        decision_id = decision["id"]
        status = decision["status"]
        situation = (
            SituationalFactor.model_validate(decision["situational_factor"])
            if decision["situational_factor"] is not None
            else None
        )
        store.create_session(
            user_id=user_id,
            decision_id=decision_id,
            session_id=f"session-{decision_id}",
            decision_text=decision["description"],
            decision_date=decision["date"],
            approval_date=decision["date"] if status == "approved" else None,
            status=status,
            advisor_top_choice=None,
            retry_flag=False,
            synthetic=decision["synthetic"],
        )
        if status != "approved":
            continue

        traits = [
            ExtractionTrait(
                trait_id=trait_id,
                trait_name=TRAIT_NAMES[TraitId(trait_id)],
                score=decision["traits"][trait_id]["score"],
                confidence=decision["traits"][trait_id]["confidence"],
                evidence=(
                    []
                    if decision["traits"][trait_id]["score"] is None
                    else ["Synthetic decision evidence."]
                ),
                situational_factor=situation,
                context_notes=decision["traits"][trait_id].get(
                    "null_reason",
                    "Synthetic decision context.",
                ),
            )
            for trait_id in ("T01", "T02", "T03", "T04", "T05")
        ]
        traits.append(
            ExtractionTrait(
                trait_id=TraitId.T06,
                trait_name=TRAIT_NAMES[TraitId.T06],
                score=None,
                confidence=0.0,
                evidence=[],
                situational_factor=None,
                context_notes="T06 is computed from synthetic history.",
            )
        )
        store.save_extraction_result(
            user_id,
            decision_id,
            ExtractionResult(
                decision_id=decision_id,
                extraction_status="success",
                traits=traits,
                model_version="synthetic-test",
                prompt_version="synthetic-test",
                prompt_sha256="a" * 64,
                error=None,
                validation=ExtractionValidation(
                    schema_valid=True,
                    semantic_valid=True,
                    warnings=[],
                ),
            ),
        )


@pytest.fixture
def synthetic_store(tmp_path, monkeypatch):
    store = SQLiteStore(str(tmp_path / "profile.db"))
    monkeypatch.setattr(services, "_profile_store", None)
    users = build_synthetic_users(seed=42)
    refuse_unlabelled(users)
    selected = [
        user
        for user in users
        if user["user_id"]
        in {"SYN_QUIZ_ONLY", "SYN_BELOW_MIN", "SYN_OMAR"}
    ]
    for user in selected:
        _persist_synthetic_user(store, user)
    services.configure_store(store)
    yield store
    store.close()


def _trait(response, trait_id):
    return next(trait for trait in response.traits if trait.trait_id == trait_id)


def test_quiz_only_profile_keeps_score_and_marks_no_decisions(synthetic_store):
    response = services.get_profile("SYN_QUIZ_ONLY")
    quiz_sources = [
        source for source in response.evidence_sources if source.source == "quiz"
    ]
    expected = compute_profile(
        synthetic_store.list_user_observations("SYN_QUIZ_ONLY"),
        Settings(),
    )

    assert len(quiz_sources) == 1
    assert quiz_sources[0].text
    assert all(
        observation.evidence
        for observation in quiz_sources[0].observations
    )

    for trait_id in (TraitId.T01, TraitId.T02):
        profile_trait = _trait(response, trait_id.value)
        aggregate = expected[trait_id]
        assert isinstance(profile_trait, TraitProfile)
        assert aggregate.n_decision == 0
        assert 0.0 < aggregate.confidence < 0.5
        assert profile_trait.score == aggregate.score
        assert profile_trait.score is not None
        assert profile_trait.confidence is None
        assert profile_trait.status == aggregate.status
        assert profile_trait.n_observations_used == aggregate.n_observations_used


def test_decision_confidence_matches_aggregation_exactly(synthetic_store):
    response = services.get_profile("SYN_OMAR")
    expected = compute_profile(
        synthetic_store.list_user_observations("SYN_OMAR"),
        Settings(),
    )

    for trait_id, aggregate in expected.items():
        profile_trait = _trait(response, trait_id.value)
        assert isinstance(profile_trait, TraitProfile)
        assert aggregate.n_decision > 0
        assert profile_trait.confidence == aggregate.confidence


def test_profile_evidence_uses_each_approved_decision_text(synthetic_store):
    user_id = "SYN_OMAR"
    response = services.get_profile(user_id)
    expected_sessions = [
        session
        for session in synthetic_store.list_sessions(user_id)
        if session.status.value == "approved"
        and any(
            observation.source == Source.DECISION and observation.evidence
            for observation in session.observations
        )
    ]
    decision_sources = [
        source
        for source in response.evidence_sources
        if source.source == "decision"
    ]

    assert len(decision_sources) == len(expected_sessions)
    for source, session in zip(decision_sources, expected_sessions, strict=True):
        expected_observations = [
            observation
            for observation in session.observations
            if observation.source == Source.DECISION and observation.evidence
        ]
        assert source.text == session.decision_text
        assert [observation.trait_id for observation in source.observations] == [
            observation.trait_id for observation in expected_observations
        ]
        assert [observation.evidence for observation in source.observations] == [
            observation.evidence for observation in expected_observations
        ]


def test_nine_decision_profile_carries_one_t06_state_per_trait(
    synthetic_store,
):
    response = services.get_profile("SYN_OMAR")
    underlying_t06 = compute_t06(
        synthetic_store.list_sessions("SYN_OMAR"),
        Settings(),
    )
    t06 = _trait(response, "T06")

    assert isinstance(t06, T06Profile)
    assert [state.trait_id for state in t06.states] == [
        "T01",
        "T02",
        "T03",
        "T04",
        "T05",
    ]
    for state in t06.states:
        expected = underlying_t06[TraitId(state.trait_id)]
        assert state.value == pytest.approx(expected.value)
        assert state.tier == expected.tier
        assert state.usable_count == expected.usable_count
        assert state.shift_flag == expected.shift_flag

    tiers = {state.trait_id: state.tier for state in t06.states}
    assert tiers["T01"] == "strong"
    assert tiers["T03"] == "moderate"


def test_profile_reads_only_the_requested_users_observations(synthetic_store):
    user_id = "SYN_QUIZ_ONLY"
    other_user_id = "SYN_BELOW_MIN"
    response = services.get_profile(user_id)
    own_observations = synthetic_store.list_user_observations(user_id)
    other_observations = synthetic_store.list_user_observations(other_user_id)
    own_profile = compute_profile(own_observations, Settings())
    combined_profile = compute_profile(
        own_observations + other_observations,
        Settings(),
    )

    own_trait = _trait(response, TraitId.T01.value)
    assert isinstance(own_trait, TraitProfile)
    assert own_trait.score == own_profile[TraitId.T01].score
    assert own_trait.score != combined_profile[TraitId.T01].score


def test_get_profile_requires_a_configured_store(monkeypatch):
    monkeypatch.setattr(services, "_profile_store", None)

    with pytest.raises(RuntimeError, match="configure_store"):
        services.get_profile("SYN_QUIZ_ONLY")
