"""4D item 7: a fact that only an earlier decision holds is introduced as such."""
from __future__ import annotations

import json

from decision_mirror.advisory.elicitation import (
    facts_only_in_earlier_decisions,
    next_turn,
)
from decision_mirror.common.llm import FakeChatClient

EARLIER = [{"date": "2026-01-04", "text": "Last time I had a two-week deadline and I froze."}]
CONTEXT = "I have two offers and my family depends on the money."
CHAT = [{"role": "user", "text": "The startup wants an answer soon."}]


def ask(question: str) -> str:
    return json.dumps({"action": "ask", "question": question})


def test_a_number_only_an_earlier_decision_holds_is_reported():
    stray = facts_only_in_earlier_decisions(
        "How does the two-week deadline feel this time?",
        context_paragraph=CONTEXT,
        chat=CHAT,
        similar_past_decisions=EARLIER,
    )

    assert stray == ["two-week"]


def test_saying_where_it_comes_from_makes_it_fine():
    stray = facts_only_in_earlier_decisions(
        "In an earlier decision you mentioned a two-week deadline; how is this different?",
        context_paragraph=CONTEXT,
        chat=CHAT,
        similar_past_decisions=EARLIER,
    )

    assert stray == []


def test_a_number_the_person_said_here_is_never_reported():
    stray = facts_only_in_earlier_decisions(
        "How does the two offers sit with your family?",
        context_paragraph=CONTEXT,
        chat=CHAT,
        similar_past_decisions=EARLIER,
    )

    assert stray == []


def test_a_question_with_no_past_decisions_is_never_reported():
    assert (
        facts_only_in_earlier_decisions(
            "How does the two-week deadline feel?",
            context_paragraph=CONTEXT,
            chat=CHAT,
            similar_past_decisions=[],
        )
        == []
    )


def test_the_question_still_reaches_the_person_and_the_log_names_the_fact(caplog):
    client = FakeChatClient([ask("How does the two-week deadline feel this time?")])

    with caplog.at_level("WARNING", logger="decision_mirror.advisory.elicitation"):
        turn = next_turn(
            client,
            context_paragraph=CONTEXT,
            options=[],
            chat=CHAT,
            similar_past_decisions=EARLIER,
        )

    assert turn.question == "How does the two-week deadline feel this time?"
    assert any("only an earlier decision" in record.getMessage() for record in caplog.records)
