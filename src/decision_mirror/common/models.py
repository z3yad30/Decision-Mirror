from __future__ import annotations

import re
from datetime import date, datetime, time, timezone
from enum import Enum
from typing import Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TraitId(str, Enum):
    T01 = "T01"
    T02 = "T02"
    T03 = "T03"
    T04 = "T04"
    T05 = "T05"
    T06 = "T06"


class Source(str, Enum):
    QUIZ = "quiz"
    DECISION = "decision"


class SessionStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class SituationalCategory(str, Enum):
    FINANCIAL_DEPENDENCY = "financial_dependency"
    FAMILY_PRESSURE = "family_pressure"
    EXTERNAL_DEADLINE = "external_deadline"
    EXTERNAL_CONSTRAINT = "external_constraint"
    LIMITED_ALTERNATIVES = "limited_alternatives"
    SOCIAL_INFLUENCE = "social_influence"
    LOW_STAKES = "low_stakes"
    OTHER = "other"


class SituationalFactor(StrictModel):
    category: SituationalCategory
    description: str


class TraitObservation(StrictModel):
    trait_id: TraitId
    score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[str]
    situational_factor: Optional[SituationalFactor] = None
    # Null means "nothing to note". A quiz answer has no notes at all, which is
    # different from a decision whose trait needed a sentence of explanation.
    context_notes: Optional[str] = None
    source: Source
    # Where the stored evidence came from: the model's own quotes, some of them,
    # a sentence of the decision substituted for them, or nothing because the
    # trait had no score. Null on rows stored before this was recorded.
    evidence_origin: Optional[str] = None
    model_evidence: Optional[list[str]] = None

    @model_validator(mode="after")
    def validate_score_support(self) -> "TraitObservation":
        if self.score is None:
            if self.confidence != 0.0:
                raise ValueError("null score requires confidence 0.0")
            if self.evidence:
                raise ValueError("null score requires empty evidence")
            if (
                self.source == Source.DECISION
                and self.trait_id != TraitId.T06
                and not (self.context_notes or "").strip()
            ):
                raise ValueError("null T01-T05 score requires explanatory context_notes")
        elif not self.evidence:
            raise ValueError("non-null score requires at least one evidence item")
        return self


TRAIT_NAMES = {
    TraitId.T01: "Risk Tolerance",
    TraitId.T02: "Time Horizon",
    TraitId.T03: "Locus of Priority",
    TraitId.T04: "Decisiveness Speed",
    TraitId.T05: "Emotional vs. Analytical Weighting",
    TraitId.T06: "Self-Consistency",
}


class ExtractionTrait(StrictModel):
    trait_id: TraitId
    trait_name: str
    score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[str]
    situational_factor: Optional[SituationalFactor] = None
    context_notes: str
    # Where the stored evidence came from, and what the model wrote before
    # anything was dropped. Both are filled once the verbatim rule has run.
    evidence_origin: Optional[str] = None
    model_evidence: Optional[list[str]] = None

    @model_validator(mode="after")
    def validate_trait_contract(self) -> "ExtractionTrait":
        if TRAIT_NAMES[self.trait_id] != self.trait_name:
            raise ValueError("trait_name must match trait_id")
        if self.score is None:
            if self.confidence != 0.0:
                raise ValueError("null score requires confidence 0.0")
            if self.evidence:
                raise ValueError("null score requires empty evidence")
            if self.trait_id != TraitId.T06 and not self.context_notes.strip():
                raise ValueError("null T01-T05 score requires explanatory context_notes")
        elif not self.evidence:
            raise ValueError("non-null score requires at least one evidence item")
        return self


class ExtractionOutput(StrictModel):
    decision_id: str = Field(pattern=r"^[A-Za-z0-9_.\-]{1,64}$")
    extraction_status: str
    traits: list[ExtractionTrait]

    @model_validator(mode="after")
    def validate_output_contract(self) -> "ExtractionOutput":
        if self.extraction_status not in ("success", "insufficient_evidence"):
            raise ValueError("model-emitted error status is invalid")
        if len(self.traits) != 6:
            raise ValueError("exactly six traits are required")
        if [trait.trait_id for trait in self.traits] != [
            TraitId.T01,
            TraitId.T02,
            TraitId.T03,
            TraitId.T04,
            TraitId.T05,
            TraitId.T06,
        ]:
            raise ValueError("traits must be exactly T01-T06 in order")
        if self.traits[5].score is not None:
            raise ValueError("T06 must be null without history")
        has_score = any(trait.score is not None for trait in self.traits)
        if self.extraction_status == "success" and not has_score:
            raise ValueError("success requires at least one non-null score")
        if self.extraction_status == "insufficient_evidence" and has_score:
            raise ValueError("insufficient_evidence requires all scores to be null")
        return self


class ExtractionError(StrictModel):
    type: str
    message: str

    @model_validator(mode="after")
    def validate_error_type(self) -> "ExtractionError":
        allowed = {
            "empty_response",
            "not_json",
            "schema_violation",
            "semantic_violation",
            "api_error",
        }
        if self.type not in allowed:
            raise ValueError("unknown extraction error type")
        return self


