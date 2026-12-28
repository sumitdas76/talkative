"""
Spoken symbol names -> literal characters.

The voice models write spoken symbol words ("underscore", "dot", "at
sign") as ordinary words, so "settings underscore window dot py" comes out
like that instead of "settings_window.py". Pure, local, rule-based (no
model, no network). English only (app.py skips it for other languages).

Every rule asks for proof that a symbol was meant: "dot", "underscore",
"hyphen" and the slashes convert only where they join name-like parts, and
words that are also ordinary English ("dash", "colon", "plus", "star")
only with "sign" or "symbol" after them. Anything unclear stays as spoken:
"the red dot on the map", "do not underscore the point" (master QA
2026-12-25; the old "convert every time" rule damaged those).

Runs on every dictation regardless of cleanup mode, and first, before
fillers, corrections and the grammar pass, so those see the finished
"settings_window.py". Currency, percent and hash-number signs need the
number beside them as digits, so numbers.py does those.
"""

import re

from . import config

# ---------------------------------------------------------------- word lists


def _words(spaced):
    """The words of a list written as one string, in order."""
    return dict.fromkeys(spaced.split()).keys()

# A symbol word after or before one of these is being talked about ("a
# hyphen", "do not underscore the point"), not typed.
_DETERMINERS = _words("""
a an the this that these those my your his her its our their some any no
each every another one two
""")
_SUBJECTS = _words("""
i you we they he she it who which to not will would should can could may
might must also only just really further please and or but do does did
""")
_LEFT_STOP = _DETERMINERS | _SUBJECTS
_UNDERSCORE_RIGHT_STOP = _DETERMINERS | _words("""
i you we they he she it to key character symbol sign how why what
""")
_JOIN_RIGHT_STOP = (_DETERMINERS - {"one", "two"}) | _words("""
i you we they he she it is are was were be in on of at to for with between
and or but if so not here there key character symbol sign how why what
when then
""")
_DOT_LEFT_STOP = _DETERMINERS | _words("""
i you we they he she it is are was were be in on of at to for with and or
but not there here
""")

# What may follow "dot" in a name. The weak ones are also everyday words,
# so they need more: nothing after them, or a name that is dotted already.
_EXTENSIONS = _words("""
com org net edu gov io uk py js ts jsx tsx json pdf txt csv html htm css
xlsx xls docx doc pptx ppt jpg jpeg png gif svg exe msi zip mp3 mp4 yml
yaml xml ini sql cpp java rb rs php xyz git pem csproj sln toml lock cfg
conf apk jar iso md
""")
_WEAK_EXTENSIONS = _words(
    "in ai co me app info dev path env log sh c h go us")
# Weak endings that are everyday words: "a red dot in", "the polka dot
# app" are about a dot, so a determiner before the name keeps them as said.
_PHRASE_ENDINGS = _words("in app me go us info")
_CODE_PREFIXES = _words(
    "os sys np pd self console json process document math")
_DOT_FILES = _words("env gitignore")

_MAIL_PROVIDERS = _words(
    "gmail yahoo outlook hotmail icloud protonmail rediffmail")
_MAILBOXES = _words("""
support accounts info admin sales contact billing finance hr careers help
hello feedback orders payroll
""")
_NOT_A_MAILBOX = _words("""
me him her them us it in out up on off more account accounts mail email
inbox id password photos files drive page website site form portal
""")
_HANDLE_BEFORE = _words("""
tag me ping mention cc handle is follow add dm message username id him her
them to
""")

# ---------------------------------------------------------------- helpers


def _word_before(text, start):
    """The word right before position `start` (only spaces between)."""
    m = re.search(r"([A-Za-z0-9_']+)[ \t]*$", text[:start])
    return m.group(1) if m else ""


def _word_after(text, end):
    m = re.match(r"[ \t]*([A-Za-z0-9_']+)", text[end:])
    return m.group(1) if m else ""


# ------------------------------------------------- underscore, hyphen, slash

_UNDERSCORES = re.compile(
    r"(?P<pre>[ \t]*)\b(?P<run>underscore(?:\s+underscore)*)\b(?P<post>[ \t]*)",
    re.IGNORECASE)
_HYPHEN = re.compile(r"(?P<pre>-?[ \t]*)\bhyphen\b(?P<post>[ \t]*)",
                     re.IGNORECASE)


