from __future__ import annotations

from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, status

from decision_mirror.app import schemas, services


app = FastAPI(
    title="Decision Mirror API",
    version="1.0.0",
    description="Phase 1 API contract; endpoint implementations are not available yet.",
)

_NOT_IMPLEMENTED = {
    501: {"description": "Contract skeleton only; implementation is not available."}
}


def _not_implemented() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Not implemented",
    )


@app.post(
    "/auth/register",
    response_model=schemas.AuthResponse,
    responses=_NOT_IMPLEMENTED,
)
def register(request: schemas.RegisterRequest) -> None:
    raise _not_implemented()


@app.post(
    "/auth/login",
    response_model=schemas.AuthResponse,
    responses=_NOT_IMPLEMENTED,
)
def login(request: schemas.LoginRequest) -> schemas.AuthResponse:
    try:
        return services.login(
            request.email,
            request.password.get_secret_value(),
        )
    except NotImplementedError as error:
        raise _not_implemented() from error


@app.post(
    "/quiz/answers",
    response_model=schemas.QuizSubmissionResponse,
    responses=_NOT_IMPLEMENTED,
)
def submit_quiz(request: schemas.QuizSubmissionRequest) -> None:
    raise _not_implemented()


@app.get(
    "/quiz",
    response_model=schemas.QuizResponse,
    responses=_NOT_IMPLEMENTED,
)
def get_quiz() -> None:
    raise _not_implemented()


@app.post(
    "/sessions",
    response_model=schemas.SessionDetailResponse,
    responses=_NOT_IMPLEMENTED,
)
def open_session(request: schemas.OpenSessionRequest) -> None:
    raise _not_implemented()


@app.post(
    "/sessions/{session_id}/messages",
    response_model=schemas.ChatResponse,
    responses=_NOT_IMPLEMENTED,
)
def send_message(
    session_id: str, request: schemas.SendMessageRequest
) -> None:
    raise _not_implemented()


@app.post(
    "/sessions/{session_id}/advice",
    response_model=schemas.AdviceResponse,
    responses=_NOT_IMPLEMENTED,
)
def get_advice(session_id: str) -> None:
    raise _not_implemented()


@app.post(
    "/sessions/{session_id}/approve",
    response_model=schemas.SessionActionResponse,
    responses=_NOT_IMPLEMENTED,
)
def approve(
    session_id: str, request: schemas.ApproveRequest
) -> None:
    raise _not_implemented()


@app.post(
    "/sessions/{session_id}/reject",
    response_model=schemas.SessionActionResponse,
    responses=_NOT_IMPLEMENTED,
)
def reject(
    session_id: str, request: schemas.RejectRequest
) -> None:
    raise _not_implemented()


@app.get(
    "/sessions",
    response_model=schemas.SessionListResponse,
    responses=_NOT_IMPLEMENTED,
)
def list_sessions() -> None:
    raise _not_implemented()


@app.get(
    "/sessions/{session_id}",
    response_model=schemas.SessionDetailResponse,
    responses=_NOT_IMPLEMENTED,
)
def get_session(session_id: str) -> None:
    raise _not_implemented()


@app.get(
    "/profile",
    response_model=schemas.ProfileResponse,
    responses=_NOT_IMPLEMENTED,
)
def get_profile() -> None:
    raise _not_implemented()


@app.get(
    "/profile/history",
    response_model=schemas.HistoryResponse,
    responses=_NOT_IMPLEMENTED,
)
def get_history(
    period: Annotated[schemas.HistoryPeriod, Query()] = "all",
) -> None:
    raise _not_implemented()


@app.delete(
    "/me",
    response_model=schemas.DeleteAccountResponse,
    responses=_NOT_IMPLEMENTED,
)
def delete_account(request: schemas.DeleteAccountRequest) -> None:
    raise _not_implemented()
