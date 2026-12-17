"""Stage 4.3: the Ranker role.

The Ranker ranks the options the person listed against the same evidence the
reading was built from. These tests cover the prompt it loads, the payload it
is sent, every hard rule its reply has to keep, the single retry, and what the
API does when the ranking never becomes usable.
"""
from __future__ import annotations

import json
import re

import pytest
from fastapi.testclient import TestClient

from decision_mirror.advisory.prompt_registry import load_prompt
from decision_mirror.advisory.ranker import (
    MAX_JUSTIFICATION_SENTENCES,
    MAX_SENTENCE_WORDS,
    RankerOutputError,
    build_payload,
    citations_in,
    rank,
    resolve_citations,
    validate_ranking,
)
from decision_mirror.app import api, auth
from decision_mirror.app.roles import ChatRanker, StubRanker
from decision_mirror.app.runtime import Runtime
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.retrieval.embedder import FakeEmbedder

PASSWORD = "correct-horse-battery"
CONTEXT = "I am deciding between a steady bank job and a startup that might fold."
OPTIONS = ["Bank job", "Startup job"]


def payload(**overrides):
    """The evidence a Ranker call is given, in the shape the prompt documents."""
    base = {
        "context": CONTEXT,
        "options": list(OPTIONS),
        "history": {"level": "established"},
        "tendencies": [
            {
                "id": "TD1",
                "sentence": "You keep the monthly cost steady when you can.",
                "evidence": ["I kept the money in savings"],
                "supporting_quotes": ["I kept the money in savings"],
            }
        ],
        "stability": {"TD1": "stable"},
        "similar_decisions": [
            {"id": "D1", "date": "2026-01-04", "text": "I turned down the bigger project."}
        ],
        "session_evidence": [{"id": "E1", "text": "The bank pays well and my family likes it."}],
    }
    base.update(overrides)
    return base


def entry(option: str, rank_number: int, justification: str) -> dict:
    return {"option": option, "rank": rank_number, "justification": justification}


GOOD = entry(
    "Bank job",
    1,
    "This fits the steady cost you described [TD1], while it strains the work "
    "you said you want [E1].",
)
GOOD_2 = entry(
    "Startup job",
    2,
    "This fits the work you said you want [E1], while it strains the steady "
    "cost you described [TD1].",
)


def reply(*entries: dict, **extra) -> str:
    return json.dumps({"ranked_options": list(entries), **extra})


def good_reply() -> str:
    return reply(GOOD, GOOD_2)


# ---------------------------------------------------------------- the prompt
def test_the_ranker_loads_its_own_prompt_and_the_registry_matches_it():
    prompt = load_prompt("ranker")
    assert prompt.version == "v0.2"
    assert prompt.matches_registry
    # The four rules a reply is checked against are written in the prompt too.
    assert "ranked_options" in prompt.text
    assert "no_data" in prompt.text


def test_the_prompt_is_sent_as_the_system_message_and_the_payload_as_the_input():
    client = FakeChatClient([good_reply()])
    rank(client=client, context=CONTEXT, options=OPTIONS, advice_payload=payload())

    messages = client.calls[0]["messages"]
    assert messages[0]["role"] == "system"
    assert messages[0]["content"] == load_prompt("ranker").text
    sent = json.loads(messages[1]["content"])
    assert sent == build_payload(context=CONTEXT, options=OPTIONS, advice_payload=payload())
    # 4D item 8: the reading travels with the evidence, so a ranking cannot
    # contradict the reading it belongs to.
    assert set(sent["reading"]) == {"pattern", "tension"}
    # The Ranker sees the reading's evidence and nothing else: no conversation,
    # no user id, no trait id.
    assert "chat" not in sent and "candidate_condition" not in sent
    assert "TD1" in json.dumps(sent) and "T01" not in json.dumps(sent)


def test_the_payload_holds_no_more_than_the_reading_was_built_from():
    sent = build_payload(
        context=CONTEXT,
        options=OPTIONS,
        advice_payload=payload(candidate_condition="what is still open"),
    )
    assert set(sent) == {
        "reading",
        "context",
        "options",
        "history",
        "tendencies",
        "stability",
        "similar_decisions",
        "session_evidence",
    }


