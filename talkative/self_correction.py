"""
Detect spoken self-corrections and drop the retracted part.

Whisper transcribes verbatim, so a misspoken-then-corrected utterance like
"Send it tomorrow, no wait, send it on Friday." comes out with both the
mistake and the correction. This is a purely local, deterministic, rule-based
cleanup -- no LLM or network call -- that discards everything since the last
sentence boundary (or the start of the text) up to a trigger phrase, keeping
only what follows.
"""

import re
from difflib import SequenceMatcher

from . import config

# A "." immediately followed by a word character (no space) is never a real
# sentence end -- it's a fused identifier/URL/decimal ("settings_window.py",
# "company.com", "2.3.1") that spoken_symbols.py or Whisper's own number
# formatting produced, not a spoken pause. Without the (?!\w) guard, a
# retraction trigger appearing anywhere later in the same dictation counts
# these fused periods as extra sentence boundaries, scrambling the
# retraction-span cut point and mangling real content that has nothing to
# do with the correction (confirmed live 2026-09-20: an email address
# elsewhere in the text got truncated and re-capitalized mid-domain by a
# "scratch that" retraction several words later). "!"/"?" are never fused
# this way, so they don't need the guard.
_SENTENCE_BOUNDARY = re.compile(r"(?:\.(?!\w)|[!?])\s*")
_WHITESPACE_RUN = re.compile(r"[ \t]+")
_FIRST_LETTER = re.compile(r"((?:\.(?!\w)|[!?])\s*|^\s*)([a-z])")
_WORD_TOKENS = re.compile(r"[a-z0-9']+")


def _word_similarity(a, b):
    wa, wb = _WORD_TOKENS.findall(a.lower()), _WORD_TOKENS.findall(b.lower())
    if not wa or not wb:
        return 0.0
    return SequenceMatcher(None, wa, wb).ratio()

_MAX_PASSES = 20

# Safety cap on a whole-span retraction (no comma present to sub-scope it to
# just the last clause). A span this long with zero interior punctuation
# almost never means "one genuine run-on sentence" -- it means the upstream
# transcript is missing sentence-ending punctuation for several real
# sentences in a row (confirmed live 2026-09-20, twice: first a Cloud
# transcript that dropped periods across ~10 consecutive sentences, where a
# "let me say that again" trigger retracted everything back to the start of
# that run, deleting five unrelated sentences; then a second, shorter case
# that slipped past an initial 30-word version of this cap -- four short,
# unrelated command sentences ("open settings", "check email", "reply to
# jake", "close this window") fused with no punctuation summed to only 14
# words and still got deleted whole by an unrelated "no wait"). Every
# legitimate whole-span retraction actually exercised in testing tops out
# around 6 words, so the cap is set low and conservative on purpose: when a
# span this large has no comma to narrow it down, leave it alone rather than
# guess -- the trigger phrase stays as literal text, which is a far smaller
# failure than deleting real content the speaker never asked to retract.
_MAX_RETRACTION_SPAN_WORDS = 12


def _build_trigger_patterns(triggers):
    """Two patterns: strict (spaces between trigger words, matched anywhere)
    and loose (commas also allowed between words, e.g. "No, sorry"). The
    loose form is only trusted at the start of a sentence -- mid-sentence,
    "I said no, sorry, I was busy" is literal content, not a retraction, and
    no rule can tell the difference. Periods are never allowed between
    trigger words ("I said no. Sorry, ..." is not a retraction)."""
    phrases = sorted(triggers, key=len, reverse=True)
    strict = [re.escape(p).replace(r"\ ", r"\s+") for p in phrases]
    loose = [re.escape(p).replace(r"\ ", r"(?:,\s*|\s+)") for p in phrases]
    # The models write "Sorry? I mean Tuesday." and "Sorry. I mean Tuesday."
    # (checked further in apply_self_corrections before anything is taken back).
    loose = [re.sub(r"^sorry\(\?:", r"sorry(?:[?.]\\s*|", p) for p in loose]
    tail = r"\b[,.:;!]?\s*"
    return (
        re.compile(r"\b(?:" + "|".join(strict) + r")" + tail, re.IGNORECASE),
        re.compile(r"\b(?:" + "|".join(loose) + r")" + tail, re.IGNORECASE),
    )


