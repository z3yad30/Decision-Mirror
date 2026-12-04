"""Synthetic user data generator and labelling guard for Decision Mirror (WP8).

All generated records are strictly synthetic, prefixed with ``SYN_``, marked with
``synthetic: true``, and carry a non-empty ``synthetic_label`` string.
"""
from __future__ import annotations

import random
from copy import deepcopy
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable

SYNTHETIC_LABEL = "SYNTHETIC_TEST_DATA_NOT_MEASURED"
TRAIT_IDS = ("T01", "T02", "T03", "T04", "T05")


def _utc_midnight_iso(value: str | date | datetime) -> str:
    if isinstance(value, str):
        value = date.fromisoformat(value)
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    return datetime.combine(value, time.min, tzinfo=timezone.utc).isoformat()


def refuse_unlabelled(records: Iterable[dict[str, Any]]) -> None:
    """Raise ValueError if any record lacks valid synthetic labelling.

    Checks the top-level record as well as any nested ``users``,
    ``decisions`` or ``quiz_observations`` lists.
    """
    if isinstance(records, dict):
        records = [records]

    for index, record in enumerate(records):
        _validate_single_record(record, context=f"record[{index}]")

        for user_idx, user in enumerate(record.get("users", [])):
            _validate_single_record(
                user,
                context=f"record[{index}].users[{user_idx}]",
            )
            for dec_idx, decision in enumerate(user.get("decisions", [])):
                _validate_single_record(
                    decision,
                    context=f"record[{index}].users[{user_idx}].decisions[{dec_idx}]",
                )
            for obs_idx, obs in enumerate(user.get("quiz_observations", [])):
                _validate_single_record(
                    obs,
                    context=f"record[{index}].users[{user_idx}].quiz_observations[{obs_idx}]",
                )

        for dec_idx, decision in enumerate(record.get("decisions", [])):
            _validate_single_record(
                decision,
                context=f"record[{index}].decisions[{dec_idx}]",
            )

        for obs_idx, obs in enumerate(record.get("quiz_observations", [])):
            _validate_single_record(
                obs,
                context=f"record[{index}].quiz_observations[{obs_idx}]",
            )


def _validate_single_record(record: Any, context: str) -> None:
    if not isinstance(record, dict):
        raise ValueError(f"{context}: expected dict, got {type(record).__name__}")

    if record.get("synthetic") is not True:
        raise ValueError(
            f"{context}: unlabelled synthetic data refused (missing 'synthetic: true')."
        )

    label = record.get("synthetic_label")
    if not isinstance(label, str) or not label.strip():
        raise ValueError(
            f"{context}: unlabelled synthetic data refused (missing non-empty 'synthetic_label')."
        )

    record_id = record.get("user_id") or record.get("id") or record.get("observation_id")
    if isinstance(record_id, str) and not record_id.startswith("SYN_"):
        raise ValueError(
            f"{context}: synthetic id '{record_id}' must start with 'SYN_'."
        )


def _make_traits(rng: random.Random) -> dict[str, dict[str, float]]:
    return {
        trait_id: {
            "score": round(rng.uniform(0.25, 0.85), 2),
            "confidence": round(rng.uniform(0.70, 0.90), 2),
        }
        for trait_id in TRAIT_IDS
    }


