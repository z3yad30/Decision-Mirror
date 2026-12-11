"""C5 adapter: ``ChatAdvisor`` behind the services ``Advisor`` interface.

Covers the gap between ``advisory.advisor.advise`` and the ``Advisor`` protocol
in ``app/roles.py``, and the wiring in ``Runtime.apply`` that makes
``services._advisor`` the real role when a chat client is configured. Fake
clients only; no test makes a network call.
"""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from decision_mirror.advisory.advisor import (
    SENTENCE_NO_DATA,
    SENTENCE_NO_SIMILAR,
    AdvisorOutputError,
)
from decision_mirror.app import api, auth, services
from decision_mirror.app.roles import ChatAdvisor, StubAdvisor
from decision_mirror.app.runtime import Runtime
from decision_mirror.app.schemas import AdviceResponse
from decision_mirror.common.config import Settings
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.common.models import DecisionRecord, TraitId
from decision_mirror.common.synthetic import build_synthetic_users
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.profiling.aggregation import compute_profile
from decision_mirror.profiling.self_consistency import compute_t06
from decision_mirror.retrieval.embedder import FakeEmbedder

SETTINGS = Settings()
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
PASSWORD = "correct-horse-battery"
CONTEXT = "I was offered a new role with a smaller team."
OPTIONS = ["Accept", "Decline"]


def advice_reply(pattern: str, tension: str = "The evidence does not pull in different directions.") -> str:
    return json.dumps(
        {
            "pattern": pattern,
            "tension": tension,
            "ranked_options": [
                {"option": "Decline", "rank": 1, "justification": "The context describes a smaller team."},
                {"option": "Accept", "rank": 2, "justification": "The context describes a new role."},
            ],
        }
    )


NO_EVIDENCE_PATTERN = f"{SENTENCE_NO_DATA} {SENTENCE_NO_SIMILAR}"


class FakeSessionStore:
    """Stands in for the store: only ``list_sessions``, and it records who was asked."""

    def __init__(self, sessions):
        self.sessions = sessions
        self.calls: list[str] = []

    def list_sessions(self, user_id: str):
        self.calls.append(user_id)
        return self.sessions


def pending_session(user_id: str = "SYN_OMAR") -> DecisionRecord:
    return DecisionRecord(
        decision_id="dec-new",
        user_id=user_id,
        session_id="ses-new",
        context_paragraph=CONTEXT,
        decision_text=CONTEXT,
        options=OPTIONS,
        decision_date=NOW,
        status="pending",
        observations=[],
    )


# ---------------------------------------------------------------- adapter


def test_adapter_computes_t06_from_the_owners_sessions_and_returns_the_ranking():
    omar = next(u for u in build_synthetic_users(42) if u["user_id"] == "SYN_OMAR")
    expected = compute_t06(deepcopy(omar["decisions"]), SETTINGS)
    store = FakeSessionStore(deepcopy(omar["decisions"]))
    client = FakeChatClient(
        [
            advice_reply(
                NO_EVIDENCE_PATTERN,
                "Self-consistency [T06] is the only evidence sent.",
            ).replace("The context describes", "The context [T06] describes")
        ]
    )
    profile = compute_profile([], SETTINGS)  # no scores, so T06 is the citable evidence

    result = ChatAdvisor(client, store, settings=SETTINGS).advise(
        pending_session(), profile, []
    )

    assert isinstance(result, AdviceResponse)
    assert [item.option for item in result.ranked_options] == ["Decline", "Accept"]
    assert store.calls == ["SYN_OMAR"]  # only the session owner's sessions are read
    assert client.call_count == 1
    sent = json.loads(client.calls[0]["messages"][1]["content"])
    assert sent["context"] == CONTEXT and sent["options"] == OPTIONS
    assert sent["t06"]["citable_as"] == "T06"
    assert (
        sent["t06"]["per_trait"]["T01"]["usable_decisions"]
        == expected[TraitId.T01].usable_count
    )
    assert sent["t06"]["per_trait"]["T01"]["tier"] == expected[TraitId.T01].tier
    # The model never sees the user's id.
    assert all("SYN_OMAR" not in message["content"] for message in client.calls[0]["messages"])


