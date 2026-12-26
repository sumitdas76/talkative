"""
SraVaani 1.0 (SPIRE Lab and ARTPARK, IISc; MIT; int8 ONNX conversion), the
Fast Hindi voice model, run with onnxruntime and numpy.

The model folder holds encoder.int8.onnx and decoder_joint.onnx. The mel
front end's numbers (mel.npz) and the token list (pieces.json) ship with
Talkative in data/hindi. Like Canary it takes no prompt and no hotwords, so
both arguments are accepted and ignored.

Its decoder says which frame each token came from, so the pauses after words
cost nothing to find: the transcript carries them (hindi_text.breaks.Paused)
for the full stops.

It drops whole phrases from long audio, so anything over 16 s is cut in
pauses and transcribed piece by piece.
"""

import itertools
import json
import re
from pathlib import Path

import numpy as np

from . import hardware, speech_pieces
from .hindi_text.breaks import Paused
from .hindi_text.script import to_devanagari

ENCODER = "encoder.int8.onnx"
DECODER = "decoder_joint.onnx"
DATA_DIR = Path(__file__).resolve().parent / "data" / "hindi"

RATE = 16000
MAX_PIECE_SECONDS = 16
# Nothing anyone says fits in a tenth of a second.
MIN_SECONDS = 0.1

_DURATIONS = 5          # the joint's last outputs: how many frames to move on
_MAX_PER_FRAME = 10     # tokens without moving on, before forcing a move
_STATE = 640

# A silence this long after a word counts as a pause.
PAUSE_SECONDS = 0.35


def _read_ahead(path):
    """Bring a model file into Windows' file cache. onnxruntime holds
    Python's lock while it opens a session, reading included: from a slow
    disk (60 MB/s) that froze the whole app, windows and hotkeys, for 10 to
    15 s (user report 2026-12-26). Reading here first lets the rest run."""
    with open(path, "rb", buffering=0) as f:
        block = bytearray(4 * 2**20)
        while f.readinto(block):
            pass


