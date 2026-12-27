"""
Full stops inside a dictation. The models write no punctuation, so a long
dictation arrives as one sentence.

A full stop goes after a finite verb when the next words clearly open a new
clause, or when the speaker paused there. A pause anywhere else means nothing. Where in doubt there is no mark:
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

# Verb forms that may end a sentence but often don't: they count only where
# the speaker paused. The present without "है" ("मजबूर कर देता"), by its own
# list of verbs: "रास्ता" and "पता" end the same way.
_HABIT = re.compile("^(?:" + "|".join(sorted(_set(
    "कर दे ले जा आ हो रह बोल सुन देख चल मिल खा पी सो बैठ उठ बन लिख पढ़ रख सक पा डाल निकल पहुँच समझ "
    "भूल खेल बेच ख़रीद भेज दौड़ हँस रो गा नाच सीख ढूँढ़ बदल माँग जीत हार काट तोड़ खोल पकड़ छोड़ लड़ डर मर "
    "घूम लौट गिर बच पड़ आज़मा बना बढ़ा दिखा सिखा समझा कमा चला लगा बुला बजा उठा"), key=len, reverse=True))
    + ")" + plain("(?:ता|ती|ते)") + "$")
_SAID_AFTER_PAUSE = _set(
    "हो आया आयी आई आए आये उठा उठी उठे बैठा बैठी बैठे निकला निकली निकले पहुँचा पहुँची पहुँचे मिला मिली मिले "
    "रहा रही रहे चला चली चले रुका रुकी रुके गिरा गिरी गिरे लौटा लौटी लौटे मरा मरी मरे बचा बची बचे भागा भागी भागे "
    "खाया पिया सोया रोया भेजा रखा दिखा दिखी दिखे डाला ख़रीदा बेचा छोड़ा तोड़ा जीता हारा सीखा "
    "करो जाओ आओ लाओ दीजिएगा कीजिएगा लीजिएगा रखो बैठो उठो चलो रुको भेजो लिखो पढ़ो खाओ बनाओ लगाओ छोड़ो "
    "दिखाओ बुलाओ हटाओ खोलो रखिए भेजिए आइए जाइए बैठिए")
_GAVE = _set("दी ली")  # "भेज दी"; alone it is also Delhi's short form and "of"
_HAPPENED = _set("हुआ हुई")
_NOTHING_HAPPENED = _set("नहीं क्या कुछ")
# After a pause too, these carry on the verb before them ("करते ‖ हुए").
_CARRIES_ON = _set("हुआ हुई हुए हुये समय वक़्त वक्त ही गया गई गयी गए गये रहा रही रहे लगा लगी लगे दिया दी दिए "
                   "लिया ली लिए किया सकता सकती सकते जाता जाती जाते बिना बग़ैर")
_BECAUSE_OF = _set("के")  # "बारिश के चलते"

# Words that open a new clause.
_OPEN = _set("मैंने हमने उन्होंने उसने आपने तुमने इन्होंने इसने तूने "
             "मुझे हमें उसे उसको उन्हें उनको आपको तुम्हें तुमको मुझको हमको "
             "उसके उसकी इसके इसकी उनके उनकी इनके इनकी इसमें उसमें इससे उससे "
             "वहाँ इस इन इसीलिए please प्लीज़ धन्यवाद")
# "मिल जाएगी मुझे वापस", "चाहिए आपको अभी": these also trail their verb.
_TO_WHOM = _set("मुझे हमें उसे उसको उन्हें उनको आपको तुम्हें तुमको मुझको हमको")
_DID = _set("किया किए किये")
# A subject may also trail its sentence ("अच्छा है ये"), so more must follow.
_SUBJECT = _set("मैं हम तुम आप तू वो वह ये यह")
_MINE = _set("मेरा मेरी")
_SOMETIMES = plain("कभी")
_ALSO = (plain("साथ"), plain("ही"))
# "... थी इसलिए मुझे देर हो गई" is one sentence; after this many words and a
# pause "इसलिए" starts the next.
_SO = plain("इसलिए")
_SO_WORDS = 8
_TIMES = _set("सुबह शाम रात दोपहर")

# A clause opened by one of these: the next finite verb ends that clause, not
# the sentence.
_RELATIVE = _set("जो जब अगर यदि जैसे जैसा जहाँ जितना जितनी जितने जिस जिसने जिसको जिसे जिसका जिसकी जिसके "
                 "जैसे-जैसे जैसेजैसे जिन जिन्होंने जिन्हें हालाँकि चूँकि यद्यपि")
_LIKE = _set("जैसे जैसा")
# ...unless its other half has already come ("जब ... तो").
_PARTNER = _set("तो तब उतना उतनी उतने")
_OTHER_HALF = _set("वो वह वे उस उसे उसको उसका उसकी उसके उसने उन उन्हें उनको उनका उनकी उनके उन्होंने "
                   "वहाँ वही वैसे वैसा उतना उतनी उतने इसलिए मैं हम")
# "मुझे लगता है हम पहुँच जाएँगे": what follows belongs to the verb.
_COMPLEMENT = _set("लगता लगती लगा पता मालूम सोचा सोचता सोचती कहा बोला बोली कहता कहती कहते बताया बताओ "
                   "पूछा मतलब देखो देखा सुनो सुना मानना चाहता चाहती यानी")
_LIKED = _set("अच्छा अच्छी अच्छे बुरा बुरी बढ़िया मज़ेदार")
_WHEN = _set("जब अगर यदि")
_FIRST_OTHER = _set("भी से तो")  # "फिर भी", "फिर से"
_JOINERS = _set("लेकिन मगर परंतु")
# "... नहीं होना चाहिए यह manager ने साफ़ कहा": "this" points back.
_POINTS_BACK = _set("यह ये वह वो ऐसा")


# "मान लीजिए किसी company का ...": opens a sentence, never ends one.
_SUPPOSE = {(plain("मान"), p) for p in _set("लीजिए लीजिये लो लें")}


def _finite(ps, i):
    p = ps[i]
    if i and (ps[i - 1], p) in _SUPPOSE:
        return False
    if p in _COPULA or p in _PAST or p in _POLITE or _FUTURE.search(p):
        return True
    return p in _BARE and i > 0 and ps[i - 1] in _ROOTS


def _may_end(ps, i):
    """True for a verb that ends a sentence when the speaker paused after it."""
    if _finite(ps, i):
        return True
    p, before, after = ps[i], ps[i - 1] if i else "", ps[i + 1] if i + 1 < len(ps) else ""
    if after in _CARRIES_ON or after == p or before in _BECAUSE_OF:
        return False
    if p in _GAVE:
        return before in _ROOTS
    if p in _HAPPENED:
        return before in _NOTHING_HAPPENED
    return p in _SAID_AFTER_PAUSE or bool(_HABIT.match(p))


def _open_clause(part):
    """True when part's last verb belongs to a relative or conditional clause."""
    waiting = False
    for i, p in enumerate(part[:-1]):
        # "SIP जैसे terms": "like", which opens nothing
        if p in _RELATIVE and not (p in _LIKE and i and not _finite(part, i - 1)):
            waiting = True
        elif p in _PARTNER or (waiting and _finite(part, i) and not _finite(part, i + 1)):
            waiting = False
    return waiting


