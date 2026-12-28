"""
Numbers as a careful writer would type them: digits or words, by context.

Whisper writes numbers inconsistently ("twenty five people", "2 kids",
"three thirty"), and the grammar pass is told to leave numbers exactly as
heard (its digit guard rejects any rewrite that changes them -- see
grammar_engine._digits_ok). This stage runs after grammar and decides the
written form with fixed rules, so Cloud and Local agree and nothing can
invent a number: every rewrite here is the same value, re-spelled.

The style (user request 2026-10-11, "intelligently understand when to
write in digits and when in words"), close to common English usage:
- digits: 10 and above, times ("at three thirty" -> "at 3:30", "five pm"),
  percentages ("25%"), money ("₹500", "$50", "₹5 lakh"), measurements
  ("5 GB"), dates ("October 5", "the 21st"), decimals ("3.5"), years
  ("twenty twenty six" after a month or "in"), spoken digit strings
  (phone numbers, OTPs: four or more single digits);
- words: one to nine as plain counts ("two kids", not "2 kids"), any
  number opening a sentence, and idioms ("one of", "a hundred times").

Pure, local, rule-based. Ambiguous cases are left as they were spoken.
"""

import re

_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}
_SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100000, "lakhs": 100000,
           "crore": 10000000, "crores": 10000000, "million": 10 ** 6,
           "billion": 10 ** 9}
# Kept as words after the digits ("₹5 lakh"), the way they're written in India.
_WORD_SCALES = {"lakh", "lakhs", "crore", "crores", "million", "billion"}
_ORDINALS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
    "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14,
    "fifteenth": 15, "sixteenth": 16, "seventeenth": 17,
    "eighteenth": 18, "nineteenth": 19, "twentieth": 20, "thirtieth": 30,
    "fortieth": 40, "fiftieth": 50, "sixtieth": 60, "seventieth": 70,
    "eightieth": 80, "ninetieth": 90, "hundredth": 100,
}
_DIGIT_WORDS = {"zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3",
                "four": "4", "five": "5", "six": "6", "seven": "7",
                "eight": "8", "nine": "9", "double": None, "triple": None}

_MONTHS = {"January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"}
_PERCENT = {"percent", "per cent"}
_CURRENCY = {"rupees": "₹", "rupee": "₹", "rs": "₹", "dollars": "$",
             "dollar": "$", "euros": "€", "euro": "€", "pounds": "£"}
_UNIT_WORDS = {
    "gb", "mb", "kb", "tb", "gbps", "mbps", "kbps", "ghz", "mhz", "kg", "kgs",
    "km", "kms", "cm", "mm", "ml", "mg", "kilograms", "kilogram", "kilometers",
    "kilometres", "kilometer", "kilometre", "grams", "gram", "meters",
    "metres", "liters", "litres", "degrees", "celsius", "fahrenheit", "x",
    "inch", "inches", "feet", "pixels", "px", "rpm", "kmph", "mph",
}
# Words before a small number that make it a label or a time, not a count:
# "step 3", "version 2", "at 5", "room 4" keep their digits.
_KEEP_DIGIT_AFTER = {
    "page", "pages", "step", "steps", "room", "version", "chapter", "number",
    "no", "option", "options", "level", "phase", "grade", "class", "floor",
    "gate", "platform", "line", "item", "part", "section", "figure", "table",
    "episode", "season", "round", "day", "week", "slide", "slides", "point",
    "at", "by", "till", "until", "around", "before", "after", "from", "to",
    "and", "or", "of", "between", "sprint", "batch", "ward", "sector",
    "block", "unit", "tier", "rank", "q", "h", "p",
    "plot", "terminal", "quantity", "flat", "house", "door",
}
# Prepositions that make "three thirty" a time.
_TIME_BEFORE = {"at", "by", "till", "until", "around", "before", "after",
                "from", "since", "about", "to"}
# A time also shows from what follows it ("three thirty on Friday",
# "four fifteen tomorrow").
_TIME_AFTER = {"on", "today", "tomorrow", "tonight", "this", "sharp",
               "monday", "tuesday", "wednesday", "thursday", "friday",
               "saturday", "sunday"}
_YEAR_BEFORE = {"in", "since", "by", "year", "of", "until", "till", "from",
                "before", "after"}

# A small number after one of these is its name, not a count ("page 7").
# Only when the phrase ends there or goes on as a label would (_label_ends).
_LABELS = {"page", "plot", "terminal", "platform", "sector", "phase",
           "chapter", "quantity", "room", "flat", "house", "door"}
# "gate number three", but not "the number one reason".
_NUMBERED = {"gate", "platform", "flat", "door", "room", "house", "plot",
             "page", "question", "item", "invoice", "order", "ward", "shop",
             "terminal", "counter", "bus"}
_LABEL_NEXT = {"of", "in", "at", "on", "is", "for", "to", "and", "has", "was",
               "will", "are", "from", "please", "today", "tomorrow"}
# "there is room two more can use": room as space, not a room's number.
_ROOM_AS_SPACE = {"is", "make", "enough", "leave", "more", "much", "some",
                  "any", "no", "have", "has", "save"}
# What shows that three spoken digits are one code ("status four zero four").
_CODE_CUES = {"code", "status", "error", "pin", "otp", "extension", "number"}
_VERSIONED = {"version", "python", "node", "java", "release", "ubuntu",
              "android", "ios"}

_TOKEN = re.compile(r"[A-Za-z]+|\d+(?:[.,:]\d+)*|\s+|.", re.UNICODE)


# Whisper writes a lone spoken "point one" as ".1" ("I cannot do .1",
# seen live 2026-10-11), and the grammar pass then makes it "0.1". A real
# decimal is spoken "zero point one" and comes out "0.1", so a bare ".N"
# after a word is turned back into "point N" -- unless a unit or percent
# follows, or a word that introduces a quantity comes before it.
_BARE_POINT = re.compile(
    r"(?<![\w.])(?P<prev>[A-Za-z]+,?\s+|(?<=[.!?:]\s)|^)\.(?P<n>\d{1,2})\b"
    r"(?!\s*(?:%|(?:percent|per|times|x|seconds?|secs?|minutes?|mins?"
    r"|hours?|hrs?|days?|weeks?|months?|years?|ms|mm|cm|km|kg|g|m|s|gb|mb|kb"
    r"|tb|ghz|mhz|inch(?:es)?|feet|foot|miles?|litres?|liters?|points|stars?"
    r"|lakhs?|crores?|million|billion|k)\b))",
)
_QUANTITY_BEFORE = {"by", "to", "of", "is", "was", "at", "about", "around",
                    "minus", "plus", "equals", "version", "v", "from",
                    "than", "only", "just", "under", "over", "approximately",
                    "roughly", "nearly", "almost", "be", "are", "were"}


