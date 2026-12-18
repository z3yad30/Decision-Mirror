from __future__ import annotations

import json
import logging
import sqlite3
import time
from datetime import datetime, timedelta, timezone
import threading
from collections.abc import Sequence
from contextlib import contextmanager
from typing import Any, Callable, Protocol
from uuid import uuid4

from decision_mirror.advisory import describer as describer_role
from decision_mirror.app import context as service_context
from decision_mirror.advisory.constants import ADVICE_OPENING
from decision_mirror.advisory.prompt_registry import load_prompt
from decision_mirror.advisory.ranker import citations_in
from decision_mirror.common.language import require_english
from decision_mirror.storage.timeutil import (
    decision_day,
    local_date_in,
    resolve_time_zone,
)
from decision_mirror.common.config import Settings
from decision_mirror.common.gateway import last_provider
from decision_mirror.common.models import (
    DecisionRecord,
    Source,
    SessionStatus,
    TraitId,
    TraitObservation,
)
from decision_mirror.app.schemas import (
    RankedOption,
    AdviceBasis,
    SessionReading,
    AdviceResponse,
    ApproveRequest,
    AuthResponse,
    ChatMessage,
    ChatResponse,
    DeleteAccountRequest,
    DeleteAccountResponse,
    HistoryEntry,
    HistoryPeriod,
    HistoryResponse,
    OpenSessionRequest,
    ProfileEvidence,
    ProfileEvidenceSource,
    ProfileResponse,
    QuizResponse,
    QuizSubmissionRequest,
    QuizSubmissionResponse,
    RejectRequest,
    SendMessageRequest,
    SessionActionResponse,
    SessionDetailResponse,
    SessionListResponse,
    SessionSummary,
    T06Profile,
    T06State,
    TraitProfile,
)
from decision_mirror.profiling.aggregation import (
    compute_profile as _compute_profile,
)
from decision_mirror.profiling.self_consistency import compute_t06
from decision_mirror.app.auth import RateLimitedError
from decision_mirror.app.auth import authenticate, register_user
from decision_mirror.app.roles import (
    Advisor,
    Describer,
    Elicitation,
    FindRelevant,
    Ranker,
    StubAdvisor,
    StubElicitation,
    StubRanker,
)
from decision_mirror.quiz.content import load_quiz
from decision_mirror.retrieval.retrieval import RelevantDecision, RetrievedTrait
from decision_mirror.quiz.scoring import score_answers
from decision_mirror.sessions.approval import ApprovalPipeline
from decision_mirror.sessions.state import apply_event, is_reminder_due

# The reading opens the way the use case does. Everything after that opening is
# the person's own material, so no sentence of the reading is boilerplate.


class _ProfileStore(Protocol):
    def list_user_observations(
        self,
        user_id: str,
    ) -> list[TraitObservation]: ...

    def list_sessions(self, user_id: str) -> list[DecisionRecord]: ...


_profile_store: _ProfileStore | None = None


def configure_store(store: _ProfileStore) -> None:
    """Configure the profile store; D1 can extend this hook for service wiring."""
    global _profile_store
    _profile_store = store


def _configured_store() -> _ProfileStore:
    """This request's store when it has one, else the configured default."""
    store = service_context.value("store")
    if store is not None:
        return store
    if _profile_store is None:
        raise RuntimeError(
            "Profile store is not configured; call configure_store(store) first"
        )
    return _profile_store


# Re-exported so the API maps one name, wherever the limit is enforced.
RateLimitedError = RateLimitedError

class NotFoundError(LookupError):
    """The user, session or resource does not exist for this user."""


class ConflictError(Exception):
    """The request conflicts with the current state (for example, a repeat)."""


class NotConfiguredError(RuntimeError):
    """A collaborator the request needs (model, pipeline) is not configured."""


class RoleUnavailableError(RuntimeError):
    """A model-backed role failed; the caller may retry the same request."""


class ChoiceNotAllowedError(ValueError):
    """The chosen option is not one of the options stored with the session."""


# One approval at a time per session. Two requests that approve the same
# decision at the same moment would both see it pending and both extract it; the
# second waits here and then finds the work already done. The dict grows by one
# small lock per approved session, and the guard lock protects the dict itself.
_approval_claims: dict[tuple[str, str], threading.Lock] = {}
_approval_claims_guard = threading.Lock()


@contextmanager
def _claim_approval(user_id: str, session_id: str):
    """Hold this session's approval claim for the length of the block."""
    key = (user_id, session_id)
    with _approval_claims_guard:
        claim = _approval_claims.setdefault(key, threading.Lock())
    claim.acquire()
    try:
        yield
    finally:
        claim.release()


_RELEVANT_DECISIONS = 3
_HISTORY_DAYS = {"30d": 30, "90d": 90, "1y": 365}

# The process-wide defaults: what a script, the CLI or a single-threaded test
# gets after one configure_services call. A request never reads these; it reads
# its own ServiceContext (see app/context.py), so two requests in flight at once
# cannot see each other's store or collaborators. Tests still patch these names,
# so the accessors below fall back to them whenever no context is active.
_approval_pipeline: ApprovalPipeline | None = None
_elicitation: Elicitation = StubElicitation()
_advisor: Advisor = StubAdvisor()
_ranker: Ranker = StubRanker()
_clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
_settings: Settings = Settings()
_model_version: str | None = None
_find_relevant: FindRelevant | None = None
_describer: Describer | None = None


def _pipeline() -> ApprovalPipeline | None:
    return _value("approval_pipeline", _approval_pipeline)


def _elicitation_role() -> Elicitation:
    return _value("elicitation", _elicitation)


def _advisor_role() -> Advisor:
    return _value("advisor", _advisor)


