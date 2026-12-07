"""Role interfaces used by the services layer (D1).

The real Elicitation, Advisor and Describer roles and the C3 ``find_relevant``
retrieval are built elsewhere. The services depend only on the small interfaces
below, so the real implementations plug in later through
``services.configure_services`` without touching the services themselves.

The default implementations are deterministic development stubs. They make no
model call and say so in their output.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from decision_mirror.app.schemas import AdviceResponse, RankedOption
from decision_mirror.common.models import DecisionRecord, TraitId
from decision_mirror.profiling.aggregation import TraitState


@dataclass(frozen=True)
class ElicitationTurn:
    text: str
    ready_to_consolidate: bool


class Elicitation(Protocol):
    def next_turn(
        self,
        session: DecisionRecord,
        messages: list[dict],
    ) -> ElicitationTurn:
        """Return the next question; ``messages`` ends with the user's message."""
        ...


class Advisor(Protocol):
    def advise(
        self,
        session: DecisionRecord,
        profile: dict[TraitId, TraitState],
        relevant: list[DecisionRecord],
    ) -> AdviceResponse: ...


class FindRelevant(Protocol):
    def __call__(
        self,
        user_id: str,
        query_text: str,
        k: int,
    ) -> list[DecisionRecord]:
        """Return up to ``k`` of this user's own past decisions."""
        ...


_STUB_QUESTIONS = (
    "What matters most to you in this decision?",
    "What worries you most about each option?",
    "How would you feel a year from now about each choice?",
)
_STUB_MESSAGES_BEFORE_READY = len(_STUB_QUESTIONS)


class StubElicitation:
    """Asks fixed questions and is ready after three user messages."""

    def next_turn(
        self,
        session: DecisionRecord,
        messages: list[dict],
    ) -> ElicitationTurn:
        answered = sum(1 for message in messages if message["role"] == "user")
        ready = answered >= _STUB_MESSAGES_BEFORE_READY
        index = min(answered, len(_STUB_QUESTIONS)) - 1
        text = _STUB_QUESTIONS[max(index, 0)]
        if ready:
            text = "Thanks. I have enough to summarise this decision."
        return ElicitationTurn(text=text, ready_to_consolidate=ready)


class StubAdvisor:
    """Ranks the options in the order given, with placeholder wording."""

    def advise(
        self,
        session: DecisionRecord,
        profile: dict[TraitId, TraitState],
        relevant: list[DecisionRecord],
    ) -> AdviceResponse:
        options = list(session.options or [])
        return AdviceResponse(
            pattern="Placeholder advice (stub advisor, no model call).",
            tension="Placeholder tension (stub advisor, no model call).",
            options=options,
            ranked_options=[
                RankedOption(
                    option=option,
                    rank=position,
                    justification="Placeholder ranking (stub advisor).",
                )
                for position, option in enumerate(options, start=1)
            ],
        )
