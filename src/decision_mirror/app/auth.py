"""Password authentication and persisted bearer-token sessions."""
from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from threading import Thread, current_thread
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from dotenv import load_dotenv

from decision_mirror.app import context as service_context
from decision_mirror.app.schemas import AuthResponse
from decision_mirror.storage.sqlite_store import SQLiteStore

_passwords = PasswordHasher()
_TOKEN_LIFETIME = timedelta(days=365)

# The database belongs with the project's other data, not in the repository
# root: data/database/ is ignored by git, so a local database never shows up as
# an untracked file. DM_DATABASE_PATH still overrides it.
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATABASE_PATH = _PROJECT_ROOT / "data" / "database" / "decision_mirror.sqlite3"


@lru_cache(maxsize=32)
def _get_store_for_thread(thread: Thread, database: str) -> SQLiteStore:
    return SQLiteStore(database)


def get_store() -> SQLiteStore:
    """This request's connection when it has one, else the thread's."""
    request_store = service_context.value("store")
    if request_store is not None:
        return request_store
    load_dotenv()
    database = os.environ.get("DM_DATABASE_PATH") or str(DEFAULT_DATABASE_PATH)
    return _get_store_for_thread(current_thread(), database)


def open_store() -> SQLiteStore:
    """A new connection to this process's database, for one request.

    Each request gets its own connection so two requests can work at the same
    time without sharing a cursor or a transaction. WAL and the busy timeout in
    SQLiteStore let them read and write together.
    """
    load_dotenv()
    database = os.environ.get("DM_DATABASE_PATH") or str(DEFAULT_DATABASE_PATH)
    return SQLiteStore(database)


def clear_store_cache() -> None:
    """Clear cached connections, primarily for tests that change the DB path."""
    _get_store_for_thread.cache_clear()


def _new_session(store: SQLiteStore, user_id: str) -> AuthResponse:
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + _TOKEN_LIFETIME
    store.save_auth_session(token, user_id, expires_at.isoformat())
    return AuthResponse(user_id=user_id, access_token=token)


def register_user(
    email: str, password: str, accepted_privacy_notice: bool
) -> AuthResponse:
    if not accepted_privacy_notice:
        raise ValueError("Privacy notice must be accepted")
    normalized_email = email.strip().casefold()
    if not normalized_email:
        raise ValueError("Email is required")

    store = get_store()
    user_id = str(uuid4())
    password_hash = _passwords.hash(password)
    store.create_account(
        user_id,
        normalized_email,
        password_hash,
        datetime.now(timezone.utc).isoformat(),
    )
    store.set_password_hash(user_id, password_hash)
    return _new_session(store, user_id)


def authenticate(email: str, password: str) -> AuthResponse:
    store = get_store()
    account = store.get_account_by_email(email)
    if account is None:
        raise PermissionError("Invalid email or password")
    password_hash = store.get_password_hash(account["user_id"])
    if not password_hash:
        raise PermissionError("Invalid email or password")

    try:
        valid = _passwords.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        valid = False
    if not valid:
        raise PermissionError("Invalid email or password")

    if _passwords.check_needs_rehash(password_hash):
        store.set_password_hash(account["user_id"], _passwords.hash(password))
    return _new_session(store, account["user_id"])
