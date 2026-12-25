"""
Names to bias speech recognition towards: the personal dictionary's typed
forms, then capitalised words on screen near the cursor. The Best voice
model (Parakeet, parakeet.py) takes them as hotwords; it has no prompt.
Moved here from sarvam_direct.py when the own Sarvam key was removed
(2026-12-06); names went from 73% to 100% right with these on Sarvam
(tools/sarvam_study).
"""

import functools
import re

from . import wordlist

MAX_TERMS = 50

# A capitalised word on screen is likely a name worth biasing towards.
_SCREEN_WORD = re.compile(r"\b[A-Z][A-Za-z0-9'-]{2,}")
_SCREEN_TERMS = 20

_STARTERS = {
    "the", "this", "that", "these", "those", "there", "then", "and", "but", "for",
    "you", "your", "she", "they", "our", "its", "his", "her", "what", "when",
    "where", "why", "how", "who", "which", "can", "could", "would", "should",
    "will", "please", "thanks", "thank", "yes", "not", "also", "just", "here",
    "hello", "dear", "regards", "today", "tomorrow", "yesterday", "okay",
}


# Not in the word list, but no names either.
_SOUNDS = {
    "yeah", "yep", "nope", "ok", "hmm", "mm-hmm", "mhm", "uh-huh", "gonna", "wanna", "hey", "wow", "bye",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
}


_words = functools.lru_cache(maxsize=1)(wordlist.load)


def _ordinary(word):
    """A capital alone doesn't make a name: "Yeah." on screen made the model
    hear "Yeah" in "Hello", "No" and "Send it" (user report 2026-12-25)."""
    w = word.lower()
    known = _words()
    return (w in _STARTERS or w in _SOUNDS or w in known or w.split("'")[0] in known
            or (w.endswith("ly") and w[:-2] in known) or (w.endswith("s") and w[:-1] in known))


def clean(terms):
    """Up to MAX_TERMS distinct, non-empty, single-line terms, in the
    order given (personal dictionary first, then screen words)."""
    out, seen = [], set()
    for t in terms or ():
        t = " ".join(str(t).split())[:100]
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
            if len(out) == MAX_TERMS:
                break
    return out


def terms(dictionary_terms, screen_text=""):
    """Personal dictionary typed forms first, then up to _SCREEN_TERMS
    capitalised words from the screen, nearest the cursor first (the
    screen text ends at the cursor). Ordinary words are dropped."""
    words = _SCREEN_WORD.findall(screen_text or "")
    screen = [w for w in reversed(words) if not _ordinary(w)][:_SCREEN_TERMS]
    return clean(list(dictionary_terms or ()) + screen)