class ExtractionValidation(StrictModel):
    schema_valid: bool
    semantic_valid: bool
    warnings: list[str]


class ExtractionResult(StrictModel):
    decision_id: str = Field(pattern=r"^[A-Za-z0-9_.\-]{1,64}$")
    extraction_status: str
    traits: Optional[list[ExtractionTrait]] = Field(default=...)
    model_version: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    prompt_sha256: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    error: Optional[ExtractionError] = Field(default=...)
    validation: ExtractionValidation

    @model_validator(mode="after")
    def validate_envelope_contract(self) -> "ExtractionResult":
        if self.extraction_status not in ("success", "insufficient_evidence", "error"):
            raise ValueError("unknown extraction_status")
        if self.extraction_status == "error":
            if self.traits is not None or self.error is None:
                raise ValueError("error envelopes require traits=null and an error")
        elif self.traits is None or self.error is not None:
            raise ValueError("non-error envelopes require traits and error=null")
        else:
            if len(self.traits) != 6:
                raise ValueError("exactly six traits are required")
            if [trait.trait_id for trait in self.traits] != [
                TraitId.T01,
                TraitId.T02,
                TraitId.T03,
                TraitId.T04,
                TraitId.T05,
                TraitId.T06,
            ]:
                raise ValueError("traits must be exactly T01-T06 in order")
            if self.traits[5].score is not None:
                raise ValueError("T06 must be null without history")
            has_score = any(trait.score is not None for trait in self.traits)
            if self.extraction_status == "success" and not has_score:
                raise ValueError("success requires at least one non-null score")
            if self.extraction_status == "insufficient_evidence" and has_score:
                raise ValueError("insufficient_evidence requires all scores to be null")
        return self


def _normalize_utc_datetime(value: object) -> object:
    """Normalize dates, naive datetimes, and ISO-8601 strings to UTC datetimes."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, date):
        return datetime.combine(value, time.min, tzinfo=timezone.utc)
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            parsed_date = date.fromisoformat(text)
            return datetime.combine(parsed_date, time.min, tzinfo=timezone.utc)
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return value


class DecisionRecord(StrictModel):
    decision_id: str = Field(pattern=r"^[A-Za-z0-9_.\-]{1,64}$")
    user_id: str
    session_id: str
    name: Optional[str] = None
    context_paragraph: Optional[str] = None
    decision_text: str
    options: Optional[list[str]] = None
    decision_date: datetime
    approval_date: Optional[datetime] = None
    # The zone the session was opened in and the calendar day it belongs to
    # there, computed once at creation. Both stay None for rows stored before
    # the zone was kept; nothing is invented for them.
    client_tz: Optional[str] = None
    # When decision_text stopped being context_paragraph, if it ever did.
    text_consolidated_at: Optional[datetime] = None
    local_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    status: SessionStatus
    observations: list[TraitObservation]
    prompt_version: Optional[str] = None
    prompt_sha256: Optional[str] = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")
    model_version: Optional[str] = None
    retry_flag: bool = False
    synthetic: bool = False
    # Stage 5: the option the person said they chose, when they said one, and
    # how it stood against the stored ranking at approval.
    chosen_option: Optional[str] = None
    chosen_rank: Optional[int] = None
    chosen_is_top: Optional[bool] = None

    @field_validator(
        "decision_date", "approval_date", "text_consolidated_at", mode="before"
    )
    @classmethod
    def normalize_utc_dates(cls, value: object) -> object:
        return _normalize_utc_datetime(value)

    @field_serializer("decision_date", "approval_date", when_used="json")
    @classmethod
    def serialize_utc_dates(cls, value: Optional[datetime]) -> Optional[str]:
        if value is None:
            return None
        return value.astimezone(timezone.utc).isoformat()

    @model_validator(mode="after")
    def validate_session_lifecycle(self) -> "DecisionRecord":
        if self.status == SessionStatus.APPROVED:
            if self.approval_date is None:
                raise ValueError("approved DecisionRecord requires approval_date")
        else:
            if self.approval_date is not None:
                raise ValueError(f"{self.status.value} DecisionRecord must have approval_date=None")
            if self.observations:
                raise ValueError(f"{self.status.value} DecisionRecord must have empty observations")
        if self.approval_date is not None and self.approval_date < self.decision_date:
            raise ValueError("approval_date cannot be earlier than decision_date")
        return self


class DecisionEmbedding(StrictModel):
    decision_id: str
    user_id: str
    model_version: str
    dim: int
    vector: list[float]
    source_text_sha256: str
    created_at: datetime

    @field_validator("created_at", mode="before")
    @classmethod
    def normalize_created_at(cls, value: object) -> object:
        return _normalize_utc_datetime(value)

    @field_serializer("created_at", when_used="json")
    @classmethod
    def serialize_created_at(cls, value: datetime) -> str:
        return value.astimezone(timezone.utc).isoformat()

    @model_validator(mode="after")
    def validate_dimensions(self) -> "DecisionEmbedding":
        if self.dim <= 0:
            raise ValueError("dim must be greater than zero")
        if self.dim != len(self.vector):
            raise ValueError("dim must equal the vector length")
        return self
