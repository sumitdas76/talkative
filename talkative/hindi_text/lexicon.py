"""
Word lists: the Hindi-to-English loanwords (data/hindi/loanwords.json, see
the licence file beside it) and Talkative's own list of names, places,
brands, festivals, months and days (data/hindi/names.txt). Both load on first
use.
"""
# ruff: noqa: SIM905  (word lists read better as one string)

import functools
import json
import re
import unicodedata
from pathlib import Path

from .roman import COMMON, NUKTA, plain

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "hindi"

# Spellings of one word that differ only by habit get one key.
_FOLD = str.maketrans({"ई": "इ", "ी": "ि", "ऊ": "उ", "ू": "ु", "ऐ": "ए", "ै": "े", "ऍ": "ए", "ॅ": "े",
                       chr(0x901): chr(0x902)})


def loan_key(word):
    s = unicodedata.normalize("NFD", word)
    # the dot matters under D: "ped" (tree) is not "paid"; elsewhere it is optional
    s = re.sub("(?<![डढ])" + NUKTA, "", s).replace(chr(0x200D), "").replace(chr(0x200C), "")
    if len(s) < 6:
        return s.replace(chr(0x901), chr(0x902))  # short words: vowel length tells words apart
    s = re.sub("[नमणङञ]" + chr(0x94D) + "(?=[क-भ])", chr(0x902), s)
    return s.translate(_FOLD)


# Everyday Hindi words (or words with two readings) the loan list must never
# turn into English. Words with their own spelling in roman.COMMON are
# protected too.
_PROTECTED = {plain(w) for w in """
स्टाइन बालम कर्नूल कोलम कोल्लम मूसली लावारस सेलिक किसन गर्ने रक कुबर समल कंडे कारभार करकट असंशन कैलकट प्रेमर प्रे मन कम हार दम आम मेला हम सी टू बी मे बाय हाय लहर सोना कमल पायल आशा वन सन डोर बिल मेल बस सर
लोगो लोगों रोज़ रोज बात बाते पल सब कब तब जब लग रंग ताला चाल हाल गया गए गई पेड़ घाट घाटी
भर भरी भरा मना मान माना मारा मार पास पार आर जान जाना रही रहा रहे बार बारी लाल काल साल
तार तन धन वन बन बना बनी बने सकता सकती सके कई कहा कही कहे सही साफ़ शक हक़ मज़ा सजा सज़ा
लाकर सोकर रो शाप डायन डंक समेट लोगन कबाब कनॉट स्वामी अम्बर अंबर इकबाल इक़बाल काबुल कामिल कैलास
जरनैल इसलाम अमेरीका काश्मीर बर्मा डाट फारस पीपल दिल डर दर जल जला पान पानी खान खा पी जी ली दी की
""".split()}


# Everyday words the loan list misses or gets wrong. Kept here, not in the
# JSON file, which is under its own licence.
_OWN = {loan_key(k): v for k, v in (item.split("=") for item in """
गेट=gate लास्ट=last कैब=cab बुक=book हैंग=hang टिफ़िन=tiffin एग्ज़ाम=exam एग्जाम=exam फ़ीस=fees फीस=fees
टायर=tyre हैप्पी=happy रिज़ल्ट=result रिजल्ट=result रिफ़ंड=refund रिफंड=refund पार्किंग=parking
बुकिंग=booking फ़्लाइट=flight लीव=leave फार्म=farm क्रिएटर=creator ट्वेंटी=twenty थर्टी=thirty अपॉर्चुनिटी=opportunity ऑर्गेनिक=organic
टेलीविज़न=television वेटेड=weighted वेइटेड=weighted प्रोपोज़ल=proposal प्रोपोजल=proposal रीशेड्यूल=reschedule रिशेड्यूल=reschedule
रिस्केड्यूल=reschedule रिस्केट्यूल=reschedule ट्यूस्डे=Tuesday वेडनस्डे=Wednesday वेडनेस्डे=Wednesday वेन्सडे=Wednesday वेंसडे=Wednesday सैटर्डे=Saturday गोल्स=goals
इंश्योरेंस=insurance इन्श्योरेंस=insurance इंडिया=India सिक्योरिटी=security कोविड=Covid फाइनेंशियल=financial फ़ाइनेंशियल=financial
एडुकेशन=education मैंडेटरी=mandatory मैन्डेट्री=mandatory अप्रोक्सिमेटली=approximately एक्ज़ैक्टली=exactly एग्ज़ैक्टली=exactly
परमानेंट=permanent एग्जाम्पल=example एग्ज़ाम्पल=example रिकमेंड=recommend सजेशन=suggestion टॉपअप=top-up गारंटी=guarantee
डिसेबिलिटी=disability एक्सटिंग्विशर=extinguisher लक्कीली=luckily लकीली=luckily कोविन=CoWIN डे=day
""".split())}


# Loan-list entries that are wrong too often: a Hindi word, a single letter,
# or a sound with two English spellings (cent, saint; higher, hire).
_UNSURE = "जीनस टप सेंट हायर रोस्टर्स स्टिक्स एज ऐज़ इन आई यू ए एन सी डी जी ओ पी बी एम एल आर के वी दे मे वे ही टू".split()


@functools.cache
def _loans():
    table = json.loads((DATA_DIR / "loanwords.json").read_text(encoding="utf-8"))
    table.update(_OWN)
    for word in _UNSURE:
        table.pop(loan_key(word), None)
    return table


@functools.cache
def names():
    """{plain Devanagari phrase (tuple of words): (section, Latin form)}"""
    out, section = {}, None
    for line in (DATA_DIR / "names.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            section = line.strip("[]")
            continue
        for item in line.split(";"):
            if "=" in item:
                spoken, latin = item.split("=", 1)
                out[tuple(plain(w) for w in spoken.split())] = (section, latin.strip())
    return out


def is_protected(word):
    p = plain(word)
    return p in COMMON or p in _PROTECTED


def loan(word):
    """The English word `word` stands for, or None."""
    if is_protected(word):
        return None
    return _loans().get(loan_key(word))
