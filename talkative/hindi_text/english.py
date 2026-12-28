"""
English inside Hindi speech: whole English phrases written in Devanagari,
words with two readings (पेन: pen or pain), names, and loanwords.
"""
# ruff: noqa: SIM905  (word lists read better as one string)

from . import forms, lexicon, sounds
from .numbers import SCALES, SMALL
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
नो=no इफ=if इनटू=into इन्टू=into ऑल=all यस=yes सो=so मच=much हाउ=how व्हेन=when वेयर=where व्हाई=why हू=who एक्चुअली=actually
""")
_STRONG.pop(plain("दे"))  # "give" in Hindi
_MAY_I = (plain("मे"), plain("आई"))
_I_AM = (plain("आई"), plain("एम"))
_KNOWS = {plain(w) for w in "यू आई डोंट डोन्ट वी".split()}
_OFF = plain("ऑफ़")
# After "off", never after the "of" of "बैंक ऑफ़ इंडिया".
_OFF_AFTER = {plain(w) for w in (
    "कर करें करो करना करने करनी करके करता करती करते किया की कीजिए करूँ करूंगा करूँगा है हैं था थी थे हो होता होगा होने "
    "रहेगा रहेगी रहता रखो रखना रखें ले लो लेना लिया लूँगा दे दो मिलेगा मिला मिल चाहिए क्या पर भी ही तो और या नहीं मत "
    "के का से में चल").split()}


def _is_off(words, i):
    """"लाइट ऑफ़ कर दो", "हाफ़ डे ऑफ़": off, not of."""
    return words[i].p == _OFF and (
        bool(words[i].post) or i + 1 == len(words) or words[i + 1].p in _OFF_AFTER)
_WEAK = _table("""
आई=I ही=he इट=it अ=a ए=a एन=an द=the टू=to बी=be इन=in ऑन=on एट=at बाय=by कम=come वे=way मे=may
हाय=hi हियर=here देयर=there कॉल=call बैक=back सेंड=send रिपोर्ट=report फ़ॉरगेट=forget मीटिंग=meeting
कनेक्ट=connect लंच=lunch स्टेटस=status वर्किंग=working नाइस=nice डे=day ओके=okay डन=done मॉर्निंग=morning
सर=sir वरी=worry प्रॉब्लम=problem चेक=check कन्फ़र्म=confirm ग्रेट=great रिलैक्स=relax श्योर=sure
पोस्टपोन्ड=postponed मंडे=Monday सिस्टर=sister हैप्पी=happy बर्थडे=birthday मैन=man मैच=match
फ़ाइल=file टुडे=today फ़ाइन=fine रेडी=ready बिज़ी=busy कमिंग=coming गोइंग=going हेल्प=help टाइम=time लेट=late ऑफिस=office एम=am वेरी=very नाउ=now बट=but मोर=more डू=do दैट=that वेल=well गो=go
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
        two = tuple(w.p for w in run[:2])
        strong = sum(w.p in _STRONG for w in run) + (two == _MAY_I) + (two == _I_AM and len(run) > 2)
        if len(run) >= 2 and strong:
            for k, w in enumerate(run):
                value = _STRONG.get(w.p) or _WEAK.get(w.p) or _NUMBER_EN.get(w.p)
                if w.p == _BYE:
                    after = run[k + 1].p if k + 1 < len(run) else ""
                    value = "by" if after in _BY or after in _NUMBER_EN else "bye"
                if value in _FIGURE and k and run[k - 1].p == _BYE:
                    value = _FIGURE[value]
                if w.p == plain("नो") and k and (run[k - 1].p in _KNOWS or (
                        run[k - 1].p == plain("मी") and k > 1 and run[k - 2].p == plain("लेट"))):
                    value = "know"  # "you know", "let me know"
                elif w.p == plain("लेट") and k + 1 < len(run) and run[k + 1].p == plain("मी"):
                    value = "let"
                elif _is_off(words, i + k):
                    value = "off"
                w.latin, w.kind = value, "english"
        i = max(end, i + 1)


def _fixed(word, latin=None, every=None, roman=None):
    word.latin, word.every, word.roman, word.locked = latin, every, roman, True


