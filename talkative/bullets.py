"""
Spoken points typed as bullets.

"We need three things. First, book the hall. Second, send the invites.
Third, order the food." becomes

    We need three things:
    • Book the hall
    • Send the invites
    • Order the food

User request 2026-10-11. Pure, local, rule-based, like the rest of the
cleanup. A list needs at least two markers counting up from one with no
gaps ("first ... second ...", "firstly ... secondly ...", "point one ...
point two ...", "number one ... number two ..."; "finally"/"lastly" may
close it), and every marker must open a clause -- start of the text,
after . ! ? : ; or a comma, optionally followed by "and". That keeps
"the first time ... a second chance" and "wait a second" as prose.

Spoken letters count too (user report 2026-10-23: "A never lie. B always
sleep. C play Fortnite." stayed one paragraph): "a" must open a clause,
like the markers above, but "b", "c" ... only need to stand alone --
speech-to-text often runs them into the sentence ("a. This b that C
then."). A lone "b" or "c" is rare in prose; "plan B", "vitamin C" and
"a B in maths" are excluded by the word before them.

Anything that doesn't qualify is returned unchanged.
"""

import re

_ORDINAL = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
}
_LY = {"firstly": 1, "secondly": 2, "thirdly": 3, "fourthly": 4,
       "fifthly": 5}
_CARDINAL = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
             "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_CLOSERS = ("finally", "lastly")

BULLET = "• "

# A marker at a clause start. Group "lead" is the boundary before it, kept
# with the text in front; the marker itself and its comma are dropped.
_MARKER = re.compile(
    r"(?P<lead>^|[.!?:;,]\s*|\n\s*)(?:and\s+)?"
    r"(?P<marker>first\s+of\s+all"
    r"|(?:first|second|third|fourth|fifth|sixth|[1-6](?:st|nd|rd|th))\s+point"
    r"(?=\s*[,.:;\u2026]|\s+[-\u2013]\s)"
    r"|(?:point|number|step)\s+(?:[a-z]+|\d+)"
    r"|[1-9](?:st|nd|rd|th)|[a-z]+)"
    # "Step 1. Open settings.": the marker's own full stop.
    # "First point; ...", "First point - ...", "First point... ...".
    r"(?P<comma>\s*[,:]|(?<=point)(?:\s*[;\u2026]|\s*\.+|\s+[-\u2013])"
    r"|(?:(?<=\d)|(?<=one)|(?<=two)|(?<=three)|(?<=four)|(?<=five))\s*\.)?(?=\s)",
    re.IGNORECASE,
)

# A single letter a-h standing alone ("i" is the pronoun), optionally with
# its own "." ")" or ",". Group "lead" as in _MARKER.
_LETTER_MARKER = re.compile(
    r"(?P<lead>^|[.!?:;,]\s*|\n\s*|\s)(?:and\s+)?(?P<marker>[a-h])(?P<punct>[.),])?(?=\s)",
    re.IGNORECASE,
)
# Words that make a following letter a name, grade or label, not a point.
_LETTER_OWNERS = {
    "plan", "option", "vitamin", "grade", "type", "class", "section", "part",
    "category", "group", "column", "row", "block", "building", "gate", "wing",
    "floor", "level", "tier", "size", "cup", "model", "series", "phase", "track",
    "a", "an", "the", "got", "get", "an", "my", "his", "her", "their", "our",
    "your", "point", "letter", "and", "or", "between",
}

_DIGIT_MARKER = re.compile(r"(?:^|(?<=\s))(?P<marker>(?P<n>[1-9])\.)\s+(?=[A-Za-z])")


