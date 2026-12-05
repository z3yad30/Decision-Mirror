from __future__ import annotations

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
)


def register(
    email: str,
    password: str,
    accepted_privacy_notice: bool,
) -> AuthResponse:
    """Create an account; its user identifier is generated during registration."""
    raise NotImplementedError


def login(email: str, password: str) -> AuthResponse:
    """Authenticate a user and return an authentication session."""
    raise NotImplementedError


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
    """Return the specified user's trait profile and description."""
    raise NotImplementedError


def get_history(user_id: str, period: HistoryPeriod) -> HistoryResponse:
    """Return the specified user's trait history for a selected period."""
    raise NotImplementedError


def delete_account(
    user_id: str, request: DeleteAccountRequest
) -> DeleteAccountResponse:
    """Delete the specified user's account and associated data."""
    raise NotImplementedError
