"""
User settings: JSON overrides for config defaults.

Stored at %LOCALAPPDATA%\\Talkative\\settings.json, outside the EXE, so
behavior can change without a rebuild -- the settings UI writes this file,
and editing it by hand works too. config.py remains the source of defaults;
this module overlays whatever valid keys the file contains at startup.
Missing file, malformed JSON, or unknown keys silently fall back to
defaults: settings must never be able to break dictation.

settings_dir() is the single source of truth for the app's data folder --
model_manager.py and history.py both reuse it rather than recomputing the
path themselves, so a future rename only needs to change it here.
"""

import json
import os
import threading
import time
from pathlib import Path

from pynput import keyboard

from . import config, languages

# json key -> config attribute. Only these keys are honored.
_KEYS = {
    "model_size": "MODEL_SIZE",
    "cleanup_mode": "CLEANUP_MODE",
    "filler_words": "FILLER_WORDS",
    "dictionary": "DICTIONARY",
    "self_correction_triggers": "SELF_CORRECTION_TRIGGERS",
    "enable_self_correction": "ENABLE_SELF_CORRECTION",
    "enable_spoken_symbols": "ENABLE_SPOKEN_SYMBOLS",
    "enable_repeat_collapse": "ENABLE_REPEAT_COLLAPSE",
    "enable_number_format": "ENABLE_NUMBER_FORMAT",
    "enable_bullets": "ENABLE_BULLETS",
    "enable_article_fix": "ENABLE_ARTICLE_FIX",
    # Was "enable_grammar_engine" (default on, never in the UI) until
    # 2026-11-11; a new key so every install starts with it off.
    "local_grammar": "ENABLE_GRAMMAR_ENGINE",
    "enable_history": "ENABLE_HISTORY",
    "grammar_model": "GRAMMAR_MODEL_DIR",
    "processing_mode": "PROCESSING_MODE",
    "cloud_endpoint_url": "CLOUD_ENDPOINT_URL",
    # "grammar_source" (on-device grammar in Cloud mode) was removed
    # 2026-10-23; a saved value is ignored.
    # Not exposed in the settings UI -- set by hand-editing settings.json
    # if it ever needs to differ from the shipped default. Still listed
    # here so load_into_config() picks it up.
    "cloud_shared_secret": "CLOUD_SHARED_SECRET",
    "onboarding_done": "ONBOARDING_DONE",
    "grammar_pending_download": "GRAMMAR_PENDING_DOWNLOAD",
    "grammar_change_told": "GRAMMAR_CHANGE_TOLD",
    "manifest_url": "MANIFEST_URL",
    "releases_api_url": "RELEASES_API_URL",
    "insert_mode": "INSERT_MODE",
    "append_space": "APPEND_SPACE",
    "press_enter_after": "PRESS_ENTER_AFTER",
    "start_with_windows": "START_WITH_WINDOWS",
    "hotkey_mode": "HOTKEY_MODE",
    "theme": "THEME",
    "color_scheme": "COLOR_SCHEME",
    "listen_style": "LISTEN_STYLE",
    "first_run_done": "FIRST_RUN_DONE",
    "debug_log": "DEBUG_LOG",
    "install_id": "INSTALL_ID",
    "feedback_last_check": "FEEDBACK_LAST_CHECK",
    "feedback_last_seen": "FEEDBACK_LAST_SEEN",
    "feedback_last_reply": "FEEDBACK_LAST_REPLY",
    "old_examples_removed": "OLD_EXAMPLES_REMOVED",
    # "context_local", "context_cloud" and "learn_fixes" (the Accuracy
    # checkboxes) were removed 2026-10-26 -- always on now; a saved value
    # is ignored, so a "context_cloud": false every save wrote is too.
    "send_diagnostics": "SEND_DIAGNOSTICS",
    # Anonymous usage count (usage_ping.py): the off switch and the
    # check-in's bookkeeping (no identifier).
    "usage_count": "USAGE_COUNT",
    "usage_last_day": "USAGE_LAST_DAY",
    "usage_last_week": "USAGE_LAST_WEEK",
    "usage_last_month": "USAGE_LAST_MONTH",
    "usage_new_install": "USAGE_NEW_INSTALL",
    "usage_dictations": "USAGE_DICTATIONS",
    "speech_service": "SPEECH_SERVICE",
    "hindi_style": "HINDI_STYLE",
    "previous_voice_model": "PREVIOUS_VOICE_MODEL",
    "fix_suggestions": "FIX_SUGGESTIONS",
    "fix_dismissed": "FIX_DISMISSED",
    # Not in the settings UI: 0.0 turns the mic pre-roll off.
    "preroll_seconds": "PREROLL_SECONDS",
    "fit_to_cursor": "FIT_TO_CURSOR",
    "slow_mic_notified": "SLOW_MIC_NOTIFIED",
    # The user's own Groq key, encrypted, and its switch (groq_direct.py).
    "groq_key_dpapi": "GROQ_KEY_DPAPI",
    "use_own_groq_key": "USE_OWN_GROQ_KEY",
}

