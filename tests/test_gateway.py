"""The one model gateway: provider order, failover, cooldown, honest failure.

No test here reaches a network: a fake HTTP client stands in for both
providers, and each test asserts on what the gateway did with the answer.
"""
from __future__ import annotations

import logging

import httpx
import pytest

from decision_mirror.common import gateway as gateway_module
from decision_mirror.common.gateway import (
    AllProvidersFailed,
    Gateway,
    GatewayChatClient,
    ProviderConfig,
    ProviderError,
    ProviderReply,
    gateway_available,
    model_name,
    provider_configs,
    provider_order,
)

CLOUDFLARE = ProviderConfig(
    name="cloudflare",
    url="https://cloudflare.invalid/chat/completions",
    api_key="cloudflare-test-key",
    model="@cf/openai/gpt-oss-120b",
)
GROQ = ProviderConfig(
    name="groq",
    url="https://groq.invalid/openai/v1/chat/completions",
    api_key="groq-test-key",
    model="openai/gpt-oss-120b",
)
MESSAGES = [
    {"role": "system", "content": "You are the advisor."},
    {"role": "user", "content": "The user's private text."},
]


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text="", headers=None):
        self.status_code = status_code
        self._payload = payload
        self.text = text if text else ("" if payload is None else str(payload))
        self.headers = httpx.Headers(headers or {})

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


