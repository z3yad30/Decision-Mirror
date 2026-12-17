"""The approval's consolidation accepts the person's own words as typed.

A quote is grounded when it is the person's own text after both sides are read
in the same shape: one dash, one quote mark, one space. A person who writes
"long‑term" with a non-breaking hyphen, or a curly quote, or a line break, has
still written the words the model quotes back, and approval must not fail on
that. A quote the person never wrote is still refused.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from decision_mirror.advisory import elicitation as elicitation_role
from decision_mirror.advisory.elicitation import ElicitationGroundingError
from decision_mirror.app import api, auth
from decision_mirror.app.runtime import Runtime
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.retrieval.embedder import FakeEmbedder

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
PASSWORD = "correct-horse-battery"
CONTEXT = (
    "I have a long\u2011term plan and a hands\u2011on role, and my family worries "
    "about money."
)
OPTION = "Stay where I am"
CHAT = [{"role": "user", "text": "I keep putting the answer off."}]


def reply(quotes, options=(OPTION,)):
    return json.dumps({"quotes": list(quotes), "options": list(options)})


def consolidate(raw: str, *, context=CONTEXT, options=(OPTION,), chat=CHAT):
    # One rejected reply is retried once, so the fake answers twice.
    client = FakeChatClient([raw], cycle=True)
    return elicitation_role.consolidate(
        client,
        context_paragraph=context,
        options=list(options),
        chat=list(chat),
    )


def test_a_non_breaking_hyphen_in_the_persons_text_is_accepted():
    # The person typed U+2011; the model answers with an ordinary hyphen.
    result = consolidate(reply(["I have a long-term plan"]))
    assert "long-term plan" in result.decision_text


def test_an_em_dash_in_the_persons_text_is_accepted():
    result = consolidate(
        reply(["I have a long-term plan"]),
        context="I have a long\u2014term plan.",
    )
    assert "long-term plan" in result.decision_text


def test_curly_quotes_in_the_persons_text_are_accepted():
    result = consolidate(
        reply(['I keep putting the answer off.']),
        context="My family says \u201cjust decide\u201d and I keep putting the answer off.",
    )
    assert result.decision_text


def test_a_line_break_in_the_persons_text_is_accepted():
    result = consolidate(
        reply(["my family worries about money"]),
        context="I have a long\u2011term plan.\n\nAnd my family worries about money.",
    )
    assert "my family worries about money" in result.decision_text


def test_plain_text_is_accepted():
    result = consolidate(reply(["I keep putting the answer off."]))
    assert result.decision_text == "I keep putting the answer off."


def test_an_option_the_person_listed_is_accepted_as_a_quote():
    result = consolidate(
        reply(["Stay where I am"], options=("Stay where I am",)),
    )
    assert result.options == ["Stay where I am"]


def test_a_quote_the_person_never_wrote_is_still_refused():
    with pytest.raises(ElicitationGroundingError):
        consolidate(reply(["I have always wanted to leave the city."]))


def test_punctuation_and_case_do_not_decide_anything():
    result = consolidate(
        reply(["i have a long term plan, and my family worries about money"]),
    )
    assert result.decision_text


def test_a_piece_that_mostly_uses_the_persons_words_passes():
    # Two of its three content words are the person's; the check is lenient.
    result = consolidate(reply(["long-term plan, money worries"]))
    assert result.decision_text


def test_a_piece_with_nothing_to_judge_passes_rather_than_failing():
    result = consolidate(reply(["\u2014"]))
    assert result.decision_text


def test_the_context_and_an_option_always_pass():
    result = consolidate(
        reply(
            ["My family worries about money.", "Stay where I am"],
            options=("Stay where I am",),
        )
    )
    assert result.options == ["Stay where I am"]


def test_the_full_width_hyphen_is_accepted():
    result = consolidate(
        reply(["I have a long-term plan"]),
        context="I have a long\uff0dterm plan.",
    )
    assert "long-term plan" in result.decision_text


# ---------------------------------------------------------------- approve path


def _client(tmp_path, monkeypatch, consolidation_reply):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "grounding.db"))
    auth.clear_store_cache()
    clients = {
        "elicitation": FakeChatClient(
            [
                json.dumps({"action": "ask", "question": "What matters most about this offer?"}),
                json.dumps({"action": "ask", "question": "What would make it easier to decide?"}),
                consolidation_reply,
            ]
        ),
        "advisor": FakeChatClient([json.dumps({"pattern": "p", "tension": "t"})]),
        "ranker": FakeChatClient([json.dumps({"ranked_options": []})]),
        "describer": FakeChatClient([json.dumps({"description": "d"})]),
    }
    api.set_runtime(
        Runtime(
            extraction_client=MockClient(),
            chat_clients=clients,
            embedder=FakeEmbedder(dim=8),
            prompt="Test extraction prompt.",
            prompt_version="2.0",
            prompt_sha256="a" * 64,
            model_version="test-model",
            clock=lambda: NOW,
        )
    )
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
    session_id = client.post(
        "/sessions",
        json={
            "name": "Job offer",
            "context_paragraph": CONTEXT,
            "options": ["Accept the offer", OPTION],
        },
        headers=headers,
    ).json()["session_id"]
    client.post(f"/sessions/{session_id}/opening", headers=headers)
    client.post(
        f"/sessions/{session_id}/messages",
        json={"message": "I keep putting the answer off."},
        headers=headers,
    )
    return client, headers, session_id


def test_approval_with_a_non_breaking_hyphen_succeeds(tmp_path, monkeypatch):
    client, headers, session_id = _client(
        tmp_path, monkeypatch, reply(["I have a long-term plan"])
    )

    approved = client.post(f"/sessions/{session_id}/approve", json={}, headers=headers)

    assert approved.status_code == 200, approved.text[:300]
    assert approved.json()["status"] == "approved"
    detail = client.get(f"/sessions/{session_id}", headers=headers).json()
    assert "long-term plan" in detail["decision_text"]
    api.set_runtime(None)


def test_a_refused_consolidation_is_not_a_permanent_failure(tmp_path, monkeypatch):
    # The first reply quotes words the person never wrote, so approval fails;
    # the same request with a grounded reply then succeeds, so the retry path
    # does not stay broken.
    client, headers, session_id = _client(
        tmp_path, monkeypatch, reply(["I have always wanted to leave the city."])
    )
    refused = client.post(f"/sessions/{session_id}/approve", json={}, headers=headers)
    assert refused.status_code == 503

    api.set_runtime(
        Runtime(
            extraction_client=MockClient(),
            chat_clients={
                "elicitation": FakeChatClient([reply(["I have a long-term plan"])]),
                "advisor": FakeChatClient([json.dumps({"pattern": "p", "tension": "t"})]),
                "ranker": FakeChatClient([json.dumps({"ranked_options": []})]),
                "describer": FakeChatClient([json.dumps({"description": "d"})]),
            },
            embedder=FakeEmbedder(dim=8),
            prompt="Test extraction prompt.",
            prompt_version="2.0",
            prompt_sha256="a" * 64,
            model_version="test-model",
            clock=lambda: NOW,
        )
    )
    retried = client.post(f"/sessions/{session_id}/approve", json={}, headers=headers)
    assert retried.status_code == 200, retried.text[:300]
    assert retried.json()["status"] == "approved"
    api.set_runtime(None)