def _trailing_relative(part, after):
    """"ये शहर है जिसे लोग देखने आते हैं": the main clause came first, so the
    sentence ends with the relative one, unless its other half follows
    ("जो पैसे बचे हैं उन्हें ..."). Only trusted where the speaker paused."""
    for i in range(len(part) - 2, 1, -1):
        if part[i] in _RELATIVE:
            return _finite(part, i - 1) and after not in _OTHER_HALF
    return False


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
    if rest > 3 and (p, ps[i + 1]) in _SUPPOSE:
        return True
    if (p, *ps[i + 1:i + 2]) == _ALSO:  # "साथ ही investment करने से पहले ..."
        return rest > 4 and ps[i + 2] not in _NEVER_NEXT
    if p == _SOMETIMES:  # "... निकल जाता है। कभी कभी हमें ...", not "... है कभी कभी"
        return rest > 4 and ps[i + 1] == p
    if p in _SUBJECT:
        return rest > 2 and not (p in _POINTS_BACK and _COMPLEMENT & set(ps[i + 1:i + 6]))
    if p in _OPEN:
        return rest > (3 if p in _TO_WHOM else 1)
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
        if not (_may_end(ps, i) if i in paused else _finite(ps, i)):
            continue
        after = ps[i + 1]
        if after in _JOINERS:
            if i - start >= 2 and len(ps) - i > 3:
                commas.append(i)
            continue
        so = after == _SO and i in paused and i + 1 - start >= _SO_WORDS
        if (after in _NEVER_NEXT and not so and not _leads(ps, i + 1)) or i - start < 2 or len(ps) - i < 3:
            continue
        if not (i in paused or _opens(ps, i + 1)):
            continue
        if (_open_clause(ps[start:i + 1])
                and not (i in paused and _trailing_relative(ps[start:i + 1], after))) \
                or _trailing_agent(ps, i) \
                or _tells(ps, start, i):
            continue
        stops.append(i)
        start = i + 1
    return stops, commas


# How far from the measured spot a pause's verb may be, in seconds of speech:
# further when a new clause clearly follows, or when the pause is long and the
# verb is one of the sure ones.
_NEAR_SECONDS = 0.6
_NEAR_SURE = 0.9
_LONG_PAUSE = 0.7
_NEAR_LONG_PAUSE = 1.5


def near(text, silences, speech):
    """Indexes of the words of `text` a pause goes with, for a model that
    gives no word times. `silences`: (seconds of speech before it, its length)
    for each pause; `speech`: seconds of speech in all. A word's place is its
    share of the letters (within a word 86 times in 100), so a pause goes to
    the nearest verb a sentence can end on, and nowhere if none is close."""
    words = text.split()
    ps = [plain(w.strip(".,?!" + _DANDA)) for w in words]
    # a digit is a word when spoken, a nought is not ("300000")
    sizes = [len(w) + 1 + sum(-1 if c == "0" else 3 for c in w if c.isdigit()) for w in words]
    total = sum(sizes)
    ends, said = [], 0
    for i in range(len(words) - 1):
        said += sizes[i]
        if _may_end(ps, i) and (ps[i + 1] == _SO or ps[i + 1] not in _NEVER_NEXT):
            ends.append((said / total * speech, i))
    out = set()
    for at, length in silences:
        away, i = min(((abs(end - at), i) for end, i in ends), default=(1e9, 0))
        reach = _NEAR_SECONDS
        if ends and _finite(ps, i):
            reach = _NEAR_LONG_PAUSE if length >= _LONG_PAUSE else _NEAR_SURE
        if ends and _opens(ps, i + 1):
            reach = _NEAR_LONG_PAUSE
        if away <= reach:
            out.add(i)
    return out


def own_marks(text):
    """Maya writes some of its full stops as a lone "l" ("करना चाहिए l हर दिन").
    The text without those that follow a verb, and the indexes of the words
    they came after. Any other "l" ("size l चाहिए") stays."""
    words, marked = [], set()
    for word in text.split():
        if word == "l" and words and _may_end([plain(w) for w in words], len(words) - 1):
            marked.add(len(words) - 1)
        else:
            words.append(word)
    return " ".join(words), marked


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