def _make_decision(
    *,
    decision_id: str,
    decision_date: date | datetime,
    description: str,
    status: str,
    traits: dict[str, Any],
    situational_factor: dict[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "id": decision_id,
        "date": _utc_midnight_iso(decision_date),
        "description": description,
        "status": status,
        "synthetic": True,
        "synthetic_label": SYNTHETIC_LABEL,
        "traits": traits,
        "situational_factor": situational_factor,
    }


def _build_quiz_only_user(rng: random.Random) -> dict[str, Any]:
    observations = []
    for idx in range(1, 26):
        trait_id = TRAIT_IDS[(idx - 1) % len(TRAIT_IDS)]
        observations.append(
            {
                "observation_id": f"SYN_QUIZ_ONLY_Q{idx:02d}",
                "question_id": f"Q{idx:02d}",
                "trait_id": trait_id,
                "score": round(rng.uniform(0.20, 0.80), 2),
                "confidence": 0.30,
                "source": "quiz",
                "synthetic": True,
                "synthetic_label": SYNTHETIC_LABEL,
            }
        )

    return {
        "user_id": "SYN_QUIZ_ONLY",
        "profile_type": "quiz_only",
        "synthetic": True,
        "synthetic_label": SYNTHETIC_LABEL,
        "quiz_observations": observations,
        "decisions": [],
    }


def _build_below_min_user(rng: random.Random) -> dict[str, Any]:
    descriptions = [
        "I picked a quieter desk corner near the window for morning reading.",
        "I chose a smaller backpack for short weekend bus trips.",
        "I switched to a weekly grocery list to reduce wasted produce.",
    ]
    base_date = date(2025, 4, 10)
    decisions = [
        _make_decision(
            decision_id=f"SYN_BELOW_MIN_{idx:02d}",
            decision_date=base_date + timedelta(days=idx * 35),
            description=text,
            status="approved",
            traits=_make_traits(rng),
        )
        for idx, text in enumerate(descriptions, start=1)
    ]
    return {
        "user_id": "SYN_BELOW_MIN",
        "profile_type": "below_t06_minimum",
        "synthetic": True,
        "synthetic_label": SYNTHETIC_LABEL,
        "quiz_observations": [],
        "decisions": decisions,
    }


def _build_moderate_t06_user(rng: random.Random) -> dict[str, Any]:
    descriptions = [
        "I compared two local internet plans before signing a one-year contract.",
        "I bought a refurbished desk lamp instead of ordering a new model.",
        "I joined a Saturday running group after checking the weekly route length.",
        "I moved my monthly savings transfer to the first day after payday.",
        "I kept my older bicycle and replaced only the worn brake pads.",
    ]
    base_date = date(2025, 1, 15)
    decisions = [
        _make_decision(
            decision_id=f"SYN_MODERATE_{idx:02d}",
            decision_date=base_date + timedelta(days=idx * 40),
            description=text,
            status="approved",
            traits=_make_traits(rng),
        )
        for idx, text in enumerate(descriptions, start=1)
    ]
    return {
        "user_id": "SYN_MODERATE",
        "profile_type": "moderate_t06",
        "synthetic": True,
        "synthetic_label": SYNTHETIC_LABEL,
        "quiz_observations": [],
        "decisions": decisions,
    }


def _build_omar_user() -> dict[str, Any]:
    """Exact reproduction of docs/tasks/task-5-profile-engine/source/omar_reference_scenario.md."""
    decisions = [
        {
            "id": "SYN_OMAR_01",
            "date": "2024-02-11",
            "description": "I took a smaller workshop room after comparing several lease terms.",
            "status": "approved",
            "synthetic": True,
            "synthetic_label": SYNTHETIC_LABEL,
            "traits": {
                "T01": {"score": 0.43, "confidence": 0.82},
                "T02": {"score": 0.34, "confidence": 0.78},
                "T03": {"score": 0.30, "confidence": 0.72},
                "T04": {"score": 0.62, "confidence": 0.81},
                "T05": {"score": 0.40, "confidence": 0.75},
            },
            "situational_factor": None,
        },
        {
            "id": "SYN_OMAR_02",
            "date": "2024-04-03",
            "description": "I booked a mountain lodge only after reviewing the cancellation options.",
            "status": "approved",
            "synthetic": True,
            "synthetic_label": SYNTHETIC_LABEL,
            "traits": {
                "T01": {"score": 0.48, "confidence": 0.84},
                "T02": {"score": 0.41, "confidence": 0.80},
                "T03": {"score": 0.40, "confidence": 0.76},
                "T04": {"score": 0.58, "confidence": 0.79},
                "T05": {"score": 0.45, "confidence": 0.78},
            },
            "situational_factor": None,
        },
        {
            "id": "SYN_OMAR_03",
            "date": "2024-07-22",
            "description": "I replaced an aging screen with a refurbished unit after testing samples.",
            "status": "approved",
            "synthetic": True,
            "synthetic_label": SYNTHETIC_LABEL,
            "traits": {
                "T01": {"score": 0.52, "confidence": 0.86},
                "T02": {"score": 0.48, "confidence": 0.82},
                "T03": {"score": 0.50, "confidence": 0.80},
                "T04": {"score": 0.60, "confidence": 0.83},
                "T05": {"score": 0.50, "confidence": 0.81},
            },
            "situational_factor": None,
        },
        {
            "id": "SYN_OMAR_04",
            "date": "2024-10-14",
            "description": "I delayed a neighborhood planting plot until the annual fee was confirmed.",
            "status": "approved",
            "synthetic": True,
            "synthetic_label": SYNTHETIC_LABEL,
            "traits": {
                "T01": {"score": 0.57, "confidence": 0.88},
                "T02": {"score": 0.55, "confidence": 0.84},
                "T03": {"score": 0.60, "confidence": 0.82},
                "T04": {"score": 0.56, "confidence": 0.85},
                "T05": {"score": 0.55, "confidence": 0.83},
            },
            "situational_factor": None,
        },
        {
            "id": "SYN_OMAR_05",
            "date": "2025-01-08",
            "description": "A rail service interruption reshaped my route choice for the regional fair.",
            "status": "approved",
            "synthetic": True,
            "synthetic_label": SYNTHETIC_LABEL,
            "traits": {
                "T01": {"score": 0.16, "confidence": 0.70},
                "T02": {"score": 0.61, "confidence": 0.70},
                "T03": {"score": 0.65, "confidence": 0.70},
                "T04": {"score": 0.55, "confidence": 0.70},
                "T05": {"score": 0.61, "confidence": 0.70},
            },
            "situational_factor": {
                "category": "external_constraint",
                "description": "A temporary rail disruption limited the available routes.",
            },
        },
        {
            "id": "SYN_OMAR_06",
            "date": "2025-03-17",
            "description": "I chose a flexible evening course instead of the fixed-term cohort.",
            "status": "approved",
            "synthetic": True,
            "synthetic_label": SYNTHETIC_LABEL,
            "traits": {
                "T01": {"score": 0.19, "confidence": 0.76},
                "T02": {"score": 0.63, "confidence": 0.77},
                "T03": {"score": 0.65, "confidence": 0.78},
                "T04": {"score": 0.49, "confidence": 0.79},
                "T05": {"score": 0.64, "confidence": 0.78},
            },
            "situational_factor": None,
        },
        {
            "id": "SYN_OMAR_07",
            "date": "2025-06-02",
            "description": "I scheduled a repair visit after the replacement parts arrived.",
            "status": "approved",
            "synthetic": True,
            "synthetic_label": SYNTHETIC_LABEL,
            "traits": {
                "T01": {"score": 0.24, "confidence": 0.78},
                "T02": {"score": 0.66, "confidence": 0.79},
                "T03": {"score": 0.70, "confidence": 0.80},
                "T04": {"score": 0.46, "confidence": 0.81},
                "T05": {"score": 0.60, "confidence": 0.80},
            },
            "situational_factor": None,
        },
        {
            "id": "SYN_OMAR_08",
            "date": "2025-09-11",
            "description": "I shared a workroom to keep the recurring monthly cost manageable.",
            "status": "approved",
            "synthetic": True,
            "synthetic_label": SYNTHETIC_LABEL,
            "traits": {
                "T01": {"score": 0.29, "confidence": 0.80},
                "T02": {"score": 0.69, "confidence": 0.81},
                "T03": {"score": 0.75, "confidence": 0.82},
                "T04": {"score": 0.42, "confidence": 0.83},
                "T05": {"score": 0.57, "confidence": 0.82},
            },
            "situational_factor": None,
        },
        {
            "id": "SYN_OMAR_09",
            "date": "2026-02-26",
            "description": "I returned to one project outline after comparing notes from earlier attempts.",
            "status": "approved",
            "synthetic": True,
            "synthetic_label": SYNTHETIC_LABEL,
            "traits": {
                "T01": {"score": 0.34, "confidence": 0.82},
                "T02": {"score": 0.72, "confidence": 0.83},
                "T03": {
                    "score": None,
                    "confidence": 0.0,
                    "null_reason": "The narrative does not provide evidence relevant to T03.",
                },
                "T04": {"score": 0.38, "confidence": 0.84},
                "T05": {"score": 0.53, "confidence": 0.84},
            },
            "situational_factor": None,
        },
    ]

    omar_decisions = deepcopy(decisions)
    for decision in omar_decisions:
        decision["date"] = _utc_midnight_iso(decision["date"])

    return {
        "user_id": "SYN_OMAR",
        "profile_type": "omar_reference",
        "synthetic": True,
        "synthetic_label": SYNTHETIC_LABEL,
        "quiz_observations": [],
        "decisions": omar_decisions,
    }


def _build_mixed_status_user(rng: random.Random) -> dict[str, Any]:
    specs = [
        ("approved", "I selected a morning language class that fit around my commute."),
        ("approved", "I renewed my library card instead of buying reference books."),
        ("pending", "I am weighing whether to rent a storage locker for seasonal gear."),
        ("rejected", "I considered switching to an overnight shift but dropped the idea."),
    ]
    base_date = date(2025, 5, 1)
    decisions = [
        _make_decision(
            decision_id=f"SYN_MIXED_{idx:02d}",
            decision_date=base_date + timedelta(days=idx * 30),
            description=text,
            status=status,
            traits=_make_traits(rng) if status == "approved" else {},
        )
        for idx, (status, text) in enumerate(specs, start=1)
    ]
    return {
        "user_id": "SYN_MIXED_STATUS",
        "profile_type": "mixed_status",
        "synthetic": True,
        "synthetic_label": SYNTHETIC_LABEL,
        "quiz_observations": [],
        "decisions": decisions,
    }


def _build_situational_user(rng: random.Random) -> dict[str, Any]:
    decision = _make_decision(
        decision_id="SYN_SITUATIONAL_01",
        decision_date=date(2025, 8, 19),
        description="A sudden power outage forced me to submit the form from a nearby cafe.",
        status="approved",
        traits=_make_traits(rng),
        situational_factor={
            "category": "external_constraint",
            "description": "A neighborhood power outage prevented working from home.",
        },
    )
    return {
        "user_id": "SYN_SITUATIONAL",
        "profile_type": "situational_factor",
        "synthetic": True,
        "synthetic_label": SYNTHETIC_LABEL,
        "quiz_observations": [],
        "decisions": [decision],
    }


def build_synthetic_users(seed: int = 42) -> list[dict[str, Any]]:
    """Deterministically build the six labelled synthetic users for a given seed."""
    rng = random.Random(seed)
    users = [
        _build_quiz_only_user(rng),
        _build_below_min_user(rng),
        _build_moderate_t06_user(rng),
        _build_omar_user(),
        _build_mixed_status_user(rng),
        _build_situational_user(rng),
    ]
    refuse_unlabelled(users)
    return users