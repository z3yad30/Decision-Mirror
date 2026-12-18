"""One timestamp shape everywhere, and the person's own calendar day."""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone

import pytest

from decision_mirror.app import services
from decision_mirror.app.schemas import OpenSessionRequest
from decision_mirror.common.config import Settings
from decision_mirror.common.models import (
    TRAIT_NAMES,
    DecisionEmbedding,
    ExtractionResult,
    ExtractionTrait,
    ExtractionValidation,
    TraitId,
)
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.retrieval.embedder import FakeEmbedder
from decision_mirror.sessions.approval import ApprovalPipeline
from decision_mirror.storage.sqlite_store import (
    SCHEMA_VERSION,
    MigrationError,
    SQLiteStore,
)
from decision_mirror.storage.timeutil import (
    canonical_timestamp,
    decision_day,
    local_date_in,
    parse_timestamp,
    validate_time_zone,
)

CANONICAL = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")


def six_traits(text=None):
    """One scored trait and five the decision said nothing about."""
    text = DECISION_TEXT if text is None else text
    traits = [
        ExtractionTrait(
            trait_id=TraitId.T01,
            trait_name=TRAIT_NAMES[TraitId.T01],
            score=0.5,
            confidence=0.4,
            evidence=[text],
            context_notes="A note.",
        )
    ]
    for trait_id in (TraitId.T02, TraitId.T03, TraitId.T04, TraitId.T05, TraitId.T06):
        traits.append(
            ExtractionTrait(
                trait_id=trait_id,
                trait_name=TRAIT_NAMES[trait_id],
                score=None,
                confidence=0.0,
                evidence=[],
                context_notes="The decision said nothing about this.",
            )
        )
    return traits
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
DECISION_TEXT = "I compared the offer with my current role and chose the new one."


# --- the format itself ---------------------------------------------------------


def test_the_canonical_form_is_fixed_width_utc_with_six_digits():
    assert (
        canonical_timestamp("2026-11-20T14:00:00+00:00")
        == "2026-11-20T14:00:00.000000Z"
    )
    assert (
        canonical_timestamp(datetime(2026, 11, 20, 16, 0, tzinfo=timezone.utc))
        == "2026-11-20T16:00:00.000000Z"
    )
    assert canonical_timestamp("2026-11-20T14:00:00.500000Z") == (
        "2026-11-20T14:00:00.500000Z"
    )


def test_a_timestamp_without_a_zone_is_refused_not_assumed():
    with pytest.raises(ValueError, match="no UTC offset"):
        canonical_timestamp(datetime(2026, 11, 20, 14, 0))
    with pytest.raises(ValueError, match="no UTC offset"):
        canonical_timestamp("2026-11-20T14:00:00")
    with pytest.raises(ValueError, match="no UTC offset"):
        parse_timestamp("2026-11-20")


def test_text_order_is_time_order():
    earlier = canonical_timestamp("2026-11-20T14:00:00Z")
    later = canonical_timestamp("2026-11-20T14:00:01Z")
    assert earlier < later
    # The old shapes did not sort this way: "Z" sorts after "+00:00".
    assert "2026-11-20T14:00:00Z" > "2026-11-20T14:00:00+00:00"


def test_a_known_zone_is_accepted_and_an_unknown_one_is_refused():
    assert validate_time_zone("Africa/Cairo") == "Africa/Cairo"
    with pytest.raises(ValueError, match="not a known time zone"):
        validate_time_zone("Cairo/Egypt")
    with pytest.raises(ValueError, match="cannot be blank"):
        validate_time_zone("   ")


def test_the_local_day_comes_from_the_zone_and_falls_back_to_utc():
    # 22:30 UTC on the 17th is 00:30 on the 18th in Cairo.
    instant = "2026-12-17T22:30:00Z"
    assert local_date_in(instant, "Africa/Cairo") == "2026-12-18"
    assert decision_day(instant, "2026-12-18") == "2026-12-18"
    assert decision_day(instant, None) == "2026-12-17"


# --- every write path ----------------------------------------------------------


def _stored(store, table, column):
    rows = store.connection.execute(
        f"SELECT {column} AS value FROM {table} WHERE {column} IS NOT NULL"
    ).fetchall()
    return [row["value"] for row in rows]


