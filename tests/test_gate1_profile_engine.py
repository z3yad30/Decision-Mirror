"""Gate 1 regression: Omar synthetic profile and T06 are database-independent."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from decision_mirror.common.config import Settings
from decision_mirror.common.models import (
    ExtractionResult,
    ExtractionTrait,
    ExtractionValidation,
    SituationalFactor,
    TraitId,
    TRAIT_NAMES,
)
from decision_mirror.common.synthetic import build_synthetic_users
from decision_mirror.profiling.aggregation import compute_profile
from decision_mirror.profiling.self_consistency import compute_t06
from decision_mirror.storage.sqlite_store import SQLiteStore


ROOT = Path(__file__).resolve().parents[1]
SCENARIO = (
    ROOT
    / "docs"
    / "tasks"
    / "task-5-profile-engine"
    / "source"
    / "omar_reference_scenario.md"
)


def _load_scenario() -> dict:
    text = SCENARIO.read_text(encoding="utf-8")
    match = re.search(r"```json\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    assert match is not None
    return json.loads(match.group(1))


def _store_omar(database: str) -> SQLiteStore:
    store = SQLiteStore(database)
    omar = next(
        user
        for user in build_synthetic_users(42)
        if user["user_id"] == "SYN_OMAR"
    )
    store.create_user(omar["user_id"], "2026-12-04T00:00:00Z")

    for decision in omar["decisions"]:
        factor = (
            SituationalFactor.model_validate(decision["situational_factor"])
            if decision["situational_factor"] is not None
            else None
        )
        store.create_session(
            user_id=omar["user_id"],
            decision_id=decision["id"],
            session_id=f"session-{decision['id']}",
            decision_text=decision["description"],
            decision_date=decision["date"],
            approval_date=decision["date"],
            status=decision["status"],
            advisor_top_choice=True,
            retry_flag=False,
            synthetic=True,
        )

        traits = []
        for trait_id in ("T01", "T02", "T03", "T04", "T05"):
            entry = decision["traits"][trait_id]
            score = entry["score"]
            if score is None:
                traits.append(
                    ExtractionTrait(
                        trait_id=trait_id,
                        trait_name=TRAIT_NAMES[TraitId(trait_id)],
                        score=None,
                        confidence=0.0,
                        evidence=[],
                        situational_factor=factor,
                        context_notes=entry.get(
                            "null_reason",
                            "The narrative does not provide relevant evidence.",
                        ),
                    )
                )
            else:
                traits.append(
                    ExtractionTrait(
                        trait_id=trait_id,
                        trait_name=TRAIT_NAMES[TraitId(trait_id)],
                        score=score,
                        confidence=entry["confidence"],
                        evidence=["Synthetic Omar reference evidence"],
                        situational_factor=factor,
                        context_notes="Synthetic Omar reference context.",
                    )
                )
        traits.append(
            ExtractionTrait(
                trait_id=TraitId.T06,
                trait_name=TRAIT_NAMES[TraitId.T06],
                score=None,
                confidence=0.0,
                evidence=[],
                situational_factor=None,
                context_notes="T06 is computed from history.",
            )
        )
        store.save_extraction_result(
            omar["user_id"],
            decision["id"],
            ExtractionResult(
                decision_id=decision["id"],
                extraction_status="success",
                traits=traits,
                model_version="synthetic",
                prompt_version="v1",
                prompt_sha256="a" * 64,
                error=None,
                validation=ExtractionValidation(
                    schema_valid=True,
                    semantic_valid=True,
                    warnings=[],
                ),
            ),
        )
    return store


@pytest.mark.parametrize(
    "database",
    [":memory:", "file"],
)
def test_gate1_omar_profile_and_t06(database: str, tmp_path: Path) -> None:
    scenario = _load_scenario()
    database_path = (
        ":memory:" if database == ":memory:" else str(tmp_path / "omar.db")
    )
    store = _store_omar(database_path)

    omar = next(
        user
        for user in build_synthetic_users(42)
        if user["user_id"] == "SYN_OMAR"
    )
    assert store.get_user("SYN_OMAR") is not None
    assert len(store.list_sessions("SYN_OMAR")) == len(scenario["decisions"]) == 9

    observations = store.list_user_observations("SYN_OMAR")
    profile = compute_profile(observations, Settings())
    assert set(profile) == {
        TraitId.T01,
        TraitId.T02,
        TraitId.T03,
        TraitId.T04,
        TraitId.T05,
    }

    sessions = store.list_sessions("SYN_OMAR")
    t06_9 = compute_t06(sessions, Settings())
    for trait_id, expected in scenario["checkpoints"]["9"]["traits"].items():
        state = t06_9[TraitId(trait_id)]
        assert state.usable_count == expected["usable_count"]
        assert round(state.value, 2) == expected["value"]
        assert state.shift_flag is expected["shift_flag"]

    first_four = sessions[:4]
    t06_4 = compute_t06(first_four, Settings())
    for trait_id, expected in scenario["checkpoints"]["4"]["traits"].items():
        state = t06_4[TraitId(trait_id)]
        assert state.usable_count == expected["usable_count"]
        assert round(state.value, 2) == expected["value"]
        assert state.shift_flag is expected["shift_flag"]

    assert omar["synthetic"] is True
    store.close()


def test_gate1_omar_results_are_identical_in_memory_and_file(tmp_path: Path) -> None:
    memory_store = _store_omar(":memory:")
    file_store = _store_omar(str(tmp_path / "omar-identical.db"))
    try:
        settings = Settings()
        memory_profile = compute_profile(
            memory_store.list_user_observations("SYN_OMAR"), settings
        )
        file_profile = compute_profile(
            file_store.list_user_observations("SYN_OMAR"), settings
        )
        memory_t06 = compute_t06(
            memory_store.list_sessions("SYN_OMAR"), settings
        )
        file_t06 = compute_t06(
            file_store.list_sessions("SYN_OMAR"), settings
        )
        assert {
            trait.value: {
                "score": state.score,
                "confidence": state.confidence,
                "status": state.status,
                "n_observations_used": state.n_observations_used,
                "n_quiz": state.n_quiz,
                "n_decision": state.n_decision,
            }
            for trait, state in memory_profile.items()
        } == {
            trait.value: {
                "score": state.score,
                "confidence": state.confidence,
                "status": state.status,
                "n_observations_used": state.n_observations_used,
                "n_quiz": state.n_quiz,
                "n_decision": state.n_decision,
            }
            for trait, state in file_profile.items()
        }
        assert {
            trait.value: {
                "value": state.value,
                "tier": state.tier,
                "usable_count": state.usable_count,
                "shift_flag": state.shift_flag,
            }
            for trait, state in memory_t06.items()
        } == {
            trait.value: {
                "value": state.value,
                "tier": state.tier,
                "usable_count": state.usable_count,
                "shift_flag": state.shift_flag,
            }
            for trait, state in file_t06.items()
        }
    finally:
        memory_store.close()
        file_store.close()
