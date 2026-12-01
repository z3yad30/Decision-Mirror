import sqlite3

import pytest

from decision_mirror.storage.sqlite_store import SQLiteStore


def create_store(database=":memory:"):
    store = SQLiteStore(database)
    store.create_user("U001", "2026-12-01T10:00:00Z")
    return store


def create_approved_session(store):
    store.create_session(
        user_id="U001",
        session_id="S001",
        name="Internship Decision",
        context_paragraph="Choosing whether to accept an internship.",
        decision_text="Should I accept the internship?",
        options=["Accept", "Reject"],
        status="approved",
        decision_date="2026-11-20T10:00:00Z",
        approval_date="2026-11-21T10:00:00Z",
    )


def test_user_round_trip():
    store = create_store()

    user = store.get_user("U001")

    assert user == {
        "user_id": "U001",
        "created_at": "2026-12-01T10:00:00Z",
    }

    store.close()


def test_user_isolation():
    store = create_store()

    store.create_user("U002", "2026-12-01T11:00:00Z")

    store.create_session(
        "U001",
        "S001",
        "Ahmed decision",
        "Context",
        "Decision text",
        ["A", "B"],
        "pending",
        "2026-11-20T10:00:00Z",
    )

    store.create_session(
        "U002",
        "S002",
        "Mohamed decision",
        "Context",
        "Decision text",
        ["A", "B"],
        "pending",
        "2026-11-20T10:00:00Z",
    )

    assert [s["session_id"] for s in store.list_sessions("U001")] == ["S001"]
    assert [s["session_id"] for s in store.list_sessions("U002")] == ["S002"]

    assert store.get_session("U001", "S002") is None
    assert store.get_session("U002", "S001") is None

    store.close()


def test_pending_session_has_no_extraction_or_observations():
    store = create_store()

    store.create_session(
        "U001",
        "S001",
        "Pending decision",
        "Context",
        "Decision",
        ["A", "B"],
        "pending",
        "2026-11-20T10:00:00Z",
    )

    store.append_message(
        "U001",
        "S001",
        "user",
        "I am still thinking.",
        "2026-11-20T10:05:00Z",
    )

    assert store.get_extraction_result("U001", "S001") is None
    assert store.list_observations("U001", "S001") == []

    with pytest.raises(ValueError):
        store.save_extraction_result(
            "U001",
            "S001",
            "D001",
            "success",
            [],
            "model-1",
            "2.0",
            "abc123",
        )

    with pytest.raises(ValueError):
        store.append_observation(
            "U001",
            "S001",
            "T01",
            0.8,
            0.9,
            ["evidence"],
            None,
            None,
            "decision",
        )

    assert len(store.list_messages("U001", "S001")) == 1

    store.close()


def test_rejected_session_keeps_chat_but_has_no_extraction_or_observations():
    store = create_store()

    store.create_session(
        "U001",
        "S001",
        "Rejected decision",
        "Context",
        "Decision",
        ["A", "B"],
        "rejected",
        "2026-11-20T10:00:00Z",
        "2026-11-21T10:00:00Z",
    )

    store.append_message(
        "U001",
        "S001",
        "user",
        "I decided not to continue.",
        "2026-11-21T10:00:00Z",
    )

    assert len(store.list_messages("U001", "S001")) == 1
    assert store.get_extraction_result("U001", "S001") is None
    assert store.list_observations("U001", "S001") == []

    with pytest.raises(ValueError):
        store.save_extraction_result(
            "U001",
            "S001",
            "D001",
            "success",
            [],
            "model-1",
            "2.0",
            "abc123",
        )

    store.close()


def test_approved_session_can_have_extraction_and_observations():
    store = create_store()

    create_approved_session(store)

    store.save_extraction_result(
        user_id="U001",
        session_id="S001",
        decision_id="D001",
        extraction_status="success",
        traits=[
            {
                "trait_id": "T01",
                "score": 0.8,
                "confidence": 0.9,
                "evidence": ["I want to explore new opportunities."],
            }
        ],
        model_version="llama-model",
        prompt_version="2.0",
        prompt_sha256="abc123",
        validation={"valid": True},
    )

    store.append_observation(
        user_id="U001",
        session_id="S001",
        trait_id="T01",
        score=0.8,
        confidence=0.9,
        evidence=["I want to explore new opportunities."],
        situational_factor=None,
        context_notes="Decision context.",
        source="decision",
    )

    result = store.get_extraction_result("U001", "S001")

    assert result is not None
    assert result["model_version"] == "llama-model"
    assert result["prompt_version"] == "2.0"
    assert result["prompt_sha256"] == "abc123"
    assert result["validation"] == {"valid": True}

    observations = store.list_observations("U001", "S001")

    assert len(observations) == 1
    assert observations[0]["trait_id"] == "T01"
    assert observations[0]["score"] == 0.8
    assert observations[0]["source"] == "decision"

    store.close()


