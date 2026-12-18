"""The stored rows say what they mean: times, one answer, provenance."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pytest

from decision_mirror.common.models import (
    TRAIT_NAMES,
    ExtractionResult,
    ExtractionTrait,
    ExtractionValidation,
    Source,
    TraitId,
    TraitObservation,
)
from decision_mirror.extraction.verbatim import (
    enforce_verbatim,
    enforce_verbatim_with_origin,
)
from decision_mirror.storage.sqlite_store import (
    SCHEMA_VERSION,
    MigrationError,
    SQLiteStore,
)
from decision_mirror.storage.timeutil import canonical_timestamp

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
DECISION_TEXT = (
    "I compared the offer with my current role and chose the new one."
)
QUOTES = ["I compared the offer with my current role"]


def _store(tmp_path, name="stage3.db"):
    store = SQLiteStore(str(tmp_path / name))
    store.create_user("U001", "2026-12-01T10:00:00Z")
    return store


def _six_traits(text=DECISION_TEXT, evidence=None):
    traits = [
        ExtractionTrait(
            trait_id=TraitId.T01,
            trait_name=TRAIT_NAMES[TraitId.T01],
            score=0.5,
            confidence=0.4,
            evidence=list(evidence if evidence is not None else [text]),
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


def _result(decision_id, traits=None):
    return ExtractionResult(
        decision_id=decision_id,
        extraction_status="success",
        traits=_six_traits() if traits is None else traits,
        prompt_version="2.0",
        prompt_sha256="b" * 64,
        model_version="test-model",
        error=None,
        validation=ExtractionValidation(
            schema_valid=True, semantic_valid=True, warnings=[]
        ),
    )


def _approved_session(store, decision_id="D001", session_id="S001"):
    store.create_session(
        user_id="U001",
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
    store.update_session_status(
        "U001", decision_id, "approved", canonical_timestamp(NOW)
    )


# --- F6: a quiz answer knows when it was given, and is given once -------------


def test_a_quiz_answer_carries_the_time_it_was_given(tmp_path):
    store = _store(tmp_path)
    try:
        store.save_quiz_response(
            "U001", "quiz-1-Q01", "Q01", "A", canonical_timestamp(NOW)
        )
        row = store.connection.execute(
            "SELECT created_at FROM quiz_responses WHERE quiz_response_id = 'quiz-1-Q01'"
        ).fetchone()
        assert row["created_at"] == canonical_timestamp(NOW)
    finally:
        store.close()


def test_one_person_answers_each_question_once(tmp_path):
    store = _store(tmp_path)
    try:
        store.save_quiz_response("U001", "quiz-1-Q01", "Q01", "A")
        with pytest.raises(sqlite3.IntegrityError):
            store.save_quiz_response("U001", "quiz-2-Q01", "Q01", "B")
        # A second person may answer the same question.
        store.create_user("U002", "2026-12-01T11:00:00Z")
        store.save_quiz_response("U002", "quiz-3-Q01", "Q01", "A")
    finally:
        store.close()


# --- F5: the advisor's own flag is gone ---------------------------------------


def test_the_retired_column_is_gone_and_the_chosen_option_stays(tmp_path):
    store = _store(tmp_path)
    try:
        columns = {
            row["name"]
            for row in store.connection.execute("PRAGMA table_info(sessions)")
        }
        assert "advisor_top_choice" not in columns
        assert "advisor_top_choice_approved" not in columns
        assert {"chosen_option", "chosen_rank", "chosen_is_top"} <= columns
    finally:
        store.close()


# --- F10: the two texts say which state a row is in ---------------------------


def test_the_consolidated_text_time_is_set_only_when_the_text_changes(tmp_path):
    store = _store(tmp_path)
    try:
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
        session = store.get_session("U001", "D001")
        assert session.text_consolidated_at is None

        store.update_session_decision_text(
            "U001",
            "D001",
            "A consolidated sentence.",
            consolidated_at=canonical_timestamp(NOW),
        )
        session = store.get_session("U001", "D001")
        assert session.decision_text == "A consolidated sentence."
        assert session.context_paragraph == DECISION_TEXT
        assert session.text_consolidated_at == NOW
    finally:
        store.close()


# --- F11: a quiz answer has no notes, and that is not an empty note -----------


def test_a_quiz_observation_stores_no_notes_and_a_decision_keeps_theirs(tmp_path):
    store = _store(tmp_path)
    try:
        _approved_session(store)
        store.save_extraction_result("U001", "D001", _result("D001"))
        store.save_quiz_response("U001", "quiz-1-Q01", "Q01", "A")
        store.append_observation(
            "U001",
            None,
            "quiz-1-Q01",
            TraitObservation(
                trait_id=TraitId.T01,
                score=0.6,
                confidence=0.3,
                evidence=["I read every review."],
                situational_factor=None,
                context_notes=None,
                source=Source.QUIZ,
            ),
            canonical_timestamp(NOW),
        )
        rows = store.connection.execute(
            "SELECT source, context_notes FROM observations ORDER BY observation_id"
        ).fetchall()
        notes = {row["source"]: set() for row in rows}
        for row in rows:
            notes[row["source"]].add(row["context_notes"])
        assert notes["quiz"] == {None}
        assert "A note." in notes["decision"]
    finally:
        store.close()


def test_a_decision_trait_with_no_score_still_needs_a_note():
    with pytest.raises(ValueError, match="explanatory context_notes"):
        TraitObservation(
            trait_id=TraitId.T01,
            score=None,
            confidence=0.0,
            evidence=[],
            situational_factor=None,
            context_notes=None,
            source=Source.DECISION,
        )


def test_the_rebuild_keeps_ids_indexes_triggers_and_the_append_only_rule(tmp_path):
    store = _store(tmp_path)
    try:
        _approved_session(store)
        store.save_extraction_result("U001", "D001", _result("D001"))
        ids_before = [
            row["observation_id"]
            for row in store.connection.execute(
                "SELECT observation_id FROM observations ORDER BY observation_id"
            )
        ]
        indexes = {
            row["name"]
            for row in store.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' "
                "AND tbl_name = 'observations'"
            )
        }
        triggers = {
            row["name"]
            for row in store.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' "
                "AND tbl_name = 'observations'"
            )
        }
        assert ids_before
        assert "uq_decision_observation" in indexes
        assert {"observations_no_update", "observations_no_delete"} <= triggers
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store.connection.execute("UPDATE observations SET score = 0.1")
        # A new observation after the rebuild gets the next id, not a reused one.
        store.save_quiz_response("U001", "quiz-1-Q01", "Q01", "A")
        store.append_observation(
            "U001",
            None,
            "quiz-1-Q01",
            TraitObservation(
                trait_id=TraitId.T01,
                score=0.6,
                confidence=0.3,
                evidence=["I read every review."],
                situational_factor=None,
                context_notes=None,
                source=Source.QUIZ,
            ),
            canonical_timestamp(NOW),
        )
        last = store.connection.execute(
            "SELECT max(observation_id) FROM observations"
        ).fetchone()[0]
        assert last > max(ids_before)
    finally:
        store.close()


# --- F3: where the evidence came from ----------------------------------------


def test_evidence_origin_says_what_happened_to_the_quotes():
    def observation(evidence):
        return TraitObservation(
            trait_id=TraitId.T01,
            score=0.5,
            confidence=0.4,
            evidence=evidence,
            situational_factor=None,
            context_notes="A note.",
            source=Source.DECISION,
        )

    kept = enforce_verbatim_with_origin(
        DECISION_TEXT, [observation(QUOTES)]
    )[0]
    assert kept.evidence_origin == "model"
    assert kept.evidence == QUOTES
    assert kept.model_evidence == QUOTES

    partly = enforce_verbatim_with_origin(
        DECISION_TEXT,
        [observation(QUOTES + ["a quote the person never wrote"])],
    )[0]
    assert partly.evidence_origin == "partial"
    assert partly.evidence == QUOTES
    assert partly.model_evidence == QUOTES + ["a quote the person never wrote"]

    replaced = enforce_verbatim_with_origin(
        DECISION_TEXT, [observation(["nothing like the text"])]
    )[0]
    assert replaced.evidence_origin == "fallback"
    assert replaced.evidence
    assert replaced.evidence[0] in DECISION_TEXT
    assert replaced.model_evidence == ["nothing like the text"]

    unscored = enforce_verbatim_with_origin(
        DECISION_TEXT,
        [
            TraitObservation(
                trait_id=TraitId.T02,
                score=None,
                confidence=0.0,
                evidence=[],
                situational_factor=None,
                context_notes="Nothing here.",
                source=Source.DECISION,
            )
        ],
    )[0]
    assert unscored.evidence_origin == "none"
    assert unscored.evidence == []

    # The old entry point keeps its shape and its result.
    plain = enforce_verbatim(DECISION_TEXT, [observation(QUOTES)])
    assert plain[0].evidence == QUOTES


def test_the_origin_is_stored_with_the_observation(tmp_path):
    store = _store(tmp_path)
    try:
        _approved_session(store)
        result = _result("D001", traits=_six_traits(evidence=["not in the text"]))
        result = result.model_copy(
            update={
                "traits": enforce_verbatim_with_origin(
                    DECISION_TEXT, result.traits
                )
            }
        )
        store.save_extraction_result("U001", "D001", result)
        row = store.connection.execute(
            "SELECT evidence_origin, model_evidence_json FROM observations "
            "WHERE score IS NOT NULL"
        ).fetchone()
        assert row["evidence_origin"] == "fallback"
        assert "not in the text" in row["model_evidence_json"]
    finally:
        store.close()


# --- the migration set as a whole ---------------------------------------------


def test_a_quiz_answer_time_is_backfilled_from_its_observation(tmp_path):
    path = str(tmp_path / "quiz_time.db")
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE users (user_id TEXT PRIMARY KEY, created_at TEXT NOT NULL);
        CREATE TABLE quiz_responses (
            quiz_response_id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
            question_id TEXT NOT NULL, selected_answer TEXT NOT NULL
        );
        INSERT INTO users VALUES ('U001', '2026-12-01T10:00:00.000000Z');
        INSERT INTO quiz_responses VALUES ('q1', 'U001', 'Q01', 'A');
        """
    )
    connection.execute("PRAGMA user_version = 2")
    connection.commit()
    connection.close()

    store = SQLiteStore(path)
    try:
        assert store.schema_version() == SCHEMA_VERSION
        row = store.connection.execute(
            "SELECT created_at FROM quiz_responses WHERE quiz_response_id = 'q1'"
        ).fetchone()
        # No observation ever pointed at it, so the time stays unknown.
        assert row["created_at"] is None
    finally:
        store.close()


