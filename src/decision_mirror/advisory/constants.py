"""Shared constants for the conversation roles (Stage 3, item 3).

The reading's opening line is written by the app, and the Elicitation role has
to recognise it to know where a round of questions starts. One constant, used by
everyone who writes or reads it, keeps the two in step.
"""
from __future__ import annotations

# The line the app puts in front of a reading. A round of questions starts
# after it, so the role counts its budget from the last one.
ADVICE_OPENING = "Here's what I'm noticing:"