def restore_spoken_point(text):
    def fix(m):
        prev = m.group("prev").strip(" ,").lower()
        if prev in _QUANTITY_BEFORE:
            return m.group(0)
        word = "Point" if not prev else "point"
        return f"{m.group('prev')}{word} {m.group('n')}"
    return _BARE_POINT.sub(fix, text) if text and "." in text else text


def _lower(tok):
    return tok.lower() if tok else ""


def _is_word(tok):
    return bool(tok) and tok[0].isalpha()


def _parse_cardinal(words):
    """Longest prefix of `words` (lowercase) that reads as one number.
    Returns (value, count consumed, largest scale word or None) or None.
    None too for two amounts run together ("two thousand twenty two thousand
    twenty one"), which used to be added up (24,021)."""
    total = current = 0
    used = 0
    last_kind = None  # unit | teen | tens | scale | and
    scale_word = None
    smallest = None  # the last scale above a hundred
    for i, w in enumerate(words):
        if w == "and":
            # Only "hundred and twenty", "thousand and five".
            if last_kind != "scale" or i + 1 >= len(words) or (
                    words[i + 1] not in _UNITS and words[i + 1] not in _TENS):
                break
            last_kind = "and"
            continue
        if w in _UNITS:
            v = _UNITS[w]
            if last_kind in ("unit", "teen") or (last_kind == "tens" and v >= 10):
                break
            if last_kind == "tens" and v == 0:
                break
            current += v
            last_kind = "teen" if v >= 10 else "unit"
        elif w in _TENS:
            if last_kind in ("unit", "teen", "tens"):
                break
            current += _TENS[w]
            last_kind = "tens"
        elif w in _SCALES:
            if last_kind in (None, "and"):
                break
            scale = _SCALES[w]
            if scale == 100:
                if current >= 100:
                    return None  # "one hundred two hundred"
                if current == 0:
                    break
                current *= 100
            else:
                if current == 0:
                    break
                if smallest is not None and scale >= smallest:
                    return None
                smallest = scale
                total += current * scale
                current = 0
            last_kind = "scale"
            # The largest scale names the number ("one crore twenty lakh"
            # is crores, not lakhs).
            if scale_word is None or scale > _SCALES[scale_word]:
                scale_word = w
        else:
            break
        used = i + 1
    if used == 0:
        return None
    if words[used - 1] == "and":
        used -= 1
    return total + current, used, scale_word


def _parse_ordinal(words):
    """The value of words ending in an ordinal ("twenty fifth"), or None when
    they aren't one number: "ninety one eighth" and "ten ninth" are two (they
    came out as "99th" and "19th")."""
    *base, last = words
    value = _ORDINALS[last]
    if not base:
        return value
    parsed = _parse_cardinal(base)
    if parsed is None or parsed[1] < len(base) - (base[-1] == "and"):
        return None
    if value == 100:
        return parsed[0] * 100 if parsed[0] < 100 else None
    before = base[-1]
    if before in _TENS:
        return parsed[0] + value if value < 10 else None
    return parsed[0] + value if before in _SCALES or before == "and" else None


def _group(n):
    return f"{n:,}" if n >= 10000 else str(n)


def _ordinal_suffix(n):
    if 10 <= n % 100 <= 20:
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


class _Words:
    """The token list with word positions, so rules can look at the words
    around a number regardless of the spaces and punctuation between."""

    def __init__(self, text):
        self.toks = _TOKEN.findall(text)

    def next_word(self, i, gap_ok=(" ",)):
        """Index of the next token that's a word, if only allowed separators
        come between; else None."""
        j = i + 1
        while j < len(self.toks) and not _is_word(self.toks[j]) and not self.toks[j][0].isdigit():
            if self.toks[j] not in gap_ok and not self.toks[j].isspace():
                return None
            j += 1
        return j if j < len(self.toks) else None

    def prev_word(self, i):
        j = i - 1
        while j >= 0 and self.toks[j].isspace():
            j -= 1
        return j if j >= 0 and (_is_word(self.toks[j]) or self.toks[j][0].isdigit()) else None

    def sentence_start(self, i):
        j = i - 1
        while j >= 0 and self.toks[j].isspace():
            j -= 1
        return j < 0 or self.toks[j] in (".", "!", "?", "\n", ":")


def _span(w, i):
    """Collect number-ish words from token i on, joined by spaces or
    hyphens. Returns (lowercase words, token index after each word)."""
    words, ends = [], []
    j = i
    vocab = set(_UNITS) | set(_TENS) | set(_SCALES) | {"and"} | set(_ORDINALS)
    while j is not None and j < len(w.toks) and _lower(w.toks[j]) in vocab:
        words.append(_lower(w.toks[j]))
        ends.append(j + 1)
        if _lower(w.toks[j]) in _ORDINALS:
            break
        j = w.next_word(j, gap_ok=(" ", "-"))
    return words, ends


def format_numbers(text):
    if not text or not re.search(r"[A-Za-z0-9]", text):
        return text
    alone = _only_numbers(text)
    if alone is not None:
        return alone
    w = _Words(_years(_spoken_dates(_financial_year(_capital_months(text)))))
    out = []
    i = 0
    toks = w.toks
    while i < len(toks):
        tok = toks[i]
        low = _lower(tok)
        if _is_word(tok) and (low in _UNITS or low in _TENS or low in _ORDINALS
                              or low in ("oh", "double", "triple")):
            done = _convert_words(w, i, out)
            if done is not None:
                i = done
                continue
            # Left as words (e.g. it starts the sentence): keep the whole
            # amount as words, or its tail gets converted on its own --
            # "Two lakh fifty thousand." came out "Two lakh 50,000."
            # (found writing the 1.3.14 changelog).
            words, ends = _span(w, i)
            if len(words) > 1 and any(x in _SCALES for x in words):
                parsed = _parse_cardinal(words)
                if parsed is None or parsed[1] == len(words):
                    out.extend(toks[i:ends[-1]])
                    i = ends[-1]
                    continue
        if low == "a":
            done = _a_hundred(w, i, out)
            if done is not None:
                i = done
                continue
        if tok.isdigit():
            done = _small_digit_to_word(w, i, out)
            if done is not None:
                i = done
                continue
        out.append(tok)
        i += 1
    return _written_forms("".join(out))


_LOW_ORDINAL = "first|second|third|fourth|fifth|sixth|seventh|eighth|ninth"
_ANY_DAY = ("monday|tuesday|wednesday|thursday|friday|saturday|sunday|january|february|april|"
            "june|july|september|october|november|december")
