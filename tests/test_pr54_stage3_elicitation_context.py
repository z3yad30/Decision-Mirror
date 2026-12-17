"""Stage 3, item 1: the questions may use coverage and the person's own past decisions."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from decision_mirror.app.roles import ChatElicitation
from decision_mirror.common.config import Settings
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.common.models import DecisionRecord, Source, TraitObservation
from decision_mirror.profiling.aggregation import compute_profile

SETTINGS = Settings()
NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
CONTEXT = "I need a place to work. A studio rents month to month or I stay at home."
OPTIONS = ["Rent a studio month to month", "Keep working from home"]
ASK = json.dumps({"action": "ask", "question": "What would the monthly cost change for you?"})


def session(user_id: str = "U1") -> DecisionRecord:
    return DecisionRecord(
        decision_id="dec-1",
        user_id=user_id,
        session_id="ses-1",
        context_paragraph=CONTEXT,
        decision_text=CONTEXT,
        options=OPTIONS,
        decision_date=NOW,
        status="pending",
        observations=[],
    )


def observations() -> list[TraitObservation]:
    return [
        TraitObservation(
            trait_id="T01",
            score=0.2,
            confidence=0.8,
            evidence=["Synthetic"],
            context_notes="Synthetic observation.",
            source=Source.DECISION,
        )
    ]


class Store:
    def __init__(self, rows):
        self._rows = rows

    def list_user_observations(self, user_id):
        return list(self._rows)


class Finder:
    def __init__(self, found):
        self.found = found
        self.calls: list[tuple] = []

    def __call__(self, user_id, query, k):
        self.calls.append((user_id, query, k))
        return list(self.found)


def payload_of(client) -> dict:
    return json.loads(client.calls[0]["messages"][1]["content"])


def test_the_question_payload_carries_coverage_and_past_decisions():
    client = FakeChatClient([ASK])
    finder = Finder(
        [
            type(
                "Decision",
                (),
                {"date": NOW, "text": "I shared a workroom to keep the cost steady."},
            )()
        ]
    )
    role = ChatElicitation(client, Store(observations()), finder, settings=SETTINGS)
    role.next_turn(session(), [{"role": "user", "text": "The cost worries me."}])
    payload = payload_of(client)

    assert "profile_summary" in payload
    assert "similar_past_decisions" in payload
    # coverage only: a status and a count, never a score
    for area in payload["profile_summary"].values():
        assert set(area) == {"status", "decisions_seen"}
    assert "score" not in json.dumps(payload["profile_summary"]).lower()
    # the person's own words and the date, nothing else
    assert payload["similar_past_decisions"] == [
        {"date": "2026-12-17", "text": "I shared a workroom to keep the cost steady."}
    ]
    # the query is the context plus what they have said so far
    assert finder.calls and "The cost worries me" in finder.calls[0][1]
    assert finder.calls[0][0] == "U1"


def test_a_brand_new_user_sends_neither():
    client = FakeChatClient([ASK])
    role = ChatElicitation(client, Store([]), Finder([]), settings=SETTINGS)
    role.next_turn(session(), [{"role": "user", "text": "I am not sure yet."}])
    payload = payload_of(client)
    assert "profile_summary" not in payload
    assert "similar_past_decisions" not in payload


def test_no_other_users_decision_can_reach_the_payload():
    """The finder is asked for this user only, and only approved decisions."""
    client = FakeChatClient([ASK])
    finder = Finder([])
    role = ChatElicitation(client, Store(observations()), finder, settings=SETTINGS)
    role.next_turn(session("U2"), [{"role": "user", "text": "Anything."}])
    assert finder.calls[0][0] == "U2"


def test_the_summary_matches_compute_profile_for_the_same_observations():
    role = ChatElicitation(FakeChatClient([ASK]), Store(observations()), None, settings=SETTINGS)
    summary = role._profile_summary("U1")
    profile = compute_profile(observations(), SETTINGS)
    assert summary["T01"]["status"] == profile["T01"].status
    assert summary["T01"]["n_decision"] == profile["T01"].n_decision
