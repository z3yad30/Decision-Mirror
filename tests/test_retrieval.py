"""Tests for ensure_embeddings and find_relevant (C3).

These use FakeEmbedder (word-hash vectors), so they check the retrieval logic:
who may appear, ordering, thresholds, malformed data and idempotence. They say
nothing about the quality of the real embedding model.
"""
import hashlib
import inspect
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy
import pytest

from decision_mirror.common.models import (
    DecisionEmbedding,
    ExtractionResult,
    ExtractionTrait,
    ExtractionValidation,
)
from decision_mirror.retrieval import retrieval
from decision_mirror.retrieval.embedder import (
    Embedder,
    FakeEmbedder,
    build_embedding_text,
)
from decision_mirror.retrieval.retrieval import (
    MIN_SIMILARITY,
    RelevantDecision,
    ensure_embeddings,
    find_relevant,
)
from decision_mirror.storage.sqlite_store import SQLiteStore

FIXTURE = Path(__file__).parent / "fixtures" / "retrieval_labels.json"


class CountingEmbedder(FakeEmbedder):
    def __init__(self, dim=64, version="fake-v1"):
        super().__init__(dim)
        self._version = version
        self.calls = []

    @property
    def model_version(self):
        return self._version

    def embed(self, texts):
        self.calls.append(list(texts))
        return super().embed(texts)


@pytest.fixture
def store():
    instance = SQLiteStore(":memory:")
    instance.create_user("U001", "2026-12-01T10:00:00Z")
    instance.create_user("U002", "2026-12-01T11:00:00Z")
    yield instance
    instance.close()


_CREATE_SESSION_PARAMS = set(inspect.signature(SQLiteStore.create_session).parameters)


def add_session(
    store,
    decision_id,
    text,
    paragraph=None,
    user_id="U001",
    status="approved",
    day=10,
):
    kwargs = dict(
        user_id=user_id,
        decision_id=decision_id,
        session_id="S-" + decision_id,
        decision_text=text,
        decision_date=f"2026-11-{day:02d}T10:00:00Z",
        approval_date="2026-11-25T10:00:00Z" if status == "approved" else None,
        status=status,
        synthetic=False,
        context_paragraph=paragraph,
    )
    # The storage signature changed once (advisor_top_choice_approved -> advisor_top_choice
    # plus retry_flag), so pass whichever names this version of the store accepts.
    for name, value in (
        ("advisor_top_choice", None),
        ("advisor_top_choice_approved", None),
        ("retry_flag", False),
    ):
        if name in _CREATE_SESSION_PARAMS:
            kwargs[name] = value
    store.create_session(**kwargs)


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run(store, context, k=5, embedder=None, **kwargs):
    return find_relevant(
        "U001", context, k, store=store, embedder=embedder or CountingEmbedder(), **kwargs
    )


def ids(results):
    return [item.decision_id for item in results]


# ---------------------------------------------------------------- configuration

def test_min_similarity_is_the_single_tuned_constant():
    # Tuned in docs/tasks/task-6-roles/retrieval_threshold.md; change both together.
    assert MIN_SIMILARITY == 0.45


def test_default_threshold_is_the_constant_and_can_be_overridden(store, monkeypatch):
    add_session(store, "D001", "leave my job to freelance")
    # An unrelated query scores 0.0 with FakeEmbedder.
    assert run(store, "zebra giraffe") == []
    assert ids(run(store, "zebra giraffe", min_similarity=0.0)) == ["D001"]
    monkeypatch.setattr(retrieval, "MIN_SIMILARITY", 0.0)
    assert ids(run(store, "zebra giraffe")) == ["D001"]


@pytest.mark.parametrize("bad", [-1.5, 1.5])
def test_threshold_out_of_range_is_rejected(store, bad):
    with pytest.raises(ValueError):
        run(store, "anything", min_similarity=bad)


# ---------------------------------------------------------------- who may appear

def test_pending_and_rejected_decisions_never_appear(store):
    add_session(store, "D001", "move to another city", status="approved")
    add_session(store, "D002", "move to another city", status="pending")
    add_session(store, "D003", "move to another city", status="rejected")
    assert ids(run(store, "move to another city")) == ["D001"]


