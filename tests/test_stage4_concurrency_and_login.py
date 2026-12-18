"""Two processes, one source of truth, and a sign-in that ends."""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta, timezone

import pytest

from decision_mirror.app import auth as auth_module
from decision_mirror.app.auth import RateLimitedError, authenticate, register_user
from decision_mirror.common.config import Settings
from decision_mirror.common.models import TRAIT_NAMES, TraitId
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.retrieval.embedder import FakeEmbedder
from decision_mirror.sessions.approval import ApprovalPipeline
from decision_mirror.storage.sqlite_store import SQLiteStore
from decision_mirror.storage.timeutil import canonical_timestamp

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
DECISION_TEXT = "I compared the offer with my current role and chose the new one."


def _session(store, decision_id="D001", session_id="S001", user="U001"):
    store.create_session(
        user_id=user,
        decision_id=decision_id,
        session_id=session_id,
        decision_text=DECISION_TEXT,
        decision_date="2026-11-20T10:00:00Z",
        approval_date=None,
        status="pending",
        retry_flag=False,
        synthetic=False,
        context_paragraph=DECISION_TEXT,
    )


def _pipeline(store, clock=lambda: NOW):
    return ApprovalPipeline(
        store=store,
        client=MockClient(),
        prompt="Test extraction prompt.",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
        embedder=FakeEmbedder(dim=8),
        settings=Settings(),
        clock=clock,
    )


# --- F7: two processes approving at once ---------------------------------------


def test_only_one_of_two_processes_wins_the_approval(tmp_path):
    path = str(tmp_path / "race.db")
    first = SQLiteStore(path)
    first.create_user("U001", "2026-12-01T10:00:00Z")
    _session(first)
    second = SQLiteStore(path)

    try:
        # The loser of the compare-and-set is told it did not win, and the row
        # is still approved exactly once.
        assert (
            first.approve_session_if_pending(
                "U001", "D001", canonical_timestamp(NOW)
            )
            is True
        )
        assert (
            second.approve_session_if_pending(
                "U001", "D001", canonical_timestamp(NOW)
            )
            is False
        )
        session = second.get_session("U001", "D001")
        assert session.status.value == "approved"
    finally:
        first.close()
        second.close()


def test_an_extraction_stored_by_another_process_is_not_stored_twice(tmp_path):
    path = str(tmp_path / "extraction_race.db")
    first = SQLiteStore(path)
    first.create_user("U001", "2026-12-01T10:00:00Z")
    _session(first)
    second = SQLiteStore(path)
    try:
        pipeline = _pipeline(second)
        pipeline.approve("U001", "D001")
        stored = first.connection.execute(
            "SELECT count(*) FROM extraction_results"
        ).fetchone()[0]
        assert stored == 1

        # The same extraction arriving again is refused by the primary key, and
        # the pipeline treats that as "someone else stored it".
        from decision_mirror.common.models import (
            ExtractionResult,
            ExtractionTrait,
            ExtractionValidation,
        )

        result = ExtractionResult(
            decision_id="D001",
            extraction_status="success",
            traits=[
                ExtractionTrait(
                    trait_id=TraitId.T01,
                    trait_name=TRAIT_NAMES[TraitId.T01],
                    score=0.5,
                    confidence=0.4,
                    evidence=[DECISION_TEXT],
                    context_notes="A note.",
                )
            ]
            + [
                ExtractionTrait(
                    trait_id=trait_id,
                    trait_name=TRAIT_NAMES[trait_id],
                    score=None,
                    confidence=0.0,
                    evidence=[],
                    context_notes="Nothing.",
                )
                for trait_id in (
                    TraitId.T02,
                    TraitId.T03,
                    TraitId.T04,
                    TraitId.T05,
                    TraitId.T06,
                )
            ],
            prompt_version="2.0",
            prompt_sha256="b" * 64,
            model_version="test-model",
            error=None,
            validation=ExtractionValidation(
                schema_valid=True, semantic_valid=True, warnings=[]
            ),
        )
        with pytest.raises(sqlite3.IntegrityError):
            first.save_extraction_result("U001", "D001", result)
        # Nothing half-written was left behind.
        assert (
            first.connection.execute(
                "SELECT count(*) FROM observations"
            ).fetchone()[0]
            == second.connection.execute(
                "SELECT count(*) FROM observations"
            ).fetchone()[0]
        )
    finally:
        first.close()
        second.close()


