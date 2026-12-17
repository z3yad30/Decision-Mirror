"""Elicitation v0.5: cover the options before closing, one ask per question.

The person's three options are the ones from the real session: a large company,
the startup, and asking the startup for a three-month trial. The two unrelated
scenarios check that the matching does not depend on those words.
"""
from __future__ import annotations

import json

import pytest

from decision_mirror.advisory.elicitation import (
    asks_about,
    joined_ask,
    next_turn,
    uncovered_options,
)
from decision_mirror.common.llm import FakeChatClient

THREE_OPTIONS = [
    "Take the large company offer",
    "Take the startup offer",
    "Ask the startup for a three-month trial",
]
CLOSING = "That is enough for me. Give me a moment and I will put it together."


def ask(question: str) -> str:
    return json.dumps({"action": "ask", "question": question})


def ready() -> str:
    return json.dumps({"action": "ready", "reply": CLOSING})


def round_with(*questions: str) -> list[dict]:
    chat: list[dict] = []
    for question in questions:
        chat.append({"role": "system", "text": question})
        chat.append({"role": "user", "text": "Something the person said."})
    return chat


# ----------------------------------------------------------- tolerant matching


def test_an_option_counts_as_asked_when_its_own_word_is_used():
    assert asks_about("What draws you to the startup?", "Take the startup offer")
    # With the real three options, "startup" appears in two of them and "offer"
    # in two, so no word separates them; the match then falls back to the
    # option's own words rather than blocking the close.
    assert asks_about(
        "What draws you to the startup?",
        "Take the startup offer",
        other_options=THREE_OPTIONS,
    )


def test_a_plural_or_possessive_still_counts():
    assert asks_about("What would the company's offer cost you?", "Take the large company offer")
    assert asks_about("How would the trials work?", "Ask the startup for a three-month trial")


def test_an_unrelated_question_does_not_count():
    assert not asks_about("Who else depends on this?", "Take the startup offer")


def test_an_option_with_nothing_distinctive_never_blocks_a_close():
    assert asks_about("Who else depends on this?", "Take it")


def test_the_uncovered_options_are_the_ones_no_question_names():
    questions = ["What draws you to the large company?", "Who depends on the money?"]

    assert uncovered_options(questions, THREE_OPTIONS) == [
        "Take the startup offer",
        "Ask the startup for a three-month trial",
    ]


@pytest.mark.parametrize(
    "question",
    [
        "What matters most to you, and how would your family react?",
        "How do you weigh the money, and what would the trial change?",
        "Who else is affected, and does the deadline change that?",
    ],
)
def test_a_joined_second_ask_is_recognised(question):
    assert joined_ask(question)


@pytest.mark.parametrize(
    "question",
    [
        "What matters most to you?",
        "How do you and your family talk about money?",
        "What would a three-month trial change?",
    ],
)
def test_a_single_ask_is_not_flagged(question):
    assert not joined_ask(question)


# ------------------------------------------------- the closing line is refused


def test_the_closing_line_is_refused_while_an_option_was_never_asked_about():
    chat = round_with("What draws you to the startup?", "Who depends on the money?")
    client = FakeChatClient([ready(), ask("What draws you to the large company offer?")])

    turn = next_turn(
        client, context_paragraph="Two offers.", options=THREE_OPTIONS, chat=chat
    )

    assert not turn.ready
    assert turn.question == "What draws you to the large company offer?"
    assert client.call_count == 2
    rejection = client.calls[1]["messages"][-1]["content"]
    assert "has not been asked about yet" in rejection


def test_the_closing_line_is_allowed_once_every_option_was_asked_about():
    chat = round_with(
        "What draws you to the large company offer?",
        "What draws you to the startup offer?",
        "What would the three-month trial need to include?",
    )
    client = FakeChatClient([ready()])

    turn = next_turn(
        client, context_paragraph="Two offers.", options=THREE_OPTIONS, chat=chat
    )

    assert turn.ready
    assert client.call_count == 1


def test_a_spent_budget_lets_the_closing_line_through(monkeypatch):
    from decision_mirror.advisory import elicitation

    monkeypatch.setattr(elicitation, "MAX_QUESTIONS", 2)
    chat = round_with("What draws you to the startup?", "Who depends on the money?")
    client = FakeChatClient([ready()])

    turn = next_turn(
        client,
        context_paragraph="Two offers.",
        options=THREE_OPTIONS,
        chat=chat,
        max_questions=2,
    )

    assert turn.ready


def test_a_second_close_with_options_untouched_is_kept_and_logged(caplog):
    chat = round_with("Who depends on the money?")
    client = FakeChatClient([ready(), ready()])

    with caplog.at_level("WARNING", logger="decision_mirror.advisory.elicitation"):
        turn = next_turn(
            client, context_paragraph="Two offers.", options=THREE_OPTIONS, chat=chat
        )

    assert turn.ready
    assert any("never asked about" in record.getMessage() for record in caplog.records)


# ------------------------------------------------------------ one ask per turn


def test_a_joined_ask_is_refused_once_then_the_question_is_used():
    joined = "What matters most to you, and how would your family react?"
    single = "What matters most to you?"
    client = FakeChatClient([ask(joined), ask(single)])

    turn = next_turn(
        client, context_paragraph="Two offers.", options=THREE_OPTIONS, chat=[]
    )

    assert turn.question == single
    assert client.call_count == 2
    assert "asks two things" in client.calls[1]["messages"][-1]["content"]


def test_a_joined_ask_that_repeats_is_still_used_with_a_warning(caplog):
    joined = "What matters most to you, and how would your family react?"
    client = FakeChatClient([ask(joined), ask(joined)])

    with caplog.at_level("WARNING", logger="decision_mirror.advisory.elicitation"):
        turn = next_turn(
            client, context_paragraph="Two offers.", options=THREE_OPTIONS, chat=[]
        )

    assert turn.question == joined
    assert any("asked two things" in record.getMessage() for record in caplog.records)


# ----------------------------------------------------- two unrelated scenarios


def test_two_options_that_share_no_word_are_told_apart():
    options = ["Take the startup offer", "Ask for a paid trial first"]
    questions = ["What draws you to the offer?"]

    assert uncovered_options(questions, options) == ["Ask for a paid trial first"]


def test_a_house_move_scenario_covers_its_own_options():
    options = ["Move to the smaller flat", "Stay and pay the higher rent"]
    chat = round_with(
        "What draws you to the smaller flat?",
        "What would staying and paying the higher rent cost you?",
    )
    client = FakeChatClient([ready()])

    assert next_turn(client, context_paragraph="A move.", options=options, chat=chat).ready


def test_a_course_scenario_blocks_a_close_until_both_are_asked():
    options = ["Start the master's in September", "Work another year first"]
    chat = round_with("What draws you to the master's in September?")
    client = FakeChatClient([ready(), ask("What would working another year first give you?")])

    turn = next_turn(client, context_paragraph="A course.", options=options, chat=chat)

    assert not turn.ready
    assert "work another year first" in client.calls[1]["messages"][-1]["content"].lower()
