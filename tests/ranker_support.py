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
        citation = ids[(index - 1) % len(ids)]
        entries.append(
            {
                "option": option,
                "rank": index,
                "justification": (
                    "The person's own account of this points the same way "
                    f"[{citation}]."
                ),
            }
        )
    return json.dumps({"ranked_options": entries}, ensure_ascii=False)


def ranking_reply(messages) -> str:
    """A ``FakeChatClient`` reply for the Ranker role."""
    return ranking_json(json.loads(messages[-1]["content"]))
