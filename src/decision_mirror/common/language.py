"""The English-only guard (review D4, Stage 3).

The product is written and evaluated in English only for now, and the roles are
told so in their prompts. A person who writes in another script is told plainly
instead of getting an English reading built on text the model could not follow.

The rule is deliberately simple: a text is English when almost all of its
letters are Latin and it carries no Arabic word. Digits, punctuation, URLs and
emoji are ignored, because they say nothing about the language.
"""
from __future__ import annotations

import re
import unicodedata

# More than this share of non-Latin letters means the text is not English.
MAX_NON_LATIN_SHARE = 0.20
# A word this long in Arabic script is a word, not a stray character.
MIN_ARABIC_WORD = 3

_URL = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)

ENGLISH_ONLY_MESSAGE = (
    "Decision Mirror works in English only for now. Please write this in English."
)


def _script(character: str) -> str | None:
    try:
        return unicodedata.name(character).split(" ", 1)[0]
    except ValueError:  # an unnamed code point
        return None


def looks_english(text: str) -> bool:
    """True when ``text`` is written in English, by the rule above."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    cleaned = _URL.sub(" ", text)
    latin = 0
    other = 0
    word: list[str] = []
    for character in cleaned:
        if character.isalpha():
            script = _script(character)
            if script == "LATIN":
                latin += 1
            else:
                other += 1
            if script == "ARABIC":
                word.append(character)
            elif len(word) >= MIN_ARABIC_WORD:
                return False
            else:
                word.clear()
        else:
            if len(word) >= MIN_ARABIC_WORD:
                return False
            word.clear()
    if len(word) >= MIN_ARABIC_WORD:
        return False
    letters = latin + other
    if letters == 0:
        # Nothing to judge: numbers, punctuation or emoji only.
        return True
    return other / letters <= MAX_NON_LATIN_SHARE


def require_english(text: str) -> None:
    """Raise ``ValueError`` with the product's own wording when not English."""
    if not looks_english(text):
        raise ValueError(ENGLISH_ONLY_MESSAGE)
