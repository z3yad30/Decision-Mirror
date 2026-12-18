from __future__ import annotations

import hashlib
import logging
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials

from decision_mirror.app import services
from decision_mirror.app.api import app
from decision_mirror.app import auth
from decision_mirror.app.auth import (
    authenticate,
    clear_store_cache,
    get_store,
    register_user,
)
from decision_mirror.app.deps import get_current_user


def _database_bytes(connection: sqlite3.Connection) -> bytes:
    """Read the database contents on Python 3.10 and 3.11+."""
    serialize = getattr(connection, "serialize", None)
    if serialize is not None:
        return bytes(serialize())
    with tempfile.TemporaryDirectory() as directory:
        copy_path = Path(directory) / "database-copy.sqlite3"
        target = sqlite3.connect(copy_path)
        try:
            connection.backup(target)
        finally:
            target.close()
        return copy_path.read_bytes()


def _parse_stored_utc(text: str) -> datetime:
    """Parse a UTC timestamp as the store writes it, which ends in "Z".

    Python 3.10's datetime.fromisoformat rejects the trailing "Z"; 3.11+ accepts it.
    """
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


@pytest.fixture(autouse=True)
def auth_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "auth.sqlite3"))
    clear_store_cache()
    yield
    store = get_store()
    store.close()
    clear_store_cache()


def test_registration_login_hash_passwords_and_persist_only_token_hashes(caplog):
    caplog.set_level(logging.DEBUG)
    password = "correct-horse-battery"
    email = "User@Example.com"
    created = register_user(email, password, True)
    store = get_store()

    assert store.user_exists(created.user_id)
    assert store.get_password_hash(created.user_id) != password
    assert store.get_auth_session_user(
        created.access_token, datetime.now(timezone.utc).isoformat()
    ) == created.user_id

    user_row = store.connection.execute(
        "SELECT email, password_hash FROM users WHERE user_id = ?",
        (created.user_id,),
    ).fetchone()
    assert user_row["email"] == email.casefold()
    assert user_row["password_hash"] != password
    assert password.encode() not in _database_bytes(store.connection)
    token_hash = hashlib.sha256(created.access_token.encode("utf-8")).hexdigest()
    session_row = store.connection.execute(
        "SELECT token_hash, expires_at FROM auth_sessions WHERE token_hash = ?",
        (token_hash,),
    ).fetchone()
    assert session_row is not None
    assert created.access_token not in session_row["token_hash"]
    assert created.access_token.encode() not in _database_bytes(store.connection)
    # A sign-in now ends after three hours without a request.
    assert timedelta(hours=2, minutes=59) < (
        _parse_stored_utc(session_row["expires_at"])
        - datetime.now(timezone.utc)
    ) < timedelta(hours=3, minutes=1)

    logged_in = services.login("USER@example.com", password)
    assert logged_in.user_id == created.user_id
    assert logged_in.access_token != created.access_token
    assert store.get_auth_session_user(
        logged_in.access_token, datetime.now(timezone.utc).isoformat()
    ) == created.user_id
    assert password not in caplog.text

    with pytest.raises(PermissionError, match="Invalid email or password"):
        authenticate("user@example.com", "incorrect-password")
    with pytest.raises(PermissionError, match="Invalid email or password"):
        authenticate("missing@example.com", password)


def test_registration_requires_privacy_acceptance_and_rejects_normalized_duplicates():
    with pytest.raises(ValueError, match="Privacy notice must be accepted"):
        register_user("user@example.com", "correct-password", False)
    register_user("User@example.com", "correct-password", True)
    with pytest.raises(ValueError, match="could not be created"):
        register_user(" user@EXAMPLE.com ", "another-password", True)


def test_authentication_uses_a_connection_owned_by_its_worker_thread():
    created = register_user("threaded@example.com", "correct-password", True)

    def authenticate_from_worker():
        try:
            logged_in = authenticate("threaded@example.com", "correct-password")
            assert logged_in.user_id == created.user_id
            credentials = HTTPAuthorizationCredentials(
                scheme="Bearer", credentials=logged_in.access_token
            )
            assert get_current_user(credentials) == created.user_id
        finally:
            get_store().close()

    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(authenticate_from_worker).result()


