"""C7 - CLI demo: the whole Decision Mirror journey from the terminal.

Journey: register -> quiz -> profile -> session -> chat -> advice -> approve
-> extraction -> updated profile -> T06 on a long synthetic history.

Usage:
    python scripts/cli_demo.py                      # fake client, no API call
    python scripts/cli_demo.py --real --resume      # real Groq, resumes after a stop
    python scripts/cli_demo.py --interactive        # type the chat yourself

ADAPT HERE: only build_backend() and the small _get() helpers depend on exact
names in app/services.py. Everything else uses the signatures locked on Day 0.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

CHECKPOINT = Path(".cli_demo_checkpoint.json")

# ---- Omar scenario (scripted input) -------------------------------------
OMAR_CONTEXT = (
    "I have two job offers. One is a stable job at a bank, the other is a "
    "startup with equity but a lower salary."
)
OMAR_OPTIONS = ["Bank job", "Startup job"]
OMAR_CHAT = [
    "The bank pays well and my family likes it.",
    "The startup is exciting but I worry about rent in the first year.",
    "I usually take the safer option when money is involved.",
]
OMAR_DECISION = "I decided to take the bank job because stability matters more right now."
# Past decisions, so T06 (consistency) has a long history to work on.
SYNTHETIC_HISTORY = [
    ("Choose a phone plan", "I picked the cheaper stable plan, I dislike surprises."),
    ("Apartment choice", "I took the apartment with fixed rent instead of the cheaper one with changing rent."),
    ("Car purchase", "I bought the reliable used car instead of the flashy new one."),
    ("Course selection", "I chose the course with a clear exam plan, not the open-ended one."),
    ("Weekend trip", "I booked the refundable option because plans can change."),
]


# ---- helpers --------------------------------------------------------------
def _get(obj, *names, default=None):
    """Read a field from a dict or an object, trying several names."""
    for n in names:
        if isinstance(obj, dict) and n in obj:
            return obj[n]
        if hasattr(obj, n):
            return getattr(obj, n)
    return default


def say(title: str, payload=None) -> None:
    print(f"\n=== {title} ===")
    if payload is not None:
        text = payload if isinstance(payload, str) else json.dumps(payload, indent=2, default=str, ensure_ascii=False)
        print(text)


def build_backend(use_real: bool, db_path: str):
    """ADAPT HERE: wire client + embedder + db into the services layer."""
    from decision_mirror.app import services

    if use_real:
        from decision_mirror.common.llm import GroqChatClient
        from decision_mirror.retrieval.embedder import SentenceTransformerEmbedder

        client, embedder = GroqChatClient(), SentenceTransformerEmbedder()
    else:
        from decision_mirror.common.llm import FakeChatClient
        from decision_mirror.retrieval.embedder import FakeEmbedder

        client, embedder = FakeChatClient(), FakeEmbedder()
    services.configure(db_path=db_path, chat_client=client, embedder=embedder)
    return services


class Checkpoint:
    """Saves progress after every step so a real-Groq run can resume (rate limits)."""

    def __init__(self, path: Path, enabled: bool):
        self.path, self.enabled = path, enabled
        self.data = {"done": [], "ids": {}}
        if enabled and path.exists():
            self.data = json.loads(path.read_text())

    def done(self, step: str) -> bool:
        return self.enabled and step in self.data["done"]

    def mark(self, step: str, **ids) -> None:
        self.data["done"].append(step)
        self.data["ids"].update(ids)
        if self.enabled:
            self.path.write_text(json.dumps(self.data))


# ---- the journey ------------------------------------------------------------
def run_quiz(svc, user_id: str) -> None:
    quiz = svc.get_quiz(user_id)
    questions = _get(quiz, "questions", default=quiz)
    answers = []
    for i, q in enumerate(questions):
        opts = _get(q, "options", "answers", default=[])
        pick = opts[i % len(opts)] if opts else None
        answers.append({
            "question_id": _get(q, "question_id", "id"),
            "selected_answer": _get(pick, "id", "key", "value", default=pick),
        })
    svc.submit_quiz(user_id, answers)
    say(f"Quiz submitted ({len(answers)} answers)")


def run_chat(svc, user_id: str, session_id: str, interactive: bool) -> None:
    lines = iter(OMAR_CHAT)
    while True:
        if interactive:
            msg = input("you> ").strip()
            if not msg:
                break
        else:
            msg = next(lines, None)
            if msg is None:
                break
            print(f"you> {msg}")
        reply = svc.send_message(user_id, session_id, msg)
        print(f"mirror> {_get(reply, 'reply', 'text', 'question', default=reply)}")
        if _get(reply, "ready", default=False):
            break


def approve_history(svc, user_id: str) -> None:
    for name, text in SYNTHETIC_HISTORY:
        s = svc.open_session(user_id, name=name, context_paragraph=text,
                             options=["Safe option", "Risky option"])
        sid = _get(s, "session_id")
        svc.approve(user_id, sid)
    say(f"Approved {len(SYNTHETIC_HISTORY)} synthetic past decisions (for T06)")


def run(args) -> int:
    db_path = args.db or str(Path(tempfile.mkdtemp()) / "demo.db")
    svc = build_backend(args.real, db_path)
    cp = Checkpoint(CHECKPOINT, enabled=args.real and args.resume)
    ids = cp.data["ids"]

    if not cp.done("register"):
        res = svc.register(accepted_privacy_notice=True, password="demo-password-123")
        ids["user_id"] = _get(res, "user_id")
        cp.mark("register", user_id=ids["user_id"])
        say("Registered", {"user_id": ids["user_id"]})
    user_id = ids["user_id"]

    if not cp.done("quiz"):
        run_quiz(svc, user_id)
        cp.mark("quiz")
    say("Initial profile (quiz only)", svc.get_profile(user_id))

    if not cp.done("history"):
        approve_history(svc, user_id)
        cp.mark("history")

    if not cp.done("session"):
        s = svc.open_session(user_id, name="Omar: job offers",
                             context_paragraph=OMAR_CONTEXT, options=OMAR_OPTIONS)
        cp.mark("session", session_id=_get(s, "session_id"))
    session_id = ids["session_id"]

    if not cp.done("chat"):
        run_chat(svc, user_id, session_id, args.interactive)
        cp.mark("chat")

    if not cp.done("advice"):
        advice = svc.get_advice(user_id, session_id)
        say("Advice", advice)
        cp.mark("advice")

    if not cp.done("approve"):
        svc.approve(user_id, session_id, decision_text=OMAR_DECISION)
        cp.mark("approve")
        say("Approved: extraction ran, scores updated")

    profile = svc.get_profile(user_id)
    say("Updated profile (T01-T06)", profile)
    say("History", svc.get_history(user_id))

    if CHECKPOINT.exists() and not args.keep_checkpoint:
        CHECKPOINT.unlink()
    say("Demo finished OK")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Decision Mirror CLI demo")
    p.add_argument("--real", action="store_true", help="use real Groq + real embedder")
    p.add_argument("--resume", action="store_true", help="resume from checkpoint (real mode)")
    p.add_argument("--interactive", action="store_true", help="type the chat yourself")
    p.add_argument("--db", help="sqlite path (default: temp file)")
    p.add_argument("--keep-checkpoint", action="store_true")
    return run(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
