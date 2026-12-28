"""
Canary 180M Flash (NVIDIA, CC-BY-4.0; int8 conversion by the sherpa-onnx
project), the Local voice model, run with sherpa-onnx.

Measured on 59 real clips (tools/light_models/RESULTS.md, 2026-12-20):
9.9% word errors in about half a second, 153 MB compressed (207 MB of
files). It has no prompt and no hotwords, so both arguments are accepted
and ignored; the personal dictionary still applies to the text afterwards.

It is made for audio up to about 30 s: whole 45-60 s recordings lost words
and took far longer. Longer dictations are cut in the middle of pauses and
transcribed piece by piece.

Two weak spots, both measured on Indian voices (tools/accent_study/RESULTS.md,
2026-12-28): a word or two on its own is heard better with a little silence
around it (247 -> 270 of 386 right), and about one recording in 400 sends the
model into an endless repeat ("Ohhhhh", "nineteen, nineteen, ..."), which took
22 s for a 23 s recording and typed the repeats.
"""

import logging
import re
import threading
from pathlib import Path

import numpy as np

from . import hardware, speech_pieces

ENCODER = "encoder.int8.onnx"
DECODER = "decoder.int8.onnx"
TOKENS = "tokens.txt"

# Whole sentences go missing in longer pieces: 20 dictations of 1 to 3 minutes
# lost 91 of 4,177 words in pieces of 25 s, 63 in pieces of 15 s cut at the
# longest pause, in three quarters of the time (2026-12-28).
MAX_PIECE_SECONDS = 15
# Nothing anyone says fits in a tenth of a second.
MIN_SECONDS = 0.1
# Silence added at each end when no more than SHORT_SECONDS were spoken.
# Longer speech is no better for it.
SHORT_SECONDS = 1.5
PAD_SECONDS = 0.25
# When the model gets stuck: pieces of this length are tried instead.
RECUT_SECONDS = 10
# A piece longer than that has WAIT_MIN_SECONDS, or half its own length, before
# it counts as stuck. Normal is about a tenth of its length.
WAIT_MIN_SECONDS = 5

# Eight or more of the same in a row; nobody dictates that.
_REPEATS = re.compile(r"(.{1,30}?)\1{7,}", re.DOTALL)


def _stuck(text):
    return bool(_REPEATS.search(text))


def _collapse(text):
    """One of whatever the model repeated: "Ohhhhhhhh" -> "Oh"."""
    return _REPEATS.sub(r"\1", text).strip(" ,")


def _word_count(text):
    return sum(any(c.isalnum() for c in w) for w in text.split())


class CanaryTranscriber:
    """One recognizer for the life of the model; a stream per piece."""

    device = "cpu"

    def __init__(self, model_dir, language="en"):
        import sherpa_onnx

        d = Path(model_dir)
        self._rec = sherpa_onnx.OfflineRecognizer.from_nemo_canary(
            encoder=str(d / ENCODER),
            decoder=str(d / DECODER),
            tokens=str(d / TOKENS),
            src_lang=language,
            tgt_lang=language,
            num_threads=hardware.cpu_threads(),
        )
        # Half a second of silence: runs the whole model once, so a broken
        # install fails here (at load) rather than on the first dictation.
        self._decode(np.zeros(8000, dtype=np.float32), 16000)

    def _decode(self, audio, sample_rate):
        stream = self._rec.create_stream()
        stream.accept_waveform(sample_rate, audio)
        self._rec.decode_stream(stream)
        return stream.result.text.strip()

    def transcribe(self, audio, sample_rate=16000, initial_prompt=None, hotwords=None):
        if audio is None or audio.size < sample_rate * MIN_SECONDS:
            return ""
        audio = np.ascontiguousarray(audio, dtype=np.float32).reshape(-1)
        # Canary always writes something, even for silence (sherpa-onnx
        # replaces an immediate end-of-text): never decode a recording with
        # no speech in it.
        if not speech_pieces.has_speech(audio, sample_rate):
            return ""
        span = speech_pieces.said_span(audio, sample_rate)
        if span and span[1] - span[0] <= SHORT_SECONDS * sample_rate:
            audio = self._padded(audio, sample_rate)
        texts = [self._piece(np.ascontiguousarray(p), sample_rate)
                 for p in speech_pieces.pieces(audio, sample_rate, MAX_PIECE_SECONDS)]
        # A silent piece comes back as a lone "."
        return " ".join(t for t in texts if any(c.isalnum() for c in t))

    @staticmethod
    def _padded(audio, sample_rate):
        pad = np.zeros(int(sample_rate * PAD_SECONDS), dtype=np.float32)
        return np.concatenate([pad, audio, pad])

    def _in_time(self, audio, sample_rate):
        """The text of a long piece, or None when the model is still at it
        after far too long. sherpa-onnx can't be told to stop, so it is left
        to finish in the background (20 s or so) and its text is dropped."""
        done, out = threading.Event(), []

        def work():
            try:
                out.append(self._decode(audio, sample_rate))
            except Exception as exc:  # noqa: BLE001  (raised below, where it was asked for)
                out.append(exc)
            finally:
                done.set()

        threading.Thread(target=work, daemon=True).start()
        if not done.wait(max(WAIT_MIN_SECONDS, audio.size / sample_rate / 2)):
            return None
        if isinstance(out[0], Exception):
            raise out[0]
        return out[0]

    def _piece(self, audio, sample_rate):
        """One piece, tried another way when the model gets stuck on it."""
        if audio.size <= RECUT_SECONDS * sample_rate:
            text = self._decode(audio, sample_rate)
            if not _stuck(text):
                return text
            again = self._decode(self._padded(audio, sample_rate), sample_rate)
            fixed = not _stuck(again) and _word_count(again) > 0
            logging.info("Canary: repeats, %s", "padded retry used" if fixed else "collapsed")
            return again if fixed else _collapse(text)
        text = self._in_time(audio, sample_rate)
        # Stuck, or a lone "." or "Oh." for ten seconds and more of speech.
        if text is not None and not _stuck(text) and (
                _word_count(text) >= 3 or not speech_pieces.has_speech(audio, sample_rate)):
            return text
        parts = [self._piece(np.ascontiguousarray(p), sample_rate)
                 for p in speech_pieces.pieces(audio, sample_rate, RECUT_SECONDS)]
        again = " ".join(p for p in parts if _word_count(p))
        logging.info("Canary: stuck on %.0f s of audio, cut up and tried again",
                     audio.size / sample_rate)
        first = _collapse(text or "")
        return again if _word_count(again) >= _word_count(first) else first
