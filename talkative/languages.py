"""
Dictation languages, all on this PC. Which voice model types which language
is in model_manager.MODELS ("languages"): English on Canary and Best;
Hindi on SraVaani and Maya (Best is another Parakeet
for English than for the rest, model_manager.pinned). Settings offers these two (user's decision,
2026-12-25). Italian, Portuguese and Dutch on Best were in 1.3.28, so they
keep working for someone who already uses one (offered()). A language whose model isn't the one in use
is never typed as English: the app says which model it needs (app.
_language_problem) and Settings offers it. A saved Spanish, French or
German (they went with online processing in 1.3.28) becomes English
(settings.load_into_config) and the user is told once. One language at a time, never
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
BETA = {"hindi"}  # marked "(beta)" in Settings (user's decision, 2026-12-27)
_CODE = {row[0]: row[2] for row in _LIST}
_PROMPT = {row[0]: row[3] for row in _LIST}
NAMES = {"hi": "Hindi", "pt": "Portuguese", "it": "Italian", "nl": "Dutch"}
# Saved values that are plain English now ("talkative" / "azure" are
# 2026-10-23 branch names). DROPPED: languages that went with online
# processing and are not offered.
ENGLISH_ALIASES = {"indian_english", "talkative", "azure"}
DROPPED = {"spanish": "Spanish", "french": "French", "german": "German"}
_OFFERED = ("us_english", "hindi")


def offered(current):
    """The ids to show in Settings: English and Hindi, and the language in
    use when an earlier version offered it."""
    return [i for i in IDS if i in _OFFERED or i == current]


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


def code_of(service):
    """The language code of language `service`."""
    return _CODE.get(service, "en")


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