_UNIT_ALT = "one|two|three|four|five|six|seven|eight|nine"
_FINANCIAL_YEAR = re.compile(
    r"\b(?P<lead>(?:financial[ ]year|FY)(?:[ ](?:is|of))?[ ])twenty[ ]twenty[ ]"
    r"(?P<a>" + _UNIT_ALT + r")[ ]twenty[ -](?P<b>" + _UNIT_ALT + r")\b",
    re.IGNORECASE)


def _financial_year(text):
    """"financial year is twenty twenty five twenty six" -> "2025-26"."""
    def fix(m):
        a = _UNITS[m.group("a").lower()]
        b = _UNITS[m.group("b").lower()]
        if b != a + 1:
            return m.group(0)
        return f"{m.group('lead')}202{a}-2{b}"
    return _FINANCIAL_YEAR.sub(fix, text)


# --------------------------------------------- spoken years and dates

_TEEN_ALT = ("ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
             "eighteen|nineteen")
_TWO_DIGITS = (r"(?:(?:" + "|".join(_TENS) + r")(?:[ -](?:" + _UNIT_ALT + r"))?|"
               + _TEEN_ALT + ")")
# "nineteen eighty nine", "twenty oh five", "two thousand and twenty one".
_YEAR = (r"(?:(?:nineteen|twenty)[ -](?:" + _TWO_DIGITS + r"|oh[ -](?:" + _UNIT_ALT
         + r"))|two[ ]thousand[ ](?:and[ ])?(?:" + _TWO_DIGITS + "|" + _UNIT_ALT + "))")
# Not the start of a longer amount ("two thousand five hundred rupees").
_NUMBER_GOES_ON = (r"(?![ -](?:" + "|".join([*_UNITS, *_TENS, *_SCALES, *_CURRENCY])
                   + r"|percent|point)\b)")


def _value(words):
    """A regex match of number words as an int, or None. Years too."""
    words = words.lower().replace("-", " ").split()
    if words[0] in ("nineteen", "twenty") and len(words) > 1 and words[1] not in _DIGIT_ONLY:
        rest = words[2:] if words[1] == "oh" else words[1:]
        parsed = _parse_cardinal(rest)
        if parsed and parsed[1] == len(rest) and (parsed[0] < 10) == (words[1] == "oh"):
            return _UNITS.get(words[0], 20) * 100 + parsed[0]
        return None
    parsed = _parse_cardinal(words)
    return parsed[0] if parsed and parsed[1] == len(words) else None


_DIGIT_ONLY = set(_UNIT_ALT.split("|"))

_YEAR_PAIR = re.compile(
    r"\b(?P<cue>(?:year|session|batch)[ ](?:of[ ]|is[ ]|from[ ])?)?(?P<a>" + _YEAR
    + r")(?P<gap>,?[ ](?:(?:to|and|or|until|till|through)[ ])?)(?P<b>" + _YEAR + r")\b"
    + _NUMBER_GOES_ON, re.IGNORECASE)
# "academic year twenty twenty twenty one"
_YEAR_SHORT_PAIR = re.compile(
    r"\b(?P<cue>(?:academic[ ]year|session)[ ](?:of[ ]|is[ ])?)(?P<a>" + _YEAR + r")[ ](?P<b>"
    + _TWO_DIGITS + r")\b" + _NUMBER_GOES_ON, re.IGNORECASE)
# "nineteen eighty nine" needs no "in" before it, only something after it that
# isn't being counted ("nineteen fifty rupee notes", "nineteen forty year olds").
_NINETEEN = re.compile(
    r"\bnineteen[ -](?P<y>(?:" + "|".join(_TENS) + r")(?:[ -](?:" + _UNIT_ALT + r"))?)\b"
    r"(?=\s*(?:$|[.,;:!?)])|[ ](?:in|to|and|or|was|were|is|when|the|i|we|he|she|it|they|for|at|"
    r"on|by|until|till|as|with|because|but|so|there|after|before|that|which|onwards|" + _ANY_DAY + "|" + "|".join(_ORDINALS)
    + r")\b)", re.IGNORECASE)


def _years(text):
    def pair(m):
        a, b = _value(m.group("a")), _value(m.group("b"))
        if a is None or b is None or not a < b:
            return m.group(0)
        gap = m.group("gap")
        if not gap.strip(" ,"):
            if b != a + 1 and not m.group("cue"):
                return m.group(0)
            gap = "-"
        return f"{m.group('cue') or ''}{a}{gap}{b}"

    def short(m):
        a, b = _value(m.group("a")), _value(m.group("b"))
        if a is None or b != (a + 1) % 100:
            return m.group(0)
        return f"{m.group('cue')}{a}-{b:02d}"

    def nineteen(m):
        before = m.string[:m.start()].split()
        last = before[-1].strip(",-").lower() if before else ""
        if not last and m.string[m.end():].strip(" ."):
            return m.group(0)  # a number opening a sentence stays in words
        if last in _UNITS or last in _TENS or last in _SCALES or last == "point":
            return m.group(0)
        value = _value(m.group("y"))
        return f"19{value:02d}" if value else m.group(0)

    text = _YEAR_PAIR.sub(pair, text)
    text = _YEAR_SHORT_PAIR.sub(short, text)
    return _NINETEEN.sub(nineteen, text)


_DAY = (r"(?:(?:twenty|thirty)[ -](?:" + _UNIT_ALT + "|" + _LOW_ORDINAL + ")|twentieth|thirtieth|"
        + _TEEN_ALT + "|twenty|thirty|" + _UNIT_ALT + "|" + _LOW_ORDINAL + ")")
_MONTH_NUMBER = ("(?:ten|eleven|twelve|tenth|eleventh|twelfth|" + _UNIT_ALT + "|"
                 + _LOW_ORDINAL + ")")
_SPOKEN_DATE = re.compile(
    r"\b(?P<d>" + _DAY + r"),?[ ](?P<m>" + _MONTH_NUMBER + r"),?[ ](?P<y>" + _YEAR + r")\b"
    + _NUMBER_GOES_ON, re.IGNORECASE)


