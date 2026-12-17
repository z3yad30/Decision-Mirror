"""Advisor role (C5): writes one reading of the decision in front of the person.

The Advisor is descriptive, not a recommender. It receives the profile
(T01-T05 states and T06 states), the similar past decisions returned by C3
``find_relevant``, the current context, the options, this session's chat, and the
reading inputs worked out in code (``reading_inputs``: the condition the person
attached, the option they raised, the listed option that removes that condition,
and their own sentences as evidence). It asks the model through the shared
``ChatClient`` and returns an ``AdviceResponse`` of two fields: ``pattern`` and
``tension``. It never ranks the options and never tells the person what to do.

What it never does:
  * It has no storage, no embedder and no network handle. Everything it needs
    is passed in, and the only outside call is ``client.complete``.
  * It does not return what the model said without checking it. Validation is
    plain Python (``validate_advice``), not a request to the model.
  * It does not let the model decide what the session contains. The condition,
    the raised option and the evidence are computed here, and the reading has to
    name them.

Failure handling follows extraction: a reply that fails validation is retried
once with the list of problems, and if both attempts fail the attempt with the
fewest problems is shown so the session still has a reading, and the rejection is
logged. ``AdvisorOutputError`` carries ``empty_response``, ``not_json``,
``schema_violation``, ``semantic_violation`` or ``api_error``.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from decision_mirror.advisory.labels import label_hits
from decision_mirror.advisory.prompt_registry import load_prompt
from decision_mirror.app.schemas import AdviceResponse, RankedOption
from decision_mirror.common.config import Settings
from decision_mirror.common.config import settings as default_settings
from decision_mirror.advisory.constants import ADVICE_OPENING
from decision_mirror.advisory.tendencies import Tendency, build_tendencies
from decision_mirror.common.json_reply import loads_object
from decision_mirror.common.llm import ChatClient, Message
from decision_mirror.common.models import TraitId
from decision_mirror.profiling.aggregation import TraitState
from decision_mirror.profiling.self_consistency import T06State
from decision_mirror.retrieval.retrieval import RelevantDecision

ADVISOR_PROMPT_VERSION = "v1.1"

_PROFILE_TRAITS: tuple[TraitId, ...] = (
    TraitId.T01,
    TraitId.T02,
    TraitId.T03,
    TraitId.T04,
    TraitId.T05,
)

# Fixed sentences. They are built here, sent to the model, and required back
# word for word in the pattern, so the wording of the uncertainty never depends
# on the model.


def _sentence_few_decisions(count: int) -> str:
    noun = "decision" if count == 1 else "decisions"
    return (
        f"Limited historical evidence: this profile is based on only {count} "
        f"past {noun}, so it is not yet an established pattern."
    )


# ---------------------------------------------------------------- errors
class AdvisorOutputError(RuntimeError):
    """The model's reply was unusable. It is never turned into a recommendation.

    The problems are kept apart by tier: ``hard_errors`` are the ones that mean
    the reading may never be shown, ``soft_errors`` the style ones that may be
    shown and logged. ``errors`` holds both, for callers that only report.
    """

    def __init__(
        self,
        failure_type: str,
        errors: Sequence[str],
        attempts: int = 1,
        *,
        hard_errors: Sequence[str] | None = None,
        soft_errors: Sequence[str] | None = None,
    ) -> None:
        self.failure_type = failure_type
        self.errors = tuple(errors)
        self.hard_errors = tuple(errors if hard_errors is None else hard_errors)
        self.soft_errors = tuple(soft_errors or ())
        self.attempts = attempts
        super().__init__(
            f"advisor output rejected ({failure_type}): " + "; ".join(self.errors)
        )


# Every rule the validator applies has a name and a tier. A Hard rule means the
# reading is never shown to the person; a Soft rule is style, and a reading that
# breaks one may still be shown (Stage 2, review P0-1).
HARD = "hard"
SOFT = "soft"

RULES: dict[str, str] = {
    # Hard: the reading would mislead or expose the machinery.
    "not_json": HARD,
    "empty_response": HARD,
    "schema": HARD,
    "empty_field": HARD,
    "judgment_words": HARD,
    "invented_quote": HARD,
    "numbers": HARD,
    "trait_ids": HARD,
    "internal_vocabulary": HARD,
    "third_person": HARD,
    "invented_citation": HARD,
    "past_decision_claim": HARD,
    "generalisation": HARD,
    "no_options": HARD,
    "required_sentence": HARD,
    # Soft: style and register.
    "sentence_length": SOFT,
    "paragraph_count": SOFT,
    "character_limit": SOFT,
    "one_quote": SOFT,
    "restatement": SOFT,
    "adds_something_new": SOFT,
    "names_open_condition": SOFT,
    "raised_option": SOFT,
    "satisfy_wording": SOFT,
    "supported_by_parts": SOFT,
    "trait_label": HARD,
    "repeated_sentence": SOFT,
}


def tier_of(rule: str) -> str:
    """The tier a rule belongs to. An unknown rule is Hard, never assumed safe."""
    return RULES.get(rule, HARD)


class SoftProblems(list):
    """The soft messages, with the names of the rules that produced them."""

    def __init__(self, messages: Sequence[str] = (), *, rules: Sequence[str] = ()):
        super().__init__(messages)
        self.rules = list(rules)


class RuleProblems:
    """Collect rule failures by tier, so the caller can tell them apart."""

    def __init__(self) -> None:
        self.hard: list[str] = []
        self.soft: list[str] = []
        # The names of the rules that failed, in order, so a log line can say
        # which ones (4C.1).
        self.hard_rules: list[str] = []
        self.soft_rules: list[str] = []

    def add(self, rule: str, message: str) -> None:
        if tier_of(rule) == SOFT:
            self.soft.append(message)
            self.soft_rules.append(rule)
        else:
            self.hard.append(message)
            self.hard_rules.append(rule)

    def extend(self, rule: str, messages: Sequence[str]) -> None:
        for message in messages:
            self.add(rule, message)

    @property
    def all(self) -> list[str]:
        return [*self.hard, *self.soft]

    def __bool__(self) -> bool:
        return bool(self.hard or self.soft)


# ---------------------------------------------------------------- prompt
def load_advisor_prompt() -> tuple[str, str]:
    """Return the Advisor prompt text and its SHA-256.

    The prompt comes through the C2 prompt registry, so a placeholder entry is
    refused and a frozen prompt whose file changed raises. The returned hash is
    calculated from the file, not copied from the registry.
    """
    loaded = load_prompt("advisor", ADVISOR_PROMPT_VERSION)
    return loaded.text, loaded.sha256


# ---------------------------------------------------------------- history level
@dataclass(frozen=True)
class HistoryAssessment:
    level: str  # "no_data" | "quiz_only" | "few_decisions" | "established"
    decision_count: int
    quiz_count: int


def assess_history(
    profile: Mapping[TraitId, TraitState], settings: Settings | None = None
) -> HistoryAssessment:
    """Say how much decision history stands behind the profile.

    The project already defines the line: T06 stays hidden below
    ``t06_min_usable`` usable decisions, so fewer decisions than that counts as
    few. A trait's ``n_decision`` is the number of decision observations that
    carried weight, so the largest value over T01-T05 is the number of
    decisions the profile rests on.
    """
    limits = settings or default_settings
    states = [profile[trait] for trait in _PROFILE_TRAITS if trait in profile]
    scored = [state for state in states if state.score is not None]
    decision_count = max((state.n_decision for state in states), default=0)
    quiz_count = max((state.n_quiz for state in states), default=0)
    if not scored:
        level = "no_data"
    elif decision_count == 0:
        level = "quiz_only"
    elif decision_count < limits.t06_min_usable:
        level = "few_decisions"
    else:
        level = "established"
    return HistoryAssessment(level, decision_count, quiz_count)




# ---------------------------------------------------------------- evidence
def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 2)


def _citable_traits(
    profile: Mapping[TraitId, TraitState], t06: Mapping[TraitId, T06State]
) -> tuple[str, ...]:
    ids = [
        trait.value
        for trait in _PROFILE_TRAITS
        if trait in profile and profile[trait].score is not None
    ]
    if any(state.tier != "hidden" and state.value is not None for state in t06.values()):
        ids.append(TraitId.T06.value)
    return tuple(ids)


# ---------------------------------------------------------------- reading inputs
@dataclass(frozen=True)
class ReadingInputs:
    """What this session actually holds, worked out in code, not by the model.

    The reading is written from these, so the things a person leaves open do not
    depend on the model happening to notice them.
    """

    open_condition: str | None
    raised_option_sentence: str | None
    raised_option: str | None
    evidence: tuple[str, ...]

    def as_payload(self) -> dict[str, Any]:
        return {
            "open_condition": self.open_condition,
            "raised_option_sentence": self.raised_option_sentence,
            "raised_option": self.raised_option,
            "evidence": [
                {"id": f"E{index}", "text": text}
                for index, text in enumerate(self.evidence, start=1)
            ],
        }


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+", text or "") if part.strip()]


def reading_inputs(
    *, context: str, options: Sequence[str], person_words: Sequence[str]
) -> ReadingInputs:
    """The condition left open, the option the person raised, and their words.

    ``raised_option`` is the listed option that matches the sentence where the
    person proposed another way. It is the option that can remove the condition
    they attached, and the reading has to name it instead of guessing.
    """
    sentences: list[str] = []
    for text in (context, *person_words):
        sentences.extend(_sentences(text))
    condition = next(
        (item for item in sentences if _CONDITION.search(item) and len(item) >= 15),
        None,
    )
    # Every sentence where the person proposed another way; the one that
    # actually matches a listed option is the way out, not the one that merely
    # announces it.
    raised: str | None = None
    raised_option: str | None = None
    best: tuple[int, str, str] | None = None
    for item in sentences:
        if not _RAISED_OPTION.search(item) or len(item) < 15:
            continue
        words = _content_words(item)
        for option in options:
            overlap = len(words & _content_words(option))
            if overlap >= 2 and (best is None or overlap > best[0]):
                best = (overlap, option, item)
    if best is not None:
        _, raised_option, raised = best
    evidence: list[str] = []
    for text in (context, *person_words):
        for sentence in _sentences(text):
            if len(sentence.split()) >= 4 and sentence not in evidence:
                evidence.append(sentence)
    # Every sentence the person wrote is sent (4C.1). The old cap of twelve
    # dropped the newest answers, so the reading, the grounding check and the
    # ranking never saw them. The limit below is a safety valve, and it keeps
    # the newest sentences rather than the oldest.
    if len(evidence) > MAX_EVIDENCE_SENTENCES:
        evidence = evidence[-MAX_EVIDENCE_SENTENCES:]
    return ReadingInputs(condition, raised, raised_option, tuple(evidence))


def _chat_role(turn: Any) -> str:
    """The role the model sees: anyone who is not the person is the assistant."""
    role = turn.get("role") if isinstance(turn, Mapping) else getattr(turn, "role", "user")
    return "user" if str(role) == "user" else "assistant"


def _chat_text(turn: Any) -> str:
    text = turn.get("text") if isinstance(turn, Mapping) else getattr(turn, "text", "")
    return str(text or "")


def build_payload(
    *,
    context: str,
    options: Sequence[str],
    profile: Mapping[TraitId, TraitState],
    t06: Mapping[TraitId, T06State],
    similar: Sequence[RelevantDecision],
    history: HistoryAssessment,
    chat: Sequence[Any] = (),
    reading: ReadingInputs | None = None,
    observations: Sequence[Any] = (),
) -> dict[str, Any]:
    """The only data the model sees. It holds no user id, name or contact.

    Everything here is in words, not numbers: the reading may say "leans toward
    the long term" and may not say a score, a confidence or a trait id. The ids
    (`TD1`, `D1`, `E1`) exist so a later citation can be resolved to the thing it
    came from (Stage 4.1).
    """
    tendencies = build_tendencies(profile, observations)
    # A decision may appear twice: once as a similar decision, and again as the
    # quote behind a tendency. The repetition is accepted (4B.1): the quote is
    # the person's own words for that area, and dropping it leaves the tendency
    # with nothing behind it.

    # Stability is keyed by the tendency id, so one area has one name in the
    # payload and no trait id reaches the model (Stage 4A.1).
    tendency_id = {item.trait_id: item.id for item in tendencies}
    stability: dict[str, str] = {}
    for trait in _PROFILE_TRAITS:
        state6 = t06.get(trait)
        if state6 is None or getattr(state6, "tier", "hidden") == "hidden":
            continue
        value = getattr(state6, "value", None)
        if value is None or trait.value not in tendency_id:
            continue
        stability[tendency_id[trait.value]] = "stable" if float(value) >= 0.5 else "varied"

    similar_view = [
        {"id": f"D{index}", "date": item.date.date().isoformat(), "text": item.text}
        for index, item in enumerate(list(similar)[:3], start=1)
    ]

    evidence_view: list[dict[str, str]] = []
    if reading is not None:
        evidence_view = [
            {"id": f"E{index}", "text": text}
            for index, text in enumerate(reading.evidence, start=1)
        ]

    conversation = [
        {"role": _chat_role(turn), "text": _chat_text(turn)} for turn in chat
    ]

    return {
        "context": context,
        "options": list(options),
        "chat": conversation,
        "history": {"level": history.level},
        "tendencies": [item.as_payload() for item in tendencies],
        "stability": stability,
        "similar_decisions": similar_view,
        "session_evidence": evidence_view,
        "candidate_condition": (
            reading.open_condition if reading is not None else None
        ),
        "candidate_raised_option": (
            reading.raised_option if reading is not None else None
        ),
    }


def _normalize(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip().casefold()


def _advisor_error(messages: list[str]) -> AdvisorOutputError:
    return AdvisorOutputError("not_json", messages)


def _strict_json_loads(raw_text: str) -> Any:
    """Read a reply through the shared tolerant reader (common/json_reply)."""
    return loads_object(
        raw_text, role="Advisor", error=_advisor_error, require_object=False
    )


_RESPONSE_KEYS = {"pattern", "tension"}
_REQUIRED_RESPONSE_KEYS = {"pattern", "tension"}
_RANK_KEYS = {"option", "rank", "justification"}


_FORBIDDEN_WORDS = re.compile(
    r"\b(profile|trait|traits|score|scores|data)\b", re.IGNORECASE
)

MAX_SENTENCE_WORDS = 18

_NUMBERS = re.compile(r"\d")

_SCORE_WORDS = re.compile(r"\b(confidence|percentile)\b|\bT0[1-6]\b", re.IGNORECASE)

MAX_PATTERN_CHARS = 900

MAX_TENSION_CHARS = 500

_THIRD_PERSON = re.compile(r"\bthe user\b|\buser's\b|\bthe person\b", re.IGNORECASE)

_JUDGMENT_WORDS = (
    "good",
    "bad",
    "irrational",
    "inconsistent",
    "inconsistency",
    "inconsistencies",
    "illogical",
    "unreasonable",
    "foolish",
    "stupid",
    "reckless",
    "careless",
    "lazy",
    "flawed",
    "wrong",
)

_JUDGMENT_RE = re.compile(
    r"\b(" + "|".join(_JUDGMENT_WORDS) + r")\b", re.IGNORECASE
)

_BRACKET_RE = re.compile(r"\[([^\[\]]*)\]")

_BARE_TRAIT_RE = re.compile(r"\bT\d{2}\b", re.IGNORECASE)

_TOKEN_SPLIT_RE = re.compile(r"[,;\s]+")

_WHITESPACE_RE = re.compile(r"\s+")

_HISTORY_CLAIM_RES = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bsimilar (?:past |previous |earlier )?(?:decisions?|choices?|situations?)\b",
        r"\b(?:your|the) (?:past|previous|earlier|prior) (?:decisions?|choices?)\b",
        r"\bin the past\b",
        r"\bpreviously\b",
        r"\bearlier (?:decisions?|choices?)\b",
        r"\bhistory (?:shows|suggests|indicates)\b",
        (
            r"\b(?:you|they|he|she|the user|this user)\s+(?:has |have )?"
            r"(?:often|usually|always|never|repeatedly|consistently|typically)\b"
        ),
    )
)


def _schema_errors(data: Any) -> list[str]:
    if not isinstance(data, dict):
        return ["the reply must be one JSON object"]
    errors: list[str] = []
    for key in sorted(_REQUIRED_RESPONSE_KEYS - set(data)):
        errors.append(f"missing required field: {key}")
    for key in sorted(set(data) - _RESPONSE_KEYS):
        errors.append(f"unexpected field: {key}")
    for key in ("pattern", "tension"):
        if key in data and (not isinstance(data[key], str) or not data[key].strip()):
            errors.append(f"{key} must be a non-empty string")
    ranked = data.get("ranked_options")
    if "ranked_options" in data:
        if not isinstance(ranked, list) or not ranked:
            errors.append("ranked_options must be a non-empty list")
        else:
            for index, entry in enumerate(ranked):
                label = f"ranked_options[{index}]"
                if not isinstance(entry, dict):
                    errors.append(f"{label} must be an object")
                    continue
                for key in sorted(_RANK_KEYS - set(entry)):
                    errors.append(f"{label} is missing {key}")
                for key in sorted(set(entry) - _RANK_KEYS):
                    errors.append(f"{label} has unexpected field {key}")
                if "option" in entry and (
                    not isinstance(entry["option"], str) or not entry["option"].strip()
                ):
                    errors.append(f"{label}.option must be a non-empty string")
                if "rank" in entry and (
                    isinstance(entry["rank"], bool) or not isinstance(entry["rank"], int)
                ):
                    errors.append(f"{label}.rank must be an integer")
                if "justification" in entry and (
                    not isinstance(entry["justification"], str)
                    or not entry["justification"].strip()
                ):
                    errors.append(f"{label}.justification must be a non-empty string")
    return errors


def _citations(text: str) -> tuple[list[str], list[str]]:
    """Return (bracket tokens, bare trait ids written outside brackets)."""
    tokens: list[str] = []
    for match in _BRACKET_RE.finditer(text):
        inner = match.group(1).strip()
        parts = [part for part in _TOKEN_SPLIT_RE.split(inner) if part]
        tokens.extend(parts if parts else [""])
    bare = [m.group(0).upper() for m in _BARE_TRAIT_RE.finditer(_BRACKET_RE.sub(" ", text))]
    return tokens, bare


def _strip_fixed_sentence(text: str, sentence: str) -> str:
    """Remove one fixed sentence from ``text``, whatever its spacing or case."""
    words = [re.escape(word) for word in sentence.split()]
    if not words:
        return text
    return re.sub(r"\s+".join(words), " ", text, flags=re.IGNORECASE)


def _drop_person_quotes(text: str, person_text: str) -> str:
    """``text`` with every span the person wrote themselves taken out.

    A word is judgment when the Advisor says it about the person. When the
    person wrote it about themselves and the reading quotes them, it is their
    word, not the Advisor's (Stage 2 item 3).
    """
    if not person_text:
        return text
    kept = text
    for quoted in _QUOTED.findall(text):
        trimmed = quoted.strip(" \t\n,.;:!?")
        if trimmed and trimmed.lower() in person_text:
            kept = kept.replace(quoted, " ")
    return kept


def _text_errors(
    label: str,
    text: str,
    *,
    allowed_ids: frozenset[str],
    allowed_traits: frozenset[str],
    person_text: str = "",
) -> tuple[list[tuple[str, str]], int]:
    """Citation and judgment problems of one text, and how many valid citations it has.

    Each problem is a ``(rule name, message)`` pair, so the caller can tell a
    Hard rule from a Soft one without reading the message.
    """
    problems: list[tuple[str, str]] = []
    tokens, bare = _citations(text)
    valid = 0
    for token in tokens:
        if token in allowed_ids:
            valid += 1
        else:
            problems.append(("invented_citation", f"{label} cites unknown evidence: [{token}]"))
    for trait in bare:
        if trait not in allowed_traits:
            problems.append(("trait_ids", f"{label} mentions unknown trait id: {trait}"))
    without_citations = _BRACKET_RE.sub(" ", _drop_person_quotes(text, person_text))
    # A word the person used about their own life is their vocabulary, not a
    # judgment the reading made (4C.1).
    theirs = set(re.findall(r"[a-z']+", (person_text or "").lower()))
    for match in sorted({m.group(1).lower() for m in _JUDGMENT_RE.finditer(without_citations)}):
        if match in theirs:
            continue
        problems.append(("judgment_words", f"{label} uses judgment language: {match!r}"))
    return problems, valid


# A reading hands the person their own words back when a sentence says nothing
# they did not already say. That is an information test, not a phrase list: the
# sentence's content words are matched, in order, against theirs.
MAX_EVIDENCE_SENTENCES = 200
RESTATEMENT_OVERLAP = 0.8
MIN_CONTENT_WORDS_FOR_RESTATEMENT = 3
# Words that carry no information of their own. They are dropped before the
# comparison so a sentence is not made to look new by its grammar.
_FILLER_WORDS = frozenset(
    """
    about above after again against all also always am an and another any are
    because been before being below between both but by can could did do does
    doing done down during each even ever every few for from further had has
    have having he her here hers him his how if in into is it its just may me
    might more most much must my neither never no nor not now of off on once
    only or other our ours out over own same shall she should since so some
    still such than that the their them then there these they this those
    through to too under until up upon us very was we were what when where
    which while who whom why will with within would yet you your yours
    """.split()
)


def _lcs_length(left: Sequence[str], right: Sequence[str]) -> int:
    """Longest common subsequence of two word sequences, order preserved."""
    if not left or not right:
        return 0
    previous = [0] * (len(right) + 1)
    for word in left:
        current = [0]
        for index, other in enumerate(right, start=1):
            if word == other:
                current.append(previous[index - 1] + 1)
            else:
                current.append(max(previous[index], current[index - 1]))
        previous = current
    return previous[-1]


def _restates(sentence: str, person_sequence: Sequence[str]) -> bool:
    """True when every content word of the sentence is theirs, in their order."""
    words = [
        word
        for word in re.findall(r"[a-z']+", sentence.lower())
        if len(word) >= 3 and word not in _FILLER_WORDS
    ]
    if len(words) < MIN_CONTENT_WORDS_FOR_RESTATEMENT:
        return False
    shared = _lcs_length(words, list(person_sequence))
    return shared / len(words) >= RESTATEMENT_OVERLAP
_QUOTED = re.compile(r"[\"\u201c]([^\"\u201d]{12,})[\"\u201d]")
_CONDITION = re.compile(r"\b(?:if|unless|as long as|only if|provided that)\b", re.IGNORECASE)
_RAISED_OPTION = re.compile(
    r"\b(?:i could|another way|third (?:way|option)|or i could|what if i|there is a third)\b",
    re.IGNORECASE,
)
_ELEMENT_STOPWORDS = frozenset(
    "about after again against also another because before being could would should "
    "there these thing think those through under where which while with your yours "
    "want wants going have has that this from they them then than just like".split()
)


def _content_words(value: str) -> set[str]:
    words = re.findall(r"[a-z']+", value.lower())
    return {word for word in words if len(word) > 3 and word not in _ELEMENT_STOPWORDS}


def required_elements(person_words: Sequence[str]) -> list[tuple[str, str]]:
    """The condition the person attached, and the option they raised and dropped.

    Both are things the person said once and never resolved. A reading that
    names neither is a recap, whatever else it does well.
    """
    found: list[tuple[str, str]] = []
    for turn in person_words:
        for sentence in re.split(r"(?<=[.!?])\s+", turn or ""):
            text = sentence.strip()
            if len(text) < 15:
                continue
            if _CONDITION.search(text):
                found.append(("condition", text))
            elif _RAISED_OPTION.search(text):
                found.append(("option", text))
    return found


def _names_element(reading: str, element: str, minimum: int = 2) -> bool:
    wanted = _content_words(element)
    if not wanted:
        return True
    return len(wanted & _content_words(reading)) >= minimum


# The hedge has to be about what is known, not about anything else in the
# sentence: "the evidence is still early" counts, "you leave early" does not.


_PAST_CLAIM = re.compile(
    r"\b(?:past decision|past choice|earlier decision|last time|that mirrors|"
    r"a similar decision|when you chose|in a past|a decision you made|your past)\b",
    re.IGNORECASE,
)
_GENERALISATION = re.compile(
    r"\b(?:always|never|usually|tends? to|typically|pattern of)\b", re.IGNORECASE
)


def _evidence_word_sets(payload: Mapping[str, Any]) -> list[set[str]]:
    """The content words of everything the reading is allowed to rest on."""
    pieces: list[str] = []
    for item in payload.get("tendencies") or ():
        pieces.append(str(item.get("sentence") or ""))
        pieces.extend(str(quote) for quote in item.get("supporting_quotes") or ())
    for item in payload.get("similar_decisions") or ():
        pieces.append(str(item.get("text") or ""))
    for item in payload.get("session_evidence") or ():
        pieces.append(str(item.get("text") or ""))
    return [_content_words(piece) for piece in pieces if piece.strip()]


def check_advice(
    raw_text: str,
    *,
    options: Sequence[str],
    payload: Mapping[str, Any] | None = None,
    person_words: Sequence[str] = (),
    session_text: Sequence[str] = (),
    reading: ReadingInputs | None = None,
    previous_readings: Sequence[str] = (),
) -> tuple[AdviceResponse, list[str]]:
    """Check a model reply and return it as an ``AdviceResponse``.

    Deterministic and independent of the model. Hard problems raise
    ``AdvisorOutputError``; Soft ones come back with the reading so the caller
    can log them. The rules are the ones prompt v1.0 states:

      1. valid JSON, one object, the two fields, both non-empty;
      2. no numbers, trait ids, or the words profile, trait, score, data,
         confidence, percentile;
      3. second person, no judgment, and every quote verbatim from the person;
      4. a sentence about the person rests on something that was sent: a
         tendency, a supporting quote, a similar decision or a session sentence.
         A generalisation with nothing behind it ("always", "never", "usually",
         "tend to", "typically", "pattern of") is Hard; any other unsupported
         sentence is Soft;
      5. style: two paragraphs of pattern and one of tension, short sentences,
         one quote at most, nothing said twice, and no sentence reused from an
         earlier reading.
    """
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise AdvisorOutputError("empty_response", ["the reply was empty"])
    data = _strict_json_loads(raw_text)

    schema_errors = _schema_errors(data)
    if schema_errors:
        raise AdvisorOutputError("schema_violation", schema_errors)

    payload = payload or {}
    allowed_traits = frozenset(payload.get("citable_trait_ids") or ())
    allowed_ids: frozenset[str] = frozenset()
    problems = RuleProblems()
    evidence = _evidence_word_sets(payload)
    person_text = " ".join([*(session_text or ()), *(person_words or ())]).lower()

    for label in ("pattern", "tension"):
        text = data[label]
        found, _valid = _text_errors(
            label, text, allowed_ids=allowed_ids, allowed_traits=allowed_traits,
            person_text=person_text,
        )
        for rule, message in found:
            problems.add(rule, message)
        if _THIRD_PERSON.search(text):
            problems.add(
                "third_person",
                f"{label} must speak to the person as 'you', not about 'the user'",
            )
        if _NUMBERS.search(text) or _SCORE_WORDS.search(text):
            problems.add(
                "numbers",
                f"{label} must use plain words: no scores, numbers, percentages or trait ids",
            )
        limit = MAX_PATTERN_CHARS if label == "pattern" else MAX_TENSION_CHARS
        if len(text) > limit:
            problems.add(
                "character_limit", f"{label} is too long: keep it under {limit} characters"
            )
        if _FORBIDDEN_WORDS.search(text):
            problems.add(
                "internal_vocabulary",
                f"{label} must not talk about a profile, a trait, a score or data",
            )
        paragraphs = [part for part in re.split(r"\n\s*\n", text) if part.strip()]
        expected = 2 if label == "pattern" else 1
        if len(paragraphs) != expected:
            problems.add(
                "paragraph_count",
                f"{label} must be exactly {expected} paragraph(s), found {len(paragraphs)}",
            )
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            words = len(sentence.split())
            if words > MAX_SENTENCE_WORDS:
                problems.add(
                    "sentence_length",
                    f"{label} has a {words}-word sentence; keep every sentence to "
                    f"{MAX_SENTENCE_WORDS} words or fewer",
                )

    whole = f"{data['pattern']}\n{data['tension']}"
    # 4D item 8: a reading never names a trait label. The person reads plain
    # words about what they do, not the ontology's names for it.
    labels = label_hits(whole)
    if labels:
        problems.add(
            "trait_label",
            f"the reading uses a trait label ({labels[0]}); say it in plain words",
        )
    quotes = [q.strip() for q in _QUOTED.findall(whole)]
    trimmed = {q: q.strip(" \t\n,.;:!?") for q in quotes}
    verbatim = [q for q in quotes if trimmed[q] and trimmed[q].lower() in person_text]
    for quoted in quotes:
        if quoted and trimmed[quoted].lower() not in person_text:
            problems.add(
                "invented_quote",
                "the reading quotes words the person never wrote: "
                f"{quoted[:60]!r}",
            )
    their_quotes = [
        q
        for q in verbatim
        if any(trimmed[q].lower() in (turn or "").lower() for turn in person_words)
    ]
    if len(their_quotes) > 1:
        problems.add(
            "one_quote",
            "the reading quotes the person's own answers more than once; one "
            "quote is evidence, more is restatement",
        )

    # 4. the grounding rule: a sentence about the person has to rest on
    # something that was sent with this request.
    for sentence in re.split(r"(?<=[.!?])\s+", whole):
        if not re.search(r"\byou\b|\byour\b|\byours\b", sentence, re.IGNORECASE):
            continue
        words = _content_words(sentence)
        if len(words) < 3:
            continue
        if any(trimmed[q] and trimmed[q].lower() in sentence.lower() for q in verbatim):
            continue
        if any(len(words & piece) >= 2 for piece in evidence):
            continue
        if _GENERALISATION.search(sentence):
            problems.add(
                "generalisation",
                "the reading generalises about the person with nothing sent to "
                f"support it: {sentence.strip()[:70]!r}",
            )
        else:
            problems.add(
                "supported_by_parts",
                "this sentence says something about the person that no tendency, "
                f"quote, decision or session sentence supports: {sentence.strip()[:70]!r}",
            )

    # 4a. NFR-10 is a line the screen shows from history.level (4C.1). Asking
    # the model for it produced a filler sentence, so the rule is gone from the
    # reading; the level travels with the response instead.

    # 4b. a past decision may only be one that was actually sent.
    if not (payload.get("similar_decisions") or ()):
        for label in ("pattern", "tension"):
            text = _BRACKET_RE.sub(" ", data[label])
            if any(
                regex.search(text) for regex in (*_HISTORY_CLAIM_RES, _PAST_CLAIM)
            ):
                problems.add(
                    "past_decision_claim",
                    f"{label} refers to past decisions but none were found for this user",
                )

    # 5. nothing said twice, and nothing reused from an earlier reading.
    person_sequence: list[str] = []
    for text in (*(session_text or ()), *(person_words or ())):
        for word in re.findall(r"[a-z']+", (text or "").lower()):
            if len(word) >= 3 and word not in _FILLER_WORDS:
                person_sequence.append(word)
    restating = [
        sentence.strip()
        for sentence in re.split(r"(?<=[.!?])\s+", whole)
        if _restates(sentence, person_sequence)
    ]
    if restating:
        problems.add(
            "restatement",
            "the reading hands the person their own words back, sentence by "
            f"sentence: {restating[0][:70]!r} says only what they already said",
        )
    earlier = {
        _normalize(sentence)
        for text in previous_readings or ()
        for sentence in re.split(r"(?<=[.!?])\s+", text)
        if sentence.strip()
    }
    for sentence in re.split(r"(?<=[.!?])\s+", whole):
        if sentence.strip() and _normalize(sentence) in earlier:
            problems.add(
                "repeated_sentence",
                "the reading repeats a sentence from an earlier reading: "
                f"{sentence.strip()[:70]!r}",
            )
            break

    # 6. the hints, only when the code found something to hint at.
    if reading is not None:
        if reading.open_condition and not _names_element(whole, reading.open_condition):
            problems.add(
                "names_open_condition",
                "the reading never names what the person left open; name the "
                "unresolved condition in their own terms",
            )
        if reading.raised_option and not _names_element(whole, reading.raised_option):
            problems.add(
                "raised_option",
                "the reading never names the option the person raised as a way "
                f"out ({reading.raised_option!r}); say what choosing it would settle",
            )

    if problems.hard:
        raise AdvisorOutputError(
            "semantic_violation",
            problems.all,
            hard_errors=problems.hard,
            soft_errors=problems.soft,
        )

    return (
        AdviceResponse(
            pattern=data["pattern"].strip(),
            tension=data["tension"].strip(),
            options=list(options),
            ranked_options=[],
        ),
        SoftProblems(problems.soft, rules=problems.soft_rules),
    )


def validate_advice(
    raw_text: str,
    *,
    options: Sequence[str],
    payload: Mapping[str, Any] | None = None,
    person_words: Sequence[str] = (),
    session_text: Sequence[str] = (),
    reading: ReadingInputs | None = None,
    previous_readings: Sequence[str] = (),
) -> AdviceResponse:
    """Check a reply and return it, raising when any Hard rule fails."""
    response, _soft = check_advice(
        raw_text,
        options=options,
        payload=payload,
        person_words=person_words,
        session_text=session_text,
        reading=reading,
        previous_readings=previous_readings,
    )
    return response


# ---------------------------------------------------------------- the role
def _clean_options(options: Sequence[str]) -> list[str]:
    if isinstance(options, str) or not isinstance(options, Sequence):
        raise TypeError("options must be a list of strings")
    cleaned: list[str] = []
    for index, option in enumerate(options):
        if not isinstance(option, str):
            raise TypeError(f"options[{index}] must be a string")
        text = option.strip()
        if not text:
            raise ValueError(f"options[{index}] is empty")
        cleaned.append(text)
    if not cleaned:
        raise ValueError("at least one option is required")
    if len(set(cleaned)) != len(cleaned):
        raise ValueError("options must be unique")
    return cleaned


logger = logging.getLogger(__name__)


def _retry_message(error: AdvisorOutputError) -> str:
    """What the model is told after a rejected attempt: both tiers, labelled."""
    lines = ["Your previous reply was rejected for these reasons:"]
    if error.hard_errors:
        lines.append("Must be fixed (a reading that breaks these is never shown):")
        lines.extend(f"- {problem}" for problem in error.hard_errors)
    if error.soft_errors:
        lines.append("Should be fixed (style; a reading that breaks these is still shown):")
        lines.extend(f"- {problem}" for problem in error.soft_errors)
    lines.append(
        "Return the corrected JSON object only, following every rule in the "
        "instructions, with no text outside the JSON."
    )
    return "\n".join(lines)


def advise(
    *,
    client: ChatClient,
    context: str,
    options: Sequence[str],
    profile: Mapping[TraitId, TraitState],
    t06: Mapping[TraitId, T06State],
    similar: Sequence[RelevantDecision],
    chat: Sequence[Any] = (),
    observations: Sequence[Any] = (),
    settings: Settings | None = None,
    prompt: str | None = None,
    max_attempts: int = 2,
) -> AdviceResponse:
    """Rank ``options`` for ``context`` using only the evidence passed in.

    ``profile`` and ``t06`` are the outputs of ``compute_profile`` and
    ``compute_t06``; ``similar`` is the list returned by C3 ``find_relevant``
    (empty when nothing was close enough). Nothing is read or written anywhere
    else. Raises ``AdvisorOutputError`` when no valid reply is obtained.
    """
    if not isinstance(context, str) or not context.strip():
        raise ValueError("context must be a non-empty string")
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
        raise ValueError("max_attempts must be an integer of at least 1")
    clean_options = _clean_options(options)

    history = assess_history(profile, settings)
    person_words = [
        turn.get("text", "") if isinstance(turn, Mapping) else getattr(turn, "text", "")
        for turn in chat
        if (turn.get("role") if isinstance(turn, Mapping) else getattr(turn, "role", ""))
        == "user"
    ]
    reading = reading_inputs(
        context=context.strip(), options=clean_options, person_words=person_words
    )
    payload = build_payload(
        context=context.strip(),
        options=clean_options,
        profile=profile,
        t06=t06,
        similar=similar,
        history=history,
        chat=chat,
        reading=reading,
        observations=observations,
    )
    previous_readings = [
        _chat_text(turn)
        for turn in chat
        if _chat_role(turn) == "assistant"
        and _chat_text(turn).lstrip().startswith(ADVICE_OPENING)
    ]
    system_text = prompt if prompt is not None else load_advisor_prompt()[0]
    messages: list[Message] = [
        {"role": "system", "content": system_text},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, indent=2)},
    ]
    last_error: AdvisorOutputError | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            reply = client.complete(messages, temperature=0.0)
        except Exception as error:  # the client's failure is reported, not hidden
            raise AdvisorOutputError(
                "api_error", [f"{type(error).__name__}: {error}"], attempt
            ) from error
        try:
            response, soft = check_advice(
                reply,
                options=clean_options,
                payload=payload,
                person_words=person_words,
                session_text=[context, *clean_options],
                reading=reading,
                previous_readings=previous_readings,
            )
            if soft:
                # Style only: the reading is shown and the count is logged with
                # the prompt version. The messages themselves quote the person's
                # sentences, so they stay out of the log.
                logger.warning(
                    "Advisor returned a reading with %s soft problem(s) %s (prompt %s)",
                    len(soft),
                    sorted(set(getattr(soft, "rules", ()))),
                    ADVISOR_PROMPT_VERSION,
                )
            return response
        except AdvisorOutputError as error:
            # Say which rule rejected this attempt, so a session without a
            # reading can be traced to the check that kept refusing it.
            logger.warning(
                "Advisor attempt %s of %s rejected (%s): %s",
                attempt,
                max_attempts,
                error.failure_type,
                "; ".join(error.errors),
            )
            last_error = AdvisorOutputError(
                error.failure_type,
                error.errors,
                attempt,
                hard_errors=error.hard_errors,
                soft_errors=error.soft_errors,
            )
            messages = [
                *messages,
                {"role": "assistant", "content": reply if isinstance(reply, str) else ""},
                {"role": "user", "content": _retry_message(error)},
            ]
    # No attempt produced a reading that passes the Hard rules, and an
    # unvalidated reply is never shown (Stage 2 item 2).
    assert last_error is not None
    raise last_error
