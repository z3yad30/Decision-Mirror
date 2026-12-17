import json
import hashlib
import sqlite3
from pathlib import Path
from contextlib import contextmanager
from datetime import date, datetime, timezone

import numpy

from decision_mirror.common.models import (
    DecisionEmbedding,
    DecisionRecord,
    ExtractionError,
    ExtractionResult,
    ExtractionTrait,
    ExtractionValidation,
    SessionStatus,
    TRAIT_NAMES,
    TraitObservation,
    _normalize_utc_datetime,
)

from .interfaces import (
    ChatMessageRepository,
    AuthRepository,
    ExtractionResultRepository,
    EmbeddingRepository,
    ObservationRepository,
    QuizResponseRepository,
    SessionRepository,
    UserRepository,
)


class SQLiteStore(
    UserRepository,
    SessionRepository,
    ChatMessageRepository,
    QuizResponseRepository,
    ObservationRepository,
    ExtractionResultRepository,
    EmbeddingRepository,
    AuthRepository,
):
    def __init__(self, database: str = ":memory:") -> None:
        # A database path that names a folder which does not exist yet is
        # created here, so a fresh clone needs no setup step.
        if database != ":memory:":
            parent = Path(database).expanduser().parent
            if str(parent) not in ("", "."):
                parent.mkdir(parents=True, exist_ok=True)

        # One connection serves one request. A request opens it on the event
        # loop and uses it on a worker thread, so the thread check is off; the
        # request is the unit of ownership, not the thread.
        self.connection = sqlite3.connect(database, check_same_thread=False)
        self._transaction_depth = 0
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        # One connection per request means two requests can write at once. WAL
        # lets a reader and a writer work at the same time, and the busy timeout
        # makes a second writer wait its turn instead of failing outright.
        if database != ":memory:":
            self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.execute("PRAGMA busy_timeout = 5000")
        self.connection.execute("PRAGMA synchronous = NORMAL")
        self._create_schema()
        self._migrate_schema()

        user_columns = self.connection.execute(
            "PRAGMA table_info(users)"
        ).fetchall()

        if not any(column["name"] == "password_hash" for column in user_columns):
            self.connection.execute(
                "ALTER TABLE users ADD COLUMN password_hash TEXT"
            )
            self._commit()
        user_columns = {column["name"] for column in self.connection.execute("PRAGMA table_info(users)").fetchall()}
        if "email" not in user_columns:
            self.connection.execute("ALTER TABLE users ADD COLUMN email TEXT")
        self.connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_email_unique ON users(email COLLATE NOCASE) WHERE email IS NOT NULL")
        self._commit()

    def _migrate_schema(self) -> None:
        session_columns = {
            column["name"]
            for column in self.connection.execute(
                "PRAGMA table_info(sessions)"
            ).fetchall()
        }

        if (
            "advisor_top_choice_approved" in session_columns
            and "advisor_top_choice" not in session_columns
        ):
            if sqlite3.sqlite_version_info < (3, 25, 0):
                raise RuntimeError(
                    "SQLite >= 3.25.0 is required to rename "
                    "sessions.advisor_top_choice_approved"
                )

            self.connection.execute(
                "ALTER TABLE sessions RENAME COLUMN "
                "advisor_top_choice_approved TO advisor_top_choice"
            )
            session_columns.remove("advisor_top_choice_approved")
            session_columns.add("advisor_top_choice")

        if "retry_flag" not in session_columns:
            self.connection.execute(
                "ALTER TABLE sessions ADD COLUMN "
                "retry_flag INTEGER NOT NULL DEFAULT 0"
            )

        # One reading with the evidence it was built from (Stage 4.4). The
        # ranking lives here too, so a reading whose ranking failed is kept and
        # the ranking can be asked for again from the same stored payload.
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS advice_readings (
                reading_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                chat_message_id TEXT NOT NULL,
                pattern TEXT NOT NULL,
                tension TEXT NOT NULL,
                ranking_json TEXT NOT NULL,
                ranking_status TEXT NOT NULL CHECK (
                    ranking_status IN ('ranked', 'failed')
                ),
                basis_json TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                advisor_prompt_version TEXT,
                advisor_prompt_sha256 TEXT,
                ranker_prompt_version TEXT,
                ranker_prompt_sha256 TEXT,
                model_version TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (chat_message_id)
                    REFERENCES chat_messages(message_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (session_id)
                    REFERENCES sessions(session_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (user_id)
                    REFERENCES users(user_id)
                    ON DELETE CASCADE
            )
            """
        )

        chat_columns = {
            column["name"]
            for column in self.connection.execute(
                "PRAGMA table_info(chat_messages)"
            ).fetchall()
        }
        # NFR-07: every model-written message records the prompt that wrote it.
        if "prompt_version" not in chat_columns:
            self.connection.execute(
                "ALTER TABLE chat_messages ADD COLUMN prompt_version TEXT"
            )
        if "prompt_sha256" not in chat_columns:
            self.connection.execute(
                "ALTER TABLE chat_messages ADD COLUMN prompt_sha256 TEXT"
            )
        if "model_version" not in chat_columns:
            self.connection.execute(
                "ALTER TABLE chat_messages ADD COLUMN model_version TEXT"
            )
        # Stage 5: the chosen option and how it stood against the ranking.
        # Written out one by one so no statement is built from a value.
        if "chosen_option" not in session_columns:
            self.connection.execute(
                "ALTER TABLE sessions ADD COLUMN chosen_option TEXT"
            )
        if "chosen_rank" not in session_columns:
            self.connection.execute(
                "ALTER TABLE sessions ADD COLUMN chosen_rank INTEGER"
            )
        if "chosen_is_top" not in session_columns:
            self.connection.execute(
                "ALTER TABLE sessions ADD COLUMN chosen_is_top INTEGER"
            )

        # The provider that actually answered, next to the model it ran.
        if "provider" not in chat_columns:
            self.connection.execute(
                "ALTER TABLE chat_messages ADD COLUMN provider TEXT"
            )

        reading_columns = {
            column["name"]
            for column in self.connection.execute(
                "PRAGMA table_info(advice_readings)"
            ).fetchall()
        }
        if "provider" not in reading_columns:
            self.connection.execute(
                "ALTER TABLE advice_readings ADD COLUMN provider TEXT"
            )
        if "ranker_provider" not in reading_columns:
            self.connection.execute(
                "ALTER TABLE advice_readings ADD COLUMN ranker_provider TEXT"
            )

        extraction_columns = {
            column["name"]
            for column in self.connection.execute(
                "PRAGMA table_info(extraction_results)"
            ).fetchall()
        }
        if "provider" not in extraction_columns:
            self.connection.execute(
                "ALTER TABLE extraction_results ADD COLUMN provider TEXT"
            )

        self._commit()

    @staticmethod
    def _iso_utc(value: str | date | datetime) -> str:
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)

            return value.astimezone(timezone.utc).isoformat().replace(
                "+00:00", "Z"
            )

        if isinstance(value, date):
            return value.isoformat()

        text = str(value)

        if text.endswith("Z"):
            text = text[:-1] + "+00:00"

        parsed = datetime.fromisoformat(text)

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)

        return parsed.astimezone(timezone.utc).isoformat().replace(
            "+00:00", "Z"
        )

    @staticmethod
    def _parse_utc_datetime(
        value: str | date | datetime,
    ) -> datetime:
        parsed = _normalize_utc_datetime(value)

        if not isinstance(parsed, datetime):
            raise ValueError(f"Invalid datetime value: {value!r}")

        return parsed

    @classmethod
    def _utc_datetime_iso(
        cls,
        value: str | date | datetime,
    ) -> str:
        return cls._parse_utc_datetime(value).astimezone(
            timezone.utc
        ).isoformat()

    def get_profile_description(self, user_id: str) -> dict | None:
        """The paragraph written for this user's last approved decision."""
        self._require_user(user_id)

        row = self.connection.execute(
            """
            SELECT description, prompt_version, created_at
            FROM profile_descriptions
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()

        return dict(row) if row is not None else None

    def save_profile_description(
        self,
        user_id: str,
        description: str,
        prompt_version: str | None,
        created_at: str,
    ) -> None:
        """Replace the stored paragraph; one row per user."""
        self._require_user(user_id)

        self.connection.execute(
            """
            INSERT INTO profile_descriptions (
                user_id, description, prompt_version, created_at
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                description = excluded.description,
                prompt_version = excluded.prompt_version,
                created_at = excluded.created_at
            """,
            (user_id, description, prompt_version, created_at),
        )

        self._commit()

    def clear_profile_description(self, user_id: str) -> None:
        """Forget the stored paragraph, so it cannot outlive the scores."""
        self._require_user(user_id)

        self.connection.execute(
            "DELETE FROM profile_descriptions WHERE user_id = ?",
            (user_id,),
        )

        self._commit()

    def _create_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                password_hash TEXT,
                email TEXT
            );

            CREATE TABLE IF NOT EXISTS auth_sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                expires_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS profile_descriptions (
                user_id TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
                description TEXT NOT NULL,
                prompt_version TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS account_deletion_marker (
                user_id TEXT PRIMARY KEY
            );

            CREATE TABLE IF NOT EXISTS sessions (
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

            CREATE TABLE IF NOT EXISTS decision_embeddings (
                decision_id TEXT NOT NULL,
                model_version TEXT NOT NULL,
                user_id TEXT NOT NULL,
                dim INTEGER NOT NULL,
                vector BLOB NOT NULL,
                source_text_sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (decision_id, model_version),
                FOREIGN KEY (decision_id)
                    REFERENCES sessions(decision_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (user_id)
                    REFERENCES users(user_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS chat_messages (
                message_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                role TEXT NOT NULL CHECK (
                    role IN ('user', 'system')
                ),
                text TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id)
                    REFERENCES sessions(session_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (user_id)
                    REFERENCES users(user_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS quiz_responses (
                quiz_response_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                question_id TEXT NOT NULL,
                selected_answer TEXT NOT NULL,
                FOREIGN KEY (user_id)
                    REFERENCES users(user_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS extraction_results (
                decision_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL UNIQUE,
                user_id TEXT NOT NULL,
                extraction_status TEXT NOT NULL CHECK (
                    extraction_status IN (
                        'success',
                        'insufficient_evidence',
                        'error'
                    )
                ),
                prompt_version TEXT NOT NULL,
                prompt_sha256 TEXT NOT NULL,
                model_version TEXT NOT NULL,
                error_type TEXT,
                error_message TEXT,
                schema_valid INTEGER,
                semantic_valid INTEGER,
                warnings_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (decision_id)
                    REFERENCES sessions(decision_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (session_id)
                    REFERENCES sessions(session_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (user_id)
                    REFERENCES users(user_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS observations (
                observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                extraction_result_id TEXT,
                quiz_response_id TEXT,
                trait_id TEXT NOT NULL,
                score REAL,
                confidence REAL NOT NULL CHECK (
                    confidence >= 0.0 AND confidence <= 1.0
                ),
                evidence_json TEXT NOT NULL,
                situational_factor_json TEXT,
                context_notes TEXT NOT NULL,
                source TEXT NOT NULL CHECK (
                    source IN ('quiz', 'decision')
                ),
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id)
                    REFERENCES users(user_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (extraction_result_id)
                    REFERENCES extraction_results(decision_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (quiz_response_id)
                    REFERENCES quiz_responses(quiz_response_id)
                    ON DELETE CASCADE,
                CHECK (
                    (
                        source = 'decision'
                        AND extraction_result_id IS NOT NULL
                        AND quiz_response_id IS NULL
                    )
                    OR
                    (
                        source = 'quiz'
                        AND quiz_response_id IS NOT NULL
                        AND extraction_result_id IS NULL
                    )
                )
            );

            CREATE UNIQUE INDEX IF NOT EXISTS uq_decision_observation
                ON observations(extraction_result_id, trait_id)
                WHERE extraction_result_id IS NOT NULL;

            CREATE UNIQUE INDEX IF NOT EXISTS uq_quiz_observation
                ON observations(quiz_response_id, trait_id)
                WHERE quiz_response_id IS NOT NULL;

            CREATE TRIGGER IF NOT EXISTS observations_no_update
            BEFORE UPDATE ON observations
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'observations are append-only'
                );
            END;

            CREATE TRIGGER IF NOT EXISTS observations_no_delete
            BEFORE DELETE ON observations
            WHEN NOT EXISTS (
                SELECT 1
                FROM account_deletion_marker
                WHERE user_id = OLD.user_id
            )
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'observations are append-only'
                );
            END;
            """
        )

        self._commit()

    def _require_user(self, user_id: str) -> None:
        if not self.user_exists(user_id):
            raise ValueError(f"Unknown user: {user_id}")

    def _require_session(
        self,
        user_id: str,
        decision_id: str,
    ) -> sqlite3.Row:
        row = self.connection.execute(
            """
            SELECT *
            FROM sessions
            WHERE user_id = ? AND decision_id = ?
            """,
            (user_id, decision_id),
        ).fetchone()

        if row is None:
            raise ValueError(
                f"Decision {decision_id!r} does not belong "
                f"to user {user_id!r}"
            )

        return row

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
            (user_id, self._iso_utc(created_at)),
        )
        self._commit()

    def user_exists(self, user_id: str) -> bool:
        return self.connection.execute(
            """
            SELECT 1
            FROM users
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone() is not None

    def get_user(self, user_id: str) -> dict | None:
        row = self.connection.execute(
            """
            SELECT user_id, created_at
            FROM users
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()

        return dict(row) if row else None

    def _commit(self) -> None:
        """Commit now, unless an enclosing transaction() will commit later."""
        if self._transaction_depth == 0:
            self.connection.commit()

    @contextmanager
    def transaction(self):
        """Make several writes atomic: all are saved together or none are.

        Nested use joins the outer transaction. Any exception rolls back
        every write made inside the block and is re-raised.
        """
        self._transaction_depth += 1
        try:
            yield self
        except BaseException:
            self._transaction_depth -= 1
            if self._transaction_depth == 0:
                self.connection.rollback()
            raise
        else:
            self._transaction_depth -= 1
            if self._transaction_depth == 0:
                self.connection.commit()

    def update_session_decision_text(
        self,
        user_id: str,
        decision_id: str,
        decision_text: str,
    ) -> None:
        """Replace the decision text of this user's pending session."""
        session = self._require_session(user_id, decision_id)
        if session["status"] != "pending":
            raise ValueError("Only pending sessions can change their decision text")
        if not decision_text.strip():
            raise ValueError("decision_text must not be blank")
        self.connection.execute(
            "UPDATE sessions SET decision_text = ? "
            "WHERE user_id = ? AND decision_id = ?",
            (decision_text, user_id, decision_id),
        )
        self._commit()

    def delete_user(self, user_id: str) -> None:
        self._require_user(user_id)

        try:
            self.connection.execute("BEGIN")

            self.connection.execute(
                """
                INSERT INTO account_deletion_marker (user_id)
                VALUES (?)
                """,
                (user_id,),
            )

            self.connection.execute(
                "DELETE FROM observations WHERE user_id = ?",
                (user_id,),
            )

            self.connection.execute(
                "DELETE FROM extraction_results WHERE user_id = ?",
                (user_id,),
            )

            self.connection.execute(
                "DELETE FROM quiz_responses WHERE user_id = ?",
                (user_id,),
            )

            self.connection.execute(
                "DELETE FROM advice_readings WHERE user_id = ?",
                (user_id,),
            )

            self.connection.execute(
                "DELETE FROM chat_messages WHERE user_id = ?",
                (user_id,),
            )

            self.connection.execute(
                "DELETE FROM decision_embeddings WHERE user_id = ?",
                (user_id,),
            )

            self.connection.execute(
                "DELETE FROM sessions WHERE user_id = ?",
                (user_id,),
            )

            self.connection.execute(
                "DELETE FROM users WHERE user_id = ?",
                (user_id,),
            )

            self.connection.execute(
                """
                DELETE FROM account_deletion_marker
                WHERE user_id = ?
                """,
                (user_id,),
            )

            self._commit()

        except Exception:
            self.connection.rollback()

            self.connection.execute(
                """
                DELETE FROM account_deletion_marker
                WHERE user_id = ?
                """,
                (user_id,),
            )

            raise

    def set_password_hash(
        self,
        user_id: str,
        password_hash: str,
    ) -> None:
        self._require_user(user_id)

        self.connection.execute(
            """
            UPDATE users
            SET password_hash = ?
            WHERE user_id = ?
            """,
            (password_hash, user_id),
        )

        self._commit()

    def get_password_hash(
        self,
        user_id: str,
    ) -> str | None:
        row = self.connection.execute(
            """
            SELECT password_hash
            FROM users
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()

        return row["password_hash"] if row is not None else None

    @staticmethod
    def _auth_token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def create_account(self, user_id: str, email: str, password_hash: str, created_at: str) -> None:
        try:
            self.connection.execute(
                "INSERT INTO users(user_id, created_at, email, password_hash) VALUES (?, ?, ?, ?)",
                (user_id, self._iso_utc(created_at), email.strip().casefold(), password_hash),
            )
            self._commit()
        except sqlite3.IntegrityError as error:
            self.connection.rollback()
            raise ValueError("Account could not be created") from error

    def get_account_by_email(self, email: str) -> dict | None:
        row = self.connection.execute("SELECT user_id FROM users WHERE email = ? COLLATE NOCASE", (email.strip().casefold(),)).fetchone()
        return dict(row) if row else None

    def save_auth_session(self, token: str, user_id: str, expires_at: str) -> None:
        self._require_user(user_id)
        self.connection.execute("INSERT INTO auth_sessions(token_hash, user_id, expires_at) VALUES (?, ?, ?)", (self._auth_token_hash(token), user_id, self._iso_utc(expires_at)))
        self._commit()

    def get_auth_session_user(self, token: str, now: str) -> str | None:
        row = self.connection.execute("SELECT user_id FROM auth_sessions WHERE token_hash = ? AND expires_at > ?", (self._auth_token_hash(token), self._iso_utc(now))).fetchone()
        return row["user_id"] if row else None

    def create_session(
        self,
        user_id: str,
        decision_id: str,
        session_id: str,
        decision_text: str,
        decision_date: str,
        approval_date: str | None,
        status: str,
        advisor_top_choice: bool | None,
        retry_flag: bool,
        synthetic: bool,
        name: str | None = None,
        context_paragraph: str | None = None,
        options: list[str] | None = None,
    ) -> None:
        self._require_user(user_id)

        if status not in {"pending", "approved", "rejected"}:
            raise ValueError(
                f"Invalid session status: {status}"
            )

        if status != "approved" and approval_date is not None:
            raise ValueError(
                f"{status} sessions cannot have an approval date"
            )

        if status == "approved" and approval_date is None:
            raise ValueError(
                "Approved sessions require an approval date"
            )

        decision_dt = self._parse_utc_datetime(decision_date)

        approval_dt = (
            self._parse_utc_datetime(approval_date)
            if approval_date is not None
            else None
        )

        if approval_dt is not None and approval_dt < decision_dt:
            raise ValueError(
                "Approval date cannot be earlier than decision date"
            )

        self.connection.execute(
            """
            INSERT INTO sessions (
                decision_id,
                session_id,
                user_id,
                name,
                context_paragraph,
                decision_text,
                options_json,
                decision_date,
                approval_date,
                status,
                advisor_top_choice,
                retry_flag,
                synthetic
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                decision_id,
                session_id,
                user_id,
                name,
                context_paragraph,
                decision_text,
                json.dumps(options)
                if options is not None
                else None,
                decision_dt.isoformat(),
                approval_dt.isoformat()
                if approval_dt is not None
                else None,
                status,
                (
                    1
                    if advisor_top_choice
                    else (
                        0
                        if advisor_top_choice is False
                        else None
                    )
                ),
                1 if retry_flag else 0,
                1 if synthetic else 0,
            ),
        )

        self._commit()

    def _session_to_model(
        self,
        row: sqlite3.Row,
    ) -> DecisionRecord:
        observations = self.list_decision_observations(
            row["user_id"],
            row["decision_id"],
        )

        return DecisionRecord(
            decision_id=row["decision_id"],
            user_id=row["user_id"],
            session_id=row["session_id"],
            name=row["name"],
            context_paragraph=row["context_paragraph"],
            decision_text=row["decision_text"],
            options=(
                json.loads(row["options_json"])
                if row["options_json"] is not None
                else None
            ),
            decision_date=row["decision_date"],
            approval_date=row["approval_date"],
            status=SessionStatus(row["status"]),
            observations=observations,
            prompt_version=row["prompt_version"],
            prompt_sha256=row["prompt_sha256"],
            model_version=row["model_version"],
            advisor_top_choice=(
                None
                if row["advisor_top_choice"] is None
                else bool(row["advisor_top_choice"])
            ),
            retry_flag=bool(row["retry_flag"]),
            synthetic=bool(row["synthetic"]),
            chosen_option=row["chosen_option"],
            chosen_rank=(
                None if row["chosen_rank"] is None else int(row["chosen_rank"])
            ),
            chosen_is_top=(
                None if row["chosen_is_top"] is None else bool(row["chosen_is_top"])
            ),
        )

    def get_session(
        self,
        user_id: str,
        decision_id: str,
    ) -> DecisionRecord | None:
        row = self.connection.execute(
            """
            SELECT
                s.*,
                e.prompt_version,
                e.prompt_sha256,
                e.model_version
            FROM sessions s
            LEFT JOIN extraction_results e
                ON e.decision_id = s.decision_id
                AND e.user_id = s.user_id
            WHERE s.user_id = ?
                AND s.decision_id = ?
            """,
            (user_id, decision_id),
        ).fetchone()

        return self._session_to_model(row) if row else None

    def list_sessions(
        self,
        user_id: str,
    ) -> list[DecisionRecord]:
        self._require_user(user_id)

        rows = self.connection.execute(
            """
            SELECT
                s.*,
                e.prompt_version,
                e.prompt_sha256,
                e.model_version
            FROM sessions s
            LEFT JOIN extraction_results e
                ON e.decision_id = s.decision_id
                AND e.user_id = s.user_id
            WHERE s.user_id = ?
            ORDER BY s.decision_date, s.decision_id
            """,
            (user_id,),
        ).fetchall()

        return [
            self._session_to_model(row)
            for row in rows
        ]

    def save_session_choice(
        self,
        user_id: str,
        decision_id: str,
        chosen_option: str | None,
        chosen_rank: int | None = None,
        chosen_is_top: bool | None = None,
    ) -> None:
        """Store the option the person chose and how it stood against the ranking.

        A null choice never overwrites a stored one: approving twice, the second
        time without a choice, keeps the choice the person already made.
        """
        self._require_session(user_id, decision_id)
        current = self.connection.execute(
            "SELECT chosen_option FROM sessions WHERE user_id = ? AND decision_id = ?",
            (user_id, decision_id),
        ).fetchone()
        if chosen_option is None and current is not None and current["chosen_option"]:
            return
        self.connection.execute(
            """
            UPDATE sessions
            SET chosen_option = ?, chosen_rank = ?, chosen_is_top = ?
            WHERE user_id = ? AND decision_id = ?
            """,
            (
                chosen_option,
                None if chosen_rank is None else int(chosen_rank),
                None if chosen_is_top is None else (1 if chosen_is_top else 0),
                user_id,
                decision_id,
            ),
        )
        self._commit()

    def update_session_status(
        self,
        user_id: str,
        decision_id: str,
        status: str,
        approval_date: str | None,
    ) -> None:
        session = self._require_session(
            user_id,
            decision_id,
        )

        if status not in {"pending", "approved", "rejected"}:
            raise ValueError(
                f"Invalid session status: {status}"
            )

        if status != "approved" and approval_date is not None:
            raise ValueError(
                f"{status} sessions cannot have an approval date"
            )

        if status == "approved" and approval_date is None:
            raise ValueError(
                "Approved sessions require an approval date"
            )

        approval_dt = None

        if approval_date is not None:
            approval_dt = self._parse_utc_datetime(
                approval_date
            )

            decision_dt = self._parse_utc_datetime(
                session["decision_date"]
            )

            if approval_dt < decision_dt:
                raise ValueError(
                    "Approval date cannot be earlier than decision date"
                )

        self.connection.execute(
            """
            UPDATE sessions
            SET status = ?, approval_date = ?
            WHERE user_id = ? AND decision_id = ?
            """,
            (
                status,
                (
                    approval_dt.isoformat()
                    if approval_dt is not None
                    else None
                ),
                user_id,
                decision_id,
            ),
        )

        self._commit()

    def update_session_flags(
        self,
        user_id: str,
        decision_id: str,
        retry_flag: bool | None = None,
        advisor_top_choice: bool | None = None,
    ) -> None:
        self._require_user(user_id)
        self._require_session(
            user_id,
            decision_id,
        )

        if retry_flag is not None and advisor_top_choice is not None:
            self.connection.execute(
                """
                UPDATE sessions
                SET retry_flag = ?,
                    advisor_top_choice = ?
                WHERE decision_id = ? AND user_id = ?
                """,
                (
                    1 if retry_flag else 0,
                    1 if advisor_top_choice else 0,
                    decision_id,
                    user_id,
                ),
            )

        elif retry_flag is not None:
            self.connection.execute(
                """
                UPDATE sessions
                SET retry_flag = ?
                WHERE decision_id = ? AND user_id = ?
                """,
                (
                    1 if retry_flag else 0,
                    decision_id,
                    user_id,
                ),
            )

        elif advisor_top_choice is not None:
            self.connection.execute(
                """
                UPDATE sessions
                SET advisor_top_choice = ?
                WHERE decision_id = ? AND user_id = ?
                """,
                (
                    1 if advisor_top_choice else 0,
                    decision_id,
                    user_id,
                ),
            )

        else:
            return

        self._commit()

    def save_embedding(
        self,
        embedding: DecisionEmbedding,
    ) -> None:
        self._require_session(
            embedding.user_id,
            embedding.decision_id,
        )

        vector_bytes = numpy.asarray(
            embedding.vector,
            dtype=numpy.float32,
        ).tobytes()

        self.connection.execute(
            """
            INSERT OR REPLACE INTO decision_embeddings (
                decision_id,
                model_version,
                user_id,
                dim,
                vector,
                source_text_sha256,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                embedding.decision_id,
                embedding.model_version,
                embedding.user_id,
                embedding.dim,
                vector_bytes,
                embedding.source_text_sha256,
                self._iso_utc(embedding.created_at),
            ),
        )

        self._commit()

    def get_embeddings(
        self,
        user_id: str,
        model_version: str,
    ) -> list[DecisionEmbedding]:
        rows = self.connection.execute(
            """
            SELECT
                e.decision_id,
                e.user_id,
                e.model_version,
                e.dim,
                e.vector,
                e.source_text_sha256,
                e.created_at
            FROM decision_embeddings e
            JOIN sessions s
                ON s.decision_id = e.decision_id
                AND s.user_id = e.user_id
            WHERE e.user_id = ?
                AND s.user_id = ?
                AND e.model_version = ?
                AND s.status = 'approved'
            ORDER BY s.decision_date, s.decision_id
            """,
            (
                user_id,
                user_id,
                model_version,
            ),
        ).fetchall()

        return [
            DecisionEmbedding(
                decision_id=row["decision_id"],
                user_id=row["user_id"],
                model_version=row["model_version"],
                dim=row["dim"],
                vector=numpy.frombuffer(
                    row["vector"],
                    dtype=numpy.float32,
                ).copy().tolist(),
                source_text_sha256=row["source_text_sha256"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def list_approved_without_embedding(
        self,
        user_id: str,
        model_version: str,
    ) -> list[DecisionRecord]:
        rows = self.connection.execute(
            """
            SELECT
                s.*,
                x.prompt_version,
                x.prompt_sha256,
                x.model_version
            FROM sessions s
            LEFT JOIN extraction_results x
                ON x.decision_id = s.decision_id
                AND x.user_id = s.user_id
            WHERE s.user_id = ?
                AND s.status = 'approved'
                AND NOT EXISTS (
                    SELECT 1
                    FROM decision_embeddings e
                    WHERE e.decision_id = s.decision_id
                        AND e.user_id = s.user_id
                        AND e.model_version = ?
                )
            ORDER BY s.decision_date, s.decision_id
            """,
            (
                user_id,
                model_version,
            ),
        ).fetchall()

        return [
            self._session_to_model(row)
            for row in rows
        ]

    def append_chat_message(
        self,
        user_id: str,
        session_id: str,
        message_id: str,
        role: str,
        text: str,
        created_at: str,
        prompt_version: str | None = None,
        prompt_sha256: str | None = None,
        model_version: str | None = None,
        provider: str | None = None,
    ) -> None:
        session = self.connection.execute(
            """
            SELECT 1
            FROM sessions
            WHERE user_id = ? AND session_id = ?
            """,
            (
                user_id,
                session_id,
            ),
        ).fetchone()

        if session is None:
            raise ValueError(
                f"Session {session_id!r} does not belong "
                f"to user {user_id!r}"
            )

        if role not in {"user", "system"}:
            raise ValueError(
                f"Invalid message role: {role}"
            )

        self.connection.execute(
            """
            INSERT INTO chat_messages (
                message_id,
                session_id,
                user_id,
                role,
                text,
                created_at,
                prompt_version,
                prompt_sha256,
                model_version,
                provider
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                message_id,
                session_id,
                user_id,
                role,
                text,
                self._iso_utc(created_at),
                prompt_version,
                prompt_sha256,
                model_version,
                provider,
            ),
        )

        self._commit()

    def save_advice_reading(
        self,
        user_id: str,
        reading_id: str,
        session_id: str,
        chat_message_id: str,
        pattern: str,
        tension: str,
        ranking_json: str,
        ranking_status: str,
        basis_json: str,
        payload_json: str,
        advisor_prompt_version: str | None,
        advisor_prompt_sha256: str | None,
        ranker_prompt_version: str | None,
        ranker_prompt_sha256: str | None,
        model_version: str | None,
        created_at: str,
        provider: str | None = None,
        ranker_provider: str | None = None,
    ) -> None:
        if ranking_status not in {"ranked", "failed"}:
            raise ValueError(f"Invalid ranking status: {ranking_status}")

        self.connection.execute(
            """
            INSERT INTO advice_readings (
                reading_id,
                user_id,
                session_id,
                chat_message_id,
                pattern,
                tension,
                ranking_json,
                ranking_status,
                basis_json,
                payload_json,
                advisor_prompt_version,
                advisor_prompt_sha256,
                ranker_prompt_version,
                ranker_prompt_sha256,
                model_version,
                created_at,
                provider,
                ranker_provider
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(reading_id) DO UPDATE SET
                ranking_json = excluded.ranking_json,
                ranking_status = excluded.ranking_status,
                basis_json = excluded.basis_json,
                ranker_prompt_version = excluded.ranker_prompt_version,
                ranker_prompt_sha256 = excluded.ranker_prompt_sha256
            """,
            (
                reading_id,
                user_id,
                session_id,
                chat_message_id,
                pattern,
                tension,
                ranking_json,
                ranking_status,
                basis_json,
                payload_json,
                advisor_prompt_version,
                advisor_prompt_sha256,
                ranker_prompt_version,
                ranker_prompt_sha256,
                model_version,
                self._iso_utc(created_at),
                provider,
                ranker_provider,
            ),
        )

        self._commit()

    def get_advice_reading_for_message(
        self, user_id: str, chat_message_id: str
    ) -> dict | None:
        row = self.connection.execute(
            """
            SELECT *
            FROM advice_readings
            WHERE user_id = ? AND chat_message_id = ?
            """,
            (user_id, chat_message_id),
        ).fetchone()

        return dict(row) if row is not None else None

    def list_advice_readings(self, user_id: str, session_id: str) -> list[dict]:
        rows = self.connection.execute(
            """
            SELECT *
            FROM advice_readings
            WHERE user_id = ? AND session_id = ?
            ORDER BY created_at, reading_id
            """,
            (user_id, session_id),
        ).fetchall()

        return [dict(row) for row in rows]

    def update_advice_ranking(
        self,
        user_id: str,
        reading_id: str,
        ranking_json: str,
        ranking_status: str,
        ranker_prompt_version: str | None,
        ranker_prompt_sha256: str | None,
        ranker_provider: str | None = None,
    ) -> None:
        if ranking_status not in {"ranked", "failed"}:
            raise ValueError(f"Invalid ranking status: {ranking_status}")

        self.connection.execute(
            """
            UPDATE advice_readings
            SET ranking_json = ?,
                ranking_status = ?,
                ranker_prompt_version = ?,
                ranker_prompt_sha256 = ?,
                ranker_provider = ?
            WHERE user_id = ? AND reading_id = ?
            """,
            (
                ranking_json,
                ranking_status,
                ranker_prompt_version,
                ranker_prompt_sha256,
                ranker_provider,
                user_id,
                reading_id,
            ),
        )

        self._commit()

    def append_message(
        self,
        user_id: str,
        session_id: str,
        role: str,
        text: str,
        created_at: str,
    ) -> None:
        count = self.connection.execute(
            "SELECT COUNT(*) FROM chat_messages"
        ).fetchone()[0]

        message_id = "msg-" + str(count + 1)

        self.append_chat_message(
            user_id,
            session_id,
            message_id,
            role,
            text,
            created_at,
        )

    def list_messages(
        self,
        user_id: str,
        session_id: str,
    ) -> list[dict]:
        return self.list_chat_messages(
            user_id,
            session_id,
        )

    def list_chat_messages(
        self,
        user_id: str,
        session_id: str,
    ) -> list[dict]:
        exists = self.connection.execute(
            """
            SELECT 1
            FROM sessions
            WHERE user_id = ? AND session_id = ?
            """,
            (
                user_id,
                session_id,
            ),
        ).fetchone()

        if exists is None:
            raise ValueError(
                f"Session {session_id!r} does not belong "
                f"to user {user_id!r}"
            )

        rows = self.connection.execute(
            """
            SELECT
                message_id,
                session_id,
                user_id,
                role,
                text,
                created_at,
                prompt_version,
                prompt_sha256,
                model_version,
                provider
            FROM chat_messages
            WHERE user_id = ? AND session_id = ?
            ORDER BY created_at, message_id
            """,
            (
                user_id,
                session_id,
            ),
        ).fetchall()

        return [
            dict(row)
            for row in rows
        ]

    def save_quiz_response(
        self,
        user_id: str,
        quiz_response_id: str,
        question_id: str,
        selected_answer: str,
    ) -> None:
        self._require_user(user_id)

        self.connection.execute(
            """
            INSERT INTO quiz_responses (
                quiz_response_id,
                user_id,
                question_id,
                selected_answer
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                quiz_response_id,
                user_id,
                question_id,
                selected_answer,
            ),
        )

        self._commit()

    def list_quiz_responses(
        self,
        user_id: str,
    ) -> list[dict]:
        self._require_user(user_id)

        rows = self.connection.execute(
            """
            SELECT
                quiz_response_id,
                user_id,
                question_id,
                selected_answer
            FROM quiz_responses
            WHERE user_id = ?
            ORDER BY quiz_response_id
            """,
            (user_id,),
        ).fetchall()

        return [
            dict(row)
            for row in rows
        ]

    def append_observation(
        self,
        user_id: str,
        extraction_result_id: str | None,
        quiz_response_id: str | None,
        observation: TraitObservation,
        created_at: str,
    ) -> None:
        if isinstance(observation, dict):
            observation = TraitObservation.model_validate(
                observation
            )

        if (extraction_result_id is None) == (
            quiz_response_id is None
        ):
            raise ValueError(
                "Exactly one observation owner must be provided"
            )

        if extraction_result_id is not None:
            row = self.connection.execute(
                """
                SELECT user_id
                FROM extraction_results
                WHERE decision_id = ?
                """,
                (extraction_result_id,),
            ).fetchone()

            if row is None or row["user_id"] != user_id:
                raise ValueError(
                    "Extraction result does not belong to user"
                )

            if str(observation.source) not in {
                "decision",
                "Source.DECISION",
            }:
                pass

            if observation.source.value != "decision":
                raise ValueError(
                    "Decision observations require source='decision'"
                )

        else:
            row = self.connection.execute(
                """
                SELECT user_id
                FROM quiz_responses
                WHERE quiz_response_id = ?
                """,
                (quiz_response_id,),
            ).fetchone()

            if row is None or row["user_id"] != user_id:
                raise ValueError(
                    "Quiz response does not belong to user"
                )

            if observation.source.value != "quiz":
                raise ValueError(
                    "Quiz observations require source='quiz'"
                )

        situational = (
            observation.situational_factor.model_dump(
                mode="json"
            )
            if observation.situational_factor is not None
            else None
        )

        self.connection.execute(
            """
            INSERT INTO observations (
                user_id,
                extraction_result_id,
                quiz_response_id,
                trait_id,
                score,
                confidence,
                evidence_json,
                situational_factor_json,
                context_notes,
                source,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                extraction_result_id,
                quiz_response_id,
                observation.trait_id.value,
                observation.score,
                observation.confidence,
                json.dumps(observation.evidence),
                (
                    json.dumps(situational)
                    if situational is not None
                    else None
                ),
                observation.context_notes,
                observation.source.value,
                self._iso_utc(created_at),
            ),
        )

        self._commit()

    def _observation_row(
        self,
        row: sqlite3.Row,
    ) -> TraitObservation:
        from decision_mirror.common.models import SituationalFactor

        situational = (
            json.loads(row["situational_factor_json"])
            if row["situational_factor_json"]
            else None
        )

        return TraitObservation(
            trait_id=row["trait_id"],
            score=row["score"],
            confidence=row["confidence"],
            evidence=json.loads(row["evidence_json"]),
            situational_factor=(
                SituationalFactor.model_validate(situational)
                if situational
                else None
            ),
            context_notes=row["context_notes"],
            source=row["source"],
        )

    def list_decision_observations(
        self,
        user_id: str,
        decision_id: str,
    ) -> list[TraitObservation]:
        rows = self.connection.execute(
            """
            SELECT o.*
            FROM observations o
            JOIN extraction_results e
                ON e.decision_id = o.extraction_result_id
            WHERE o.user_id = ?
                AND e.decision_id = ?
            ORDER BY o.observation_id
            """,
            (
                user_id,
                decision_id,
            ),
        ).fetchall()

        return [
            self._observation_row(row)
            for row in rows
        ]

    def list_quiz_observations(
        self,
        user_id: str,
        quiz_response_id: str,
    ) -> list[TraitObservation]:
        rows = self.connection.execute(
            """
            SELECT *
            FROM observations
            WHERE user_id = ?
                AND quiz_response_id = ?
            ORDER BY observation_id
            """,
            (
                user_id,
                quiz_response_id,
            ),
        ).fetchall()

        return [
            self._observation_row(row)
            for row in rows
        ]

    def list_user_observations(
        self,
        user_id: str,
    ) -> list[TraitObservation]:
        self._require_user(user_id)

        rows = self.connection.execute(
            """
            SELECT *
            FROM observations
            WHERE user_id = ?
            ORDER BY observation_id
            """,
            (user_id,),
        ).fetchall()

        return [
            self._observation_row(row)
            for row in rows
        ]

    def save_extraction_result(
        self,
        user_id: str,
        decision_id: str,
        result: ExtractionResult,
        provider: str | None = None,
    ) -> None:
        session = self._require_session(
            user_id,
            decision_id,
        )

        if session["status"] != "approved":
            raise ValueError(
                "Extraction results can only be stored "
                "for approved sessions"
            )

        error = result.error
        validation = result.validation

        self.connection.execute(
            """
            INSERT INTO extraction_results (
                decision_id,
                session_id,
                user_id,
                extraction_status,
                prompt_version,
                prompt_sha256,
                model_version,
                error_type,
                error_message,
                schema_valid,
                semantic_valid,
                warnings_json,
                created_at,
                provider
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                decision_id,
                session["session_id"],
                user_id,
                result.extraction_status,
                result.prompt_version,
                result.prompt_sha256,
                result.model_version,
                error.type if error else None,
                error.message if error else None,
                1 if validation.schema_valid else 0,
                1 if validation.semantic_valid else 0,
                json.dumps(validation.warnings),
                self._iso_utc(
                    datetime.now(timezone.utc)
                ),
                provider,
            ),
        )

        if result.traits is not None:
            for trait in result.traits:
                situational = (
                    trait.situational_factor.model_dump(
                        mode="json"
                    )
                    if trait.situational_factor is not None
                    else None
                )

                self.connection.execute(
                    """
                    INSERT INTO observations (
                        user_id,
                        extraction_result_id,
                        quiz_response_id,
                        trait_id,
                        score,
                        confidence,
                        evidence_json,
                        situational_factor_json,
                        context_notes,
                        source,
                        created_at
                    )
                    VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, 'decision', ?)
                    """,
                    (
                        user_id,
                        decision_id,
                        trait.trait_id.value,
                        trait.score,
                        trait.confidence,
                        json.dumps(trait.evidence),
                        (
                            json.dumps(situational)
                            if situational is not None
                            else None
                        ),
                        trait.context_notes,
                        self._iso_utc(
                            datetime.now(timezone.utc)
                        ),
                    ),
                )

        self._commit()

    def get_extraction_result(
        self,
        user_id: str,
        decision_id: str,
    ) -> ExtractionResult | None:
        row = self.connection.execute(
            """
            SELECT *
            FROM extraction_results
            WHERE user_id = ? AND decision_id = ?
            """,
            (
                user_id,
                decision_id,
            ),
        ).fetchone()

        if row is None:
            return None

        error = (
            ExtractionError(
                type=row["error_type"],
                message=row["error_message"],
            )
            if row["error_type"] is not None
            else None
        )

        validation = ExtractionValidation(
            schema_valid=bool(row["schema_valid"]),
            semantic_valid=bool(row["semantic_valid"]),
            warnings=(
                json.loads(row["warnings_json"])
                if row["warnings_json"]
                else []
            ),
        )

        traits = (
            [
                ExtractionTrait(
                    trait_id=o.trait_id,
                    trait_name=TRAIT_NAMES[o.trait_id],
                    score=o.score,
                    confidence=o.confidence,
                    evidence=o.evidence,
                    situational_factor=o.situational_factor,
                    context_notes=o.context_notes,
                )
                for o in self.list_decision_observations(
                    user_id,
                    decision_id,
                )
            ]
            if row["extraction_status"] != "error"
            else None
        )

        return ExtractionResult(
            decision_id=row["decision_id"],
            extraction_status=row["extraction_status"],
            traits=traits,
            model_version=row["model_version"],
            prompt_version=row["prompt_version"],
            prompt_sha256=row["prompt_sha256"],
            error=error,
            validation=validation,
        )

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> "SQLiteStore":
        return self

    def __exit__(
        self,
        exc_type,
        exc_value,
        traceback,
    ) -> None:
        self.close()
