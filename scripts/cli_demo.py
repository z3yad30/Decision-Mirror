"""C7 - CLI demo: the whole Decision Mirror journey from the terminal.

Journey: register -> quiz -> profile -> session -> chat -> advice -> approve
-> extraction -> updated profile -> T06 on a long synthetic history.

Usage:
    python scripts/cli_demo.py                      # fake clients, no API call
    python scripts/cli_demo.py --real --resume      # real Groq, resumes after a stop
    python scripts/cli_demo.py --interactive        # type the chat yourself

Everything below goes through the same functions the API calls: the runtime is
wired once with ``Runtime.apply(store)``, then the journey uses
``app.services`` directly. The fake run makes no network call, so the automated
test can use it (team rule 6).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

DEMO_EMAIL = "omar@example.com"
DEMO_PASSWORD = "demo-password-123"

# ---- Omar scenario (scripted input) -------------------------------------
OMAR_CONTEXT = (
    "I have two job offers. One is a stable job at a bank, the other is a "
    "startup with equity but a lower salary."
)
OMAR_OPTIONS = ["Bank job", "Startup job"]
OMAR_SESSION_NAME = "Omar: job offers"
OMAR_CHAT = [
    "The bank pays well and my family likes it.",
    "The startup is exciting but I worry about rent in the first year.",
    "I usually take the safer option when money is involved.",
]
# Past decisions, so T06 (self-consistency) has a long history to work on.
# T06 needs 4 usable decisions for a moderate tier and 8 for a strong one.
SYNTHETIC_HISTORY = [
    ("Choose a phone plan", "I picked the cheaper stable plan, I dislike surprises."),
    ("Apartment choice", "I took the apartment with fixed rent instead of the cheaper one with changing rent."),
    ("Car purchase", "I bought the reliable used car instead of the flashy new one."),
    ("Course selection", "I chose the course with a clear exam plan, not the open-ended one."),
    ("Weekend trip", "I booked the refundable option because plans can change."),
    ("Laptop upgrade", "I waited a year for the model with a proven repair record."),
    ("Savings account", "I moved the money to the account with a fixed rate."),
    ("Gym membership", "I paid monthly instead of the cheaper yearly plan."),
    ("Moving company", "I hired the firm my neighbour used rather than the cheapest quote."),
    ("Health insurance", "I kept the plan that covers the hospital near my parents."),
    ("Freelance offer", "I turned down the bigger project because the deadline was vague."),
]


# ---- helpers --------------------------------------------------------------
def _plain(value):
    """Turn a response model into JSON-safe data, and leave plain values alone."""
    dump = getattr(value, "model_dump", None)
    return dump(mode="json") if dump is not None else value


def say(title: str, payload=None) -> None:
    print(f"\n=== {title} ===")
    if payload is not None:
        text = payload if isinstance(payload, str) else json.dumps(
            _plain(payload), indent=2, default=str, ensure_ascii=False
        )
        print(text)


def last_json_message(messages):
    """The last message that is the role's JSON payload.

    A rejected reply adds the role's own output as an assistant message and a
    plain-text correction as the newest message, so the payload is the newest
    *user* message that parses as JSON.
    """
    import json as _json

    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        try:
            return _json.loads(message["content"])
        except (ValueError, KeyError, TypeError):
            continue
    raise ValueError("no JSON payload in the messages")


class ScriptedReplies:
    """Stand-in for the model, answering from the payload each role sends.

    ``FakeChatClient`` calls this for every role, so the demo never records a
    reply order that a code change could silently break: the elicitation role
    sends ``mode`` (next_turn or consolidate) and the advisor sends a payload
    with ``citable_ids``. Both are read here and answered in the shape the role
    validates.
    """

    QUESTIONS = (
        "What matters most to you in this decision?",
        "What worries you most about each option?",
        "How would you feel a year from now about each choice?",
        "Who else is affected by this choice, and how?",
    )

    @staticmethod
    def _option_question(option: str) -> str:
        """A question that names one option, so v0.5 counts it as covered."""
        return f"What draws you to {option}?"

    def __init__(self) -> None:
        self.asked = 0

    ANSWERS_BEFORE_READY = 3

    def __call__(self, messages) -> str:
        payload = last_json_message(messages)
        mode = payload.get("mode")
        if mode == "next_turn":
            answered = sum(
                1 for turn in payload.get("chat", []) if turn.get("role") == "user"
            )
            options = payload.get("options") or []
            # Elicitation v0.5 refuses the closing line while a listed option
            # has no earlier question, so the demo asks about each one first.
            if self.asked < len(options):
                question = self._option_question(options[self.asked])
                self.asked += 1
                return json.dumps({"action": "ask", "question": question})
            if answered >= self.ANSWERS_BEFORE_READY:
                last = next(
                    (turn["text"] for turn in reversed(payload.get("chat", []))
                     if turn.get("role") == "user"),
                    "",
                )
                return json.dumps({
                    "action": "ready",
                    "reply": f"That is enough. Give me a moment and I will write up {last[:40]}.",
                })
            question = self.QUESTIONS[self.asked % len(self.QUESTIONS)]
            self.asked += 1
            return json.dumps({"action": "ask", "question": question})
        if mode == "consolidate":
            return self._consolidated(payload)
        if "chat" not in payload:
            # The Ranker's payload has no conversation: it ranks the options
            # against the same evidence and may only cite what it was sent.
            return self._ranking(payload)
        return self._advice(payload)

    @staticmethod
    def _consolidated(payload) -> str:
        """Quote the person's own words back; the role rejects anything else."""
        said = [
            turn["text"]
            for turn in payload.get("chat", [])
            if turn.get("role") == "user"
        ]
        return json.dumps(
            {"quotes": said, "options": payload.get("options", [])},
            ensure_ascii=False,
        )

    @staticmethod
    def _ranking(payload) -> str:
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
    def _advice(payload) -> str:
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


