"""F1: run the Omar scenario once with the real model and the real embedder.

Run by hand, never in tests (no test may make a real API call):

    python scripts/run_omar_real.py            # print the report
    python scripts/run_omar_real.py --write    # also write it to docs/tasks/task-8-finalize/omar_real_run.md

Needs a configured model provider in .env (see .env.example) and the
sentence-transformers model downloaded. It
uses a temporary database, stores nothing else, and reports the time of the
first embedding call (the model loads on first use) and of every step. A step
that fails is reported and the run continues where it can.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from dotenv import load_dotenv  # noqa: E402

REPORT = ROOT / "docs" / "tasks" / "task-8-finalize" / "omar_real_run.md"
EXTRA_MESSAGES = [
    "I would rather finish one outline than start over.",
    "Starting again would cost me the notes I already organised.",
    "The old outline already covers most of what I need.",
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--write", action="store_true", help="write the report file")
    args = parser.parse_args()

    load_dotenv()
    from decision_mirror.common.gateway import gateway_available

    if not gateway_available():
        print("No model provider is configured (see .env.example). Nothing was run.")
        return 2

    from decision_mirror.app import auth, services
    from decision_mirror.app.runtime import runtime_from_env
    from decision_mirror.app.schemas import (
        ApproveRequest,
        OpenSessionRequest,
        QuizSubmissionRequest,
        SendMessageRequest,
    )
    from decision_mirror.common.config import Settings
    from decision_mirror.profiling.self_consistency import compute_t06
    from tests.omar_support import (
        LIVE_CONTEXT,
        LIVE_MESSAGES,
        LIVE_OPTIONS,
        PASSWORD,
        omar,
        persist_decisions,
        quiz_answers,
    )

    workdir = tempfile.TemporaryDirectory()
    os.environ["DM_DATABASE_PATH"] = str(Path(workdir.name) / "omar-real.db")
    auth.clear_store_cache()
    store = auth.get_store()
    runtime = runtime_from_env()
    runtime.apply(store)

    rows: list[tuple[str, float, str]] = []
    lines: list[str] = []

    def step(label, function):
        started = time.perf_counter()
        try:
            result = function()
            rows.append((label, time.perf_counter() - started, "ok"))
            return result
        except Exception as error:  # report and keep going
            rows.append((label, time.perf_counter() - started, f"FAILED: {type(error).__name__}: {error}"))
            return None

    first_embed = step("first embedding call (model loads)", lambda: runtime.embedder.embed(["warm up"]))
    second_embed_started = time.perf_counter()
    runtime.embedder.embed(["warm up again"])
    second_embed = time.perf_counter() - second_embed_started

    user_id = services.register("omar-real@example.com", PASSWORD, True).user_id
    step("submit quiz", lambda: services.submit_quiz(user_id, QuizSubmissionRequest(answers=quiz_answers())))
    persist_decisions(store, user_id, omar()["decisions"][:8])
    session = services.open_session(
        user_id, OpenSessionRequest(name="Project outline", context_paragraph=LIVE_CONTEXT, options=LIVE_OPTIONS)
    )
    ready = False
    for index, message in enumerate([*LIVE_MESSAGES, *EXTRA_MESSAGES]):
        turn = step(
            f"chat message {index + 1} (Elicitation)",
            lambda text=message: services.send_message(user_id, session.session_id, SendMessageRequest(message=text)),
        )
        if turn is not None and turn.ready_to_consolidate:
            ready = True
            break
    advice = step("advice (retrieval + Advisor)", lambda: services.get_advice(user_id, session.session_id))
    approved = step("approve (consolidate + extraction + embedding)", lambda: services.approve(user_id, session.session_id, ApproveRequest()))
    profile = step("get_profile", lambda: services.get_profile(user_id))
    t06 = compute_t06(store.list_sessions(user_id), Settings())

    lines += [
        "# Omar scenario: one run with the real model",
        "",
        f"Run on {datetime.now(timezone.utc).isoformat(timespec='seconds')}. Preliminary: one run, one user, not a benchmark.",
        "",
        f"- Chat and extraction model: `{runtime.model_version}`",
        f"- Embedding model: `{runtime.embedder.model_version}`",
        f"- First embedding call (loads the model): **{rows[0][1]:.1f} s**; the next call: {second_embed:.2f} s",
        f"- Elicitation signalled ready: {ready}",
        "",
        "| Step | Seconds | Result |",
        "|---|---:|---|",
        *[f"| {label} | {seconds:.1f} | {result} |" for label, seconds, result in rows],
        "",
    ]
    if advice is not None:
        lines += ["## Advice", "", f"Pattern: {advice.pattern}", "", f"Tension: {advice.tension}", ""]
        lines += [f"{item.rank}. {item.option}: {item.justification}" for item in advice.ranked_options]
        lines.append("")
    if approved is not None:
        stored = store.get_session(user_id, session.decision_id)
        lines += [
            "## Approval",
            "",
            f"- Status: {approved.status.value}; retry flag: {stored.retry_flag}",
            f"- Consolidated decision text: {stored.decision_text}",
            "",
        ]
    if profile is not None:
        lines += ["## Profile after the run", "", "| Trait | Score | Confidence |", "|---|---:|---:|"]
        for trait in profile.traits[:5]:
            lines.append(f"| {trait.trait_id} | {trait.score:.2f} | {trait.confidence:.2f} |" if trait.score is not None and trait.confidence is not None else f"| {trait.trait_id} | {trait.score} | {trait.confidence} |")
        lines += ["", "## T06 (engine, per trait)", "", "| Trait | T06 | Usable | Tier | Shift |", "|---|---:|---:|---|---|"]
        for trait_id, state in t06.items():
            value = None if state.value is None else round(state.value, 2)
            lines.append(f"| {trait_id.value} | {value} | {state.usable_count} | {state.tier} | {state.shift_flag} |")
        lines.append("")

    report = "\n".join(lines)
    print(report)
    if args.write:
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(report, encoding="utf-8")
        print(f"\nWrote {REPORT.relative_to(ROOT)}")
    store.close()
    workdir.cleanup()
    return 0 if all(result == "ok" for _, _, result in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
