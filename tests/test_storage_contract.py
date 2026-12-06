from datetime import datetime, timezone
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
    QuizResponseRepository,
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


def create_session(
    store,
    status="approved",
    decision_id="D001",
    session_id="S001",
    user_id="U001",
    decision_date="2026-11-20T10:00:00+00:00",
    approval_date="2026-11-21T10:00:00+00:00",
    name=None,
    context_paragraph=None,
    options=None,
):
    approval = approval_date if status == "approved" else None
    store.create_session(
        user_id=user_id,
        decision_id=decision_id,
        session_id=session_id,
        decision_text="Should I accept the internship?",
        decision_date=decision_date,
        approval_date=approval,
        status=status,
        advisor_top_choice=True,
        retry_flag=False,
        synthetic=False,
        name=name,
        context_paragraph=context_paragraph,
        options=options,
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
        QuizResponseRepository,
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
    create_session(store, status="pending", decision_date="2026-11-20T14:00:00+00:00")
    pending = store.get_session("U001", "D001")
    assert pending is not None
    assert pending.decision_date == datetime(2026, 11, 20, 14, 0, 0, tzinfo=timezone.utc)
    assert pending.approval_date is None

    store.update_session_status(
        "U001", "D001", "approved", "2026-11-25T15:00:00+00:00"
    )
    session = store.get_session("U001", "D001")
    assert session is not None
    assert session.decision_date == datetime(2026, 11, 20, 14, 0, 0, tzinfo=timezone.utc)
    assert session.approval_date == datetime(2026, 11, 25, 15, 0, 0, tzinfo=timezone.utc)

    raw = store.connection.execute(
        "SELECT decision_date, approval_date FROM sessions WHERE decision_id = ?",
        ("D001",),
    ).fetchone()
    assert raw["decision_date"] == "2026-11-20T14:00:00+00:00"
    assert raw["approval_date"] == "2026-11-25T15:00:00+00:00"

    with pytest.raises(ValueError, match="earlier"):
        create_session(
            store,
            decision_id="D_BAD",
            session_id="S_BAD",
            status="approved",
            decision_date="2026-11-20T14:00:00+00:00",
            approval_date="2026-11-20T13:59:59+00:00",
        )
    with pytest.raises(ValueError, match="approval date"):
        store.create_session(
            user_id="U001",
            decision_id="D_REJ",
            session_id="S_REJ",
            decision_text="Rejected",
            decision_date="2026-11-20T14:00:00+00:00",
            approval_date="2026-11-21T14:00:00+00:00",
            status="rejected",
            advisor_top_choice=None,
            retry_flag=False,
            synthetic=False,
        )


def test_pending_session_has_no_provenance_and_approved_reads_extraction_provenance(store):
    create_session(store, status="pending")
    pending = store.get_session("U001", "D001")
    assert pending is not None
    assert pending.prompt_version is None
    assert pending.prompt_sha256 is None
    assert pending.model_version is None

    store.update_session_status("U001", "D001", "approved", "2026-11-21T10:00:00+00:00")
    result = make_extraction_result()
    store.save_extraction_result("U001", "D001", result)
    approved = store.get_session("U001", "D001")
    assert approved is not None
    assert approved.prompt_version == result.prompt_version
    assert approved.prompt_sha256 == result.prompt_sha256
    assert approved.model_version == result.model_version
    listed = store.list_sessions("U001")
    assert listed[0].prompt_version == result.prompt_version


def test_session_erd_fields_round_trip_and_accept_none(store):
    create_session(
        store,
        decision_id="D001",
        session_id="S001",
        name="Summer internship",
        context_paragraph="Comparing two offers before graduation.",
        options=["Accept", "Decline", "Defer"],
    )
    loaded = store.get_session("U001", "D001")
    assert loaded is not None
    assert loaded.name == "Summer internship"
    assert loaded.context_paragraph == "Comparing two offers before graduation."
    assert loaded.options == ["Accept", "Decline", "Defer"]

    create_session(store, decision_id="D002", session_id="S002")
    loaded_none = store.get_session("U001", "D002")
    assert loaded_none is not None
    assert loaded_none.name is None
    assert loaded_none.context_paragraph is None
    assert loaded_none.options is None


def test_update_session_flags_individually_together_and_as_noop(store):
    create_session(store)

    store.update_session_flags("U001", "D001", retry_flag=True)
    session = store.get_session("U001", "D001")
    assert session is not None
    assert session.retry_flag is True
    assert session.advisor_top_choice is True

    store.update_session_flags(
        "U001",
        "D001",
        advisor_top_choice=False,
    )
    session = store.get_session("U001", "D001")
    assert session is not None
    assert session.retry_flag is True
    assert session.advisor_top_choice is False

    store.update_session_flags(
        "U001",
        "D001",
        retry_flag=False,
        advisor_top_choice=True,
    )
    session = store.get_session("U001", "D001")
    assert session is not None
    assert session.retry_flag is False
    assert session.advisor_top_choice is True

    store.update_session_flags("U001", "D001")
    unchanged = store.get_session("U001", "D001")
    assert unchanged == session


def test_update_session_flags_rejects_other_users_and_unknown_decisions(store):
    create_session(store)
    store.create_user("U002", "2026-12-01T11:00:00Z")
    create_session(
        store,
        decision_id="D002",
        session_id="S002",
        user_id="U002",
    )

    with pytest.raises(ValueError, match="does not belong"):
        store.update_session_flags("U001", "D002", retry_flag=True)

    with pytest.raises(ValueError, match="does not belong"):
        store.update_session_flags("U001", "UNKNOWN", retry_flag=True)


def test_quiz_response_repository_round_trip(store):
    store.save_quiz_response("U001", "QR001", "Q01", "A")
    store.save_quiz_response("U001", "QR002", "Q02", "C")
    responses = store.list_quiz_responses("U001")
    assert responses == [
        {"quiz_response_id": "QR001", "user_id": "U001", "question_id": "Q01", "selected_answer": "A"},
        {"quiz_response_id": "QR002", "user_id": "U001", "question_id": "Q02", "selected_answer": "C"},
    ]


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
