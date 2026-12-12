#!/usr/bin/env python3
"""F3 - role samples for the human evaluation of C4, C5 and C6.

What a sample is
----------------
One sample is one role output on one input:

* **Elicitation (C4)**: one question turn, with the chat before it as the input,
  or one consolidation of the person's own words.
* **Advisor (C5)**: one ranking of a session's options, with the profile and T06
  evidence it was sent.
* **Describer (C6)**: one description of one profile.

Where the inputs come from
--------------------------
``--source synthetic`` reads ``evaluation/roles/sessions/synthetic_sessions.json``:
invented sessions, each carrying the profile and decision history of a
synthetic user in ``data/processed/synthetic_users_v1.json``, so no profile
number is made up here. ``--source real`` reads the sessions and chat the app
itself stored in a SQLite database, and computes each profile from that user's
stored observations.

Batching and resume
-------------------
The Groq free tier stops a long run, so this is a resumable batch runner in the
shape of ``scripts/run_extraction.py``: one batch per invocation, every sample
written to disk the moment it is produced, and the same command repeated until
it prints RUN COMPLETE. A quota stop exits with code 3; run the same command
again later and it continues where it stopped. A reply the role's own validator
rejects is recorded as a rejected sample (a finding for the reviewers), not as a
crash.

Nothing here calls a model unless asked to: ``--dry-run`` and ``--status`` make
no API call and need no key, and ``--fake`` runs the whole pipeline on the
project's fake client so it can be exercised offline. No test makes a real API
call (team rule 6).

Usage
-----
    python scripts/generate_role_samples.py --status
    python scripts/generate_role_samples.py --role all --source synthetic --dry-run
    python scripts/generate_role_samples.py --role all --source synthetic --batch-size 5
    python scripts/generate_role_samples.py --source real --db /tmp/dm-demo/demo.sqlite3
    python scripts/generate_role_samples.py --role elicitation --fake --new-run

The last command needs no GROQ_API_KEY and writes samples whose manifest says
``"client": "fake"``, so fake output can never be mistaken for a real run.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

from dotenv import load_dotenv
from groq import APIConnectionError, APIStatusError, RateLimitError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from decision_mirror.advisory.advisor import AdvisorOutputError, advise
from decision_mirror.advisory.describer import DescriberOutputError, describe
from decision_mirror.advisory.elicitation import (
    ElicitationOutputError,
    consolidate,
    next_turn,
)
from decision_mirror.common.config import Settings
from decision_mirror.common.llm import (
    DEFAULT_MODEL,
    FakeChatClient,
    GroqChatClient,
)
from decision_mirror.common.llm_retry import (
    RetryExhaustedError,
    RetryingChatClient,
    retry_policy_from_env,
)
from decision_mirror.common.models import Source, TraitId, TraitObservation
from decision_mirror.common.synthetic import refuse_unlabelled
from decision_mirror.profiling.aggregation import TraitState, compute_profile
from decision_mirror.profiling.self_consistency import compute_t06
from decision_mirror.storage.sqlite_store import SQLiteStore

ROLES = ("elicitation", "advisor", "describer")
SOURCES = ("synthetic", "real")

SESSIONS_PATH = ROOT / "evaluation" / "roles" / "sessions" / "synthetic_sessions.json"
USERS_PATH = ROOT / "data" / "processed" / "synthetic_users_v1.json"
RUNS_DIR = ROOT / "evaluation" / "roles" / "runs"

DEFAULT_TARGET = 20  # F3 asks for 15 to 20 samples per role
MAX_TARGET = 40
MAX_BATCH_SIZE = 10
REVIEW_ITEMS = 10  # question_style_checklist.md items 1 to 10
DEMO_EMAIL = "omar@example.com"  # the account scripts/cli_demo.py creates
# Chat depths for question samples, in the order the plan takes them: a
# question after the person's first line first, then deeper, then the opening
# question, then the third line.
QUESTION_DEPTHS = (1, 2, 0, 3)

_SETTINGS = Settings()
_FAKE_MODEL = "fake-client"
MIN_F3_SAMPLES = 15  # below this the review is too thin to report
_ROLE_OUTPUT_ERRORS = (ElicitationOutputError, AdvisorOutputError, DescriberOutputError)
_TRANSIENT_ERRORS = (
    RateLimitError,
    APIStatusError,
    APIConnectionError,
    TimeoutError,
    RetryExhaustedError,
)


# ---------------------------------------------------------------- small helpers
def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _model_slug(model: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", model).strip("-._")
    if not slug:
        raise ValueError("model name cannot produce an empty run-id slug")
    return slug


def _read_jsonl(path: Path, *, repair_partial_tail: bool = False) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        last_newline = data.rfind(b"\n")
        if repair_partial_tail:
            with path.open("r+b") as stream:
                stream.truncate(last_newline + 1 if last_newline >= 0 else 0)
                stream.flush()
                os.fsync(stream.fileno())
        data = data[: last_newline + 1] if last_newline >= 0 else b""

    rows = []
    for line_number, line in enumerate(data.splitlines(), 1):
        try:
            value = json.loads(line)
        except json.JSONDecodeError as error:
            raise RuntimeError(
                f"Invalid JSONL in {path} at line {line_number}"
            ) from error
        if not isinstance(value, dict):
            raise RuntimeError(f"Expected JSON object in {path} at line {line_number}")
        rows.append(value)
    return rows


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    encoded = _json_bytes(record) + b"\n"
    with path.open("ab") as stream:
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())


def _write_json(path: Path, value: Any) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def _one_line(text: str, limit: int = 160) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "\u2026"


def _display(path: Path) -> str:
    """A repository-relative path when it is inside the repository."""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


# ---------------------------------------------------------------- the corpus
@dataclass(frozen=True)
class Card:
    """One session the roles can be run on."""

    session_id: str
    user_ref: str
    label: str
    context_paragraph: str
    options: tuple[str, ...]
    chat: tuple[dict[str, str], ...]
    profile: dict[TraitId, TraitState]
    t06: dict[TraitId, Any]

    @property
    def user_turns(self) -> int:
        return sum(1 for turn in self.chat if turn["role"] == "user")


@dataclass(frozen=True)
class ProfileCard:
    """One profile for the Describer, with the history it was built from."""

    user_ref: str
    label: str
    suffix: str
    profile: dict[TraitId, TraitState]


@dataclass(frozen=True)
class Corpus:
    source: str
    cards: tuple[Card, ...]
    profiles: tuple[ProfileCard, ...]
    provenance: dict[str, Any]


@dataclass(frozen=True)
class Candidate:
    sample_id: str
    role: str
    kind: str
    session_id: str
    user_ref: str
    card: Card | None
    profile_card: ProfileCard | None
    payload: dict[str, Any]
    summary: str


# ---------------------------------------------------------------- profiles
def _round4(value: Any) -> Any:
    return None if value is None else round(float(value), 4)


def _profile_view(profile: dict[TraitId, TraitState]) -> dict[str, dict[str, Any]]:
    view: dict[str, dict[str, Any]] = {}
    for trait_id, state in profile.items():
        view[trait_id.value] = {
            "score": _round4(state.score),
            "confidence": _round4(state.confidence),
            "status": state.status,
            "n_observations_used": state.n_observations_used,
            "n_decision": state.n_decision,
            "n_quiz": state.n_quiz,
        }
    return view


def _t06_view(t06: dict[TraitId, Any]) -> dict[str, dict[str, Any]]:
    view: dict[str, dict[str, Any]] = {}
    for trait_id, state in t06.items():
        view[trait_id.value] = {
            "tier": state.tier,
            "value": _round4(state.value),
            "usable_decisions": state.usable_count,
            "shift_flag": state.shift_flag,
        }
    return view


def _observations(user: dict[str, Any], decisions: int | None = None) -> list[TraitObservation]:
    """Observations for one synthetic user, the way approval would store them.

    Only approved decisions produce observations in the app, so only those are
    counted here; quiz observations are weighted as quiz answers.
    """
    approved = [d for d in user.get("decisions", []) if d.get("status") == "approved"]
    if decisions is not None:
        approved = approved[:decisions]
    result: list[TraitObservation] = []
    for item in user.get("quiz_observations", []):
        result.append(
            TraitObservation(
                trait_id=item["trait_id"],
                score=item["score"],
                confidence=item["confidence"],
                evidence=["Synthetic quiz answer"],
                context_notes="Synthetic quiz observation.",
                source=Source.QUIZ,
            )
        )
    for decision in approved:
        for trait_id, entry in decision["traits"].items():
            if entry["score"] is None:
                continue
            result.append(
                TraitObservation(
                    trait_id=trait_id,
                    score=entry["score"],
                    confidence=entry["confidence"],
                    evidence=["Synthetic decision evidence"],
                    context_notes="Synthetic decision observation.",
                    source=Source.DECISION,
                )
            )
    return result


def _synthetic_profile(
    user: dict[str, Any], decisions: int | None = None
) -> tuple[dict[TraitId, TraitState], dict[TraitId, Any]]:
    profile = compute_profile(_observations(user, decisions), _SETTINGS)
    approved = [d for d in user.get("decisions", []) if d.get("status") == "approved"]
    if decisions is not None:
        approved = approved[:decisions]
    return profile, compute_t06(approved, _SETTINGS)


def _describer_slice_order(available: int) -> list[int]:
    """How many decisions to build each Describer profile from, in plan order.

    One and two decisions come first, then the full history and back down, so
    both the thin-evidence wording and the full-profile wording are reviewed
    early.
    """
    order: list[int] = []
    if available >= 1:
        order.append(1)
    if available >= 2:
        order.append(2)
    for count in range(available, 2, -1):
        order.append(count)
    return order


def _load_synthetic_corpus(
    sessions_path: Path = SESSIONS_PATH, users_path: Path = USERS_PATH
) -> Corpus:
    document = json.loads(sessions_path.read_text(encoding="utf-8"))
    sessions = document.get("sessions")
    if not isinstance(sessions, list) or not sessions:
        raise ValueError(f"no sessions in {sessions_path}")
    refuse_unlabelled([document, *sessions])

    users_document = json.loads(users_path.read_text(encoding="utf-8"))
    refuse_unlabelled(users_document)
    users = {user["user_id"]: user for user in users_document.get("users", [])}

    cards: list[Card] = []
    for session in sessions:
        user_id = session.get("user_id")
        if user_id not in users:
            raise ValueError(
                f"{session.get('session_id')}: unknown synthetic user {user_id!r}; "
                f"expected one of {sorted(users)}"
            )
        context = str(session.get("context_paragraph") or "").strip()
        if not context:
            raise ValueError(f"{session.get('session_id')}: context_paragraph is empty")
        options = session.get("options") or []
        if not isinstance(options, list) or not all(isinstance(o, str) for o in options):
            raise ValueError(f"{session.get('session_id')}: options must be a list of strings")
        chat = tuple(
            {"role": "user", "text": str(line)}
            for line in (session.get("chat") or [])
            if str(line).strip()
        )
        profile, t06 = _synthetic_profile(users[user_id])
        cards.append(
            Card(
                session_id=str(session["session_id"]),
                user_ref=user_id,
                label=str(session.get("name") or session["session_id"]),
                context_paragraph=context,
                options=tuple(options),
                chat=chat,
                profile=profile,
                t06=t06,
            )
        )

    profiles: list[ProfileCard] = []
    ordered_users = [users[user_id] for user_id in sorted(users)]
    deepest = max((len(u.get("decisions", [])) for u in ordered_users), default=0)
    for position in range(deepest + 1):
        for user in ordered_users:
            approved = [d for d in user.get("decisions", []) if d.get("status") == "approved"]
            if not approved:
                if position == 0:
                    profile, _ = _synthetic_profile(user)
                    profiles.append(
                        ProfileCard(
                            user["user_id"],
                            f"{user['user_id']}: quiz only",
                            "quiz",
                            profile,
                        )
                    )
                continue
            order = _describer_slice_order(len(approved))
            if position < len(order):
                count = order[position]
                profile, _ = _synthetic_profile(user, count)
                profiles.append(
                    ProfileCard(
                        user["user_id"],
                        f"{user['user_id']}: first {count} decision(s)",
                        f"n{count}",
                        profile,
                    )
                )

    return Corpus(
        source="synthetic",
        cards=tuple(cards),
        profiles=tuple(profiles),
        provenance={
            "sessions_file": _display(sessions_path),
            "users_file": _display(users_path),
        },
    )


def _load_real_corpus(
    db_path: str | Path,
    *,
    emails: Sequence[str] = (DEMO_EMAIL,),
    user_ids: Sequence[str] = (),
) -> Corpus:
    """Sessions the app itself stored, read from one SQLite database."""
    if not str(db_path).strip():
        raise ValueError("--source real needs --db PATH (the app's SQLite database)")
    path = Path(db_path).expanduser()
    if not path.exists():
        raise RuntimeError(
            f"no database at {path}; create one with "
            "`python scripts/cli_demo.py --db <path>` (offline) or "
            "`python scripts/cli_demo.py --real --db <path>`"
        )
    store = SQLiteStore(str(path))
    resolved: list[str] = list(user_ids)
    for email in emails:
        account = store.get_account_by_email(email)
        if account is None:
            raise ValueError(f"no account for {email!r} in {path}")
        if account["user_id"] not in resolved:
            resolved.append(account["user_id"])
    if not resolved:
        raise ValueError("no accounts to read; pass --email or --user")

    cards: list[Card] = []
    profiles: list[ProfileCard] = []
    for index, user_id in enumerate(resolved, start=1):
        user_ref = f"real-user-{index}"
        profile = compute_profile(store.list_user_observations(user_id), _SETTINGS)
        sessions = store.list_sessions(user_id)
        t06 = compute_t06(sessions, _SETTINGS)
        profiles.append(
            ProfileCard(user_ref, f"{user_ref}: stored profile", "current", profile)
        )
        for session_index, session in enumerate(sessions, start=1):
            messages = store.list_chat_messages(user_id, session.session_id)
            chat = tuple(
                {
                    "role": "user" if message.get("role") == "user" else "assistant",
                    "text": str(message.get("text") or ""),
                }
                for message in messages
                if str(message.get("text") or "").strip()
            )
            context = (session.context_paragraph or session.decision_text or "").strip()
            if not context:
                continue
            cards.append(
                Card(
                    session_id=f"{user_ref}-session-{session_index}",
                    user_ref=user_ref,
                    # No name and no id from the database: a sample is reviewed,
                    # and the person's own labels do not need to travel with it.
                    label=f"{user_ref}: session {session_index}",
                    context_paragraph=context,
                    options=tuple(session.options or ()),
                    chat=chat,
                    profile=profile,
                    t06=t06,
                )
            )

    return Corpus(
        source="real",
        cards=tuple(cards),
        profiles=tuple(profiles),
        provenance={
            "database": str(path),
            "accounts": list(emails),
            "user_ids": list(user_ids),
        },
    )


# ---------------------------------------------------------------- the plan
def _prefix(chat: Sequence[dict[str, str]], depth: int) -> list[dict[str, str]] | None:
    """The chat up to and including the depth-th message from the person."""
    if depth == 0:
        return []
    taken: list[dict[str, str]] = []
    seen = 0
    for turn in chat:
        taken.append(dict(turn))
        if turn["role"] == "user":
            seen += 1
            if seen == depth:
                return taken
    return None


def _question_summary(card: Card, depth: int) -> str:
    return _one_line(
        f"{card.label} | {depth} line(s) from the person before the question "
        f"| options: {', '.join(card.options) or 'none'}"
    )


def _interleave(primary: list[Candidate], secondary: list[Candidate], ratio: int = 4) -> list[Candidate]:
    """Take ``ratio`` items from the first list, then one from the second.

    A question after the person's first line and a question later in the same
    chat are both worth reviewing, so the plan mixes the two depths instead of
    spending every slot on the first one.
    """
    ordered: list[Candidate] = []
    first = second = 0
    while first < len(primary) or second < len(secondary):
        for _ in range(ratio):
            if first < len(primary):
                ordered.append(primary[first])
                first += 1
        if second < len(secondary):
            ordered.append(secondary[second])
            second += 1
    return ordered


def _plan_questions(cards: Sequence[Card], *, profile_mode: str) -> list[Candidate]:
    # Every other session first, then the rest: the plan then covers the corpus
    # (including the Arabic sessions and the three-option session) instead of
    # spending every slot on the first few sessions in the file.
    spread = list(cards[0::2]) + list(cards[1::2])
    by_depth: dict[int, list[Candidate]] = {depth: [] for depth in QUESTION_DEPTHS}
    for depth in QUESTION_DEPTHS:
        for card in spread:
            chat = _prefix(card.chat, depth)
            if chat is None:
                continue
            payload: dict[str, Any] = {
                "context_paragraph": card.context_paragraph,
                "options": list(card.options),
                "chat": chat,
                "lines_before_question": sum(1 for t in chat if t["role"] == "user"),
                "profile_summary": (
                    _profile_view(card.profile) if profile_mode == "on" else None
                ),
            }
            by_depth[depth].append(
                Candidate(
                    sample_id=f"f3-elicitation-{card.session_id}-q{depth}".lower(),
                    role="elicitation",
                    kind="question",
                    session_id=card.session_id,
                    user_ref=card.user_ref,
                    card=card,
                    profile_card=None,
                    payload=payload,
                    summary=_question_summary(card, depth),
                )
            )
    ordered = _interleave(by_depth[1], by_depth[2])
    ordered += by_depth[0]
    ordered += by_depth[3]
    return ordered


def _plan_consolidations(cards: Sequence[Card]) -> list[Candidate]:
    candidates: list[Candidate] = []
    for card in cards:
        if card.user_turns == 0:
            continue
        payload = {
            "context_paragraph": card.context_paragraph,
            "options": list(card.options),
            "chat": [dict(turn) for turn in card.chat],
        }
        candidates.append(
            Candidate(
                sample_id=f"f3-elicitation-{card.session_id}-consolidate".lower(),
                role="elicitation",
                kind="consolidation",
                session_id=card.session_id,
                user_ref=card.user_ref,
                card=card,
                profile_card=None,
                payload=payload,
                summary=_one_line(
                    f"{card.label} | consolidate {card.user_turns} line(s) "
                    f"| options: {', '.join(card.options) or 'none'}"
                ),
            )
        )
    return candidates


def _plan_advisor(cards: Sequence[Card]) -> list[Candidate]:
    candidates: list[Candidate] = []
    for card in cards:
        if not card.options:
            continue
        payload = {
            "context": card.context_paragraph,
            "options": list(card.options),
            "profile": _profile_view(card.profile),
            "t06": _t06_view(card.t06),
            "similar_decisions": [],
        }
        candidates.append(
            Candidate(
                sample_id=f"f3-advisor-{card.session_id}".lower(),
                role="advisor",
                kind="advice",
                session_id=card.session_id,
                user_ref=card.user_ref,
                card=card,
                profile_card=None,
                payload=payload,
                summary=_one_line(
                    f"{card.label} | rank {len(card.options)} option(s): "
                    f"{', '.join(card.options)}"
                ),
            )
        )
    return candidates


def _plan_describer(profiles: Sequence[ProfileCard]) -> list[Candidate]:
    candidates: list[Candidate] = []
    for profile_card in profiles:
        candidates.append(
            Candidate(
                sample_id=(
                    f"f3-describer-{profile_card.user_ref}-{profile_card.suffix}".lower()
                ),
                role="describer",
                kind="description",
                session_id=profile_card.label,
                user_ref=profile_card.user_ref,
                card=None,
                profile_card=profile_card,
                payload={"profile": _profile_view(profile_card.profile)},
                summary=_one_line(f"{profile_card.label} | describe the profile"),
            )
        )
    return candidates


def build_plan(
    role: str, corpus: Corpus, *, target: int = DEFAULT_TARGET, profile_mode: str = "on"
) -> list[Candidate]:
    """The samples this run aims at, in the order they are generated."""
    if role == "elicitation":
        questions = _plan_questions(corpus.cards, profile_mode=profile_mode)
        consolidations = _plan_consolidations(corpus.cards)
        wanted_questions = (target + 1) // 2
        chosen_questions = questions[:wanted_questions]
        chosen_consolidations = consolidations[: target - len(chosen_questions)]
        if len(chosen_consolidations) < target - len(chosen_questions):
            chosen_questions = questions[: target - len(chosen_consolidations)]
        return chosen_questions + chosen_consolidations
    if role == "advisor":
        return _plan_advisor(corpus.cards)[:target]
    if role == "describer":
        return _plan_describer(corpus.profiles)[:target]
    raise ValueError(f"unknown role {role!r}")


# ---------------------------------------------------------------- model calls
class _TrackedClient:
    """Pass-through client that remembers the last failure a role swallowed.

    ``advisor.advise`` turns a client failure into an ``AdvisorOutputError``,
    so the generator needs the original exception to tell a quota stop from a
    rejected reply.
    """

    def __init__(self, client: Any) -> None:
        self._client = client
        self.last_error: BaseException | None = None

    def reset(self) -> None:
        self.last_error = None

    @property
    def last_attempts(self) -> int:
        return int(getattr(self._client, "last_attempts", 1) or 1)

    def complete(self, messages, *, temperature=None, max_tokens=None) -> str:
        self.last_error = None
        try:
            return self._client.complete(
                messages, temperature=temperature, max_tokens=max_tokens
            )
        except Exception as error:  # remembered, then raised to the role
            self.last_error = error
            raise


class OfflineReplies:
    """Deterministic replies that answer from the payload, for ``--fake``.

    Each reply is in the shape the role's validator accepts, so the offline run
    exercises the whole pipeline: inputs, validation, resume and the review
    sheet. It is a stand-in for a model, not a model: it never invents evidence.
    """

    QUESTIONS = (
        "What matters most to you in this decision?",
        "What worries you most about each option?",
        "How would you feel a year from now about each choice?",
        "Who else is affected by this choice, and how?",
    )

    def __init__(self) -> None:
        self.asked = 0

    def __call__(self, messages) -> str:
        payload = json.loads(messages[-1]["content"])
        mode = payload.get("mode")
        if mode == "next_turn":
            question = self.QUESTIONS[self.asked % len(self.QUESTIONS)]
            self.asked += 1
            return json.dumps({"action": "ask", "question": question})
        if mode == "consolidate":
            said = [
                turn["text"]
                for turn in payload.get("chat", [])
                if turn.get("role") == "user"
            ]
            return json.dumps(
                {"quotes": said, "options": payload.get("options", [])},
                ensure_ascii=False,
            )
        if "required_sentences" in payload:
            return self._advice(payload)
        return json.dumps(
            {
                "description": (
                    "The profile covers the areas that have evidence so far. "
                    "Where the evidence is thin, the wording stays tentative."
                )
            }
        )

    @staticmethod
    def _advice(payload: dict[str, Any]) -> str:
        citable = list(payload.get("citable_ids", {}).get("traits") or []) + list(
            payload.get("citable_ids", {}).get("decisions") or []
        )
        pattern = " ".join(payload.get("required_sentences") or []) or (
            "The context you described sets out the options in your own words."
        )
        ranked = []
        for position, option in enumerate(payload.get("options", []), start=1):
            citation = f" [{citable[(position - 1) % len(citable)]}]" if citable else ""
            ranked.append(
                {
                    "option": option,
                    "rank": position,
                    "justification": (
                        "The context you wrote describes this option directly."
                        f"{citation}"
                    ),
                }
            )
        return json.dumps(
            {
                "pattern": pattern,
                "tension": (
                    "The options pull in different directions in the context you "
                    "described."
                ),
                "ranked_options": ranked,
            },
            ensure_ascii=False,
        )


def _call_role(candidate: Candidate, client: Any) -> dict[str, Any]:
    """Run one role on one candidate and return the sample's output."""
    if candidate.kind == "question":
        card = candidate.card
        assert card is not None
        summary = _profile_view(card.profile) if candidate.payload.get(
            "profile_summary"
        ) is not None else None
        turn = next_turn(
            client,
            context_paragraph=card.context_paragraph,
            options=card.options,
            chat=candidate.payload["chat"],
            profile_summary=summary,
        )
        return {
            "kind": "question",
            "ready": turn.ready,
            "question": turn.question,
            "prompt_version": turn.prompt_version,
            "prompt_sha256": turn.prompt_sha256,
        }
    if candidate.kind == "consolidation":
        card = candidate.card
        assert card is not None
        result = consolidate(
            client,
            context_paragraph=card.context_paragraph,
            options=card.options,
            chat=candidate.payload["chat"],
        )
        return {
            "kind": "consolidation",
            "decision_text": result.decision_text,
            "options": list(result.options),
            "quotes": list(result.quotes),
            "prompt_version": result.prompt_version,
            "prompt_sha256": result.prompt_sha256,
        }
    if candidate.kind == "advice":
        card = candidate.card
        assert card is not None
        advice = advise(
            client=client,
            context=card.context_paragraph,
            options=list(card.options),
            profile=card.profile,
            t06=card.t06,
            similar=[],
            settings=_SETTINGS,
        )
        return {
            "kind": "advice",
            "pattern": advice.pattern,
            "tension": advice.tension,
            "options": list(advice.options),
            "ranked_options": [
                {
                    "option": item.option,
                    "rank": item.rank,
                    "justification": item.justification,
                }
                for item in advice.ranked_options
            ],
        }
    if candidate.kind == "description":
        profile_card = candidate.profile_card
        assert profile_card is not None
        description = describe(client, profile_card.profile)
        return {
            "kind": "description",
            "text": description.text,
            "used_model": description.used_model,
            "prompt_version": description.prompt_version,
            "prompt_sha256": description.prompt_sha256,
        }
    raise ValueError(f"unknown sample kind {candidate.kind!r}")