def _ranker_role() -> Ranker:
    return _value("ranker", _ranker)


def _now() -> datetime:
    return _value("clock", _clock)()


def _current_settings() -> Settings:
    return _value("settings", _settings)


def _current_model_version() -> str | None:
    return _value("model_version", _model_version)


def _finder() -> FindRelevant | None:
    return _value("find_relevant", _find_relevant)


def _describer_role() -> Describer | None:
    return _value("describer", _describer)


def _value(name: str, default):
    """One field of the request's context, or the process default."""
    context = service_context.current()
    if context is None:
        return default
    found = getattr(context, name, None)
    return default if found is None else found

logger = logging.getLogger(__name__)

# Shown where the paragraph goes when no written summary is stored for this
# profile. The paragraph is written once per approval, never on page load, so a
# dead model or an exhausted key cannot change what the page says.
_PROFILE_DESCRIPTION_UNAVAILABLE = (
    "The written summary of your profile is not available right now."
)


# A paragraph is normally written at approval. An account that predates that
# gets one on its first profile load instead, so it does not open on the honest
# line. A failed attempt is remembered for this long, so a broken model cannot
# turn every page load into a model call.
_PROFILE_BACKFILL_WINDOW_SECONDS = 30.0
_backfill_failures: dict[str, float] = {}
_monotonic: Callable[[], float] = time.monotonic


def _backfill_is_cooling(user_id: str) -> bool:
    """Whether a failed backfill is still inside its wait window."""
    deadline = _backfill_failures.get(user_id)
    if deadline is None:
        return False
    if _monotonic() >= deadline:
        _backfill_failures.pop(user_id, None)
        return False
    return True


def _remember_backfill_failure(user_id: str) -> None:
    _backfill_failures[user_id] = _monotonic() + _PROFILE_BACKFILL_WINDOW_SECONDS


def _forget_backfill_failure(user_id: str) -> None:
    _backfill_failures.pop(user_id, None)


def _backfill_profile_description(
    user_id: str, traits: list[TraitProfile]
) -> str:
    """Write the paragraph once for an account that has none yet.

    This is the only place a profile load may reach the model, it happens once
    per account, and a failure is remembered so the next loads serve the honest
    line without calling again.
    """
    described = describer_role.prepare_traits(traits)
    if not describer_role.has_scores(described):
        return describer_role.EMPTY_PROFILE_TEXT
    if _describer_role() is None or _backfill_is_cooling(user_id):
        return _PROFILE_DESCRIPTION_UNAVAILABLE

    try:
        text = _regenerate_profile_description(user_id)
    except Exception as error:  # noqa: BLE001 - the page still has to answer
        logger.warning("Profile description failed: %s", type(error).__name__)
        text = None

    if text:
        _forget_backfill_failure(user_id)
        return text

    _remember_backfill_failure(user_id)
    return _PROFILE_DESCRIPTION_UNAVAILABLE


def _stored_profile_description(user_id: str) -> str:
    """The paragraph written for this user's last approved decision."""
    row = _service_store().get_profile_description(user_id)
    return row["description"] if row is not None else ""


def _profile_description(traits: list[TraitProfile]) -> str:
    """One honest line for a profile whose scores have no stored paragraph.

    A profile with no score at all keeps the empty-profile sentence: there is
    nothing for a summary to describe yet.
    """
    described = describer_role.prepare_traits(traits)
    if not describer_role.has_scores(described):
        return describer_role.EMPTY_PROFILE_TEXT
    return _PROFILE_DESCRIPTION_UNAVAILABLE


def _profile_traits(user_id: str) -> list[TraitProfile]:
    """The trait scores the profile paragraph is written from."""
    observations = _service_store().list_user_observations(user_id)
    profile = _compute_profile(observations, Settings())
    return [
        TraitProfile(
            trait_id=trait_id.value,
            score=state.score,
            confidence=(state.confidence if state.n_decision > 0 else None),
            status=state.status,
            n_observations_used=state.n_observations_used,
        )
        for trait_id, state in profile.items()
    ]


def _regenerate_profile_description(user_id: str) -> str | None:
    """Write the profile paragraph now, once, and store it.

    Called from the approval path: a new approved decision changes the scores,
    so the paragraph that describes them is written again and replaces the
    stored one. A failure stores nothing and leaves the page saying the summary
    is unavailable, because an older paragraph would describe other scores.
    """
    store = _service_store()
    traits = _profile_traits(user_id)
    described = describer_role.prepare_traits(traits)
    if not describer_role.has_scores(described) or _describer_role() is None:
        return None

    evidence = _profile_evidence(user_id)
    try:
        if hasattr(_describer_role(), "describe_person"):
            text = _describer_role().describe_person(traits, evidence)
        else:
            text = _describer_role().describe(traits)
    except Exception as error:  # the scores must still be returned
        logger.warning("Profile description failed: %s", type(error).__name__)
        store.clear_profile_description(user_id)
        return None

    store.save_profile_description(
        user_id,
        text,
        getattr(_describer_role(), "prompt_version", None),
        _now().isoformat(),
    )
    return text


def _refresh_profile_description(user_id: str) -> None:
    """Write the paragraph after an approval; never fail the approval itself."""
    try:
        _regenerate_profile_description(user_id)
    except Exception as error:  # noqa: BLE001 - the approval already happened
        logger.warning("Profile description skipped: %s", type(error).__name__)


