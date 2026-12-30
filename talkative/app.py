import datetime
import logging
import queue
import threading
import time
from types import SimpleNamespace

import numpy as np
from pynput import keyboard

from . import audio_devices, cloud_client, config, continuation, diagnostics, error_toast, feedback, file_transcript, file_window, fix_learning, grammar_engine, groq_direct, hindi_text, history, mic_warmup, model_manager, onboarding, paste_target, pill, screen_context, settings, temp_cleanup, try_it_now, updater, usage_bar, usage_ping
from .audio_recorder import AudioRecorder
from .autostart import BLOCKED_BY_POLICY, BLOCKED_BY_USER, BLOCKED_MESSAGE, sync_autostart
from .cleanup import (collapse_repeats, finish_sentence, fix_written_forms,
                      remove_fillers)
from .articles import fix_articles
from .bullets import BULLET, format_bullets
from .numbers import format_numbers, restore_spoken_point
from .dictionary import apply_dictionary, vocabulary_prompt
from . import focus_check, hardware, hotwords
from .hindi_text import number_check
from .focus_check import is_focus_editable
from .keynames import friendly as friendly_key
from .self_correction import apply_self_corrections
from . import languages
from .spoken_symbols import apply_spoken_symbols
from .text_inserter import copy_only, held_modifiers, insert_text
from .transcriber import make as make_transcriber
from .tray import TrayApp, show_error_popup


# Placeholder assigned to self.transcriber in cloud mode so the existing
# "self.transcriber is None" readiness gate in _on_press still works, even
# though nothing ever calls .transcribe() on it -- _process_audio_inner
# branches on _cloud_active() before it would.
_CLOUD_TRANSCRIBER = object()

# A former Cloud install whose model download failed tries again after this.
MOVE_RETRY_SECONDS = 600


def _short_error(exc):
    """The setup window's reason for a failed download, in plain words:
    the common causes by name, anything else as the first line of the
    exception, at most 120 characters."""
    import errno

    text = (str(exc).strip().splitlines() or [""])[0].strip()
    low = text.lower()
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC or "no space left" in low:
        return "the disk is full"
    names = {type(e).__name__ for e in (exc, exc.__cause__, exc.__context__) if e}
    if (names & {"ConnectionError", "ConnectTimeout", "ReadTimeout", "Timeout",
                 "MaxRetryError", "NameResolutionError", "LocalEntryNotFoundError",
                 "ConnectionResetError", "TimeoutError"}
            or any(w in low for w in ("max retries", "connection", "timed out",
                                      "getaddrinfo", "network", "offline"))):
        return "Talkative couldn't reach the download server. Check the internet connection"
    if not text:
        return type(exc).__name__
    return text if len(text) <= 120 else text[:117] + "..."


# A hotkey chord containing a Windows or Alt key: Windows treats that key
# as "pressed alone" if nothing else was typed between its down and up,
# and on release opens the Start menu (Win) or puts the focused window in
# menu mode (Alt -- which then swallows the Ctrl+V paste). Tapping an
# unassigned virtual key while the chord is down marks it as used, the
# same trick AutoHotkey uses (its default mask key is also vk E8). Wispr
# Flow doesn't open Start on the same chords; Talkative did (user report
# 2026-10-03).
_MASK_KEY = keyboard.KeyCode.from_vk(0xE8)
_MASKED_KEYS = {
    keyboard.Key.cmd, keyboard.Key.cmd_l, keyboard.Key.cmd_r,
    keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr,
}
_mask_controller = keyboard.Controller()


def _same_key(key):
    """Right Alt reaches the hook as Key.alt_gr (pynput names vk 165 that
    on Windows), but saved hotkeys say Key.alt_r, and the two don't compare
    equal (found 2026-11-23). One name for both; settings._parse_one_key
    does the same."""
    return keyboard.Key.alt_r if key == keyboard.Key.alt_gr else key


def _hotkey_key(key):
    """`key` is part of the hotkey."""
    return key in config.HOTKEY


def _chord_held(held):
    """The hotkey chord is fully inside the set `held`."""
    return set(config.HOTKEY) <= held


# What the keyboard hook saw when the key event being handled happened
# (TalkativeApp._start_listener); unset on every other thread.
_event = threading.local()


def _down_at_event(key):
    """Whether hotkey key `key` was held when the event being handled
    arrived; asked of Windows now when there is no such note."""
    down = getattr(_event, "down", None)
    if down is not None and key in config.HOTKEY:
        return key in down
    return _physically_down(key)


def _physically_down(key):
    """Whether Windows says `key` is held right now. Key releases that
    happen on the lock screen, the Ctrl+Alt+Del screen or while the PC
    sleeps never reach the keyboard hook, so the app can believe a key is
    still held long after it was let go. Unknown keys count as down (the
    old behavior)."""
    import ctypes

    vk = getattr(getattr(key, "value", key), "vk", None)
    if vk is None:
        return True
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
    except Exception:
        return True


def _debug_log(**stages):
    if not config.DEBUG_LOG:
        return
    try:
        folder = settings.settings_dir()
        folder.mkdir(exist_ok=True)
        with open(folder / "debug.log", "a", encoding="utf-8") as f:
            f.write(datetime.datetime.now().isoformat(timespec="seconds") + "\n")
            for name, value in stages.items():
                f.write(f"  {name}: {value!r}\n")
    except Exception:
        pass


def _ready_note(recorder, cold):
    """debug.log: when a cold microphone first sent sound (the mic-ready
    cue lit up then)."""
    if not cold:
        return ""
    ready = getattr(recorder, "ready_after", None)
    return ", mic sound after " + ("?" if ready is None else f"{ready * 1000:.0f} ms")


def _audio_summary(audio, sample_rate, reason):
    """One debug.log line about the recording itself: length, speech level
    (90th-percentile 30 ms RMS) and what stopped it. Added 2026-10-20 for
    dictations typed only partly -- the text alone couldn't tell a short
    recording from audio lost later."""
    try:
        frame = int(sample_rate * 0.03)
        n = audio.size // frame
        level = 0.0
        if n:
            rms = np.sqrt(np.mean(audio[:n * frame].reshape(n, frame) ** 2, axis=1))
            level = float(np.percentile(rms, 90))
        return f"{audio.size / sample_rate:.1f}s, level {level:.3f}, stopped by {reason}"
    except Exception:
        return f"stopped by {reason}"


def _debug_save_audio(audio):
    """With the debug log on, keep this dictation's audio (newest
    DEBUG_AUDIO_KEEP only) and return the file name for debug.log."""
    if not config.DEBUG_LOG or not config.DEBUG_AUDIO_KEEP or not getattr(audio, "size", 0):
        return ""
    try:
        folder = settings.settings_dir() / "debug_audio"
        folder.mkdir(parents=True, exist_ok=True)
        name = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".wav"
        (folder / name).write_bytes(cloud_client._wav_bytes(audio, config.SAMPLE_RATE))
        for old in sorted(folder.glob("*.wav"))[:-config.DEBUG_AUDIO_KEEP]:
            old.unlink(missing_ok=True)
        return name
    except Exception:
        logging.getLogger(__name__).exception("could not save debug audio")
        return ""


class _FileModel:
    """The voice model as a file sees it (file_window): the dictation model
    where it types the file's language, else one of its own for as long as
    the file takes. Each piece waits while dictation, a model switch or an
    update is busy, and asks again which model to use, so a model changed or
    removed meanwhile is never held on to. Never Cloud or Groq."""

    def __init__(self, app, service, cancelled):
        self._app, self._service, self._cancelled = app, service, cancelled
        self._code = languages.code_of(service)
        self._own = None
        self._fast = None  # Hindi - Fast, for what Hindi - Accurate rejects
        self.size = ""     # in use by this file: Settings won't delete it
        self.waiting = ""  # why the file is waiting, for its window
        app._file_models.add(self)

    def _wait(self):
        while not self._cancelled() and self._app._file_must_wait():
            self.waiting = ("Paused for dictation"
                            if self._app._recording or self._app._jobs > 0
                            else "Waiting for the voice model")
            time.sleep(0.1)
        self.waiting = ""
        if self._cancelled():
            raise file_transcript.Cancelled([])

    def _model(self):
        model = self._app.transcriber
        if (model is not None and model is not _CLOUD_TRANSCRIBER
                and self._service in model_manager.languages_of(model.size)
                and getattr(model, "language", None) in (None, self._code)):
            self._own = None
        else:
            if self._own is None:
                size = model_manager.model_for_language(
                    self._service, config.PREVIOUS_VOICE_MODEL)
                if size is None:
                    raise file_window.NoVoiceModel
                self.size = size
                self._own = make_transcriber(size, language=self._code)
            model = self._own
        self.size = model.size
        return model

    def prepare(self):
        self._wait()
        self._model()

    def transcribe(self, audio, sample_rate=16000, hotwords=None):
        self._wait()
        model = self._model()
        try:
            return model.transcribe(audio, sample_rate, hotwords=hotwords)
        except Exception as exc:
            fast = model_manager.MODELS["hindi_fast"]["size"]
            if model_manager.engine(model.size) != "maya" or not model_manager.is_downloaded(fast):
                raise
            logging.warning("Hindi - Accurate failed on a piece of a file: %s",
                            type(exc).__name__)
            if self._fast is None:
                self._fast = make_transcriber(fast)
            return self._fast.transcribe(audio, sample_rate)

    def close(self):
        import gc

        self._own = self._fast = None
        self._app._file_models.discard(self)
        gc.collect()


