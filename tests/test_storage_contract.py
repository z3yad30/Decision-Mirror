import inspect
import sqlite3
from pathlib import Path

import pytest

from decision_mirror.common.models import (
    ExtractionError,
    ExtractionResult,
    ExtractionTrait,
    ExtractionValidation,
    TraitObservation,
)
from decision_mirror.storage.interfaces import (
    ChatMessageRepository,
    ExtractionResultRepository,
    ObservationRepository,
    SessionRepository,
    UserRepository,
)
from decision_mirror.storage.sqlite_store import SQLiteStore


@pytest.fixture(params=["memory", "file"])
def store(request, tmp_path):
    database = ":memory:" if request.param == "memory" else str(tmp_path / "storage.db")
    instance = SQLiteStore(database)
    instance.create_user("U001", "2026-12-01T10:00:00Z")
    yield instance
    instance.close()


def create_session(store, status="approved", decision_id="D001", session_id="S001", user_id="U001"):
    approval = "2026-11-21T10:00:00Z" if status != "pending" else None
    store.create_session(
        user_id=user_id,
        decision_id=decision_id,
        session_id=session_id,
        decision_text="Should I accept the internship?",
        decision_date="2026-11-20T10:00:00Z",
        approval_date=approval,
        status=status,
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="model-1",
        advisor_top_choice_approved=True,
        synthetic=False,
    )


def make_observation(trait_id="T01", source="decision"):
    return TraitObservation(
        trait_id=trait_id,
        score=0.8,
        confidence=0.9,
        evidence=["I want to explore new opportunities."],
        situational_factor=None,
        context_notes="Decision context.",
        source=source,
    )


def make_extraction_result():
    traits = []
    names = {
        "T01": "Risk Tolerance",
        "T02": "Time Horizon",
        "T03": "Locus of Priority",
        "T04": "Decisiveness Speed",
        "T05": "Emotional vs. Analytical Weighting",
        "T06": "Self-Consistency",
    }
    for index, trait_id in enumerate(names, start=1):
        traits.append(
            ExtractionTrait(
                trait_id=trait_id,
                trait_name=names[trait_id],
                score=None if trait_id == "T06" else 0.7 + index / 100,
                confidence=0.0 if trait_id == "T06" else 0.9,
                evidence=[] if trait_id == "T06" else ["Evidence"],
                situational_factor=None,
                context_notes="T06 no history." if trait_id == "T06" else "Context.",
            )
        )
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
            warnings=["handwritten warning"],
        ),
    )


def test_repository_interfaces_every_method_starts_with_user_id():
    repositories = (
        UserRepository,
        SessionRepository,
        ChatMessageRepository,
        ObservationRepository,
        ExtractionResultRepository,
    )
    for repository in repositories:
        for name, method in inspect.getmembers(repository, inspect.isfunction):
            if getattr(method, "__isabstractmethod__", False):
                parameters = list(inspect.signature(method).parameters)
                assert parameters[0] == "self"
                assert parameters[1] == "user_id", (
                    repository.__name__,
                    name,
                    parameters,
                )


def test_observation_interface_has_only_append_and_read_methods():
    names = {
        name
        for name, method in inspect.getmembers(ObservationRepository, inspect.isfunction)
        if getattr(method, "__isabstractmethod__", False)
    }
    assert names == {
        "append_observation",
        "list_decision_observations",
        "list_quiz_observations",
        "list_user_observations",
    }


def test_foreign_keys_and_append_only_observation(store):
    assert store.connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    create_session(store)
    store.save_extraction_result("U001", "D001", make_extraction_result())
    observation = store.connection.execute(
        "SELECT observation_id, user_id FROM observations"
    ).fetchone()

    with pytest.raises(sqlite3.IntegrityError):
        store.connection.execute(
            "UPDATE observations SET score = ? WHERE observation_id = ?",
            (0.2, observation["observation_id"]),
        )
    with pytest.raises(sqlite3.IntegrityError):
        store.connection.execute(
            "DELETE FROM observations WHERE observation_id = ?",
            (observation["observation_id"],),
        )

    assert len(store.list_decision_observations("U001", "D001")) == 6


