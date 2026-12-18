import hashlib
import logging
from datetime import datetime, timezone

import pytest

from decision_mirror.common.config import Settings
from decision_mirror.common.models import SessionStatus, TraitId
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.profiling.aggregation import compute_profile
from decision_mirror.retrieval.embedder import FakeEmbedder, build_embedding_text
from decision_mirror.sessions.approval import ApprovalPipeline
from decision_mirror.sessions.state import InvalidTransition
from decision_mirror.storage.sqlite_store import SQLiteStore

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
DECISION_TEXT = "I compared the offer with my current role and chose the new one."
CONTEXT = "The change would let me work with a smaller team."
MODEL_VERSION = "test-extraction-model"
PROMPT_VERSION = "2.0"
PROMPT_SHA256 = "a" * 64


@pytest.fixture
def store(tmp_path):
    instance = SQLiteStore(str(tmp_path / "approval.db"))
    instance.create_user("U001", "2026-12-01T10:00:00Z")
    instance.create_user("U002", "2026-12-01T11:00:00Z")
    yield instance
    instance.close()


def create_session(
    store,
    *,
    user_id="U001",
    decision_id="D001",
    session_id="S001",
    status="pending",
    decision_text=DECISION_TEXT,
):
    store.create_session(
        user_id=user_id,
        decision_id=decision_id,
        session_id=session_id,
        decision_text=decision_text,
        decision_date="2026-11-20T10:00:00Z",
        approval_date=(
            "2026-11-21T10:00:00Z" if status == "approved" else None
        ),
        status=status,
        retry_flag=False,
        synthetic=False,
        context_paragraph=CONTEXT,
    )


def make_pipeline(store, client=None, embedder=None):
    return ApprovalPipeline(
        store=store,
        client=client or MockClient(),
        prompt="Test extraction prompt.",
        prompt_version=PROMPT_VERSION,
        prompt_sha256=PROMPT_SHA256,
        model_version=MODEL_VERSION,
        embedder=embedder or FakeEmbedder(dim=8),
        settings=Settings(),
        clock=lambda: NOW,
    )


def test_pending_is_approved_and_rejected_has_no_side_effects(store):
    create_session(store)
    client = MockClient()

    outcome = make_pipeline(store, client=client).approve("U001", "D001")

    session = store.get_session("U001", "D001")
    assert session is not None
    assert session.status == SessionStatus.APPROVED
    assert session.decision_date.isoformat() == "2026-11-20T10:00:00+00:00"
    assert session.approval_date == NOW
    assert outcome.approved is True
    assert len(client.captured_requests) == 1
    assert len(store.get_embeddings("U001", "fake-v1")) == 1

    create_session(
        store,
        decision_id="D002",
        session_id="S002",
        status="rejected",
    )
    rejected_client = MockClient()
    with pytest.raises(InvalidTransition):
        make_pipeline(store, client=rejected_client).approve("U001", "D002")

    assert rejected_client.captured_requests == []
    assert store.get_embeddings("U001", "fake-v1")[0].decision_id == "D001"
    assert store.get_extraction_result("U001", "D002") is None
    assert store.list_user_observations("U001") == store.get_session(
        "U001", "D001"
    ).observations


def test_valid_extraction_saves_embedding_result_and_recomputed_profile(store):
    create_session(store)
    settings = Settings()
    empty_profile = compute_profile([], settings)
    client = MockClient()
    pipeline = make_pipeline(store, client=client)

    outcome = pipeline.approve(
        "U001",
        "D001",
    )

    embedding = store.get_embeddings("U001", "fake-v1")[0]
    expected_text = build_embedding_text(DECISION_TEXT, CONTEXT)
    assert len(embedding.vector) == 8
    assert embedding.dim == 8
    assert embedding.source_text_sha256 == hashlib.sha256(
        expected_text.encode("utf-8")
    ).hexdigest()

    result = store.get_extraction_result("U001", "D001")
    assert result is not None
    assert result.prompt_version == PROMPT_VERSION
    assert result.prompt_sha256 == PROMPT_SHA256
    assert result.model_version == MODEL_VERSION
    assert len(store.list_user_observations("U001")) == 6
    columns = {
        row["name"]
        for row in store.connection.execute("PRAGMA table_info(sessions)")
    }
    assert "advisor_top_choice" not in columns
    assert outcome.approved is True
    assert outcome.extraction_ok is True
    assert outcome.embedding_ok is True
    assert outcome.retry_flag is False
    assert outcome.profile != empty_profile
    assert outcome.profile[TraitId.T01].score == 0.5
    assert outcome.t06[TraitId.T01].usable_count == 1
    assert client.captured_requests == [
        {
            "decision_id": "D001",
            "source_type": "decision_log",
            "decision_text": DECISION_TEXT,
            "ontology_version": "v1.0",
        }
    ]