def _prompt_identity(candidate: Candidate) -> tuple[str | None, str | None]:
    """The prompt a sample came from, read from the registry, not guessed."""
    from decision_mirror.advisory.prompt_registry import load_prompt

    loaded = load_prompt(candidate.role)
    return loaded.version, loaded.sha256


def _role_temperature(candidate: Candidate) -> float | None:
    from decision_mirror.advisory import describer as describer_role
    from decision_mirror.advisory import elicitation as elicitation_role

    if candidate.kind == "question":
        return elicitation_role.NEXT_TURN_TEMPERATURE
    if candidate.kind == "consolidation":
        return elicitation_role.CONSOLIDATE_TEMPERATURE
    if candidate.kind == "advice":
        return 0.0  # advisor.advise calls the client at temperature 0
    return describer_role.DESCRIBE_TEMPERATURE


# ---------------------------------------------------------------- manifests
def _make_manifest(
    *,
    run_id: str,
    role: str,
    source: str,
    client_kind: str,
    model: str,
    max_tokens: int,
    reasoning_effort: str,
    target: int,
    batch_size: int,
    profile_mode: str,
    inputs_sha256: str,
    planned: int,
    provenance: dict[str, Any],
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "role": role,
        "source": source,
        "client": client_kind,
        "model": model,
        "max_tokens": max_tokens,
        "reasoning_effort": reasoning_effort,
        "target": target,
        "batch_size": batch_size,
        "elicitation_profile": profile_mode,
        "inputs_sha256": inputs_sha256,
        "planned": planned,
        "inputs": provenance,
        "created_at": _utc_now(),
    }


