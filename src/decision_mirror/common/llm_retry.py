"""D5: retries with backoff for the model clients, and a clean failure.

Every model call in the app goes through one of two clients: the chat client
(``common.llm.ChatClient``, used by Elicitation and the Advisor) or the
extraction client (``extraction.llm_client.LLMClient``, used by the approval
pipeline). A rate limit (429), a timeout, a dropped connection or a 5xx is not
the person's fault and is usually gone a moment later, so each call is retried
a few times with exponential backoff and jitter, honouring ``Retry-After`` when
the provider sends it.

A request the provider will refuse again (400, 401, 403, 422) is not retried:
retrying it only burns quota and delays the error.

When the last attempt still fails with a transient error the caller gets
``RetryExhaustedError``. The services layer turns that into its existing
retryable 503 with ``Retry-After``, the store is left exactly as it was, and the
same request can be sent again.

Nothing here logs, stores or returns prompt text, decision text or the model's
reply. A retry record carries the attempt number, the delay, the HTTP status and
the exception type, and nothing else.

Usage::

    client = RetryingChatClient(GroqChatClient())
    client.complete(messages)  # retried inside

Environment overrides (all optional, seconds except the count):

    DM_LLM_MAX_ATTEMPTS           total attempts, default 4 (1 means no retry)
    DM_LLM_BASE_DELAY_SECONDS     first backoff, default 0.5
    DM_LLM_MAX_DELAY_SECONDS      ceiling for one backoff, default 8
    DM_LLM_MAX_RETRY_AFTER_SECONDS  longest Retry-After we are willing to wait
                                    inside one request, default 30
"""

from __future__ import annotations

import os
import random
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Sequence

try:  # httpx ships with the Groq SDK; the fallback keeps the module importable
    from httpx import ConnectError as _ConnectError
    from httpx import TimeoutException as _TimeoutException
except Exception:  # pragma: no cover - only on a broken install
    _ConnectError = ()  # type: ignore[assignment]
    _TimeoutException = ()  # type: ignore[assignment]


DEFAULT_MAX_ATTEMPTS = 4
DEFAULT_BASE_DELAY = 0.5
DEFAULT_MAX_DELAY = 8.0
DEFAULT_MAX_RETRY_AFTER = 30.0

# Statuses worth another attempt. Everything in the 5xx range is included too.
_RETRYABLE_STATUS = frozenset({408, 425, 429})

ENV_MAX_ATTEMPTS = "DM_LLM_MAX_ATTEMPTS"
ENV_BASE_DELAY = "DM_LLM_BASE_DELAY_SECONDS"
ENV_MAX_DELAY = "DM_LLM_MAX_DELAY_SECONDS"
ENV_MAX_RETRY_AFTER = "DM_LLM_MAX_RETRY_AFTER_SECONDS"