@pytest.mark.parametrize(
    "mode",
    ["malformed", "rate_limit", "server_error"],
)
def test_invalid_or_failed_extraction_sets_retry_without_saving_results(
    store,
    mode,
):
    create_session(store)
    client = MockClient(mode)

    outcome = make_pipeline(store, client=client).approve("U001", "D001")

    session = store.get_session("U001", "D001")
    assert session is not None
    assert session.status == SessionStatus.APPROVED
    assert session.retry_flag is True
    assert outcome.approved is True
    assert outcome.extraction_ok is False
    assert outcome.embedding_ok is True
    assert outcome.retry_flag is True
    assert len(client.captured_requests) == 1
    assert len(store.get_embeddings("U001", "fake-v1")) == 1
    assert store.get_extraction_result("U001", "D001") is None
    assert store.list_user_observations("U001") == []


def test_embedding_failure_is_logged_without_text_and_extraction_continues(
    store,
    caplog,
):
    private_text = "Private decision content must not enter logs."
    create_session(store, decision_text=private_text)

    class RaisingEmbedder(FakeEmbedder):
        def embed(self, texts):
            raise RuntimeError(private_text)

    client = MockClient()
    with caplog.at_level(logging.WARNING):
        outcome = make_pipeline(
            store,
            client=client,
            embedder=RaisingEmbedder(dim=8),
        ).approve("U001", "D001")

    assert outcome.approved is True
    assert outcome.embedding_ok is False
    assert outcome.extraction_ok is True
    assert store.get_embeddings("U001", "fake-v1") == []
    assert store.get_extraction_result("U001", "D001") is not None
    assert len(client.captured_requests) == 1
    assert "D001" in caplog.text
    assert "RuntimeError" in caplog.text
    assert private_text not in caplog.text


def test_wrong_embedding_dimension_is_ignored_and_extraction_continues(store):
    create_session(store)

    class WrongDimensionEmbedder(FakeEmbedder):
        def embed(self, texts):
            return [[0.0] * (self.dim - 1) for _ in texts]

    outcome = make_pipeline(
        store,
        embedder=WrongDimensionEmbedder(dim=8),
    ).approve("U001", "D001")

    assert outcome.embedding_ok is False
    assert outcome.extraction_ok is True
    assert store.get_embeddings("U001", "fake-v1") == []
    assert store.get_extraction_result("U001", "D001") is not None


def test_approving_twice_replaces_embedding_and_skips_extraction(store):
    create_session(store)
    client = MockClient()
    pipeline = make_pipeline(store, client=client)

    pipeline.approve("U001", "D001")
    initial_observations = store.list_user_observations("U001")
    second_outcome = pipeline.approve("U001", "D001")

    assert len(client.captured_requests) == 1
    assert len(store.get_embeddings("U001", "fake-v1")) == 1
    assert store.list_user_observations("U001") == initial_observations
    assert len(initial_observations) == 6
    assert second_outcome.extraction_ok is True
    assert second_outcome.embedding_ok is True


def test_retry_after_failure_saves_result_and_clears_flag(store):
    create_session(store)
    pipeline = make_pipeline(store, client=MockClient("malformed"))

    first_outcome = pipeline.approve("U001", "D001")
    assert first_outcome.retry_flag is True
    assert store.get_extraction_result("U001", "D001") is None

    retry_client = MockClient("valid")
    pipeline.client = retry_client
    retry_outcome = pipeline.approve("U001", "D001")

    assert retry_outcome.extraction_ok is True
    assert retry_outcome.retry_flag is False
    assert store.get_session("U001", "D001").retry_flag is False
    assert store.get_extraction_result("U001", "D001") is not None
    assert len(store.list_user_observations("U001")) == 6
    assert len(retry_client.captured_requests) == 1


def test_another_users_decision_is_rejected_without_writes(store):
    create_session(
        store,
        user_id="U002",
        decision_id="D002",
        session_id="S002",
    )
    client = MockClient()

    with pytest.raises(ValueError, match="does not belong"):
        make_pipeline(store, client=client).approve("U001", "D002")

    with pytest.raises(ValueError, match="does not belong"):
        make_pipeline(store, client=client).approve("U001", "UNKNOWN")

    assert client.captured_requests == []
    assert store.get_embeddings("U001", "fake-v1") == []
    assert store.get_embeddings("U002", "fake-v1") == []
    assert store.get_extraction_result("U002", "D002") is None
    assert store.list_user_observations("U002") == []
