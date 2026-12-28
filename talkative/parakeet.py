"""
The Best voice model, run with sherpa-onnx (int8 conversions by that
project): NVIDIA's Parakeet Unified EN 0.6B for English since 1.4.0 (NVIDIA
Open Model License; why: tools/accent_study/RESULTS.md, 2026-12-28), and
Parakeet TDT 0.6B v3 (CC-BY-4.0) before it and for Italian, Portuguese and
Dutch. `unified` says which one is loaded. Neither has a Whisper-style prompt; instead the personal dictionary and the capitalised
words on screen go in as hotwords for each dictation (beam search, score
2.0: names spelled right 51% -> 66%, ordinary speech unchanged).

Same transcribe() shape as transcriber.Transcriber, so the rest of the
pipeline can't tell them apart (transcriber.make picks one).
"""

import ctypes
import logging
from pathlib import Path

import numpy as np

from . import hardware, speech_pieces

ENCODER = "encoder.int8.onnx"
DECODER = "decoder.int8.onnx"
JOINER = "joiner.int8.onnx"
WEIGHTS = "encoder.int8.weights"  # only Unified has its weights apart
TOKENS = "tokens.txt"
BPE_VOCAB = "bpe.vocab"

HOTWORDS_SCORE = 2.0
# v3 once returned nothing for a tightly cut 3.6 s clip; the same clip
# with a little silence each side transcribed fine. Padding every clip
# costs accuracy (10.4% vs 8.3%), so only an empty result is retried.
RETRY_PAD_SECONDS = 0.25
# Without it, beam search skips whole sentences after a pause (sherpa-onnx
# #4084): 24 dictations of 30 to 45 s lost 401 words, 23 with it and the
# corrected model file (tools/accent_study/RESULTS.md, 2026-12-28). Unified:
# 106 -> 25 of 2,108 words lost in dictations of 1 to 3 minutes.
LENGTH_REWARD = "0.5"
# Longer dictations are cut in the middle of pauses: ten of 60 to 176 s lost
# 36 of 2,108 words whole and 23 cut up, in less time.
LONG_SECONDS = 50
MAX_PIECE_SECONDS = 40
# A word or two on its own: silence beyond this much at each end is cut off
# when no more than SHORT_SECONDS were spoken (220 -> 238 of 346 right).
SHORT_SECONDS = 1.0
SHORT_KEEP_SECONDS = 0.2
# Unified wants the opposite: silence added (RETRY_PAD_SECONDS). When nothing
# comes back, the recording as it is, then trimmed (360 -> 423 of 527 right,
# 67 -> 4 empty).
# The encoder refuses input with no frames at all; nothing anyone says
# fits in a tenth of a second, so shorter audio is simply "no words".
MIN_SECONDS = 0.1


