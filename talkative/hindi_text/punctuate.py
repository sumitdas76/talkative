"""
End marks and the few commas that are certain. The models write neither a
full stop nor a question mark. A question is one only when the words say so;
everything else gets a full stop.
"""

import itertools

from .roman import plain


def _set(text):
    return {plain(w) for w in text.split()}


_KYA = plain("क्या")
_OPENERS = _set("तो और अरे अच्छा पर लेकिन वैसे")
_ASKS = _set("कब कहाँ कैसे कैसा कैसी क्यों कौन कौनसा कितना कितने कितनी किसने किसको किसे किधर किसका किसकी किसके")
# With these the question word sits inside a statement or a reported question.
_REPORTED = _set("पता मालूम पूछ पूछा पूछो पूछना पूछूँ बताओ बताना बताइए बताया जानता जानती जानते समझ सोच सोचो "
                 "देखो देखना कि जो जब जहाँ जैसा भी कहीं")
_WONDERS = _set("शानदार ज़बरदस्त कमाल मस्त बढ़िया बात शॉट छक्का चौका कैच गोल नज़ारा")
_YOU = _set("तू तुम आप")
# How a direct question to "you" ends.
_VERB_END = _set("है हैं हो था थी थे रहे रहा रही")
_ADJECTIVES = _set("अच्छा अच्छी सुंदर प्यारा प्यारी बढ़िया बड़ा ख़ूबसूरत मज़ा")
_AFTER_KYA = _set("हुआ हुई है हैं था थी होगा होगी करोगे करोगी करेंगे करूँ करूं चाहिए")
_NA_AFTER = _set("है हो गा गी गे था थी थे हूँ")


def is_question(ps):
    """`ps`: the plain words of one sentence."""
    if not ps:
        return False
    first = ps[1] if ps[0] in _OPENERS and len(ps) > 1 else ps[0]
    if first == _KYA:
        rest = ps[ps.index(_KYA) + 1:]
        return bool(rest) and rest[0] not in _WONDERS and plain("कि") not in rest
    if ps[-1] == _KYA:
        return len(ps) > 1
    if ps[-1] == plain("ना") and len(ps) > 1:
        before = ps[-2]
        return before in _NA_AFTER or before.endswith((plain("गा"), plain("गी"), plain("गे")))
    if _asks_you(ps):
        return True
    # "क्या क्या दिक्कत है": what all
    if any(a == b == _KYA for a, b in itertools.pairwise(ps)) and not set(ps) & _REPORTED:
        return True
    # "कौन कौन आया" asks once
    asks = [i for i, p in enumerate(ps) if p in _ASKS and not (i and ps[i - 1] == p)]
    if len(asks) == 1 and not (set(ps) & _REPORTED):
        i = asks[0]
        after = ps[i + 1] if i + 1 < len(ps) else ""
        if ps[i].startswith(plain("कितन")) and after in _ADJECTIVES:
            return False
        # not "कब से कह रही हूँ"
        return not (after in (plain("से"), plain("का")) and ps[i] == plain("कब"))
    if _KYA in ps and not (set(ps) & (_REPORTED - {plain("भी")})):
        i = ps.index(_KYA)
        return i + 1 < len(ps) and ps[i + 1] in _AFTER_KYA and len(ps) - i <= 3
    return False


def _asks_you(ps):
    """"तू क्या कर रहा है", "आप क्या करते हैं": you, क्या, then the verb."""
    if ps[0] in _OPENERS:
        ps = ps[1:]
    if len(ps) < 3 or ps[0] not in _YOU or ps[1] != _KYA or set(ps) & _REPORTED:
        return False
    return ps[-1] in _VERB_END or ps[-1].endswith((plain("गा"), plain("गी"), plain("गे")))


def exclaims(ps):
    """"क्या बात है" may be praise or a question: it gets no mark."""
    return ps == [_KYA, plain("बात"), plain("है")]


# A dictation that stops here isn't over: "घर जाना है लेकिन".
_UNFINISHED = _set("कि लेकिन मगर परंतु और या क्योंकि अगर यदि ताकि ने के")


