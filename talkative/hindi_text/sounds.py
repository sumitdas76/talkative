"""
English words written in Devanagari, found by sound. data/hindi/
english_sounds.json lists common English words under their consonants, each
with its vowels (built offline from the CMU Pronouncing Dictionary by
tools/make_english_sounds.py, see NOTICE.txt). A Devanagari word is looked up
by its consonants and accepted only when every vowel fits.

Letters English is never written with (त, ख, घ, छ, झ, ढ, ध, भ, ण and others)
end the search at once, so most Hindi words cost nothing. Common Hindi words
that would still fit are listed in english_sounds_hindi.txt.
"""

import functools
import json
import re
import unicodedata
from pathlib import Path

from .roman import NUKTA, VIRAMA, plain

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "hindi"

# Devanagari consonant -> sound class. English t and d are written ट and ड,
# th is थ and the th of "the" is द.
CONSONANTS = dict(zip("कगचजटडथदनपफबमयरलवशषसहङञ", "kgcjtdTDnpfbmyrlvSSshnn"))
# Vowel signs and letters -> code. "a" after a bare consonant is "@".
_SIGNS = dict(zip("ािीुूेैोौॉॅ", "AiIuueEoOXE"))
_LETTERS = dict(zip("अआइईउऊएऐओऔऑऍ", "aAiIuueEoOXE"))
_ANUSVARA = chr(0x902)

# Devanagari vowel code -> CMU vowel codes it spells: (fits, fits less well).
# CMU codes: 1 AA, 2 AE, 3 unstressed AH, 4 stressed AH, 5 AO, 6 AW, 7 AY,
# 8 EH, 9 ER, e EY, I stressed IH, i unstressed IH, y IY, w OW, q OY,
# u UH, U UW.
_FITS = {
    "@": ("349", "i1"), "a": ("349", "i1"), "A": ("14", "25"), "j": ("Ii3", "y"), "Q": ("uUw", "9"), "X": ("15", ""),
    "i": ("Ii3", "y"), "I": ("yiI", ""), "u": ("uU", ""),
    "e": ("8e3", "i2"), "E": ("28", "e"), "o": ("w5", "1"), "O": ("56w", ""),
}
# Two Devanagari vowels that spell one English one.
_PAIRS = {"Ai": "7", "AI": "7", "ai": "7", "@i": "7", "@I": "7", "Ae": "7", "Au": "6", "Ao": "6", "au": "6",
          "@u": "6", "Xi": "q", "oi": "q", "Xu": "6"}
_WEAK = "3i9"  # English vowels that may go unwritten


def squeeze(skeleton, slots):
    """One form for spellings that differ by habit, used on both sides:
    a doubled consonant is one, and there is no y after sh, ch or j."""
    out, vowels = "", [slots[0]]
    for c, v in zip(skeleton, slots[1:]):
        if out and not vowels[-1] and (c == out[-1] or (c == "y" and out[-1] in "Scj")):
            # "श्योर", "प्योर": the o after that y is the vowel of "sure"
            vowels[-1] = "Q" if c != out[-1] and v in ("o", "O") else v
            continue
        if out and c == "c" and out[-1] in "sS" and not vowels[-1]:  # "question"
            out = out[:-1] + c
            vowels[-1] = v
            continue
        out += c
        vowels.append(v)
    return out, vowels


def heard(word):
    """(consonant classes, vowels before, between and after them) of a
    Devanagari word, or None when it can't be an English word."""
    s = unicodedata.normalize("NFD", word)
    skeleton, slots = "", [""]
    i = 0
    while i < len(s):
        ch = s[i]
        if ch in CONSONANTS:
            nukta = i + 1 < len(s) and s[i + 1] == NUKTA
            if nukta:
                if ch not in "जफ":
                    return None
                i += 1
            skeleton += CONSONANTS[ch]
            nxt = s[i + 1] if i + 1 < len(s) else ""
            if nxt in _SIGNS:
                slots.append(_SIGNS[nxt])
                i += 1
            elif nxt == VIRAMA:
                slots.append("")
                i += 1
            else:
                slots.append("@")
        elif ch in _LETTERS:
            slots[-1] += _LETTERS[ch]
        elif ch == _ANUSVARA and skeleton:
            nxt = s[i + 1] if i + 1 < len(s) else ""
            skeleton += "m" if nxt and nxt in "पबम" else "n"
            slots.append("")
        else:
            return None
        i += 1
    # "ईयर": the y already says the i
    if skeleton[:1] == "y" and slots[0] in ("i", "I"):
        slots[0] = ""
        if slots[1:2] == ["@"]:
            slots[1] = "I"
    # "मिलियन": the i before a y is often not in the English word
    for k in range(1, len(skeleton)):
        if skeleton[k] == "y" and slots[k] == "i":
            slots[k] = "j"
    return squeeze(skeleton, slots)


# For a word that is no known Hindi word: how the voice model bends English
# vowels ("मल्टीपल", "मेन्टेन", "अफिस").
_FITS_LOOSE = {
    "@": ("349", "i1I85"), "a": ("349", "i125"), "A": ("14", "2539"), "j": ("Ii3", "y"), "Q": ("uUw", "9"),
    "X": ("15", ""), "i": ("Ii3", "y1"), "I": ("yiI", "3"), "u": ("uU", "3w"), "e": ("8e3", "i2yI"),
    "E": ("28", "e3"), "o": ("w5", "1Uu"), "O": ("56w", "1"),
}


