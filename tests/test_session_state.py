from datetime import date, datetime, timedelta, timezone

import pytest

from decision_mirror.common.config import Settings
from decision_mirror.common.models import DecisionRecord, SessionStatus
from decision_mirror.sessions.state import (
    ALLOWED_TRANSITIONS,
    InvalidTransition,
    apply_event,
    is_reminder_due,
)


def make_session(
    status=SessionStatus.PENDING,
    decision_date=datetime(2026, 11, 20, 14, 0, 0, tzinfo=timezone.utc),
    approval_date=None,
):
    if status == SessionStatus.APPROVED and approval_date is None:
        approval_date = decision_date + timedelta(days=1)
    return DecisionRecord(
        decision_id="D001",
        user_id="U001",
        session_id="S001",
        decision_text="Should I accept the internship?",
        decision_date=decision_date,
        approval_date=approval_date,
        status=status,
        observations=[],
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
    now = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)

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
    now = datetime(2026, 11, 28, 0, 0, 0, tzinfo=timezone.utc)

    if allowed:
        changed = apply_event(session, event, now)
        assert changed is not session
    else:
        with pytest.raises(InvalidTransition):
            apply_event(session, event, now)


def test_approve_sets_approval_date_only():
    decision_date = datetime(2026, 11, 10, 14, 0, 0, tzinfo=timezone.utc)
    session = make_session(decision_date=decision_date)
    now = datetime(2026, 11, 28, 9, 30, 1, tzinfo=timezone.utc)

    changed = apply_event(session, "approve", now)

    assert changed.status == SessionStatus.APPROVED
    assert changed.approval_date == now
    assert changed.decision_date == decision_date


def test_late_approval_keeps_original_decision_date():
    decision_date = datetime(2026, 10, 1, 14, 0, 0, tzinfo=timezone.utc)
    session = make_session(decision_date=decision_date)

    changed = apply_event(
        session,
        "approve",
        datetime(2026, 12, 1, 15, 45, 0, tzinfo=timezone.utc),
    )

    assert changed.decision_date == decision_date


def test_reject_changes_only_status():
    session = make_session(
        decision_date=datetime(2026, 11, 1, 10, 0, 0, tzinfo=timezone.utc)
    )
    original = session.model_dump()

    changed = apply_event(
        session,
        "reject",
        datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc),
    )

    assert changed.status == SessionStatus.REJECTED
    assert changed.approval_date == session.approval_date
    assert changed.decision_date == session.decision_date
    assert session.model_dump() == original


def test_reminder_boundary_exactly_at_reminder_days():
    settings = Settings()
    decision_date = datetime(2026, 11, 20, 14, 0, 0, tzinfo=timezone.utc)
    session = make_session(decision_date=decision_date)
    boundary = decision_date + timedelta(days=settings.reminder_days)

    assert not is_reminder_due(session, boundary - timedelta(seconds=1), settings)
    assert is_reminder_due(session, boundary, settings)
    assert is_reminder_due(session, boundary + timedelta(seconds=1), settings)


def test_changed_reminder_days_moves_boundary():
    decision_date = datetime(2026, 11, 20, 14, 0, 0, tzinfo=timezone.utc)
    session = make_session(decision_date=decision_date)
    custom = Settings(reminder_days=3)

    assert is_reminder_due(
        session,
        datetime(2026, 11, 23, 14, 0, 0, tzinfo=timezone.utc),
        custom,
    )
    assert not is_reminder_due(
        session,
        datetime(2026, 11, 23, 13, 59, 59, tzinfo=timezone.utc),
        custom,
    )


@pytest.mark.parametrize("status", [SessionStatus.APPROVED, SessionStatus.REJECTED])
def test_no_reminder_for_final_status(status):
    session = make_session(status=status)
    assert not is_reminder_due(
        session,
        datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc),
        Settings(),
    )


@pytest.mark.parametrize("status", [SessionStatus.APPROVED, SessionStatus.REJECTED])
@pytest.mark.parametrize("event", ["approve", "reject"])
def test_final_states_cannot_change_and_input_is_untouched(status, event):
    session = make_session(status=status)
    before = session.model_dump()

    with pytest.raises(InvalidTransition):
        apply_event(
            session,
            event,
            datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc),
        )

    assert session.model_dump() == before


@pytest.mark.parametrize("event", [None, "", "APPROVE", "approved", "cancel"])
def test_unrecognised_events_are_rejected(event):
    with pytest.raises(InvalidTransition):
        apply_event(
            make_session(),
            event,
            datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc),
        )


def test_invalid_status_value_is_an_error():
    session = make_session()
    broken = session.model_copy(update={"status": "archived"})
    now = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)

    with pytest.raises(ValueError):
        apply_event(broken, "approve", now)
    with pytest.raises(ValueError):
        is_reminder_due(broken, now, Settings())


def test_approve_does_not_mutate_input_and_keeps_other_fields():
    session = make_session()
    before = session.model_dump()

    changed = apply_event(
        session,
        "approve",
        datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc),
    )

    assert session.model_dump() == before
    for field in ("decision_id", "user_id", "session_id", "decision_text",
                  "decision_date", "observations", "prompt_version",
                  "prompt_sha256", "model_version"):
        assert getattr(changed, field) == getattr(session, field)


def test_reject_never_sets_approval_date():
    changed = apply_event(
        make_session(),
        "reject",
        datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc),
    )
    assert changed.approval_date is None


def test_reminder_not_due_when_session_is_new():
    decided = datetime(2026, 11, 20, 14, 0, 0, tzinfo=timezone.utc)
    session = make_session(decision_date=decided)
    assert not is_reminder_due(session, decided, Settings())


def test_reminder_is_a_pure_function_of_its_inputs():
    session = make_session()
    now = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
    before = session.model_dump()

    first = is_reminder_due(session, now, Settings())
    second = is_reminder_due(session, now, Settings())

    assert first == second is True
    assert session.model_dump() == before


@pytest.mark.parametrize("bad_now", [None, "2026-12-01", 1_700_000_000, date(2026, 12, 1)])
def test_non_datetime_now_rejected(bad_now):
    with pytest.raises(TypeError):
        is_reminder_due(make_session(), bad_now, Settings())
    with pytest.raises(TypeError):
        apply_event(make_session(), "approve", bad_now)


def test_naive_now_rejected():
    naive = datetime(2026, 12, 1, 10, 0, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        is_reminder_due(make_session(), naive, Settings())
    with pytest.raises(ValueError, match="timezone-aware"):
        apply_event(make_session(), "approve", naive)


def test_reminder_rejects_naive_decision_date():
    session = make_session().model_copy(
        update={"decision_date": datetime(2026, 11, 20, 0, 0, 0)}
    )
    with pytest.raises(ValueError, match="timezone-aware"):
        is_reminder_due(
            session, datetime(2026, 12, 1, tzinfo=timezone.utc), Settings()
        )


def test_state_module_has_no_clock_or_io():
    import inspect

    from decision_mirror.sessions import state

    source = inspect.getsource(state)
    for forbidden in ("datetime.now", "utcnow", "date.today", "time.time",
                      "open(", "sqlite3", "requests", "httpx"):
        assert forbidden not in source
