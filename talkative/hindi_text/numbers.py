"""
Numbers: digits for money, times, dates, phone numbers, percent, units and
counts from 10 up; words for one to nine as plain counts. Two number words
side by side that don't make one number ("दो चार", "नौ दो ग्यारह",
"उन्नीस बीस") are an expression and stay as spoken.
"""
# ruff: noqa: SIM905  (word lists read better as one string)

import re
from fractions import Fraction

from .roman import plain
from .tokens import joined, merge

_SMALL_TABLE = """
0 शून्य जीरो
1 एक
2 दो
3 तीन
4 चार
5 पाँच पांच
6 छह छः छे
7 सात
8 आठ
9 नौ
10 दस
11 ग्यारह
12 बारह
13 तेरह
14 चौदह
15 पंद्रह पन्द्रह
16 सोलह
17 सत्रह
18 अठारह
19 उन्नीस
20 बीस
21 इक्कीस
22 बाईस
23 तेईस
24 चौबीस
25 पच्चीस
26 छब्बीस
27 सत्ताईस
28 अट्ठाईस अठाईस
29 उनतीस उन्तीस
30 तीस
31 इकतीस इकत्तीस
32 बत्तीस
33 तैंतीस तेंतीस
34 चौंतीस
35 पैंतीस
36 छत्तीस
37 सैंतीस
38 अड़तीस
39 उनतालीस उन्तालीस
40 चालीस
41 इकतालीस
42 बयालीस
43 तैंतालीस
44 चवालीस चौवालीस
45 पैंतालीस
46 छियालीस
47 सैंतालीस
48 अड़तालीस
49 उनचास
50 पचास
51 इक्यावन
52 बावन
53 तिरपन
54 चौवन
55 पचपन
56 छप्पन
57 सत्तावन
58 अट्ठावन
59 उनसठ
60 साठ
61 इकसठ
62 बासठ
63 तिरसठ
64 चौंसठ
65 पैंसठ
66 छियासठ
67 सड़सठ सरसठ
68 अड़सठ
69 उनहत्तर
70 सत्तर
71 इकहत्तर
72 बहत्तर
73 तिहत्तर
74 चौहत्तर
75 पचहत्तर पिचहत्तर
76 छिहत्तर
77 सतहत्तर सतत्तर
78 अठहत्तर
79 उनासी उन्नासी उन्यासी उनयासी
80 अस्सी
81 इक्यासी
82 बयासी
83 तिरासी
84 चौरासी
85 पचासी
86 छियासी
87 सत्तासी
88 अट्ठासी
89 नवासी
90 नब्बे
91 इक्यानवे
92 बानवे
93 तिरानवे
94 चौरानवे
95 पचानवे पंचानवे
96 छियानवे
97 सत्तानवे
98 अट्ठानवे
99 निन्यानवे
6 छ
12 बाराह
15 पंदरह
17 सतरह सत्तरह
18 अट्ठारह अठ्ठारह
19 उनीस
21 इक्किस इकीस
22 बाइस
23 तेइस
26 छब्बिस
28 अट्ठाइस अठ्ठाईस
33 तैतीस
37 सैतीस
39 उनचालीस
44 चौआलीस
45 पैतालीस
46 छयालीस
49 उन्चास
54 चउवन
57 सतावन
58 अठावन
87 सतासी
88 अठासी अट्ठासी
89 नव्वासी
91 इक्यानबे
92 बानबे
93 तिरानबे
94 चौरानबे
95 पंचानबे पचानबे
96 छियानबे
97 सत्तानबे
98 अट्ठानबे
99 निन्यानबे
73 तिहतर
74 चौहतर
75 पचहतर पिछहत्तर पिछत्तर पिचत्तर पचत्तर पछत्तर पिचहतर
76 छियत्तर छिहतर
15 पंदरा
21 एककीस इककीस
31 एकत्तीस एकतीस
40 चालिस
94 चौरानवें
78 अठत्तर अट्ठहत्तर अठहतर अट्ठतर
"""