def _underscore(m):
    text = m.string
    run = len(m.group("run").split())
    left = _word_before(text, m.start())
    right = _word_after(text, m.end())
    if run > 1:  # "underscore underscore init": nobody says that in prose
        lead = m.group("pre") if left.lower() in _LEFT_STOP else ""
        return lead + "_" * run + (m.group("post") if not right else "")
    if (not left or not right or left.lower() in _LEFT_STOP
            or right.lower() in _UNDERSCORE_RIGHT_STOP):
        return m.group(0)
    return "_"


def _hyphen(m):
    text = m.string
    left = _word_before(text, m.start())
    right = _word_after(text, m.end())
    if (not left or not right or left.lower() in _LEFT_STOP
            or right.lower() in _JOIN_RIGHT_STOP):
        return m.group(0)
    return "-"


_SLASH_WORDS = re.compile(
    r"[ \t]*\b(?P<run>(?:forward\s+slash|back\s*slash)"
    r"(?:\s+(?:forward\s+slash|back\s*slash))*)\b[ \t]*", re.IGNORECASE)


def _slash_words(m):
    text = m.string
    chars = "".join(
        "/" if w.lower().startswith("forward") else "\\"
        for w in re.findall(r"forward\s+slash|back\s*slash", m.group("run"),
                            re.IGNORECASE))
    before = text[:m.start()].rstrip()
    right = _word_after(text, m.end())
    if before.endswith((":", "~", "/", "\\")):
        return chars
    left = _word_before(text, m.start())
    if (not left or not right or left.lower() in _LEFT_STOP
            or right.lower() in _JOIN_RIGHT_STOP):
        return m.group(0)
    return chars


# ------------------------------------------------------------------- dots

_CHAIN = re.compile(
    r"(?<![\w.@-])[A-Za-z0-9_-]+(?:(?:[ \t]+dot[ \t]+|\.)[A-Za-z0-9_-]+)+"
    r"(?![A-Za-z0-9_-])", re.IGNORECASE)
_LINK = re.compile(r"([ \t]+dot[ \t]+|\.)", re.IGNORECASE)


_AT_DOMAIN = re.compile(
    r"[ \t]+at(?:[ \t]+the[ \t]+rate(?:[ \t]+of)?|[ \t]+sign)?[ \t]+"
    r"[A-Za-z0-9-]+(?:\.|[ \t]+dot[ \t]+)(?:com|org|net|edu|gov|io|in|co|uk)\b",
    re.IGNORECASE)


def _letter(part):
    return len(part) == 1 and part.isalpha() and part not in "ai"


def _codeish(part):
    return "_" in part or bool(re.search(r"[a-z][A-Z]", part))


def _chain(m):
    pieces = _LINK.split(m.group(0))
    parts, links = pieces[0::2], pieces[1::2]
    spoken = [i for i, link in enumerate(links) if link != "."]
    if not spoken:
        return m.group(0)
    low = [p.lower() for p in parts]
    ends = not re.match(r"[ \t]*[A-Za-z0-9]", m.string[m.end():]) or bool(
        re.match(r"[ \t]*(?:slash|forward)\b", m.string[m.end():], re.IGNORECASE))
    all_digits = all(p.isdigit() for p in parts)
    mailbox = bool(_AT_DOMAIN.match(m.string[m.end():]))  # "john dot smith at ..."
    # The furthest link that is proof: a known ending after it, or code.
    reach = -1
    for i in range(len(links)):
        left, right = low[i], low[i + 1]
        last = i + 1 == len(parts) - 1
        dotted = "." in links[:i] or "www" in low[:i + 1]
        before = low[i - 1] if i else _word_before(m.string, m.start()).lower()
        noun = right in _PHRASE_ENDINGS and before in _DETERMINERS
        if (all_digits or mailbox
                or right in _EXTENSIONS
                or (right in _WEAK_EXTENSIONS and (dotted or (last and ends and not noun)))
                or (left in _CODE_PREFIXES and right not in _JOIN_RIGHT_STOP)
                or _codeish(parts[i]) or _codeish(parts[i + 1])
                or _letter(left) or _letter(right)  # "o dot customer"
                or left == "www"):
            reach = i
    out = [parts[0]]
    for i, link in enumerate(links):
        before = low[i - 1] if i else _word_before(m.string, m.start()).lower()
        # "report_final v two dot docx"
        version = (low[i] in _NUMBERS and low[i + 1] in _EXTENSIONS
                   and (before in ("v", "version", "part") or _codeish(before)))
        if link != "." and i <= reach and (low[i] not in _DOT_LEFT_STOP or version):
            link = "."
        out += [link, parts[i + 1]]
    return "".join(out)


