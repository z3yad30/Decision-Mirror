import inspect

import pytest

from decision_mirror.common.models import (
    ExtractionResult,
    ExtractionTrait,
    ExtractionValidation,
    TraitObservation,
)
from decision_mirror.storage.sqlite_store import SQLiteStore
from decision_mirror.storage.interfaces import (
    ChatMessageRepository,
    ExtractionResultRepository,
    ObservationRepository,
    QuizResponseRepository,
    SessionRepository,
    UserRepository,
)


@pytest.fixture(params=["memory", "file"])
def isolated_store(request, tmp_path):
    database = ":memory:" if request.param == "memory" else str(tmp_path / "isolation.db")
    store = SQLiteStore(database)
    store.create_user("U001", "2026-12-01T10:00:00Z")
    store.create_user("U002", "2026-12-01T11:00:00Z")
    yield store
    store.close()


def _create_session(store, user_id, decision_id, session_id):
    store.create_session(
        user_id=user_id,
        decision_id=decision_id,
        session_id=session_id,
        decision_text="Should I accept the internship?",
        decision_date="2026-11-20T10:00:00Z",
        approval_date="2026-11-21T10:00:00Z",
        status="approved",
        advisor_top_choice=True,
        retry_flag=False,
        synthetic=False,
    )


def _make_extraction_result():
    trait_names = {
        "T01": "Risk Tolerance",
        "T02": "Time Horizon",
        "T03": "Locus of Priority",
        "T04": "Decisiveness Speed",
        "T05": "Emotional vs. Analytical Weighting",
        "T06": "Self-Consistency",
    }
    traits = [
        ExtractionTrait(
            trait_id=trait_id,
            trait_name=trait_name,
            score=None if trait_id == "T06" else 0.7,
            confidence=0.0 if trait_id == "T06" else 0.9,
            evidence=[] if trait_id == "T06" else ["Evidence"],
            situational_factor=None,
            context_notes="No history." if trait_id == "T06" else "Context.",
        )
        for trait_id, trait_name in trait_names.items()
    ]
    return ExtractionResult(
        decision_id="D001",
        extraction_status="success",
        traits=traits,
        model_version="model-1",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        error=None,
        validation=ExtractionValidation(
            schema_valid=True,
            semantic_valid=True,
            warnings=[],
        ),
    )


def test_sessions_and_status_updates_are_scoped_to_the_owner(isolated_store):
    store = isolated_store
    _create_session(store, "U001", "D001", "S001")
    _create_session(store, "U002", "D002", "S002")
    store.save_extraction_result("U001", "D001", _make_extraction_result())
    result_for_user_two = _make_extraction_result().model_copy(update={"decision_id": "D002"})
    store.save_extraction_result("U002", "D002", result_for_user_two)

    assert store.get_session("U001", "D002") is None
    assert store.get_session("U002", "D001") is None
    assert store.get_extraction_result("U001", "D002") is None
    assert store.get_extraction_result("U002", "D001") is None
    assert [s.decision_id for s in store.list_sessions("U001")] == ["D001"]
    assert [s.decision_id for s in store.list_sessions("U002")] == ["D002"]

    with pytest.raises(ValueError, match="does not belong"):
        store.update_session_status("U001", "D002", "rejected", None)

    assert store.get_session("U002", "D002").status.value == "approved"


def test_chat_messages_and_observations_are_scoped_to_the_owner(isolated_store):
    store = isolated_store
    _create_session(store, "U001", "D001", "S001")
    _create_session(store, "U002", "D002", "S002")
    store.append_chat_message(
        "U001", "S001", "M001", "user", "private one", "2026-11-20T10:05:00Z"
    )
    store.append_chat_message(
        "U002", "S002", "M002", "user", "private two", "2026-11-20T10:06:00Z"
    )

    assert [m["text"] for m in store.list_chat_messages("U001", "S001")] == ["private one"]
    assert [m["text"] for m in store.list_chat_messages("U002", "S002")] == ["private two"]

    with pytest.raises(ValueError, match="does not belong"):
        store.list_chat_messages("U001", "S002")

    with pytest.raises(ValueError, match="does not belong"):
        store.append_chat_message(
            "U001", "S002", "M003", "user", "intrusion", "2026-11-20T10:07:00Z"
        )

    store.save_quiz_response("U001", "Q001", "Q1", "A")
    store.save_quiz_response("U002", "Q002", "Q1", "B")

    observation = TraitObservation(
        trait_id="T01",
        score=0.8,
        confidence=0.9,
        evidence=["A choice"],
        situational_factor=None,
        context_notes="Quiz response.",
        source="quiz",
    )

    store.append_observation(
        "U001", None, "Q001", observation, "2026-11-20T10:08:00Z"
    )
    store.append_observation(
        "U002", None, "Q002", observation, "2026-11-20T10:08:00Z"
    )

    assert len(store.list_user_observations("U001")) == 1
    assert len(store.list_user_observations("U002")) == 1
    assert [r["quiz_response_id"] for r in store.list_quiz_responses("U001")] == ["Q001"]
    assert [r["quiz_response_id"] for r in store.list_quiz_responses("U002")] == ["Q002"]
    assert store.list_quiz_observations("U001", "Q002") == []

    with pytest.raises(ValueError, match="does not belong"):
        store.append_observation(
            "U001", None, "Q002", observation, "2026-11-20T10:09:00Z"
        )


