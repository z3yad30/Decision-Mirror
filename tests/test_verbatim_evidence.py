"""Evidence quotes must be the decision's own words."""

from decision_mirror.common.models import TraitId, TraitObservation
from decision_mirror.extraction.verbatim import (
    enforce_verbatim,
    sentences,
    verbatim_quotes,
)

TEXT = (
    "I can share a flat with two friends near the university. "
    "It would eat most of what I save every month. "
    "The independence matters to me."
)


def _observation(trait: TraitId, evidence: list[str]) -> TraitObservation:
    return TraitObservation(
        trait_id=trait,
        score=0.5,
        confidence=0.5,
        evidence=evidence,
        context_notes="",
        source="decision",
    )


def test_a_quote_that_is_not_in_the_text_is_not_a_quote():
    assert verbatim_quotes(TEXT, ["It would eat most of what I save every month"]) == [
        "It would eat most of what I save every month"
    ]
    assert verbatim_quotes(TEXT, ["I keep circling the risk of giving up my job"]) == []


def test_a_tidied_quote_is_rejected():
    # Same meaning, different words: the panel would be showing words nobody wrote.
    assert verbatim_quotes(TEXT, ["it would eat most of what I save"]) == []
    assert verbatim_quotes(TEXT, ["It would eat most of what I save each month."]) == []


def test_a_trait_without_a_verbatim_quote_falls_back_to_its_own_sentence():
    observations = [
        _observation(TraitId.T01, ["I save most of what I earn every month."]),
    ]

    [repaired] = enforce_verbatim(TEXT, observations)

    assert repaired.evidence == [sentences(TEXT)[1]]
    assert repaired.evidence[0] in TEXT


def test_verbatim_quotes_are_kept_untouched():
    quote = "The independence matters to me."
    [repaired] = enforce_verbatim(TEXT, [_observation(TraitId.T03, [quote])])

    assert repaired.evidence == [quote]


def test_two_traits_do_not_share_the_same_fallback_sentence():
    observations = [
        _observation(TraitId.T01, ["a paraphrase about money"]),
        _observation(TraitId.T03, ["another paraphrase about money"]),
    ]

    first, second = enforce_verbatim(TEXT, observations)

    assert first.evidence[0] in TEXT
    assert second.evidence[0] in TEXT
    assert first.evidence != second.evidence


def test_a_decision_with_no_sentence_leaves_the_evidence_empty():
    [repaired] = enforce_verbatim("", [_observation(TraitId.T01, ["anything"])])

    assert repaired.evidence == []
