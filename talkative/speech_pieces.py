"""
Speech detection and piece cutting shared by the voice models.

has_speech() and speech_end() are the Silero VAD gate, so there is one
definition of "someone spoke". word_pieces() cuts long audio between words
(Best). pieces() is for models that lose words on long audio (SraVaani
drops whole phrases past about 16 s, Canary sentences in 25 s): every cut goes in the longest pause of
the allowed window, the pieces add up to exactly the input (nothing dropped,
nothing repeated), and no tiny last piece is left over.
"""

import itertools

import numpy as np

# The shortest piece a cut may leave, at either end. A 0.1 s sliver makes a
# model invent a word (tools/hindi_study/PART1_AUDIO.md).
MIN_PIECE_SECONDS = 2.0
# Where no pause is found: the quietest window of this length is cut.
_QUIET_SECONDS = 0.3


def speech_end(audio, sample_rate):
    """Sample index where the last speech in `audio` ends (Silero VAD,
    which already pads each segment by 400 ms), 0 when there is no speech,
    or None when VAD itself failed."""
    if audio is None or audio.size == 0:
        return 0
    try:
        from faster_whisper.vad import get_speech_timestamps
        ts = get_speech_timestamps(audio, sampling_rate=sample_rate)
    except Exception:
        return None
    return ts[-1]["end"] if ts else 0


def has_speech(audio, sample_rate):
    """False only when Silero VAD finds no speech anywhere in `audio`.

    Groq's Whisper invents text for a press with nothing said ("Thank
    you.", and with a bias prompt whole prompt-flavored sentences like
    "So, I'll show you how to do it." or "dot com"), and its
    verbose_json no_speech_prob is always 0 (measured 2026-09-26), so the
    Worker can't filter it. Local mode never has this problem because
    faster-whisper's vad_filter runs this same Silero model first; run it
    here too and don't send silence at all. Measured: 6/6 silent/noise/
    hum/click clips rejected, 40/40 spoken clips kept (incl. one-word
    "Yes." and speech at 3% volume), ~5 ms per call. Only gates -- speech
    audio is sent unchanged. Any VAD failure sends the audio as before.
    """
    return speech_end(audio, sample_rate) != 0


def word_pieces(audio, sample_rate, max_seconds):
    """`audio` cut into pieces no longer than `max_seconds`, in the middle
    of a pause between words where possible (Silero VAD, 300 ms minimum
    silence), hard cuts only through speech with no pause at all."""
    limit = max_seconds * sample_rate
    if audio.size <= limit:
        return [audio]
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        segments = get_speech_timestamps(
            audio, VadOptions(min_silence_duration_ms=300, speech_pad_ms=0),
            sampling_rate=sample_rate)
    except Exception:
        segments = []
    cuts, piece_start, prev_end = [], 0, None
    for seg in segments:
        if seg["end"] - piece_start > limit and prev_end is not None and prev_end > piece_start:
            cut = (prev_end + seg["start"]) // 2
            cuts.append(cut)
            piece_start = cut
        prev_end = seg["end"]
    out, prev = [], 0
    for cut in cuts + [audio.size]:
        piece = audio[prev:cut]
        while piece.size > limit:
            out.append(piece[:limit])
            piece = piece[limit:]
        if piece.size:
            out.append(piece)
        prev = cut
    return out


def _speech_spans(audio, sample_rate):
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        return get_speech_timestamps(
            audio, VadOptions(min_silence_duration_ms=100, speech_pad_ms=0),
            sampling_rate=sample_rate)
    except Exception:  # noqa: BLE001  (no VAD: cut at the quietest point instead)
        return []


def said_span(audio, sample_rate):
    """(start, end) sample index of the first and last speech in `audio`, or
    None when there is none."""
    spans = _speech_spans(audio, sample_rate)
    return (spans[0]["start"], spans[-1]["end"]) if spans else None


def pauses(audio, sample_rate, min_seconds):
    """([(seconds of speech before it, its length) for each silence of at
    least `min_seconds` between words], seconds of speech in all)."""
    spans = [(s["start"] / sample_rate, s["end"] / sample_rate)
             for s in _speech_spans(audio, sample_rate)]
    out, said = [], 0.0
    for (start, end), (following, _) in itertools.pairwise(spans):
        said += end - start
        if following - end >= min_seconds:
            out.append((said, following - end))
    return out, said + (spans[-1][1] - spans[-1][0] if spans else 0.0)


def speech_runs(audio, sample_rate, min_gap_seconds):
    """[(start, end) sample index] of the speech in `audio`, silences shorter
    than `min_gap_seconds` counted as part of it."""
    runs = []
    for span in _speech_spans(audio, sample_rate):
        if runs and span["start"] - runs[-1][1] < min_gap_seconds * sample_rate:
            runs[-1][1] = span["end"]
        else:
            runs.append([span["start"], span["end"]])
    return [tuple(r) for r in runs]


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
