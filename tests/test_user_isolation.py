import pytest

from decision_mirror.common.models import (
    ExtractionResult,
    ExtractionTrait,
    ExtractionValidation,
    TraitObservation,
)
from decision_mirror.storage.sqlite_store import SQLiteStore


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
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="model-1",
        advisor_top_choice_approved=True,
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
    assert store.list_quiz_observations("U001", "Q002") == []
    with pytest.raises(ValueError, match="does not belong"):
        store.append_observation(
            "U001", None, "Q002", observation, "2026-11-20T10:09:00Z"
        )