def test_other_users_decisions_never_appear_even_with_identical_text(store):
    add_session(store, "D001", "move to another city", user_id="U001")
    add_session(store, "D002", "move to another city", user_id="U002")
    assert ids(run(store, "move to another city")) == ["D001"]
    other = find_relevant(
        "U002", "move to another city", 5, store=store, embedder=CountingEmbedder()
    )
    assert ids(other) == ["D002"]


def test_a_decision_rejected_after_embedding_stops_appearing(store):
    add_session(store, "D001", "move to another city")
    assert ids(run(store, "move to another city")) == ["D001"]
    store.update_session_status("U001", "D001", "rejected", None)
    assert run(store, "move to another city") == []


# ---------------------------------------------------------------- ranking and k

def test_results_are_ordered_by_descending_similarity(store):
    add_session(store, "D001", "buy a used car", "payment too high")
    add_session(store, "D002", "leave my job to freelance", "bank promotion stuck reports")
    add_session(store, "D003", "leave my job", "bored")
    results = run(store, "should I leave my job to freelance", min_similarity=0.0)
    similarities = [item.similarity for item in results]
    assert similarities == sorted(similarities, reverse=True)
    assert ids(results)[0] == "D002"
    assert ids(results)[-1] == "D001"


def test_ties_are_broken_deterministically_by_date_then_id(store):
    add_session(store, "D002", "same words here", day=12)
    add_session(store, "D001", "same words here", day=15)
    add_session(store, "D003", "same words here", day=12)
    assert ids(run(store, "same words here")) == ["D002", "D003", "D001"]


def test_k_is_respected(store):
    for index in range(1, 6):
        add_session(store, f"D00{index}", "shared words here", day=10 + index)
    assert len(run(store, "shared words here", k=3)) == 3
    assert len(run(store, "shared words here", k=50)) == 5


@pytest.mark.parametrize("bad_k", [0, -1, 2.5, "3", None, True])
def test_invalid_k_is_rejected(store, bad_k):
    with pytest.raises(ValueError):
        run(store, "anything", k=bad_k)


def test_no_duplicate_results(store):
    add_session(store, "D001", "move to another city")
    results = run(store, "move to another city", min_similarity=0.0, k=10)
    assert len(ids(results)) == len(set(ids(results)))


# ---------------------------------------------------------------- scores

def test_similarity_matches_a_manual_cosine_computation(store):
    text, paragraph = "leave my job to freelance", "bank promotion stuck"
    add_session(store, "D001", text, paragraph)
    embedder = CountingEmbedder()
    query = "thinking about freelance work after my job"
    expected = float(
        numpy.dot(
            embedder.embed([build_embedding_text(query, None)])[0],
            embedder.embed([build_embedding_text(text, paragraph)])[0],
        )
    )
    result = run(store, query, embedder=embedder, min_similarity=0.0)[0]
    assert result.similarity == pytest.approx(expected, abs=1e-9)
    assert 0.0 < result.similarity < 1.0


def test_identical_text_scores_one(store):
    add_session(store, "D001", "move to another city", "family is here")
    result = run(store, "move to another city\n\nfamily is here")[0]
    assert result.similarity == pytest.approx(1.0, abs=1e-9)


def test_unrelated_text_scores_zero_with_the_fake_embedder(store):
    add_session(store, "D001", "move to another city")
    assert run(store, "zebra giraffe", min_similarity=0.0)[0].similarity == 0.0


def test_scores_are_correct_for_vectors_that_are_not_normalized(store):
    """Cosine is computed from the stored vector itself, not assumed unit length."""
    add_session(store, "D001", "move to another city")
    embedder = CountingEmbedder()
    ensure_embeddings("U001", store=store, embedder=embedder)
    stored = store.get_embeddings("U001", embedder.model_version)[0]
    scaled = stored.model_copy(update={"vector": [value * 7.0 for value in stored.vector]})
    store.save_embedding(scaled)
    result = run(store, "move to another city", embedder=embedder)[0]
    assert result.similarity == pytest.approx(1.0, abs=1e-6)


# ---------------------------------------------------------------- empty and bad queries

@pytest.mark.parametrize("empty", ["", "   ", "\n\t "])
def test_empty_query_returns_empty_list_without_embedding(store, empty):
    add_session(store, "D001", "move to another city")
    embedder = CountingEmbedder()
    assert run(store, empty, embedder=embedder) == []
    assert embedder.calls == []


