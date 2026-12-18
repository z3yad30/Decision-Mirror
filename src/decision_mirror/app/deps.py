"""Shared API dependencies for authenticated request scoping."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from decision_mirror.app.auth import get_store
from decision_mirror.common.config import Settings

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    """Return the user for a live bearer token or reject the request."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    settings = Settings()
    user_id = get_store().get_auth_session_user(
        credentials.credentials,
        datetime.now(timezone.utc).isoformat(),
        idle_seconds=settings.auth_token_hours * 3600,
        cap_seconds=settings.auth_token_max_hours * 3600,
    )
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user_id
