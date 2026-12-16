from __future__ import annotations

import copy
import os
from collections.abc import Callable, Sequence
from typing import Any, Literal, Protocol, TypedDict

from dotenv import load_dotenv
from groq import Groq

DEFAULT_MODEL = "openai/gpt-oss-120b"
_VALID_ROLES = {"system", "user", "assistant"}


class Message(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatClient(Protocol):
    def complete(
        self,
        messages: list[Message],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str: ...


def _check_messages(messages: Sequence[Message]) -> None:
    if not messages:
        raise ValueError("messages must not be empty")
    for index, message in enumerate(messages):
        if message.get("role") not in _VALID_ROLES:
            raise ValueError(f"messages[{index}] has an invalid role")
        if not isinstance(message.get("content"), str):
            raise ValueError(f"messages[{index}] content must be a string")


class GroqChatClient:
    """Real client for the three roles (messages in, text out).

    Reads the key and defaults the same way extraction/llm_client.py does:
    GROQ_API_KEY from the environment or .env, and it refuses to start
    without one. It never makes a network call at construction time.
    """

    def __init__(
        self,
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        response_format: dict[str, str] | None = None,
    ) -> None:
        load_dotenv()
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise ValueError("GROQ_API_KEY was not found in the environment or .env")

        self.model = model or os.getenv("GROQ_MODEL") or DEFAULT_MODEL
        self.temperature = (
            temperature
            if temperature is not None
            else float(os.getenv("GROQ_TEMPERATURE", "0"))
        )
        self.max_tokens = (
            max_tokens
            if max_tokens is not None
            else int(os.getenv("GROQ_MAX_TOKENS", "4096"))
        )
        self.reasoning_effort = reasoning_effort or os.getenv(
            "GROQ_REASONING_EFFORT", "medium"
        )
        # None means plain text (Elicitation, Describer). The Advisor can
        # pass {"type": "json_object"} to get strict JSON.
        self.response_format = response_format
        # A provider call that never answers must not hold the request open:
        # the timeout and one SDK retry bound the worst case.
        self._client = Groq(
            api_key=api_key,
            timeout=float(os.getenv("GROQ_TIMEOUT", "45")),
            max_retries=int(os.getenv("GROQ_SDK_RETRIES", "1")),
        )
        self._verify_parameters()

    def _verify_parameters(self) -> None:
        from inspect import signature

        supported = signature(self._client.chat.completions.create).parameters
        required = {"temperature", "max_completion_tokens", "reasoning_effort"}
        if self.response_format is not None:
            required.add("response_format")
        missing = sorted(required.difference(supported))
        if missing:
            raise RuntimeError(
                "Installed Groq SDK does not support required completion "
                f"parameter(s): {', '.join(missing)}"
            )

    def complete(
        self,
        messages: list[Message],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        _check_messages(messages)
        params: dict[str, Any] = {
            "model": self.model,
            "messages": [dict(message) for message in messages],
            "temperature": self.temperature if temperature is None else temperature,
            "max_completion_tokens": (
                self.max_tokens if max_tokens is None else max_tokens
            ),
            "reasoning_effort": self.reasoning_effort,
        }
        if self.response_format is not None:
            params["response_format"] = self.response_format
        response = self._client.chat.completions.create(**params)
        content = response.choices[0].message.content
        return content if isinstance(content, str) else ""


class FakeClientExhaustedError(RuntimeError):
    """Raised when a FakeChatClient is asked for more replies than recorded."""


Reply = str | Callable[[list[Message]], str]


class FakeChatClient:
    """Test client that returns recorded replies, in order, and never calls out.

    Each reply is either a string or a function that gets the messages and
    returns a string (useful when a reply must quote the user's words).
    Every call is recorded in `calls` so tests can check what a role sent.
    """

    def __init__(self, replies: Sequence[Reply], *, cycle: bool = False) -> None:
        if not replies:
            raise ValueError("FakeChatClient needs at least one reply")
        self._replies = list(replies)
        self._cycle = cycle
        self._next = 0
        self.calls: list[dict[str, Any]] = []

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def complete(
        self,
        messages: list[Message],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        _check_messages(messages)
        snapshot = copy.deepcopy(list(messages))
        self.calls.append(
            {
                "messages": snapshot,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )
        if self._next >= len(self._replies):
            if not self._cycle:
                raise FakeClientExhaustedError(
                    f"FakeChatClient has only {len(self._replies)} recorded "
                    f"repl{'y' if len(self._replies) == 1 else 'ies'}"
                )
            self._next = 0
        reply = self._replies[self._next]
        self._next += 1
        return reply(snapshot) if callable(reply) else reply