def _marker_value(marker):
    m = marker.lower().split()
    if m[:3] == ["first", "of", "all"]:
        return 1
    if len(m) == 2 and m[1] == "point":
        if m[0] in _ORDINAL:
            return _ORDINAL[m[0]]
        if re.fullmatch(r"[1-9](?:st|nd|rd|th)", m[0]):
            return int(m[0][0])
    if len(m) == 2:
        tail = m[1]
        if tail.isdigit():
            return int(tail)
        return _CARDINAL.get(tail)
    word = m[0]
    # Azure (Indian English) writes spoken ordinals as digits: "3rd order
    # the food" (live QA 2026-10-24: the third point stayed in the second).
    if re.fullmatch(r"[1-9](?:st|nd|rd|th)", word):
        return int(word[0])
    if word in _CLOSERS:
        return "close"
    return _ORDINAL.get(word) or _LY.get(word)


# After a marker with no comma, colon or full stop, these show a sentence
# about it ("Step 1 is easy", "Point two of the plan"), not an item.
_NOT_AN_ITEM = {
    "is", "are", "was", "were", "am", "be", "been", "being", "will", "would",
    "shall", "should", "can", "could", "may", "might", "must", "do", "does",
    "did", "of", "to", "in", "on", "at", "for", "from", "with", "by", "and",
    "or", "but", "than", "that", "which", "who", "as", "isn't", "wasn't",
    "won't", "can't", "doesn't", "didn't", "went", "came", "got", "took",
    "made", "ran", "gave", "felt", "became", "found", "left", "said",
}


def _starts_item(rest):
    m = re.match(r"\s*([a-z']+)", rest, re.IGNORECASE)
    if not m:
        return True
    w = m.group(1).lower()
    if w in _NOT_AN_ITEM:
        return False
    # A lone word is an item ("Number three tickets."), not a verb.
    if not re.match(r"[ \t]*[a-z0-9]", rest[m.end():], re.IGNORECASE):
        return True
    # "takes", "started": a verb about the marker. An item starts "Take".
    if w.endswith("s") and not w.endswith("ss") and len(w) > 2:
        return False
    return not (w.endswith("ed") and len(w) > 4
                and w not in ("proceed", "embed", "shred", "speed", "succeed"))


def _find_markers(text):
    """(start, end, value) for each candidate marker, in text order. start
    is where the marker (or its "and") begins, end is past its comma."""
    found = []
    for m in _MARKER.finditer(text):
        value = _marker_value(m.group("marker"))
        if value is None:
            continue
        # A bare ordinal needs its comma ("First, book the hall") or to
        # start a sentence; "point one" / "firstly" / "first of all" are
        # unambiguous enough without one.
        bare = (m.group("marker").lower() in _ORDINAL
                or re.fullmatch(r"[1-9](?:st|nd|rd|th)", m.group("marker").lower()))
        if bare and not m.group("comma") and not re.search(
                r"(^|[.!?:\n])\s*$", m.group("lead")):
            continue
        if not m.group("comma") and not _starts_item(text[m.end():]):
            continue
        found.append((m.start() + len(m.group("lead")), m.end(), value))
    # Whisper sometimes writes spoken points as its own inline list:
    # "1. The build is green 2. The release is tomorrow".
    for m in _DIGIT_MARKER.finditer(text):
        # "Step 1." is one marker ("step 1"), not a "1." after "Step".
        if not any(a <= m.start("marker") < b for a, b, _ in found):
            found.append((m.start("marker"), m.end(), int(m.group("n"))))
    return sorted(found)


def _letter_markers(text):
    """(start, end, value) for spoken letters, a=1, b=2 ..."""
    found = []
    for m in _LETTER_MARKER.finditer(text):
        value = ord(m.group("marker").lower()) - 96
        lead = m.group("lead")
        clause_start = lead == "" or bool(re.search(r"[.!?:;,\n]", lead))
        if value == 1 and not clause_start:
            continue  # "a" mid-clause is the article
        before = text[:m.start("marker")].split()
        prev = before[-1].lower().strip(".,;:!?") if before else ""
        if prev in _LETTER_OWNERS and not (value > 1 and prev in ("and", "or")
                                           and clause_start):
            continue
        found.append((m.start("marker"), m.end(), value))
    return found