# "the dot env file" -> "the .env file".
_DOT_FILE = re.compile(
    r"(?P<lead>(?:^|\b(?:the|a|in|to|my|your|our|edit|open|check|commit)\b)"
    r"[ \t]+)dot[ \t]+(?P<name>env|gitignore)\b", re.IGNORECASE)

# "the dot net build" -> "the .net build".
_DOT_NET = re.compile(
    r"(?P<lead>(?:^|\b(?:the|a|and|in|to|on|of|with|for|our|my)\b)[ \t]+)"
    r"dot[ \t]+net(?=[ \t]+(?:build|core|framework|developer|developers|app|"
    r"project|add|new|run|test|sdk|runtime|code|for)\b)", re.IGNORECASE)

# "... goes dot dot dot" at the end.
_ELLIPSIS = re.compile(r"(?<=[A-Za-z])[ \t]+dot[ \t]+dot[ \t]+dot\b\.?(?=\s*$)",
                       re.IGNORECASE)

# ------------------------------------------------------------------ colon

_COLON = re.compile(
    r"(?P<pre>[ \t]+)(?P<name>semi[ -]?colon|colon)[ \t]+(?:sign|symbol)\b"
    r"(?P<post>[ \t]*)", re.IGNORECASE)


# "three colon sign one" -> "3:1".
_RATIO = re.compile(
    r"\b(?P<a>\d+|[A-Za-z]+)[ \t]+colon[ \t]+(?:sign|symbol)[ \t]+"
    r"(?P<b>\d+|[A-Za-z]+)\b", re.IGNORECASE)


def _ratio(m):
    a, b = m.group("a"), m.group("b")
    if not (_NUMBERISH.fullmatch(a) and _NUMBERISH.fullmatch(b)):
        return m.group(0)
    return f"{_NUMBERS.get(a.lower(), a)}:{_NUMBERS.get(b.lower(), b)}"


def _colon(m):
    text = m.string
    left = _word_before(text, m.start())
    if not left or left.lower() in _DETERMINERS:
        return m.group(0)
    if m.group("name").lower() != "colon":
        return ";" + m.group("post")
    glue = re.match(r"(?:forward\s+slash|back\s*slash)", text[m.end():],
                    re.IGNORECASE)
    return ":" + ("" if glue else m.group("post"))


# ------------------------------------------------------------ URL, "at" sign

_DOMAIN = (r"(?:[A-Za-z0-9-]+\.)+(?:com|org|net|edu|gov|io|in|ai|co|uk|dev|app"
           r"|info|xyz)")
# "github.com slash testuser slash demo". All the slashes must join up, or
# none are changed (never half an address).
_URL_PATH = re.compile(
    r"\b(?P<host>" + _DOMAIN + r")(?P<path>(?:(?:[ \t]+slash[ \t]+|/)"
    r"[A-Za-z0-9_-]+)+)", re.IGNORECASE)


def _url_path(m):
    rest = re.split(r"[.!?]\s", m.string[m.end():])[0]
    if re.search(r"\bslash\b", rest, re.IGNORECASE):
        return m.group(0)
    return m.group("host") + re.sub(r"[ \t]+slash[ \t]+", "/", m.group("path"),
                                    flags=re.IGNORECASE)


_DIGIT_SLASH = re.compile(r"(?<=\d)[ \t]+slash[ \t]+(?=\d)", re.IGNORECASE)

_AT_SIGN = re.compile(r"[ \t]*\bat[ \t]+(?:sign|symbol)\b[ \t]*", re.IGNORECASE)


def _at_sign(m):
    text = m.string
    left = _word_before(text, m.start())
    right = _word_after(text, m.end())
    if not right:
        return m.group(0)
    if left and re.match(_DOMAIN, text[m.end():], re.IGNORECASE):
        return "@"  # an email address
    if right.lower() in _JOIN_RIGHT_STOP | {"up", "out", "off"}:
        return m.group(0)
    if left and left.lower() not in _HANDLE_BEFORE:
        return m.group(0)  # "stare at sign boards"
    return (" " if left else "") + "@"


