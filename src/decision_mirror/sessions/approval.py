from __future__ import annotations

import hashlib
import sqlite3
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Protocol

from decision_mirror.common.config import Settings
from decision_mirror.common.gateway import last_provider
from decision_mirror.storage.timeutil import canonical_timestamp
from decision_mirror.common.models import (
    DecisionEmbedding,
    DecisionRecord,
    ExtractionResult,
    SessionStatus,
    TraitId,
    TraitObservation,
)
from decision_mirror.extraction.llm_client import LLMClient
from decision_mirror.extraction.pipeline import build_result_envelope, run_item
from decision_mirror.extraction.validation import (
    classify_api_error,
    classify_response,
)
from decision_mirror.extraction.verbatim import enforce_verbatim_with_origin
from decision_mirror.profiling.aggregation import (
    TraitState,
    compute_profile,
)
from decision_mirror.profiling.self_consistency import (
    T06State,
    compute_t06,
)
from decision_mirror.retrieval.embedder import Embedder, build_embedding_text
from decision_mirror.sessions.state import apply_event

logger = logging.getLogger(__name__)


class ApprovalStore(Protocol):
    def get_session(
        self,
        user_id: str,
        decision_id: str,
    ) -> DecisionRecord | None: ...

    def update_session_status(
        self,
        user_id: str,
        decision_id: str,
        status: str,
        approval_date: str | None,
    ) -> None: ...

    def update_session_flags(
        self,
        user_id: str,
        decision_id: str,
        retry_flag: bool | None = None,
    ) -> None: ...

    def get_extraction_result(
        self,
        user_id: str,
        decision_id: str,
    ) -> ExtractionResult | None: ...

    def approve_session_if_pending(
        self,
        user_id: str,
        decision_id: str,
        approval_date: str,
    ) -> bool: ...

    def save_extraction_result(
        self,
        user_id: str,
        decision_id: str,
        result: ExtractionResult,
        provider: str | None = None,
        created_at: str | None = None,
    ) -> None: ...

    def save_embedding(self, embedding: DecisionEmbedding) -> None: ...

    def list_user_observations(
        self,
        user_id: str,
    ) -> list[TraitObservation]: ...

    def list_sessions(self, user_id: str) -> list[DecisionRecord]: ...


@dataclass(frozen=True)
class ApprovalOutcome:
    approved: bool
    extraction_ok: bool
    embedding_ok: bool
    retry_flag: bool
    profile: dict[TraitId, TraitState]
    t06: dict[TraitId, T06State]


