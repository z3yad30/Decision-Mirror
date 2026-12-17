"""Elicitation role (C4): asks the next open question, then collects the answers.

Two functions:

- ``next_turn`` takes the chat so far (and, if the caller allows it, a profile
  summary and similar past decisions) and returns the next open, non-leading
  question, or the interviewer's own closing line while it writes the reading.
  The closing line comes from the model every time: the role never substitutes a
  fixed sentence of its own for the interviewer's turn.
- ``consolidate`` builds one decision text and the option list from the
  person's own words only. The model returns quotes; the code checks that each
  quote is verbatim, using the same normalization as the extraction grounding
  check, and rejects anything that is not.

The role talks to the model through ``ChatClient`` and has no path to storage:
it takes the session's text as arguments and returns plain values.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from decision_mirror.advisory.prompt_registry import LoadedPrompt, load_prompt
from decision_mirror.common.json_reply import loads_object
from decision_mirror.advisory.constants import ADVICE_OPENING
from decision_mirror.common.llm import ChatClient, Message

logger = logging.getLogger(__name__)

# Same normalization the extraction grounding check uses (whitespace, curly
# quotes). Imported, not copied, so the two checks cannot drift apart.
from decision_mirror.extraction.validation import _normalize_quote

# First guesses, to be reviewed in the human evaluation (F3).
MAX_QUESTIONS = 6  # after this many questions the role says ready
MAX_QUESTION_CHARS = 300
MAX_REPLY_CHARS = 240  # the closing line said while the reading is written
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
# A closed question opens with an auxiliary and has no question word. The
# polite openers below ask for an account ("Can you tell me ...") and are open,
# so they are checked first (Stage 3, item 2).
_AUXILIARIES = (
    "is", "are", "was", "were", "do", "does", "did", "have", "has", "had",
    "will", "would", "can", "could", "should", "may",
)
_CLOSED_START = re.compile(
    r"^(?:" + "|".join(_AUXILIARIES) + r")\b",
    re.IGNORECASE,
)
_QUESTION_WORD = re.compile(
    r"\b(?:what|why|how|when|where|who|whom|whose|which)\b", re.IGNORECASE
)
_POLITE_OPENER = re.compile(
    r"^(?:can|could|would)\s+you\s+"
    r"(?:tell\s+me|walk\s+me\s+through|describe|explain|share|say\s+more)\b",
    re.IGNORECASE,
)


# A second ask joined on with a comma and "and": one question mark, two things
# asked. "What matters most, and how would your family react?"
_JOINED_ASK = re.compile(
    r",\s*and\s+(?:how|what|why|when|where|who|whom|whose|which|does|do|did|"
    r"is|are|was|were|would|could|can|will|has|have|had)\b",
    re.IGNORECASE,
)
_OPTION_STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "for", "with", "in", "on", "at",
    "my", "our", "your", "their", "his", "her", "its", "this", "that", "these",
    "those", "it", "them", "stay", "go", "be", "do", "get", "take", "make",
}


def joined_ask(question: str) -> bool:
    """True when one question mark hides a second ask joined on with "and"."""
    return bool(_JOINED_ASK.search(question or ""))


def _option_words(option: str) -> set[str]:
    words = {
        word
        for word in re.findall(r"[a-z0-9']+", (option or "").lower())
        if len(word) >= 3 and word not in _OPTION_STOPWORDS
    }
    return words


def asks_about(
    question: str, option: str, other_options: Sequence[str] = ()
) -> bool:
    """Whether one question refers to one option, tolerantly but specifically.

    The option is free text the person wrote, so the match is by word, not by
    phrase: a question refers to the option when it uses one of the option's
    own content words, or a word that starts the same way ("trial" against
    "trials", "company" against "company's"). Words the option shares with
    another option ("startup" in both "take the startup offer" and "ask the
    startup for a trial") do not count, because a question that mentions them
    has not told the two options apart. Plural and possessive forms are covered
    by the five-character stem; a synonym is not, which is the price of a check
    that never invents a match.
    """
    words = _option_words(option)
    if not words:
        return True  # nothing distinctive to look for; do not block a close
    shared: set[str] = set()
    for other in other_options:
        if other and other != option:
            shared |= _option_words(other)
    distinctive = words - shared or words
    asked = {
        word
        for word in re.findall(r"[a-z0-9']+", (question or "").lower())
    }
    stems = {word[:5] for word in asked if len(word) >= 3}
    return any(word in asked or word[:5] in stems for word in distinctive)


def uncovered_options(
    questions: Sequence[str], options: Sequence[str]
) -> list[str]:
    """The options no earlier question of this round refers to."""
    return [
        option
        for option in options
        if option
        and not any(
            asks_about(question, option, other_options=options)
            for question in questions
        )
    ]


def questions_in_round_text(chat: Sequence[Any]) -> list[str]:
    """The questions the assistant has asked since the last reading."""
    asked: list[str] = []
    for turn in chat:
        if _turn_role(turn) == "user":
            continue
        text = _turn_text(turn).strip()
        if text.startswith(ADVICE_OPENING):
            asked = []
            continue
        if text.endswith("?"):
            asked.append(text)
    return asked


_NUMBER = re.compile(
    r"\b(?:\d+(?:[.,]\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve)[\s-]*(?:day|days|week|weeks|month|months|year|years|"
    r"hour|hours|minute|minutes)\b|\b\d{4}\b|\b\d+%",
    re.IGNORECASE,
)
_EARLIER_MARKER = re.compile(r"\b(?:earlier|before|previously|last time)\b", re.IGNORECASE)


def facts_only_in_earlier_decisions(
    question: str,
    *,
    context_paragraph: str = "",
    chat: Sequence[Any] = (),
    similar_past_decisions: Sequence[Any] | None = None,
) -> list[str]:
    """Numbers, dates and durations the question uses that only a past decision holds.

    The person's context and their own messages in this conversation are theirs;
    a fact that appears only in a retrieved decision is something they said in
    another conversation, so a question may use it only while saying where it
    comes from ("in an earlier decision you mentioned ...").
    """
    here = " ".join(
        [context_paragraph or "", *(_turn_text(turn) for turn in chat)]
    ).casefold()
    earlier = " ".join(
        str(item.get("text") if isinstance(item, dict) else item)
        for item in (similar_past_decisions or ())
    ).casefold()
    if not earlier:
        return []
    stray: list[str] = []
    for match in _NUMBER.finditer(question or ""):
        fact = match.group(0).strip().casefold()
        if fact in here or fact not in earlier:
            continue
        stray.append(match.group(0).strip())
    if stray and _EARLIER_MARKER.search(question or ""):
        return []
    return stray


def is_closed_question(question: str) -> bool:
    """True when the question can be answered with yes or no.

    An auxiliary first, no question word anywhere, and not one of the polite
    openers that ask the person to give an account of something.
    """
    text = question.lstrip(" \"'\u201c\u00ab(")
    if text.startswith("\u0647\u0644"):  # the Arabic yes/no opener
        return True
    if _POLITE_OPENER.search(text):
        return False
    if not _CLOSED_START.search(text):
        return False
    return not _QUESTION_WORD.search(text)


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
    # What the interviewer says on the turn it stops asking. The model writes
    # it; there is no built-in sentence for the role to fall back on.
    reply: str | None = None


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
        {"date": _iso_date(_field(item, "date")), "text": _field(item, "text")}
        for item in decisions
    ]


def _iso_date(value: Any) -> Any:
    """A date or datetime as an ISO date string; anything else unchanged."""
    if hasattr(value, "date") and hasattr(value, "isoformat"):
        try:
            return value.date().isoformat()
        except TypeError:  # already a date
            return value.isoformat()
    return value


def _build_messages(
    prompt: LoadedPrompt,
    mode: str,
    context_paragraph: str,
    options: Sequence[str],
    chat: Sequence[Any],
    profile_summary: Mapping[str, Any] | None = None,
    similar_past_decisions: Sequence[Any] | None = None,
    wrap_up: bool = False,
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
    if wrap_up:
        # Enough has been asked: the model still writes the turn, but the only
        # allowed reply is the ready signal with its own closing line.
        payload["wrap_up"] = True
    return [
        {"role": "system", "content": prompt.text},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def _parse_json_object(raw: str) -> dict[str, Any]:
    """Read the reply through the shared tolerant reader (common/json_reply)."""
    return loads_object(
        raw,
        role="Elicitation",
        error=lambda messages: ElicitationOutputError("; ".join(messages)),
    )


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
    if joined_ask(question):
        raise ElicitationOutputError(
            "question asks two things: drop the second ask joined on with "
            "'and' and ask one thing at a time"
        )
    if is_closed_question(question):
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


def _check_reply(reply: Any) -> str:
    """The interviewer's own closing line, said while it writes the reading."""
    if not isinstance(reply, str) or not reply.strip():
        raise ElicitationOutputError(
            "a ready reply must carry the interviewer's own closing line in reply"
        )
    reply = reply.strip()
    if len(reply) > MAX_REPLY_CHARS:
        raise ElicitationOutputError(
            f"the closing line is longer than {MAX_REPLY_CHARS} characters"
        )
    if any(mark in reply for mark in _QUESTION_MARKS):
        raise ElicitationOutputError(
            "the closing line must not ask a question; ask with action ask instead"
        )
    if _LEAKED_WORDS.search(reply):
        raise ElicitationOutputError(
            "the closing line mentions traits, scores or the profile; do not mention them"
        )
    return reply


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


def questions_in_round(chat: Sequence[Any]) -> int:
    """How many questions the assistant has asked since the last reading.

    A round starts after the reading: the reading and a closing line are not
    questions, so they do not spend the budget.
    """
    asked = 0
    for turn in chat:
        if _turn_role(turn) == "user":
            continue
        text = _turn_text(turn).strip()
        if text.startswith(ADVICE_OPENING):
            asked = 0
            continue
        if text.endswith("?"):
            asked += 1
    return asked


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
    """Return the next open question, or the closing line before the reading.

    ``profile_summary`` (trait id to a state with ``status`` and ``n_decision``)
    and ``similar_past_decisions`` (items with ``date`` and ``text``) are
    optional. Leave them out for a chat-only role. After ``max_questions``
    questions the model is told to wrap up, so the closing line is still the
    interviewer's own words instead of a sentence the role supplies.
    """
    prompt = prompt or load_prompt("elicitation")
    has_user_message = bool(_user_texts(chat))
    asked = questions_in_round(chat)
    wrap_up = has_user_message and asked >= max_questions
    earlier_questions = questions_in_round_text(chat)

    def validate(raw: str, *, final: bool = False) -> NextTurn:
        data = _parse_json_object(raw)
        action = data.get("action")
        if action == "ready":
            if set(data) != {"action", "reply"}:
                raise ElicitationOutputError(
                    "a ready reply must be exactly action and reply"
                )
            if not has_user_message:
                raise ElicitationOutputError(
                    "ready is not allowed before the person has answered a question"
                )
            untouched = uncovered_options(earlier_questions, options)
            if untouched and not wrap_up:
                message = (
                    "an option the person listed has not been asked about yet: "
                    + "; ".join(untouched[:3])
                    + ". Ask about it instead of closing"
                )
                if not final:
                    raise ElicitationOutputError(message)
                # The budget is not spent and the retry still closed: keep the
                # person's turn moving rather than fail it, and say so.
                logger.warning(
                    "Elicitation closed with %s option(s) never asked about: %s",
                    len(untouched),
                    "; ".join(untouched[:3]),
                )
            return NextTurn(
                True,
                None,
                prompt.version,
                prompt.sha256,
                _check_reply(data["reply"]),
            )
        if action == "ask":
            if set(data) != {"action", "question"}:
                raise ElicitationOutputError(
                    "an ask reply must have exactly action and question"
                )
            if wrap_up:
                raise ElicitationOutputError(
                    "enough questions have been asked; reply ready with your "
                    "own closing line"
                )
            question = _check_question(data["question"])
            stray = facts_only_in_earlier_decisions(
                question,
                context_paragraph=context_paragraph,
                chat=chat,
                similar_past_decisions=similar_past_decisions,
            )
            if stray:
                # 4D item 7: soft. The question still goes to the person, and
                # the log names the fact so the prompt can be judged on it.
                logger.warning(
                    "Elicitation used a fact that only an earlier decision "
                    "holds, without saying so: %s",
                    ", ".join(stray[:3]),
                )
            return NextTurn(False, question, prompt.version, prompt.sha256)
        raise ElicitationOutputError('action must be "ask" or "ready"')

    messages = _build_messages(
        prompt,
        "next_turn",
        context_paragraph,
        options,
        chat,
        profile_summary,
        similar_past_decisions,
        wrap_up,
    )
    # The loop is written out here rather than shared with _call_with_retries so
    # the joined-ask rule can give way on the last attempt: a person waiting for
    # a reply is worse off with no question at all.
    last_error: ElicitationOutputError | None = None
    for attempt in range(retries + 1):
        final = attempt == retries
        raw = client.complete(messages, temperature=NEXT_TURN_TEMPERATURE)
        try:
            return validate(raw, final=final)
        except ElicitationOutputError as exc:
            if final and "asks two things" in str(exc):
                question = str(
                    (_parse_json_object(raw).get("question") or "")
                ).strip()
                logger.warning(
                    "Elicitation asked two things after one retry; the question "
                    "was used anyway so the person still gets a reply"
                )
                return NextTurn(
                    False, question, prompt.version, prompt.sha256
                )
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


# --- consolidate -----------------------------------------------------------------


def _string_list(data: dict[str, Any], key: str) -> list[str]:
    value = data.get(key)
    if not isinstance(value, list) or not value:
        raise ElicitationOutputError(f"{key} must be a non-empty list")
    if not all(isinstance(item, str) for item in value):
        raise ElicitationOutputError(f"{key} must contain only strings")
    if not all(item.strip() for item in value):
        # An empty piece is a malformed reply, not a grounding problem.
        raise ElicitationOutputError(f"{key} must not contain empty strings")
    return value


# Words that carry no content, so they must not make a piece look like the
# person's own. Kept short on purpose: this is a lenient check, not a parser.
_EMPTY_WORDS = frozenset(
    {
        "the", "and", "but", "for", "with", "that", "this", "have", "has", "had",
        "was", "were", "are", "you", "your", "yours", "his", "her", "hers",
        "they", "them", "their", "ours", "not", "n't", "its", "it's", "from",
        "into", "about", "than", "then", "there", "here", "when", "what",
        "which", "who", "how", "why", "all", "any", "can", "could", "would",
        "should", "will", "shall", "may", "might", "must", "just", "very",
        "too", "also", "because", "while", "still", "been", "being", "does",
        "did", "doing", "one", "two", "some", "more", "most", "much", "many",
    }
)
_PUNCTUATION = re.compile(r"[^\w\s]+", re.UNICODE)


def _comparison_key(text: str) -> str:
    """The form a piece and the person's text are compared in.

    Wider than the extraction normalization on purpose: the shape of a dash, a
    quote, a comma, a full stop, a capital or an accent is not something a
    person is asked to keep, so none of them can decide whether a quote is
    theirs.
    """
    folded = _normalize_quote(text).casefold()
    return _PUNCTUATION.sub(" ", folded).strip()


def _content_tokens(key: str) -> list[str]:
    return [word for word in key.split() if len(word) > 2 and word not in _EMPTY_WORDS]


def _grounded(piece: str, sources: Sequence[str], source_tokens: set[str]) -> bool:
    """Whether a piece is the person's own words, read leniently.

    An exact match after the comparison key is enough, and so is a piece that
    mostly uses the person's own words: half of its content words or more. A
    piece whose content words are nowhere in what the person wrote is refused.
    When the piece carries no content words at all, there is nothing to judge,
    so it passes rather than failing the approval on a technicality.
    """
    key = _comparison_key(piece)
    if not key:
        return True
    if any(key in source for source in sources):
        return True
    tokens = _content_tokens(key)
    if not tokens:
        return True
    found = sum(1 for token in tokens if token in source_tokens)
    if found == 0:
        return False
    return found / len(tokens) >= 0.5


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

    The model returns quotes and options. The person's own texts are the
    context paragraph they wrote, the options they listed and their messages in
    the chat; assistant messages are never a source. A piece passes when it
    matches one of those after the comparison key (dashes, quotes, punctuation,
    spacing and case folded away), or when it mostly uses the person's own
    words. Only a piece whose content words appear nowhere in what the person
    wrote is refused, and a piece with nothing to judge passes: a technicality
    must never fail an approval.
    """
    prompt = prompt or load_prompt("elicitation")
    if not _user_texts(chat):
        raise ElicitationError("nothing to consolidate: the person has not written in the chat")

    sources = [
        _comparison_key(text)
        for text in (context_paragraph, *options, *_user_texts(chat))
        if text and text.strip()
    ]
    source_tokens = {
        token for source in sources for token in _content_tokens(source)
    }

    def grounded(piece: str) -> bool:
        return _grounded(piece, sources, source_tokens)

    def validate(raw: str) -> Consolidated:
        data = _parse_json_object(raw)
        if set(data) != {"quotes", "options"}:
            raise ElicitationOutputError("reply must have exactly quotes and options")
        quotes = _string_list(data, "quotes")
        chosen_options = _string_list(data, "options")
        missing = [piece for piece in (*quotes, *chosen_options) if not grounded(piece)]
        if missing:
            raise ElicitationGroundingError(
                "these pieces are not from the person's own words: "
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