# (spoken words, one written form per word: ("latin" | "every" | "hindi", text))
_PHRASES = (
    ("टू व्हीलर", (("latin", "two"), ("latin", "wheeler"))),
    ("थ्री व्हीलर", (("latin", "three"), ("latin", "wheeler"))),
    ("फोर व्हीलर", (("latin", "four"), ("latin", "wheeler"))),
    ("पैन कार्ड", (("every", "PAN"), ("latin", "card"))),
    ("व्हाट इस द", (("latin", "what"), ("latin", "is"), ("latin", "the"))),
    ("वॉट इस द", (("latin", "what"), ("latin", "is"), ("latin", "the"))),
    ("पिन कोड", (("every", "PIN"), ("latin", "code"))),
    ("रोल नंबर", (("latin", "roll"), ("latin", "number"))),
    ("एग रोल", (("latin", "egg"), ("latin", "roll"))),
    ("स्प्रिंग रोल", (("latin", "spring"), ("latin", "roll"))),
    ("होल नाइट", (("latin", "whole"), ("latin", "night"))),
    ("होल डे", (("latin", "whole"), ("latin", "day"))),
    ("सी यू लेटर", (("latin", "see"), ("latin", "you"), ("latin", "later"))),
    ("कॉल मी लेटर", (("latin", "call"), ("latin", "me"), ("latin", "later"))),
    ("कॉल यू लेटर", (("latin", "call"), ("latin", "you"), ("latin", "later"))),
    ("कम ऑन", (("latin", "come"), ("latin", "on"))),
    ("मी टू", (("latin", "me"), ("latin", "too"))),
    ("वन वे", (("latin", "one"), ("latin", "way"))),
    ("गूगल मैप", (("roman", "Google"), ("roman", "Map"))),
    ("दुर्गा पूजा", (("roman", "Durga"), ("roman", "Puja"))),
    ("एन वक़्त", (("roman", "ain"), ("roman", "waqt"))),
    ("ए जी", (("roman", "ae"), ("roman", "ji"))),
)
_JOINED = (
    ("निफ्टी फिफ्टी", "latin", "Nifty 50"),
    ("nifty fifty", "latin", "Nifty 50"),
    ("पीई रेशियो", "latin", "PE ratio"),
    ("p e ratio", "latin", "PE ratio"),
    ("ई रिक्शा", "latin", "e-rickshaw"),
    ("वाई फाई", "latin", "WiFi"),
    ("यू टर्न", "latin", "U-turn"),
    ("टी टाइम", "latin", "tea time"),
    ("ई मेल", "latin", "email"),
    ("होल सेल", "latin", "wholesale"),
)
_BEFORE_NAME = (("जे के", "टायर", "JK"), ("के के", "मेनन", "KK"))


_WORSHIP_BEFORE = {plain("घर"), plain("मंदिर")}


def fixed_phrases(words):
    i = 0
    while i < len(words):
        for spoken, written in _PHRASES:
            parts = tuple(plain(x) for x in spoken.split())
            if phrase_at(words, i, len(parts)) == parts:
                for k, (how, text) in enumerate(written):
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
        # the prayer, not the name
        if words[i].p == plain("पूजा") and not words[i].done and (
                (i and words[i - 1].p in _WORSHIP_BEFORE) or (i + 1 < len(words) and words[i + 1].p == plain("पाठ"))):
            _fixed(words[i], roman="pooja")
        i += 1


def _set(text):
    return {plain(w) for w in text.split()}


_OWNER = _set("मेरे तेरे तुम्हारे हमारे आपके उसके उनके इसके किसी के अपने")
_CONTROL = _set("नहीं न कर करना करो करें करने करके करता करती हो होता होती रखो रखना रखें")
_RIDE_BEFORE = _set("स्कूल")
_RIDE_AFTER = _set("स्टॉप स्टैंड स्टेशन अड्डा कंडक्टर ड्राइवर पकड़ पकड़ी पकड़नी पकड़ो छूट मिस")
_CELL_ABOUT = _set("रिमोट बैटरी घड़ी टॉर्च")
_MEL_AFTER = _set("होना रखना खाना खाता खाती खाते खाए हो होता होती बिठाना मिलाप जोल")
_HOLE_ABOUT = _set("साँप चूहा चूहे चूहों घुस")
_MINE = _set("मेरा हमारा आपका तुम्हारा उसका उनका")
_HEAD_AFTER = _set("में पर पे दर्द के झुका झुकाओ झुकाकर चढ़ा चढ़ाया फोड़ खपाना पकड़ का आँखों")
_DOOR_AFTER = _set("लॉक बेल बंद खोलो खोल खोलना")
_BYE_BEFORE = _set("कहा बोला बोली बोले ओके टाटा")
_WAIT_AFTER = _set("कर करें करो करना करने करनी करके करता करती करते किया कीजिए करूँ करूं करूँगा करूँगी करेंगे करेगा करवा")
_SHARED_AFTER = _set("गया गई गयी गए गये जा जाता जाती जाते जाएगा जाएगी जाना जाए चुका चुकी चुके रहा रही रहे कर के")
_VEHICLE = _set("गाड़ी कार बाइक स्कूटर स्कूटी ऑटो ट्रक")
_CROSSED = _set("सड़क रोड नदी पुल रास्ता सिग्नल चौराहा बॉर्डर सीमा लाइन हद गेट")
_PARK_BEFORE = _set("पास ही यहाँ वहाँ बाहर सामने नीचे किनारे")
_CHECK_IN_BEFORE = _set("कितने कब का के की टाइम")


