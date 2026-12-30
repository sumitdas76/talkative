"""
Text rules for Hindi dictation.

convert(text, style) takes what a Hindi voice model wrote (Devanagari) and
returns it as "devanagari", "roman" (Hindi in English letters) or "mixed"
(Hindi in Devanagari, English words in English). Pure and local. With
keep_words, no filler, stumble or misheard word is taken out (files). The
governing rule is that a wrong change is worse than none: anything ambiguous
stays as spoken.
"""
# ruff: noqa: SIM905  (word lists read better as one string)

import re
import unicodedata

from . import (
    breaks,
    english,
    forms,
    letters,
    lexicon,
    numbers,
    numbers_en,
    punctuate,
    roman,
    tokens,
)
from .roman import plain
from .script import to_devanagari

STYLES = ("devanagari", "roman", "mixed")

_DEVANAGARI = re.compile("[" + chr(0x900) + "-" + chr(0x97F) + "]")
_DANDA = chr(0x964)
_END = ".?!…" + _DANDA + chr(0x965)
_FILLERS = {plain(w) for w in "उम्म अम्म अं अँ उह हम्म उम्".split()}
# A pronoun said twice is a stumble. Words whose repeat can mean something
# ("कौन कौन", "क्या क्या", "धीरे धीरे") are not listed.
_STUMBLES = {plain(w) for w in "मैं मुझे मेरा मेरी मेरे वो वह ये इस आप तुम हम हमें अगर".split()}
_SMALL_SHORT = {"otp", "upi", "pin", "gst", "atm", "emi", "sms", "kyc"}
# Maya writes its full stop as a lone "l".
# and "reschedule" as "re.schedule" or "re schedule".
_SPLIT_RE = re.compile(r"\b([Rr]e)(?:\.(?=[a-z]{5})| (?=(?:schedul|submit|start|send|open|design|write|check)))")
# Maya writes "I" and "you" in Devanagari inside English. "आई" is also
# "came", so only the English word beside them decides.
_I_VERBS = "think|mean|am|have|had|will|would|can|could|want|was|need|know|don't|didn't|can't|should|did|do|guess|hope|feel|like|just"
_EN_I = re.compile(rf"(?<!\S)आई(?= (?:{_I_VERBS})\b)", re.IGNORECASE)
_EN_YOU = re.compile(
    r"(?i:(?<=\bdo )|(?<=\bcan )|(?<=\bare )|(?<=\bdid )|(?<=\bwill )|(?<=\bthank )|(?<=\bcould )|(?<=\bwould ))यू(?!\S)"
    rf"|(?<!\S)यू(?= (?:are|{_I_VERBS})\b)")
_CAPITAL_DAYS = frozenset("""monday tuesday wednesday thursday friday saturday sunday january february april
june july august september october november december
india london vegas nestle indian chinese american japanese english hindi nifty sensex british french spanish italian swedish african australian
indians american islam christian bible olympic olympics android wikipedia twitter skype tesla honda toyota yamaha nissan boeing ford
mercedes pepsi nokia samsung bitcoin linux photoshop instagram facebook google paytm flipkart amazon microsoft
paris washington london dubai bangkok myanmar ireland iceland finland norway denmark poland switzerland mexico texas
florida boston california houston toronto sydney melbourne kenya uganda rwanda sudan lebanon zimbabwe cuba cyprus malta
ukraine madrid hiroshima osaka kyoto moscow manchester cambridge oxford harvard wimbledon hollywood hitler trump clinton
stalin lenin shakespeare einstein newton darwin churchill obama""".split())
# Maya writes these small.
_CAPITAL_FORMS = {"usa": "USA", "uk": "UK", "uae": "UAE", "india": "India", "covid": "Covid",
                  **{w: w.upper() for w in "emi sip gst upi otp lic ppf nps itr tds kyc atm eps roi ipo etf gdp".split()}}
