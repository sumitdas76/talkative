"""
English number words spoken inside Hindi ("थ्री पॉइंट फोर परसेंट", "two point
045"), in either script. Digits only when the words make one clear number: a
decimal with "point", a percent, money, a measure, or ten or more of a
counted thing. Anything else ("two five times", "वन ऑफ़ दी", "x टू द पावर टू")
stays as spoken; a wrong number is the worst failure.
"""

from . import numbers
from .lexicon import loan_key
from .roman import plain
from .tokens import joined, merge


def _values(names, devanagari):
    out = {}
    for value, spellings in zip(names.split(), devanagari.split("|")):
        name, n = value.split("=")
        out[name] = int(n)
        for spelling in spellings.split():
            out[plain(spelling)] = int(n)
    return out


_EN = _values(
    "zero=0 one=1 two=2 three=3 four=4 five=5 six=6 seven=7 eight=8 nine=9 ten=10 eleven=11 twelve=12 "
    "thirteen=13 fourteen=14 fifteen=15 sixteen=16 seventeen=17 eighteen=18 nineteen=19 twenty=20 thirty=30 "
    "forty=40 fifty=50 sixty=60 seventy=70 eighty=80 ninety=90",
    "ज़ीरो जीरो|वन|टू|थ्री|फोर फ़ोर|फाइव फ़ाइव|सिक्स|सेवन सेवेन|एट ऐट एइट|नाइन|टेन|इलेवन|ट्वेल्व ट्वेल्थ़|थर्टीन|"
    "फोर्टीन फ़ोर्टीन|फिफ्टीन फ़िफ़्टीन|सिक्सटीन|सेवनटीन|एटीन|नाइनटीन|ट्वेंटी ट्वेन्टी|थर्टी|फोर्टी फ़ोर्टी|"
    "फिफ्टी फ़िफ़्टी|सिक्सटी|सेवेंटी सेवनटी|एटी ऐटी|नाइंटी नाइनटी")
_SCALES = {plain(k): v for k, v in (("hundred", 100), ("हंड्रेड", 100), ("thousand", 1000), ("थाउजेंड", 1000),
                                     ("थाउजैंड", 1000),
                                     ("थाउज़न्ड", 1000), ("थाउज़ेन्ड", 1000), ("थाउजंड", 1000),
                                     ("थाउज़ैन्ड", 1000), ("थाउसेंड", 1000), ("थाउसैंड", 1000),
                                     ("हन्ड्रेड", 100), ("हंड्रड", 100), ("हन्ड्रड", 100))}


# Other spellings a model uses, matched loosely (short and long vowels, nukta).
_SPELLED = {loan_key(w): spoken for spoken, names in (x.split("=") for x in (
    "इलेवन=इलेवेन,एलेवन,इलेभेन ट्वेल्व=ट्वेल्भ थर्टीन=थर्टिन फिफ्टीन=फिफ्टिन,फिफ्टीन सिक्सटीन=सिक्सटिन,सिक्स्टीन "
    "सेवनटीन=सेवनटिन,सेवेंटीन,सेवंटीन एटीन=एट्टीन नाइनटीन=नाइनटिन,नाइन्टीन,नायन्टीन,नाइंटीन ट्वेंटी=ट्वेंटि,ट्वंटी,ट्वेनटी "
    "थर्टी=थर्टि,थर्ट्टी फोर्टी=फोर्टि,फॉर्टी फिफ्टी=फिफ्टि सिक्सटी=सिक्सटि,सिक्स्टी सेवेंटी=सेवंटी,सेवन्टी "
    "एटी=एट्टी,एइटी नाइंटी=नाइन्टी,नायंटी,नायन्टी,नाइनटि").split()) for w in names.split(",")}


def _spellings(words):
    """The number names in the one spelling the rules below know."""
    for w in words:
        if not w.done and not w.dev.isascii() and w.p not in _EN:
            w.dev = _SPELLED.get(loan_key(w.dev), w.dev)


def _set(text):
    return {plain(w) for w in text.split()}


_POINT = _set("point पॉइंट पोइंट प्वाइंट पॉईंट")
_AND = _set("and एंड")
# "to" and "for" sound like numbers: after these they are not.
_BEFORE_TO = _set("equal equals equivalent इक्वल इक्विवालेंट इक्विवालेन इक्विवेलेंट अप up convert कन्वर्ट into इनटू "
                  "इन्टू going गोइंग rounded round")
