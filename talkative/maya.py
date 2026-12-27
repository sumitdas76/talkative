"""
Maya Transcribe (maya-research/maya-transcribe, Apache-2.0, a fine-tune of
Qwen3-ASR-0.6B), converted to GGUF and quantised to 8 bit: the Hindi -
Accurate voice model. Same interface as SravaaniTranscriber.

It runs in llama.cpp's llama-server (llama_engine.py, shared with
"S1-mini"), one hidden process per loaded model, on 127.0.0.1 behind a
random key. The audio goes to that process and nowhere else; nothing is
written to disk and the server keeps no log.

It is a language model that reads audio, so it can run away or repeat
itself. Such a piece is refused (MayaError) rather than typed; the app then
tries the Fast model.
"""

import base64
import io
import logging
import wave
import weakref
from pathlib import Path

import numpy as np

from . import hardware, llama_engine, model_manager, speech_pieces
from .hindi_text import breaks
from .hindi_text.script import to_devanagari
from .sravaani import PAUSE_SECONDS

MODEL = "maya-q8.gguf"
MMPROJ = "mmproj-q8.gguf"
# Beside the model: Apache 2.0 asks that changed files say they were changed.
CHANGES_FILE = "CHANGES.txt"
CHANGES = ("Maya Transcribe (maya-research/maya-transcribe, Apache License 2.0): "
           "converted to GGUF and quantised to 8 bit. See LICENSE and NOTICE.\n")

# "mixed" keeps English words in English letters; hindi_text does the rest.
STYLE = "mixed"
RATE = 16000
# The model hears at most 30 s at once.
MAX_PIECE_SECONDS = 24
MIN_SECONDS = 0.1
LOAD_SECONDS = 90

_log = logging.getLogger(__name__)


class MayaError(RuntimeError):
    """Maya couldn't give text that can be typed."""


def download(folder, files, base_url, cancel=None):
    """Blocking (call from a worker thread). The engine, then every file of
    `files` ({name: sha256}) from base_url, each checked; only then is the
    folder marked verified."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / model_manager.VERIFIED_MARKER).unlink(missing_ok=True)
    with llama_engine.needed(folder.name):
        llama_engine.ensure(cancel)
        for name, sha256 in files.items():
            if not (folder / name).is_file() and not base_url:
                raise MayaError("This model can't be downloaded yet.")
            llama_engine.fetch(f"{base_url.rstrip('/')}/{name}", folder / name, sha256,
                               cancel, "Hindi model")
    mark_verified(folder)


def mark_verified(folder):
    folder = Path(folder)
    (folder / CHANGES_FILE).write_text(CHANGES, encoding="utf-8")
    (folder / model_manager.VERIFIED_MARKER).write_text("maya-q8\n", encoding="utf-8")


def wrong_output(text, seconds):
    """Why this can't be what was said in `seconds` of audio, or None: far
    more words than anyone speaks, or the same words over and over."""
    words = text.split()
    if len(words) > 12 + 6 * seconds or len(text) > 60 + 40 * seconds:
        return "too long for the recording"
    low = [w.strip(".,?!" + chr(0x964)).lower() for w in words]
    for size in range(1, 9):
        # One word ten times running (a phone number may repeat a digit);
        # a phrase five times.
        need = 10 if size == 1 else 5
        same = 0
        for i in range(size, len(low)):
            same = same + 1 if low[i] == low[i - size] else 0
            if same >= size * (need - 1):
                return "repeats itself"
    return None


def _wav(audio):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", ""))
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


class MayaTranscriber:
    """One server for the life of the model; it stops when this object goes."""

    device = "cpu"

    def __init__(self, model_dir):
        self._dir = Path(model_dir)
        self._server = llama_engine.Server()
        self._marker = "<__media__>"
        weakref.finalize(self, self._server.stop)
        if not self._start():
            raise MayaError("The Hindi - Accurate model couldn't start.")

    def close(self):
        self._server.stop()

    def _start(self):
        def ready():
            self._marker = self._server.call("/props", timeout=10).get(
                "media_marker", "<__media__>")
            # A second of silence runs the whole model once.
            self._ask(np.zeros(RATE, dtype=np.float32), timeout=60)

        return self._server.start(
            ["-m", str(self._dir / MODEL), "--mmproj", str(self._dir / MMPROJ),
             "-t", str(hardware.cpu_threads()), "-c", "2048", "-np", "1",
             "--cache-ram", "0"],
            ready, timeout=LOAD_SECONDS)

    def _ask(self, audio, timeout=None):
        seconds = audio.size / RATE
        return self._server.call("/completion", {
            "prompt": {
                "prompt_string": f"<|im_start|>system\nstyle: {STYLE}<|im_end|>\n"
                                 f"<|im_start|>user\n{self._marker}<|im_end|>\n"
                                 "<|im_start|>assistant\nlanguage Hindi<asr_text>",
                "multimodal_data": [base64.b64encode(_wav(audio)).decode()]},
            "n_predict": min(800, int(32 + 28 * seconds)), "temperature": 0, "seed": 1,
            "cache_prompt": False, "stop": ["<|im_end|>"],
        }, timeout or 20 + 2 * seconds)

    def _piece(self, audio):
        """One piece's text. A server that has died is started once more."""
        for attempt in (0, 1):
            try:
                reply = self._ask(audio)
                text = reply["content"].strip()
            except (OSError, ValueError, KeyError) as exc:
                dead = self._server.died()
                if not dead:
                    self._server.stop()  # stuck: don't leave the next one waiting
                if attempt or not dead or not self._start():
                    raise MayaError(f"no answer ({type(exc).__name__})") from exc
                _log.warning("The Hindi engine had stopped; started it again")
                continue
            why = ("cut off" if reply.get("stop_type") == "limit" or reply.get("truncated")
                   else wrong_output(text, audio.size / RATE))
            if why:
                raise MayaError(f"output rejected: {why}")
            return text

    def transcribe(self, audio, sample_rate=RATE, initial_prompt=None, hotwords=None):
        if audio is None or audio.size < sample_rate * MIN_SECONDS:
            return ""
        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        if sample_rate != RATE:
            at = np.arange(0, audio.size, sample_rate / RATE)
            audio = np.interp(at, np.arange(audio.size), audio).astype(np.float32)
        # Silence makes it invent words.
        if not speech_pieces.has_speech(audio, RATE):
            return ""
        parts = speech_pieces.pieces(audio, RATE, MAX_PIECE_SECONDS)
        if len(parts) > 1:
            parts = [p for p in parts if speech_pieces.has_speech(p, RATE)]
        if not self._server.loaded() and not self._start():
            raise MayaError("the engine couldn't start")
        words, paused = [], set()
        for part in parts:
            if part.size < RATE * MIN_SECONDS:
                continue
            text, marked = breaks.own_marks(to_devanagari(self._piece(part)))
            silences, speech = speech_pieces.pauses(part, RATE, PAUSE_SECONDS)
            paused |= {len(words) + i for i in marked | breaks.near(text, silences, speech)}
            words += text.split()
            # pieces are cut in the longest pause
            if words and len(parts) > 1:
                paused.add(len(words) - 1)
        return breaks.Paused(" ".join(words), paused)