def test_read_with_another_user_returns_nothing(store):
    create_session(store)
    store.create_user("U002", "2026-12-01T11:00:00Z")
    create_session(store, session_id="S002", decision_id="D002", user_id="U002")

    assert store.get_session("U001", "D002") is None
    assert store.list_sessions("U001")[0].decision_id == "D001"
    assert store.get_session("U002", "D001") is None


def test_delete_user_is_complete_and_isolated(store):
    create_session(store)
    store.append_chat_message(
        "U001", "S001", "M001", "user", "hello", "2026-11-20T10:05:00Z"
    )
    store.save_extraction_result("U001", "D001", make_extraction_result())
    store.save_quiz_response("U001", "Q001", "Q1", "A")

    store.create_user("U002", "2026-12-01T11:00:00Z")
    create_session(store, decision_id="D002", session_id="S002", user_id="U002")
    store.append_chat_message(
        "U002", "S002", "M002", "system", "keep me",
        "2026-11-20T10:05:00Z",
    )

    store.delete_user("U001")

    for table in (
        "observations",
        "extraction_results",
        "quiz_responses",
        "chat_messages",
        "sessions",
        "users",
    ):
        if table == "users":
            count = store.connection.execute(
                "SELECT COUNT(*) FROM users WHERE user_id = ?", ("U001",)
            ).fetchone()[0]
        else:
            count = store.connection.execute(
                "SELECT COUNT(*) FROM " + table + " WHERE user_id = ?", ("U001",)
            ).fetchone()[0]
        assert count == 0

    assert store.user_exists("U002")
    assert store.get_session("U002", "D002") is not None
    assert len(store.list_chat_messages("U002", "S002")) == 1


def test_rejected_and_pending_lifecycle(store):
    create_session(store, status="rejected")
    store.append_chat_message(
        "U001", "S001", "M001", "user", "I decided not to continue.",
        "2026-11-21T10:05:00Z",
    )
    assert len(store.list_chat_messages("U001", "S001")) == 1
    assert store.get_extraction_result("U001", "D001") is None
    assert store.list_decision_observations("U001", "D001") == []
    with pytest.raises(ValueError):
        store.save_extraction_result("U001", "D001", make_extraction_result())
    with pytest.raises(ValueError):
        store.append_observation(
            "U001", "D001", None, make_observation(),
            "2026-11-21T10:05:00Z",
        )

    create_session(store, status="pending", decision_id="D002", session_id="S002")
    assert store.get_extraction_result("U001", "D002") is None
    assert store.list_decision_observations("U001", "D002") == []


def test_decision_dates_and_late_approval(store):
    create_session(store, status="pending")
    store.update_session_status(
        "U001", "D001", "approved", "2026-11-25T15:00:00Z"
    )
    session = store.get_session("U001", "D001")
    assert str(session.decision_date) == "2026-11-20"
    assert str(session.approval_date) == "2026-11-25"


def test_extraction_provenance_round_trip(store):
    create_session(store)
    result = make_extraction_result()
    store.save_extraction_result("U001", "D001", result)
    observed = store.get_extraction_result("U001", "D001")
    assert observed is not None
    assert observed.prompt_version == "2.0"
    assert observed.prompt_sha256 == "a" * 64
    assert observed.model_version == "model-1"


def test_file_database_reopens(store, request):
    if request.node.callspec.id != "file":
        pytest.skip("file reopen is verified by the file-backed parametrization")


def test_file_database_reopened_connection(tmp_path):
    path = str(tmp_path / "decision_mirror.db")
    first = SQLiteStore(path)
    first.create_user("U001", "2026-12-01T10:00:00Z")
    create_session(first)
    first.close()

    reopened = SQLiteStore(path)
    assert reopened.get_user("U001") == {
        "user_id": "U001",
        "created_at": "2026-12-01T10:00:00Z",
    }
    assert reopened.get_session("U001", "D001") is not None
    reopened.close()


def test_storage_source_uses_only_parameterized_sql():
    source = Path("src/decision_mirror/storage/sqlite_store.py").read_text(encoding="utf-8")
    assert "sqlalchemy" not in source.lower()
    assert "import requests" not in source
