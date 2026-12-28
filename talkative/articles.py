"""a/an before the next word's sound ("a empty" -> "an empty").

Local mode with the grammar model off (the default since 1.3.23) has
nothing else that fixes this, and Whisper writes what it hears: a quick
"an" often comes out as "a". Pure rules, no model.

Conservative on purpose: wrongly changing a correct word is worse than
leaving a slip. Only lowercase "a"/"an" followed by one space and a
lowercase word are touched, so letters ("plan A", "option a, b") are
left alone. A sentence-start "A" (often a spoken letter bullet) only
changes before a short list of nouns ("A apple"), and "An" only before a
consonant sound ("An unique"). Short forms read letter by letter are
listed ("an MBA", "a UPI"). Words whose first letter doesn't say how they
sound are only changed when listed below; anything unlisted that starts
with "u", "h", "x" or "y" is left as it is.
"""
import re

# Start with a vowel letter but sound like a consonant: "a user", "a one".
_CONSONANT_SOUND = re.compile(
    r"(?:uni(?:que|corn|on|t|ted|verse|versal|versit|form|son|fy|fied|fication|lateral|code|x)"
    r"|use|usa|usu|uti|ura|ure|uri|uro|eu|ewe|one\b|once|ouija)"
)
# Start with "h" but sound like a vowel: "an hour".
_SILENT_H = re.compile(r"(?:hour|honest|honor|honour|heir)")
# Start with "u" and sound like a vowel: "an umbrella", "an update".
_VOWEL_U = re.compile(r"(?:un(?!i)|up|ug|ul|umb|ump|ut(?:most|ter)|us\b)")

# "a" here is a letter, not an article: "option a and", "vitamin a in".
_LETTER_BEFORE = {
    "option", "plan", "point", "part", "section", "grade", "type", "vitamin",
    "class", "row", "column", "step", "item", "case", "letter", "list",
    "category", "group", "level", "phase", "version", "model", "block",
    "team", "line", "page", "figure", "table", "appendix", "schedule",
}

_ARTICLE = re.compile(r"(?<![\w'\-.])(a|an) ([a-z][a-z'\-]*)")


def _wants_an(word):
    """True/False when the word's sound is clear, None when it isn't."""
    if _CONSONANT_SOUND.match(word):
        return False
    if _SILENT_H.match(word):
        return True
    if not re.search(r"[aeiou]", word):
        return None  # "an npm", "an ssh key": letters read out one by one
    first = word[0]
    if first == "u":
        return True if _VOWEL_U.match(word) else None
    if first in "aeio":
        return True
    if first in "hxy":
        # "an historic" (British), "an x-ray", "a yttrium": not ours to judge.
        return None
    return False


# Short forms read letter by letter, by the sound of the first letter's
# name. Only listed ones: "NASA" is read as a word, so letters prove nothing.
_SPELLED_AN = ("ATM|EMI|FIR|HR|HTML|HTTP|LLM|MBA|MCA|MLA|MOU|MP|MRI|NDA|NGO|"
               "NOC|RTI|SBI|SMS|SOP|SSD|SSH|IPO|OTP|ETA|IT")
_SPELLED_A = "UPI|URL|USB|UFO"
_SPELLED = re.compile(
    r"(?<![\w'\-.])(?P<art>[Aa]n?) (?P<word>(?:" + _SPELLED_AN + "|"
    + _SPELLED_A + r")s?)(?![\w'])")
_X_RAY = re.compile(r"(?<![\w'\-.])a (?=[Xx][ -]ray\b)")
# "A apple a day": sentence-start "A" before these can't be a letter point.
_START_NOUNS = re.compile(
    r"(?P<lead>^|[.!?][ \t]+)A (?P<word>apple|orange|egg|elephant|umbrella|"
    r"email|engineer|hour|honest|idea|example|error|issue|old|interesting|"
    r"important|easy|extra|urgent|early|app)(?=\s+[a-z])")
_AN_START = re.compile(r"(?P<lead>^|[.!?][ \t]+)An (?P<word>[a-z][a-z'\-]*)")


def _spelled(m):
    word = m.group("word")
    before = m.string[: m.start()].rstrip().rsplit(None, 1)
    if before and before[-1].lower().strip(",:;") in _LETTER_BEFORE:
        return m.group(0)
    right = "a" if re.fullmatch(r"(?:" + _SPELLED_A + r")s?", word) else "an"
    if m.group("art")[0] == "A":
        if m.group("art") == "A" and word.startswith("IT"):
            return m.group(0)
        right = right.capitalize()
    return f"{right} {word}"


# No noun phrase starts with these: the "a" before them is the letter.
_AFTER_LETTER = {"is", "and", "or", "equals", "if", "as", "in", "at", "of", "are"}


def fix_articles(text):
    """Return `text` with "a"/"an" matched to the next word's sound."""

    def repl(m):
        article, word = m.group(1), m.group(2)
        if len(word) < 2:
            return m.group(0)  # "a b c", "an x": letters, not words
        before = text[: m.start()].rstrip().rsplit(None, 1)
        if before and before[-1].lower().strip(",:;") in _LETTER_BEFORE:
            return m.group(0)
        if word.lower() in _AFTER_LETTER:
            return m.group(0)  # "question a is b", "press a and then b"
        want = _wants_an(word)
        if want is None:
            return m.group(0)
        right = "an" if want else "a"
        return m.group(0) if right == article else f"{right} {word}"

    def start_an(m):
        if not _CONSONANT_SOUND.match(m.group("word")):
            return m.group(0)
        return f"{m.group('lead')}A {m.group('word')}"

    text = _ARTICLE.sub(repl, text)
    text = _SPELLED.sub(_spelled, text)
    text = _X_RAY.sub("an ", text)
    text = _START_NOUNS.sub(lambda m: f"{m.group('lead')}An {m.group('word')}", text)
    return _AN_START.sub(start_an, text)
