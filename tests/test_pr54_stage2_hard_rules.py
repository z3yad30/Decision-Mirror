"""Coverage for the Hard rules of the Advisor validator (PR #54, Stage 2).

The baseline suite covered most of these rules only through tests that also
assert the ranked, citation-bearing reply P0-4 removes, so those tests are now
strict xfail. Each test here checks one Hard rule on its own, with a reading
that carries no ranking at all, so the rule keeps its protection while the
ranking is being replaced.

A Hard rule is one where a reading that breaks it is never shown to the person.
"""
from __future__ import annotations

import json

import pytest

from decision_mirror.advisory.advisor import AdvisorOutputError, validate_advice

PATTERN = (
    "You described a workroom choice that keeps the monthly cost steady.\n\n"
    "What is still open is how much commitment you are willing to carry."
)
TENSION = (
    "The two paths pull in different directions, and the choice rests on how "
    "long you want to stay."
)
OPTIONS = ["Join a coworking space on a 12-month contract", "Rent a studio month to month", "Keep working from home"]


def reading(pattern: str = PATTERN, tension: str = TENSION, **extra) -> str:
    data = {"pattern": pattern, "tension": tension}
    data.update(extra)
    return json.dumps(data)


PAYLOAD = {
    "tendencies": [
        {
            "id": "TD1",
            "sentence": "leans toward avoiding risk",
            "evidence": "adequate",
            "supporting_quotes": ["I kept the money in savings"],
        }
    ],
    "stability": {"T02": "stable"},
    "similar_decisions": [],
    "session_evidence": [
        {"id": "E1", "text": "A workroom choice that keeps the monthly cost steady."}
    ],
}


def refuse(raw: str, **kwargs) -> AdvisorOutputError:
    """The error the validator raises, with every rule message in it."""
    with pytest.raises(AdvisorOutputError) as error:
        validate_advice(
            raw,
            options=kwargs.pop("options", OPTIONS),
            payload=kwargs.pop("payload", PAYLOAD),
            **kwargs,
        )
    return error.value


def accept(raw: str, **kwargs) -> None:
    validate_advice(
        raw,
        options=kwargs.pop("options", OPTIONS),
        payload=kwargs.pop("payload", PAYLOAD),
        **kwargs,
    )


def test_a_clean_reading_is_accepted():
    """The baseline every other test here departs from, so a failure is the rule's."""
    accept(reading())


def test_hard_judgment_words_are_refused():
    error = refuse(reading(pattern=PATTERN + " You would be foolish to sign it."))
    assert "judgment language: 'foolish'" in " | ".join(error.errors)


def test_hard_judgment_words_are_found_regardless_of_case():
    error = refuse(reading(pattern=PATTERN + " That would be BAD."))
    assert "judgment language: 'bad'" in " | ".join(error.errors)


def test_hard_an_invented_quote_is_refused():
    error = refuse(reading(pattern=PATTERN + ' You said "I hate contracts".'))
    assert "quotes words the person never wrote" in " | ".join(error.errors)


def test_hard_a_verbatim_quote_is_allowed():
    """The same words, taken from the person, are evidence and not invention."""
    accept(
        reading(
            pattern=PATTERN
            + ' You wrote "I cannot take another long contract", which points at the studio.'
        ),
        person_words=("I need a place to work and I cannot take another long contract.",),
    )


@pytest.mark.parametrize(
    "sentence",
    [
        "You have 3 paths in front of you.",
        "The risk sits at 40 percent.",
        "The cost is 2.5 times higher.",
    ],
)
def test_hard_digits_percentages_and_decimals_are_refused(sentence):
    error = refuse(reading(pattern=PATTERN + " " + sentence))
    assert "plain words: no scores, numbers, percentages or trait ids" in " | ".join(
        error.errors
    )


@pytest.mark.parametrize("sentence", ["Risk tolerance T01 is low.", "Risk tolerance [T01] is low."])
def test_hard_trait_ids_are_refused_when_they_were_not_sent(sentence):
    error = refuse(reading(pattern=PATTERN + " " + sentence))
    assert "T01" in " | ".join(error.errors)


@pytest.mark.parametrize(
    "sentence",
    [
        "Your profile points to caution.",
        "That trait is stable.",
        "The score is high.",
        "This data is clear.",
        "Confidence in that is low.",
    ],
)
def test_hard_the_internal_vocabulary_is_refused(sentence):
    """profile/trait/score/data, and confidence/percentile, are never shown."""
    error = refuse(reading(pattern=PATTERN + " " + sentence))
    joined = " | ".join(error.errors)
    assert (
        "must not talk about a profile, a trait, a score or data" in joined
        or "plain words: no scores, numbers, percentages or trait ids" in joined
    )


@pytest.mark.parametrize(
    "sentence",
    ["The user wants stability.", "The person prefers a short commitment."],
)
def test_hard_third_person_is_refused(sentence):
    error = refuse(reading(pattern=PATTERN + " " + sentence))
    assert "must speak to the person as 'you'" in " | ".join(error.errors)


def test_hard_a_past_decision_is_refused_when_none_were_sent():
    error = refuse(reading(tension=TENSION + " That mirrors your past decision."))
    assert "refers to past decisions but none were found" in " | ".join(error.errors)


def test_hard_an_invented_citation_is_refused():
    error = refuse(reading(pattern=PATTERN + " It echoes [SYN_OMAR_08]."))
    assert "[SYN_OMAR_08]" in " | ".join(error.errors)


def test_hard_an_unsupported_generalisation_is_refused():
    """'always' about the person, with nothing sent to support it."""
    error = refuse(reading(pattern=PATTERN + " You always avoid fixed terms."))
    assert "generalises about the person" in " | ".join(error.errors)


@pytest.mark.parametrize(
    "payload",
    [
        {"pattern": PATTERN, "tension": TENSION, "confidence": 0.8},
        {"pattern": PATTERN},
        {"tension": TENSION},
    ],
)
def test_hard_unexpected_and_missing_keys_are_refused(payload):
    error = refuse(json.dumps(payload))
    assert error.failure_type == "schema_violation"


@pytest.mark.parametrize("field", ["pattern", "tension"])
def test_hard_an_empty_field_is_refused(field):
    payload = {"pattern": PATTERN, "tension": TENSION}
    payload[field] = "   "
    error = refuse(json.dumps(payload))
    assert error.failure_type == "schema_violation"


def test_a_person_who_wrote_bad_can_be_quoted_saying_it():
    """Stage 2 item 3: judgment words inside their own verbatim quote are theirs."""
    person = ("I said the last contract was a bad deal for me.",)
    accept(
        reading(
            pattern=PATTERN
            + ' You wrote "the last contract was a bad deal for me", which is the worry here.'
        ),
        person_words=person,
    )


def test_a_judgment_word_the_person_used_is_theirs_not_the_advisors():
    """4C.1: "good" in the person's own answer is not the reading judging them."""
    validate_advice(
        reading(pattern=PATTERN + " You called the last contract good."),
        options=OPTIONS,
        person_words=("I said the last contract was good for me.",),
    )


def test_a_judgment_word_the_person_never_used_is_still_refused():
    error = refuse(
        reading(pattern=PATTERN + " That was an irrational deal."),
        person_words=("I said the last contract was a bad deal for me.",),
    )
    assert "judgment language: 'irrational'" in " | ".join(error.errors)
