"""Runtime wiring for the API: real collaborators from the environment.

The services take their collaborators through ``services.configure_services``.
SQLite connections are bound to a thread, so everything that holds a store is
built per request from the current thread's store (``Runtime.apply``). The
clients, the embedder and the prompt are built once.

Tests and the Gate 2 scenario pass their own ``Runtime`` with fakes; nothing in
this module makes a network call when it is constructed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from dotenv import load_dotenv

from decision_mirror.app import services
from decision_mirror.app.roles import (
    Advisor,
    ChatAdvisor,
    ChatDescriber,
    ChatElicitation,
    ChatRanker,
    Describer,
    RetrievalFinder,
    StubAdvisor,
    StubRanker,
)
from decision_mirror.common.config import Settings
from decision_mirror.common.llm import DEFAULT_MODEL, ChatClient
from decision_mirror.common.llm_retry import (
    RetryingChatClient,
    RetryingExtractionClient,
    retry_policy_from_env,
)
from decision_mirror.retrieval.embedder import Embedder
from decision_mirror.sessions.approval import ApprovalPipeline

# v2.2 is v2.0 with the T04 minimum-evidence rule widened. The published Task 4
# metrics were measured on v2.0; v2.2 has no run of its own yet.
DEFAULT_EXTRACTION_PROMPT = "v2.2"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Runtime:
    """Everything the services need besides the per-request store."""

    extraction_client: Any | None = None
    chat_client: ChatClient | None = None
    # One client per role, so the gateway can order providers per role.
    # Missing entries fall back to chat_client.
    chat_clients: dict[str, ChatClient] | None = None
    embedder: Embedder | None = None
    prompt: str = ""
    prompt_version: str = ""
    prompt_sha256: str = ""
    model_version: str = DEFAULT_MODEL
    settings: Settings | None = None
    clock: Callable[[], datetime] = _utc_now
    advisor: Advisor | None = None  # None: ChatAdvisor if chat_client is set, else the stub
    describer: Describer | None = None  # None: no description; GET /profile keeps the fallback text
    min_similarity: float | None = None

    def client_for(self, role: str) -> ChatClient | None:
        """The client for one role, or the shared one."""
        if self.chat_clients and role in self.chat_clients:
            return self.chat_clients[role]
        return self.chat_client

    def service_context(self, store: Any):
        """A ServiceContext for one request: its store, its collaborators.

        Nothing is written to a module global, so two requests in flight at the
        same time keep their own store, clock and clients.
        """
        from decision_mirror.app.context import ServiceContext

        settings = self.settings or Settings()
        pipeline = None
        if (
            self.extraction_client is not None
            and self.embedder is not None
            and self.prompt
        ):
            pipeline = ApprovalPipeline(
                store=store,
                client=self.extraction_client,
                prompt=self.prompt,
                prompt_version=self.prompt_version,
                prompt_sha256=self.prompt_sha256,
                model_version=self.model_version,
                embedder=self.embedder,
                settings=settings,
                clock=self.clock,
            )
        return ServiceContext(
            store=store,
            approval_pipeline=pipeline,
            elicitation=(
                ChatElicitation(
                    self.client_for("elicitation"),
                    store,
                    (
                        RetrievalFinder(
                            store, self.embedder, min_similarity=self.min_similarity
                        )
                        if self.embedder is not None
                        else None
                    ),
                    settings=settings,
                )
                if self.client_for("elicitation") is not None
                else None
            ),
            advisor=self.advisor
            or (
                ChatAdvisor(self.client_for("advisor"), store, settings=settings)
                if self.client_for("advisor") is not None
                else StubAdvisor()
            ),
            ranker=(
                ChatRanker(self.client_for("ranker"))
                if self.client_for("ranker") is not None
                else StubRanker()
            ),
            describer=self.describer,
            find_relevant=(
                RetrievalFinder(
                    store, self.embedder, min_similarity=self.min_similarity
                )
                if self.embedder is not None
                else None
            ),
            clock=self.clock,
            settings=settings,
            model_version=self.model_version,
        )

    def apply(self, store: Any) -> None:
        """Configure the services for this request's store."""
        settings = self.settings or Settings()
        pipeline = None
        if (
            self.extraction_client is not None
            and self.embedder is not None
            and self.prompt
        ):
            pipeline = ApprovalPipeline(
                store=store,
                client=self.extraction_client,
                prompt=self.prompt,
                prompt_version=self.prompt_version,
                prompt_sha256=self.prompt_sha256,
                model_version=self.model_version,
                embedder=self.embedder,
                settings=settings,
                clock=self.clock,
            )
        services.configure_store(store)
        services.configure_services(
            approval_pipeline=pipeline,
            elicitation=(
                ChatElicitation(
                    self.client_for("elicitation"),
                    store,
                    (
                        RetrievalFinder(
                            store, self.embedder, min_similarity=self.min_similarity
                        )
                        if self.embedder is not None
                        else None
                    ),
                    settings=settings,
                )
                if self.client_for("elicitation") is not None
                else None
            ),
            advisor=self.advisor
            or (
                ChatAdvisor(self.client_for("advisor"), store, settings=settings)
                if self.client_for("advisor") is not None
                else StubAdvisor()
            ),
            ranker=(
                ChatRanker(self.client_for("ranker"))
                if self.client_for("ranker") is not None
                else StubRanker()
            ),
            describer=self.describer,
            find_relevant=(
                RetrievalFinder(
                    store, self.embedder, min_similarity=self.min_similarity
                )
                if self.embedder is not None
                else None
            ),
            clock=self.clock,
            settings=settings,
            model_version=self.model_version,
        )