class RetryExhaustedError(RuntimeError):
    """A transient failure survived every attempt.

    Carries the attempt count, the last HTTP status (when there was one) and
    the last exception type. It never carries the request or reply text.
    """

    def __init__(
        self,
        *,
        description: str,
        attempts: int,
        last_error: BaseException,
        status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        self.description = description
        self.attempts = attempts
        self.last_error_type = type(last_error).__name__
        self.status = status
        self.retry_after = retry_after
        message = (
            f"{description} failed after {attempts} attempt"
            f"{'' if attempts == 1 else 's'}: {self.last_error_type}"
        )
        if status is not None:
            message += f" (status {status})"
        super().__init__(message)


@dataclass(frozen=True)
class RetryRecord:
    """One retry decision, safe to log: no prompt, no reply, no user text."""

    attempt: int
    delay: float
    status: int | None
    error_type: str
    retry_after: float | None = None


@dataclass(frozen=True)
class RetryPolicy:
    """How many attempts, how long between them, and when to give up."""

    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    base_delay: float = DEFAULT_BASE_DELAY
    max_delay: float = DEFAULT_MAX_DELAY
    jitter_ratio: float = 0.25
    max_retry_after: float = DEFAULT_MAX_RETRY_AFTER

    def __post_init__(self) -> None:
        if isinstance(self.max_attempts, bool) or not isinstance(
            self.max_attempts, int
        ):
            raise ValueError("max_attempts must be an integer")
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.base_delay < 0:
            raise ValueError("base_delay must not be negative")
        if self.max_delay < 0:
            raise ValueError("max_delay must not be negative")
        if self.max_delay < self.base_delay:
            raise ValueError("max_delay must not be smaller than base_delay")
        if not 0.0 <= self.jitter_ratio < 1.0:
            raise ValueError("jitter_ratio must be in [0, 1)")
        if self.max_retry_after < 0:
            raise ValueError("max_retry_after must not be negative")

    def delay_for(
        self,
        attempt: int,
        *,
        retry_after: float | None = None,
        rng: random.Random | None = None,
    ) -> float | None:
        """Seconds to wait before the next attempt, or None to stop now.

        ``attempt`` is the attempt that just failed (1 for the first). The
        provider's own ``Retry-After`` wins when it is within
        ``max_retry_after``; a longer one ends the request instead of parking
        the user's request in a sleep.
        """
        if retry_after is not None:
            if retry_after > self.max_retry_after:
                return None
            return max(0.0, retry_after)
        delay = min(self.max_delay, self.base_delay * (2 ** (attempt - 1)))
        if self.jitter_ratio:
            source = rng or random
            delay *= source.uniform(1.0 - self.jitter_ratio, 1.0 + self.jitter_ratio)
        return max(0.0, min(self.max_delay, delay))


DEFAULT_POLICY = RetryPolicy()


def _number_from_env(name: str, default: float, *, integer: bool = False) -> Any:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw) if integer else float(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be a number, got {raw!r}") from error
    return value


def retry_policy_from_env() -> RetryPolicy:
    """Build the policy from ``DM_LLM_*``, failing loudly on a bad value."""
    return RetryPolicy(
        max_attempts=_number_from_env(
            ENV_MAX_ATTEMPTS, DEFAULT_MAX_ATTEMPTS, integer=True
        ),
        base_delay=_number_from_env(ENV_BASE_DELAY, DEFAULT_BASE_DELAY),
        max_delay=_number_from_env(ENV_MAX_DELAY, DEFAULT_MAX_DELAY),
        max_retry_after=_number_from_env(
            ENV_MAX_RETRY_AFTER, DEFAULT_MAX_RETRY_AFTER
        ),
    )


def status_code_of(error: BaseException) -> int | None:
    """The HTTP status on a provider error, whatever SDK raised it."""
    for holder in (error, getattr(error, "response", None)):
        value = getattr(holder, "status_code", None)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def is_transient(error: BaseException) -> bool:
    """True for a failure that may pass on the next attempt."""
    if isinstance(error, RetryExhaustedError):
        return False
    status = status_code_of(error)
    if status is not None:
        return status in _RETRYABLE_STATUS or 500 <= status <= 599
    return isinstance(
        error, (TimeoutError, ConnectionError, _TimeoutException, _ConnectError)
    )


def retry_after_seconds(error: BaseException) -> float | None:
    """The provider's ``Retry-After`` in seconds, if it sent a usable one."""
    direct = getattr(error, "retry_after", None)
    if isinstance(direct, (int, float)) and not isinstance(direct, bool):
        return max(0.0, float(direct))
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    try:
        value = headers.get("retry-after")
    except Exception:  # pragma: no cover - odd header containers
        return None
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        pass
    try:
        moment = parsedate_to_datetime(str(value))
    except (TypeError, ValueError, OverflowError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return max(0.0, (moment - datetime.now(timezone.utc)).total_seconds())


def call_with_retry(
    operation: Callable[[], Any],
    *,
    policy: RetryPolicy | None = None,
    description: str = "model call",
    sleep: Callable[[float], None] = time.sleep,
    rng: random.Random | None = None,
    on_retry: Callable[[RetryRecord], None] | None = None,
    on_attempt: Callable[[int], None] | None = None,
) -> Any:
    """Run ``operation`` until it succeeds, a retry is pointless, or we give up.

    A non-transient failure is raised unchanged on the first attempt. A
    transient one is retried per ``policy``; when attempts run out the caller
    gets ``RetryExhaustedError`` chained to the last provider error.
    """
    chosen = policy or DEFAULT_POLICY
    attempt = 0
    while True:
        attempt += 1
        if on_attempt is not None:
            on_attempt(attempt)
        try:
            return operation()
        except Exception as error:
            if not is_transient(error):
                raise
            if attempt >= chosen.max_attempts:
                raise RetryExhaustedError(
                    description=description,
                    attempts=attempt,
                    last_error=error,
                    status=status_code_of(error),
                    retry_after=retry_after_seconds(error),
                ) from error
            retry_after = retry_after_seconds(error)
            delay = chosen.delay_for(attempt, retry_after=retry_after, rng=rng)
            if delay is None:
                raise RetryExhaustedError(
                    description=description,
                    attempts=attempt,
                    last_error=error,
                    status=status_code_of(error),
                    retry_after=retry_after,
                ) from error
            if on_retry is not None:
                on_retry(
                    RetryRecord(
                        attempt=attempt,
                        delay=delay,
                        status=status_code_of(error),
                        error_type=type(error).__name__,
                        retry_after=retry_after,
                    )
                )
            sleep(delay)


class _RetryingClient:
    """Shared plumbing: policy, sleeper, jitter source, attempt counter."""

    _description = "model call"

    def __init__(
        self,
        client: Any,
        *,
        policy: RetryPolicy | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
        on_retry: Callable[[RetryRecord], None] | None = None,
    ) -> None:
        self._client = client
        self.policy = policy or DEFAULT_POLICY
        self._sleep = sleep
        self._rng = rng
        self._on_retry = on_retry
        # Diagnostics for tests and scripts: attempts used by the most recent
        # call, and the retry decisions it made. One client is shared across
        # requests, so concurrent calls interleave these; nothing in the
        # request path reads them.
        self.last_attempts = 0
        self.last_retries: list[RetryRecord] = []

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._client, name)

    def _run(self, operation: Callable[[], Any], description: str) -> Any:
        self.last_retries = []
        self.last_attempts = 0

        def remember(record: RetryRecord) -> None:
            self.last_retries.append(record)
            if self._on_retry is not None:
                self._on_retry(record)

        def note_attempt(attempt: int) -> None:
            self.last_attempts = attempt

        return call_with_retry(
            operation,
            policy=self.policy,
            description=description,
            sleep=self._sleep,
            rng=self._rng,
            on_retry=remember,
            on_attempt=note_attempt,
        )


class RetryingChatClient(_RetryingClient):
    """A ``ChatClient`` that retries transient failures. Drops in anywhere."""

    _description = "chat model call"

    def complete(
        self,
        messages: Sequence[Any],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        def call() -> str:
            return self._client.complete(
                messages, temperature=temperature, max_tokens=max_tokens
            )

        return self._run(call, self._description)


class RetryingExtractionClient(_RetryingClient):
    """An extraction ``LLMClient`` (prompt + request in, ``Completion`` out)."""

    _description = "extraction model call"

    def complete(self, prompt: str, request: dict[str, Any]) -> Any:
        def call() -> Any:
            return self._client.complete(prompt, request)

        return self._run(call, self._description)
