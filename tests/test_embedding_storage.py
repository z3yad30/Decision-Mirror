import math
import sqlite3
from datetime import datetime, timezone

import pytest

from decision_mirror.common.models import DecisionEmbedding
from decision_mirror.retrieval.embedder import FakeEmbedder, build_embedding_text
from decision_mirror.storage.sqlite_store import SQLiteStore


@pytest.fixture(params=["memory", "file"])
def store(request, tmp_path):
    database = ":memory:" if request.param == "memory" else str(tmp_path / "embedding.db")
    instance = SQLiteStore(database)
    instance.create_user("U001", "2026-12-01T10:00:00Z")
    instance.create_user("U002", "2026-12-01T11:00:00Z")
    yield instance
    instance.close()


def create_session(
    store,
    user_id="U001",
    decision_id="D001",
    session_id="S001",
    status="approved",
    decision_date="2026-11-20T10:00:00Z",
):
    store.create_session(
        user_id=user_id,
        decision_id=decision_id,
        session_id=session_id,
        decision_text="Should I accept the internship?",
        decision_date=decision_date,
        approval_date="2026-11-21T10:00:00Z" if status == "approved" else None,
        status=status,
        advisor_top_choice=True,
        retry_flag=False,
        synthetic=False,
    )


def make_embedding(
    user_id="U001",
    decision_id="D001",
    model_version="fake-v1",
    vector=None,
):
    values = vector if vector is not None else [0.1, 0.2, 0.3]
    return DecisionEmbedding(
        decision_id=decision_id,
        user_id=user_id,
        model_version=model_version,
        dim=len(values),
        vector=values,
        source_text_sha256="a" * 64,
        created_at=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
    )


def test_embedding_round_trip_is_float32_and_preserves_metadata(store):
    create_session(store)
    embedding = make_embedding(vector=[0.1, 0.2, 0.3])

    store.save_embedding(embedding)
    loaded = store.get_embeddings("U001", "fake-v1")[0]

    assert loaded.vector == pytest.approx(embedding.vector, abs=1e-7)
    assert loaded.dim == embedding.dim
    assert loaded.model_version == embedding.model_version
    assert loaded.source_text_sha256 == embedding.source_text_sha256
    assert loaded.created_at.tzinfo is not None
    assert loaded.created_at.utcoffset().total_seconds() == 0


def test_saving_same_decision_and_model_replaces_existing_embedding(store):
    create_session(store)
    store.save_embedding(make_embedding(vector=[1.0, 0.0, 0.0]))
    store.save_embedding(make_embedding(vector=[0.0, 1.0, 0.0]))

    assert store.connection.execute(
        "SELECT COUNT(*) FROM decision_embeddings"
    ).fetchone()[0] == 1
    assert store.get_embeddings("U001", "fake-v1")[0].vector == [0.0, 1.0, 0.0]


def test_embedding_reads_are_scoped_by_user_and_model(store):
    create_session(store, decision_id="D001", session_id="S001")
    create_session(store, user_id="U002", decision_id="D002", session_id="S002")
    store.save_embedding(make_embedding(user_id="U001", decision_id="D001"))
    store.save_embedding(make_embedding(user_id="U002", decision_id="D002"))

    assert [item.decision_id for item in store.get_embeddings("U001", "fake-v1")] == ["D001"]
    assert store.get_embeddings("U001", "other-model") == []


def test_pending_and_rejected_embeddings_are_not_returned(store):
    create_session(store, decision_id="DP", session_id="SP", status="pending")
    create_session(store, decision_id="DR", session_id="SR", status="rejected")
    store.save_embedding(make_embedding(decision_id="DP"))
    store.save_embedding(make_embedding(decision_id="DR"))

    assert store.get_embeddings("U001", "fake-v1") == []


def test_list_approved_without_embedding_is_user_and_model_scoped(store):
    create_session(store, decision_id="DA", session_id="SA")
    create_session(store, decision_id="DP", session_id="SP", status="pending")
    create_session(store, user_id="U002", decision_id="DB", session_id="SB")
    assert [
        item.decision_id
        for item in store.list_approved_without_embedding("U001", "fake-v1")
    ] == ["DA"]

    store.save_embedding(make_embedding(decision_id="DA"))
    assert store.list_approved_without_embedding("U001", "fake-v1") == []


