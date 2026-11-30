"""Tests for WP8 synthetic user generator and labelling guard."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from copy import deepcopy
from datetime import date
from pathlib import Path

import pytest

from decision_mirror.common.synthetic import build_synthetic_users, refuse_unlabelled

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "make_synthetic_users.py"
OMAR_SCENARIO = (
    ROOT
    / "docs"
    / "tasks"
    / "task-5-profile-engine"
    / "source"
    / "omar_reference_scenario.md"
)


def _load_omar_scenario_json() -> dict:
    text = OMAR_SCENARIO.read_text(encoding="utf-8")
    match = re.search(r"```json\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    assert match is not None, "Machine-readable JSON block not found in omar_reference_scenario.md"
    return json.loads(match.group(1))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_same_seed_gives_byte_identical_output(tmp_path: Path) -> None:
    out_a = tmp_path / "run_a.json"
    out_b = tmp_path / "run_b.json"

    subprocess.run(
        [sys.executable, str(SCRIPT), "--seed", "42", "--output", str(out_a)],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(
        [sys.executable, str(SCRIPT), "--seed", "42", "--output", str(out_b)],
        cwd=ROOT,
        check=True,
    )

    assert _sha256(out_a) == _sha256(out_b)
    assert out_a.read_bytes() == out_b.read_bytes()


def test_every_record_is_flagged_and_prefixed() -> None:
    users = build_synthetic_users(seed=42)
    refuse_unlabelled(users)

    for user in users:
        assert user["user_id"].startswith("SYN_")
        assert user["synthetic"] is True
        assert isinstance(user["synthetic_label"], str) and user["synthetic_label"].strip()

        for obs in user["quiz_observations"]:
            assert obs["observation_id"].startswith("SYN_")
            assert obs["synthetic"] is True
            assert isinstance(obs["synthetic_label"], str) and obs["synthetic_label"].strip()

        for decision in user["decisions"]:
            assert decision["id"].startswith("SYN_")
            assert decision["synthetic"] is True
            assert isinstance(decision["synthetic_label"], str) and decision["synthetic_label"].strip()


def test_refuse_unlabelled_raises_on_stripped_records() -> None:
    users = build_synthetic_users(seed=42)

    missing_flag = deepcopy(users)
    del missing_flag[0]["synthetic"]
    with pytest.raises(ValueError):
        refuse_unlabelled(missing_flag)

    false_flag = deepcopy(users)
    false_flag[1]["decisions"][0]["synthetic"] = False
    with pytest.raises(ValueError):
        refuse_unlabelled(false_flag)

    missing_label = deepcopy(users)
    missing_label[2]["decisions"][0]["synthetic_label"] = ""
    with pytest.raises(ValueError):
        refuse_unlabelled(missing_label)


def test_omar_user_matches_reference_scenario_exactly() -> None:
    scenario = _load_omar_scenario_json()
    users = {u["user_id"]: u for u in build_synthetic_users(seed=42)}
    omar = users["SYN_OMAR"]

    assert omar["user_id"] == scenario["user_id"]
    assert omar["synthetic"] is True
    assert len(omar["decisions"]) == len(scenario["decisions"]) == 9

    for generated, expected in zip(omar["decisions"], scenario["decisions"]):
        assert generated["id"] == expected["id"]
        assert generated["date"] == expected["date"]
        assert generated["description"] == expected["description"]
        assert generated["status"] == expected["status"]
        assert generated["synthetic"] is True
        assert generated["traits"] == expected["traits"]
        assert generated["situational_factor"] == expected["situational_factor"]


def test_user_counts_and_profiles_match_specification() -> None:
    users = {u["user_id"]: u for u in build_synthetic_users(seed=42)}
    assert len(users) == 6

    assert len(users["SYN_QUIZ_ONLY"]["quiz_observations"]) == 25
    assert len(users["SYN_QUIZ_ONLY"]["decisions"]) == 0

    assert len(users["SYN_BELOW_MIN"]["decisions"]) == 3
    assert all(d["status"] == "approved" for d in users["SYN_BELOW_MIN"]["decisions"])

    assert len(users["SYN_MODERATE"]["decisions"]) == 5
    assert all(d["status"] == "approved" for d in users["SYN_MODERATE"]["decisions"])

    assert len(users["SYN_OMAR"]["decisions"]) == 9
    assert all(d["status"] == "approved" for d in users["SYN_OMAR"]["decisions"])

    mixed_statuses = {d["status"] for d in users["SYN_MIXED_STATUS"]["decisions"]}
    assert mixed_statuses == {"approved", "pending", "rejected"}

    sit_decisions = users["SYN_SITUATIONAL"]["decisions"]
    assert len(sit_decisions) == 1
    assert sit_decisions[0]["situational_factor"] is not None


def test_decision_dates_are_in_past_and_ascending() -> None:
    today = date.today()
    for user in build_synthetic_users(seed=42):
        dates = [date.fromisoformat(d["date"]) for d in user["decisions"]]
        assert all(d < today for d in dates)
        assert dates == sorted(dates)
        assert len(dates) == len(set(dates))