def _find_trigger(strict_pattern, loose_pattern, text, start=0):
    strict_match = strict_pattern.search(text, start)
    loose_match = None
    for m in loose_pattern.finditer(text, start):
        before = text[: m.start()].strip()
        if not before or before[-1] in ".!?":
            loose_match = m
            break
        if strict_match is not None and m.start() > strict_match.start():
            break
    if strict_match is None:
        return loose_match
    if loose_match is None or strict_match.start() <= loose_match.start():
        return strict_match
    return loose_match


def _recapitalize(text):
    return _FIRST_LETTER.sub(lambda m: m.group(1) + m.group(2).upper(), text)


# Small words a partial correction typically opens with ("..., sorry, I mean
# on Tuesday", "Scratch that, the sixth."). The correction replaces the span
# from the last place that word occurs.
_LEADING_WORDS = {
    "a", "an", "the", "this", "that", "these", "those",
    "my", "your", "his", "her", "its", "our", "their",
    "on", "in", "at", "to", "for", "from", "with", "by", "of", "into",
    "onto", "about", "until", "before", "after", "around",
}
_SPAN_WORD = re.compile(r"\S+")


def _bare(word):
    return word.strip(",.;:!?\"'()").lower()


_DAYS = {
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday", "today", "tomorrow", "tonight", "yesterday",
}
_MONTHS = {
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december",
}
_SIDES = {"left", "right", "north", "south", "east", "west"}
_NUMBER_WORDS = {
    "thirteen", "fourteen", "sixteen", "seventeen", "eighteen", "nineteen",
    "seventy", "eighty", "ninety", "thousand", "lakh", "crore", "million",
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "fifteen", "twenty", "thirty", "forty",
    "fifty", "sixty", "hundred", "noon", "midnight",
    "first", "second", "third", "fourth", "fifth", "sixth", "seventh",
    "eighth", "ninth", "tenth",
}


def _kind(raw):
    """A word's kind, for matching a correction to the word it replaces:
    "day", "month", "number", "side", "name" (capitalised mid-sentence),
    or None."""
    b = _bare(raw)
    if b in _SIDES:
        return "side"
    if b in _DAYS:
        return "day"
    if b in _MONTHS:
        return "month"
    if b in _NUMBER_WORDS or re.fullmatch(r"\d[\d:.,]*(st|nd|rd|th|am|pm)?", b):
        return "number"
    word = raw.strip(",.;:!?\"'()")
    if word[:1].isupper() and b != "i":
        return "name"
    return None


# A correction like this is a sentence of its own ("sorry, I mean I agree"),
# not a replacement for a few words.
_SUBJECT_PRONOUNS = {"i", "we", "you", "he", "she", "they", "it", "there"}
_CONTRACTION = re.compile(
    r"^(i|we|you|he|she|they|it|there)['\u2019](m|ll|ve|d|re|s)$")
_AUXILIARIES = {
    "am", "is", "are", "was", "were", "will", "would", "shall", "should",
    "can", "could", "may", "might", "must", "has", "have", "had",
    "isn't", "aren't", "wasn't", "won't", "can't", "don't", "doesn't",
}


def _new_clause(correction):
    words = [_bare(w) for w in correction.split() if _bare(w)]
    if not words:
        return False
    if _CONTRACTION.match(words[0]):
        return True
    if (words[0] in _SUBJECT_PRONOUNS and len(words) > 1
            and words[1] not in _LEADING_WORDS | {"and", "or"}):
        return True
    return any(w in _AUXILIARIES for w in words[1:3])


def _same_subject(word):
    m = _CONTRACTION.match(word)
    return m.group(1) if m else word


def _glues(span, correction, trigger):
    """True when a correction that is its own sentence would be joined onto,
    or swallow, one it doesn't restate. Then the text is left as spoken."""
    if not _new_clause(correction):
        return False
    words = [_bare(w) for w in span.split() if _bare(w)]
    fixed = [_bare(w) for w in correction.split() if _bare(w)]
    if not words or _same_subject(words[0]) == _same_subject(fixed[0]):
        return False
    if _word_similarity(span, correction) >= 0.4:
        return False
    # "Scratch that" and "no wait" plainly take the whole sentence back; they
    # still never leave its opening words in front of the new one.
    explicit = "sorry" not in trigger.lower()
    return not (explicit and len(fixed) >= len(words))


