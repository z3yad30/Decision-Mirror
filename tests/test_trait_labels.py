"""4D item 8: no trait label in a tendency sentence, a reading or a ranking."""
from __future__ import annotations

import pytest

from decision_mirror.advisory import advisor
from decision_mirror.advisory.labels import ALL_LABELS, TRAIT_LABELS, label_hits
from decision_mirror.advisory.ranker import RankerOutputError, validate_ranking
from decision_mirror.advisory.tendencies import TENDENCY_TRAITS, build_tendencies


class State:
    def __init__(self, score=0.8, confidence=0.9, n_decision=3):
        self.score = score
        self.confidence = confidence
        self.n_decision = n_decision
        self.n_quiz = 0


@pytest.mark.parametrize("trait", TENDENCY_TRAITS, ids=lambda trait: trait.value)
def test_no_tendency_sentence_uses_a_trait_label(trait):
    tendencies = build_tendencies({trait: State()}, [])

    assert tendencies
    for tendency in tendencies:
        assert label_hits(tendency.sentence) == [], tendency.sentence


def test_every_ontology_label_is_recognised():
    for labels in TRAIT_LABELS.values():
        for label in labels:
            assert label_hits(f"you are {label} here") == [label]


def test_a_plain_sentence_has_no_label():
    assert label_hits("You kept the monthly cost steady and said so plainly.") == []


def test_a_ranking_that_uses_a_label_is_refused():
    payload = {
        "context": "Two offers.",
        "options": ["Bank job", "Startup job"],
        "history": {"level": "established"},
        "tendencies": [{"id": "TD1", "sentence": "leans toward taking risk"}],
        "similar_decisions": [],
        "session_evidence": [{"id": "E1", "text": "The bank pays well."}],
    }
    reply = (
        '{"ranked_options": ['
        '{"option": "Bank job", "rank": 1, "justification": '
        '"This fits the pay you named [TD1], while you are risk-averse [E1]."},'
        '{"option": "Startup job", "rank": 2, "justification": '
        '"This fits the work [E1], while it strains the pay [TD1]."}]}'
    )

    with pytest.raises(RankerOutputError, match="trait label"):
        validate_ranking(reply, options=payload["options"], payload=payload)


def test_the_advisor_refuses_a_reading_with_a_label():
    reading = (
        '{"pattern": "You are risk-averse about the money, which is why the '
        'cheaper option keeps its pull.", "tension": "The work you want sits '
        'with the offer that pays less."}'
    )

    with pytest.raises(Exception) as caught:
        advisor.check_advice(
            reading,
            options=["Bank job", "Startup job"],
            payload={"similar_decisions": [], "session_evidence": []},
            person_words=["I want the work I actually like."],
            session_text=["Two offers."],
        )

    assert "trait label" in str(caught.value)
