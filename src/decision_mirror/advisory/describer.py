"""Describer role (C6): a short, neutral description of the profile.

``describe`` takes the trait scores and confidences of T01 to T05 and nothing
else, asks the model through ``ChatClient`` and returns plain text for the
dashboard. The model reply is checked in Python by ``validate_description``,
and a reply that fails is never returned: like Elicitation, the role retries
once with the reasons and then raises ``DescriberOutputError``.

The role takes no store and no past decisions, so it has no way to read or
write anything. An empty profile (no trait has a score) gets a fixed sentence
and the model is not called.

Confidence. The aggregation policy (``docs/design/aggregation_policy.md``,
status PROPOSED, not yet approved) defines confidence as ``W / (W + k)`` with
``k = 1``, so 0.5 is exactly one unit of weighted evidence. No approved
"low confidence" line exists in the project, so ``LOW_CONFIDENCE_BELOW`` (0.5)
is a PROVISIONAL choice of C6 that fits that proposed policy: a quiz-only trait
(at most 0.429) is low, three moderate decisions (0.677 and up) are not. A
missing confidence counts as low.

Length. No dashboard or UI contract defines a limit for this text.
``MAX_DESCRIPTION_CHARS`` (600) is a PROVISIONAL first guess for a dashboard
card, not a project requirement, to be reviewed in the human evaluation (F3).
The prompt asks for two to five sentences in one paragraph; the validator
enforces that count.

Limits of the validator. It is a word and number check, not a reader. It
rejects what it can recognise (numbers, trait names and their usual wording,
judgment words, certainty words next to a low-confidence trait, history
claims) and cannot tell whether a sentence is a fair summary of a score.
"""
from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from decision_mirror.advisory.prompt_registry import LoadedPrompt, load_prompt
from decision_mirror.common.llm import ChatClient, Message
from decision_mirror.common.models import TRAIT_NAMES, TraitId

# PROVISIONAL choices of C6, not approved project requirements; to be reviewed
# in the human evaluation (F3).
LOW_CONFIDENCE_BELOW = 0.5  # confidence 0.5 = one unit of weighted evidence (PROPOSED policy)
MAX_DESCRIPTION_CHARS = 600
MIN_SENTENCES = 2  # the prompt asks for two to five sentences
MAX_SENTENCES = 5
DESCRIBE_TEMPERATURE = 0.2
DEFAULT_RETRIES = 1  # one corrected retry after a rejected reply

EMPTY_PROFILE_TEXT = (
    "There is not enough information yet to describe a decision-making profile. "
    "More information is needed before any trait can be described."
)

DESCRIBED_TRAITS: tuple[TraitId, ...] = (
    TraitId.T01,
    TraitId.T02,
    TraitId.T03,
    TraitId.T04,
    TraitId.T05,
)


# ---------------------------------------------------------------- errors
class DescriberError(Exception):
    """Base class for every Describer problem."""


