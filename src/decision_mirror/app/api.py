from __future__ import annotations

from threading import RLock
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, status

from decision_mirror.app import schemas, services
from decision_mirror.app.auth import get_store, register_user
from decision_mirror.app.deps import get_current_user


app = FastAPI(
    title="Decision Mirror API",
    version="1.0.0",
    description="Decision Mirror API with bearer-token authentication.",
)

_service_lock = RLock()


def _call_service(function, *args):
    """Run a user-scoped service with the same store used by auth."""
    # The services module keeps its configured store globally, while SQLite
    # connections are thread-bound. Keep configuration and use on one thread.
    with _service_lock:
        services.configure_store(get_store())
        try:
            return function(*args)
        except services.NotFoundError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found") from error
        except services.ConflictError as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
        except services.RoleUnavailableError as error:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error


@app.post(
    "/auth/register",
    response_model=schemas.AuthResponse,
)
def register(request: schemas.RegisterRequest) -> schemas.AuthResponse:
    try:
        return register_user(
            request.email,
            request.password.get_secret_value(),
            request.accepted_privacy_notice,
        )
    except ValueError as error:
        detail = str(error)
        code = status.HTTP_409_CONFLICT if detail == "Account could not be created" else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=detail) from error


@app.post(
    "/auth/login",
    response_model=schemas.AuthResponse,
)
def login(request: schemas.LoginRequest) -> schemas.AuthResponse:
    try:
        return services.login(
            request.email,
            request.password.get_secret_value(),
        )
    except PermissionError as error:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password") from error


@app.post(
    "/quiz/answers",
    response_model=schemas.QuizSubmissionResponse,
)
def submit_quiz(request: schemas.QuizSubmissionRequest, user_id: str = Depends(get_current_user)) -> schemas.QuizSubmissionResponse:
    return _call_service(services.submit_quiz, user_id, request)


@app.get(
    "/quiz",
    response_model=schemas.QuizResponse,
)
def get_quiz(user_id: str = Depends(get_current_user)) -> schemas.QuizResponse:
    return _call_service(services.get_quiz, user_id)


@app.post(
    "/sessions",
    response_model=schemas.SessionDetailResponse,
)
def open_session(request: schemas.OpenSessionRequest, user_id: str = Depends(get_current_user)) -> schemas.SessionDetailResponse:
    return _call_service(services.open_session, user_id, request)


@app.post(
    "/sessions/{session_id}/messages",
    response_model=schemas.ChatResponse,
)
def send_message(
    session_id: str, request: schemas.SendMessageRequest, user_id: str = Depends(get_current_user)
) -> schemas.ChatResponse:
    return _call_service(services.send_message, user_id, session_id, request)


@app.post(
    "/sessions/{session_id}/advice",
    response_model=schemas.AdviceResponse,
)
def get_advice(session_id: str, user_id: str = Depends(get_current_user)) -> schemas.AdviceResponse:
    return _call_service(services.get_advice, user_id, session_id)


@app.post(
    "/sessions/{session_id}/approve",
    response_model=schemas.SessionActionResponse,
)
def approve(
    session_id: str, request: schemas.ApproveRequest, user_id: str = Depends(get_current_user)
) -> schemas.SessionActionResponse:
    return _call_service(services.approve, user_id, session_id, request)


@app.post(
    "/sessions/{session_id}/reject",
    response_model=schemas.SessionActionResponse,
)
def reject(
    session_id: str, request: schemas.RejectRequest, user_id: str = Depends(get_current_user)
) -> schemas.SessionActionResponse:
    return _call_service(services.reject, user_id, session_id, request)


@app.get(
    "/sessions",
    response_model=schemas.SessionListResponse,
)
def list_sessions(user_id: str = Depends(get_current_user)) -> schemas.SessionListResponse:
    return _call_service(services.list_sessions, user_id)


@app.get(
    "/sessions/{session_id}",
    response_model=schemas.SessionDetailResponse,
)
def get_session(session_id: str, user_id: str = Depends(get_current_user)) -> schemas.SessionDetailResponse:
    return _call_service(services.get_session, user_id, session_id)


@app.get(
    "/profile",
    response_model=schemas.ProfileResponse,
)
def get_profile(user_id: str = Depends(get_current_user)) -> schemas.ProfileResponse:
    return _call_service(services.get_profile, user_id)


@app.get(
    "/profile/history",
    response_model=schemas.HistoryResponse,
)
def get_history(
    period: Annotated[schemas.HistoryPeriod, Query()] = "all",
    user_id: str = Depends(get_current_user),
) -> schemas.HistoryResponse:
    return _call_service(services.get_history, user_id, period)


@app.delete(
    "/me",
    response_model=schemas.DeleteAccountResponse,
)
def delete_account(request: schemas.DeleteAccountRequest, user_id: str = Depends(get_current_user)) -> schemas.DeleteAccountResponse:
    return _call_service(services.delete_account, user_id, request)
