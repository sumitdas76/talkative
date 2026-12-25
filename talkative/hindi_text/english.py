"""
English inside Hindi speech: whole English phrases written in Devanagari,
words with two readings (पेन: pen or pain), names, and loanwords.
"""
# ruff: noqa: SIM905  (word lists read better as one string)

from . import lexicon
from .numbers import SMALL
from .roman import plain
from .tokens import merge, phrase_at


def _table(text):
    return {plain(k): v for k, v in (item.split("=") for item in text.split())}


# Words that, among other English words, mark a phrase as English.
_STRONG = _table("""
इज़=is आर=are यू=you द=the विल=will कैन=can मी=me माय=my माई=my नॉट=not ऑफ़=of आफ़्टर=after एंड=and
व्हाट=what वॉट=what दिस=this डोंट=don't डोन्ट=don't हैव=have हैज़=has वाज़=was वर=were यॉर=your युअर=your
वी=we शी=she दे=they थिंक=think प्लीज़=please थैंक=thank थैंक्स=thanks सॉरी=sorry गुड=good सी=see
टुमॉरो=tomorrow लेट्स=let's दैट्स=that's इट्स=it's आई'म=I'm आइम=I'm फ़ॉर=for विथ=with फ्रॉम=from
नो=no यस=yes सो=so मच=much हाउ=how व्हेन=when वेयर=where व्हाई=why हू=who एक्चुअली=actually
""")
_STRONG.pop(plain("दे"))  # "give" in Hindi
_MAY_I = (plain("मे"), plain("आई"))
_WEAK = _table("""
आई=I ही=he इट=it अ=a ए=a एन=an द=the टू=to बी=be इन=in ऑन=on एट=at बाय=by कम=come वे=way मे=may
हाय=hi हियर=here देयर=there कॉल=call बैक=back सेंड=send रिपोर्ट=report फ़ॉरगेट=forget मीटिंग=meeting
कनेक्ट=connect लंच=lunch स्टेटस=status वर्किंग=working नाइस=nice डे=day ओके=okay डन=done मॉर्निंग=morning
सर=sir वरी=worry प्रॉब्लम=problem चेक=check कन्फ़र्म=confirm ग्रेट=great रिलैक्स=relax श्योर=sure
पोस्टपोन्ड=postponed मंडे=Monday सिस्टर=sister हैप्पी=happy बर्थडे=birthday मैन=man मैच=match
फ़ाइल=file टुडे=today टाइम=time लेट=late ऑफिस=office एम=am वेरी=very नाउ=now दैट=that वेल=well गो=go
""")
_BYE, _BY = plain("बाय"), {plain(w) for w in "द".split()}
_NUMBER_EN = _table("वन=one टू=two थ्री=three फ़ोर=four फाइव=five फ़ाइव=five सिक्स=six सेवन=seven एट=eight "
                    "नाइन=nine टेन=ten")
_FIGURE = dict(zip("one two three four five six seven eight nine ten".split(), map(str, range(1, 11))))


def _english(words, i):
    p = words[i].p
    return _STRONG.get(p) or _WEAK.get(p)


def phrases(words):
    """Runs of two or more words that are all English, with at least one that
    can't be Hindi."""
    i = 0
    while i < len(words):
        if words[i].done:
            i += 1
            continue
        end = i
        while end < len(words) and not words[end].done and (
                _english(words, end) or (words[end].p in _NUMBER_EN and end > i)):
            end += 1
            if words[end - 1].post:
                break
        run = words[i:end]
        strong = sum(w.p in _STRONG for w in run) + (tuple(w.p for w in run[:2]) == _MAY_I)
        if len(run) >= 2 and strong:
            for k, w in enumerate(run):
                value = _STRONG.get(w.p) or _WEAK.get(w.p) or _NUMBER_EN.get(w.p)
                if w.p == _BYE:
                    after = run[k + 1].p if k + 1 < len(run) else ""
                    value = "by" if after in _BY or after in _NUMBER_EN else "bye"
                if value in _FIGURE and k and run[k - 1].p == _BYE:
                    value = _FIGURE[value]
                w.latin, w.kind = value, "english"
        i = max(end, i + 1)


def _fixed(word, latin=None, every=None, roman=None):
    word.latin, word.every, word.roman, word.locked = latin, every, roman, True


# (spoken words, one written form per word: ("latin" | "every" | "hindi", text))
_PHRASES = (
    ("पैन कार्ड", (("every", "PAN"), ("latin", "card"))),
    ("पिन कोड", (("every", "PIN"), ("latin", "code"))),
    ("वन वे", (("latin", "one"), ("latin", "way"))),
    ("गूगल मैप", (("roman", "Google"), ("roman", "Map"))),
    ("दुर्गा पूजा", (("roman", "Durga"), ("roman", "Puja"))),
    ("एन वक़्त", (("roman", "ain"), ("roman", "waqt"))),
    ("ए जी", (("roman", "ae"), ("roman", "ji"))),
)
_JOINED = (
    ("ई रिक्शा", "latin", "e-rickshaw"),
    ("वाई फाई", "latin", "WiFi"),
    ("यू टर्न", "latin", "U-turn"),
    ("टी टाइम", "latin", "tea time"),
    ("ई मेल", "latin", "email"),
)
_BEFORE_NAME = (("जे के", "टायर", "JK"), ("के के", "मेनन", "KK"))


