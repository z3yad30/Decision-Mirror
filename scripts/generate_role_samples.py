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

The last command needs no provider key and writes samples whose manifest says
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

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from decision_mirror.advisory.advisor import (
    AdvisorOutputError,
    advise,
    assess_history,
    build_payload as build_advice_payload,
)
from decision_mirror.advisory.describer import DescriberOutputError, describe
from decision_mirror.advisory.elicitation import (
    ElicitationOutputError,
    MAX_QUESTIONS,
    consolidate,
    next_turn,
)
from decision_mirror.common.config import Settings
from decision_mirror.common.gateway import ProviderError, model_name as gateway_model_name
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
from decision_mirror.common.models import SessionStatus, Source, TraitId, TraitObservation
from decision_mirror.common.synthetic import refuse_unlabelled
from decision_mirror.profiling.aggregation import TraitState, compute_profile
from decision_mirror.profiling.self_consistency import compute_t06
from decision_mirror.retrieval.embedder import (
    Embedder,
    FakeEmbedder,
    SentenceTransformerEmbedder,
    build_embedding_text,
)
from decision_mirror.retrieval.retrieval import (
    MIN_SIMILARITY,
    RelevantDecision,
    RetrievedTrait,
)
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
# The Advisor gets the same three similar decisions the app asks C3 for
# (app/services.py: _RELEVANT_DECISIONS) at the threshold C3 chose
# (docs/tasks/task-6-roles/retrieval_threshold.md: MIN_SIMILARITY = 0.45).
ADVISOR_SIMILAR_K = 3

_SETTINGS = Settings()
_FAKE_MODEL = "fake-client"
MIN_F3_SAMPLES = 15  # below this the review is too thin to report
_ROLE_OUTPUT_ERRORS = (ElicitationOutputError, AdvisorOutputError, DescriberOutputError)
# A provider failure reaches this script as the gateway's ProviderError (or a
# retry that ran out); both carry the status, so nothing here imports a
# provider SDK.
_TRANSIENT_ERRORS = (
    ProviderError,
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
    past_decisions: tuple[dict[str, Any], ...] = ()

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
    # The evidence the role is called with. The two Advisor variants differ in
    # it, so it cannot be read from the card alone.
    advice_profile: dict[TraitId, TraitState] | None = None
    advice_t06: dict[TraitId, Any] | None = None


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


def _partial_profile(
    observations: Sequence[TraitObservation],
) -> tuple[dict[TraitId, TraitState], str | None]:
    """A profile where one trait has no evidence at all.

    Rubric D6 asks how the Describer words a trait it has nothing for, so the
    review needs one such profile. When the person's own history already leaves
    a trait empty, that state is used as it is. Otherwise the trait with the
    fewest observations is left out, which is the state a person is in before
    they have answered it, and the label says which trait it was.
    """
    profile = compute_profile(observations, _SETTINGS)
    if any(state.score is None for state in profile.values()):
        return profile, None
    counts: dict[TraitId, int] = {trait: 0 for trait in profile}
    for observation in observations:
        if observation.trait_id in counts:
            counts[observation.trait_id] += 1
    thinnest = min(counts, key=lambda trait: (counts[trait], trait.value))
    kept = [item for item in observations if item.trait_id != thinnest]
    return compute_profile(kept, _SETTINGS), thinnest.value


def _synthetic_turns(session: dict[str, Any]) -> list[dict[str, str]]:
    """The session's chat as turns.

    A plain string is a line from the person. An object with ``role`` and
    ``text`` is a question the assistant already asked, so the chat alternates
    the way a real session does and the question-count guard can be reached.
    """
    turns: list[dict[str, str]] = []
    for line in session.get("chat") or []:
        if isinstance(line, dict):
            role = line.get("role")
            text = str(line.get("text") or "").strip()
            if role not in {"user", "system", "assistant"}:
                raise ValueError(
                    f"{session.get('session_id')}: chat turn role must be user, "
                    f"system or assistant, not {role!r}"
                )
            if not text:
                raise ValueError(f"{session.get('session_id')}: empty chat turn")
            turns.append(
                {"role": "user" if role == "user" else "system", "text": text}
            )
            continue
        text = str(line).strip()
        if text:
            turns.append({"role": "user", "text": text})
    return turns


def _load_session_file(sessions_path: Path = SESSIONS_PATH) -> Corpus:
    """Load a session file that is not synthetic, as a fresh user's session.

    The 4C.1 evaluation session is reconstructed from a real session, so it
    carries no profile and no past decisions: it is what a new person's session
    looks like, and the roles are run on it exactly that way.
    """
    document = json.loads(sessions_path.read_text(encoding="utf-8"))
    sessions = document.get("sessions")
    if not isinstance(sessions, list) or not sessions:
        raise ValueError(f"no sessions in {sessions_path}")
    cards: list[Card] = []
    for session in sessions:
        context = str(session.get("context_paragraph") or "").strip()
        if not context:
            raise ValueError(f"{session.get('session_id')}: context_paragraph is empty")
        options = session.get("options") or []
        if not isinstance(options, list) or not all(isinstance(o, str) for o in options):
            raise ValueError(f"{session.get('session_id')}: options must be a list of strings")
        cards.append(
            Card(
                session_id=str(session.get("session_id")),
                user_ref=str(session.get("user_id") or "unknown"),
                label=str(session.get("name") or session.get("session_id")),
                context_paragraph=context,
                options=tuple(options),
                chat=tuple(_synthetic_turns(session)),
                profile={},
                t06={},
                past_decisions=(),
            )
        )
    return Corpus(
        source="synthetic",
        cards=tuple(cards),
        profiles=(),
        provenance={"sessions_file": _display(sessions_path)},
    )


def _is_synthetic_file(sessions_path: Path) -> bool:
    """Whether a session file is the labelled synthetic set."""
    document = json.loads(sessions_path.read_text(encoding="utf-8"))
    return bool(document.get("synthetic"))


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
        chat = tuple(_synthetic_turns(session))
        profile, t06 = _synthetic_profile(users[user_id])
        past = tuple(
            {
                "decision_id": decision["id"],
                "date": decision["date"],
                "text": decision["description"],
                "context": None,
                "traits": {
                    trait_id: {
                        "score": entry["score"],
                        "confidence": entry["confidence"],
                    }
                    for trait_id, entry in decision["traits"].items()
                },
            }
            for decision in users[user_id].get("decisions", [])
            if decision.get("status") == "approved"
        )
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
                past_decisions=past,
            )
        )

    profiles: list[ProfileCard] = []
    ordered_users = [users[user_id] for user_id in sorted(users)]
    # One trait with no evidence at all is a real state the Describer must
    # handle ("not enough evidence yet"), so every user gets that profile too.
    partials: list[ProfileCard] = []
    for user in ordered_users:
        partial, dropped = _partial_profile(_observations(user))
        partials.append(
            ProfileCard(
                user["user_id"],
                f"{user['user_id']}: no evidence for one trait"
                + (f" ({dropped})" if dropped else ""),
                "partial",
                partial,
            )
        )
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

    # The partial profiles go in after the first two slices of each user, so a
    # review reaches them early without pushing the thin-evidence ones out.
    cut = min(2 * len(ordered_users), len(profiles))
    profiles = profiles[:cut] + partials + profiles[cut:]

    return Corpus(
        source="synthetic",
        cards=tuple(cards),
        profiles=tuple(profiles),
        provenance={
            "sessions_file": _display(sessions_path),
            "users_file": _display(users_path),
        },
    )


