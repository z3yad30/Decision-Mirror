#!/usr/bin/env python3
"""Freeze a role prompt after the F3 human evaluation, with its hash recorded.

F3's done-when is: "Rubric sheets are filled, frozen versions and hashes are
recorded, and no number is reported before it exists." This script does the
second half of that and nothing else. It

* refuses while a role's review sheets still have rows a reviewer has not
  answered, so a prompt cannot be frozen before the review it waits for;
* computes the SHA-256 from the prompt file itself and writes it into the
  registry with the status ``frozen``;
* records the runs the review came from and the date in the registry entry, and
  adds a line to that role's CHANGELOG;
* refuses a prompt that is already frozen, so a frozen hash is never rewritten.

Usage:
    python scripts/freeze_role_prompts.py --check
    python scripts/freeze_role_prompts.py --role advisor
    python scripts/freeze_role_prompts.py --role all --dry-run

``--force`` exists for the case where a sheet cannot be completed and the lead
accepts that; it says so in the registry entry (``"review_complete": false``).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from decision_mirror.advisory.prompt_registry import (  # noqa: E402
    ROLES,
    PromptRegistryError,
    load_prompt,
)

PROMPTS_ROOT = ROOT / "prompts"
RUNS_DIR = ROOT / "evaluation" / "roles" / "runs"
# The items that decide pass, per sample kind: the same map the generator uses
# for its sheet (scripts/generate_role_samples.py, DECIDING_ITEMS), and a test
# keeps the two in step. Items 9 and 10 of the question checklist are recorded
# but do not decide pass, so a reviewer may leave them blank.
DECIDING_ITEMS: dict[str, tuple[str, ...]] = {
    "question": tuple(f"item_{index}" for index in range(1, 9)),
    "consolidation": ("item_C1", "item_C2", "item_C3", "item_C4"),
    "ready": ("item_R1", "item_R2"),
    "advice": tuple(f"item_A{index}" for index in range(1, 7)),
    "description": tuple(f"item_D{index}" for index in range(1, 7)),
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _registry_path(role: str, prompts_root: Path) -> Path:
    return prompts_root / role / "registry.json"


def _read_registry(role: str, prompts_root: Path) -> dict[str, Any]:
    path = _registry_path(role, prompts_root)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise PromptRegistryError(f"missing registry for {role}: {path}") from error


def _write_registry(role: str, prompts_root: Path, registry: dict[str, Any]) -> None:
    path = _registry_path(role, prompts_root)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(registry, ensure_ascii=False, indent=2) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def _select(registry: dict[str, Any], version: str | None) -> dict[str, Any]:
    entries = registry.get("prompts") or []
    if version is not None:
        for entry in entries:
            if entry.get("version") == version:
                return entry
        raise PromptRegistryError(f"no prompt version {version!r} in this registry")
    if len(entries) != 1:
        raise PromptRegistryError(
            "this registry has more than one prompt version; pass --version"
        )
    return entries[0]


def _role_runs(role: str, runs_dir: Path) -> tuple[list[Path], list[Path]]:
    """The role's real runs, and its fake runs, kept apart.

    A ``--fake`` run is an offline smoke test, so its sheet cannot count as the
    review that freezes a prompt: only samples from the real model can.
    """
    if not runs_dir.exists():
        return ([], [])
    real: list[Path] = []
    fake: list[Path] = []
    for run_dir in sorted(path for path in runs_dir.iterdir() if path.is_dir()):
        manifest_path = run_dir / "manifest.json"
        if not manifest_path.exists():
            continue
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("role") != role:
            continue
        (fake if manifest.get("client") == "fake" else real).append(run_dir)
    return (real, fake)


def _open_reviews(run_dir: Path) -> tuple[int, int]:
    """How many review rows exist, and how many still decide nothing.

    A row is open when any item that decides pass for its kind is blank, or the
    review is still marked PENDING.
    """
    path = run_dir / "review_sheet.csv"
    if not path.exists():
        return (0, 0)
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    open_rows = 0
    for row in rows:
        deciding = DECIDING_ITEMS.get((row.get("kind") or "").strip(), ())
        answered = all((row.get(item) or "").strip() for item in deciding)
        status = (row.get("review_status") or "").strip().upper()
        if not deciding or not answered or status in {"", "PENDING"}:
            open_rows += 1
    return (len(rows), open_rows)


def freeze(
    role: str,
    *,
    version: str | None = None,
    dry_run: bool = False,
    force: bool = False,
    prompts_root: Path = PROMPTS_ROOT,
    runs_dir: Path = RUNS_DIR,
) -> str:
    """Freeze one role prompt and return the hash that was recorded."""
    registry = _read_registry(role, prompts_root)
    entry = _select(registry, version)
    if entry.get("status") == "frozen":
        raise PromptRegistryError(
            f"{role} prompt {entry['version']} is already frozen "
            f"({entry['sha256']}); a frozen hash is never rewritten"
        )
    prompt_path = prompts_root / role / entry["file"]
    if not prompt_path.exists():
        raise PromptRegistryError(f"missing prompt file: {prompt_path}")
    sha256 = hashlib.sha256(prompt_path.read_bytes()).hexdigest()

    runs, fake_runs = _role_runs(role, runs_dir)
    total_rows = 0
    open_rows = 0
    for run_dir in runs:
        rows, still_open = _open_reviews(run_dir)
        total_rows += rows
        open_rows += still_open
    if total_rows == 0:
        hint = (
            f" ({len(fake_runs)} fake run(s) do not count: a prompt is frozen on "
            "the real model's samples)"
            if fake_runs
            else ""
        )
        raise PromptRegistryError(
            f"no review sheet from a real run has any row for {role}: generate "
            f"samples with the real model and have them rated before freezing the "
            f"prompt{hint}"
        )
    if open_rows and not force:
        raise PromptRegistryError(
            f"{open_rows} of {total_rows} review rows for {role} are still "
            "unfilled; finish the review or pass --force and say why"
        )

    summary = {
        "status": "frozen",
        "sha256": sha256,
        "frozen_at": _utc_now(),
        "review_runs": [run_dir.name for run_dir in runs],
        "review_rows": total_rows,
        "review_complete": open_rows == 0,
    }
    if dry_run:
        return sha256

    entry.update(summary)
    _write_registry(role, prompts_root, registry)
    changelog = prompts_root / role / "CHANGELOG.md"
    line = (
        f"- **{entry['version']} — frozen:** frozen on {summary['frozen_at']} after "
        f"the F3 review ({total_rows} review rows from "
        f"{len(summary['review_runs'])} run(s)"
        + ("" if summary["review_complete"] else ", forced with rows unfilled")
        + f"). SHA-256 {sha256}.\n"
    )
    with changelog.open("a", encoding="utf-8") as stream:
        stream.write(line)
    # Loading it back proves the registry and the file agree after the write.
    load_prompt(role, entry["version"], prompts_root=prompts_root)
    return sha256


def check(prompts_root: Path = PROMPTS_ROOT) -> int:
    """Report each role's status and whether its file still matches the hash."""
    failures = 0
    for role in ROLES:
        try:
            loaded = load_prompt(role, prompts_root=prompts_root)
        except PromptRegistryError as error:
            print(f"{role}: {error}")
            failures += 1
            continue
        match = "hash matches" if loaded.matches_registry else "HASH MISMATCH"
        print(f"{role}: {loaded.version} {loaded.status} | {match} | {loaded.sha256}")
        failures += 0 if loaded.matches_registry else 1
    return 1 if failures else 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Freeze a role prompt after the F3 review, recording its hash"
    )
    parser.add_argument("--role", choices=(*ROLES, "all"), default="all")
    parser.add_argument("--version")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--force",
        action="store_true",
        help="freeze even with review rows unfilled (recorded in the registry)",
    )
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--prompts-root", default=str(PROMPTS_ROOT), help=argparse.SUPPRESS)
    parser.add_argument("--runs-dir", default=str(RUNS_DIR), help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    prompts_root = Path(args.prompts_root)
    runs_dir = Path(args.runs_dir)
    if args.check:
        return check(prompts_root)
    roles = ROLES if args.role == "all" else (args.role,)
    try:
        for role in roles:
            sha256 = freeze(
                role,
                version=args.version,
                dry_run=args.dry_run,
                force=args.force,
                prompts_root=prompts_root,
                runs_dir=runs_dir,
            )
            verb = "would freeze" if args.dry_run else "froze"
            print(f"{role}: {verb} {args.version or 'the only version'} at {sha256}")
    except (PromptRegistryError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