def _default_find_relevant(
    user_id: str, context: str, k: int
) -> list[RelevantDecision]:
    """Stub until C3's find_relevant lands: the user's latest approved decisions."""
    approved = [
        session
        for session in _service_store().list_sessions(user_id)
        if session.status == SessionStatus.APPROVED
    ]
    return [
        RelevantDecision(
            decision_id=session.decision_id,
            date=session.decision_date,
            text=session.decision_text,
            traits=tuple(
                RetrievedTrait(
                    trait_id=observation.trait_id.value,
                    score=observation.score,
                    confidence=observation.confidence,
                )
                for observation in session.observations
                if observation.score is not None
            ),
            similarity=0.0,
        )
        for session in approved[-k:]
    ]


def configure_services(
    *,
    approval_pipeline: ApprovalPipeline | None = None,
    elicitation: Elicitation | None = None,
    advisor: Advisor | None = None,
    ranker: Ranker | None = None,
    describer: Describer | None = None,
    find_relevant: FindRelevant | None = None,
    clock: Callable[[], datetime] | None = None,
    settings: Settings | None = None,
    model_version: str | None = None,
) -> None:
    """Wire the collaborators the services need; omitted ones reset to defaults.

    Call ``configure_store`` as well. ``approval_pipeline`` must be built on the
    same store. The real roles and C3 ``find_relevant`` plug in here. A
    ``describer`` left out means no model description: ``get_profile`` returns
    the fallback sentence and the scores are unaffected.
    """
    global _approval_pipeline, _elicitation, _advisor
    global _ranker, _find_relevant, _clock
    global _settings, _describer, _model_version
    _approval_pipeline = approval_pipeline
    _elicitation = elicitation or StubElicitation()
    _advisor = advisor or StubAdvisor()
    _ranker = ranker or StubRanker()
    _find_relevant = find_relevant
    _clock = clock or (lambda: datetime.now(timezone.utc))
    _settings = settings or Settings()
    _describer = describer
    _model_version = model_version


def _service_store() -> Any:
    return _configured_store()


def _require_user(user_id: str) -> None:
    if not _service_store().user_exists(user_id):
        raise NotFoundError("User not found")


def _find_session(user_id: str, session_id: str) -> DecisionRecord:
    _require_user(user_id)
    for session in _service_store().list_sessions(user_id):
        if session.session_id == session_id:
            return session
    raise NotFoundError("Session not found")


def _summary_fields(session: DecisionRecord, now: datetime) -> dict[str, Any]:
    return {
        "session_id": session.session_id,
        "decision_id": session.decision_id,
        "name": session.name,
        "context_paragraph": session.context_paragraph,
        "decision_text": session.decision_text,
        "options": session.options,
        "decision_date": session.decision_date,
        "local_date": session.local_date,
        "status": session.status,
        "reminder_due": is_reminder_due(session, now, _current_settings()),
        "reminder_days": _current_settings().reminder_days,
        "needs_retry": session.retry_flag,
        "chosen_option": session.chosen_option,
        "chosen_rank": session.chosen_rank,
        "chosen_is_top": session.chosen_is_top,
    }


def _session_readings(session: DecisionRecord) -> list[SessionReading]:
    """Every reading of this session, structured, keyed by its chat message."""
    return [
        SessionReading(
            message_id=row["chat_message_id"],
            pattern=row["pattern"],
            tension=row["tension"],
            ranked_options=[
                RankedOption(**item)
                for item in json.loads(row["ranking_json"] or "[]")
            ],
            ranking_status=row["ranking_status"],
            basis=[
                AdviceBasis(**item) for item in json.loads(row["basis_json"] or "[]")
            ],
            history_level=(
                json.loads(row["payload_json"] or "{}").get("history") or {}
            ).get("level"),
        )
        for row in _service_store().list_advice_readings(
            session.user_id, session.session_id
        )
    ]


def _chat_messages(user_id: str, session_id: str) -> list[ChatMessage]:
    return [
        ChatMessage(
            role=row["role"],
            text=row["text"],
            created_at=row["created_at"],
        )
        for row in _service_store().list_chat_messages(user_id, session_id)
    ]


def _detail(session: DecisionRecord, now: datetime) -> SessionDetailResponse:
    return SessionDetailResponse(
        **_summary_fields(session, now),
        saved_chat=_chat_messages(session.user_id, session.session_id),
        readings=_session_readings(session),
    )


def _consolidate_decision_text(session: DecisionRecord) -> None:
    """Replace the decision text with the person's own consolidated words.

    Nothing changes if there is no chat yet or the role fails; the caller can
    retry approval.
    """
    store = _service_store()
    messages = store.list_chat_messages(session.user_id, session.session_id)
    if not any(message["role"] == "user" for message in messages):
        return
    try:
        decision_text = _elicitation_role().consolidate(session, messages)
    except Exception as error:
        raise RoleUnavailableError(
            "The assistant could not prepare the decision; retry"
        ) from error
    store.update_session_decision_text(
        session.user_id,
        session.decision_id,
        decision_text,
        consolidated_at=_now().isoformat(),
    )


def _action_response(user_id: str, session_id: str) -> SessionActionResponse:
    session = _find_session(user_id, session_id)
    return SessionActionResponse(
        session_id=session.session_id,
        status=session.status,
        approval_date=session.approval_date,
        chosen_option=session.chosen_option,
        chosen_rank=session.chosen_rank,
        chosen_is_top=session.chosen_is_top,
    )


def register(
    email: str,
    password: str,
    accepted_privacy_notice: bool,
) -> AuthResponse:
    """Create an account; its user identifier is generated during registration."""
    return register_user(email, password, accepted_privacy_notice)


def login(
    email: str,
    password: str,
    client_ip: str | None = None,
) -> AuthResponse:
    """Authenticate a user, with the sign-in limit in front of it."""
    return authenticate(email, password, client_ip=client_ip)


