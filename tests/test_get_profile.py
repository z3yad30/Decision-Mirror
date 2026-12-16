import json

import pytest

from decision_mirror.advisory.describer import EMPTY_PROFILE_TEXT
from decision_mirror.app import services
from decision_mirror.app.roles import ChatDescriber
from decision_mirror.app.runtime import Runtime
from decision_mirror.app.schemas import T06Profile, TraitProfile
from decision_mirror.common.config import Settings
from decision_mirror.common.llm import FakeChatClient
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


# --- the Describer inside GET /profile ---------------------------------------

FALLBACK_DESCRIPTION = "Scores are computed from this user's saved observations."

# Two sentences, no numbers, no trait wording, no judgment words and no
# mention of the profile itself: the person-facing Describer accepts it for any
# supplied set of tendencies.
DESCRIBER_REPLY = (
    "You weigh what is steady against what could grow. "
    "This is still an early picture rather than a settled one."
)


class FailingChatClient:
    """A chat client whose call fails, the way a provider error arrives."""

    def __init__(self):
        self.call_count = 0

    def complete(self, messages, *, temperature=None, max_tokens=None):
        self.call_count += 1
        raise RuntimeError("the provider is unreachable")


@pytest.fixture
def describer_services(monkeypatch):
    """Start each Describer test with no describer wired and an empty cache."""
    monkeypatch.setattr(services, "_describer", None)
    services._clear_description_cache()
    yield
    services._clear_description_cache()


def _use_describer(client):
    services.configure_services(describer=ChatDescriber(client))
    return client


def _add_quiz_observation(store, user_id, observation_id, score):
    store.save_quiz_response(user_id, observation_id, "Q01", "SYNTHETIC_ANSWER")
    store.append_observation(
        user_id,
        None,
        observation_id,
        TraitObservation(
            trait_id=TraitId.T01,
            score=score,
            confidence=0.3,
            evidence=["Synthetic quiz observation."],
            situational_factor=None,
            context_notes="Synthetic quiz data.",
            source=Source.QUIZ,
        ),
        "2026-12-01T10:01:00Z",
    )


def _described_traits(client):
    """The areas sent to the person-facing describer, by their plain names."""
    payload = json.loads(client.calls[0]["messages"][1]["content"])
    return [item["area"] for item in payload["tendencies"]]


def test_describer_success_sets_the_profile_description(
    synthetic_store, describer_services
):
    client = _use_describer(FakeChatClient([json.dumps({"description": DESCRIBER_REPLY})]))

    response = services.get_profile("SYN_OMAR")

    assert response.description == DESCRIBER_REPLY
    assert client.call_count == 1
    assert _described_traits(client) == [
        "Risk Tolerance",
        "Time Horizon",
        "Locus of Priority",
        "Decisiveness Speed",
        "Emotional vs. Analytical Weighting",
    ]
    assert _trait(response, "T01").score is not None


def test_describer_client_failure_keeps_the_scores_and_uses_the_fallback(
    synthetic_store, describer_services
):
    client = _use_describer(FailingChatClient())

    response = services.get_profile("SYN_OMAR")

    assert response.description == FALLBACK_DESCRIPTION
    assert client.call_count == 1
    assert _trait(response, "T02").confidence is not None


def test_describer_description_arrives_with_the_evidence_sources(
    synthetic_store, describer_services
):
    client = _use_describer(
        FakeChatClient([json.dumps({"description": DESCRIBER_REPLY})])
    )

    response = services.get_profile("SYN_OMAR")

    assert response.description == DESCRIBER_REPLY
    assert client.call_count == 1
    assert [source.source for source in response.evidence_sources] == [
        "decision"
    ] * len(response.evidence_sources)
    assert all(
        observation.evidence
        for source in response.evidence_sources
        for observation in source.observations
    )

    quiz_client = _use_describer(
        FakeChatClient([json.dumps({"description": DESCRIBER_REPLY})])
    )

    quiz_response = services.get_profile("SYN_QUIZ_ONLY")

    assert quiz_response.description == DESCRIBER_REPLY
    assert quiz_client.call_count == 1
    assert [source.source for source in quiz_response.evidence_sources] == [
        "quiz"
    ]


