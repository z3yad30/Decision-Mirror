"""Elicitation role (C4): asks the next open question, then collects the answers.

Two functions:

- ``next_turn`` takes the chat so far (and, if the caller allows it, a profile
  summary and similar past decisions) and returns the next open, non-leading
  question, or a ready signal.
- ``consolidate`` builds one decision text and the option list from the
  person's own words only. The model returns quotes; the code checks that each
  quote is verbatim, using the same normalization as the extraction grounding
  check, and rejects anything that is not.

The role talks to the model through ``ChatClient`` and has no path to storage:
it takes the session's text as arguments and returns plain values.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from decision_mirror.advisory.prompt_registry import LoadedPrompt, load_prompt
from decision_mirror.common.llm import ChatClient, Message

# Same normalization the extraction grounding check uses (whitespace, curly
# quotes). Imported, not copied, so the two checks cannot drift apart.
from decision_mirror.extraction.validation import _normalize_quote

# First guesses, to be reviewed in the human evaluation (F3).
MAX_QUESTIONS = 6  # after this many questions the role says ready
MAX_QUESTION_CHARS = 300
NEXT_TURN_TEMPERATURE = 0.3
CONSOLIDATE_TEMPERATURE = 0.0
DEFAULT_RETRIES = 1  # one corrected retry after a rejected reply

_QUESTION_MARKS = ("?", "\u061f")

# Plain-words description of the areas T01 to T05 cover. T06 is not elicited.
_AREAS = {
    "T01": "how the person weighs uncertain outcomes",
    "T02": "short-term versus long-term thinking",
    "T03": "whose interests come first",
    "T04": "how quickly and how carefully the person decides",
    "T05": "how feelings and reasoning fit together",
}

_LEAKED_WORDS = re.compile(
    r"\bT0[1-6]\b|\btraits?\b|\bprofile\b|\bscores?\b|risk tolerance|time horizon"
    r"|locus of priority|decisiveness|self-consistency|\u0633\u0645\u0629"
    r"|\u0627\u0644\u0633\u0645\u0627\u062a|\u0627\u0644\u0645\u0644\u0641 \u0627\u0644\u0634\u062e\u0635\u064a",
    re.IGNORECASE,
)
_LEADING_PATTERNS = re.compile(
    r"\bdon'?t you\b|\bwouldn'?t\b|\bisn'?t (it|that)\b|\bshouldn'?t\b"
    r"|\byou (should|must|need to)\b|\bhave you (considered|thought about)\b"
    r"|\bwhy not\b|\bobviously\b|\bsurely\b|\bI (think|suggest|recommend)\b"
    r"|\bit (seems|sounds) like you\b|\bmaybe you\b"
    r"|\u0623\u0644\u0627 \u062a\u0639\u062a\u0642\u062f|\u0623\u0644\u064a\u0633"
    r"|\u0627\u0644\u0645\u0641\u0631\u0648\u0636|\u0644\u0627\u0632\u0645"
    r"|\u064a\u0646\u0628\u063a\u064a|\u0627\u0644\u0623\u0641\u0636\u0644"
    r"|\u0623\u0646\u0635\u062d|\u0628\u0627\u0644\u062a\u0623\u0643\u064a\u062f",
    re.IGNORECASE,
)
_CLOSED_START = re.compile(
    r"^(do|does|did|are|is|was|were|would|could|can|will|have|has|should|shall|am)\b"
    r"|^\u0647\u0644\b",
    re.IGNORECASE,
)


class ChatTurn(TypedDict):
    """One chat line as stored by the app: ``system`` is the assistant's side."""

    role: Literal["user", "system"]
    text: str


class ElicitationError(Exception):
    """Base class for every Elicitation problem."""


class ElicitationOutputError(ElicitationError, ValueError):
    """The model's reply is not usable and was still bad after the retries."""


class ElicitationGroundingError(ElicitationOutputError):
    """A quote or option is not verbatim from the person's own words."""

    def __init__(self, message: str, missing: Sequence[str]) -> None:
        super().__init__(message)
        self.missing = list(missing)


@dataclass(frozen=True)
class NextTurn:
    ready: bool
    question: str | None
    prompt_version: str
    prompt_sha256: str


@dataclass(frozen=True)
class Consolidated:
    decision_text: str
    options: list[str]
    quotes: list[str]
    prompt_version: str
    prompt_sha256: str


# --- helpers ------------------------------------------------------------------


