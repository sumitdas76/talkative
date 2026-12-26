import os
import sys

# PyInstaller's --windowed build has no console attached, so sys.stdout/
# stderr are None rather than a real stream. Anything that tries to write
# to them (e.g. huggingface_hub's tqdm-based download progress bars,
# hit live 2026-09-19 via grammar_engine.download() -- "'NoneType' object
# has no attribute 'write'") crashes immediately. Only from-source runs
# have a real console, which is why this went unnoticed until the frozen
# EXE actually exercised that code path.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

# From source, Windows groups the app's windows under python(w).exe and
# shows Python's icon in the taskbar (user report 2026-10-23: "the icon of
# Talkative in my taskbar has changed"). An app ID of its own makes the
# taskbar use the window icon (app_icon.set_window_icon) instead. The
# frozen EXE has its own icon resource and doesn't need this.
if not getattr(sys, "frozen", False):
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SumitDas.Talkative")
    except Exception:
        pass

from talkative import error_log, single_instance
from talkative.app import TalkativeApp


def transcribe_file(audio_path, out_path):
    """Release QA (D54): `Talkative.exe --transcribe-file <16 kHz mono WAV> <out.txt>`
    loads the chosen Local voice model and writes what it hears, so a
    missing DLL in the frozen EXE (sherpa-onnx, CTranslate2) shows up as a
    failure instead of only when someone dictates. No window, no hotkey,
    no network beyond what loading a downloaded model needs (none)."""
    import wave

    import numpy as np

    from talkative import config, model_manager, settings
    from talkative.transcriber import make

    applied = settings.load_into_config()
    config.MODEL_SIZE = model_manager.choose_voice_model(
        applied, config.MODEL_SIZE, service=config.SPEECH_SERVICE)
    try:
        with wave.open(audio_path, "rb") as w:
            if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
                raise ValueError("not a 16 kHz mono 16-bit WAV")
            audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        text = make(config.MODEL_SIZE).transcribe(audio)
        result, code = f"{config.MODEL_SIZE}\n{text}\n", 0
    except Exception as exc:
        result, code = f"{config.MODEL_SIZE}\nERROR {type(exc).__name__}: {exc}\n", 1
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(result)
    os._exit(code)


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--transcribe-file":
        transcribe_file(sys.argv[2], sys.argv[3])
    # Before anything else starts (hotkey hook, tray icon, mic): a second
    # copy would dictate every key press twice.
    if not single_instance.acquire():
        single_instance.tell_already_running()
        os._exit(0)
    error_log.install()
    app = TalkativeApp()
    app.run()
    # Tray -> Quit returns here, but normal interpreter shutdown can hang
    # forever: garbage-collecting a Tk PhotoImage (Settings' checkbox
    # glyphs) calls into the Tk interpreter owned by overlay_thread's
    # daemon thread, which is already frozen -- both EXE processes stayed
    # in Task Manager after Quit (py-spy, 2026-09-26: stuck in
    # ImageTk.PhotoImage.__del__). Everything worth keeping (settings,
    # debug.log) is written as it happens, so skip finalization, as the
    # updater's exit already does.
    os._exit(0)


if __name__ == "__main__":
    main()
