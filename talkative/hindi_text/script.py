"""
Other Indian scripts written as Devanagari, letter by letter.

SraVaani is one model for many Indian languages and sometimes writes a Hindi
clip in Bengali, Telugu and so on (18 of 528 Lahaja clips). Allowing only
Devanagari tokens while decoding lost words; converting the letters
afterwards keeps them. The Indian scripts' Unicode blocks share one layout,
so most letters map by their position in the block.

Arabic script (Urdu) is left as it is: it does not write short vowels, so a
letter-by-letter conversion would invent words.
"""

import unicodedata

_VIRAMA = chr(0x94D)


def _dev(*cps):
    return "".join(map(chr, cps))


# Letters whose position in the block does not mean the same thing.
_SPECIAL = {
    0x09F0: _dev(0x930),                  # Assamese ra
    0x09F1: _dev(0x935),                  # Assamese wa
    0x09CE: _dev(0x924, 0x94D),           # Bengali khanda ta
    0x0A70: _dev(0x902),                  # Gurmukhi tippi
    0x0B71: _dev(0x935),                  # Oriya wa
    0x0BA9: _dev(0x928),                  # Tamil nnna
    0x0BB1: _dev(0x930),                  # Tamil rra
    0x0BB4: _dev(0x933),                  # Tamil llla
    0x0C31: _dev(0x930),
    0x0D31: _dev(0x930),
    0x0D34: _dev(0x933),
    0x0D7A: _dev(0x923, 0x94D),           # Malayalam chillu letters
    0x0D7B: _dev(0x928, 0x94D),
    0x0D7C: _dev(0x930, 0x94D),
    0x0D7D: _dev(0x932, 0x94D),
    0x0D7E: _dev(0x933, 0x94D),
    0x0D7F: _dev(0x915, 0x94D),
}
# The southern scripts' short e and o, which Hindi does not tell apart.
_SHORT = {0x090E: 0x090F, 0x0912: 0x0913, 0x0946: 0x0947, 0x094A: 0x094B}
_GEMINATE = 0x0A71                        # Gurmukhi addak: double what follows


def _one(cp):
    if cp in _SPECIAL:
        return _SPECIAL[cp]
    new = 0x900 + (cp & 0x7F)
    new = _SHORT.get(new, new)
    return chr(new) if unicodedata.name(chr(new), "") else chr(cp)


def to_devanagari(text):
    """`text` with Bengali to Malayalam script letters written in Devanagari."""
    if not any(0x980 <= ord(c) <= 0xD7F for c in text):
        return text
    out, double = [], False
    for c in unicodedata.normalize("NFC", text):
        cp = ord(c)
        if cp == _GEMINATE:
            double = True
            continue
        new = _one(cp) if 0x980 <= cp <= 0xD7F else c
        if double and new:
            out.append(new + _VIRAMA)
            double = False
        out.append(new)
    # Bengali's "y" is written with a dot; Hindi writes it without.
    return "".join(out).replace(chr(0x92F) + chr(0x93C), chr(0x92F))
