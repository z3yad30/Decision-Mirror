"""4D item 10: a quote is labelled by where it really came from."""
from __future__ import annotations

from decision_mirror.app.services import _basis_from_payload

FROM_HERE = "I want the work I actually like."
FROM_BEFORE = "Last year I chose the safer offer."


def payload():
    return {
        "session_evidence": [{"id": "E1", "text": FROM_HERE}],
        "similar_decisions": [{"id": "D1", "date": "2026-01-04", "text": FROM_BEFORE}],
        "tendencies": [
            {"id": "TD1", "sentence": "leans toward taking risk",
             "supporting_quotes": [FROM_HERE]},
            {"id": "TD2", "sentence": "leans toward what happens later",
             "supporting_quotes": [FROM_BEFORE]},
        ],
    }


def test_a_quote_from_this_conversation_is_not_called_an_earlier_decision():
    basis = _basis_from_payload(payload(), [])

    by_text = {item.text: item.label for item in basis}
    assert by_text[FROM_HERE] == "Your own words in this conversation"
    assert by_text[FROM_BEFORE] == "Your own words from an earlier decision"


def test_a_past_decision_keeps_its_date_label():
    basis = _basis_from_payload(payload(), [])

    labels = [item.label for item in basis if item.text == FROM_BEFORE]
    assert "An earlier decision: 2026-01-04" in labels
    # The same sentence also stands behind a tendency, and that copy is labelled
    # as the person's own words from an earlier decision.
    assert "Your own words from an earlier decision" in labels


def test_both_origins_can_appear_in_one_payload():
    labels = {item.label for item in _basis_from_payload(payload(), [])}

    assert "Your own words in this conversation" in labels
    assert "Your own words from an earlier decision" in labels
