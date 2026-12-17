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

# Arabizi (Franco-Arabic) writes Arabic sounds with Latin letters and digits:
# 2 for the glottal stop, 3 for ain, 5 for kha, 7 for ha, 8 for ghain, 9 for
# qaf. "3aref", "a7san", "2ool", "m3ayya". Two such words in one text is not
# English, whatever the letters look like.
_ARABIZI_DIGITS = "235789"
_WORD = re.compile(r"[0-9A-Za-z]+")
# Ordinals, units and short acronyms that mix digits with a letter or two.
_NOT_ARABIZI = (
    re.compile(r"^\d+(?:st|nd|rd|th)$", re.IGNORECASE),
    re.compile(r"^\d+[a-z]{1,2}$", re.IGNORECASE),
    re.compile(r"^[a-z]\d{1,2}[a-z]$", re.IGNORECASE),  # b2b, b2c
    re.compile(r"^0x[0-9a-f]+$", re.IGNORECASE),
    re.compile(r"^[0-9a-f]{6,}$", re.IGNORECASE),
)
# This many Arabizi words in one text and it is not English.
MIN_ARABIZI_WORDS = 2

ENGLISH_ONLY_MESSAGE = (
    "Decision Mirror works in English only for now. Please write this in English."
)


def _script(character: str) -> str | None:
    try:
        return unicodedata.name(character).split(" ", 1)[0]
    except ValueError:  # an unnamed code point
        return None


def arabizi_words(text: str) -> list[str]:
    """The words that look like Arabizi, in order, ignoring units and ids."""
    found: list[str] = []
    for word in _WORD.findall(_URL.sub(" ", text)):
        has_letter = any(character.isalpha() for character in word)
        if not has_letter:
            continue
        if not any(digit in word for digit in _ARABIZI_DIGITS):
            continue
        if any(pattern.match(word) for pattern in _NOT_ARABIZI):
            continue
        found.append(word)
    return found


def looks_english(text: str) -> bool:
    """True when ``text`` is written in English, by the rule above."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if len(arabizi_words(text)) >= MIN_ARABIZI_WORDS:
        return False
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
