"""The words of one dictation, each with its punctuation and how to write it."""

import re

from .roman import plain

_CHUNK = re.compile(r"^([(\[{\"'“‘]*)(.*?)([)\]}\"'”’.,!?;:…" + chr(0x964) + chr(0x965) + r"]*)$", re.DOTALL)


class Word:
    """`dev` is the word as spoken. Written forms, strongest first: `every`
    (all styles), `latin` (mixed and roman), `roman` (roman only)."""

    __slots__ = ("dev", "every", "kind", "latin", "locked", "post", "pre", "roman")

    def __init__(self, dev, pre="", post=""):
        self.pre, self.dev, self.post = pre, dev, post
        self.every = self.latin = self.roman = None
        self.kind = ""          # "english" for a word of an English phrase, "name"
        self.locked = False     # a rule decided: the loan list leaves it alone

    @property
    def p(self):
        return plain(self.dev)

    @property
    def done(self):
        return self.every is not None or self.latin is not None


def split(text):
    words = []
    for chunk in text.split():
        pre, core, post = _CHUNK.match(chunk).groups()
        if not core:
            if words:
                words[-1].post += chunk
            continue
        words.append(Word(core, pre, post))
    return words


def joined(a, b):
    """True when nothing but a space stands between words a and b."""
    return not a.post and not b.pre


def phrase_at(words, i, n):
    """The plain forms of n words from i, or None if punctuation breaks them."""
    if i + n > len(words) or any(not joined(words[k], words[k + 1]) for k in range(i, i + n - 1)):
        return None
    return tuple(w.p for w in words[i:i + n])


def merge(words, i, n, dev=None):
    """Replace words[i:i+n] by one word and return it."""
    w = Word(dev or " ".join(x.dev for x in words[i:i + n]), words[i].pre, words[i + n - 1].post)
    words[i:i + n] = [w]
    return w