class DescriberOutputError(DescriberError, ValueError):
    """The model's reply is not usable and was still bad after the retries."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = tuple(errors)
        super().__init__("; ".join(self.errors))


# ---------------------------------------------------------------- input
@dataclass(frozen=True)
class TraitInput:
    """One supplied trait: its score and confidence, and whether it is low."""

    trait_id: TraitId
    score: float | None
    confidence: float | None
    low_confidence: bool

    @property
    def name(self) -> str:
        return TRAIT_NAMES[self.trait_id]


@dataclass(frozen=True)
class Description:
    text: str
    prompt_version: str | None  # None when the model was not called
    prompt_sha256: str | None
    used_model: bool


def _field(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, Mapping) else getattr(value, name, None)


def _unit_number(value: Any, label: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a number between 0 and 1 or null")
    number = float(value)
    if math.isnan(number) or not 0.0 <= number <= 1.0:
        raise ValueError(f"{label} must be a number between 0 and 1 or null")
    return number


def prepare_traits(
    profile: Mapping[Any, Any] | Sequence[Any],
    *,
    low_confidence_below: float = LOW_CONFIDENCE_BELOW,
) -> tuple[TraitInput, ...]:
    """Turn a profile into the supplied traits, in T01 to T05 order.

    ``profile`` is a mapping from trait id (``TraitId`` or ``"T01"``) to anything
    with ``score`` and ``confidence`` (a ``TraitState``, a ``TraitProfile`` or a
    dict), or a list of such items that carry their own ``trait_id``. T06 and
    any other key is ignored: the Describer describes scores only. A trait that
    is left out is "not supplied"; a trait with ``score`` ``None`` is supplied
    without a score. Scores and confidences are rounded to two decimals, which
    is also what the model is sent.
    """
    items: dict[str, Any] = {}
    if isinstance(profile, Mapping):
        for key, state in profile.items():
            items[key.value if isinstance(key, TraitId) else str(key)] = state
    else:
        for state in profile:
            trait_id = _field(state, "trait_id")
            items[trait_id.value if isinstance(trait_id, TraitId) else str(trait_id)] = state

    result: list[TraitInput] = []
    for trait in DESCRIBED_TRAITS:
        if trait.value not in items:
            continue
        state = items[trait.value]
        score = _unit_number(_field(state, "score"), f"{trait.value} score")
        confidence = _unit_number(_field(state, "confidence"), f"{trait.value} confidence")
        score = None if score is None else round(score, 2)
        confidence = None if confidence is None else round(confidence, 2)
        low = confidence is None or confidence < low_confidence_below
        result.append(TraitInput(trait, score, confidence, low))
    return tuple(result)


def has_scores(traits: Sequence[TraitInput]) -> bool:
    return any(item.score is not None for item in traits)


def build_payload(traits: Sequence[TraitInput]) -> dict[str, Any]:
    """The only data the model sees: names, scores and confidences."""
    return {
        "traits": [
            {
                "trait_id": item.trait_id.value,
                "trait_name": item.name,
                "score": item.score,
                "confidence": item.confidence,
                "confidence_level": (
                    "none" if item.score is None else "low" if item.low_confidence else "adequate"
                ),
            }
            for item in traits
        ]
    }


# ---------------------------------------------------------------- validator
# How each trait is usually named (NAME) and described (POLE), from the
# ontology in the extraction prompt. A trait that was not supplied must not
# appear in either form; a trait without a score must not be given a POLE.
_WORDS: dict[TraitId, tuple[re.Pattern[str], re.Pattern[str]]] = {
    TraitId.T01: (
        re.compile(r"\bT01\b|risk[- ]tolerance", re.IGNORECASE),
        re.compile(r"\brisk\w*", re.IGNORECASE),
    ),
    TraitId.T02: (
        re.compile(r"\bT02\b|time[- ]horizon|time[- ]orientation", re.IGNORECASE),
        re.compile(
            r"present[- ](?:focus\w*|lean\w*)|future[- ](?:focus\w*|lean\w*|orient\w*)"
            r"|(?:short|long|near)[- ]term",
            re.IGNORECASE,
        ),
    ),
    TraitId.T03: (
        re.compile(r"\bT03\b|locus of priority|\blocus\b", re.IGNORECASE),
        re.compile(
            r"other[- ](?:cent\w*|lean\w*|focus\w*)|self[- ](?:cent\w*|lean\w*|focus\w*)"
            r"|own interests|interests of others|others'? interests",
            re.IGNORECASE,
        ),
    ),
    TraitId.T04: (
        re.compile(r"\bT04\b|decisiveness|decision speed", re.IGNORECASE),
        re.compile(
            r"deliberat\w*|intuitive|quick(?:er|ly)? (?:to )?decid\w*|quick decisions?"
            r"|decides? quickly|fast decisions?",
            re.IGNORECASE,
        ),
    ),
    TraitId.T05: (
        re.compile(r"\bT05\b|emotional vs\.? analytical|emotional weighting", re.IGNORECASE),
        re.compile(r"emotion\w*|analytic\w*|\bgut\b|feelings?", re.IGNORECASE),
    ),
    TraitId.T06: (
        re.compile(r"\bT06\b|self[- ]consistency", re.IGNORECASE),
        re.compile(r"\bconsisten\w*", re.IGNORECASE),
    ),
}

JUDGMENT_WORDS = (
    "good", "bad", "irrational", "inconsistent", "inconsistency", "inconsistencies",
    "illogical", "unreasonable", "foolish", "stupid", "reckless", "careless", "lazy",
    "flawed", "wrong", "better", "worse", "best", "worst", "weak", "weakness", "poor",
    "impulsive", "immature", "irresponsible", "should", "ought",
)
_JUDGMENT_RE = re.compile(r"\b(" + "|".join(JUDGMENT_WORDS) + r")\b", re.IGNORECASE)

# Claims about where the scores come from or how they changed: none of that was
# sent, so none of it can be said.
_UNSUPPORTED_RE = re.compile(
    r"\bquiz\b|\bquestionnaire\b|\bhistory\b|\bover time\b|\btrends?\b"
    r"|\b(?:past|previous|recorded|recent|several|many|few|your) decisions?\b"
    r"|\b(?:has|have) (?:changed|shifted|grown|improved)\b|\bshifted\b"
    r"|\balways\b|\bnever\b",
    re.IGNORECASE,
)

_CERTAINTY_RE = re.compile(
    r"\b(?:definitely|certainly|clearly|undoubtedly|unquestionably|absolutely|obviously"
    r"|firmly|strongly|established|proven|consistently|for sure|without doubt"
    r"|well[- ]established|reliably|confident(?:ly)?)\b",
    re.IGNORECASE,
)
_TENTATIVE_RE = re.compile(
    r"\b(?:tentative(?:ly)?|early|initial|preliminary|may|might|could|possibly|perhaps"
    r"|appears?|seems?|suggest\w*|limited evidence|little evidence|so far)\b",
    re.IGNORECASE,
)
_NO_EVIDENCE_RE = re.compile(
    r"\b(?:not enough|no score|no evidence|insufficient|not yet|too little|unavailable"
    r"|no data|no information)\b",
    re.IGNORECASE,
)

_TRAIT_ID_RE = re.compile(r"\bT0\d\b", re.IGNORECASE)
_NUMBER_RE = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?)(\s*%|\s+percent\b)?", re.IGNORECASE)
_NUMBER_WORDS_RE = re.compile(
    r"\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|dozen|hundred"
    r"|half|twice|percent)\b",
    re.IGNORECASE,
)
_MARKDOWN_RE = re.compile(r"```|\*\*|^\s*(?:[-*#>]|\d+\.)\s", re.MULTILINE)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


# --- the person-facing description (v0.2) ---------------------------------
# The dashboard summary describes how the person decides, not the numbers: no
# trait ids, no scores, no "towards the X end". It is written from the same
# evidence the profile rests on, so it reads like the reading does.
PERSON_PROMPT_VERSION = "v0.2"
PERSON_MAX_CHARS = 320
PERSON_MIN_SENTENCES = 2
PERSON_MAX_SENTENCES = 4
_PERSON_BANNED_RE = re.compile(
    r"\bT0[1-6]\b|risk[- ]tolerance|time[- ]horizon|locus of priority|decisiveness"
    r"|self[- ]consistency|emotional weighting|\bprofiles?\b|\bscores?\b|\btraits?\b"
    r"|\bdata\b|\bpercent\w*|toward[s]? the [\w-]+ end",
    re.IGNORECASE,
)
_PERSON_DIGITS_RE = re.compile(r"\d")


def build_person_payload(
    traits: Sequence[TraitInput], evidence: Sequence[str]
) -> dict[str, Any]:
    """What the person-facing describer sees: areas, their strength, and quotes."""
    return {
        "tendencies": [
            {
                "area": item.name,
                "strength": item.score,
                "evidence": (
                    "none"
                    if item.score is None
                    else "thin"
                    if item.low_confidence
                    else "adequate"
                ),
            }
            for item in traits
        ],
        "evidence": [quote for quote in evidence if isinstance(quote, str) and quote.strip()][:10],
    }


def validate_person_description(text: Any) -> str:
    """Check the person-facing summary and return it cleaned."""
    if not isinstance(text, str) or not text.strip():
        raise DescriberOutputError(["the description must be a non-empty string"])
    cleaned = " ".join(text.split())
    errors: list[str] = []
    if len(cleaned) > PERSON_MAX_CHARS:
        errors.append(
            f"description is longer than {PERSON_MAX_CHARS} characters ({len(cleaned)})"
        )
    if _MARKDOWN_RE.search(cleaned):
        errors.append("description must be plain text without markdown or lists")
    if _PERSON_DIGITS_RE.search(cleaned):
        errors.append("description must not contain numbers")
    for match in sorted({m.group(0) for m in _PERSON_BANNED_RE.finditer(cleaned)}):
        errors.append(f"mentions a trait, a score or the profile: {match!r}")
    for word in sorted({m.group(1).lower() for m in _JUDGMENT_RE.finditer(cleaned)}):
        errors.append(f"uses judgment language: {word!r}")
    for match in _UNSUPPORTED_RE.finditer(cleaned):
        errors.append(f"makes a claim that was not supplied: {match.group(0)!r}")
    sentences = [s for s in _SENTENCE_SPLIT_RE.split(cleaned) if s.strip()]
    if not PERSON_MIN_SENTENCES <= len(sentences) <= PERSON_MAX_SENTENCES:
        errors.append(
            f"description must have {PERSON_MIN_SENTENCES} to {PERSON_MAX_SENTENCES} "
            f"sentences (found {len(sentences)})"
        )
    if errors:
        raise DescriberOutputError(list(dict.fromkeys(errors)))
    return cleaned


def describe_person(
    client: ChatClient,
    profile: Mapping[Any, Any] | Sequence[Any],
    evidence: Sequence[str] = (),
    *,
    retries: int = DEFAULT_RETRIES,
    prompt: LoadedPrompt | None = None,
    low_confidence_below: float = LOW_CONFIDENCE_BELOW,
) -> Description:
    """Describe how this person decides, from their traits and their own words."""
    traits = prepare_traits(profile, low_confidence_below=low_confidence_below)
    if not has_scores(traits):
        return Description(EMPTY_PROFILE_TEXT, None, None, False)

    prompt = prompt or load_prompt("describer", PERSON_PROMPT_VERSION)
    messages: list[Message] = [
        {"role": "system", "content": prompt.text},
        {
            "role": "user",
            "content": json.dumps(
                build_person_payload(traits, evidence), ensure_ascii=False
            ),
        },
    ]
    last_error: DescriberOutputError | None = None
    for _ in range(retries + 1):
        raw = client.complete(messages, temperature=DESCRIBE_TEMPERATURE)
        try:
            text = validate_person_description(_parse_reply(raw))
            return Description(text, prompt.version, prompt.sha256, True)
        except DescriberOutputError as error:
            last_error = error
            messages = [
                *messages,
                {"role": "assistant", "content": raw if isinstance(raw, str) else ""},
                {
                    "role": "user",
                    "content": (
                        "Your reply was rejected: " + "; ".join(error.errors)
                        + ". Reply again with only the corrected JSON object."
                    ),
                },
            ]
    assert last_error is not None
    raise last_error


def _allowed_numbers(traits: Sequence[TraitInput]) -> tuple[set[Decimal], set[int]]:
    """Decimals as sent (``0.62``) and whole percentages of them (``62%``)."""
    decimals: set[Decimal] = set()
    percents: set[int] = set()
    for item in traits:
        for value in (item.score, item.confidence):
            if value is not None:
                decimals.add(Decimal(str(round(value, 2))).normalize())
                percents.add(round(value * 100))
    return decimals, percents


def _number_errors(text: str, traits: Sequence[TraitInput]) -> list[str]:
    decimals, percents = _allowed_numbers(traits)
    errors: list[str] = []
    scrubbed = _TRAIT_ID_RE.sub(" ", text)
    for match in _NUMBER_RE.finditer(scrubbed):
        token = match.group(1).replace(",", ".")
        is_percent = match.group(2) is not None
        if is_percent:
            ok = "." not in token and int(token) in percents
        else:
            ok = Decimal(token).normalize() in decimals
        if not ok:
            errors.append(f"number was not supplied: {match.group(0).strip()!r}")
    for match in _NUMBER_WORDS_RE.finditer(scrubbed):
        errors.append(f"number or amount written in words was not supplied: {match.group(0)!r}")
    return errors


def _mentions(sentence: str, trait: TraitId) -> bool:
    name, pole = _WORDS[trait]
    return bool(name.search(sentence) or pole.search(sentence))


def validate_description(
    text: Any, traits: Sequence[TraitInput]
) -> str:
    """Check a description against the supplied traits and return it cleaned.

    Deterministic and independent of the model. Raises ``DescriberOutputError``
    listing every problem found. Rules:

      1. a non-empty single paragraph (no line breaks) of at most
         ``MAX_DESCRIPTION_CHARS`` characters, without markdown, of two to five
         sentences (a decimal such as 0.62 is not a sentence boundary);
      2. every number is one that was supplied (as sent, or as a whole percent),
         and no amount is written in words;
      3. no trait that was not supplied is mentioned, by id, name or usual wording
         (T06 included);
      4. no judgment words, and no claim about quiz, history, change over time;
      5. a sentence about a low-confidence trait contains tentative wording and no
         certainty wording;
      6. a trait without a score is mentioned only as having no evidence yet, and is
         given no tendency.
    """
    if not isinstance(text, str) or not text.strip():
        raise DescriberOutputError(["the description must be a non-empty string"])
    cleaned = text.strip()
    errors: list[str] = []

    if len(cleaned) > MAX_DESCRIPTION_CHARS:
        errors.append(
            f"description is longer than {MAX_DESCRIPTION_CHARS} characters "
            f"({len(cleaned)})"
        )
    if _MARKDOWN_RE.search(cleaned):
        errors.append("description must be plain text without markdown or lists")
    if "\n" in cleaned or "\r" in cleaned:
        errors.append("description must be one paragraph without line breaks")
    errors.extend(_number_errors(cleaned, traits))

    supplied = {item.trait_id for item in traits}
    for trait in TraitId:
        if trait not in supplied and _mentions(cleaned, trait):
            errors.append(
                f"mentions a trait that was not supplied: {TRAIT_NAMES[trait]}"
            )

    for word in sorted({m.group(1).lower() for m in _JUDGMENT_RE.finditer(cleaned)}):
        errors.append(f"uses judgment language: {word!r}")
    for match in _UNSUPPORTED_RE.finditer(cleaned):
        errors.append(f"makes a claim that was not supplied: {match.group(0)!r}")

    sentences = [s for s in _SENTENCE_SPLIT_RE.split(cleaned) if s.strip()]
    if not MIN_SENTENCES <= len(sentences) <= MAX_SENTENCES:
        errors.append(
            f"description must have {MIN_SENTENCES} to {MAX_SENTENCES} sentences "
            f"(found {len(sentences)})"
        )
    for item in traits:
        about = [s for s in sentences if _mentions(s, item.trait_id)]
        if item.score is None:
            for sentence in about:
                if _WORDS[item.trait_id][1].search(sentence):
                    errors.append(
                        f"{item.name} has no score yet but is described as a tendency"
                    )
                elif not _NO_EVIDENCE_RE.search(sentence):
                    errors.append(
                        f"{item.name} has no score yet: say there is not enough evidence"
                    )
        elif item.low_confidence:
            for sentence in about:
                if not _TENTATIVE_RE.search(sentence):
                    errors.append(
                        f"{item.name} has low confidence and must be described as tentative"
                    )
                if _CERTAINTY_RE.search(sentence):
                    errors.append(
                        f"{item.name} has low confidence and is presented as certain"
                    )

    if errors:
        raise DescriberOutputError(list(dict.fromkeys(errors)))
    return cleaned


# ---------------------------------------------------------------- the role
def _parse_reply(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise DescriberOutputError(["the reply was empty"])
    try:
        data = json.loads(raw.strip())
    except json.JSONDecodeError:
        raise DescriberOutputError(["the reply is not valid JSON"]) from None
    if not isinstance(data, dict) or set(data) != {"description"}:
        raise DescriberOutputError(
            ['the reply must be a JSON object with exactly one key, "description"']
        )
    return data["description"]


def describe(
    client: ChatClient,
    profile: Mapping[Any, Any] | Sequence[Any],
    *,
    retries: int = DEFAULT_RETRIES,
    prompt: LoadedPrompt | None = None,
    low_confidence_below: float = LOW_CONFIDENCE_BELOW,
) -> Description:
    """Describe the profile in a few neutral sentences for the dashboard.

    Only scores and confidences reach the model. With no scored trait the fixed
    ``EMPTY_PROFILE_TEXT`` is returned and the model is not called. A reply that
    fails validation is retried ``retries`` times and then raises
    ``DescriberOutputError``; an error from the client is not caught.
    """
    if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0:
        raise ValueError("retries must be an integer of at least 0")
    traits = prepare_traits(profile, low_confidence_below=low_confidence_below)
    if not has_scores(traits):
        return Description(EMPTY_PROFILE_TEXT, None, None, False)

    prompt = prompt or load_prompt("describer", "v0.1")
    messages: list[Message] = [
        {"role": "system", "content": prompt.text},
        {"role": "user", "content": json.dumps(build_payload(traits), ensure_ascii=False)},
    ]
    last_error: DescriberOutputError | None = None
    for _ in range(retries + 1):
        raw = client.complete(messages, temperature=DESCRIBE_TEMPERATURE)
        try:
            text = validate_description(_parse_reply(raw), traits)
            return Description(text, prompt.version, prompt.sha256, True)
        except DescriberOutputError as error:
            last_error = error
            messages = [
                *messages,
                {"role": "assistant", "content": raw if isinstance(raw, str) else ""},
                {
                    "role": "user",
                    "content": (
                        "Your reply was rejected: " + "; ".join(error.errors)
                        + ". Reply again with only the corrected JSON object."
                    ),
                },
            ]
    assert last_error is not None
    raise last_error
