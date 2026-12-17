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
    CHECKPOINT_4,
    CHECKPOINT_9,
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
    # Elicitation v0.5 asks about every listed option before it closes, so the
    # round takes one question per option plus the closing line.
    replies = [first]
    while not replies[-1]["ready_to_consolidate"] and len(replies) < 6:
        replies.append(post(env, who, f"{url}/messages", {"message": LIVE_MESSAGES[1]}))
    assert first["ready_to_consolidate"] is False
    assert replies[-1]["ready_to_consolidate"] is True

    advice = post(env, who, f"{url}/advice")
    # The reading names the pattern and the tension; it does not rank.
    assert advice["pattern"].strip() and advice["tension"].strip()
    # Stage 4.3: the Ranker ranks every option once, in order.
    assert [item["option"] for item in advice["ranked_options"]] == list(LIVE_OPTIONS)
    assert [item["rank"] for item in advice["ranked_options"]] == list(
        range(1, len(LIVE_OPTIONS) + 1)
    )
    # Elicitation v0.5 asks about each option before closing, so the advisor
    # call is no longer the third one: find it by its payload.
    sent = next(
        json.loads(call["messages"][1]["content"])
        for call in env.runtime.chat_client.calls
        if "similar_decisions" in call["messages"][1]["content"]
    )
    ids = {item["id"] for item in sent["similar_decisions"]}
    # the payload names decisions D1.. and never carries the internal id
    assert ids and all(i.startswith("D") for i in ids)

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
    chat = detail["saved_chat"]
    # Elicitation v0.5 asks about each option before closing, so the exchange
    # runs to more than two rounds; the last message is the advice.
    assert [m["role"] for m in chat[:4]] == ["user", "system", "user", "system"]
    assert len(chat) > 4
    assert {m["role"] for m in chat} == {"user", "system"}
    assert chat[-1]["role"] == "system"
    advice_messages = [
        message
        for message in chat
        if message["text"].startswith("Here's what I'm noticing:")
    ]
    assert len(advice_messages) == 1
    assert detail["decision_text"] == " ".join(LIVE_MESSAGES)
    listed = get(env, who, "/sessions")["sessions"]
    assert len(listed) == 9  # the live decision (newest) and the eight stored ones
    assert listed[0]["session_id"] == session["session_id"]
    assert all(s["decision_id"].startswith("SYN_OMAR_") for s in listed[1:])
    assert not any(s["reminder_due"] for s in listed)  # all are approved


def _t06_states(profile):
    """The five T06 states of a profile response, in trait order."""
    t06 = profile["traits"][5]
    assert t06["trait_id"] == "T06"
    return t06["states"]


def _t06_checkpoint(profile):
    return {
        state["trait_id"]: (
            round(state["value"], 2),
            state["usable_count"],
            state["shift_flag"],
        )
        for state in _t06_states(profile)
    }


def test_api_profile_carries_one_t06_state_per_trait(env):
    who = sign_up(env)
    states = _t06_states(get(env, who, "/profile"))
    assert [state["trait_id"] for state in states] == [
        "T01",
        "T02",
        "T03",
        "T04",
        "T05",
    ]
    assert all(
        state["tier"] == "hidden"
        and state["value"] is None
        and state["usable_count"] == 0
        for state in states
    )


def test_api_t06_follows_the_omar_checkpoints(env):
    history = omar()["decisions"]
    who = sign_up(env)

    persist_decisions(auth.get_store(), who["id"], history[:4])
    four = get(env, who, "/profile")
    assert _t06_checkpoint(four) == CHECKPOINT_4
    assert {state["tier"] for state in _t06_states(four)} == {"moderate"}

    persist_decisions(auth.get_store(), who["id"], history[4:8])
    session = post(
        env,
        who,
        "/sessions",
        {"context_paragraph": LIVE_CONTEXT, "options": LIVE_OPTIONS},
    )
    url = f"/sessions/{session['session_id']}"
    # Elicitation v0.5 asks about each option before closing, so the round
    # takes more messages than the two the older fixtures sent.
    reply = post(env, who, f"{url}/messages", {"message": LIVE_MESSAGES[0]})
    while not reply["ready_to_consolidate"]:
        reply = post(env, who, f"{url}/messages", {"message": LIVE_MESSAGES[1]})
    post(env, who, f"{url}/advice")
    env.clock.now = NOW + timedelta(hours=1)
    assert post(env, who, f"{url}/approve")["status"] == "approved"

    nine = get(env, who, "/profile")
    assert _t06_checkpoint(nine) == CHECKPOINT_9
    assert {state["trait_id"]: state["tier"] for state in _t06_states(nine)} == {
        "T01": "strong",
        "T02": "strong",
        "T03": "moderate",
        "T04": "strong",
        "T05": "strong",
    }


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
