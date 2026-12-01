import json
import sqlite3
from typing import Any

from .interfaces import (
    ChatMessageRepository,
    ExtractionResultRepository,
    ObservationRepository,
    SessionRepository,
    UserRepository,
)


class SQLiteStore(
    UserRepository,
    SessionRepository,
    ChatMessageRepository,
    ObservationRepository,
    ExtractionResultRepository,
):
    """SQLite implementation of the Decision Mirror storage layer."""

    def __init__(self, database: str = ":memory:") -> None:
        self.connection = sqlite3.connect(database)
        self.connection.row_factory = sqlite3.Row

        self.connection.execute("PRAGMA foreign_keys = ON")

        self._account_deletion = False
        self.connection.create_function(
            "account_deletion_in_progress",
            0,
            lambda: int(self._account_deletion),
        )

        self._create_schema()

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def _create_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                context_paragraph TEXT NOT NULL,
                decision_text TEXT NOT NULL,
                options TEXT NOT NULL,
                status TEXT NOT NULL
                    CHECK (status IN ('pending', 'approved', 'rejected')),
                decision_date TEXT NOT NULL,
                approval_date TEXT,
                FOREIGN KEY (user_id)
                    REFERENCES users(user_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS chat_messages (
                message_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL
                    CHECK (role IN ('user', 'system')),
                text TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id)
                    REFERENCES users(user_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (session_id)
                    REFERENCES sessions(session_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS extraction_results (
                extraction_result_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL UNIQUE,
                decision_id TEXT NOT NULL,
                extraction_status TEXT NOT NULL,
                traits TEXT NOT NULL,
                model_version TEXT NOT NULL,
                prompt_version TEXT NOT NULL,
                prompt_sha256 TEXT NOT NULL,
                error TEXT,
                validation TEXT,
                FOREIGN KEY (user_id)
                    REFERENCES users(user_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (session_id)
                    REFERENCES sessions(session_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS observations (
                observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                trait_id TEXT NOT NULL,
                score REAL,
                confidence REAL NOT NULL,
                evidence TEXT NOT NULL,
                situational_factor TEXT,
                context_notes TEXT,
                source TEXT NOT NULL
                    CHECK (source IN ('quiz', 'decision')),
                FOREIGN KEY (user_id)
                    REFERENCES users(user_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (session_id)
                    REFERENCES sessions(session_id)
                    ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_sessions_user
                ON sessions(user_id);

            CREATE INDEX IF NOT EXISTS idx_messages_user_session
                ON chat_messages(user_id, session_id);

            CREATE INDEX IF NOT EXISTS idx_observations_user
                ON observations(user_id);

            CREATE INDEX IF NOT EXISTS idx_observations_session
                ON observations(session_id);

            CREATE INDEX IF NOT EXISTS idx_extraction_user_session
                ON extraction_results(user_id, session_id);

            CREATE TRIGGER IF NOT EXISTS observations_no_update
            BEFORE UPDATE ON observations
            WHEN account_deletion_in_progress() = 0
            BEGIN
                SELECT RAISE(ABORT, 'observations are append-only');
            END;

            CREATE TRIGGER IF NOT EXISTS observations_no_delete
            BEFORE DELETE ON observations
            WHEN account_deletion_in_progress() = 0
            BEGIN
                SELECT RAISE(ABORT, 'observations are append-only');
            END;
            """
        )

        self.connection.commit()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _require_user(self, user_id: str) -> None:
        row = self.connection.execute(
            """
            SELECT user_id
            FROM users
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()

        if row is None:
            raise ValueError(f"Unknown user: {user_id}")

    def _require_session(
        self,
        user_id: str,
        session_id: str,
    ) -> sqlite3.Row:
        row = self.connection.execute(
            """
            SELECT *
            FROM sessions
            WHERE user_id = ?
              AND session_id = ?
            """,
            (user_id, session_id),
        ).fetchone()

        if row is None:
            raise ValueError(
                f"Session {session_id!r} does not belong to user {user_id!r}"
            )

        return row

    @staticmethod
    def _decode_row(row: sqlite3.Row) -> dict[str, Any]:
        return dict(row)

    # ------------------------------------------------------------------
    # UserRepository
    # ------------------------------------------------------------------

    def create_user(
        self,
        user_id: str,
        created_at: str,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO users (user_id, created_at)
            VALUES (?, ?)
            """,
            (user_id, created_at),
        )
        self.connection.commit()

    def get_user(
        self,
        user_id: str,
    ) -> dict[str, Any] | None:
        row = self.connection.execute(
            """
            SELECT user_id, created_at
            FROM users
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()

        return self._decode_row(row) if row else None

    def delete_user(
        self,
        user_id: str,
    ) -> None:
        self._require_user(user_id)

        self._account_deletion = True

        try:
            self.connection.execute(
                """
                DELETE FROM users
                WHERE user_id = ?
                """,
                (user_id,),
            )
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise
        finally:
            self._account_deletion = False

    # ------------------------------------------------------------------
    # SessionRepository
    # ------------------------------------------------------------------

    def create_session(
        self,
        user_id: str,
        session_id: str,
        name: str,
        context_paragraph: str,
        decision_text: str,
        options: list[str],
        status: str,
        decision_date: str,
        approval_date: str | None = None,
    ) -> None:
        self._require_user(user_id)

        if status not in {"pending", "approved", "rejected"}:
            raise ValueError(f"Invalid session status: {status}")

        if status == "pending" and approval_date is not None:
            raise ValueError("Pending sessions cannot have an approval date")

        if status == "approved" and approval_date is None:
            raise ValueError("Approved sessions require an approval date")

        if status == "rejected" and approval_date is None:
            raise ValueError("Rejected sessions require an approval date")

        self.connection.execute(
            """
            INSERT INTO sessions (
                session_id,
                user_id,
                name,
                context_paragraph,
                decision_text,
                options,
                status,
                decision_date,
                approval_date
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                user_id,
                name,
                context_paragraph,
                decision_text,
                json.dumps(options),
                status,
                decision_date,
                approval_date,
            ),
        )

        self.connection.commit()

    def get_session(
        self,
        user_id: str,
        session_id: str,
    ) -> dict[str, Any] | None:
        row = self.connection.execute(
            """
            SELECT *
            FROM sessions
            WHERE user_id = ?
              AND session_id = ?
            """,
            (user_id, session_id),
        ).fetchone()

        if row is None:
            return None

        result = self._decode_row(row)
        result["options"] = json.loads(result["options"])
        return result

    def list_sessions(
        self,
        user_id: str,
    ) -> list[dict[str, Any]]:
        self._require_user(user_id)

        rows = self.connection.execute(
            """
            SELECT *
            FROM sessions
            WHERE user_id = ?
            ORDER BY decision_date, session_id
            """,
            (user_id,),
        ).fetchall()

        results = []

        for row in rows:
            item = self._decode_row(row)
            item["options"] = json.loads(item["options"])
            results.append(item)

        return results

    def update_session_status(
        self,
        user_id: str,
        session_id: str,
        status: str,
        approval_date: str | None = None,
    ) -> None:
        session = self._require_session(user_id, session_id)

        if status not in {"pending", "approved", "rejected"}:
            raise ValueError(f"Invalid session status: {status}")

        if status == "approved" and approval_date is None:
            raise ValueError("Approved sessions require an approval date")

        if status == "pending":
            approval_date = None

        self.connection.execute(
            """
            UPDATE sessions
            SET status = ?,
                approval_date = ?
            WHERE user_id = ?
              AND session_id = ?
            """,
            (
                status,
                approval_date,
                user_id,
                session_id,
            ),
        )

        self.connection.commit()

        # Explicitly preserve decision_date.
        assert session["decision_date"] == (
            self.connection.execute(
                """
                SELECT decision_date
                FROM sessions
                WHERE user_id = ?
                  AND session_id = ?
                """,
                (user_id, session_id),
            ).fetchone()["decision_date"]
        )

    # ------------------------------------------------------------------
    # ChatMessageRepository
    # ------------------------------------------------------------------

    def append_message(
        self,
        user_id: str,
        session_id: str,
        role: str,
        text: str,
        created_at: str,
    ) -> None:
        self._require_session(user_id, session_id)

        if role not in {"user", "system"}:
            raise ValueError(f"Invalid message role: {role}")

        self.connection.execute(
            """
            INSERT INTO chat_messages (
                user_id,
                session_id,
                role,
                text,
                created_at
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                user_id,
                session_id,
                role,
                text,
                created_at,
            ),
        )

        self.connection.commit()

    def list_messages(
        self,
        user_id: str,
        session_id: str,
    ) -> list[dict[str, Any]]:
        self._require_session(user_id, session_id)

        rows = self.connection.execute(
            """
            SELECT message_id, user_id, session_id, role, text, created_at
            FROM chat_messages
            WHERE user_id = ?
              AND session_id = ?
            ORDER BY message_id
            """,
            (user_id, session_id),
        ).fetchall()

        return [self._decode_row(row) for row in rows]

    # ------------------------------------------------------------------
    # ObservationRepository
    # ------------------------------------------------------------------

    def append_observation(
        self,
        user_id: str,
        session_id: str,
        trait_id: str,
        score: float | None,
        confidence: float,
        evidence: list[str],
        situational_factor: dict[str, Any] | None,
        context_notes: str | None,
        source: str,
    ) -> None:
        session = self._require_session(user_id, session_id)

        if session["status"] != "approved":
            raise ValueError(
                "Observations can only be stored for approved sessions"
            )

        if source not in {"quiz", "decision"}:
            raise ValueError(f"Invalid observation source: {source}")

        if not 0.0 <= confidence <= 1.0:
            raise ValueError("Confidence must be between 0 and 1")

        if score is not None and not 0.0 <= score <= 1.0:
            raise ValueError("Score must be between 0 and 1")

        self.connection.execute(
            """
            INSERT INTO observations (
                user_id,
                session_id,
                trait_id,
                score,
                confidence,
                evidence,
                situational_factor,
                context_notes,
                source
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                session_id,
                trait_id,
                score,
                confidence,
                json.dumps(evidence),
                (
                    json.dumps(situational_factor)
                    if situational_factor is not None
                    else None
                ),
                context_notes,
                source,
            ),
        )

        self.connection.commit()

    def list_observations(
        self,
        user_id: str,
        session_id: str | None = None,
    ) -> list[dict[str, Any]]:
        self._require_user(user_id)

        if session_id is not None:
            self._require_session(user_id, session_id)

        if session_id is None:
            rows = self.connection.execute(
                """
                SELECT *
                FROM observations
                WHERE user_id = ?
                ORDER BY observation_id
                """,
                (user_id,),
            ).fetchall()
        else:
            rows = self.connection.execute(
                """
                SELECT *
                FROM observations
                WHERE user_id = ?
                  AND session_id = ?
                ORDER BY observation_id
                """,
                (user_id, session_id),
            ).fetchall()

        results = []

        for row in rows:
            item = self._decode_row(row)
            item["evidence"] = json.loads(item["evidence"])

            if item["situational_factor"] is not None:
                item["situational_factor"] = json.loads(
                    item["situational_factor"]
                )

            results.append(item)

        return results

    # ------------------------------------------------------------------
    # ExtractionResultRepository
    # ------------------------------------------------------------------

    def save_extraction_result(
        self,
        user_id: str,
        session_id: str,
        decision_id: str,
        extraction_status: str,
        traits: list[dict[str, Any]],
        model_version: str,
        prompt_version: str,
        prompt_sha256: str,
        error: str | None = None,
        validation: dict[str, Any] | None = None,
    ) -> None:
        session = self._require_session(user_id, session_id)

        if session["status"] != "approved":
            raise ValueError(
                "Extraction results can only be stored for approved sessions"
            )

        self.connection.execute(
            """
            INSERT INTO extraction_results (
                user_id,
                session_id,
                decision_id,
                extraction_status,
                traits,
                model_version,
                prompt_version,
                prompt_sha256,
                error,
                validation
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                session_id,
                decision_id,
                extraction_status,
                json.dumps(traits),
                model_version,
                prompt_version,
                prompt_sha256,
                error,
                json.dumps(validation) if validation is not None else None,
            ),
        )

        self.connection.commit()

    def get_extraction_result(
        self,
        user_id: str,
        session_id: str,
    ) -> dict[str, Any] | None:
        self._require_session(user_id, session_id)

        row = self.connection.execute(
            """
            SELECT *
            FROM extraction_results
            WHERE user_id = ?
              AND session_id = ?
            """,
            (user_id, session_id),
        ).fetchone()

        if row is None:
            return None

        result = self._decode_row(row)
        result["traits"] = json.loads(result["traits"])

        if result["validation"] is not None:
            result["validation"] = json.loads(result["validation"])

        return result

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> "SQLiteStore":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()