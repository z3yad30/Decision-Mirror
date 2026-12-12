"""D5: measure the response time of each model role, with the real model.

Run it where the team's key is in ``.env``:

    python scripts/measure_latency.py --runs 5

It calls every role N times against the configured model and writes the timing
table to ``docs/design/d5_latency_report.md``, with the same numbers as JSON
beside it. Those numbers are what the report cites, so nothing here invents a
duration: a table from a dry run is marked as a dry run and never overwrites
the measured report.

Rows, one per role:

    elicitation.next_turn    the next question in a decision chat
    elicitation.consolidate  the decision text built from the person's words
    advisor.advise           the pattern, tension and ranked options
    extraction.decision      the approval pipeline's extraction call

Each sample is wall-clock time for one call (``time.perf_counter``), including
any retry D5 added, because that is what the person waits for. A call that
fails is counted and reported separately; its duration is not mixed into the
successful ones.

Privacy: the sample text below is written by this script, never a real
person's. The report records the model name, prompt versions, durations,
attempt counts and exception types. No prompt, decision text or model reply is
written to the report or to the log.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

from decision_mirror.advisory import advisor as advisor_role  # noqa: E402
from decision_mirror.advisory.advisor import (  # noqa: E402
    SENTENCE_NO_DATA,
    SENTENCE_NO_SIMILAR,
)
from decision_mirror.advisory import elicitation as chat_elicitation  # noqa: E402
from decision_mirror.common.config import Settings  # noqa: E402
from decision_mirror.common.llm import (  # noqa: E402
    DEFAULT_MODEL,
    FakeChatClient,
    GroqChatClient,
)
from decision_mirror.common.llm_retry import (  # noqa: E402
    DEFAULT_POLICY,
    RetryPolicy,
    RetryingChatClient,
    RetryingExtractionClient,
    retry_policy_from_env,
)
from decision_mirror.extraction.llm_client import GroqClient, MockClient  # noqa: E402
from decision_mirror.extraction.pipeline import run_item  # noqa: E402
from decision_mirror.extraction.prompt_loader import load_prompt  # noqa: E402
from decision_mirror.profiling.aggregation import compute_profile  # noqa: E402
from decision_mirror.profiling.self_consistency import compute_t06  # noqa: E402

DEFAULT_REPORT = ROOT / "docs" / "design" / "d5_latency_report.md"
TABLE_START = "<!-- d5:table:start -->"
TABLE_END = "<!-- d5:table:end -->"
EXTRACTION_PROMPT_VERSION = "v2.0"

# Written by this script on purpose: no real person's words are measured.
CONTEXT = (
    "I was offered a role on a smaller team with more ownership of the work, "
    "and staying would keep the people I already know."
)
OPTIONS = ["Accept the offer", "Stay where I am"]
CHAT = [
    {"role": "user", "text": "I have two weeks to answer the offer."},
    {"role": "system", "text": "What would you lose by answering quickly?"},
    {"role": "user", "text": "The chance to ask the new team how decisions get made."},
]

_NEXT_TURN_REPLY = json.dumps(
    {"action": "ask", "question": "What would you want to know before you answer?"}
)
_CONSOLIDATE_REPLY = json.dumps(
    {
        "quotes": [
            "I was offered a role on a smaller team with more ownership of the work",
            "The chance to ask the new team how decisions get made",
        ],
        "options": ["Accept the offer", "Stay where I am"],
    }
)
_NO_EVIDENCE = f"{SENTENCE_NO_DATA} {SENTENCE_NO_SIMILAR}"
_ADVICE_REPLY = json.dumps(
    {
        "pattern": (
            f"{_NO_EVIDENCE} The context describes a person weighing ownership "
            "against familiarity."
        ),
        "tension": "The evidence does not pull in different directions.",
        "ranked_options": [
            {
                "option": "Accept the offer",
                "rank": 1,
                "justification": "The context describes a smaller team with more ownership.",
            },
            {
                "option": "Stay where I am",
                "rank": 2,
                "justification": "The context describes people the person already knows.",
            },
        ],
    }
)


@dataclass
class Sample:
    role: str
    ok: bool
    ms: float
    attempts: int = 1
    error_type: str | None = None


@dataclass
class RoleResult:
    name: str
    samples: list[Sample] = field(default_factory=list)

    @property
    def ok(self) -> list[Sample]:
        return [sample for sample in self.samples if sample.ok]

    @property
    def failed(self) -> list[Sample]:
        return [sample for sample in self.samples if not sample.ok]


def _percentile(values: list[float], fraction: float) -> float:
    """Nearest-rank percentile on a sorted copy; no interpolation guesswork."""
    ordered = sorted(values)
    if not ordered:
        raise ValueError("no values")
    rank = max(1, min(len(ordered), int(round(fraction * len(ordered) + 0.5))))
    return ordered[rank - 1]


def _summary(values: list[float]) -> dict[str, float]:
    if not values:
        return {}
    return {
        "count": len(values),
        "min_ms": round(min(values), 1),
        "p50_ms": round(_percentile(values, 0.50), 1),
        "p95_ms": round(_percentile(values, 0.95), 1),
        "max_ms": round(max(values), 1),
        "mean_ms": round(statistics.fmean(values), 1),
    }


class _FailFirst:
    """Raises one simulated 429, then behaves like the real client.

    Used by --simulate-rate-limit to show that the retry path works against
    the real model and what the recovery costs in seconds.
    """

    def __init__(self, client: Any) -> None:
        self._client = client
        self._failed = False

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._client, name)

    def _maybe_fail(self) -> None:
        if self._failed:
            return
        self._failed = True
        from groq import RateLimitError
        from httpx import Request, Response

        response = Response(
            429,
            headers={"retry-after": "0"},
            request=Request("POST", "https://api.groq.com"),
        )
        raise RateLimitError(
            "simulated rate limit",
            response=response,
            body={"error": {"message": "simulated rate limit"}},
        )

    def complete(self, *args: Any, **kwargs: Any) -> Any:
        self._maybe_fail()
        return self._client.complete(*args, **kwargs)


@dataclass(frozen=True)
class RoleSpec:
    name: str
    kind: str  # "chat" or "extraction"
    call: Callable[[Any], Any]
    dry_reply: str | None = None


def _next_turn(client: Any) -> Any:
    return chat_elicitation.next_turn(
        client, context_paragraph=CONTEXT, options=OPTIONS, chat=CHAT
    )


def _consolidate(client: Any) -> Any:
    return chat_elicitation.consolidate(
        client, context_paragraph=CONTEXT, options=OPTIONS, chat=CHAT
    )


def _advise(client: Any) -> Any:
    settings = Settings()
    return advisor_role.advise(
        client=client,
        context=CONTEXT,
        options=OPTIONS,
        profile=compute_profile([], settings),
        t06=compute_t06([], settings),
        similar=[],
        settings=settings,
    )


def _extract(client: Any) -> Any:
    prompt, _ = load_prompt(EXTRACTION_PROMPT_VERSION)
    return run_item(
        {
            "item_id": "d5-latency-sample",
            "payload": {
                "decision_id": "d5-latency-sample",
                "user_id": "d5-latency-user",
                "source_type": "decision_log",
                "decision_text": (
                    f"Context: {CONTEXT} Options: {'; '.join(OPTIONS)}. "
                    "I chose to accept the offer."
                ),
                "ontology_version": "v1.0",
                "language": "en",
            },
        },
        client,
        prompt,
    )


ROLES = (
    RoleSpec("elicitation.next_turn", "chat", _next_turn, _NEXT_TURN_REPLY),
    RoleSpec("elicitation.consolidate", "chat", _consolidate, _CONSOLIDATE_REPLY),
    RoleSpec("advisor.advise", "chat", _advise, _ADVICE_REPLY),
    RoleSpec("extraction.decision", "extraction", _extract, None),
)


def _make_client(
    spec: RoleSpec,
    *,
    model: str,
    policy: RetryPolicy,
    dry_run: bool,
    simulate_rate_limit: bool,
) -> Any:
    if dry_run:
        inner = (
            MockClient() if spec.kind == "extraction" else FakeChatClient([spec.dry_reply or ""])
        )
    elif spec.kind == "extraction":
        inner = GroqClient(model=model)
    else:
        inner = GroqChatClient(model=model)
    if simulate_rate_limit:
        inner = _FailFirst(inner)
    wrapper = (
        RetryingExtractionClient(inner, policy=policy)
        if spec.kind == "extraction"
        else RetryingChatClient(inner, policy=policy)
    )
    return wrapper


def measure(
    *,
    runs: int,
    model: str,
    policy: RetryPolicy,
    dry_run: bool,
    simulate_rate_limit: bool,
) -> list[RoleResult]:
    results: list[RoleResult] = []
    for spec in ROLES:
        result = RoleResult(spec.name)
        for _ in range(runs):
            client = _make_client(
                spec,
                model=model,
                policy=policy,
                dry_run=dry_run,
                simulate_rate_limit=simulate_rate_limit,
            )
            started = time.perf_counter()
            try:
                spec.call(client)
            except Exception as error:  # a failure is a measurement too
                elapsed = (time.perf_counter() - started) * 1000.0
                result.samples.append(
                    Sample(
                        role=spec.name,
                        ok=False,
                        ms=round(elapsed, 1),
                        attempts=getattr(client, "last_attempts", 1),
                        error_type=type(error).__name__,
                    )
                )
            else:
                elapsed = (time.perf_counter() - started) * 1000.0
                result.samples.append(
                    Sample(
                        role=spec.name,
                        ok=True,
                        ms=round(elapsed, 1),
                        attempts=getattr(client, "last_attempts", 1),
                    )
                )
        results.append(result)
    return results


def _retry_count(result: RoleResult) -> int:
    return sum(max(0, sample.attempts - 1) for sample in result.samples)


def _failure_rows(results: list[RoleResult]) -> list[tuple[str, str, int]]:
    counts: dict[tuple[str, str], int] = {}
    for result in results:
        for sample in result.failed:
            key = (result.name, sample.error_type or "unknown")
            counts[key] = counts.get(key, 0) + 1
    return [(role, error, count) for (role, error), count in sorted(counts.items())]


def render_block(
    results: list[RoleResult],
    *,
    model: str,
    policy: RetryPolicy,
    runs: int,
    dry_run: bool,
    simulate_rate_limit: bool,
    measured_at: str,
    python_version: str,
) -> str:
    status = (
        "DRY RUN: these numbers come from the stub clients, not from the model. "
        "They show that the harness works. Do not cite them."
        if dry_run
        else "Measured against the real model. These are the numbers the report cites."
    )
    lines = [
        f"**Status:** {status}",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Measured at | {measured_at} |",
        f"| Model | `{model}` |",
        f"| Runs per role | {runs} |",
        f"| Python | {python_version} |",
        f"| Retry policy | up to {policy.max_attempts} attempts, "
        f"{policy.base_delay:g}s base delay, {policy.max_delay:g}s ceiling, "
        f"jitter {policy.jitter_ratio:g} |",
        f"| Simulated rate limit | {'yes, one 429 before each call' if simulate_rate_limit else 'no'} |",
        f"| Extraction prompt | `{EXTRACTION_PROMPT_VERSION}` |",
        "",
        "## Timing per role",
        "",
        "Wall-clock time for one call, in milliseconds, including any retry.",
        "",
        "| Role | Calls ok | Failed | min | p50 | p95 | max | mean | Retries |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for result in results:
        summary = _summary([sample.ms for sample in result.ok])
        if summary:
            cells = (
                f"{summary['min_ms']:.1f} | {summary['p50_ms']:.1f} | "
                f"{summary['p95_ms']:.1f} | {summary['max_ms']:.1f} | "
                f"{summary['mean_ms']:.1f}"
            )
        else:
            cells = "n/a | n/a | n/a | n/a | n/a"
        lines.append(
            f"| `{result.name}` | {len(result.ok)} | {len(result.failed)} | "
            f"{cells} | {_retry_count(result)} |"
        )
    failures = _failure_rows(results)
    lines += ["", "## Failures", ""]
    if failures:
        lines += ["| Role | Exception type | Count |", "|---|---|---|"]
        lines += [f"| `{role}` | `{error}` | {count} |" for role, error, count in failures]
        lines += [
            "",
            "A failure means the role gave up after the retries, or its reply was "
            "unusable. The user sees a retryable 503 with `Retry-After` and "
            "nothing is stored, so the same request can be sent again.",
        ]
    else:
        lines.append("None: every call succeeded within the retry budget.")
    lines += [
        "",
        "## How these numbers were produced",
        "",
        "```",
        "python scripts/measure_latency.py" + (f" --runs {runs}" if runs != 5 else ""),
        "```",
        "",
        "- One sample is one full role call: the same code path the API uses, "
        "with the real client and the D5 retry wrapper around it.",
        "- The sample decision text is written by the script. No real person's "
        "words are sent or recorded.",
        "- The report holds durations, attempt counts and exception types only. "
        "Prompts, decision text and model replies are never written to it.",
        "- The Groq SDK retries some failures on its own before D5's wrapper sees "
        "them, so a measured call can be longer than one HTTP round trip.",
        "",
    ]
    return "\n".join(lines)


def render_report(results: list[RoleResult], **kwargs: Any) -> str:
    """A whole report file, for a dry run or a repo that has no report yet."""
    return (
        "# D5: model latency and failure behaviour\n\n"
        + render_block(results, **kwargs)
    )


def splice_report(existing: str, block: str) -> str | None:
    """Put a measured block between the markers, keeping the rest of the file.

    Returns None when the file has no markers, so the caller can write a whole
    report instead of silently dropping the measurement.
    """
    start = existing.find(TABLE_START)
    end = existing.find(TABLE_END)
    if start == -1 or end == -1 or end < start:
        return None
    head = existing[: start + len(TABLE_START)]
    tail = existing[end:]
    return f"{head}\n{block}\n{tail}"


def _display(path: Path) -> str:
    """The path as the person typed it, when it is inside the repo."""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _report_paths(out: Path, dry_run: bool) -> tuple[Path, Path]:
    if not dry_run:
        return out, out.with_suffix(".json")
    stem = out.with_suffix("")
    return (
        stem.parent / f"{stem.name}-dry-run.md",
        stem.parent / f"{stem.name}-dry-run.json",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runs", type=int, default=5, help="calls per role (default 5, at least 1)"
    )
    parser.add_argument(
        "--model",
        default=None,
        help="model identifier (default: GROQ_MODEL or the app's default)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_REPORT,
        help="markdown report path (default docs/design/d5_latency_report.md)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="use stub clients instead of the model; the report is marked as a dry run",
    )
    parser.add_argument(
        "--simulate-rate-limit",
        action="store_true",
        help="raise one simulated 429 before each call to exercise the retry path",
    )
    args = parser.parse_args(argv)

    if args.runs < 1:
        parser.error("--runs must be at least 1")

    load_dotenv()
    model = args.model or os.getenv("GROQ_MODEL") or DEFAULT_MODEL
    policy = retry_policy_from_env()

    if not args.dry_run and not os.getenv("GROQ_API_KEY"):
        print(
            "GROQ_API_KEY was not found in the environment or .env.\n"
            "Add it to .env (see .env.example) and run this again, or use "
            "--dry-run to check the harness without the model.",
            file=sys.stderr,
        )
        return 2

    print(
        f"Measuring {len(ROLES)} roles x {args.runs} run(s) on {model}"
        + (" (dry run)" if args.dry_run else "")
        + (" with a simulated rate limit" if args.simulate_rate_limit else "")
    )
    results = measure(
        runs=args.runs,
        model=model,
        policy=policy,
        dry_run=args.dry_run,
        simulate_rate_limit=args.simulate_rate_limit,
    )
    measured_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    fields = dict(
        model=model,
        policy=policy,
        runs=args.runs,
        dry_run=args.dry_run,
        simulate_rate_limit=args.simulate_rate_limit,
        measured_at=measured_at,
        python_version=platform.python_version(),
    )
    block = render_block(results, **fields)
    markdown_path, json_path = _report_paths(args.out, args.dry_run)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    spliced = None
    if not args.dry_run and args.out.exists():
        # Keep the report's own sections and put the measured block between
        # its markers, so a measured run never throws the document away.
        spliced = splice_report(args.out.read_text(encoding="utf-8"), block)
    if spliced is not None:
        args.out.write_text(spliced, encoding="utf-8")
        written = args.out
    else:
        markdown_path.write_text(render_report(results, **fields), encoding="utf-8")
        written = markdown_path
    payload = {
        "measured": not args.dry_run,
        "measured_at": measured_at,
        "model": model,
        "runs": args.runs,
        "python": platform.python_version(),
        "simulated_rate_limit": args.simulate_rate_limit,
        "retry_policy": {
            "max_attempts": policy.max_attempts,
            "base_delay_seconds": policy.base_delay,
            "max_delay_seconds": policy.max_delay,
            "jitter_ratio": policy.jitter_ratio,
            "max_retry_after_seconds": policy.max_retry_after,
        },
        "roles": {
            result.name: {
                "ok": len(result.ok),
                "failed": len(result.failed),
                "retries": _retry_count(result),
                "timings_ms": [sample.ms for sample in result.ok],
                "summary": _summary([sample.ms for sample in result.ok]),
                "failure_types": sorted(
                    {sample.error_type or "unknown" for sample in result.failed}
                ),
            }
            for result in results
        },
    }
    json_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(block)
    print(f"Wrote {_display(written)} and {_display(json_path)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
