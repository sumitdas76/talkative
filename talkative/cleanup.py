"""
Rule-based transcript cleanup for "cleaned_up" mode.

Purely local, deterministic, rule-based -- no LLM or network call. Two
stages: filler-word removal and conservative near-repeat sentence collapsing
(the speaker said the same thing twice, keep the last version). Everything
here is biased conservative: wrongly deleting intended words is the worst
failure a dictation tool can have, so anything ambiguous is left alone.
"""

import re
from difflib import SequenceMatcher

from . import config

_WHITESPACE_RUN = re.compile(r"[ \t]+")
# A "." immediately followed by a word character (no space) is never a real
# sentence end -- it's a fused identifier/URL/decimal ("settings_window.py",
# "company.com", "2.3.1") that spoken_symbols.py or Whisper's own number
# formatting produced. Only "!"/"?" always end a sentence; a bare "." needs
# the (?!\w) guard so recapitalizing after one doesn't mangle the character
# right after a fused period (e.g. ".py" -> ".Py").
_FIRST_LETTER = re.compile(r"((?:\.(?!\w)|[!?])\s*|^\s*)([a-z])")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_WORDS = re.compile(r"[a-z0-9']+")


def _recapitalize(text):
    return _FIRST_LETTER.sub(lambda m: m.group(1) + m.group(2).upper(), text)


# "you know" as a filler: set off by commas, or opening a sentence with
# one after it ("You know, ..."). Kept everywhere else, where it's content:
# "do you know", "you know what I mean", "as you know", "if you know the
# answer" (user report 2026-10-23: "things like, you know, a." kept it).
_YOU_KNOW_RULES = [
    # "I was, you know, tired" -> "I was tired". Before a list marker the
    # comma stays, so bullets.py still sees the list start: "things like,
    # you know, a. ..." -> "things like, a. ..."
    (re.compile(r",\s*you know\s*,\s*", re.IGNORECASE),
     lambda m: ", " if re.match(
         r"(?:[a-h][.),]?|first|firstly|point|number|step)\s",
         m.string[m.end():], re.IGNORECASE) else " "),
    # "Fine, you know." -> "Fine."
    (re.compile(r",\s*you know\s*(?=[.!?]|$)", re.IGNORECASE), ""),
    # "You know, it works." -> "It works." (sentence start only)
    (re.compile(r"(^|[.!?]\s+)you know\s*,\s*", re.IGNORECASE), r"\1"),
]


def _remove_you_know(text):
    for pattern, repl in _YOU_KNOW_RULES:
        text = pattern.sub(repl, text)
    return _WHITESPACE_RUN.sub(" ", text).strip()


def remove_fillers(text, fillers=None):
    fillers = config.FILLER_WORDS if fillers is None else fillers
    if text and config.REMOVE_YOU_KNOW:
        stripped = _remove_you_know(text)
        if stripped != text:
            text = _recapitalize(stripped)
    if not text or not fillers:
        return text

    alternatives = "|".join(re.escape(f) for f in sorted(fillers, key=len, reverse=True))
    # The filler plus whatever punctuation glues it into the sentence:
    # "Send, um, the file" / "Um, send it" / "send it, uh, today". Only
    # ,/:/; are treated as glue to consume -- a trailing .!? is a sentence
    # terminator, not glue, and must survive so downstream stages that split
    # on it (self_correction.py, collapse_repeats() below) don't see two
    # sentences silently fused into a run-on. (?!-) keeps a filler prefix
    # that's actually part of a real hyphenated word ("uh-huh", "um-hmm")
    # from being chopped down to "-huh"/"-hmm".
    pattern = re.compile(
        r"(?:,\s*)?\b(?:" + alternatives + r")\b(?!-)(?:[,:;]\s*|(?=[.!?])|\s+|$)",
        re.IGNORECASE,
    )

    cleaned = pattern.sub(" ", text)
    if cleaned == text:
        return text

    cleaned = _WHITESPACE_RUN.sub(" ", cleaned)
    cleaned = re.sub(r"\s+([,.!?;:])", r"\1", cleaned)
    cleaned = re.sub(r"^[,.;:\s]+", "", cleaned).strip()
    return _recapitalize(cleaned)


def _content_words(sentence):
    return _WORDS.findall(sentence.lower())