_EMAIL = re.compile(
    r"(?<![\w.@-])(?P<local>[A-Za-z0-9._-]*[A-Za-z0-9_])"
    r"(?P<at>[ \t]+at(?:[ \t]+the[ \t]+rate(?:[ \t]+of)?)?[ \t]+)"
    r"(?P<domain>" + _DOMAIN + r")(?![A-Za-z0-9-]|['\u2019]s\b|\.[A-Za-z0-9]"
    r"|[ \t]+dot\b)",
    re.IGNORECASE)


def _email(m):
    local, domain = m.group("local"), m.group("domain")
    low = local.lower()
    before = _word_before(m.string, m.start()).lower()
    rate = "rate" in m.group("at").lower()
    provider = domain.lower().split(".")[0] in _MAIL_PROVIDERS
    if not (rate
            or re.search(r"[._\d]", local)
            or (before in ("mail", "email") and low not in _NOT_A_MAILBOX)
            or (low in _MAILBOXES and before in ("to", "mail", "email", ""))
            or (provider and low not in _NOT_A_MAILBOX and _is_name(local)
                and _mail_meant(m.string, m.start()))):
        return m.group(0)  # "read more at github.com"
    # The model's sentence capitals ("John.smith", "Gmail.com") don't
    # belong in an address.
    if local[1:] == local[1:].lower() and re.search(r"[._]", local):
        local = local.lower()
    return f"{local}@{domain.lower()}"


_MAIL_CUE = re.compile(
    r"\b(?:e-?mail(?:s|ed|ing)?|mail(?:s|ed|ing)?|address|id|write|send|sent|"
    r"forward|contact|reach|cc|bcc|copy|invite|login|log in|sign in)\b", re.IGNORECASE)


def _mail_meant(text, start):
    """"I saw Ramesh at yahoo.com" is a place; an address has a mail word
    before it in the sentence, or "to", or stands alone."""
    before = re.split(r"[.!?]\s", text[:start])[-1]
    return (not before.strip() or bool(_MAIL_CUE.search(before))
            or bool(re.search(r"\b(?:to|is|and|or)\s+$", before, re.IGNORECASE)))


def _is_name(word):
    from .continuation import _ordinary  # no ordinary word: a person's name
    return not _ordinary(word)


_WWW = re.compile(r"\bwww\.(?=[a-z0-9])", re.IGNORECASE)

# ------------------------------------------------------- symbols with names

_NUMBERS = {w: str(i) for i, w in enumerate(_words(
    "zero one two three four five six seven eight nine ten eleven twelve "
    "thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty"))}
_NUMBERISH = re.compile(r"\d+(?:\.\d+)?|" + "|".join(_NUMBERS), re.IGNORECASE)

_R_AND_D = re.compile(r"\b([A-Z])[ \t]+ampersand[ \t]+([A-Z])\b")
_AMPERSAND = re.compile(
    r"(?P<pre>[ \t]+)ampersand(?P<named>[ \t]+(?:sign|symbol))?\b(?=[ \t]+\w)",
    re.IGNORECASE)


def _ampersand(m):
    left = _word_before(m.string, m.start())
    right = _word_after(m.string, m.end())
    if (not left or left.lower() in _LEFT_STOP
            or right.lower() in _JOIN_RIGHT_STOP - {"the"}):
        return m.group(0)
    return m.group("pre") + "&"


_OPERATOR = re.compile(
    r"(?<![\w.])(?P<a>\d+|[A-Za-z]+)[ \t]+(?P<op>plus|equals)[ \t]+"
    r"(?:sign|symbol)[ \t]+(?P<b>\d+|[A-Za-z]+)(?![\w.]\w)", re.IGNORECASE)


def _operator(m):
    a, b = m.group("a"), m.group("b")

    def operand(x):
        return _NUMBERISH.fullmatch(x) or (len(x) == 1 and x.lower() not in "a")

    if not (operand(a) and operand(b)):
        return m.group(0)
    if _NUMBERISH.fullmatch(a) or _NUMBERISH.fullmatch(b):
        a, b = _NUMBERS.get(a.lower(), a), _NUMBERS.get(b.lower(), b)
    return f"{a} {'+' if m.group('op').lower() == 'plus' else '='} {b}"