class ApprovalPipeline:
    def __init__(
        self,
        *,
        store: ApprovalStore,
        client: LLMClient,
        prompt: str,
        prompt_version: str,
        prompt_sha256: str,
        model_version: str,
        embedder: Embedder,
        settings: Settings,
        clock: Callable[[], datetime],
    ) -> None:
        self.store = store
        self.client = client
        self.prompt = prompt
        self.prompt_version = prompt_version
        self.prompt_sha256 = prompt_sha256
        self.model_version = model_version
        self.embedder = embedder
        self.settings = settings
        self.clock = clock

    def approve(
        self,
        user_id: str,
        decision_id: str,
    ) -> ApprovalOutcome:
        session = self.store.get_session(user_id, decision_id)
        if session is None:
            raise ValueError(
                f"Decision {decision_id!r} does not belong to user {user_id!r}"
            )

        now = self.clock()
        if session.status != SessionStatus.APPROVED:
            approved_session = apply_event(session, "approve", now)
            # Compare-and-set: if another process approved it in the meantime,
            # this call did not win and simply carries on as an idempotent
            # approve of the row that is already approved.
            self.store.approve_session_if_pending(
                user_id,
                decision_id,
                canonical_timestamp(approved_session.approval_date),
            )

        session = self.store.get_session(user_id, decision_id)
        if session is None:
            raise RuntimeError(
                f"Approved decision {decision_id!r} could not be reloaded"
            )

        embedding_ok = self._save_embedding(session, now)

        extraction_result = self.store.get_extraction_result(
            user_id,
            decision_id,
        )
        if extraction_result is not None:
            extraction_ok = True
            if session.retry_flag:
                self.store.update_session_flags(
                    user_id,
                    decision_id,
                    retry_flag=False,
                )
        else:
            extraction_ok = self._extract(session, now)

        final_session = self.store.get_session(user_id, decision_id)
        if final_session is None:
            raise RuntimeError(
                f"Approved decision {decision_id!r} could not be reloaded"
            )

        profile = compute_profile(
            self.store.list_user_observations(user_id),
            self.settings,
        )
        t06 = compute_t06(
            self.store.list_sessions(user_id),
            self.settings,
        )
        return ApprovalOutcome(
            approved=final_session.status == SessionStatus.APPROVED,
            extraction_ok=extraction_ok,
            embedding_ok=embedding_ok,
            retry_flag=final_session.retry_flag,
            profile=profile,
            t06=t06,
        )

    def _save_embedding(
        self,
        session: DecisionRecord,
        created_at: datetime,
    ) -> bool:
        try:
            text = build_embedding_text(
                session.decision_text,
                session.context_paragraph,
            )
            vector = self.embedder.embed([text])[0]
            if len(vector) != self.embedder.dim:
                raise ValueError(
                    f"expected vector dimension {self.embedder.dim}, "
                    f"got {len(vector)}"
                )

            self.store.save_embedding(
                DecisionEmbedding(
                    decision_id=session.decision_id,
                    user_id=session.user_id,
                    model_version=self.embedder.model_version,
                    dim=self.embedder.dim,
                    vector=vector,
                    source_text_sha256=hashlib.sha256(
                        text.encode("utf-8")
                    ).hexdigest(),
                    created_at=created_at,
                )
            )
            return True
        except Exception as error:
            logger.warning(
                "Embedding failed for decision_id=%s exception_type=%s",
                session.decision_id,
                type(error).__name__,
            )
            return False

    def _extract(self, session: DecisionRecord, now: datetime) -> bool:
        payload = {
            "decision_id": session.decision_id,
            "user_id": session.user_id,
            "source_type": "decision_log",
            "decision_text": session.decision_text,
            "ontology_version": "v1.0",
        }
        raw_completion = {
            "model": self.model_version,
            "prompt_version": self.prompt_version,
            "prompt_sha256": self.prompt_sha256,
        }

        try:
            raw_completion = run_item(
                {
                    "item_id": session.decision_id,
                    "payload": payload,
                },
                self.client,
                self.prompt,
            )
        except Exception as error:
            outcome = classify_api_error(error)
        else:
            raw_completion.update(
                {
                    "model": self.model_version,
                    "prompt_version": self.prompt_version,
                    "prompt_sha256": self.prompt_sha256,
                }
            )
            outcome = classify_response(
                raw_completion["response_text"],
                payload,
            )

        envelope = build_result_envelope(
            raw_completion,
            payload,
            outcome,
        )
        if envelope["extraction_status"] == "error":
            self.store.update_session_flags(
                session.user_id,
                session.decision_id,
                retry_flag=True,
            )
            return False

        result = ExtractionResult.model_validate(envelope)
        # The evidence panel promises the person's own words, so a quote the
        # decision text does not contain never reaches the store.
        result = result.model_copy(
            update={
                "traits": enforce_verbatim_with_origin(
                    session.decision_text, result.traits or []
                )
            }
        )
        try:
            self.store.save_extraction_result(
                session.user_id,
                session.decision_id,
                result,
                provider=last_provider(),
                created_at=now.isoformat(),
            )
        except sqlite3.IntegrityError:
            # Another process stored this decision's extraction first. Its row
            # stands, ours is discarded, and no second set of observations is
            # written: the caller re-reads the stored one.
            logger.info(
                "extraction for decision_id=%s was stored by another process",
                session.decision_id,
            )
            return True
        self.store.update_session_flags(
            session.user_id,
            session.decision_id,
            retry_flag=False,
        )
        return True
