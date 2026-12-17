"""The tendencies the reading may lean on (Stage 4.1).

A tendency is one plain sentence about how the person decides, built from a
trait score, with an evidence word and, where there is one, a quote from the
person's own words behind that trait. The reading may use these sentences and
must not invent others.

No numbers leave this module: the score decides which side of a trait the
sentence describes, and then it is not mentioned again.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from decision_mirror.common.models import TraitId

# The plain wording for each side of each trait. Reused from the ontology's own
# poles (TRAIT_NAMES and the describer's pole words) rather than invented here.
WORDING: dict[TraitId, dict[str, str]] = {
    TraitId.T01: {
        "low": "leans toward avoiding risk",
        "high": "leans toward taking risk",
    },
    TraitId.T02: {
        # Plain words, not the ontology's "short-term"/"long-term" labels.
        "low": "leans toward what happens soon",
        "high": "leans toward what happens later",
    },
    TraitId.T03: {
        "low": "weighs other people's interests first",
        "high": "weighs their own interests first",
    },
    TraitId.T04: {
        "low": "takes time before deciding",
        "high": "decides quickly",
    },
    TraitId.T05: {
        "low": "weighs feelings heavily",
        "high": "weighs analysis heavily",
    },
}
TENDENCY_TRAITS = tuple(WORDING)
MAX_QUOTES = 2
# Below this the evidence is called thin in words the reading can use.
ADEQUATE_CONFIDENCE = 0.5
ADEQUATE_OBSERVATIONS = 2


@dataclass(frozen=True)
class Tendency:
    """One plain sentence about how the person decides, and what it rests on."""

    id: str
    trait_id: str
    sentence: str
    evidence: str  # "thin" or "adequate"
    supporting_quotes: tuple[str, ...] = field(default_factory=tuple)

    def as_payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "sentence": self.sentence,
            "evidence": self.evidence,
            "supporting_quotes": list(self.supporting_quotes),
        }


def _quotable(observation: Any) -> bool:
    """Only the person's own words are quotable.

    A quiz answer's evidence is the text of an option the product wrote, not
    something the person said, so it is never sent as a quote (Stage 4A.1).
    """
    source = str(getattr(observation, "source", "")).split(".")[-1].lower()
    return source != "quiz"


def _quotes_for(
    trait_id: TraitId,
    observations: Iterable[Any],
    already_used: set[str] | None = None,
) -> tuple[str, ...]:
    """The person's own words behind this trait, at most two, in order.

    A quote already used under another tendency is skipped, so one sentence
    never stands behind two different traits. A trait with nothing of its own
    gets an empty list rather than a borrowed quote (Stage 4A.1).
    """
    quotes: list[str] = []
    used = already_used if already_used is not None else set()
    for observation in observations:
        seen_trait = str(getattr(observation, "trait_id", "")).split(".")[-1]
        if seen_trait != trait_id.value or not _quotable(observation):
            continue
        for quote in getattr(observation, "evidence", ()) or ():
            text = str(quote).strip()
            if text and text not in quotes and text not in used:
                quotes.append(text)
            if len(quotes) >= MAX_QUOTES:
                return tuple(quotes)
    return tuple(quotes)


def build_tendencies(
    profile: Mapping[Any, Any],
    observations: Sequence[Any] = (),
) -> list[Tendency]:
    """One tendency per trait that has a score, in trait order."""
    tendencies: list[Tendency] = []
    used_quotes: set[str] = set()
    for trait in TENDENCY_TRAITS:
        state = profile.get(trait) or profile.get(trait.value)
        score = getattr(state, "score", None)
        if score is None:
            continue
        side = "high" if float(score) >= 0.5 else "low"
        confidence = float(getattr(state, "confidence", 0.0) or 0.0)
        seen = int(getattr(state, "n_decision", 0) or 0) + int(
            getattr(state, "n_quiz", 0) or 0
        )
        evidence = (
            "adequate"
            if confidence >= ADEQUATE_CONFIDENCE and seen >= ADEQUATE_OBSERVATIONS
            else "thin"
        )
        quotes = _quotes_for(trait, observations, used_quotes)
        used_quotes.update(quotes)
        tendencies.append(
            Tendency(
                id=f"TD{len(tendencies) + 1}",
                trait_id=trait.value,
                sentence=WORDING[trait][side],
                evidence=evidence,
                supporting_quotes=quotes,
            )
        )
    return tendencies
