"""Stage 5: the chosen option (D3) and how it stood against the ranking."""
from __future__ import annotations

import json
import sqlite3

import pytest

from decision_mirror.app import services
from decision_mirror.app.schemas import ApproveRequest
from decision_mirror.storage.sqlite_store import SQLiteStore

OPTIONS = ["Bank job", "Startup job"]


@pytest.fixture()
def store(tmp_path):
    instance = SQLiteStore(str(tmp_path / "stage5.db"))
    instance.create_user("U1", "2026-12-01T10:00:00Z")
    instance.create_session(
        user_id="U1",
        decision_id="D1",
        session_id="S1",
        decision_text="Should I take the bank job or the startup?",
        decision_date="2026-12-01T10:00:00Z",
        approval_date=None,
        status="pending",
        advisor_top_choice=None,
        retry_flag=False,
        synthetic=False,
        name="Two offers",
        context_paragraph="Two offers.",
        options=OPTIONS,
    )
    yield instance
    instance.close()


def ranking(store, options, status="ranked", ranks=None):
    store.append_chat_message(
        "U1", "S1", "msg-1", "system", "A reading.", "2026-12-01T10:01:00Z"
    )
    ranks = ranks or list(range(1, len(options) + 1))
    store.save_advice_reading(
        "U1", "reading-1", "S1", "msg-1", "pattern", "tension",
        json.dumps([
            {"option": option, "rank": rank, "justification": "fits [TD1]"}
            for option, rank in zip(options, ranks)
        ]),
        status, "[]", "{}", None, None, None, None, "model", "2026-12-01T10:02:00Z",
    )


def test_a_choice_is_stored_and_read_back(store):
    store.save_session_choice("U1", "D1", "Bank job")

    assert store.get_session("U1", "D1").chosen_option == "Bank job"


def test_a_null_choice_never_overwrites_a_stored_one(store):
    store.save_session_choice("U1", "D1", "Startup job")

    store.save_session_choice("U1", "D1", None)

    assert store.get_session("U1", "D1").chosen_option == "Startup job"


def test_ranking_agreement_says_top_and_position(store):
    ranking(store, OPTIONS)

    store.save_session_choice("U1", "D1", "Bank job", 1, True)
    record = store.get_session("U1", "D1")

    assert (record.chosen_rank, record.chosen_is_top) == (1, True)


def test_a_failed_ranking_leaves_agreement_null(store):
    ranking(store, OPTIONS, status="failed")

    store.save_session_choice("U1", "D1", "Bank job", None, None)
    record = store.get_session("U1", "D1")

    assert (record.chosen_rank, record.chosen_is_top) == (None, None)


def test_an_empty_ranking_leaves_agreement_null(store):
    ranking(store, [], status="ranked")

    store.save_session_choice("U1", "D1", "Bank job", None, None)

    assert store.get_session("U1", "D1").chosen_rank is None


def test_the_migration_adds_the_columns_to_an_existing_database(tmp_path):
    path = tmp_path / "old.db"
    old = SQLiteStore(str(path))
    old.create_user("U1", "2026-12-01T10:00:00Z")
    old.create_session(
        user_id="U1", decision_id="D1", session_id="S1",
        decision_text="An old row.", decision_date="2026-12-01T10:00:00Z",
        approval_date="2026-12-02T10:00:00Z", status="approved",
        advisor_top_choice=None, retry_flag=False, synthetic=False,
        name="Old", context_paragraph=None, options=OPTIONS,
    )
    # Put the database back to the schema before this stage: the columns gone
    # and the schema version back to the one that build wrote.
    for column in ("chosen_option", "chosen_rank", "chosen_is_top"):
        old.connection.execute(f"ALTER TABLE sessions DROP COLUMN {column}")
    old.connection.execute("PRAGMA user_version = 0")
    old.connection.commit()
    old.close()

    reopened = SQLiteStore(str(path))
    try:
        record = reopened.get_session("U1", "D1")
        assert record.chosen_option is None
        assert record.chosen_rank is None
        assert record.chosen_is_top is None
        columns = {
            row["name"]
            for row in reopened.connection.execute("PRAGMA table_info(sessions)")
        }
        assert {"chosen_option", "chosen_rank", "chosen_is_top"} <= columns
    finally:
        reopened.close()
    # The old row is still there and readable with sqlite3 itself.
    connection = sqlite3.connect(path)
    try:
        assert connection.execute(
            "SELECT decision_text FROM sessions WHERE decision_id = 'D1'"
        ).fetchone()[0] == "An old row."
    finally:
        connection.close()


