"""Stage 4A.1: the payload the running app actually sends.

The Advisor gets this user's own observations, a quiz answer is never quoted as
the person's words, no trait id reaches the model, a quote stands behind one
tendency only, and a thin history has to be said out loud.
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from decision_mirror.advisory.advisor import check_advice
from decision_mirror.advisory.tendencies import build_tendencies
from decision_mirror.app import api, auth
from decision_mirror.app.runtime import Runtime
from decision_mirror.common.config import Settings
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.common.models import Source, TraitObservation
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.profiling.aggregation import compute_profile
from decision_mirror.retrieval.embedder import FakeEmbedder

from tests.ranker_support import ranking_reply

SETTINGS = Settings()
PASSWORD = "correct-horse-battery"


def _observation(trait_id, score, confidence, evidence, source=Source.DECISION):
    return TraitObservation(
        trait_id=trait_id,
        score=score,
        confidence=confidence,
        evidence=list(evidence),
        context_notes="from an approved decision",
        source=source,
    )


# ---------------------------------------------------------------- tendencies
def test_a_quote_is_never_repeated_under_two_tendencies():
    observations = [
        _observation("T01", 0.2, 0.8, ["I kept the money in savings"]),
        _observation("T02", 0.3, 0.8, ["I kept the money in savings"]),
    ]
    profile = compute_profile(observations, SETTINGS)
    tendencies = build_tendencies(profile, observations)
    quotes = [quote for item in tendencies for quote in item.supporting_quotes]
    assert quotes.count("I kept the money in savings") <= 1


def test_a_trait_with_nothing_of_its_own_gets_an_empty_list():
    observations = [
        _observation("T01", 0.2, 0.8, ["I kept the money in savings"]),
        _observation("T02", 0.3, 0.8, ["I kept the money in savings"]),
    ]
    profile = compute_profile(observations, SETTINGS)
    tendencies = {item.trait_id: item for item in build_tendencies(profile, observations)}
    assert tendencies["T02"].supporting_quotes == ()


def test_a_quiz_answer_is_never_sent_as_a_quote():
    """The quiz evidence is an option we wrote, not the person's words."""
    observations = [
        _observation("T01", 0.2, 0.8, ["I picked option B"], source=Source.QUIZ),
    ]
    profile = compute_profile(observations, SETTINGS)
    tendencies = build_tendencies(profile, observations)
    assert all(item.supporting_quotes == () for item in tendencies)


# ---------------------------------------------------------------- the payload
@pytest.fixture
def app_client(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "api.db"))
    auth.clear_store_cache()
    replies = [
        json.dumps(
            {
                "pattern": (
                    "You described a workroom choice that keeps the monthly cost "
                    "steady.\n\nWhat is still open is how much commitment you carry."
                ),
                "tension": "The two paths pull in different directions.",
            }
        )
    ]
    client = FakeChatClient([*replies, ranking_reply] * 4)
    api.set_runtime(
        Runtime(
            extraction_client=MockClient(),
            chat_client=client,
            embedder=FakeEmbedder(dim=8),
            prompt="Test extraction prompt.",
            prompt_version="2.0",
            prompt_sha256="a" * 64,
            model_version="test-model",
            clock=lambda: __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc
            ),
        )
    )
    yield TestClient(api.app), client
    api.set_runtime(None)
    auth.get_store().close()
    auth.clear_store_cache()


def _register(client, email):
    body = client.post(
        "/auth/register",
        json={"email": email, "password": PASSWORD, "accepted_privacy_notice": True},
    ).json()
    return {"user_id": body["user_id"], "headers": {"Authorization": f"Bearer {body['access_token']}"}}


def _open_session(client, headers):
    return client.post(
        "/sessions",
        json={
            "name": "Workroom",
            "context_paragraph": "I need a place to work and the cost matters.",
            "options": ["Rent a studio", "Stay at home"],
        },
        headers=headers,
    ).json()


DECISION_TEXT = "I kept the monthly cost steady last time."
CONSOLIDATION = json.dumps({"quotes": [DECISION_TEXT], "options": ["Rent a studio", "Stay at home"]})
ADVICE = json.dumps(
    {
        "pattern": (
            "You described a workroom choice that keeps the monthly cost steady.\n\n"
            "What is still open is how much commitment you carry."
        ),
        "tension": "The two paths pull in different directions.",
    }
)


def _approve_one_session(client, who) -> None:
    """Open a session, approve it, and let the extraction write its observations."""
    opened = client.post(
        "/sessions",
        json={
            "name": "Last time",
            "context_paragraph": DECISION_TEXT,
            "options": ["Rent a studio", "Stay at home"],
        },
        headers=who["headers"],
    ).json()
    response = client.post(
        f"/sessions/{opened['session_id']}/approve",
        json={},
        headers=who["headers"],
    )
    assert response.status_code == 200, response.text


def test_the_running_app_sends_this_users_own_quotes_and_no_other_users_text(app_client):
    client, chat = app_client
    owner = _register(client, "owner@example.com")
    other = _register(client, "other@example.com")
    chat.replies = [CONSOLIDATION, ADVICE, ranking_reply] * 6

    _approve_one_session(client, owner)
    _approve_one_session(client, other)

    session = _open_session(client, owner["headers"])
    response = client.post(f"/sessions/{session['session_id']}/advice", headers=owner["headers"])
    assert response.status_code == 200, response.text

    # The Ranker runs after the reading, so the last call is the ranking; the
    # payload under test is the reading's, which is the last one carrying chat.
    payload = next(
        json.loads(call["messages"][1]["content"])
        for call in reversed(chat.calls)
        if "chat" in json.loads(call["messages"][1]["content"])
    )
    quotes = [
        quote
        for item in payload["tendencies"]
        for quote in item.get("supporting_quotes") or []
    ]
    decisions = [item["text"] for item in payload["similar_decisions"]]
    # the person's own sentence reaches the model, and never as another user's
    # words. It may appear both as a quote and as a similar decision: the
    # repetition is accepted, dropping it would empty the tendency (4B.1).
    assert DECISION_TEXT in quotes or DECISION_TEXT in decisions
    assert all("owner@example.com" not in text for text in quotes + decisions)


