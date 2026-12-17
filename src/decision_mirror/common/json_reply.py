"""One JSON reader for every role that answers in JSON.

The roles differ in what they do with a reply, not in how a reply arrives: a
model may wrap it in a code fence, put a sentence before or after it, repeat a
key, or write NaN. This module reads a reply the same way for all of them and
lets each role raise its own error type, so a caller still sees the error its
role documents.

It is tolerant about the wrapping and strict about the content: a code fence or
surrounding prose is accepted, a duplicated key or a non-standard number is
not.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class JsonReplyError(ValueError):
    """The reply could not be read as one JSON object."""


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise JsonReplyError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _no_constants(value: str) -> None:
    raise JsonReplyError(f"non-standard JSON numeric value: {value}")


def _loads(text: str) -> Any:
    return json.loads(
        text, object_pairs_hook=_no_duplicates, parse_constant=_no_constants
    )


def loads_object(
    raw_text: str,
    *,
    role: str,
    error: Callable[[list[str]], Exception],
    require_object: bool = True,
) -> Any:
    """Read ``raw_text`` as one JSON object, or raise ``error(messages)``.

    ``role`` names the role in the message ("Advisor reply is not valid JSON"),
    and ``error`` builds that role's own exception from a list of problems.
    """
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise error([f"the {role} reply was empty"])
    text = _FENCE.sub("", raw_text.strip()).strip()
    try:
        data = _loads(text)
    except JsonReplyError as failure:
        raise error([str(failure)]) from None
    except json.JSONDecodeError:
        # A model sometimes writes a sentence around the object. The outermost
        # braces hold it.
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise error([f"the {role} reply is not a JSON object"]) from None
        try:
            data = _loads(text[start : end + 1])
        except JsonReplyError as failure:
            raise error([str(failure)]) from None
        except json.JSONDecodeError as failure:
            raise error([f"the {role} reply is not valid JSON: {failure.msg}"]) from None
    if require_object and not isinstance(data, dict):
        raise error([f"the {role} reply must be one JSON object"])
    return data
