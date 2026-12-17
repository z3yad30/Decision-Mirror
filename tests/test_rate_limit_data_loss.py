"""D5: a simulated rate limit, or a timeout, must not lose the person's data.

Every test here drives the real API against a client that fails the way a
provider does: 429 with ``Retry-After``, or a timeout. The retry layer sleeps
through an injected sleeper, so the tests do not wait.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from decision_mirror.app import api, auth, services
from decision_mirror.app.runtime import Runtime
from decision_mirror.common.llm_retry import (
    RetryPolicy,
    RetryingChatClient,
    RetryingExtractionClient,
)
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.retrieval.embedder import FakeEmbedder

NOW = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc)
PASSWORD = "correct-horse-battery"
MESSAGE = "I have two weeks to answer, and I keep putting it off."
SESSION = {
    "name": "Job offer",
    "context_paragraph": "I was offered a role on a smaller team with more ownership.",
    "options": ["Accept", "Decline"],
}
QUESTION = json.dumps(
    {"action": "ask", "question": "What would you want to know before you answer?"}
)
ADVICE = json.dumps(
    {
        "pattern": "The context describes a trade-off.\n\nWhich side matters more is still open.",
        "tension": "The evidence does not pull in different directions.",
        "ranked_options": [
            {
                "option": "Accept",
                "rank": 1,
                "justification": "The context describes a smaller team.",
            },
            {
                "option": "Decline",
                "rank": 2,
                "justification": "The context describes more ownership.",
            },
        ],
    }
)


def rate_limit_error():
    from groq import RateLimitError
    from httpx import Request, Response

    return RateLimitError(
        "simulated rate limit",
        response=Response(
            429,
            headers={"retry-after": "0"},
            request=Request("POST", "https://api.groq.com"),
        ),
        body={"error": {"message": "simulated rate limit"}},
    )


class Sleeper:
    def __init__(self):
        self.delays: list[float] = []

    def __call__(self, delay: float) -> None:
        self.delays.append(delay)


class FlakyChatClient:
    """Fails the first ``failures`` calls, then answers normally."""

    def __init__(self, reply: str, *, failures: int = 1, error=None):
        self.reply = reply
        self.failures = failures
        self.error = error
        self.calls = 0

    def complete(self, messages, *, temperature=None, max_tokens=None):
        self.calls += 1
        if self.calls <= self.failures:
            raise self.error() if self.error else rate_limit_error()
        return self.reply(messages) if callable(self.reply) else self.reply


class FlakyExtractionClient:
    def __init__(self, *, failures: int = 1, error=None):
        self.inner = MockClient()
        self.failures = failures
        self.error = error
        self.calls = 0

    def complete(self, prompt, request):
        self.calls += 1
        if self.calls <= self.failures:
            raise self.error() if self.error else rate_limit_error()
        return self.inner.complete(prompt, request)


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


def make_runtime(clock, *, chat=None, extraction=None, sleeper=None):
    sleeper = sleeper or Sleeper()
    policy = RetryPolicy(max_attempts=4, base_delay=0.5, jitter_ratio=0.0)
    return Runtime(
        extraction_client=(
            RetryingExtractionClient(extraction, policy=policy, sleep=sleeper)
            if extraction is not None
            else None
        ),
        chat_client=(
            RetryingChatClient(chat, policy=policy, sleep=sleeper)
            if chat is not None
            else None
        ),
        embedder=FakeEmbedder(dim=8),
        prompt="Test extraction prompt.",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
        clock=clock,
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "d5.db"))
    auth.clear_store_cache()
    clock = Clock()
    api.set_runtime(make_runtime(clock, extraction=MockClient(), chat=FlakyChatClient(QUESTION, failures=0)))
    yield type("Env", (), {"client": TestClient(api.app), "clock": clock})
    api.set_runtime(None)
    auth.get_store().close()
    auth.clear_store_cache()


def user(env, email="a@example.com"):
    body = env.client.post(
        "/auth/register",
        json={"email": email, "password": PASSWORD, "accepted_privacy_notice": True},
    ).json()
    return {"headers": {"Authorization": f"Bearer {body['access_token']}"}}


def open_session(env, who):
    return env.client.post("/sessions", json=SESSION, headers=who["headers"]).json()


def snapshot(store) -> dict[str, list[str]]:
    """Every row in every table, so a change anywhere shows up."""
    names = [
        row[0]
        for row in store.connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        if not row[0].startswith("sqlite_")
    ]
    return {
        name: sorted(
            repr(tuple(row))
            for row in store.connection.execute(f"SELECT * FROM {name}").fetchall()
        )
        for name in names
    }


def send(env, who, session, message=MESSAGE):
    return env.client.post(
        f"/sessions/{session['session_id']}/messages",
        json={"message": message},
        headers=who["headers"],
    )


def saved_chat(env, who, session):
    return env.client.get(
        f"/sessions/{session['session_id']}", headers=who["headers"]
    ).json()["saved_chat"]


# --------------------------------------------------- the rate limit is absorbed


def test_a_rate_limit_is_retried_and_the_exchange_is_stored_exactly_once(env):
    sleeper = Sleeper()
    flaky = FlakyChatClient(QUESTION, failures=2)
    api.set_runtime(make_runtime(env.clock, extraction=MockClient(), chat=flaky, sleeper=sleeper))
    who = user(env)
    session = open_session(env, who)

    response = send(env, who, session)

    assert response.status_code == 200
    assert flaky.calls == 3  # two 429s, then the answer
    # The provider said "retry after 0", and its header wins over our backoff.
    assert sleeper.delays == [0.0, 0.0]
    chat = saved_chat(env, who, session)
    assert [turn["role"] for turn in chat] == ["user", "system"]
    assert chat[0]["text"] == MESSAGE
    assert sum(1 for turn in chat if turn["text"] == MESSAGE) == 1


def test_a_rate_limited_reading_is_retried_and_the_ranking_still_lands(env):
    """A 429 on the reading is retried, and the ranking is asked for after it."""
    from tests.ranker_support import ranking_reply

    reading = json.dumps(
        {
            "pattern": "The context describes a trade-off.\n\nWhich side matters more is still open.",
            "tension": "The evidence does not pull in different directions.",
        }
    )

    def answer(messages):
        payload = json.loads(messages[1]["content"])
        return reading if "chat" in payload else ranking_reply(messages)

    sleeper = Sleeper()
    flaky = FlakyChatClient(answer, failures=1)
    api.set_runtime(make_runtime(env.clock, extraction=MockClient(), chat=flaky, sleeper=sleeper))
    who = user(env)
    session = open_session(env, who)

    response = env.client.post(
        f"/sessions/{session['session_id']}/advice", headers=who["headers"]
    )

    assert response.status_code == 200
    # The reading took two calls (one 429, one answer); the ranking came after.
    assert flaky.calls == 3
    body = response.json()
    assert body["pattern"].strip() and body["tension"].strip()
    assert body["ranking_status"] == "ranked"
    assert [item["option"] for item in body["ranked_options"]] == ["Accept", "Decline"]
    # The reading is kept, so the ranking can be asked for again.
    detail = env.client.get(
        f"/sessions/{session['session_id']}", headers=who["headers"]
    ).json()
    assert len(detail["readings"]) == 1


def test_approval_is_retried_and_keeps_the_extraction(env):
    sleeper = Sleeper()
    flaky = FlakyExtractionClient(failures=2)
    api.set_runtime(make_runtime(env.clock, extraction=flaky, chat=FlakyChatClient(QUESTION, failures=0), sleeper=sleeper))
    who = user(env)
    session = open_session(env, who)

    response = env.client.post(
        f"/sessions/{session['session_id']}/approve", json={}, headers=who["headers"]
    )

    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert flaky.calls == 3
    row = auth.get_store().connection.execute(
        "SELECT retry_flag, decision_text FROM sessions WHERE session_id = ?",
        (session["session_id"],),
    ).fetchone()
    assert row["retry_flag"] == 0
    assert row["decision_text"]


# ------------------------------------------- when the retries are not enough


def test_a_rate_limit_that_never_clears_is_a_clean_503_and_changes_nothing(env):
    sleeper = Sleeper()
    flaky = FlakyChatClient(QUESTION, failures=99)
    api.set_runtime(make_runtime(env.clock, extraction=MockClient(), chat=flaky, sleeper=sleeper))
    who = user(env)
    session = open_session(env, who)
    store = auth.get_store()
    before = snapshot(store)

    response = send(env, who, session)

    assert response.status_code == 503
    assert response.headers["Retry-After"] == api.RETRY_AFTER_SECONDS
    assert flaky.calls == 4  # the policy's four attempts, then it stopped
    assert snapshot(store) == before  # not one row moved

    # The same request, once the provider is healthy again, still works.
    api.set_runtime(
        make_runtime(env.clock, extraction=MockClient(), chat=FlakyChatClient(QUESTION, failures=0))
    )
    retried = send(env, who, session)
    assert retried.status_code == 200
    chat = saved_chat(env, who, session)
    assert sum(1 for turn in chat if turn["text"] == MESSAGE) == 1


def test_a_timeout_is_retried_and_then_fails_cleanly(env):
    sleeper = Sleeper()
    flaky = FlakyChatClient(QUESTION, failures=99, error=lambda: TimeoutError("timed out"))
    api.set_runtime(make_runtime(env.clock, extraction=MockClient(), chat=flaky, sleeper=sleeper))
    who = user(env)
    session = open_session(env, who)
    store = auth.get_store()
    before = snapshot(store)

    response = send(env, who, session)

    assert response.status_code == 503
    assert response.headers["Retry-After"] == api.RETRY_AFTER_SECONDS
    assert flaky.calls == 4
    assert sleeper.delays == [0.5, 1.0, 2.0]
    assert snapshot(store) == before


def test_an_extraction_that_never_clears_keeps_the_decision_and_flags_a_retry(env):
    sleeper = Sleeper()
    flaky = FlakyExtractionClient(failures=99)
    api.set_runtime(make_runtime(env.clock, extraction=flaky, chat=FlakyChatClient(QUESTION, failures=0), sleeper=sleeper))
    who = user(env)
    session = open_session(env, who)
    store = auth.get_store()
    rows_before = {
        table: rows
        for table, rows in snapshot(store).items()
        if table in {"sessions", "chat_messages"}
    }

    response = env.client.post(
        f"/sessions/{session['session_id']}/approve", json={}, headers=who["headers"]
    )

    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert flaky.calls == 4
    # The decision the person wrote is still there, word for word.
    detail = env.client.get(
        f"/sessions/{session['session_id']}", headers=who["headers"]
    ).json()
    assert detail["context_paragraph"] == SESSION["context_paragraph"]
    assert sorted(detail["options"]) == sorted(SESSION["options"])
    # The conversation is untouched and no extraction was stored.
    after = {
        table: rows
        for table, rows in snapshot(store).items()
        if table in {"sessions", "chat_messages"}
    }
    assert after["chat_messages"] == rows_before["chat_messages"]
    session_row = store.connection.execute(
        "SELECT retry_flag, status, decision_text FROM sessions WHERE session_id = ?",
        (session["session_id"],),
    ).fetchone()
    assert session_row["retry_flag"] == 1
    assert session_row["status"] == "approved"
    assert session_row["decision_text"]
