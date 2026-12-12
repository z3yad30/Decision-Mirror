"""D5: the retry layer on its own, with no network and no real sleeping."""

from __future__ import annotations

import random

import pytest

from decision_mirror.common.llm import FakeChatClient
from decision_mirror.common.llm_retry import (
    DEFAULT_MAX_ATTEMPTS,
    ENV_BASE_DELAY,
    ENV_MAX_ATTEMPTS,
    ENV_MAX_DELAY,
    ENV_MAX_RETRY_AFTER,
    RetryExhaustedError,
    RetryPolicy,
    RetryRecord,
    RetryingChatClient,
    RetryingExtractionClient,
    call_with_retry,
    is_transient,
    retry_after_seconds,
    retry_policy_from_env,
    status_code_of,
)
from decision_mirror.extraction.llm_client import Completion, MockClient

SECRET = "my manager offered me a role and I said nothing yet"


def groq_error(kind: str, status: int, *, retry_after: str | None = None):
    """Build a real Groq SDK error the way the provider raises it."""
    import groq
    from httpx import Request, Response

    headers = {} if retry_after is None else {"retry-after": retry_after}
    response = Response(status, headers=headers, request=Request("POST", "https://api.groq.com"))
    classes = {
        "rate_limit": groq.RateLimitError,
        "bad_request": groq.BadRequestError,
        "unauthorized": groq.AuthenticationError,
        "server": groq.InternalServerError,
        "unavailable": groq.InternalServerError,
    }
    body = {"error": {"message": kind}}
    return classes[kind](
        f"{kind} while handling: {SECRET}", response=response, body=body
    )


def rate_limit(retry_after: str | None = "0"):
    return groq_error("rate_limit", 429, retry_after=retry_after)


class Sleeper:
    """Records the delays instead of waiting for them."""

    def __init__(self):
        self.delays: list[float] = []

    def __call__(self, delay: float) -> None:
        self.delays.append(delay)


# --------------------------------------------------------------- the policy


