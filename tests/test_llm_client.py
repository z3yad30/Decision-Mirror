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


# --- GroqChatClient -------------------------------------------------------


def test_groq_refuses_without_key(monkeypatch):
    monkeypatch.setattr(llm, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        GroqChatClient()


def test_groq_refuses_with_empty_key(monkeypatch):
    monkeypatch.setattr(llm, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("GROQ_API_KEY", "")
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        GroqChatClient()


def test_groq_uses_the_project_model_by_default(groq_stub):
    client = GroqChatClient()
    assert client.model == "openai/gpt-oss-120b"
    assert client.complete(USER) == "stub reply"
    call = groq_stub.last_instance.last_call
    assert call["model"] == "openai/gpt-oss-120b"
    assert call["messages"] == USER
    assert call["temperature"] == 0.0
    assert call["max_completion_tokens"] == 4096
    assert call["reasoning_effort"] == "medium"
    assert call["response_format"] is None


def test_groq_per_call_overrides(groq_stub):
    client = GroqChatClient()
    client.complete(USER, temperature=0.7, max_tokens=300)
    call = groq_stub.last_instance.last_call
    assert call["temperature"] == 0.7
    assert call["max_completion_tokens"] == 300


def test_groq_reads_env_settings(groq_stub, monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "some/other-model")
    monkeypatch.setenv("GROQ_MAX_TOKENS", "123")
    client = GroqChatClient()
    assert client.model == "some/other-model"
    assert client.max_tokens == 123


def test_groq_json_mode_is_opt_in(groq_stub):
    client = GroqChatClient(response_format={"type": "json_object"})
    client.complete(USER)
    assert groq_stub.last_instance.last_call["response_format"] == {
        "type": "json_object"
    }


def test_groq_none_content_becomes_empty_text(groq_stub):
    client = GroqChatClient()
    groq_stub.last_instance.reply = None
    assert client.complete(USER) == ""


def test_groq_rejects_bad_messages_before_calling(groq_stub):
    client = GroqChatClient()
    with pytest.raises(ValueError):
        client.complete([])
    assert groq_stub.last_instance.last_call is None


def test_groq_checks_sdk_supports_required_parameters(monkeypatch):
    class OldCompletions:
        def create(self, *, model, messages):
            pass

    class OldGroq:
        def __init__(self, api_key, timeout=None, max_retries=None):
            self.chat = type("Chat", (), {"completions": OldCompletions()})()

    monkeypatch.setattr(llm, "Groq", OldGroq)
    monkeypatch.setattr(llm, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    with pytest.raises(RuntimeError, match="does not support"):
        GroqChatClient()