# "I am sorry, I mean it.": here "sorry" describes someone, nothing is taken
# back. Also "..., sorry, I mean it" on its own.
_BEFORE_ADJECTIVE = re.compile(
    r"\b(?:am|i['\u2019]?m|is|are|was|were|be|so|very|really|feel|feels|felt)\s+$",
    re.IGNORECASE)
_NOT_A_CORRECTION = {"it", "that", "this"}


def _apology(preceding, trigger, correction):
    if "sorry" not in trigger.lower() or not trigger.lower().startswith("sorry"):
        return False
    words = [_bare(w) for w in correction.split() if _bare(w)]
    return bool(_BEFORE_ADJECTIVE.search(preceding)) or (
        len(words) == 1 and words[0] in _NOT_A_CORRECTION)


# "He left the company", "right after the audit": not directions.
_LEFT_IS_VERB = _SUBJECT_PRONOUNS | {"who", "has", "have", "had", "just", "already"}
_RIGHT_IS_ADVERB = {"after", "before", "now", "away", "then", "when", "about", "from"}


def _is_side(words, i):
    """words[i] (bare) is a direction, not the verb or the adverb."""
    if words[i] == "left" and i and words[i - 1] in _LEFT_IS_VERB:
        return False
    if i and words[i - 1] in ("turn", "go", "keep", "bear", "take", "move", "swing", "turned"):
        return True
    return not (words[i] == "right" and i + 1 < len(words)
                and words[i + 1] in _RIGHT_IS_ADVERB)


def _is_spoken_correction(preceding, trigger, correction):
    """Mid-sentence, the trigger words are also ordinary ones ("there is no
    wait at the counter", "what I meant to say", "always let me correct
    that"). Without punctuation before them they count only when the new
    word is of the same kind as one just said ("on Monday no wait Tuesday")
    or the sentence is started again (independent review 2026-12-28)."""
    if re.search(r"[^\w\s'\u2019]\s*$", preceding) or not preceding.strip():
        return True
    if re.match(r"(?:sorry,?\s+i\s+mean|scratch|strike)\b", trigger, re.IGNORECASE):
        return True
    said = [w for w in re.split(r"[.!?]\s", preceding)[-1].split() if _bare(w)]
    fixed = [w for w in correction.split() if _bare(w)]
    if not fixed:
        return False
    if len(fixed) > 1 and any(
            [_bare(a), _bare(b)] == [_bare(fixed[0]), _bare(fixed[1])]
            for a, b in zip(said, said[1:], strict=False)):
        return True
    if _bare(fixed[0]) in _LEADING_WORDS:
        fixed = fixed[1:]
    kind = _kind(fixed[0]) if fixed else None
    return bool(kind) and kind in {_kind(w) for w in said[-5:]}


def _swapped(span, correction):
    """The span with just the corrected word replaced, when the correction is
    only a day, month, number, direction or name and more was said after the
    one it corrects: "Pay him five hundred by Friday, sorry, I mean six
    hundred" keeps "by Friday". None otherwise."""
    fixed = correction.split()
    kind = _kind(fixed[0]) if fixed else None
    if not kind or any(_kind(w) != kind for w in fixed):
        return None
    words = list(_SPAN_WORD.finditer(span))
    bare = [_bare(w.group()) for w in words]
    match = [_kind(w.group()) == kind and (kind != "side" or _is_side(bare, i))
             and not (kind == "name" and i == 0) for i, w in enumerate(words)]
    last = max((i for i, ok in enumerate(match) if ok), default=None)
    if last is None or last == len(words) - 1:
        return None
    first = last
    while kind in ("number", "name") and first and match[first - 1]:
        first -= 1
    end = words[last].start() + len(words[last].group().rstrip(",.;:!?"))
    return (span[: words[first].start()] + correction.strip().rstrip(",;:")
            + span[end:].rstrip().rstrip(",;:"))