def _turn_text(turn: Any) -> str:
    return turn["text"] if isinstance(turn, Mapping) else turn.text


def _turn_role(turn: Any) -> str:
    return turn["role"] if isinstance(turn, Mapping) else turn.role


def _user_texts(chat: Sequence[Any]) -> list[str]:
    return [_turn_text(turn) for turn in chat if _turn_role(turn) == "user"]


def _field(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, Mapping) else getattr(value, name, None)


def _summarize_profile(profile: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Coverage only: no scores, so the summary cannot push a question."""
    summary: dict[str, dict[str, Any]] = {}
    for trait_id, area in _AREAS.items():
        state = profile.get(trait_id)
        if state is None:
            continue
        summary[area] = {
            "status": _field(state, "status"),
            "decisions_seen": _field(state, "n_decision"),
        }
    return summary


def _summarize_past(decisions: Sequence[Any]) -> list[dict[str, Any]]:
    """Only the date and the person's own text, no traits or similarity."""
    return [
        {"date": _field(item, "date"), "text": _field(item, "text")}
        for item in decisions
    ]


def _build_messages(
    prompt: LoadedPrompt,
    mode: str,
    context_paragraph: str,
    options: Sequence[str],
    chat: Sequence[Any],
    profile_summary: Mapping[str, Any] | None = None,
    similar_past_decisions: Sequence[Any] | None = None,
) -> list[Message]:
    # The person's text travels inside JSON, so nothing in it can close a tag
    # or pose as an instruction; the prompt tells the model it is data.
    payload: dict[str, Any] = {
        "mode": mode,
        "context_paragraph": context_paragraph,
        "options": list(options),
        "chat": [
            {
                "role": "user" if _turn_role(turn) == "user" else "assistant",
                "text": _turn_text(turn),
            }
            for turn in chat
        ],
    }
    if profile_summary is not None:
        payload["profile_summary"] = _summarize_profile(profile_summary)
    if similar_past_decisions is not None:
        payload["similar_past_decisions"] = _summarize_past(similar_past_decisions)
    return [
        {"role": "system", "content": prompt.text},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def _parse_json_object(raw: str) -> dict[str, Any]:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ElicitationOutputError("reply is not a JSON object") from None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            raise ElicitationOutputError("reply is not valid JSON") from None
    if not isinstance(data, dict):
        raise ElicitationOutputError("reply must be a JSON object")
    return data


def _check_question(question: Any) -> str:
    if not isinstance(question, str) or not question.strip():
        raise ElicitationOutputError("question must be a non-empty string")
    question = question.strip()
    if len(question) > MAX_QUESTION_CHARS:
        raise ElicitationOutputError(
            f"question is longer than {MAX_QUESTION_CHARS} characters"
        )
    marks = sum(question.count(mark) for mark in _QUESTION_MARKS)
    if marks != 1:
        raise ElicitationOutputError(
            "question must contain exactly one question mark (one question per turn)"
        )
    if _CLOSED_START.search(question.lstrip(" \"'\u201c\u00ab(")):
        raise ElicitationOutputError(
            "question is a yes/no question; ask an open question"
        )
    if _LEADING_PATTERNS.search(question):
        raise ElicitationOutputError(
            "question is leading or gives advice; ask a neutral open question"
        )
    if _LEAKED_WORDS.search(question):
        raise ElicitationOutputError(
            "question mentions traits, scores or the profile; do not mention them"
        )
    return question


def _call_with_retries(
    client: ChatClient,
    messages: list[Message],
    temperature: float,
    validate: Callable[[str], Any],
    retries: int,
) -> Any:
    last_error: ElicitationOutputError | None = None
    for _ in range(retries + 1):
        raw = client.complete(messages, temperature=temperature)
        try:
            return validate(raw)
        except ElicitationOutputError as exc:
            last_error = exc
            messages = messages + [
                {"role": "assistant", "content": raw},
                {
                    "role": "user",
                    "content": (
                        f"Your reply was rejected: {exc}. Reply again with only "
                        "the corrected JSON object."
                    ),
                },
            ]
    assert last_error is not None
    raise last_error


# --- next_turn -------------------------------------------------------------------


def next_turn(
    client: ChatClient,
    *,
    context_paragraph: str = "",
    options: Sequence[str] = (),
    chat: Sequence[Any] = (),
    profile_summary: Mapping[str, Any] | None = None,
    similar_past_decisions: Sequence[Any] | None = None,
    retries: int = DEFAULT_RETRIES,
    prompt: LoadedPrompt | None = None,
    max_questions: int = MAX_QUESTIONS,
) -> NextTurn:
    """Return the next open question, or a ready signal.

    ``profile_summary`` (trait id to a state with ``status`` and ``n_decision``)
    and ``similar_past_decisions`` (items with ``date`` and ``text``) are
    optional. Leave them out for a chat-only role. After ``MAX_QUESTIONS``
    questions the role says ready without calling the model.
    """
    prompt = prompt or load_prompt("elicitation")
    has_user_message = bool(_user_texts(chat))
    asked = sum(1 for turn in chat if _turn_role(turn) != "user")
    if has_user_message and asked >= max_questions:
        return NextTurn(True, None, prompt.version, prompt.sha256)

    def validate(raw: str) -> NextTurn:
        data = _parse_json_object(raw)
        action = data.get("action")
        if action == "ready":
            if set(data) != {"action"}:
                raise ElicitationOutputError("a ready reply must be only the action")
            if not has_user_message:
                raise ElicitationOutputError(
                    "ready is not allowed before the person has answered a question"
                )
            return NextTurn(True, None, prompt.version, prompt.sha256)
        if action == "ask":
            if set(data) != {"action", "question"}:
                raise ElicitationOutputError(
                    "an ask reply must have exactly action and question"
                )
            return NextTurn(
                False, _check_question(data["question"]), prompt.version, prompt.sha256
            )
        raise ElicitationOutputError('action must be "ask" or "ready"')

    messages = _build_messages(
        prompt,
        "next_turn",
        context_paragraph,
        options,
        chat,
        profile_summary,
        similar_past_decisions,
    )
    return _call_with_retries(client, messages, NEXT_TURN_TEMPERATURE, validate, retries)


# --- consolidate -----------------------------------------------------------------


def _string_list(data: dict[str, Any], key: str) -> list[str]:
    value = data.get(key)
    if not isinstance(value, list) or not value:
        raise ElicitationOutputError(f"{key} must be a non-empty list")
    if not all(isinstance(item, str) for item in value):
        raise ElicitationOutputError(f"{key} must contain only strings")
    return value


def _dedupe(items: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        key = _normalize_quote(item).casefold()
        if key and key not in seen:
            seen.add(key)
            result.append(item.strip())
    return result


def consolidate(
    client: ChatClient,
    *,
    context_paragraph: str = "",
    options: Sequence[str] = (),
    chat: Sequence[Any] = (),
    retries: int = DEFAULT_RETRIES,
    prompt: LoadedPrompt | None = None,
) -> Consolidated:
    """Build the decision text and option list from the person's own words.

    The model returns quotes and options. Each one must appear verbatim
    (after the extraction normalization) in one of the person's own texts: the
    context paragraph, the options they listed, or one of their chat messages.
    Assistant messages are never a source. Anything else is rejected.
    """
    prompt = prompt or load_prompt("elicitation")
    if not _user_texts(chat):
        raise ElicitationError("nothing to consolidate: the person has not written in the chat")

    sources = [
        _normalize_quote(text)
        for text in (context_paragraph, *options, *_user_texts(chat))
        if text and text.strip()
    ]

    def grounded(piece: str) -> bool:
        normalized = _normalize_quote(piece)
        return bool(normalized) and any(normalized in source for source in sources)

    def validate(raw: str) -> Consolidated:
        data = _parse_json_object(raw)
        if set(data) != {"quotes", "options"}:
            raise ElicitationOutputError("reply must have exactly quotes and options")
        quotes = _string_list(data, "quotes")
        chosen_options = _string_list(data, "options")
        missing = [piece for piece in (*quotes, *chosen_options) if not grounded(piece)]
        if missing:
            raise ElicitationGroundingError(
                "these pieces are not verbatim from the person's own words: "
                + "; ".join(repr(piece) for piece in missing),
                missing,
            )
        unique_quotes = _dedupe(quotes)
        return Consolidated(
            decision_text=" ".join(unique_quotes),
            options=_dedupe(chosen_options),
            quotes=unique_quotes,
            prompt_version=prompt.version,
            prompt_sha256=prompt.sha256,
        )

    messages = _build_messages(prompt, "consolidate", context_paragraph, options, chat)
    return _call_with_retries(
        client, messages, CONSOLIDATE_TEMPERATURE, validate, retries
    )