def submit_quiz(
    user_id: str, request: QuizSubmissionRequest
) -> QuizSubmissionResponse:
    """Save a user's quiz answers and return their initial observations."""
    _require_user(user_id)
    if not request.answers:
        raise ValueError("At least one quiz answer is required")
    store = _service_store()
    if store.list_quiz_responses(user_id):
        raise ConflictError("The quiz has already been submitted")

    observations = score_answers(request.answers)  # validates before saving
    submission_id = f"quiz-{uuid4().hex}"
    created_at = _now().isoformat()
    try:
        with store.transaction():  # all answers and observations, or none
            for (question_id, option_id), observation in zip(
                request.answers.items(), observations
            ):
                response_id = f"{submission_id}-{question_id}"
                store.save_quiz_response(
                    user_id, response_id, question_id, option_id, created_at
                )
                store.append_observation(
                    user_id, None, response_id, observation, created_at
                )
    except sqlite3.IntegrityError as error:
        # The check above can be passed by two requests at once; the unique
        # index is what actually settles it.
        raise ConflictError("The quiz has already been submitted") from error
    return QuizSubmissionResponse(
        quiz_response_id=submission_id,
        observations=observations,
    )


def get_quiz(user_id: str) -> QuizResponse:
    """Return the safe quiz questions for the specified user."""
    _require_user(user_id)
    return QuizResponse.model_validate({"questions": load_quiz()})


def open_session(
    user_id: str, request: OpenSessionRequest
) -> SessionDetailResponse:
    """Open a pending decision session for the specified user."""
    _require_user(user_id)
    context = request.context_paragraph.strip()
    if not context:
        raise ValueError("context_paragraph is required")
    options = [option.strip() for option in request.options]
    if not options or any(not option for option in options):
        raise ValueError("options must be a non-empty list of non-blank text")
    if len(set(options)) != len(options):
        raise ValueError("options must be unique")
    # English only for now (review D4): the person is told plainly, not handed a
    # reading built on text the roles cannot follow.
    for value in (request.name or "", context, *options):
        require_english(value)

    # A blank or unknown zone is not a reason to refuse the session: the day
    # falls back to the UTC date, exactly as it does for rows stored before the
    # zone was kept.
    client_tz = resolve_time_zone(request.timezone)
    now = _now()
    session_id = f"ses-{uuid4().hex}"
    decision_id = f"dec-{uuid4().hex}"
    _service_store().create_session(
        user_id=user_id,
        decision_id=decision_id,
        session_id=session_id,
        decision_text=context,
        decision_date=now.isoformat(),
        approval_date=None,
        status="pending",
        retry_flag=False,
        synthetic=False,
        name=request.name,
        context_paragraph=context,
        options=options,
        client_tz=client_tz,
        local_date=local_date_in(now, client_tz) if client_tz else None,
    )
    return _detail(_find_session(user_id, session_id), now)


def open_conversation(user_id: str, session_id: str) -> SessionDetailResponse:
    """Start the conversation: the assistant asks the first question.

    The assistant already has the session's context and options, so the person
    does not have to write an opening message to get it talking. Idempotent: a
    session that already has messages is returned unchanged, so a reload or a
    retry never duplicates the opening turn.
    """
    session = _find_session(user_id, session_id)
    if session.status != SessionStatus.PENDING:
        raise ConflictError("Only pending sessions can be opened")
    store = _service_store()
    if store.list_chat_messages(user_id, session_id):
        return _detail(session, _now())

    try:
        turn = _elicitation_role().next_turn(session, [])
    except Exception as error:
        raise RoleUnavailableError(
            "The assistant could not open the conversation; retry"
        ) from error

    text = turn.text.strip()
    if not text:
        return _detail(session, _now())

    opened_at = _now().replace(microsecond=0)
    store.append_chat_message(
        user_id,
        session_id,
        f"msg-{0:06d}-{uuid4().hex[:12]}",
        "system",
        text,
        opened_at.isoformat(),
    )
    return _detail(_find_session(user_id, session_id), opened_at)


def send_message(
    user_id: str, session_id: str, request: SendMessageRequest
) -> ChatResponse:
    """Append a user message and return the updated session conversation."""
    session = _find_session(user_id, session_id)
    if session.status != SessionStatus.PENDING:
        raise ConflictError("Only pending sessions accept messages")
    text = request.message.strip()
    if not text:
        raise ValueError("message must not be blank")
    require_english(text)

    store = _service_store()
    history = store.list_chat_messages(user_id, session_id)
    # Whole-second timestamps sort correctly as stored text; the sequence in
    # each message id keeps order within one second.
    user_at = _now().replace(microsecond=0)
    if history:
        user_at = max(user_at, datetime.fromisoformat(
                history[-1]["created_at"].replace("Z", "+00:00")
            ))
    sequence = len(history)
    history.append(
        {"role": "user", "text": text, "created_at": user_at.isoformat()}
    )
    # Each reading starts a new round of questions. The role derives the budget
    # from the chat itself (Stage 3, item 3), so nothing is set here.

    try:
        turn = _elicitation_role().next_turn(session, history)
    except Exception as error:
        raise RoleUnavailableError("The assistant is unavailable; retry") from error

    reply = turn.text
    answered_by = last_provider()
    elicitation_version, elicitation_sha = _prompt_meta("elicitation")

    assistant_at = user_at
    with store.transaction():  # both messages, or neither
        store.append_chat_message(
            user_id, session_id, f"msg-{sequence:06d}-{uuid4().hex[:12]}",
            "user", text, user_at.isoformat(),
        )
        store.append_chat_message(
            user_id, session_id, f"msg-{sequence + 1:06d}-{uuid4().hex[:12]}",
            "system", reply, assistant_at.isoformat(),
            prompt_version=elicitation_version,
            prompt_sha256=elicitation_sha,
            model_version=_current_model_version(),
            provider=answered_by,
        )
    return ChatResponse(
        user_message=ChatMessage(role="user", text=text, created_at=user_at),
        assistant_message=ChatMessage(role="system", text=reply, created_at=assistant_at),
        ready_to_consolidate=turn.ready_to_consolidate,
    )


