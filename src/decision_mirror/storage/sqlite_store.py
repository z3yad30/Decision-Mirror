import json
import hashlib
import sqlite3
from pathlib import Path
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone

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

from .timeutil import (
    canonical_timestamp,
    decision_day,
    parse_timestamp,
    validate_time_zone,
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


# The schema version this build writes. It lives in the SQLite header
# (PRAGMA user_version), so it travels with the data instead of in a side file,
# and an older build can tell that a file is newer than it understands.
#
# 1 = the schema of main at e8dbb3c: every column, index and trigger the store
#     had accumulated by then.
# 2 = one canonical timestamp format everywhere, plus the zone and the local
#     day a session was opened in.
# 3 = a quiz answer carries its time, and one person answers each question once.
# 4 = advisor_top_choice retired; chosen_is_top carries the meaning.
# 5 = sessions.text_consolidated_at says when decision_text stopped being the
#     paragraph the person typed.
# 6 = observations.context_notes may be absent; a quiz answer has no notes.
# 7 = observations.evidence_origin and model_evidence_json record where a
#     trait's evidence came from.
# 8 = login_attempts holds failed sign-ins for the throttle.
# 9 = auth_sessions.issued_at, so a token has an idle timeout and a hard cap.
SCHEMA_VERSION = 9

# A renewal is written only when it moves the expiry by more than this, so an
# active session does not write to the database on every request.
_RENEWAL_WRITE_INTERVAL = timedelta(minutes=5)


class SchemaTooNewError(RuntimeError):
    """The database was written by a newer build; it is left untouched."""


class MigrationError(RuntimeError):
    """A migration refused to run, and was rolled back, because of the data."""


def _schema_columns(connection: sqlite3.Connection) -> dict[str, set[str]]:
    """Every table's columns, one literal PRAGMA per table.

    A table that does not exist yet comes back with no columns, which is what
    the migrations below test against.
    """
    return {
        "users": {
            row[1] for row in connection.execute("PRAGMA table_info(users)")
        },
        "sessions": {
            row[1] for row in connection.execute("PRAGMA table_info(sessions)")
        },
        "chat_messages": {
            row[1]
            for row in connection.execute("PRAGMA table_info(chat_messages)")
        },
        "advice_readings": {
            row[1]
            for row in connection.execute("PRAGMA table_info(advice_readings)")
        },
        "extraction_results": {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(extraction_results)"
            )
        },
        "observations": {
            row[1]
            for row in connection.execute("PRAGMA table_info(observations)")
        },
        "auth_sessions": {
            row[1]
            for row in connection.execute("PRAGMA table_info(auth_sessions)")
        },
        "profile_descriptions": {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(profile_descriptions)"
            )
        },
        "decision_embeddings": {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(decision_embeddings)"
            )
        },
        "quiz_responses": {
            row[1]
            for row in connection.execute("PRAGMA table_info(quiz_responses)")
        },
    }


def _rows_listing(rows: list[sqlite3.Row] | list[tuple]) -> str:
    """Name the offending rows of a duplicate check, without quoting data."""
    return "; ".join(
        f"{row[0]!r} appears {row[1]} times (rowids {row[2]})" for row in rows
    )


def _rename_advisor_top_choice(connection: sqlite3.Connection) -> None:
    """The old boolean column became ``advisor_top_choice``."""
    columns = _schema_columns(connection)["sessions"]
    if "advisor_top_choice_approved" not in columns:
        return
    if "advisor_top_choice" in columns:
        raise MigrationError(
            "sessions holds both advisor_top_choice_approved and "
            "advisor_top_choice, so the old column cannot be folded in "
            "without guessing which values are right. Nothing was changed. "
            "Merge the two columns by hand, then open the app again."
        )
    if sqlite3.sqlite_version_info < (3, 25, 0):
        raise MigrationError(
            "SQLite 3.25.0 or newer is needed to rename "
            "sessions.advisor_top_choice_approved; this Python has SQLite "
            f"{sqlite3.sqlite_version}"
        )
    connection.execute(
        "ALTER TABLE sessions RENAME COLUMN "
        "advisor_top_choice_approved TO advisor_top_choice"
    )