def test_concurrent_duplicate_registration_returns_conflict(monkeypatch):
    store = get_store()

    def simulate_unique_constraint_race(*_args):
        raise ValueError("Account could not be created")

    monkeypatch.setattr(store, "create_account", simulate_unique_constraint_race)
    with pytest.raises(ValueError, match="could not be created"):
        register_user("user@example.com", "correct-password", True)


def test_current_user_rejects_missing_invalid_expired_and_deleted_tokens(monkeypatch):
    with pytest.raises(HTTPException) as missing:
        get_current_user(None)
    assert missing.value.status_code == 401
    assert missing.value.headers["WWW-Authenticate"] == "Bearer"

    created = register_user("user@example.com", "correct-password", True)
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer", credentials=created.access_token
    )
    assert get_current_user(credentials) == created.user_id

    for token in ("not-a-valid-token", "expired-token", "another-session-token"):
        bad_credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
        with pytest.raises(HTTPException) as invalid:
            get_current_user(bad_credentials)
        assert invalid.value.status_code == 401

    store = get_store()
    token_hash = hashlib.sha256(created.access_token.encode("utf-8")).hexdigest()
    store.connection.execute(
        "UPDATE auth_sessions SET expires_at = ? WHERE token_hash = ?",
        ("2000-01-01T00:00:00Z", token_hash),
    )
    store.connection.commit()
    with pytest.raises(HTTPException) as expired:
        get_current_user(credentials)
    assert expired.value.status_code == 401

    new_session = services.login("user@example.com", "correct-password")
    new_credentials = HTTPAuthorizationCredentials(
        scheme="Bearer", credentials=new_session.access_token
    )
    assert get_current_user(new_credentials) == created.user_id
    store.delete_user(created.user_id)
    assert store.get_auth_session_user(
        new_session.access_token, datetime.now(timezone.utc).isoformat()
    ) is None
    with pytest.raises(HTTPException) as deleted:
        get_current_user(new_credentials)
    assert deleted.value.status_code == 401


def _depends_on_current_user(dependant) -> bool:
    return any(
        dependency.call is get_current_user
        or _depends_on_current_user(dependency)
        for dependency in dependant.dependencies
    )


def test_only_registration_and_login_routes_are_public():
    public_routes = {("/auth/register", "POST"), ("/auth/login", "POST")}
    application_routes = [route for route in app.routes if isinstance(route, APIRoute)]
    observed_public_routes = set()

    for route in application_routes:
        for method in route.methods - {"HEAD", "OPTIONS"}:
            route_key = (route.path, method)
            if route_key in public_routes:
                observed_public_routes.add(route_key)
                assert not _depends_on_current_user(route.dependant), route_key
            else:
                assert _depends_on_current_user(route.dependant), route_key

    assert observed_public_routes == public_routes


def test_default_database_lives_in_the_data_folder():
    default = auth.DEFAULT_DATABASE_PATH

    assert default.name == "decision_mirror.sqlite3"
    assert default.parent.name == "database"
    assert default.parent.parent.name == "data"


def test_store_creates_a_missing_database_folder(tmp_path):
    from decision_mirror.storage.sqlite_store import SQLiteStore

    target = tmp_path / "nested" / "folder" / "local.sqlite3"
    store = SQLiteStore(str(target))
    try:
        assert target.exists()
    finally:
        store.close()


def test_store_uses_the_default_when_the_variable_is_unset(monkeypatch, tmp_path):
    target = tmp_path / "from-default" / "db.sqlite3"
    monkeypatch.setattr(auth, "DEFAULT_DATABASE_PATH", target)
    monkeypatch.delenv("DM_DATABASE_PATH", raising=False)
    clear_store_cache()

    try:
        store = get_store()
        assert target.exists()
    finally:
        clear_store_cache()


def test_store_prefers_the_variable_over_the_default(monkeypatch, tmp_path):
    target = tmp_path / "from-env" / "db.sqlite3"
    monkeypatch.setattr(auth, "DEFAULT_DATABASE_PATH", tmp_path / "unused.sqlite3")
    monkeypatch.setenv("DM_DATABASE_PATH", str(target))
    clear_store_cache()

    try:
        store = get_store()
        assert target.exists()
        assert not (tmp_path / "unused.sqlite3").exists()
    finally:
        clear_store_cache()
