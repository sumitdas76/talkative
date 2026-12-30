"""
[(start, end, text)] in seconds to .srt and .txt. Pure.

A subtitle is at most 2 lines of 42 characters, shows 1 to 7 seconds and
never overlaps the next. Where a segment holds more, its time is shared out
by length, so times inside a segment are estimates.
"""

import unicodedata

LINE = 42
MIN_MS = 1000
MAX_MS = 7000
# .txt: a silence this long starts a new paragraph.
PARAGRAPH_SECONDS = 2.0

_DANDA = chr(0x964) + chr(0x965)
_SENTENCE_END = tuple(".?!" + _DANDA + chr(0x2026))
_CLAUSE_END = tuple(",;:")
_VIRAMA = chr(0x94D)
_JOINERS = (chr(0x200C), chr(0x200D))


def _length(words):
    return sum(map(len, words)) + max(0, len(words) - 1)


def _may_cut(word, i):
    """Not inside a letter and its marks, or a Hindi joined consonant."""
    return (not unicodedata.category(word[i]).startswith("M")
            and word[i] not in _JOINERS
            and word[i - 1] != _VIRAMA and word[i - 1] not in _JOINERS)


def _words(text):
    """Words, those longer than a line cut up."""
    out = []
    for word in text.split():
        while len(word) > LINE:
            cut = next((i for i in range(LINE, 0, -1) if _may_cut(word, i)), LINE)
            out.append(word[:cut])
            word = word[cut:]
        out.append(word)
    return out


def _break_at(words, fits):
    """The best index to split `words` in two: near the middle, better after
    punctuation. None when no index fits."""
    total = _length(words)

    def cost(i):
        mark = words[i - 1]
        bonus = 0.3 if mark.endswith(_SENTENCE_END) else 0.15 if mark.endswith(_CLAUSE_END) else 0
        return abs(_length(words[:i]) - total / 2) - bonus * total

    choices = [i for i in range(1, len(words)) if fits(i)]
    return min(choices, key=cost) if choices else None


def _lines(words):
    """One or two lines, or None when the words need more."""
    if _length(words) <= LINE:
        return [" ".join(words)]
    i = _break_at(words, lambda i: _length(words[:i]) <= LINE and _length(words[i:]) <= LINE)
    return None if i is None else [" ".join(words[:i]), " ".join(words[i:])]


def _split(words, ms):
    """`words`, said over `ms`, as blocks that each fit on screen."""
    fits = _lines(words) is not None
    if len(words) < 2 or (fits and (ms <= MAX_MS or len(words) < 6)):
        return [words]
    i = _break_at(words, lambda i: True)
    left = round(ms * _length(words[:i]) / _length(words))
    return _split(words[:i], left) + _split(words[i:], ms - left)


def cues(segments):
    """[(start ms, end ms, [lines])]."""
    timed = []  # [start, end, words]
    for start, end, text in sorted(segments, key=lambda s: s[0]):
        words = _words(text)
        if not words:
            continue
        start = max(0, round(start * 1000))
        ms = max(0, round(end * 1000) - start)
        blocks = _split(words, ms)
        total = sum(map(_length, blocks))
        said = 0
        for block in blocks:
            a = start + round(ms * said / total)
            said += _length(block)
            timed.append([a, start + round(ms * said / total), block])

    # A cue too short to read joins the next one when both fit on screen.
    merged = []
    for a, b, words in timed:
        if merged:
            pa, pb, previous = merged[-1]
            if ((a - pa < MIN_MS or b - a < MIN_MS) and max(b, pa + MIN_MS) - pa <= MAX_MS
                    and a - pb < MIN_MS and _lines(previous + words)):
                merged[-1] = [pa, max(b, pb), previous + words]
                continue
        merged.append([a, b, words])

    out, free = [], 0
    for n, (a, b, words) in enumerate(merged):
        a = max(a, free)
        following = merged[n + 1][0] if n + 1 < len(merged) else None
        end = max(b, a + MIN_MS)
        if following is not None and following >= a + MIN_MS:
            end = min(end, following)
        end = min(end, a + MAX_MS)
        out.append((a, end, _lines(words) or [" ".join(words)]))
        free = end
    return out


def _clock(ms):
    seconds, ms = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def to_srt(segments):
    return "".join(f"{n}\n{_clock(a)} --> {_clock(b)}\n" + "\n".join(lines) + "\n\n"
                   for n, (a, b, lines) in enumerate(cues(segments), 1))


def to_txt(segments):
    out, last = "", None
    for start, end, text in sorted(segments, key=lambda s: s[0]):
        text = text.strip()
        if not text:
            continue
        if last is not None:
            out += "\n\n" if start - last >= PARAGRAPH_SECONDS else " "
        out += text
        last = end
    return out + "\n" if out else ""
