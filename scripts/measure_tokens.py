#!/usr/bin/env python3
"""Measure what one fixed short session costs on each provider, per role.

It runs the real roles through the app's own services: two chat turns
(Elicitation), one reading (Advisor), one ranking (Ranker), the profile
paragraph (Describer) and one extraction at approval. For every model call it
records the role, the provider, the model, prompt tokens, completion tokens,
reasoning tokens when the provider reports them, and the latency.

It never prints a key: the keys are read by the gateway from the environment.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

from decision_mirror.app import auth, services  # noqa: E402
from decision_mirror.app.runtime import runtime_from_env  # noqa: E402
from decision_mirror.app.schemas import (  # noqa: E402
    ApproveRequest,
    OpenSessionRequest,
    SendMessageRequest,
)

PROVIDERS = ("cloudflare", "groq")

CONTEXT = (
    "I have an offer from a large company and one from a startup I like. "
    "The startup wants an answer in two weeks and pays less at first. "
    "My family depends on what I send home each month."
)
OPTIONS = [
    "Take the large company offer",
    "Take the startup offer",
    "Ask the startup for a three-month trial",
]
MESSAGES = [
    "The startup work is the kind I actually want to do.",
    "I have not asked whether the trial could be paid.",
]


class Collect(logging.Handler):
    """Keep the gateway's one-line call records."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[dict] = []

    LINE = re.compile(
        r"model call role=(?P<role>\S+) provider=(?P<provider>\S+) "
        r"model=(?P<model>\S+) latency_ms=(?P<latency>\d+) "
        r"usage=(?P<usage>\{.*\}) outcome=(?P<outcome>\S+)"
    )

    def emit(self, record: logging.LogRecord) -> None:
        match = self.LINE.search(record.getMessage())
        if match is None:
            return
        try:
            usage = json.loads(match.group("usage"))
        except ValueError:
            usage = {}
        self.records.append(
            {
                "role": match.group("role"),
                "provider": match.group("provider"),
                "model": match.group("model"),
                "latency_ms": int(match.group("latency")),
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get(
                    "reasoning_tokens"
                ),
                "outcome": match.group("outcome"),
            }
        )


def run_one(provider: str, collector: Collect) -> dict:
    os.environ["LLM_PROVIDER_ORDER"] = provider
    os.environ["LLM_PROVIDER_ORDER_EXTRACTION"] = provider
    for role in ("ELICITATION", "ADVISOR", "RANKER", "DESCRIBER"):
        os.environ[f"LLM_PROVIDER_ORDER_{role}"] = provider
    os.environ["DM_DATABASE_PATH"] = os.path.join(
        tempfile.mkdtemp(prefix=f"measure-{provider}-"), "measure.db"
    )
    auth.clear_store_cache()
    store = auth.get_store()
    runtime = runtime_from_env()
    runtime.apply(store)
    email = f"measure-{provider}@example.com"
    user_id = services.register(email, "correct-horse-battery", True).user_id
    opened = services.open_session(
        user_id,
        OpenSessionRequest(name="Two offers", context_paragraph=CONTEXT, options=OPTIONS),
    )
    started = datetime.now(timezone.utc)
    for message in MESSAGES:
        services.send_message(
            user_id, opened.session_id, SendMessageRequest(message=message)
        )
    advice = services.get_advice(user_id, opened.session_id)
    try:
        services.get_profile(user_id)
    except Exception as error:  # the describer may fail; it is still measured
        print(f"profile: {type(error).__name__}", file=sys.stderr)
    try:
        services.approve(user_id, opened.session_id, ApproveRequest())
    except Exception as error:
        print(f"approve: {type(error).__name__}: {error}", file=sys.stderr)
    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
    return {
        "provider": provider,
        "session_seconds": round(elapsed, 1),
        "ranking_status": getattr(advice, "ranking_status", None),
        "calls": [record for record in collector.records],
    }


def table(runs: list[dict]) -> str:
    lines = [
        "| Provider | Role | Prompt tokens | Completion tokens | Reasoning tokens | Latency (ms) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for run in runs:
        for call in run["calls"]:
            reasoning = call["reasoning_tokens"]
            lines.append(
                "| {provider} | {role} | {prompt} | {completion} | {reasoning} | {latency} |".format(
                    provider=call["provider"] or run["provider"],
                    role=call["role"],
                    prompt=call["prompt_tokens"] if call["prompt_tokens"] is not None else "not reported",
                    completion=call["completion_tokens"]
                    if call["completion_tokens"] is not None
                    else "not reported",
                    reasoning=reasoning if reasoning is not None else "not reported",
                    latency=call["latency_ms"],
                )
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=(*PROVIDERS, "both"), default="both")
    parser.add_argument("--out", type=Path, default=None, help="write the raw runs here")
    args = parser.parse_args(argv)

    load_dotenv()
    from decision_mirror.common.gateway import gateway_available

    if not gateway_available():
        print(
            "No model provider is configured; fill the provider keys in .env "
            "(both are listed in .env.example).",
            file=sys.stderr,
        )
        return 2

    logger = logging.getLogger("decision_mirror.llm")
    logger.setLevel(logging.DEBUG)
    runs = []
    for provider in PROVIDERS if args.provider == "both" else (args.provider,):
        collector = Collect()
        logger.addHandler(collector)
        try:
            runs.append(run_one(provider, collector))
        finally:
            logger.removeHandler(collector)

    print(table(runs))
    for run in runs:
        print(
            f"\n{run['provider']}: {len(run['calls'])} calls, "
            f"{run['session_seconds']}s, ranking {run['ranking_status']}"
        )
    if args.out:
        args.out.write_text(json.dumps(runs, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