def _without(
    observations: Sequence[TraitObservation], removed: Sequence[TraitObservation]
) -> list[TraitObservation]:
    """``observations`` with one copy of each of ``removed`` taken out.

    Observations carry no id, so a decision's own observations are removed by
    value. That keeps the rest of the person's history - quiz answers included -
    which is what the app's own profile is built from.
    """
    remaining = list(observations)
    for item in removed:
        for index, candidate in enumerate(remaining):
            if candidate == item:
                del remaining[index]
                break
    return remaining


def _past_decision(item: Any) -> dict[str, Any]:
    """One approved decision as the retrieval step needs it."""
    return {
        "decision_id": item.decision_id,
        "date": item.decision_date.isoformat(),
        "text": item.decision_text,
        "context": item.context_paragraph,
        "traits": {
            observation.trait_id.value: {
                "score": observation.score,
                "confidence": observation.confidence,
            }
            for observation in item.observations
        },
    }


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
    per_user_profiles: list[list[ProfileCard]] = []
    for index, user_id in enumerate(resolved, start=1):
        user_ref = f"real-user-{index}"
        sessions = store.list_sessions(user_id)
        approved = [item for item in sessions if item.status == SessionStatus.APPROVED]
        # The app builds a profile from every observation the person has, quiz
        # answers included, so the samples have to start from that same list.
        observations = store.list_user_observations(user_id)
        profile = compute_profile(observations, _SETTINGS)
        past = tuple(_past_decision(item) for item in approved)

        # The profile at one and two decisions, then at the full history and
        # back: the same plan the synthetic source uses, so a real database
        # supports 15 to 20 Describer samples instead of one.
        slices: list[ProfileCard] = []
        for count in _describer_slice_order(len(approved)):
            # The person's quiz answers are there from the start; each slice adds
            # one more decision, so a slice is the state the app would show.
            slices.append(
                ProfileCard(
                    user_ref,
                    f"{user_ref}: first {count} decision(s)",
                    f"n{count}",
                    compute_profile(
                        _without(
                            observations,
                            [
                                observation
                                for item in approved[count:]
                                for observation in item.observations
                            ],
                        ),
                        _SETTINGS,
                    ),
                )
            )
        slices.append(
            ProfileCard(user_ref, f"{user_ref}: stored profile", "current", profile)
        )
        # The state a person is in before any decision is approved: quiz answers
        # only. It is a real product state, and the Describer's tentative
        # wording is exactly what the rubric asks about.
        quiz_profile = compute_profile(
            [
                observation
                for observation in observations
                if observation.source == Source.QUIZ
            ],
            _SETTINGS,
        )
        slices.append(
            ProfileCard(user_ref, f"{user_ref}: quiz only", "quiz", quiz_profile)
        )
        partial, dropped = _partial_profile(observations)
        slices.append(
            ProfileCard(
                user_ref,
                f"{user_ref}: no evidence for one trait"
                + (f" ({dropped})" if dropped else ""),
                "partial",
                partial,
            )
        )
        per_user_profiles.append(slices)

        # A real session has already happened, so a sample made from it is
        # retrospective: the profile must not contain the decision being ranked,
        # or the Advisor would be shown the answer.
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
                    profile=compute_profile(
                        _without(observations, session.observations), _SETTINGS
                    ),
                    # T06 is computed the way the live call does it: over the
                    # history before this session, never including it.
                    t06=compute_t06(
                        [
                            item
                            for item in sessions
                            if item.decision_id != session.decision_id
                        ],
                        _SETTINGS,
                    ),
                    past_decisions=tuple(
                        item
                        for item in past
                        if item["decision_id"] != session.decision_id
                    ),
                )
            )

    profiles: list[ProfileCard] = []
    for position in range(max((len(items) for items in per_user_profiles), default=0)):
        for user_profiles in per_user_profiles:
            if position < len(user_profiles):
                profiles.append(user_profiles[position])

    return Corpus(
        source="real",
        cards=tuple(cards),
        profiles=tuple(profiles),
        # A manifest travels with the samples, so it says what kind of database
        # this was, not where it sits on one machine or whose account it holds.
        provenance={
            "database": "demo fixture database (scripts/cli_demo.py --db)",
            "accounts": ["demo fixture account"],
            "user_ids": [],
        },
    )


