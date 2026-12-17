"""The trait labels a reading must never use (4D item 8).

The ontology names each end of each trait ("risk-averse", "risk-seeking",
"short-term", "long-term", ...). Those names are for the data model and the
extraction prompt, not for something the person reads: a reading says what they
do in their own plain words. This module holds the vocabulary and one scan, so
the ranker and the advisor refuse a label the same way.
"""
from __future__ import annotations

import re

# The label words of the ontology, per trait, in the forms a model writes them.
TRAIT_LABELS: dict[str, tuple[str, ...]] = {
    "T01": ("risk tolerance", "risk-averse", "risk averse", "risk-avoidance",
            "risk avoidance", "risk-seeking", "risk seeking", "risk-taker",
            "averse to risk", "seeking risk"),
    "T02": ("time horizon", "short-term", "short term", "long-term", "long term",
            "short-sighted", "shortsighted", "long-sighted"),
    "T03": ("locus of priority", "other-first", "self-first", "others-first",
            "self-oriented", "other-oriented"),
    "T04": ("decisiveness speed", "decisiveness", "quick-deciding",
            "slow-deciding", "impulsive decider", "deliberate decider"),
    "T05": ("emotional weighting", "analytical weighting", "emotional thinker",
            "analytical thinker", "emotional vs analytical"),
    "T06": ("self-consistency", "self consistency", "inconsistent chooser",
            "consistent chooser"),
}
ALL_LABELS: tuple[str, ...] = tuple(
    sorted({label for labels in TRAIT_LABELS.values() for label in labels})
)
_PATTERNS = tuple(
    (label, re.compile(rf"(?<![A-Za-z]){re.escape(label)}(?![A-Za-z])", re.IGNORECASE))
    for label in ALL_LABELS
)


def label_hits(text: str) -> list[str]:
    """Every trait label in the text, longest form first, each one once.

    "decisiveness speed" contains "decisiveness", so a hit on the longer label
    is not also reported as the shorter one.
    """
    text = text or ""
    found: list[str] = []
    for label, pattern in _PATTERNS:
        if pattern.search(text) and not any(label in longer for longer in found):
            found.append(label)
    return [label for label in found if not any(
        label != other and label in other for other in found
    )]
