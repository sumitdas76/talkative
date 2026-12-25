"""
Full stops inside a dictation. The models write no punctuation, so a long
dictation arrives as one sentence.

A full stop goes after a finite verb when the next words clearly open a new
clause, or, for a model that knows its word times, when the speaker paused
there. A pause anywhere else means nothing. Where in doubt there is no mark:
a wrong break is worse than a missing one.
"""


import re

from .roman import plain

_DANDA = chr(0x964)


def _set(text):
    return {plain(w) for w in text.split()}


class Paused(str):
    """A transcript that also knows which of its words (counted by spaces)
    the speaker paused after. It is the same string to everything else."""

    def __new__(cls, text, pauses):
        self = super().__new__(cls, text)
        self.pauses = frozenset(pauses)
        return self


# A longer stretch may hold a question word without being a question.
_QUESTION_WORDS = 12

# Verbs that can end a sentence.
_COPULA = _set("है हैं था थी थे थीं हूँ")
_PAST = _set("गया गई गयी गए गये दिया दिए दिये लिया किया किए किये पड़ा पड़ी पड़े चाहिए होगा होगी होंगे चुका चुकी चुके")
# The future, by its ending: "दूँगा", "जाएँगे".
_FUTURE = re.compile(plain("(?:ूँ|ऊँ|ओ|ो|ए|े|एँ|ें|ओं|ों)(?:गा|गी|गे)$"))
_POLITE = _set("दीजिए दीजिये कीजिए कीजिये लीजिए लीजिये दें करें")
# Imperatives that are only sure after their own verb: "भेज दो", not "मुझे दो".
_BARE = _set("दो दे लो देना लेना करना जाना आना निकलना")
_ROOTS = _set("कर भेज बता रख दे ले पूछ आ मत ना न रुक बोल लिख देख सुन")
# The next word is a verb of its own, or ties the two halves together.
_NEVER_NEXT = _set("है हैं था थी थे थीं हूँ हो होगा होगी होंगे होता होती होते चाहिए पड़ेगा पड़ता पड़ा "
                   "कि के की का को से में पर तक ने वाला वाली वाले लायक "
                   "या और तो जो जिसे जिसमें जिससे ना न नहीं भी ही "
                   "लेकिन मगर परंतु क्योंकि इसलिए जब जहाँ जैसे अगर यदि ताकि जबकि")

# Words that open a new clause.
_OPEN = _set("मैंने हमने उन्होंने उसने आपने तुमने इन्होंने इसने तूने "
             "मुझे हमें उसे उसको उन्हें उनको आपको तुम्हें तुमको मुझको हमको "
             "उसके उसकी इसके इसकी उनके उनकी इनके इनकी इसमें उसमें इससे उससे "
             "वहाँ इस इन इसीलिए please प्लीज़ धन्यवाद")
_DID = _set("किया किए किये")
# A subject may also trail its sentence ("अच्छा है ये"), so more must follow.
_SUBJECT = _set("मैं हम तुम आप तू वो वह ये यह")
_MINE = _set("मेरा मेरी")
_TIMES = _set("सुबह शाम रात दोपहर")

# A clause opened by one of these: the next finite verb ends that clause, not
# the sentence.
_RELATIVE = _set("जो जब अगर यदि जैसे जैसा जहाँ जितना जितनी जितने जिस जिसने जिसको जिसे जिसका जिसकी जिसके "
                 "जैसे-जैसे जैसेजैसे जिन जिन्होंने जिन्हें हालाँकि चूँकि यद्यपि")
# ...unless its other half has already come ("जब ... तो").
_PARTNER = _set("तो तब")
# "मुझे लगता है हम पहुँच जाएँगे": what follows belongs to the verb.
_COMPLEMENT = _set("लगता लगती लगा पता मालूम सोचा सोचता सोचती कहा बोला बोली कहता कहती कहते बताया बताओ "
                   "पूछा मतलब देखो देखा सुनो सुना मानना चाहता चाहती यानी")
_LIKED = _set("अच्छा अच्छी अच्छे बुरा बुरी बढ़िया मज़ेदार")
_WHEN = _set("जब अगर यदि")
_FIRST_OTHER = _set("भी से तो")  # "फिर भी", "फिर से"
_JOINERS = _set("लेकिन मगर परंतु")
# "... नहीं होना चाहिए यह manager ने साफ़ कहा": "this" points back.
_POINTS_BACK = _set("यह ये वह वो ऐसा")