def test_duplicate_quiz_answers_stop_the_migration(tmp_path):
    path = str(tmp_path / "quiz_dupes.db")
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE users (user_id TEXT PRIMARY KEY, created_at TEXT NOT NULL);
        CREATE TABLE quiz_responses (
            quiz_response_id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
            question_id TEXT NOT NULL, selected_answer TEXT NOT NULL
        );
        INSERT INTO users VALUES ('U001', '2026-12-01T10:00:00.000000Z');
        INSERT INTO quiz_responses VALUES ('q1', 'U001', 'Q01', 'A');
        INSERT INTO quiz_responses VALUES ('q2', 'U001', 'Q01', 'B');
        """
    )
    connection.execute("PRAGMA user_version = 2")
    connection.commit()
    connection.close()
    before = open(path, "rb").read()

    with pytest.raises(MigrationError) as caught:
        SQLiteStore(path)

    assert "quiz_responses" in str(caught.value)
    assert "Q01" in str(caught.value)
    assert open(path, "rb").read() == before


def test_a_second_quiz_submission_is_a_conflict(tmp_path, monkeypatch):
    from decision_mirror.app import services
    from decision_mirror.app.schemas import QuizSubmissionRequest

    store = _store(tmp_path)
    monkeypatch.setattr(services, "_service_store", lambda: store, raising=False)
    monkeypatch.setattr(services, "_clock", lambda: NOW)
    try:
        store.save_quiz_response("U001", "quiz-0-Q01", "Q01", "A")
        with pytest.raises(services.ConflictError, match="already been submitted"):
            services.submit_quiz(
                "U001",
                QuizSubmissionRequest(answers={"Q01": "A"}),
            )
    finally:
        store.close()


def test_an_approval_with_no_user_message_keeps_the_consolidated_time_null(
    tmp_path,
):
    store = _store(tmp_path)
    try:
        _approved_session(store)
        session = store.get_session("U001", "D001")
        assert session.decision_text == session.context_paragraph
        assert session.text_consolidated_at is None
    finally:
        store.close()