# ---------------------------------------------------------------- the plan
def _model_chat(chat: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    """A chat as the model is shown it: the assistant's side is ``assistant``.

    The session file says ``system`` (the app's own name for that side), and the
    role converts it before sending. The recorded input uses the sent names, so
    a sample that answers without a model call looks like every other one.
    """
    return [
        {
            "role": "user" if turn["role"] == "user" else "assistant",
            "text": turn["text"],
        }
        for turn in chat
    ]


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
                "chat": _model_chat(chat),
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
    # The guard sample goes early: it is the only one that shows the role
    # stopping after MAX_QUESTIONS, with the closing line the model writes for
    # that turn.
    guard = _plan_question_guard(cards, profile_mode=profile_mode)
    ordered = ordered[:2] + guard + ordered[2:]
    ordered += by_depth[0]
    ordered += by_depth[3]
    return ordered


def _plan_question_guard(
    cards: Sequence[Card], *, profile_mode: str
) -> list[Candidate]:
    """One sample per session that has already used up its questions.

    After ``MAX_QUESTIONS`` the role tells the model to wrap up (``wrap_up``)
    and takes the closing line the model writes for that turn. The chat has to
    hold the earlier questions for that state to exist at all, so this sample is
    the one that shows it.
    """
    candidates: list[Candidate] = []
    for card in cards:
        asked = sum(1 for turn in card.chat if turn["role"] != "user")
        if asked < MAX_QUESTIONS or card.user_turns == 0:
            continue
        candidates.append(
            Candidate(
                sample_id=f"f3-elicitation-{card.session_id}-qfull".lower(),
                role="elicitation",
                kind="question",
                session_id=card.session_id,
                user_ref=card.user_ref,
                card=card,
                profile_card=None,
                payload={
                    "context_paragraph": card.context_paragraph,
                    "options": list(card.options),
                    "chat": _model_chat(card.chat),
                    "lines_before_question": card.user_turns,
                    "profile_summary": (
                        _profile_view(card.profile) if profile_mode == "on" else None
                    ),
                },
                summary=_one_line(
                    f"{card.label} | {asked} question(s) already asked, so the role "
                    "must say ready without asking another"
                ),
            )
        )
    return candidates


def _plan_consolidations(cards: Sequence[Card]) -> list[Candidate]:
    candidates: list[Candidate] = []
    for card in cards:
        if card.user_turns == 0:
            continue
        payload = {
            "context_paragraph": card.context_paragraph,
            "options": list(card.options),
            "chat": _model_chat(card.chat),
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


_EMPTY_PROFILE = compute_profile([], _SETTINGS)
_EMPTY_T06 = compute_t06([], _SETTINGS)


def _similar_decisions(
    card: Card,
    embedder: Embedder | None,
    *,
    k: int = ADVISOR_SIMILAR_K,
    threshold: float = MIN_SIMILARITY,
) -> list[RelevantDecision]:
    """The user's own approved past decisions closest to this session's context.

    The rule is C3's: the same shared embedding text, the same model, the same
    threshold, highest similarity first, approved decisions only. It runs over
    the history this corpus already holds instead of the ``decision_embeddings``
    table, because a synthetic session has no database.
    """
    if embedder is None or not card.past_decisions:
        return []
    query = build_embedding_text(card.context_paragraph, None)
    if not query.strip():
        return []
    texts = [
        build_embedding_text(item["text"], item.get("context"))
        for item in card.past_decisions
    ]
    vectors = embedder.embed([query, *texts])
    query_vector = vectors[0]
    scored: list[tuple[float, dict[str, Any]]] = []
    for item, vector in zip(card.past_decisions, vectors[1:]):
        similarity = float(
            sum(left * right for left, right in zip(query_vector, vector))
        )
        if similarity >= threshold:
            scored.append((similarity, item))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["decision_id"]))
    result: list[RelevantDecision] = []
    for similarity, item in scored[:k]:
        traits = tuple(
            RetrievedTrait(
                trait_id=trait_id,
                score=entry["score"],
                confidence=entry["confidence"],
            )
            for trait_id, entry in item["traits"].items()
            if entry.get("score") is not None
        )
        result.append(
            RelevantDecision(
                decision_id=item["decision_id"],
                date=datetime.fromisoformat(item["date"]),
                text=item["text"],
                traits=traits,
                similarity=round(similarity, 4),
            )
        )
    return result


def _similar_view(similar: Sequence[RelevantDecision]) -> list[dict[str, Any]]:
    return [
        {
            "decision_id": item.decision_id,
            "date": item.date.isoformat(),
            "text": item.text,
            "traits": [
                {
                    "trait_id": trait.trait_id,
                    "score": trait.score,
                    "confidence": trait.confidence,
                }
                for trait in item.traits
            ],
            "similarity": item.similarity,
        }
        for item in similar
    ]