def _spoken_dates(text):
    """"eleven nine twenty twenty one" -> "11/9/2021": day, month, year, the
    order said, only when the three together can't be anything else."""
    def small(words):
        words = words.lower().replace("-", " ").split()
        if words[-1] in _ORDINALS:
            return _parse_ordinal(words)
        parsed = _parse_cardinal(words)
        return parsed[0] if parsed and parsed[1] == len(words) else None

    def fix(m):
        before = m.string[:m.start()].split()
        last = before[-1].strip(",-").lower() if before else ""
        if last in _DIGIT_WORDS or last in _UNITS or last in _TENS or last in _SCALES:
            return m.group(0)
        d, month, y = small(m.group("d")), small(m.group("m")), _value(m.group("y"))
        if None in (d, month, y) or d > 31 or month > 12:
            return m.group(0)
        # "twenty one two thousand ten": the 21st of nothing, not 20/1.
        if m.group("d").lower() in ("twenty", "thirty") and month < 10:
            return m.group(0)
        return f"{d}/{month}/{y}"
    return _SPOKEN_DATE.sub(fix, text)


def _only_numbers(text):
    """A dictation that is only a number, or a list of them, goes in a field
    or a cell: digits, no full stop ("Thirteen." -> "13"). None when it isn't,
    and for one to nine, amounts in lakh or crore, and "four fifty" (450, or
    ten to five?)."""
    said = text.strip()
    if said.endswith("."):
        said = said[:-1]
    out = []
    for part in said.split(", ") if ", " in said else [said]:
        words = part.lower().replace("-", " ").split()
        if not words or any(w not in _UNITS and w not in _TENS and w != "and"
                            and w not in ("hundred", "thousand") for w in words):
            return None
        if words[0] in ("hundred", "thousand"):
            words = ["one", *words]
        parsed = _parse_cardinal(words)
        if parsed and parsed[1] == len(words):
            out.append(parsed[0])
        elif re.fullmatch(_YEAR, " ".join(words)) and _value(" ".join(words)):
            out.append(_value(" ".join(words)))
        else:
            return None
    if len(out) > 1 and len(set(out)) == 1:
        return None
    return ", ".join(_group(n) for n in out) if max(out) >= 10 else None


def _a_hundred(w, i, out):
    """"about a hundred and twenty people" -> "about 120 people" (it was
    "a hundred and 20"). A plain "a hundred" stays."""
    nj = w.next_word(i)
    if nj is None or _lower(w.toks[nj]) not in ("hundred", "thousand"):
        return None
    words, ends = _span(w, nj)
    parsed = _parse_cardinal(["one", *words])
    if parsed is None or parsed[1] < 3:
        return None
    end = ends[parsed[1] - 2]
    if parsed[1] - 1 < len(words) or w.sentence_start(i):
        out.extend(w.toks[i:ends[-1]])
        return ends[-1]
    out.append(_group(parsed[0]))
    return end


_AMPM_AHEAD = re.compile(r"\s*([ap])\.?\s?m\b\.?", re.IGNORECASE)


def _ampm_after(w, end):
    """True when "am"/"pm" ("p.m.", "PM", "p m") follows token `end`."""
    return bool(_AMPM_AHEAD.match("".join(w.toks[end:end + 6])))


def _word_after(w, end):
    j = w.next_word(end - 1)
    return (j, w.toks[j]) if j is not None else (None, "")


def _is_code(w, i, last):
    """True when the three digit words from token i to `last` follow "code",
    "status is" and the like, with no comma between them or before."""
    toks = w.toks
    if "," in "".join(toks[i:last + 1]):
        return False
    prev = w.prev_word(i)
    if prev is None:
        return False
    low = _lower(toks[prev])
    if low == "is":
        before = w.prev_word(prev)
        low = _lower(toks[before]) if before is not None else ""
    nj = w.next_word(last)
    return low in _CODE_CUES and not (nj is not None and _lower(toks[nj]) in _SCALES)


def _is_label(w, prev_i, end):
    """True when the number ending before token `end` names the thing before
    it: "gate number three", "terminal two is for..."."""
    toks = w.toks
    if prev_i is None:
        return False
    label = _lower(toks[prev_i])
    before = w.prev_word(prev_i)
    before = _lower(toks[before]) if before is not None else ""
    if label == "number":
        if before not in _NUMBERED:
            return False
    elif label not in _LABELS or (label == "room" and before in _ROOM_AS_SPACE):
        return False
    rest = "".join(toks[end:end + 8])
    if re.match(r"\s*(?:$|[,.;:!?)])", rest):
        return True
    if re.match(r"[ ](?-i:[B-H])(?=\s*(?:$|[,.;:!?)]))", rest, re.IGNORECASE):
        return True  # "flat number five B"
    nxt = re.match(r"[ ]([A-Za-z]+)", rest)
    return bool(nxt) and nxt.group(1).lower() in _LABEL_NEXT


_CODE_CUE = re.compile(
    r"\b(?:number|code|otp|pin|phone|mobile|call|dial|account|password|id|"
    r"extension|serial|ticket|order|invoice|reference|digits?|zip)\b", re.IGNORECASE)
# "ten twelve years", "one twenty kilometres": amounts, never a time.
_AMOUNT_OF = re.compile(
    r"(?:year|month|week|day|hour|minute|second|kilomet(?:re|er)|met(?:re|er)|"
    r"centimet(?:re|er)|mile|kilo|kilogram|gram|lit(?:re|er)|degree|rupee|dollar|"
    r"euro|pound|page|item|unit|point|time|student|employee|seat|guest|volunteer|"
    r"step|copie|user|customer|file|ticket|car|room)s|kms?|kgs?|percent|people|"
    r"per|feet|foot|inche?s?|bucks|copies|men|women|children|kids", re.IGNORECASE)


