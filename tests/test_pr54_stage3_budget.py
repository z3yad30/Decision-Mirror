"""Stage 3, item 3: the question budget belongs to the round, not the session."""
from __future__ import annotations

import json

import pytest

from decision_mirror.advisory.constants import ADVICE_OPENING
from decision_mirror.advisory.elicitation import (
    MAX_QUESTIONS,
    ElicitationOutputError,
    next_turn,
    questions_in_round,
)
from decision_mirror.common.llm import FakeChatClient

ASK = json.dumps({"action": "ask", "question": "What would change if you stayed?"})
READING = f"{ADVICE_OPENING} You set out a choice.\n\nWhat is still open is the cost."


def _chat(*turns):
    """Turns are (role, text) pairs, the shape the store returns."""
    return [{"role": role, "text": text} for role, text in turns]


def test_questions_in_round_counts_only_questions():
    chat = _chat(
        ("user", "I want to leave."),
        ("system", "What worries you most?"),
        ("user", "The money."),
        ("system", "What would staying cost you?"),
    )
    assert questions_in_round(chat) == 2


def test_a_reading_starts_a_new_round():
    chat = _chat(
        ("user", "I want to leave."),
        *[("system", f"Question {index}?") for index in range(MAX_QUESTIONS)],
        ("system", READING),
        ("user", "I read it."),
        ("system", "What would change your mind?"),
    )
    assert questions_in_round(chat) == 1


def test_a_closing_line_is_not_a_question():
    chat = _chat(
        ("user", "I want to leave."),
        ("system", "That is enough to write the reading."),
    )
    assert questions_in_round(chat) == 0


def test_the_role_does_not_wrap_up_after_a_reading_resets_the_round():
    """Two readings: the second round gets its own budget."""
    chat = _chat(
        ("user", "First answer."),
        *[("system", f"First round question {index}?") for index in range(MAX_QUESTIONS)],
        ("system", READING),
        ("user", "Second answer."),
    )
    client = FakeChatClient([ASK])
    turn = next_turn(client, context_paragraph="I need to decide.", chat=chat)
    assert turn.question == "What would change if you stayed?"


def test_the_role_wraps_up_when_the_round_is_spent():
    chat = _chat(
        ("user", "First answer."),
        *[("system", f"Question {index}?") for index in range(MAX_QUESTIONS)],
        ("user", "Another answer."),
    )
    client = FakeChatClient([ASK, ASK])
    with pytest.raises(ElicitationOutputError) as error:
        next_turn(client, context_paragraph="I need to decide.", chat=chat)
    assert "wrap" in str(error.value).lower() or "ready" in str(error.value).lower()
