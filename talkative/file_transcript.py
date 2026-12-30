"""
A file's sound, cut at pauses, each piece to the voice model:
[(start, end, text)] in seconds from the start of the file.

The text stays as spoken: the personal dictionary and the number format only.
No fillers, corrections, bullets or grammar, which would change words nobody
has reread.

A piece's text is shared out over its stretches of speech, so no segment
runs across a long pause. (Cutting the audio there too raised word errors
from 16.8% to 19.5% on lecture clips: tools/accent_study/file_pauses.py.)
"""

import numpy as np

from . import config, speech_pieces
from .dictionary import apply_dictionary
from .numbers import format_numbers, restore_spoken_point

RATE = 16000
MAX_PIECE_SECONDS = 20
PAUSE_SECONDS = 0.7
# How far, in characters, a split moves to fall after punctuation.
_SENTENCE_PULL, _CLAUSE_PULL = 20, 8
_SENTENCE_END = tuple(".?!" + chr(0x964) + chr(0x965))


class Cancelled(Exception):
    """.segments is what was done before Cancel."""

    def __init__(self, segments):
        super().__init__("Cancelled")
        self.segments = segments


def polish_english(text):
    """The default `polish`; format_numbers knows English only, so pass
    apply_dictionary for another language."""
    if config.ENABLE_NUMBER_FORMAT and config.CLEANUP_MODE == "cleaned_up":
        text = format_numbers(restore_spoken_point(text))
    return apply_dictionary(text)


def pieces(chunks, max_seconds=MAX_PIECE_SECONDS):
    """A stream of 16 kHz blocks as (first sample, piece): the same cuts
    speech_pieces.pieces would make on the whole file, holding one piece."""
    limit = int(max_seconds * RATE)
    tail = int(min(speech_pieces.MIN_PIECE_SECONDS, max_seconds / 4) * RATE)
    held, size, start = [], 0, 0
    for chunk in chunks:
        held.append(chunk)
        size += chunk.size
        if size < limit + tail:
            continue
        audio = np.concatenate(held)
        while audio.size >= limit + tail:
            piece = speech_pieces.pieces(audio[:limit + tail], RATE, max_seconds)[0]
            yield start, piece.copy()
            start += piece.size
            audio = audio[piece.size:]
        held, size = [audio.copy()], audio.size
    if size:
        for piece in speech_pieces.pieces(np.concatenate(held), RATE, max_seconds):
            yield start, piece
            start += piece.size


def over_speech(text, runs):
    """`text` shared over [(start, end)] stretches of speech by their length,
    cut between words and after punctuation where one is near:
    [(start, end, text)]."""
    words = text.split()
    total = sum(end - start for start, end in runs)
    if len(runs) < 2 or not total:
        return [(runs[0][0], runs[-1][1], text)]
    ends = []  # characters up to and including word i
    for word in words:
        ends.append((ends[-1] + 1 if ends else 0) + len(word))

    def cost(i, target):
        at = ends[i - 1] if i else 0
        last = words[i - 1] if i else ""
        pull = (_SENTENCE_PULL if last.endswith(_SENTENCE_END)
                else _CLAUSE_PULL if last.endswith((",", ";", ":")) else 0)
        return abs(at - target) - pull

    out, taken, said = [], 0, 0
    for n, (start, end) in enumerate(runs):
        said += end - start
        upto = (len(words) if n == len(runs) - 1 else
                min(range(taken, len(words) + 1),
                    key=lambda i: cost(i, ends[-1] * said / total)))
        if upto > taken:
            out.append((start, end, " ".join(words[taken:upto])))
            taken = upto
    return out


def transcribe(chunks, transcriber, *, duration=0.0, max_seconds=MAX_PIECE_SECONDS,
               hotwords=None, polish=polish_english, progress=None, cancelled=None,
               between=None):
    """chunks: 16 kHz mono float32 blocks (media_file). transcriber: anything
    with parakeet.py's transcribe().

    progress(seconds done, seconds in all) after each piece; cancelled() true
    raises Cancelled; between() is called between two pieces and may wait, so
    a dictation goes first."""
    out = []

    def stop_if_cancelled():
        if cancelled and cancelled():
            raise Cancelled(out)

    stop_if_cancelled()
    for n, (start, audio) in enumerate(pieces(chunks, max_seconds)):
        if n and between:
            between()
        stop_if_cancelled()
        if speech_pieces.has_speech(audio, RATE):
            text = transcriber.transcribe(audio, RATE, hotwords=hotwords)
            # Before any strip(): SraVaani's text carries its pauses.
            text = polish(text).strip() if text else ""
            if text:
                runs = speech_pieces.speech_runs(audio, RATE, PAUSE_SECONDS)
                out.extend(((start + a) / RATE, (start + b) / RATE, part)
                           for a, b, part in over_speech(text, runs or [(0, audio.size)]))
        if progress:
            done = (start + audio.size) / RATE
            progress(done, max(duration, done))
    stop_if_cancelled()
    return out