_BASIS_QUOTES_PER_SOURCE = 4


def _distinct_quotes(quotes: list[str]) -> list[str]:
    """Each quote once, and nothing that is only part of a longer quote.

    The extraction can return the same sentence under two observations of one
    decision, and a short quote often sits inside a longer one; the panel must
    show neither twice.
    """
    cleaned: list[str] = []
    for quote in quotes:
        text = " ".join((quote or "").split())
        if text and text not in cleaned:
            cleaned.append(text)
    kept: list[str] = []
    for text in sorted(cleaned, key=len, reverse=True):
        if not any(text in longer for longer in kept):
            kept.append(text)
    return [text for text in cleaned if text in kept]


def _advice_payload_for(
    session: DecisionRecord, profile: dict, relevant: list, store: Any
) -> dict:
    """The payload the Advisor was given, rebuilt with the same function.

    The Ranker must rank against exactly the evidence the reading used, so the
    two roles cannot disagree about what was sent (Stage 4.3).
    """
    from decision_mirror.advisory.advisor import (
        assess_history,
        build_payload,
        reading_inputs,
    )

    context = session.context_paragraph or session.decision_text
    options = list(session.options or [])
    chat = store.list_chat_messages(session.user_id, session.session_id)
    person_words = [
        message.get("text") or ""
        for message in chat
        if message.get("role") == "user"
    ]
    reading = reading_inputs(context=context, options=options, person_words=person_words)
    t06 = compute_t06(store.list_sessions(session.user_id), _current_settings())
    return build_payload(
        context=context,
        options=options,
        profile=profile,
        t06=t06,
        similar=relevant,
        history=assess_history(profile, _current_settings()),
        chat=chat,
        reading=reading,
        observations=store.list_user_observations(session.user_id),
    )


_ADVICE_QUERY_ANSWERS = 3
_ADVICE_QUERY_CHARS = 600


def _advice_query(session: DecisionRecord, history: list[dict]) -> str:
    """What retrieval is asked for: the context and this session's answers.

    The answers are bounded, so a long conversation cannot crowd out the
    context it is deciding (Stage 4.4).
    """
    answers = [row["text"] for row in history if row["role"] == "user"]
    parts = [session.context_paragraph or session.decision_text]
    parts.extend(answers[-_ADVICE_QUERY_ANSWERS:])
    return " ".join(part for part in parts if part).strip()[:_ADVICE_QUERY_CHARS]


def _prompt_meta(role: str) -> tuple[str | None, str | None]:
    """The prompt version and hash a role used, for the message it wrote."""
    try:
        loaded = load_prompt(role)
    except Exception:  # a test that injected its own prompt text
        return None, None
    return loaded.version, loaded.sha256


def _basis_from_payload(
    payload: dict, ranked: Sequence[RankedOption]
) -> list[AdviceBasis]:
    """Exactly the evidence the reading was built from (Stage 4.4).

    Every item carries the id the model was given for it and says whether the
    ranking cites it. A tendency's quotes carry the tendency's id, because that
    is the id a justification can cite.
    """
    cited = {
        citation
        for item in ranked
        for citation in citations_in(item.justification)
    }
    basis: list[AdviceBasis] = []
    for item in payload.get("session_evidence") or ():
        basis.append(
            AdviceBasis(
                id=str(item.get("id")),
                label="Something you wrote in this conversation",
                text=str(item.get("text") or ""),
                cited=str(item.get("id")) in cited,
            )
        )
    for item in payload.get("similar_decisions") or ():
        basis.append(
            AdviceBasis(
                id=str(item.get("id")),
                label=f"An earlier decision: {item.get('date') or item.get('id')}",
                text=str(item.get("text") or ""),
                cited=str(item.get("id")) in cited,
            )
        )
    # 4D item 10: a quote is labelled by where it really came from. The same
    # tendency can carry words from this conversation and words from an earlier
    # decision, so the label is decided per quote, not per tendency.
    conversation = " ".join(
        str(item.get("text") or "")
        for item in payload.get("session_evidence") or ()
    ).casefold()
    for tendency in payload.get("tendencies") or ():
        for quote in tendency.get("supporting_quotes") or ():
            from_here = bool(quote) and str(quote).casefold() in conversation
            basis.append(
                AdviceBasis(
                    id=str(tendency.get("id")),
                    label=(
                        "Your own words in this conversation"
                        if from_here
                        else "Your own words from an earlier decision"
                    ),
                    text=str(quote),
                    cited=str(tendency.get("id")) in cited,
                )
            )
    return basis