def _convert_words(w, i, out):
    """Rewrite the number-word phrase starting at token i, appending to out.
    Returns the token index to continue from, or None to leave it alone."""
    toks = w.toks
    prev_i = w.prev_word(i)
    prev = toks[prev_i] if prev_i is not None else ""
    prev_low = _lower(prev)
    at_start = w.sentence_start(i)

    # Spoken digit strings: phone numbers, OTPs, PINs ("nine eight one
    # oh ..."): four or more single digits in a row.
    digits, j, last = [], i, i
    while j is not None and j < len(toks) and _lower(toks[j]) in _DIGIT_WORDS:
        times = 1
        if _DIGIT_WORDS[_lower(toks[j])] is None:  # "double nine"
            times = 2 if _lower(toks[j]) == "double" else 3
            j = w.next_word(j, gap_ok=(" ", "-", ","))
            if j is None or _DIGIT_WORDS.get(_lower(toks[j])) is None:
                break
        digits.extend(_DIGIT_WORDS[_lower(toks[j])] * times)
        last = j
        j = w.next_word(j, gap_ok=(" ", "-", ","))
    # "one, two, three, four": a spoken list unless it's a code or as long as
    # a phone number.
    alone = at_start and w.next_word(last) is None
    counting = "".join(digits) in "0123456789"
    if (4 <= len(digits) < 7 and (counting or not alone) and "," in toks[i:last] and not _is_code(w, i, last)
            and not _CODE_CUE.search("".join(toks[max(0, i - 12):i]))):
        out.extend(toks[i:last + 1])
        return last + 1
    if len(digits) >= 4 or (len(digits) == 3 and _is_code(w, i, last)):
        out.append("".join(digits))
        return last + 1
    if _lower(toks[i]) in ("oh", "double", "triple"):
        return None
    # "half past ten", "quarter to five" are said, and written, in words.
    if prev_low in ("past", "to"):
        before = w.prev_word(prev_i)
        if before is not None and _lower(toks[before]) in ("half", "quarter"):
            return None
    # "fifteenth of August, nineteen forty seven": the comma before a year.
    if not prev:
        j = i - 1
        while j >= 0 and (toks[j].isspace() or toks[j] == ","):
            j -= 1
        if j >= 0 and toks[j] in _MONTHS:
            prev = toks[j]

    words, ends = _span(w, i)
    if not words:
        return None

    # "three point twelve" left as words: not "three point 12".
    if prev_low == "point":
        before = w.prev_word(prev_i)
        if before is not None and _lower(toks[before]) in _UNITS:
            return None

    # Ordinals: "twenty fifth" -> "25th"; "fifth" alone stays a word unless
    # it's a date ("October fifth", "fifth of October", "the 5th").
    if words[-1] in _ORDINALS and _parse_ordinal(words) is None:
        if "and" in words:
            return None  # "fifteen and one eighth"
        # "nineteen ninety one | eighth January": the number before it first.
        cut = -2 if (words[-2] in _TENS and _ORDINALS[words[-1]] < 10
                     and len(words) > 2) else -1
        words, ends = words[:cut], ends[:cut]
    if words[-1] in _ORDINALS:
        value = _parse_ordinal(words)
        end = ends[-1]
        nj, nxt = _word_after(w, end)
        after_month = prev in _MONTHS
        before_month = nxt in _MONTHS or (
            _lower(nxt) == "of" and nj is not None
            and (w.next_word(nj) is not None and toks[w.next_word(nj)] in _MONTHS))
        if after_month:
            out.append(str(value))
            return end
        if value >= 10 or before_month:
            out.append(f"{value}{_ordinal_suffix(value)}")
            return end
        return None

    parsed = _parse_cardinal(words)
    if parsed is None:
        return None
    value, used, scale_word = parsed
    end = ends[used - 1]
    nj, nxt = _word_after(w, end)
    nxt_low = _lower(nxt)

    # "nineteen twenties": a decade (below) or a count of notes, never "19".
    if value in (19, 20) and nxt_low in _DECADES:
        return None

    # "seven hundred zero nine one" (a PIN code): half digits, half words
    # would be worse than the words as spoken.
    if scale_word and _DIGIT_WORDS.get(nxt_low) is not None:
        last, j = end, nj
        while j is not None and (_lower(toks[j]) in _DIGIT_WORDS
                                 or _lower(toks[j]) in _UNITS
                                 or _lower(toks[j]) in _TENS
                                 or _lower(toks[j]) in _SCALES):
            last = j + 1
            j = w.next_word(j, gap_ok=(" ", "-"))
        out.extend(toks[i:last])
        return last

    # A second number right after: a time ("at three thirty") or a year
    # ("in twenty twenty six").
    if nxt and (nxt_low in _UNITS or nxt_low in _TENS or nxt_low == "oh"):
        words2, ends2 = _span(w, nj)
        minute_words = words2
        oh = False
        if nxt_low == "oh" and len(toks) > nj:
            oh = True
            nj2 = w.next_word(nj)
            words2, ends2 = _span(w, nj2) if nj2 is not None else ([], [])
            minute_words = words2
        p2 = _parse_cardinal(minute_words) if minute_words else None
        if p2 is not None and not scale_word:
            v2, used2, sc2 = p2
            end2 = ends2[used2 - 1]
            aj, after = _word_after(w, end2)
            is_ampm = _ampm_after(w, end2)
            amount = bool(_AMOUNT_OF.fullmatch(after or ""))
            if (1 <= value <= 12 and (oh and v2 < 10 or 10 <= v2 <= 59) and not sc2
                    and not amount
                    and (prev_low in _TIME_BEFORE or is_ampm
                         or (prev_low == "for" and re.search(
                             r"\balarm\b", "".join(toks[max(0, i - 8):i]),
                             re.IGNORECASE))
                         or _lower(after) in ("o'clock", "oclock")
                         or _lower(after) in _TIME_AFTER)):
                out.append(f"{value}:{v2:02d}")
                return end2
            if (10 <= value <= 20 and 0 <= v2 <= 99 and not sc2 and not oh and not amount
                    and used2 == len(minute_words[:used2])
                    and (prev_low in _YEAR_BEFORE or prev in _MONTHS)):
                out.append(f"{value}{v2:02d}")
                return end2
            if not scale_word:
                # Two numbers side by side that aren't a time or a year:
                # leave both as spoken. Converting only the second one
                # gave "three 30".
                out.extend(w.toks[i:end2])
                return end2
        if not scale_word and value < 10:
            return None  # "one two three", "two three people": leave it

    # Version numbers with two points: "one point four point zero".
    if nxt_low == "point" and nj is not None and not scale_word:
        parts, last, pj = [str(value)], None, nj
        while pj is not None and _lower(toks[pj]) == "point":
            dj = w.next_word(pj)
            if dj is None:
                break
            words3, ends3 = _span(w, dj)
            p3 = _parse_cardinal(words3) if words3 else None
            if p3 is None or p3[2] or p3[0] > 99:
                break
            parts.append(str(p3[0]))
            last = ends3[p3[1] - 1]
            pj = w.next_word(last - 1)
        if len(parts) >= 3:
            out.append(".".join(parts))
            return last

    # "python three point twelve": a version, whose second part is a number.
    if (nxt_low == "point" and nj is not None and not scale_word
            and prev_low in _VERSIONED):
        dj = w.next_word(nj)
        words3, ends3 = _span(w, dj) if dj is not None else ([], [])
        p3 = _parse_cardinal(words3) if words3 else None
        if p3 and not p3[2] and 10 <= p3[0] <= 999:
            out.append(f"{value}.{p3[0]}")
            return ends3[p3[1] - 1]

    # Decimals: "three point five".
    if nxt_low == "point" and nj is not None:
        dj = w.next_word(nj)
        frac, last = [], None
        while dj is not None and _lower(toks[dj]) in _DIGIT_WORDS \
                and _DIGIT_WORDS[_lower(toks[dj])] is not None:
            frac.append(_DIGIT_WORDS[_lower(toks[dj])])
            last = dj
            dj = w.next_word(dj)
        if (frac and not scale_word
                and re.match(r"\s+of\s+(?:you|us|them)\b",
                             "".join(toks[last + 1:last + 6]), re.IGNORECASE)):
            out.extend(toks[i:last + 1])  # "one point two of you raised"
            return last + 1
        if frac and not scale_word:
            out.append(f"{value}.{''.join(frac)}")
            end = last + 1
            nj, nxt = _word_after(w, end)
            return _with_unit(w, end, nj, nxt, out) or end

    shown = _digits_for(value, scale_word)

    if (_lower(nxt) in _CURRENCY and nj is not None
            and (nxt_low != "pounds" or _money_pounds("".join(toks)))):
        out.append(_CURRENCY[_lower(nxt)] + shown)
        return nj + 1
    if nxt_low == "percent" or (nxt_low == "per" and nj is not None
                                and _lower(w.toks[w.next_word(nj) or nj]) == "cent"):
        out.append(shown + "%")
        return (nj + 1) if nxt_low == "percent" else w.next_word(nj) + 1
    if (nxt_low in _UNIT_WORDS or prev in _MONTHS or nxt in _MONTHS
            or (nxt_low == "pounds" and value >= 10)):
        out.append(shown)
        return end
    if _ampm_after(w, end) and 1 <= value <= 12:
        out.append(str(value))
        return end
    if at_start:
        return None
    if value < 10 and _is_label(w, prev_i, end):
        out.append(shown)
        return end
    if value >= 10:
        out.append(shown)
        return end
    return None


