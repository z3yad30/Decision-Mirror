"""Aggregation engine: current trait scores from the observation history.

Implements docs/design/aggregation_policy.md (PROPOSED). Pure functions:
they never modify their input, never read the clock, never touch storage
or the network. Every tunable value comes from ``Settings``.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import fsum
from typing import Literal, Sequence

from decision_mirror.common.config import Settings
from decision_mirror.common.models import Source, TraitId, TraitObservation

# T06 is computed by profiling/self_consistency.py (WP4), never here.
AGGREGATED_TRAITS: tuple[TraitId, ...] = (
    TraitId.T01,
    TraitId.T02,
    TraitId.T03,
    TraitId.T04,
    TraitId.T05,
)

Status = Literal["sufficient", "insufficient"]


@dataclass(frozen=True)
class TraitState:
    score: float | None
    confidence: float
    status: Status
    n_observations_used: int
    n_quiz: int
    n_decision: int


def _empty_state() -> TraitState:
    return TraitState(
        score=None,
        confidence=0.0,
        status="insufficient",
        n_observations_used=0,
        n_quiz=0,
        n_decision=0,
    )


def observation_weight(observation: TraitObservation, settings: Settings) -> float:
    """w = confidence x source_weight x situational_weight (policy section 3).

    A null score has no weight. The situational factor's category is never
    looked at, only whether a factor is present.
    """
    if observation.score is None:
        return 0.0
    source_weight = settings.quiz_weight if observation.source == Source.QUIZ else 1.0
    situational_weight = (
        settings.situational_weight if observation.situational_factor is not None else 1.0
    )
    return observation.confidence * source_weight * situational_weight


def compute_trait_state(
    observations: Sequence[TraitObservation], settings: Settings
) -> TraitState:
    """Aggregate the observations of ONE user for ONE trait."""
    if settings.recency_half_life_days is not None:
        raise NotImplementedError(
            "recency decay is not part of aggregation v1 (policy section 6)"
        )
    if len({observation.trait_id for observation in observations}) > 1:
        raise ValueError("compute_trait_state expects observations of a single trait")

    weights: list[float] = []
    weighted_scores: list[float] = []
    n_quiz = 0
    n_decision = 0
    for observation in observations:
        weight = observation_weight(observation, settings)
        if weight <= 0.0:  # null score or zero confidence: contributes nothing
            continue
        weights.append(weight)
        weighted_scores.append(weight * observation.score)  # type: ignore[operator]
        if observation.source == Source.QUIZ:
            n_quiz += 1
        else:
            n_decision += 1

    total_weight = fsum(weights)
    if total_weight <= 0.0:
        return _empty_state()

    return TraitState(
        score=fsum(weighted_scores) / total_weight,
        confidence=total_weight / (total_weight + settings.confidence_k),
        status="sufficient",
        n_observations_used=len(weights),
        n_quiz=n_quiz,
        n_decision=n_decision,
    )


def compute_profile(
    observations: Sequence[TraitObservation], settings: Settings
) -> dict[TraitId, TraitState]:
    """State of T01-T05 for one user. T06 observations are ignored."""
    return {
        trait_id: compute_trait_state(
            [o for o in observations if o.trait_id == trait_id], settings
        )
        for trait_id in AGGREGATED_TRAITS
    }
