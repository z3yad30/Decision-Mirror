from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from math import sqrt
from typing import Iterable, Literal, Sequence

from decision_mirror.common.config import Settings
from decision_mirror.common.models import TraitId, _normalize_utc_datetime

Tier = Literal["hidden", "moderate", "strong"]


@dataclass(frozen=True)
class T06State:
    value: float | None
    tier: Tier
    usable_count: int
    shift_flag: bool


def _decimal(value: object) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def shift_flag(
    usable_scores: Iterable[object],
    shift_window: int,
    shift_threshold: object,
    min_usable: int | None = None,
) -> bool:
    """Return whether the last window mean differs from all earlier usable scores."""
    scores = [_decimal(value) for value in usable_scores]
    if shift_window < 1:
        raise ValueError("shift_window must be at least 1")
    required_min = Settings().t06_min_usable if min_usable is None else min_usable
    if required_min < 0:
        raise ValueError("min_usable must be non-negative")
    if len(scores) < required_min or len(scores) < shift_window + 2:
        return False

    threshold = _decimal(shift_threshold)
    recent = scores[-shift_window:]
    earlier = scores[:-shift_window]
    recent_mean = sum(recent, Decimal(0)) / Decimal(len(recent))
    earlier_mean = sum(earlier, Decimal(0)) / Decimal(len(earlier))
    return abs(recent_mean - earlier_mean) >= threshold


def _value(source: object, name: str, default: object = None) -> object:
    if isinstance(source, dict):
        return source.get(name, default)
    return getattr(source, name, default)


def _status(source: object) -> str:
    value = _value(source, "status")
    return str(getattr(value, "value", value)).lower()


def _decision_situational_factor(decision: object) -> object:
    return _value(decision, "situational_factor")


def _factor_category(factor: object) -> str | None:
    """Return a situational factor's category as a plain lowercase string.

    A factor stored as a model or as a dict carries its category; a bare string
    or a dict without one has no category, and then there is nothing to match.
    """
    if isinstance(factor, dict):
        category = factor.get("category")
    else:
        category = _value(factor, "category")
    category = getattr(category, "value", category)
    if isinstance(category, str) and category.strip():
        return category.strip().lower()
    return None


def _factor_excludes_decision(factor: object, excluding: frozenset[str]) -> bool:
    """Whether a situational factor means the decision showed no real choice.

    Only a factor whose category says the person had no choice removes the
    decision from T06. A factor with no readable category is kept as context
    and the decision still counts.
    """
    if factor is None:
        return False
    category = _factor_category(factor)
    return category is not None and category in excluding


def _trait_entries(decision: object) -> dict[object, object]:
    traits = _value(decision, "traits", None)
    if isinstance(traits, dict):
        return traits

    observations = _value(decision, "observations", None)
    if isinstance(observations, Sequence):
        entries: dict[object, object] = {}
        for observation in observations:
            trait_id = _value(observation, "trait_id")
            key = getattr(trait_id, "value", trait_id)
            entries[key] = observation
        return entries
    return {}


def _trait_score_and_factor(trait_entry: object, decision: object) -> tuple[object, object]:
    if isinstance(trait_entry, dict):
        score = trait_entry.get("score")
        factor = trait_entry.get("situational_factor")
    else:
        score = _value(trait_entry, "score")
        factor = _value(trait_entry, "situational_factor")

    if factor is None:
        factor = _decision_situational_factor(decision)
    return score, factor


def _history_sort_key(decision: object) -> tuple[int, datetime, str]:
    date_value = _value(decision, "decision_date", _value(decision, "date", None))
    decision_id = str(_value(decision, "decision_id", _value(decision, "id", "")) or "")
    if date_value is None:
        return (1, datetime.min.replace(tzinfo=timezone.utc), decision_id)
    normalized = _normalize_utc_datetime(date_value)
    if not isinstance(normalized, datetime):
        return (1, datetime.min.replace(tzinfo=timezone.utc), decision_id)
    return (0, normalized, decision_id)


def compute_t06(
    decisions: Iterable[object],
    settings: Settings,
) -> dict[TraitId, T06State]:
    """Compute T01-T05 self-consistency states from a decision history.

    An approved decision counts for a trait when it has a score for that trait
    and no situational factor that says the person had no real choice. Any
    other situational factor stays on the decision as context.
    """
    ordered = sorted(list(decisions), key=_history_sort_key)
    excluding = frozenset(
        str(category).strip().lower()
        for category in settings.t06_excluding_factor_categories
        if str(category).strip()
    )
    traits = (
        TraitId.T01,
        TraitId.T02,
        TraitId.T03,
        TraitId.T04,
        TraitId.T05,
    )
    result: dict[TraitId, T06State] = {}

    for trait in traits:
        trait_key = trait.value
        usable_scores: list[float] = []
        for decision in ordered:
            if _status(decision) != "approved":
                continue
            entries = _trait_entries(decision)
            entry = entries.get(trait_key, entries.get(trait))
            if entry is None:
                continue
            score, factor = _trait_score_and_factor(entry, decision)
            if score is None or _factor_excludes_decision(factor, excluding):
                continue
            usable_scores.append(float(score))

        count = len(usable_scores)
        if count < settings.t06_min_usable:
            tier: Tier = "hidden"
            value = None
        else:
            tier = "strong" if count >= settings.t06_strong_at else "moderate"
            mean = sum(usable_scores) / count
            variance = sum((score - mean) ** 2 for score in usable_scores) / count
            value = 1.0 - 2.0 * sqrt(variance)

        result[trait] = T06State(
            value=value,
            tier=tier,
            usable_count=count,
            shift_flag=shift_flag(
                usable_scores,
                settings.shift_window,
                settings.shift_threshold,
                min_usable=settings.t06_min_usable,
            ),
        )

    return result