_FEE_BEFORE = _set("प्रोसेसिंग लेट एनुअल एंट्री मंथली कोर्स जॉइनिंग मेंबरशिप कंसल्टेशन ट्यूशन एग्जाम "
                   "एप्लीकेशन रजिस्ट्रेशन प्लेटफॉर्म डिलीवरी एडमिशन processing late annual entry monthly")
_PER_TIME = _set("सेकंड सेकेंड सेकण्ड second आवर अवर hour")
_PER_BEFORE = _set("अर्निंग अर्निंग्स इनकम कॉस्ट प्राइस रुपये रुपए earning earnings income cost price")
_PER_EACH = _set("शेयर पर्सन मंथ ईयर डे share person month year day")
_SPACE = _set("सनलाइट सन मून स्पेस यूनिवर्स सैटेलाइट प्लैनेट ऑर्बिट sunlight sun moon space universe satellite planet orbit")
_DEBT_AFTER = _set("इंस्ट्रूमेंट इंस्ट्रूमेंट्स फंड फंड्स फ़ंड फ़ंड्स मार्केट instruments instrument fund funds market")
_AWAITED = _set("रहता रहेगा था है")
_COUNT = set(SMALL) | set(SCALES) | _set("आधा ढाई डेढ़ कितने कुछ प्रति per")
_TRACKED = _set("आईडी आइडी नंबर लिंक स्टेटस नम्बर id number link status")
_TRACKED_BEFORE = _set("ऑर्डर पार्सल लाइव जीपीएस शिपमेंट कूरियर एक्सपेंस टाइम order parcel live gps shipment courier expense time")


