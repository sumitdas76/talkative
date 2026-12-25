"""
English words in Devanagari, for the "Hindi letters" style.
data/hindi/english_hindi.json gives the everyday spelling of common words
(built offline by tools/make_english_hindi.py, see NOTICE.txt). A word it
doesn't have stays in English, and so does whatever people write in English
letters inside Hindi: short forms, mixed-case and brand names, numbers, web
and email addresses, file names.
"""

import functools
import json
import re

from . import lexicon

# Plain words only: "report.pdf", "a@b", "4G" and "google.com" don't match.
_WORD = re.compile(r"[A-Za-z]+(?:['-][A-Za-z]+)*")


@functools.cache
def _spellings():
    return json.loads((lexicon.DATA_DIR / "english_hindi.json").read_text(encoding="utf-8"))


@functools.cache
def _brands():
    return frozenset(latin.lower() for section, latin in lexicon.names().values() if section == "brand")


def _one(word):
    """`word` in Devanagari, or None to leave it."""
    if word == "I":
        return _spellings()["i"]
    if not _WORD.fullmatch(word) or any(c.isupper() for c in word[1:]) or word.lower() in _brands():
        return None
    if len(word) == 1 and word != "a":  # a spoken letter
        return None
    table = _spellings()
    found = table.get(word.lower())
    if found:
        return found
    parts = [table.get(p.lower()) for p in word.split("-")]
    return "-".join(parts) if len(parts) > 1 and all(parts) and len(word.split("-")[0]) > 1 else None


def devanagari(text):
    """`text` (a word, or a few joined by rules) with its English words in
    Devanagari."""
    return " ".join(_one(w) or w for w in text.split(" "))
