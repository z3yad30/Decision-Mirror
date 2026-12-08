"""Retrieval by meaning (C3).

find_relevant returns the user's past approved decisions that are closest in
meaning to a new context. ensure_embeddings makes sure every approved decision
has an up-to-date vector first.

Both functions take the storage and the embedder as keyword arguments, the same
way sessions/approval.py receives its embedder: the real one in the app,
FakeEmbedder in tests.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

import numpy

from decision_mirror.common.models import (
    DecisionEmbedding,
    DecisionRecord,
    SessionStatus,
)
from decision_mirror.retrieval.embedder import Embedder, build_embedding_text

logger = logging.getLogger(__name__)

# Tuned on the Day 1 test set with paraphrase-multilingual-MiniLM-L12-v2: the
# lowest threshold in a 0.20-0.70 sweep that returns at most one wrong match
# (8 of 9 correct matches, 1 wrong). See docs/tasks/task-6-roles/retrieval_threshold.md.
# Re-tune it if the embedding model changes.
MIN_SIMILARITY = 0.45


class RetrievalStore(Protocol):
    def list_sessions(self, user_id: str) -> list[DecisionRecord]: ...

    def get_embeddings(
        self, user_id: str, model_version: str
    ) -> list[DecisionEmbedding]: ...

    def list_approved_without_embedding(
        self, user_id: str, model_version: str
    ) -> list[DecisionRecord]: ...

    def save_embedding(self, embedding: DecisionEmbedding) -> None: ...


@dataclass(frozen=True)
class RetrievedTrait:
    trait_id: str
    score: float | None
    confidence: float


@dataclass(frozen=True)
class RelevantDecision:
    decision_id: str
    date: datetime
    text: str
    traits: tuple[RetrievedTrait, ...]
    similarity: float


def _is_approved(session: DecisionRecord) -> bool:
    return session.status == SessionStatus.APPROVED


def _text_and_hash(session: DecisionRecord) -> tuple[str, str] | None:
    text = build_embedding_text(session.decision_text, session.context_paragraph)
    if not text:
        return None
    return text, hashlib.sha256(text.encode("utf-8")).hexdigest()


def _usable_vector(vector: list[float], dim: int) -> numpy.ndarray | None:
    """Return the vector as float64 when it is well formed, otherwise None."""
    if len(vector) != dim:
        return None
    array = numpy.asarray(vector, dtype=numpy.float64)
    if not numpy.isfinite(array).all() or not numpy.linalg.norm(array):
        return None
    return array


def ensure_embeddings(
    user_id: str,
    *,
    store: RetrievalStore,
    embedder: Embedder,
    now: datetime | None = None,
) -> int:
    """Embed every approved decision of the user that has no usable vector.

    A decision needs a vector when it has none for this model_version (the
    storage rule), or when its stored vector is stale: the source text hash
    differs, or the vector has the wrong size. Valid vectors are left alone, so
    a second call does nothing. Returns the number of vectors written.
    """
    model_version = embedder.model_version
    dim = embedder.dim
    sessions = {s.decision_id: s for s in store.list_sessions(user_id) if _is_approved(s)}

    candidates: list[DecisionRecord] = list(
        store.list_approved_without_embedding(user_id, model_version)
    )
    for stored in store.get_embeddings(user_id, model_version):
        session = sessions.get(stored.decision_id)
        if session is None:
            continue
        built = _text_and_hash(session)
        if built is None:
            continue
        if (
            stored.source_text_sha256 != built[1]
            or stored.dim != dim
            or _usable_vector(stored.vector, dim) is None
        ):
            candidates.append(session)

    work: list[tuple[DecisionRecord, str, str]] = []
    seen: set[str] = set()
    for session in candidates:
        if session.decision_id in seen:
            continue
        seen.add(session.decision_id)
        built = _text_and_hash(session)
        if built is None:
            logger.warning(
                "Skipping embedding for decision_id=%s: empty text", session.decision_id
            )
            continue
        work.append((session, built[0], built[1]))

    if not work:
        return 0

    vectors = embedder.embed([text for _, text, _ in work])
    if len(vectors) != len(work):
        raise ValueError(f"expected {len(work)} vectors, got {len(vectors)}")
    checked = []
    for (session, _, _), vector in zip(work, vectors):
        if _usable_vector(vector, dim) is None:
            raise ValueError(
                f"embedder returned an unusable vector for decision_id={session.decision_id}"
            )
        checked.append(vector)

    created_at = now or datetime.now(timezone.utc)
    for (session, _, digest), vector in zip(work, checked):
        store.save_embedding(
            DecisionEmbedding(
                decision_id=session.decision_id,
                user_id=user_id,
                model_version=model_version,
                dim=dim,
                vector=vector,
                source_text_sha256=digest,
                created_at=created_at,
            )
        )
    return len(work)


def find_relevant(
    user_id: str,
    context: str,
    k: int,
    *,
    store: RetrievalStore,
    embedder: Embedder,
    min_similarity: float | None = None,
) -> list[RelevantDecision]:
    """Return up to k approved decisions of the user closest in meaning to context.

    Results are ordered by cosine similarity, highest first. Anything under the
    minimum similarity is dropped (MIN_SIMILARITY unless min_similarity is given).
    An empty list is returned when nothing is close enough, or when the context
    is empty. Pending, rejected and other users' decisions never appear.
    """
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError("k must be an integer of at least 1")
    threshold = MIN_SIMILARITY if min_similarity is None else min_similarity
    if not -1.0 <= threshold <= 1.0:
        raise ValueError("min_similarity must be between -1 and 1")
    if context is None:
        return []
    if not isinstance(context, str):
        raise TypeError("context must be a string")
    query_text = build_embedding_text(context, None)
    if not query_text:
        return []

    ensure_embeddings(user_id, store=store, embedder=embedder)

    model_version = embedder.model_version
    dim = embedder.dim
    query = _usable_vector(embedder.embed([query_text])[0], dim)
    if query is None:
        raise ValueError("embedder returned an unusable vector for the context")
    query = query / numpy.linalg.norm(query)

    sessions = {s.decision_id: s for s in store.list_sessions(user_id) if _is_approved(s)}

    scored: dict[str, float] = {}
    for stored in store.get_embeddings(user_id, model_version):
        if stored.user_id != user_id or stored.model_version != model_version:
            continue
        if stored.decision_id not in sessions or stored.decision_id in scored:
            continue
        vector = _usable_vector(stored.vector, dim)
        if vector is None or stored.dim != dim:
            logger.warning(
                "Ignoring malformed embedding for decision_id=%s", stored.decision_id
            )
            continue
        similarity = float(numpy.dot(query, vector / numpy.linalg.norm(vector)))
        scored[stored.decision_id] = max(-1.0, min(1.0, similarity))

    ranked = sorted(
        (item for item in scored.items() if item[1] >= threshold),
        key=lambda item: (-item[1], sessions[item[0]].decision_date, item[0]),
    )[:k]

    results = []
    for decision_id, similarity in ranked:
        session = sessions[decision_id]
        results.append(
            RelevantDecision(
                decision_id=decision_id,
                date=session.decision_date,
                text=session.decision_text,
                traits=tuple(
                    RetrievedTrait(
                        trait_id=observation.trait_id.value,
                        score=observation.score,
                        confidence=observation.confidence,
                    )
                    for observation in session.observations
                    if observation.score is not None
                ),
                similarity=similarity,
            )
        )
    return results
