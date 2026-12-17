from __future__ import annotations

import copy
from collections.abc import Callable, Sequence
from typing import Any, Literal, Protocol, TypedDict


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


class GatewayChatClient:
    """The chat client the roles use, backed by the one model gateway.

    It is the only chat client that talks to a provider; it keeps the
    ``ChatClient`` shape so the fake client and the tests are unchanged. After
    a call, ``last_reply`` says which provider and model answered, so the caller
    can store it with what was written.
    """

    def __init__(
        self,
        *,
        model: str | None = None,
        model_gateway: Any = None,
        role: str = "chat",
        **_: Any,
    ) -> None:
        from decision_mirror.common.gateway import GatewayChatClient as _Client
        from decision_mirror.common.gateway import model_name

        # The model the first configured provider will use; after a call this
        # becomes the model that actually answered.
        self.model = model or model_name()
        self._client = _Client(model_gateway, role=role)
        self.last_reply = None

    def complete(
        self,
        messages: list[Message],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        _check_messages(messages)
        text = self._client.complete(
            messages, temperature=temperature, max_tokens=max_tokens
        )
        self.last_reply = self._client.last_reply
        if self.last_reply is not None:
            self.model = self.last_reply.model
        return text


# The old name, kept so imports and tests that name it keep working. It no
# longer reaches Groq directly: every call goes through the gateway.
GroqChatClient = GatewayChatClient


class FakeClientExhaustedError(RuntimeError):
    """Raised when a FakeChatClient is asked for more replies than recorded."""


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