def _advise(
    user_id: str, session: DecisionRecord
) -> tuple[AdviceResponse, dict, tuple[str | None, str | None, str | None], str | None]:
    """Ask the advisor for one reading of this session, and rank the options."""
    if not session.options:
        raise ValueError("The session has no options to advise on")
    store = _service_store()
    profile = _compute_profile(store.list_user_observations(user_id), _current_settings())
    history = store.list_chat_messages(user_id, session.session_id)
    finder = _finder() or _default_find_relevant
    try:
        found = finder(user_id, _advice_query(session, history), _RELEVANT_DECISIONS)
        # Approved decisions of this user only, whatever the finder returns.
        owned = {
            item.decision_id
            for item in store.list_sessions(user_id)
            if item.status == SessionStatus.APPROVED
        }
        relevant = [item for item in found if item.decision_id in owned]
        advice = _advisor_role().advise(session, profile, relevant)
        advisor_provider = last_provider()
    except RoleUnavailableError:
        raise
    except Exception as error:
        raise RoleUnavailableError("The advisor is unavailable; retry") from error
    # Building the payload and ranking it is the ranking step: whatever happens
    # there, the reading is returned with an explicit failed status (4C.2).
    payload, ranked, status, version, sha256, ranker_provider = _rank_for(
        session, profile, relevant, store
    )
    return (
        advice.model_copy(
            update={
                "ranked_options": ranked,
                "ranking_status": status,
                "basis": _basis_from_payload(payload, ranked),
                "history_level": (payload.get("history") or {}).get("level"),
            }
        ),
        payload,
        (version, sha256, ranker_provider),
        advisor_provider,
    )


def _rank_for(
    session: DecisionRecord, profile: dict, relevant: list, store: Any
) -> tuple[dict, list[RankedOption], str, str | None, str | None, str | None]:
    """The payload the reading used, and its ranking; never raises."""
    try:
        payload = _advice_payload_for(session, profile, relevant, store)
    except Exception as error:
        logger.warning(
            "The ranking payload for session %s could not be built: %s",
            session.session_id,
            error,
        )
        return {}, [], "failed", None, None, None
    ranked, status, version, sha256, provider = _rank(session, payload)
    return payload, ranked, status, version, sha256, provider


def _rank(
    session: DecisionRecord, payload: dict
) -> tuple[list[RankedOption], str, str | None, str | None, str | None]:
    """Rank the options, or report that the ranking is not available yet."""
    try:
        ranking = _ranker_role().rank(session, list(session.options or []), payload)
        ranked = [RankedOption(**item) for item in ranking]
        provider = last_provider()
    except Exception as error:  # a bad reply, a timeout, a missing key
        logger.warning(
            "The ranking for session %s could not be produced: %s",
            session.session_id,
            error,
        )
        return [], "failed", None, None, None
    if not ranked:
        return [], "failed", None, None, None
    return (
        ranked,
        "ranked",
        getattr(_ranker_role(), "prompt_version", None),
        getattr(_ranker_role(), "prompt_sha256", None),
        provider,
    )


def _advice_text(advice: AdviceResponse) -> str:
    """The reading as the person reads it in the conversation."""
    return f"{ADVICE_OPENING} {advice.pattern}\n\n{advice.tension}"


def _store_assistant_message(
    user_id: str,
    session_id: str,
    text: str,
    prompt_version: str | None = None,
    prompt_sha256: str | None = None,
    provider: str | None = None,
) -> tuple[ChatMessage, str]:
    store = _service_store()
    history = store.list_chat_messages(user_id, session_id)
    at = _now().replace(microsecond=0)
    if history:
        at = max(
            at,
            datetime.fromisoformat(history[-1]["created_at"].replace("Z", "+00:00")),
        )
    sequence = len(history)
    message_id = f"msg-{sequence:06d}-{uuid4().hex[:12]}"
    store.append_chat_message(
        user_id,
        session_id,
        message_id,
        "system",
        text,
        at.isoformat(),
        prompt_version=prompt_version,
        prompt_sha256=prompt_sha256,
        model_version=_current_model_version(),
        provider=provider,
    )
    return ChatMessage(role="system", text=text, created_at=at), message_id


def _reading_from_row(session: DecisionRecord, row: dict) -> AdviceResponse:
    try:
        level = (json.loads(row["payload_json"] or "{}").get("history") or {}).get(
            "level"
        )
    except Exception:
        level = None
    return AdviceResponse(
        pattern=row["pattern"],
        tension=row["tension"],
        options=list(session.options or []),
        ranked_options=[
            RankedOption(**item) for item in json.loads(row["ranking_json"] or "[]")
        ],
        ranking_status=row["ranking_status"],
        basis=[AdviceBasis(**item) for item in json.loads(row["basis_json"] or "[]")],
        history_level=level,
    )


def _stored_reading(
    user_id: str, session: DecisionRecord, history: list[dict]
) -> tuple[AdviceResponse, dict | None] | None:
    """The reading already in the conversation, and the row holding it.

    A second request for the same turn (a double click, a retried POST, two
    views asking at once) must not add a second reading or a different one.
    The row is read, never the chat text.
    """
    if not history:
        return None
    last = history[-1]
    if last["role"] != "system" or not last["text"].startswith(ADVICE_OPENING):
        return None
    row = _service_store().get_advice_reading_for_message(
        user_id, last["message_id"]
    )
    if row is not None:
        return _reading_from_row(session, row), row
    # A reading stored before readings were kept: read its text, unranked.
    body = last["text"][len(ADVICE_OPENING):].strip()
    pattern, _, tension = body.rpartition("\n\n")
    return (
        AdviceResponse(
            pattern=pattern.strip(),
            tension=tension.strip(),
            options=list(session.options or []),
            ranked_options=[],
            ranking_status="failed",
            basis=[],
        ),
        None,
    )


def _save_reading(
    user_id: str,
    session_id: str,
    message_id: str,
    advice: AdviceResponse,
    payload: dict,
    ranker_meta: tuple[str | None, str | None, str | None],
    provider: str | None = None,
) -> None:
    """Keep the reading, its evidence payload and its ranking together."""
    advisor_version, advisor_sha = _prompt_meta("advisor")
    _service_store().save_advice_reading(
        user_id,
        f"reading-{uuid4().hex[:16]}",
        session_id,
        message_id,
        advice.pattern,
        advice.tension,
        json.dumps([item.model_dump() for item in advice.ranked_options]),
        advice.ranking_status,
        json.dumps([item.model_dump() for item in advice.basis]),
        json.dumps(payload),
        advisor_version,
        advisor_sha,
        ranker_meta[0],
        ranker_meta[1],
        _current_model_version(),
        _now().isoformat(),
        provider=provider,
        ranker_provider=ranker_meta[2],
    )


