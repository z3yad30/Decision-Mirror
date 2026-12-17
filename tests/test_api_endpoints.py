"""D3: a success and a failure test for every endpoint, plus the shared rules.

Fake clients and FakeEmbedder only; no test makes a real API call.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from decision_mirror.app import api, auth, schemas
from decision_mirror.app.runtime import Runtime
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.common.models import (
    ExtractionResult,
    ExtractionTrait,
    ExtractionValidation,
    SituationalFactor,
    TRAIT_NAMES,
    TraitId,
)
from decision_mirror.common.synthetic import build_synthetic_users
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.quiz.content import load_quiz
from decision_mirror.retrieval.embedder import FakeEmbedder

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
PASSWORD = "correct-horse-battery"
SESSION = {
    "name": "Job offer",
    "context_paragraph": "I was offered a new role with a smaller team.",
    "options": ["Accept", "Decline"],
}


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


def make_runtime(clock, chat_replies=None, with_pipeline=True):
    return Runtime(
        extraction_client=MockClient() if with_pipeline else None,
        chat_client=FakeChatClient(chat_replies) if chat_replies else None,
        embedder=FakeEmbedder(dim=8),
        prompt="Test extraction prompt." if with_pipeline else "",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
        clock=clock,
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "api.db"))
    auth.clear_store_cache()
    clock = Clock()
    api.set_runtime(make_runtime(clock))
    yield type("Env", (), {"client": TestClient(api.app), "clock": clock})
    api.set_runtime(None)
    auth.get_store().close()
    auth.clear_store_cache()


def use_runtime(env, **kwargs):
    api.set_runtime(make_runtime(env.clock, **kwargs))


def register(env, email="a@example.com", accepted=True):
    return env.client.post(
        "/auth/register",
        json={
            "email": email,
            "password": PASSWORD,
            "accepted_privacy_notice": accepted,
        },
    )


def user(env, email="a@example.com"):
    body = register(env, email).json()
    return {"id": body["user_id"], "headers": {"Authorization": f"Bearer {body['access_token']}"}}


def open_session(env, who, payload=SESSION):
    response = env.client.post("/sessions", json=payload, headers=who["headers"])
    assert response.status_code == 200, response.text
    return response.json()


# ------------------------------------------------------------- register


def test_register_success(env):
    response = register(env)
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer" and body["access_token"] and body["user_id"]


def test_register_failure_without_privacy_notice_or_for_a_duplicate(env):
    assert register(env, accepted=False).status_code == 400
    assert register(env).status_code == 200
    assert register(env).status_code == 409


# ---------------------------------------------------------------- login


def test_login_success(env):
    user_id = user(env)["id"]
    response = env.client.post(
        "/auth/login", json={"email": "a@example.com", "password": PASSWORD}
    )
    assert response.status_code == 200 and response.json()["user_id"] == user_id


def test_login_failure_wrong_password_and_unknown_email(env):
    user(env)
    for payload in (
        {"email": "a@example.com", "password": "wrong-password-here"},
        {"email": "nobody@example.com", "password": PASSWORD},
    ):
        assert env.client.post("/auth/login", json=payload).status_code == 401


# ------------------------------------------------------------- GET /quiz


def test_get_quiz_success_has_no_answer_key(env):
    who = user(env)
    response = env.client.get("/quiz", headers=who["headers"])
    assert response.status_code == 200
    questions = response.json()["questions"]
    assert len(questions) == len(load_quiz())
    assert set(questions[0]) == {"question_id", "scenario", "options"}


def test_get_quiz_failure_without_token(env):
    assert env.client.get("/quiz").status_code == 401


# --------------------------------------------------------- POST /quiz/answers


def quiz_answers(count=3):
    return {q["question_id"]: q["options"][0]["option_id"] for q in load_quiz()[:count]}


def test_submit_quiz_success(env):
    who = user(env)
    response = env.client.post(
        "/quiz/answers", json={"answers": quiz_answers()}, headers=who["headers"]
    )
    assert response.status_code == 200
    assert len(response.json()["observations"]) == 3


def test_submit_quiz_failure_unknown_answer_and_repeat(env):
    who = user(env)
    first = load_quiz()[0]["question_id"]
    bad = env.client.post(
        "/quiz/answers", json={"answers": {first: "ZZ"}}, headers=who["headers"]
    )
    assert bad.status_code == 400
    ok = env.client.post(
        "/quiz/answers", json={"answers": quiz_answers()}, headers=who["headers"]
    )
    assert ok.status_code == 200
    again = env.client.post(
        "/quiz/answers", json={"answers": quiz_answers()}, headers=who["headers"]
    )
    assert again.status_code == 409


# --------------------------------------------------------- POST /sessions


def test_open_session_success(env):
    detail = open_session(env, user(env))
    assert detail["status"] == "pending" and detail["options"] == ["Accept", "Decline"]
    assert detail["saved_chat"] == [] and detail["reminder_due"] is False


def test_open_session_failure_without_options(env):
    who = user(env)
    response = env.client.post(
        "/sessions", json={**SESSION, "options": []}, headers=who["headers"]
    )
    assert response.status_code == 400


# ---------------------------------------------------------- GET /sessions


def test_list_sessions_success_newest_first_and_own_only(env):
    a, b = user(env), user(env, "b@example.com")
    first = open_session(env, a)
    env.clock.now = NOW + timedelta(minutes=5)
    second = open_session(env, a)
    open_session(env, b)
    listed = env.client.get("/sessions", headers=a["headers"]).json()["sessions"]
    assert [s["session_id"] for s in listed] == [second["session_id"], first["session_id"]]


def test_list_sessions_failure_without_token(env):
    assert env.client.get("/sessions").status_code == 401


# --------------------------------------------------- GET /sessions/{id}


def test_get_session_success(env):
    who = user(env)
    session = open_session(env, who)
    response = env.client.get(f"/sessions/{session['session_id']}", headers=who["headers"])
    assert response.status_code == 200
    assert response.json()["session_id"] == session["session_id"]


def test_get_session_failure_other_user_and_unknown(env):
    owner, other = user(env), user(env, "b@example.com")
    session = open_session(env, owner)
    for who, session_id in ((other, session["session_id"]), (owner, "unknown")):
        response = env.client.get(f"/sessions/{session_id}", headers=who["headers"])
        assert response.status_code == 404


# ---------------------------------------------- POST /sessions/{id}/opening


def test_open_conversation_success_starts_with_the_assistant(env):
    who = user(env)
    session = open_session(env, who)
    response = env.client.post(
        f"/sessions/{session['session_id']}/opening", headers=who["headers"]
    )
    assert response.status_code == 200
    chat = response.json()["saved_chat"]
    assert [message["role"] for message in chat] == ["system"]
    assert chat[0]["text"].strip()

    again = env.client.post(
        f"/sessions/{session['session_id']}/opening", headers=who["headers"]
    )
    assert again.status_code == 200
    assert again.json()["saved_chat"] == chat


def test_open_conversation_failure_unknown_session_and_no_token(env):
    who = user(env)
    missing = env.client.post("/sessions/ses-missing/opening", headers=who["headers"])
    assert missing.status_code == 404
    session = open_session(env, who)
    assert env.client.post(f"/sessions/{session['session_id']}/opening").status_code == 401


# ------------------------------------------------- POST /sessions/{id}/messages


def ask(question="What is making this hard?"):
    return json.dumps({"action": "ask", "question": question})


def test_send_message_success(env):
    use_runtime(env, chat_replies=[ask()])
    who = user(env)
    session = open_session(env, who)
    response = env.client.post(
        f"/sessions/{session['session_id']}/messages",
        json={"message": "I want more time with my family."},
        headers=who["headers"],
    )
    assert response.status_code == 200
    body = response.json()
    assert body["assistant_message"]["text"] == "What is making this hard?"
    assert body["ready_to_consolidate"] is False


def test_send_message_failure_validation_and_unknown_session(env):
    who = user(env)
    session = open_session(env, who)
    blank = env.client.post(
        f"/sessions/{session['session_id']}/messages",
        json={"message": "   "},
        headers=who["headers"],
    )
    assert blank.status_code == 400
    missing = env.client.post(
        "/sessions/unknown/messages", json={"message": "Hi"}, headers=who["headers"]
    )
    assert missing.status_code == 404


def test_model_failure_in_chat_is_a_clear_retryable_error_and_saves_nothing(env):
    use_runtime(env, chat_replies=["not json", "still not json"])
    who = user(env)
    session = open_session(env, who)
    response = env.client.post(
        f"/sessions/{session['session_id']}/messages",
        json={"message": "Hello"},
        headers=who["headers"],
    )
    assert response.status_code == 503
    assert response.headers["Retry-After"] == api.RETRY_AFTER_SECONDS
    assert "retry" in response.json()["detail"].lower()
    saved = env.client.get(f"/sessions/{session['session_id']}", headers=who["headers"])
    assert saved.json()["saved_chat"] == []


# ------------------------------------------------ POST /sessions/{id}/advice


def test_advice_success_returns_a_reading_and_writes_it_into_the_chat(env):
    who = user(env)
    session = open_session(env, who)
    response = env.client.post(
        f"/sessions/{session['session_id']}/advice", headers=who["headers"]
    )
    assert response.status_code == 200
    body = response.json()
    assert body["pattern"].strip() and body["tension"].strip()
    assert body["options"] == ["Accept", "Decline"]
    # The reading is part of the conversation, not a hidden payload.
    detail = env.client.get(
        f"/sessions/{session['session_id']}", headers=who["headers"]
    ).json()
    assert detail["saved_chat"][-1]["role"] == "system"
    assert detail["saved_chat"][-1]["text"].startswith("Here's what I'm noticing:")


def test_advice_failure_unknown_session_and_advisor_error(env):
    who = user(env)
    assert (
        env.client.post("/sessions/unknown/advice", headers=who["headers"]).status_code
        == 404
    )

    class Broken:
        def advise(self, session, profile, relevant):
            raise TimeoutError("model down")

    runtime = make_runtime(env.clock)
    runtime.advisor = Broken()
    api.set_runtime(runtime)
    session = open_session(env, who)
    response = env.client.post(
        f"/sessions/{session['session_id']}/advice", headers=who["headers"]
    )
    assert response.status_code == 503
    assert "Retry-After" in response.headers


# ------------------------------------------------ POST /sessions/{id}/approve


def test_approve_success_updates_status_and_profile(env):
    who = user(env)
    session = open_session(env, who)
    env.clock.now = NOW + timedelta(hours=1)
    response = env.client.post(
        f"/sessions/{session['session_id']}/approve", json={}, headers=who["headers"]
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "approved"
    assert body["approval_date"].startswith("2026-12-07T13:00")
    profile = env.client.get("/profile", headers=who["headers"]).json()
    assert any(trait["confidence"] is not None for trait in profile["traits"][:5])


def test_approve_failure_rejected_session_and_unknown(env):
    who = user(env)
    session = open_session(env, who)
    env.client.post(f"/sessions/{session['session_id']}/reject", json={}, headers=who["headers"])
    rejected = env.client.post(
        f"/sessions/{session['session_id']}/approve", json={}, headers=who["headers"]
    )
    assert rejected.status_code == 409
    unknown = env.client.post("/sessions/unknown/approve", json={}, headers=who["headers"])
    assert unknown.status_code == 404


def test_approve_without_a_model_is_503_not_retryable_and_changes_nothing(env):
    api.set_runtime(make_runtime(env.clock, with_pipeline=False))
    who = user(env)
    session = open_session(env, who)
    response = env.client.post(
        f"/sessions/{session['session_id']}/approve", json={}, headers=who["headers"]
    )
    assert response.status_code == 503
    assert "Retry-After" not in response.headers
    detail = env.client.get(f"/sessions/{session['session_id']}", headers=who["headers"])
    assert detail.json()["status"] == "pending"


def test_approve_consolidation_failure_is_retryable_and_leaves_session_pending(env):
    replies = [ask(), "not json", "not json"]
    use_runtime(env, chat_replies=replies)
    who = user(env)
    session = open_session(env, who)
    url = f"/sessions/{session['session_id']}"
    env.client.post(f"{url}/messages", json={"message": "I want more time."}, headers=who["headers"])

    response = env.client.post(f"{url}/approve", json={}, headers=who["headers"])

    assert response.status_code == 503
    assert response.headers["Retry-After"] == api.RETRY_AFTER_SECONDS
    assert env.client.get(url, headers=who["headers"]).json()["status"] == "pending"


# ------------------------------------------------ POST /sessions/{id}/reject


def test_reject_success(env):
    who = user(env)
    session = open_session(env, who)
    response = env.client.post(
        f"/sessions/{session['session_id']}/reject", json={}, headers=who["headers"]
    )
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["approval_date"] is None


def test_reject_failure_twice_and_other_user(env):
    owner, other = user(env), user(env, "b@example.com")
    session = open_session(env, owner)
    url = f"/sessions/{session['session_id']}/reject"
    assert env.client.post(url, json={}, headers=other["headers"]).status_code == 404
    assert env.client.post(url, json={}, headers=owner["headers"]).status_code == 200
    assert env.client.post(url, json={}, headers=owner["headers"]).status_code == 409


# ---------------------------------------------------------- GET /profile


def test_profile_success_quiz_only_user_has_no_confidence_for_decisions(env):
    who = user(env)
    env.client.post("/quiz/answers", json={"answers": quiz_answers(25)}, headers=who["headers"])
    response = env.client.get("/profile", headers=who["headers"])
    assert response.status_code == 200
    traits = response.json()["traits"]
    assert [t["trait_id"] for t in traits] == [f"T0{i}" for i in range(1, 7)]
    for trait in traits[:5]:  # scores kept, no decision behind them yet
        assert trait["score"] is not None and trait["confidence"] is None


def test_profile_failure_without_token_or_with_a_bad_token(env):
    assert env.client.get("/profile").status_code == 401
    bad = {"Authorization": "Bearer not-a-real-token"}
    assert env.client.get("/profile", headers=bad).status_code == 401


# ------------------------------------------------------ GET /profile/history


def test_history_success_observed_at_is_the_decision_date(env):
    who = user(env)
    session = open_session(env, who)  # decided on day 0
    env.clock.now = NOW + timedelta(days=40)  # approved on day 40
    approved = env.client.post(
        f"/sessions/{session['session_id']}/approve", json={}, headers=who["headers"]
    ).json()
    assert approved["approval_date"].startswith("2027-01-16")

    entries = env.client.get(
        "/profile/history", params={"period": "all"}, headers=who["headers"]
    ).json()["entries"]

    assert len(entries) == 6
    assert {e["decision_id"] for e in entries} == {session["decision_id"]}
    assert {e["observed_at"][:10] for e in entries} == {"2026-12-07"}
    # The 30d window is measured on the decision date: day 0 is 40 days old.
    recent = env.client.get(
        "/profile/history", params={"period": "30d"}, headers=who["headers"]
    ).json()
    assert recent["entries"] == []


def test_history_failure_invalid_period_and_other_users_data(env):
    a, b = user(env), user(env, "b@example.com")
    session = open_session(env, a)
    env.client.post(f"/sessions/{session['session_id']}/approve", json={}, headers=a["headers"])
    assert env.client.get("/profile/history", params={"period": "forever"}, headers=a["headers"]).status_code == 422
    other = env.client.get("/profile/history", params={"period": "all"}, headers=b["headers"])
    assert other.json()["entries"] == []


# ------------------------------------------------------------ DELETE /me


def test_delete_account_success_removes_data_and_token(env):
    who = user(env)
    session = open_session(env, who)
    env.client.post(f"/sessions/{session['session_id']}/approve", json={}, headers=who["headers"])
    response = env.client.request(
        "DELETE", "/me", json={"confirm": True}, headers=who["headers"]
    )
    assert response.status_code == 200 and response.json() == {"deleted": True}
    assert env.client.get("/profile", headers=who["headers"]).status_code == 401
    store = auth.get_store()
    for table in ("sessions", "decision_embeddings", "observations"):
        count = store.connection.execute(
            f"SELECT COUNT(*) FROM {table} WHERE user_id = ?", (who["id"],)
        ).fetchone()[0]
        assert count == 0, table


def test_delete_account_failure_without_confirmation(env):
    who = user(env)
    response = env.client.request(
        "DELETE", "/me", json={"confirm": False}, headers=who["headers"]
    )
    assert response.status_code == 400
    assert env.client.get("/profile", headers=who["headers"]).status_code == 200


# ----------------------------------------------------------- shared rules


def test_pending_session_older_than_seven_days_gets_the_reminder_flag(env):
    who = user(env)
    session = open_session(env, who)
    url = f"/sessions/{session['session_id']}"

    env.clock.now = NOW + timedelta(days=6, hours=23)
    assert env.client.get(url, headers=who["headers"]).json()["reminder_due"] is False

    env.clock.now = NOW + timedelta(days=7)
    assert env.client.get(url, headers=who["headers"]).json()["reminder_due"] is True
    listed = env.client.get("/sessions", headers=who["headers"]).json()["sessions"]
    assert listed[0]["reminder_due"] is True

    env.client.post(f"{url}/reject", json={}, headers=who["headers"])
    assert env.client.get(url, headers=who["headers"]).json()["reminder_due"] is False


BODY_ENDPOINTS = [
    ("/auth/register", {"email": "z@example.com", "password": PASSWORD, "accepted_privacy_notice": True}),
    ("/auth/login", {"email": "z@example.com", "password": PASSWORD}),
    ("/quiz/answers", {"answers": {}}),
    ("/sessions", SESSION),
    ("/sessions/x/messages", {"message": "hi"}),
    ("/sessions/x/approve", {}),
    ("/sessions/x/reject", {}),
]


@pytest.mark.parametrize("path,body", BODY_ENDPOINTS)
def test_requests_reject_unknown_fields(env, path, body):
    who = user(env)
    response = env.client.post(
        path, json={**body, "surprise": 1}, headers=who["headers"]
    )
    assert response.status_code == 422


def test_delete_account_rejects_unknown_fields(env):
    who = user(env)
    response = env.client.request(
        "DELETE", "/me", json={"confirm": True, "surprise": 1}, headers=who["headers"]
    )
    assert response.status_code == 422
    assert env.client.get("/profile", headers=who["headers"]).status_code == 200


def test_every_route_is_covered_by_this_file():
    routes = {
        (method, route.path)
        for route in api.app.routes
        if isinstance(route, APIRoute)
        for method in route.methods - {"HEAD", "OPTIONS"}
    }
    assert len(routes) == 15


def test_openapi_documents_errors_for_every_authenticated_route():
    spec = api.app.openapi()
    for path, methods in spec["paths"].items():
        for method, operation in methods.items():
            codes = set(operation["responses"])
            if path in ("/auth/register", "/auth/login"):
                assert codes & {"400", "401", "409"}, (method, path)
                continue
            assert {"401", "503"} <= codes, (method, path)
    assert "Retry-After" in spec["paths"]["/sessions/{session_id}/messages"]["post"][
        "responses"
    ]["503"]["headers"]


def test_cors_allows_the_frontend_dev_origin(env):
    response = env.client.options(
        "/sessions",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


# --------------------------------------------- synthetic ids and the chart


def persist_synthetic_decisions(store, user_id, synthetic_user):
    for decision in synthetic_user["decisions"]:
        decision_id = decision["id"]
        store.create_session(
            user_id=user_id,
            decision_id=decision_id,
            session_id=f"session-{decision_id}",
            decision_text=decision["description"],
            decision_date=decision["date"],
            approval_date=decision["date"] if decision["status"] == "approved" else None,
            status=decision["status"],
            advisor_top_choice=None,
            retry_flag=False,
            synthetic=decision["synthetic"],
        )
        if decision["status"] != "approved":
            continue
        situation = (
            SituationalFactor.model_validate(decision["situational_factor"])
            if decision["situational_factor"] is not None
            else None
        )
        traits = [
            ExtractionTrait(
                trait_id=trait_id,
                trait_name=TRAIT_NAMES[TraitId(trait_id)],
                score=decision["traits"][trait_id]["score"],
                confidence=decision["traits"][trait_id]["confidence"],
                evidence=[] if decision["traits"][trait_id]["score"] is None else ["Synthetic."],
                situational_factor=situation,
                context_notes=decision["traits"][trait_id].get("null_reason", "Synthetic."),
            )
            for trait_id in ("T01", "T02", "T03", "T04", "T05")
        ]
        traits.append(
            ExtractionTrait(
                trait_id=TraitId.T06,
                trait_name=TRAIT_NAMES[TraitId.T06],
                score=None,
                confidence=0.0,
                evidence=[],
                situational_factor=None,
                context_notes="Computed from history.",
            )
        )
        store.save_extraction_result(
            user_id,
            decision_id,
            ExtractionResult(
                decision_id=decision_id,
                extraction_status="success",
                traits=traits,
                model_version="synthetic-test",
                prompt_version="synthetic-test",
                prompt_sha256="a" * 64,
                error=None,
                validation=ExtractionValidation(
                    schema_valid=True, semantic_valid=True, warnings=[]
                ),
            ),
        )


def synthetic_user(name):
    return next(u for u in build_synthetic_users(seed=42) if u["user_id"] == name)


def test_every_synthetic_decision_id_starts_with_syn():
    # The chart labels data as synthetic from the decision id prefix.
    for item in build_synthetic_users(seed=42):
        assert item["user_id"].startswith("SYN_"), item["user_id"]
        for decision in item["decisions"]:
            assert decision["id"].startswith("SYN_"), decision["id"]
            assert decision["synthetic"] is True


def test_omar_history_through_the_api_uses_decision_dates_and_syn_ids(env):
    who = user(env)
    omar = synthetic_user("SYN_OMAR")
    persist_synthetic_decisions(auth.get_store(), who["id"], omar)
    approved = {d["id"]: d["date"] for d in omar["decisions"] if d["status"] == "approved"}
    assert approved

    entries = env.client.get(
        "/profile/history", params={"period": "all"}, headers=who["headers"]
    ).json()["entries"]

    assert entries
    assert {e["decision_id"] for e in entries} == set(approved)
    assert all(e["decision_id"].lower().startswith("syn") for e in entries)
    for entry in entries:
        assert entry["observed_at"][:10] == approved[entry["decision_id"]][:10]
    assert [e["observed_at"] for e in entries] == sorted(e["observed_at"] for e in entries)


def test_real_sessions_never_get_a_synthetic_looking_id(env):
    who = user(env)
    session = open_session(env, who)
    assert not session["decision_id"].lower().startswith("syn")
    assert not session["session_id"].lower().startswith("syn")