def test_none_query_returns_empty_list(store):
    assert run(store, None) == []


def test_non_string_query_is_rejected(store):
    with pytest.raises(TypeError):
        run(store, 123)


def test_user_with_no_decisions_gets_an_empty_list(store):
    assert run(store, "anything at all") == []


def test_context_unrelated_to_everything_returns_empty_list(store):
    add_session(store, "D001", "move to another city", "family is here")
    add_session(store, "D002", "buy a used car", "payment too high")
    assert run(store, "zebra giraffe okapi") == []


# ---------------------------------------------------------------- result schema

def test_result_has_id_date_text_traits_and_similarity(store):
    add_session(store, "D001", "move to another city", "family is here", day=14)
    # Saving an extraction result stores its observations (T06 has a null score).
    store.save_extraction_result("U001", "D001", _extraction("D001"))
    [result] = run(store, "move to another city")
    assert isinstance(result, RelevantDecision)
    assert result.decision_id == "D001"
    assert result.text == "move to another city"
    assert result.date == datetime(2026, 11, 14, 10, 0, tzinfo=timezone.utc)
    assert 0.0 < result.similarity <= 1.0
    assert [(t.trait_id, t.score, t.confidence) for t in result.traits] == [
        ("T01", 0.7, 0.9),
        ("T02", 0.7, 0.9),
        ("T03", 0.7, 0.9),
        ("T04", 0.7, 0.9),
        ("T05", 0.7, 0.9),
    ]  # the null-score T06 is not returned


def test_decision_without_observations_has_no_traits(store):
    add_session(store, "D001", "move to another city")
    assert run(store, "move to another city")[0].traits == ()


def _extraction(decision_id):
    names = {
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
            score=None if trait_id == "T06" else 0.7,
            confidence=0.0 if trait_id == "T06" else 0.9,
            evidence=[] if trait_id == "T06" else ["Evidence"],
            situational_factor=None,
            context_notes="Notes.",
        )
        for trait_id, name in names.items()
    ]
    return ExtractionResult(
        decision_id=decision_id,
        extraction_status="success",
        traits=traits,
        model_version="model-1",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        error=None,
        validation=ExtractionValidation(schema_valid=True, semantic_valid=True, warnings=[]),
    )


# ---------------------------------------------------------------- ensure_embeddings

def test_ensure_embeddings_fills_missing_vectors(store):
    add_session(store, "D001", "move to another city", "family is here")
    add_session(store, "D002", "buy a used car")
    add_session(store, "D003", "pending one", status="pending")
    embedder = CountingEmbedder()
    assert ensure_embeddings("U001", store=store, embedder=embedder) == 2
    stored = {e.decision_id: e for e in store.get_embeddings("U001", "fake-v1")}
    assert set(stored) == {"D001", "D002"}
    assert stored["D001"].dim == 64
    assert stored["D001"].source_text_sha256 == sha("move to another city\n\nfamily is here")
    assert stored["D002"].source_text_sha256 == sha("buy a used car")
    assert len(embedder.calls) == 1 and len(embedder.calls[0]) == 2  # one batch


def test_ensure_embeddings_is_idempotent(store):
    add_session(store, "D001", "move to another city")
    embedder = CountingEmbedder()
    assert ensure_embeddings("U001", store=store, embedder=embedder) == 1
    assert ensure_embeddings("U001", store=store, embedder=embedder) == 0
    assert ensure_embeddings("U001", store=store, embedder=embedder) == 0
    assert len(embedder.calls) == 1
    assert len(store.get_embeddings("U001", "fake-v1")) == 1


def test_valid_existing_vectors_are_preserved(store):
    add_session(store, "D001", "move to another city")
    add_session(store, "D002", "buy a used car")
    embedder = CountingEmbedder()
    text = "move to another city"
    original = DecisionEmbedding(
        decision_id="D001",
        user_id="U001",
        model_version="fake-v1",
        dim=64,
        vector=embedder.embed([text])[0],
        source_text_sha256=sha(text),
        created_at=datetime(2026, 11, 26, 8, 0, tzinfo=timezone.utc),
    )
    store.save_embedding(original)
    embedder.calls.clear()
    assert ensure_embeddings("U001", store=store, embedder=embedder) == 1
    assert embedder.calls == [["buy a used car"]]  # only the missing one
    kept = {e.decision_id: e for e in store.get_embeddings("U001", "fake-v1")}["D001"]
    assert kept.created_at == original.created_at
    assert kept.vector == pytest.approx(original.vector)


