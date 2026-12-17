"""The only code allowed to talk to a model provider.

Every model call in this project goes through this module: the roles, the
extraction pipeline and the scripts. Nothing else imports a provider SDK, names
a provider URL or reads a provider key, and a test fails if one does.

Two providers serve the same model, `gpt-oss-120b`:

* Cloudflare Workers AI, primary by default (`LLM_PROVIDER_ORDER`).
* Groq, the fallback.

Both are called through their OpenAI-compatible chat endpoint, so one request
shape and one reply shape cover them, and a reasoning model's separate reasoning
output never reaches a role: only the final answer does.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping, Protocol, Sequence

import httpx
from dotenv import load_dotenv

logger = logging.getLogger("decision_mirror.llm")

DEFAULT_ORDER = ("cloudflare", "groq")
DEFAULT_MODELS = {
    "cloudflare": "@cf/openai/gpt-oss-120b",
    "groq": "openai/gpt-oss-120b",
}
CLOUDFLARE_BASE = "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/chat/completions"
GROQ_BASE = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_TIMEOUT_SECONDS = 60.0
# gpt-oss-120b is a reasoning model: its reasoning is billed as output tokens
# and, on Cloudflare, the default budget of 256 is spent entirely on reasoning,
# which leaves an empty answer. Reasoning length also varies with the prompt,
# so the default leaves generous room to think and still answer (measured:
# 1.4k-1.5k output tokens for a 120-word reading on Cloudflare).
DEFAULT_MAX_TOKENS = 8192
DEFAULT_REASONING_EFFORT = "medium"
DEFAULT_COOLDOWN_SECONDS = 60.0
# A daily quota does not reset in a minute; a provider that says it is out for
# the day is left alone until the next UTC midnight.
DAILY_QUOTA_MARKERS = ("daily", "per day", "quota", "tokens per day", "requests per day")


class Message(Protocol):
    role: str
    content: str


@dataclass(frozen=True)
class ProviderReply:
    """One reply, normalised across providers."""

    text: str
    provider: str
    model: str
    latency_ms: int
    usage: dict[str, int] | None = None
    finish_reason: str | None = None


class ProviderError(RuntimeError):
    """One provider could not answer. The gateway decides what happens next."""

    def __init__(
        self,
        provider: str,
        reason: str,
        *,
        status: int | None = None,
        retry_after: float | None = None,
        daily_quota: bool = False,
    ) -> None:
        self.provider = provider
        self.reason = reason
        self.status = status
        self.status_code = status
        self.retry_after = retry_after
        self.daily_quota = daily_quota
        super().__init__(f"{provider}: {reason}")


class AllProvidersFailed(RuntimeError):
    """Every provider in the order failed; the caller answers with a 503."""

    def __init__(self, errors: Sequence[ProviderError]) -> None:
        self.errors = tuple(errors)
        super().__init__("no model provider could answer")


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    url: str
    api_key: str
    model: str


def _clean(value: str | None) -> str:
    return (value or "").strip()


def provider_order(value: str | None = None) -> tuple[str, ...]:
    """The order to try, from `LLM_PROVIDER_ORDER` (default cloudflare, groq)."""
    raw = _clean(value if value is not None else os.getenv("LLM_PROVIDER_ORDER"))
    if not raw:
        return DEFAULT_ORDER
    names = tuple(part.strip().lower() for part in raw.split(",") if part.strip())
    unknown = [name for name in names if name not in DEFAULT_MODELS]
    if unknown:
        raise ValueError(
            "LLM_PROVIDER_ORDER names an unknown provider: " + ", ".join(unknown)
        )
    return names or DEFAULT_ORDER


def provider_configs(
    order: Sequence[str] | None = None, environ: Mapping[str, str] | None = None
) -> list[ProviderConfig]:
    """The providers that have keys, in order. A missing key is skipped once."""
    load_dotenv()
    env = environ if environ is not None else os.environ
    configs: list[ProviderConfig] = []
    for name in order or provider_order(env.get("LLM_PROVIDER_ORDER")):
        if name == "cloudflare":
            account = _clean(env.get("CLOUDFLARE_ACCOUNT_ID"))
            token = _clean(env.get("CLOUDFLARE_API_TOKEN"))
            if not account or not token:
                logger.warning(
                    "provider cloudflare is skipped: set CLOUDFLARE_ACCOUNT_ID and "
                    "CLOUDFLARE_API_TOKEN to use it"
                )
                continue
            configs.append(
                ProviderConfig(
                    name="cloudflare",
                    url=CLOUDFLARE_BASE.format(account_id=account),
                    api_key=token,
                    model=_clean(env.get("CLOUDFLARE_MODEL")) or DEFAULT_MODELS["cloudflare"],
                )
            )
        elif name == "groq":
            key = _clean(env.get("GROQ_API_KEY"))
            if not key:
                logger.warning(
                    "provider groq is skipped: set GROQ_API_KEY to use it"
                )
                continue
            configs.append(
                ProviderConfig(
                    name="groq",
                    url=GROQ_BASE,
                    api_key=key,
                    model=_clean(env.get("GROQ_MODEL")) or DEFAULT_MODELS["groq"],
                )
            )
    return configs


def gateway_available(environ: Mapping[str, str] | None = None) -> bool:
    """True when at least one provider has the keys it needs."""
    return bool(provider_configs(environ=environ))


def model_name(environ: Mapping[str, str] | None = None) -> str:
    """The model the first configured provider will use."""
    configs = provider_configs(environ=environ)
    if configs:
        return configs[0].model
    return DEFAULT_MODELS["cloudflare"]


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


def _daily_quota(body: str) -> bool:
    lowered = body.lower()
    return any(marker in lowered for marker in DAILY_QUOTA_MARKERS)


def _seconds_until_utc_midnight(now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    tomorrow = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return max(1.0, (tomorrow - now).total_seconds())


class Gateway:
    """One entry point for every model call, with failover and cooldown."""

    def __init__(
        self,
        configs: Sequence[ProviderConfig] | None = None,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:
        self._configs = list(configs) if configs is not None else provider_configs()
        self._timeout = timeout
        self._sleep = sleep
        self._clock = clock
        self._client_factory = client_factory or httpx.Client
        self._cooldown_until: dict[str, float] = {}
        self._cooldown_reason: dict[str, str] = {}

    @property
    def providers(self) -> tuple[str, ...]:
        return tuple(config.name for config in self._configs)

    def available(self) -> list[ProviderConfig]:
        """The providers that are not cooling down, in order."""
        now = self._clock()
        return [
            config
            for config in self._configs
            if self._cooldown_until.get(config.name, 0.0) <= now
        ]

    def cooldown(self, name: str) -> float:
        return max(0.0, self._cooldown_until.get(name, 0.0) - self._clock())

    def _cool(self, name: str, seconds: float, reason: str) -> None:
        until = self._clock() + seconds
        if until > self._cooldown_until.get(name, 0.0):
            self._cooldown_until[name] = until
            self._cooldown_reason[name] = reason

    def _call(
        self,
        config: ProviderConfig,
        messages: Sequence[Mapping[str, str]],
        temperature: float,
        max_tokens: int | None,
        json_mode: bool,
        reasoning_effort: str | None,
    ) -> ProviderReply:
        payload: dict[str, Any] = {
            "model": config.model,
            "messages": list(messages),
            "temperature": temperature,
        }
        payload["max_tokens"] = max_tokens or DEFAULT_MAX_TOKENS
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        payload["reasoning_effort"] = reasoning_effort or DEFAULT_REASONING_EFFORT
        started = self._clock()
        try:
            with self._client_factory(timeout=self._timeout) as client:
                response = client.post(
                    config.url,
                    headers={
                        "Authorization": f"Bearer {config.api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
        except httpx.TimeoutException as error:
            raise ProviderError(config.name, f"timeout: {error}") from error
        except httpx.HTTPError as error:
            raise ProviderError(config.name, f"network: {error}") from error
        latency_ms = int((self._clock() - started) * 1000)
        if response.status_code >= 400:
            body = response.text[:400]
            retry_after = _retry_after(response)
            daily = response.status_code == 429 and _daily_quota(body)
            raise ProviderError(
                config.name,
                f"status {response.status_code}: {body}",
                status=response.status_code,
                retry_after=retry_after,
                daily_quota=daily,
            )
        try:
            data = response.json()
        except ValueError as error:
            raise ProviderError(config.name, "unreadable reply: not JSON") from error
        try:
            choice = data["choices"][0]
            content = choice["message"].get("content")
        except (KeyError, IndexError, TypeError, AttributeError) as error:
            raise ProviderError(config.name, "unreadable reply: no message") from error
        if not isinstance(content, str) or not content.strip():
            raise ProviderError(config.name, "empty reply")
        usage = data.get("usage") or None
        if usage is not None:
            usage = {
                key: int(value)
                for key, value in usage.items()
                if isinstance(value, int)
            }
        return ProviderReply(
            text=content,
            provider=config.name,
            model=str(data.get("model") or config.model),
            latency_ms=latency_ms,
            usage=usage,
            finish_reason=choice.get("finish_reason"),
        )

    def chat(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        role: str = "unknown",
        temperature: float = 0.0,
        max_tokens: int | None = None,
        json_mode: bool = False,
        reasoning_effort: str | None = None,
    ) -> ProviderReply:
        """Ask the providers in order and return the first usable reply."""
        errors: list[ProviderError] = []
        for config in self.available():
            try:
                reply = self._call(
                    config, messages, temperature, max_tokens, json_mode, reasoning_effort
                )
            except ProviderError as error:
                errors.append(error)
                self._handle(error)
                continue
            logger.info(
                "model call role=%s provider=%s model=%s latency_ms=%s "
                "usage=%s outcome=ok",
                role,
                reply.provider,
                reply.model,
                reply.latency_ms,
                reply.usage or {},
            )
            _remember(reply)
            return reply
        if not errors:
            raise AllProvidersFailed(
                [
                    ProviderError(
                        name,
                        "cooling down: " + self._cooldown_reason.get(name, "recent failure"),
                    )
                    for name in self.providers
                ]
            )
        raise AllProvidersFailed(errors)

    def _handle(self, error: ProviderError) -> None:
        """Log the failure and put the provider on cooldown where it applies."""
        if error.status in {400, 401, 403, 404}:
            logger.error(
                "model call provider=%s failed with status %s (%s); check the "
                "provider's configuration: its key, its account id, its model "
                "name and its permissions",
                error.provider,
                error.status,
                error.reason,
            )
        else:
            logger.warning(
                "model call provider=%s failed: %s", error.provider, error.reason
            )
        if error.status == 429:
            seconds = (
                _seconds_until_utc_midnight()
                if error.daily_quota
                else (error.retry_after or DEFAULT_COOLDOWN_SECONDS)
            )
            self._cool(error.provider, seconds, "rate limited")
        elif error.status is not None and error.status >= 500:
            self._cool(
                error.provider, error.retry_after or DEFAULT_COOLDOWN_SECONDS, "server error"
            )
        elif error.status is None:
            self._cool(
                error.provider, error.retry_after or DEFAULT_COOLDOWN_SECONDS, "unreachable"
            )


# The reply the current thread last received, so the code that stores a result
# can record which provider and model actually produced it.
_recent = threading.local()


def _remember(reply: ProviderReply) -> None:
    _recent.reply = reply


def last_reply() -> ProviderReply | None:
    """The reply this thread received most recently, if any."""
    return getattr(_recent, "reply", None)


def last_provider() -> str | None:
    """The provider that answered this thread's most recent call."""
    reply = last_reply()
    return reply.provider if reply is not None else None