class TalkativeApp:
    _loading = 0  # voice models being loaded now (a file waits for them)
    _swapping = False

    def __init__(self):
        # Must run before anything else touches the data folder -- the
        # very next line reads settings.json out of it.
        settings.migrate_data_folder()
        applied = settings.load_into_config()
        # A saved voice model that is no longer offered (Fast, Best) becomes
        # the default. Not saved: it is worked out the same at every start.
        config.MODEL_SIZE = model_manager.choose_voice_model(
            applied, config.MODEL_SIZE, service=config.SPEECH_SERVICE)
        # Upgrading from a retired model: keep using it until the new one
        # is downloaded (run).
        self._old_size = model_manager.old_model(
            applied.get("model_size"), config.MODEL_SIZE, config.SPEECH_SERVICE)
        settings.remove_old_examples()
        self.recorder = AudioRecorder(
            sample_rate=config.SAMPLE_RATE, device=config.INPUT_DEVICE
        )
        self.transcriber = None
        self._recording = False
        self._record_start_time = None
        self._live_warned = False  # a live problem was shown this dictation
        self._running = True
        self._mic_event = threading.Event()  # devices changed / blank recording
        self._mic_blank = False
        self._listener = None
        self._keys = None  # key events waiting for _handle_keys
        self._no_model = False  # active model was deleted; not merely still loading
        self._jobs = 0  # dictations currently in the pipeline (updater idle check)
        # Dictations are typed in the order they were spoken: each gets a
        # number when recording stops and waits for its turn to paste. Two
        # quick dictations are processed side by side, so a short second
        # one could otherwise be typed before a long first one.
        self._order = threading.Condition()
        self._next_seq = 0       # number for the next dictation
        self._turn = 0           # the dictation whose turn it is to paste
        self._finished = set()   # finished early, waiting for earlier ones
        self._job_seq = threading.local()
        self._job_blank = threading.local()  # this dictation's mic sent silence
        self._job_target = threading.local()  # where this dictation pastes
        self._job_report = threading.local()  # diagnostics, sent once the outcome is known
        self._target = None  # paste_target.Target captured at the hotkey press
        self._swapping = False  # model swap in progress (update install/undo)
        self._file_models = set()  # _FileModel of the files being typed
        self._hotkey_pressed = set()  # currently-held keys that are part of HOTKEY
        self._chord_active = False  # chord already handled for this press-hold, ignore OS key-repeat
        self._latched = False  # toggle mode: recording stays on after a tap, until the next one
        self._lost_release_checks = 0  # see _check_lost_release
        self._recording_id = 0  # bumped per recording, so a stale auto-stop timer can't stop a later one
        self._stop_lock = threading.Lock()
        self._mode_lock = threading.Lock()  # transcriber swaps vs. a finishing background load
        self._moving = False  # _set_up_local is running
        self._setup = {"state": "downloading", "error": ""}  # for the setup window
        self._setup_retry = threading.Event()
        self._fallback = None  # Local model borrowed while Cloud is busy (_cloud_transcribe)
        self._fallback_timer = None
        self._fallback_lock = threading.Lock()
        self._masked = False  # mask key already sent for the chord currently held
        self._chord_engaged = False  # full chord was down since all its keys were last up
        self._context = None  # screen_context.Pending for the current recording, or None
        self._press = None  # continuation.press_info() of the current recording
        self.tray = TrayApp(
            on_quit=self.quit, on_settings=self.open_settings,
            hotkey_label=friendly_key(config.HOTKEY),
            on_input_device=self._set_input_device,
            on_transcribe=self.open_file_window,
        )
        self._refresh_hotkey_label()

    def _refresh_hotkey_label(self):
        self.tray.set_hotkey_label(
            friendly_key(config.HOTKEY),
            verb="tap" if self._toggle_mode() else "hold",
        )

    def _ready_hint(self):
        key = friendly_key(config.HOTKEY)
        if self._toggle_mode():
            return f"Tap {key} to start dictating, tap again to stop."
        return f"Hold {key} to dictate."

    def open_file_window(self):
        def available(service):
            model = self.transcriber
            return bool(
                (model is not None and model is not _CLOUD_TRANSCRIBER
                 and service in model_manager.languages_of(model.size))
                or model_manager.model_for_language(service))

        file_window.open_window(SimpleNamespace(
            model=lambda service, cancelled: _FileModel(self, service, cancelled),
            available=available,
            open_settings=self.open_settings,
        ))

    def _file_must_wait(self):
        """A dictation always goes first; so does a model on its way in."""
        return bool(self._recording or self._jobs > 0 or self._swapping or self._loading)

    def open_settings(self):
        from types import SimpleNamespace

        from .settings_window import open_settings

        controller = SimpleNamespace(
            reload=self.reload_model,
            unload=self.unload_model,
            has_model=lambda: self.transcriber is not None,
            # The model that is loaded now (not the chosen one while an
            # upgrade downloads).
            active=lambda: getattr(self.transcriber, "size", None),
            # The voice model the setup window is downloading, or None.
            setting_up=lambda: (config.MODEL_SIZE if self._moving
                                and self._setup["state"] == "downloading" else None),
            undo_update=lambda: updater.undo_last_update(self.updater_controller()),
            transcribe=self.open_file_window,
            files_in_use=lambda: {m.size for m in list(self._file_models) if m.size},
        )
        open_settings(on_applied=self._apply_settings, model_controller=controller)

    def _set_input_device(self, index):
        """Tray menu -> Microphone. Same effect as Settings -> Audio: saved,
        and used from the next dictation."""
        config.INPUT_DEVICE = index
        self._use_mic(index)
        settings.save({"input_device": index})

    def _use_mic(self, index):
        """Switch the recorder to another mic and check how fast that one
        starts (a stream still open for the old one is closed first)."""
        if self.recorder.device == index:
            return
        self.recorder.device = index
        if self.recorder.lingering():
            self.recorder.close()
        threading.Thread(target=self._probe_mic, daemon=True).start()

    def _apply_settings(self):
        self._sync_autostart(told=True)
        self._use_mic(config.INPUT_DEVICE)
        self._hotkey_pressed.clear()
        self._chord_active = False
        self._refresh_hotkey_label()
        self._sync_processing_mode()
        self._sync_language()
        if self.transcriber is not None and not self._recording:
            self.tray.set_idle()  # refresh the tooltip with the new hotkey
        self.tray.notify("Settings saved.")

    def _cloud_active(self):
        return config.PROCESSING_MODE == "cloud" and bool(config.CLOUD_ENDPOINT_URL)

    def _grammar_uses_local(self):
        """True when the grammar cleanup stage runs on the local engine:
        Local mode. (Cloud with on-device grammar was an option until
        2026-10-23; removed at the user's request.)"""
        return not self._cloud_active()

    def _enter_cloud_mode(self, notes=()):
        """An install that used Talkative Cloud (saved before 1.3.28):
        dictation goes through the Worker until the Local voice model is
        downloaded (_set_up_local), so nobody is left without dictation."""
        self.transcriber = _CLOUD_TRANSCRIBER
        self._no_model = False
        if not config.ONBOARDING_DONE:
            # A Cloud user already: nothing to set up first.
            config.ONBOARDING_DONE = True
            settings.save({"onboarding_done": True})
        self.tray.set_mode_label("Cloud")
        self.tray.set_idle()
        self.tray.notify(
            "Talkative is setting up speech on this PC. Dictation works again when "
            "the download finishes." if cloud_client.ended() else
            f"Ready. {self._ready_hint()} Talkative is setting up "
            "speech on this PC in the background.")
        self._start_setup("move", notes)

    def _start_setup(self, kind, notes=()):
        """Download this PC's voice model with the setup window
        (onboarding.py): kind "first" for a fresh install, "move" for a
        former Cloud install. One download at a time."""
        with self._mode_lock:
            if self._moving:
                return
            self._moving = True
            self._setup = {"state": "downloading", "error": ""}
            self._setup_retry = threading.Event()
        threading.Thread(target=self._set_up_local, daemon=True,
                         name="set-up-local").start()
        later = ("Dictation works as before meanwhile."
                 if kind == "upgrade" or (kind == "move" and not cloud_client.ended())
                 else "Talkative says when dictation is ready.")
        onboarding.show(
            kind, status=lambda: dict(self._setup), on_retry=self._setup_retry.set,
            notes=notes,
            on_hide=lambda: self.tray.notify(
                f"Talkative keeps downloading in the background. {later}"))

    def _set_up_local(self):
        """Download this PC's voice model (config.MODEL_SIZE, chosen by
        model_manager.default_size on a new install), then dictate on this
        PC for good. A failed download is tried again every
        MOVE_RETRY_SECONDS, or at once from the window's Try again; a
        former Cloud install keeps dictating through the Worker meanwhile."""
        try:
            size = config.MODEL_SIZE
            while True:
                if not self._running:
                    return
                self._setup.update(state="downloading", error="")
                t0 = time.time()
                try:
                    # Started from Settings meanwhile: wait for that one.
                    while model_manager.downloading(size) and self._running:
                        time.sleep(0.5)
                    if not model_manager.is_downloaded(size):
                        model_manager.download(size)
                    if not model_manager.is_downloaded(size):
                        raise RuntimeError("files missing after download")
                    break
                except Exception as exc:
                    logging.warning("Local setup: download of %s failed: %s", size, exc)
                    _debug_log(move_to_local=f"{size} download failed after "
                                             f"{time.time() - t0:.0f}s: {exc}")
                    self._setup.update(state="failed", error=_short_error(exc))
                    deadline = time.time() + MOVE_RETRY_SECONDS
                    while (self._running and time.time() < deadline
                           and not self._setup_retry.wait(0.5)):
                        pass
                    self._setup_retry.clear()
            _debug_log(move_to_local=f"{size} ready after {time.time() - t0:.0f}s")
            # Another model picked in Settings meanwhile is the user's choice:
            # it stays (review 2026-12-28; it was replaced by this one).
            picked = (config.MODEL_SIZE != size
                      and model_manager.is_downloaded(config.MODEL_SIZE))
            if picked:
                size = config.MODEL_SIZE
            config.MODEL_SIZE = size
            if not config.ONBOARDING_DONE:
                config.ONBOARDING_DONE = True
                # The usage answer too, even an untouched "no" (see
                # settings.load_into_config).
                settings.save({"onboarding_done": True,
                               "usage_count": config.USAGE_COUNT})
                usage_ping.mark_new_install()
                usage_ping.send_soon()
                threading.Thread(target=self._probe_mic, daemon=True).start()
            if self._cloud_active():
                config.PROCESSING_MODE = "local"
                settings.save({"processing_mode": "local", "model_size": size})
                self._setup["state"] = "ready"
                self._sync_processing_mode()
            else:
                settings.save({"model_size": size})
                self._setup["state"] = "ready"
                if not (picked and getattr(self.transcriber, "size", None) == size):
                    self._load_model_async()
                threading.Thread(target=self._load_grammar, daemon=True).start()
        finally:
            self._moving = False

    def _start_upgrade(self, old, notes=()):
        """The chosen voice model isn't downloaded but a retired one is on
        this PC: dictate with that while the new one downloads
        (_set_up_local, which then loads it in its place)."""
        self._load_old_model(old)
        self._start_setup("upgrade", notes)

    def _load_old_model(self, size):
        def _load():
            self._loading += 1
            try:
                model = make_transcriber(size)
            except Exception:
                logging.getLogger(__name__).warning("could not load the old voice model %s", size,
                                exc_info=True)
                return
            finally:
                self._loading -= 1
            with self._mode_lock:
                # The new model may have finished first; never replace it.
                if self._cloud_active() or self.transcriber is not None:
                    return
                self.transcriber = model
            self.tray.set_mode_label("Local")
            self.tray.set_idle()
            self.tray.notify(f"Ready. {self._ready_hint()}")

        threading.Thread(target=_load, daemon=True).start()

    def _active_size(self):
        """The voice model that is loaded now (it differs from
        config.MODEL_SIZE while an upgrade downloads)."""
        return getattr(self.transcriber, "size", None) or config.MODEL_SIZE

    def _language_problem(self):
        """Why the chosen language can't be typed right now, or None. Never
        type English for someone who chose another language."""
        if self._cloud_active() or self.transcriber is None:
            return None
        service, size = config.SPEECH_SERVICE, self._active_size()
        tier = languages.needed_tier(service, size)
        if tier is not None:
            return (f"{languages.LABELS.get(service, service)} needs the "
                    f'"{model_manager.shown_name(tier)}" voice model. '
                    "Open Settings, then Speech.")
        built = getattr(self.transcriber, "language", None)
        if built and built != languages.code(False, size):
            return "Still getting ready for the new language. Try again in a moment."
        return None

    def _sync_language(self):
        """Make the loaded voice model fit the chosen language after a
        change: switch to a downloaded model that types it (Hindi has its
        own), or rebuild Canary, which is built for one language. Without
        such a model, Settings says which one to download."""
        if self._cloud_active() or self.transcriber is _CLOUD_TRANSCRIBER:
            return
        if self.transcriber is None and not getattr(self, "_no_model", False):
            return  # one is loading
        service, size = config.SPEECH_SERVICE, self._active_size()
        if self.transcriber is None or not languages.local_ok(service, size):
            previous = size if self.transcriber is None else config.PREVIOUS_VOICE_MODEL
            want = model_manager.model_for_language(service, previous)
            if want:
                self.reload_model(want)
            return
        built = getattr(self.transcriber, "language", None)
        if built and built != languages.code(False, size):
            self.reload_model(size)

    def _takes_context(self, size=None):
        """Whether the voice model can use the text on screen and the
        dictionary's words: Whisper (and Cloud) takes a prompt, Parakeet
        hotwords; Canary and SraVaani neither, so nothing is read for them."""
        return (self._cloud_active()
                or model_manager.engine(size or self._active_size()) in ("whisper", "sherpa"))

    def _warn_low_memory(self, size):
        if model_manager.low_free_memory(size):
            self.tray.notify("This PC is short of free memory right now. Dictation "
                             "may be slow until other programs are closed.")

    def _sync_processing_mode(self):
        """Switch local <-> cloud model state after Settings is saved. A
        no-op when the mode didn't actually change -- called on every save,
        not just ones that touch Processing."""
        import gc

        if self._cloud_active():
            with self._mode_lock:
                switched = self.transcriber is not _CLOUD_TRANSCRIBER
                if switched:
                    self.transcriber = _CLOUD_TRANSCRIBER
            if switched:
                gc.collect()  # release the local model.bin mapping, if any
                self._enter_cloud_mode()
            grammar_engine.unload()  # Cloud never uses the local grammar engine
        else:
            if self.transcriber is _CLOUD_TRANSCRIBER:
                self.transcriber = None
                self._load_model_async()
            else:
                # The other Hindi model may have been downloaded or deleted.
                threading.Thread(target=self._ready_number_check, daemon=True).start()
            # Also on a plain save in Local: the Optimize Narration switch
            # may have changed (load and unload are both idempotent).
            threading.Thread(target=self._load_grammar, daemon=True).start()

    def _load_grammar(self):
        """Load the local grammar engine when Local mode and its switch
        want it, else unload it; drop it again if that changed while it
        loaded -- it's ~1.5 GB of memory, which matters on 8 GB laptops."""
        def wanted():
            # "S1-mini" is for English only.
            return (not self._cloud_active() and config.ENABLE_GRAMMAR_ENGINE
                    and config.SPEECH_SERVICE == "us_english")

        grammar_engine.adopt()
        if not wanted():
            grammar_engine.unload()
            return
        grammar_engine.load()
        if not wanted():
            grammar_engine.unload()

    def _no_target_cue(self):
        """Nothing editable is focused. An on-screen error instead of a
        blocking popup -- the user's hands are mid-dictation, not reaching
        for a mouse to dismiss a dialog. It's a floating, always-on-top box
        (error_toast) rather than a Windows tray balloon, which can be
        silently suppressed or routed straight to Action Center."""
        error_toast.show("Error! Select a text field before typing.")

    def _load_model_async(self):
        def _load():
            self._loading += 1
            try:
                model_manager.migrate_from_hf_cache()
                self._warn_low_memory(config.MODEL_SIZE)
                model = self._load_voice_model(config.MODEL_SIZE)
                self._ready_number_check(model)
                # Loading takes seconds (longer on slow PCs). If the user
                # switched to Cloud meanwhile, drop the model instead of
                # installing it over Cloud -- that left the tray saying
                # Local and the model in memory, so switching back to
                # Cloud looked like it never worked (user report
                # 2026-10-04, reproduced by tools/e2e/mode_switch_test.py).
                with self._mode_lock:
                    if self._cloud_active():
                        return
                    self.transcriber = model
                self._no_model = False
                self.tray.set_mode_label("Local")
                self.tray.set_idle()
                self.tray.notify(
                    f"Ready. {self._ready_hint()}"
                )
                try_it_now.maybe_show()
            except Exception as exc:
                return exc
            finally:
                self._loading -= 1

        def _load_and_report():
            failed = _load()
            if failed:
                show_error_popup(f"Failed to load speech model:\n{failed}")

        threading.Thread(target=_load_and_report, daemon=True).start()

    def _load_voice_model(self, size):
        """The voice model for `size`. Should Hindi - Accurate not start,
        Hindi - Fast is used instead, so Hindi can still be dictated."""
        try:
            return make_transcriber(size)
        except Exception as exc:
            fast = model_manager.MODELS["hindi_fast"]["size"]
            if model_manager.engine(size) != "maya" or not model_manager.is_downloaded(fast):
                raise
            logging.getLogger(__name__).warning("Hindi - Accurate didn't start: %s", exc)
            model = make_transcriber(fast)
            self.tray.notify("Hindi - Accurate didn't start, so Hindi - Fast is being used.")
            return model

    def reload_model(self, size, on_done=None):
        """Background model swap driven by the settings window. Dictation is
        blocked during the swap; on failure the previous model is restored.
        The choice is persisted only on success."""

        def _reload():
            import gc

            if self._cloud_active():
                # Cloud doesn't use the local model: remember the choice
                # for Local mode, but don't install it over Cloud.
                config.MODEL_SIZE = size
                settings.save({"model_size": size})
                if on_done is not None:
                    on_done(True)
                return
            old = self.transcriber
            self.transcriber = None
            self.tray.set_loading("switching model...")
            old_size = getattr(old, "size", None)
            hindi = model_manager.is_hindi(size)
            if old_size and old_size != size and (hindi or model_manager.is_hindi(old_size)):
                # Only one voice model in memory: the old one goes before the
                # new one loads, and is loaded again on failure.
                old = None
                self._drop_fallback()
                gc.collect()
            ok = False
            try:
                self._warn_low_memory(size)
                model = make_transcriber(size)
                self._ready_number_check(model)
                self.transcriber = model
                config.MODEL_SIZE = size
                values = {"model_size": size}
                # The model of the other language, to go back to.
                if old_size and hindi != model_manager.is_hindi(old_size):
                    config.PREVIOUS_VOICE_MODEL = old_size
                    values["previous_voice_model"] = old_size
                settings.save(values)
                self._no_model = False
                ok = True
            except Exception as exc:
                if old is None and old_size:
                    try:
                        old = make_transcriber(old_size)
                    except Exception:
                        logging.getLogger(__name__).warning(
                            "could not load %s again", old_size, exc_info=True)
                self.transcriber = old
                show_error_popup(f"Could not switch the speech model:\n{exc}")
            if self.transcriber is not None:
                self.tray.set_idle()
            else:
                self.tray.set_loading("no model")
            if on_done is not None:
                on_done(ok)
            self._load_grammar()  # English only: freed or loaded with the language

        def _reload_counted():
            self._loading += 1
            try:
                _reload()
            finally:
                self._loading -= 1

        threading.Thread(target=_reload_counted, daemon=True).start()

    def unload_model(self):
        """Drop the loaded model (the settings window calls this before
        deleting the only downloaded model). Dictation stays disabled until
        another model is loaded. gc.collect() releases CTranslate2's mapping
        of model.bin so the file can actually be deleted."""
        import gc

        self._drop_fallback()
        if self._cloud_active():
            # Cloud dictation doesn't need the local model: deleting it
            # used to turn Cloud dictation off too, until a restart.
            gc.collect()
            return
        self.transcriber = None
        self._no_model = True
        gc.collect()
        self.tray.set_loading("no model: open Settings, then Speech")

    def updater_controller(self):
        """The narrow surface updater.py drives a model swap through.
        Synchronous on purpose: the updater thread owns the sequencing."""
        import gc
        from types import SimpleNamespace

        # In Cloud mode the local models aren't in use: an update to them
        # (for someone who tried Local once) must not block Cloud dictation
        # during the swap, nor load the local model over Cloud afterwards.
        def unload_speech():
            if not self._cloud_active():
                self.transcriber = None
            self._drop_fallback()
            gc.collect()  # release the model.bin mapping so files can move

        def reload_speech():
            if self._cloud_active():
                return
            try:
                model = make_transcriber(config.MODEL_SIZE)
            except Exception as exc:
                show_error_popup(f"Failed to load speech model:\n{exc}")
                return
            with self._mode_lock:
                if not self._cloud_active():
                    self.transcriber = model

        def begin_swap():
            self._swapping = True
            self.tray.set_loading("updating...")

        def end_swap(ok):
            self._swapping = False
            if self.transcriber is not None:
                self.tray.set_idle()
            if ok:
                self.tray.notify("Update installed.")

        return SimpleNamespace(
            is_busy=lambda: self._recording or self._jobs > 0 or file_window.busy(),
            unload_speech=unload_speech,
            reload_speech=reload_speech,
            reload_grammar=self._load_grammar,
            begin_swap=begin_swap,
            end_swap=end_swap,
            quit_app=lambda: (self.quit(), self.tray.stop()),
        )

    def _toggle_mode(self):
        return config.HOTKEY_MODE == "toggle"

    def _on_press(self, key):
        key = _same_key(key)
        if getattr(key, "vk", None) == _MASK_KEY.vk:
            return  # our own mask keystroke, see _MASK_KEY
        if not _hotkey_key(key):
            # Esc throws the current dictation away, nothing typed (backlog
            # 2026-10-03, mainly for tap mode, where the stop tap always
            # types). Esc still reaches the focused app too.
            if key == keyboard.Key.esc and self._recording:
                self._stop_recording(process=False)
                return
            # Toggle mode: another key pressed while the hotkey is still
            # down means the hotkey was part of a shortcut (Right Ctrl+C),
            # not a tap -- drop the recording that press started instead
            # of leaving it latched on. Hold mode is unchanged.
            if (self._toggle_mode() and self._recording and not self._latched
                    and self._hotkey_pressed):
                self._stop_recording(process=False)
            return
        self._drop_stale_keys(key)
        self._hotkey_pressed.add(key)
        # Once per physical chord press (key-repeat re-fires on_press), and
        # only for the complete chord -- the Windows key pressed on its
        # own must still open Start.
        complete = self._hotkey_pressed == set(config.HOTKEY)
        if complete:
            self._chord_engaged = True
        # A Win/Alt key still held after the rest of the chord was let go
        # auto-repeats, and each repeat counts as a fresh press -- so the
        # one mask sent when the chord completed no longer covers its
        # release, and Notepad's menu lit up (user report 2026-10-15,
        # Ctrl+Alt released Ctrl-first). Mask every such repeat too.
        lingering = (self._chord_engaged and not complete
                     and key in _MASKED_KEYS)
        if lingering or (not self._masked and complete
                         and self._hotkey_pressed & _MASKED_KEYS):
            self._masked = True
            try:
                _mask_controller.press(_MASK_KEY)
                _mask_controller.release(_MASK_KEY)
            except Exception:
                pass
        if self._recording and self._latched:
            # Toggle mode, recording left on by an earlier tap: a fresh
            # press of the chord stops it. _chord_active stays set until
            # release so OS key-repeat can't start a new recording.
            if self._chord_active:
                return
            if complete:
                self._chord_active = True
                self._stop_recording(reason="stop tap")
            return
        if self._recording or not complete:
            return
        # Windows re-fires on_press at the OS key-repeat rate for as long as
        # the chord is held. Without this guard, holding the hotkey over an
        # unfocused window replayed the whole body (including
        # _no_target_cue's SAPI/COM call) dozens of times concurrently,
        # which crashed the app with heap corruption (STATUS_HEAP_CORRUPTION
        # in ntdll, from concurrent win32com dispatch) -- confirmed via
        # Windows crash dump 2026-07-22. Only the first physical press of
        # the chord should be handled; released keys re-arm it.
        if self._chord_active:
            return
        self._chord_active = True

        if self._swapping:
            self.tray.notify("Updating. Ready in a moment.")
            return

        # A new install records nothing until its voice model is on the
        # PC (_set_up_local marks onboarding done; it runs whether or not
        # the setup window could open).
        if not config.ONBOARDING_DONE:
            error_toast.show("Talkative is still downloading its voice model. "
                             "Dictation starts when it's ready.")
            return

        if self.transcriber is None:
            if self._no_model:
                self.tray.notify(
                    "No speech model is installed. Open Settings, then the "
                    "Speech page, to download one under Local."
                )
            else:
                self.tray.notify("Still loading the speech model, please wait...")
            return

        problem = self._language_problem()
        if problem:
            error_toast.show(problem, seconds=config.NOT_TYPED_SECONDS)
            return

        if not is_focus_editable():
            self._no_target_cue()
            return
        self._target = paste_target.capture()

        try:
            self.recorder.preroll = config.PREROLL_SECONDS
            self.recorder.start()
        except Exception as exc:
            logging.warning("Could not start recording: %s", exc)
            self._mic_blank = True  # check the microphones again
            self._mic_event.set()
            self._not_typed("Couldn't open the microphone. Check that one is "
                            "connected and allowed in Windows' privacy settings.")
            return

        groq = self._groq_on()
        self._context = (screen_context.Pending()
                         if (screen_context.enabled(self._cloud_active())
                             and self._takes_context())
                         or (groq and screen_context.enabled(True)) else None)
        self._press = continuation.press_info()
        # Moving on to the next dictation: any fix to the last one is done.
        fix_learning.check()
        self._recording = True
        self._latched = False
        self._recording_id += 1
        self._record_start_time = time.time()
        self._live_warned = False
        self.tray.set_recording()
        usage = self._usage_shown(groq)
        pill.show(lambda: self.recorder.level, getattr(self.recorder, "is_ready", None),
                  **({"usage": usage} if usage else {}))
        self._slow_mic_hint()
        threading.Thread(target=self._check_mute, args=(self._recording_id,),
                         daemon=True).start()
        if self._cloud_active():
            # Open the Cloud connection while the user speaks, not after --
            # and if Cloud can't be reached, say so now, not after.
            threading.Thread(target=self._warm_cloud,
                             args=(self._recording_id,), daemon=True).start()
        elif groq and not groq_direct.blocked():
            threading.Thread(target=groq_direct.warm, daemon=True).start()

    def _usage_shown(self, groq):
        """The bar above the animation: Groq's count (None until Groq has
        told it), or that this PC does the work."""
        if groq and not groq_direct.blocked():
            return groq_direct.usage()
        return None if self._cloud_active() else usage_bar.LOCAL

    def _warm_cloud(self, rec_id):
        if cloud_client.warm() or self._recording_id != rec_id or not self._recording:
            return
        if model_manager.is_downloaded(config.MODEL_SIZE):
            self._live_problem("Can't reach Talkative Cloud. Keep talking: this one "
                               "will be transcribed on this PC instead.")
        else:
            self._live_problem("Can't reach Talkative Cloud. Check your internet; "
                               "Talkative will keep trying when you let go.")

    def _check_mute(self, rec_id):
        """When the hotkey goes down: a microphone muted in Windows is
        reported at once. Only for the Windows default microphone (a mic
        picked in the tray is a PortAudio index, not a Windows device)."""
        if config.INPUT_DEVICE is not None or not audio_devices.default_mic_muted():
            return
        if self._recording_id == rec_id and self._recording:
            self._live_problem("Your microphone is muted in Windows. Let go, "
                               "unmute it, and try again.")

    def _check_live_mic(self):
        """Called from the main loop (every 0.2 s) while recording: a
        microphone that sends nothing at all, or stops sending, is
        reported while the user is still speaking, not after (2026-10-27,
        user request). Only certain signals -- never "too quiet" or
        "silent": a pause before speaking looks like both, and a noise-
        suppressing headset sends digital silence then (see BLANK_PEAK)."""
        if not self._recording or self._live_warned or self._record_start_time is None:
            return
        if time.time() - self._record_start_time < config.LIVE_CHECK_SECONDS:
            return
        rec = self.recorder
        if not rec.chunks or time.monotonic() - rec.last_chunk > config.LIVE_STALL_SECONDS:
            self._live_problem("The microphone isn't sending any sound. Let go, "
                               "then check that it's connected.")
        else:
            return
        self._mic_blank = True  # check the microphones once this one ends
        self._mic_event.set()

    def _live_problem(self, message):
        """Once per dictation: red line and the reason, while recording."""
        if self._live_warned:
            return
        self._live_warned = True
        _debug_log(live_problem=message)
        pill.alert()
        error_toast.show(message, seconds=config.NOT_TYPED_SECONDS)

    def _drop_stale_keys(self, key):
        """Forget hotkey keys whose release the hook never saw (lock screen,
        Ctrl+Alt+Del, sleep), and the hold-mode recording they kept open.
        Without this, a lost release left _chord_active or _recording set
        and every later press was ignored until a restart (user report
        2026-10-11: "sometimes stops working after sleep"). `key` is the
        one being pressed now; Windows hasn't marked it down yet."""
        stale = {k for k in self._hotkey_pressed if k != key and not _down_at_event(k)}
        if not stale:
            return
        self._hotkey_pressed -= stale
        self._chord_active = False
        self._masked = False
        self._chord_engaged = False
        chord_held = _chord_held(self._hotkey_pressed | {key})
        if self._recording and not self._latched and not chord_held:
            logging.warning("Dropping a recording whose hotkey release was lost")
            self._stop_recording(process=False)

    def _check_lost_release(self):
        """Called from the main loop every 0.2 s. A hold-mode recording whose
        hotkey Windows says is no longer physically held means the release
        was lost -- Ctrl+Alt+Del, the lock screen and UAC prompts swallow it
        -- and the pill would keep recording until the next press (user
        report 2026-10-13, the first sleep/lock test of _drop_stale_keys,
        which only runs on that next press). After LOST_RELEASE_CHECKS
        checks in a row, drop the recording: the audio ran on into that
        screen, and pasting it into whatever has focus afterwards would be
        worse than losing it."""
        if not self._recording or self._latched:
            self._lost_release_checks = 0
            return
        try:
            held = {k for k in list(self._hotkey_pressed) if _physically_down(k)}
        except Exception:
            return
        if _chord_held(held):
            self._lost_release_checks = 0
            return
        self._lost_release_checks += 1
        if self._lost_release_checks < config.LOST_RELEASE_CHECKS:
            return
        self._lost_release_checks = 0
        logging.warning("Hotkey no longer held but its release was never seen; "
                        "dropping the recording")
        self._hotkey_pressed -= {k for k in list(self._hotkey_pressed) if k not in held}
        self._chord_active = False
        self._masked = False
        self._chord_engaged = False
        self._stop_recording(process=False)

    def _on_resume(self):
        """The PC just woke from sleep or hibernation. Start clean: a
        recording that was open when it slept is dropped, held-key state
        is forgotten, PortAudio is restarted (the microphone it knew about
        may be gone or renumbered -- Bluetooth headsets reconnect after
        wake), and the keyboard hook is reinstalled, since Windows can
        remove a low-level hook without telling the app."""
        logging.warning("Resumed from sleep; resetting hotkey and audio state")
        if self._recording:
            self._stop_recording(process=False)
        self._hotkey_pressed.clear()
        self._chord_active = False
        self._masked = False
        self._chord_engaged = False
        self._latched = False
        self.recorder.reset()
        self._start_listener()

    def _watch_microphones(self):
        """PortAudio reads the device list once, so a microphone plugged
        in or made the Windows default later was never used until a
        restart (user report 2026-10-26). Restart it when Windows' list
        or default changes -- between dictations only: a change seen
        mid-dictation is applied after it. Windows says when that happens
        (audio_devices.watch_devices), so this thread sleeps otherwise;
        a blank recording (_check_blank) also wakes it, and then PortAudio
        is restarted even if Windows' list looks the same."""
        if audio_devices.watch_devices(self._mic_event.set):
            wait = None
        else:
            wait = config.MIC_CHECK_SECONDS  # fall back to asking
        applied = audio_devices.capture_state()
        threading.Thread(target=self._probe_mic, daemon=True).start()
        while self._running:
            self._mic_event.wait(wait)
            if not self._running:
                return
            if self._mic_event.is_set():
                time.sleep(config.MIC_SETTLE_SECONDS)
                self._mic_event.clear()
            while self._recording and self._running:
                time.sleep(0.2)
            state = audio_devices.capture_state()
            force, self._mic_blank = self._mic_blank, False
            if state is None or (state == applied and not force):
                continue
            try:
                chosen = config.INPUT_DEVICE
                if not self.recorder.reset():
                    self._mic_blank = force
                    self._mic_event.set()  # recording again: retry after
                    continue
                applied = state
                logging.getLogger(__name__).info(
                    "Device list reloaded (%s)", "blank recording" if force else "microphones changed")
                if chosen is not None and self.recorder.device != chosen:
                    # Renumbered, or gone (None: back to the Windows default).
                    config.INPUT_DEVICE = self.recorder.device
                    settings.save({"input_device": self.recorder.device})
                if not force:
                    # A different mic may start differently.
                    threading.Thread(target=self._probe_mic, daemon=True).start()
            except Exception:
                logging.getLogger(__name__).exception("microphone reload failed")

    def _test_box_report(self, audio, cold):
        """The microphone test box is open (first run, or Settings >
        Test microphone): show what this dictation says about the mic. A
        cut-off start seen there marks the mic slow at once -- the box
        already explains it, so no tray notice on top."""
        try:
            found = try_it_now.report(audio, config.SAMPLE_RATE, cold)
            if not found or "cut" not in [kind for kind, _ in found]:
                return
            device = self.recorder.device
            ms = mic_warmup.leading_silence_ms(audio, config.SAMPLE_RATE)
            mic_warmup.mark_slow(device, ms, "test dictation")
            name = mic_warmup.device_key(device)
            if name and name not in config.SLOW_MIC_NOTIFIED:
                config.SLOW_MIC_NOTIFIED = list(config.SLOW_MIC_NOTIFIED) + [name]
                settings.save({"slow_mic_notified": config.SLOW_MIC_NOTIFIED})
        except Exception:
            logging.getLogger(__name__).exception("microphone test report failed")

    def _observe_mic(self, audio, cold):
        """Did this dictation show the mic sending silence at first
        (cut-off first word)? Two of three cold starts that did: slow."""
        try:
            mic_warmup.observe(self.recorder.device, audio, cold, config.SAMPLE_RATE)
            ready = getattr(self.recorder, "ready_after", None)
            if cold and ready is not None:
                # Keep the number in the warning current: this webcam's
                # start-up went from ~0.3 s to ~0.6 s within one day.
                mic_warmup.update_slow_ms(self.recorder.device, ready * 1000)
        except Exception:
            logging.getLogger(__name__).exception("slow mic check failed")

    def _probe_mic(self):
        """Measure how fast the mic Talkative uses starts (mic_warmup):
        at startup and after a microphone change, never before a new
        install's setup is done (nothing is recorded until then)."""
        if not config.ONBOARDING_DONE or not self._running:
            return
        try:
            # Another app holding the mic open (or a stream of our own)
            # makes it look fast, so a fast result is checked once more.
            for attempt in range(2):
                if attempt:
                    time.sleep(config.SLOW_MIC_RECHECK_SECONDS)
                    if not self._running:
                        return
                mic_warmup.probe(
                    self.recorder.device,
                    recorder_busy=lambda: self._recording or self.recorder._stream is not None)
                if mic_warmup.is_slow(self.recorder.device):
                    return  # said at the next press (_slow_mic_hint)
        except Exception:
            logging.getLogger(__name__).exception("microphone start-up check failed")

    def _slow_mic_hint(self):
        """A press that opened a slow microphone from cold: say so right
        above the listening line, where the user is looking as they start
        to talk (user request 2026-10-31; was a tray notice when the mic
        was found slow, easy to miss and away from the moment it matters).
        Every cold start, not once per microphone: shown once, it was
        forgotten and the first words were cut again with no warning (user
        report 2026-10-31). A warm (kept-ready) mic needs no warning.
        Never breaks the press."""
        try:
            device = self.recorder.device
            if not getattr(self.recorder, "cold", False) or not mic_warmup.is_slow(device):
                return
            ms = mic_warmup.slow_ms(device) or config.SLOW_MIC_MS
            error_toast.show(
                f"This microphone takes {ms / 1000:.1f} s to pick up sound. "
                "Start speaking when the line below lights up.",
                seconds=config.SLOW_MIC_HINT_SECONDS, info=True, at_line=True)
        except Exception:
            logging.getLogger(__name__).exception("slow mic hint failed")

    def _check_blank(self, audio):
        """A recording with no signal at all means the microphone gave
        nothing (gone, muted, the wrong one): check the devices now
        rather than wait for Windows to say something changed."""
        try:
            if audio.size and float(np.max(np.abs(audio))) < config.BLANK_PEAK:
                logging.getLogger(__name__).warning("Blank recording; checking microphones")
                self._mic_blank = True
                self._mic_event.set()
        except Exception:
            logging.getLogger(__name__).exception("blank check failed")

    def _start_listener(self):
        # The keyboard hook's thread only notes what is true at the event
        # (the window in front, which hotkey keys are down) and queues it:
        # the window checks in _on_press can take seconds in a hung app,
        # and a busy hook stalls every keystroke until Windows drops the
        # hook. One thread handles the queue, so presses and releases are
        # still dealt with one at a time, in order.
        if getattr(self, "_keys", None) is None:
            self._keys = queue.SimpleQueue()
            threading.Thread(target=self._handle_keys, daemon=True).start()

        def queued(handler):
            def call(key):
                # pynput stops the listener for good when a callback
                # raises, which silently ends dictation until a restart.
                try:
                    hwnd = down = None
                    if _hotkey_key(_same_key(key)):
                        hwnd = paste_target.foreground()
                        down = frozenset(k for k in config.HOTKEY if _physically_down(k))
                    self._keys.put((handler, key, hwnd, down))
                except Exception:
                    logging.getLogger(__name__).exception("hotkey hook failed")
            return call

        old, self._listener = self._listener, keyboard.Listener(
            on_press=queued(self._on_press), on_release=queued(self._on_release)
        )
        if old is not None:
            try:
                old.stop()
            except Exception:
                pass
        self._listener.start()

    def _handle_keys(self):
        while True:
            handler, key, hwnd, down = self._keys.get()
            _event.down = down
            paste_target.event.hwnd = hwnd
            try:
                handler(key)
            except Exception:
                logging.getLogger(__name__).exception("hotkey handler failed")
            finally:
                _event.down = paste_target.event.hwnd = None

    def _on_release(self, key):
        key = _same_key(key)
        if not _hotkey_key(key):
            return
        self._hotkey_pressed.discard(key)
        self._masked = False
        if not self._hotkey_pressed:
            self._chord_engaged = False
        if self._latched:
            # Only re-arm once every hotkey key is up, so the second key of
            # a two-key tap being released (or still held) can't count as
            # the stopping press.
            if not self._hotkey_pressed:
                self._chord_active = False
            return
        self._chord_active = False
        if not self._recording:
            return

        # Toggle mode: a quick tap leaves recording on until the next tap.
        # A longer press behaves like hold mode and stops here.
        if (self._toggle_mode()
                and time.time() - self._record_start_time < config.TAP_MAX_SECONDS):
            self._latched = True
            self._chord_active = bool(self._hotkey_pressed)
            timer = threading.Timer(
                config.TOGGLE_MAX_SECONDS, self._auto_stop, args=(self._recording_id,)
            )
            timer.daemon = True
            timer.start()
            return

        still = ", ".join(friendly_key(k) for k in self._hotkey_pressed)
        self._stop_recording(reason=f"releasing {friendly_key(key)}"
                             + (f" ({still} still held)" if still else ""))

    def _auto_stop(self, rec_id):
        if self._recording_id != rec_id:
            return
        if self._stop_recording(reason="time limit"):
            self.tray.notify(
                f"Stopped listening after {config.TOGGLE_MAX_SECONDS // 60} minutes."
            )

    def _stop_recording(self, process=True, reason="?"):
        """Stop the current recording and, unless process=False, send it
        down the pipeline. Returns False if nothing was recording. Locked:
        toggle mode's auto-stop timer can race a key press."""
        with self._stop_lock:
            if not self._recording:
                return False
            self._recording = False
            self._latched = False
        self.tray.set_idle()
        # A dictation that will be typed keeps the mic open for a quick
        # re-press (audio_recorder: the first word of a continuation).
        # A slow-starting mic stays open longer (mic_warmup), so the next
        # dictation doesn't lose its first word to the mic waking up.
        cold = getattr(self.recorder, "cold", False)
        linger = 0
        if process:
            slow = mic_warmup.is_slow(getattr(self.recorder, "device", None))
            linger = config.SLOW_MIC_KEEP_SECONDS if slow else config.CONTINUE_SECONDS
        audio = self.recorder.stop(linger=linger)
        duration = time.time() - self._record_start_time
        if process and duration >= config.MIN_RECORDING_SECONDS:
            self._test_box_report(audio, cold)
            self._observe_mic(audio, cold)

        if not process or duration < config.MIN_RECORDING_SECONDS:
            pill.hide()
            return True
        # The line stays, as "processing", until this dictation is typed
        # or the reason it wasn't is shown (_process_audio).
        pill.busy()
        self._check_blank(audio)

        with self._order:
            seq = self._next_seq
            self._next_seq += 1
        threading.Thread(
            target=self._process_audio, daemon=True,
            args=(audio, seq,
                  _audio_summary(audio, config.SAMPLE_RATE, reason)
                  + _ready_note(self.recorder, cold), self._context,
                  self._press, paste_target.at_release(self._target)),
        ).start()
        return True

    def _process_audio(self, audio, seq=None, info="", context=None, press=None,
                       target=None):
        with self._order:
            self._jobs += 1
        self._job_seq.value = seq
        self._job_target.value = target
        self._job_report.value = None
        try:
            self._job_blank.value = bool(
                audio.size and float(np.max(np.abs(audio))) < config.BLANK_PEAK)
        except Exception:
            self._job_blank.value = False
        # Taking long (Cloud slow, a fallback loading): say so once, so the
        # user isn't left wondering whether anything is happening.
        notice = []  # the notice's id, to take it down when the text is in
        notice_lock = threading.Lock()
        finished = []

        def still_working():
            with notice_lock:  # not if the dictation finished meanwhile
                # Waiting for the user's own keys is not slowness.
                if not finished and not self._keys_waiting:
                    notice.append(error_toast.show(
                        "Still working on it…"
                        + (" Talkative Cloud is slower than usual right now."
                           if self._cloud_active() else ""),
                        seconds=4, info=True))

        slow = threading.Timer(config.SLOW_NOTICE_SECONDS, still_working)
        slow.daemon = True
        slow.start()
        try:
            self._process_audio_inner(audio, info, context, press)
        except Exception:
            logging.exception("Dictation failed")
            self._not_typed("Something went wrong, so nothing was typed. "
                            "The details are in errors.log.")
        finally:
            slow.cancel()
            # Done (typed, or a reason shown): the notice goes now, not
            # after its 4 s. A newer message (why it wasn't typed) stays.
            with notice_lock:
                finished.append(True)
                for seq_id in notice:
                    error_toast.hide(seq_id)
            self._report("finished without a paste")
            self._job_finished(seq)

    def _job_finished(self, seq):
        """A dictation is done: let the next one paste."""
        with self._order:
            self._jobs -= 1
            idle = self._jobs == 0
            if seq is not None:
                self._finished.add(seq)
                while self._turn in self._finished:
                    self._finished.remove(self._turn)
                    self._turn += 1
                self._order.notify_all()
        if idle:
            pill.done()

    def _not_typed(self, reason):
        """A dictation that won't be typed says why, near the cursor, long
        enough to read -- never silently, never a blocking popup."""
        _debug_log(not_typed=reason)
        self._report("not typed: " + reason)
        error_toast.show(reason, seconds=config.NOT_TYPED_SECONDS)

    def _wait_for_turn(self):
        """Block until every earlier dictation has pasted (or finished
        without text). Capped, so one stuck dictation can't hold the rest
        back for ever -- but an earlier one waiting for the hotkey to be let
        go isn't stuck, so that time doesn't count."""
        seq = getattr(self._job_seq, "value", None)
        if seq is None:
            return
        with self._order:
            while not self._order.wait_for(lambda: self._turn >= seq, timeout=30):
                if not self._keys_waiting:
                    return

    # A ready dictation is waiting for the hotkey to be let go. At most one
    # at a time (_wait_for_turn).
    _keys_waiting = False

    def _wait_keys_up(self):
        """Hold a ready dictation back while modifiers are down. Usually the
        user is already speaking the next one: it is typed the moment they
        let go, however long that takes (the lost-release watchdog ends a
        recording whose keys are really up). Held for any other reason: up
        to PASTE_KEYS_MAX_WAIT. Returns the names still held."""
        end = time.time() + config.PASTE_KEYS_MAX_WAIT
        self._keys_waiting = True
        try:
            while held := held_modifiers():
                if getattr(self, "_recording", False):
                    end = time.time() + config.PASTE_KEYS_MAX_WAIT
                elif time.time() >= end:
                    break
                time.sleep(0.03)
            return held
        finally:
            self._keys_waiting = False

    def _process_audio_inner(self, audio, info="", context=None, press=None):
        # Settings may have changed while this one was being recorded.
        problem = self._language_problem()
        if problem:
            self._not_typed(f"{problem} Nothing was typed.")
            return
        size = self._active_size()
        # Another language (languages.py) has its own sentence.
        base_prompt = (languages.stt_prompt(self._cloud_active(), size)
                       or config.PUNCTUATION_PROMPT)
        # The text before the cursor goes last: Whisper reads the prompt as
        # what was said just before, so this dictation continues it
        # (screen_context.py). Re-checked here in case the mode changed
        # while recording.
        takes = self._takes_context(size)
        on_screen = ""
        if takes and context is not None and screen_context.enabled(self._cloud_active()):
            on_screen = context.get()
        words = vocabulary_prompt() if takes else None
        prompt = " ".join(p for p in (base_prompt, words, on_screen) if p) or None
        t0 = time.time()
        transcriber = self.transcriber
        if not self._cloud_active() and (
                transcriber is None or transcriber is _CLOUD_TRANSCRIBER):
            # Switched to Local while this one was being recorded, and the
            # local model isn't loaded yet. Never fall back to Cloud here:
            # the user just chose Local.
            self.tray.notify("Local mode is still getting ready, so that "
                             "dictation was skipped. Try again in a moment.")
            return
        # Names for the Best voice model (Parakeet takes hotwords, not a prompt).
        keyterms = hotwords.terms(
            config.DICTIONARY.values() if config.ENABLE_RECOGNITION_BIAS else (),
            on_screen) if takes else ()
        # The user's own Groq key first (English only); whatever goes wrong,
        # the offline model below types this same recording.
        groq_text, groq_screen, groq_why = None, "", ""
        if self._groq_on():
            groq_text, groq_screen, groq_why = self._groq_transcribe(audio, context)
        groq_used = groq_text is not None
        if groq_used or groq_why:
            note = "own Groq key" if groq_used else f"Groq key not used: {groq_why}"
            info = f"{info}, {note}" if info else note
        used_fast = False
        try:
            if groq_used:
                text, on_screen = groq_text, groq_screen
            elif self._cloud_active():
                text = self._cloud_transcribe(audio, prompt, keyterms)
            else:
                text = transcriber.transcribe(
                    audio, config.SAMPLE_RATE, initial_prompt=prompt, hotwords=keyterms
                )
        except Exception as exc:
            logging.warning("Transcription failed: %s", exc)
            text = self._fast_hindi(audio, size)
            if text is None:
                if self._cloud_active():
                    why = cloud_client.friendly_error(exc)
                else:
                    why = "The speech model couldn't transcribe it."
                self._not_typed(f"{why} Nothing was typed. Please try again.")
                return
            used_fast = True
            info = f"{info}, Accurate failed, used Fast" if info else \
                "Accurate failed, used Fast"
        if on_screen and screen_context.suspect(text, len(audio) / config.SAMPLE_RATE):
            text, retried = self._retry_without_context(
                audio, text, " ".join(p for p in (base_prompt, vocabulary_prompt()) if p),
                transcriber)
            if retried:
                groq_used = False  # the offline model's text was kept
                info = f"{info}, retried without screen context" if info else \
                    "retried without screen context"
        transcribe_secs = time.time() - t0
        saved = _debug_save_audio(audio)
        if saved:
            info = f"{info}, {saved}" if info else saved
        last_trim = getattr(cloud_client, "last_trim", None)
        trim = getattr(last_trim, "secs", 0.0) if self._cloud_active() else 0.0
        if last_trim is not None:
            last_trim.secs = 0.0
        if info and trim:
            info += f", {trim:.1f}s silence trimmed"
        if not text.strip():
            text, borrowed = self._second_model(audio, size)
            if borrowed:
                info = f"{info}, Best heard nothing, used Canary" if info else \
                    "Best heard nothing, used Canary"

        raw = text
        # Symbol words ("underscore", "dot") first, before anything else
        # sees the text -- this fixes literal-word transcription
        # ("settings dot py") into the intended identifier
        # ("settings.py"), and doing it early means the grammar engine's
        # word-retention guard checks against the already-fused text
        # instead of expecting "dot" to survive verbatim.
        # Another language (languages.py): the rules below read English
        # words, so only the sentence end and the personal dictionary run.
        language = languages.text_code(self._cloud_active(), size)
        if language == "hi":
            # Hindi has its own rules (hindi_text), in the style chosen;
            # none of the English stages, then the dictionary.
            after_fillers = after_corrections = after_collapse = text
            text = hindi_text.convert(text, config.HINDI_STYLE)
            if model_manager.engine(size) == "maya" and not used_fast:
                text, note = self._check_numbers(audio, text)
                if note:
                    info = f"{info}, {note}" if info else note
            after_grammar = text
            grammar_secs = 0.0
            grammar_used_local = False
        elif language != "en":
            (text, after_fillers, after_corrections, after_collapse,
             grammar_secs) = self._other_language(text, language)
            after_grammar = text
            grammar_used_local = False
        else:
            text = apply_spoken_symbols(text)
            if config.ENABLE_NUMBER_FORMAT and config.CLEANUP_MODE == "cleaned_up":
                # Before grammar, which would turn ".1" into "0.1".
                text = restore_spoken_point(text)
            # Fillers first: "sorry, um, I mean" must become "sorry I mean"
            # before the correction triggers run.
            if config.CLEANUP_MODE == "cleaned_up":
                text = remove_fillers(text)
                after_fillers = text
                if config.ENABLE_SELF_CORRECTION:
                    text = apply_self_corrections(text)
                after_corrections = text
                text = fix_written_forms(collapse_repeats(text))
                after_collapse = text
                pre_grammar = text
                t0 = time.time()
                # Local only: while a former Cloud install still dictates
                # through the Worker (its model downloading), rules only.
                grammar_used_local = self._grammar_uses_local()
                if grammar_used_local:
                    text = grammar_engine.apply_first(after_fillers, text)
                grammar_secs = time.time() - t0
                after_grammar = text
                text = finish_sentence(text)
                if config.ENABLE_NUMBER_FORMAT:
                    # After grammar: its digit guard keeps numbers as heard,
                    # and this picks the written form with fixed rules.
                    text = format_numbers(text)
                if config.ENABLE_BULLETS:
                    listed = format_bullets(text)
                    if BULLET not in listed:
                        # The grammar model can fold spoken points into one
                        # sentence ("...three things: book the hall, send the
                        # invites, and order the food", Local, QA 2026-10-11).
                        # If the words as spoken were a list, keep the list.
                        spoken = finish_sentence(pre_grammar)
                        if config.ENABLE_NUMBER_FORMAT:
                            spoken = format_numbers(spoken)
                        spoken = format_bullets(spoken)
                        if BULLET in spoken:
                            listed = spoken
                    text = listed
                if config.ENABLE_ARTICLE_FIX:
                    # Last, after bullets: a spoken letter bullet ("A always
                    # sleep") is gone by now, and grammar has had its turn.
                    text = fix_articles(text)
            else:
                after_fillers = after_corrections = after_collapse = after_grammar = text
                grammar_secs = 0.0
                grammar_used_local = False

        text = apply_dictionary(text)
        self._record(
            audio,
            audio_info=info,
            context=on_screen,
            raw=raw,
            fillers=after_fillers,
            corrections=after_corrections,
            collapse=after_collapse,
            grammar=after_grammar,
            final=text,
            timing=f"transcribe {transcribe_secs:.1f}s, grammar {grammar_secs:.1f}s"
            + (f" [{config.GRAMMAR_MODEL_DIR}]" if grammar_secs else "")
            + (f" [grammar skipped: {grammar_engine.last_skip}]"
               if grammar_used_local and grammar_engine.last_skip else ""),
            **({"engine": "groq-own-key"} if groq_used else {}),
        )
        self._insert_final(text, press=press)

    # Which key was last said to be refused, and the day the limit was
    # last mentioned.
    _groq_refused_told = None
    _groq_limit_told = None
    _groq_near_told = None

    def _groq_on(self):
        """Whether dictation goes to the user's own Groq key first: on this
        PC, in English, with a key saved and switched on."""
        return (config.USE_OWN_GROQ_KEY and config.SPEECH_SERVICE == "us_english"
                and not self._cloud_active() and groq_direct.active())

    def _groq_transcribe(self, audio, context):
        """(text, screen text sent, why not). text is None when the offline
        model should take this dictation."""
        why = groq_direct.blocked()
        if why:
            return None, "", why
        try:
            # Silence is never sent: Whisper makes words up for it.
            end = cloud_client._speech_end(audio, config.SAMPLE_RATE)
            if end == 0:
                return None, "", "no speech found"
            screen = (context.get()
                      if context is not None and screen_context.enabled(True) else "")
            prompt = " ".join(
                p for p in (config.PUNCTUATION_PROMPT, vocabulary_prompt(), screen) if p)
            trimmed = cloud_client._trim_trailing_silence(
                audio, config.SAMPLE_RATE, speech_end=end)
            timeout = min(cloud_client._timeout(audio, config.SAMPLE_RATE),
                          config.GROQ_TIMEOUT_BASE + 0.1 * len(audio) / config.SAMPLE_RATE)
            text = groq_direct.transcribe(
                cloud_client._wav_bytes(trimmed, config.SAMPLE_RATE), prompt, timeout)
        except groq_direct.KeyRefused:
            if self._groq_refused_told != config.GROQ_KEY_DPAPI:
                self._groq_refused_told = config.GROQ_KEY_DPAPI
                self.tray.notify("Groq refused your key, so Talkative used the local "
                                 "model. Check the key in Settings, Speech.")
            return None, "", "key refused"
        except groq_direct.KeyLimited as exc:
            # Too many in one minute passes in seconds: nothing to tell.
            if exc.retry_after >= 60:
                self._tell_groq_limit()
            return None, "", "limit reached"
        except Exception as exc:  # noqa: BLE001
            # Only our own messages are logged: never anything that could
            # hold the request.
            why = (str(exc) if isinstance(exc, groq_direct.GroqError)
                   else type(exc).__name__)
            logging.getLogger(__name__).info("own Groq key not used: %s", why)
            return None, "", why
        limit = groq_direct.limit_state()
        if limit == "reached":
            self._tell_groq_limit()
        elif limit == "near" and self._groq_near_told != datetime.date.today():
            self._groq_near_told = datetime.date.today()
            left = groq_direct.left_today()
            self.tray.notify(f"Groq is close to today's limit: {left} "
                             f"{'request' if left == 1 else 'requests'} left. After that, "
                             "Talkative goes on with the local model.")
        if not text:
            return None, "", "empty answer"
        return text, screen, ""

    def _tell_groq_limit(self):
        """Once a day."""
        today = datetime.date.today()
        if self._groq_limit_told != today:
            self._groq_limit_told = today
            self.tray.notify("Your Groq limit is used up for now, so Talkative "
                             "is using the local model.")

    def _other_language(self, text, language):
        """Cleanup for a dictation in another language (languages.py):
        the sentence end only, since the local grammar model only knows
        English. Returns (text, after_fillers, after_corrections,
        after_collapse, grammar seconds) for the debug record."""
        before = text
        if config.CLEANUP_MODE == "cleaned_up":
            text = finish_sentence(text, english=False)
        return text, before, before, before, 0.0

    def _record(self, audio, **stages):
        """One dictation's stages to debug.log (if on) and, if the user
        turned on Send diagnostic data, to Talkative's server."""
        stages["audio"] = stages.pop("audio_info")
        _debug_log(**stages)
        # Sent by _report once the paste is done or refused, so the report
        # says what happened to the text (2026-10-28: a user's failed
        # pastes were invisible in their reports).
        self._job_report.value = (audio, self._cloud_active(), stages)

    def _report(self, outcome):
        """Send this dictation's diagnostic report (once) with `outcome`."""
        pending = getattr(self._job_report, "value", None)
        if pending is None:
            return
        self._job_report.value = None
        audio, cloud, stages = pending
        stages["paste"] = outcome
        diagnostics.send(audio, cloud, stages)

    def _fast_hindi(self, audio, size):
        """Hindi - Accurate failed on this recording: what Hindi - Fast hears
        in it, or None when it isn't there to try."""
        if self._cloud_active() or model_manager.engine(size) != "maya":
            return None
        model = self._fallback_transcriber(model_manager.MODELS["hindi_fast"]["size"])
        if model is None:
            return None
        try:
            return model.transcribe(audio, config.SAMPLE_RATE)
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).warning("Hindi - Fast couldn't transcribe either: %s", exc)
            return None

    _number_model = None

    def _ready_number_check(self, voice=None):
        """Keep Hindi - Fast loaded beside Hindi - Accurate, for
        _check_numbers, or let it go when it isn't wanted. Called only where
        no one is dictating: onnxruntime freezes the whole program for over
        a second while it opens a model, and a recording would lose that
        much speech (measured 2026-12-27)."""
        fast = model_manager.MODELS["hindi_fast"]["size"]
        size = getattr(voice or self.transcriber, "size", "")
        with self._fallback_lock:
            if (self._cloud_active() or model_manager.engine(size) != "maya"
                    or not model_manager.is_downloaded(fast)):
                self._number_model = None
                return
            need = model_manager.MODELS["hindi_fast"]["ram_mb"] + config.NUMBER_CHECK_SPARE_MB
            free = hardware.free_ram_mb()
            if (self._number_model is not None or self._recording
                    or not hardware.fits(config.NUMBER_CHECK_RAM_GB) or (free and free < need)):
                return
            try:
                self._number_model = make_transcriber(fast)
            except Exception as exc:  # noqa: BLE001
                logging.getLogger(__name__).warning("Hindi - Fast didn't load to check numbers: %s", exc)

    def _check_numbers(self, audio, text):
        """Hinglish text with its numbers as Hindi - Fast hears them
        (number_check.py). Returns (text, note for the log). Never loads the
        model itself and never loses the text."""
        model = self._number_model
        if model is None or not number_check.has_number(text):
            return text, ""
        if not model_manager.is_downloaded(model.size):  # deleted in Settings
            self._number_model = None
            return text, ""
        try:
            other = hindi_text.convert(model.transcribe(audio, config.SAMPLE_RATE),
                                       config.HINDI_STYLE)
            checked = number_check.agree(text, other)
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).warning("Numbers couldn't be checked: %s", exc)
            return text, ""
        return checked, "number corrected" if checked != text else "numbers checked"

    def _second_model(self, audio, size):
        """Best heard nothing: try Canary, if it is on the PC and types the
        language (Canary itself returns nothing for audio with no speech).
        Returns (text, whether it was used)."""
        canary = model_manager.MODELS["canary"]["size"]
        if (self._cloud_active() or getattr(self._job_blank, "value", False)
                or model_manager.engine(size) != "sherpa"
                or not languages.local_ok(config.SPEECH_SERVICE, canary)):
            return "", False
        model = self._fallback_transcriber(canary)
        if model is None:
            return "", False
        try:
            text = model.transcribe(audio, config.SAMPLE_RATE)
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).warning("Canary couldn't transcribe after Best: %s", exc)
            return "", False
        return text, bool(text.strip())

    def _retry_without_context(self, audio, text, prompt, transcriber):
        """A transcript made with screen context looked broken
        (screen_context.suspect): transcribe the same audio once more
        without it and keep whichever has more words. Returns (text,
        whether the retry's text was used). A failed retry keeps the
        first result -- it already counted as a success."""
        try:
            if self._cloud_active():
                again = self._cloud_transcribe(audio, prompt or None)
            else:
                # Parakeet's hotwords: the dictionary only, like the prompt.
                names = hotwords.terms(
                    config.DICTIONARY.values() if config.ENABLE_RECOGNITION_BIAS else ())
                again = transcriber.transcribe(audio, config.SAMPLE_RATE,
                                               initial_prompt=prompt or None,
                                               hotwords=names)
        except Exception as exc:
            logging.warning("Retry without screen context failed: %s", exc)
            return text, False
        if len((again or "").split()) > len((text or "").split()):
            return again, True
        return text, False

    def _cloud_transcribe(self, audio, prompt, keyterms=None):
        """Talkative Cloud transcription for an install still moving to
        Local (its model is downloading), that doesn't lose the dictation
        when Cloud is busy or unreachable: if the Local voice model is
        downloaded by now, that dictation is transcribed on this PC
        instead; without it, Cloud is retried twice (Groq's limit is per
        minute, so seconds later usually works) before giving up."""
        language = languages.code(True)
        try:
            return cloud_client.transcribe(audio, config.SAMPLE_RATE,
                                           initial_prompt=prompt, language=language)
        except Exception as exc:
            first_error = exc
        logging.warning("Cloud transcription failed (%s); falling back", first_error)
        # A model that can't type this language would type an English
        # guess, so Cloud is retried instead.
        local = (self._fallback_transcriber()
                 if languages.local_ok(config.SPEECH_SERVICE) else None)
        if local is not None:
            text = local.transcribe(audio, config.SAMPLE_RATE, initial_prompt=prompt,
                                    hotwords=keyterms)
            self.tray.notify("Cloud was busy, so this dictation was "
                             "transcribed on this PC instead.")
            return text
        if str(first_error) == cloud_client.CLOUD_ENDED_MESSAGE:
            raise first_error  # 410 after the cut-off: a retry can't help
        for delay in config.CLOUD_RETRY_DELAYS:
            time.sleep(delay)
            if not self._cloud_active():
                break
            try:
                text = cloud_client.transcribe(audio, config.SAMPLE_RATE,
                                               initial_prompt=prompt, language=language)
                return text
            except Exception as exc:
                logging.warning("Cloud retry failed (%s)", exc)
        raise first_error

    def _fallback_transcriber(self, size=None):
        """A second voice model, borrowed: the Local one for a Cloud-busy
        dictation, or Canary (`size`) when Best heard nothing. Loaded on
        first need and dropped again after FALLBACK_IDLE_SECONDS unused.
        None when it isn't downloaded or won't load, or while an update
        swaps it."""
        size = size or config.MODEL_SIZE
        if getattr(self._number_model, "size", None) == size:
            return self._number_model  # already there, checking numbers
        if self._swapping or not model_manager.is_downloaded(size):
            return None
        with self._fallback_lock:
            old = self._fallback
            built = getattr(old, "language", None)
            if (old is None or getattr(old, "size", size) != size
                    or (built and built != languages.code(False, size))):
                try:
                    self._fallback = make_transcriber(size)
                except Exception as exc:
                    logging.getLogger(__name__).warning("Second voice model failed to load: %s", exc)
                    return None
            model = self._fallback
            if self._fallback_timer is not None:
                self._fallback_timer.cancel()
            self._fallback_timer = threading.Timer(
                config.FALLBACK_IDLE_SECONDS, self._drop_fallback)
            self._fallback_timer.daemon = True
            self._fallback_timer.start()
        return model

    def _drop_fallback(self):
        import gc

        with self._fallback_lock:
            self._fallback = self._number_model = None
            if self._fallback_timer is not None:
                self._fallback_timer.cancel()
                self._fallback_timer = None
        gc.collect()  # release the model.bin mapping (updates move the files)

    def _insert_final(self, text, learn=True, press=None):
        if not text:
            if getattr(self._job_blank, "value", False):
                self._not_typed("No words were heard, so nothing was typed. If you "
                                "spoke, check that your microphone isn't muted.")
            else:
                self._not_typed("No words were heard, so nothing was typed.")
            return
        self._wait_for_turn()
        # Pressed again between the wait and the paste: nothing was typed,
        # wait for that dictation's release too.
        while not self._insert_at_target(text, learn, press):
            pass

    def _insert_at_target(self, text, learn, press):
        """One try at typing a dictation. False when the hotkey went down
        again before anything was typed; True when it is typed, or the user
        was told why not."""
        ignore_held = False
        if config.INSERT_MODE != "clipboard":
            held = self._wait_keys_up()
            # Ctrl alone doesn't spoil a Ctrl+V; any other key would.
            ignore_held = bool(held)
            if set(held) - {"Ctrl"}:
                copy_only(text)
                self._not_typed(f"{' and '.join(held)} stayed held down, so the text "
                                "is on the clipboard. Let go and press Ctrl+V.")
                return True
        # The user may have switched windows since letting go of the key:
        # paste where they dictated, then give them their window back
        # (paste_target.py; their choice, 2026-10-27).
        target = getattr(self._job_target, "value", None)
        back = None
        if config.INSERT_MODE != "clipboard":
            try:
                back = paste_target.bring_back(target)
            except paste_target.Lost as exc:
                logging.getLogger(__name__).info("paste target lost: %s", exc)
                copy_only(text)
                self._not_typed("The window you dictated into was closed or couldn't "
                                "be brought back, so the text is on the clipboard. "
                                "Click where it goes and press Ctrl+V.")
                return True
        try:
            return self._insert_here(text, learn, press, ignore_held) is not False
        finally:
            paste_target.return_to(back, target)

    def _still_in_target(self):
        """The window this dictation was spoken into, checked editable at
        the press, is the one in front. A target without its control is a
        window the user moved to while speaking (paste_target.at_release):
        never checked, so not trusted."""
        target = getattr(self._job_target, "value", None)
        try:
            return bool(target is not None and target.hwnd and target.control is not None
                        and paste_target._foreground() == target.hwnd)
        except Exception:
            return False

    def _insert_here(self, text, learn, press, ignore_held=False):
        """Returns False when a held key kept it from being typed (try
        again); anything else means done."""
        editable, why, kind = focus_check.focus_state()
        trusted = False
        if not editable and why in focus_check.UNSEEN and self._still_in_target():
            # UIA can't see the focused control, but the window the user
            # dictated into (checked editable at the press) is still in
            # front: a UIA glitch, not a move. Seen 2026-10-28 in Claude
            # Code's input box, repeatedly, until Talkative was restarted.
            # A warning so errors.log shows how often this happens.
            logging.warning("Focus check said %s (%s) in the dictation's own window; "
                            "pasting anyway", why, kind)
            editable = trusted = True
        if not editable:
            # Focus moved while it was processed: keep the words.
            copy_only(text)
            self._report(f"not typed: no text box ({why}: {kind})")
            self._not_typed("No text box was selected, so the text is on the "
                            "clipboard. Click where it goes and press Ctrl+V.")
            return

        take_back = 0
        hindi = config.SPEECH_SERVICE == "hindi"
        # Carrying on the last dictation's sentence (continuation.py). The
        # text before the cursor is read here only to check that what was
        # just typed is still there; it never leaves this PC.
        before = None
        # Not with Ctrl still down: its Backspaces would delete whole words.
        if (learn and press is not None and config.INSERT_MODE != "clipboard"
                and not ignore_held and continuation.joins(press, before := screen_context.capture(),
                                      text, languages.english(self._cloud_active()), hindi)):
            take_back = continuation.chars_to_delete()
            text = continuation.closers() + " " + (
                continuation.lowercase_joining(text) if hindi else
                continuation.lowercase_start(
                    text, before, languages.english(self._cloud_active())))
        if learn and press is not None and continuation.last_check:
            _debug_log(continuation=continuation.last_check)
            continuation.last_check = None
        # Typed into the middle of a sentence (a wrong word deleted, the
        # right one dictated): no capital, no full stop before the rest of
        # it. Read here, on this PC only; nothing is sent.
        space = None
        around = None
        if (learn and not take_back and config.FIT_TO_CURSOR
                and config.INSERT_MODE != "clipboard"):
            around = screen_context.around_caret()
            if around is not None:
                fitted, space = continuation.fit_to_cursor(
                    text, *around, english=languages.english(self._cloud_active()),
                    hindi=hindi)
                if fitted != text or space is not None:
                    _debug_log(cursor=f"{around[0][-20:]!r} | {around[1][:20]!r} -> {fitted!r}")
                text = fitted
            else:
                # Nothing fitted (no space added before a word typed after
                # a letter): the app doesn't expose the text at the caret.
                # Logged with the control, to find the app (Backlog
                # missing-space-app, 2026-11-22).
                _debug_log(cursor=f"caret text unavailable in {kind}, not fitted")
        result = insert_text(text, take_back=take_back, append_space=space,
                             **({"ignore_held": True} if ignore_held else {}))
        if result is not None and result.outcome != "clipboard":
            _debug_log(paste=result.line())
            if result.keys_held:
                return False
            if result.not_seen:
                # The text never appeared; insert_text left it on the clipboard.
                self._report("not typed: paste not seen")
                self._not_typed("Couldn't type it. It's on the clipboard: press Ctrl+V.")
                return
        if config.INSERT_MODE == "clipboard":
            self._report("copied (clipboard mode)")
        else:
            self._report(f"pasted into {kind}"
                         + (f" (focus check said {why}; same window, pasted anyway)"
                            if trusted else ""))
        if config.INSERT_MODE != "clipboard":
            appended = config.APPEND_SPACE if space is None else space
            continuation.note_paste(text + (" " if appended else ""))
        if learn and config.INSERT_MODE != "clipboard":
            fix_learning.watch(text, on_new=self._fixes_noticed)
        if config.ENABLE_HISTORY:
            history.add(text)
        updater.note_words(len(text.split()))
        usage_ping.note_dictation()
        if config.INSERT_MODE == "clipboard":
            self.tray.notify("Copied to clipboard. Press Ctrl+V to paste.")

    def _drop_online_leftovers(self):
        """Online processing was removed in 1.3.28: delete a saved own
        Sarvam key and switch a dropped language to English. Returns
        what to tell the user, once (run puts it in the setup window, or
        the tray)."""
        notes = []
        if config.OWN_KEY_DROPPED:
            try:
                settings.forget(settings.OWN_KEY_FIELDS)
                config.OWN_KEY_DROPPED = False
                notes.append("Your Sarvam key was removed: Talkative no longer "
                             "uses Sarvam.")
            except Exception:
                logging.warning("could not remove the saved own key", exc_info=True)
        if config.LANGUAGE_DROPPED:
            try:
                settings.save({"speech_service": config.SPEECH_SERVICE})
            except Exception:
                logging.warning("could not save speech_service", exc_info=True)
            notes.append(f"{config.LANGUAGE_DROPPED} needed online processing, which "
                         "Talkative no longer uses, so dictation is in English now.")
            config.LANGUAGE_DROPPED = ""
        return notes

    def _grammar_note(self):
        """Optimize Narration was on, but its model is a new one that isn't
        on this PC: say so once, instead of leaving it silently off."""
        if (not config.ENABLE_GRAMMAR_ENGINE or config.GRAMMAR_CHANGE_TOLD
                or config.GRAMMAR_PENDING_DOWNLOAD or grammar_engine.is_installed()
                or grammar_engine.old_model_dir() is None):
            return []
        config.GRAMMAR_CHANGE_TOLD = True
        try:
            settings.save({"grammar_change_told": True})
        except Exception:
            logging.warning("could not save grammar_change_told", exc_info=True)
        if not model_manager.grammar_offered(False):
            return ["Grammar check is off: its new model needs more memory than this PC has."]
        return ["Grammar check has a new model. Download it in Settings, then Speech."]

    def _fixes_noticed(self, pairs):
        heard, typed = pairs[0]
        more = f" (and {len(pairs) - 1} more)" if len(pairs) > 1 else ""
        self.tray.notify(
            f"You corrected “{heard}” to “{typed}”{more}. To fix it every time, "
            "add it in Settings → Auto Text.")

    def _sync_autostart(self, told=False):
        """Windows' start-up list follows the setting -- except in the Store
        version when the user (or a policy) switched Talkative off in
        Windows' own Startup apps list: the app may not undo that, so the
        setting follows Windows instead, and if the user just turned it on
        (`told`), they're told where to do it."""
        result = sync_autostart()
        if result in (BLOCKED_BY_USER, BLOCKED_BY_POLICY) and config.START_WITH_WINDOWS:
            config.START_WITH_WINDOWS = False
            try:
                settings.save({"start_with_windows": False})
            except Exception:
                logging.warning("could not save start_with_windows", exc_info=True)
            if told:
                self.tray.notify(BLOCKED_MESSAGE)

    def run(self):
        self._sync_autostart()
        try_it_now.controller = SimpleNamespace(
            get=lambda: self.recorder.device, set=self._set_input_device)
        notes = self._drop_online_leftovers() + self._grammar_note()
        if self._cloud_active():
            # Saved before 1.3.28: the setup window says what changed.
            self._enter_cloud_mode(notes)
            grammar_engine.unload()
        else:
            upgrading = bool(config.ONBOARDING_DONE and self._old_size
                             and not model_manager.is_downloaded(config.MODEL_SIZE))
            if notes and not upgrading:  # else the setup window says it
                self.tray.notify(" ".join(notes))
            if not config.ONBOARDING_DONE:
                # A new install: the setup window downloads this PC's model
                # (or, on a reinstall that kept it, just finishes setup).
                self.tray.set_loading("setting up speech on this PC...")
                self._start_setup("first")
            elif model_manager.is_downloaded(config.MODEL_SIZE):
                self._load_model_async()
                # Separate thread: the grammar engine must never delay
                # dictation readiness; until (unless) it loads, cleaned_up
                # mode is rules-only.
                threading.Thread(target=self._load_grammar, daemon=True).start()
            elif self._old_size:
                self.tray.set_loading("loading the speech model...")
                self._start_upgrade(self._old_size, notes)
                threading.Thread(target=self._load_grammar, daemon=True).start()
            else:
                # The model was deleted: Settings > Speech downloads one.
                self._no_model = True
                self.tray.set_loading("no model: open Settings, then Speech")
        usage_ping.start()
        # Local setup's background grammar download, if Talkative was
        # closed before it finished.
        if config.GRAMMAR_PENDING_DOWNLOAD and config.ENABLE_GRAMMAR_ENGINE:
            grammar_engine.download_in_background()
        updater.start_background_check(self.updater_controller())
        # A minute in, so it never competes with startup or the first
        # dictation; see temp_cleanup.py for why the folders pile up.
        cleanup = threading.Timer(60, temp_cleanup.sweep)
        cleanup.daemon = True
        cleanup.start()
        feedback.start_background_check(
            on_reply=lambda text: self.tray.notify(
                text if len(text) <= 200 else text[:197] + "…",
                title="Sumit replied",
            )
        )
        threading.Thread(target=self._watch_microphones, daemon=True).start()
        # Hindi - Accurate files copied in by hand: checked once, off the UI.
        threading.Thread(
            target=model_manager.adopt,
            args=(model_manager.MODELS["hindi_accurate"]["size"],), daemon=True).start()
        self._start_listener()
        self.tray.run_detached()

        # Sleep shows up as this loop's 0.2 s nap taking far longer by the
        # wall clock. (A clock change can look the same; a needless reset
        # is harmless.)
        last = time.time()
        try:
            while self._running:
                time.sleep(0.2)
                now = time.time()
                if abs(now - last) > config.RESUME_GAP_SECONDS:
                    try:
                        self._on_resume()
                    except Exception:
                        logging.getLogger(__name__).exception("resume reset failed")
                last = now
                try:
                    self._check_lost_release()
                except Exception:
                    logging.getLogger(__name__).exception("lost-release check failed")
                try:
                    self._check_live_mic()
                except Exception:
                    logging.getLogger(__name__).exception("live microphone check failed")
        except KeyboardInterrupt:
            pass

    def quit(self):
        self._running = False
        file_window.shutdown()
        self._mic_event.set()
        if self._listener:
            self._listener.stop()
        self.recorder.close()