def _words(text):
    return {plain(w) for w in text.split()}


SMALL = {plain(w): int(line.split()[0])
         for line in _SMALL_TABLE.strip().splitlines() for w in line.split()[1:]}
SCALES = {plain("सौ"): 100, plain("हज़ार"): 1000, plain("लाख"): 100_000, plain("करोड़"): 10_000_000}
_WHOLE_FRACTION = {plain("डेढ़"): Fraction(3, 2), plain("ढाई"): Fraction(5, 2)}
_PART_FRACTION = {plain("साढ़े"): Fraction(1, 2), plain("साडे"): Fraction(1, 2), plain("सवा"): Fraction(1, 4),
                  plain("पौने"): Fraction(-1, 4)}
_REPEAT = {plain("डबल"): 2, plain("ट्रिपल"): 3}
# English number words, only before "बजे" ("टू बजे").
_EN_HOURS = {plain(w): n for n, w in enumerate("टू थ्री फ़ोर फ़ाइव सिक्स सेवन एट नाइन टेन".split(), 2)}
_EN_DIGITS = _words("वन टू थ्री फोर फ़ोर फाइव फ़ाइव सिक्स सेवन एट ऐट नाइन")
_NUMBERISH = set(SMALL) | set(SCALES) | set(_WHOLE_FRACTION) | set(_PART_FRACTION) | set(_REPEAT)

_PERCENT = _words("percent परसेंट परसेन्ट पर्सेंट प्रतिशत फ़ीसदी")
_MONEY = _words("रुपये रुपए रुपया रूपये रूपए रूपया रुपयों रुपैए रुपैये रुपैया रुपिए रुपिये रुपियाँ रुपईया")
_BAJE = _words("बजे")
# "साढ़े पाँच बचे", "शाम पाँच बचे": a model's "बजे". "पाँच बचे हैं" (five are
# left) has neither.
_BACHE = plain("बचे")
_CLOCK = _words("साढ़े साडे सवा पौने")
_DAYPART = _words("सुबह शाम रात दोपहर")
_BAJKAR = _words("बजकर")
_MINUTE = _words("मिनट")
MONTHS = _words("जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर सितम्बर अक्टूबर अक्तूबर नवंबर नवम्बर "
                "दिसंबर दिसम्बर")
_DATE = _words("तारीख़ तारीख")
_UNITS = _words("kg किलो किलोमीटर किलोग्राम ग्राम लीटर मिलीलीटर एमएल जीबी एमबी डिग्री इंच फ़ीट फुट सेंटीमीटर")
_BHK = _words("बीएचके BHK")
_YEAR_WORD = _words("साल सन वर्ष")
_NUMBER_WORD = _words("नंबर")
_IDIOM_AFTER = _words("आने आना")
_BEFORE_LONE = _words("लगभग क़रीब करीब तकरीबन सिर्फ़ केवल बस कुल पूरे मात्र और या तो भी ही "
                      "मुझे मुझको उसे उसको उन्हें आपको तुम्हें हमें मेरे उसके उनके आपके तुम्हारे हमारे इसके "
                      "को के का की से में ने पर पास बढ़कर घटकर")
_DECIMAL = re.compile(r"[0-9]+\.[0-9]+")
_POINT = _words("पॉइंट पोइंट दशमलव")


def _indian(n):
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head, *parts, tail])


def _show(value):
    if value.denominator == 1:
        return str(value.numerator)
    return f"{float(value):g}"


