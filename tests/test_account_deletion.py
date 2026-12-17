from __future__ import annotations

import pytest

from decision_mirror.common.models import (
    DecisionEmbedding,
    ExtractionResult,
    ExtractionTrait,
    ExtractionValidation,
)
from decision_mirror.storage.sqlite_store import SQLiteStore

_USER_TABLE_COUNT_SQL = {
    "users": "SELECT COUNT(*) FROM users WHERE user_id = ?",
    "sessions": "SELECT COUNT(*) FROM sessions WHERE user_id = ?",
    "chat_messages": "SELECT COUNT(*) FROM chat_messages WHERE user_id = ?",
    "quiz_responses": "SELECT COUNT(*) FROM quiz_responses WHERE user_id = ?",
    "observations": "SELECT COUNT(*) FROM observations WHERE user_id = ?",
    "extraction_results": "SELECT COUNT(*) FROM extraction_results WHERE user_id = ?",
    "decision_embeddings": "SELECT COUNT(*) FROM decision_embeddings WHERE user_id = ?",
    "auth_sessions": "SELECT COUNT(*) FROM auth_sessions WHERE user_id = ?",
    "advice_readings": "SELECT COUNT(*) FROM advice_readings WHERE user_id = ?",
}


@pytest.fixture(params=["memory", "file"])
def store(request, tmp_path):
    database = ":memory:" if request.param == "memory" else str(tmp_path / "deletion.db")
    instance = SQLiteStore(database)
    instance.create_user("U001", "2026-12-01T10:00:00Z")
    instance.create_user("U002", "2026-12-01T11:00:00Z")
    yield instance
    instance.close()


def _create_user_data(store, user_id: str, decision_id: str, session_id: str) -> None:
    store.create_session(
        user_id=user_id,
        decision_id=decision_id,
        session_id=session_id,
        decision_text="Same decision text for both users.",
        decision_date="2026-12-01T12:00:00Z",
        approval_date="2026-12-01T13:00:00Z",
        status="approved",
        advisor_top_choice=True,
        retry_flag=False,
        synthetic=False,
    )
    store.append_chat_message(
        user_id,
        session_id,
        f"M-{user_id}",
        "user",
        "Private chat text",
        "2026-12-01T12:05:00Z",
    )
    store.save_quiz_response(user_id, f"Q-{user_id}", "Q01", "A")
    store.save_advice_reading(
        user_id,
        f"R-{user_id}",
        session_id,
        f"M-{user_id}",
        "You keep the cost steady.",
        "What is still open is the year.",
        "[]",
        "failed",
        "[]",
        "{}",
        "v1.0",
        "a" * 64,
        None,
        None,
        "test-model",
        "2026-12-01T12:06:00Z",
    )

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
            trait_name=name,
            score=None if trait_id == "T06" else 0.6,
            confidence=0.0 if trait_id == "T06" else 0.8,
            evidence=[] if trait_id == "T06" else ["Evidence"],
            situational_factor=None,
            context_notes="No history." if trait_id == "T06" else "Context.",
        )
        for trait_id, name in trait_names.items()
    ]
    result = ExtractionResult(
        decision_id=decision_id,
        extraction_status="success",
        traits=traits,
        model_version="fake-v1",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        error=None,
        validation=ExtractionValidation(
            schema_valid=True,
            semantic_valid=True,
            warnings=[],
        ),
    )
    store.save_extraction_result(user_id, decision_id, result)
    store.save_embedding(
        DecisionEmbedding(
            decision_id=decision_id,
            user_id=user_id,
            model_version="fake-v1",
            dim=3,
            vector=[0.1, 0.2, 0.3],
            source_text_sha256="b" * 64,
            created_at="2026-12-01T13:05:00Z",
        )
    )
    store.save_auth_session(
        f"test-token-{user_id}", user_id, "2027-12-01T00:00:00Z"
    )


def _count(store, table: str, user_id: str) -> int:
    return store.connection.execute(
        _USER_TABLE_COUNT_SQL[table], (user_id,)
    ).fetchone()[0]


def test_delete_user_removes_all_rows_including_auth_sessions_and_vectors(store):
    _create_user_data(store, "U001", "D001", "S001")
    _create_user_data(store, "U002", "D002", "S002")
    user_tables = tuple(_USER_TABLE_COUNT_SQL)
    before_user_b = {table: _count(store, table, "U002") for table in user_tables}
    assert all(count > 0 for count in before_user_b.values())

    store.delete_user("U001")

    assert all(_count(store, table, "U001") == 0 for table in user_tables)
    assert {
        table: _count(store, table, "U002") for table in user_tables
    } == before_user_b
    assert store.connection.execute(
        "SELECT COUNT(*) FROM account_deletion_marker WHERE user_id = ?",
        ("U001",),
    ).fetchone()[0] == 0