def test_stale_vector_with_a_different_text_hash_is_refreshed(store):
    add_session(store, "D001", "move to another city")
    embedder = CountingEmbedder()
    store.save_embedding(
        DecisionEmbedding(
            decision_id="D001",
            user_id="U001",
            model_version="fake-v1",
            dim=64,
            vector=embedder.embed(["something else entirely"])[0],
            source_text_sha256=sha("something else entirely"),
            created_at=datetime(2026, 11, 26, tzinfo=timezone.utc),
        )
    )
    assert ensure_embeddings("U001", store=store, embedder=embedder) == 1
    [fresh] = store.get_embeddings("U001", "fake-v1")
    assert fresh.source_text_sha256 == sha("move to another city")
    assert ensure_embeddings("U001", store=store, embedder=embedder) == 0


def test_vector_of_the_wrong_size_is_replaced(store):
    add_session(store, "D001", "move to another city")
    store.save_embedding(
        DecisionEmbedding(
            decision_id="D001",
            user_id="U001",
            model_version="fake-v1",
            dim=3,
            vector=[0.1, 0.2, 0.3],
            source_text_sha256=sha("move to another city"),
            created_at=datetime(2026, 11, 26, tzinfo=timezone.utc),
        )
    )
    assert ensure_embeddings("U001", store=store, embedder=CountingEmbedder()) == 1
    assert store.get_embeddings("U001", "fake-v1")[0].dim == 64


def test_changing_the_model_adds_new_rows_and_keeps_old_ones(store):
    add_session(store, "D001", "move to another city")
    ensure_embeddings("U001", store=store, embedder=CountingEmbedder(version="model-a"))
    assert ensure_embeddings(
        "U001", store=store, embedder=CountingEmbedder(version="model-b")
    ) == 1
    assert len(store.get_embeddings("U001", "model-a")) == 1
    assert len(store.get_embeddings("U001", "model-b")) == 1


def test_empty_decision_text_is_skipped_safely(store):
    add_session(store, "D001", "move to another city")
    add_session(store, "D002", "", None)  # nothing to embed
    add_session(store, "D003", "   ", "   ")  # whitespace only
    embedder = CountingEmbedder()
    assert ensure_embeddings("U001", store=store, embedder=embedder) == 1
    assert {e.decision_id for e in store.get_embeddings("U001", "fake-v1")} == {"D001"}
    assert ensure_embeddings("U001", store=store, embedder=embedder) == 0  # still idempotent
    assert ids(run(store, "move to another city", embedder=embedder)) == ["D001"]


def test_existing_decision_data_is_preserved(store):
    add_session(store, "D001", "move to another city", "family is here")
    before = store.get_session("U001", "D001")
    ensure_embeddings("U001", store=store, embedder=CountingEmbedder())
    assert store.get_session("U001", "D001") == before


def test_embedder_failure_propagates_and_saves_nothing(store):
    add_session(store, "D001", "move to another city")

    class Broken(CountingEmbedder):
        def embed(self, texts):
            raise RuntimeError("model unavailable")

    with pytest.raises(RuntimeError, match="model unavailable"):
        ensure_embeddings("U001", store=store, embedder=Broken())
    assert store.get_embeddings("U001", "fake-v1") == []
    # Healing: a later call with a working embedder fills the gap.
    assert ensure_embeddings("U001", store=store, embedder=CountingEmbedder()) == 1


def test_embedder_returning_the_wrong_size_is_an_error_and_saves_nothing(store):
    add_session(store, "D001", "move to another city")

    class WrongSize(CountingEmbedder):
        def embed(self, texts):
            return [[0.1, 0.2] for _ in texts]

    with pytest.raises(ValueError, match="unusable vector"):
        ensure_embeddings("U001", store=store, embedder=WrongSize())
    assert store.get_embeddings("U001", "fake-v1") == []


