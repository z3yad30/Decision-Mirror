"""Stage 3, item 2: only real yes/no openers are refused."""
from __future__ import annotations

import pytest

from decision_mirror.advisory.elicitation import is_closed_question

CLOSED = [
    "Do you want to leave?",
    "Does the money worry you?",
    "Did you tell your manager?",
    "Is it worth it?",
    "Are you ready to decide?",
    "Was that the plan all along?",
    "Have you told anyone yet?",
    "Has the team noticed?",
    "Will you ask for the role?",
    "Would that be enough?",
    "Can you take the pay cut?",
    "Could you stay another year?",
    "Should you wait?",
    "May I ask about the timing?",
]

OPEN = [
    "What would change your mind?",
    "Why does the money worry you?",
    "How do you picture the first week?",
    "When did you start to feel this way?",
    "Where would you rather work?",
    "Who would notice if you left?",
    "Which option feels closer?",
    "Can you tell me what worries you most?",
    "Could you walk me through the week you imagine?",
    "Would you describe the team as it is now?",
    "Can you explain what the offer leaves out?",
    "Could you share what you have not said yet?",
    "Would you say more about the manager?",
    "Is there anything about what you want that we have not covered?",
    "Tell me about the part you keep coming back to?",
]


@pytest.mark.parametrize("question", CLOSED)
def test_a_yes_no_question_is_closed(question):
    assert is_closed_question(question)


@pytest.mark.parametrize("question", OPEN)
def test_an_open_question_is_not_closed(question):
    assert not is_closed_question(question)


def test_a_polite_opener_asking_for_an_account_is_open():
    """'Can you tell me ...' is an auxiliary, but it asks for an account."""
    assert not is_closed_question("Can you tell me about the team?")
    assert not is_closed_question("Could you describe the offer?")


def test_a_leading_quote_or_bracket_does_not_hide_a_closed_question():
    assert is_closed_question('"Do you want to leave?"')
    assert is_closed_question("(Is it worth it?)")