# Keys handled outside the type-checked table.
# "play_sounds" and "output_device" (the start/stop beeps, removed
# 2026-10-04) and "dev_hotkey" (the code key, removed 2026-12-06) may
# still be in old files; they are ignored. So are "rewrite_hotkey" (the
# rewrite key and cleanup tap, removed 2026-12-06) and
# "speech_ui" (Settings > Speech's Easy / Expert switch, removed 2026-12-06)
# and "cloud_notice_done" (a Cloud notice, gone with Cloud).
_SPECIAL_KEYS = ("hotkey", "input_device")

# The user's own Sarvam key, removed 2026-12-06 and not brought back:
# deleted from the file at the next start (app._drop_online_leftovers).
OWN_KEY_FIELDS = ("sarvam_key_dpapi", "use_sarvam_key")


def settings_dir():
    return Path(os.environ.get("LOCALAPPDATA", ".")) / "Talkative"


def settings_path():
    return settings_dir() / "settings.json"


def migrate_data_folder():
    """One-time move of the pre-rename (2026-08-23) %LOCALAPPDATA%\\
    SumitSpeak folder to the new %LOCALAPPDATA%\\Talkative folder --
    settings, history, debug.log, updater state, and downloaded models all
    live under here, so this must run before anything else touches the
    data folder (first line of app startup, before load_into_config()). A
    plain directory rename, not a copy, so it's fast even with multi-GB
    models inside. No-op (and safe to call every launch) once migrated, or
    if there's nothing to migrate, or if the new folder already has
    something in it -- never overwrites."""
    old = Path(os.environ.get("LOCALAPPDATA", ".")) / "SumitSpeak"
    new = settings_dir()
    try:
        if old.exists() and not new.exists():
            old.rename(new)
    except Exception:
        pass


def _parse_one_key(name):
    """A key name like "ctrl_r" or "f9" (pynput Key attribute), or a single
    character. Returns None if unrecognized."""
    if not isinstance(name, str) or not name:
        return None
    key = getattr(keyboard.Key, name, None)
    if key == keyboard.Key.alt_gr:
        # One name for Right Alt (see app._same_key): the hook may report
        # it as either.
        return keyboard.Key.alt_r
    if key is not None:
        return key
    if len(name) == 1:
        return keyboard.KeyCode.from_char(name)
    return None


