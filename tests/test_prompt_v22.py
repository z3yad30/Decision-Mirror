"""v2.2 widens the T04 rule, and stays an experiment.

On 2026-12-20 the team lead widened T04 (decisiveness speed) so the model can
score it from the person's own description of the time taken, their hesitation
or their haste, instead of requiring an explicit duration or a comparison with
their usual pace. Two runs on the frozen evaluation set then showed no gain and
a worse held-out exact-band, so the application keeps extracting with v2.0 and
v2.2 is kept as a recorded experiment (docs/tasks/task-4-llm-extraction/
08_prompt_v2_2_experiment.md).

These tests hold that shape: v2.2 is registered, hash-verified and flagged
experimental, the application default is still v2.0, v2.0 and v2.1 are
unchanged, and every other trait section is byte-identical to v2.0.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from decision_mirror.app.runtime import DEFAULT_EXTRACTION_PROMPT
from decision_mirror.extraction.prompt_loader import load_prompt

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "prompts" / "extraction"

V20_SHA256 = "6f93b33da4bf2193641bb47156b1ca090a84f86f718e69085513aae4e6d280d7"
V21_SHA256 = "7c66c1eb1f308992bdc77fbe539a87e9cdcadd0ccca5c14662653888139f06e4"

T04_BANDS = (
    "- `[0.0,0.2)` — Highly deliberate",
    "- `[0.2,0.4)` — Deliberate",
    "- `[0.4,0.6)` — Balanced",
    "- `[0.6,0.8)` — Quick",
    "- `[0.8,1.0]` — Highly intuitive/fast",
)


def registry() -> dict:
    return json.loads((PROMPTS / "registry.json").read_text(encoding="utf-8"))


def entry(version: str) -> dict:
    return next(item for item in registry()["prompts"] if item["version"] == version)


def prompt_text(version: str) -> str:
    return (PROMPTS / entry(version)["file"]).read_bytes().decode("utf-8")


def trait_sections(text: str) -> dict[str, str]:
    """Every ``### T0x — Name`` block, keyed by trait id, cut at the next heading."""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines(keepends=True):
        if line.startswith("### "):
            if line.startswith("### T0") and "—" in line:
                current = line.split()[1]
                sections[current] = [line]
            else:
                current = None
            continue
        if line.startswith("## "):
            current = None
            continue
        if current is not None:
            sections[current].append(line)
    return {trait: "".join(lines) for trait, lines in sections.items()}


def t04_section() -> str:
    return trait_sections(prompt_text("v2.2"))["T04"]


def test_v22_is_registered_as_an_experiment_with_a_matching_hash():
    item = entry("v2.2")
    path = PROMPTS / item["file"]

    assert path.is_file()
    assert item["status"] == "frozen"
    assert item.get("experimental") is True
    assert item["parent"] == "v2.0"
    assert item["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_application_default_stays_v20():
    assert DEFAULT_EXTRACTION_PROMPT == "v2.0"

    text, digest = load_prompt(DEFAULT_EXTRACTION_PROMPT)

    assert digest == V20_SHA256
    assert text == prompt_text("v2.0")
    assert entry("v2.2")["version"] != DEFAULT_EXTRACTION_PROMPT
    assert entry("v2.2").get("experimental") is True


def test_v20_is_still_registered_unchanged_as_the_evaluated_prompt():
    item = entry("v2.0")

    assert item["status"] == "frozen"
    assert item["sha256"] == V20_SHA256
    assert hashlib.sha256((PROMPTS / item["file"]).read_bytes()).hexdigest() == V20_SHA256


def test_v21_is_untouched():
    item = entry("v2.1")

    assert item["status"] == "draft"
    assert item["sha256"] == V21_SHA256
    assert hashlib.sha256((PROMPTS / item["file"]).read_bytes()).hexdigest() == V21_SHA256


def test_v22_changes_only_the_t04_section():
    before = trait_sections(prompt_text("v2.0"))
    after = trait_sections(prompt_text("v2.2"))

    assert set(after) == {"T01", "T02", "T03", "T04", "T05", "T06"}
    assert before["T04"] != after["T04"]
    for trait in ("T01", "T02", "T03", "T05", "T06"):
        assert after[trait] == before[trait], f"v2.2 changed {trait}"


def test_v22_keeps_the_t04_bands():
    section = t04_section()

    for band in T04_BANDS:
        assert band in section


def test_v22_t04_accepts_a_described_pace():
    section = t04_section()

    assert "clearly implied" in section
    assert "hesitation or deferral" in section
    assert "immediacy or impulse" in section


def test_v22_t04_keeps_the_three_guards():
    section = t04_section()

    # (a) an external deadline on its own is not evidence of a preferred speed
    assert "external deadline is a situational factor" in section
    # (b) the volume of analysis is not a speed measure
    assert "not a measure of speed by itself" in section
    # (c) with no pace or process information the score stays null
    assert "leave the score null" in section