# "hash tag X" / "hash sign X" with a word. (With a number: numbers.py.)
_HASH = re.compile(
    r"\b(?:hash[ \t]?tag|hash[ \t]+(?:sign|symbol))[ \t]+"
    r"(?P<word>[A-Za-z][A-Za-z0-9_]*)", re.IGNORECASE)


def _hash(m):
    word = m.group("word")
    left = _word_before(m.string, m.start()).lower()
    if (left in _DETERMINERS or word.lower() in _NUMBERS
            or word.lower() in _JOIN_RIGHT_STOP | {
                "trended", "trends", "campaign", "feature", "symbol", "sign",
                "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
                "eighty", "ninety", "hundred", "from", "into"}):
        return m.group(0)
    return "#" + word


# A named symbol put where the name stood: "asterisk symbol", "dash sign".
_NAMED = re.compile(
    r"(?P<pre>[ \t]+)(?P<name>asterisk|dash)[ \t]+(?:sign|symbol)\b",
    re.IGNORECASE)


def _named(m):
    left = _word_before(m.string, m.start()).lower()
    if not left or left in _DETERMINERS:
        return m.group(0)
    return m.group("pre") + {"asterisk": "*", "dash": "-"}[m.group("name").lower()]


# ---------------------------------------------------------------- brackets

_SQUARE = re.compile(
    r"\bopen(?:ing)?[ \t]+square[ \t]+bracket\b,?[ \t]*(?P<in>[^.!?\n]*?)"
    r",?[ \t]*\bclosed?[ \t]+square[ \t]+bracket\b", re.IGNORECASE)
_ROUND = re.compile(
    r"\bopen(?:ing)?[ \t]+(?:round[ \t]+)?(?:bracket|parenthesis)\b,?[ \t]*"
    r"(?P<in>[^.!?\n]*?),?[ \t]*\b(?:closed?|closing)[ \t]+(?:round[ \t]+)?"
    r"(?:bracket|parenthesis)\b", re.IGNORECASE)


def _bracket(pair):
    def fix(m):
        inside = m.group("in").strip()
        if not inside:
            return m.group(0)
        inside = _NUMBERS.get(inside.lower(), inside)
        return pair[0] + inside + pair[1]
    return fix


# ------------------------------------------------------------------ quotes

_QUOTE_OPEN = re.compile(
    r"\b(?:open[ \t]+quotes?|quote(?![ \t]+(?:of|for|from)\b))\b",
    re.IGNORECASE)
_QUOTE_CLOSE = re.compile(r"\b(?:unquote|close[ \t]+quotes?)\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])[ \t\n]+")


_SAYING = _words("""
said says say saying wrote writes written called calls titled named replied
replies asked asks shouted reads stated states termed labelled labeled marked
""")
_QUOTE_AFTER = re.compile(
    r"[ \t]*(?:$|[,.;:!?)]|(?:and|but|or|so|because|then|which|while|when|on|in|at|to|for|from|with"
    r"|by|as|about|before|after)\b)",
    re.IGNORECASE)


def _quote_cue(head):
    head = head.rstrip()
    words = re.findall(r"[\w']+", head.lower())
    if not words:
        return False
    if words[-1] in _SAYING or words[-2:] == ["i", "quote"]:
        return True
    return head.endswith((",", ":")) and words[-1] not in ("please", "kindly")


def _quote_sentence(s):
    closes = list(_QUOTE_CLOSE.finditer(s))
    if len(closes) != 1:
        return s
    close = closes[0]
    opens = [m for m in _QUOTE_OPEN.finditer(s)
             if m.end() <= close.start()]
    if len(opens) != 1:
        return s
    opener = opens[0]
    # A bare "quote" is usually the verb or the noun: it needs a saying word or
    # a pause before it, and "unquote" must end the quoted part.
    if (opener.group(0).lower() == "quote"
            and not (_quote_cue(s[:opener.start()])
                     and _QUOTE_AFTER.match(s, close.end()))):
        return s
    inside = s[opener.end():close.start()].strip(" ,:")
    if not inside:
        return s
    head, tail = s[:opener.start()], s[close.end():]
    if (re.fullmatch(r"[.!?]", tail)
            and _word_before(head.rstrip(", "), len(head.rstrip(", "))).lower()
            in ("said", "replied", "asked", "shouted", "wrote")):
        inside, tail = inside + tail, ""
    return f'{head}"{inside}"{tail}'