def _unclear(span, correction):
    """"Ravi will join us, sorry, I mean Rahul.": the only name it could
    replace starts the sentence, where a capital proves nothing."""
    from .continuation import _ordinary

    words, fixed = span.split(), correction.split()
    if len(words) < 2 or not fixed or any(_kind(w) != "name" for w in fixed):
        return False
    first = words[0].strip(",.;:!?\"'()")
    return (first[:1].isupper() and not _ordinary(first)
            and not any(_kind(w) == "name" for w in words[1:]))


def _kept_head(span, correction):
    """The part of the retracted span the correction does NOT replace.

    A correction that starts like the span did ("Send it to John, no wait,
    send it to Mary") is a full restatement: nothing is kept. Otherwise it
    only replaces the end ("Let's meet on Monday, sorry, I mean Tuesday" ->
    "Let's meet on Tuesday"): from the last occurrence of the correction's
    leading small word, else from the last word of the same kind as its
    first word (a day, month, number or name: "on Monday, sorry, I mean
    Tuesday at 3:30" replaces only "Monday" -- live test 2026-10-25),
    else the same number of words as the correction.
    """
    core = span.strip().rstrip(",.;:!? ")
    words = list(_SPAN_WORD.finditer(core))
    fixed = [_bare(w) for w in correction.split() if _bare(w)]
    if not words or not fixed:
        return ""
    # "Turn right, sorry, I mean left at the signal": the new direction
    # replaces the one just said, however much follows it.
    if (len(words) > 1 and _kind(fixed[0]) == "side"
            and _kind(words[-1].group()) == "side"):
        return span[: span.find(core) + words[-1].start()].rstrip().rstrip(
            ",;:") + " "
    def number_from(i):
        """"ten thousand" is one number: where the one ending at i starts."""
        while i > 1 and _kind(words[i].group()) == "number" == _kind(words[i - 1].group()):
            i -= 1
        return i

    # "Let's meet on Monday, sorry, I mean Tuesday at 11 in the morning":
    # the same for a day, month or number, unless the start is said again.
    if (len(words) > 1 and _kind(fixed[0]) in ("day", "month", "number")
            and _kind(words[-1].group()) == _kind(fixed[0])
            and _word_similarity(core, correction) < 0.3):
        return span[: span.find(core) + words[number_from(len(words) - 1)].start()].rstrip().rstrip(
            ",;:") + " "
    if len(fixed) >= len(words):
        return ""
    if _bare(words[0].group()) == fixed[0]:
        return ""
    start = None
    if fixed[0] in _LEADING_WORDS:
        for i in range(len(words) - 1, 0, -1):
            if _bare(words[i].group()) == fixed[0]:
                start = i
                break
        if start is None:
            # "go out today, no sorry, by Friday": the new small word
            # replaces whatever small words precede the replaced tail
            # ("at the cafe" -> "in the park"), and none if there are none.
            start = len(words) - (len(fixed) - 1)
            while start > 1 and _bare(words[start - 1].group()) in _LEADING_WORDS:
                start -= 1
    else:
        kind = _kind(correction.split()[0])
        bare = [_bare(w.group()) for w in words]
        if kind and not (kind == "side" and not _is_side(fixed, 0)):
            for i in range(len(words) - 1, 0, -1):
                if _kind(words[i].group()) == kind and (
                        kind != "side" or _is_side(bare, i)):
                    start = number_from(i)
                    break
    if start is None and _new_clause(correction):
        # A sentence of its own: from where its subject was last said ("I
        # think he is late" -> "I think he is early"), else the whole one.
        same = [i for i, w in enumerate(words)
                if i and _same_subject(_bare(w.group())) == _same_subject(fixed[0])]
        if not same:
            return ""
        start = same[-1]
    if start is None:
        start = len(words) - len(fixed)
    head = span[: span.find(core) + words[start].start()]
    return head.rstrip().rstrip(",;:") + " "


