from __future__ import annotations

import logging
import os
from typing import Annotated

import sqlite3

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware

from decision_mirror.app import context as service_context
from decision_mirror.app import auth, schemas, services
from decision_mirror.app.auth import get_store, open_store, register_user
from decision_mirror.app.deps import get_current_user
from decision_mirror.app.runtime import Runtime, runtime_from_env
from decision_mirror.sessions.state import InvalidTransition


_logger = logging.getLogger(__name__)

app = FastAPI(
    title="Decision Mirror API",
    version="1.0.0",
    description="Decision Mirror API with bearer-token authentication.",
)

# The React dev server runs on another origin; override with DM_CORS_ORIGINS
# (comma-separated). Tokens travel in the Authorization header, not cookies.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in os.environ.get(
            "DM_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",")
        if origin.strip()
    ],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

RETRY_AFTER_SECONDS = "5"

_UNAUTHORIZED = {"description": "Missing, invalid or expired bearer token."}
_BAD_REQUEST = {"description": "The request is valid JSON but not acceptable."}
_NOT_FOUND = {"description": "No such resource for this user."}
_CONFLICT = {"description": "The request conflicts with the current state."}
_UNAVAILABLE = {
    "description": (
        "A model-backed step failed or is not configured. When the response has "
        "a Retry-After header the same request can be retried unchanged and "
        "nothing was saved."
    ),
    "headers": {
        "Retry-After": {
            "description": "Seconds to wait before retrying.",
            "schema": {"type": "string"},
        }
    },
}
_AUTHED_ERRORS: dict[int | str, dict] = {
    400: _BAD_REQUEST,
    401: _UNAUTHORIZED,
    404: _NOT_FOUND,
    409: _CONFLICT,
    503: _UNAVAILABLE,
}
_REGISTER_ERRORS: dict[int | str, dict] = {
    400: {
        "description": (
            "The input is invalid or the privacy notice was not accepted."
        )
    },
    409: {"description": "The account could not be created (email already used)."},
}
_LOGIN_ERRORS: dict[int | str, dict] = {
    401: {"description": "Invalid email or password."},
}

_runtime: Runtime | None = None


def set_runtime(runtime: Runtime | None) -> None:
    """Use this runtime (fakes in tests); None rebuilds it from the environment."""
    global _runtime
    _runtime = runtime


def _get_runtime() -> Runtime:
    global _runtime
    if _runtime is None:
        _runtime = runtime_from_env()
    return _runtime


@app.middleware("http")
async def _request_scope(request, call_next):
    """Give this request its own connection and its own service context."""
    store = auth.open_store()
    try:
        with service_context.active(_get_runtime().service_context(store)):
            return await call_next(request)
    finally:
        store.close()


def _cause_chain(error: BaseException, limit: int = 4) -> list[str]:
    """The reasons behind an error, outermost first, for the log only."""
    chain: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and len(chain) < limit and id(current) not in seen:
        seen.add(id(current))
        chain.append(f"{type(current).__name__}: {current}")
        current = current.__cause__ or current.__context__
    return chain


def _call_service(function, *args):
    """Run a user-scoped service in this request's own context.

    The request already carries its own database connection and its own
    collaborators (see the middleware below), so nothing here is shared with
    another request and nothing has to be serialised.
    """
    if service_context.current() is None:
        # A direct call outside the middleware (a script, an old test): build a
        # context for this call only.
        store = get_store()
        with service_context.active(_get_runtime().service_context(store)):
            return _run_service(function, *args)
    return _run_service(function, *args)


def _run_service(function, *args):
        try:
            return function(*args)
        except services.NotFoundError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found") from error
        except services.ConflictError as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
        except InvalidTransition as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
        except services.RateLimitedError as error:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=str(error),
                headers={"Retry-After": str(error.retry_after_seconds)},
            ) from error
        except services.ChoiceNotAllowedError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(error),
            ) from error
        except ValueError as error:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
        except services.RoleUnavailableError as error:
            # Every 503 records why it happened (4C.1): the cause chain carries
            # the role's own failure, which the response never shows.
            _logger.warning(
                "503 on %s: %s | cause: %r",
                getattr(function, "__name__", function),
                error,
                _cause_chain(error),
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(error),
                headers={"Retry-After": RETRY_AFTER_SECONDS},
            ) from error
        except sqlite3.IntegrityError as error:
            # A unique or primary-key rule settled a race between two requests.
            # The constraint name is logged; no row content ever is.
            _logger.warning(
                "409 on %s: integrity error (%s)",
                getattr(function, "__name__", function),
                getattr(error, "sqlite_errorname", type(error).__name__),
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This changed while you were working. Reload and check.",
            ) from error
        except sqlite3.OperationalError as error:
            if "locked" not in str(error).lower() and "busy" not in str(error).lower():
                raise
            # The writer waited the full busy timeout: retrying works.
            _logger.warning(
                "503 on %s: the database is busy",
                getattr(function, "__name__", function),
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The app is busy saving another change; retry",
                headers={"Retry-After": RETRY_AFTER_SECONDS},
            ) from error
        except services.NotConfiguredError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="This feature is not available on this server",
            ) from error


