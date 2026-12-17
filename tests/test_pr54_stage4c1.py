"""Stage 4C.1: the fixes a real session asked for.

Every sentence the person wrote reaches the model, a judgment word they used is
theirs, the reading is not asked to say the evidence is thin, the failing soft
rules and every 503 say why in the log, and the thin-evidence line comes from
`history.level`.
"""
from __future__ import annotations

import json
import logging

import pytest
from fastapi.testclient import TestClient

from decision_mirror.advisory.advisor import reading_inputs
from decision_mirror.app import api, auth
from decision_mirror.app.runtime import Runtime
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.retrieval.embedder import FakeEmbedder

from tests.ranker_support import ranking_reply

PASSWORD = "correct-horse-battery"
CONTEXT = "I am choosing between a large company, a startup, and a trial at the startup."
OPTIONS = ["Large company", "Startup", "Ask for a three-month trial"]
ADVICE = json.dumps(
    {
        "pattern": (
            "The deadline you named and the trial you are considering pull "
            "against each other.\n\nWhat is still open is what the trial would "
            "settle before the deadline."
        ),
        "tension": "The salary your family counts on is the part that decides it.",
    }
)


# ---------------------------------------------------------------- item 1
def test_every_sentence_the_person_wrote_is_sent():
    """The old cap of twelve dropped the newest answers (4C.1)."""
    answers = [f"This is answer number {index} about the choice in front of me." for index in range(1, 26)]
    inputs = reading_inputs(context=CONTEXT, options=OPTIONS, person_words=answers)
    assert len(inputs.evidence) >= 25
    for answer in answers:
        assert answer in inputs.evidence
    # The newest answer is never the one dropped.
    assert answers[-1] in inputs.evidence


def test_a_very_long_session_keeps_the_newest_sentences():
    from decision_mirror.advisory.advisor import MAX_EVIDENCE_SENTENCES

    answers = [
        f"Sentence {index} says something about the decision I am making today."
        for index in range(1, MAX_EVIDENCE_SENTENCES + 40)
    ]
    inputs = reading_inputs(context=CONTEXT, options=OPTIONS, person_words=answers)
    assert len(inputs.evidence) == MAX_EVIDENCE_SENTENCES
    assert answers[-1] in inputs.evidence
    assert answers[0] not in inputs.evidence


# ---------------------------------------------------------------- the API
@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "stage4c1.db"))
    auth.clear_store_cache()
    yield TestClient(api.app)
    api.set_runtime(None)
    auth.get_store().close()
    auth.clear_store_cache()


def _runtime(chat) -> Runtime:
    return Runtime(
        extraction_client=MockClient(),
        chat_client=chat,
        embedder=FakeEmbedder(dim=8),
        prompt="Test extraction prompt.",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
    )


def _register(client):
    body = client.post(
        "/auth/register",
        json={
            "email": "stage4c1@example.com",
            "password": PASSWORD,
            "accepted_privacy_notice": True,
        },
    ).json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["user_id"]


def _open(client, headers):
    opened = client.post(
        "/sessions",
        json={"name": "Job offer", "context_paragraph": CONTEXT, "options": OPTIONS},
        headers=headers,
    )
    return opened.json()["session_id"]


def test_the_history_level_travels_with_the_reading(client):
    chat = FakeChatClient([ADVICE, ranking_reply])
    api.set_runtime(_runtime(chat))
    headers, _user_id = _register(client)
    session_id = _open(client, headers)

    body = client.post(f"/sessions/{session_id}/advice", headers=headers).json()

    assert body["history_level"] == "no_data"
    detail = client.get(f"/sessions/{session_id}", headers=headers).json()
    assert detail["readings"][0]["history_level"] == "no_data"


def test_a_reading_is_never_asked_to_say_the_evidence_is_thin(client):
    """The screen says it from history.level; the model is not asked (4C.1)."""
    chat = FakeChatClient([ADVICE, ranking_reply])
    api.set_runtime(_runtime(chat))
    headers, _user_id = _register(client)
    session_id = _open(client, headers)
    client.post(f"/sessions/{session_id}/advice", headers=headers)

    payload = json.loads(chat.calls[0]["messages"][1]["content"])
    assert payload["history"] == {"level": "no_data"}
    assert "early or thin" not in chat.calls[0]["messages"][0]["content"]


# ---------------------------------------------------------------- item 6
def test_the_log_names_the_soft_rules_that_failed(client, caplog):
    long_sentence = " ".join(["word"] * 25)
    reply = json.dumps(
        {
            "pattern": f"{long_sentence}.\n\nThe two paths pull apart.",
            "tension": "What is still open is the cost.",
        }
    )
    chat = FakeChatClient([reply, ranking_reply])
    api.set_runtime(_runtime(chat))
    headers, _user_id = _register(client)
    session_id = _open(client, headers)

    with caplog.at_level(logging.WARNING, logger="decision_mirror.advisory.advisor"):
        client.post(f"/sessions/{session_id}/advice", headers=headers)

    assert "sentence_length" in caplog.text


def test_every_503_says_why_in_the_log(client, caplog):
    chat = FakeChatClient(["not json", "still not json"])
    api.set_runtime(_runtime(chat))
    headers, _user_id = _register(client)
    session_id = _open(client, headers)

    with caplog.at_level(logging.WARNING, logger="decision_mirror.app.api"):
        response = client.post(f"/sessions/{session_id}/advice", headers=headers)

    assert response.status_code == 503
    assert "503 on get_advice" in caplog.text
    # The cause chain names the role's own failure, which the response hides.
    assert "AdvisorOutputError" in caplog.text
