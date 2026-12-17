"""Every way a model call can fail, at every endpoint that makes one.

The rule these tests enforce: a failure comes back as a typed error with a plain
sentence, or as a clean degraded answer. Never a 500, never a stack trace, never
the model's own text in the response, and never a half-written row behind it.

The failures are injected through the role clients, which is where the gateway's
outcome arrives: ``AllProvidersFailed`` for a timeout, a rate limit, a server
error, both providers failing or a daily quota, and the role's own reply for an
empty reply, a reply cut short, malformed JSON or valid JSON that breaks a hard
rule. Nothing here reaches a network.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from decision_mirror.app import api, auth, services
from decision_mirror.app.runtime import Runtime
from decision_mirror.common.gateway import AllProvidersFailed, ProviderError
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.retrieval.embedder import FakeEmbedder
from tests.omar_support import advice_reply
from tests.ranker_support import ranking_reply

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
PASSWORD = "correct-horse-battery"
SESSION = {
    "name": "Job offer",
    "context_paragraph": "I was offered a role with a smaller team.",
    "options": ["Accept", "Decline"],
}
ASK = json.dumps({"action": "ask", "question": "What matters most about this offer?"})
CONSOLIDATE = json.dumps(
    {"quotes": ["I am weighing it"], "options": ["Accept", "Decline"]}
)
HARD_RULE_BREAK = json.dumps(
    {
        "pattern": "T06 is high, so you avoid risk in this offer.",
        "tension": "The offer trades security for growth.",
    }
)
DESCRIBER = json.dumps({"description": "You weigh what you would lose first."})

MODES = (
    "timeout",
    "rate_limit",
    "server_error",
    "both_fail",
    "quota",
    "empty_reply",
    "cut_by_max_tokens",
    "malformed_json",
    "hard_rule_violation",
)


def _raise(reason, **kwargs):
    errors = [
        ProviderError("cloudflare", reason, **kwargs),
        ProviderError("groq", reason, **kwargs),
    ]

    def reply(_messages):
        raise AllProvidersFailed(errors)

    return reply


def failing_reply(mode):
    """The reply (or raised failure) that mode stands for."""
    if mode == "timeout":
        return _raise("timeout: read timed out")
    if mode == "rate_limit":
        return _raise("status 429: rate limited", status=429, retry_after=5)
    if mode == "server_error":
        return _raise("status 500: upstream is down", status=500)
    if mode == "both_fail":
        return _raise("network: connection refused")
    if mode == "quota":
        return _raise("status 429: daily quota reached", status=429, daily_quota=True)
    if mode == "empty_reply":
        return lambda _messages: ""
    if mode == "cut_by_max_tokens":
        return lambda _messages: '{"pattern": "you weigh what you would'
    if mode == "malformed_json":
        return lambda _messages: "not json at all"
    if mode == "hard_rule_violation":
        return lambda _messages: HARD_RULE_BREAK
    raise AssertionError(mode)


def healthy_clients():
    return {
        "elicitation": FakeChatClient([ASK, ASK, CONSOLIDATE], cycle=True),
        "advisor": FakeChatClient([advice_reply], cycle=True),
        "ranker": FakeChatClient([ranking_reply], cycle=True),
        "describer": FakeChatClient([DESCRIBER], cycle=True),
    }


def runtime_with(clients):
    return Runtime(
        extraction_client=MockClient(),
        chat_clients=clients,
        embedder=FakeEmbedder(dim=8),
        prompt="Test extraction prompt.",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
        clock=lambda: NOW,
    )


def failing_runtime(roles, mode):
    clients = healthy_clients()
    reply = failing_reply(mode)
    for role in roles:
        clients[role] = FakeChatClient([reply], cycle=True)
    return runtime_with(clients)


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    """A registered person with a pending session, an open chat and one answer."""
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "errors.db"))
    auth.clear_store_cache()
    api.set_runtime(runtime_with(healthy_clients()))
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
    session_id = client.post("/sessions", json=SESSION, headers=headers).json()[
        "session_id"
    ]
    client.post(f"/sessions/{session_id}/opening", headers=headers)
    client.post(
        f"/sessions/{session_id}/messages",
        json={"message": "I am weighing it."},
        headers=headers,
    )
    yield type(
        "Seeded",
        (),
        {
            "client": client,
            "headers": headers,
            "session_id": session_id,
            "use": lambda self, roles, mode: api.set_runtime(
                failing_runtime(roles, mode)
            ),
            "detail": lambda self: client.get(
                f"/sessions/{session_id}", headers=headers
            ).json(),
        },
    )()
    api.set_runtime(None)
    auth.get_store().close()
    auth.clear_store_cache()


def assert_clean_failure(response):
    """A typed error with a plain sentence: no 500, no trace, no model text."""
    assert response.status_code == 503, (response.status_code, response.text[:300])
    body = response.text
    assert "Traceback" not in body
    assert "not json at all" not in body
    assert "you weigh what you would" not in body
    assert "T06 is high" not in body
    assert "status 429" not in body
    assert "timeout:" not in body
    assert response.headers.get("Retry-After") == "5"
    detail = response.json()["detail"]
    assert isinstance(detail, str) and 0 < len(detail) < 120


# ------------------------------------------------------------------ open


@pytest.mark.parametrize("mode", MODES)
def test_opening_a_conversation_fails_cleanly_and_stores_no_turn(seeded, mode):
    fresh = seeded.client.post("/sessions", json=SESSION, headers=seeded.headers).json()
    seeded.use(["elicitation"], mode)

    response = seeded.client.post(
        f"/sessions/{fresh['session_id']}/opening", headers=seeded.headers
    )

    assert_clean_failure(response)
    detail = seeded.client.get(
        f"/sessions/{fresh['session_id']}", headers=seeded.headers
    ).json()
    assert detail["saved_chat"] == []


# --------------------------------------------------------------- message


@pytest.mark.parametrize("mode", MODES)
def test_a_message_fails_cleanly_and_stores_no_half_turn(seeded, mode):
    before = len(seeded.detail()["saved_chat"])
    seeded.use(["elicitation"], mode)

    response = seeded.client.post(
        f"/sessions/{seeded.session_id}/messages",
        json={"message": "And my manager is unsure."},
        headers=seeded.headers,
    )

    assert_clean_failure(response)
    after = seeded.detail()["saved_chat"]
    assert len(after) == before
    assert all("manager is unsure" not in message["text"] for message in after)


# ---------------------------------------------------------------- advice


@pytest.mark.parametrize("mode", MODES)
def test_advice_fails_cleanly_when_the_reading_cannot_be_written(seeded, mode):
    seeded.use(["advisor"], mode)

    response = seeded.client.post(
        f"/sessions/{seeded.session_id}/advice", headers=seeded.headers
    )

    assert_clean_failure(response)
    assert seeded.detail()["status"] == "pending"


@pytest.mark.parametrize("mode", MODES)
def test_a_failed_ranking_still_returns_the_reading(seeded, mode):
    seeded.use(["ranker"], mode)

    response = seeded.client.post(
        f"/sessions/{seeded.session_id}/advice", headers=seeded.headers
    )

    assert response.status_code == 200, response.text[:300]
    body = response.json()
    assert body["ranking_status"] == "failed"
    assert body["ranked_options"] in (None, [])
    assert body["pattern"]


# --------------------------------------------------------------- approve


@pytest.mark.parametrize("mode", MODES)
def test_approve_fails_cleanly_and_leaves_the_session_pending(seeded, mode):
    before = seeded.client.get("/profile/history", headers=seeded.headers).json()
    seeded.use(["elicitation"], mode)

    response = seeded.client.post(
        f"/sessions/{seeded.session_id}/approve", json={}, headers=seeded.headers
    )

    assert_clean_failure(response)
    assert seeded.detail()["status"] == "pending"
    after = seeded.client.get("/profile/history", headers=seeded.headers).json()
    assert len(after["entries"]) == len(before["entries"])


@pytest.mark.parametrize("mode", MODES)
def test_a_retry_after_a_failed_approval_succeeds_once_the_model_is_back(
    seeded, mode
):
    seeded.use(["elicitation"], mode)
    failed = seeded.client.post(
        f"/sessions/{seeded.session_id}/approve", json={}, headers=seeded.headers
    )
    assert_clean_failure(failed)

    # The retry is the same request with nothing changed. The elicitation client
    # is a fresh one, so it is given the consolidation reply first.
    clients = healthy_clients()
    clients["elicitation"] = FakeChatClient([CONSOLIDATE], cycle=True)
    api.set_runtime(runtime_with(clients))
    retried = seeded.client.post(
        f"/sessions/{seeded.session_id}/approve", json={}, headers=seeded.headers
    )

    assert retried.status_code == 200, retried.text[:300]
    assert retried.json()["status"] == "approved"


# --------------------------------------------------------------- profile


@pytest.mark.parametrize("mode", MODES)
def test_the_profile_still_answers_when_the_describer_fails(seeded, mode):
    seeded.use(["describer"], mode)

    response = seeded.client.get("/profile", headers=seeded.headers)

    assert response.status_code == 200
    body = response.json()
    assert body["description"]
    assert "not json at all" not in body["description"]
    assert "T06 is high" not in body["description"]
    assert body["traits"], "the scores are unaffected by a failed description"


# --------------------------------------------------------------- history


@pytest.mark.parametrize("mode", MODES)
def test_history_needs_no_model_and_still_answers(seeded, mode):
    seeded.use(["elicitation", "advisor", "ranker", "describer"], mode)

    response = seeded.client.get("/profile/history", headers=seeded.headers)

    assert response.status_code == 200
    assert "entries" in response.json()


# --------------------------------------------------------- no 500 anywhere


@pytest.mark.parametrize("mode", MODES)
def test_no_endpoint_answers_500_under_any_failure(seeded, mode):
    seeded.use(["elicitation", "advisor", "ranker", "describer"], mode)
    calls = [
        ("post", f"/sessions/{seeded.session_id}/opening", None),
        ("post", f"/sessions/{seeded.session_id}/messages", {"message": "Still thinking."}),
        ("post", f"/sessions/{seeded.session_id}/advice", None),
        ("post", f"/sessions/{seeded.session_id}/approve", {}),
        ("get", "/profile", None),
        ("get", "/profile/history", None),
        ("get", f"/sessions/{seeded.session_id}", None),
        ("get", "/sessions", None),
    ]
    for method, path, body in calls:
        response = getattr(seeded.client, method)(
            path, headers=seeded.headers, **({"json": body} if body is not None else {})
        )
        assert response.status_code < 500 or response.status_code == 503, (
            path,
            response.status_code,
            response.text[:200],
        )