def test_policy_rejects_values_that_cannot_work():
    with pytest.raises(ValueError):
        RetryPolicy(max_attempts=0)
    with pytest.raises(ValueError):
        RetryPolicy(max_attempts=2.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        RetryPolicy(base_delay=2.0, max_delay=1.0)
    with pytest.raises(ValueError):
        RetryPolicy(jitter_ratio=1.0)
    with pytest.raises(ValueError):
        RetryPolicy(base_delay=-1.0)


def test_backoff_doubles_and_stops_at_the_ceiling():
    policy = RetryPolicy(max_attempts=5, base_delay=0.5, max_delay=2.0, jitter_ratio=0.0)
    delays = [policy.delay_for(attempt) for attempt in range(1, 5)]
    assert delays == [0.5, 1.0, 2.0, 2.0]


def test_jitter_stays_inside_its_band():
    policy = RetryPolicy(base_delay=1.0, max_delay=10.0, jitter_ratio=0.25)
    rng = random.Random(7)
    delays = [policy.delay_for(1, rng=rng) for _ in range(50)]
    assert all(0.75 <= delay <= 1.25 for delay in delays)
    assert len(set(delays)) > 1  # it really does move


def test_the_providers_retry_after_wins_until_it_is_too_long():
    policy = RetryPolicy(base_delay=0.5, max_delay=8.0, max_retry_after=30.0)
    assert policy.delay_for(1, retry_after=2.0) == 2.0
    assert policy.delay_for(1, retry_after=0.0) == 0.0
    # A minute-long wait is not worth holding the person's request open.
    assert policy.delay_for(1, retry_after=60.0) is None


# -------------------------------------------------------- what gets retried


def test_transient_failures_are_the_ones_worth_another_attempt():
    assert is_transient(rate_limit())
    assert is_transient(groq_error("server", 500))
    assert is_transient(groq_error("unavailable", 503))
    assert is_transient(TimeoutError("took too long"))
    assert is_transient(ConnectionError("reset"))
    assert is_transient(_status_error(408))
    assert is_transient(_status_error(425))


def test_a_bad_request_is_not_retried():
    assert not is_transient(groq_error("bad_request", 400))
    assert not is_transient(groq_error("unauthorized", 401))
    assert not is_transient(_status_error(403))
    assert not is_transient(_status_error(422))
    assert not is_transient(ValueError("not a model problem"))


def test_an_exhausted_retry_is_not_retried_again():
    exhausted = RetryExhaustedError(
        description="model call", attempts=4, last_error=rate_limit(), status=429
    )
    assert not is_transient(exhausted)


def _status_error(status: int) -> Exception:
    class WithStatus(Exception):
        pass

    error = WithStatus("plain exception with a status")
    error.status_code = status  # type: ignore[attr-defined]
    return error


def test_status_and_retry_after_are_read_from_the_provider_error():
    assert status_code_of(rate_limit()) == 429
    assert status_code_of(TimeoutError("no status")) is None
    assert retry_after_seconds(rate_limit("3")) == 3.0
    assert retry_after_seconds(rate_limit(None)) is None
    assert retry_after_seconds(rate_limit("not a number")) is None
    assert retry_after_seconds(TimeoutError("no response")) is None


def test_retry_after_accepts_an_http_date():
    from email.utils import format_datetime
    from datetime import datetime, timedelta, timezone

    moment = datetime.now(timezone.utc) + timedelta(seconds=20)
    header = format_datetime(moment, usegmt=True)
    seconds = retry_after_seconds(rate_limit(header))
    assert seconds is not None and 10.0 <= seconds <= 25.0


# ------------------------------------------------------------ the retry loop


def test_a_transient_failure_is_retried_and_then_succeeds():
    sleeper = Sleeper()
    attempts: list[int] = []
    calls = {"n": 0}

    def operation() -> str:
        calls["n"] += 1
        if calls["n"] < 3:
            raise rate_limit("1")
        return "the answer"

    result = call_with_retry(
        operation,
        policy=RetryPolicy(max_attempts=4, max_retry_after=30.0),
        sleep=sleeper,
        on_attempt=attempts.append,
    )

    assert result == "the answer"
    assert calls["n"] == 3
    assert attempts == [1, 2, 3]
    assert sleeper.delays == [1.0, 1.0]  # the provider asked for one second each time


def test_a_bad_request_raises_at_once_with_the_provider_error():
    sleeper = Sleeper()
    calls = {"n": 0}

    def operation() -> str:
        calls["n"] += 1
        raise groq_error("bad_request", 400)

    with pytest.raises(Exception) as caught:
        call_with_retry(operation, sleep=sleeper)

    assert calls["n"] == 1
    assert sleeper.delays == []
    assert status_code_of(caught.value) == 400


def test_giving_up_says_how_many_attempts_and_leaks_no_text():
    sleeper = Sleeper()
    records: list[RetryRecord] = []

    def operation() -> str:
        raise rate_limit("0")

    with pytest.raises(RetryExhaustedError) as caught:
        call_with_retry(
            operation,
            policy=RetryPolicy(max_attempts=3, base_delay=0.5, jitter_ratio=0.0),
            sleep=sleeper,
            on_retry=records.append,
            description="chat model call",
        )

    error = caught.value
    assert error.attempts == 3
    assert error.status == 429
    assert error.last_error_type == "RateLimitError"
    assert "chat model call" in str(error)
    assert SECRET not in str(error)
    assert isinstance(error.__cause__, Exception)
    assert len(sleeper.delays) == 2  # one wait between each pair of attempts
    assert [record.attempt for record in records] == [1, 2]
    assert [record.status for record in records] == [429, 429]


def test_a_retry_after_longer_than_we_accept_ends_the_request_at_once():
    sleeper = Sleeper()

    def operation() -> str:
        raise rate_limit("120")

    with pytest.raises(RetryExhaustedError) as caught:
        call_with_retry(
            operation,
            policy=RetryPolicy(max_attempts=4, max_retry_after=30.0),
            sleep=sleeper,
        )

    assert caught.value.attempts == 1
    assert sleeper.delays == []


def test_one_attempt_means_no_retry():
    sleeper = Sleeper()
    calls = {"n": 0}

    def operation() -> str:
        calls["n"] += 1
        raise rate_limit("0")

    with pytest.raises(RetryExhaustedError):
        call_with_retry(operation, policy=RetryPolicy(max_attempts=1), sleep=sleeper)

    assert calls["n"] == 1
    assert sleeper.delays == []


# ------------------------------------------------------------- the wrappers


def test_the_chat_wrapper_behaves_like_the_client_it_wraps():
    inner = FakeChatClient(["first question?"])
    wrapper = RetryingChatClient(inner)
    messages = [{"role": "user", "content": SECRET}]

    assert wrapper.complete(messages, temperature=0.2, max_tokens=64) == "first question?"
    assert inner.calls[0]["temperature"] == 0.2
    assert inner.calls[0]["max_tokens"] == 64
    assert wrapper.last_attempts == 1
    assert wrapper.last_retries == []


def test_the_chat_wrapper_retries_a_rate_limit_without_losing_the_messages():
    sleeper = Sleeper()

    class OnceLimited:
        def __init__(self):
            self.calls: list[list[dict]] = []

        def complete(self, messages, *, temperature=None, max_tokens=None):
            self.calls.append([dict(message) for message in messages])
            if len(self.calls) == 1:
                raise rate_limit("0")
            return "What outcome matters most to you?"

    inner = OnceLimited()
    wrapper = RetryingChatClient(inner, sleep=sleeper)
    messages = [{"role": "user", "content": SECRET}]

    assert wrapper.complete(messages) == "What outcome matters most to you?"
    assert len(inner.calls) == 2
    assert inner.calls[0] == inner.calls[1]  # the same request, sent again
    assert wrapper.last_attempts == 2
    assert [record.attempt for record in wrapper.last_retries] == [1]


def test_the_chat_wrapper_exposes_the_model_and_other_attributes():
    class WithModel:
        model = "openai/gpt-oss-120b"

        def complete(self, messages, *, temperature=None, max_tokens=None):
            return "ok"

    wrapper = RetryingChatClient(WithModel())
    assert wrapper.model == "openai/gpt-oss-120b"
    assert wrapper.complete([{"role": "user", "content": "hi"}]) == "ok"


def test_the_extraction_wrapper_returns_the_completion_and_retries():
    sleeper = Sleeper()
    inner = MockClient()
    wrapper = RetryingExtractionClient(inner, sleep=sleeper)
    request = {"decision_id": "D1", "decision_text": SECRET}
    result = wrapper.complete("prompt", request)
    assert isinstance(result, Completion)
    assert wrapper.last_attempts == 1

    class OnceLimited(MockClient):
        calls = 0

        def complete(self, prompt, request):
            type(self).calls += 1
            if type(self).calls == 1:
                raise rate_limit("0")
            return super().complete(prompt, request)

    retried = RetryingExtractionClient(OnceLimited(), sleep=sleeper)
    assert isinstance(retried.complete("prompt", request), Completion)
    assert retried.last_attempts == 2


# ----------------------------------------------------------------- env wiring


def test_policy_defaults_without_environment(monkeypatch):
    for name in (ENV_MAX_ATTEMPTS, ENV_BASE_DELAY, ENV_MAX_DELAY, ENV_MAX_RETRY_AFTER):
        monkeypatch.delenv(name, raising=False)
    policy = retry_policy_from_env()
    assert policy.max_attempts == DEFAULT_MAX_ATTEMPTS
    assert policy.base_delay == 0.5
    assert policy.max_delay == 8.0
    assert policy.max_retry_after == 30.0


def test_policy_reads_the_environment(monkeypatch):
    monkeypatch.setenv(ENV_MAX_ATTEMPTS, "6")
    monkeypatch.setenv(ENV_BASE_DELAY, "0.25")
    monkeypatch.setenv(ENV_MAX_DELAY, "4")
    monkeypatch.setenv(ENV_MAX_RETRY_AFTER, "15")
    policy = retry_policy_from_env()
    assert (policy.max_attempts, policy.base_delay, policy.max_delay) == (6, 0.25, 4.0)
    assert policy.max_retry_after == 15.0


def test_a_bad_environment_value_fails_loudly(monkeypatch):
    monkeypatch.setenv(ENV_MAX_ATTEMPTS, "lots")
    with pytest.raises(ValueError) as caught:
        retry_policy_from_env()
    assert ENV_MAX_ATTEMPTS in str(caught.value)
