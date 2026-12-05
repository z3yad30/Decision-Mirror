#!/usr/bin/env python3
"""Export the FastAPI contract to docs/design/openapi.json."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "design" / "openapi.json"
sys.path.insert(0, str(ROOT / "src"))


def render_openapi() -> str:
    from decision_mirror.app.api import app

    return json.dumps(
        app.openapi(),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail if the checked-in export differs from a fresh serialization",
    )
    args = parser.parse_args()
    rendered = render_openapi()

    if args.check:
        if not OUTPUT.is_file() or OUTPUT.read_text(encoding="utf-8") != rendered:
            print(f"OpenAPI export is out of date: {OUTPUT}")
            return 1
        print("OpenAPI export is current.")
        return 0

    OUTPUT.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"Wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