# ---------------------------------------------------------------- a good reply
def test_a_ranking_keeps_every_option_once_in_rank_order():
    client = FakeChatClient([reply(GOOD_2, GOOD)])
    ranking = rank(client=client, context=CONTEXT, options=OPTIONS, advice_payload=payload())

    assert [item["option"] for item in ranking.ranked_options] == OPTIONS
    assert [item["rank"] for item in ranking.ranked_options] == [1, 2]
    assert ranking.prompt_version == "v0.2"
    assert ranking.prompt_sha256 == load_prompt("ranker").sha256
    assert client.call_count == 1


def test_a_citation_is_not_read_as_a_number():
    """A legal [TD1] carries a digit; only the prose around it is checked."""
    ranking = validate_ranking(good_reply(), options=OPTIONS, payload=payload())
    assert ranking[0]["justification"].endswith("[E1].")


# ---------------------------------------------------------------- hard rules
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('{"ranked": []}', 'exactly "ranked_options"'),
        (json.dumps({"ranked_options": []}), "non-empty list"),
        (json.dumps({"ranked_options": ["Bank job"]}), "must be an object"),
        (
            json.dumps({"ranked_options": [{"option": "Bank job", "rank": 1}]}),
            "exactly option, rank and justification",
        ),
        (
            reply(entry("Bank job", 1, "Fits the cost [TD1]."), entry("A third option", 2, "Fits [TD1].")),
            "was not offered",
        ),
        (reply(GOOD), "option is missing from the ranking"),
        (reply(GOOD, entry("Bank job", 2, "Fits the cost [TD1].")), "appears more than once"),
        (
            reply(entry("Bank job", 1, "Fits the cost [TD1]."), entry("Startup job", 3, "Strains [TD1].")),
            "ranks must be 1..n",
        ),
        (
            reply(entry("Bank job", 1, "Fits the cost."), entry("Startup job", 2, "Strains [TD1].")),
            "has no citation",
        ),
        (
            reply(
                entry("Bank job", 1, "Fits the cost [D9]."),
                entry("Startup job", 2, "Strains [TD1]."),
            ),
            "cites an id that was not sent",
        ),
        (
            reply(
                entry("Bank job", 1, "This is the better fit for the cost [TD1]."),
                entry("Startup job", 2, "Strains [TD1]."),
            ),
            "judgment language",
        ),
        (
            reply(
                entry("Bank job", 1, "You should take this one for the cost [TD1]."),
                entry("Startup job", 2, "Strains [TD1]."),
            ),
            "gives advice",
        ),
        (
            reply(
                entry("Bank job", 1, "This keeps 20 percent of the cost steady [TD1]."),
                entry("Startup job", 2, "Strains [TD1]."),
            ),
            "must not use numbers or trait ids",
        ),
        (
            reply(
                entry("Bank job", 1, "This fits T01 closely enough [TD1]."),
                entry("Startup job", 2, "Strains [TD1]."),
            ),
            "must not use numbers or trait ids",
        ),
        (
            reply(
                entry(
                    "Bank job",
                    1,
                    "Fits the cost [TD1]. Keeps the month steady [TD1]. Strains the year [TD1].",
                ),
                entry("Startup job", 2, "Strains [TD1]."),
            ),
            f"keep it to {MAX_JUSTIFICATION_SENTENCES}",
        ),
        (
            reply(
                entry("Bank job", 1, ("word " * (MAX_SENTENCE_WORDS + 1)).strip() + " [TD1]."),
                entry("Startup job", 2, "Strains [TD1]."),
            ),
            "word sentence",
        ),
        (
            reply(
                entry("Bank job", "one", "Fits the cost [TD1]."),
                entry("Startup job", 2, "Strains [TD1]."),
            ),
            "rank must be an integer",
        ),
        (
            reply(
                entry("Bank job", True, "Fits the cost [TD1]."),
                entry("Startup job", 2, "Strains [TD1]."),
            ),
            "rank must be an integer",
        ),
        (json.dumps({"ranked_options": [entry("Bank job", 1, "  "), GOOD_2]}), "non-empty string"),
    ],
)
def test_a_reply_that_breaks_a_hard_rule_is_refused(raw, expected):
    with pytest.raises(RankerOutputError) as caught:
        validate_ranking(raw, options=OPTIONS, payload=payload())
    assert any(expected in problem for problem in caught.value.errors), caught.value.errors


