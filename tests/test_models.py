from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from decision_mirror.common.models import (
    DecisionRecord,
    ExtractionOutput,
    ExtractionResult,
    SessionStatus,
    TraitObservation,
)


ROOT = Path(__file__).resolve().parents[1]
VALID_DIR = ROOT / "schemas" / "examples" / "valid"
INVALID_DIR = ROOT / "schemas" / "examples" / "invalid"


@pytest.mark.parametrize("fixture_path", sorted(VALID_DIR.glob("*.json")))
def test_valid_fixture_round_trips(fixture_path):
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    model = ExtractionOutput.model_validate(fixture["response"])
    # The evidence-origin fields are optional and filled after the verbatim
    # rule runs, so a fixture that does not mention them must round-trip
    # without them.
    assert model.model_dump(mode="json", exclude_unset=True) == fixture["response"]


@pytest.mark.parametrize("fixture_path", sorted(INVALID_DIR.glob("*.json")))
def test_invalid_fixture_is_rejected(fixture_path):
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    raw_text = fixture.get("raw_text")
    body = raw_text if raw_text is not None else fixture.get("response")
    if body is None:
        raise AssertionError(f"{fixture_path.name} has no response body")
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except json.JSONDecodeError:
            return
    try:
        ExtractionOutput.model_validate(body)
    except ValidationError:
        pass
    else:
        raise AssertionError(f"{fixture_path.name} was accepted")


def observation_data(**changes):
    data = {
        "trait_id": "T01",
        "score": 0.5,
        "confidence": 0.8,
        "evidence": ["I chose the careful option"],
        "situational_factor": None,
        "context_notes": "",
        "source": "decision",
    }
    data.update(changes)
    return data


def test_null_score_requires_explanatory_context_zero_confidence_and_empty_evidence():
    with pytest.raises(ValidationError):
        TraitObservation.model_validate(
            observation_data(score=None, confidence=0.4, evidence=["unsupported"])
        )
    with pytest.raises(ValidationError):
        TraitObservation.model_validate(
            observation_data(score=None, confidence=0.0, evidence=[], context_notes="")
        )
    with pytest.raises(ValidationError):
        TraitObservation.model_validate(
            observation_data(score=None, confidence=0.0, evidence=[], context_notes="   ")
        )
    with pytest.raises(ValidationError):
        TraitObservation.model_validate(
            observation_data(score=None, confidence=0.0, evidence=["unsupported"], context_notes="No support")
        )
    model = TraitObservation.model_validate(
        observation_data(score=None, confidence=0.0, evidence=[], context_notes="No support")
    )
    assert model.score is None


def test_t06_null_score_does_not_require_context_notes():
    model = TraitObservation.model_validate(
        observation_data(trait_id="T06", score=None, confidence=0.0, evidence=[], context_notes="")
    )
    assert model.score is None


def test_non_null_score_requires_evidence():
    with pytest.raises(ValidationError):
        TraitObservation.model_validate(observation_data(evidence=[]))


def test_unknown_field_is_rejected():
    with pytest.raises(ValidationError):
        TraitObservation.model_validate(observation_data(gold_value=0.9))


def test_wrong_trait_id_is_rejected():
    with pytest.raises(ValidationError):
        TraitObservation.model_validate(observation_data(trait_id="T99"))


def test_extraction_status_consistency():
    fixture = json.loads(
        (VALID_DIR / "t06_null_without_history.json").read_text(encoding="utf-8")
    )
    success = fixture["response"]
    success["extraction_status"] = "insufficient_evidence"
    with pytest.raises(ValidationError):
        ExtractionOutput.model_validate(success)


def extraction_result_data(**changes):
    data = {
        "decision_id": "D001",
        "extraction_status": "success",
        "traits": [],
        "model_version": "m1",
        "prompt_version": "v1",
        "prompt_sha256": "a" * 64,
        "error": None,
        "validation": {
            "schema_valid": True,
            "semantic_valid": True,
            "warnings": [],
        },
    }
    data.update(changes)
    return data


@pytest.mark.parametrize("required_key", ["traits", "error"])
def test_extraction_result_required_nullable_keys_cannot_be_omitted(required_key):
    data = extraction_result_data()
    del data[required_key]
    with pytest.raises(ValidationError):
        ExtractionResult.model_validate(data)


