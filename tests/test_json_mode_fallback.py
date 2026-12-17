"""A provider that refuses JSON mode still gets one clean retry.

The gateway asks every chat role for a JSON object. Some OpenAI-compatible
providers do not implement ``response_format`` and answer 400, or say so in the
message. That is not a reason to fail the call: the request is valid without
the field, and the tolerant reader accepts a fenced or wrapped object. These
tests use the fake client, so nothing reaches a network.
"""
from __future__ import annotations

import logging

import pytest

from decision_mirror.common.gateway import (
    AllProvidersFailed,
    Gateway,
    ProviderConfig,
)
from decision_mirror.common.json_reply import JsonReplyError, loads_object

from tests.test_gateway import (  # noqa: F401 - the shared fakes
    CLOUDFLARE,
    GROQ,
    MESSAGES,
    FakeResponse,
    make_gateway,
    ok_payload,
)

FENCED = '```json\n{"pattern": "you weigh what you would lose"}\n```'


def _reader(messages):
    return loads_object(
        messages if isinstance(messages, str) else "",
        role="advisor",
        error=JsonReplyError,
    )


def test_a_400_for_response_format_is_retried_once_without_it():
    plan = {
        "cloudflare": [
            FakeResponse(
                400,
                text='{"error": {"message": "response_format is not supported"}}',
            ),
            FakeResponse(200, ok_payload(FENCED)),
        ],
        "groq": FakeResponse(500),
    }
    gw, calls, _ = make_gateway(plan)

    reply = gw.chat(MESSAGES, role="advisor", json_mode=True)

    assert reply.provider == "cloudflare"
    assert [call["provider"] for call in calls] == ["cloudflare", "cloudflare"]
    assert calls[0]["json"]["response_format"] == {"type": "json_object"}
    assert "response_format" not in calls[1]["json"]
    # The reply is still readable through the tolerant reader.
    assert _reader(reply.text) == {"pattern": "you weigh what you would lose"}


def test_the_fallback_says_one_line_and_never_crashes(caplog):
    plan = {
        "cloudflare": [
            FakeResponse(400, text='{"error": "response_format unsupported"}'),
            FakeResponse(200, ok_payload(FENCED)),
        ],
        "groq": FakeResponse(500),
    }
    gw, _, _ = make_gateway(plan)

    with caplog.at_level(logging.INFO, logger="decision_mirror.llm"):
        gw.chat(MESSAGES, role="ranker", json_mode=True)

    fallback_lines = [
        record
        for record in caplog.records
        if "without it" in record.getMessage()
    ]
    assert len(fallback_lines) == 1
    assert fallback_lines[0].levelno == logging.INFO
    assert "ranker" in fallback_lines[0].getMessage()


def test_a_message_about_json_mode_at_another_status_also_retries():
    plan = {
        "cloudflare": [
            FakeResponse(422, text="this model does not support json mode"),
            FakeResponse(200, ok_payload(FENCED)),
        ],
        "groq": FakeResponse(500),
    }
    gw, calls, _ = make_gateway(plan)

    reply = gw.chat(MESSAGES, role="advisor", json_mode=True)

    assert reply.provider == "cloudflare"
    assert len(calls) == 2
    assert "response_format" not in calls[1]["json"]


def test_a_failure_that_is_not_about_json_mode_fails_over_instead():
    plan = {
        "cloudflare": FakeResponse(500),
        "groq": FakeResponse(200, ok_payload(FENCED)),
    }
    gw, calls, _ = make_gateway(plan)

    reply = gw.chat(MESSAGES, role="advisor", json_mode=True)

    assert reply.provider == "groq"
    assert [call["provider"] for call in calls] == ["cloudflare", "groq"]
    assert calls[1]["json"]["response_format"] == {"type": "json_object"}


def test_without_json_mode_a_400_is_not_retried_on_the_same_provider():
    plan = {
        "cloudflare": FakeResponse(400, text='{"error": "bad request"}'),
        "groq": FakeResponse(200, ok_payload("plain text")),
    }
    gw, calls, _ = make_gateway(plan)

    reply = gw.chat(MESSAGES, role="advisor", json_mode=False)

    assert reply.provider == "groq"
    assert [call["provider"] for call in calls] == ["cloudflare", "groq"]


def test_the_fallback_is_tried_once_and_then_the_call_fails_cleanly():
    plan = {
        "cloudflare": [
            FakeResponse(400, text='{"error": "response_format is not supported"}'),
            FakeResponse(400, text='{"error": "response_format is not supported"}'),
        ],
        "groq": FakeResponse(400, text='{"error": "response_format is not supported"}'),
    }
    gw, calls, _ = make_gateway(plan)

    with pytest.raises(AllProvidersFailed) as raised:
        gw.chat(MESSAGES, role="advisor", json_mode=True)

    assert [call["provider"] for call in calls] == [
        "cloudflare",
        "cloudflare",
        "groq",
        "groq",
    ]
    assert len(raised.value.errors) == 2
