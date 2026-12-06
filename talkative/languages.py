"""
Dictation languages. Local-only since 2026-12-06 (PROJECT_CHECKS "Feature
2026-12-05"): English, plus Italian, Portuguese and Dutch with the Best
voice model (Parakeet v3, model_manager), which came within about a point
of Cloud on 20 FLEURS clips each (it 5.5/3.7%, pt 6.6/5.5%, nl 7.0/6.0%).
Spanish, French, German (Parakeet 9.6-11.8% against Cloud's 3.4-5.8%) and
Hindi (the user's own Sarvam key) went with online processing; a saved
choice of one of them becomes English (settings.load_into_config) and the
user is told once. One language at a time, never auto-detect: the
Hinglish test (CLAUDE.md, 2026-10-13) showed detection labelling mixed
speech English and dropping words. Parakeet detects the language itself;
the choice only decides the cleanup.

The choice is stored in config.SPEECH_SERVICE (settings key
"speech_service"). cloud/worker.js LANGUAGES is the server's allow-list,
still used while a former Cloud install's model downloads.

For a language other than English the app skips every rule written for
English -- fillers, spoken corrections, repeat collapsing, number and
bullet formatting, a/an, spoken symbols, lowercasing a continuation (it
would lowercase German nouns) -- and keeps the personal dictionary.
"""

from . import config

# id (stored), label (Settings), Whisper language code, bias prompt.
# Each prompt is the English PUNCTUATION_PROMPT's idea in that language:
# plain sentences with commas and full stops, so Whisper punctuates (only
# used on the Worker during the move to Local; Parakeet takes no prompt).
_LIST = [
    ("us_english", "English", "en", None),
    ("portuguese", "Portuguese", "pt",
     "Bom, aqui vai a minha próxima nota. Eu dito frases completas, com "
     "vírgulas onde é preciso, e cada frase termina com um ponto final."),
    ("italian", "Italian", "it",
     "Allora, ecco la mia prossima nota. Detto frasi complete, con le "
     "virgole dove servono, e ogni frase finisce con un punto."),
    ("dutch", "Dutch", "nl",
     "Oké, hier is mijn volgende notitie. Ik dicteer hele zinnen, met "
     "komma's waar dat nodig is, en elke zin eindigt met een punt."),
]

IDS = [row[0] for row in _LIST]
LABELS = {row[0]: row[1] for row in _LIST}
_CODE = {row[0]: row[2] for row in _LIST}
_PROMPT = {row[0]: row[3] for row in _LIST}
NAMES = {"pt": "Portuguese", "it": "Italian", "nl": "Dutch"}
# Choices that went with online processing (2026-12-06): saved values
# become English. "talkative" / "azure" are 2026-10-23 branch names.
ENGLISH_ALIASES = {"indian_english", "talkative", "azure"}
DROPPED = {"spanish": "Spanish", "french": "French", "german": "German",
           "hindi": "Hindi"}
# Transitional, for settings_speech.py until its rewrite (step 3).
SARVAM_ONLY = set()
HINDI_STYLES = ("translit", "codemix", "transcribe", "translate")

# Languages Local can type besides English, with the Best voice model only.
LOCAL_PARAKEET = ("italian", "portuguese", "dutch")
LOCAL_ENGLISH = ("us_english",)


def local_ok(service, size=None):
    """Whether Local can type `service` with voice model `size` (default:
    the one chosen)."""
    from . import model_manager

    size = config.MODEL_SIZE if size is None else size
    return service in LOCAL_ENGLISH or (
        service in LOCAL_PARAKEET and model_manager.engine(size) == "sherpa")


def code(cloud=True):
    """The Whisper language code this dictation uses. Local is "en"
    unless local_ok()."""
    if not cloud and not local_ok(config.SPEECH_SERVICE):
        return "en"
    return _CODE.get(config.SPEECH_SERVICE, "en")


def text_code(cloud=True):
    """The language of the typed text, which decides the cleanup."""
    return code(cloud)


def english(cloud=True):
    """Whether the typed text is English (text_code())."""
    return text_code(cloud) == "en"


def stt_prompt(cloud=True):
    """The bias sentence for this language, or None for English (the caller
    keeps config.PUNCTUATION_PROMPT)."""
    if english(cloud):
        return None
    return _PROMPT.get(config.SPEECH_SERVICE)


def valid(value):
    return value in IDS