_TENS = {lexicon.loan_key(w): 10 * n for n, names in enumerate((
    "ट्वेंटी twenty", "थर्टी thirty", "फोर्टी फॉर्टी forty", "फिफ्टी फ़िफ़्टी fifty", "सिक्सटी sixty",
    "सेवंटी सेवेंटी seventy", "एटी एट्टी eighty", "नाइंटी नाइन्टी ninety"), 2) for w in names.split()}
_EN_KNOW = re.compile(r"(?i:(?<=\bdon't )|(?<=\bdidn't )|(?<=\byou )|(?<=\bdoesn't ))नो(?!\S)")
_STRAY_L = re.compile(r"(?<=\S)\s+l\s*$")


def _tidy(words):
    kept = [w for w in words if w.p not in _FILLERS]
    if kept:
        words[:] = kept
    i = 1
    while i < len(words):
        a, b = words[i - 1], words[i]
        if a.p == b.p and a.p in numbers.MONTHS and tokens.joined(a, b):
            a.post = b.post
            del words[i]
            continue
        if (a.p == b.p and a.p in _STUMBLES and tokens.joined(a, b)
                and not (i > 1 and words[i - 2].p == a.p)
                and not (i > 2 and words[i - 3].p == plain("तू"))):
            a.post = b.post
            del words[i]
            continue
        i += 1


def _days(words):
    for w in words:
        if w.dev in _CAPITAL_DAYS:
            w.dev = w.dev.capitalize()
        w.dev = _CAPITAL_FORMS.get(w.dev, w.dev)


def _forty_five(words):
    """"फोर्टी 5": Maya's half-written 45."""
    i = 0
    while i + 1 < len(words):
        tens = _TENS.get(lexicon.loan_key(words[i].dev)) or _TENS.get(words[i].dev.lower())
        one = words[i + 1].dev
        if tens and len(one) == 1 and one in "123456789" and tokens.joined(words[i], words[i + 1]):
            tokens.merge(words, i, 2, str(tens + int(one)))
        i += 1


def _day_month(words):
    """"पंद्रह व जनवरी": a lone व heard between a day and its month."""
    months = {key[0] for key, (section, _) in lexicon.names().items() if section == "month" and len(key) == 1}
    for i in range(len(words) - 2, 0, -1):
        day = words[i - 1].every or words[i - 1].dev
        if (words[i].p == plain("व") and words[i + 1].p in months and day.isascii() and day.isdigit()
                and 1 <= int(day) <= 31 and tokens.joined(words[i - 1], words[i])
                and tokens.joined(words[i], words[i + 1])):
            del words[i]


def _leftovers(words):
    """Maya's "one 2 का 4", and a lone Latin "to" inside Hindi."""
    for i, w in enumerate(words):
        if i + 3 < len(words) and w.dev.lower() in ("one", "वन") and words[i + 1].dev in ("2", "टू") \
                and words[i + 2].p == plain("का") and words[i + 3].dev in ("4", plain("फ़ोर"), "फ़ोर"):
            for word, text in ((w, "one"), (words[i + 1], "two"), (words[i + 3], "four")):
                word.latin, word.locked = text, True
        if w.dev == "to" and 0 < i < len(words) - 1 and _DEVANAGARI.search(words[i - 1].dev) \
                and _DEVANAGARI.search(words[i + 1].dev):
            w.dev = "तो"


def _sentences(words):
    start = 0
    for i, w in enumerate(words):
        if any(c in _END for c in w.post) or i == len(words) - 1:
            yield words[start:i + 1]
            start = i + 1


def _written(w, style):
    if style == "devanagari":
        return letters.devanagari(w.dev if w.every is None else w.every)
    if w.every is not None:
        return w.every
    if w.latin is not None:
        return w.latin.capitalize() if w.latin in _CAPITAL_DAYS else w.latin
    if style == "mixed":
        return w.dev
    return w.roman if w.roman is not None else roman.text(w.dev)


def _capital(text):
    # "e-rickshaw", and a short form the model itself wrote small ("otp")
    # "iPhone", "mAh", "eBay" keep their own capitals
    if text[:1].islower() and any(c.isupper() for c in text[1:]):
        return text
    if text.lower() in _SMALL_SHORT:
        return text.upper()
    if text[:1].islower() and not text.startswith("e-") and text.split("-")[0].isascii():
        return text[0].upper() + text[1:]
    return text