def _check_manifest(existing: dict[str, Any], requested: dict[str, Any]) -> None:
    fields = (
        "role",
        "source",
        "client",
        "model",
        "max_tokens",
        "reasoning_effort",
        "target",
        "batch_size",
        "elicitation_profile",
        "inputs_sha256",
        "planned",
    )
    changed = [field for field in fields if existing.get(field) != requested[field]]
    if changed:
        raise RuntimeError(
            "Run manifest mismatch for "
            + ", ".join(changed)
            + "; use --new-run or change nothing."
        )


def _new_run_path(base_id: str, runs_dir: Path) -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    candidate = runs_dir / f"{base_id}__{timestamp}"
    suffix = 1
    while candidate.exists():
        candidate = runs_dir / f"{base_id}__{timestamp}-{suffix}"
        suffix += 1
    return candidate


def _status(runs_dir: Path = RUNS_DIR) -> None:
    runs_dir.mkdir(parents=True, exist_ok=True)
    run_dirs = sorted(path for path in runs_dir.iterdir() if path.is_dir())
    if not run_dirs:
        print("No role-sample runs found.")
        return
    for run_dir in run_dirs:
        manifest_path = run_dir / "manifest.json"
        if not manifest_path.exists():
            print(f"{run_dir.name}: missing manifest")
            continue
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        samples = _read_jsonl(run_dir / "samples.jsonl")
        attempts = _read_jsonl(run_dir / "attempts.log.jsonl")
        done = {row["sample_id"] for row in samples}
        failed = {row["sample_id"] for row in attempts if row["sample_id"] not in done}
        rejected = sum(1 for row in samples if row.get("status") != "ok")
        print(
            f"{run_dir.name}: {len(done)}/{manifest.get('planned', '?')} final "
            f"| {len(failed)} pending retry | {rejected} rejected by a validator "
            f"| client {manifest.get('client', '?')}"
        )