def _interface_methods():
    repositories = (
        UserRepository,
        SessionRepository,
        ChatMessageRepository,
        QuizResponseRepository,
        ObservationRepository,
        ExtractionResultRepository,
    )

    methods = set()

    for repository in repositories:
        for name, method in inspect.getmembers(repository, inspect.isfunction):
            if getattr(method, "__isabstractmethod__", False):
                methods.add((repository.__name__, name))

    return methods


def test_every_repository_interface_method_is_exercised(isolated_store):
    store = isolated_store
    required = _interface_methods()
    exercised = set()

    # UserRepository
    assert store.user_exists("U001")
    exercised.update({
        ("UserRepository", "create_user"),
        ("UserRepository", "user_exists"),
    })

    # SessionRepository
    _create_session(store, "U001", "DA", "SA")
    _create_session(store, "U002", "DB", "SB")

    exercised.add(("SessionRepository", "create_session"))

    assert store.get_session("U001", "DB") is None
    assert store.get_session("U002", "DA") is None

    exercised.update({
        ("SessionRepository", "get_session"),
        ("SessionRepository", "list_sessions"),
    })

    assert [s.decision_id for s in store.list_sessions("U001")] == ["DA"]
    assert [s.decision_id for s in store.list_sessions("U002")] == ["DB"]

    with pytest.raises(ValueError, match="does not belong"):
        store.update_session_status("U001", "DB", "rejected", None)

    exercised.add(("SessionRepository", "update_session_status"))

    store.update_session_flags(
        "U001",
        "DA",
        retry_flag=True,
        advisor_top_choice=False,
    )

    exercised.add(("SessionRepository", "update_session_flags"))

    # ChatMessageRepository
    store.append_chat_message(
        "U001", "SA", "MA", "user", "message A", "2026-11-20T10:05:00Z"
    )
    store.append_chat_message(
        "U002", "SB", "MB", "user", "message B", "2026-11-20T10:06:00Z"
    )

    exercised.add(("ChatMessageRepository", "append_chat_message"))

    assert [m["text"] for m in store.list_chat_messages("U001", "SA")] == ["message A"]
    assert [m["text"] for m in store.list_chat_messages("U002", "SB")] == ["message B"]

    with pytest.raises(ValueError, match="does not belong"):
        store.list_chat_messages("U001", "SB")

    exercised.add(("ChatMessageRepository", "list_chat_messages"))

    store.save_advice_reading(
        "U001",
        "R1",
        "SA",
        "MA",
        "You keep the cost steady.",
        "What is still open is the year.",
        '[{"option": "a", "rank": 1, "justification": "Fits [E1]."}]',
        "ranked",
        "[]",
        '{"session_evidence": []}',
        "v1.0",
        "a" * 64,
        "v0.1",
        "b" * 64,
        "test-model",
        "2026-11-20T10:07:00Z",
    )
    store.save_advice_reading(
        "U002",
        "R2",
        "SB",
        "MB",
        "You keep the time free.",
        "What is still open is the cost.",
        "[]",
        "failed",
        "[]",
        "{}",
        "v1.0",
        "a" * 64,
        None,
        None,
        "test-model",
        "2026-11-20T10:07:00Z",
    )

    exercised.add(("ChatMessageRepository", "save_advice_reading"))

    assert store.get_advice_reading_for_message("U001", "MA")["ranking_status"] == "ranked"
    assert store.get_advice_reading_for_message("U002", "MB")["ranking_status"] == "failed"
    # One user's reading is never visible to another.
    assert store.get_advice_reading_for_message("U001", "MB") is None
    assert store.get_advice_reading_for_message("U002", "MA") is None

    exercised.add(("ChatMessageRepository", "get_advice_reading_for_message"))

    assert [row["reading_id"] for row in store.list_advice_readings("U001", "SA")] == ["R1"]
    assert [row["reading_id"] for row in store.list_advice_readings("U002", "SB")] == ["R2"]
    assert store.list_advice_readings("U001", "SB") == []

    exercised.add(("ChatMessageRepository", "list_advice_readings"))

    store.update_advice_ranking("U001", "R1", "[]", "failed", None, None)
    assert store.get_advice_reading_for_message("U001", "MA")["ranking_status"] == "failed"
    # Another user's update changes nothing.
    store.update_advice_ranking("U002", "R1", "[]", "ranked", None, None)
    assert store.get_advice_reading_for_message("U001", "MA")["ranking_status"] == "failed"

    exercised.add(("ChatMessageRepository", "update_advice_ranking"))

    # QuizResponseRepository & ObservationRepository
    store.save_quiz_response("U001", "QA", "Q1", "A")
    store.save_quiz_response("U002", "QB", "Q1", "B")

    exercised.add(("QuizResponseRepository", "save_quiz_response"))

    assert [r["quiz_response_id"] for r in store.list_quiz_responses("U001")] == ["QA"]
    assert [r["quiz_response_id"] for r in store.list_quiz_responses("U002")] == ["QB"]

    exercised.add(("QuizResponseRepository", "list_quiz_responses"))

    observation_a = TraitObservation(
        trait_id="T01",
        score=0.8,
        confidence=0.9,
        evidence=["A evidence"],
        situational_factor=None,
        context_notes="A",
        source="quiz",
    )

    store.append_observation(
        "U001",
        None,
        "QA",
        observation_a,
        "2026-11-20T10:08:00Z",
    )
    store.append_observation(
        "U002",
        None,
        "QB",
        observation_a,
        "2026-11-20T10:09:00Z",
    )

    exercised.add(("ObservationRepository", "append_observation"))

    assert len(store.list_user_observations("U001")) == 1
    assert len(store.list_user_observations("U002")) == 1

    exercised.add(("ObservationRepository", "list_user_observations"))

    assert len(store.list_quiz_observations("U001", "QA")) == 1
    assert store.list_quiz_observations("U001", "QB") == []

    exercised.add(("ObservationRepository", "list_quiz_observations"))

    extraction_a = _make_extraction_result()
    store.save_extraction_result("U001", "DA", extraction_a)

    extraction_b = _make_extraction_result().model_copy(
        update={"decision_id": "DB"}
    )
    store.save_extraction_result("U002", "DB", extraction_b)

    exercised.add(("ExtractionResultRepository", "save_extraction_result"))

    assert len(store.list_decision_observations("U001", "DA")) == 6
    assert len(store.list_decision_observations("U002", "DB")) == 6
    assert store.list_decision_observations("U001", "DB") == []

    exercised.add(("ObservationRepository", "list_decision_observations"))

    assert store.get_extraction_result("U001", "DB") is None
    assert store.get_extraction_result("U002", "DA") is None
    assert store.get_extraction_result("U001", "DA") is not None
    assert store.get_extraction_result("U002", "DB") is not None

    exercised.add(("ExtractionResultRepository", "get_extraction_result"))

    # UserRepository.delete_user and account-deletion isolation
    store.delete_user("U001")
    exercised.add(("UserRepository", "delete_user"))

    assert not store.user_exists("U001")
    assert store.user_exists("U002")
    assert store.get_session("U002", "DB") is not None
    assert [m["text"] for m in store.list_chat_messages("U002", "SB")] == ["message B"]
    assert [r["quiz_response_id"] for r in store.list_quiz_responses("U002")] == ["QB"]
    assert len(store.list_user_observations("U002")) == 7
    assert store.get_extraction_result("U002", "DB") is not None

    missing = sorted(required - exercised)
    assert not missing, f"Repository methods not exercised: {missing}"


def test_sql_like_text_is_plain_text(isolated_store):
    store = isolated_store
    sql_like_text = "'; DROP TABLE users; --"

    _create_session(store, "U001", "DSQL", "SSQL")

    store.append_chat_message(
        "U001",
        "SSQL",
        "MSQL",
        "user",
        sql_like_text,
        "2026-11-20T10:05:00Z",
    )

    messages = store.list_chat_messages("U001", "SSQL")

    assert [message["text"] for message in messages] == [sql_like_text]
    assert store.user_exists("U001")
    assert store.user_exists("U002")