_HOMOPHONES = _set("टू फोर")
# Counted things: digits from ten up.
_COUNTED = _set("month months year years day days week weeks hour hours minute minutes second seconds people "
                "मंथ मंथ्स ईयर ईयर्स इयर इयर्स डे डेज़ वीक वीक्स आवर्स मिनट मिनट्स सेकंड सेकंड्स पीपल "
                "महीने महीना साल सालों वर्ष वर्षों वर्षीय दिन दिनों हफ़्ते घंटे लोग लोगों "
                "countries country students employees kilometers kilometres")
# "point ... one year" may be "point ..., in one year" with the "in" lost, and
# the same for "two years": such a number stays in words.
_TIMED = _COUNTED | _set("times बार टाइम्स ईयर्स")
# After a singular (or a Hindi noun, which doesn't say), "twenty one" may be
# "twenty" and "one year".
_SINGULAR = _set("year month day week hour minute second ईयर इयर मंथ डे वीक आवर")
_HINDI_UNIT = _set("साल वर्ष महीने महीना दिन हफ़्ते घंटे लोग बार")
_FOR = plain("फॉर")
_JOB = _set("job जॉब duty ड्यूटी shift शिफ्ट office ऑफिस ऑफ़िस")
_PHONE = _set("आईफोन iphone iPhone आईपैड ipad iPad")
_MODEL = {plain(k): v for k, v in (("प्रो", "Pro"), ("मैक्स", "Max"), ("प्लस", "Plus"), ("मिनी", "mini"))}
_TIMES = {plain(k): v for k, v in (("डबल", 2), ("ट्रिपल", 3), ("double", 2), ("triple", 3))}
_CUE = _set("number नंबर नम्बर otp ओटीपी pin पिन code कोड flat फ्लैट room रूम extension एक्सटेंशन")
_HINDI = {}
for _name, _n in numbers.SMALL.items():
    _HINDI.setdefault(_n, _name)
_SPOKEN = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_YEAR_CUE = _set("में साल year सन in जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर")
# After these, "twenty twenty" is the cricket format or a count, not a year.
_NOT_YEAR = (_set("match matches cricket cup world series league format मैच क्रिकेट कप वर्ल्ड सीरीज़ लीग फॉर्मेट "
                  "month months day days week weeks hour hours minute minutes second seconds years people times "
                  "मंथ मंथ्स डे डेज़ वीक आवर्स मिनट मिनट्स सेकंड पीपल टाइम्स ईयर्स महीने महीना दिन हफ़्ते घंटे लोग बार")
             | numbers._MONEY | numbers._PERCENT | numbers._UNITS
             | _set("rupees rupee रूपीज़ रुपीज़ डॉलर डॉलर्स dollars dollar percent"))
_MONEY = numbers._MONEY | _set("rupees rupee रूपीज़ रुपीज़ डॉलर डॉलर्स dollars dollar")


def _kind(word):
    """"en", "hi", "digits" or "scale" for a word that can be part of a number."""
    if word.every is not None:
        return None
    if word.dev.isascii() and word.dev.isdigit():
        return "digits"
    p = word.p.lower()
    if p in _EN:
        return "en"
    if p in _SCALES:
        return "scale"
    if word.p in numbers.SMALL:
        return "hi"
    return None


def _whole(ps):
    """The number the English words `ps` make, else None. "two five" and
    "nineteen ninety" are two numbers."""
    total = i = 0
    n = len(ps)
    thousands = False
    while i < n:
        chunk = 0
        if i + 1 < n and _EN.get(ps[i], 0) in range(1, 10) and _SCALES.get(ps[i + 1]) == 100:
            chunk, i = _EN[ps[i]] * 100, i + 2
            if i + 1 < n and ps[i] in _AND:
                i += 1
        if i < n and ps[i] in _EN:
            value = _EN[ps[i]]
            if not value and n > 1:
                return None
            chunk, i = chunk + value, i + 1
            if value >= 20 and i < n and _EN.get(ps[i], 0) in range(1, 10):
                chunk, i = chunk + _EN[ps[i]], i + 1
        elif not chunk:
            return None
        if i < n and _SCALES.get(ps[i]) == 1000 and not thousands and chunk:
            total, chunk, i, thousands = chunk * 1000, 0, i + 1, True
        elif i != n:
            return None
        total += chunk
    return total if n else None


def _number(words):
    """An integer from a run of number words (one language), else None."""
    if len(words) == 1:
        kind = _kind(words[0])
        if kind == "digits":
            return int(words[0].dev)
        if kind == "hi":
            return numbers.SMALL[words[0].p]
    return _whole([w.p.lower() for w in words])


