import sqlite3

from decision_mirror.storage.sqlite_store import SQLiteStore


def _create_old_schema(database):
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE users (
            user_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        );

        CREATE TABLE sessions (
            decision_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL UNIQUE,
            user_id TEXT NOT NULL,
            name TEXT,
            context_paragraph TEXT,
            decision_text TEXT NOT NULL,
            options_json TEXT,
            decision_date TEXT NOT NULL,
            approval_date TEXT,
            status TEXT NOT NULL CHECK (
                status IN ('pending', 'approved', 'rejected')
            ),
            advisor_top_choice_approved INTEGER,
            synthetic INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (user_id)
                REFERENCES users(user_id)
                ON DELETE CASCADE
        );

        INSERT INTO users (user_id, created_at)
        VALUES ('U001', '2026-12-01T10:00:00Z');

        INSERT INTO sessions (
            decision_id,
            session_id,
            user_id,
            decision_text,
            decision_date,
            approval_date,
            status,
            advisor_top_choice_approved,
            synthetic
        )
        VALUES (
            'D001',
            'S001',
            'U001',
            'Should I accept the internship?',
            '2026-11-20T10:00:00+00:00',
            '2026-11-21T10:00:00+00:00',
            'approved',
            1,
            0
        );
        """
    )
    connection.commit()
    connection.close()


def test_old_file_database_migrates_idempotently(tmp_path):
    database = str(tmp_path / "old_storage.db")
    _create_old_schema(database)

    first = SQLiteStore(database)
    first_session = first.get_session("U001", "D001")
    assert first_session is not None
    assert first_session.advisor_top_choice is True
    assert first_session.retry_flag is False
    first_columns = [
        column["name"]
        for column in first.connection.execute(
            "PRAGMA table_info(sessions)"
        ).fetchall()
    ]
    first.close()

    second = SQLiteStore(database)
    second_session = second.get_session("U001", "D001")
    assert second_session is not None
    assert second_session.advisor_top_choice is True
    assert second_session.retry_flag is False
    second_columns = [
        column["name"]
        for column in second.connection.execute(
            "PRAGMA table_info(sessions)"
        ).fetchall()
    ]
    assert second_columns == first_columns
    assert "advisor_top_choice_approved" not in second_columns
    second.close()


# --- the schema versions this file knows ---------------------------------------

import subprocess
import sys
from pathlib import Path

import pytest

from decision_mirror.storage.sqlite_store import (
    SCHEMA_VERSION,
    MigrationError,
    SchemaTooNewError,
)


ROOT = Path(__file__).resolve().parents[1]
PERSON_TEXT = "MY-PRIVATE-DECISION-TEXT"


def _middle_schema(database):
    """The shape after the first two rounds of ALTERs, before the last three."""
    connection = sqlite3.connect(database)
    connection.executescript(
        f"""
        CREATE TABLE users (
            user_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            password_hash TEXT
        );

        CREATE TABLE sessions (
            decision_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL UNIQUE,
            user_id TEXT NOT NULL,
            name TEXT,
            context_paragraph TEXT,
            decision_text TEXT NOT NULL,
            options_json TEXT,
            decision_date TEXT NOT NULL,
            approval_date TEXT,
            status TEXT NOT NULL CHECK (
                status IN ('pending', 'approved', 'rejected')
            ),
            advisor_top_choice INTEGER,
            retry_flag INTEGER NOT NULL DEFAULT 0,
            synthetic INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (user_id)
                REFERENCES users(user_id)
                ON DELETE CASCADE
        );

        CREATE TABLE chat_messages (
            message_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'system')),
            text TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (session_id)
                REFERENCES sessions(session_id)
                ON DELETE CASCADE,
            FOREIGN KEY (user_id)
                REFERENCES users(user_id)
                ON DELETE CASCADE
        );

        INSERT INTO users (user_id, created_at, password_hash)
        VALUES ('U002', '2026-12-02T10:00:00Z', 'hashed');

        INSERT INTO sessions (
            decision_id, session_id, user_id, decision_text, decision_date,
            status, advisor_top_choice, retry_flag, synthetic
        )
        VALUES (
            'D002', 'S002', 'U002', '{PERSON_TEXT}', '2026-11-22T10:00:00+00:00',
            'pending', 0, 0, 0
        );

        INSERT INTO chat_messages (
            message_id, session_id, user_id, role, text, created_at
        )
        VALUES ('m1', 'S002', 'U002', 'user', 'I am torn.', '2026-11-22T10:01:00Z');
        """
    )
    connection.commit()
    connection.close()


def _current_schema_without_a_version(database):
    """A file exactly as main wrote it: the current columns, no user_version."""
    store = SQLiteStore(database)
    store.close()
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA user_version = 0")
    connection.commit()
    connection.close()


def _rows(database, query):
    connection = sqlite3.connect(database)
    try:
        return connection.execute(query).fetchall()
    finally:
        connection.close()


def _schema_dump(database):
    connection = sqlite3.connect(database)
    try:
        return connection.execute(
            "SELECT type, name, sql FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall()
    finally:
        connection.close()


def test_the_oldest_shape_upgrades_and_keeps_every_row(tmp_path):
    database = str(tmp_path / "oldest.db")
    _create_old_schema(database)

    store = SQLiteStore(database)
    try:
        assert store.schema_version() == SCHEMA_VERSION
        session = store.get_session("U001", "D001")
        assert session is not None
        assert session.decision_text == "Should I accept the internship?"
        assert session.advisor_top_choice is True
        assert session.retry_flag is False
        columns = {
            column["name"]
            for column in store.connection.execute("PRAGMA table_info(users)")
        }
        assert {"password_hash", "email"} <= columns
        triggers = {
            row["name"]
            for row in store.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            )
        }
        assert {"observations_no_update", "observations_no_delete"} <= triggers
    finally:
        store.close()
    # The file it started as is kept next to it, once.
    assert Path(database + ".bak-v0").exists()


def test_the_middle_shape_upgrades_and_keeps_every_row(tmp_path):
    database = str(tmp_path / "middle.db")
    _middle_schema(database)

    store = SQLiteStore(database)
    try:
        assert store.schema_version() == SCHEMA_VERSION
        messages = store.list_chat_messages("U002", "S002")
        assert [message["text"] for message in messages] == ["I am torn."]
        session = store.get_session("U002", "D002")
        assert session is not None
        assert session.decision_text == PERSON_TEXT
        chat_columns = {
            column["name"]
            for column in store.connection.execute(
                "PRAGMA table_info(chat_messages)"
            )
        }
        assert {
            "prompt_version",
            "prompt_sha256",
            "model_version",
            "provider",
        } <= chat_columns
        session_columns = {
            column["name"]
            for column in store.connection.execute(
                "PRAGMA table_info(sessions)"
            )
        }
        assert {"chosen_option", "chosen_rank", "chosen_is_top"} <= session_columns
    finally:
        store.close()


def test_the_current_shape_only_gets_its_version_stamped(tmp_path):
    database = str(tmp_path / "current.db")
    _current_schema_without_a_version(database)
    before = _schema_dump(database)

    store = SQLiteStore(database)
    try:
        assert store.schema_version() == SCHEMA_VERSION
    finally:
        store.close()

    assert _schema_dump(database) == before
    assert Path(database + ".bak-v0").exists()


def test_reopening_a_current_database_changes_nothing(tmp_path):
    database = str(tmp_path / "stable.db")
    first = SQLiteStore(database)
    first.close()
    bytes_after_first_open = Path(database).read_bytes()
    schema_after_first_open = _schema_dump(database)

    second = SQLiteStore(database)
    try:
        assert second.schema_version() == SCHEMA_VERSION
    finally:
        second.close()

    assert _schema_dump(database) == schema_after_first_open
    assert Path(database).read_bytes() == bytes_after_first_open


def test_a_database_from_a_newer_build_is_refused_and_left_alone(tmp_path):
    database = str(tmp_path / "newer.db")
    store = SQLiteStore(database)
    store.close()
    connection = sqlite3.connect(database)
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    connection.commit()
    connection.close()
    before = Path(database).read_bytes()

    with pytest.raises(SchemaTooNewError) as caught:
        SQLiteStore(database)

    assert "newer version" in str(caught.value)
    assert Path(database).read_bytes() == before
    assert not Path(database + f".bak-v{SCHEMA_VERSION + 1}").exists()


def test_a_failing_migration_leaves_the_file_at_its_old_version(tmp_path):
    database = str(tmp_path / "duplicate_emails.db")
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE users (
            user_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            password_hash TEXT,
            email TEXT
        );

        INSERT INTO users (user_id, created_at, email)
        VALUES ('U900', '2026-12-03T10:00:00Z', 'Same@Example.com');

        INSERT INTO users (user_id, created_at, email)
        VALUES ('U901', '2026-12-03T11:00:00Z', 'same@example.com');
        """
    )
    connection.commit()
    connection.close()
    before = Path(database).read_bytes()

    with pytest.raises(MigrationError) as caught:
        SQLiteStore(database)

    message = str(caught.value)
    assert "same@example.com" in message
    assert "U900" in message or "rowid" in message
    assert Path(database).read_bytes() == before
    connection = sqlite3.connect(database)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM users").fetchone()[0] == 2
    finally:
        connection.close()


def test_an_existing_backup_is_never_overwritten(tmp_path):
    database = str(tmp_path / "backed_up.db")
    _middle_schema(database)
    backup = Path(database + ".bak-v0")
    backup.write_bytes(b"an older copy")

    store = SQLiteStore(database)
    store.close()

    assert backup.read_bytes() == b"an older copy"


def test_db_info_reads_without_writing(tmp_path):
    database = str(tmp_path / "inspect.db")
    _middle_schema(database)
    before = Path(database).read_bytes()

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "db_info.py"), database],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert Path(database).read_bytes() == before
    assert "schema version in the file: 0" in result.stdout
    assert f"schema version this build knows: {SCHEMA_VERSION}" in result.stdout
    assert "sessions: 1 rows" in result.stdout
    assert "shape: ISO 8601, UTC marked +00:00 -> 1" in result.stdout
    # Nothing the person wrote is printed, only names, shapes and counts.
    assert PERSON_TEXT not in result.stdout
    assert "I am torn." not in result.stdout