def ok_payload(text='{"ok": true}', model="gpt-oss-120b", reasoning="step by step"):
    return {
        "model": model,
        "choices": [
            {
                "message": {"content": text, "reasoning_content": reasoning},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
    }


class FakeClient:
    """Stands in for httpx.Client: answers per provider URL, records calls."""

    def __init__(self, plan, calls, timeout=None):
        self._plan = plan
        self._calls = calls
        self._timeout = timeout

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, url, headers=None, json=None):
        name = "cloudflare" if "cloudflare" in url else "groq"
        self._calls.append({"provider": name, "url": url, "headers": headers, "json": json})
        step = self._plan[name]
        if isinstance(step, list):
            step = step.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


def make_gateway(plan, *, configs=(CLOUDFLARE, GROQ), clock=None, sleep=None):
    calls: list[dict] = []
    now = {"t": 1000.0}
    clock = clock or (lambda: now["t"])
    gw = Gateway(
        list(configs),
        timeout=5.0,
        sleep=sleep or (lambda seconds: None),
        clock=clock,
        client_factory=lambda timeout=None: FakeClient(plan, calls, timeout),
    )
    return gw, calls, now


# ------------------------------------------------------- what the caller gets


def test_the_first_provider_answers_and_the_second_is_never_called():
    plan = {"cloudflare": FakeResponse(200, ok_payload()), "groq": FakeResponse(500)}
    gw, calls, _ = make_gateway(plan)

    reply = gw.chat(MESSAGES, role="advisor")

    assert isinstance(reply, ProviderReply)
    assert reply.provider == "cloudflare"
    assert reply.model == "gpt-oss-120b"
    assert reply.usage == {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}
    assert [call["provider"] for call in calls] == ["cloudflare"]


def test_only_the_final_answer_reaches_the_caller_never_the_reasoning():
    plan = {"cloudflare": FakeResponse(200, ok_payload('{"answer": "final"}', reasoning="secret chain"))}
    gw, _, _ = make_gateway(plan)

    reply = gw.chat(MESSAGES, role="advisor")

    assert reply.text == '{"answer": "final"}'
    assert "secret chain" not in reply.text


def test_the_request_carries_the_system_prompt_and_temperature_zero():
    plan = {"cloudflare": FakeResponse(200, ok_payload())}
    gw, calls, _ = make_gateway(plan)

    gw.chat(MESSAGES, role="advisor", json_mode=True, max_tokens=256)

    body = calls[0]["json"]
    assert body["messages"] == MESSAGES
    assert body["temperature"] == 0.0
    assert body["max_tokens"] == 256
    assert body["response_format"] == {"type": "json_object"}
    assert body["model"] == "@cf/openai/gpt-oss-120b"
    assert calls[0]["headers"]["Authorization"] == "Bearer cloudflare-test-key"


def test_a_call_without_a_budget_still_leaves_room_for_a_reasoning_model():
    plan = {"cloudflare": FakeResponse(200, ok_payload())}
    gw, calls, _ = make_gateway(plan)

    gw.chat(MESSAGES, role="advisor")

    body = calls[0]["json"]
    assert body["max_tokens"] == gateway_module.DEFAULT_MAX_TOKENS
    assert body["reasoning_effort"] == gateway_module.DEFAULT_REASONING_EFFORT


def test_the_reasoning_effort_reaches_both_providers():
    plan = {
        "cloudflare": FakeResponse(500, text="boom"),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, calls, _ = make_gateway(plan)

    gw.chat(MESSAGES, role="advisor", reasoning_effort="low")

    assert [call["json"]["reasoning_effort"] for call in calls] == ["low", "low"]


# --------------------------------------------------------------- failover


def test_a_server_error_falls_over_to_the_next_provider_in_order():
    plan = {
        "cloudflare": FakeResponse(503, text="upstream unavailable"),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, calls, _ = make_gateway(plan)

    reply = gw.chat(MESSAGES, role="advisor")

    assert reply.provider == "groq"
    assert [call["provider"] for call in calls] == ["cloudflare", "groq"]


def test_the_environment_order_decides_who_is_tried_first(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER_ORDER", "groq,cloudflare")
    plan = {
        "cloudflare": FakeResponse(200, ok_payload()),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, calls, _ = make_gateway(plan)

    reply = gw.chat(MESSAGES, role="advisor")

    assert reply.provider == "groq"
    assert [call["provider"] for call in calls] == ["groq"]


# --------------------------------------------------- per-role provider order


def test_extraction_goes_to_groq_first_by_default(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER_ORDER", raising=False)
    monkeypatch.delenv("LLM_PROVIDER_ORDER_EXTRACTION", raising=False)
    plan = {
        "cloudflare": FakeResponse(200, ok_payload()),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, calls, _ = make_gateway(plan)

    gw.chat(MESSAGES, role="extraction")

    assert [call["provider"] for call in calls] == ["groq"]


def test_every_other_role_starts_with_cloudflare(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER_ORDER", raising=False)
    for role in ("elicitation", "advisor", "ranker", "describer"):
        plan = {
            "cloudflare": FakeResponse(200, ok_payload()),
            "groq": FakeResponse(200, ok_payload()),
        }
        gw, calls, _ = make_gateway(plan)
        gw.chat(MESSAGES, role=role)
        assert [call["provider"] for call in calls] == ["cloudflare"], role


def test_a_role_variable_overrides_the_global_order(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER_ORDER", "cloudflare,groq")
    monkeypatch.setenv("LLM_PROVIDER_ORDER_ADVISOR", "groq,cloudflare")
    plan = {
        "cloudflare": FakeResponse(200, ok_payload()),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, calls, _ = make_gateway(plan)

    gw.chat(MESSAGES, role="advisor")
    assert [call["provider"] for call in calls] == ["groq"]

    calls.clear()
    gw.chat(MESSAGES, role="ranker")
    assert [call["provider"] for call in calls] == ["cloudflare"]


def test_the_global_order_still_decides_when_a_role_has_no_variable(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER_ORDER", "groq,cloudflare")
    monkeypatch.delenv("LLM_PROVIDER_ORDER_EXTRACTION", raising=False)

    assert gateway_module.provider_order(role="extraction") == ("groq", "cloudflare")


def test_an_unknown_role_uses_the_global_order(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER_ORDER", "groq,cloudflare")

    assert gateway_module.provider_order(role="nonsense") == ("groq", "cloudflare")
    assert gateway_module.provider_order(role=None) == ("groq", "cloudflare")


def test_a_role_variable_naming_an_unknown_provider_is_refused(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER_ORDER_RANKER", "groq,kimi")

    with pytest.raises(ValueError, match="unknown provider"):
        gateway_module.provider_order(role="ranker")


def test_a_reasoning_effort_variable_is_read_per_role(monkeypatch):
    monkeypatch.setenv("LLM_REASONING_EFFORT_ADVISOR", "low")
    monkeypatch.delenv("LLM_REASONING_EFFORT_RANKER", raising=False)
    plan = {
        "cloudflare": FakeResponse(200, ok_payload()),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, calls, _ = make_gateway(plan)

    gw.chat(MESSAGES, role="advisor")
    gw.chat(MESSAGES, role="ranker")

    assert [call["json"]["reasoning_effort"] for call in calls] == ["low", "medium"]


def test_a_timeout_falls_over():
    plan = {
        "cloudflare": httpx.ReadTimeout("too slow"),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, calls, _ = make_gateway(plan)

    reply = gw.chat(MESSAGES, role="advisor")

    assert reply.provider == "groq"
    assert [call["provider"] for call in calls] == ["cloudflare", "groq"]


def test_a_network_error_falls_over():
    plan = {
        "cloudflare": httpx.ConnectError("no route"),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, calls, _ = make_gateway(plan)

    assert gw.chat(MESSAGES, role="advisor").provider == "groq"
    assert [call["provider"] for call in calls] == ["cloudflare", "groq"]


def test_an_empty_reply_falls_over():
    plan = {
        "cloudflare": FakeResponse(200, ok_payload("   ")),
        "groq": FakeResponse(200, ok_payload('{"ok": true}')),
    }
    gw, calls, _ = make_gateway(plan)

    assert gw.chat(MESSAGES, role="advisor").provider == "groq"
    assert [call["provider"] for call in calls] == ["cloudflare", "groq"]


def test_an_unreadable_reply_falls_over():
    plan = {
        "cloudflare": FakeResponse(200, None),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, _, _ = make_gateway(plan)

    assert gw.chat(MESSAGES, role="advisor").provider == "groq"


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_a_configuration_error_still_tries_the_next_provider_and_logs_error(status, caplog):
    plan = {
        "cloudflare": FakeResponse(status, text="bad request"),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, calls, _ = make_gateway(plan)

    with caplog.at_level(logging.DEBUG, logger="decision_mirror.llm"):
        reply = gw.chat(MESSAGES, role="advisor")

    assert reply.provider == "groq"
    assert [call["provider"] for call in calls] == ["cloudflare", "groq"]
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 1
    assert str(status) in errors[0].getMessage()
    assert "check the provider's configuration" in errors[0].getMessage()


def test_a_plain_server_error_is_a_warning_not_an_error(caplog):
    plan = {"cloudflare": FakeResponse(502, text="bad gateway"), "groq": FakeResponse(200, ok_payload())}
    gw, _, _ = make_gateway(plan)

    with caplog.at_level(logging.DEBUG, logger="decision_mirror.llm"):
        gw.chat(MESSAGES, role="advisor")

    assert not [r for r in caplog.records if r.levelno == logging.ERROR]
    assert [r for r in caplog.records if r.levelno == logging.WARNING]


# --------------------------------------------------------------- cooldown


def test_a_rate_limit_honours_the_providers_retry_after():
    plan = {
        "cloudflare": FakeResponse(429, text="slow down", headers={"retry-after": "7"}),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, _, _ = make_gateway(plan)

    gw.chat(MESSAGES, role="advisor")

    assert gw.cooldown("cloudflare") == pytest.approx(7.0)


def test_a_rate_limited_provider_is_skipped_on_the_next_call_until_it_cools():
    plan = {
        "cloudflare": [
            FakeResponse(429, text="slow down", headers={"retry-after": "30"}),
            FakeResponse(200, ok_payload()),
        ],
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, calls, now = make_gateway(plan)

    gw.chat(MESSAGES, role="advisor")
    gw.chat(MESSAGES, role="advisor")
    assert [call["provider"] for call in calls] == ["cloudflare", "groq", "groq"]

    now["t"] += 31
    gw.chat(MESSAGES, role="advisor")
    assert [call["provider"] for call in calls] == ["cloudflare", "groq", "groq", "cloudflare"]


def test_a_daily_quota_rests_the_provider_until_utc_midnight():
    plan = {
        "cloudflare": FakeResponse(
            429, text="you have used your daily quota of requests per day"
        ),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, _, _ = make_gateway(plan)

    gw.chat(MESSAGES, role="advisor")

    assert 60.0 < gw.cooldown("cloudflare") <= 24 * 60 * 60


def test_a_daily_quota_that_states_its_reset_rests_only_that_long():
    plan = {
        "cloudflare": FakeResponse(
            429,
            text='{"error": "tokens per day limit reached, please try again in 16m34s"}',
        ),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, _, _ = make_gateway(plan)

    gw.chat(MESSAGES, role="advisor")

    assert 990.0 < gw.cooldown("cloudflare") < 1010.0


def test_a_server_error_rests_the_provider_for_the_default_cooldown():
    plan = {
        "cloudflare": FakeResponse(500, text="boom"),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, _, _ = make_gateway(plan)

    gw.chat(MESSAGES, role="advisor")

    assert gw.cooldown("cloudflare") == pytest.approx(gateway_module.DEFAULT_COOLDOWN_SECONDS)


def test_an_unreachable_provider_rests_too():
    plan = {
        "cloudflare": httpx.ConnectError("no route"),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, _, _ = make_gateway(plan)

    gw.chat(MESSAGES, role="advisor")

    assert gw.cooldown("cloudflare") == pytest.approx(gateway_module.DEFAULT_COOLDOWN_SECONDS)


# ----------------------------------------------------------- all providers down


def test_every_provider_failing_raises_with_both_errors():
    plan = {
        "cloudflare": FakeResponse(500, text="boom"),
        "groq": FakeResponse(503, text="also down"),
    }
    gw, _, _ = make_gateway(plan)

    with pytest.raises(AllProvidersFailed) as caught:
        gw.chat(MESSAGES, role="advisor")

    assert [error.provider for error in caught.value.errors] == ["cloudflare", "groq"]
    assert [error.status for error in caught.value.errors] == [500, 503]


def test_asking_again_while_everything_cools_says_so_instead_of_calling_out():
    plan = {
        "cloudflare": FakeResponse(500, text="boom"),
        "groq": FakeResponse(500, text="boom"),
    }
    gw, calls, _ = make_gateway(plan)

    with pytest.raises(AllProvidersFailed):
        gw.chat(MESSAGES, role="advisor")
    calls.clear()

    with pytest.raises(AllProvidersFailed) as caught:
        gw.chat(MESSAGES, role="advisor")

    assert calls == []
    assert all("cooling down" in error.reason for error in caught.value.errors)


# ------------------------------------------------------------- configuration


def test_a_missing_key_skips_the_provider_with_one_clear_warning(caplog, monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    environ = {"GROQ_API_KEY": "groq-test-key"}

    with caplog.at_level(logging.DEBUG, logger="decision_mirror.llm"):
        configs = provider_configs(environ=environ)

    assert [config.name for config in configs] == ["groq"]
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "cloudflare" in warnings[0].getMessage()
    assert "CLOUDFLARE_ACCOUNT_ID" in warnings[0].getMessage()


def test_no_keys_at_all_means_the_gateway_is_unavailable(monkeypatch):
    for name in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "GROQ_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    assert gateway_available(environ={}) is False
    assert provider_configs(environ={}) == []


def test_the_default_order_is_cloudflare_then_groq(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER_ORDER", raising=False)
    assert provider_order() == ("cloudflare", "groq")


def test_the_order_comes_from_the_environment_and_rejects_unknown_names(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER_ORDER", "groq, cloudflare")
    assert provider_order() == ("groq", "cloudflare")

    with pytest.raises(ValueError, match="unknown provider"):
        provider_order("groq,kimi")


def test_the_default_models_are_gpt_oss_120b_on_both_providers():
    environ = {
        "CLOUDFLARE_ACCOUNT_ID": "account",
        "CLOUDFLARE_API_TOKEN": "token",
        "GROQ_API_KEY": "key",
    }
    configs = provider_configs(environ=environ)

    assert [(c.name, c.model) for c in configs] == [
        ("cloudflare", "@cf/openai/gpt-oss-120b"),
        ("groq", "openai/gpt-oss-120b"),
    ]
    assert "account" in configs[0].url
    assert model_name(environ=environ) == "@cf/openai/gpt-oss-120b"


# ------------------------------------------------------------------- logging


def test_one_line_per_call_names_role_provider_model_latency_and_usage(caplog):
    plan = {"cloudflare": FakeResponse(200, ok_payload())}
    gw, _, _ = make_gateway(plan)

    with caplog.at_level(logging.DEBUG, logger="decision_mirror.llm"):
        gw.chat(MESSAGES, role="advisor")

    lines = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert len(lines) == 1
    line = lines[0]
    for fragment in ("role=advisor", "provider=cloudflare", "model=gpt-oss-120b",
                     "latency_ms=", "outcome=ok", "total_tokens"):
        assert fragment in line
    assert "private text" not in line


def test_a_failed_provider_logs_no_prompt_text(caplog):
    plan = {
        "cloudflare": FakeResponse(500, text="boom"),
        "groq": FakeResponse(200, ok_payload()),
    }
    gw, _, _ = make_gateway(plan)

    with caplog.at_level(logging.DEBUG, logger="decision_mirror.llm"):
        gw.chat(MESSAGES, role="advisor")

    assert all("private text" not in r.getMessage() for r in caplog.records)


# ------------------------------------------------- the ChatClient the roles use


def test_the_chat_client_returns_text_and_records_who_answered():
    plan = {"cloudflare": FakeResponse(200, ok_payload('{"answer": "final"}'))}
    gw, calls, _ = make_gateway(plan)
    client = GatewayChatClient(gw, role="reading")

    text = client.complete(MESSAGES, temperature=0.0, max_tokens=64)

    assert text == '{"answer": "final"}'
    assert client.last_reply is not None
    assert client.last_reply.provider == "cloudflare"
    assert client.last_reply.model == "gpt-oss-120b"
    assert calls[0]["json"]["response_format"] == {"type": "json_object"}
