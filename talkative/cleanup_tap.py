"""
Clean up what Talkative just typed, on a tap of the rewrite key
(PROJECT_CHECKS "Feature 2026-12-02"). Hold the rewrite key and speak =
rewrite the selection (rewrite.py); a quick tap = fix the punctuation,
capitals and sentence breaks of the text Talkative typed last in this box,
"...9th December does that sound right" -> "...9th December. Does that
sound right". Cloud and English only.

Only Talkative's own text, never text typed by hand (the user's decision):
every paste is remembered here, and a tap cleans the longest run of the
latest pastes that the box still shows exactly as typed, ending at the
cursor with nothing after it on that line. A run never starts with a piece
that was fitted into existing text (a join, or typed after a mid-sentence
word): on its own it would get a capital or a full stop that belongs to
the user's text around it.

Strict: the model may change punctuation, capitals and spaces, never the
words (`same_words`: the same words and symbols the same number of times).
Measured on 40 real passages (tools/cleanup_tap_eval.py, 2026-12-02): kept
18 fixes, blocked every harmful reply, lost 3 borderline fixes.

This module is the pure part (tools/cleanup_tap_test.py); app.py reads the
screen, calls the model and replaces the changed span.
"""

import re
import threading
from collections import Counter

from . import config

NOTHING_HERE = ("Nothing Talkative typed here to clean up. Tap the rewrite key "
                "right after dictating.")
EDITED = "This text was changed after Talkative typed it, so it was left as it is."
TEXT_AFTER = ("There's text after the cursor, so nothing was cleaned up. Tap right "
              "after dictating at the end of a line.")
SELECTED = "Some text is selected. Click at the end of what Talkative typed and tap again."
CANT_READ = "Couldn't read the text here, so nothing was cleaned up."
NO_FIX = "Couldn't find anything to fix."
CANT_SELECT = "Couldn't select the text here, so it was left as it is."
UNDONE = "The change didn't come out as expected, so it was undone."
ENGLISH_ONLY = "Cleaning up works for English text only."
NOT_HERE = "Cleaning up doesn't work in this terminal."
KEYS_HELD = "Keys were still held down, so nothing was cleaned up. Tap again."

_NBSP = chr(0xA0)
_MAX_PIECES = 30
_lock = threading.Lock()
_hwnd = None
_pieces = []  # (text as pasted, characters taken back before it, fitted into text)


def nb(s):
    """U+00A0 read as a space: the new Outlook's editor reports a typed
    space as one (2026-12-02). Same length, so positions still line up."""
    return (s or "").replace(_NBSP, " ")


# Box-drawing characters: Claude Code draws its input box with them.
_BOX = re.compile("[─-╿]")


def collapsed(s):
    return " ".join(_BOX.sub(" ", nb(s)).split())


def _join(pieces):
    s = pieces[0][0]  # the first piece's take-back hit text before the run
    for text, back, _ in pieces[1:]:
        if back:
            s = s[:-back] if back <= len(s) else ""
        s += text
    return s


def _ends_with(seen, run, terminal):
    if terminal:
        return collapsed(seen).endswith(collapsed(run))
    seen = nb(seen)
    return seen.endswith(run) or seen.endswith(run.rstrip())


def note_paste(text, take_back, hwnd, fitted=False, before=None, terminal=False):
    """A dictation was pasted into window `hwnd` (after `take_back`
    Backspaces). `fitted`: it was fitted into existing text (a join, or
    typed after a mid-sentence word). `before`: the text before the cursor
    just before this paste (None if unknown). The run carries on only in
    the same window, right after the run's own text; otherwise it starts
    again with this piece."""
    global _hwnd
    with _lock:
        if _pieces and hwnd == _hwnd and before is not None:
            # `before` is a short read (screen_context.around_caret's 80
            # characters): its end must be the run's end. It is read before
            # any take-back, so the whole run is still there.
            tail = _join(_pieces)[-60:]
            if not _ends_with(before, tail, terminal):
                _pieces.clear()
        else:
            _pieces.clear()
        _hwnd = hwnd
        _pieces.append((text, take_back, bool(fitted or take_back)))
        del _pieces[:-_MAX_PIECES]