def _is_restatement(prev, curr):
    # Word-level comparison: character-level ratios score a true restatement
    # ("send the file today" / "send the file by this evening") and two
    # intentional sentences ("I love this plan" / "I love this idea even
    # more") almost identically, so no threshold separates them. Word tokens
    # separate tight repeats (collapse) from loose rephrasings (leave for a
    # smarter cleanup stage).
    a, b = _content_words(prev), _content_words(curr)
    if not a or not b or a[0] != b[0]:
        return False
    # Strictly above: at exactly the threshold, short sentences differing by
    # one tail word ("I lost my job" / "I lost my deposits", 3 of 4 words)
    # were collapsed live even though they were two intended list items.
    if SequenceMatcher(None, a, b).ratio() <= config.REPEAT_SIMILARITY:
        return False
    # A difference sandwiched between a shared prefix AND a shared suffix
    # ("we need three PEOPLE for this" / "we need three CHAIRS for this")
    # reads as two different intentional statements, not a restatement --
    # a spoken restatement corrects the tail end of what was being said
    # ("meet tomorrow" -> "meet Friday"), it doesn't swap out one word in
    # the middle while repeating everything after it unchanged. Require the
    # differing span to extend through the end of at least one sentence.
    prefix = 0
    while prefix < len(a) and prefix < len(b) and a[prefix] == b[prefix]:
        prefix += 1
    suffix = 0
    while (suffix < len(a) - prefix and suffix < len(b) - prefix
           and a[len(a) - 1 - suffix] == b[len(b) - 1 - suffix]):
        suffix += 1
    # "<=" also covers a pure insertion in the middle ("What's your
    # favorite thing about X? What's your LEAST favorite thing about X?"
    # lost its first question, QA run 2026-10-11): repeating everything
    # after an inserted word is the same shape as a swapped one.
    if suffix > 0 and prefix + suffix <= min(len(a), len(b)):
        return False
    return True


def collapse_repeats(text):
    if not text or not config.ENABLE_REPEAT_COLLAPSE:
        return text

    sentences = _SENTENCE_SPLIT.split(text.strip())
    if len(sentences) < 2:
        return text

    # Three or more consecutive sentences sharing their first two words
    # ("I spoke with the head of sales. ... of marketing. ... of finance.")
    # are a spoken list, not a speaker restating one thing -- nobody corrects
    # themselves twice in the same shape. Never collapse inside such a run.
    openings = [tuple(_content_words(s)[:2]) for s in sentences]
    in_list = [False] * len(sentences)
    for i in range(len(sentences) - 2):
        if len(openings[i]) == 2 and openings[i] == openings[i + 1] == openings[i + 2]:
            in_list[i] = in_list[i + 1] = in_list[i + 2] = True

    kept = [sentences[0]]
    for i, sentence in enumerate(sentences[1:], start=1):
        if not in_list[i] and _is_restatement(kept[-1], sentence):
            kept[-1] = sentence  # the restatement wins
        else:
            kept.append(sentence)

    if len(kept) == len(sentences):
        return text
    return " ".join(kept)


# "to morrow" is only ever "tomorrow" split; "to day" and "to night" also
# come in "day to day" and "switch to night", so those need to end the
# clause and have no day, night or "from" before them.
_TO_MORROW = re.compile(r"\b([Tt])o morrow\b")
_TO_DAY = re.compile(r"\b(?P<t>[Tt])o (?P<w>day|night)\b(?=\s*(?:[.!?,]|$))")
_NOT_TODAY = re.compile(
    r"\b(day|night|morning|evening|noon|dawn|dusk|from|shift|mode|compare|"
    r"compared|change|changed|switch|switched|set|prefer|back|"
    r"mov(?:e|es|ed|ing)|shift(?:s|ed|ing)|promot(?:e|ed|ing)|transfer(?:red|ring)?)\b", re.IGNORECASE)

# Names the voice models miss that can't be an ordinary word. Not inside an
# address or an identifier ("github.com", "kyc_status").
_SHORT_FORMS = {w.lower(): w for w in (
    "KYC", "GST", "OTP", "UPI", "TypeScript", "GitHub", "WhatsApp", "YouTube",
    "iPhone", "eBay", "MacBook")}
_SHORT_FORM = re.compile(
    r"(?<![\w./\\@#-])(?:" + "|".join(_SHORT_FORMS) + r")(?![\w/\\@-]|\.\w)",
    re.IGNORECASE)


# Letters read out one by one: "h d f c" -> "HDFC". Three to six, all in
# one case; "a" and "I" at the edge are words.
_LETTER_RUN = re.compile(
    r"(?<![\w'.\-/\\@#])[A-Za-z](?: [A-Za-z]){2,}(?![\w'\-/\\@]|\.\w)")
# Where separate letters are what was meant.
_LETTERS_MEANT = re.compile(
    r"\b(?:sizes?|letters?|spell(?:ed|t|ing)?|options?|grades?|points?|answers?|"
    r"vitamins?|variables?|columns?|keys?|press|type|triangle|angle)\b",
    re.IGNORECASE)
_ALPHABET = "abcdefghijklmnopqrstuvwxyz"