def fixed_phrases(words):
    i = 0
    while i < len(words):
        for spoken, forms in _PHRASES:
            parts = tuple(plain(x) for x in spoken.split())
            if phrase_at(words, i, len(parts)) == parts:
                for k, (how, text) in enumerate(forms):
                    if not words[i + k].done:
                        _fixed(words[i + k], **{how: text})
        for spoken, how, text in _JOINED:
            parts = tuple(plain(x) for x in spoken.split())
            if phrase_at(words, i, len(parts)) == parts:
                _fixed(merge(words, i, len(parts)), **{how: text})
        for spoken, name, short in _BEFORE_NAME:
            parts = tuple(plain(x) for x in spoken.split()) + (plain(name),)
            if phrase_at(words, i, len(parts)) == parts:
                _fixed(merge(words, i, len(parts) - 1), every=short)
        i += 1


def _set(text):
    return {plain(w) for w in text.split()}


_RIDE_BEFORE = _set("स्कूल")
_RIDE_AFTER = _set("स्टॉप स्टैंड स्टेशन अड्डा कंडक्टर ड्राइवर पकड़ पकड़ी पकड़नी पकड़ो छूट मिस")
_CELL_ABOUT = _set("रिमोट बैटरी घड़ी टॉर्च")
_MEL_AFTER = _set("होना रखना खाना खाता खाती खाते खाए हो होता होती बिठाना मिलाप जोल")
_HOLE_ABOUT = _set("साँप चूहा चूहे चूहों घुस")
_MINE = _set("मेरा हमारा आपका तुम्हारा उसका उनका")
_HEAD_AFTER = _set("में पर पे दर्द के झुका झुकाओ झुकाकर चढ़ा चढ़ाया फोड़ खपाना पकड़ का आँखों")
_DOOR_AFTER = _set("लॉक बेल बंद खोलो खोल खोलना")
_BYE_BEFORE = _set("कहा बोला बोली बोले ओके टाटा")
_CHECK_IN_BEFORE = _set("कितने कब का के की टाइम")


def two_readings(words):
    """Words whose English or Hindi reading depends on their neighbours.
    "latin" means the English word, locked alone means the Hindi one."""
    all_words = {w.p for w in words}
    for i, w in enumerate(words):
        if w.done or w.locked:
            continue
        p = w.p
        before = words[i - 1].p if i else ""
        after = words[i + 1].p if i + 1 < len(words) else ""
        after2 = words[i + 2].p if i + 2 < len(words) else ""
        if p == plain("बस"):
            ride = before in _RIDE_BEFORE or after in _RIDE_AFTER or (
                after == plain("से") and after2[:1] in ("आ", "ज"))
            _fixed(w, latin="bus" if ride else None)
        elif p == plain("पेन"):
            pain = before == plain("में") or after in _set("किलर")
            _fixed(w, latin="pain" if pain else "pen")
        elif p == plain("सेल"):
            cell = all_words & _CELL_ABOUT
            _fixed(w, latin="cell" if cell else "sale")
        elif p == plain("मेल"):
            harmony = after in _MEL_AFTER or (before == plain("का") and i > 1
                                              and words[i - 2].p in _set("सब दोनों"))
            _fixed(w, latin=None if harmony else "mail")
        elif p == plain("बिल"):
            _fixed(w, latin=None if all_words & _HOLE_ABOUT else "bill")
        elif p == plain("सन"):
            _fixed(w, latin="son" if before in _MINE else None)
        elif p == plain("डोर"):
            _fixed(w, latin="door" if after in _DOOR_AFTER else None)
        elif p == _BYE and before in _BYE_BEFORE:
            _fixed(w, latin="bye")
        elif p == plain("सर"):
            _fixed(w, latin=None if after in _HEAD_AFTER else "sir")


def names(words):
    table = lexicon.names()
    i = 0
    while i < len(words):
        for n in (3, 2, 1):
            phrase = phrase_at(words, i, n)
            if phrase in table:
                section, latin = table[phrase]
                parts = latin.split(" ") if n > 1 else [latin]
                if len(parts) != n:
                    continue
                for w, text in zip(words[i:i + n], parts):
                    if w.done or w.locked:
                        continue
                    if section == "english":
                        _fixed(w, latin=text)
                    else:
                        _fixed(w, roman=text)
                        w.kind = "name"
                i += n - 1
                break
        i += 1


# English words written as two or glued, where one part alone means other things.
_PARTS = _table("अप=up इन=in डू=do शट=shut लैप=lap बुक=book")
_COMPOUNDS = set("log_up log_in sign_up sign_in set_up back_up pick_up pop_up start_up check_in check_up "
                 "shut_down lap_top book_mark".split())
_KARNA = _set("कर करें करो करना करने करनी करके करता करती करते किया कीजिए करूँ करूं होता होगा होने हो")


def compounds(words):
    for i in range(len(words) - 1):
        a, b = words[i], words[i + 1]
        if a.done or b.done or a.locked or b.locked or not phrase_at(words, i, 2):
            continue
        first = _PARTS.get(a.p) or lexicon.loan(a.dev)
        second = _PARTS.get(b.p) or lexicon.loan(b.dev)
        # "इन" is also "these": after other words it needs "करना" to follow.
        if f"{first}_{second}" not in _COMPOUNDS or lexicon.is_protected(a.dev):
            continue
        after = words[i + 2].p if i + 2 < len(words) else ""
        if second == "in" and first not in ("log", "sign") and not (
                after in _KARNA or (first == "check" and after in _CHECK_IN_BEFORE)):
            continue
        a.latin, b.latin = first, second


def loans(words):
    for w in words:
        if not (w.done or w.locked):
            w.latin = lexicon.loan(w.dev)


def number_word(p):
    return p in SMALL
