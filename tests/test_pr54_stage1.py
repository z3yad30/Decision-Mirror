"""Stage 1 of the PR #54 hardening: the backend bug batch.

Findings covered here: P0-5 (approval hides a failed extraction), P1-1 (the
assistant's turns reached the Advisor as "system") and P2 (session_text was
shadowed and unpacked into single characters).
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from decision_mirror.advisory.advisor import build_payload, check_advice, validate_advice
from decision_mirror.app import api, auth
from decision_mirror.app.runtime import Runtime
from decision_mirror.common.config import Settings
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.common.models import SessionStatus
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.retrieval.embedder import FakeEmbedder
from decision_mirror.sessions.approval import ApprovalPipeline
from decision_mirror.storage.sqlite_store import SQLiteStore

CONTEXT = "The change would let me work with a smaller team."
OPTIONS = ["Take the offer", "Stay where I am"]
ANSWERS = ["I want the offer, and I would only take it if the team were smaller."]


# --------------------------------------------------------------- P1-1 role mapping
def test_a_stored_reading_reaches_the_model_as_an_assistant_turn():
    payload = build_payload(
        context=CONTEXT,
        options=OPTIONS,
        profile={},
        t06={},
        similar=[],
        history=__import__(
            "decision_mirror.advisory.advisor", fromlist=["assess_history"]
        ).assess_history({}, Settings()),
        chat=[
            {"role": "user", "text": ANSWERS[0]},
            {"role": "system", "text": "Here's what I'm noticing: an earlier reading."},
        ],
    )
    roles = [turn["role"] for turn in payload["chat"]]
    assert roles == ["user", "assistant"]


# --------------------------------------------------------------- P2 session_text
def _check(raw: str, *, context: str = CONTEXT):
    return validate_advice(
        raw,
        options=OPTIONS,
        payload={
            "tendencies": [],
            "stability": {},
            "similar_decisions": [],
            "session_evidence": [],
        },
        person_words=ANSWERS,
        session_text=[context, *OPTIONS],
    )


def _check_with_problems(raw: str, *, context: str = CONTEXT):
    return check_advice(
        raw,
        options=OPTIONS,
        payload={
            "tendencies": [],
            "stability": {},
            "similar_decisions": [],
            "session_evidence": [],
        },
        person_words=ANSWERS,
        session_text=[context, *OPTIONS],
    )


def test_a_reading_that_only_restates_the_context_paragraph_is_flagged():
    raw = json.dumps(
        {
            "pattern": (
                "The change would let you work with a smaller team.\n\n"
                "That is the whole of it, and nothing else decides this."
            ),
            "tension": "The offer sits against the team you already have.",
        }
    )
    # Restatement is a Soft rule: the reading is shown and the problem logged.
    _response, soft = _check_with_problems(raw)
    assert any("own words back" in item for item in soft)


def test_a_reading_that_adds_something_is_not_flagged_for_restating():
    raw = json.dumps(
        {
            "pattern": (
                "A smaller team is the condition the whole offer hangs on.\n\n"
                "What it costs you is the standing you already built there."
            ),
            "tension": "Whether the smaller team is worth the standing stays open.",
        }
    )
    result = _check(raw)
    assert "condition" in result.pattern


# --------------------------------------------------------------- P0-5 approval
NOW = __import__("datetime").datetime(2026, 12, 12, 13, 0, tzinfo=__import__("datetime").timezone.utc)


def _store(tmp_path):
    store = SQLiteStore(str(tmp_path / "stage1.db"))
    store.create_user("U001", "2026-12-01T10:00:00Z")
    store.create_session(
        user_id="U001",
        decision_id="D001",
        session_id="S001",
        decision_text="I compared the offer with my current role.",
        decision_date="2026-11-20T10:00:00Z",
        approval_date=None,
        status="pending",
        advisor_top_choice=None,
        retry_flag=False,
        synthetic=False,
        context_paragraph=CONTEXT,
    )
    return store


def _pipeline(store, client):
    return ApprovalPipeline(
        store=store,
        client=client,
        prompt="Test extraction prompt.",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
        embedder=FakeEmbedder(dim=8),
        settings=Settings(),
        clock=lambda: NOW,
    )


def test_approval_reports_a_failed_extraction_and_changes_no_profile(tmp_path):
    store = _store(tmp_path)
    outcome = _pipeline(store, MockClient(mode="malformed")).approve("U001", "D001")

    assert outcome.approved is True
    assert outcome.extraction_ok is False
    assert outcome.retry_flag is True
    assert store.get_session("U001", "D001").status == SessionStatus.APPROVED
    assert store.list_user_observations("U001") == []


def test_a_second_approval_retries_the_extraction_once_and_clears_the_flag(tmp_path):
    store = _store(tmp_path)
    _pipeline(store, MockClient(mode="malformed")).approve("U001", "D001")

    outcome = _pipeline(store, MockClient()).approve("U001", "D001")

    assert outcome.extraction_ok is True
    assert outcome.retry_flag is False
    assert store.get_session("U001", "D001").retry_flag is False
    assert len(store.list_user_observations("U001")) == 6


# --------------------------------------------------------------- P0-5 through the API
class ToggleExtraction:
    """Fails while `failing` is true, then behaves like the mock client."""

    def __init__(self) -> None:
        self.failing = True
        self.good = MockClient()

    def complete(self, prompt, request):
        if self.failing:
            return MockClient(mode="malformed").complete(prompt, request)
        return self.good.complete(prompt, request)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "stage1-api.db"))
    auth.clear_store_cache()
    extraction = ToggleExtraction()
    runtime = Runtime(
        extraction_client=extraction,
        chat_client=FakeChatClient(
            [
                json.dumps({"action": "ask", "question": "What would the smaller team change for you?"}),
                json.dumps({"action": "ask", "question": "What would you lose by staying where you are?"}),
                json.dumps(
                    {
                        "quotes": [ANSWERS[0]],
                        "options": ["Take the offer", "Stay where I am"],
                    }
                ),
            ]
        ),
        embedder=FakeEmbedder(dim=8),
        prompt="Test extraction prompt.",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
        clock=lambda: NOW,
        min_similarity=0.0,
    )
    api.set_runtime(runtime)
    yield type("Env", (), {"client": TestClient(api.app), "extraction": extraction})
    api.set_runtime(None)
    auth.get_store().close()
    auth.clear_store_cache()


def test_approve_reports_the_failure_and_a_retry_fixes_it(env):
    registered = env.client.post(
        "/auth/register",
        json={
            "email": "stage1@example.com",
            "password": "Reflect2026!",
            "accepted_privacy_notice": True,
        },
    ).json()
    headers = {"Authorization": f"Bearer {registered['access_token']}"}
    session = env.client.post(
        "/sessions",
        json={"name": "Smaller team", "context_paragraph": CONTEXT, "options": OPTIONS},
        headers=headers,
    ).json()
    url = f"/sessions/{session['session_id']}"
    env.client.post(f"{url}/messages", json={"message": ANSWERS[0]}, headers=headers)

    failed = env.client.post(f"{url}/approve", json={}, headers=headers)
    assert failed.status_code == 200, failed.text
    body = failed.json()
    assert body["status"] == "approved"
    assert body["extraction_ok"] is False
    assert body["needs_retry"] is True

    detail = env.client.get(url, headers=headers).json()
    assert detail["needs_retry"] is True
    listed = env.client.get("/sessions", headers=headers).json()["sessions"]
    assert listed[0]["needs_retry"] is True

    env.extraction.failing = False
    retried = env.client.post(f"{url}/approve", json={}, headers=headers)
    assert retried.status_code == 200, retried.text
    body = retried.json()
    assert body["extraction_ok"] is True
    assert body["needs_retry"] is False

    detail = env.client.get(url, headers=headers).json()
    assert detail["needs_retry"] is False
    entries = env.client.get("/profile/history", params={"period": "all"}, headers=headers).json()
    assert len(entries["entries"]) == 6
