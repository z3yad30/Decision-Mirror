from datetime import date, datetime, timedelta

import pytest

from decision_mirror.common.config import Settings
from decision_mirror.common.models import DecisionRecord, SessionStatus
from decision_mirror.sessions.state import (
    ALLOWED_TRANSITIONS,
    InvalidTransition,
    apply_event,
    is_reminder_due,
)


def make_session(status=SessionStatus.PENDING, decision_date=date(2026, 11, 20)):
    return DecisionRecord(
        decision_id="D001",
        user_id="U001",
        session_id="S001",
        decision_text="Should I accept the internship?",
        decision_date=decision_date,
        approval_date=None,
        status=status,
        observations=[],
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="model-1",
        advisor_top_choice_approved=True,
        synthetic=False,
    )


def test_allowed_transition_configuration():
    assert ALLOWED_TRANSITIONS == {
        SessionStatus.PENDING: {
            SessionStatus.APPROVED,
            SessionStatus.REJECTED,
        },
        SessionStatus.APPROVED: set(),
        SessionStatus.REJECTED: set(),
    }


@pytest.mark.parametrize(
    ("status", "event"),
    [
        (SessionStatus.PENDING, "approve"),
        (SessionStatus.PENDING, "reject"),
    ],
)
def test_allowed_transitions(status, event):
    session = make_session(status=status)
    now = datetime(2026, 11, 28, 12, 0, 0)

    changed = apply_event(session, event, now)

    assert changed is not session
    assert session.status == status


@pytest.mark.parametrize("status", list(SessionStatus))
@pytest.mark.parametrize("event", ["approve", "reject", "unknown"])
def test_every_status_event_combination(status, event):
    allowed = (
        status == SessionStatus.PENDING
        and event in {"approve", "reject"}
    )
    session = make_session(status=status)

    if allowed:
        changed = apply_event(session, event, datetime(2026, 11, 28))
        assert changed is not session
    else:
        with pytest.raises(InvalidTransition):
            apply_event(session, event, datetime(2026, 11, 28))


def test_approve_sets_approval_date_only():
    decision_date = date(2026, 11, 10)
    session = make_session(decision_date=decision_date)
    now = datetime(2026, 11, 28, 9, 30, 1)

    changed = apply_event(session, "approve", now)

    assert changed.status == SessionStatus.APPROVED
    assert changed.approval_date == now
    assert changed.decision_date == decision_date


def test_late_approval_keeps_original_decision_date():
    decision_date = date(2026, 10, 1)
    session = make_session(decision_date=decision_date)

    changed = apply_event(
        session,
        "approve",
        datetime(2026, 12, 1, 15, 45, 0),
    )

    assert changed.decision_date == decision_date


def test_reject_changes_only_status():
    session = make_session(decision_date=date(2026, 11, 1))
    original = session.model_dump()

    changed = apply_event(session, "reject", datetime(2026, 11, 28))

    assert changed.status == SessionStatus.REJECTED
    assert changed.approval_date == session.approval_date
    assert changed.decision_date == session.decision_date
    assert session.model_dump() == original


def test_reminder_boundary_exactly_at_7_days():
    decision_date = date(2026, 11, 20)
    session = make_session(decision_date=decision_date)
    settings = Settings(reminder_days=7)

    assert is_reminder_due(
        session,
        datetime(2026, 11, 27, 0, 0, 0),
        settings,
    )


def test_reminder_is_false_one_second_before_boundary():
    decision_date = date(2026, 11, 20)
    session = make_session(decision_date=decision_date)
    settings = Settings(reminder_days=7)

    boundary = datetime(2026, 11, 27, 0, 0, 0)
    assert not is_reminder_due(session, boundary - timedelta(seconds=1), settings)


def test_reminder_is_true_one_second_after_boundary():
    decision_date = date(2026, 11, 20)
    session = make_session(decision_date=decision_date)
    settings = Settings(reminder_days=7)

    boundary = datetime(2026, 11, 27, 0, 0, 0)
    assert is_reminder_due(session, boundary + timedelta(seconds=1), settings)


def test_changed_reminder_days_moves_boundary():
    decision_date = date(2026, 11, 20)
    session = make_session(decision_date=decision_date)

    assert is_reminder_due(
        session,
        datetime(2026, 11, 23, 0, 0, 0),
        Settings(reminder_days=3),
    )
    assert not is_reminder_due(
        session,
        datetime(2026, 11, 22, 23, 59, 59),
        Settings(reminder_days=3),
    )


@pytest.mark.parametrize("status", [SessionStatus.APPROVED, SessionStatus.REJECTED])
def test_no_reminder_for_final_status(status):
    session = make_session(status=status)
    assert not is_reminder_due(
        session,
        datetime(2026, 12, 1),
        Settings(reminder_days=7),
    )
