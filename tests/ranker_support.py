"""Fake Ranker replies that answer from the payload they were sent.

The Ranker may only cite ids it was given, so a recorded reply string cannot be
reused: it has to be built from the payload of the call it answers. Tests that
run the real app path use ``ranking_reply`` as a ``FakeChatClient`` reply.
"""
from __future__ import annotations

import json


def allowed_ids(payload: dict) -> list[str]:
    """Every id the Ranker was sent, in the order it was sent."""
    ids = [item.get("id") for item in payload.get("tendencies") or ()]
    ids += [item.get("id") for item in payload.get("similar_decisions") or ()]
    ids += [item.get("id") for item in payload.get("session_evidence") or ()]
    return [item for item in ids if item]


def ranking_json(payload: dict) -> str:
    """A ranking the validator accepts: every option once, ranks 1..n, cited."""
    ids = allowed_ids(payload)
    if not ids:
        raise AssertionError("the Ranker payload carried no id it could cite")
    options = list(payload.get("options") or ())
    entries = []
    for index, option in enumerate(options, start=1):
        # 4D item 8: each justification names one fit and one strain, each
        # backed by a different id.
        fit = ids[(index - 1) % len(ids)]
        strain = ids[index % len(ids)] if len(ids) > 1 else fit
        entries.append(
            {
                "option": option,
                "rank": index,
                "justification": (
                    f"This option fits what the person said [{fit}], while it "
                    f"costs them in the way the evidence shows [{strain}]."
                ),
            }
        )
    return json.dumps({"ranked_options": entries}, ensure_ascii=False)


def ranking_reply(messages) -> str:
    """A ``FakeChatClient`` reply for the Ranker role."""
    payload = next(
        json.loads(m["content"])
        for m in reversed(messages)
        if m.get("role") == "user" and m["content"].lstrip().startswith("{")
    )
    return ranking_json(payload)
