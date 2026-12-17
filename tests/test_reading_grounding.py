"""A reading may lean on the evidence it was sent, and only on that.

Stage 4.2 replaces the old "every sentence rests on a computed part" rule with
the grounding rule: a sentence about the person has to share at least two
content words with a tendency, a supporting quote, a similar decision or a
session sentence, or carry a verbatim quote. A sentence that generalises with
nothing behind it ("always", "never", "usually", "tend to", "typically",
"pattern of") is Hard; any other unsupported sentence is Soft.
"""

from __future__ import annotations

import json

import pytest

from decision_mirror.advisory.advisor import (
    AdvisorOutputError,
    check_advice,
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

PAYLOAD = {
    "tendencies": [
        {
            "id": "TD1",
            "sentence": "leans toward avoiding risk",
            "evidence": "adequate",
            "supporting_quotes": ["I would want my manager to back it"],
        }
    ],
    "stability": {"T02": "stable"},
    "similar_decisions": [
        {"id": "D1", "date": "2025-09-11", "text": DECISIONS[0]},
    ],
    "session_evidence": [
        {"id": "E1", "text": "I want the job."},
        {"id": "E2", "text": "The team would hear it from her first."},
    ],
}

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


def check(raw: str, *, reading=None, payload=PAYLOAD, previous=()):
    return validate_advice(
        raw,
        options=OPTIONS,
        payload=payload,
        person_words=PERSON,
        session_text=[CONTEXT, *OPTIONS],
        reading=reading,
        previous_readings=previous,
    )


def soft_problems(raw: str, *, reading=None, payload=PAYLOAD, previous=()) -> list[str]:
    _response, soft = check_advice(
        raw,
        options=OPTIONS,
        payload=payload,
        person_words=PERSON,
        session_text=[CONTEXT, *OPTIONS],
        reading=reading,
        previous_readings=previous,
    )
    return soft


def test_a_grounded_reading_passes():
    result = check(reply(TIED_PATTERN, TIED_TENSION), reading=session_reading())
    assert "without the team" in result.pattern


def test_a_quote_the_person_never_wrote_is_hard():
    raw = reply(
        'You wait for the endorsement. She said "I will back you in the meeting", '
        "and that is the part that decides it.\n\n"
        "The team would hear it from her either way, and that is what you wait on.",
        TIED_TENSION,
    )
    with pytest.raises(AdvisorOutputError) as error:
        check(raw, reading=session_reading())
    assert any("never wrote" in item for item in error.value.hard_errors)


def test_a_quote_closed_with_a_comma_still_counts_as_verbatim():
    raw = reply(
        'Choosing the role without the team makes that condition unnecessary. '
        '"I would want my manager to back it," you wrote.\n\n'
        "The team would hear it from her either way, and that is what you wait on.",
        TIED_TENSION,
    )
    result = check(raw, reading=session_reading())
    assert "back it" in result.pattern


def test_two_quotes_of_the_person_are_soft():
    raw = reply(
        'Choosing the role without the team makes that condition unnecessary. '
        '"I want the job" and "I have wanted it since she told me" decide this.\n\n'
        "The team would hear it from her either way, and that is what you wait on.",
        TIED_TENSION,
    )
    problems = soft_problems(raw, reading=session_reading())
    assert any("more than once" in item for item in problems)


def test_an_unsupported_sentence_is_soft():
    raw = reply(
        "You also wait for others to clear the path.\n\n"
        "Choosing the role without the team makes that condition unnecessary. "
        "The team would hear it from her either way, and that is what you wait on.",
        TIED_TENSION,
    )
    problems = soft_problems(raw, reading=session_reading())
    assert any("no tendency, quote, decision or session sentence supports" in item for item in problems)


def test_a_generalisation_with_nothing_behind_it_is_hard():
    raw = reply(
        "You always wait for someone else to clear the path.\n\n"
        "The team would hear it from her either way, and that is what you wait on.",
        TIED_TENSION,
    )
    with pytest.raises(AdvisorOutputError) as error:
        check(raw, reading=session_reading())
    assert any("generalises about the person" in item for item in error.value.hard_errors)


def test_a_sentence_resting_on_a_tendency_is_fine():
    raw = reply(
        "You lean toward avoiding risk here.\n\n"
        "The team would hear it from her either way, and that is what you wait on.",
        TIED_TENSION,
    )
    assert "avoiding risk" in check(raw, reading=session_reading()).pattern


def test_a_sentence_resting_on_a_session_sentence_is_fine():
    raw = reply(
        "You want the job, and the team would hear it from her first.\n\n"
        "Whether that happens is what the decision rests on.",
        TIED_TENSION,
    )
    assert "want the job" in check(raw, reading=session_reading()).pattern


def test_the_hint_is_soft_and_only_when_the_code_found_it():
    raw = reply(
        "Her backing is the part that decides this, and her silence is the whole "
        "weight of it.\n\n"
        'The sentence "I would want my manager to back it" is the one that decides '
        "this.",
        "Whether the backing comes is what stays open.",
    )
    problems = soft_problems(raw, reading=session_reading())
    assert any("raised as a way out" in item for item in problems)


def test_no_hint_is_asked_for_when_nothing_was_found():
    reading = reading_inputs(context="I have two offers.", options=OPTIONS, person_words=())
    problems = soft_problems(
        reply(
            "You have two offers in front of you.\n\n"
            "The choice rests on what you want next.",
            "What you want next is what stays open.",
        ),
        reading=reading,
    )
    assert not any("raised as a way out" in item for item in problems)


def test_a_past_decision_that_was_not_sent_is_hard():
    raw = reply(
        TIED_PATTERN,
        "When you chose the flat last year the same question came up.",
    )
    with pytest.raises(AdvisorOutputError) as error:
        check(raw, reading=session_reading(), payload={**PAYLOAD, "similar_decisions": []})
    assert any("refers to past decisions" in item for item in error.value.hard_errors)


def test_a_sentence_repeated_from_an_earlier_reading_is_soft():
    raw = reply(TIED_PATTERN, TIED_TENSION)
    problems = soft_problems(
        raw,
        reading=session_reading(),
        previous=[f"Here's what I'm noticing: {TIED_PATTERN}\n\n{TIED_TENSION}"],
    )
    assert any("repeats a sentence from an earlier reading" in item for item in problems)