def _quotes(text):
    if not _QUOTE_CLOSE.search(text):
        return text
    gaps = _SENTENCE.findall(text)
    parts = [_quote_sentence(s) for s in _SENTENCE.split(text)]
    return "".join(p + g for p, g in zip(parts, gaps + [""]))


# ------------------------------------------------------- spoken punctuation

_PUNCT = {"comma": ",", "full stop": ".", "question mark": "?",
          "exclamation mark": "!", "new line": "\n", "new paragraph": "\n\n"}
_SPOKEN_PUNCT = re.compile(
    r"(?P<before>[,.]?[ \t]*)\b(?P<name>comma|full[ \t]+stop|question[ \t]+mark"
    r"|exclamation[ \t]+mark|new[ \t]+line|new[ \t]+paragraph)\b(?![ \t]+signs?\b)"
    r"(?P<after>[,.!?]?[ \t]*)", re.IGNORECASE)


def apply_spoken_punctuation(text):
    """"comma", "full stop", "new line" ... as marks. Only with the
    SPOKEN_PUNCTUATION switch on. "a comma", "the new line" stay words."""

    def fix(m):
        if _word_before(m.string, m.start("name")).lower() in _DETERMINERS:
            return m.group(0)
        mark = _PUNCT[re.sub(r"\s+", " ", m.group("name").lower())]
        before = m.group("before").strip()
        if mark.startswith("\n"):
            last = m.string[:m.start()].rstrip()[-1:]
            stop = "." if mark == "\n\n" and not before and last.isalnum() else ""
            return before + stop + mark
        return mark + " "

    out = _SPOKEN_PUNCT.sub(fix, text)
    if out == text:
        return text
    out = re.sub(r"[ \t]+([,.?!])", r"\1", out)
    out = re.sub(r"[ \t]*\n[ \t]*", "\n", out).strip(" \t")
    return re.sub(r"([.?!]\s+|\n)([a-z])",
                  lambda m: m.group(1) + m.group(2).upper(), out)


# ---------------------------------------------------------------- the stage


# A "dot" left over after a web address at the very end is its full stop.
_END_DOT = re.compile(r"(?P<host>" + _DOMAIN + r")[ \t]+dot\.?[ \t]*$", re.IGNORECASE)


def apply_spoken_symbols(text):
    """Convert spoken symbol names into their characters, only where the
    words around them show a symbol was meant."""
    if not text or not config.ENABLE_SPOKEN_SYMBOLS:
        return text
    text = _DOT_FILE.sub(lambda m: m.group("lead") + "." + m.group("name"), text)
    text = _DOT_NET.sub(lambda m: m.group("lead") + ".net", text)
    text = _ELLIPSIS.sub("...", text)
    text = _COLON.sub(_colon, _RATIO.sub(_ratio, text))
    text = _UNDERSCORES.sub(_underscore, text)
    text = _HYPHEN.sub(_hyphen, text)
    text = _CHAIN.sub(_chain, text)
    text = _SLASH_WORDS.sub(_slash_words, text)
    text = _END_DOT.sub(r"\g<host>.", text)  # "example dot com dot"
    text = _URL_PATH.sub(_url_path, text)
    text = _DIGIT_SLASH.sub("/", text)
    text = _AT_SIGN.sub(_at_sign, text)
    text = _EMAIL.sub(_email, text)
    text = _WWW.sub("www.", text)
    text = _R_AND_D.sub(r"\1&\2", text)
    text = _AMPERSAND.sub(_ampersand, text)
    text = _OPERATOR.sub(_operator, _OPERATOR.sub(_operator, text))
    text = _HASH.sub(_hash, text)
    text = _NAMED.sub(_named, text)
    text = _SQUARE.sub(_bracket("[]"), text)
    text = _ROUND.sub(_bracket("()"), text)
    text = _quotes(text)
    if config.SPOKEN_PUNCTUATION:
        text = apply_spoken_punctuation(text)
    return text
