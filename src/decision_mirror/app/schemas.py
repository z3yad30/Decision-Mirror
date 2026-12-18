from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from decision_mirror.common.models import (
    SessionStatus,
    TraitId,
    TraitObservation,
)

_PROFILE_CONFIDENCE_DESCRIPTION = (
    "Trait confidence is W / (W + k), where W is the sum of observation weights "
    "and k = 1.0 (confidence_k in common/config.py). Each observation weight is "
    "extraction confidence x source_weight x situational_weight, so extraction "
    "confidence is an input to W. Trait confidence is not an average of "
    "extraction confidences. "
    "This field is null when no decision supports the trait, which is the "
    "quiz-only case: the aggregation itself yields a positive confidence from "
    "the quiz answers, but the API returns null until at least one decision "
    "supports the trait, and a non-null value once it does. "
    "When this API field is null, the UI shows "
    "'Not enough decisions yet'."
)


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(RequestModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: SecretStr = Field(min_length=8, max_length=128)
    accepted_privacy_notice: bool


class LoginRequest(RequestModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: SecretStr


class AuthResponse(BaseModel):
    user_id: str
    access_token: str
    token_type: Literal["bearer"] = "bearer"


class QuizSubmissionRequest(RequestModel):
    answers: dict[str, str]


class QuizSubmissionResponse(BaseModel):
    quiz_response_id: str
    observations: list[TraitObservation]


class QuizAnswerOption(BaseModel):
    option_id: str
    text: str


class QuizQuestion(BaseModel):
    question_id: str
    scenario: str
    options: list[QuizAnswerOption]


class QuizResponse(BaseModel):
    questions: list[QuizQuestion]


class OpenSessionRequest(RequestModel):
    name: str | None = None
    context_paragraph: str
    options: list[str]
    timezone: str | None = Field(
        default=None,
        description=(
            "The person's IANA time zone, such as Africa/Cairo, used to record "
            "which calendar day the decision belongs to. Omitted: the day falls "
            "back to the UTC date."
        ),
    )


class SendMessageRequest(RequestModel):
    message: str = Field(min_length=1)


class ApproveRequest(RequestModel):
    """Approval, with the option the person says they chose (Stage 5).

    ``chosen_option`` is one of the session's stored options, or null when the
    person has not decided yet. Anything else is refused with a 422.
    """

    chosen_option: str | None = Field(
        default=None,
        description=(
            "The option the person says they chose: one of the options stored "
            "with the session, or null when they have not decided yet."
        ),
    )


class RejectRequest(RequestModel):
    pass


class DeleteAccountRequest(RequestModel):
    confirm: bool


class ChatMessage(BaseModel):
    role: Literal["user", "system"]
    text: str
    created_at: datetime


class ChatResponse(BaseModel):
    user_message: ChatMessage
    assistant_message: ChatMessage
    ready_to_consolidate: bool


class RankedOption(BaseModel):
    option: str
    rank: int = Field(ge=1)
    justification: str


class AdviceBasis(BaseModel):
    """One piece of evidence the reading was built from (Stage 4.4).

    ``id`` is the id the model was given for it (`E1`, `D2`, `TD3`), ``label``
    is what it is in plain words, and ``cited`` says whether the ranking cites
    it.
    """

    id: str
    label: str
    text: str
    cited: bool = False


class AdviceResponse(BaseModel):
    pattern: str
    tension: str
    options: list[str] = Field(min_length=1)
    # A reading describes the pattern and the tension; it does not have to
    # rank the options. "ranked" means ranked_options covers every option;
    # "failed" means the ranking could not be produced and may be retried
    # without asking for another reading (4B.1).
    ranked_options: list[RankedOption] = Field(default_factory=list)
    ranking_status: Literal["ranked", "failed"] = "failed"
    # What the ranking rests on: the person's own words that fed the profile.
    # Empty for a role that does not report its evidence.
    basis: list[AdviceBasis] = Field(default_factory=list)
    # How much history the reading rests on. The screen shows a fixed line for
    # the thin levels instead of asking the model to say it (4C.1).
    history_level: Literal["no_data", "quiz_only", "few_decisions", "established"] | None = None

    @model_validator(mode="after")
    def validate_ranked_options(self) -> AdviceResponse:
        if len(set(self.options)) != len(self.options):
            raise ValueError("options must be unique")
        if not self.ranked_options:
            if self.ranking_status == "ranked":
                raise ValueError("a ranked reading needs a ranking")
            return self
        if self.ranking_status != "ranked":
            raise ValueError("ranked_options need ranking_status 'ranked'")
        ranked_names = [item.option for item in self.ranked_options]
        if len(ranked_names) != len(set(ranked_names)):
            raise ValueError("each option must appear exactly once")
        if set(ranked_names) != set(self.options):
            raise ValueError("ranked_options must include every option exactly once")
        ranks = [item.rank for item in self.ranked_options]
        if sorted(ranks) != list(range(1, len(self.options) + 1)):
            raise ValueError("ranks must be contiguous and unique, starting at 1")
        return self


class SessionActionResponse(BaseModel):
    session_id: str
    status: SessionStatus
    approval_date: datetime | None = None
    # What approval actually did, so the screen can say "saved, but the profile
    # was not updated" instead of a flat success.
    extraction_ok: bool | None = None
    embedding_ok: bool | None = None
    needs_retry: bool = False
    # Stage 5: the choice saved with the approval, so the screen can confirm
    # what was recorded instead of assuming.
    chosen_option: str | None = None
    chosen_rank: int | None = None
    chosen_is_top: bool | None = None


class SessionSummary(BaseModel):
    session_id: str
    decision_id: str
    name: str | None = None
    context_paragraph: str | None = None
    decision_text: str
    options: list[str] | None = None
    decision_date: datetime
    local_date: str | None = Field(
        default=None,
        description=(
            "The calendar day the decision belongs to in the person's own time "
            "zone (YYYY-MM-DD). Null for decisions stored before the zone was "
            "kept; use it, never the UTC date, to group or label a day."
        ),
    )
    status: SessionStatus
    reminder_due: bool
    reminder_days: int = Field(
        description=(
            "How many days a pending decision waits before it is due, from the "
            "server's settings. The screen shows this number and never keeps "
            "its own copy of the rule."
        ),
    )
    needs_retry: bool = False
    chosen_option: str | None = None
    chosen_rank: int | None = None
    chosen_is_top: bool | None = None


class SessionReading(BaseModel):
    """The structured reading behind one chat message (Stage 4.4)."""

    message_id: str
    pattern: str
    tension: str
    ranked_options: list[RankedOption] = Field(default_factory=list)
    ranking_status: Literal["ranked", "failed"] = "failed"
    basis: list[AdviceBasis] = Field(default_factory=list)
    history_level: Literal["no_data", "quiz_only", "few_decisions", "established"] | None = None


class SessionDetailResponse(SessionSummary):
    saved_chat: list[ChatMessage]
    # One entry per reading message, so the screen never parses the text.
    readings: list[SessionReading] = Field(default_factory=list)


class SessionListResponse(BaseModel):
    sessions: list[SessionSummary]


class TraitProfile(BaseModel):
    trait_id: Literal["T01", "T02", "T03", "T04", "T05"]
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float | None = Field(
        ge=0.0,
        le=1.0,
        description=_PROFILE_CONFIDENCE_DESCRIPTION,
    )
    status: Literal["sufficient", "insufficient"] | None = None
    n_observations_used: int | None = Field(default=None, ge=0)


class T06State(BaseModel):
    """Self-consistency state of one trait, computed from the stored history."""

    trait_id: Literal["T01", "T02", "T03", "T04", "T05"]
    value: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "1 - 2 * population standard deviation of the usable scores. Null below "
            "t06_min_usable usable decisions."
        ),
    )
    tier: Literal["hidden", "moderate", "strong"]
    usable_count: int = Field(ge=0)
    shift_flag: bool


