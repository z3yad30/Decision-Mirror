"""The Ranker role (C7, Stage 4.3).

The Advisor writes the reading; the Ranker ranks the options against the same
evidence. The two are separate roles because the reading must not rank and the
ranking must cite: one reply cannot do both without one job spoiling the other.

Deterministic validation lives here, so a reply that breaks a hard rule is
refused whatever the model intended.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from decision_mirror.advisory.labels import label_hits
from decision_mirror.advisory.prompt_registry import LoadedPrompt, load_prompt
from decision_mirror.common.json_reply import loads_object
from decision_mirror.common.llm import ChatClient

RANKER_PROMPT_VERSION = "v0.2"
MAX_SENTENCE_WORDS = 30
MAX_JUSTIFICATION_SENTENCES = 2

# Judgment and advice are matched as constructions, not as single common words
# (4B.1). "Better able to leave early" describes something; "the better fit"
# grades it. "The wish to choose month by month" is a noun phrase; "Pick this
# one" is an order. A construction that comes word for word from an offered
# option or from the evidence the sentence cites is the person's own
# vocabulary, and it is allowed.
ADVICE_CONSTRUCTIONS = (
    r"\byou (?:should|must|ought to|need to)\b",
    # "You have to choose between cost and freedom" states the tradeoff; it is
    # not advice, so "have to" is not in the list above.
    r"\b(?:i|we) would (?:take|pick|choose|go with|stick with)\b",
    r"\bone to (?:take|pick|choose)\b",
    r"\byou(?:'d| would) (?:be )?(?:wise|better off|advised|foolish|wrong|right)\b",
    r"\byou(?:'ll| will) (?:want|need) to\b",
    r"\b(?:i|we) (?:would )?(?:recommend|suggest|advise)\b",
    r"\brecommend(?:ed|ing)?\b",
    r"\bbest (?:choice|option|pick|answer|call)\b",
    r"\bgo with\b",
    r"\bmake sure\b",
    # An order starts a sentence and is followed by its object: "Pick this
    # one". "Take-home pay" is not an order.
    r"(?:^|[.!?;:]\s*)(?:pick|choose|take|grab|go for|avoid|stick with)\s",
)
JUDGMENT_CONSTRUCTIONS = (
    r"\b(?:is|are|was|were|seems|looks) (?:a |the )?(?:mistake|error|bad idea|good idea)\b",
    r"\b(?:is|are|was|were) (?:foolish|stupid|irrational|reckless|careless|unwise|naive|shortsighted)\b",
    r"\b(?:others|the rest|the other (?:one|option))\s+(?:are|is)\s+(?:a |the )?"
    r"(?:mistake|wrong|worse|better|foolish|poor|weak)\b",
    r"\b(?:a |the )?(?:bad|poor|weak|flawed|obvious) (?:choice|option|idea|pick|decision|move)\b",
    r"\b(?:better|worse|best|worst) (?:choice|option|pick|decision|answer|fit)\b",
    r"\bwould be (?:a )?(?:mistake|error|foolish|unwise|smart|wise|reckless)\b",
    r"\b(?:is|was) the (?:right|wrong|smart|wise|foolish|obvious) (?:thing|move|call|choice)\b",
    r"\b(?:good|bad) (?:decision|call|move)\b",
)
# A justification has to name one way the option fits and one way it strains
# (4D item 8). These are the plain words that carry each half; the sentence is
# refused when one half is missing, which is what "only a fit, no strain" means
# in a deterministic check.
FIT_MARKERS = (
    r"\bfit(?:s)?\b", r"\bmatch(?:es)?\b", r"\bsuit(?:s)?\b",
    r"\balign(?:s)?\b", r"\bdraws?\b", r"\bserves?\b", r"\bprotects?\b",
    r"\bgives? (?:you|them)\b", r"\bkeeps?\b", r"\bsettles?\b",
)
STRAIN_MARKERS = (
    r"\bstrain(?:s|ed)?\b", r"\bcost(?:s)?\b", r"\bweigh(?:s)?\b",
    r"\btension\b", r"\brisk(?:s)?\b", r"\bfriction\b", r"\bpulls?\b",
    r"\bclash(?:es)?\b", r"\bpresses?\b", r"\bunsure\b", r"\bunclear\b",
    r"\bhard\b", r"\bforces?\b", r"\bconstrains?\b", r"\bwhile\b",
    r"\bbut\b", r"\byet\b",
)
_FIT = tuple(re.compile(item, re.IGNORECASE) for item in FIT_MARKERS)
_STRAIN = tuple(re.compile(item, re.IGNORECASE) for item in STRAIN_MARKERS)
_ADVICE = tuple(re.compile(item, re.IGNORECASE) for item in ADVICE_CONSTRUCTIONS)
_JUDGMENT = tuple(re.compile(item, re.IGNORECASE) for item in JUDGMENT_CONSTRUCTIONS)
_SPACE = re.compile(r"\s+")
_CITATION = re.compile(r"\[([A-Z]{1,2}\d{1,2})\]")
_DIGIT = re.compile(r"\d")
_TRAIT_ID = re.compile(r"\bT0[1-6]\b", re.IGNORECASE)


class RankerOutputError(RuntimeError):
    """The ranking was unusable. It is never shown to the person."""

    def __init__(self, errors: Sequence[str], attempts: int = 1) -> None:
        self.errors = tuple(errors)
        self.attempts = attempts
        super().__init__("ranker output rejected: " + "; ".join(self.errors))


@dataclass(frozen=True)
class Ranking:
    """One ranking of the offered options."""

    ranked_options: tuple[dict[str, Any], ...]
    prompt_version: str
    prompt_sha256: str


def build_payload(
    *,
    context: str,
    options: Sequence[str],
    advice_payload: Mapping[str, Any],
) -> dict[str, Any]:
    """The evidence the Ranker sees: the same objects as the reading, no more.

    The reading itself travels too (its pattern and its tension), so a ranking
    cannot contradict the reading it belongs to.
    """
    reading = advice_payload.get("reading") or {}
    return {
        "context": context,
        "reading": {
            "pattern": str(reading.get("pattern") or ""),
            "tension": str(reading.get("tension") or ""),
        },
        "options": list(options),
        "history": dict(advice_payload.get("history") or {}),
        "tendencies": list(advice_payload.get("tendencies") or ()),
        "stability": dict(advice_payload.get("stability") or {}),
        "similar_decisions": list(advice_payload.get("similar_decisions") or ()),
        "session_evidence": list(advice_payload.get("session_evidence") or ()),
    }


def _allowed_ids(payload: Mapping[str, Any]) -> set[str]:
    ids = {str(item.get("id")) for item in payload.get("tendencies") or ()}
    ids |= {str(item.get("id")) for item in payload.get("similar_decisions") or ()}
    ids |= {str(item.get("id")) for item in payload.get("session_evidence") or ()}
    return {item for item in ids if item}


def _error(messages: list[str]) -> RankerOutputError:
    return RankerOutputError(messages)


def _squash(text: str) -> str:
    return _SPACE.sub(" ", text).strip().casefold()


def _wording_sources(
    payload: Mapping[str, Any], citations: Sequence[str], options: Mapping[str, str]
) -> list[str]:
    """The words this sentence is allowed to reuse: options and cited evidence."""
    sources = list(options)
    by_id = {
        str(item.get("id")): str(item.get("text") or item.get("sentence") or "")
        for item in (
            list(payload.get("tendencies") or ())
            + list(payload.get("similar_decisions") or ())
            + list(payload.get("session_evidence") or ())
        )
    }
    sources.extend(by_id[citation] for citation in citations if citation in by_id)
    return [_squash(source) for source in sources if source]


def _first_hit(
    patterns: Sequence[re.Pattern[str]], text: str, sources: Sequence[str]
) -> str | None:
    """The first construction that is not the person's own wording."""
    for pattern in patterns:
        match = pattern.search(text)
        if match is None:
            continue
        phrase = _squash(match.group(0).lstrip(".!?;: "))
        if any(phrase and phrase in source for source in sources):
            continue
        return phrase
    return None