class SravaaniTranscriber:
    """One pair of sessions for the life of the model."""

    device = "cpu"

    def __init__(self, model_dir):
        import onnxruntime as ort

        d = Path(model_dir)
        with np.load(DATA_DIR / "mel.npz") as z:
            self._window = z["window"].astype(np.float32)
            self._filters = z["fb"]
            self._mel_params = json.loads(str(z["params"]))
        self._pieces = json.loads((DATA_DIR / "pieces.json").read_text(encoding="utf-8"))
        self._blank = len(self._pieces)

        _read_ahead(d / ENCODER)
        options = ort.SessionOptions()
        options.intra_op_num_threads = hardware.cpu_threads()
        self._encoder = ort.InferenceSession(
            str(d / ENCODER), options, providers=["CPUExecutionProvider"])
        # The decoder runs once per token on tiny tensors: threads only cost.
        single = ort.SessionOptions()
        single.intra_op_num_threads = 1
        self._decoder = ort.InferenceSession(
            str(d / DECODER), single, providers=["CPUExecutionProvider"])
        self._enc_in = [i.name for i in self._encoder.get_inputs()]
        self._dec_in = [i.name for i in self._decoder.get_inputs()]
        # A second of silence runs the whole model once, so a broken install
        # fails here (at load) rather than on the first dictation.
        self._decode(np.zeros(RATE, dtype=np.float32))

    def _mel(self, audio):
        p = self._mel_params
        n, hop, win = int(p["n_fft"]), int(p["hop_length"]), int(p["win_length"])
        x = np.concatenate([audio[:1], audio[1:] - p["preemph"] * audio[:-1]]).astype(np.float32)
        x = np.pad(x, n // 2)
        window = np.zeros(n, np.float32)
        window[(n - win) // 2:(n - win) // 2 + win] = self._window
        frames = np.lib.stride_tricks.sliding_window_view(x, n)[::hop] * window
        power = np.abs(np.fft.rfft(frames, axis=1)).astype(np.float32) ** p["mag_power"]
        mel = np.log(self._filters @ power.T + p["log_zero_guard_value"])
        length = len(audio) // hop
        used = mel[:, :length]
        mel = (mel - used.mean(1, keepdims=True)) / (
            used.std(1, ddof=1, keepdims=True) + p["CONSTANT"])
        mel[:, length:] = p["pad_value"]
        return mel[None].astype(np.float32), np.array([length], np.int64)

    def _decode(self, audio, times=None):
        """The text of `audio`. `times`, if given, receives (seconds, token
        text) for every token.""" 
        features, length = self._mel(audio)
        encoded, frames = self._encoder.run(
            None, {self._enc_in[0]: features, self._enc_in[1]: length})[:2]
        h = c = np.zeros((1, 1, _STATE), np.float32)
        last, tokens, t = self._blank, [], 0
        one = np.ones(1, np.int32)
        while t < int(frames[0]):
            added, skip = 0, 0
            while skip == 0 and added < _MAX_PER_FRAME:
                feed = (encoded[:, :, t:t + 1], np.array([[last]], np.int32), one, h, c)
                logits, _, h2, c2 = self._decoder.run(None, dict(zip(self._dec_in, feed)))
                logits = logits.reshape(-1)
                token = int(logits[:-_DURATIONS].argmax())
                skip = int(logits[-_DURATIONS:].argmax())
                if token != self._blank:
                    tokens.append(token)
                    if times is not None:
                        times.append((t * len(audio) / RATE / int(frames[0]), self._pieces[token]))
                    h, c, last = h2, c2, token
                added, t = added + 1, t + skip
            if added == _MAX_PER_FRAME:
                t += 1
        text = "".join(self._pieces[i] for i in tokens).replace(chr(0x2581), " ")
        return re.sub(r"\s+", " ", text).strip()

    def transcribe(self, audio, sample_rate=RATE, initial_prompt=None, hotwords=None):
        if audio is None or audio.size < sample_rate * MIN_SECONDS:
            return ""
        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        if sample_rate != RATE:
            at = np.arange(0, audio.size, sample_rate / RATE)
            audio = np.interp(at, np.arange(audio.size), audio).astype(np.float32)
        # Never decode a recording with no speech in it.
        if not speech_pieces.has_speech(audio, RATE):
            return ""
        texts, times, offset = [], [], 0.0
        for piece in speech_pieces.pieces(audio, RATE, MAX_PIECE_SECONDS):
            if piece.size >= RATE * MIN_SECONDS:
                heard = []
                texts.append(self._decode(piece, heard))
                times += [(offset + at, token) for at, token in heard]
            offset += piece.size / RATE
        text = to_devanagari(" ".join(t for t in texts if t))
        words = _word_times(times)
        if len(words) != len(text.split()):
            return text
        silences = [(a["end"] / RATE, b["start"] / RATE) for a, b in
                    itertools.pairwise(speech_pieces._speech_spans(audio, RATE))]
        return Paused(text, pause_after(words, silences))


def _word_times(tokens):
    """[first, last] second of each word, from (second, token text) pairs."""
    words, fresh = [], True
    for at, token in tokens:
        if token.startswith(chr(0x2581)):
            fresh = True
        if not token.replace(chr(0x2581), "").strip():
            continue
        if fresh:
            words.append([at, at])
            fresh = False
        else:
            words[-1][1] = at
    return words


def pause_after(words, silences):
    """Indexes of the words followed by a pause. `words` are [first, last]
    seconds; `silences` are (start, end) seconds without speech."""
    return {i for i, ((_, last), (first, _)) in enumerate(itertools.pairwise(words))
            if any(end - start >= PAUSE_SECONDS and start < first + 0.15 and end > last - 0.05
                   for start, end in silences)}
