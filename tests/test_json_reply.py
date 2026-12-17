"""The shared JSON reader every role uses (PR #54, Stage 2 item 5)."""
from __future__ import annotations

import json

import pytest

from decision_mirror.advisory.advisor import AdvisorOutputError, validate_advice
from decision_mirror.advisory.describer import DescriberOutputError, _parse_reply
from decision_mirror.advisory.elicitation import ElicitationOutputError, _parse_json_object
from decision_mirror.common.json_reply import JsonReplyError, loads_object


def _error(messages: list[str]) -> Exception:
    return JsonReplyError("; ".join(messages))


def test_a_plain_object_is_read():
    assert loads_object('{"a": 1}', role="Role", error=_error) == {"a": 1}


@pytest.mark.parametrize(
    "raw",
    [
        '```json\n{"a": 1}\n```',
        '```\n{"a": 1}\n```',
        'Here is the reply: {"a": 1}',
        '{"a": 1} and that is all',
    ],
)
def test_a_fence_or_a_sentence_around_the_object_is_tolerated(raw):
    assert loads_object(raw, role="Role", error=_error) == {"a": 1}


@pytest.mark.parametrize(
    "raw, expected",
    [
        ('{"a": 1, "a": 2}', "duplicate JSON object key"),
        ('{"a": NaN}', "non-standard JSON numeric value"),
        ('{"a": Infinity}', "non-standard JSON numeric value"),
        ("no braces here", "is not a JSON object"),
        ("   ", "was empty"),
    ],
)
def test_the_reader_refuses_what_it_cannot_trust(raw, expected):
    with pytest.raises(JsonReplyError) as error:
        loads_object(raw, role="Role", error=_error)
    assert expected in str(error.value)


def test_a_non_object_is_refused_unless_the_role_asks_to_handle_it():
    with pytest.raises(JsonReplyError):
        loads_object("[1, 2]", role="Role", error=_error)
    assert loads_object("[1, 2]", role="Role", error=_error, require_object=False) == [1, 2]


def test_each_role_raises_its_own_error():
    with pytest.raises(ElicitationOutputError):
        _parse_json_object("no braces here")
    with pytest.raises(DescriberOutputError):
        _parse_reply("no braces here")
    with pytest.raises(AdvisorOutputError):
        validate_advice(
            "no braces here",
            options=["a", "b"],
        payload={
            "tendencies": [],
            "stability": {},
            "similar_decisions": [],
            "session_evidence": [],
        },
        )


def test_the_advisor_accepts_a_fenced_reply():
    """Stage 2 item 5: a fenced reply is a valid reply."""
    pattern = (
        "You described a workroom choice that keeps the monthly cost steady.\n\n"
        "What is still open is how much commitment you are willing to carry."
    )
    tension = (
        "The two paths pull in different directions, and the choice rests on "
        "how long you want to stay."
    )
    fenced = "```json\n" + json.dumps({"pattern": pattern, "tension": tension}) + "\n```"
    result = validate_advice(
        fenced,
        options=["a", "b", "c"],
        payload={
            "tendencies": [],
            "stability": {},
            "similar_decisions": [],
            "session_evidence": [],
        },
    )
    assert result.pattern == pattern


def test_the_elicitation_and_describer_parsers_still_read_a_fence():
    assert _parse_json_object('```json\n{"ready": true}\n```') == {"ready": True}
    assert _parse_reply('```json\n{"description": "A steady pair of sentences."}\n```') == (
        "A steady pair of sentences."
    )