def test_the_choice_is_not_part_of_the_extraction_input():
    """Extraction was validated on narratives only (Stage 5)."""
    from decision_mirror.extraction import payloads  # noqa: PLC0415
    import inspect

    source = inspect.getsource(payloads)
    assert "chosen_option" not in source


# ------------------------------------------------------------- through the API


def _client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient  # noqa: PLC0415
    from decision_mirror.app import api, auth  # noqa: PLC0415
    from decision_mirror.app.runtime import Runtime  # noqa: PLC0415
    from decision_mirror.common.llm import FakeChatClient  # noqa: PLC0415
    from decision_mirror.retrieval.embedder import FakeEmbedder  # noqa: PLC0415

    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "api.db"))
    auth.clear_store_cache()
    from decision_mirror.extraction.llm_client import MockClient  # noqa: PLC0415

    runtime = Runtime(
        chat_client=FakeChatClient(['{"action":"ready","reply":"That is enough."}'], cycle=True),
        extraction_client=MockClient(),
        embedder=FakeEmbedder(dim=8),
        prompt="Stage 5 extraction prompt; the fake client ignores it.",
        prompt_version="stage5",
        prompt_sha256="0" * 64,
    )
    api.set_runtime(runtime)
    return TestClient(api.app)


def _approved_setup(client, options=OPTIONS):
    registered = client.post(
        "/auth/register",
        json={"email": "stage5@example.com", "password": "correct-horse-battery",
              "accepted_privacy_notice": True},
    )
    token = registered.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    opened = client.post(
        "/sessions",
        json={"name": "Two offers", "context_paragraph": "Two offers.", "options": options},
        headers=headers,
    )
    return headers, opened.json()["session_id"]


def test_the_approve_response_returns_the_saved_choice(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    headers, session_id = _approved_setup(client)

    approved = client.post(
        f"/sessions/{session_id}/approve", json={"chosen_option": "Bank job"}, headers=headers
    ).json()

    assert approved["chosen_option"] == "Bank job"
    assert "chosen_rank" in approved and "chosen_is_top" in approved


def test_the_api_accepts_a_stored_option(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    headers, session_id = _approved_setup(client)

    approved = client.post(
        f"/sessions/{session_id}/approve", json={"chosen_option": "Bank job"}, headers=headers
    )

    assert approved.status_code == 200, approved.text
    detail = client.get(f"/sessions/{session_id}", headers=headers).json()
    assert detail["chosen_option"] == "Bank job"


def test_the_api_refuses_an_option_the_session_does_not_hold(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    headers, session_id = _approved_setup(client)

    refused = client.post(
        f"/sessions/{session_id}/approve", json={"chosen_option": "A third thing"}, headers=headers
    )

    assert refused.status_code == 422
    assert refused.json()["detail"] == "That is not one of the options you listed for this decision."


def test_the_api_accepts_null_and_keeps_a_choice_on_a_second_approve(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    headers, session_id = _approved_setup(client)

    client.post(f"/sessions/{session_id}/approve", json={"chosen_option": "Startup job"}, headers=headers)
    again = client.post(f"/sessions/{session_id}/approve", json={"chosen_option": None}, headers=headers)

    assert again.status_code == 200
    assert client.get(f"/sessions/{session_id}", headers=headers).json()["chosen_option"] == "Startup job"


def test_the_api_returns_null_when_the_person_has_not_decided(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    headers, session_id = _approved_setup(client)

    client.post(f"/sessions/{session_id}/approve", json={}, headers=headers)

    detail = client.get(f"/sessions/{session_id}", headers=headers).json()
    assert detail["chosen_option"] is None
    assert detail["chosen_rank"] is None


def test_the_agreement_comes_from_the_last_ranked_reading(store):
    """services._ranking_agreement reads the stored ranking, never a guess."""
    ranking(store, ["Startup job", "Bank job"])
    services.configure_store(store)

    assert services._ranking_agreement("U1", "S1", "Bank job") == (2, False)
    assert services._ranking_agreement("U1", "S1", "Startup job") == (1, True)


def test_the_agreement_is_null_when_no_reading_is_ranked(store):
    ranking(store, OPTIONS, status="failed")
    services.configure_store(store)

    assert services._ranking_agreement("U1", "S1", "Bank job") == (None, None)


def test_the_agreement_is_null_without_a_choice(store):
    ranking(store, OPTIONS)
    services.configure_store(store)

    assert services._ranking_agreement("U1", "S1", None) == (None, None)
