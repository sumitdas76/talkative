"""
One Devanagari word written in English letters, the way people type Hindi in
chat: a list of words with their usual spelling, then letter rules with the
silent "a" left out.
"""
# ruff: noqa: SIM905  (word lists read better as one string)

import re
import unicodedata

NUKTA = chr(0x93C)
VIRAMA = chr(0x94D)


def plain(word):
    """`word` decomposed, without nukta or joiners and with candrabindu as
    anusvara (the models mix them), for lookups."""
    s = unicodedata.normalize("NFD", word)
    return s.replace(chr(0x901), chr(0x902)).replace(NUKTA, "").replace(chr(0x200C), "").replace(chr(0x200D), "")


def _pairs(table):
    return {plain(k): v for k, v in (item.split("=") for item in table.split())}


COMMON = _pairs("""
है=hai हैं=hain हूँ=hoon हूं=hoon हुं=hoon था=tha थी=thi थे=the थीं=thin हो=ho हुआ=hua हुई=hui हुए=hue हुये=hue
में=mein मैं=main मैंने=maine मेरा=mera मेरी=meri मेरे=mere मुझे=mujhe मुझको=mujhko हम=hum हमें=humein हमने=humne
हमारा=hamara हमारी=hamari हमारे=hamare तुम=tum तुमको=tumko तू=tu आप=aap आपने=aapne आपको=aapko
वो=woh वह=woh ये=yeh यह=yeh यही=yahi वही=wahi इस=is उस=us इसमें=ismein उसको=usko उसका=uska उसके=uske उसकी=uski उसे=use
का=ka की=ki के=ke को=ko कि=ki से=se ने=ne पर=par पे=pe तक=tak और=aur या=ya तो=toh भी=bhi ही=hi न=na ना=na
नहीं=nahi मत=mat क्या=kya क्यों=kyun क्योंकि=kyunki कैसे=kaise कौन=kaun किसने=kisne कहाँ=kahan वहाँ=wahan यहाँ=yahan
जहाँ=jahan कब=kab जब=jab अब=ab अभी=abhi फिर=phir बाद=baad पहले=pehle साथ=saath लिए=liye इसलिए=isliye अगर=agar
जो=jo कुछ=kuch कोई=koi
एक=ek दो=do तीन=teen चार=chaar पाँच=paanch पांच=paanch छः=chhah छह=chhah छे=chhah सात=saat आठ=aath नौ=nau दस=das
सौ=sau हज़ार=hazaar लाख=lakh करोड़=crore शून्य=shunya ढाई=dhai डेढ़=dedh सवा=sawa साढ़े=saadhe पौने=paune
कर=kar करो=karo करना=karna दे=de ले=le जा=ja आ=aa आऊँ=aaun
कल=kal आज=aaj घर=ghar काम=kaam बहुत=bahut अच्छा=accha अच्छी=acchi थोड़ा=thoda देर=der खाना=khana खाने=khane
हाँ=haan बस=bas चीज़=cheez रुपये=rupaye रुपया=rupaya रुपए=rupaye रूपये=rupaye रूपए=rupaye रूपया=rupaya रुपैए=rupaye रुपैये=rupaye रुपिए=rupaye रुपिये=rupaye रुपियाँ=rupaye रुपैया=rupaya रुपईया=rupaya
भाई=bhai आई=aayi आईं=aayin चाय=chai दोनों=dono अरे=arre माँ=maa गाँव=gaon पाँव=paon
पापा=papa मामा=mama दादा=dada चाचा=chacha दादी=dadi दीदी=didi
खाली=khali चालू=chalu साड़ी=saree अलमारी=almari दरवाज़ा=darwaza दरवाज़े=darwaze शायद=shayad वापस=wapas
ज़्यादा=zyada ज्यादा=zyada बाहर=bahar बहन=behen शहर=sheher सूरज=suraj वन=van वाय=vai कौवे=kauve
तबीयत=tabiyat कृपया=kripya इच्छा=ichchha दीजिए=dijiye कीजिए=kijiye लीजिए=lijiye दीजिये=dijiye कीजिये=kijiye
शुभकामनाएँ=shubhkamnayein बाएँ=baayen दाएँ=daayen पकौड़े=pakode गुब्बारे=gubbare साहब=sahab
आख़िरी=aakhri धन्यवाद=dhanyavaad
सोमवार=somwar मंगलवार=mangalwar बुधवार=budhwar गुरुवार=guruwar शुक्रवार=shukrawar शनिवार=shaniwar
रविवार=raviwar इतवार=itwar
वाला=wala वाले=wale वाली=wali वालों=walon चाहिए=chahiye चाहिये=chahiye तारीख़=tareekh तारीख=tareekh
आराम=aaram आवाज़=awaaz आवाज=awaaz ख़राब=kharab बुखार=bukhar बुख़ार=bukhar ग्यारह=gyarah वक़्त=waqt
पूछ=pooch पूछा=poocha पूछो=poocho पूछना=poochna पूछते=poochte पूछती=poochti पी=pee दम=dum कौए=kauve
वाना=vana इंतज़ार=intezaar इंतजार=intezaar मतलबी=matlabi मम्मी=mummy लहर=lehar जानवर=jaanwar
बाज़ार=bazaar बाजार=bazaar साँप=saanp घाट=ghat घाटी=ghati आशा=asha आकाश=aakash पायल=payal राजा=raja
चावल=chawal आसमान=aasman नुकसान=nuksan उन्होंने=unhone इन्होंने=inhone जिन्होंने=jinhone छाता=chhata
ढूँढ=dhoondh ढूँढा=dhoondha चाहता=chahta चाहती=chahti चाहते=chahte
तरफ=taraf भारतीय=bharatiya वर्ष=varsh वर्ग=varg वाहन=vahan वाहनों=vahanon
वाह=wah वे=ve व=va यूँ=yun क्यूँ=kyun नमस्ते=namaste ख़त्म=khatam हफ़्ते=hafte महीने=mahine मुँह=munh
ज़रूरी=zaroori ज़रूर=zaroor ज़रूरत=zaroorat ज़रा=zara रोज़=roz रोज़ाना=rozana सब्ज़ी=sabzi सब्ज़ियाँ=sabziyan
मर्ज़ी=marzi चीज़ें=cheezein चीज़ों=cheezon नज़र=nazar काफ़ी=kaafi ख़बर=khabar साफ़=saaf माफ़=maaf माफ़ी=maafi
ताज़ा=taaza ताज़ी=taazi ताज़े=taaze ज़िंदगी=zindagi ज़मीन=zameen आज़ादी=azaadi ग़लत=galat ग़लती=galti
फ़र्क=fark फ़ायदा=fayda फ़ायदे=fayde सिर्फ़=sirf बर्फ़=barf दफ़्तर=daftar फ़ैसला=faisla फ़ुर्सत=fursat
नफ़रत=nafrat तारीफ़=tareef मुफ़्त=muft हफ़्ता=hafta इज़्ज़त=izzat ज़िम्मेदारी=zimmedari ज़बरदस्त=zabardast
ज़िद=zid ज़ोर=zor ज़हर=zahar ज़माना=zamana बुज़ुर्ग=buzurg गुज़ारा=guzaara मेज़=mez तेज़=tez जहाज़=jahaaz
मंज़िल=manzil नज़दीक=nazdeek अंदाज़=andaaz मज़ेदार=mazedaar दर्ज़ी=darzi मज़ा=maza ज़रिए=zariye
फ़ुरसत=fursat पूँछ=poonch दूँ=doon एवं=evam राज्य=rajya राज्यों=rajyon राष्ट्र=rashtra राष्ट्रीय=rashtriya कार्य=karya प्याज=pyaaz प्याज़=pyaaz तनख्वाह=tankhwah तनख़्वाह=tankhwah
""")

