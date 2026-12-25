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
"""

from pathlib import Path

import numpy as np

from . import hardware

ENCODER = "encoder.int8.onnx"
DECODER = "decoder.int8.onnx"
TOKENS = "tokens.txt"

MAX_PIECE_SECONDS = 25
# Nothing anyone says fits in a tenth of a second.
MIN_SECONDS = 0.1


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
        from .cloud_client import _has_speech, _pieces

        audio = np.ascontiguousarray(audio, dtype=np.float32).reshape(-1)
        # Canary always writes something, even for silence (sherpa-onnx
        # replaces an immediate end-of-text): never decode a recording with
        # no speech in it.
        if not _has_speech(audio, sample_rate):
            return ""
        texts = [self._decode(np.ascontiguousarray(p), sample_rate)
                 for p in _pieces(audio, sample_rate, MAX_PIECE_SECONDS)]
        # A silent piece comes back as a lone "."
        return " ".join(t for t in texts if any(c.isalnum() for c in t))