def test_no_trait_id_reaches_the_model(app_client):
    client, chat = app_client
    owner = _register(client, "owner2@example.com")
    chat.replies = [CONSOLIDATION, ADVICE, ranking_reply] * 6
    _approve_one_session(client, owner)
    session = _open_session(client, owner["headers"])
    client.post(f"/sessions/{session['session_id']}/advice", headers=owner["headers"])
    sent = json.dumps(json.loads(chat.calls[-1]["messages"][1]["content"]))
    for trait in ("T01", "T02", "T03", "T04", "T05", "T06"):
        assert trait not in sent


# ---------------------------------------------------------------- thin evidence
THIN_READING = json.dumps(
    {
        "pattern": (
            "The evidence is still early here.\n\n"
            "What is still open is how much commitment you carry."
        ),
        "tension": "The two paths pull in different directions.",
    }
)
PLAIN_READING = json.dumps(
    {
        "pattern": (
            "You described a workroom choice that keeps the monthly cost steady.\n\n"
            "What is still open is how much commitment you carry."
        ),
        "tension": "The two paths pull in different directions.",
    }
)


def _payload(level):
    return {
        "tendencies": [],
        "stability": {},
        "similar_decisions": [],
        "session_evidence": [],
        "history": {"level": level},
    }


@pytest.mark.parametrize("level", ["no_data", "quiz_only", "few_decisions"])
def test_a_thin_history_must_be_said_out_loud(level):
    _response, soft = check_advice(
        PLAIN_READING, options=["a", "b"], payload=_payload(level)
    )
    assert any("early or thin" in item for item in soft)


@pytest.mark.parametrize("level", ["no_data", "quiz_only", "few_decisions"])
def test_saying_it_satisfies_the_rule(level):
    _response, soft = check_advice(
        THIN_READING, options=["a", "b"], payload=_payload(level)
    )
    assert not any("early or thin" in item for item in soft)


def test_an_established_history_does_not_need_it():
    _response, soft = check_advice(
        PLAIN_READING, options=["a", "b"], payload=_payload("established")
    )
    assert not any("early or thin" in item for item in soft)


# ---------------------------------------------------------------- the hedge's subject
@pytest.mark.parametrize(
    "sentence",
    [
        "You leave early for work every day.",
        "There are few options in front of you.",
        "I have little time to decide.",
        "You rarely look back at what you chose.",
    ],
)
def test_a_hedge_about_something_else_does_not_satisfy_the_rule(sentence):
    reading = json.dumps(
        {
            "pattern": f"{sentence}\n\nWhat is still open is how much commitment you carry.",
            "tension": "The two paths pull in different directions.",
        }
    )
    _response, soft = check_advice(
        reading, options=["a", "b"], payload=_payload("few_decisions")
    )
    assert any("early or thin" in item for item in soft)


@pytest.mark.parametrize(
    "sentence",
    [
        "The evidence is still early here.",
        "What is known about how you decide is thin.",
        "Not much is known about how you decide yet.",
        "The evidence we have is limited.",
    ],
)
def test_a_hedge_about_the_evidence_does_satisfy_the_rule(sentence):
    reading = json.dumps(
        {
            "pattern": f"{sentence}\n\nWhat is still open is how much commitment you carry.",
            "tension": "The two paths pull in different directions.",
        }
    )
    _response, soft = check_advice(
        reading, options=["a", "b"], payload=_payload("few_decisions")
    )
    assert not any("early or thin" in item for item in soft)


def test_a_quote_that_repeats_a_similar_decision_is_kept():
    from decision_mirror.advisory.advisor import build_payload
    from decision_mirror.advisory.advisor import reading_inputs
    from decision_mirror.advisory.advisor import assess_history
    from decision_mirror.retrieval.retrieval import RelevantDecision

    sentence = "I kept the monthly cost steady last time."
    observations = [
        _observation("T01", 0.2, 0.8, [sentence]),
        _observation("T02", 0.3, 0.8, ["I planned two years ahead"]),
    ]
    profile = compute_profile(observations, SETTINGS)
    similar = [
        RelevantDecision(
            decision_id="dec-1",
            date=__import__("datetime").datetime(2025, 9, 11, tzinfo=__import__("datetime").timezone.utc),
            text=sentence,
            traits=(),
            similarity=0.8,
        )
    ]
    payload = build_payload(
        context="I need a place to work.",
        options=["a", "b"],
        profile=profile,
        t06={},
        similar=similar,
        history=assess_history(profile, SETTINGS),
        chat=[],
        reading=reading_inputs(context="I need a place to work.", options=["a", "b"], person_words=[]),
        observations=observations,
    )
    quotes = [
        quote for item in payload["tendencies"] for quote in item["supporting_quotes"]
    ]
    # The same sentence may stand behind a tendency and be one of the similar
    # decisions. Dropping it would empty the tendency (4B.1).
    assert sentence in quotes
    assert payload["similar_decisions"][0]["text"] == sentence