def _run(words, i):
    """End of the run of number words that starts at i."""
    end = i
    while end < len(words) and (end == i or joined(words[end - 1], words[end])):
        if _kind(words[end]) or (end > i and words[end].p.lower() in _AND and _SCALES.get(words[end - 1].p.lower())):
            end += 1
        else:
            break
    return end


def _after(words, end):
    """The word after position end-1 if no punctuation stands between."""
    if 0 < end < len(words) and joined(words[end - 1], words[end]):
        return words[end].p.lower()
    return ""


# A decimal followed by this may have lost its last digit, a "four" the
# model wrote as "for".
_CUT_SHORT = _set("फॉर")


def _digit_next(words, end):
    """True when the word after words[end] is one more digit."""
    if end + 1 >= len(words) or not joined(words[end], words[end + 1]):
        return False
    after = words[end + 1]
    kind = _kind(after)
    if kind == "digits":
        return True
    if kind == "hi":
        return numbers.SMALL[after.p] < 10
    return kind == "en" and _EN[after.p.lower()] < 10


def _decimals(words, i):
    """(digits after the point, end) read digit by digit from i, or None."""
    end = i
    digits, tens = "", False
    while end < len(words) and joined(words[end - 1], words[end]):
        word = words[end]
        kind = _kind(word)
        if word.p == _FOR and digits and _digit_next(words, end):
            digits, end = digits + "4", end + 1  # "zero for nine": four
            continue
        if kind == "digits":
            digits += word.dev
        elif kind in ("en", "hi"):
            value = numbers.SMALL[word.p] if kind == "hi" else _EN[word.p.lower()]
            # "five टू eight percent" may be a range: "to" is the digit after a
            # zero, or with two digits before it and one after; "for" unless
            # the number just stops there
            if word.p in _HOMOPHONES and digits and digits[-1] != "0":
                four = value == 4 and (_digit_next(words, end) or _after(words, end + 1) in numbers._PERCENT)
                if not (four or (value == 2 and len(digits) > 1 and _digit_next(words, end))):
                    return None
            if value < 10:
                digits += str(value)
            elif not digits and value < 100:  # "point twenty five"
                tens = True
                if value >= 20 and _EN.get(_after(words, end + 1), 0) in range(1, 10):
                    value, end = value + _EN[_after(words, end + 1)], end + 1
                digits = str(value)
                end += 1
                break
            else:
                return None
        else:
            break
        end += 1
    if not digits:
        return None
    # a second "point", or more numbers after "twenty five": not one number
    after = _after(words, end)
    last = words[end - 1]
    if after in _TIMED and _kind(last) in ("en", "hi"):
        one = (numbers.SMALL.get(last.p) or _EN.get(last.p.lower())) == 1
        if one or len(digits) > 1:
            return None
    if after in _POINT or after in _CUT_SHORT or (tens and end < len(words) and joined(words[end - 1], words[end])
                                        and _kind(words[end])):
        return None
    return digits, end


def _write(words, start, end, text):
    numbers._replace(words, start, end, text)
    return start + 1


def _decimal_at(words, i):
    """words[i] is "point". Rewrites the decimal around it; returns where to
    carry on, or None when nothing was done."""
    found = _decimals(words, i + 1)
    if not found:
        return None
    digits, end = found
    start = i
    while start and joined(words[start - 1], words[start]) and _kind(words[start - 1]):
        start -= 1
    if start < i - 1 and words[start].p in _HOMOPHONES and start and words[start - 1].p.lower() in _BEFORE_TO:
        start += 1
    percent = _after(words, end) in numbers._PERCENT
    if start < i:
        whole = _number(words[start:i])
        if whole is None:
            return None
        english = any(_kind(w) in ("en", "digits") for w in words[start:end]) or words[i].p.lower() == "point"
        if not english:
            return None  # all Hindi: the Hindi rules do it
    else:
        # no whole part: only when it can't be "the point is, one ..."
        written = _kind(words[i + 1])
        leading = (written == "digits" and len(words[i + 1].dev) > 1 and words[i + 1].dev[0] == "0") or (
            written == "en" and _EN[words[i + 1].p.lower()] == 0 and len(digits) > 1)
        # not "point six percent": a lost "eight" would make it 0.6%
        if not leading:
            return None
        whole = 0
    text = f"{whole}.{digits}"
    if percent:
        return _write(words, start, end + 1, text + "%")
    return _write(words, start, end, text)