_BODY = _set("सिर कमर पीठ बैक घुटने घुटनों घुटना पेट गर्दन कंधे कंधा दाँत दांत सीने चेस्ट जॉइंट हेड नेक मसल टखने एड़ी")
_HURTS = _BODY | _set("पैर पैरों टाँग टांग उंगली कान")
_LAY = _set("जा जाओ जाइए जाऊँ जाऊं जाएँ जाना जाता जाती जाते गया गई गयी गए गये गयीं")
_LATE_FOR = _set("ऑफिस ऑफ़िस स्कूल कॉलेज क्लास मीटिंग काम ट्रेन फ्लाइट बस पार्टी स्टेशन एयरपोर्ट एग्जाम घर शादी डिनर लंच "
                 "office school college class meeting train flight bus party")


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
            # "मेरे बस में नहीं", "बस में करना" are about control
            power = before in _OWNER
            ride = before in _RIDE_BEFORE or after in _RIDE_AFTER or (not power and (
                (after == plain("से") and after2[:1] in ("आ", "ज"))
                or (after == plain("में") and after2 not in _CONTROL)))
            _fixed(w, latin="bus" if ride else None)
        elif p == plain("पेन"):
            pain = (after in _set("किलर हो होता होती हुआ") or bool(all_words & _BODY)
                    or (before == plain("में") and i > 1 and words[i - 2].p in _HURTS))
            _fixed(w, latin="pain" if pain else "pen")
        elif p == _OFF:
            if _is_off(words, i):
                _fixed(w, latin="off")
        elif p == plain("लेट"):  # "लेट जाओ": lie down; "ऑफिस लेट गया": late
            if after in _LAY and not all_words & _LATE_FOR:
                _fixed(w, roman="let")
        elif p == plain("पिन"):
            if after in _set("चुभ चुभी चुभा चुभती लगा"):
                _fixed(w, latin="pin")
        elif p == plain("सेल"):
            cell = all_words & _CELL_ABOUT
            _fixed(w, latin="cell" if cell else "sale")
        elif p == plain("मेल"):
            harmony = after in _MEL_AFTER or (before == plain("का") and i > 1
                                              and words[i - 2].p in _set("सब दोनों")) or (
                after == plain("से") and after2 in _MEL_AFTER | _set("रहना रहो रहें"))
            male = plain("फीमेल") in all_words or plain("फ़ीमेल") in all_words
            _fixed(w, latin=None if harmony else "male" if male else "mail")
        elif p == plain("बिल"):
            _fixed(w, latin=None if all_words & _HOLE_ABOUT else "bill")
        elif p == plain("वेट"):  # "वेट करो", but "वेट कम करो"
            # "Sunday का वेट सभी को रहता है"
            rest = [x.p for x in words[i + 1:i + 6]]
            awaited = before == plain("का") and any(
                a == plain("को") and b in _AWAITED for a, b in zip(rest, rest[1:]))
            _fixed(w, latin="wait" if after in _WAIT_AFTER or awaited else "weight")
        elif p == plain("ट्रैकिंग"):  # "ट्रैकिंग आईडी"; otherwise people go trekking
            _fixed(w, latin="tracking" if after in _TRACKED or before in _TRACKED_BEFORE else "trekking")
        elif p == plain("ग्राम"):  # "200 ग्राम"; "ग्राम पंचायत" is a village's
            weighed = i and (words[i - 1].dev.isdigit() or words[i - 1].every or words[i - 1].p in _COUNT)
            _fixed(w, latin="gram" if weighed else None)
        elif p in (plain("एडवाइज़"), plain("एडवाइस")):
            _fixed(w, latin="advise" if after in _WAIT_AFTER else "advice")
        elif p == plain("पर"):  # "किलोमीटर पर सेकेंड", "अर्निंग्स पर शेयर"
            if (after in _PER_TIME and after2 not in _set("हैंड hand")) or (before in _PER_BEFORE and after in _PER_EACH):
                _fixed(w, latin="per")
        elif p == plain("अर्थ"):  # "अर्थ" is also "meaning"
            if after in _set("तक पर से") and all_words & _SPACE:
                _fixed(w, latin="earth")
        elif p == plain("डेट") and after in _DEBT_AFTER:
            _fixed(w, latin="debt")
        elif p == plain("फी"):  # "प्रोसेसिंग फी"; alone it may be "per"
            if before in _FEE_BEFORE:
                _fixed(w, latin="fee")
        elif p == plain("रीजन"):  # "इसका रीज़न", but "इस रीजन में"
            _fixed(w, latin="region" if after == plain("में") else "reason")
        elif p == plain("पार"):
            # "गाड़ी ... पास ही पार कर दी": a car is parked; a road is crossed
            parked = (before in _PARK_BEFORE and after in _WAIT_AFTER and all_words & _VEHICLE
                      and not all_words & _CROSSED)
            if parked:
                _fixed(w, latin="park")
        elif p == plain("बट"):  # "काम बट गया": was shared out
            _fixed(w, latin=None if after in _SHARED_AFTER or not after else "but")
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


_ENDINGS = (("ेज" + chr(0x93C), "s"), ("ेस", "s"), (chr(0x94D) + "स", "s"), (chr(0x94D) + "ज" + chr(0x93C), "s"),
            ("िंग", "ing"))


def _with_ending(spelled):
    """The list's word for `spelled`, or its plural or "-ing" form."""
    known = lexicon.loan(spelled)
    if known:
        return known
    for end, added in _ENDINGS:
        stem = spelled.removesuffix(end)
        word = stem != spelled and len(stem) > 3 and not sounds.is_hindi(stem) and lexicon.loan(stem)
        if word and word.islower():
            forms_of = (word + added, word.removesuffix("e") + added, word + word[-1] + added,
                        word + "es", word.removesuffix("y") + "ies")
            return next((f for f in (forms_of if added == "s" else forms_of[:3]) if f in sounds.vocabulary()), None)
    return None


def loans(words):
    for w in words:
        if not (w.done or w.locked):
            w.latin = lexicon.loan(w.dev)
            if w.latin is None and not lexicon.is_protected(w.dev) and not sounds.is_hindi(w.dev):
                w.latin = next((x for x in map(_with_ending, sounds.spellings(w.dev)) if x), None)
    _pay(words)


_PAID = _set("पर को से में बिल पैसे रुपये रुपए ईएमआई फीस किराया")
_PAID_LATIN = frozenset("bill bills emi emis fees fee rent amount money loan loans tax taxes salary premium online cash".split())


def _pay(words):
    """"बिल पे करना", "time पर पे करना" (pay), not "घर पे करना" (at home);
    and the credit score every bank asks for."""
    for i in range(len(words) - 1):
        a, b = words[i], words[i + 1]
        if a.locked or not phrase_at(words, i, 2):
            continue
        before = words[i - 1] if i and phrase_at(words, i - 1, 2) else None
        if a.dev == "पे" and not a.done and b.p in _KARNA and before and (
                before.p in _PAID or (before.latin or before.dev).lower() in _PAID_LATIN):
            a.latin = "pay"
        elif a.dev.lower() in ("civil", "सिविल", "सिबिल") and (b.latin or b.dev).lower() == "score":
            a.latin = "CIBIL"