def _with_unit(w, end, nj, nxt, out):
    """After a decimal: fold "percent" into "%"."""
    if _lower(nxt) == "percent":
        out[-1] += "%"
        return nj + 1
    return None


def _indian_group(n):
    """2,37,500: the last three digits, then pairs."""
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    pairs = []
    while len(head) > 2:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head] + pairs + [tail])


def _digits_for(value, scale_word):
    if scale_word in _WORD_SCALES:
        base = value / _SCALES[scale_word]
        if base == int(base):
            return f"{int(base)} {scale_word}"
        # "two lakh fifty thousand" -> "2.5 lakh" (an Indian writer's form;
        # "250,000" is Western grouping nobody in India would type).
        if scale_word in ("lakh", "lakhs", "crore", "crores"):
            if round(base, 2) == base:
                return f"{base:g} {scale_word}"
            return _indian_group(value)
    return _group(value)


_MONTH_NAMES = {
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december",
}

_SMALL = ["zero", "one", "two", "three", "four", "five", "six", "seven",
          "eight", "nine"]


def _small_digit_to_word(w, i, out):
    """"2 kids" -> "two kids": a bare 1-9 used as a count, mid-sentence,
    followed by an ordinary word, with no other digit number in the same
    sentence (then digits stay, for consistency: "2 of the 15")."""
    toks = w.toks
    value = int(toks[i])
    nj = w.next_word(i)
    if nj is not None and toks[nj].lower() in _MONTH_NAMES:
        return None  # "on 5 May": a date
    if not 1 <= value <= 9:
        return None
    if w.sentence_start(i):
        return None
    # Glued to letters: a name, not a count ("L2 desk", "FRM2 review").
    if i > 0 and toks[i - 1][0].isalpha():
        return None
    if i + 1 >= len(toks) or toks[i + 1] != " ":
        return None  # "3:30", "2.5", "3%", "5," ...
    nj = w.next_word(i)
    if nj is None or not _is_word(toks[nj]):
        return None
    nxt = toks[nj]
    if (_lower(nxt) in _UNIT_WORDS or _lower(nxt) in _CURRENCY
            or _lower(nxt) in _WORD_SCALES
            or _lower(nxt) in ("paise", "paisa", "cents", "cent", "per")
            or _lower(nxt) in ("percent", "o'clock", "oclock", "and", "or", "to")
            or _ampm_after(w, i + 1) or nxt in _MONTHS or nxt.isupper()):
        return None
    pj = w.prev_word(i)
    if pj is not None and (_lower(toks[pj]) in _KEEP_DIGIT_AFTER or toks[pj] in _MONTHS
                           or toks[pj][0].isdigit() or toks[pj] in _CURRENCY.values()):
        return None
    if i > 0 and toks[i - 1] in ("$", "₹", "€", "£", "#", "-", "/", "."):
        return None
    # Another digit number in the same sentence keeps this one in digits.
    lo = i
    while lo > 0 and toks[lo - 1] not in (".", "!", "?", "\n"):
        lo -= 1
    hi = i + 1
    while hi < len(toks) and toks[hi] not in (".", "!", "?", "\n"):
        hi += 1
    if any(t[0].isdigit() for k, t in enumerate(toks[lo:hi], lo) if k != i):
        return None
    out.append(_SMALL[value])
    return i + 1


# --------------------------------------------- month capitals in a date

_SAFE_MONTHS = ("january|february|april|june|july|september|october|november|"
                "december")
_WORD_MONTHS = "march|august"  # also ordinary words
_ALL_MONTHS = _SAFE_MONTHS + "|" + _WORD_MONTHS + "|may"
_HIGH_ORDINAL = (
    "tenth|eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|"
    "seventeenth|eighteenth|nineteenth|twentieth|thirtieth|"
    "(?:twenty|thirty)[ -](?:" + _LOW_ORDINAL + ")")
_DIGIT_ORDINAL = r"\d{1,2}(?:st|nd|rd|th)"
_ANY_ORDINAL = f"{_DIGIT_ORDINAL}|{_HIGH_ORDINAL}|{_LOW_ORDINAL}"
_YEAR_AHEAD = (r"(?=,?[ ]+(?:(?:19|20)\d\d\b|twenty[ ]twenty\b|"
               r"nineteen[ ](?:twenty|thirty|forty|fifty|sixty|seventy|eighty|"
               r"ninety)\b|two[ ]thousand\b))")