@app.post(
    "/auth/register",
    responses=_REGISTER_ERRORS,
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
    responses=_LOGIN_ERRORS,
    response_model=schemas.AuthResponse,
)
def login(
    request: schemas.LoginRequest,
    http_request: Request,
) -> schemas.AuthResponse:
    try:
        return services.login(
            request.email,
            request.password.get_secret_value(),
            client_ip=(
                http_request.client.host if http_request.client else None
            ),
        )
    except PermissionError as error:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password") from error
    except services.RateLimitedError as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(error),
            headers={"Retry-After": str(error.retry_after_seconds)},
        ) from error


@app.post(
    "/quiz/answers",
    responses=_AUTHED_ERRORS,
    response_model=schemas.QuizSubmissionResponse,
)
def submit_quiz(request: schemas.QuizSubmissionRequest, user_id: str = Depends(get_current_user)) -> schemas.QuizSubmissionResponse:
    return _call_service(services.submit_quiz, user_id, request)


@app.get(
    "/quiz",
    responses=_AUTHED_ERRORS,
    response_model=schemas.QuizResponse,
)
def get_quiz(user_id: str = Depends(get_current_user)) -> schemas.QuizResponse:
    return _call_service(services.get_quiz, user_id)


@app.post(
    "/sessions",
    responses=_AUTHED_ERRORS,
    response_model=schemas.SessionDetailResponse,
)
def open_session(request: schemas.OpenSessionRequest, user_id: str = Depends(get_current_user)) -> schemas.SessionDetailResponse:
    return _call_service(services.open_session, user_id, request)


@app.post(
    "/sessions/{session_id}/opening",
    responses=_AUTHED_ERRORS,
    response_model=schemas.SessionDetailResponse,
)
def open_conversation(
    session_id: str, user_id: str = Depends(get_current_user)
) -> schemas.SessionDetailResponse:
    return _call_service(services.open_conversation, user_id, session_id)


@app.post(
    "/sessions/{session_id}/messages",
    responses=_AUTHED_ERRORS,
    response_model=schemas.ChatResponse,
)
def send_message(
    session_id: str, request: schemas.SendMessageRequest, user_id: str = Depends(get_current_user)
) -> schemas.ChatResponse:
    return _call_service(services.send_message, user_id, session_id, request)


@app.post(
    "/sessions/{session_id}/advice",
    responses=_AUTHED_ERRORS,
    response_model=schemas.AdviceResponse,
)
def get_advice(session_id: str, user_id: str = Depends(get_current_user)) -> schemas.AdviceResponse:
    return _call_service(services.get_advice, user_id, session_id)


@app.post(
    "/sessions/{session_id}/approve",
    responses=_AUTHED_ERRORS,
    response_model=schemas.SessionActionResponse,
)
def approve(
    session_id: str, request: schemas.ApproveRequest, user_id: str = Depends(get_current_user)
) -> schemas.SessionActionResponse:
    return _call_service(services.approve, user_id, session_id, request)


@app.post(
    "/sessions/{session_id}/reject",
    responses=_AUTHED_ERRORS,
    response_model=schemas.SessionActionResponse,
)
def reject(
    session_id: str, request: schemas.RejectRequest, user_id: str = Depends(get_current_user)
) -> schemas.SessionActionResponse:
    return _call_service(services.reject, user_id, session_id, request)


@app.get(
    "/sessions",
    responses=_AUTHED_ERRORS,
    response_model=schemas.SessionListResponse,
)
def list_sessions(user_id: str = Depends(get_current_user)) -> schemas.SessionListResponse:
    return _call_service(services.list_sessions, user_id)


@app.get(
    "/sessions/{session_id}",
    responses=_AUTHED_ERRORS,
    response_model=schemas.SessionDetailResponse,
)
def get_session(session_id: str, user_id: str = Depends(get_current_user)) -> schemas.SessionDetailResponse:
    return _call_service(services.get_session, user_id, session_id)


@app.get(
    "/profile",
    responses=_AUTHED_ERRORS,
    response_model=schemas.ProfileResponse,
)
def get_profile(user_id: str = Depends(get_current_user)) -> schemas.ProfileResponse:
    return _call_service(services.get_profile, user_id)


@app.get(
    "/profile/history",
    responses=_AUTHED_ERRORS,
    response_model=schemas.HistoryResponse,
)
def get_history(
    period: Annotated[schemas.HistoryPeriod, Query()] = "all",
    user_id: str = Depends(get_current_user),
) -> schemas.HistoryResponse:
    return _call_service(services.get_history, user_id, period)


@app.delete(
    "/me",
    responses=_AUTHED_ERRORS,
    response_model=schemas.DeleteAccountResponse,
)
def delete_account(request: schemas.DeleteAccountRequest, user_id: str = Depends(get_current_user)) -> schemas.DeleteAccountResponse:
    return _call_service(services.delete_account, user_id, request)
