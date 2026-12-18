"""One shape for every stored time, and the person's own calendar day.

Every timestamp column holds the same fixed-width, UTC string:
``YYYY-MM-DDTHH:MM:SS.ffffffZ``. Fixed width means text order is time order, so
an index on the column sorts chronologically and two rows can be compared as
strings. A value without a UTC offset is refused rather than assumed: guessing
a zone is how a timestamp ends up in the wrong day.

The decision day is the person's own calendar day, not the UTC one. A session
stores the zone it was opened in and the local date computed once at creation;
:func:`decision_day` is the one helper both the API and the client use, with the
UTC date as the fallback for rows that were stored before the zone was known.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger(__name__)

__all__ = [
    "CANONICAL_FORMAT",
    "canonical_timestamp",
    "decision_day",
    "local_date_in",
    "parse_timestamp",
    "resolve_time_zone",
    "validate_time_zone",
]

CANONICAL_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


def parse_timestamp(value: str | datetime) -> datetime:
    """Read a stored or supplied timestamp as an aware UTC datetime.

    A datetime without a UTC offset, and text without one, are refused: the
    caller has to say which zone the moment is in.
    """
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError("a timestamp cannot be empty")
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            moment = datetime.fromisoformat(text)
        except ValueError as error:
            raise ValueError(
                f"{value!r} is not an ISO 8601 timestamp"
            ) from error
    else:
        raise TypeError(
            f"a timestamp must be text or a datetime, not {type(value).__name__}"
        )

    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(
            f"{value!r} carries no UTC offset; timestamps must say which zone "
            "they are in"
        )
    return moment.astimezone(timezone.utc)


def canonical_timestamp(value: str | datetime) -> str:
    """The one string form every timestamp column stores."""
    return parse_timestamp(value).strftime(CANONICAL_FORMAT)


def validate_time_zone(name: str) -> str:
    """Return the zone name when it is a real IANA zone, or raise ValueError."""
    candidate = name.strip()
    if not candidate:
        raise ValueError("the time zone cannot be blank")
    try:
        ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError(
            f"{name!r} is not a known time zone; use an IANA name such as "
            "Africa/Cairo"
        ) from error
    return candidate


def resolve_time_zone(name: str | None) -> str | None:
    """The zone to use, or None when there is nothing usable to use.

    A blank zone, and a name this machine cannot resolve, are both "no zone":
    the day then falls back to the UTC date, which is what a session stored
    before the zone was kept does too. A session is never refused over it.
    """
    if name is None:
        return None
    candidate = name.strip()
    if not candidate:
        return None
    try:
        ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError):
        logger.warning(
            "time zone %r is not known on this machine; the decision day will "
            "fall back to the UTC date",
            name,
        )
        return None
    return candidate


def local_date_in(value: str | datetime, zone_name: str) -> str:
    """The calendar date of an instant in a named zone, as ``YYYY-MM-DD``."""
    zone = ZoneInfo(validate_time_zone(zone_name))
    return parse_timestamp(value).astimezone(zone).date().isoformat()


def decision_day(
    decision_date: str | datetime,
    local_date: str | None,
) -> str:
    """The day a decision belongs to: the stored local date, else the UTC one.

    Rows stored before the zone was kept have no local date, and nothing is
    invented for them: they fall back to the UTC date.
    """
    if local_date:
        return date.fromisoformat(local_date).isoformat()
    return parse_timestamp(decision_date).date().isoformat()