def _english_only(text, style):
    """A dictation with no Hindi in it: its spoken numbers, the first
    capital and the end mark."""
    words = tokens.split(text)
    if not words:
        return text
    _days(words)
    numbers_en.format_english(words)
    numbers.model_percents(words)
    out = []
    for sentence in _sentences(words):
        shown = [w.dev if w.every is None else w.every for w in sentence]
        if len(words) > 1:  # one word may be a search term
            shown[0] = _capital(shown[0])
        line = " ".join(w.pre + s + w.post for w, s in zip(sentence, shown))
        if len(sentence) > 1 and sentence[0].p.lower() in _ASKING \
                and sentence[-1].post[-1:] not in tuple(_END + ",;:"):
            line += "?"
            out.append(line)
        else:
            out.append(_end_mark(line, sentence, style))
    return " ".join(out)


def convert(text, style="devanagari", keep_words=False):
    if style not in STYLES:
        raise ValueError(f"unknown style: {style}")
    if not text:
        return text
    if "\n" in text:
        return "\n".join(convert(line, style, keep_words) for line in text.split("\n"))
    pauses = frozenset()
    if isinstance(text, breaks.Paused):
        pauses = breaks.keys(unicodedata.normalize("NFC", text), text.pauses)
    text = _SPLIT_RE.sub(r"\1", to_devanagari(unicodedata.normalize("NFC", text)).strip())
    text = text.replace(chr(0x93E) + chr(0x945), chr(0x949))  # "ॉ" typed as two signs
    text = _EN_KNOW.sub("know", _EN_YOU.sub("you", _EN_I.sub("I", text)))
    if not _DEVANAGARI.search(text):
        return _english_only(text, style)
    words = tokens.split(_STRAY_L.sub("", text))
    if not words:
        return text

    if not keep_words:
        _tidy(words)
    _days(words)
    _leftovers(words)
    _forty_five(words)
    english.fixed_phrases(words)
    forms.join_short_forms(words)
    numbers_en.format_english(words)
    numbers.format_numbers(words)
    if not keep_words:
        _day_month(words)
    forms.address_letters(words)
    english.names(words)
    english.phrases(words)
    english.two_readings(words)
    english.compounds(words)
    english.loans(words)
    english.by_sound(words)
    punctuate.commas(words)
    breaks.apply(words, punctuate.is_question, pauses)

    out = []
    for sentence in _sentences(words):
        shown = [_written(w, style) for w in sentence]
        if style == "roman" or (style == "mixed" and shown[0][:1].isascii()):
            shown[0] = _capital(shown[0])
        parts = [w.pre + s + w.post for w, s in zip(sentence, shown)]
        line = " ".join(parts)
        if style == "roman":
            line = line.replace(_DANDA, ".").replace(chr(0x965), ".")
        out.append(_end_mark(line, sentence, style))
    return " ".join(out)


def _end_mark(line, sentence, style):
    last = sentence[-1]
    if last.post and last.post[-1] in _END + ",;:\"')]}”’":
        return line
    # one word is often a search term or a form field
    if len(sentence) < 2:
        return line
    ps = [w.p for w in sentence]
    if punctuate.exclaims(ps) or punctuate.unfinished(ps):
        return line
    if punctuate.is_question(ps) or sentence[0].latin in _ASKING:
        return line + "?"
    if style == "roman" or not _DEVANAGARI.search(line) or _english_sentence(line):
        return line + "."
    return line + _DANDA


def _english_sentence(line):
    """An English sentence with a Hindi word or two in it."""
    shown = line.split()
    hindi = sum(bool(_DEVANAGARI.search(w)) for w in shown)
    return len(shown) >= 5 and hindi * 5 <= len(shown) and not _DEVANAGARI.search(shown[-1])


# The first word of an English question ("Can you send me the report?").
_ASKING = ("can", "are", "do", "did", "could", "would", "will", "what", "how", "when", "where", "why", "who", "may")
