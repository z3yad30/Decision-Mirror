"""CLI wrapper to generate data/processed/synthetic_users_v1.json and its SHA-256."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from decision_mirror.common.synthetic import (  # noqa: E402
    SYNTHETIC_LABEL,
    build_synthetic_users,
    refuse_unlabelled,
)

DEFAULT_OUTPUT = ROOT / "data" / "processed" / "synthetic_users_v1.json"


def generate_file(seed: int, output_path: Path = DEFAULT_OUTPUT) -> str:
    """Generate the synthetic users JSON file and its companion .sha256 file."""
    users = build_synthetic_users(seed=seed)
    refuse_unlabelled(users)

    payload = {
        "version": "v1",
        "seed": seed,
        "synthetic": True,
        "synthetic_label": SYNTHETIC_LABEL,
        "users": users,
    }
    refuse_unlabelled(payload)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    output_path.write_text(serialized, encoding="utf-8")

    digest = hashlib.sha256(output_path.read_bytes()).hexdigest()
    sha_path = output_path.with_suffix(output_path.suffix + ".sha256")
    sha_path.write_text(f"{digest}  {output_path.name}\n", encoding="utf-8")
    return digest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate deterministic synthetic users for Decision Mirror."
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Deterministic random seed (default: 42).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Output JSON path (default: data/processed/synthetic_users_v1.json).",
    )
    args = parser.parse_args(argv)

    digest = generate_file(seed=args.seed, output_path=args.output)
    print(f"Wrote {args.output}")
    print(f"SHA-256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())