def _ordered_run(found):
    """The longest run counting 1, 2, 3 ... (optionally ending with a
    closer), as a list of markers; [] if there's no run of two."""
    best = []
    for i, (_, _, v) in enumerate(found):
        if v != 1:
            continue
        run, want = [found[i]], 2
        for item in found[i + 1:]:
            if item[2] == want:
                run.append(item)
                want += 1
            elif item[2] == "close" and len(run) >= 2:
                run.append(item)
                break
        # On a tie the later "first" is where the list really starts
        # ("Firstly, a note. First point ... Second point ...").
        if len(run) >= 2 and len(run) >= len(best):
            best = run
    return best


_JOINERS = {"and", "or", "nor", "to", "vs", "versus", "plus"}

# A marker that was "Nth point" with its punctuation ("First point,").
_POINT_MARKER = re.compile(
    r"\b(?:\w+(?:st|nd|rd|th|ly)|first|second|third)\s+point\b", re.IGNORECASE)
_BARE_ORDINAL = re.compile(
    r"(?:and\s+)?(?:first|second|third|fourth|fifth|sixth|[1-6](?:st|nd|rd|th))",
    re.IGNORECASE)
# "point out", "point the camera": "point" is what to do, not the marker.
_POINT_VERB = _NOT_AN_ITEM | {
    "out", "the", "it", "this", "these", "those", "a", "an", "your", "my", "our",
    "his", "her", "their", "them", "him", "me", "us", "toward", "towards",
}


def _drop_point(text, run, items):
    """"First point, hire. Second point sell." -> the comma was missed the
    second time, so the second item still starts "point". Dropped only when
    another marker of this list proves "Nth point" is the marker: a list of
    point guards keeps the word."""
    if not any(_POINT_MARKER.search(text[a:b]) for a, b, _ in run):
        return items
    out = []
    for (start, end, _), item in zip(run, items):
        m = re.match(r"\s*point[ \t]+(?=([A-Za-z']+))", item, re.IGNORECASE)
        if (m and m.group(1).lower() not in _POINT_VERB
                and _BARE_ORDINAL.fullmatch(text[start:end].strip())):
            item = item[m.end():]
        out.append(item)
    return out

_SENTENCE_END = re.compile(r"[.!?](?=\s+[A-Z])")


def _clean_item(s):
    s = s.strip()
    s = re.sub(r"[,;]?\s+and$", "", s, flags=re.IGNORECASE)
    s = s.rstrip(",;: ").strip()
    if s[:1].islower():
        s = s[0].upper() + s[1:]
    return s


def format_bullets(text):
    if not text or "\n" in text:
        return text  # already laid out (grammar pass made its own list)
    run = _ordered_run(_find_markers(text)) or _ordered_run(_letter_markers(text))
    if not run:
        return text

    lead = text[:run[0][0]].strip()
    items = []
    for k, (start, end, _) in enumerate(run):
        stop = run[k + 1][0] if k + 1 < len(run) else len(text)
        items.append(text[end:stop])
    items = _drop_point(text, run, items)

    # The last item ends at its first sentence when the others were single
    # sentences; what follows is a closing remark, typed after the list.
    tail = ""
    single = all(len(_SENTENCE_END.findall(i.strip().rstrip(".!?"))) == 0
                 for i in items[:-1])
    if single:
        m = _SENTENCE_END.search(items[-1])
        if m:
            tail = items[-1][m.end():].strip()
            items[-1] = items[-1][:m.end()]

    items = [_clean_item(i) for i in items]
    # "A and B are fine": an item that is only a joining word means the
    # markers were the subject of a sentence, not points.
    if any(not i or i.lower().strip(".") in _JOINERS for i in items):
        return text
    if single:
        items = [i[:-1] if i.endswith(".") else i for i in items]

    lines = []
    if lead:
        lines.append(re.sub(r"[.,;:]*$", "", lead) + ":")
    lines += [BULLET + i for i in items]
    if tail:
        lines.append(tail)
    return "\n".join(lines)
