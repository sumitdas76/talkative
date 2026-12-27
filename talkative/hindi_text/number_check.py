"""
A second opinion on numbers. Hinglish (Maya) mishears them more often than
Mostly Hindi (SraVaani) does: "1976" as "1973", "34" as "24". So when a
Hinglish dictation has a number in it, Mostly Hindi hears the recording too
and its number is typed, but only where both clearly mean the same one: as
many numbers in both, the same place in the sentence, the same unit. Anything
else stays as Hinglish wrote it. Only digits change, never a word.
"""

import difflib
import re

# A whole number and the letters stuck to it ("25th", "15वीं"): never part of
# one, never one with letters before it ("A320", "h1b") or in a chain ("10-20").
_LETTER = r"[^\W\d_\u0964\u0965]|[\u0900-\u0963]"
_NUMBER = re.compile(rf"(?<!{_LETTER.replace('|', ')(?<!')})(?<![\d_])(?<!\d[.,:/-])"
                     rf"(\d++(?:[.,:]\d++)*+)((?:{_LETTER})*+)(?![.,:/-]?[\d_])")
_EDGES = " .,?!:;()\"'₹%" + chr(0x964)
_ORDINAL = {"st", "nd", "rd", "th"}
# A number means something else before one of these.
_SCALES = frozenset("सौ हज़ार हजार लाख करोड़ अरब sau hazaar hazar lakh crore arab hundred thousand million billion".split())  # noqa: SIM905
_ALIKE = 0.6
# Phone, account and UPI numbers: either model may drop a digit.
_LONG = 9


def has_number(text):
    return bool(_NUMBER.search(text or ""))


def _found(text):
    """(match, word before, word after) of every number; "" at an end."""
    out = []
    for m in _NUMBER.finditer(text):
        before, after = text[:m.start()].rstrip(_EDGES).split(), text[m.end():].lstrip(_EDGES).split()
        out.append((m, before[-1].strip(_EDGES).lower() if before else "",
                    after[0].strip(_EDGES).lower() if after else ""))
    return out


def _alike(a, b):
    return a == b or bool(a and b) and difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= _ALIKE


def _kind(text, m, after):
    """What must be the same around two numbers for them to be one number."""
    tail = m[2].lower()
    return (text[:m.start()].endswith("₹"), text[m.end():].startswith("%"),
            re.sub(r"[\d,]", "", m[1]), "th" if tail in _ORDINAL else tail, after if after in _SCALES else "")


def _misheard(a, b):
    """True when b can be a without the mishearing. A number that is only the
    start or the end of the other lost a part ("1500", "500"): which one is
    right can't be told."""
    a, b = a.replace(",", ""), b.replace(",", "")
    if len(a) == len(b):
        return a != b
    return max(len(a), len(b)) < _LONG and not any(
        x.startswith(y) or x.endswith(y) for x, y in ((a, b), (b, a)))


def agree(text, other):
    """`text` with its numbers as `other` has them. Both are finished text
    (hindi_text.convert) in the same style, of the same recording."""
    mine, theirs = _found(text), _found(other)
    if len(mine) != len(theirs):
        return text
    for (m, before, after), (o, o_before, o_after) in reversed(list(zip(mine, theirs))):
        if (_misheard(m[1], o[1]) and _kind(text, m, after) == _kind(other, o, o_after)
                and _alike(before, o_before) and _alike(after, o_after)):
            text = text[:m.start()] + o[0] + text[m.end():]
    return text