def _create_indexes_and_triggers(connection: sqlite3.Connection) -> None:
    """Every index and trigger of the current schema, created if missing.

    A unique index cannot be created over rows that break it, so each one is
    preceded by a check that names the offending rows and changes nothing.
    """
    duplicate_emails = connection.execute(
        """
        SELECT lower(email) AS value, count(*) AS n, group_concat(rowid) AS rows
        FROM users
        WHERE email IS NOT NULL
        GROUP BY lower(email)
        HAVING count(*) > 1
        """
    ).fetchall()
    if duplicate_emails:
        raise MigrationError(
            "users holds more than one account for the same email address "
            "(ignoring case), so the unique email index cannot be created: "
            + _rows_listing(duplicate_emails)
            + ". Nothing was changed. Merge or remove those accounts by hand, "
            "then open the app again."
        )

    duplicate_decision_observations = connection.execute(
        """
        SELECT extraction_result_id || '|' || trait_id AS value,
               count(*) AS n,
               group_concat(rowid) AS rows
        FROM observations
        WHERE extraction_result_id IS NOT NULL
        GROUP BY extraction_result_id, trait_id
        HAVING count(*) > 1
        """
    ).fetchall()
    if duplicate_decision_observations:
        raise MigrationError(
            "observations holds more than one score for the same trait of the "
            "same extraction, so the unique index cannot be created: "
            + _rows_listing(duplicate_decision_observations)
            + ". Nothing was changed. Remove the duplicates by hand, then open "
            "the app again."
        )

    duplicate_quiz_observations = connection.execute(
        """
        SELECT quiz_response_id || '|' || trait_id AS value,
               count(*) AS n,
               group_concat(rowid) AS rows
        FROM observations
        WHERE quiz_response_id IS NOT NULL
        GROUP BY quiz_response_id, trait_id
        HAVING count(*) > 1
        """
    ).fetchall()
    if duplicate_quiz_observations:
        raise MigrationError(
            "observations holds more than one score for the same trait of the "
            "same quiz answer, so the unique index cannot be created: "
            + _rows_listing(duplicate_quiz_observations)
            + ". Nothing was changed. Remove the duplicates by hand, then open "
            "the app again."
        )

    connection.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS users_email_unique "
        "ON users(email COLLATE NOCASE) WHERE email IS NOT NULL"
    )
    connection.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_decision_observation
            ON observations(extraction_result_id, trait_id)
            WHERE extraction_result_id IS NOT NULL
        """
    )
    connection.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_quiz_observation
            ON observations(quiz_response_id, trait_id)
            WHERE quiz_response_id IS NOT NULL
        """
    )
    connection.execute(
        """
        CREATE TRIGGER IF NOT EXISTS observations_no_update
        BEFORE UPDATE ON observations
        BEGIN
            SELECT RAISE(
                ABORT,
                'observations are append-only'
            );
        END
        """
    )
    connection.execute(
        """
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
        END
        """
    )


def _migration_1_to_e8dbb3c(connection: sqlite3.Connection) -> None:
    """Bring any earlier database to the schema of main at e8dbb3c.

    The steps are the ones the store used to run one by one at open time, in
    the order they were added, each guarded by a check so this runs unchanged
    on a database that is already current. The version is bumped last, by a
    literal statement, so it moves with the rest of the migration.
    """
    _rename_advisor_top_choice(connection)
    columns = _schema_columns(connection)

    if "password_hash" not in columns["users"]:
        connection.execute("ALTER TABLE users ADD COLUMN password_hash TEXT")
    if "email" not in columns["users"]:
        connection.execute("ALTER TABLE users ADD COLUMN email TEXT")

    if "retry_flag" not in columns["sessions"]:
        connection.execute(
            "ALTER TABLE sessions ADD COLUMN "
            "retry_flag INTEGER NOT NULL DEFAULT 0"
        )
    if "chosen_option" not in columns["sessions"]:
        connection.execute(
            "ALTER TABLE sessions ADD COLUMN chosen_option TEXT"
        )
    if "chosen_rank" not in columns["sessions"]:
        connection.execute(
            "ALTER TABLE sessions ADD COLUMN chosen_rank INTEGER"
        )
    if "chosen_is_top" not in columns["sessions"]:
        connection.execute(
            "ALTER TABLE sessions ADD COLUMN chosen_is_top INTEGER"
        )

    if "prompt_version" not in columns["chat_messages"]:
        connection.execute(
            "ALTER TABLE chat_messages ADD COLUMN prompt_version TEXT"
        )
    if "prompt_sha256" not in columns["chat_messages"]:
        connection.execute(
            "ALTER TABLE chat_messages ADD COLUMN prompt_sha256 TEXT"
        )
    if "model_version" not in columns["chat_messages"]:
        connection.execute(
            "ALTER TABLE chat_messages ADD COLUMN model_version TEXT"
        )
    if "provider" not in columns["chat_messages"]:
        connection.execute(
            "ALTER TABLE chat_messages ADD COLUMN provider TEXT"
        )

    if "provider" not in columns["advice_readings"]:
        connection.execute(
            "ALTER TABLE advice_readings ADD COLUMN provider TEXT"
        )
    if "ranker_provider" not in columns["advice_readings"]:
        connection.execute(
            "ALTER TABLE advice_readings ADD COLUMN ranker_provider TEXT"
        )

    if "provider" not in columns["extraction_results"]:
        connection.execute(
            "ALTER TABLE extraction_results ADD COLUMN provider TEXT"
        )

    _create_indexes_and_triggers(connection)
    connection.execute("PRAGMA user_version = 1")


