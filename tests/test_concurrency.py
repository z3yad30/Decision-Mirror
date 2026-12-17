"""Two requests at once: separate state, one delay, one decision.

The services used to be configured into module globals behind a lock, so a second
request waited for the first. Each request now carries its own connection and its
own collaborators, and these tests hold that in place: two sessions advance in the
time of one delay, nothing crosses between them, an approval and a reading run at
the same time, one request's failure leaves the other alone, and the same approval
submitted twice at once still extracts once.

The model calls are fake clients that sleep; nothing reaches a network.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from decision_mirror.app import api, auth
from decision_mirror.app.runtime import Runtime
from decision_mirror.common.gateway import AllProvidersFailed, ProviderError
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.retrieval.embedder import FakeEmbedder
from tests.omar_support import advice_reply
from tests.ranker_support import ranking_reply

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
PASSWORD = "correct-horse-battery"
DELAY = 0.25
SESSION = {
    "name": "Job offer",
    "context_paragraph": "I was offered a role with a smaller team.",
    "options": ["Accept", "Decline"],
}
ASK = json.dumps({"action": "ask", "question": "What matters most about this offer?"})
CONSOLIDATE = json.dumps({"quotes": ["I am weighing it"], "options": ["Accept", "Decline"]})


def slow(reply, delay=DELAY):
    """A reply that takes a moment, the way a model call does."""

    def answer(messages):
        time.sleep(delay)
        return reply(messages) if callable(reply) else reply

    return answer


class CountingExtraction(MockClient):
    """The fake extractor, counting how many times it was asked."""

    def __init__(self):
        super().__init__()
        self.calls = 0
        self._lock = threading.Lock()

    def complete(self, *args, **kwargs):
        with self._lock:
            self.calls += 1
        time.sleep(DELAY)
        return super().complete(*args, **kwargs)


def make_runtime(*, elicitation=None, advisor=None, extraction=None):
    return Runtime(
        extraction_client=extraction or MockClient(),
        chat_clients={
            "elicitation": FakeChatClient([elicitation or slow(ASK)], cycle=True),
            "advisor": FakeChatClient([advisor or slow(advice_reply)], cycle=True),
            "ranker": FakeChatClient([slow(ranking_reply)], cycle=True),
            "describer": FakeChatClient(
                [slow(json.dumps({"description": "You weigh what you would lose."}))],
                cycle=True,
            ),
        },
        embedder=FakeEmbedder(dim=8),
        prompt="Test extraction prompt.",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
        clock=lambda: NOW,
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "concurrency.db"))
    auth.clear_store_cache()
    api.set_runtime(make_runtime())
    client = TestClient(api.app)
    token = client.post(
        "/auth/register",
        json={
            "email": "a@example.com",
            "password": PASSWORD,
            "accepted_privacy_notice": True,
        },
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    client.post("/quiz/answers", json={"answers": {}}, headers=headers)
    yield type("Env", (), {"client": client, "headers": headers})()
    api.set_runtime(None)
    auth.get_store().close()
    auth.clear_store_cache()


def new_session(env, name="Job offer"):
    return env.client.post(
        "/sessions", json={**SESSION, "name": name}, headers=env.headers
    ).json()["session_id"]


def run_together(*calls):
    """Run each callable in its own thread and return their results in order."""
    results: list[object] = [None] * len(calls)
    errors: list[BaseException] = []

    def run(index, call):
        try:
            results[index] = call()
        except BaseException as error:  # noqa: BLE001 - the test asserts on it
            errors.append(error)

    threads = [
        threading.Thread(target=run, args=(index, call))
        for index, call in enumerate(calls)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors, errors
    return results


def test_two_sessions_advance_in_the_time_of_one_delay(env):
    first, second = new_session(env, "First"), new_session(env, "Second")

    started = time.monotonic()
    run_together(
        lambda: env.client.post(
            f"/sessions/{first}/messages",
            json={"message": "I am weighing the first one."},
            headers=env.headers,
        ),
        lambda: env.client.post(
            f"/sessions/{second}/messages",
            json={"message": "I am weighing the second one."},
            headers=env.headers,
        ),
    )
    elapsed = time.monotonic() - started

    # One delay, not two: the requests are not queued behind each other.
    assert elapsed < DELAY * 1.8, elapsed


def test_nothing_crosses_between_two_sessions(env):
    first, second = new_session(env, "First"), new_session(env, "Second")

    first_reply, second_reply = run_together(
        lambda: env.client.post(
            f"/sessions/{first}/messages",
            json={"message": "Only in the first conversation."},
            headers=env.headers,
        ),
        lambda: env.client.post(
            f"/sessions/{second}/messages",
            json={"message": "Only in the second conversation."},
            headers=env.headers,
        ),
    )

    assert first_reply.status_code == 200 and second_reply.status_code == 200
    first_text = json.dumps(first_reply.json())
    second_text = json.dumps(second_reply.json())
    assert "second conversation" not in first_text
    assert "first conversation" not in second_text

    stored_first = env.client.get(f"/sessions/{first}", headers=env.headers).json()
    stored_second = env.client.get(f"/sessions/{second}", headers=env.headers).json()
    assert [m["text"] for m in stored_first["saved_chat"] if m["role"] == "user"] == [
        "Only in the first conversation."
    ]
    assert [m["text"] for m in stored_second["saved_chat"] if m["role"] == "user"] == [
        "Only in the second conversation."
    ]


def test_an_approval_and_a_reading_run_at_the_same_time(env):
    to_approve, to_read = new_session(env, "To approve"), new_session(env, "To read")
    env.client.post(f"/sessions/{to_approve}/opening", headers=env.headers)
    env.client.post(
        f"/sessions/{to_approve}/messages",
        json={"message": "I am weighing it."},
        headers=env.headers,
    )
    api.set_runtime(
        make_runtime(
            elicitation=lambda _messages: CONSOLIDATE,
        )
    )

    approved, advised = run_together(
        lambda: env.client.post(
            f"/sessions/{to_approve}/approve", json={}, headers=env.headers
        ),
        lambda: env.client.post(
            f"/sessions/{to_read}/advice", headers=env.headers
        ),
    )

    assert approved.status_code == 200, approved.text[:300]
    assert advised.status_code == 200, advised.text[:300]
    assert approved.json()["status"] == "approved"
    assert advised.json()["pattern"]


def test_one_request_failing_leaves_the_other_untouched(env):
    doomed, fine = new_session(env, "Doomed"), new_session(env, "Fine")

    def failing_for_the_doomed_one(messages):
        text = json.dumps(messages)
        if "doomed" in text:
            raise AllProvidersFailed(
                [ProviderError("cloudflare", "status 500: down", status=500)]
            )
        time.sleep(DELAY)
        return ASK

    api.set_runtime(make_runtime(elicitation=failing_for_the_doomed_one))

    failed, succeeded = run_together(
        lambda: env.client.post(
            f"/sessions/{doomed}/messages",
            json={"message": "This one is doomed."},
            headers=env.headers,
        ),
        lambda: env.client.post(
            f"/sessions/{fine}/messages",
            json={"message": "This one is fine."},
            headers=env.headers,
        ),
    )

    assert failed.status_code == 503
    assert succeeded.status_code == 200, succeeded.text[:300]
    doomed_chat = env.client.get(f"/sessions/{doomed}", headers=env.headers).json()[
        "saved_chat"
    ]
    fine_chat = env.client.get(f"/sessions/{fine}", headers=env.headers).json()[
        "saved_chat"
    ]
    assert doomed_chat == []
    assert len(fine_chat) == 2


def test_the_same_approval_twice_at_once_extracts_once(env):
    session = new_session(env, "Twice")
    env.client.post(f"/sessions/{session}/opening", headers=env.headers)
    env.client.post(
        f"/sessions/{session}/messages",
        json={"message": "I am weighing it."},
        headers=env.headers,
    )
    extraction = CountingExtraction()
    api.set_runtime(make_runtime(elicitation=lambda _m: CONSOLIDATE, extraction=extraction))

    first, second = run_together(
        lambda: env.client.post(
            f"/sessions/{session}/approve", json={}, headers=env.headers
        ),
        lambda: env.client.post(
            f"/sessions/{session}/approve", json={}, headers=env.headers
        ),
    )

    assert first.status_code == 200, first.text[:300]
    assert second.status_code == 200, second.text[:300]
    assert extraction.calls == 1
    detail = env.client.get(f"/sessions/{session}", headers=env.headers).json()
    assert detail["status"] == "approved"
    history = env.client.get("/profile/history", headers=env.headers).json()
    decisions = {entry["decision_id"] for entry in history["entries"]}
    assert len(decisions) == 1
