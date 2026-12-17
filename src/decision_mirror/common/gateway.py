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
import re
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
# Per-role overrides: LLM_PROVIDER_ORDER_<ROLE> and LLM_REASONING_EFFORT_<ROLE>.
ROLE_ENV_SUFFIX = {
    "elicitation": "ELICITATION",
    "advisor": "ADVISOR",
    "ranker": "RANKER",
    "describer": "DESCRIBER",
    "extraction": "EXTRACTION",
}
# Extraction's prompt was evaluated on Groq only, so that is where it goes
# unless an environment variable says otherwise.
ROLE_DEFAULT_ORDER = {"extraction": ("groq", "cloudflare")}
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


def _role_suffix(role: str | None) -> str | None:
    return ROLE_ENV_SUFFIX.get((role or "").strip().lower())


def _parse_order(raw: str) -> tuple[str, ...]:
    names = tuple(part.strip().lower() for part in raw.split(",") if part.strip())
    unknown = [name for name in names if name not in DEFAULT_MODELS]
    if unknown:
        raise ValueError(
            "LLM_PROVIDER_ORDER names an unknown provider: " + ", ".join(unknown)
        )
    return names or DEFAULT_ORDER


def provider_order(value: str | None = None, role: str | None = None) -> tuple[str, ...]:
    """The order to try for one role.

    Precedence: an explicit value, then ``LLM_PROVIDER_ORDER_<ROLE>``, then the
    global ``LLM_PROVIDER_ORDER``, then the role's own default (extraction goes
    to Groq first), then cloudflare, groq.
    """
    if value is not None:
        return _parse_order(value)
    suffix = _role_suffix(role)
    if suffix:
        role_value = _clean(os.getenv(f"LLM_PROVIDER_ORDER_{suffix}"))
        if role_value:
            return _parse_order(role_value)
    raw = _clean(os.getenv("LLM_PROVIDER_ORDER"))
    if raw:
        return _parse_order(raw)
    default = ROLE_DEFAULT_ORDER.get((role or "").strip().lower())
    if default:
        return default
    return DEFAULT_ORDER


def reasoning_effort_for(role: str | None) -> str | None:
    """``LLM_REASONING_EFFORT_<ROLE>``, or None to use the default."""
    suffix = _role_suffix(role)
    if not suffix:
        return None
    return _clean(os.getenv(f"LLM_REASONING_EFFORT_{suffix}")) or None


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


def _normalise_usage(usage: Any) -> dict[str, Any] | None:
    """Token counts from either provider, keeping the nested detail blocks.

    Groq reports ``completion_tokens_details.reasoning_tokens`` and Cloudflare
    reports ``neurons``; keeping them lets a caller see what reasoning cost.
    """
    if not isinstance(usage, dict):
        return None
    clean: dict[str, Any] = {}
    for key, value in usage.items():
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            clean[key] = value
        elif isinstance(value, float):
            clean[key] = value
        elif isinstance(value, dict):
            nested = {
                inner: inner_value
                for inner, inner_value in value.items()
                if isinstance(inner_value, (int, float)) and not isinstance(inner_value, bool)
            }
            if nested:
                clean[key] = nested
    return clean or None


_TRY_AGAIN = re.compile(r"try again in (?:([0-9.]+)m)?([0-9.]+)s", re.IGNORECASE)


def _quota_reset_seconds(body: str) -> float | None:
    """The reset time a quota message states, e.g. "try again in 16m34s"."""
    match = _TRY_AGAIN.search(body or "")
    if match is None:
        return None
    minutes = float(match.group(1) or 0.0)
    seconds = float(match.group(2))
    return minutes * 60.0 + seconds


def _seconds_until_utc_midnight(now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    tomorrow = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return max(1.0, (tomorrow - now).total_seconds())


_JSON_MODE_MARKERS = ("response_format", "json_object", "json mode", "json mode is")


def _rejects_json_mode(error: "ProviderError") -> bool:
    """Whether this failure is the provider refusing JSON mode itself.

    A provider that does not implement ``response_format`` answers 400, or says
    so in the message. Either way the request is fine without the field, so the
    call is worth making once more without it.
    """
    reason = (error.reason or "").lower()
    mentioned = any(marker in reason for marker in _JSON_MODE_MARKERS)
    return error.status == 400 or mentioned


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

    def _ordered(self, role: str | None) -> list[ProviderConfig]:
        """The configured providers in this role's order, minus cooling ones."""
        order = provider_order(role=role)
        by_name = {config.name: config for config in self._configs}
        ordered = [by_name[name] for name in order if name in by_name]
        ordered += [c for c in self._configs if c.name not in order]
        now = self._clock()
        return [
            config
            for config in ordered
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
        usage = _normalise_usage(data.get("usage"))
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
        effort = reasoning_effort or reasoning_effort_for(role) or DEFAULT_REASONING_EFFORT
        for config in self._ordered(role):
            try:
                reply = self._call(
                    config, messages, temperature, max_tokens, json_mode, effort
                )
            except ProviderError as error:
                if json_mode and _rejects_json_mode(error):
                    # A provider that refuses JSON mode still answers in JSON
                    # when asked in words, and the tolerant reader accepts a
                    # fenced or wrapped object. One retry, same provider, no
                    # response_format, one line in the log.
                    logger.info(
                        "model call role=%s provider=%s rejected response_format; "
                        "retried once without it",
                        role,
                        config.name,
                    )
                    try:
                        reply = self._call(
                            config, messages, temperature, max_tokens, False, effort
                        )
                    except ProviderError as retry_error:
                        errors.append(retry_error)
                        self._handle(retry_error)
                        continue
                else:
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
                json.dumps(reply.usage or {}, sort_keys=True),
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
            # A quota message usually says when it resets ("try again in
            # 16m34s"); that beats both the header and a guess, and only a
            # quota with no stated reset waits for the next UTC midnight.
            stated = _quota_reset_seconds(error.reason)
            if error.daily_quota:
                seconds = error.retry_after or stated or _seconds_until_utc_midnight()
            else:
                seconds = error.retry_after or stated or DEFAULT_COOLDOWN_SECONDS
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