def _parse_hotkey(value):
    """A single key name (old settings.json format, kept for backward
    compatibility) or a list of 1-2 key names (chord). Returns a tuple of
    1-2 pynput Key/KeyCode objects, or None if unrecognized/empty."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not (1 <= len(value) <= 2):
        return None
    keys = tuple(_parse_one_key(name) for name in value)
    if any(k is None for k in keys):
        return None
    return keys


def load_into_config(path=None):
    """Overlay the settings file onto config module attributes. Returns the
    raw dict that was applied (empty if none)."""
    path = settings_path() if path is None else Path(path)
    try:
        # utf-8-sig: tolerate a BOM from Notepad or PowerShell hand-edits.
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}

    applied = {}
    for key, attr in _KEYS.items():
        if key not in data:
            continue
        value = data[key]
        default = getattr(config, attr)
        # Type-check against the default so a malformed value can't crash
        # the pipeline later (bool is checked exactly: bool is an int
        # subclass and 1/0 must not silently become flags).
        if isinstance(default, bool) != isinstance(value, bool):
            continue
        if not isinstance(value, type(default)):
            continue
        # Settings let users edit this field from 2026-09-19 to 09-20; a
        # blank saved there silently pinned the app to Local forever
        # (_cloud_active() needs an endpoint), with no way to fix it now
        # that the field is read-only. Keep the built-in address instead.
        if key == "cloud_endpoint_url" and not value.strip():
            continue
        # "translate", from an old trial, and anything else unknown: the
        # default (translation isn't offered).
        if key == "hindi_style" and value not in ("roman", "devanagari", "mixed"):
            continue
        # Indian English and old branch names are plain English now; a
        # language that went with online processing becomes English, and
        # app.run says so once (and saves it).
        if key == "speech_service" and isinstance(value, str):
            if value in languages.ENGLISH_ALIASES:
                value = "us_english"
            elif value in languages.DROPPED:
                config.LANGUAGE_DROPPED = languages.DROPPED[value]
                value = "us_english"
            if not languages.valid(value):
                continue
        setattr(config, attr, value)
        applied[key] = value

    # Before 1.4.0 the usage count was on by default and only saved with
    # Settings: an install set up then keeps it on. Setup now saves the
    # answer together with onboarding_done, so new installs never match.
    if "usage_count" not in data and data.get("onboarding_done") is True:
        config.USAGE_COUNT = True

    hotkey = _parse_hotkey(data.get("hotkey"))
    if hotkey is not None:
        config.HOTKEY = hotkey
        applied["hotkey"] = data["hotkey"]

    config.OWN_KEY_DROPPED = bool(data.get("sarvam_key_dpapi"))

    # input_device: None (default) or a sounddevice input index / name.
    if "input_device" in data and isinstance(data["input_device"], (type(None), int, str)):
        config.INPUT_DEVICE = data["input_device"]
        applied["input_device"] = data["input_device"]

    return applied


def remove_old_examples(path=None):
    """One-time removal of the example entries that shipped in the default
    dictionary until 1.3.11 ("AI" -> "artificial intelligence" and four
    more; config.OLD_EXAMPLE_ENTRIES). Saving Settings wrote them into
    settings.json, so updating never removed them (user report
    2026-10-11). Only pairs still exactly as shipped go; anything the user
    added or edited stays. Runs after load_into_config()."""
    if config.OLD_EXAMPLES_REMOVED:
        return
    kept = {spoken: typed for spoken, typed in config.DICTIONARY.items()
            if config.OLD_EXAMPLE_ENTRIES.get(spoken) != typed}
    config.OLD_EXAMPLES_REMOVED = True
    values = {"old_examples_removed": True}
    if kept != config.DICTIONARY:
        config.DICTIONARY = kept
        values["dictionary"] = kept
    target = settings_path() if path is None else Path(path)
    # A fresh install has no file yet and nothing to remove; don't create
    # one just for the marker.
    if target.exists():
        try:
            save(values, target)
        except Exception:
            pass


def forget(keys, path=None):
    """Delete `keys` from the settings file (any key, known or not). No
    file, nothing to delete: nothing is written."""
    path = settings_path() if path is None else Path(path)
    with _save_lock:
        try:
            current = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            return
        if not isinstance(current, dict) or not any(k in current for k in keys):
            return
        for k in keys:
            current.pop(k, None)
        _write_atomic(path, json.dumps(current, indent=2, ensure_ascii=False))


# One save at a time: each one reads, merges and rewrites the whole file,
# so two threads saving together could each drop the other's change.
_save_lock = threading.Lock()


def _write_atomic(path, text):
    """Replace `path` with `text` so a crash or power cut mid-save leaves
    either the old file or the new one, never a truncated one (which
    would silently reset hotkeys and the dictionary to defaults). Windows
    can briefly refuse the swap while antivirus or the search indexer has
    the file open, so retry a few times before giving up."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.1 * (attempt + 1))


def save(values, path=None):
    """Merge the given known keys into the settings file (creating it if
    needed). Unknown keys are ignored."""
    path = settings_path() if path is None else Path(path)
    with _save_lock:
        try:
            current = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(current, dict):
                current = {}
        except Exception:
            current = {}

        for key, value in values.items():
            if key in _KEYS or key in _SPECIAL_KEYS:
                current[key] = value

        path.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(path, json.dumps(current, indent=2, ensure_ascii=False))
    return current
