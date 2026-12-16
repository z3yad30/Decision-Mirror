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

    assert any("restates the person's answers more than once" in item for item in error.value.errors)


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
