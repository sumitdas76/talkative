"""
Short forms: letter names in a row ("जी एस टी", "आई टी") or glued
("ओटीपी"). Only known ones are joined from separate words, so "वो आई थी",
"राम के घर" and "जी हाँ" stay as they are.
"""
# ruff: noqa: SIM905  (word lists read better as one string)

from .roman import plain
from .tokens import merge, phrase_at

_LETTERS = {plain(k): v for k, v in {
    "ए": "A", "बी": "B", "सी": "C", "डी": "D", "ई": "E", "एफ": "F", "जी": "G", "एच": "H", "आई": "I",
    "जे": "J", "के": "K", "एल": "L", "एम": "M", "एन": "N", "ओ": "O", "पी": "P", "क्यू": "Q", "आर": "R",
    "एस": "S", "टी": "T", "यू": "U", "वी": "V", "डब्ल्यू": "W", "डब्लू": "W", "डबल्यू": "W", "एक्स": "X", "वाई": "Y",
    "जेड": "Z"}.items()}
_NAMES = sorted(_LETTERS, key=len, reverse=True)

_KNOWN = set("IT AI HR UI UX ID TV PC AC PM CM GST UPI PDF ATM OTP URL PPT CEO CTO CFO SMS KYC EMI API USB "
             "HTML HTTP CSS SQL XML IFSC SBI IPL BP ICU CV MBA DM QR NEFT RTGS OP CA BHK PG VIP GPS UP PHD "
             "HDFC ICICI MLA MRI ECG SIM PIN MP BA MA IP MCA BCA MBBS BSC BCOM LLB NCR NGO PNB "
             "EPFO ESIC UAN PF AICTE IRCTC PRAN IIT NIT US UK WHO BMW WWE WTO WFH MAH SIP LIC PPF NPS ELSS ITR TDS".split())
_SHOWN = {"PHD": "PhD", "MAH": "mAh"}
# Two letters written as one word.
_GLUED_TWO = {plain(w) for w in "टीवी सीडी आईडी एसी पीसी पीएम सीएम एमपी यूके यूएस आईटी एआई ओटी एचआर पीआर "
                                "डीएम बीपी सीवी पीजी डीजे क्यूआर".split()}
# Joined letters the model wrote as one word that is two short forms.
_WHOLE = {plain("यूपीआईडी"): "UPI ID"}
# Letter names that are also everyday words ("के", "आई", "जी", "ई"): beside
# a short form they don't mean it is part of a longer spelling.
_WORDS = {plain(w) for w in "के आई जी ई".split()}
# Words that spell three letter names by accident.
_NOT_SHORT = {plain(w) for w in "आईएगी आईए".split()}
# Before "आई", these show it was the verb "came".
_VERB_BEFORE = {plain(w) for w in "नहीं तो भी ही याद पसंद नींद लाइट बिजली न ना".split()}
_AUX = {plain(w) for w in "था थी थे है हैं हो गया गई गयी गए गये रहा रही रहे".split()}
_AI = plain("आई")
_DOUBLE_U = (plain("डबल"), plain("यू"))
# "फ्लैट नंबर 304 बी": the letter is part of the address. Letters that are
# also words ("के", "जी", "ओ", "ई") are left out.
_ADDRESS = {plain(w) for w in "फ्लैट रूम हाउस मकान ब्लॉक".split()}
_NUMBER = {plain(w) for w in "नंबर नम्बर नं".split()}
_SUFFIXES = {plain(k): v for k, v in zip("ए बी सी डी एफ एच".split(), "ABCDFH")}


def address_letters(words):
    """Run after the numbers are digits."""
    for i in range(2, len(words)):
        number = words[i - 1].every
        k = i - 2
        if k and words[k].p in _NUMBER:
            k -= 1
        if (words[i].p in _SUFFIXES and number and number.isdigit() and words[k].p in _ADDRESS
                and not words[i].done and not words[i - 1].post
                and not (i + 1 < len(words) and phrase_at(words, i, 2) and _letter(words[i + 1]))):
            words[i].every, words[i].locked = _SUFFIXES[words[i].p], True


def _spelled(p):
    """`p` cut into letter names, or None. "एसी" is ए + सी, not एस + ी."""
    if not p:
        return []
    for name in _NAMES:
        if p.startswith(name):
            rest = _spelled(p[len(name):])
            if rest is not None:
                return [name, *rest]
    return None


def glued(word):
    """The short form a single word spells out, or None."""
    p = plain(word)
    if p in _WHOLE:
        return _WHOLE[p]
    if p in _NOT_SHORT:
        return None
    parts = _spelled(p)
    if parts and (len(parts) >= 3 or p in _GLUED_TWO):
        short = "".join(_LETTERS[x] for x in parts)
        return _SHOWN.get(short, short)


def _letter(word):
    d = word.dev
    if len(d) == 1 and d.isascii() and d.isalpha():
        return d.upper()
    return _LETTERS.get(word.p)


def _run_at(words, i):
    """(number of words, short form) starting at i, or None."""
    n = 1
    while (n < 5 and i + n < len(words) and _letter(words[i + n - 1])
           and phrase_at(words, i + n - 1, 2) and _letter(words[i + n])):
        n += 1
    for size in range(n, 1, -1):
        part = words[i:i + size]
        short = "".join(_letter(w) or "?" for w in part).upper()
        if short in _KNOWN and not all(w.dev.isascii() for w in part) and not _inside(words, i, size):
            return size, _SHOWN.get(short, short)


def _inside(words, i, size):
    """True when the letters are part of a longer spelling we don't know
    ("एम सी ए", "के आई आई टी"): joining only some of them would be wrong."""
    def beside(a, b):
        return 0 <= a and b < len(words) and phrase_at(words, a, 2) and _letter(words[a]) and _letter(words[b])

    # "के" before the letters is normally "of"; as the first word it can't be.
    if i and beside(i - 1, i) and (words[i - 1].p not in _WORDS or (i == 1 and words[0].p == plain("के"))):
        return True
    if i > 1 and beside(i - 2, i - 1) and beside(i - 1, i):
        return True
    end = i + size
    return bool(beside(end - 1, end) and words[end].p not in _WORDS and not _run_at(words, end))


def _double_u(words):
    """"डबल यू" beside other letters is the letter W."""
    i = 0
    while i + 1 < len(words):
        if phrase_at(words, i, 2) == _DOUBLE_U and (
                (i and phrase_at(words, i - 1, 2) and _letter(words[i - 1]))
                or (phrase_at(words, i + 1, 2) and _letter(words[i + 2]))):
            merge(words, i, 2, plain("डब्ल्यू"))
        i += 1


def join_short_forms(words):
    _double_u(words)
    i = 0
    while i < len(words):
        found = _run_at(words, i)
        if found:
            size, short = found
            if words[i].p == _AI:
                before = words[i - 1].p if i else ""
                after = words[i + size].p if i + size < len(words) else ""
                # "नहीं आई टी वी बंद": came, then TV.
                verb = before in _VERB_BEFORE or (size == 2 and after in _AUX) or (
                    i + 1 < len(words) and _run_at(words, i + 1))
                if verb:
                    i += 1
                    continue
            merge(words, i, size).every = short
        elif not words[i].done:
            short = glued(words[i].dev)
            if short:
                words[i].every = short
        i += 1
