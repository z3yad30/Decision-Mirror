"""F1: the Omar scenario through the HTTP API, with fake clients only.

Same labeled history as tests/test_reference_scenario_omar.py (SYN_OMAR). The
real model run is scripts/run_omar_real.py; no test makes a real API call.
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from decision_mirror.app import api, auth
from decision_mirror.app.runtime import Runtime
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.retrieval.embedder import FakeEmbedder

from tests.omar_support import (
    LIVE_CONTEXT,
    LIVE_MESSAGES,
    LIVE_OPTIONS,
    NOW,
    PASSWORD,
    ScriptedExtraction,
    chat_replies,
    omar,
    persist_decisions,
    quiz_answers,
)


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


def make_runtime(clock, replies):
    return Runtime(
        extraction_client=ScriptedExtraction(),
        chat_client=FakeChatClient(replies),
        embedder=FakeEmbedder(dim=384),
        prompt="Test extraction prompt.",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
        clock=clock,
        min_similarity=0.0,
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "omar-api.db"))
    auth.clear_store_cache()
    clock = Clock()
    runtime = make_runtime(clock, chat_replies())
    api.set_runtime(runtime)
    yield type("Env", (), {"client": TestClient(api.app), "clock": clock, "runtime": runtime})
    api.set_runtime(None)
    auth.get_store().close()
    auth.clear_store_cache()


def sign_up(env, email="omar@example.com"):
    body = env.client.post(
        "/auth/register",
        json={"email": email, "password": PASSWORD, "accepted_privacy_notice": True},
    ).json()
    return {
        "id": body["user_id"],
        "headers": {"Authorization": f"Bearer {body['access_token']}"},
    }


def post(env, who, path, body=None):
    response = env.client.post(path, json=body if body is not None else {}, headers=who["headers"])
    assert response.status_code == 200, (path, response.status_code, response.text)
    return response.json()


def get(env, who, path, **params):
    response = env.client.get(path, params=params, headers=who["headers"])
    assert response.status_code == 200, (path, response.status_code, response.text)
    return response.json()


def test_omar_end_to_end_through_the_api(env):
    history = omar()["decisions"]
    who = sign_up(env)

    # Display: quiz screens, then the initial values of a quiz-only user.
    questions = get(env, who, "/quiz")["questions"]
    assert len(questions) == len(quiz_answers())
    post(env, who, "/quiz/answers", {"answers": quiz_answers()})
    quiz_only = get(env, who, "/profile")["traits"]
    assert [t["trait_id"] for t in quiz_only] == [f"T0{i}" for i in range(1, 7)]
    assert all(t["score"] is not None and t["confidence"] is None for t in quiz_only[:5])

    # Labeled history: eight synthetic decisions, ids start with SYN_.
    persist_decisions(auth.get_store(), who["id"], history[:8])
    profile = get(env, who, "/profile")["traits"]
    assert all(t["confidence"] is not None for t in profile[:5])
    stored = get(env, who, "/profile/history", period="all")["entries"]
    assert len(stored) == 8 * 6
    assert {e["decision_id"] for e in stored} == {d["id"] for d in history[:8]}
    for entry in stored:
        decided = next(d for d in history if d["id"] == entry["decision_id"])["date"]
        assert entry["observed_at"][:10] == decided[:10]

    # Live decision: open, chat, advice, approval.
    session = post(
        env,
        who,
        "/sessions",
        {"name": "Project outline", "context_paragraph": LIVE_CONTEXT, "options": LIVE_OPTIONS},
    )
    url = f"/sessions/{session['session_id']}"
    assert session["status"] == "pending" and session["reminder_due"] is False

    first = post(env, who, f"{url}/messages", {"message": LIVE_MESSAGES[0]})
    second = post(env, who, f"{url}/messages", {"message": LIVE_MESSAGES[1]})
    assert (first["ready_to_consolidate"], second["ready_to_consolidate"]) == (False, True)

    advice = post(env, who, f"{url}/advice")
    assert sorted(i["option"] for i in advice["ranked_options"]) == sorted(LIVE_OPTIONS)
    assert [i["rank"] for i in advice["ranked_options"]] == [1, 2, 3]
    sent = json.loads(env.runtime.chat_client.calls[2]["messages"][1]["content"])
    ids = {item["decision_id"] for item in sent["similar_decisions"]}
    assert ids and all(i.startswith("SYN_OMAR_") for i in ids)

    env.clock.now = NOW + timedelta(hours=1)
    approved = post(env, who, f"{url}/approve")
    assert approved["status"] == "approved"
    assert approved["approval_date"].startswith("2026-12-12T13:00")

    # Update: nine decisions behind the profile, history shows the live one by
    # its decision date, and the session list and details agree.
    updated = get(env, who, "/profile")["traits"]
    assert all(t["confidence"] is not None for t in updated[:5])
    entries = get(env, who, "/profile/history", period="all")["entries"]
    live = [e for e in entries if e["decision_id"] == session["decision_id"]]
    assert len(live) == 6
    assert {e["observed_at"][:10] for e in live} == {"2026-12-12"}
    assert not session["decision_id"].lower().startswith("syn")
    detail = get(env, who, url)
    assert detail["status"] == "approved"
    assert [m["role"] for m in detail["saved_chat"]] == ["user", "system", "user", "system"]
    assert detail["decision_text"] == " ".join(LIVE_MESSAGES)
    listed = get(env, who, "/sessions")["sessions"]
    assert len(listed) == 9  # the live decision (newest) and the eight stored ones
    assert listed[0]["session_id"] == session["session_id"]
    assert all(s["decision_id"].startswith("SYN_OMAR_") for s in listed[1:])
    assert not any(s["reminder_due"] for s in listed)  # all are approved


def test_api_profile_always_has_a_valid_t06_slot(env):
    who = sign_up(env)
    persist_decisions(auth.get_store(), who["id"], omar()["decisions"][:8])
    t06 = get(env, who, "/profile")["traits"][5]
    assert t06["trait_id"] == "T06"
    assert t06["tier"] in {"hidden", "moderate", "strong"}


@pytest.mark.skip(
    reason=(
        "GET /profile still returns a hidden T06 placeholder: the engine gives one "
        "T06 state per trait and the response has one slot. Waiting for the lead's "
        "mapping decision; the T06 transition is checked through the services in "
        "tests/test_reference_scenario_omar.py."
    )
)
def test_api_t06_follows_the_omar_checkpoints(env):
    raise AssertionError("define after the T06 mapping decision")


def test_omar_history_is_invisible_to_another_user_through_the_api(env):
    owner, other = sign_up(env), sign_up(env, "other@example.com")
    persist_decisions(auth.get_store(), owner["id"], omar()["decisions"][:8])
    session = post(
        env, owner, "/sessions", {"context_paragraph": LIVE_CONTEXT, "options": LIVE_OPTIONS}
    )

    assert get(env, other, "/profile/history", period="all")["entries"] == []
    assert get(env, other, "/sessions")["sessions"] == []
    for method, path in (("GET", ""), ("POST", "/advice"), ("POST", "/approve")):
        response = env.client.request(
            method, f"/sessions/{session['session_id']}{path}",
            json={} if method == "POST" else None, headers=other["headers"],
        )
        assert response.status_code == 404, (method, path)
    assert all(t["confidence"] is None for t in get(env, other, "/profile")["traits"][:5])


def test_an_advisor_failure_is_a_retryable_503_and_the_session_stays_pending(env):
    api.set_runtime(
        make_runtime(
            env.clock,
            [
                json.dumps({"action": "ask", "question": "What matters most?"}),
                "not json",
                "still not json",
            ],
        )
    )
    who = sign_up(env)
    persist_decisions(auth.get_store(), who["id"], omar()["decisions"][:8])
    session = post(
        env, who, "/sessions", {"context_paragraph": LIVE_CONTEXT, "options": LIVE_OPTIONS}
    )
    url = f"/sessions/{session['session_id']}"
    post(env, who, f"{url}/messages", {"message": LIVE_MESSAGES[0]})

    response = env.client.post(f"{url}/advice", headers=who["headers"])

    assert response.status_code == 503
    assert response.headers["Retry-After"] == api.RETRY_AFTER_SECONDS
    assert get(env, who, url)["status"] == "pending"
    assert len(get(env, who, "/profile/history", period="all")["entries"]) == 8 * 6
