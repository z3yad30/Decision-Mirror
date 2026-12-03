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


# --- Additional WP5 coverage: invalid input, purity, datetime boundaries ---

@pytest.mark.parametrize("status", [SessionStatus.APPROVED, SessionStatus.REJECTED])
@pytest.mark.parametrize("event", ["approve", "reject"])
def test_final_states_cannot_change_and_input_is_untouched(status, event):
    session = make_session(status=status)
    before = session.model_dump()

    with pytest.raises(InvalidTransition):
        apply_event(session, event, datetime(2026, 12, 1))

    assert session.model_dump() == before


@pytest.mark.parametrize("event", [None, "", "APPROVE", "approved", "cancel"])
def test_unrecognised_events_are_rejected(event):
    with pytest.raises(InvalidTransition):
        apply_event(make_session(), event, datetime(2026, 12, 1))


def test_invalid_status_value_is_an_error():
    session = make_session()
    broken = session.model_copy(update={"status": "archived"})

    with pytest.raises(ValueError):
        apply_event(broken, "approve", datetime(2026, 12, 1))
    with pytest.raises(ValueError):
        is_reminder_due(broken, datetime(2026, 12, 1), Settings())


def test_approve_does_not_mutate_input_and_keeps_other_fields():
    session = make_session()
    before = session.model_dump()

    changed = apply_event(session, "approve", datetime(2026, 12, 1, 8, 0, 0))

    assert session.model_dump() == before
    for field in ("decision_id", "user_id", "session_id", "decision_text",
                  "decision_date", "observations", "prompt_version",
                  "prompt_sha256", "model_version"):
        assert getattr(changed, field) == getattr(session, field)


def test_reject_never_sets_approval_date():
    changed = apply_event(make_session(), "reject", datetime(2026, 12, 1))
    assert changed.approval_date is None


def test_reminder_boundary_with_datetime_decision_date():
    decided = datetime(2026, 11, 20, 10, 30, 0)
    session = make_session().model_copy(update={"decision_date": decided})
    settings = Settings(reminder_days=7)
    boundary = decided + timedelta(days=7)

    assert not is_reminder_due(session, boundary - timedelta(seconds=1), settings)
    assert is_reminder_due(session, boundary, settings)
    assert is_reminder_due(session, boundary + timedelta(seconds=1), settings)


def test_reminder_not_due_when_session_is_new():
    session = make_session(decision_date=date(2026, 11, 20))
    assert not is_reminder_due(session, datetime(2026, 11, 20), Settings())


def test_reminder_is_a_pure_function_of_its_inputs():
    session = make_session()
    now = datetime(2026, 12, 1)
    before = session.model_dump()

    first = is_reminder_due(session, now, Settings())
    second = is_reminder_due(session, now, Settings())

    assert first == second is True
    assert session.model_dump() == before


@pytest.mark.parametrize("bad_now", [None, "2026-12-01", 1_700_000_000])
def test_reminder_rejects_non_date_now(bad_now):
    with pytest.raises(TypeError):
        is_reminder_due(make_session(), bad_now, Settings())


def test_reminder_rejects_mixing_naive_and_aware_times():
    from datetime import timezone

    session = make_session().model_copy(
        update={"decision_date": datetime(2026, 11, 20, 0, 0, 0)}
    )
    with pytest.raises(TypeError):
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