def _join_letters(m):
    sentence = re.split(r"[.!?]\s", m.string[: m.start()])[-1]
    if _LETTERS_MEANT.search(sentence):
        return m.group(0)
    letters = m.group(0).split(" ")
    lead = []
    rest = m.string[m.end():]
    # "a s b i counter", "I h d f c": the first one is a word.
    if letters[0] in ("a", "I") or (letters[0] == "A" and letters[1].islower()):
        lead, letters = letters[:1], letters[1:]
    if len(letters) < 3 or len(letters) > 6:
        return m.group(0)
    if not (all(c.islower() for c in letters) or all(c.isupper() for c in letters)):
        return m.group(0)
    # "b c I think", "s b i a lot": can't tell where the letters end.
    if letters[0].islower() and (re.match(r" I\b", rest) or (
            letters[-1] == "a" and re.match(r" [a-z]", rest))):
        return m.group(0)
    word = "".join(letters)
    if word.lower() in _ALPHABET or len(set(word.lower())) == 1:
        return m.group(0)  # "a b c", "x y z", "x x x"
    return " ".join(lead + [word.upper()])


# A stumble no sentence means. Lower case only ("The The" is a band).
_THE_THE = re.compile(r"(?<![\w'\-])the the(?![\w'\-])")
# Only where a sentence or clause opens: "part I I think" keeps both.
_I_I = re.compile(
    r"(?:^|(?<=[.!?,] )|(?<=and )|(?<=but )|(?<=so )|(?<=that )|(?<=then ))I I"
    r"(?= (?:think|am|was|will|would|have|had|need|want|can|could|just|don't|"
    r"didn't|can't)\b)")


def fix_written_forms(text):
    """"to morrow" -> "tomorrow", "kyc" -> "KYC", "g s t" -> "GST"."""
    if not text:
        return text
    text = _THE_THE.sub("the", _I_I.sub("I", text))
    text = _LETTER_RUN.sub(_join_letters, text)
    text = _TO_MORROW.sub(r"\1omorrow", text)

    def join(m):
        sentence = re.split(r"[.!?]\s", m.string[: m.start()])[-1]
        if _NOT_TODAY.search(sentence):
            return m.group(0)
        return f"{m.group('t')}o{m.group('w')}"

    text = _TO_DAY.sub(join, text)
    return _SHORT_FORM.sub(lambda m: _SHORT_FORMS[m.group(0).lower()], text)


# A web or email address, to be typed as it stands.
_ADDRESS_START = re.compile(r"(?:www\.|https?://|[\w.+-]+@[\w-]+\.[a-z])")
_BARE_ADDRESS = re.compile(
    r"(?:https?://|www\.)\S*[\w/]|[\w.+-]+@[\w-]+(?:\.[a-z]+)+")


# A dictation that ends in a direct question without any mark (Parakeet
# Unified leaves it off 23 of 76 times). Only a helper verb right before its
# subject, never what could be a condition ("Had I known") or a request
# ("Do it today", "Have this ready"). 33 fired on 3,000 sentences, 32 right.
_QUESTION = re.compile(
    r"\W*(?:(?:what|why|how|when|where|who|which)\s+)?"
    r"(?!(?:do|have)\s+(?:it|this|that|these|those|there)\b)"
    r"(?:do|does|did|is|are|am|was|can|could|would|will|shall|must|have|has)(?:n't)?\s+"
    r"(?:i|you|we|they|he|she|it|there|this|that|these|those|anyone|someone)\b", re.I)


def _unmarked_question(text):
    last = re.split(r"[.?!]\s+|\n", text)[-1]
    return len(last.split()) >= 4 and bool(_QUESTION.match(last))


def finish_sentence(text, english=True):
    """Minimal finishing touches for cleaned_up mode: capitalize the first
    letter and add a terminal period when the dictation ends mid-word style
    (Whisper omits both on long spontaneous speech). Never touches interior
    punctuation -- restructuring is the future grammar engine's job."""
    if not text:
        return text
    text = text.strip()
    if english and _BARE_ADDRESS.fullmatch(text):
        return text  # no capital, no full stop: it goes in an address field
    if text[:1].islower() and not (english and (
            _ADDRESS_START.match(text) or re.match(r"[a-z][A-Z]", text))):
        text = text[0].upper() + text[1:]
    if (config.SPOKEN_PUNCTUATION and re.search(r",\n[^\n.!?]{1,30}$", text)):
        return text  # "Regards,\nMeera": a signature takes no full stop
    if text[-1:].isalnum() or text[-1:] == "%":
        text += "?" if english and _unmarked_question(text) else "."
    elif text[-1:] in ",;:":
        text = text[:-1] + "."
    return text