def _split_count(words, start, end, after):
    """"twenty one year": maybe two numbers."""
    last = words[end - 1]
    if end - start < 2 or _kind(last) not in ("en", "hi"):
        return False
    value = numbers.SMALL.get(last.p) if _kind(last) == "hi" else _EN[last.p.lower()]
    return 0 < value < 10 and (after in _SINGULAR or (value == 1 and after in _HINDI_UNIT))


def _office_hours(words):
    """"नाइन टू फाइव जॉब": 9 to 5."""
    for i in range(len(words) - 3):
        a, to, b, job = words[i:i + 4]
        if (to.p == plain("टू") or to.dev.lower() == "to") and job.p.lower() in _JOB and all(
                _kind(w) in ("en", "digits") for w in (a, b)) and all(joined(words[k], words[k + 1]) for k in range(i, i + 3)):
            first, second = _number([a]), _number([b])
            if first and second and first <= 12 and second <= 12:
                a.every, b.every, to.latin = str(first), str(second), "to"
                a.locked = b.locked = to.locked = True


def _phone_models(words):
    """"आईफोन सिक्सटीन प्रो मैक्स": iPhone 16 Pro Max."""
    i = 0
    while i < len(words) - 1:
        if words[i].p in _PHONE or words[i].dev.lower() == "iphone":
            start = i + 1
            end = _run(words, start)
            value = _number(words[start:end]) if end > start and joined(words[i], words[start]) else None
            if value and value < 30:
                _write(words, start, end, str(value))
                k = start + 1
                while k < len(words) and words[k].p in _MODEL and joined(words[k - 1], words[k]):
                    words[k].latin, words[k].locked = _MODEL[words[k].p], True
                    k += 1
        i += 1


def _years(words):
    """"ट्वेंटी ट्वेंटी सिक्स" is 2026, "नाइनटीन नाइंटी नाइन" 1999."""
    i = 0
    while i + 1 < len(words):
        century = _EN.get(words[i].p.lower()) if _kind(words[i]) == "en" else None
        second = _EN.get(words[i + 1].p.lower()) if _kind(words[i + 1]) == "en" else None
        if century not in (19, 20) or second is None or second < 10 or not joined(words[i], words[i + 1]):
            i += 1
            continue
        end = i + 2
        if second >= 20 and end < len(words) and joined(words[end - 1], words[end]) and _kind(words[end]) == "en" \
                and 0 < _EN[words[end].p.lower()] < 10:
            second, end = second + _EN[words[end].p.lower()], end + 1
        after = _after(words, end)
        before = words[i - 1].p.lower() if i and joined(words[i - 1], words[i]) else ""
        alone = not (i and joined(words[i - 1], words[i]) and _kind(words[i - 1])) and not (
            end < len(words) and joined(words[end - 1], words[end]) and _kind(words[end])) and after not in _POINT
        # "twenty thirty" and "nineteen twenty" may be a range: a year word decides
        ranged = (century == 19 and second == 20) or (century == 20 and second >= 30 and not second % 10)
        if (alone and after not in _NOT_YEAR and not (end < len(words) and words[end].every == "BHK")
                and (not ranged or after in _YEAR_CUE or before in _YEAR_CUE or _after(words, end + 1) == plain("दशक"))):
            _write(words, i, end, str(century * 100 + second))
            i += 1
            continue
        i = end


_OLD_YEAR_BEFORE = _set("सन year") | numbers.MONTHS


def _old_years(words):
    """"सन फिफ्टीन ट्वेंटी सेवन" is 1527: only when a year word or a month
    stands before it, and nothing else that counts around it."""
    i = 1
    while i + 1 < len(words):
        century = _EN.get(words[i].p.lower()) if _kind(words[i]) == "en" else None
        end = _run(words, i)
        rest = _whole([w.p.lower() for w in words[i + 1:end]]) if century in range(11, 19) and end > i + 1 else None
        if rest and 10 <= rest < 100 and joined(words[i - 1], words[i]) \
                and words[i - 1].p.lower() in _OLD_YEAR_BEFORE and _after(words, end) not in _NOT_YEAR | _POINT:
            _write(words, i, end, str(century * 100 + rest))
        i += 1


def _tens_before_scale(words):
    """"फिफ्टी हज़ार" is पचास हज़ार: the Hindi rules write it from there."""
    i = 0
    while i < len(words):
        end = _run(words, i)
        if end > i and _kind(words[i]) == "en" and _after(words, end) in numbers.SCALES \
                and _after(words, end) != plain("सौ") and not (
                    i and joined(words[i - 1], words[i]) and (_kind(words[i - 1]) or words[i - 1].p.lower() in _POINT)):
            value = _whole([w.p.lower() for w in words[i:end]])
            if value and 10 <= value < 100:
                merge(words, i, end - i, _HINDI[value])
                end = i + 1
        i = max(end, i + 1)