# --- F8: the reminder rule has one owner --------------------------------------


def test_the_server_sends_the_reminder_rule_with_the_session(tmp_path, monkeypatch):
    from decision_mirror.app import services
    from decision_mirror.app.schemas import OpenSessionRequest

    store = SQLiteStore(str(tmp_path / "reminder.db"))
    store.create_user("U001", "2026-12-01T10:00:00Z")
    monkeypatch.setattr(services, "_service_store", lambda: store, raising=False)
    try:
        response = services.open_session(
            "U001",
            OpenSessionRequest(
                context_paragraph=DECISION_TEXT,
                options=["Take it", "Leave it"],
            ),
        )
        assert response.reminder_days == Settings().reminder_days
        assert response.reminder_due is False
    finally:
        store.close()


# --- F9: repeated failures are limited ----------------------------------------


def test_the_sixth_failed_sign_in_is_limited(tmp_path, monkeypatch):
    path = str(tmp_path / "throttle.db")
    monkeypatch.setenv("DM_DATABASE_PATH", path)
    auth_module.clear_store_cache()
    store = SQLiteStore(path)
    store.create_user("U001", "2026-12-01T10:00:00Z")
    store.set_password_hash("U001", auth_module._passwords.hash("right-password"))
    store.create_account("U002", "person@example.com", "hash", "2026-12-01T10:00:00Z")
    store.set_password_hash(
        "U002", auth_module._passwords.hash("right-password")
    )

    from decision_mirror.app.auth import clear_store_cache

    clear_store_cache()
    try:
        for attempt in range(5):
            with pytest.raises(PermissionError):
                authenticate("person@example.com", "wrong-password")
        with pytest.raises(RateLimitedError):
            authenticate("person@example.com", "right-password")
        # Another address is not affected by this one's failures.
        with pytest.raises(PermissionError):
            authenticate("nobody@example.com", "wrong-password")
    finally:
        store.close()


def test_an_unknown_address_is_answered_exactly_like_a_wrong_password(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "unknown.db"))
    auth_module.clear_store_cache()
    store = SQLiteStore(str(tmp_path / "unknown.db"))
    store.create_account("U001", "person@example.com", "hash", "2026-12-01T10:00:00Z")
    store.set_password_hash("U001", auth_module._passwords.hash("right-password"))
    auth_module.clear_store_cache()
    try:
        with pytest.raises(PermissionError) as known:
            authenticate("person@example.com", "wrong-password")
        with pytest.raises(PermissionError) as unknown:
            authenticate("nobody@example.com", "wrong-password")
        assert str(known.value) == str(unknown.value)
        # Both attempts were counted, so the limit cannot tell them apart either.
        counted = store.connection.execute(
            "SELECT count(*) FROM login_attempts"
        ).fetchone()[0]
        assert counted == 2
    finally:
        store.close()


# --- F14: a sign-in ends ------------------------------------------------------