def test_every_timestamp_column_is_written_in_the_canonical_shape(tmp_path):
    store = SQLiteStore(str(tmp_path / "shapes.db"))
    try:
        store.create_account(
            "U001", "Person@Example.com", "hash", "2026-12-01T10:00:00Z"
        )
        store.save_auth_session(
            "token", "U001", "2026-12-02T10:00:00+00:00"
        )
        store.save_profile_description(
            "U001", "A paragraph.", "v1", "2026-12-03T10:00:00+00:00"
        )
        store.create_session(
            user_id="U001",
            decision_id="D001",
            session_id="S001",
            decision_text=DECISION_TEXT,
            decision_date="2026-11-20T14:00:00+00:00",
            approval_date="2026-11-21T15:00:00+00:00",
            status="approved",
            retry_flag=False,
            synthetic=False,
            context_paragraph=DECISION_TEXT,
            options=["Take it", "Leave it"],
            client_tz="Africa/Cairo",
            local_date="2026-11-20",
        )
        store.append_chat_message(
            "U001", "S001", "msg-000000-abc", "user", "I am torn.",
            "2026-11-20T16:00:00+00:00",
        )
        store.save_embedding(
            DecisionEmbedding(
                decision_id="D001",
                user_id="U001",
                model_version="fake-v1",
                dim=4,
                vector=[0.1, 0.2, 0.3, 0.4],
                source_text_sha256="a" * 64,
                created_at=datetime(2026, 11, 21, 15, 0, tzinfo=timezone.utc),
            )
        )
        store.save_extraction_result(
            "U001",
            "D001",
            ExtractionResult(
                decision_id="D001",
                extraction_status="success",
                traits=six_traits(),
                prompt_version="2.0",
                prompt_sha256="b" * 64,
                model_version="test-model",
                error=None,
                validation=ExtractionValidation(
                    schema_valid=True, semantic_valid=True, warnings=[]
                ),
            ),
            created_at="2026-11-21T15:00:00+00:00",
        )

        for table, column in (
            ("users", "created_at"),
            ("auth_sessions", "expires_at"),
            ("profile_descriptions", "created_at"),
            ("sessions", "decision_date"),
            ("sessions", "approval_date"),
            ("chat_messages", "created_at"),
            ("decision_embeddings", "created_at"),
            ("extraction_results", "created_at"),
            ("observations", "created_at"),
        ):
            values = _stored(store, table, column)
            assert values, f"{table}.{column} has no rows to check"
            for value in values:
                assert CANONICAL.match(value), f"{table}.{column}: {value!r}"
    finally:
        store.close()


def test_a_naive_timestamp_is_refused_by_the_store(tmp_path):
    store = SQLiteStore(str(tmp_path / "naive.db"))
    try:
        with pytest.raises(ValueError, match="no UTC offset"):
            store.create_user("U001", "2026-12-01T10:00:00")
    finally:
        store.close()


# --- migration 2 ---------------------------------------------------------------

