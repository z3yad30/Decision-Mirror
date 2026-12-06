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