def test_observations_are_append_only():
    store = create_store()

    create_approved_session(store)

    store.append_observation(
        "U001",
        "S001",
        "T01",
        0.8,
        0.9,
        ["Evidence"],
        None,
        None,
        "decision",
    )

    observation = store.list_observations("U001", "S001")[0]
    observation_id = observation["observation_id"]

    with pytest.raises(sqlite3.IntegrityError):
        store.connection.execute(
            """
            UPDATE observations
            SET score = ?
            WHERE observation_id = ?
            """,
            (0.2, observation_id),
        )

    with pytest.raises(sqlite3.IntegrityError):
        store.connection.execute(
            """
            DELETE FROM observations
            WHERE observation_id = ?
            """,
            (observation_id,),
        )

    remaining = store.list_observations("U001", "S001")

    assert len(remaining) == 1
    assert remaining[0]["score"] == 0.8

    store.close()


def test_quiz_observation_source_is_preserved():
    store = create_store()

    create_approved_session(store)

    store.append_observation(
        "U001",
        "S001",
        "T02",
        0.7,
        0.3,
        ["Selected quiz option"],
        None,
        None,
        "quiz",
    )

    observation = store.list_observations("U001", "S001")[0]

    assert observation["source"] == "quiz"

    store.close()


def test_decision_date_does_not_change_when_approved_late():
    store = create_store()

    store.create_session(
        "U001",
        "S001",
        "Decision",
        "Context",
        "Decision",
        ["A", "B"],
        "pending",
        "2026-11-20T10:00:00Z",
    )

    store.update_session_status(
        "U001",
        "S001",
        "approved",
        "2026-11-25T15:00:00Z",
    )

    session = store.get_session("U001", "S001")

    assert session["decision_date"] == "2026-11-20T10:00:00Z"
    assert session["approval_date"] == "2026-11-25T15:00:00Z"

    store.close()


def test_account_deletion_removes_all_user_data():
    store = create_store()

    store.create_user("U002", "2026-12-01T11:00:00Z")

    create_approved_session(store)

    store.create_session(
        "U002",
        "S002",
        "Other decision",
        "Context",
        "Decision",
        ["A", "B"],
        "pending",
        "2026-11-20T10:00:00Z",
    )

    store.append_message(
        "U001",
        "S001",
        "user",
        "My message",
        "2026-11-20T10:01:00Z",
    )

    store.save_extraction_result(
        "U001",
        "S001",
        "D001",
        "success",
        [],
        "model-1",
        "2.0",
        "hash1",
    )

    store.append_observation(
        "U001",
        "S001",
        "T01",
        0.8,
        0.9,
        ["Evidence"],
        None,
        None,
        "decision",
    )

    store.delete_user("U001")

    assert store.get_user("U001") is None


    with pytest.raises(ValueError):
        store.list_messages("U001", "S001")

    with pytest.raises(ValueError):
        store.list_observations("U001")

    assert store.get_user("U002") is not None
    assert store.get_session("U002", "S002") is not None

    store.close()


def test_file_database_survives_reopen(tmp_path):
    database_path = tmp_path / "decision_mirror.db"

    store = create_store(str(database_path))

    store.create_session(
        "U001",
        "S001",
        "Persistent decision",
        "Context",
        "Decision",
        ["A", "B"],
        "pending",
        "2026-11-20T10:00:00Z",
    )

    store.close()

    reopened = SQLiteStore(str(database_path))

    user = reopened.get_user("U001")
    session = reopened.get_session("U001", "S001")

    assert user is not None
    assert session is not None
    assert session["decision_date"] == "2026-11-20T10:00:00Z"

    reopened.close()


def test_foreign_keys_are_enabled():
    store = create_store()

    foreign_keys = store.connection.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0]

    assert foreign_keys == 1

    store.close()