def test_a_failed_describer_still_returns_the_evidence_sources(
    synthetic_store, describer_services
):
    _use_describer(FailingChatClient())

    response = services.get_profile("SYN_OMAR")
    quiz_response = services.get_profile("SYN_QUIZ_ONLY")

    assert response.description == FALLBACK_DESCRIPTION
    assert response.evidence_sources
    assert {source.source for source in response.evidence_sources} == {
        "decision"
    }
    assert quiz_response.description == FALLBACK_DESCRIPTION
    assert [source.source for source in quiz_response.evidence_sources] == [
        "quiz"
    ]


QUIZ_EVIDENCE = [
    ("Q01", TraitId.T01, "I read every review before I buy."),
    ("Q02", TraitId.T02, "I ask two friends what they think."),
    ("Q03", TraitId.T03, "I read every review before I buy."),
]


def _add_quiz_evidence(store, user_id, trait_id, quote, index):
    response_id = f"quiz-{index}"
    store.save_quiz_response(user_id, response_id, "Q01", "SYNTHETIC_ANSWER")
    store.append_observation(
        user_id,
        None,
        response_id,
        TraitObservation(
            trait_id=trait_id,
            score=0.6,
            confidence=0.3,
            evidence=[quote],
            situational_factor=None,
            context_notes="",
            source=Source.QUIZ,
        ),
        "2026-12-01T10:01:00Z",
    )


def test_quiz_evidence_text_lists_each_distinct_quote_once(synthetic_store):
    user_id = "SYN_QUIZ_EVIDENCE"
    synthetic_store.create_user(user_id, "2026-12-01T10:00:00Z")
    for index, (_, trait_id, quote) in enumerate(QUIZ_EVIDENCE):
        _add_quiz_evidence(synthetic_store, user_id, trait_id, quote, index)

    response = services.get_profile(user_id)
    quiz_sources = [
        source for source in response.evidence_sources if source.source == "quiz"
    ]

    assert len(quiz_sources) == 1
    quiz_source = quiz_sources[0]
    assert quiz_source.text.split("\n") == [
        "I read every review before I buy.",
        "I ask two friends what they think.",
    ]
    for _, _, quote in QUIZ_EVIDENCE:
        assert quiz_source.text.count(quote) == 1
    # Every trait that cites a quote is still attached to it.
    assert [observation.trait_id for observation in quiz_source.observations] == [
        trait_id for _, trait_id, _ in QUIZ_EVIDENCE
    ]
    assert [
        observation.evidence for observation in quiz_source.observations
    ] == [[quote] for _, _, quote in QUIZ_EVIDENCE]


def test_describer_rejected_output_keeps_the_scores_and_uses_the_fallback(
    synthetic_store, describer_services
):
    rejected = json.dumps({"description": "This profile is good. It is a weak picture."})
    client = _use_describer(FakeChatClient([rejected, rejected]))

    response = services.get_profile("SYN_OMAR")

    assert response.description == FALLBACK_DESCRIPTION
    assert client.call_count == 2  # one corrected retry, then the fallback
    assert _trait(response, "T03").confidence is not None


def test_an_empty_profile_is_answered_without_calling_the_model(
    synthetic_store, describer_services
):
    synthetic_store.create_user("SYN_NO_DATA", "2026-12-01T10:00:00Z")
    client = _use_describer(FakeChatClient([json.dumps({"description": DESCRIBER_REPLY})]))

    response = services.get_profile("SYN_NO_DATA")

    assert response.description == EMPTY_PROFILE_TEXT
    assert client.call_count == 0
    assert all(
        trait.score is None
        for trait in response.traits
        if trait.trait_id != "T06"
    )


def test_without_a_describer_the_fallback_description_is_returned(
    synthetic_store, describer_services
):
    services.configure_services()

    response = services.get_profile("SYN_OMAR")

    assert response.description == FALLBACK_DESCRIPTION
    assert _trait(response, "T04").score is not None


