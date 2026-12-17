"""Stage 2: the two tiers, the single retry, and the reading that is shown.

Hard problems mean the reading is never shown: the role raises. Soft problems
are style: the reading is returned and the problems are logged with the prompt
version. Nothing unvalidated is ever returned.
"""
from __future__ import annotations

import json
import logging

import pytest

from decision_mirror.advisory.advisor import (
    ADVISOR_PROMPT_VERSION,
    AdvisorOutputError,
    advise,
)
from decision_mirror.common.config import Settings
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.common.synthetic import build_synthetic_users
from decision_mirror.profiling.aggregation import compute_profile
from decision_mirror.common.models import Source, TraitObservation

SETTINGS = Settings()
CONTEXT = (
    "I need a place to work. A coworking space offers a 12-month contract, a "
    "private studio rents month to month, or I can keep working at home."
)
OPTIONS = [
    "Join a coworking space on a 12-month contract",
    "Rent a private studio month to month",
    "Keep working from home",
]
CLEAN = json.dumps(
    {
        "pattern": (
            "You described a workroom choice that keeps the monthly cost steady.\n\n"
            "What is still open is how much commitment you are willing to carry."
        ),
        "tension": (
            "The two paths pull in different directions, and the choice rests on "
            "how long you want to stay."
        ),
    }
)
# One paragraph instead of two, and a long sentence: both Soft.
SOFT_ONLY = json.dumps(
    {
        "pattern": (
            "You described a workroom choice that keeps the monthly cost steady and "
            "sets the length of the commitment against the certainty of the cost "
            "while nothing else in the context settles the question either way."
        ),
        "tension": (
            "The two paths pull in different directions, and the choice rests on "
            "how long you want to stay."
        ),
    }
)


def _profile():
    user = next(u for u in build_synthetic_users(42) if u["user_id"] == "SYN_OMAR")
    observations = [
        TraitObservation(
            trait_id=item["trait_id"],
            score=item["score"],
            confidence=item["confidence"],
            evidence=["Synthetic quiz answer"],
            context_notes="Synthetic quiz observation.",
            source=Source.QUIZ,
        )
        for item in user["quiz_observations"]
    ]
    return compute_profile(observations, SETTINGS)


def _run(replies, **kwargs):
    client = FakeChatClient(list(replies))
    result = advise(
        client=client,
        context=CONTEXT,
        options=OPTIONS,
        profile=_profile(),
        t06={},
        similar=[],
        settings=SETTINGS,
        **kwargs,
    )
    return result, client


def test_a_clean_reading_is_returned():
    """(a) a plain session with a clean reading is accepted."""
    result, client = _run([CLEAN])
    assert result.pattern.startswith("You described")
    assert client.call_count == 1


def test_the_judgmental_number_bearing_invented_quote_reply_is_never_returned():
    """(b) the review's section 7 reply raises, and nothing is returned."""
    bad = json.dumps(
        {
            "pattern": (
                "You said \"I hate long contracts\" and your risk score is 0.29.\n\n"
                "The 12-month contract is clearly a bad idea for you."
            ),
            "tension": "The options pull in different directions.",
        }
    )
    with pytest.raises(AdvisorOutputError) as error:
        _run([bad, bad])
    assert error.value.hard_errors
    assert any("judgment language" in item for item in error.value.hard_errors)
    assert any("never wrote" in item for item in error.value.hard_errors)


def test_a_reply_with_only_soft_problems_is_returned_and_logged(caplog):
    """(c) a Soft-only reply is shown, and the problems are logged."""
    with caplog.at_level(logging.WARNING, logger="decision_mirror.advisory.advisor"):
        result, _client = _run([SOFT_ONLY])
    assert result.pattern.startswith("You described")
    messages = [record.getMessage() for record in caplog.records]
    assert any("soft problem" in message for message in messages)
    assert any(ADVISOR_PROMPT_VERSION in message for message in messages)


def test_an_unvalidated_reply_is_never_returned():
    """The fallback that showed a rejected reply is gone."""
    bad = json.dumps(
        {
            "pattern": "You would be foolish to sign it.\n\nThat is the whole of it.",
            "tension": "The options pull in different directions.",
        }
    )
    with pytest.raises(AdvisorOutputError):
        _run([bad, bad])


def test_the_retry_feedback_names_both_tiers():
    bad = json.dumps(
        {
            "pattern": "The plan is bad and it is the only paragraph in this reply.",
            "tension": "The options pull in different directions.",
        }
    )
    client = FakeChatClient([bad, CLEAN])
    result = advise(
        client=client,
        context=CONTEXT,
        options=OPTIONS,
        profile=_profile(),
        t06={},
        similar=[],
        settings=SETTINGS,
    )
    retry = client.calls[1]["messages"][-1]["content"]
    assert "Must be fixed" in retry
    assert "Should be fixed" in retry or "soft" in retry.lower()
    assert result.pattern.startswith("You described")


def test_a_session_with_no_conditional_sentence_is_not_refused_for_it():
    """Review section 7, probe 1: rule 5a is Soft and only applies when parts exist."""
    from decision_mirror.advisory.advisor import check_advice, reading_inputs

    context = "I have two job offers and both start in March."
    options = ["Take the first offer", "Take the second offer"]
    reading = reading_inputs(context=context, options=options, person_words=())
    # the session sentence is evidence, and no condition was found to hint at
    assert reading.open_condition is None and reading.raised_option is None
    response, soft = check_advice(
        CLEAN,
        options=options,
        payload={
            "tendencies": [],
            "stability": {},
            "similar_decisions": [],
            "session_evidence": [],
        },
        person_words=(),
        session_text=[context, *options],
        reading=reading,
    )
    assert response.pattern.startswith("You described")
    assert not any("no computed part" in item for item in soft)