def _canonical_pairs(rows: list[sqlite3.Row], label: str) -> list[tuple[str, int]]:
    """Every value of one column, rewritten to the canonical form.

    A value that cannot be read as a timestamp stops the migration with the
    table, the column and the row, and nothing is guessed.
    """
    pairs: list[tuple[str, int]] = []
    for row in rows:
        try:
            pairs.append((canonical_timestamp(row["value"]), row["key"]))
        except (TypeError, ValueError) as error:
            raise MigrationError(
                f"{label}: row {row['key']} holds {row['value']!r}, which is "
                f"not a timestamp this build can read ({error}). Nothing was "
                "changed. Fix that value by hand, then open the app again."
            ) from error
    return pairs


def _migration_2_canonical_timestamps(connection: sqlite3.Connection) -> None:
    """One timestamp format in every column, and the person's own day.

    Every stored timestamp becomes ``YYYY-MM-DDTHH:MM:SS.ffffffZ``: fixed width,
    UTC, six fractional digits, so text order is time order. ``observations``
    refuses updates by trigger, so the trigger is dropped for the rewrite and
    recreated identically at the end, inside the same transaction.
    """
    columns = _schema_columns(connection)
    if "client_tz" not in columns["sessions"]:
        connection.execute("ALTER TABLE sessions ADD COLUMN client_tz TEXT")
    if "local_date" not in columns["sessions"]:
        connection.execute("ALTER TABLE sessions ADD COLUMN local_date TEXT")

    connection.execute("DROP TRIGGER IF EXISTS observations_no_update")

    pairs = _canonical_pairs(
        connection.execute(
            "SELECT rowid AS key, created_at AS value FROM users"
        ).fetchall(),
        "users.created_at",
    )
    connection.executemany(
        "UPDATE users SET created_at = ? WHERE rowid = ?", pairs
    )

    pairs = _canonical_pairs(
        connection.execute(
            "SELECT rowid AS key, expires_at AS value FROM auth_sessions"
        ).fetchall(),
        "auth_sessions.expires_at",
    )
    connection.executemany(
        "UPDATE auth_sessions SET expires_at = ? WHERE rowid = ?", pairs
    )

    pairs = _canonical_pairs(
        connection.execute(
            "SELECT rowid AS key, created_at AS value FROM profile_descriptions"
        ).fetchall(),
        "profile_descriptions.created_at",
    )
    connection.executemany(
        "UPDATE profile_descriptions SET created_at = ? WHERE rowid = ?", pairs
    )

    pairs = _canonical_pairs(
        connection.execute(
            "SELECT rowid AS key, decision_date AS value FROM sessions"
        ).fetchall(),
        "sessions.decision_date",
    )
    connection.executemany(
        "UPDATE sessions SET decision_date = ? WHERE rowid = ?", pairs
    )

    pairs = _canonical_pairs(
        connection.execute(
            "SELECT rowid AS key, approval_date AS value FROM sessions "
            "WHERE approval_date IS NOT NULL"
        ).fetchall(),
        "sessions.approval_date",
    )
    connection.executemany(
        "UPDATE sessions SET approval_date = ? WHERE rowid = ?", pairs
    )

    pairs = _canonical_pairs(
        connection.execute(
            "SELECT rowid AS key, created_at AS value FROM chat_messages"
        ).fetchall(),
        "chat_messages.created_at",
    )
    connection.executemany(
        "UPDATE chat_messages SET created_at = ? WHERE rowid = ?", pairs
    )

    pairs = _canonical_pairs(
        connection.execute(
            "SELECT rowid AS key, created_at AS value FROM advice_readings"
        ).fetchall(),
        "advice_readings.created_at",
    )
    connection.executemany(
        "UPDATE advice_readings SET created_at = ? WHERE rowid = ?", pairs
    )

    pairs = _canonical_pairs(
        connection.execute(
            "SELECT rowid AS key, created_at AS value FROM extraction_results"
        ).fetchall(),
        "extraction_results.created_at",
    )
    connection.executemany(
        "UPDATE extraction_results SET created_at = ? WHERE rowid = ?", pairs
    )

    pairs = _canonical_pairs(
        connection.execute(
            "SELECT rowid AS key, created_at AS value FROM decision_embeddings"
        ).fetchall(),
        "decision_embeddings.created_at",
    )
    connection.executemany(
        "UPDATE decision_embeddings SET created_at = ? WHERE rowid = ?", pairs
    )

    pairs = _canonical_pairs(
        connection.execute(
            "SELECT observation_id AS key, created_at AS value FROM observations"
        ).fetchall(),
        "observations.created_at",
    )
    connection.executemany(
        "UPDATE observations SET created_at = ? WHERE rowid = ?", pairs
    )

    _create_indexes_and_triggers(connection)
    connection.execute("PRAGMA user_version = 2")