def get_advice(user_id: str, session_id: str) -> AdviceResponse:
    """Give the session one reading and put it in the conversation.

    One reading per turn: while the last message is still that reading, the
    stored one is returned instead of asking the model for another. When that
    reading has no ranking, only the ranking is asked for again, from the
    payload stored with the reading (Stage 4.4).
    """
    session = _find_session(user_id, session_id)
    store = _service_store()
    history = store.list_chat_messages(user_id, session_id)
    stored = _stored_reading(user_id, session, history)
    if stored is not None:
        advice, row = stored
        if advice.ranking_status == "ranked":
            return advice
        return _retry_ranking(user_id, session, advice, row)
    advice, payload, ranker_meta, advisor_provider = _advise(user_id, session)
    advisor_version, advisor_sha = _prompt_meta("advisor")
    with store.transaction():  # the reading and its row, or neither
        _message, message_id = _store_assistant_message(
            user_id,
            session_id,
            _advice_text(advice),
            prompt_version=advisor_version,
            prompt_sha256=advisor_sha,
            provider=advisor_provider,
        )
        _save_reading(
            user_id,
            session_id,
            message_id,
            advice,
            payload,
            ranker_meta,
            provider=advisor_provider,
        )
    return advice


def _retry_ranking(
    user_id: str,
    session: DecisionRecord,
    advice: AdviceResponse,
    row: dict | None,
) -> AdviceResponse:
    """Ask the Ranker again for a reading that is already in the conversation.

    It ranks against the payload stored with the reading, so the ids and the
    citations still match the reading even if the profile moved on (4C.1).
    """
    payload: dict = {}
    if row is not None:
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except Exception:  # an unreadable payload is a failed ranking
            payload = {}
    try:
        ranked, status, version, sha256, ranker_provider = _rank(session, payload)
    except Exception as error:  # never lose the reading to the ranking
        logger.warning(
            "The ranking retry for session %s failed: %s", session.session_id, error
        )
        ranked, status, version, sha256, ranker_provider = [], "failed", None, None, None
    updated = advice.model_copy(
        update={
            "ranked_options": ranked,
            "ranking_status": status,
            "basis": _basis_from_payload(payload, ranked),
        }
    )
    if row is not None:
        _service_store().update_advice_ranking(
            user_id,
            row["reading_id"],
            json.dumps([item.model_dump() for item in ranked]),
            status,
            version,
            sha256,
            ranker_provider,
        )
    return updated


def approve(
    user_id: str, session_id: str, request: ApproveRequest
) -> SessionActionResponse:
    """Approve a pending session belonging to the specified user."""
    session = _find_session(user_id, session_id)
    if _pipeline() is None:
        raise NotConfiguredError(
            "Approval pipeline is not configured; "
            "call configure_services(approval_pipeline=...) first"
        )
    chosen = _validated_choice(session, request.chosen_option)
    with _claim_approval(user_id, session.session_id):
        # Re-read inside the claim: a second approval that arrived at the same
        # moment waited here, and this one sees whatever it left behind, so the
        # decision is extracted once.
        session = _find_session(user_id, session_id)
        if session.status == SessionStatus.PENDING:
            _consolidate_decision_text(session)
        outcome = _pipeline().approve(user_id, session.decision_id)
        if chosen is not None or session.chosen_option is None:
            rank, is_top = _ranking_agreement(user_id, session.session_id, chosen)
            _service_store().save_session_choice(
                user_id, session.decision_id, chosen, rank, is_top
            )
    _forget_backfill_failure(user_id)
    # The paragraph is built from the profile, so it is only rewritten when the
    # extraction that feeds the profile actually succeeded.
    if outcome.extraction_ok:
        _refresh_profile_description(user_id)
    response = _action_response(user_id, session_id)
    return response.model_copy(
        update={
            "extraction_ok": outcome.extraction_ok,
            "embedding_ok": outcome.embedding_ok,
            "needs_retry": outcome.retry_flag,
        }
    )


def _validated_choice(session: DecisionRecord, chosen: str | None) -> str | None:
    """The chosen option, or None. An option the session does not hold is refused."""
    if chosen is None:
        return None
    text = str(chosen).strip()
    options = [str(option) for option in (session.options or [])]
    if text not in options:
        raise ChoiceNotAllowedError(
            "That is not one of the options you listed for this decision."
        )
    return text


def _ranking_agreement(
    user_id: str, session_id: str, chosen: str | None
) -> tuple[int | None, bool | None]:
    """Where the chosen option stood in the last ranking of this session.

    A failed or empty ranking gives (None, None): agreement is recorded, never
    guessed.
    """
    if chosen is None:
        return None, None
    store = _service_store()
    try:
        rows = store.list_advice_readings(user_id, session_id)
    except Exception:  # a store without readings is no ranking at all
        return None, None
    for row in reversed(list(rows)):
        if str(row.get("ranking_status")) != "ranked":
            continue
        try:
            ranked = json.loads(row.get("ranking_json") or "[]")
        except ValueError:
            return None, None
        for item in ranked:
            if str(item.get("option") or "").strip() == chosen:
                rank = item.get("rank")
                if isinstance(rank, int) and not isinstance(rank, bool):
                    return rank, rank == 1
        return None, None
    return None, None


