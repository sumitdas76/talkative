"""
Speech detection and piece cutting shared by the voice models.

has_speech() reuses cloud_client's Silero VAD gate, so there is one
definition of "someone spoke". pieces() is for models that lose words on long
audio (SraVaani drops whole phrases past about 16 s): every cut goes in the
longest pause of the allowed window, the pieces add up to exactly the input
(nothing dropped, nothing repeated), and no tiny last piece is left over.
"""

import itertools

import numpy as np

# The shortest piece a cut may leave, at either end. A 0.1 s sliver makes a
# model invent a word (tools/hindi_study/PART1_AUDIO.md).
MIN_PIECE_SECONDS = 2.0
# Where no pause is found: the quietest window of this length is cut.
_QUIET_SECONDS = 0.3


def has_speech(audio, sample_rate):
    """False only when Silero VAD finds no speech anywhere in `audio`."""
    from .cloud_client import _has_speech

    return _has_speech(audio, sample_rate)


def _speech_spans(audio, sample_rate):
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        return get_speech_timestamps(
            audio, VadOptions(min_silence_duration_ms=100, speech_pad_ms=0),
            sampling_rate=sample_rate)
    except Exception:  # noqa: BLE001  (no VAD: cut at the quietest point instead)
        return []


def _cut_point(window, sample_rate, lo, hi):
    """Sample index in [lo, hi] to cut `window` at: the middle of the longest
    pause, else the middle of the quietest short stretch."""
    spans = _speech_spans(window, sample_rate)
    gaps = [(b["start"] - a["end"], (a["end"] + b["start"]) // 2)
            for a, b in itertools.pairwise(spans)]
    gaps = [g for g in gaps if lo <= g[1] <= hi]
    if gaps:
        return max(gaps)[1]
    size = int(_QUIET_SECONDS * sample_rate)
    starts = range(max(0, lo - size // 2), max(lo - size // 2 + 1, hi - size // 2),
                   max(1, size // 4))
    best = min(starts, key=lambda i: float(np.mean(window[i:i + size] ** 2)))
    return min(hi, max(lo, best + size // 2))


def pieces(audio, sample_rate, max_seconds):
    """`audio` as a list of pieces of at most `max_seconds` each."""
    limit = int(max_seconds * sample_rate)
    tail = int(min(MIN_PIECE_SECONDS, max_seconds / 4) * sample_rate)
    out = []
    while audio.size > limit:
        hi = min(limit, audio.size - tail)
        lo = min(limit // 2, hi)
        cut = _cut_point(audio[:limit], sample_rate, lo, hi)
        out.append(audio[:cut])
        audio = audio[cut:]
    out.append(audio)
    return out
