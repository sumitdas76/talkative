"""
Dictation languages, all on this PC. Which voice model types which language
is in model_manager.MODELS ("languages"): English on Canary and Best;
Spanish, French and German on Canary (measured, tools/light_models/
RESULTS.md); Italian, Portuguese and Dutch on Best (within about a point of
Cloud on 20 FLEURS clips each). A language whose model isn't the one in use
is never typed as English: the app says which model it needs (app.
_language_problem) and Settings offers it. Hindi (the user's own Sarvam
key) went with online processing; a saved "hindi" becomes English
(settings.load_into_config) and the user is told once. It comes back here as
a language of its own, with the Hindi models. One language at a time, never
auto-detect: the Hinglish test (CLAUDE.md, 2026-10-13) showed detection
labelling mixed speech English and dropping words. Parakeet detects the
language itself (the choice only decides the cleanup); Canary is told it.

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
    # SraVaani takes no prompt; the output style is config.HINDI_STYLE.
    ("hindi", "Hindi", "hi", None),
    ("spanish", "Spanish", "es",
     ("Bien, aquí va mi siguiente nota. Dicto frases completas, con comas "
      "donde hacen falta, y cada frase termina con un punto.")),
    ("french", "French", "fr",
     ("Bon, voici ma prochaine note. Je dicte des phrases complètes, avec des "
      "virgules quand il le faut, et chaque phrase se termine par un point.")),
    ("german", "German", "de",
     ("Also, hier ist meine nächste Notiz. Ich diktiere ganze Sätze, mit "
      "Kommas, wo sie nötig sind, und jeder Satz endet mit einem Punkt.")),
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
NAMES = {"hi": "Hindi", "es": "Spanish", "fr": "French", "de": "German", "pt": "Portuguese",
         "it": "Italian", "nl": "Dutch"}
# Saved values that are plain English now ("talkative" / "azure" are
# 2026-10-23 branch names). DROPPED: languages that went with online
# processing and have no model here; none any more. A saved choice of one
# that has a model again is kept; one an earlier version already turned
# into English stays English.
ENGLISH_ALIASES = {"indian_english", "talkative", "azure"}
DROPPED = {}


def local_ok(service, size=None):
    """Whether voice model `size` (default: the one chosen) types
    `service` on this PC."""
    from . import model_manager

    size = config.MODEL_SIZE if size is None else size
    return service in model_manager.languages_of(size)


def needed_tier(service, size=None):
    """The model tier to switch to for `service`, or None when voice model
    `size` (default: the one chosen) already types it."""
    from . import model_manager

    if local_ok(service, size):
        return None
    tiers = model_manager.tiers_for(service)
    return tiers[0] if tiers else None


def code(cloud=True, size=None):
    """The language code this dictation uses. Local is "en" unless the
    voice model types the chosen language (local_ok)."""
    if not cloud and not local_ok(config.SPEECH_SERVICE, size):
        return "en"
    return _CODE.get(config.SPEECH_SERVICE, "en")


def text_code(cloud=True, size=None):
    """The language of the typed text, which decides the cleanup."""
    return code(cloud, size)


def english(cloud=True):
    """Whether the typed text is English (text_code())."""
    return text_code(cloud) == "en"


def stt_prompt(cloud=True, size=None):
    """The bias sentence for this language, or None for English (the caller
    keeps config.PUNCTUATION_PROMPT)."""
    if code(cloud, size) == "en":
        return None
    return _PROMPT.get(config.SPEECH_SERVICE)


def valid(value):
    return value in IDS