_MONTH_RULES = [re.compile(p, re.IGNORECASE) for p in (
    # Not "march past", the parade.
    r"\b(?:" + _ANY_ORDINAL + r")[ ]of[ ](?P<m>" + _ALL_MONTHS
    + r")\b(?![ -]past\b)",
    r"\b" + _DIGIT_ORDINAL + r"[ ](?P<m>" + _SAFE_MONTHS + "|"
    + _WORD_MONTHS + r")\b",
    r"\b(?:" + _HIGH_ORDINAL + r")[ ](?P<m>" + _SAFE_MONTHS + "|"
    + _WORD_MONTHS + r")\b",
    r"\b(?P<m>" + _SAFE_MONTHS + r")[ ](?:" + _ANY_ORDINAL + r")\b",
    r"\b(?P<m>" + _WORD_MONTHS + r")[ ](?:" + _DIGIT_ORDINAL + "|"
    + _HIGH_ORDINAL + r")\b",
    # "on 5 may", "due on 1 june"; not "by 5 may be late".
    r"\b(?:on|by|till|until|since|from)[ ](?:[12]?\d|3[01])[ ](?P<m>"
    + _ALL_MONTHS + r")\b(?![ -](?:past|be|have|not|also)\b)",
    r"\b(?:on|by|from|till|until|before|after)[ ](?P<m>may)[ ](?:"
    + _DIGIT_ORDINAL + "|" + _HIGH_ORDINAL + r")\b",
    r"\b(?P<m>" + _SAFE_MONTHS + r")\b" + _YEAR_AHEAD,
    r"\b(?:in|for|by|till|until|since|from|of)[ ](?P<m>" + _WORD_MONTHS
    + r"|may)\b" + _YEAR_AHEAD,
    # "twenty third, march twenty twenty five"
    r"\b(?:" + _DIGIT_ORDINAL + "|" + _HIGH_ORDINAL + r"),[ ](?P<m>"
    + _WORD_MONTHS + r")\b" + _YEAR_AHEAD,
)]


def _capital_months(text):
    """"march 31st", "the first of may" -> "March", "May": only where a
    day or a year shows it is the month."""
    def fix(m):
        at = m.start("m") - m.start()
        whole = m.group(0)
        month = m.group("m")
        return whole[:at] + month.capitalize() + whole[at + len(month):]
    for rule in _MONTH_RULES:
        text = rule.sub(fix, text)
    return text


# --------------------------------- money, signs, times around digits

_NUM = r"\d+(?:,\d+)*(?:\.\d+)?"
_SMALL_WORDS = "|".join(_SMALL[1:])
_SIGN_NAMES = {"dollar": "$", "rupee": "\u20b9", "euro": "\u20ac",
               "pound": "\u00a3", "hash": "#"}
_SIGN_BEFORE = re.compile(
    r"\b(?P<name>dollar|rupee|euro|pound|hash)[ ]?(?:sign|symbol)[ ]+"
    r"(?P<n>" + _NUM + "|" + _SMALL_WORDS + r")\b", re.IGNORECASE)
_PERCENT_SIGN = re.compile(
    r"\b(" + _NUM + r")[ ]?(?:%|per[ ]?cent)[ ]+(?:sign|symbol)\b",
    re.IGNORECASE)
_PERCENT_AFTER = re.compile(r"\b(" + _NUM + r")[ ]?per[ ]?cent\b", re.IGNORECASE)
_MINUS = re.compile(
    r"\bminus[ ]+(" + _NUM + "|" + _SMALL_WORDS
    + r")(?=[ ](?:degrees?\b|\u00b0))", re.IGNORECASE)
_DECADE = re.compile(
    r"\b(?P<lead>the|in|early|late|mid|of|from|since)(?P<gap>[ -])"
    r"(?P<c>nineteen|twenty|19|20)[ ](?P<d>twenties|thirties|forties|fifties|"
    r"sixties|seventies|eighties|nineties)\b", re.IGNORECASE)
_DECADES = {"twenties": "20", "thirties": "30", "forties": "40",
            "fifties": "50", "sixties": "60", "seventies": "70",
            "eighties": "80", "nineties": "90"}

_AMPM = re.compile(
    r"(?<![\d.,:])\b(?P<h>1[0-2]|0?[1-9])(?:(?P<sep>[:. ])(?P<m>[0-5]\d))?"
    r"[ ]?(?P<ap>[AaPp])(?P<dot>\.?)[ ]?[Mm](?![A-Za-z0-9])(?P<end>\.?)")


# A word that shows the "." of "p.m." also ended the sentence. Not any
# capital: "5 p.m. IST", "5 p.m. Monday".
_NEW_SENTENCE = re.compile(
    r"\s*\n|\s+(?:The|Then|We|I|It|He|She|They|You|This|That|There|Please|So|"
    r"But|And|If|After|Before|Let|Can|Could|Will|Do|Is|Are)\b")


def _ampm(m):
    out = m.group("h")
    if m.group("m"):
        out += ":" + m.group("m")
    out += " " + m.group("ap").lower() + "m"
    end = m.group("end")
    if end and m.group("dot"):  # the "." of "p.m.", unless it ends here too
        rest = m.string[m.end():]
        if rest.strip() and not _NEW_SENTENCE.match(rest):
            end = ""
    return out + end


def _money_pounds(text):
    """"15 pounds" is money only when the sentence says so."""
    return bool(re.search(
        r"\b(cost|costs|price|priced|paid|pay|fee|fees|ticket|tickets|charge|"
        r"charged|charges|worth|spent|salary|fine|rent|bill|refund|sterling|"
        r"loan|deposit)\b", text, re.IGNORECASE)) and not re.search(
        r"\b(weigh|weighs|weighed|weight|heavy|lost|lose|gain|gained|kilos?)\b",
        text, re.IGNORECASE)


_SCALE = r"(?:lakhs?|crores?|million|billion|thousand)"
_MONEY_AFTER = re.compile(
    r"(?<![\w.,$\u20b9\u20ac\u00a3])(?P<amount>" + _NUM + r"(?:[ ]" + _SCALE
    + r"(?:[ ]" + _NUM + r"(?:[ ](?:lakhs?|thousand))?)?)?)"
    r"[ ](?P<cur>rupees?|dollars?|euros?|pounds)\b"
    r"(?![ ](?:in|to|into)[ ](?:rupees?|dollars?|euros?|pounds)\b)",
    re.IGNORECASE)
_RS = re.compile(r"\bRs\.?[ ]?(?=\d)", re.IGNORECASE)
_RUPEES_FIRST = re.compile(
    r"(?<!\d )\brupees[ ](?=" + _NUM + r"\b(?![ ](?:paise|paisa)\b))",
    re.IGNORECASE)
_PAISE = re.compile(
    r"(?P<sym>[$\u20b9])(?P<n>\d+(?:,\d+)*)[ ](?:and[ ])?(?P<p>\d{1,2}|"
    + _SMALL_WORDS + r")[ ](?P<unit>paise|paisa|cents?)\b", re.IGNORECASE)
_RUPEE_AMOUNT = re.compile(r"\u20b9(\d{4,}|\d{1,3}(?:,\d{3})+)(?![\d,])")
_GLUED = re.compile(r"(?<=[a-z]{2})(?=[$\u20b9\u20ac\u00a3]\d)")


