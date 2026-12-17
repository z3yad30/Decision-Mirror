"""Shared pieces for the Omar end-to-end scenario tests (F1).

The labeled history is the synthetic user SYN_OMAR from Task 5 (nine decisions,
all ids start with SYN_). The scenario keeps the first eight as stored history
and runs the ninth through the live flow, so the T06 checkpoints of
omar_reference_scenario.md can be checked after the real approval path.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from decision_mirror.common.models import (
    ExtractionResult,
    ExtractionTrait,
    ExtractionValidation,
    SituationalFactor,
    TRAIT_NAMES,
    TraitId,
)
from decision_mirror.common.synthetic import build_synthetic_users
from decision_mirror.extraction.llm_client import Completion
from decision_mirror.quiz.content import load_quiz

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
PASSWORD = "correct-horse-battery"

LIVE_CONTEXT = (
    "I am deciding whether to return to one project outline after comparing "
    "notes from earlier attempts, or to start a new outline."
)
LIVE_OPTIONS = [
    "Return to the outline",
    "Start a new outline",
    "Gather more notes first",
]
LIVE_MESSAGES = [
    "I compared my notes from earlier attempts and the old outline still holds up.",
    "I would rather finish one outline than start over.",
]
LODGE_CONTEXT = (
    "I am deciding whether to book the lodge after reviewing the cancellation "
    "options or to delay until the fee is confirmed."
)

# Task 5 checkpoints (omar_reference_scenario.md): T06 value, usable count, shift.
CHECKPOINT_4 = {
    "T01": (0.90, 4, False),
    "T02": (0.84, 4, False),
    "T03": (0.78, 4, False),
    "T04": (0.96, 4, False),
    "T05": (0.89, 4, False),
}
CHECKPOINT_9 = {
    "T01": (0.74, 8, False),
    "T02": (0.74, 8, True),
    "T03": (0.70, 7, True),
    "T04": (0.83, 8, True),
    "T05": (0.85, 8, False),
}


def omar():
    return next(u for u in build_synthetic_users(seed=42) if u["user_id"] == "SYN_OMAR")


def quiz_answers():
    return {q["question_id"]: q["options"][0]["option_id"] for q in load_quiz()}


def persist_decisions(store, user_id, decisions):
    """Store synthetic decisions as approved history of this user."""
    for decision in decisions:
        decision_id = decision["id"]
        store.create_session(
            user_id=user_id,
            decision_id=decision_id,
            session_id=f"session-{decision_id}",
            decision_text=decision["description"],
            decision_date=decision["date"],
            approval_date=decision["date"],
            status=decision["status"],
            advisor_top_choice=None,
            retry_flag=False,
            synthetic=decision["synthetic"],
        )
        situation = (
            SituationalFactor.model_validate(decision["situational_factor"])
            if decision["situational_factor"] is not None
            else None
        )
        traits = [
            ExtractionTrait(
                trait_id=trait_id,
                trait_name=TRAIT_NAMES[TraitId(trait_id)],
                score=decision["traits"][trait_id]["score"],
                confidence=decision["traits"][trait_id]["confidence"],
                evidence=[]
                if decision["traits"][trait_id]["score"] is None
                else ["Synthetic."],
                situational_factor=situation,
                context_notes=decision["traits"][trait_id].get(
                    "null_reason", "Synthetic."
                ),
            )
            for trait_id in ("T01", "T02", "T03", "T04", "T05")
        ]
        traits.append(
            ExtractionTrait(
                trait_id=TraitId.T06,
                trait_name=TRAIT_NAMES[TraitId.T06],
                score=None,
                confidence=0.0,
                evidence=[],
                situational_factor=None,
                context_notes="Computed from history.",
            )
        )
        store.save_extraction_result(
            user_id,
            decision_id,
            ExtractionResult(
                decision_id=decision_id,
                extraction_status="success",
                traits=traits,
                model_version="synthetic-test",
                prompt_version="synthetic-test",
                prompt_sha256="a" * 64,
                error=None,
                validation=ExtractionValidation(
                    schema_valid=True, semantic_valid=True, warnings=[]
                ),
            ),
        )


class ScriptedExtraction:
    """Fake extraction client that answers with SYN_OMAR_09's recorded scores."""

    def __init__(self):
        self.captured_requests = []
        self._traits = omar()["decisions"][8]["traits"]

    def complete(self, prompt, request):
        del prompt
        self.captured_requests.append(request)
        traits = []
        for trait_id in ("T01", "T02", "T03", "T04", "T05", "T06"):
            recorded = self._traits.get(trait_id, {"score": None, "confidence": 0.0})
            scored = trait_id != "T06" and recorded["score"] is not None
            traits.append(
                {
                    "trait_id": trait_id,
                    "trait_name": TRAIT_NAMES[TraitId(trait_id)],
                    "score": recorded["score"] if scored else None,
                    "confidence": recorded["confidence"] if scored else 0.0,
                    "evidence": [request["decision_text"]] if scored else [],
                    "situational_factor": None,
                    "context_notes": (
                        "The decision text supports this score."
                        if scored
                        else "Insufficient evidence in this item."
                    ),
                }
            )
        return Completion(
            content=json.dumps(
                {
                    "decision_id": request["decision_id"],
                    "extraction_status": "success",
                    "traits": traits,
                },
                ensure_ascii=False,
            ),
            finish_reason="stop",
            usage={"total_tokens": 0},
        )


def advice_reply(messages):
    """A valid reading built from the payload the role sent.

    It follows the rules the validator enforces: no sentence repeats the person
    without adding anything, every sentence about them rests on a computed part
    or a quote, the option they raised is named, and it ends on the open question.
    """
    payload = json.loads(messages[1]["content"])
    reading = payload.get("reading_inputs") or {}
    raised = reading.get("raised_option")
    condition = reading.get("open_condition")
    pattern = (
        "The trade this decision turns on has not been named yet.\n\n"
        "Naming it is what would move this forward."
    )
    tension = "The choice sits between the familiar and the stretch."
    if raised and condition:
        pattern = (
            f"Choosing {raised} makes that condition unnecessary.\n\n"
            "What it leaves open is the part that decides it."
        )
        tension = f"Whether {raised} is still the thing you want stays open."
    elif raised:
        pattern = (
            f"Choosing {raised} changes the shape of this decision.\n\n"
            "What it leaves open is the part that decides it."
        )
        tension = f"Whether {raised} is still the thing you want stays open."
    elif condition:
        pattern = (
            "The condition you attached is what holds this decision.\n\n"
            "Nothing in the material settles it yet."
        )
        tension = "Whether that condition can be met is what stays open."
    return json.dumps({"pattern": pattern, "tension": tension})


def chat_replies():
    """Replies for one live decision: questions, advice, ranking, consolidation."""
    from tests.ranker_support import ranking_reply

    return [
        json.dumps({"action": "ask", "question": "What matters most to you about this outline?"}),
        # Elicitation v0.5 refuses the closing line while a listed option has
        # no earlier question, so the script asks about each one first.
        json.dumps(
            {
                "action": "ask",
                "question": "What draws you to returning to the outline?",
            }
        ),
        json.dumps(
            {
                "action": "ask",
                "question": "What would starting a new outline give you?",
            }
        ),
        json.dumps(
            {
                "action": "ask",
                "question": "What would gathering more notes first change?",
            }
        ),
        json.dumps({"action": "ready", "reply": "That is enough for me. Give me a moment and I will put it together."}),
        advice_reply,
        ranking_reply,
        json.dumps({"quotes": list(LIVE_MESSAGES), "options": list(LIVE_OPTIONS)}),
    ]
