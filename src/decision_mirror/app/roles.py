"""Role interfaces used by the services layer (D1).

Elicitation (C4, Habiba) is real: ``ChatElicitation`` adapts
``advisory.elicitation.next_turn`` and ``consolidate`` to the interface below.

Retrieval (C3, Mohamed Ali) is real: ``RetrievalFinder`` binds
``retrieval.find_relevant`` to a store and an embedder, and its
``RelevantDecision`` type is used as is.

The Advisor (C5, Mohamed Ali) is real: ``ChatAdvisor`` adapts
``advisory.advisor.advise`` to the interface below. The service interface passes
the profile and the retrieved decisions but not the T06 states, so the adapter
computes them from the same user's sessions in the store, the way the approval
pipeline does. The default is still a deterministic development stub that makes
no model call and says so in its output; ``runtime.Runtime`` uses it only when
no chat client is configured. Roles plug in through
``services.configure_services``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from decision_mirror.advisory import advisor as advisor_role
from decision_mirror.advisory import describer as describer_role
from decision_mirror.advisory import ranker as ranker_role
from decision_mirror.advisory import elicitation as chat_elicitation
from decision_mirror.app.schemas import AdviceResponse, RankedOption
from decision_mirror.common.config import Settings
from decision_mirror.common.llm import ChatClient
from decision_mirror.profiling.aggregation import compute_profile
from decision_mirror.common.models import DecisionRecord, TraitId
from decision_mirror.profiling.aggregation import TraitState
from decision_mirror.profiling.self_consistency import compute_t06
from decision_mirror.retrieval.embedder import Embedder
from decision_mirror.retrieval.retrieval import (
    RelevantDecision,
    RetrievalStore,
    find_relevant,
)


@dataclass(frozen=True)
class ElicitationTurn:
    text: str
    ready_to_consolidate: bool


class Elicitation(Protocol):
    def next_turn(
        self, session: DecisionRecord, messages: list[dict]
    ) -> ElicitationTurn:
        """Return the next question; ``messages`` ends with the user's message."""
        ...

    def consolidate(self, session: DecisionRecord, messages: list[dict]) -> str:
        """Return one decision text built from the person's own words."""
        ...


class Advisor(Protocol):
    def advise(
        self,
        session: DecisionRecord,
        profile: dict[TraitId, TraitState],
        relevant: list[RelevantDecision],
    ) -> AdviceResponse: ...