def reject(
    user_id: str, session_id: str, request: RejectRequest
) -> SessionActionResponse:
    """Reject a pending session belonging to the specified user."""
    session = _find_session(user_id, session_id)
    rejected = apply_event(session, "reject", _now())
    _service_store().update_session_status(
        user_id, session.decision_id, rejected.status.value, None
    )
    return _action_response(user_id, session_id)


def list_sessions(user_id: str) -> SessionListResponse:
    """List sessions belonging to the specified user."""
    _require_user(user_id)
    now = _now()
    sessions = _service_store().list_sessions(user_id)
    return SessionListResponse(
        sessions=[
            SessionSummary(**_summary_fields(session, now))
            for session in reversed(sessions)
        ]
    )


def get_session(user_id: str, session_id: str) -> SessionDetailResponse:
    """Return one session and its saved chat for the specified user."""
    return _detail(_find_session(user_id, session_id), _now())


def _profile_evidence(user_id: str) -> list[str]:
    """The person's own words behind the profile: reflection answers, decisions."""
    store = _service_store()
    quotes: list[str] = []
    for observation in store.list_user_observations(user_id):
        if observation.source == Source.QUIZ:
            quotes.extend(observation.evidence[:2])
    for session in store.list_sessions(user_id):
        if session.status != SessionStatus.APPROVED:
            continue
        for observation in session.observations:
            if observation.source == Source.DECISION:
                quotes.extend(observation.evidence[:2])
    return list(dict.fromkeys(q.strip() for q in quotes if q and q.strip()))[:10]



def get_profile(user_id: str) -> ProfileResponse:
    """Return this user's profile and evidence snippets for the dashboard."""
    store = _configured_store()
    observations = store.list_user_observations(user_id)
    profile = _compute_profile(observations, Settings())

    traits = [
        TraitProfile(
            trait_id=trait_id.value,
            score=state.score,
            confidence=(
                state.confidence
                if state.n_decision > 0
                else None
            ),
            status=state.status,
            n_observations_used=state.n_observations_used,
        )
        for trait_id, state in profile.items()
    ]
    # The paragraph is written at approval; an account that has none yet gets
    # one written once here, and never again on every load.
    description = _stored_profile_description(
        user_id
    ) or _backfill_profile_description(user_id, traits)

    # T06 is per trait, from the stored history (docs/design/t06_policy.md).
    t06_states = compute_t06(
        _configured_store().list_sessions(user_id),
        Settings(),
    )
    traits.append(
        T06Profile(
            trait_id=TraitId.T06.value,
            states=[
                T06State(
                    trait_id=trait_id.value,
                    value=state.value,
                    tier=state.tier,
                    usable_count=state.usable_count,
                    shift_flag=state.shift_flag,
                )
                for trait_id, state in t06_states.items()
            ],
        )
    )
    evidence_sources: list[ProfileEvidenceSource] = []
    for session in store.list_sessions(user_id):
        if session.status != SessionStatus.APPROVED:
            continue
        decision_observations = [
            observation
            for observation in session.observations
            if observation.source == Source.DECISION and observation.evidence
        ]
        if decision_observations:
            evidence_sources.append(
                ProfileEvidenceSource(
                    source="decision",
                    text=session.decision_text,
                    name=session.name,
                    session_id=session.session_id,
                    decision_id=session.decision_id,
                    observations=[
                        ProfileEvidence(
                            trait_id=observation.trait_id,
                            score=observation.score,
                            confidence=observation.confidence,
                            evidence=observation.evidence,
                        )
                        for observation in decision_observations
                    ],
                )
            )

    quiz_observations = [
        observation
        for observation in observations
        if observation.source == Source.QUIZ and observation.evidence
    ]
    # Each distinct quote once, on its own line, so the answers read separately.
    quiz_quotes: list[str] = []
    for observation in quiz_observations:
        for quote in observation.evidence:
            if quote not in quiz_quotes:
                quiz_quotes.append(quote)
    quiz_text = "\n".join(quiz_quotes)
    if quiz_text:
        evidence_sources.append(
            ProfileEvidenceSource(
                source="quiz",
                text=quiz_text,
                observations=[
                    ProfileEvidence(
                        trait_id=observation.trait_id,
                        score=observation.score,
                        confidence=observation.confidence,
                        evidence=observation.evidence,
                    )
                    for observation in quiz_observations
                ],
            )
        )

    return ProfileResponse(
        traits=traits,
        description=description,
        evidence_sources=evidence_sources,
    )


def get_history(user_id: str, period: HistoryPeriod) -> HistoryResponse:
    """Return the specified user's trait history for a selected period."""
    _require_user(user_id)
    cutoff = None
    if period in _HISTORY_DAYS:
        cutoff = _now() - timedelta(days=_HISTORY_DAYS[period])
    entries = [
        HistoryEntry(
            decision_id=session.decision_id,
            observed_at=session.decision_date,
            observed_local_date=decision_day(
                session.decision_date, session.local_date
            ),
            trait_id=observation.trait_id,
            score=observation.score,
            confidence=observation.confidence,
        )
        for session in _service_store().list_sessions(user_id)
        if session.status == SessionStatus.APPROVED
        and (cutoff is None or session.decision_date >= cutoff)
        for observation in session.observations
    ]
    entries.sort(key=lambda entry: entry.observed_at)
    return HistoryResponse(period=period, entries=entries)


def delete_account(
    user_id: str, request: DeleteAccountRequest
) -> DeleteAccountResponse:
    """Delete the specified user's account and associated data."""
    _require_user(user_id)
    if not request.confirm:
        raise ValueError("Account deletion must be confirmed")
    _service_store().delete_user(user_id)
    return DeleteAccountResponse(deleted=True)
