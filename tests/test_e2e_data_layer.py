"""The whole journey, on a fresh database and on the oldest one there is.

Stage 5's end-to-end check: register, quiz, open a session with a time zone,
chat, approve, profile, trait history, history, the reminder flag, the sign-in
limit and account deletion, all through the HTTP API with fake clients. The
same journey runs a second time against a database written in the oldest shape
this code knows, upgraded by opening it.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from decision_mirror.app import api, auth
from decision_mirror.app.runtime import Runtime
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.retrieval.embedder import FakeEmbedder
from decision_mirror.storage.sqlite_store import SCHEMA_VERSION
from decision_mirror.storage.timeutil import canonical_timestamp

from tests.omar_support import NOW, PASSWORD, ScriptedExtraction, quiz_answers

DECISION = (
    "I compared the offer with my current role and chose the new one. "
    "The smaller team and the ownership decided it for me."
)


def journey_replies():
    """One question, one closing line, then the consolidation of the reading."""
    return [
        json.dumps(
            {"action": "ask", "question": "What matters most about this offer?"}
        ),
        json.dumps(
            {
                "action": "ready",
                "reply": "That is enough for me. Give me a moment.",
            }
        ),
        json.dumps(
            {
                "quotes": [
                    "I compared the offer with my current role and chose the new one."
                ],
                "options": ["Take the new role"],
            }
        ),
    ]


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


def _oldest_shape(path: str) -> None:
    """A database exactly as the first build wrote it."""
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE users (
            user_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        );
        CREATE TABLE sessions (
            decision_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL UNIQUE,
            user_id TEXT NOT NULL,
            name TEXT,
            context_paragraph TEXT,
            decision_text TEXT NOT NULL,
            options_json TEXT,
            decision_date TEXT NOT NULL,
            approval_date TEXT,
            status TEXT NOT NULL CHECK (
                status IN ('pending', 'approved', 'rejected')
            ),
            advisor_top_choice_approved INTEGER,
            synthetic INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (user_id)
                REFERENCES users(user_id)
                ON DELETE CASCADE
        );
        INSERT INTO users (user_id, created_at)
        VALUES ('U-OLD', '2026-11-01T09:00:00Z');
        INSERT INTO sessions (
            decision_id, session_id, user_id, decision_text, decision_date,
            approval_date, status, advisor_top_choice_approved, synthetic
        )
        VALUES (
            'dec-old', 'ses-old', 'U-OLD',
            'I took the job closer to home.', '2026-11-02T09:00:00+00:00',
            '2026-11-03T09:00:00+00:00', 'approved', 0, 0
        );
        """
    )
    connection.commit()
    connection.close()


@pytest.fixture(params=["fresh", "oldest"])
def env(request, tmp_path, monkeypatch):
    path = str(tmp_path / f"e2e-{request.param}.db")
    if request.param == "oldest":
        _oldest_shape(path)
    monkeypatch.setenv("DM_DATABASE_PATH", path)
    auth.clear_store_cache()
    clock = Clock()
    runtime = Runtime(
        extraction_client=ScriptedExtraction(),
        chat_client=FakeChatClient(journey_replies()),
        embedder=FakeEmbedder(dim=384),
        prompt="Test extraction prompt.",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
        clock=clock,
        min_similarity=0.0,
    )
    api.set_runtime(runtime)
    yield type("Env", (), {"client": TestClient(api.app), "clock": clock, "path": path})
    api.set_runtime(None)
    auth.get_store().close()
    auth.clear_store_cache()


def _who(env, email="journey@example.com"):
    body = env.client.post(
        "/auth/register",
        json={
            "email": email,
            "password": PASSWORD,
            "accepted_privacy_notice": True,
        },
    ).json()
    return {
        "id": body["user_id"],
        "headers": {"Authorization": f"Bearer {body['access_token']}"},
    }


def test_the_whole_journey_works_on_both_databases(env):
    client = env.client
    who = _who(env)

    # The quiz, then a session opened in Cairo just after midnight.
    client.post(
        "/quiz/answers",
        json={"answers": quiz_answers()},
        headers=who["headers"],
    )
    # Just after midnight in Cairo, still the previous day in UTC.
    env.clock.now = NOW.replace(hour=22, minute=30)
    cairo_day = (env.clock.now + timedelta(hours=2)).date().isoformat()
    opened = client.post(
        "/sessions",
        json={
            "context_paragraph": DECISION,
            "options": ["Take the new role", "Stay where I am"],
            "timezone": "Africa/Cairo",
        },
        headers=who["headers"],
    )
    assert opened.status_code == 200, opened.text
    session = opened.json()
    assert session["local_date"] == cairo_day
    assert session["reminder_due"] is False
    assert session["reminder_days"] >= 0

    # A short conversation, then the approval.
    client.post(
        f"/sessions/{session['session_id']}/opening",
        json={},
        headers=who["headers"],
    )
    client.post(
        f"/sessions/{session['session_id']}/messages",
        json={"message": "Mostly money. I have a family to support."},
        headers=who["headers"],
    )
    approved = client.post(
        f"/sessions/{session['session_id']}/approve",
        json={"chosen_option": "Take the new role"},
        headers=who["headers"],
    )
    assert approved.status_code == 200, approved.text

    # Profile, trait history and the history list all answer.
    profile = client.get("/profile", headers=who["headers"])
    assert profile.status_code == 200
    entries = client.get(
        "/profile/history", params={"period": "all"}, headers=who["headers"]
    ).json()["entries"]
    assert entries
    assert all("observed_local_date" in entry for entry in entries)
    history = client.get(
        "/sessions", headers=who["headers"]
    ).json()["sessions"]
    assert history

    # The stored row carries one timestamp shape and its own day.
    store = auth.get_store()
    row = store.connection.execute(
        "SELECT decision_date, approval_date, local_date, client_tz, "
        "text_consolidated_at FROM sessions WHERE session_id = ?",
        (session["session_id"],),
    ).fetchone()
    for value in (row["decision_date"], row["approval_date"]):
        assert value.endswith("Z") and len(value) == 27
    assert row["client_tz"] == "Africa/Cairo"
    assert row["local_date"] == cairo_day
    assert store.schema_version() == SCHEMA_VERSION

    # Five failed sign-ins and the sixth answer is the limit.
    for _ in range(5):
        failed = client.post(
            "/auth/login",
            json={"email": "journey@example.com", "password": "wrong-password"},
        )
        assert failed.status_code == 401
    limited = client.post(
        "/auth/login",
        json={"email": "journey@example.com", "password": PASSWORD},
    )
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers

    # Deleting the account takes everything with it.
    deleted = client.request(
        "DELETE",
        "/me",
        json={"confirm": True},
        headers=who["headers"],
    )
    assert deleted.status_code == 200, deleted.text
    assert (
        store.connection.execute(
            "SELECT count(*) FROM sessions WHERE user_id = ?", (who["id"],)
        ).fetchone()[0]
        == 0
    )


def test_the_old_row_survives_the_upgrade(env):
    if not env.path.endswith("oldest.db"):
        pytest.skip("only the upgraded database has the old row")
    store = auth.get_store()
    row = store.connection.execute(
        "SELECT decision_date, approval_date, status FROM sessions "
        "WHERE decision_id = 'dec-old'"
    ).fetchone()
    assert row["status"] == "approved"
    assert row["decision_date"] == "2026-11-02T09:00:00.000000Z"
    assert row["approval_date"] == "2026-11-03T09:00:00.000000Z"
    assert store.schema_version() == SCHEMA_VERSION