def _migration_3_quiz_answer_times(connection: sqlite3.Connection) -> None:
    """A quiz answer knows when it was given, and one answer per question.

    The time is backfilled from the earliest observation that points at the
    answer, which is when the scoring wrote it. Rows that never had an
    observation keep NULL: the real answer time is unknown and is not invented.
    """
    columns = _schema_columns(connection)
    if "created_at" not in columns["quiz_responses"]:
        connection.execute("ALTER TABLE quiz_responses ADD COLUMN created_at TEXT")

    connection.execute(
        """
        UPDATE quiz_responses
        SET created_at = (
            SELECT min(o.created_at)
            FROM observations o
            WHERE o.quiz_response_id = quiz_responses.quiz_response_id
        )
        WHERE created_at IS NULL
        """
    )

    pairs = _canonical_pairs(
        connection.execute(
            "SELECT rowid AS key, created_at AS value FROM quiz_responses "
            "WHERE created_at IS NOT NULL"
        ).fetchall(),
        "quiz_responses.created_at",
    )
    connection.executemany(
        "UPDATE quiz_responses SET created_at = ? WHERE rowid = ?", pairs
    )

    duplicates = connection.execute(
        """
        SELECT user_id || '|' || question_id AS value,
               count(*) AS n,
               group_concat(rowid) AS rows
        FROM quiz_responses
        GROUP BY user_id, question_id
        HAVING count(*) > 1
        """
    ).fetchall()
    if duplicates:
        raise MigrationError(
            "quiz_responses holds more than one answer to the same question for "
            "the same person, so the unique index cannot be created: "
            + _rows_listing(duplicates)
            + ". Nothing was changed. Remove the duplicates by hand, then open "
            "the app again."
        )

    connection.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_quiz_response_question
            ON quiz_responses(user_id, question_id)
        """
    )
    connection.execute("PRAGMA user_version = 3")


def _migration_4_retire_advisor_top_choice(connection: sqlite3.Connection) -> None:
    """Retire the advisor's own top-choice flag.

    ``chosen_is_top``, set at approval, carries the same meaning, so the column
    goes. SQLite could not drop a column before 3.35; on an older build the
    column stays behind, unused, and the README says so.
    """
    columns = _schema_columns(connection)["sessions"]
    if "advisor_top_choice" in columns:
        if sqlite3.sqlite_version_info >= (3, 35, 0):
            connection.execute(
                "ALTER TABLE sessions DROP COLUMN advisor_top_choice"
            )
    connection.execute("PRAGMA user_version = 4")


def _migration_5_consolidated_text_time(connection: sqlite3.Connection) -> None:
    """Say when the decision text stopped being the paragraph the person typed.

    ``context_paragraph`` is what they wrote and never changes. ``decision_text``
    is what the pipeline reads, and it equals the paragraph until the reading
    consolidates it. Rows approved before this column existed are backfilled
    from their approval date when the two texts differ; every other row stays
    NULL, because there is nothing to say.
    """
    columns = _schema_columns(connection)["sessions"]
    if "text_consolidated_at" not in columns:
        connection.execute(
            "ALTER TABLE sessions ADD COLUMN text_consolidated_at TEXT"
        )

    connection.execute(
        """
        UPDATE sessions
        SET text_consolidated_at = approval_date
        WHERE text_consolidated_at IS NULL
          AND status = 'approved'
          AND approval_date IS NOT NULL
          AND context_paragraph IS NOT NULL
          AND decision_text IS NOT NULL
          AND decision_text <> context_paragraph
        """
    )
    pairs = _canonical_pairs(
        connection.execute(
            "SELECT rowid AS key, text_consolidated_at AS value FROM sessions "
            "WHERE text_consolidated_at IS NOT NULL"
        ).fetchall(),
        "sessions.text_consolidated_at",
    )
    connection.executemany(
        "UPDATE sessions SET text_consolidated_at = ? WHERE rowid = ?", pairs
    )
    connection.execute("PRAGMA user_version = 5")


def _migration_6_notes_may_be_absent(connection: sqlite3.Connection) -> None:
    """``context_notes`` becomes nullable, so "none" is not an empty string.

    SQLite cannot drop NOT NULL in place, so the table is rebuilt with the same
    columns, checks and foreign keys, every row keeping its observation_id. The
    append-only triggers are recreated by the shared index helper afterwards.
    """
    columns = _schema_columns(connection)["observations"]
    not_null = {
        row["name"]: row["notnull"]
        for row in connection.execute("PRAGMA table_info(observations)")
    }
    if not not_null.get("context_notes"):
        connection.execute("PRAGMA user_version = 6")
        return

    connection.execute(
        """
        CREATE TABLE observations_rebuilt (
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
            context_notes TEXT,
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
        )
        """
    )
    connection.execute(
        """
        INSERT INTO observations_rebuilt (
            observation_id, user_id, extraction_result_id, quiz_response_id,
            trait_id, score, confidence, evidence_json,
            situational_factor_json, context_notes, source, created_at
        )
        SELECT
            observation_id, user_id, extraction_result_id, quiz_response_id,
            trait_id, score, confidence, evidence_json,
            situational_factor_json,
            CASE WHEN source = 'quiz' THEN NULL ELSE context_notes END,
            source, created_at
        FROM observations
        """
    )
    connection.execute("DROP TABLE observations")
    connection.execute(
        "ALTER TABLE observations_rebuilt RENAME TO observations"
    )
    connection.execute(
        """
        UPDATE sqlite_sequence
        SET seq = (SELECT max(observation_id) FROM observations)
        WHERE name = 'observations'
        """
    )
    _create_indexes_and_triggers(connection)

    broken = connection.execute("PRAGMA foreign_key_check").fetchall()
    if broken:
        raise MigrationError(
            "rebuilding observations left rows that no longer point at their "
            f"parent ({len(broken)} rows). Nothing was changed."
        )
    connection.execute("PRAGMA user_version = 6")


def _migration_7_evidence_origin(connection: sqlite3.Connection) -> None:
    """Record where a trait's stored evidence came from.

    The model's quotes are kept exactly as it wrote them, next to a verdict:
    ``model`` all quotes kept, ``partial`` some dropped, ``fallback`` none
    survived and a sentence of the decision was substituted, ``none`` the trait
    had no score. Rows stored before this stay NULL.
    """
    columns = _schema_columns(connection)["observations"]
    if "evidence_origin" not in columns:
        connection.execute(
            "ALTER TABLE observations ADD COLUMN evidence_origin TEXT CHECK ("
            "evidence_origin IN ('model', 'partial', 'fallback', 'none'))"
        )
    if "model_evidence_json" not in columns:
        connection.execute(
            "ALTER TABLE observations ADD COLUMN model_evidence_json TEXT"
        )
    connection.execute("PRAGMA user_version = 7")


def _migration_8_login_attempts(connection: sqlite3.Connection) -> None:
    """One row per failed sign-in, so the limit works across processes."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS login_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key TEXT NOT NULL,
            attempted_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS login_attempts_by_key
            ON login_attempts(key, attempted_at)
        """
    )
    connection.execute("PRAGMA user_version = 8")


def _migration_9_token_lifetime(connection: sqlite3.Connection) -> None:
    """Give every stored token a login time, and cap what it can outlive.

    Existing rows get the migration time as their login time: the real one is
    unknown and is not guessed backwards. Their expiry is then capped so an old
    year-long token cannot outlive the new rule.
    """
    columns = _schema_columns(connection)["auth_sessions"]
    if "issued_at" not in columns:
        connection.execute("ALTER TABLE auth_sessions ADD COLUMN issued_at TEXT")

    now = datetime.now(timezone.utc)
    connection.execute(
        "UPDATE auth_sessions SET issued_at = ? WHERE issued_at IS NULL",
        (canonical_timestamp(now),),
    )
    connection.execute("PRAGMA user_version = 9")


# One entry per version: _MIGRATIONS[n] turns version n-1 into version n, and
# is responsible for setting PRAGMA user_version = n before it returns.
_MIGRATIONS = {
    1: _migration_1_to_e8dbb3c,
    2: _migration_2_canonical_timestamps,
    3: _migration_3_quiz_answer_times,
    4: _migration_4_retire_advisor_top_choice,
    5: _migration_5_consolidated_text_time,
    6: _migration_6_notes_may_be_absent,
    7: _migration_7_evidence_origin,
    8: _migration_8_login_attempts,
    9: _migration_9_token_lifetime,
}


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
        # One connection per request means two requests can write at once, so a
        # second writer waits its turn instead of failing outright.
        self.connection.execute("PRAGMA busy_timeout = 5000")
        # The version is read before anything is written: a file from a newer
        # build is closed untouched, and an older one is backed up before its
        # first migration.
        self._upgrade_schema(database)
        if database != ":memory:":
            # WAL lets a reader and a writer work at the same time.
            self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.execute("PRAGMA synchronous = NORMAL")

    def schema_version(self) -> int:
        """The schema version the database itself carries."""
        return int(self.connection.execute("PRAGMA user_version").fetchone()[0])

    def _upgrade_schema(self, database: str) -> None:
        version = self.schema_version()
        if version > SCHEMA_VERSION:
            self.connection.close()
            raise SchemaTooNewError(
                "this database was written by a newer version of Decision "
                f"Mirror (schema version {version}; this build understands "
                f"{SCHEMA_VERSION}). It was not touched. Use the newer build, "
                "or point DM_DATABASE_PATH at another file."
            )
        if version == SCHEMA_VERSION:
            return
        if database != ":memory:" and self._has_tables():
            self._back_up_before_migration(database, version)
        self._run_migrations(version)

    def _has_tables(self) -> bool:
        row = self.connection.execute(
            "SELECT count(*) FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchone()
        return int(row[0]) > 0

    def _back_up_before_migration(self, database: str, version: int) -> None:
        """Copy the file once, before the first migration that changes it.

        SQLite's own backup API is used rather than a file copy, so a database
        still in WAL mode is copied with everything committed in it. An
        existing backup is never overwritten: the oldest copy is the safest.
        """
        path = Path(database).expanduser()
        backup = path.with_name(f"{path.name}.bak-v{version}")
        if backup.exists():
            return
        destination = sqlite3.connect(str(backup))
        try:
            self.connection.backup(destination)
        finally:
            destination.close()

    def _run_migrations(self, from_version: int) -> None:
        """Run every pending migration and move the version with it.

        The whole upgrade is one transaction, the version bump included, so a
        migration that fails leaves the file exactly as it was.
        """
        self.connection.execute("BEGIN")
        try:
            self._create_schema()
            for target in range(from_version + 1, SCHEMA_VERSION + 1):
                _MIGRATIONS[target](self.connection)
                if self.schema_version() != target:
                    raise MigrationError(
                        f"migration {target} did not set the schema version to "
                        f"{target}; the database was left unchanged"
                    )
            self.connection.commit()
        except MigrationError:
            self.connection.rollback()
            raise
        except Exception as error:  # noqa: BLE001 - the message is the report
            self.connection.rollback()
            raise MigrationError(
                "the database could not be upgraded from schema version "
                f"{from_version} to {SCHEMA_VERSION} and was left unchanged: "
                f"{type(error).__name__}: {error}"
            ) from error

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
            (
                user_id,
                description,
                prompt_version,
                canonical_timestamp(created_at),
            ),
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
        """Create the tables a database needs, all of them, if they are absent.

        One literal statement per table, executed one by one inside the
        migration transaction: executescript() commits the open transaction
        first, which would let these tables outlive a migration that fails and
        is rolled back. Indexes, triggers and the columns added over time
        belong to the migrations, so a database created here and one upgraded
        from an older build end up identical.
        """
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                            user_id TEXT PRIMARY KEY,
                            created_at TEXT NOT NULL,
                            password_hash TEXT,
                            email TEXT
                        )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS auth_sessions (
                            token_hash TEXT PRIMARY KEY,
                            user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                            expires_at TEXT NOT NULL,
                            issued_at TEXT
                        )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS profile_descriptions (
                            user_id TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
                            description TEXT NOT NULL,
                            prompt_version TEXT,
                            created_at TEXT NOT NULL
                        )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS account_deletion_marker (
                            user_id TEXT PRIMARY KEY
                        )
            """
        )
        self.connection.execute(
            """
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
                            retry_flag INTEGER NOT NULL DEFAULT 0,
                            synthetic INTEGER NOT NULL DEFAULT 0,
                            client_tz TEXT,
                            local_date TEXT,
                            text_consolidated_at TEXT,
                            FOREIGN KEY (user_id)
                                REFERENCES users(user_id)
                                ON DELETE CASCADE
                        )
            """
        )
        self.connection.execute(
            """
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
                        )
            """
        )
        self.connection.execute(
            """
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
                        )
            """
        )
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
                            provider TEXT,
                            ranker_provider TEXT,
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
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS quiz_responses (
                            quiz_response_id TEXT PRIMARY KEY,
                            user_id TEXT NOT NULL,
                            question_id TEXT NOT NULL,
                            selected_answer TEXT NOT NULL,
                            created_at TEXT,
                            FOREIGN KEY (user_id)
                                REFERENCES users(user_id)
                                ON DELETE CASCADE
                        )
            """
        )
        self.connection.execute(
            """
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
                        )
            """
        )
        self.connection.execute(
            """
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
                            context_notes TEXT,
                            evidence_origin TEXT CHECK (
                                evidence_origin IN (
                                    'model', 'partial', 'fallback', 'none'
                                )
                            ),
                            model_evidence_json TEXT,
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
                        )
            """
        )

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
            (user_id, canonical_timestamp(created_at)),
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
        consolidated_at: str | None = None,
    ) -> None:
        """Replace the decision text of this user's pending session."""
        session = self._require_session(user_id, decision_id)
        if session["status"] != "pending":
            raise ValueError("Only pending sessions can change their decision text")
        if not decision_text.strip():
            raise ValueError("decision_text must not be blank")
        self.connection.execute(
            "UPDATE sessions SET decision_text = ?, text_consolidated_at = ? "
            "WHERE user_id = ? AND decision_id = ?",
            (
                decision_text,
                (
                    canonical_timestamp(consolidated_at)
                    if consolidated_at is not None
                    else None
                ),
                user_id,
                decision_id,
            ),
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
                (user_id, canonical_timestamp(created_at), email.strip().casefold(), password_hash),
            )
            self._commit()
        except sqlite3.IntegrityError as error:
            self.connection.rollback()
            raise ValueError("Account could not be created") from error

    def get_account_by_email(self, email: str) -> dict | None:
        row = self.connection.execute("SELECT user_id FROM users WHERE email = ? COLLATE NOCASE", (email.strip().casefold(),)).fetchone()
        return dict(row) if row else None

    def save_auth_session(
        self,
        token: str,
        user_id: str,
        expires_at: str,
        issued_at: str | None = None,
    ) -> None:
        self._require_user(user_id)
        self.connection.execute(
            "INSERT INTO auth_sessions(token_hash, user_id, expires_at, issued_at) "
            "VALUES (?, ?, ?, ?)",
            (
                self._auth_token_hash(token),
                user_id,
                canonical_timestamp(expires_at),
                canonical_timestamp(issued_at) if issued_at else None,
            ),
        )
        self._commit()

    def get_auth_session_user(
        self,
        token: str,
        now: str,
        idle_seconds: int | None = None,
        cap_seconds: int | None = None,
    ) -> str | None:
        """The token's user, renewing the token on the way.

        A token ends after ``idle_seconds`` without a request and can never
        outlive ``cap_seconds`` from its login. Renewal writes only when it
        would move the expiry by more than five minutes, so an active session
        does not make the database write on every request.
        """
        moment = parse_timestamp(now)
        row = self.connection.execute(
            "SELECT user_id, expires_at, issued_at FROM auth_sessions "
            "WHERE token_hash = ?",
            (self._auth_token_hash(token),),
        ).fetchone()
        if row is None:
            return None

        expires = parse_timestamp(row["expires_at"])
        issued = (
            parse_timestamp(row["issued_at"])
            if row["issued_at"] is not None
            else None
        )
        # An expired token is never revived, whatever this request could do.
        if moment >= expires:
            return None
        if issued is not None and cap_seconds is not None:
            if moment >= issued + timedelta(seconds=cap_seconds):
                return None

        if idle_seconds is not None:
            renewed = moment + timedelta(seconds=idle_seconds)
            if issued is not None and cap_seconds is not None:
                renewed = min(
                    renewed, issued + timedelta(seconds=cap_seconds)
                )
            if renewed >= expires + _RENEWAL_WRITE_INTERVAL:
                self.connection.execute(
                    "UPDATE auth_sessions SET expires_at = ? "
                    "WHERE token_hash = ?",
                    (canonical_timestamp(renewed), self._auth_token_hash(token)),
                )
                self._commit()
        return row["user_id"]

    def purge_expired_auth_sessions(self, now: str) -> int:
        """Drop the tokens that have already ended."""
        cursor = self.connection.execute(
            "DELETE FROM auth_sessions WHERE expires_at <= ?",
            (canonical_timestamp(now),),
        )
        self._commit()
        return cursor.rowcount

    # ---- sign-in attempts, for the throttle

    def record_login_attempt(self, key: str, at: str) -> None:
        self.connection.execute(
            "INSERT INTO login_attempts(key, attempted_at) VALUES (?, ?)",
            (key, canonical_timestamp(at)),
        )
        self._commit()

    def count_login_attempts(self, key: str, since: str) -> int:
        row = self.connection.execute(
            "SELECT count(*) FROM login_attempts "
            "WHERE key = ? AND attempted_at >= ?",
            (key, canonical_timestamp(since)),
        ).fetchone()
        return int(row[0])

    def clear_login_attempts(self, key: str) -> None:
        self.connection.execute(
            "DELETE FROM login_attempts WHERE key = ?", (key,)
        )
        self._commit()

    def purge_login_attempts(self, before: str) -> int:
        cursor = self.connection.execute(
            "DELETE FROM login_attempts WHERE attempted_at < ?",
            (canonical_timestamp(before),),
        )
        self._commit()
        return cursor.rowcount

    def create_session(
        self,
        user_id: str,
        decision_id: str,
        session_id: str,
        decision_text: str,
        decision_date: str,
        approval_date: str | None,
        status: str,
        retry_flag: bool,
        synthetic: bool,
        name: str | None = None,
        context_paragraph: str | None = None,
        options: list[str] | None = None,
        client_tz: str | None = None,
        local_date: str | None = None,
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

        decision_dt = parse_timestamp(decision_date)

        approval_dt = (
            parse_timestamp(approval_date)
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
                retry_flag,
                synthetic,
                client_tz,
                local_date
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                canonical_timestamp(decision_dt),
                canonical_timestamp(approval_dt)
                if approval_dt is not None
                else None,
                status,
                1 if retry_flag else 0,
                1 if synthetic else 0,
                validate_time_zone(client_tz) if client_tz else None,
                local_date,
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
            client_tz=row["client_tz"],
            local_date=row["local_date"],
            text_consolidated_at=row["text_consolidated_at"],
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
            approval_dt = parse_timestamp(
                approval_date
            )

            decision_dt = parse_timestamp(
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
                    canonical_timestamp(approval_dt)
                    if approval_dt is not None
                    else None
                ),
                user_id,
                decision_id,
            ),
        )

        self._commit()

    def approve_session_if_pending(
        self,
        user_id: str,
        decision_id: str,
        approval_date: str,
    ) -> bool:
        """Approve only if this row is still pending; say whether this call won.

        Two processes can pass the pending check at the same time. The
        transition is what settles it: the winner's UPDATE matches one row, the
        loser's matches none and carries on as an idempotent approve.
        """
        cursor = self.connection.execute(
            """
            UPDATE sessions
            SET status = 'approved', approval_date = ?
            WHERE user_id = ? AND decision_id = ? AND status = 'pending'
            """,
            (canonical_timestamp(approval_date), user_id, decision_id),
        )
        self._commit()
        return cursor.rowcount == 1

    def update_session_flags(
        self,
        user_id: str,
        decision_id: str,
        retry_flag: bool | None = None,
    ) -> None:
        self._require_user(user_id)
        self._require_session(
            user_id,
            decision_id,
        )

        if retry_flag is not None:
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
                canonical_timestamp(embedding.created_at),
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
                canonical_timestamp(created_at),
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
                canonical_timestamp(created_at),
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
        created_at: str | None = None,
    ) -> None:
        self._require_user(user_id)

        self.connection.execute(
            """
            INSERT INTO quiz_responses (
                quiz_response_id,
                user_id,
                question_id,
                selected_answer,
                created_at
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                quiz_response_id,
                user_id,
                question_id,
                selected_answer,
                (
                    canonical_timestamp(created_at)
                    if created_at is not None
                    else None
                ),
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
                created_at,
                evidence_origin,
                model_evidence_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                canonical_timestamp(created_at),
                observation.evidence_origin,
                (
                    json.dumps(observation.model_evidence)
                    if observation.model_evidence is not None
                    else None
                ),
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
        created_at: str | None = None,
    ) -> None:
        """Store one extraction and its observations, all of them or none.

        A second process that stores the same decision first makes this raise
        IntegrityError; the rows written so far are rolled back so nothing
        half-written is left behind.
        """
        try:
            self._save_extraction_result(
                user_id, decision_id, result, provider, created_at
            )
        except sqlite3.IntegrityError:
            self.connection.rollback()
            raise

    def _save_extraction_result(
        self,
        user_id: str,
        decision_id: str,
        result: ExtractionResult,
        provider: str | None = None,
        created_at: str | None = None,
    ) -> None:
        session = self._require_session(
            user_id,
            decision_id,
        )

        # The caller's clock, not the wall clock: one approval has one time, and
        # a test that moves the clock sees it here too.
        stamped_at = canonical_timestamp(
            created_at if created_at is not None else datetime.now(timezone.utc)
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
                stamped_at,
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
                        created_at,
                        evidence_origin,
                        model_evidence_json
                    )
                    VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, 'decision', ?, ?, ?)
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
                        stamped_at,
                        trait.evidence_origin,
                        (
                            json.dumps(trait.model_evidence)
                            if trait.model_evidence is not None
                            else None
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