def test_a_token_ends_after_three_idle_hours_and_never_outlives_nine(tmp_path):
    store = SQLiteStore(str(tmp_path / "tokens.db"))
    store.create_user("U001", "2026-12-01T10:00:00Z")
    issued = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)
    store.save_auth_session(
        "token",
        "U001",
        (issued + timedelta(hours=3)).isoformat(),
        issued.isoformat(),
    )
    idle = 3 * 3600
    cap = 9 * 3600
    try:
        def at(hours, minutes=0):
            return (issued + timedelta(hours=hours, minutes=minutes)).isoformat()

        # Untouched: valid just before three hours, refused just after.
        assert store.get_auth_session_user("token", at(2, 59), idle, cap) == "U001"
        store.save_auth_session(
            "token1",
            "U001",
            (issued + timedelta(hours=3)).isoformat(),
            issued.isoformat(),
        )
        assert store.get_auth_session_user("token1", at(3, 1), idle, cap) is None

        # Renewal moves the expiry, but never past the cap.
        store.save_auth_session(
            "token2",
            "U001",
            (issued + timedelta(hours=3)).isoformat(),
            issued.isoformat(),
        )
        # A person who acts every three hours stays signed in until the cap.
        assert store.get_auth_session_user("token2", at(1), idle, cap) == "U001"
        assert store.get_auth_session_user("token2", at(3, 59), idle, cap) == "U001"
        assert store.get_auth_session_user("token2", at(6, 58), idle, cap) == "U001"
        assert store.get_auth_session_user("token2", at(8, 59), idle, cap) == "U001"
        row = store.connection.execute(
            "SELECT expires_at FROM auth_sessions WHERE token_hash = ?",
            (store._auth_token_hash("token2"),),
        ).fetchone()
        capped = issued + timedelta(hours=9)
        assert row["expires_at"] <= canonical_timestamp(capped)
        # Nine hours after the login the token is refused, whatever its expiry.
        assert store.get_auth_session_user("token2", at(9, 1), idle, cap) is None
    finally:
        store.close()


def test_an_expired_token_is_never_revived(tmp_path):
    store = SQLiteStore(str(tmp_path / "expired.db"))
    store.create_user("U001", "2026-12-01T10:00:00Z")
    issued = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)
    store.save_auth_session(
        "token",
        "U001",
        (issued + timedelta(hours=3)).isoformat(),
        issued.isoformat(),
    )
    try:
        later = (issued + timedelta(hours=5)).isoformat()
        assert store.get_auth_session_user("token", later, 3 * 3600, 9 * 3600) is None
        row = store.connection.execute(
            "SELECT expires_at FROM auth_sessions WHERE token_hash = ?",
            (store._auth_token_hash("token"),),
        ).fetchone()
        assert row["expires_at"] == canonical_timestamp(issued + timedelta(hours=3))
    finally:
        store.close()


def test_expired_tokens_are_purged_on_a_new_login(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "purge.db"))
    auth_module.clear_store_cache()
    store = SQLiteStore(str(tmp_path / "purge.db"))
    store.create_account(
        "U001", "person@example.com", "hash", "2026-12-01T10:00:00Z"
    )
    store.set_password_hash("U001", auth_module._passwords.hash("right-password"))
    store.save_auth_session(
        "stale",
        "U001",
        (NOW - timedelta(days=1)).isoformat(),
        (NOW - timedelta(days=2)).isoformat(),
    )
    auth_module.clear_store_cache()
    try:
        authenticate("person@example.com", "right-password")
        stale = store.connection.execute(
            "SELECT count(*) FROM auth_sessions WHERE token_hash = ?",
            (store._auth_token_hash("stale"),),
        ).fetchone()[0]
        assert stale == 0
    finally:
        store.close()


def test_the_migration_caps_a_token_written_before_the_rule(tmp_path):
    path = str(tmp_path / "old_token.db")
    store = SQLiteStore(path)
    store.create_user("U001", "2026-12-01T10:00:00Z")
    store.close()

    connection = sqlite3.connect(path)
    connection.execute(
        "INSERT INTO auth_sessions(token_hash, user_id, expires_at, issued_at) "
        "VALUES ('h', 'U001', '2027-12-01T10:00:00.000000Z', NULL)"
    )
    connection.execute("PRAGMA user_version = 8")
    connection.commit()
    connection.close()

    reopened = SQLiteStore(path)
    try:
        row = reopened.connection.execute(
            "SELECT issued_at FROM auth_sessions WHERE token_hash = 'h'"
        ).fetchone()
        assert row["issued_at"] is not None
        # The real login time is unknown, so the row is not guessed backwards.
        assert reopened.get_auth_session_user(
            "h",
            (datetime.now(timezone.utc) + timedelta(hours=10)).isoformat(),
            3 * 3600,
            9 * 3600,
        ) is None
    finally:
        reopened.close()