def test_cannot_save_embedding_for_another_users_decision(store):
    create_session(store, user_id="U002", decision_id="DB", session_id="SB")

    with pytest.raises(ValueError, match="does not belong"):
        store.save_embedding(make_embedding(user_id="U001", decision_id="DB"))


def test_delete_user_removes_only_their_embeddings(store):
    create_session(store, decision_id="DA", session_id="SA")
    create_session(store, user_id="U002", decision_id="DB", session_id="SB")
    store.save_embedding(make_embedding(user_id="U001", decision_id="DA"))
    store.save_embedding(make_embedding(user_id="U002", decision_id="DB"))

    store.delete_user("U001")

    assert store.get_embeddings("U001", "fake-v1") == []
    assert [item.decision_id for item in store.get_embeddings("U002", "fake-v1")] == ["DB"]
    assert store.connection.execute(
        "SELECT COUNT(*) FROM decision_embeddings WHERE user_id = ?",
        ("U001",),
    ).fetchone()[0] == 0


def test_password_hash_round_trip_overwrite_and_user_deletion(store):
    assert store.get_password_hash("U001") is None
    assert store.get_password_hash("unknown") is None

    store.set_password_hash("U001", "hash-one")
    assert store.get_password_hash("U001") == "hash-one"
    store.set_password_hash("U001", "hash-two")
    assert store.get_password_hash("U001") == "hash-two"
    store.delete_user("U001")
    assert store.get_password_hash("U001") is None


def test_old_users_table_is_migrated_idempotently(tmp_path):
    database = str(tmp_path / "old-users.db")
    connection = sqlite3.connect(database)
    connection.execute(
        "CREATE TABLE users (user_id TEXT PRIMARY KEY, created_at TEXT NOT NULL)"
    )
    connection.execute(
        "INSERT INTO users (user_id, created_at) VALUES (?, ?)",
        ("U001", "2026-12-01T10:00:00Z"),
    )
    connection.commit()
    connection.close()

    first = SQLiteStore(database)
    assert first.user_exists("U001")
    first.set_password_hash("U001", "migrated-hash")
    assert first.get_password_hash("U001") == "migrated-hash"
    first.close()

    second = SQLiteStore(database)
    assert second.user_exists("U001")
    assert second.get_password_hash("U001") == "migrated-hash"
    second.close()


def test_decision_embedding_validates_dimensions_and_uses_utc():
    embedding = make_embedding()
    assert embedding.created_at == datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="vector length"):
        DecisionEmbedding(
            **embedding.model_dump(exclude={"dim"}),
            dim=2,
        )
    with pytest.raises(ValueError, match="greater than zero"):
        DecisionEmbedding(
            **embedding.model_dump(exclude={"dim", "vector"}),
            dim=0,
            vector=[],
        )


def test_fake_embedder_is_deterministic_normalized_and_word_sensitive():
    embedder = FakeEmbedder(dim=64)
    texts = [
        "blue sky green grass",
        "blue sky above clouds",
        "quantum oven silent cactus",
    ]
    first = embedder.embed(texts)

    assert embedder.model_version == "fake-v1"
    assert embedder.dim == 64
    assert first == embedder.embed(texts)
    assert all(len(vector) == 64 for vector in first)
    assert math.isclose(math.sqrt(sum(value * value for value in first[0])), 1.0)
    assert math.isclose(math.sqrt(sum(value * value for value in embedder.embed([""])[0])), 0.0)

    def cosine(left, right):
        return sum(a * b for a, b in zip(left, right))

    assert cosine(first[0], first[1]) > cosine(first[0], first[2])


def test_build_embedding_text_strips_and_joins_context():
    assert build_embedding_text(" decision ", " paragraph ") == "decision\n\nparagraph"
    assert build_embedding_text(" decision ", None) == "decision"
    assert build_embedding_text(" decision ", "") == "decision"
    assert build_embedding_text(" decision ", " \t\n ") == "decision"