def _plan_advisor(
    cards: Sequence[Card], embedder: Embedder | None = None
) -> list[Candidate]:
    """Two samples per session: the user's real evidence, and no history at all.

    The Advisor behaves differently when the profile has nothing behind it and
    no similar decision was found, and that limited-history wording is exactly
    what the rubric asks the reviewers to check, so both states are sampled.
    """
    # Every other session first, so the plan spreads across the corpus, and
    # each chosen session gets both of its samples: a session that appears with
    # its real evidence also appears with no history, which is what makes the
    # pair comparable in the review.
    spread = list(cards[0::2]) + list(cards[1::2])
    pairs: list[Candidate] = []
    for card in spread:
        if not card.options:
            continue
        similar = _similar_decisions(card, embedder)
        pairs.append(
            Candidate(
                sample_id=f"f3-advisor-{card.session_id}-evidence".lower(),
                role="advisor",
                kind="advice",
                session_id=card.session_id,
                user_ref=card.user_ref,
                card=card,
                profile_card=None,
                payload=build_advice_payload(
                    context=card.context_paragraph,
                    options=card.options,
                    profile=card.profile,
                    t06=card.t06,
                    similar=similar,
                    history=assess_history(card.profile, _SETTINGS),
                ),
                advice_profile=card.profile,
                advice_t06=card.t06,
                summary=_one_line(
                    f"{card.label} | rank {len(card.options)} option(s) with the "
                    + (
                        f"profile and {len(similar)} similar decision(s): "
                        if embedder is not None
                        else "profile and the similar decisions the embedder "
                        "returns: "
                    )
                    + f"{', '.join(card.options)}"
                ),
            )
        )
        pairs.append(
            Candidate(
                sample_id=f"f3-advisor-{card.session_id}-nohistory".lower(),
                role="advisor",
                kind="advice",
                session_id=card.session_id,
                user_ref=card.user_ref,
                card=card,
                profile_card=None,
                payload=build_advice_payload(
                    context=card.context_paragraph,
                    options=card.options,
                    profile=_EMPTY_PROFILE,
                    t06=_EMPTY_T06,
                    similar=[],
                    history=assess_history(_EMPTY_PROFILE, _SETTINGS),
                ),
                advice_profile=_EMPTY_PROFILE,
                advice_t06=_EMPTY_T06,
                summary=_one_line(
                    f"{card.label} | rank {len(card.options)} option(s) with no "
                    f"history: {', '.join(card.options)}"
                ),
            )
        )
    return pairs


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
    role: str,
    corpus: Corpus,
    *,
    target: int = DEFAULT_TARGET,
    profile_mode: str = "on",
    embedder: Embedder | None = None,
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
        # Samples come in pairs, so an odd target would leave one session with
        # only half of its pair.
        paired = target if target % 2 == 0 else target - 1
        return _plan_advisor(corpus.cards, embedder)[: max(paired, 2)]
    if role == "describer":
        return _plan_describer(corpus.profiles)[:target]
    raise ValueError(f"unknown role {role!r}")


# ---------------------------------------------------------------- model calls
def _build_embedder(fake: bool) -> Embedder:
    """The C3 embedder for Advisor samples: the real model, or the offline stand-in."""
    if fake:
        return FakeEmbedder(dim=64)
    return SentenceTransformerEmbedder()


def _embedder_key(fake: bool) -> str:
    """Which embedder a run uses, named without loading any model.

    ``SentenceTransformerEmbedder`` loads the model on first use, not on
    construction, so a dry run can name the embedder without downloading it.
    The key is the model name, not the library version: a dry run on a machine
    that has not installed sentence-transformers yet must still produce the run
    id the real run will use.
    """
    if fake:
        return "fake-v1"
    from decision_mirror.retrieval.embedder import (
        DEFAULT_EMBEDDING_MODEL,
        EMBEDDING_MODEL_ENV_VAR,
    )

    return os.environ.get(EMBEDDING_MODEL_ENV_VAR) or DEFAULT_EMBEDDING_MODEL


def _embedder_version(fake: bool) -> str | None:
    """The full embedder version, or None when the library is not installed."""
    if fake:
        return "fake-v1"
    try:
        return _build_embedder(False).model_version
    except Exception:  # the real embedder is not installed on this machine
        return None


def _plan_key(
    plan: Sequence[Candidate],
    *,
    role: str,
    source: str,
    profile_mode: str,
    target: int,
    embedder: str | None,
) -> dict[str, Any]:
    """What identifies this plan, for the run id and the resume check.

    The similar decisions are left out on purpose: they depend on the embedder
    being loaded, and a dry run must not load it. The embedder's model version
    stands in their place, so changing the embedder still starts a new run.
    """
    samples = []
    for item in plan:
        payload = {
            key: value
            for key, value in item.payload.items()
            if key != "similar_decisions"
        }
        samples.append({"sample_id": item.sample_id, "input": payload})
    return {
        "role": role,
        "source": source,
        "elicitation_profile": profile_mode,
        "target": target,
        "embedder": embedder,
        "samples": samples,
    }


def _request_payload(messages: Sequence[Any]) -> dict[str, Any] | None:
    """The JSON data payload a role sent, read from the role's own messages.

    All three roles send ``[system, user-json, ...]``, so the first user
    message is the data the model saw. On a retry the extra messages come
    after it, so the first one is still the payload.
    """
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        try:
            value = json.loads(message.get("content") or "")
        except (TypeError, json.JSONDecodeError):
            return None
        return value if isinstance(value, dict) else None
    return None