def _money_after(m):
    amount = m.group("amount")
    before = m.string[:m.start()]
    cur = m.group("cur").lower()
    # A range ("20 to 30 rupees") can't take one sign.
    if re.search(r"\d[ ]?(?:to|and|or|-)[ ]?$", before):
        return m.group(0)
    if cur == "pounds" and not _money_pounds(m.string):
        return m.group(0)
    symbol = _CURRENCY[cur]
    pieces = re.findall(r"(" + _NUM + r")(?:[ ](" + _SCALE + r"))?", amount)
    if len(pieces) > 1:  # "1 crore 20 lakh", "1 lakh 10,000"
        total = 0.0
        for number, scale in pieces:
            key = scale.lower() if scale else ""
            total += float(number.replace(",", "")) * (
                1000 if key == "thousand" else _SCALES.get(key, 1))
        top = pieces[0][1].lower()
        base = total / _SCALES.get(top, 1000)
        if top.startswith("crore") and round(base, 2) == base:
            amount = f"{base:g} {top}"
        else:
            amount = _indian_group(round(total))
    return symbol + amount


def _paise(m):
    rupee = m.group("sym") == "\u20b9"
    if rupee == m.group("unit").lower().startswith("cent"):
        return m.group(0)
    p = m.group("p").lower()
    value = _SMALL.index(p) if p in _SMALL else int(p)
    return f"{m.group('sym')}{m.group('n')}.{value:02d}"


def _sign_before(m):
    n = m.group("n").lower()
    if n in _SMALL:
        n = str(_SMALL.index(n))
    return _SIGN_NAMES[m.group("name").lower()] + n


def _minus(m):
    # "ten minus three degrees" is a subtraction, not a temperature.
    before = m.string[: m.start()].split()
    last = before[-1].lower() if before else ""
    if last[-1:].isdigit() or last in _UNITS or last in _TENS:
        return m.group(0)
    n = m.group(1).lower()
    return "-" + (str(_SMALL.index(n)) if n in _SMALL else n)


# A time the voice model wrote as one number: "at 415 tomorrow".
_BLOB = r"(?P<h>1[0-2]|[1-9])(?P<m>[0-5][05])"
_BLOB_AMPM = re.compile(
    r"\b(?P<lead>(?:at|by|till|until|from|around|before|after)[ ])"
    r"(?P<h>1[0-2])(?P<m>[0-5]\d)(?=[ ]?[ap]\.?m(?![A-Za-z])"
    r"(?!\.?[ ](?:road|street|marg|lane)\b))",
    re.IGNORECASE)
_BLOB_DAY = re.compile(
    r"\b(?P<lead>(?:at|by)[ ])" + _BLOB + r"(?=[ ](?:tomorrow|today|tonight|"
    r"sharp|on[ ](?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday))\b)",
    re.IGNORECASE)
_BLOB_ALARM = re.compile(
    r"\b(?P<lead>alarm[ ](?:for|at)[ ])" + _BLOB
    + r"(?=\s*(?:$|[.!?,])|[ ](?:tomorrow|today|tonight|sharp|please)\b)",
    re.IGNORECASE)
_TIMED = re.compile(
    r"\b(?:meeting|train|flight|bus|lunch|dinner|breakfast|call|alarm|leaves?|"
    r"departs|arrives|class|interview|appointment|party|function|ceremony)\b",
    re.IGNORECASE)
_PRICED = re.compile(
    r"\b(?:price[ds]?|cost[s]?|fare|rate|score|index|rupees?|dollars?)\b|[$\u20b9]",
    re.IGNORECASE)
_OUT_OF_HUNDRED = re.compile(
    r"\b(?P<lead>\d+(?:\.\d+)?(?:[ ](?:marks|points))?[ ]out[ ]of[ ])hundred\b"
    r"(?![ ](?:and|thousand|rupees?|dollars?|[a-z]+[ ]notes?)\b)",
    re.IGNORECASE)
# "dated the 23rd, March 2025": the comma is the voice model's pause.
_DATE_COMMA = re.compile(
    r"\b(?P<lead>(?:dated|on|is|from|by)[ ](?:the[ ])?\d{1,2}(?:st|nd|rd|th)),"
    r"(?=[ ](?:January|February|March|April|May|June|July|August|September|"
    r"October|November|December)[ ](?:19|20)\d\d\b)")
_FLAT_LETTER = re.compile(
    r"\b(?P<lead>(?:flat|door|house|plot)(?:[ ](?:number|no\.?))?[ ]\d{1,4})[ ]"
    r"(?=(?-i:[B-H])(?:$|[,.;!?]))", re.IGNORECASE)


def _times(text):
    def clock(m):
        return f"{m.group('lead')}{m.group('h')}:{m.group('m')}"

    def timed(m):
        sentence = (re.split(r"[.!?]\s", m.string[: m.start()])[-1]
                    + re.split(r"[.!?](?:\s|$)", m.string[m.start():])[0])
        if _TIMED.search(sentence) and not _PRICED.search(sentence):
            return clock(m)
        return m.group(0)

    text = _BLOB_AMPM.sub(clock, text)
    text = _BLOB_ALARM.sub(clock, text)
    return _BLOB_DAY.sub(timed, text)


def _written_forms(text):
    """The written form of what stands around a number: signs, currency
    after digits the voice model wrote, percent, decades, times. Never a
    different amount, never a currency that wasn't said."""
    text = _SIGN_BEFORE.sub(_sign_before, text)
    text = _PERCENT_SIGN.sub(r"\1%", text)
    text = _PERCENT_AFTER.sub(r"\1%", text)
    text = _MINUS.sub(_minus, text)
    text = _DECADE.sub(lambda m: m.group("lead") + m.group("gap") + {
        "nineteen": "19", "twenty": "20"}.get(m.group("c").lower(), m.group("c"))
        + _DECADES[m.group("d").lower()] + "s", text)
    text = _MONEY_AFTER.sub(_money_after, text)
    text = _RS.sub("\u20b9", text)
    text = _RUPEES_FIRST.sub("\u20b9", text)
    text = _PAISE.sub(_paise, text)
    text = _RUPEE_AMOUNT.sub(
        lambda m: "\u20b9" + _indian_group(int(m.group(1).replace(",", ""))), text)
    text = _GLUED.sub(" ", text)
    text = _OUT_OF_HUNDRED.sub(r"\g<lead>100", text)
    text = _FLAT_LETTER.sub(r"\g<lead>", text)
    text = _DATE_COMMA.sub(r"\g<lead>", text)
    return _AMPM.sub(_ampm, _times(text))