def test_adapter_failure_is_raised_not_turned_into_advice():
    client = FakeChatClient(["not json", "still not json"])
    advisor = ChatAdvisor(client, FakeSessionStore([]), settings=SETTINGS)

    with pytest.raises(AdvisorOutputError) as caught:
        advisor.advise(pending_session("u1"), compute_profile([], SETTINGS), [])

    assert caught.value.failure_type == "not_json"
    assert client.call_count == 2  # one retry, then it gives up


def test_adapter_passes_prompt_and_attempt_limit_through():
    client = FakeChatClient(["not json"])
    advisor = ChatAdvisor(
        client, FakeSessionStore([]), settings=SETTINGS, prompt="TEST PROMPT", max_attempts=1
    )
    with pytest.raises(AdvisorOutputError):
        advisor.advise(pending_session("u1"), compute_profile([], SETTINGS), [])

    assert client.call_count == 1
    assert client.calls[0]["messages"][0]["content"] == "TEST PROMPT"


# ---------------------------------------------------------------- wiring


@pytest.fixture
def clean_services(monkeypatch):
    monkeypatch.setattr(services, "_profile_store", None)
    yield
    services.configure_services()


def test_runtime_wires_the_real_advisor_when_a_chat_client_is_set(clean_services):
    store = FakeSessionStore([])
    Runtime(chat_client=FakeChatClient(["x"]), embedder=FakeEmbedder(dim=8)).apply(store)

    assert isinstance(services._advisor, ChatAdvisor)
    assert services._advisor._store is store  # built around this request's store


def test_runtime_keeps_the_stub_without_a_chat_client(clean_services):
    Runtime(embedder=FakeEmbedder(dim=8)).apply(FakeSessionStore([]))
    assert isinstance(services._advisor, StubAdvisor)


def test_an_explicit_advisor_on_the_runtime_wins(clean_services):
    class Mine:
        def advise(self, session, profile, relevant):
            raise NotImplementedError

    mine = Mine()
    Runtime(
        chat_client=FakeChatClient(["x"]), embedder=FakeEmbedder(dim=8), advisor=mine
    ).apply(FakeSessionStore([]))
    assert services._advisor is mine


# ---------------------------------------------------------------- end to end


def make_runtime(chat_replies):
    return Runtime(
        extraction_client=MockClient(),
        chat_client=FakeChatClient(chat_replies),
        embedder=FakeEmbedder(dim=8),
        prompt="Test extraction prompt.",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
        clock=lambda: NOW,
    )


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "advisor.db"))
    auth.clear_store_cache()
    yield TestClient(api.app)
    api.set_runtime(None)
    auth.get_store().close()
    auth.clear_store_cache()


def signed_in_session(client):
    body = client.post(
        "/auth/register",
        json={"email": "a@example.com", "password": PASSWORD, "accepted_privacy_notice": True},
    ).json()
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    opened = client.post(
        "/sessions",
        json={"name": "Job offer", "context_paragraph": CONTEXT, "options": OPTIONS},
        headers=headers,
    )
    assert opened.status_code == 200, opened.text
    return headers, opened.json()["session_id"]


def test_advice_endpoint_returns_the_real_advisor_not_the_placeholder(client):
    api.set_runtime(make_runtime([advice_reply(NO_EVIDENCE_PATTERN)]))
    headers, session_id = signed_in_session(client)

    response = client.post(f"/sessions/{session_id}/advice", headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["pattern"] == NO_EVIDENCE_PATTERN
    assert "Placeholder" not in json.dumps(body)
    assert [item["option"] for item in body["ranked_options"]] == ["Decline", "Accept"]


def test_advice_endpoint_answers_503_when_the_model_reply_is_unusable(client):
    api.set_runtime(make_runtime(["not json", "not json"]))
    headers, session_id = signed_in_session(client)

    response = client.post(f"/sessions/{session_id}/advice", headers=headers)

    assert response.status_code == 503
    assert "Retry-After" in response.headers