def parse(ps, lone_scale=False):
    """(value, number of scale words, scale of the last one) when the number
    words `ps` are one number, else None."""
    hundred = plain("सौ")
    # "सौ पचास रुपये" is a hundred or fifty, "पचास सौ लोग" fifty or a hundred
    # ("बीस सौ दस" is a year).
    if len(ps) == 2 and (
            (ps[0] in (hundred, plain("हज़ार")) and ps[1] in SMALL and SMALL[ps[1]] % 10 == 0)
            or (ps[1] == hundred and ps[0] in SMALL and SMALL[ps[0]] % 10 == 0 and SMALL[ps[0]] != 20)):
        return None
    total, i, ceiling, scales, last = Fraction(0), 0, 10 ** 12, 0, None
    while i < len(ps):
        p = ps[i]
        if p in _WHOLE_FRACTION:
            m, i = _WHOLE_FRACTION[p], i + 1
        elif p in _PART_FRACTION:
            i += 1
            if i < len(ps) and ps[i] in SMALL:
                m, i = SMALL[ps[i]] + _PART_FRACTION[p], i + 1
            elif i < len(ps) and ps[i] in SCALES:
                m = 1 + _PART_FRACTION[p]
            else:
                return None
        elif p in SMALL:
            m, i = Fraction(SMALL[p]), i + 1
        elif p in SCALES and lone_scale and i == 0 and SCALES[p] <= 1000:
            m = Fraction(1)
        else:
            return None
        if i < len(ps) and ps[i] in SCALES:
            scale = SCALES[ps[i]]
            # "हज़ार बारह सौ": 1000 to 1200
            if scale >= ceiling or (scales and m * scale >= ceiling):
                return None
            total += m * scale
            ceiling, last, scales, i = scale, scale, scales + 1, i + 1
        else:
            if i != len(ps) or (scales and (m >= ceiling or m.denominator != 1)):
                return None
            total += m
            last = None
    return total, scales, last


def _next(words, end):
    """The word after position end-1, if no punctuation stands between."""
    if end < len(words) and joined(words[end - 1], words[end]):
        return words[end].every if words[end].every in _BHK else words[end].p
    return ""


def _replace(words, start, end, text):
    w = merge(words, start, end - start)
    w.every = text
    w.locked = True
    return start + 1


def _digit_string(ps):
    digits, times = [], 1
    for p in ps:
        if p in _REPEAT:
            times = _REPEAT[p]
        elif p in SMALL and SMALL[p] < 10:
            digits.extend([str(SMALL[p])] * times)
            times = 1
        else:
            return None
    text = "".join(digits)
    if len(text) < 4:
        return None
    return text


def _bajkar(words, start, end, hour):
    """"बारह बजकर पाँच मिनट" -> 12:05, the minutes in words or already in
    digits; words[end] is "बजकर". None when it isn't a time."""
    m = stop = end + 1
    if _is_digits(words, m) and joined(words[end], words[m]):
        mins, stop = int(words[m].dev), m + 1
    else:
        while stop < len(words) and words[stop].p in SMALL and joined(words[stop - 1], words[stop]):
            stop += 1
        number = parse([w.p for w in words[m:stop]]) if stop > m else None
        mins = int(number[0]) if number else None
    if mins is None or mins >= 60 or _next(words, stop) not in _MINUTE:
        return None
    return _replace(words, start, stop + 1, f"{hour}:{mins:02d}")


def _is_digits(words, i):
    return 0 <= i < len(words) and words[i].dev.isascii() and words[i].dev.isdigit()