def _cued(words, start):
    """A word shortly before says a number to copy follows."""
    k = start - 1
    while k >= 0 and k >= start - 3 and joined(words[k], words[k + 1]):
        if words[k].p.lower() in _CUE or (words[k].every or "").lower() in _CUE:
            return True
        k -= 1
    return False


def _digit(word):
    """The digit a word of a spelled-out number stands for."""
    if word.every is not None:
        return None
    if word.p == _FOR:
        return 4
    kind = _kind(word)
    if kind == "en":
        value = _EN[word.p.lower()]
        return value if value < 10 else None
    return None


def _digit_runs(words):
    """"नाइन एट सेवन ...": a phone number, code or PIN read digit by digit.
    Six digits or more always, four or five only after a word like "OTP". A
    shorter or uncued run of three or more is left as English words."""
    i = 0
    while i < len(words):
        digits, run, times, end = "", [], 1, i
        while end < len(words) and (end == i or joined(words[end - 1], words[end])):
            value = _digit(words[end])
            if words[end].p.lower() in _TIMES and end + 1 < len(words) and joined(words[end], words[end + 1]) \
                    and _digit(words[end + 1]) is not None:
                times = _TIMES[words[end].p.lower()]
            elif value is not None and not (words[end].p == _FOR and not digits):
                digits += str(value) * times
                run.append((end, value))
                times = 1
            else:
                break
            end += 1
        if len(digits) < 3:
            i = max(end, i + 1)
            continue
        start = i
        while words[end - 1].p == _FOR:  # a last "for" is "for"
            end, digits, run = end - 1, digits[:-1], run[:-1]
        if words[start].p in _HOMOPHONES and start and words[start - 1].p.lower() in _BEFORE_TO:
            start, digits, run = start + 1, digits[1:], run[1:]
        after = _after(words, end)
        # part of a bigger number, a decimal or a measure: not a digit string
        part = (start and joined(words[start - 1], words[start]) and (
            _kind(words[start - 1]) or words[start - 1].p.lower() in _POINT)) or (
            end < len(words) and joined(words[end - 1], words[end]) and (
                _kind(words[end]) or words[end].every == "BHK")) or after in _POINT or after in numbers._PERCENT
        if not part and (len(digits) >= 6 or (len(digits) >= 4 and _cued(words, start))):
            _write(words, start, end, digits)
            end = start + 1
        elif len(digits) >= 3:
            for k, value in run:
                words[k].latin = _SPOKEN[value]
        i = max(end, i + 1)


def format_english(words):
    _spellings(words)
    _tens_before_scale(words)
    _office_hours(words)
    _phone_models(words)
    i = 0
    while i < len(words):
        if words[i].p.lower() in _POINT and not words[i].done:
            done = _decimal_at(words, i)
            if done is not None:
                i = done
                continue
        i += 1
    _years(words)
    _old_years(words)
    _digit_runs(words)
    i = 0
    while i < len(words):
        if _kind(words[i]) not in ("en", "scale"):
            i += 1
            continue
        start, end = i, _run(words, i)
        # "हज़ार" and other Hindi around it: leave the run alone
        if start and joined(words[start - 1], words[start]) and (
                _kind(words[start - 1]) or words[start - 1].p in numbers.SCALES or words[start - 1].p.lower() in _POINT):
            i = end
            continue
        if words[start].p in _HOMOPHONES and start and words[start - 1].p.lower() in _BEFORE_TO:
            start += 1
        value = _number(words[start:end]) if start < end else None
        after = _after(words, end)
        if value is not None and after not in _POINT and not _split_count(words, start, end, after):
            single = end - start == 1
            if after in numbers._PERCENT:
                _write(words, start, end + 1, f"{value}%")
            elif value and end < len(words) and joined(words[end - 1], words[end]) and (
                    words[end].every == "BHK" or after == "bhk"):
                _write(words, start, end, str(value))
            elif after in _MONEY and after not in _set("डॉलर डॉलर्स dollars dollar") and not (single and value == 1):
                _write(words, start, end + 1, "₹" + numbers._indian(value))
            elif ((after in numbers._UNITS and value > 1) or (value >= 10 and (after in _COUNTED or after in _MONEY))
                  or (value >= 2000 and end - start > 1)):  # "thirty five thousand"
                _write(words, start, end, numbers._indian(value) if value >= 10_000 else str(value))
        i = max(end, i + 1)
