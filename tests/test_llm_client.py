import pytest

from decision_mirror.common import llm
from decision_mirror.common.llm import (
    FakeChatClient,
    FakeClientExhaustedError,
    GroqChatClient,
)

USER = [{"role": "user", "content": "hello"}]


class _StubCompletions:
    def __init__(self, owner):
        self._owner = owner

    def create(
        self,
        *,
        model,
        messages,
        temperature,
        max_completion_tokens,
        reasoning_effort,
        response_format=None,
    ):
        self._owner.last_call = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_completion_tokens": max_completion_tokens,
            "reasoning_effort": reasoning_effort,
            "response_format": response_format,
        }
        message = type("M", (), {"content": self._owner.reply})()
        choice = type("C", (), {"message": message})()
        return type("R", (), {"choices": [choice]})()


class _StubGroq:
    """Stands in for groq.Groq so no test makes a real API call."""

    last_instance = None

    def __init__(self, api_key, timeout=None, max_retries=None):
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.reply = "stub reply"
        self.last_call = None
        self.chat = type("Chat", (), {"completions": _StubCompletions(self)})()
        _StubGroq.last_instance = self


@pytest.fixture
def groq_stub(monkeypatch):
    monkeypatch.setattr(llm, "Groq", _StubGroq)
    monkeypatch.setattr(llm, "load_dotenv", lambda *a, **k: None)
    for name in (
        "GROQ_MODEL",
        "GROQ_TEMPERATURE",
        "GROQ_MAX_TOKENS",
        "GROQ_REASONING_EFFORT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    return _StubGroq


# --- FakeChatClient -------------------------------------------------------


def test_fake_returns_recorded_replies_in_order():
    client = FakeChatClient(["first", "second"])
    assert client.complete(USER) == "first"
    assert client.complete(USER) == "second"
    assert client.call_count == 2


def test_fake_raises_when_replies_run_out():
    client = FakeChatClient(["only"])
    client.complete(USER)
    with pytest.raises(FakeClientExhaustedError):
        client.complete(USER)


def test_fake_cycle_repeats_replies():
    client = FakeChatClient(["a", "b"], cycle=True)
    assert [client.complete(USER) for _ in range(5)] == ["a", "b", "a", "b", "a"]


def test_fake_callable_reply_sees_the_messages():
    client = FakeChatClient([lambda messages: messages[-1]["content"].upper()])
    assert client.complete(USER) == "HELLO"


def test_fake_records_calls_and_is_not_changed_by_later_edits():
    client = FakeChatClient(["ok"])
    messages = [{"role": "user", "content": "original"}]
    client.complete(messages, temperature=0.2, max_tokens=50)
    messages[0]["content"] = "edited afterwards"
    call = client.calls[0]
    assert call["messages"][0]["content"] == "original"
    assert call["temperature"] == 0.2
    assert call["max_tokens"] == 50


def test_fake_needs_at_least_one_reply():
    with pytest.raises(ValueError):
        FakeChatClient([])


def test_fake_rejects_bad_messages():
    client = FakeChatClient(["ok"])
    with pytest.raises(ValueError):
        client.complete([])
    with pytest.raises(ValueError):
        client.complete([{"role": "tool", "content": "x"}])
    with pytest.raises(ValueError):
        client.complete([{"role": "user", "content": 5}])


# --- GatewayChatClient ----------------------------------------------------


class _StubGateway:
    """Stands in for the model gateway: one reply, and who produced it."""

    def __init__(self, text: str = "stub reply", provider: str = "cloudflare"):
        self.text = text
        self.provider = provider
        self.calls: list[dict] = []

    def chat(self, messages, **kwargs):
        from decision_mirror.common.gateway import ProviderReply

        self.calls.append({"messages": messages, **kwargs})
        return ProviderReply(
            text=self.text,
            provider=self.provider,
            model="gpt-oss-120b",
            latency_ms=12,
            usage={"total_tokens": 3},
        )


def test_the_client_sends_the_messages_through_the_gateway():
    stub = _StubGateway()
    client = llm.GatewayChatClient(model_gateway=stub)

    assert client.complete(USER) == "stub reply"
    assert stub.calls[0]["messages"] == USER


def test_the_client_records_which_provider_and_model_answered():
    client = llm.GatewayChatClient(model_gateway=_StubGateway(provider="groq"))

    client.complete(USER)

    assert client.last_reply is not None
    assert client.last_reply.provider == "groq"
    assert client.model == "gpt-oss-120b"


def test_the_client_rejects_bad_messages_before_calling():
    stub = _StubGateway()
    client = llm.GatewayChatClient(model_gateway=stub)

    with pytest.raises(ValueError):
        client.complete([])

    assert stub.calls == []


def test_no_configured_provider_fails_loudly(monkeypatch):
    from decision_mirror.common import gateway as gateway_module

    for name in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "GROQ_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    gateway_module.configure_gateway(
        gateway_module.Gateway([])
    )
    try:
        with pytest.raises(gateway_module.AllProvidersFailed):
            llm.GatewayChatClient().complete(USER)
    finally:
        gateway_module.configure_gateway(None)