def _finite(ps, i):
    p = ps[i]
    if p in _COPULA or p in _PAST or p in _POLITE or _FUTURE.search(p):
        return True
    return p in _BARE and i > 0 and ps[i - 1] in _ROOTS


def _open_clause(part):
    """True when part's last verb belongs to a relative or conditional clause."""
    waiting = False
    for i, p in enumerate(part[:-1]):
        if p in _RELATIVE:
            waiting = True
        elif p in _PARTNER or (waiting and _finite(part, i) and not _finite(part, i + 1)):
            waiting = False
    return waiting


def _trailing_agent(ps, i):
    """"कांड किए हम लोगों ने": who did it, said after the verb."""
    return ps[i] in _DID and ps[i + 1] in _SUBJECT and plain("ने") in ps[i + 2:i + 4]


def _leads(ps, i):
    """"जब वो आते हैं तो ...", "फिर एक दिन ...": bound to what follows, so
    the sentence before it is over."""
    if ps[i] in _WHEN:
        return bool(_PARTNER & set(ps[i + 2:i + 12]))
    return ps[i] == plain("फिर") and len(ps) - i > 3 and ps[i + 1] not in _FIRST_OTHER


def _tells(ps, start, i):
    """The verb at i has what follows as its object. "अच्छा लगता है" does not."""
    return any(ps[k] in _COMPLEMENT and not (k and ps[k - 1] in _LIKED)
               for k in range(max(start, i - 3), i + 1))


def _opens(ps, i):
    """True when ps[i] clearly starts a new clause."""
    p, rest = ps[i], len(ps) - i
    if _leads(ps, i):
        return True
    if p in _SUBJECT:
        return rest > 2 and not (p in _POINTS_BACK and _COMPLEMENT & set(ps[i + 1:i + 6]))
    if p in _OPEN:
        return rest > 1
    if p in _MINE and rest > 3 and ps[i + 1] == plain("एक"):  # "मेरा एक दोस्त"
        return True
    if rest > 2 and ps[i + 1] == plain("ने"):
        return True
    return rest > 2 and p in _TIMES and ps[i + 1] == plain("को")


def positions(ps, paused=()):
    """(full stops, commas): indexes in `ps` (plain words of one stretch with
    no punctuation) that each mark goes after."""
    stops, commas, start = [], [], 0
    for i in range(len(ps) - 1):
        if not _finite(ps, i):
            continue
        after = ps[i + 1]
        if after in _JOINERS:
            if i - start >= 2 and len(ps) - i > 3:
                commas.append(i)
            continue
        if (after in _NEVER_NEXT and not _leads(ps, i + 1)) or i - start < 2 or len(ps) - i < 3:
            continue
        if not (i in paused or _opens(ps, i + 1)):
            continue
        if _open_clause(ps[start:i + 1]) or _trailing_agent(ps, i) \
                or _tells(ps, start, i):
            continue
        stops.append(i)
        start = i + 1
    return stops, commas


def raw_pauses(words, pauses):
    """The Word objects the speaker paused after. `pauses` are (plain word,
    nth time it is said), so the words the rules merged don't shift them."""
    seen, out = {}, set()
    for w in words:
        n = seen.get(w.p, 0)
        seen[w.p] = n + 1
        if (w.p, n) in pauses:
            out.add(id(w))
    return out


def keys(text, indexes):
    """(plain word, nth time) for the words of `text` at `indexes`."""
    seen, out = {}, set()
    for i, word in enumerate(text.split()):
        p = plain(word.strip(".,?!" + _DANDA))
        n = seen.get(p, 0)
        seen[p] = n + 1
        if i in indexes:
            out.add((p, n))
    return out


def apply(words, question, pauses=frozenset()):
    """Put the marks on `words`, leaving what is already punctuated alone.
    `question` tells whether a sentence of plain words asks something."""
    paused = raw_pauses(words, pauses)
    start = 0
    for end in range(1, len(words) + 1):
        if end < len(words) and not words[end - 1].post:
            continue
        part = words[start:end]
        ps = [w.p for w in part]
        stops, commas = positions(ps, {i for i, w in enumerate(part) if id(w) in paused})
        for i in commas:
            part[i].post = ","
        begin = 0
        for i in stops:
            short = i + 1 - begin <= _QUESTION_WORDS
            part[i].post = "?" if short and question(ps[begin:i + 1]) else _DANDA
            begin = i + 1
        # The last piece of a split stretch has its own end mark.
        start = end