def _slot_cost(written, said, table=_FITS):
    """How badly the vowels `written` fit the English vowels `said` (None: not
    at all)."""
    if not written:
        if not said:
            return 0
        return len(said) if all(v in _WEAK for v in said) else None
    best = None
    fits, loose = table.get(written[0], ("", ""))
    options = []
    if said and said[0] in fits:
        options.append((0, 1, 1))
    elif said and said[0] in loose:
        options.append((1, 1, 1))
    if said and len(written) > 1 and _PAIRS.get(written[:2]) == said[0]:
        options.append((0, 2, 1))
    if written[0] in "@j":  # the unwritten a is often silent
        options.append((0, 1, 0))
    if said and said[0] in _WEAK:
        options.append((1, 0, 1))
    for cost, w, v in options:
        rest = _slot_cost(written[w:], said[v:], table)
        if rest is not None and (best is None or cost + rest < best):
            best = cost + rest
    return best


def cost(slots, pattern, table=_FITS):
    """`pattern`: the English vowels, slot by slot, split by "."."""
    total = 0
    for i, (written, said) in enumerate(zip(slots, pattern.split("."))):
        if not i and said and not written:  # a word's first vowel is always written
            return None
        c = _slot_cost(written, said, table)
        if c is None:
            return None
        total += c
    return total


@functools.cache
def _table():
    return json.loads((DATA_DIR / "english_sounds.json").read_text(encoding="utf-8"))


@functools.cache
def vocabulary():
    """The common English words of the table, plurals and "-ing" forms too."""
    return frozenset(entry.split(":")[0] for line in _table().values() for entry in line.split())


@functools.cache
def hindi_words():
    text = (DATA_DIR / "english_sounds_hindi.txt").read_text(encoding="utf-8")
    return {plain(w) for line in text.splitlines() if not line.startswith("#") for w in line.split()}


def matches(word, table=None):
    """(cost, rank, English word, number of consonants) of the best match, or
    None. No Hindi list is consulted here."""
    found = heard(word)
    if not found:
        return None
    skeleton, slots = found
    if len(skeleton) < 2:
        return None
    best = None
    for rank, entry in enumerate((table or _table()).get(skeleton, "").split()):
        english, pattern = entry.split(":")
        c = cost(slots, pattern)
        if c is not None and c <= (2 if len(skeleton) > 2 else 1) and (best is None or (c, rank) < best[:2]):
            best = (c, rank, english, len(skeleton))
    return best


@functools.cache
def _hindi():
    text = (DATA_DIR / "hindi_words.txt").read_text(encoding="utf-8")
    return frozenset(line for line in text.splitlines() if not line.startswith("#"))


_ENDINGS = sorted("""ों ें ियाँ ियां ियों ाएँ ाएं ाओं ुओं ूँगा ूंगा ूँगी ूंगी ेंगे ेगा ेगी ोगे ोगी ता ती ते ना ने नी
कर के ा ी े ो ूँ ूं िए िये इए एँ एं ऊँ ऊं या यी ये ए ई ओ""".split(), key=len, reverse=True)


@functools.lru_cache(4096)
def is_hindi(word):
    """True for a known Hindi word, or a form of one ("ख़रीदूँगी")."""
    from .lexicon import loan_key

    if loan_key(word) in _hindi():
        return True
    for end in _ENDINGS:
        stem = word[:-len(end)]
        if word.endswith(end) and len(stem) >= 2 and any(
                loan_key(stem + more) in _hindi() for more in ("", "ा", "ी", "ना", "ता")):
            return True
    return False


# The voice model's habits with English words ("फ्याक्टर", "नेगेटिभ", "मिटिङ").
_HABITS = [(re.compile(a), b) for a, b in (
    ("([क-ह])\u094dया(?=[क-ह])", r"\1ै"), ("ङ\u094d?ग?$", "ंग"), ("ङ\u094d?", "ं"), ("[ञण]", "न"), ("भ", "व"),
    ("छ", "च"), ("ृ", "\u094dरि"), ("\u0901", "\u0902"), ("(?<![जफडढ])\u093c", ""), ("\u094d$", ""))]
_ALSO = [(re.compile(a), b) for a, b in (
    ("सन(?=\u094d?स?$|ल)", "शन"), ("एक\u094dज", "एग\u094dज"), ("एक\u094dज", "एक\u094dस"), ("स(?=िव|िय)", "श"))]


def spellings(word):
    """`word` without the voice model's habits: the usual ways to write it."""
    s = unicodedata.normalize("NFD", word)
    for habit, instead in _HABITS:
        s = habit.sub(instead, s)
    return dict.fromkeys([s] + [a.sub(b, s) for a, b in _ALSO])


@functools.lru_cache(4096)
def nearest(word):
    """Like matches(), for a word that is not Hindi: its vowels may be bent
    further. None when nothing English is near."""
    best = None
    for form in spellings(word):
        found = heard(form)
        if not found or len(found[0]) < 3:
            continue
        skeleton, slots = found
        size = len(skeleton)
        for rank, entry in enumerate(_table().get(skeleton, "").split()):
            english, pattern = entry.split(":")
            c = cost(slots, pattern, _FITS_LOOSE)
            if c is not None and c <= min(size - 2, 3) and (best is None or (c, rank) < best[:2]):
                best = (c, rank, english, size)
    return best