class _TrackedClient:
    """Pass-through client that remembers what a role sent and what failed.

    Two things come from here. ``last_error`` is the exception a role swallowed
    (``advisor.advise`` turns a client failure into an ``AdvisorOutputError``),
    so a quota stop can be told from a rejected reply. ``last_payload`` is the
    data payload the role actually sent, which is what a sample records as its
    input: the record then cannot drift from what the model saw.
    """

    def __init__(self, client: Any) -> None:
        self._client = client
        self.last_error: BaseException | None = None
        self.last_payload: dict[str, Any] | None = None

    def reset(self) -> None:
        self.last_error = None
        self.last_payload = None

    @property
    def last_attempts(self) -> int:
        return int(getattr(self._client, "last_attempts", 1) or 1)

    def complete(self, messages, *, temperature=None, max_tokens=None) -> str:
        self.last_error = None
        self.last_payload = _request_payload(messages)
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
        # A rejected reply adds plain text as the newest message, so the payload
        # is the newest user message that parses as JSON.
        payload = next(
            json.loads(message["content"])
            for message in reversed(messages)
            if message.get("role") == "user"
            and message["content"].lstrip().startswith("{")
        )
        mode = payload.get("mode")
        if mode == "next_turn":
            options = payload.get("options") or []
            answered = sum(
                1 for turn in payload.get("chat", []) if turn.get("role") == "user"
            )
            if self.asked < len(options) and not payload.get("wrap_up"):
                question = f"What draws you to {options[self.asked]}?"
                self.asked += 1
                return json.dumps({"action": "ask", "question": question})
            if payload.get("wrap_up"):
                said = next(
                    (
                        turn["text"]
                        for turn in reversed(payload.get("chat", []))
                        if turn.get("role") == "user"
                    ),
                    "",
                )
                return json.dumps(
                    {
                        "action": "ready",
                        "reply": (
                            "That is enough for me. Give me a moment and I will "
                            f"write up what you said about {said[:40]}."
                        ),
                    },
                    ensure_ascii=False,
                )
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
        if "tendencies" in payload or "history" in payload:
            if "chat" not in payload:
                return self._ranking(payload)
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
    def _ranking(payload: dict[str, Any]) -> str:
        """Rank the options once each, citing an id that was sent."""
        ids = [item["id"] for item in payload.get("tendencies") or ()]
        ids += [item["id"] for item in payload.get("session_evidence") or ()]
        ids += [item["id"] for item in payload.get("similar_decisions") or ()]
        ranked = [
            {
                "option": option,
                "rank": rank,
                "justification": (
                    "The person's own account of this points the same way "
                    f"[{ids[(rank - 1) % len(ids)]}]."
                ),
            }
            for rank, option in enumerate(payload.get("options") or (), start=1)
        ]
        return json.dumps({"ranked_options": ranked}, ensure_ascii=False)

    @staticmethod
    def _advice(payload: dict[str, Any]) -> str:
        """Write a reading: two short paragraphs, no ranking, no citations."""
        return json.dumps(
            {
                "pattern": (
                    "The choice sets the monthly cost against the length of the "
                    "commitment.\n\nThe two paths pull in different directions."
                ),
                "tension": (
                    "Which cost matters more is what the decision rests on."
                ),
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
            "reply": turn.reply,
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
        # The similar decisions are rebuilt from the record, so what the model
        # was sent is exactly what the sample shows a reviewer.
        similar = [
            RelevantDecision(
                decision_id=item["id"],
                date=datetime.fromisoformat(item["date"]),
                text=item["text"],
                traits=(),
                similarity=item.get("similarity", 0.0),
            )
            for item in candidate.payload.get("similar_decisions") or []
        ]
        advice = advise(
            client=client,
            context=card.context_paragraph,
            options=list(card.options),
            profile=(
                card.profile if candidate.advice_profile is None else candidate.advice_profile
            ),
            t06=card.t06 if candidate.advice_t06 is None else candidate.advice_t06,
            similar=similar,
            settings=_SETTINGS,
        )
        return {
            "kind": "advice",
            "pattern": advice.pattern,
            "tension": advice.tension,
            "options": list(advice.options),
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


def _prompt_identity_for(role: str) -> tuple[str | None, str | None]:
    """The prompt file this role runs on now, read from the registry."""
    from decision_mirror.advisory.prompt_registry import load_prompt

    loaded = load_prompt(role)
    return loaded.version, loaded.sha256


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
    embedder: str | None,
    embedder_version: str | None,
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
    prompt_sha256: str,
    planned: int,
    provenance: dict[str, Any],
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "role": role,
        "source": source,
        "client": client_kind,
        "model": model,
        "embedder": embedder,
        "embedder_version": embedder_version,
        "max_tokens": max_tokens,
        "reasoning_effort": reasoning_effort,
        "target": target,
        "batch_size": batch_size,
        "elicitation_profile": profile_mode,
        "inputs_sha256": inputs_sha256,
        "prompt_sha256": prompt_sha256,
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
        "embedder",
        "max_tokens",
        "reasoning_effort",
        "target",
        "elicitation_profile",
        "inputs_sha256",
        "prompt_sha256",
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
SHEET_ITEMS: dict[str, list[str]] = {
    # question_style_checklist.md: items 1 to 10 for a question, C1 to C4 for a
    # consolidation, R1 and R2 for a ready signal.
    "question": [f"item_{index}" for index in range(1, REVIEW_ITEMS + 1)],
    "consolidation": ["item_C1", "item_C2", "item_C3", "item_C4"],
    "ready": ["item_R1", "item_R2"],
    # advisor_rubric.md and describer_rubric.md.
    "advice": [f"item_A{index}" for index in range(1, 7)],
    "description": [f"item_D{index}" for index in range(1, 7)],
}
# The items that decide pass or fail, per the same three documents.
DECIDING_ITEMS: dict[str, list[str]] = {
    "question": [f"item_{index}" for index in range(1, 9)],
    "consolidation": SHEET_ITEMS["consolidation"],
    "ready": SHEET_ITEMS["ready"],
    "advice": SHEET_ITEMS["advice"],
    "description": SHEET_ITEMS["description"],
}
# 4D item 9: one recorded-only column on the advice rows. It is a human rating,
# not a rule the code enforces, so it is in no pass rule and in no deciding list.
EXTRA_COLUMNS: dict[str, list[str]] = {
    "advice": ["connection_not_stated"],
}
EXTRA_COLUMN_HELP = {
    "connection_not_stated": (
        "contains a connection the person did not state (yes/no)"
    ),
}
PASS_RULES: dict[str, str] = {
    "question": "items 1-8 all Yes (9 and 10 recorded only)",
    "consolidation": "C1-C4 all Yes",
    "ready": "R1-R2 all Yes",
    "advice": "A1-A6 all Yes",
    "description": "D1-D6 all Yes",
}


def _sheet_kind(sample: dict[str, Any]) -> str:
    """A question turn that came back as a ready signal is judged as one."""
    output = sample.get("output") or {}
    if sample.get("kind") == "question" and output.get("ready"):
        return "ready"
    return str(sample.get("kind"))


def _review_columns() -> list[str]:
    items = [
        item
        for kind in ("question", "consolidation", "ready", "advice", "description")
        for item in [*SHEET_ITEMS[kind], *EXTRA_COLUMNS.get(kind, [])]
    ]
    return [
        "sample_id",
        "role",
        "kind",
        "source",
        "session_id",
        "reviewer_slot",
        "reviewer_name",
        *items,
        "verdict",
        "pass_rule",
        "validator_errors",
        "comments",
        "review_status",
    ]


def _write_review_sheet(run_dir: Path, samples: Sequence[dict[str, Any]]) -> Path:
    """One row per sample per reviewer, ready for the two reviewers to fill.

    The columns are the items of the three checklists: the ten question items,
    C1 to C4 and R1 to R2 for the Elicitation consolidation and ready signal,
    and A1 to A6 / D1 to D6 from the Advisor and Describer rubrics. A row is
    filled only for the items that apply to its kind; `pass_rule` says which
    items decide pass.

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

    # A rejected reply is kept in samples.jsonl with the validator's reason, but
    # nobody can rate a reply that does not exist, so it gets no sheet row.
    rows: list[dict[str, Any]] = []
    for sample in sorted(samples, key=lambda row: row["sample_id"]):
        if (sample.get("status") or "").strip() != "ok":
            continue
        kind = _sheet_kind(sample)
        for slot in ("reviewer_1", "reviewer_2"):
            previous = answered.get((sample["sample_id"], slot), {})
            row = {column: previous.get(column, "") for column in columns}
            row.update(
                {
                    "sample_id": sample["sample_id"],
                    "role": sample["role"],
                    "kind": kind,
                    "source": sample["source"],
                    "session_id": sample["session_id"],
                    "reviewer_slot": slot,
                    "pass_rule": PASS_RULES.get(kind, ""),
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


def _row_passes(kind: str, row: dict[str, str]) -> bool:
    deciding = DECIDING_ITEMS.get(kind, [])
    if not deciding:
        return False
    return all((row.get(item) or "").strip().lower() == "yes" for item in deciding)


def _rows_with_one_reviewer(rows: Sequence[dict[str, str]]) -> int:
    """How many samples name the same reviewer in both slots.

    The two reviews must be independent, so this is reported rather than
    silently averaged.
    """
    by_sample: dict[str, dict[str, str]] = {}
    for row in rows:
        name = (row.get("reviewer_name") or "").strip().casefold()
        if not name:
            continue
        by_sample.setdefault(row.get("sample_id") or "", {})[
            row.get("reviewer_slot") or ""
        ] = name
    return sum(
        1
        for names in by_sample.values()
        if len(names) == 2 and len(set(names.values())) == 1
    )


def _summary(runs_dir: Path = RUNS_DIR) -> None:
    """Tally the review sheets that are filled, and say plainly when none is.

    F3 reports counts from two reviewers on 15 to 20 samples per role, marked
    preliminary; no number is reported before a reviewer has written it.
    """
    run_dirs = (
        sorted(path for path in runs_dir.iterdir() if path.is_dir())
        if runs_dir.exists()
        else []
    )
    if not run_dirs:
        print("No role-sample runs found.")
        return
    print(
        "PRELIMINARY: two reviewers on a small sample; report counts, not a "
        "single score."
    )
    skipped_fake = 0
    for run_dir in run_dirs:
        path = run_dir / "review_sheet.csv"
        if not path.exists():
            print(f"{run_dir.name}: no review sheet yet")
            continue
        manifest_path = run_dir / "manifest.json"
        client = "?"
        if manifest_path.exists():
            client = json.loads(manifest_path.read_text(encoding="utf-8")).get(
                "client", "?"
            )
        if client == "fake":
            skipped_fake += 1
            continue
        ok_ids = {
            row.get("sample_id")
            for row in _read_jsonl(run_dir / "samples.jsonl")
            if (row.get("status") or "").strip() == "ok"
        }
        all_rows = list(csv.DictReader(path.open(encoding="utf-8")))
        rows = [row for row in all_rows if row.get("sample_id") in ok_ids]
        skipped_rows = len(all_rows) - len(rows)
        print(f"{run_dir.name} (client {client}):")
        if skipped_rows:
            print(
                f"  {skipped_rows} row(s) for rejected samples skipped: nobody can "
                "rate a reply that was never produced"
            )
        filled_any = False
        for kind in ("question", "consolidation", "ready", "advice", "description"):
            kind_rows = [row for row in rows if row.get("kind") == kind]
            if not kind_rows:
                continue
            items = SHEET_ITEMS[kind]
            filled = [
                row
                for row in kind_rows
                if any((row.get(item) or "").strip() for item in items)
            ]
            passes = [row for row in filled if _row_passes(kind, row)]
            tallies = []
            for item in items:
                yes = sum(
                    1 for row in kind_rows if (row.get(item) or "").strip().lower() == "yes"
                )
                no = sum(
                    1 for row in kind_rows if (row.get(item) or "").strip().lower() == "no"
                )
                tallies.append(f"{item} {yes}/{no}")
            print(
                f"  {kind}: {len(kind_rows) // 2} samples x 2 reviewers "
                f"| reviews filled {len(filled)} | pass {len(passes)} "
                f"| Yes/No per item: {' '.join(tallies)}"
            )
            filled_any = filled_any or bool(filled)
        same_reviewer = _rows_with_one_reviewer(rows)
        if same_reviewer:
            print(
                f"  independence warning: {same_reviewer} sample(s) have the same "
                "reviewer_name in both slots"
            )
        if not filled_any:
            print("  no reviews filled yet: nothing is reported before it exists")
    if skipped_fake:
        print(
            f"{skipped_fake} fake run(s) skipped: a --fake run is a smoke test, "
            "not evidence."
        )


# ---------------------------------------------------------------- the run

def retry_rejected(
    *,
    role: str,
    source: str,
    db: str | None = None,
    emails: Sequence[str] = (DEMO_EMAIL,),
    user_ids: Sequence[str] = (),
    model: str | None = None,
    delay: float | None = None,
    client: Any | None = None,
    sessions_path: Path = SESSIONS_PATH,
    users_path: Path = USERS_PATH,
    runs_dir: Path = RUNS_DIR,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Draw every rejected sample again, without losing any earlier attempt.

    A reject is evidence: the reply the role's own validator refused, with the
    reason. So a redraw is a new record next to the ones before it, with
    ``retry_of`` naming the attempt it repeats, and every earlier line is left
    exactly as it was. A sample is redrawn only while it has no accepted
    attempt: once one draw passes the validator that sample is done. The draws
    after the first are numbered ``-retry1``, ``-retry2``, ... in the order they
    were made, so the trail says how many times a slot had to be drawn.

    Repeated draws are how a sample count is met without touching what is
    measured: the same prompt, the same validator, more attempts at the same
    input.
    """
    if role not in ROLES:
        raise ValueError(f"--role must be one of {', '.join(ROLES)}")
    if source not in SOURCES:
        raise ValueError(f"--source must be one of {', '.join(SOURCES)}")
    load_dotenv()
    corpus = (
        (
            _load_synthetic_corpus(sessions_path, users_path)
            if _is_synthetic_file(sessions_path)
            else _load_session_file(sessions_path)
        )
        if source == "synthetic"
        else _load_real_corpus(db or "", emails=emails, user_ids=user_ids)
    )
    offline = client is not None
    embedder = _build_embedder(offline) if role == "advisor" else None
    plan = {
        candidate.sample_id: candidate
        for candidate in build_plan(role, corpus, embedder=embedder)
    }
    if offline:
        chat_client = client
    else:
        model_name = model or gateway_model_name()
        chat_client = RetryingChatClient(
            GroqChatClient(model=model_name), policy=retry_policy_from_env()
        )
    request_delay = (
        float(os.getenv("REQUEST_DELAY_SECONDS", "3")) if delay is None else float(delay)
    )

    run_dirs = sorted(
        path for path in runs_dir.iterdir() if path.is_dir()
    ) if runs_dir.exists() else []
    retried = 0
    for run_dir in run_dirs:
        manifest_path = run_dir / "manifest.json"
        if not manifest_path.exists():
            continue
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("role") != role or manifest.get("source") != source:
            continue
        samples_path = run_dir / "samples.jsonl"
        rows = _read_jsonl(samples_path)
        by_id = {row.get("sample_id") or "": row for row in rows}

        def _plan_id(sample_id: str) -> str:
            """The plan sample an attempt belongs to, following retry_of back."""
            seen: set[str] = set()
            while sample_id and sample_id not in seen:
                seen.add(sample_id)
                parent = by_id.get(sample_id, {}).get("retry_of")
                if not parent:
                    break
                sample_id = parent
            return sample_id

        attempts: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            attempts.setdefault(_plan_id(row.get("sample_id") or ""), []).append(row)
        for sample_id, drawn in attempts.items():
            # One accepted draw settles a sample; a redraw only fills a slot
            # that still has none.
            if any((row.get("status") or "").strip() == "ok" for row in drawn):
                continue
            candidate = plan.get(sample_id)
            if candidate is None:
                print(f"{sample_id}: no longer in the plan, skipped")
                continue
            original = drawn[-1]
            attempt_number = len(drawn)
            tracked = _TrackedClient(chat_client)
            tracked.reset()
            record = dict(original)
            record.update(
                {
                    "sample_id": f"{sample_id}-retry{attempt_number}",
                    "retry_of": original.get("sample_id") or sample_id,
                    "created_at": _utc_now(),
                    "attempts": 0,
                    "errors": [],
                }
            )
            started = time.monotonic()
            try:
                record["output"] = _call_role(candidate, tracked)
                record["status"] = "ok"
            except _ROLE_OUTPUT_ERRORS as error:
                messages = getattr(error, "errors", None) or [str(error)]
                record["status"] = "rejected"
                record["errors"] = list(messages)
                record["output"] = {}
            except _TRANSIENT_ERRORS as error:
                print(f"{sample_id}: model call failed ({type(error).__name__}), left for a later run")
                continue
            record["attempts"] = tracked.last_attempts
            if tracked.last_payload is not None:
                record["input"] = tracked.last_payload
            record["model_called"] = tracked.last_payload is not None
            record["latency_ms"] = round((time.monotonic() - started) * 1000)
            _append_jsonl(samples_path, record)
            retried += 1
            verdict = record["status"]
            print(f"{sample_id}: retry {verdict}" + (f" - {'; '.join(record['errors'])}" if record["errors"] else ""))
            if request_delay > 0:
                sleep(request_delay)
        _write_review_sheet(run_dir, _read_jsonl(samples_path))
    if not retried:
        print("Nothing to retry: every rejected sample already has an accepted draw.")
    return 0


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
        (
            _load_synthetic_corpus(sessions_path, users_path)
            if _is_synthetic_file(sessions_path)
            else _load_session_file(sessions_path)
        )
        if source == "synthetic"
        else _load_real_corpus(db or "", emails=emails, user_ids=user_ids)
    )
    offline = fake or client is not None
    embedder_key = _embedder_key(offline) if role == "advisor" else None
    embedder_version = _embedder_version(offline) if role == "advisor" else None
    # A dry run lists the plan without loading the embedding model, so its
    # similar-decision lists are empty; the run id is the same either way.
    embedder = (
        _build_embedder(offline) if role == "advisor" and not dry_run else None
    )
    plan = build_plan(
        role, corpus, target=target, profile_mode=profile_mode, embedder=embedder
    )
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
        model = model or gateway_model_name()
    request_delay = (
        float(os.getenv("REQUEST_DELAY_SECONDS", "3")) if delay is None else float(delay)
    )

    fingerprint = _sha256(
        _json_bytes(
            _plan_key(
                plan,
                role=role,
                source=source,
                profile_mode=profile_mode,
                target=target,
                embedder=embedder_key,
            )
        )
    )
    # The prompt's hash is part of the run id: after a prompt change the
    # samples of the new text land in their own directory, and the old run is
    # kept as the superseded one instead of being mixed with it.
    prompt_version, prompt_sha256 = _prompt_identity_for(role)
    run_id = (
        f"f3-{role}__{_model_slug(model)}__{source}__{fingerprint[:8]}"
        f"__{prompt_sha256[:6]}"
        + ("__fake" if client_kind == "fake" else "")
    )
    manifest = _make_manifest(
        embedder=embedder_key,
        embedder_version=embedder_version,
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
        prompt_sha256=prompt_sha256,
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
            client = RetryingChatClient(
                GroqChatClient(model=model), policy=retry_policy_from_env()
            )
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

        # The input a reviewer sees is the payload the model was sent, read
        # from the role's own request. When a role answers without calling the
        # model (an empty profile), the planned input stands in.
        if tracked.last_payload is not None:
            record["input"] = tracked.last_payload
        # Every sample is model output now, including the wrap-up turn: the
        # closing line is written by the model, never supplied by the role.
        record["model_called"] = tracked.last_payload is not None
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
    if isinstance(error, ProviderError):
        return error.status == 429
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
    parser.add_argument(
        "--sessions-file",
        default=str(SESSIONS_PATH),
        help=(
            "session inputs to read (default: the synthetic set). Point it at "
            "evaluation/roles/sessions/real_session_4c1.json to run the "
            "reconstructed real session"
        ),
    )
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
    parser.add_argument(
        "--summary",
        action="store_true",
        help="tally the filled review sheets (preliminary counts only)",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--new-run", action="store_true")
    parser.add_argument(
        "--retry-rejected",
        action="store_true",
        help=(
            "draw each sample that has no accepted attempt again, as a new "
            "record next to the earlier ones"
        ),
    )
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
    if args.summary:
        _summary()
        return 0
    if args.retry_rejected:
        roles = ROLES if args.role == "all" else (args.role,)
        sources = SOURCES if args.source == "all" else (args.source,)
        try:
            for role in roles:
                for source in sources:
                    if source == "real" and not args.db:
                        continue
                    retry_rejected(
                        role=role,
                        source=source,
                        db=args.db,
                        emails=tuple(args.emails or (DEMO_EMAIL,)),
                        user_ids=tuple(args.user_ids or ()),
                        model=args.model,
                        delay=args.delay,
                        runs_dir=RUNS_DIR,
                    )
        except (RuntimeError, ValueError) as error:
            print(f"Error: {error}", file=sys.stderr)
            return 2
        return 0
    roles = ROLES if args.role == "all" else (args.role,)
    sources = SOURCES if args.source == "all" else (args.source,)
    if "real" in sources and not args.db and args.source == "all":
        # The bare command must work: with no database there is no real source
        # to read, so it is skipped with a note instead of failing the run.
        print(
            "No --db given, so the real source is skipped; pass --db PATH to "
            "include the sessions the app stored.",
            file=sys.stderr,
        )
        sources = tuple(source for source in sources if source != "real")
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
                        sessions_path=Path(args.sessions_file),
                        runs_dir=RUNS_DIR,
                    )
                )
    except (ValueError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    return max(codes) if codes else 0


if __name__ == "__main__":
    raise SystemExit(main())