# ---------------------------------------------------------------- review sheet
def _review_columns() -> list[str]:
    return [
        "sample_id",
        "role",
        "kind",
        "source",
        "session_id",
        "reviewer_slot",
        "reviewer_name",
        "verdict",
        "status",
        *(f"item_{index}" for index in range(1, REVIEW_ITEMS + 1)),
        "validator_errors",
        "comments",
        "review_status",
    ]


def _write_review_sheet(run_dir: Path, samples: Sequence[dict[str, Any]]) -> Path:
    """One row per sample per reviewer, ready for the two reviewers to fill.

    The item columns are the ten items of the Elicitation question checklist;
    the Advisor and Describer rubrics are not written yet, so their rows carry
    the same columns empty and a note in the run README.

    A later batch adds rows and leaves the answers already written alone: a
    reviewer's work must survive the next `--batch-size` run of the same
    command. Only the columns derived from the sample are refreshed.
    """
    path = run_dir / "review_sheet.csv"
    columns = _review_columns()
    answered: dict[tuple[str, str], dict[str, str]] = {}
    if path.exists():
        with path.open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                answered[(row.get("sample_id"), row.get("reviewer_slot"))] = dict(row)

    rows: list[dict[str, Any]] = []
    for sample in sorted(samples, key=lambda row: row["sample_id"]):
        for slot in ("reviewer_1", "reviewer_2"):
            previous = answered.get((sample["sample_id"], slot), {})
            row = {column: previous.get(column, "") for column in columns}
            row.update(
                {
                    "sample_id": sample["sample_id"],
                    "role": sample["role"],
                    "kind": sample["kind"],
                    "source": sample["source"],
                    "session_id": sample["session_id"],
                    "reviewer_slot": slot,
                    "status": sample.get("status", "ok"),
                    "validator_errors": _one_line(
                        "; ".join(sample.get("errors") or []), 300
                    ),
                    "review_status": row.get("review_status") or "PENDING",
                }
            )
            rows.append(row)

    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return path