def test_an_unchanged_profile_does_not_call_the_model_twice(
    synthetic_store, describer_services
):
    client = _use_describer(FakeChatClient([json.dumps({"description": DESCRIBER_REPLY})]))

    first = services.get_profile("SYN_OMAR")
    second = services.get_profile("SYN_OMAR")

    assert first.description == second.description == DESCRIBER_REPLY
    assert client.call_count == 1


def test_changed_scores_are_described_again(synthetic_store, describer_services):
    client = _use_describer(
        FakeChatClient([json.dumps({"description": DESCRIBER_REPLY})], cycle=True)
    )
    services.get_profile("SYN_OMAR")

    _add_quiz_observation(synthetic_store, "SYN_OMAR", "SYN_OMAR_EXTRA", 0.9)
    response = services.get_profile("SYN_OMAR")

    assert response.description == DESCRIBER_REPLY
    assert client.call_count == 2


def test_a_cached_description_is_not_reused_for_another_user(
    synthetic_store, describer_services
):
    client = _use_describer(
        FakeChatClient([json.dumps({"description": DESCRIBER_REPLY})], cycle=True)
    )
    for user_id in ("SYN_TWIN_A", "SYN_TWIN_B"):
        synthetic_store.create_user(user_id, "2026-12-01T10:00:00Z")
        _add_quiz_observation(synthetic_store, user_id, f"Q-{user_id}", 0.7)

    first = services.get_profile("SYN_TWIN_A")
    second = services.get_profile("SYN_TWIN_B")
    again = services.get_profile("SYN_TWIN_A")

    assert first.description == second.description == again.description
    assert client.call_count == 2


def test_the_runtime_passes_the_describer_through_to_the_services(
    synthetic_store, describer_services
):
    client = FakeChatClient([json.dumps({"description": DESCRIBER_REPLY})])

    Runtime(describer=ChatDescriber(client)).apply(synthetic_store)

    response = services.get_profile("SYN_OMAR")
    assert response.description == DESCRIBER_REPLY
    assert client.call_count == 1


def test_a_runtime_without_a_describer_keeps_the_fallback(
    synthetic_store, describer_services
):
    Runtime(chat_client=FakeChatClient(["{}"])).apply(synthetic_store)

    response = services.get_profile("SYN_OMAR")
    assert response.description == FALLBACK_DESCRIPTION


class FakeClock:
    """A monotonic clock a test can move without sleeping."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_a_failure_is_remembered_instead_of_calling_the_model_again(
    synthetic_store, describer_services, monkeypatch
):
    monkeypatch.setattr(services, "_monotonic", FakeClock())
    client = _use_describer(FailingChatClient())

    first = services.get_profile("SYN_OMAR")
    second = services.get_profile("SYN_OMAR")

    assert first.description == second.description == FALLBACK_DESCRIPTION
    assert client.call_count == 1


def test_the_remembered_failure_is_forgotten_after_the_window(
    synthetic_store, describer_services, monkeypatch
):
    clock = FakeClock()
    monkeypatch.setattr(services, "_monotonic", clock)
    client = _use_describer(FailingChatClient())
    services.get_profile("SYN_OMAR")

    clock.now += services._FAILURE_CACHE_SECONDS + 1
    services.get_profile("SYN_OMAR")

    assert client.call_count == 2


def test_a_remembered_failure_is_not_shared_between_users(
    synthetic_store, describer_services, monkeypatch
):
    monkeypatch.setattr(services, "_monotonic", FakeClock())
    for user_id in ("SYN_TWIN_A", "SYN_TWIN_B"):
        synthetic_store.create_user(user_id, "2026-12-01T10:00:00Z")
        _add_quiz_observation(synthetic_store, user_id, f"Q-{user_id}", 0.7)
    client = _use_describer(FailingChatClient())

    services.get_profile("SYN_TWIN_A")
    services.get_profile("SYN_TWIN_B")

    assert client.call_count == 2
