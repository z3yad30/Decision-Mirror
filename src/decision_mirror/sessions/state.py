from __future__ import annotations

from datetime import datetime, timedelta, timezone

from decision_mirror.common.config import Settings
from decision_mirror.common.models import SessionStatus


ALLOWED_TRANSITIONS = {
    SessionStatus.PENDING: {
        SessionStatus.APPROVED,
        SessionStatus.REJECTED,
    },
    SessionStatus.APPROVED: set(),
    SessionStatus.REJECTED: set(),
}


class InvalidTransition(Exception):
    """Raised when a session event is not allowed in its current state."""


def _copy_with(session, updates):
    if hasattr(session, "model_copy"):
        return session.model_copy(update=updates)
    if isinstance(session, dict):
        result = dict(session)
        result.update(updates)
        return result

    import copy

    result = copy.copy(session)
    for name, value in updates.items():
        setattr(result, name, value)
    return result


def _status(session) -> SessionStatus:
    return SessionStatus(session.status)


def _require_aware_datetime(value: object, label: str = "datetime") -> datetime:
    if not isinstance(value, datetime):
        raise TypeError(f"{label} must be a timezone-aware datetime, got {type(value).__name__}")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware (naive datetimes are not allowed)")
    return value.astimezone(timezone.utc)


def apply_event(session, event, now):
    """Return a new session state after applying an allowed lifecycle event."""
    aware_now = _require_aware_datetime(now, "now")
    status = _status(session)
    event_name = str(event)

    target = None
    if event_name == "approve":
        target = SessionStatus.APPROVED
    elif event_name == "reject":
        target = SessionStatus.REJECTED

    if target not in ALLOWED_TRANSITIONS.get(status, set()):
        raise InvalidTransition(f"cannot apply {event_name!r} to {status.value}")

    if event_name == "approve":
        return _copy_with(
            session,
            {"status": target, "approval_date": aware_now},
        )

    return _copy_with(session, {"status": target})


def is_reminder_due(session, now, settings: Settings) -> bool:
    """Return whether a pending session has reached its reminder boundary."""
    if _status(session) != SessionStatus.PENDING:
        return False

    aware_now = _require_aware_datetime(now, "now")
    decision_dt = _require_aware_datetime(session.decision_date, "decision_date")
    age = aware_now - decision_dt
    return age >= timedelta(days=settings.reminder_days)