def validate_ranking(
    raw_text: str, *, options: Sequence[str], payload: Mapping[str, Any]
) -> tuple[dict[str, Any], ...]:
    """Check a ranking and return it, or raise with every problem found."""
    data = loads_object(raw_text, role="Ranker", error=_error)
    if set(data) != {"ranked_options"}:
        raise RankerOutputError(
            ['the reply must be one JSON object with exactly "ranked_options"']
        )
    entries = data["ranked_options"]
    if not isinstance(entries, list) or not entries:
        raise RankerOutputError(["ranked_options must be a non-empty list"])

    allowed = _allowed_ids(payload)
    level = str((payload.get("history") or {}).get("level") or "")
    canonical = {option.strip(): option for option in options}
    problems: list[str] = []
    seen: list[str] = []
    for index, entry in enumerate(entries):
        label = f"ranked_options[{index}]"
        if not isinstance(entry, dict):
            problems.append(f"{label} must be an object")
            continue
        if set(entry) != {"option", "rank", "justification"}:
            problems.append(f"{label} must be exactly option, rank and justification")
            continue
        option = entry["option"]
        rank = entry["rank"]
        justification = entry["justification"]
        if not isinstance(option, str) or not option.strip():
            problems.append(f"{label}.option must be a non-empty string")
        elif option.strip() not in canonical:
            problems.append(f"{label}.option was not offered: {option!r}")
        else:
            seen.append(option.strip())
        if isinstance(rank, bool) or not isinstance(rank, int):
            problems.append(f"{label}.rank must be an integer")
        if not isinstance(justification, str) or not justification.strip():
            problems.append(f"{label}.justification must be a non-empty string")
            continue
        citations = _CITATION.findall(justification)
        if not citations:
            problems.append(f"{label} has no citation")
        for citation in citations:
            if citation not in allowed:
                problems.append(f"{label} cites an id that was not sent: [{citation}]")
        if level == "no_data" and any(not item.startswith("E") for item in citations):
            problems.append(
                f"{label} must rank on the session's own sentences only when there is no history"
            )
        # Citations carry digits in their ids ([TD1], [D2]); only the prose
        # around them is checked, so a legal citation is not read as a number
        # and an id inside a citation is not read as a judgment source.
        prose = _CITATION.sub(" ", justification)
        sources = _wording_sources(payload, citations, canonical)
        phrase = _first_hit(_JUDGMENT, prose, sources)
        if phrase is not None:
            problems.append(f"{label} uses judgment language: {phrase!r}")
        phrase = _first_hit(_ADVICE, prose, sources)
        if phrase is not None:
            problems.append(f"{label} gives advice: {phrase!r}")
        labels = label_hits(justification)
        if labels:
            problems.append(
                f"{label} uses a trait label: {labels[0]!r}; say it in plain words"
            )
        if _DIGIT.search(prose) or _TRAIT_ID.search(prose):
            problems.append(f"{label} must not use numbers or trait ids")
        sentences = [
            part for part in re.split(r"(?<=[.!?])\s+", justification) if part.strip()
        ]
        if len(sentences) > MAX_JUSTIFICATION_SENTENCES:
            problems.append(
                f"{label} has {len(sentences)} sentences; keep it to "
                f"{MAX_JUSTIFICATION_SENTENCES}"
            )
        for sentence in sentences:
            words = len(sentence.split())
            if words > MAX_SENTENCE_WORDS:
                problems.append(
                    f"{label} has a {words}-word sentence; keep every sentence to "
                    f"{MAX_SENTENCE_WORDS} words or fewer"
                )

    for name in canonical:
        if name not in seen:
            problems.append(f"option is missing from the ranking: {name!r}")
    if len(seen) != len(set(seen)):
        problems.append("an option appears more than once in the ranking")
    ranks = [entry.get("rank") for entry in entries if isinstance(entry, dict)]
    if all(isinstance(rank, int) and not isinstance(rank, bool) for rank in ranks):
        if sorted(ranks) != list(range(1, len(entries) + 1)):
            problems.append("ranks must be 1..n with no gaps or repeats")

    if problems:
        raise RankerOutputError(problems)
    return tuple(
        {
            "option": canonical[entry["option"].strip()],
            "rank": entry["rank"],
            "justification": entry["justification"].strip(),
        }
        for entry in sorted(entries, key=lambda item: item["rank"])
    )