def reset():
    """Something Talkative typed isn't prose it may clean (a code line, a
    list, a rewrite): start again from the next paste."""
    global _hwnd
    with _lock:
        _pieces.clear()
        _hwnd = None


def replaced(hwnd, text):
    """The run was cleaned up: the box now shows `text` as one piece."""
    global _hwnd
    with _lock:
        _pieces.clear()
        _pieces.append((text, 0, False))
        _hwnd = hwnd


def after_ok(after):
    """Nothing after the cursor on its line (spaces, a terminal's padding
    and box border don't count): the model's closing full stop can't land
    in front of the user's own words."""
    if after is None:
        return True
    line = re.split(r"[\r\n]", nb(after), maxsplit=1)[0]
    return not _BOX.sub("", line).strip()


def find(hwnd, before, terminal=False):
    """What a tap may clean up: (text, its trailing whitespace) for the
    longest run of the latest pastes into `hwnd` that `before` (the text
    before the cursor) ends with, at most config.CLEANUP_MAX_CHARS; or
    (None, reason). Terminals add line breaks where a line wraps when read
    (screen_context._text), so there whitespace is compared loosely; the
    positions used to replace come from what was typed, not what was read."""
    with _lock:
        pieces = list(_pieces) if hwnd == _hwnd else []
    if not pieces:
        return None, NOTHING_HERE
    if before is None:
        return None, CANT_READ
    seen = nb(before)
    for k in range(len(pieces), 0, -1):
        if pieces[-k][2]:
            continue  # fitted into existing text: never the start of a run
        run = _join(pieces[-k:])
        body = run.rstrip()
        if not body.strip() or body[0].isspace() or len(body) > config.CLEANUP_MAX_CHARS:
            continue
        if terminal:
            # Read loosely, count from what was typed: a terminal's input
            # keeps the space typed after the text even when the screen
            # read drops it, and Backspaces must cover it.
            if collapsed(seen).endswith(collapsed(body)):
                return body, run[len(body):]
            continue
        if seen.endswith(run):
            return body, run[len(body):]
        if seen.endswith(body):  # the box dropped the space typed after it
            return body, ""
    return None, EDITED


# Words and the symbols that carry meaning (50%, $5, C#, and/or, -5); a
# token is everything between spaces with sentence punctuation trimmed, so
# a word in any script counts whole (\w alone splits Devanagari).
_TRIM = ".,;:!?\"'()[]{}‘’“”…"


def _words(s):
    s = (s or "").replace("’", "'").replace("‑", "-").replace("…", " ")
    out = Counter()
    for tok in nb(s).split():
        tok = tok.strip(_TRIM).lower()
        if tok and set(tok) - set("-–—"):
            out[tok] += 1
    return out


def same_words(old, new):
    """The same words and symbols, each the same number of times; case,
    sentence punctuation and spacing may differ."""
    return _words(old) == _words(new)


def check(old, out):
    """(cleaned text, None) when the model's `out` may replace `old`, else
    (None, reason for the user)."""
    out = (out or "").strip()
    if not out or out == old.strip():
        return None, NO_FIX
    if not same_words(old, out):
        return None, NO_FIX
    return out, None


def changed_span(old, new, margin=0):
    """(start, end, replacement): old[start:end] becomes `replacement`, the
    smallest stretch that differs, widened by `margin` unchanged characters
    each side where there are any (so reading the selection back proves it
    is in the right place, and a pure insertion or deletion still selects
    and pastes something)."""
    i = 0
    n = min(len(old), len(new))
    while i < n and old[i] == new[i]:
        i += 1
    j = 0
    while j < n - i and old[-1 - j] == new[-1 - j]:
        j += 1
    start = max(0, i - margin)
    end = min(len(old), len(old) - j + margin)
    return start, end, new[start:len(new) - (len(old) - end)]