# ---------------------------------------------------------------- the run
def run_invocation(
    *,
    role: str,
    source: str,
    batch_size: int = 5,
    target: int = DEFAULT_TARGET,
    model: str | None = None,
    client: Any | None = None,
    fake: bool = False,
    profile_mode: str = "on",
    db: str | None = None,
    emails: Sequence[str] = (DEMO_EMAIL,),
    user_ids: Sequence[str] = (),
    status: bool = False,
    dry_run: bool = False,
    new_run: bool = False,
    delay: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    sessions_path: Path = SESSIONS_PATH,
    users_path: Path = USERS_PATH,
    runs_dir: Path = RUNS_DIR,
) -> int:
    if role not in ROLES:
        raise ValueError(f"--role must be one of {', '.join(ROLES)}")
    if source not in SOURCES:
        raise ValueError(f"--source must be one of {', '.join(SOURCES)}")
    if status:
        _status(runs_dir)
        return 0
    if not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise ValueError(f"--batch-size must be between 1 and {MAX_BATCH_SIZE}")
    if not 1 <= target <= MAX_TARGET:
        raise ValueError(f"--target must be between 1 and {MAX_TARGET}")
    if profile_mode not in {"on", "off"}:
        raise ValueError("--elicitation-profile must be 'on' or 'off'")

    load_dotenv()
    corpus = (
        _load_synthetic_corpus(sessions_path, users_path)
        if source == "synthetic"
        else _load_real_corpus(db or "", emails=emails, user_ids=user_ids)
    )
    plan = build_plan(role, corpus, target=target, profile_mode=profile_mode)
    if not plan:
        print(
            f"No {role} samples can be built from the {source} sessions; "
            "nothing to do."
        )
        return 0

    max_tokens = int(os.getenv("GROQ_MAX_TOKENS", "4096"))
    reasoning_effort = os.getenv("GROQ_REASONING_EFFORT", "medium")
    # A supplied client is a test or offline client, so the run is marked fake
    # and can never be read as a real-model run.
    client_kind = "fake" if fake or client is not None else "groq"
    if client_kind == "fake":
        model = model or _FAKE_MODEL
    else:
        model = model or os.getenv("GROQ_MODEL") or DEFAULT_MODEL
    request_delay = (
        float(os.getenv("REQUEST_DELAY_SECONDS", "3")) if delay is None else float(delay)
    )

    fingerprint = _sha256(
        _json_bytes(
            {
                "role": role,
                "source": source,
                "elicitation_profile": profile_mode,
                "target": target,
                "samples": [
                    {"sample_id": item.sample_id, "input": item.payload} for item in plan
                ],
            }
        )
    )
    run_id = (
        f"f3-{role}__{_model_slug(model)}__{source}__{fingerprint[:8]}"
        + ("__fake" if client_kind == "fake" else "")
    )
    manifest = _make_manifest(
        run_id=run_id,
        role=role,
        source=source,
        client_kind=client_kind,
        model=model,
        max_tokens=max_tokens,
        reasoning_effort=reasoning_effort,
        target=target,
        batch_size=batch_size,
        profile_mode=profile_mode,
        inputs_sha256=fingerprint,
        planned=len(plan),
        provenance=corpus.provenance,
    )

    if len(plan) < MIN_F3_SAMPLES:
        print(
            f"Only {len(plan)} {role} samples can be built from the {source} "
            f"sessions; the F3 review needs {MIN_F3_SAMPLES} to {DEFAULT_TARGET}. "
            "Add sessions or run the other source too.",
            file=sys.stderr,
        )

    run_dir = _new_run_path(run_id, runs_dir) if new_run else runs_dir / run_id
    manifest_path = run_dir / "manifest.json"
    samples_path = run_dir / "samples.jsonl"
    attempts_path = run_dir / "attempts.log.jsonl"

    if run_dir.exists():
        if new_run:
            raise RuntimeError("Could not create a unique --new-run directory.")
        if not manifest_path.exists():
            raise RuntimeError(
                f"Existing run directory has no manifest: {run_dir}; "
                "use --new-run or change nothing."
            )
        existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        _check_manifest(existing, manifest)

    done_rows = (
        _read_jsonl(samples_path, repair_partial_tail=not dry_run)
        if run_dir.exists()
        else []
    )
    done_ids = [row["sample_id"] for row in done_rows]
    if len(set(done_ids)) != len(done_ids):
        raise RuntimeError(f"Duplicate sample records found in {samples_path}")
    pending = [item for item in plan if item.sample_id not in set(done_ids)]
    batch = pending[:batch_size]

    if dry_run:
        print(
            f"Run {run_dir.name}: dry run; {len(plan)} planned, "
            f"{len(done_ids)} done, next {len(batch)}:"
        )
        for item in batch:
            print(f"  {item.sample_id}: {item.summary}")
        return 0

    if not batch:
        print(f"Run {run_dir.name}: {len(done_ids)}/{len(plan)} final")
        print("RUN COMPLETE")
        return 0

    if client is None:
        if fake:
            client = FakeChatClient([OfflineReplies()], cycle=True)
        else:
            # The same client and retry policy the API wires in runtime.py, so a
            # real run is retried on a rate limit the way the app retries it.
            client = RetryingChatClient(GroqChatClient(), policy=retry_policy_from_env())
    tracked = _TrackedClient(client)

    # The client is built before anything is written, so a run without a key
    # fails before it leaves an empty run directory behind.
    runs_dir.mkdir(parents=True, exist_ok=True)
    if not run_dir.exists():
        run_dir.mkdir(parents=True)
        _write_json(manifest_path, manifest)
        samples_path.touch()
        attempts_path.touch()

    written: list[dict[str, Any]] = []
    quota_reached = False
    for index, candidate in enumerate(batch):
        tracked.reset()
        started = time.monotonic()
        prompt_version, prompt_sha256 = _prompt_identity(candidate)
        record: dict[str, Any] = {
            "sample_id": candidate.sample_id,
            "role": candidate.role,
            "kind": candidate.kind,
            "source": source,
            "session_id": candidate.session_id,
            "user_ref": candidate.user_ref,
            "input": candidate.payload,
            "output": None,
            "status": "ok",
            "errors": [],
            "model": model,
            "client": client_kind,
            "prompt_version": prompt_version,
            "prompt_sha256": prompt_sha256,
            "temperature": _role_temperature(candidate),
            "created_at": _utc_now(),
            "attempts": 1,
        }
        try:
            record["output"] = _call_role(candidate, tracked)
            record["attempts"] = tracked.last_attempts
        except _ROLE_OUTPUT_ERRORS as error:
            cause = tracked.last_error
            record["attempts"] = tracked.last_attempts
            if _is_quota(cause):
                _append_jsonl(
                    attempts_path,
                    {
                        "sample_id": candidate.sample_id,
                        "timestamp": _utc_now(),
                        "role": candidate.role,
                        "error_type": type(cause).__name__,
                        "status": getattr(cause, "status", 429),
                        "failure_stage": "model_call",
                    },
                )
                quota_reached = True
                break
            if cause is not None:
                _append_jsonl(
                    attempts_path,
                    {
                        "sample_id": candidate.sample_id,
                        "timestamp": _utc_now(),
                        "role": candidate.role,
                        "error_type": type(cause).__name__,
                        "status": getattr(cause, "status", None),
                        "failure_stage": "model_call",
                    },
                )
                continue
            # The model replied but the role's own validator rejected it: a
            # finding for the reviewers, not a crash.
            record["status"] = "rejected"
            record["errors"] = list(getattr(error, "errors", []) or [str(error)])
        except _TRANSIENT_ERRORS as error:
            if _is_quota(error):
                _append_jsonl(
                    attempts_path,
                    {
                        "sample_id": candidate.sample_id,
                        "timestamp": _utc_now(),
                        "role": candidate.role,
                        "error_type": type(error).__name__,
                        "status": getattr(error, "status", 429),
                        "failure_stage": "model_call",
                    },
                )
                quota_reached = True
                break
            _append_jsonl(
                attempts_path,
                {
                    "sample_id": candidate.sample_id,
                    "timestamp": _utc_now(),
                    "role": candidate.role,
                    "error_type": type(error).__name__,
                    "status": getattr(error, "status", None),
                    "failure_stage": "model_call",
                },
            )
            continue

        record["latency_ms"] = round((time.monotonic() - started) * 1000)
        _append_jsonl(samples_path, record)
        written.append(record)
        if index + 1 < len(batch) and request_delay > 0:
            sleep(request_delay)

    final_rows = _read_jsonl(samples_path)
    final_ids = {row["sample_id"] for row in final_rows}
    failed_ids = {
        row["sample_id"]
        for row in _read_jsonl(attempts_path)
        if row["sample_id"] not in final_ids
    }
    rejected = sum(1 for row in written if row.get("status") != "ok")
    print(
        f"Run {run_dir.name}: {len(final_ids)}/{len(plan)} final "
        f"| {len(failed_ids)} pending retry | this batch: {len(written)}"
    )
    if rejected:
        print(f"Rejected by a role validator this batch: {rejected}")
    if final_rows:
        sheet = _write_review_sheet(run_dir, final_rows)
        print(f"Review sheet: {_display(sheet)}")
    if quota_reached:
        print(
            f"Quota/rate limit reached after {len(written)} samples; "
            "run the same command again later"
        )
        return 3
    if len(final_ids) == len(plan):
        print("RUN COMPLETE")
    else:
        print(f"Run the same command again for the next {batch_size}")
    return 0