def test_no_history_ranks_on_the_sessions_own_sentences_only():
    thin = payload(history={"level": "no_data"}, tendencies=[], stability={}, similar_decisions=[])
    ranking = validate_ranking(
        reply(
            entry("Bank job", 1, "This is what you said about the pay [E1]."),
            entry("Startup job", 2, "This is what you said about the risk [E1]."),
        ),
        options=OPTIONS,
        payload=thin,
    )
    assert [item["rank"] for item in ranking] == [1, 2]


def test_no_history_refuses_a_citation_to_a_tendency():
    thin = payload(history={"level": "no_data"}, tendencies=[], stability={}, similar_decisions=[])
    with pytest.raises(RankerOutputError) as caught:
        validate_ranking(
            reply(
                entry("Bank job", 1, "This fits what you said here [TD1]."),
                entry("Startup job", 2, "Strains [E1]."),
            ),
            options=OPTIONS,
            payload=thin,
        )
    assert any("session's own sentences only" in problem for problem in caught.value.errors)


def test_every_problem_in_one_reply_is_reported_together():
    with pytest.raises(RankerOutputError) as caught:
        validate_ranking(
            reply(
                entry("Bank job", 1, "This is the better fit."),
                entry("Startup job", 3, "You should take it [TD9]."),
            ),
            options=OPTIONS,
            payload=payload(),
        )
    problems = " | ".join(caught.value.errors)
    for expected in ("judgment language", "gives advice", "cites an id that was not sent", "ranks must be 1..n"):
        assert expected in problems


# ---------------------------------------------------------------- retry
def test_a_rejected_reply_is_asked_for_again_with_the_reasons():
    client = FakeChatClient([reply(GOOD), good_reply()])
    ranking = rank(client=client, context=CONTEXT, options=OPTIONS, advice_payload=payload())

    assert [item["option"] for item in ranking.ranked_options] == OPTIONS
    assert client.call_count == 2
    retry = client.calls[1]["messages"][-1]["content"]
    assert "rejected" in retry
    assert "option is missing from the ranking" in retry
    # The rejected reply is kept in the conversation the retry is asked from.
    assert client.calls[1]["messages"][-2] == {
        "role": "assistant",
        "content": reply(GOOD),
    }


def test_a_second_rejection_gives_up_with_both_attempts_counted():
    client = FakeChatClient(["not json", "still not json"])
    with pytest.raises(RankerOutputError) as caught:
        rank(client=client, context=CONTEXT, options=OPTIONS, advice_payload=payload())
    assert caught.value.attempts == 2
    assert client.call_count == 2


def test_the_ranker_refuses_an_empty_option_list():
    with pytest.raises(ValueError):
        rank(
            client=FakeChatClient([good_reply()]),
            context=CONTEXT,
            options=[],
            advice_payload=payload(),
        )


# ---------------------------------------------------------------- citations
def test_every_citation_resolves_to_the_evidence_it_points_at():
    evidence = payload()
    resolved = resolve_citations([GOOD, GOOD_2], evidence)
    assert resolved == {
        "E1": {
            "kind": "session_evidence",
            "text": "The bank pays well and my family likes it.",
        },
        "TD1": {
            "kind": "tendency",
            "text": "You keep the monthly cost steady when you can.",
        }
    }


def test_citations_are_read_in_the_order_the_justification_names_them():
    assert citations_in("Fits this [TD1] and that [E1].") == ("TD1", "E1")


# ---------------------------------------------------------------- the app path
def test_chat_ranker_returns_the_ranking_as_plain_dicts():
    client = FakeChatClient([good_reply()])
    rows = ChatRanker(client).rank(
        type(
            "Session",
            (),
            {"context_paragraph": CONTEXT, "decision_text": CONTEXT},
        )(),
        OPTIONS,
        payload(),
    )
    assert [row["option"] for row in rows] == OPTIONS
    assert all(type(row) is dict for row in rows)