_OLD_SHAPES = """
CREATE TABLE users (
    user_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    password_hash TEXT,
    email TEXT
);
CREATE TABLE auth_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
CREATE TABLE profile_descriptions (
    user_id TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    description TEXT NOT NULL,
    prompt_version TEXT,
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
    status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected')),
    advisor_top_choice INTEGER,
    retry_flag INTEGER NOT NULL DEFAULT 0,
    synthetic INTEGER NOT NULL DEFAULT 0,
    chosen_option TEXT, chosen_rank INTEGER, chosen_is_top INTEGER,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);
CREATE TABLE chat_messages (
    message_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user','system')),
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    prompt_version TEXT, prompt_sha256 TEXT, model_version TEXT, provider TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);
CREATE TABLE advice_readings (
    reading_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, session_id TEXT NOT NULL,
    chat_message_id TEXT NOT NULL, pattern TEXT NOT NULL, tension TEXT NOT NULL,
    ranking_json TEXT NOT NULL,
    ranking_status TEXT NOT NULL CHECK (ranking_status IN ('ranked','failed')),
    basis_json TEXT NOT NULL, payload_json TEXT NOT NULL,
    advisor_prompt_version TEXT, advisor_prompt_sha256 TEXT,
    ranker_prompt_version TEXT, ranker_prompt_sha256 TEXT, model_version TEXT,
    created_at TEXT NOT NULL, provider TEXT, ranker_provider TEXT,
    FOREIGN KEY (chat_message_id) REFERENCES chat_messages(message_id) ON DELETE CASCADE,
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);
CREATE TABLE extraction_results (
    decision_id TEXT PRIMARY KEY, session_id TEXT NOT NULL UNIQUE,
    user_id TEXT NOT NULL, extraction_status TEXT NOT NULL,
    prompt_version TEXT NOT NULL, prompt_sha256 TEXT NOT NULL,
    model_version TEXT NOT NULL, error_type TEXT, error_message TEXT,
    schema_valid INTEGER, semantic_valid INTEGER, warnings_json TEXT,
    created_at TEXT NOT NULL, provider TEXT,
    FOREIGN KEY (decision_id) REFERENCES sessions(decision_id) ON DELETE CASCADE,
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);
CREATE TABLE observations (
    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    extraction_result_id TEXT,
    quiz_response_id TEXT,
    trait_id TEXT NOT NULL,
    score REAL,
    confidence REAL NOT NULL,
    evidence_json TEXT NOT NULL,
    situational_factor_json TEXT,
    context_notes TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('quiz','decision')),
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
    FOREIGN KEY (extraction_result_id) REFERENCES extraction_results(decision_id) ON DELETE CASCADE,
    FOREIGN KEY (quiz_response_id) REFERENCES quiz_responses(quiz_response_id) ON DELETE CASCADE
);
CREATE TABLE quiz_responses (
    quiz_response_id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
    question_id TEXT NOT NULL, selected_answer TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);
CREATE TABLE decision_embeddings (
    decision_id TEXT NOT NULL, model_version TEXT NOT NULL, user_id TEXT NOT NULL,
    dim INTEGER NOT NULL, vector BLOB NOT NULL, source_text_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (decision_id, model_version),
    FOREIGN KEY (decision_id) REFERENCES sessions(decision_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);
CREATE TABLE account_deletion_marker (user_id TEXT PRIMARY KEY);
CREATE UNIQUE INDEX uq_decision_observation
    ON observations(extraction_result_id, trait_id)
    WHERE extraction_result_id IS NOT NULL;
CREATE TRIGGER observations_no_update
BEFORE UPDATE ON observations
BEGIN
    SELECT RAISE(ABORT, 'observations are append-only');
END;

INSERT INTO users VALUES ('U001', '2026-12-01T10:00:00Z', 'h', 'a@example.com');
INSERT INTO auth_sessions VALUES ('t1', 'U001', '2027-12-01T10:00:00+00:00');
INSERT INTO profile_descriptions VALUES ('U001', 'A paragraph.', 'v1', '2026-12-03T10:00:00+00:00');
INSERT INTO sessions (decision_id, session_id, user_id, decision_text, decision_date,
    approval_date, status, advisor_top_choice, retry_flag, synthetic)
VALUES ('D001', 'S001', 'U001', 'The decision.', '2026-11-20T14:00:00+00:00',
    '2026-11-21T15:00:00+00:00', 'approved', NULL, 0, 0);
INSERT INTO chat_messages VALUES ('m1', 'S001', 'U001', 'user', 'I am torn.',
    '2026-11-20T16:00:00.123456+00:00', NULL, NULL, NULL, NULL);
INSERT INTO extraction_results VALUES ('D001', 'S001', 'U001', 'success',
    '2.0', 'cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc',
    'model', NULL, NULL, 1, 1, '[]',
    '2026-11-21T15:00:00.500000+00:00', NULL);
INSERT INTO observations (user_id, extraction_result_id, trait_id, score, confidence,
    evidence_json, context_notes, source, created_at)
VALUES ('U001', 'D001', 'T01', 0.5, 0.4, '["The decision."]', 'A note.', 'decision',
    '2026-11-21T15:00:00+00:00');
"""


def _old_database(path):
    connection = sqlite3.connect(path)
    connection.executescript(_OLD_SHAPES)
    connection.execute("PRAGMA user_version = 1")
    connection.commit()
    connection.close()


def test_migration_2_gives_every_column_one_shape(tmp_path):
    path = str(tmp_path / "old_shapes.db")
    _old_database(path)

    store = SQLiteStore(path)
    try:
        assert store.schema_version() == SCHEMA_VERSION
        for table, column in (
            ("users", "created_at"),
            ("auth_sessions", "expires_at"),
            ("profile_descriptions", "created_at"),
            ("sessions", "decision_date"),
            ("sessions", "approval_date"),
            ("chat_messages", "created_at"),
            ("extraction_results", "created_at"),
            ("observations", "created_at"),
        ):
            for value in _stored(store, table, column):
                assert CANONICAL.match(value), f"{table}.{column}: {value!r}"
        # The row keeps its meaning, and the append-only trigger is back.
        session = store.get_session("U001", "D001")
        assert session is not None
        assert session.decision_date == datetime(
            2026, 11, 20, 14, 0, tzinfo=timezone.utc
        )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store.connection.execute("UPDATE observations SET score = 0.9")
        # Old rows have no zone and no local day, and nothing is invented.
        assert session.client_tz is None
        assert session.local_date is None
    finally:
        store.close()


