from __future__ import annotations

from typing import Protocol

from decision_mirror.common.config import Settings
from decision_mirror.common.models import TraitId, TraitObservation
from decision_mirror.app.schemas import (
    AdviceResponse,
    ApproveRequest,
    AuthResponse,
    ChatResponse,
    DeleteAccountRequest,
    DeleteAccountResponse,
    HistoryPeriod,
    HistoryResponse,
    LoginRequest,
    OpenSessionRequest,
    ProfileResponse,
    QuizResponse,
    QuizSubmissionRequest,
    QuizSubmissionResponse,
    RejectRequest,
    SendMessageRequest,
    SessionActionResponse,
    SessionDetailResponse,
    SessionListResponse,
    T06Profile,
    TraitProfile,
)
from decision_mirror.profiling.aggregation import (
    compute_profile as _compute_profile,
)
from decision_mirror.app.auth import authenticate


class _ProfileStore(Protocol):
    def list_user_observations(
        self,
        user_id: str,
    ) -> list[TraitObservation]: ...


_profile_store: _ProfileStore | None = None


def configure_store(store: _ProfileStore) -> None:
    """Configure the profile store; D1 can extend this hook for service wiring."""
    global _profile_store
    _profile_store = store


def _configured_store() -> _ProfileStore:
    if _profile_store is None:
        raise RuntimeError(
            "Profile store is not configured; call configure_store(store) first"
        )
    return _profile_store


def register(
    email: str,
    password: str,
    accepted_privacy_notice: bool,
) -> AuthResponse:
    """Create an account; its user identifier is generated during registration."""
    raise NotImplementedError


def login(email: str, password: str) -> AuthResponse:
    """Authenticate a user and return an authentication session."""
    return authenticate(email, password)


def submit_quiz(
    user_id: str, request: QuizSubmissionRequest
) -> QuizSubmissionResponse:
    """Save a user's quiz answers and return their initial observations."""
    raise NotImplementedError


def get_quiz(user_id: str) -> QuizResponse:
    """Return the safe quiz questions for the specified user."""
    raise NotImplementedError


def open_session(
    user_id: str, request: OpenSessionRequest
) -> SessionDetailResponse:
    """Open a pending decision session for the specified user."""
    raise NotImplementedError


def send_message(
    user_id: str, session_id: str, request: SendMessageRequest
) -> ChatResponse:
    """Append a user message and return the updated session conversation."""
    raise NotImplementedError


def get_advice(user_id: str, session_id: str) -> AdviceResponse:
    """Return the pattern, tension, and ranked options for a user's session."""
    raise NotImplementedError


def approve(
    user_id: str, session_id: str, request: ApproveRequest
) -> SessionActionResponse:
    """Approve a pending session belonging to the specified user."""
    raise NotImplementedError


def reject(
    user_id: str, session_id: str, request: RejectRequest
) -> SessionActionResponse:
    """Reject a pending session belonging to the specified user."""
    raise NotImplementedError


def list_sessions(user_id: str) -> SessionListResponse:
    """List sessions belonging to the specified user."""
    raise NotImplementedError


def get_session(user_id: str, session_id: str) -> SessionDetailResponse:
    """Return one session and its saved chat for the specified user."""
    raise NotImplementedError


def get_profile(user_id: str) -> ProfileResponse:
    """Return profile scores from this user's stored observations."""
    observations = _configured_store().list_user_observations(user_id)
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

    # The engine returns five per-trait T06 states, but this schema has one T06 slot.
    traits.append(
        T06Profile(
            trait_id=TraitId.T06.value,
            score=None,
            confidence=None,
            tier="hidden",
            usable_count=0,
            shift_flag=False,
        )
    )
    return ProfileResponse(
        traits=traits,
        description="Scores are computed from this user's saved observations.",
    )


def get_history(user_id: str, period: HistoryPeriod) -> HistoryResponse:
    """Return the specified user's trait history for a selected period."""
    raise NotImplementedError


def delete_account(
    user_id: str, request: DeleteAccountRequest
) -> DeleteAccountResponse:
    """Delete the specified user's account and associated data."""
    raise NotImplementedError