def test_find_relevant_fills_gaps_first(store):
    add_session(store, "D001", "move to another city")
    embedder = CountingEmbedder()
    assert store.get_embeddings("U001", "fake-v1") == []
    assert ids(run(store, "move to another city", embedder=embedder)) == ["D001"]
    assert len(store.get_embeddings("U001", "fake-v1")) == 1


# ---------------------------------------------------------------- malformed stored data

def test_malformed_stored_vectors_are_skipped_not_fatal(store, monkeypatch):
    add_session(store, "D001", "move to another city")
    add_session(store, "D002", "move to another city")
    add_session(store, "D003", "move to another city")
    embedder = CountingEmbedder()
    ensure_embeddings("U001", store=store, embedder=embedder)
    good = {e.decision_id: e for e in store.get_embeddings("U001", "fake-v1")}

    bad_zero = good["D002"].model_copy(update={"vector": [0.0] * 64})
    bad_nan = good["D003"].model_copy(update={"vector": [float("nan")] * 64})
    # ensure_embeddings would heal these, so serve them directly from storage.
    monkeypatch.setattr(retrieval, "ensure_embeddings", lambda *a, **k: 0)
    monkeypatch.setattr(
        store, "get_embeddings", lambda user_id, model_version: [good["D001"], bad_zero, bad_nan]
    )
    assert ids(run(store, "move to another city", embedder=embedder)) == ["D001"]


def test_wrong_size_stored_vector_is_skipped(store, monkeypatch):
    add_session(store, "D001", "move to another city")
    add_session(store, "D002", "move to another city")
    embedder = CountingEmbedder()
    ensure_embeddings("U001", store=store, embedder=embedder)
    good = {e.decision_id: e for e in store.get_embeddings("U001", "fake-v1")}
    short = good["D002"].model_copy(update={"dim": 3, "vector": [0.1, 0.2, 0.3]})
    monkeypatch.setattr(retrieval, "ensure_embeddings", lambda *a, **k: 0)
    monkeypatch.setattr(
        store, "get_embeddings", lambda user_id, model_version: [good["D001"], short]
    )
    assert ids(run(store, "move to another city", embedder=embedder)) == ["D001"]


def test_embedding_of_a_rejected_decision_served_by_storage_is_still_excluded(store, monkeypatch):
    add_session(store, "D001", "move to another city")
    add_session(store, "D002", "move to another city", status="rejected")
    embedder = CountingEmbedder()
    ensure_embeddings("U001", store=store, embedder=embedder)
    leaked = DecisionEmbedding(
        decision_id="D002",
        user_id="U001",
        model_version="fake-v1",
        dim=64,
        vector=embedder.embed(["move to another city"])[0],
        source_text_sha256=sha("move to another city"),
        created_at=datetime(2026, 11, 26, tzinfo=timezone.utc),
    )
    good = store.get_embeddings("U001", "fake-v1")
    monkeypatch.setattr(store, "get_embeddings", lambda u, m: good + [leaked])
    assert ids(run(store, "move to another city", embedder=embedder)) == ["D001"]


# ---------------------------------------------------------------- compatibility

@pytest.mark.skipif(
    not FIXTURE.exists(), reason="Day 1 fixture (retrieval_labels.json) is not in this branch"
)
def test_day1_test_set_loads_into_the_real_storage_and_ranks_cleanly(store):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for index, decision in enumerate(data["decisions"], start=1):
        add_session(
            store,
            decision["decision_id"],
            decision["decision_text"],
            decision["context_paragraph"] or None,
            day=min(index, 25),
        )
    embedder = CountingEmbedder(dim=128)
    assert ensure_embeddings("U001", store=store, embedder=embedder) == len(data["decisions"])
    known = {d["decision_id"] for d in data["decisions"]}
    for context in data["contexts"]:
        results = find_relevant(
            "U001", context["context"], 5, store=store, embedder=embedder, min_similarity=-1.0
        )
        assert len(results) == 5
        assert set(ids(results)) <= known
        similarities = [item.similarity for item in results]
        assert similarities == sorted(similarities, reverse=True)


def test_embedder_interface_is_satisfied_by_the_real_adapter_class():
    from decision_mirror.retrieval.embedder import SentenceTransformerEmbedder

    assert issubclass(SentenceTransformerEmbedder, Embedder)