_CONS = dict(zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहळ",
                 "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l v sh sh s h l".split()))
_WITH_NUKTA = {"क": "k", "ख": "kh", "ग": "g", "ज": "z", "ड": "d", "ढ": "dh", "फ": "f"}
_VOWELS = {"अ": "a", "आ": "aa", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ऋ": "ri", "ए": "e", "ऐ": "ai",
           "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e"}
_MATRAS = {"ा": "aa", "ि": "i", "ी": "I", "ु": "u", "ू": "U", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o",
           "ौ": "au", "ॉ": "o", "ॅ": "e"}
_NASALS = (chr(0x902), chr(0x901))
_VISARGA = chr(0x903)
_GY = chr(0xE000)  # stands for the conjunct j + nya, said "gy"
DIGITS = str.maketrans("".join(chr(0x966 + i) for i in range(10)), "0123456789")


def _units(word):
    """[consonant, vowel, tail, independent] per syllable; vowel None is the
    inherent a, "" is none."""
    s = unicodedata.normalize("NFD", word).replace("ज" + VIRAMA + "ञ", _GY)
    units, i = [], 0
    while i < len(s):
        ch = s[i]
        if ch in _CONS or ch == _GY:
            cons = "gy" if ch == _GY else _CONS[ch]
            if i + 1 < len(s) and s[i + 1] == NUKTA:
                cons = _WITH_NUKTA.get(ch, cons)
                i += 1
            nxt = s[i + 1] if i + 1 < len(s) else ""
            if nxt == VIRAMA:
                units.append([cons, "", "", False])
                i += 1
            elif nxt in _MATRAS:
                units.append([cons, _MATRAS[nxt], "", False])
                i += 1
            else:
                units.append([cons, None, "", False])
        elif ch in _VOWELS:
            units.append(["", _VOWELS[ch], "", True])
        elif ch in _NASALS and units:
            units[-1][2] += "n" if ch == _NASALS[0] else "N"
        elif ch == _VISARGA and units:
            units[-1][2] += "h"
        i += 1
    return units


