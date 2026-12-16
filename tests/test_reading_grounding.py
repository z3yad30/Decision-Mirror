"""A reading may quote the person, but it has to earn the quote."""

from __future__ import annotations

import json

import pytest

from decision_mirror.advisory.advisor import AdvisorOutputError, validate_advice

OPTIONS = ["Take the job", "Stay where I am"]
CONTEXT = "My manager is leaving and her boss offered me her job."
PERSON = [
    "I want the job. I would want my manager to back it in front of her boss first.",
    "There is a third way. I could ask for the role without the team.",
]
DECISIONS = ["I can share a flat with two friends near the university."]


def reply(pattern: str, tension: str) -> str:
    return json.dumps({"pattern": pattern, "tension": tension})


def check(raw: str, *, decisions=DECISIONS, reading=None):
    return validate_advice(
        raw,
        options=OPTIONS,
        citable_trait_ids=[],
        citable_decision_ids=[],
        required=[],
        person_words=PERSON,
        session_text=[CONTEXT, *OPTIONS],
        decision_texts=list(decisions),
        reading=reading,
    )


GOOD = reply(
    "You wait for someone else to speak first.\n"
    'You wrote "I would want my manager to back it."\n\n'
    "That condition is still open. The third way you raised would settle it.",
    "The role is yours if you take it without the team to manage.",
)


def test_a_quote_the_person_never_wrote_is_rejected():
    raw = reply(
        "You wait for someone else to speak first.\n"
        'You wrote "I would want my manager to back it publicly tomorrow."',
        "The role is yours if you take it without the team to manage.",
    )

    with pytest.raises(AdvisorOutputError) as error:
        check(raw)

    assert any("quotes words the person never wrote" in item for item in error.value.errors)


def test_two_quotes_of_their_own_answers_are_rejected():
    raw = reply(
        'You wrote "I would want my manager to back it in front of her boss first."\n'
        'You also wrote "I could ask for the role without the team."',
        "The role is yours if you take it without the team to manage.",
    )

    with pytest.raises(AdvisorOutputError) as error:
        check(raw)

    assert any("more than once" in item for item in error.value.errors)


def test_two_recap_phrases_are_rejected():
    raw = reply(
        "You said you want the job.\nYou also mentioned the third way you raised.",
        "The role is yours if you take it without the team to manage.",
    )

    with pytest.raises(AdvisorOutputError) as error:
        check(raw)

    assert any("hands the person their own words back" in item for item in error.value.errors)


def test_a_past_decision_that_was_not_sent_is_rejected():
    raw = reply(
        "You wait for someone else to speak first.\n"
        "That mirrors a past choice about a car you sold.",
        "The role is yours if you take it without the team to manage.",
    )

    with pytest.raises(AdvisorOutputError) as error:
        check(raw)

    assert any("past decision that was not sent" in item for item in error.value.errors)


def test_a_past_decision_that_was_sent_is_allowed():
    raw = reply(
        "You wait for someone else to speak first.\n\n"
        "That mirrors the flat you shared with two friends near the university.",
        "The role is yours if you take it without the team to manage.",
    )

    response = check(raw)

    assert "two friends" in response.pattern


def test_a_quote_closed_with_a_comma_still_counts_as_verbatim():
    raw = reply(
        'You wait for someone else to speak first.\n'
        '"I would want my manager to back it," you wrote.\n\n'
        "That condition is still open. The third way you raised would settle it.",
        "The role is yours if you take it without the team to manage.",
    )
    result = check(raw)
    assert "back it" in result.pattern


def test_the_reading_must_name_the_option_the_person_raised():
    from decision_mirror.advisory.advisor import reading_inputs

    reading = reading_inputs(
        context="My manager is leaving and her boss offered me her job.",
        options=["Take the job", "Stay where I am", "Ask for the role without the team"],
        person_words=[
            "There is a third way I keep coming back to. I could ask for the role without the team.",
        ],
    )
    assert reading.raised_option == "Ask for the role without the team"

    ignoring = reply(
        "You wait for someone else to speak first.\n"
        "That condition is still open for you.\n\n"
        "The choice sits with you either way.",
        "The role is yours if you take it.",
    )
    with pytest.raises(AdvisorOutputError) as caught:
        check(ignoring, reading=reading)
    assert "raised as a way out" in str(caught.value)

    naming = reply(
        "You wait for someone else to speak first.\n"
        "That condition is still open for you.\n\n"
        "The option you raised removes it.",
        "Asking for the role without the team would settle the condition.",
    )
    result = check(naming, reading=reading)
    assert "raised" in result.pattern


def test_the_worked_example_in_the_prompt_obeys_every_rule():
    """The example must not teach what the rules above it forbid."""
    import re as _re

    from decision_mirror.advisory.advisor import load_advisor_prompt, reading_inputs

    text, _ = load_advisor_prompt()
    block = text.split("This is the shape, written for a different decision.")[1]
    block = block.split("Follow that register")[0]
    paragraphs: list[str] = []
    current: list[str] = []
    for line in block.splitlines():
        if line.startswith("> "):
            current.append(line[2:].strip())
        elif line.strip() == ">":
            if current:
                paragraphs.append(" ".join(current))
                current = []
        elif not line.startswith(">"):
            continue
    if current:
        paragraphs.append(" ".join(current))
    assert len(paragraphs) == 3, paragraphs

    context = "I could keep the flat in Cairo for a year while I try the move."
    options = ["Move to Berlin", "Stay in Cairo", "Keep the flat in Cairo for a year"]
    person = [
        "I don't want to be the one who left.",
        "There is a way I keep coming back to. I could keep the flat in Cairo for a year.",
    ]
    reading = reading_inputs(context=context, options=options, person_words=person)
    validate_advice(
        reply("\n\n".join(paragraphs[:2]), paragraphs[2]),
        options=options,
        citable_trait_ids=[],
        citable_decision_ids=[],
        required=[],
        person_words=person,
        session_text=[context, *options],
        decision_texts=[],
        reading=reading,
    )


def test_the_raised_option_removes_the_condition_instead_of_satisfying_it():
    from decision_mirror.advisory.advisor import reading_inputs

    reading = reading_inputs(
        context="My manager is leaving and her boss offered me her job.",
        options=["Take the job", "Stay where I am", "Ask for the role without the team"],
        person_words=[
            "If my manager said it in front of her boss, the team would hear it from her first.",
            "There is a third way I keep coming back to. I could ask for the role without the team.",
        ],
    )
    wrong = reply(
        "You wait for someone else to speak first.\n"
        "That condition is still open for you.\n\n"
        "Choosing the role without the team would satisfy that need.",
        "The condition is what holds the decision.",
    )
    with pytest.raises(AdvisorOutputError) as caught:
        check(wrong, reading=reading)
    assert "satisfies the condition" in str(caught.value)

    right = reply(
        "You wait for someone else to speak first.\n"
        "That condition is still open for you.\n\n"
        "The choice is yours to make either way.",
        "Choosing the role without the team would make that endorsement irrelevant.",
    )
    result = check(right, reading=reading)
    assert "irrelevant" in result.tension