_LATIN_MONTHS = dict(zip(
    "january february march april may june july august september october november december".split(),
    "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split(), strict=True))


def _months(words):
    """"पाँच may 2015": a month Maya wrote in English letters, when a day or
    a year stands beside it ("may" and "march" are words too)."""
    for i, w in enumerate(words):
        month = _LATIN_MONTHS.get(w.dev.lower())
        if not month:
            continue
        day = i and joined(words[i - 1], w) and (
            words[i - 1].p in SMALL or (_is_digits(words, i - 1) and 1 <= int(words[i - 1].dev) <= 31))
        year = _is_digits(words, i + 1) and len(words[i + 1].dev) == 4 and joined(w, words[i + 1])
        if day or year:
            w.dev = month


_LATIN_SCALES = {"lakh": "लाख", "lakhs": "लाख", "crore": "करोड़", "crores": "करोड़"}
_BIG = _words("लाख करोड़")


def _figure(words, i):
    """The digits word i will be written as ("5", "1.67"), else ""."""
    shown = words[i].every or words[i].dev if 0 <= i < len(words) else ""
    return shown if re.fullmatch(r"[0-9]{1,2}|[0-9]+\.[0-9]+", shown) else ""


_EN_ONES = {plain(w): h for w, h in (x.split("=") for x in (
    "वन=एक टू=दो थ्री=तीन फोर=चार फ़ोर=चार फाइव=पाँच फ़ाइव=पाँच सिक्स=छह सेवन=सात एट=आठ ऐट=आठ नाइन=नौ टेन=दस "
    "one=एक two=दो three=तीन four=चार five=पाँच six=छह seven=सात eight=आठ nine=नौ ten=दस").split())}
_LONG_UNITS = _UNITS | _words("किलोमीटर्स मीटर मीटर्स kilometers kilometres kilometer kilometre km meters metres लोग लोगों people")


def _english_ones(words):
    """"थ्री लाख": one English digit before a Hindi scale."""
    for i in range(len(words) - 1):
        w, before = words[i], words[i - 1].p if i else ""
        if w.p in _EN_ONES and words[i + 1].p in _BIG and not w.done and before not in _EN_ONES \
                and before not in _POINT and before != "point" and joined(w, words[i + 1]):
            w.dev = _EN_ONES[w.p]


def _long_digits(words):
    """"300000 kilometers" -> 3,00,000. Only before a unit: elsewhere it may
    be a PIN code."""
    for i, w in enumerate(words):
        if re.fullmatch(r"[1-9][0-9]{4,8}", w.dev) and not w.done and _next(words, i + 1) in _LONG_UNITS:
            w.every, w.locked = _indian(int(w.dev)), True


def _latin_scales(words):
    """"पाँच lakh": Maya writes some of these in English letters."""
    for i, w in enumerate(words[1:], 1):
        scale = _LATIN_SCALES.get(w.dev.lower())
        if scale and joined(words[i - 1], w) and (
                words[i - 1].p in _NUMBERISH or _figure(words, i - 1)
                or (words[i - 1].p in _MONEY and _figure(words, i - 2))):
            w.dev = scale


def _big_money(words):
    """"1.67 लाख रुपये" with the figure already in digits: "₹1.67 लाख". Also
    "6.67 रुपये लाख", as a model may order it, unless more money follows."""
    for i in range(len(words) - 3, -1, -1):
        figure = _figure(words, i)
        if not figure or not joined(words[i], words[i + 1]) or not joined(words[i + 1], words[i + 2]):
            continue
        a, b = words[i + 1], words[i + 2]
        if a.p in _BIG and b.p in _MONEY:
            a.post = b.post
        elif a.p in _MONEY and b.p in _BIG and _next(words, i + 3) not in _MONEY:
            a.dev, a.post = b.dev, b.post
        else:
            continue
        del words[i + 2]
        words[i].every, words[i].locked = "₹" + figure, True


_CODE = _words("पिन ओटीपी कोड नंबर नम्बर पासवर्ड फ़ोन मोबाइल PIN OTP code number password phone mobile")


def _several(ps):
    """Lengths of the numbers in "दो हज़ार दो दो हज़ार पाँच" (2002 2005): two
    or more, each 1000 or over, and only one way to read them. Else None."""
    if len(ps) > 40:
        return None  # no one says that; it would take minutes
    ways = [[] for _ in range(len(ps) + 1)]
    ways[0] = [()]
    for end in range(1, len(ps) + 1):
        for start in range(end):
            number = parse(ps[start:end]) if ways[start] else None
            if number and number[0] >= 1000 and number[0].denominator == 1:
                ways[end] += [w + (end - start,) for w in ways[start]][:3]
    return ways[-1][0] if len(ways[-1]) == 1 and len(ways[-1][0]) > 1 else None


def _kilos(words):
    """"दो के जी" -> "दो kg"."""
    for i in range(len(words) - 2, 0, -1):
        if (words[i].p == plain("के") and words[i + 1].p == plain("जी") and joined(words[i], words[i + 1])
                and joined(words[i - 1], words[i]) and (words[i - 1].p in _NUMBERISH or _is_digits(words, i - 1))):
            merge(words, i, 2, "kg")


def _convert(words, start, end):
    """Rewrite the run of number words words[start:end]; returns where to
    carry on."""
    ps = [w.p for w in words[start:end]]
    after = _next(words, end)
    before = words[start - 1].p if start else ""
    money = after in _MONEY
    # "हज़ार रुपये" is ₹1,000 only when nothing before it could be its count:
    # not "कई हज़ार रुपये", nor a number the model misspelled.
    number = parse(ps, lone_scale=(money or after in _UNITS) and (
        not start or not joined(words[start - 1], words[start]) or before in _BEFORE_LONE))
    if number is None:
        lengths = _several(ps)
        if lengths:
            at = end
            for length in reversed(lengths):
                at -= length
                _convert(words, at, at + length)
            return start + len(lengths)
        # half a phone number in digits and half in words is worse than none
        english = before in _EN_DIGITS or after in _EN_DIGITS
        digits = None if english else _digit_string(ps)
        # "तीन चार पाँच छह महीने", "दो दो दो दो टॉफ़ी": counting, unless a code
        # was named just before.
        if digits and (digits in "123456789" or len(set(digits)) == 1) \
                and not _CODE & {w.p for w in words[max(0, start - 4):start]}:
            digits = None
        if digits:
            return _replace(words, start, end, digits)
        return end
    value, scales, last = number
    fraction = any(p in _WHOLE_FRACTION or p in _PART_FRACTION for p in ps)

    if after == _BACHE and not scales and 1 <= value < 25 and (ps[0] in _CLOCK or (
            before in _DAYPART and joined(words[start - 1], words[start]))):
        words[end].dev, after = "बजे", plain("बजे")
    if after in _BAJE and not scales and 1 <= value < 25:
        hour = int(value)
        minutes = int((value - hour) * 60)
        return _replace(words, start, end, f"{hour}:{minutes:02d}" if fraction else str(hour))
    if after in _BAJKAR and not scales and not fraction and 1 <= value <= 24:
        return _bajkar(words, start, end, int(value)) or end
    # "आठ पॉइंट पाँच"
    if after in _POINT and not scales and not fraction:
        stop = end + 1
        digits = []
        while stop < len(words) and joined(words[stop - 1], words[stop]) and SMALL.get(words[stop].p, 10) < 10:
            digits.append(str(SMALL[words[stop].p]))
            stop += 1
        if digits:
            text = f"{int(value)}.{''.join(digits)}"
            if _next(words, stop) in _PERCENT:
                return _replace(words, start, stop + 1, text + "%")
            return _replace(words, start, stop, text)
    if after in _PERCENT:
        return _replace(words, start, end + 1, _show(value) + "%")

    # "डेढ़ लाख", "2 करोड़": the scale stays a word.
    keeps_scale = scales == 1 and last and last >= 100_000 and ps[-1] in SCALES and (value / last) < 100
    if money:
        if value == 1 and len(ps) == 1:
            return end
        if keeps_scale:
            _replace(words, start, end - 1, "₹" + _show(value / last))
            words[start + 1].post = words.pop(start + 2).post
            return start + 2
        if value.denominator != 1:
            return end
        return _replace(words, start, end + 1, "₹" + _indian(value.numerator))
    if keeps_scale:
        if ps[0] == plain("एक") and len(ps) == 2:
            return end
        _replace(words, start, end - 1, _show(value / last))
        return start + 2

    if value.denominator != 1:
        return _replace(words, start, end, _show(value)) if after in _UNITS else end
    n = value.numerator
    if after in _BHK or (after in MONTHS or after in _DATE) and 1 <= n <= 31:
        return _replace(words, start, end, str(n))
    if after in _UNITS or before in _NUMBER_WORD:
        return end if n == 1 and len(ps) == 1 else _replace(words, start, end, str(n))
    if n < 10 or after in _IDIOM_AFTER or (scales == 0 and ps[-1] in SCALES):
        return end
    if n < 10_000 and (before in MONTHS or before in _YEAR_WORD or n < 1000 or ps[-1] not in SCALES):
        return _replace(words, start, end, str(n))
    return _replace(words, start, end, _indian(n) if n >= 10_000 else str(n))


def model_percents(words):
    """"7.5 percent" in digits the model wrote itself."""
    for i in range(len(words) - 1, -1, -1):
        w = words[i]
        if (w.dev.isascii() and w.dev.isdigit() or _DECIMAL.fullmatch(w.dev)) and not w.done \
                and _next(words, i + 1) in _PERCENT:
            _replace(words, i, i + 2, w.dev + "%")


def _grouped(words):
    """"40 000", "3 20 000": one number Maya wrote in groups. Only when the
    last group is 000, so two numbers side by side stay two."""
    i = 0
    while i < len(words):
        end = i + 1
        if re.fullmatch(r"[1-9][0-9]{0,2}", words[i].dev):
            while end < len(words) and joined(words[end - 1], words[end]) and re.fullmatch(r"[0-9]{2,3}", words[end].dev):
                end += 1
                if words[end - 1].dev == "000" and not (
                        end < len(words) and joined(words[end - 1], words[end]) and words[end].dev == "000"):
                    break
            if end > i + 1 and words[end - 1].dev == "000":
                _replace(words, i, end, _indian(int("".join(w.dev for w in words[i:end]))))
                end = i + 1
            else:
                end = i + 1
        i = end


def _clock(words):
    """"ग्यारह पैंतीस बजे", "11 25 बजे" -> 11:35. "दस ग्यारह बजे" is around ten."""
    for i in range(len(words) - 3, -1, -1):
        pair = [int(w.dev) if w.dev.isascii() and w.dev.isdigit() else SMALL.get(w.p) for w in words[i:i + 2]]
        if None in pair or words[i + 2].p not in _BAJE or any(w.done for w in words[i:i + 2]) \
                or not joined(words[i], words[i + 1]) or not joined(words[i + 1], words[i + 2]):
            continue
        before = i and joined(words[i - 1], words[i]) and words[i - 1].p in _NUMBERISH
        if 1 <= pair[0] <= 12 and 15 <= pair[1] <= 59 and not before:
            _replace(words, i, i + 2, f"{pair[0]}:{pair[1]:02d}")


def format_numbers(words):
    _grouped(words)
    _clock(words)
    _kilos(words)
    _months(words)
    _latin_scales(words)
    _english_ones(words)
    _long_digits(words)
    model_percents(words)
    i = 0
    while i < len(words):
        w = words[i]
        # digits the model already wrote, before "rupees"
        if w.dev.isascii() and w.dev.isdigit():
            after = _next(words, i + 1)
            if after in _BAJKAR and 1 <= int(w.dev) <= 24:
                i = _bajkar(words, i, i + 1, int(w.dev)) or i + 1
                continue
            if after in _MONEY:
                i = _replace(words, i, i + 2, "₹" + _indian(int(w.dev)))
                continue
        if w.p in _EN_HOURS and not w.done and _next(words, i + 1) in _BAJE:
            w.every, w.locked = str(_EN_HOURS[w.p]), True
        if w.p not in _NUMBERISH or w.done:
            i += 1
            continue
        end = i + 1
        while end < len(words) and words[end].p in _NUMBERISH and not words[end].done \
                and joined(words[end - 1], words[end]):
            end += 1
        i = _convert(words, i, end)
    _big_money(words)