def _said_a(before, last):
    """"rajya", "vishwa", "kshetra", "rashtriya": here the last a is said."""
    if last[0] == "y" and before[1] == "I":
        return True
    return before[1] == "" and (last[0] in ("y", "v") or (last[0] == "r" and before[0] in ("t", "d")))


def _drop_silent_a(units):
    n = len(units)
    if n > 1 and units[-1][1] is None and not units[-1][2] and not _said_a(units[-2], units[-1]):
        units[-1][1] = ""
    # "matlab", "jaanwar", "bartan": of two middle a's the first is silent.
    if (n == 4 and units[3][1] == "" and units[0][1] != "" and units[1][1] is None and not units[1][2]
            and units[2][1] is None and not units[2][2]):
        units[1][1] = ""
        return
    for k in range(n - 2, 0, -1):  # ... and between vowel-C and C-vowel
        prev, cur, nxt = units[k - 1], units[k], units[k + 1]
        if (cur[1] is None and not cur[2] and prev[1] != "" and nxt[1] not in ("", None) and nxt[0]):
            cur[1] = ""


def word(w):
    """One Devanagari word in English letters."""
    known = COMMON.get(plain(w))
    if known:
        return known
    units = _units(w)
    if not units:
        return w
    _drop_silent_a(units)
    n = len(units)
    # "rehte", "pehli", "keh": a first-syllable a before a bare h is said e.
    if n > 1 and units[1][0] == "h" and units[1][1] == "" and units[0][0] and units[0][1] is None:
        units[0][1] = "e"
    for k in range(1, n):
        prev, cur = units[k - 1], units[k]
        before = "a" if prev[1] is None else prev[1]
        long_a = before == "aa" and prev[0] != "" and not prev[2]
        if cur[3]:  # an independent vowel after another vowel
            if cur[1] == "e" and before in ("a", "aa", "i", "I", "o"):
                cur[0] = "y"                       # gaye, jayega, chahiye
                if long_a:
                    prev[1] = "a"
            elif cur[1] == "i" and prev[1] is None and not prev[2]:
                cur[0] = "y"                       # gayi, nayi
            elif cur[1] in ("u", "U", "o", "i") and long_a:
                prev[1] = "a"                      # jaungi, jao, dawai
        elif cur[0] == "y" and cur[1] in ("aa", "I", "e") and long_a:
            prev[1] = "a"                          # khaya, kiraya, payal
    # Inside a word a long vowel with more syllables after it is typed short:
    # batana, tumhara, kharida (but bazaar, kitaab, gareeb).
    plural = n > 1 and units[-1][1] == "o" and bool(units[-1][2])     # hazaaron, chaaron
    for k in range(1, n - 1):
        if not plural and units[k][1] in ("aa", "I") and not units[k][2] and any(u[1] != "" for u in units[k + 1:]):
            units[k][1] = "a" if units[k][1] == "aa" else "i"
    out = ""
    for k, (cons, vowel, tail, independent) in enumerate(units):
        last = k == n - 1
        vowel = "a" if vowel is None else vowel
        if vowel == "aa" and last and cons:
            vowel = "a"                            # karna, mera, kursiyan
        elif vowel == "I":
            vowel = "i" if last else "ee"                # theek, but thi, yahin
        elif vowel == "U" and tail and k == n - 2 and units[-1][0] == "g":
            vowel = "u"                            # karungi, jaunga
        elif vowel == "U":
            vowel = "u" if (last and not tail) or "N" in tail else "oo"   # doodh, dunga
        elif vowel == "e" and last and tail and not independent:
            vowel = "ei"                           # karein, bhejein
        if cons == "v" and vowel and vowel[0] not in "ier":
            cons = "w"                             # wala, but vijay
        out += cons + vowel + tail
    out = out.replace("chchh", "chch").replace("N", "n").replace("nb", "mb").replace("np", "mp")
    return out


_DEVANAGARI_RUN = re.compile("[" + chr(0x900) + "-" + chr(0x963) + chr(0x970) + "-" + chr(0x97F) + "]+")


def text(value):
    """Every Devanagari word in `value` in English letters."""
    return _DEVANAGARI_RUN.sub(lambda m: word(m.group()), value).translate(DIGITS)