def _is_quota(error: BaseException | None) -> bool:
    if error is None:
        return False
    if isinstance(error, RateLimitError):
        return True
    if isinstance(error, RetryExhaustedError):
        return error.status == 429
    return False


# ---------------------------------------------------------------- CLI
def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate F3 role samples (Elicitation, Advisor, Describer)"
    )
    parser.add_argument("--role", choices=(*ROLES, "all"), default="all")
    parser.add_argument("--source", choices=(*SOURCES, "all"), default="all")
    parser.add_argument("--batch-size", type=int, default=5)
    parser.add_argument(
        "--target",
        type=int,
        default=DEFAULT_TARGET,
        help=f"samples per role (default {DEFAULT_TARGET}; F3 asks for 15 to 20)",
    )
    parser.add_argument("--model")
    parser.add_argument(
        "--elicitation-profile",
        choices=("on", "off"),
        default="on",
        help="send the profile summary to Elicitation (off = the chat-only comparison)",
    )
    parser.add_argument("--db", help="SQLite database for --source real")
    parser.add_argument(
        "--email",
        action="append",
        dest="emails",
        help=f"account in that database (repeatable; default {DEMO_EMAIL})",
    )
    parser.add_argument(
        "--user", action="append", dest="user_ids", help="user id in that database (repeatable)"
    )
    parser.add_argument("--delay", type=float, help="seconds between model calls")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--new-run", action="store_true")
    parser.add_argument(
        "--fake",
        action="store_true",
        help="use the fake client: no API call, no key, samples marked client=fake",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.status:
        _status()
        return 0
    roles = ROLES if args.role == "all" else (args.role,)
    sources = SOURCES if args.source == "all" else (args.source,)
    codes = []
    try:
        for role in roles:
            for source in sources:
                codes.append(
                    run_invocation(
                        role=role,
                        source=source,
                        batch_size=args.batch_size,
                        target=args.target,
                        model=args.model,
                        fake=args.fake,
                        profile_mode=args.elicitation_profile,
                        db=args.db,
                        emails=tuple(args.emails or (DEMO_EMAIL,)),
                        user_ids=tuple(args.user_ids or ()),
                        dry_run=args.dry_run,
                        new_run=args.new_run,
                        delay=args.delay,
                        runs_dir=RUNS_DIR,
                    )
                )
    except (ValueError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    return max(codes) if codes else 0


if __name__ == "__main__":
    raise SystemExit(main())