class Ranker(Protocol):
    def rank(
        self,
        session: DecisionRecord,
        options: Sequence[str],
        payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Rank ``options`` against the evidence in ``payload``."""
        ...


class SessionLister(Protocol):
    def list_sessions(self, user_id: str) -> list[DecisionRecord]: ...


class Describer(Protocol):
    def describe(self, profile: Sequence[Any]) -> str:
        """Return a short neutral description of the supplied trait scores."""
        ...


class FindRelevant(Protocol):
    def __call__(
        self, user_id: str, context: str, k: int
    ) -> list[RelevantDecision]:
        """Return up to ``k`` of this user's own approved past decisions."""
        ...


class RetrievalFinder:
    """Real C3 ``find_relevant`` bound to a store and an embedder."""

    def __init__(
        self,
        store: RetrievalStore,
        embedder: Embedder,
        *,
        min_similarity: float | None = None,
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._min_similarity = min_similarity

    def __call__(
        self, user_id: str, context: str, k: int
    ) -> list[RelevantDecision]:
        return find_relevant(
            user_id,
            context,
            k,
            store=self._store,
            embedder=self._embedder,
            min_similarity=self._min_similarity,
        )


class ChatElicitation:
    """Real Elicitation role (C4) behind the services interface.

    Built per request around that request's store, like ``ChatAdvisor``: the
    questions may use what the person's own evidence already covers, and the
    decisions they made before (Stage 3, item 1).
    """

    def __init__(
        self,
        client: ChatClient,
        store: Any = None,
        find_relevant: Any = None,
        *,
        settings: Any = None,
        retries: int | None = None,
        prompt: Any = None,
    ) -> None:
        self._client = client
        self._store = store
        self._find_relevant = find_relevant
        self._settings = settings
        self._extra: dict[str, Any] = {}
        if retries is not None:
            self._extra["retries"] = retries
        if prompt is not None:
            self._extra["prompt"] = prompt
        # An explicit budget for tests or a deliberate shorter conversation.
        # Left as None, the role derives it from the chat: a round of questions
        # starts after the last reading (Stage 3, item 3).
        self.max_questions: int | None = None

    def _profile_summary(self, user_id: str) -> dict[str, Any] | None:
        """Coverage only: which areas have evidence, and how many decisions.

        No score leaves this function, so a summary cannot steer a question
        towards a value the person never gave.
        """
        if self._store is None or self._settings is None:
            return None
        reader = getattr(self._store, "list_user_observations", None)
        if reader is None:
            return None
        observations = reader(user_id)
        if not observations:
            return None
        profile = compute_profile(observations, self._settings)
        summary = {
            trait_id.value: {
                "status": state.status,
                "n_decision": state.n_decision,
            }
            for trait_id, state in profile.items()
        }
        return summary or None

    def _similar(self, user_id: str, session: DecisionRecord, messages: list[dict]) -> list[Any] | None:
        """The person's own earlier decisions that bear on this question.

        Only this user's approved decisions come back from the finder; the
        query is the context plus the answers so far, bounded.
        """
        if self._find_relevant is None:
            return None
        answers = " ".join(
            str(message.get("text") or "")
            for message in messages
            if message.get("role") == "user"
        )
        query = f"{session.context_paragraph or ''} {answers}".strip()
        if not query:
            return None
        found = self._find_relevant(user_id, query[:2000], 3)
        return list(found) if found else None

    def next_turn(
        self, session: DecisionRecord, messages: list[dict]
    ) -> ElicitationTurn:
        extra = dict(self._extra)
        if self.max_questions is not None:
            extra["max_questions"] = self.max_questions
        profile_summary = self._profile_summary(session.user_id)
        if profile_summary is not None:
            extra["profile_summary"] = profile_summary
        similar = self._similar(session.user_id, session, messages)
        if similar is not None:
            extra["similar_past_decisions"] = similar
        turn = chat_elicitation.next_turn(
            self._client,
            context_paragraph=session.context_paragraph or "",
            options=session.options or [],
            chat=messages,
            **extra,
        )
        if turn.ready:
            # The closing line is the model's own, written for this conversation.
            return ElicitationTurn(turn.reply or turn.question or "", True)
        return ElicitationTurn(turn.question or "", False)

    def consolidate(self, session: DecisionRecord, messages: list[dict]) -> str:
        """Write the decision text from the person's own words.

        The session's own option list is what the session keeps (Stage 3, item
        5). The model's `options` are checked to be verbatim from the person and
        then dropped: FR-06 asks for the decision text and the options, and the
        options the person opened the session with are the ones they chose, not
        a second list the model wrote.
        """
        result = chat_elicitation.consolidate(
            self._client,
            context_paragraph=session.context_paragraph or "",
            options=session.options or [],
            chat=messages,
            **self._extra,
        )
        return result.decision_text


class ChatAdvisor:
    """Real Advisor role (C5) behind the services interface.

    Built per request around that request's store, like ``RetrievalFinder``.
    The store is used only to read this session owner's own sessions for the T06
    states; ``advise`` itself gets no store and makes no query.
    """

    def __init__(
        self,
        client: ChatClient,
        store: SessionLister,
        *,
        settings: Settings | None = None,
        prompt: str | None = None,
        max_attempts: int | None = None,
    ) -> None:
        self._client = client
        self._store = store
        self._settings = settings or Settings()
        self._extra: dict[str, Any] = {}
        if prompt is not None:
            self._extra["prompt"] = prompt
        if max_attempts is not None:
            self._extra["max_attempts"] = max_attempts

    def advise(
        self,
        session: DecisionRecord,
        profile: dict[TraitId, TraitState],
        relevant: list[RelevantDecision],
    ) -> AdviceResponse:
        t06 = compute_t06(self._store.list_sessions(session.user_id), self._settings)
        # The person's own answers in this session: the reading quotes them.
        reader = getattr(self._store, "list_chat_messages", None)
        chat = reader(session.user_id, session.session_id) if reader else []
        # This user's own observations: the profile is computed from them, and
        # the tendencies take their supporting quotes from the same rows
        # (Stage 4A.1).
        observations_reader = getattr(self._store, "list_user_observations", None)
        observations = (
            observations_reader(session.user_id) if observations_reader else []
        )
        return advisor_role.advise(
            client=self._client,
            chat=chat,
            context=session.context_paragraph or session.decision_text,
            options=session.options or [],
            profile=profile,
            t06=t06,
            similar=relevant,
            observations=observations,
            settings=self._settings,
            **self._extra,
        )


class ChatRanker:
    """Real Ranker role (C7) behind the services interface."""

    def __init__(
        self,
        client: ChatClient,
        *,
        prompt: Any = None,
        max_attempts: int | None = None,
    ) -> None:
        self._client = client
        # Filled by rank() so the stored ranking records what produced it.
        self.prompt_version: str | None = None
        self.prompt_sha256: str | None = None
        self._extra: dict[str, Any] = {}
        if prompt is not None:
            self._extra["prompt"] = prompt
        if max_attempts is not None:
            self._extra["max_attempts"] = max_attempts

    def rank(
        self,
        session: DecisionRecord,
        options: Sequence[str],
        payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        ranking = ranker_role.rank(
            client=self._client,
            context=session.context_paragraph or session.decision_text,
            options=options,
            advice_payload=payload,
            **self._extra,
        )
        self.prompt_version = ranking.prompt_version
        self.prompt_sha256 = ranking.prompt_sha256
        return [dict(item) for item in ranking.ranked_options]


class StubRanker:
    """A ranker with no model: it returns no ranking at all."""

    def rank(
        self,
        session: DecisionRecord,
        options: Sequence[str],
        payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        return []


class ChatDescriber:
    """Real Describer role (C6) behind the services interface.

    Only the trait scores and confidences of T01 to T05 are passed on, and the
    role's own validator decides what is usable. The role makes at most one
    corrected retry; no further retry loop is added here.
    """

    def __init__(self, client: ChatClient, *, prompt: Any = None) -> None:
        self._client = client
        self._extra: dict[str, Any] = {}
        if prompt is not None:
            self._extra["prompt"] = prompt

    def describe(self, profile: Sequence[Any]) -> str:
        return describer_role.describe(
            self._client, profile, **self._extra
        ).text

    def describe_person(
        self, profile: Sequence[Any], evidence: Sequence[str] = ()
    ) -> str:
        """How this person decides, written from their traits and their words."""
        return describer_role.describe_person(
            self._client, profile, evidence, **self._extra
        ).text


_STUB_QUESTIONS = (
    "What matters most to you in this decision?",
    "What worries you most about each option?",
    "How would you feel a year from now about each choice?",
)


def _stub_closing_line(messages: list[dict]) -> str:
    """A closing line for the development stub, built from the last answer."""
    last = next(
        (m["text"] for m in reversed(messages) if m["role"] == "user"), ""
    )
    words = " ".join(str(last).split()[:10]).strip(" .,;:")
    if words:
        return (
            "That is enough for me. Give me a moment and I will write up what "
            f"you said about {words}."
        )
    return "That is enough for me. Give me a moment and I will put it together."


class StubElicitation:
    """Asks fixed questions and is ready after three user messages.

    The development stub has no model, so its closing line is built from the
    person's own last answer: it is never the same sentence twice.
    """

    def next_turn(
        self, session: DecisionRecord, messages: list[dict]
    ) -> ElicitationTurn:
        answered = sum(1 for message in messages if message["role"] == "user")
        if answered >= len(_STUB_QUESTIONS):
            return ElicitationTurn(_stub_closing_line(messages), True)
        return ElicitationTurn(_STUB_QUESTIONS[max(answered, 1) - 1], False)

    def consolidate(self, session: DecisionRecord, messages: list[dict]) -> str:
        own_words = [session.context_paragraph or ""]
        own_words += [m["text"] for m in messages if m["role"] == "user"]
        return " ".join(text.strip() for text in own_words if text.strip())


class StubAdvisor:
    """Ranks the options in the order given, with placeholder wording."""

    def advise(
        self,
        session: DecisionRecord,
        profile: dict[TraitId, TraitState],
        relevant: list[RelevantDecision],
    ) -> AdviceResponse:
        options = list(session.options or [])
        return AdviceResponse(
            pattern=(
                "Placeholder reading (stub advisor, no model call): the pattern "
                "in your own words would be described here."
            ),
            tension=(
                "Placeholder tension (stub advisor, no model call): where your "
                "profile and what you wrote pull apart would be named here."
            ),
            options=options,
            ranked_options=[],
        )