def unfinished(ps):
    return ps[-1] in _UNFINISHED


_OPENING = {(plain(a), plain(b)) for a, b in (("जी", "हाँ"), ("जी", "नहीं"), ("ए", "जी"))}
_GREETINGS = _set("मुबारक नमस्ते धन्यवाद शुक्रिया")
_TITLES = _set("भाई जी सर साहब")


_SAID_TWICE = _set("नहीं हाँ")
_SUBJECTS = _set("मैं हम तुम आप तू वो वह यह ये")
_SORRY = _set("सॉरी sorry")
_ADDRESS = _set("यार सर भाई मैम मैडम sir madam")
_HELLO = _set("मॉर्निंग आफ़्टरनून ईवनिंग morning afternoon evening")
_GOOD = _set("गुड good")
_TELLS = _set("दो करो लो रखो जाओ आओ देना करना रखना लेना दीजिए कीजिए")
_FORGIVE = _set("करना करो कीजिए कीजिएगा")


def _breaks(ps):
    """Places a comma surely goes after, in a sentence of plain words. Where
    it would decide the meaning ("रुको मत जाओ") there is none."""
    n = len(ps)
    if n > 3 and ps[0] == ps[1] and ps[0] in _SAID_TWICE and ps[2] != plain("करते"):
        yield 1
    if n > 3 and ps[0] == plain("अच्छा") and ps[1] == plain("तो") and ps[2] in _SUBJECTS:
        yield 0
    if n > 2 and ps[0] == plain("अरे") and ps[1] in _YOU:
        yield 0
    if n > 2 and ps[0] in _SORRY and ps[1] in _ADDRESS:
        yield 1
    if n > 3 and ps[0] in _GOOD and ps[1] in _HELLO and ps[2] in _ADDRESS:
        yield 2
    if n > 2 and (ps[0], ps[1]) in _NO_WORRY:
        yield 1
    if n > 4 and tuple(ps[:3]) in _BY_THE_WAY:
        yield 2
    if n > 3 and ps[0] == plain("ठीक") and ps[1] == plain("है") and ps[-1] in _TELLS \
            and ps[2] not in _NOT_AFTER_OK:
        yield 1
    for i in range(1, n - 2):
        if ps[i] == plain("नहीं"):
            if ps[i - 1] == ps[i + 2] == plain("को"):  # "शुक्रवार को नहीं, सोमवार को"
                yield i
            elif ps[i + 1] in _SORRY:  # "500 नहीं, sorry, 600"
                yield i
                yield i + 1
        if ps[i - 1] == plain("माफ़") and ps[i] in _FORGIVE and ps[i + 1] in _SUBJECTS:
            yield i


_NO_WORRY = {(plain("डोंट"), plain("वरी")), (plain("don't"), plain("worry")),
             (plain("नो"), plain("प्रॉब्लम")), ("no", "problem")}
_BY_THE_WAY = {(plain("बाय"), plain("द"), plain("वे")), ("by", "the", "way")}
_NOT_AFTER_OK = _set("या कि न ना तो पर लेकिन मगर")


def _sure_commas(words):
    start = 0
    for end in range(1, len(words) + 1):
        if end == len(words) or words[end - 1].post:
            part = words[start:end]
            for i in _breaks([w.p for w in part]):
                if not part[i].post:
                    part[i].post = ","
            start = end


def commas(words):
    _sure_commas(words)
    n = len(words)
    # "जी हाँ, ...", "जी नहीं, ...", "ए जी, ..."
    opening = (words[0].p, words[1].p) if n > 2 else None
    if opening in _OPENING and not words[1].post:
        words[1].post = ","
    for i in range(1, n - 2):
        # "ईद मुबारक, सलमान भाई"
        if (words[i].p in _GREETINGS and words[i + 2].p in _TITLES and i + 3 == n
                and words[i + 1].kind == "name" and not words[i].post):
            words[i].post = ","
    if n > 2 and words[-1].p == plain("नमस्ते") and words[-2].p == plain("जी") and not words[-2].post:
        words[-2].post = ","