class T06Profile(BaseModel):
    """One T06 state per trait, as docs/design/t06_policy.md defines them."""

    trait_id: Literal["T06"]
    states: list[T06State]

    @model_validator(mode="after")
    def validate_states(self) -> T06Profile:
        expected = [trait.value for trait in TraitId if trait is not TraitId.T06]
        if [state.trait_id for state in self.states] != expected:
            raise ValueError("T06 states must be exactly T01-T05 in order")
        return self


ProfileTrait = Annotated[
    TraitProfile | T06Profile, Field(discriminator="trait_id")
]


class ProfileEvidence(BaseModel):
    trait_id: TraitId
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[str]


class ProfileEvidenceSource(BaseModel):
    source: Literal["quiz", "decision"]
    text: str
    observations: list[ProfileEvidence]
    # For a decision: what it was called and which session it came from, so the
    # profile can name it instead of numbering it.
    name: str | None = None
    session_id: str | None = None
    decision_id: str | None = None


class ProfileResponse(BaseModel):
    traits: list[ProfileTrait]
    description: str
    evidence_sources: list[ProfileEvidenceSource]

    @model_validator(mode="after")
    def validate_trait_order(self) -> ProfileResponse:
        expected = [trait.value for trait in TraitId]
        if [trait.trait_id for trait in self.traits] != expected:
            raise ValueError("profile traits must be exactly T01-T06 in order")
        return self


HistoryPeriod = Literal["30d", "90d", "1y", "all"]


class HistoryEntry(BaseModel):
    decision_id: str | None = Field(
        default=None,
        description=(
            "Decision the observation comes from. Synthetic decisions have ids "
            "that start with SYN_; real sessions never do."
        ),
    )
    observed_at: datetime = Field(
        description=(
            "The decision date (decision_date), not the approval date and not "
            "the time the observation was stored. Charts plot this value."
        ),
    )
    observed_local_date: str = Field(
        description=(
            "The calendar day this observation belongs to, in the person's own "
            "time zone (YYYY-MM-DD), falling back to the UTC date for rows "
            "stored before the zone was kept. Group and label days with this "
            "value; plot positions with observed_at."
        ),
    )
    trait_id: TraitId
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)


class HistoryResponse(BaseModel):
    period: HistoryPeriod
    entries: list[HistoryEntry]


class DeleteAccountResponse(BaseModel):
    deleted: bool