def build_backend(use_real: bool, db_path: str):
    """Wire the store and the collaborators the services need.

    The fake run swaps in the project's fake clients and makes no network call;
    the real run uses ``runtime_from_env`` so the demo exercises the same model,
    embedder and extraction prompt as the API.
    """
    from decision_mirror.app import auth, services
    from decision_mirror.app.runtime import Runtime, runtime_from_env

    # Registration and the services must share one database: auth opens the
    # store from DM_DATABASE_PATH, the way the API does. SQLite will not create
    # a missing directory, so make the parent first or a real run dies with
    # "unable to open database file" before any model call.
    Path(db_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
    os.environ["DM_DATABASE_PATH"] = db_path
    auth.clear_store_cache()
    store = auth.get_store()
    if use_real:
        from decision_mirror.common.gateway import gateway_available

        if not gateway_available():
            raise SystemExit(
                "No model provider is configured: fill the provider keys in "
                ".env (see .env.example), or run without --real for the fake run."
            )
        runtime = runtime_from_env()
    else:
        from decision_mirror.common.llm import FakeChatClient
        from decision_mirror.extraction.llm_client import MockClient
        from decision_mirror.retrieval.embedder import FakeEmbedder

        runtime = Runtime(
            extraction_client=MockClient(),
            chat_client=FakeChatClient([ScriptedReplies()], cycle=True),
            embedder=FakeEmbedder(dim=8),
            prompt="Demo extraction prompt; the fake client ignores it.",
            prompt_version="demo",
            prompt_sha256="0" * 64,
            model_version="fake-model",
        )
    runtime.apply(store)
    return services, store


class Checkpoint:
    """Saves progress after every step so a real-Groq run can resume (rate limits)."""

    def __init__(self, path: Path, enabled: bool):
        self.path, self.enabled = path, enabled
        self.data = {"done": [], "ids": {}}
        if enabled and path.exists():
            self.data = json.loads(self.path.read_text())

    def done(self, step: str) -> bool:
        return self.enabled and step in self.data["done"]

    def mark(self, step: str, **ids) -> None:
        self.data["done"].append(step)
        self.data["ids"].update(ids)
        if self.enabled:
            self.path.write_text(json.dumps(self.data))


# ---- the journey ------------------------------------------------------------
def run_quiz(svc, user_id: str) -> None:
    from decision_mirror.app.schemas import QuizSubmissionRequest

    quiz = svc.get_quiz(user_id)
    answers = {
        question.question_id: question.options[index % len(question.options)].option_id
        for index, question in enumerate(quiz.questions)
    }
    svc.submit_quiz(user_id, QuizSubmissionRequest(answers=answers))
    say(f"Quiz submitted ({len(answers)} answers)")


def run_chat(svc, user_id: str, session_id: str, interactive: bool) -> int:
    """Type or replay the chat; returns how many lines the person sent."""
    from decision_mirror.app.schemas import SendMessageRequest

    sent = 0
    lines = iter(OMAR_CHAT)
    while True:
        if interactive:
            try:
                message = input("you> ").strip()
            except EOFError:
                break
            if not message:
                break
        else:
            message = next(lines, None)
            if message is None:
                break
            print(f"you> {message}")
        reply = svc.send_message(
            user_id, session_id, SendMessageRequest(message=message)
        )
        sent += 1
        print(f"mirror> {reply.assistant_message.text}")
        if reply.ready_to_consolidate:
            break
    return sent


def approve_history(svc, user_id: str) -> None:
    """Approve past decisions so T06 has a history to compare the new one with."""
    from decision_mirror.app.schemas import (
        ApproveRequest,
        OpenSessionRequest,
        SendMessageRequest,
    )

    for name, text in SYNTHETIC_HISTORY:
        session = svc.open_session(
            user_id,
            OpenSessionRequest(
                name=name,
                context_paragraph=text,
                options=["Safe option", "Risky option"],
            ),
        )
        # One line of the person's own words, so consolidation has a source.
        svc.send_message(
            user_id, session.session_id, SendMessageRequest(message=text)
        )
        svc.approve(user_id, session.session_id, ApproveRequest())
    say(f"Approved {len(SYNTHETIC_HISTORY)} synthetic past decisions (for T06)")


def show_t06(store, user_id: str) -> None:
    """T06 over the approved history; the API profile leaves it hidden by design."""
    from decision_mirror.common.config import Settings
    from decision_mirror.profiling.self_consistency import compute_t06

    states = compute_t06(store.list_sessions(user_id), Settings())
    say(
        "T06 self-consistency over the approved history",
        {
            trait_id.value: {
                "value": state.value,
                "tier": state.tier,
                "usable_decisions": state.usable_count,
                "shift_flag": state.shift_flag,
            }
            for trait_id, state in states.items()
        },
    )


def _paths(args) -> tuple[str, Path | None]:
    """The database and the checkpoint for this run.

    A real run keeps both in a stable place, so `--real --resume` finds the same
    user and the same finished steps. A fake run always starts from nothing.
    """
    if args.db:
        database = Path(args.db)
        return str(database), database.with_suffix(".checkpoint.json")
    if args.real:
        database = Path(tempfile.gettempdir()) / "dm-cli-demo" / "demo.sqlite3"
        return str(database), database.with_suffix(".checkpoint.json")
    return str(Path(tempfile.mkdtemp(prefix="dm-cli-demo-")) / "demo.db"), None


def sign_in_or_register(svc) -> tuple[object, bool]:
    """Reuse the demo account when this database already has it.

    A second run against the same database must not try to register the same
    email again; the email is unique, so that would fail before the journey
    starts.
    """
    try:
        return svc.login(DEMO_EMAIL, DEMO_PASSWORD), False
    except PermissionError:  # no such account yet in this database
        return svc.register(DEMO_EMAIL, DEMO_PASSWORD, True), True


def run(args) -> int:
    from decision_mirror.app.schemas import (
        ApproveRequest,
        OpenSessionRequest,
    )
    from decision_mirror.app.services import ConflictError

    db_path, checkpoint_path = _paths(args)
    resumable = args.real and checkpoint_path is not None
    svc, store = build_backend(args.real, db_path)
    cp = Checkpoint(
        checkpoint_path or Path("."),
        enabled=resumable and args.resume,
    )
    ids = cp.data["ids"]

    if not cp.done("register"):
        auth, created = sign_in_or_register(svc)
        ids["user_id"] = auth.user_id
        cp.mark("register", user_id=ids["user_id"])
        say(
            "Registered" if created else "Signed in to the existing demo account",
            {"user_id": ids["user_id"]},
        )
    user_id = ids["user_id"]

    if not cp.done("quiz"):
        try:
            run_quiz(svc, user_id)
        except ConflictError:
            say("Quiz already submitted for this account; keeping the stored answers")
        cp.mark("quiz")
    say("Initial profile (quiz only)", svc.get_profile(user_id))

    if not cp.done("history"):
        if store.list_sessions(user_id):
            say("Past decisions already approved for this account")
        else:
            approve_history(svc, user_id)
        cp.mark("history")

    # A second run against the same database must not add another Omar decision:
    # that would move T06 on every run and make the numbers mean nothing.
    repeated = any(
        session.name == OMAR_SESSION_NAME for session in store.list_sessions(user_id)
    )
    if repeated and not cp.done("session"):
        say(
            "Skipped the Omar session: this database already has one, so the "
            "profile and T06 are unchanged"
        )
    else:
        if not cp.done("session"):
            session = svc.open_session(
                user_id,
                OpenSessionRequest(
                    name=OMAR_SESSION_NAME,
                    context_paragraph=OMAR_CONTEXT,
                    options=OMAR_OPTIONS,
                ),
            )
            ids["session_id"] = session.session_id
            cp.mark("session", session_id=session.session_id)
        session_id = ids["session_id"]

        if not cp.done("chat"):
            if run_chat(svc, user_id, session_id, args.interactive) == 0:
                # Consolidation quotes the person's own words, so there is
                # nothing to approve without at least one line from them.
                say("No chat line was entered, so there is nothing to consolidate.")
                return 1
            cp.mark("chat")

        if not cp.done("advice"):
            say("Advice", svc.get_advice(user_id, session_id))
            cp.mark("advice")

        if not cp.done("approve"):
            svc.approve(user_id, session_id, ApproveRequest())
            cp.mark("approve")
            say("Approved: extraction ran, scores updated")

    say("Updated profile (T01-T05)", svc.get_profile(user_id))
    show_t06(store, user_id)
    history = svc.get_history(user_id, "all")
    say(
        "History (T01-T05 over every approved decision)",
        {
            "period": history.period,
            "entries": len(history.entries),
            "decisions": len({entry.decision_id for entry in history.entries}),
            "traits_covered": sorted({entry.trait_id for entry in history.entries}),
        },
    )

    if checkpoint_path is not None and checkpoint_path.exists() and not args.keep_checkpoint:
        checkpoint_path.unlink()
    say("Demo finished OK")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Decision Mirror CLI demo")
    p.add_argument("--real", action="store_true", help="use real Groq + real embedder")
    p.add_argument("--resume", action="store_true", help="resume from checkpoint (real mode)")
    p.add_argument("--interactive", action="store_true", help="type the chat yourself")
    p.add_argument("--db", help="sqlite path (default: temp file)")
    p.add_argument("--keep-checkpoint", action="store_true")
    args = p.parse_args(argv)

    if args.resume and not args.real:
        p.error("--resume belongs to a --real run; a fake run always starts fresh")
    if args.real and not _groq_key():
        print(
            "No model provider is configured, so the real model cannot be used.\n"
            "Run without --real for the fake run, or put the key in .env.",
            file=sys.stderr,
        )
        return 2
    return run(args)


def _groq_key() -> bool:
    """Whether a real run can start, reading .env the way the API does."""
    from dotenv import load_dotenv

    load_dotenv()
    from decision_mirror.common.gateway import gateway_available

    return gateway_available()


if __name__ == "__main__":
    sys.exit(main())