def test_extraction_result_accepts_explicit_null_keys():
    model = ExtractionResult.model_validate(
        extraction_result_data(
            extraction_status="error",
            traits=None,
            error={"type": "api_error", "message": "provider unavailable"},
        )
    )
    assert model.traits is None
    assert model.error is not None


def decision_record_data(**changes):
    data = {
        "decision_id": "D001",
        "user_id": "U001",
        "session_id": "S001",
        "decision_text": "Should I take the role?",
        "decision_date": "2026-11-20T14:00:00+00:00",
        "approval_date": None,
        "status": "pending",
        "observations": [],
        "synthetic": False,
    }
    data.update(changes)
    return data


def test_decision_record_pending_allows_missing_provenance():
    record = DecisionRecord.model_validate(decision_record_data())
    assert record.prompt_version is None
    assert record.prompt_sha256 is None
    assert record.model_version is None
    assert record.name is None
    assert record.context_paragraph is None
    assert record.options is None


def test_decision_record_validates_prompt_sha256_when_present():
    with pytest.raises(ValidationError):
        DecisionRecord.model_validate(decision_record_data(prompt_sha256="not-hex"))
    record = DecisionRecord.model_validate(
        decision_record_data(
            status="approved",
            approval_date="2026-11-21T10:00:00+00:00",
            prompt_version="2.0",
            prompt_sha256="a" * 64,
            model_version="m1",
        )
    )
    assert record.prompt_sha256 == "a" * 64


def test_decision_record_date_normalization_and_serialization():
    # Date-only string -> midnight UTC
    from_date = DecisionRecord.model_validate(decision_record_data(decision_date="2024-02-11"))
    assert from_date.decision_date == datetime(2024, 2, 11, 0, 0, tzinfo=timezone.utc)
    dumped = from_date.model_dump(mode="json")
    assert dumped["decision_date"] == "2024-02-11T00:00:00+00:00"

    # Naive datetime -> UTC
    from_naive = DecisionRecord.model_validate(
        decision_record_data(decision_date=datetime(2024, 2, 11, 14, 30))
    )
    assert from_naive.decision_date == datetime(2024, 2, 11, 14, 30, tzinfo=timezone.utc)

    # Offset datetime -> converted to UTC
    plus_two = timezone(timedelta(hours=2))
    from_offset = DecisionRecord.model_validate(
        decision_record_data(decision_date=datetime(2024, 2, 11, 16, 0, tzinfo=plus_two))
    )
    assert from_offset.decision_date == datetime(2024, 2, 11, 14, 0, tzinfo=timezone.utc)
    assert from_offset.model_dump(mode="json")["decision_date"] == "2024-02-11T14:00:00+00:00"


def test_decision_record_lifecycle_validators():
    # Approved without approval_date -> rejected
    with pytest.raises(ValidationError):
        DecisionRecord.model_validate(
            decision_record_data(status="approved", approval_date=None)
        )

    # Approval earlier than decision_date -> rejected
    with pytest.raises(ValidationError):
        DecisionRecord.model_validate(
            decision_record_data(
                status="approved",
                decision_date="2026-11-20T14:00:00+00:00",
                approval_date="2026-11-20T13:59:59+00:00",
            )
        )

    # Late approval keeps decision_date
    approved = DecisionRecord.model_validate(
        decision_record_data(
            status="approved",
            decision_date="2026-11-20T14:00:00+00:00",
            approval_date="2026-11-25T09:00:00+00:00",
        )
    )
    assert approved.decision_date == datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)
    assert approved.approval_date == datetime(2026, 11, 25, 9, 0, tzinfo=timezone.utc)

    # Pending or rejected with observations -> rejected
    obs = TraitObservation.model_validate(observation_data())
    for bad_status in ("pending", "rejected"):
        with pytest.raises(ValidationError):
            DecisionRecord.model_validate(
                decision_record_data(status=bad_status, observations=[obs])
            )
        with pytest.raises(ValidationError):
            DecisionRecord.model_validate(
                decision_record_data(
                    status=bad_status,
                    approval_date="2026-11-21T00:00:00+00:00",
                )
            )


def test_decision_record_erd_optional_fields():
    record = DecisionRecord.model_validate(
        decision_record_data(
            name="Career move",
            context_paragraph="Weighing two offers.",
            options=["Accept", "Decline"],
        )
    )
    assert record.name == "Career move"
    assert record.context_paragraph == "Weighing two offers."
    assert record.options == ["Accept", "Decline"]