def _sure(word, found):
    """Sounds English whoever says it: ॉ is only written for English, and a
    long word whose every vowel fits is no accident."""
    return chr(0x949) in word.dev or (found[3] > 2 and found[0] == 0)


# "टू" and "द" after these, and "इस" before them, are English.
_TO_AFTER = _set("subject equal equivalent going come coming trying supposed want have has need up according due back")
_IS_BEFORE = _set("equal equivalent")


def _is_english(word):
    if word.latin is not None:
        return word.latin.isascii()
    return word.dev.isascii() and word.dev.isalpha() or word.p in _NUMBER_EN


def by_sound(words):
    """Words the loan list doesn't have, found by how they sound. A short or
    loosely fitting one needs an English word beside it."""
    found, unknown = {}, set()
    for i, w in enumerate(words):
        # letter names ("आर सी सी") are spelling, not words
        if w.done or w.locked or lexicon.is_protected(w.dev) or w.p in sounds.hindi_words() or w.p in forms._LETTERS or w.dev in lexicon._UNSURE:
            continue
        match = sounds.matches(w.dev)
        if match and w.p in _STRONG:  # "वॉट" is "what", not "watt"
            match = (match[0], match[1], _STRONG[w.p], match[3])
        if match:
            found[i] = match
        elif not sounds.is_hindi(w.dev):
            # no Hindi word anyone knows: the English one it sounds like
            match = sounds.nearest(w.dev)
            if match:
                found[i] = match
                if match[0] <= match[3] - 4:
                    unknown.add(i)
    sure = unknown | {i for i, m in found.items() if _sure(words[i], m)}
    for i in sure:
        words[i].latin = found[i][2]
    # English spreads from word to word
    changed = True
    while changed:
        changed = False
        for i, match in found.items():
            if words[i].latin is None and any(
                    0 <= k < len(words) and _is_english(words[k]) and phrase_at(words, min(i, k), abs(i - k) + 1)
                    for k in (i - 2, i - 1, i + 1, i + 2)):
                words[i].latin = match[2]
                changed = True
    for i in range(1, len(words) - 1):
        w = words[i]
        if (w.p in _BETWEEN and not (w.done or w.locked) and phrase_at(words, i - 1, 3)
                and _is_english(words[i - 1]) and _is_english(words[i + 1])):
            w.latin = _BETWEEN[w.p]
    _numbers_in_english(words)
    for i in range(len(words) - 1):
        a, b = words[i], words[i + 1]
        if a.p == plain("इस") and b.latin in _IS_BEFORE and phrase_at(words, i, 2):
            a.latin = "is"
        if b.p == plain("टू") and not b.done and a.latin in _TO_AFTER and phrase_at(words, i, 2):
            b.latin = "to"


def _numbers_in_english(words):
    """"वन" left as a word beside English is "one" (not van, the forest)."""
    for i, w in enumerate(words):
        if w.done or w.locked or w.p not in _NUMBER_EN:
            continue
        after = words[i + 1] if i + 1 < len(words) else None
        sides = [i - 1, i + 1]
        if after and after.p in _ARTICLE:
            sides.append(i + 2)
        near = [k for k in sides if 0 <= k < len(words) and phrase_at(words, min(i, k), abs(i - k) + 1)
                and words[k].latin is not None and words[k].latin.isascii()]
        if not near:
            continue
        value = _NUMBER_EN[w.p]
        before = words[i - 1] if i and phrase_at(words, i - 1, 2) else None
        if value == "two" and before and before.p == plain("इन"):
            before.latin, value = "in", "to"
        elif value == "two" and before and before.latin in _TO_AFTER:
            value = "to"
        elif value == "two" and after and after.p in _ARTICLE:
            value, after.latin = "to", "the"
        elif value == "four" and after and after.latin in ("you", "me", "your", "the"):
            value = "for"
        w.latin = value
        if value == "one" and after and after.latin == "of" and i + 2 < len(words) and words[i + 2].p in _ARTICLE:
            words[i + 2].latin = "the"


_ARTICLE = _set("द दी")
# Hindi words too (मोर, a peacock): English only with English on both sides.
_BETWEEN = _table("इज़=is डू=do मोर=more बट=but")


def number_word(p):
    return p in SMALL