def test_migration_2_refuses_a_value_it_cannot_read(tmp_path):
    path = str(tmp_path / "broken_value.db")
    _old_database(path)
    connection = sqlite3.connect(path)
    connection.execute(
        "UPDATE chat_messages SET created_at = 'last tuesday' WHERE message_id = 'm1'"
    )
    connection.commit()
    connection.close()
    before = open(path, "rb").read()

    with pytest.raises(MigrationError) as caught:
        SQLiteStore(path)

    message = str(caught.value)
    assert "chat_messages.created_at" in message
    assert "last tuesday" in message
    assert open(path, "rb").read() == before


# --- one clock reading per approval (F12) --------------------------------------


def test_one_approval_has_one_time_everywhere(tmp_path):
    store = SQLiteStore(str(tmp_path / "clock.db"))
    store.create_user("U001", "2026-12-01T10:00:00Z")
    store.create_session(
        user_id="U001",
        decision_id="D001",
        session_id="S001",
        decision_text=DECISION_TEXT,
        decision_date="2026-11-20T10:00:00Z",
        approval_date=None,
        status="pending",
        retry_flag=False,
        synthetic=False,
        context_paragraph=DECISION_TEXT,
    )
    pipeline = ApprovalPipeline(
        store=store,
        client=MockClient(),
        prompt="Test extraction prompt.",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
        embedder=FakeEmbedder(dim=8),
        settings=Settings(),
        clock=lambda: NOW,
    )
    try:
        pipeline.approve("U001", "D001")

        session = store.get_session("U001", "D001")
        assert session is not None
        assert session.approval_date == NOW
        extraction_at = store.connection.execute(
            "SELECT created_at FROM extraction_results WHERE decision_id = 'D001'"
        ).fetchone()[0]
        observation_times = {
            row[0]
            for row in store.connection.execute(
                "SELECT created_at FROM observations WHERE extraction_result_id = 'D001'"
            )
        }
        assert extraction_at == canonical_timestamp(NOW)
        assert observation_times == {canonical_timestamp(NOW)}
        assert canonical_timestamp(session.approval_date) == extraction_at
    finally:
        store.close()


# --- the person's own day (D2) -------------------------------------------------


def _add_observation(store, decision_id, moment):
    """One scored trait, so the session shows up in the history."""
    store.save_extraction_result(
        "U001",
        decision_id,
        ExtractionResult(
            decision_id=decision_id,
            extraction_status="success",
            traits=six_traits(),
            prompt_version="2.0",
            prompt_sha256="b" * 64,
            model_version="test-model",
            error=None,
            validation=ExtractionValidation(
                schema_valid=True, semantic_valid=True, warnings=[]
            ),
        ),
        created_at=canonical_timestamp(moment),
    )


def test_a_decision_after_midnight_in_cairo_is_stored_on_the_previous_utc_day(
    tmp_path, monkeypatch
):
    store = SQLiteStore(str(tmp_path / "days.db"))
    store.create_user("U001", "2026-12-01T10:00:00Z")
    monkeypatch.setattr(
        services, "_service_store", lambda: store, raising=False
    )
    monkeypatch.setattr(
        services,
        "_clock",
        lambda: datetime(2026, 12, 17, 22, 30, tzinfo=timezone.utc),
    )
    try:
        response = services.open_session(
            "U001",
            OpenSessionRequest(
                context_paragraph=DECISION_TEXT,
                options=["Take it", "Leave it"],
                timezone="Africa/Cairo",
            ),
        )
        session = store.get_session("U001", response.decision_id)
        assert session is not None
        assert session.client_tz == "Africa/Cairo"
        # 22:30 UTC on the 17th is 00:30 on the 18th in Cairo.
        assert session.local_date == "2026-12-18"
        assert session.decision_date.date().isoformat() == "2026-12-17"
    finally:
        store.close()


