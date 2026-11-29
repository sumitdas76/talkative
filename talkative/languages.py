"""
Dictation languages on Cloud (Backlog cloud-languages, PROJECT_CHECKS
"Feature 2026-11-23" item 3). The Cloud choice in Settings is one list:
English with a US or Indian accent (as before), then other languages
Whisper transcribes well. One language at a time, never auto-detect: the
Hinglish test (CLAUDE.md, 2026-10-13) showed Whisper's detection labelling
mixed speech English and dropping words. Local is English, except that
the Best voice model (Parakeet v3, model_manager) also takes Italian,
Portuguese and Dutch (LOCAL_PARAKEET): on 20 FLEURS clips each it came
within about a point of Cloud there (it 5.5/3.7%, pt 6.6/5.5%, nl 7.0/6.0%),
but not for French, German or Spanish (9.6-11.8% against 3.4-5.8%; one
Spanish clip came back half in English), which stay Online only. Parakeet
detects the language itself; the choice only decides the cleanup.

The choice is stored in config.SPEECH_SERVICE (settings key
"speech_service"), which already held the accent. cloud/worker.js
LANGUAGES is the server's allow-list for the codes here.

For a language other than English the app skips every rule written for
English -- fillers, spoken corrections, repeat collapsing, number and
bullet formatting, a/an, spoken symbols, lowercasing a continuation (it
would lowercase German nouns) -- and keeps the personal dictionary. Grammar
runs with a line naming the language and only the guards that don't read
English words (grammar_engine.validate(language=...)).
"""

from . import config

# id (stored), label (Settings), Whisper language code, bias prompt.
# Each prompt is the English PUNCTUATION_PROMPT's idea in that language:
# plain sentences with commas and full stops, so Whisper punctuates.
_LIST = [
    ("us_english", "English (US accent)", "en", None),
    ("indian_english", "English (Indian accent)", "en", None),
    ("spanish", "Spanish", "es",
     "Bien, aquí va mi siguiente nota. Dicto frases completas, con comas "
     "donde hacen falta, y cada frase termina con un punto."),
    ("french", "French", "fr",
     "Bon, voici ma prochaine note. Je dicte des phrases complètes, avec des "
     "virgules quand il le faut, et chaque phrase se termine par un point."),
    ("german", "German", "de",
     "Also, hier ist meine nächste Notiz. Ich diktiere ganze Sätze, mit "
     "Kommas, wo sie nötig sind, und jeder Satz endet mit einem Punkt."),
    ("portuguese", "Portuguese", "pt",
     "Bom, aqui vai a minha próxima nota. Eu dito frases completas, com "
     "vírgulas onde é preciso, e cada frase termina com um ponto final."),
    ("italian", "Italian", "it",
     "Allora, ecco la mia prossima nota. Detto frasi complete, con le "
     "virgole dove servono, e ogni frase finisce con un punto."),
    ("dutch", "Dutch", "nl",
     "Oké, hier is mijn volgende notitie. Ik dicteer hele zinnen, met "
     "komma's waar dat nodig is, en elke zin eindigt met een punt."),
    # Only on the user's own Sarvam key (sarvam_direct.py); never sent to
    # Groq, which can't write mixed Hindi faithfully (CLAUDE.md, Hinglish
    # 2026-10-13). How it's written: config.HINDI_STYLE.
    ("hindi", "Hindi and Hinglish (your Sarvam key)", "hi", None),
]

IDS = [row[0] for row in _LIST]
LABELS = {row[0]: row[1] for row in _LIST}
_CODE = {row[0]: row[2] for row in _LIST}
_PROMPT = {row[0]: row[3] for row in _LIST}
NAMES = {"es": "Spanish", "fr": "French", "de": "German", "pt": "Portuguese",
         "it": "Italian", "nl": "Dutch"}
# Languages only the user's own Sarvam key can transcribe.
SARVAM_ONLY = {"hindi"}
# config.HINDI_STYLE values (Sarvam's modes): Hindi in English letters,
# Devanagari with English words in English letters, all Devanagari, or
# translated to English.
HINDI_STYLES = ("translit", "codemix", "transcribe", "translate")


# Languages Local can type besides English, with the Best voice model only.
LOCAL_PARAKEET = ("italian", "portuguese", "dutch")
LOCAL_ENGLISH = ("us_english", "indian_english")


def local_ok(service, size=None):
    """Whether Local can type `service` with voice model `size` (default:
    the one chosen)."""
    from . import model_manager

    size = config.MODEL_SIZE if size is None else size
    return service in LOCAL_ENGLISH or (
        service in LOCAL_PARAKEET and model_manager.engine(size) == "sherpa")


def code(cloud=True, dev=False):
    """The Whisper language code this dictation uses. The developer key
    (code is English) is always "en"; Local is "en" unless local_ok()."""
    if dev:
        return "en"
    if not cloud and not local_ok(config.SPEECH_SERVICE):
        return "en"
    return _CODE.get(config.SPEECH_SERVICE, "en")


def text_code(cloud=True, dev=False):
    """The language of the typed text, which decides the cleanup: the same
    as code() except Hindi translated to English, which is English text
    and gets the English pipeline."""
    if (code(cloud, dev) == "hi" and config.SPEECH_SERVICE == "hindi"
            and config.HINDI_STYLE == "translate"):
        return "en"
    return code(cloud, dev)


def english(cloud=True, dev=False):
    """Whether the typed text is English (text_code())."""
    return text_code(cloud, dev) == "en"


def sarvam_only(cloud=True, dev=False):
    """This dictation can only go to the user's own Sarvam key."""
    return cloud and not dev and config.SPEECH_SERVICE in SARVAM_ONLY


def stt_prompt(cloud=True, dev=False):
    """The bias sentence for this language, or None for English (the caller
    keeps config.PUNCTUATION_PROMPT)."""
    if english(cloud, dev):
        return None
    return _PROMPT.get(config.SPEECH_SERVICE)


# Languages typed without Cloud grammar: on 20 FLEURS clips each
# (tools/lang_eval, 2026-11-23) grammar made Portuguese worse (WER 5.5% ->
# 7.5%: it merged sentences and dropped words along with real accent
# fixes). The others were equal or better (es 3.4/3.4, fr 5.8/5.8,
# de 4.1/4.1, it 3.7/3.4, nl 6.0/5.7).
# Hindi: gpt-oss would "fix" Hinglish into English or Hindi grammar
# (PROJECT_CHECKS feature 2026-11-28: skip every English stage).
NO_GRAMMAR = {"pt", "hi"}


def grammar_on(language):
    return language not in NO_GRAMMAR


def valid(value):
    return value in IDS
