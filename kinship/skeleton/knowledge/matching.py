"""Text normalization and knowledge-base phrase matching for deterministic safety screens.

Spec: .kiro/steering/escalation-policy.md, section 2 (red-flag triggers). Matching is
case-insensitive (Unicode casefold) and treats any run of whitespace, including tabs and line
breaks, as one space, so "Chest\\npain" and "chest  pain" match the KB synonym "chest pain".
"""

from __future__ import annotations

import re
import unicodedata

_WHITESPACE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """NFKC, casefold, and collapse every whitespace run to a single space."""
    return _WHITESPACE.sub(" ", unicodedata.normalize("NFKC", text).casefold()).strip()


# A synonym this short (in characters) must also end at a word boundary, so "fit" does not
# match "benefit" or "outfit". Longer synonyms may be followed by letters so inflections such as
# "convulsions" still match.
SHORT_SYNONYM_CHARS = 5


def _is_word_char(char: str) -> bool:
    return char.isalnum() or char == "_"


def _needs_boundary(char: str) -> bool:
    # Scripts written without spaces (for example CJK) have no word boundaries to check.
    return char.isascii() and char.isalnum()


def contains_phrase(text: str, phrase: str) -> bool:
    """True when ``phrase`` occurs in ``text`` as a word or phrase, after normalization.

    The match must start at a word boundary. Short phrases must also end at one.
    """
    haystack = normalize_text(text)
    needle = normalize_text(phrase)
    if not needle:
        return False
    start = haystack.find(needle)
    while start != -1:
        end = start + len(needle)
        left_ok = (
            start == 0 or not _needs_boundary(needle[0]) or not _is_word_char(haystack[start - 1])
        )
        right_ok = (
            len(needle) >= SHORT_SYNONYM_CHARS
            or end == len(haystack)
            or not _needs_boundary(needle[-1])
            or not _is_word_char(haystack[end])
        )
        if left_ok and right_ok:
            return True
        start = haystack.find(needle, start + 1)
    return False