def test_the_stub_ranker_ranks_nothing():
    assert StubRanker().rank(None, OPTIONS, payload()) == []


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "ranker.db"))
    auth.clear_store_cache()
    yield TestClient(api.app)
    api.set_runtime(None)
    auth.get_store().close()
    auth.clear_store_cache()


ADVICE = json.dumps(
    {
        "pattern": (
            "You set the monthly cost against how long you stay.\n\n"
            "Which one weighs more is still open."
        ),
        "tension": "The two paths pull in different directions.",
    }
)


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


def _signed_in_session(client):
    body = client.post(
        "/auth/register",
        json={
            "email": "ranker@example.com",
            "password": PASSWORD,
            "accepted_privacy_notice": True,
        },
    ).json()
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    opened = client.post(
        "/sessions",
        json={"name": "Job offer", "context_paragraph": CONTEXT, "options": OPTIONS},
        headers=headers,
    )
    assert opened.status_code == 200, opened.text
    return headers, opened.json()["session_id"]


def test_the_endpoint_returns_the_ranking_after_the_reading(client):
    from tests.ranker_support import ranking_reply

    chat = FakeChatClient([ADVICE, ranking_reply])
    api.set_runtime(_runtime(chat))
    headers, session_id = _signed_in_session(client)

    response = client.post(f"/sessions/{session_id}/advice", headers=headers)

    assert response.status_code == 200, response.text
    ranked = response.json()["ranked_options"]
    assert [item["option"] for item in ranked] == OPTIONS
    assert [item["rank"] for item in ranked] == [1, 2]
    # Every citation in the returned ranking resolves against what was sent.
    sent = json.loads(chat.calls[-1]["messages"][1]["content"])
    resolved = resolve_citations(ranked, sent)
    cited = {
        citation
        for item in ranked
        for citation in citations_in(item["justification"])
    }
    assert cited and cited == set(resolved)