def test_two_decisions_on_two_cairo_days_count_as_two_days(tmp_path, monkeypatch):
    store = SQLiteStore(str(tmp_path / "two_days.db"))
    store.create_user("U001", "2026-12-01T10:00:00Z")
    monkeypatch.setattr(services, "_service_store", lambda: store, raising=False)
    try:
        for index, moment in enumerate(
            (
                datetime(2026, 12, 17, 22, 30, tzinfo=timezone.utc),
                datetime(2026, 12, 18, 22, 30, tzinfo=timezone.utc),
            )
        ):
            monkeypatch.setattr(services, "_clock", lambda moment=moment: moment)
            services.open_session(
                "U001",
                OpenSessionRequest(
                    context_paragraph=DECISION_TEXT,
                    options=["Take it", "Leave it"],
                    timezone="Africa/Cairo",
                ),
            )
            session = store.list_sessions("U001")[-1]
            store.update_session_status(
                "U001", session.decision_id, "approved",
                canonical_timestamp(moment),
            )
            _add_observation(store, session.decision_id, moment)

        days = {
            entry.observed_local_date
            for entry in services.get_history("U001", "all").entries
        }
        # Both instants are on the 17th and 18th UTC, but the person lived the
        # 18th and the 19th; the local day is what counts.
        assert days == {"2026-12-18", "2026-12-19"}
    finally:
        store.close()


def test_a_session_without_a_zone_keeps_nulls_and_falls_back_to_the_utc_day(
    tmp_path, monkeypatch
):
    store = SQLiteStore(str(tmp_path / "no_zone.db"))
    store.create_user("U001", "2026-12-01T10:00:00Z")
    monkeypatch.setattr(services, "_service_store", lambda: store, raising=False)
    monkeypatch.setattr(
        services,
        "_clock",
        lambda: datetime(2026, 12, 17, 22, 30, tzinfo=timezone.utc),
    )
    try:
        response = services.open_session(
            "U001",
            OpenSessionRequest(
                context_paragraph=DECISION_TEXT,
                options=["Take it", "Leave it"],
            ),
        )
        session = store.get_session("U001", response.decision_id)
        assert session is not None
        assert session.client_tz is None
        assert session.local_date is None
        assert response.local_date is None
        store.update_session_status(
            "U001", response.decision_id, "approved",
            canonical_timestamp("2026-12-17T23:00:00Z"),
        )
        _add_observation(
            store, response.decision_id, datetime(2026, 12, 17, 23, 0, tzinfo=timezone.utc)
        )
        entries = services.get_history("U001", "all").entries
        # One entry per stored observation, and every one of them on the UTC day.
        assert {entry.observed_local_date for entry in entries} == {"2026-12-17"}
    finally:
        store.close()


def test_a_blank_time_zone_still_opens_the_session(tmp_path, monkeypatch):
    store = SQLiteStore(str(tmp_path / "blank_zone.db"))
    store.create_user("U001", "2026-12-01T10:00:00Z")
    monkeypatch.setattr(services, "_service_store", lambda: store, raising=False)
    monkeypatch.setattr(
        services,
        "_clock",
        lambda: datetime(2026, 12, 17, 22, 30, tzinfo=timezone.utc),
    )
    try:
        response = services.open_session(
            "U001",
            OpenSessionRequest(
                context_paragraph=DECISION_TEXT,
                options=["Take it", "Leave it"],
                timezone="",
            ),
        )
        session = store.get_session("U001", response.decision_id)
        assert session is not None
        assert session.client_tz is None
        assert session.local_date is None
        assert response.local_date is None
    finally:
        store.close()


def test_an_unknown_time_zone_opens_the_session_with_a_warning(
    tmp_path, monkeypatch, caplog
):
    store = SQLiteStore(str(tmp_path / "bad_zone.db"))
    store.create_user("U001", "2026-12-01T10:00:00Z")
    monkeypatch.setattr(services, "_service_store", lambda: store, raising=False)
    monkeypatch.setattr(
        services,
        "_clock",
        lambda: datetime(2026, 12, 17, 22, 30, tzinfo=timezone.utc),
    )
    try:
        with caplog.at_level("WARNING"):
            response = services.open_session(
                "U001",
                OpenSessionRequest(
                    context_paragraph=DECISION_TEXT,
                    options=["Take it", "Leave it"],
                    timezone="Cairo/Egypt",
                ),
            )
        session = store.get_session("U001", response.decision_id)
        assert session is not None
        # The zone is not usable here, so the day falls back to the UTC date.
        assert session.client_tz is None
        assert session.local_date is None
        assert any(
            "Cairo/Egypt" in record.getMessage() for record in caplog.records
        )
        entries = []
        store.update_session_status(
            "U001",
            response.decision_id,
            "approved",
            canonical_timestamp("2026-12-17T23:00:00Z"),
        )
        _add_observation(
            store,
            response.decision_id,
            datetime(2026, 12, 17, 23, 0, tzinfo=timezone.utc),
        )
        entries = services.get_history("U001", "all").entries
        assert {entry.observed_local_date for entry in entries} == {"2026-12-17"}
    finally:
        store.close()
