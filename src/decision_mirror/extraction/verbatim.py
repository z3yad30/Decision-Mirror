"""Evidence quotes are the person's own words, or they are not quotes.

The extractor is asked for verbatim spans of the decision text. A model can
still paraphrase, join two sentences or tidy a phrase, and a quote that is not
in the text turns the evidence panel into a lie: it shows words the person
never wrote. This module enforces the rule at the only place that matters, the
moment the extraction is stored, so everything downstream can trust the quotes.

Rules:

* a quote is kept only if it appears character for character in the decision
  text; nothing is trimmed, rebuilt or normalised into a match;
* a trait left without a verbatim quote is given a sentence of the decision's
  own text instead, chosen deterministically from the sentences no other trait
  is using, so the panel still shows the person's words.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

__all__ = [
    "EVIDENCE_ORIGINS",
    "enforce_verbatim",
    "enforce_verbatim_with_origin",
    "sentences",
    "verbatim_quotes",
]

# Where a trait's stored evidence came from, recorded with the row.
EVIDENCE_ORIGINS = ("model", "partial", "fallback", "none")

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def sentences(text: str) -> list[str]:
    """The decision text split into sentences, trimmed, in order."""
    return [part.strip() for part in _SENTENCE_END.split(text) if part.strip()]


def verbatim_quotes(text: str, quotes: Iterable[str]) -> list[str]:
    """Only the quotes that appear exactly in ``text``, in the order given."""
    kept: list[str] = []
    for quote in quotes:
        if quote and quote in text and quote not in kept:
            kept.append(quote)
    return kept


def _words(value: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9']+", value.lower()) if len(word) > 2}


def _best_sentence(text: str, discarded: Sequence[str], taken: set[str]) -> str | None:
    """The sentence of the text that best stands in for the discarded quotes.

    Overlap with what the model wrote decides, so the fallback stays about the
    same thing; ties go to the earliest sentence. Sentences another trait is
    already using are skipped while any remain.
    """
    candidates = [item for item in sentences(text) if item]
    if not candidates:
        return None
    wanted = set()
    for quote in discarded:
        wanted |= _words(quote)

    def rank(index_and_sentence: tuple[int, str]) -> tuple[int, int]:
        index, sentence = index_and_sentence
        overlap = len(_words(sentence) & wanted)
        return (-overlap, index)

    free = [item for item in enumerate(candidates) if item[1] not in taken]
    pool = free or list(enumerate(candidates))
    return min(pool, key=rank)[1]


def enforce_verbatim_with_origin(decision_text: str, observations: Iterable) -> list:
    """Return observations whose evidence is verbatim, each saying where it came from.

    Every observation comes back with ``evidence`` (what is stored),
    ``model_evidence`` (what the model wrote, before anything was dropped) and
    ``evidence_origin``: ``model`` when every quote survived, ``partial`` when
    some were dropped, ``fallback`` when none survived and a sentence of the
    decision was substituted, and ``none`` when the trait had no score.
    """
    text = decision_text or ""
    used: set[str] = set()
    result = []

    for observation in observations:
        if getattr(observation, "score", None) is None:
            # A trait the decision said nothing about carries no evidence at all.
            result.append(
                observation.model_copy(
                    update={
                        "evidence": [],
                        "model_evidence": list(
                            getattr(observation, "evidence", []) or []
                        ),
                        "evidence_origin": "none",
                    }
                )
            )
            continue
        quotes = list(getattr(observation, "evidence", []) or [])
        kept = verbatim_quotes(text, quotes)
        origin = "model"
        if not kept:
            discarded = [quote for quote in quotes if quote]
            fallback = _best_sentence(text, discarded, used)
            if fallback:
                kept = [fallback]
            origin = "fallback"
        elif len(kept) < len([quote for quote in quotes if quote]):
            origin = "partial"
        used.update(kept)
        result.append(
            observation.model_copy(
                update={
                    "evidence": kept,
                    "model_evidence": quotes,
                    "evidence_origin": origin,
                }
            )
        )

    return result


def enforce_verbatim(decision_text: str, observations: Iterable) -> list:
    """Return observations whose evidence is all verbatim, with a fallback."""
    return enforce_verbatim_with_origin(decision_text, observations)