def last_model() -> str | None:
    """The model that answered this thread's most recent call."""
    reply = last_reply()
    return reply.model if reply is not None else None


_gateway: Gateway | None = None


def gateway() -> Gateway:
    """The process's gateway, built once from the environment."""
    global _gateway
    if _gateway is None:
        _gateway = Gateway()
    return _gateway


def configure_gateway(value: Gateway | None) -> None:
    """Point the module at another gateway (tests, scripts)."""
    global _gateway
    _gateway = value


@dataclass
class ChatReply:
    """The last reply, so a caller can store which provider answered."""

    text: str
    provider: str | None = None
    model: str | None = None
    latency_ms: int | None = None
    usage: dict[str, int] | None = None


class GatewayChatClient:
    """The ChatClient the roles use: text in, text out, provider recorded."""

    def __init__(self, model_gateway: Gateway | None = None, *, role: str = "chat") -> None:
        self._gateway = model_gateway
        self._role = role
        self.last_reply: ChatReply | None = None

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        reply = (self._gateway or gateway()).chat(
            messages,
            role=self._role,
            temperature=0.0 if temperature is None else temperature,
            max_tokens=max_tokens,
            json_mode=True,
        )
        self.last_reply = ChatReply(
            text=reply.text,
            provider=reply.provider,
            model=reply.model,
            latency_ms=reply.latency_ms,
            usage=reply.usage,
        )
        return reply.text