def apply_self_corrections(text, triggers=None):
    if not text:
        return text

    triggers = config.SELF_CORRECTION_TRIGGERS if triggers is None else triggers
    if not triggers:
        return text

    strict_pattern, loose_pattern = _build_trigger_patterns(triggers)

    result = text
    changed = False
    search_from = 0
    for _ in range(_MAX_PASSES):
        match = _find_trigger(strict_pattern, loose_pattern, result, search_from)
        if not match:
            break

        preceding = result[: match.start()]
        # Nothing before the trigger: nothing to retract. Without a comma
        # or full stop after it, it's ordinary text ("Scratch that feature
        # is not working", "No sorry I can't come"), live report 2026-11-23.
        # "scratch that" / "strike that" are also ordinary words ("so scratch
        # that is removing...", "strike that deal"); spoken as a correction
        # Whisper always puts a comma or full stop after them.
        punctuated = re.search(r"[,.:;!]\s*$", match.group())
        verb_phrase = re.match(r"(scratch|strike)\s+that\b", match.group(), re.IGNORECASE)
        if not punctuated and (verb_phrase or not preceding.strip()):
            search_from = match.end()
            continue
        boundaries = list(_SENTENCE_BOUNDARY.finditer(preceding))
        cut = boundaries[-1].end() if boundaries else 0
        correction = _SENTENCE_BOUNDARY.split(result[match.end() :].lstrip())[0]
        if (result[match.end():match.end() + 1] == "-"
                or (not correction.strip() and not verb_phrase)
                or not _is_spoken_correction(preceding, match.group(), correction)):
            search_from = match.end()
            continue
        # "Sorry? I mean ..." and "Sorry. I mean ..." are only a correction
        # when the new word is the same kind as one just said (a day for a day): otherwise it may be
        # a real question or a real apology.
        if re.match(r"sorry[?.]", match.group(), re.IGNORECASE):
            first = correction.split()[:1]
            kind = _kind(first[0]) if first else None
            if not kind or kind not in {
                    _kind(w) for w in _SENTENCE_BOUNDARY.split(preceding.rstrip(
                        " .!?"))[-1].split()[1:]}:
                search_from = match.end()
                continue

        # A trigger that *starts* a sentence retracts into the previous
        # sentence instead -- Whisper often puts a period right before the
        # retraction ("... Monday, Sumit. No, sorry, ...").
        if boundaries and not preceding[cut:].strip():
            cut = boundaries[-2].end() if len(boundaries) > 1 else 0

        # How much of the span gets retracted? Whisper glues separate spoken
        # sentences with commas ("Keep this line, drop this line, no sorry
        # use this one."), so retract the part that resembles the correction
        # (a retraction is a restatement): the whole span, or only its last
        # comma clause. Ties go to the clause -- delete less when unsure.
        span = preceding[cut:].rstrip().rstrip(",.;:!? ")
        comma = span.rfind(",")
        if comma != -1:
            whole_sim = _word_similarity(span, correction)
            clause_sim = _word_similarity(span[comma + 1 :], correction)
            if clause_sim >= whole_sim:
                cut = cut + comma + 1

        # Safety cap on whatever is actually about to be deleted, whichever
        # path produced it. A comma being present doesn't make a long
        # whole-span retraction safe -- the whole/clause comparison above
        # can still pick "whole span" over "just the last clause" (confirmed
        # live 2026-09-20: "Yo, so I was waiting on line at the deli on
        # Flatbush Avenue, and the guy hands me a regular coffee, no wait, I
        # ordered it black..." deleted the entire 21-word scene-setting
        # clause even though a comma was present, because it scored more
        # similar to the correction than just the last clause did). Capping
        # only the no-comma case (as an earlier version of this guard did)
        # missed this -- what matters is how much text is about to vanish,
        # not whether a comma happened to be nearby.
        if len(preceding[cut:].split()) > _MAX_RETRACTION_SPAN_WORDS:
            search_from = match.end()
            continue

        if (_apology(preceding, match.group(), correction)
                or _glues(preceding[cut:], correction, match.group())
                or _unclear(preceding[cut:], correction)):
            search_from = match.end()
            continue

        changed = True
        swapped = _swapped(preceding[cut:], correction)
        if swapped is not None:
            rest = result[match.end() :].lstrip()[len(correction):]
            result = (preceding[:cut] + swapped).rstrip() + rest
            search_from = 0
            continue
        kept_prefix = (preceding[:cut] + _kept_head(preceding[cut:], correction)).rstrip()
        remainder = result[match.end() :].lstrip()

        if kept_prefix and remainder:
            result = kept_prefix + " " + remainder
        else:
            result = kept_prefix or remainder
        search_from = 0

    if not changed:
        return text

    result = _WHITESPACE_RUN.sub(" ", result).strip()
    return _recapitalize(result)