def test_a_failing_ranker_keeps_the_reading_and_says_the_ranking_failed(client):
    chat = FakeChatClient([ADVICE, "not json", "still not json"])
    api.set_runtime(_runtime(chat))
    headers, session_id = _signed_in_session(client)

    response = client.post(f"/sessions/{session_id}/advice", headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    # The reading is kept and returned; only the ranking is missing.
    assert body["pattern"].strip() and body["tension"].strip()
    assert body["ranked_options"] == []
    assert body["ranking_status"] == "failed"
    detail = client.get(f"/sessions/{session_id}", headers=headers).json()
    assert [message["role"] for message in detail["saved_chat"]] == ["system"]


def test_the_ranking_is_retried_without_asking_for_a_second_reading(client):
    from tests.ranker_support import ranking_reply

    chat = FakeChatClient([ADVICE, "not json", "still not json", ranking_reply])
    api.set_runtime(_runtime(chat))
    headers, session_id = _signed_in_session(client)
    first = client.post(f"/sessions/{session_id}/advice", headers=headers).json()
    assert first["ranking_status"] == "failed"

    second = client.post(f"/sessions/{session_id}/advice", headers=headers)

    assert second.status_code == 200, second.text
    body = second.json()
    assert body["ranking_status"] == "ranked"
    assert [item["option"] for item in body["ranked_options"]] == OPTIONS
    # The reading is the same one, and no second reading was written.
    assert body["pattern"] == first["pattern"] and body["tension"] == first["tension"]
    detail = client.get(f"/sessions/{session_id}", headers=headers).json()
    assert [message["role"] for message in detail["saved_chat"]] == ["system"]
    # The retry asked the Ranker only: its payload carries no conversation.
    assert "chat" not in json.loads(chat.calls[-1]["messages"][1]["content"])


def test_a_failed_retry_leaves_the_reading_unranked_and_stored_once(client):
    chat = FakeChatClient([ADVICE, "not json", "still not json", "still not json"])
    api.set_runtime(_runtime(chat))
    headers, session_id = _signed_in_session(client)
    client.post(f"/sessions/{session_id}/advice", headers=headers)

    second = client.post(f"/sessions/{session_id}/advice", headers=headers)

    assert second.status_code == 200, second.text
    assert second.json()["ranking_status"] == "failed"
    assert second.json()["ranked_options"] == []
    detail = client.get(f"/sessions/{session_id}", headers=headers).json()
    assert len(detail["saved_chat"]) == 1


# ------------------------------------------------- wording: constructions
def _problems(justification: str, *, option: str = "Bank job", evidence: str = "") -> list[str]:
    """What the validator says about one justification in a two-option reply."""
    thin = payload(
        session_evidence=[{"id": "E1", "text": evidence or "The bank pays well."}]
    )
    thin["tendencies"][0]["sentence"] = evidence or "You keep the monthly cost steady."
    raw = reply(
        entry(option, 1, justification),
        entry("Startup job", 2, "This strains against the same worry [TD1]."),
    )
    try:
        validate_ranking(raw, options=[option, "Startup job"], payload=thin)
    except RankerOutputError as error:
        return list(error.errors)
    return []


ACCEPTED = [
    # The six the checks used to get wrong, in the direction of wrongly
    # rejecting: the person's own vocabulary and plain descriptions.
    "You need a place right now, and this one is ready [E1].",
    "The wish to choose month by month fits what you said [E1].",
    "This leaves you better able to leave early [E1].",
    "Take-home pay matters here, and this keeps it steady [TD1].",
    # Ordinary descriptions of fit and strain.
    "It keeps the monthly cost steady, as you described [TD1].",
    "This fits the pattern of finishing what you started [D1].",
    "Choosing this one keeps the commitment where it is [E1].",
    "This strains against the worry about a long contract [E1].",
    "It matches the decision to keep the room small [D1].",
    "You said the family likes it, and this keeps that [E1].",
    "This asks less of your savings each month [TD1].",
    "The option you described leaves the year open [E1].",
    # A tradeoff the person states is not advice.
    "You have to choose between cost and freedom here [E1].",
]

REJECTED = [
    # The six the checks used to get wrong, in the direction of wrongly
    # accepting: an order, advice, and a grade.
    ("Pick this one, the cost stays steady [E1].", "gives advice"),
    ("You would be wise to take this one [E1].", "gives advice"),
    ("The others are a mistake against this evidence [E1].", "judgment language"),
    # The constructions the document names.
    ("You should take this one for the cost [TD1].", "gives advice"),
    ("You must keep the commitment short here [TD1].", "gives advice"),
    ("You need to keep the commitment short [TD1].", "gives advice"),
    ("I recommend this one for the cost [TD1].", "gives advice"),
    ("This is the best choice for the month [TD1].", "gives advice"),
    ("Go with this one to keep the cost steady [TD1].", "gives advice"),
    ("Choose the bank job and keep the cost steady [TD1].", "gives advice"),
    ("Make sure the cost stays steady here [TD1].", "gives advice"),
    ("This is the better fit for what you said [TD1].", "judgment language"),
    ("This is a poor option for the cost you named [TD1].", "judgment language"),
    ("This is a mistake given the cost you named [TD1].", "judgment language"),
    ("This was the right thing to do with the money [TD1].", "judgment language"),
    # Advice without the word "you should": a recommendation and a disguised
    # imperative.
    ("I would take this one for the cost you named [TD1].", "gives advice"),
    ("This is the one to take for the cost you named [TD1].", "gives advice"),
]


@pytest.mark.parametrize("justification", ACCEPTED)
def test_plain_description_and_the_persons_own_words_are_accepted(justification):
    assert _problems(justification) == []


@pytest.mark.parametrize(("justification", "expected"), REJECTED)
def test_an_order_advice_or_a_grade_is_refused(justification, expected):
    problems = _problems(justification)
    assert any(expected in problem for problem in problems), problems


def test_words_taken_from_the_option_text_are_not_advice():
    """An option can be phrased as an order; quoting it is not giving one."""
    option = "You should take this one and keep the cost steady"
    assert _problems(f"This repeats the option you wrote: {option} [TD1].", option=option) == []


def test_words_taken_from_the_cited_evidence_are_not_judgment():
    evidence = "I am better able to leave early if the contract is short."
    assert _problems(
        "This keeps the contract short, which is how you are better able to leave early [E1].",
        evidence=evidence,
    ) == []