def runtime_from_env() -> Runtime:
    """Build the real runtime from the model gateway's providers.

    The gateway is the only code that talks to a provider, and it reads which
    providers are configured. With no provider configured the model roles are
    off: chat and advice use the development stubs and approval answers 503
    "not configured" instead of failing at import or startup.
    """
    load_dotenv()
    from decision_mirror.common.gateway import provider_configs
    from decision_mirror.retrieval.embedder import SentenceTransformerEmbedder

    embedder = SentenceTransformerEmbedder()  # loads the model on first use
    if not provider_configs():
        return Runtime(embedder=embedder)

    from decision_mirror.common.llm import GatewayChatClient
    from decision_mirror.extraction.llm_client import GatewayExtractionClient
    from decision_mirror.extraction.prompt_loader import load_prompt

    version = os.getenv("DM_EXTRACTION_PROMPT", DEFAULT_EXTRACTION_PROMPT)
    prompt, sha256 = load_prompt(version)
    # D5: every model call is retried with backoff on a rate limit, a timeout
    # or a transient server error, and fails cleanly when the retries run out.
    policy = retry_policy_from_env()
    # Every chat role answers in JSON (Elicitation, Advisor, Describer), so the
    # client asks the provider for a JSON object on every call. Groq documents
    # response_format={"type": "json_object"} for the OpenAI-compatible chat
    # completions endpoint, and openai/gpt-oss-120b is served there; the
    # tolerant reader in common/json_reply.py still guards the reply, so a
    # provider that ignores or rejects the mode cannot break a role.
    role_clients = {
        role: RetryingChatClient(
            GatewayChatClient(role=role), policy=policy
        )
        for role in ("elicitation", "advisor", "ranker", "describer")
    }
    chat_client = role_clients["advisor"]
    return Runtime(
        chat_clients=role_clients,
        extraction_client=RetryingExtractionClient(
            GatewayExtractionClient(), policy=policy
        ),
        chat_client=chat_client,
        embedder=embedder,
        prompt=prompt,
        prompt_version=version,
        prompt_sha256=sha256,
        model_version=chat_client.model,
        # The Describer gets one attempt per call, without the retry wrapper: a
        # dashboard load must not be able to spend the whole retry budget, and
        # get_profile already answers with the fallback when the call fails.
        describer=ChatDescriber(GatewayChatClient(role="describer")),
    )