def write_bpe_vocab(model_dir):
    """Hotwords need the model's BPE vocabulary, which the download
    doesn't include. It is tokens.txt ("piece id") rewritten as
    "piece<TAB>-id": SentencePiece BPE scores pieces by merge order."""
    d = Path(model_dir)
    lines = []
    for line in (d / TOKENS).read_text(encoding="utf-8").splitlines():
        piece, _, num = line.rpartition(" ")
        if piece and num.lstrip("-").isdigit():
            lines.append(f"{piece}\t{-int(num)}")
    tmp = d / (BPE_VOCAB + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(d / BPE_VOCAB)


def _plain_path(path):
    """`path` in plain letters (Windows' short name for it when needed), or ""
    when it has none. sherpa-onnx opens the vocabulary file by its ANSI name
    and ends the whole program when that fails: a user name with other
    letters in it was enough (2026-12-28)."""
    path = str(path)
    if not path.isascii():
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(path, buf, len(buf))
        path = buf.value if 0 < n < len(buf) else ""
    return path if path.isascii() else ""


# What the model writes when it can't make out a very short recording, or
# hears nothing at all (user report 2026-12-25: a quick word or two came out
# as "Yeah."). Checked again with silence around it, see _second_look.
_GUESSES = {"yeah", "okay", "ok", "oh", "mm", "mm-hmm", "mhm", "uh-huh", "um", "uh"}
GUESS_PADS = (0.25, 0.5, 1.0)
# What it writes for noise with nobody speaking.
_NOISE = {"thank you", "thanks", "you", "bye"}


def _is_noise(text):
    return " ".join(text.lower().strip(" .,!?").split()) in _NOISE


def _is_guess(text):
    """Only such words, once or repeated ("Yeah. Yeah.")."""
    words = [w.strip(".,!?").lower() for w in text.split()]
    return bool(words) and all(w in _GUESSES for w in words)


class ParakeetTranscriber:
    """One recognizer for the life of the model; a stream per dictation."""

    device = "cpu"
    unified = False  # Parakeet Unified, not TDT v3
    hears_names = True  # hotwords can be used (_plain_path)

    def __init__(self, model_dir):
        import sherpa_onnx

        d = Path(model_dir)
        if not (d / BPE_VOCAB).exists():
            write_bpe_vocab(d)
        vocab = _plain_path(d / BPE_VOCAB)
        self.hears_names = bool(vocab)
        if not vocab:
            logging.info("Parakeet: no plain path to the model, names on screen are not used")
        self._rec = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(d / ENCODER),
            decoder=str(d / DECODER),
            joiner=str(d / JOINER),
            tokens=str(d / TOKENS),
            model_type="nemo_transducer",
            num_threads=hardware.cpu_threads(),
            decoding_method="modified_beam_search",
            hotwords_score=HOTWORDS_SCORE,
            **({"modeling_unit": "bpe", "bpe_vocab": vocab} if vocab else {}),
        )
        self.unified = (d / WEIGHTS).exists()
        # Half a second of silence: runs the whole model once, so a broken
        # install fails here (at load) rather than on the first dictation.
        self._decode(np.zeros(8000, dtype=np.float32), 16000, None)

    def _decode(self, audio, sample_rate, hotwords):
        stream = self._rec.create_stream(hotwords) if hotwords else self._rec.create_stream()
        stream.set_option("length_reward", LENGTH_REWARD)
        stream.accept_waveform(sample_rate, audio)
        self._rec.decode_stream(stream)
        return stream.result.text

    def transcribe(self, audio, sample_rate=16000, initial_prompt=None, hotwords=None):
        """initial_prompt is accepted for the shared signature and not used
        (Parakeet has no prompt); hotwords is a list of words or phrases
        to listen for (names, the user's own terms)."""
        if audio is None or audio.size < sample_rate * MIN_SECONDS:
            return ""
        audio = np.ascontiguousarray(audio, dtype=np.float32).reshape(-1)
        if audio.size > LONG_SECONDS * sample_rate:
            texts = [self.transcribe(p, sample_rate, hotwords=hotwords) for p in
                     speech_pieces.word_pieces(audio, sample_rate, MAX_PIECE_SECONDS)]
            return " ".join(t for t in texts if t)
        words = (" ".join(str(h).split()) for h in (hotwords or ()) if self.hears_names)
        hot = "\n".join(w for w in words if w) or None
        pad = np.zeros(int(sample_rate * RETRY_PAD_SECONDS), dtype=np.float32)
        padded = np.concatenate([pad, audio, pad])
        span = speech_pieces.said_span(audio, sample_rate)
        tries = [audio, padded]
        if span and span[1] - span[0] <= SHORT_SECONDS * sample_rate:
            keep = int(SHORT_KEEP_SECONDS * sample_rate)
            trimmed = np.ascontiguousarray(audio[max(0, span[0] - keep):span[1] + keep])
            if self.unified:
                tries = [padded, audio, trimmed]
            else:
                audio = trimmed
                tries = [audio, np.concatenate([pad, audio, pad])]
        for n, attempt in enumerate(tries):
            text = self._decode(attempt, sample_rate, hot)
            if text.strip():
                if n:
                    logging.info("Parakeet: empty result, attempt %d used", n + 1)
                break
        if _is_guess(text):
            text = self._second_look(audio, sample_rate)
        elif _is_noise(text) and not speech_pieces.has_speech(audio, sample_rate):
            logging.info("Parakeet: text for a recording without speech dropped")
            return ""
        # A lone "." is not a dictation.
        return text.strip() if any(c.isalnum() for c in text) else ""

    def _second_look(self, audio, sample_rate):
        """The result was a lone "Yeah." or similar: said, or guessed? A real one
        comes back the same however much silence is put around it. Without
        hotwords, which can be what caused the guess."""
        from faster_whisper.vad import get_speech_timestamps

        if sample_rate == 16000 and not get_speech_timestamps(audio):
            logging.info("Parakeet: guess on a recording without speech dropped")
            return ""
        again = []
        for seconds in GUESS_PADS:
            pad = np.zeros(int(sample_rate * seconds), dtype=np.float32)
            again.append(self._decode(np.concatenate([pad, audio, pad]), sample_rate, None).strip())
        same = [t for t in again if _is_guess(t)]
        if len(same) >= 2:
            return max(same, key=same.count)
        logging.info("Parakeet: guess replaced after a second look")
        return next((t for t in again if t and not _is_guess(t)), "")
