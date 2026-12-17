"""A reading may quote the person, but it has to earn the quote and say something new.

The rules are about information, not phrasing: a sentence that says only what
the person already said, in their own order, is a restatement; a sentence about
how they decide has to rest on a computed part or on their own words.
"""

from __future__ import annotations

import json
import re as _re

import pytest

from decision_mirror.advisory.advisor import (
    AdvisorOutputError,
    check_advice,
    load_advisor_prompt,
    reading_inputs,
    validate_advice,
)

OPTIONS = [
    "Take the job and manage my current team",
    "Stay where I am",
    "Ask for the role without managing my team",
]
CONTEXT = (
    "My manager is leaving and her boss offered me her job, which means managing "
    "the team I am on now. I want it, but I would want my manager to back it in "
    "front of her boss first."
)
PERSON = [
    "I want the job. I have wanted it since she told me she was going. What I am "
    "unsure about is telling people I eat lunch with that I am their boss now.",
    "If my manager said it in front of her boss, in the same meeting, that this was "
    "the plan and she backed it, the team would hear it from her first.",
    "There is a third way I keep coming back to. I could ask for the role without "
    "the team and let them hire someone else for that part.",
]
DECISIONS = ["I can share a flat with two friends near the university."]

# Two paragraphs of pattern and one of tension, every sentence tied to a part or
# a quote, which is what the rules ask for.
TIED_PATTERN = (
    "Choosing the role without the team makes that condition unnecessary. "
    "The team would hear it from her either way, and that is what you wait on.\n\n"
    'The sentence "I would want my manager to back it" is the one that decides '
    "this. Her silence is the whole weight of it."
)
TIED_TENSION = "Whether half a role still counts as the role is what stays open."


def reply(pattern: str, tension: str) -> str:
    return json.dumps({"pattern": pattern, "tension": tension})


def session_reading():
    return reading_inputs(context=CONTEXT, options=OPTIONS, person_words=PERSON)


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


def soft_problems(raw: str, *, decisions=DECISIONS, reading=None) -> list[str]:
    """The style problems of a reply that is still shown (Stage 2: Soft rules)."""
    _response, soft = check_advice(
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
    return soft


def test_the_tied_reading_passes():
    result = check(reply(TIED_PATTERN, TIED_TENSION), reading=session_reading())
    assert "without the team" in result.pattern


def test_a_quote_the_person_never_wrote_is_rejected():
    raw = reply(
        'You wait for the endorsement. She said "I will back you in the meeting", '
        "and that is the part that decides it.\n\n"
        "The team would hear it from her either way, and that is what you wait on.",
        TIED_TENSION,
    )
    with pytest.raises(AdvisorOutputError) as error:
        check(raw, reading=session_reading())
    assert any("never wrote" in item for item in error.value.errors)


def test_a_quote_closed_with_a_comma_still_counts_as_verbatim():
    raw = reply(
        'Choosing the role without the team makes that condition unnecessary. '
        '"I would want my manager to back it," you wrote.\n\n'
        "The team would hear it from her either way, and that is what you wait on.",
        TIED_TENSION,
    )
    result = check(raw, reading=session_reading())
    assert "back it" in result.pattern


def test_two_quotes_are_rejected():
    raw = reply(
        'Choosing the role without the team makes that condition unnecessary. '
        '"I want the job" and "I have wanted it since she told me" decide this.\n\n'
        "The team would hear it from her either way, and that is what you wait on.",
        TIED_TENSION,
    )
    problems = soft_problems(raw, reading=session_reading())
    assert any("more than once" in item for item in problems)


def test_a_sentence_that_only_repeats_the_person_is_rejected():
    """His words, his order, nothing added: that is a restatement."""
    raw = reply(
        "You want the job and have wanted it for a while.\n\n"
        "The team would hear it from her either way, and that is what you wait on.",
        TIED_TENSION,
    )
    problems = soft_problems(raw, reading=session_reading())
    assert any("own words back" in item for item in problems)


def test_a_sentence_that_adds_information_is_accepted_even_when_it_says_you_also():
    """'you also' is not banned; saying nothing new is."""
    raw = reply(
        "You also keep the team out of it if you take the role alone.\n\n"
        "Choosing the role without the team makes that condition unnecessary. "
        "The team would hear it from her either way, and that is what you wait on.",
        TIED_TENSION,
    )
    result = check(raw, reading=session_reading())
    assert "alone" in result.pattern


def test_a_claim_about_the_person_must_rest_on_a_part_or_a_quote():
    raw = reply(
        "You also wait for others to clear the path.\n\n"
        "Choosing the role without the team makes that condition unnecessary. "
        "The team would hear it from her either way, and that is what you wait on.",
        TIED_TENSION,
    )
    problems = soft_problems(raw, reading=session_reading())
    assert any("no computed part or quote supports" in item for item in problems)


def test_the_reading_must_name_the_option_the_person_raised():
    raw = reply(
        "Her backing is the part that decides this, and her silence is the whole "
        "weight of it.\n\n"
        'The sentence "I would want my manager to back it" is the one that decides '
        "this.",
        "Whether the backing comes is what stays open.",
    )
    problems = soft_problems(raw, reading=session_reading())
    assert any("raised as a way out" in item for item in problems)


def test_the_raised_option_removes_the_condition_instead_of_satisfying_it():
    raw = reply(
        "The team would hear it from her either way, and that is what you wait on.\n\n"
        "Choosing the role without the team would satisfy that need.",
        TIED_TENSION,
    )
    problems = soft_problems(raw, reading=session_reading())
    assert any("satisfies the condition" in item for item in problems)


def test_a_past_decision_that_was_not_sent_is_rejected():
    raw = reply(
        TIED_PATTERN,
        "When you chose the flat last year the same question came up.",
    )
    with pytest.raises(AdvisorOutputError) as error:
        check(raw, reading=session_reading(), decisions=[])
    assert any("past decision" in item for item in error.value.errors)


def test_the_worked_example_in_the_prompt_obeys_every_rule():
    """The example must not teach sentences the validator refuses."""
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
    if current:
        paragraphs.append(" ".join(current))
    assert len(paragraphs) == 3, paragraphs

    context = (
        "My sister offered me a room in Berlin for a year. I would only go if I "
        "could keep my flat in Cairo, because I don't want to be the one who left."
    )
    options = ["Move to Berlin", "Stay in Cairo", "Keep the flat in Cairo and try Berlin"]
    person = [
        "I don't want to be the one who left.",
        "There is another way I keep coming back to. I could keep the flat in Cairo "
        "and try Berlin for a year.",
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