def citations_in(justification: str) -> tuple[str, ...]:
    """Every id a justification cites, in the order it cites them."""
    return tuple(_CITATION.findall(justification))


def resolve_citations(
    ranked_options: Sequence[Mapping[str, Any]], payload: Mapping[str, Any]
) -> dict[str, dict[str, str]]:
    """What each cited id refers to, so the UI can show it (Stage 4.3/4.4).

    Only ids that were sent can be cited, so every citation resolves; an id
    that somehow does not is left out rather than invented.
    """
    evidence: dict[str, dict[str, str]] = {}
    for item in payload.get("tendencies") or ():
        evidence[str(item.get("id"))] = {
            "kind": "tendency",
            "text": str(item.get("sentence") or ""),
        }
    for item in payload.get("similar_decisions") or ():
        evidence[str(item.get("id"))] = {
            "kind": "similar_decision",
            "text": str(item.get("text") or ""),
        }
    for item in payload.get("session_evidence") or ():
        evidence[str(item.get("id"))] = {
            "kind": "session_evidence",
            "text": str(item.get("text") or ""),
        }
    resolved: dict[str, dict[str, str]] = {}
    for entry in ranked_options:
        for citation in citations_in(str(entry.get("justification") or "")):
            if citation in evidence:
                resolved[citation] = evidence[citation]
    return resolved


def _retry_message(error: RankerOutputError) -> str:
    lines = ["Your previous ranking was rejected for these reasons:"]
    lines.extend(f"- {problem}" for problem in error.errors)
    lines.append(
        "Return the corrected JSON object only, with no text outside it."
    )
    return "\n".join(lines)


def rank(
    *,
    client: ChatClient,
    context: str,
    options: Sequence[str],
    advice_payload: Mapping[str, Any],
    prompt: LoadedPrompt | None = None,
    max_attempts: int = 2,
) -> Ranking:
    """Rank the options, retrying once with the reasons, then give up."""
    if not options:
        raise ValueError("options must not be empty")
    prompt = prompt or load_prompt("ranker")
    payload = build_payload(context=context, options=options, advice_payload=advice_payload)
    messages: list[dict[str, str]] = [
        {"role": "system", "content": prompt.text},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, indent=2)},
    ]
    last_error: RankerOutputError | None = None
    for attempt in range(1, max_attempts + 1):
        reply = client.complete(messages, temperature=0.0)
        try:
            ranking = validate_ranking(reply, options=options, payload=payload)
            return Ranking(ranking, prompt.version, prompt.sha256)
        except RankerOutputError as error:
            last_error = RankerOutputError(error.errors, attempt)
            messages = [
                *messages,
                {"role": "assistant", "content": reply if isinstance(reply, str) else ""},
                {"role": "user", "content": _retry_message(error)},
            ]
    assert last_error is not None
    raise last_error
