"""Cloud processing mode (see config.PROCESSING_MODE).

Sends the two model-backed pipeline stages -- speech-to-text and grammar
cleanup -- to a Cloudflare Worker (cloud/worker.js) instead of running them
on-device, so the local app never loads faster-whisper or the grammar
engine. Every request carries this install's anonymous id (X-Install-Id,
see feedback.install_id()) so the Worker can enforce a per-install daily
quota -- the shared secret alone is not real protection once it ships
inside a public EXE (see worker.js's module docstring for the full
reasoning); the quota plus Workers AI's own free-tier daily cap are what
actually bound cost/abuse.

Stdlib only, explicit timeouts, and the same graceful-degradation
contract each function's local counterpart already has. Unlike
updater.py/feedback.py, requests reuse open HTTPS connections (see _post).
"""

import base64
import http.client
import io
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import wave

import numpy as np

from . import config, feedback, grammar_engine, groq_direct, sarvam_direct

CLOUD_BUSY_MESSAGE = "Cloud is busy right now -- please try again in a bit."


def _headers(content_type):
    return {
        "Content-Type": content_type,
        # Cloudflare's default edge bot rules 403 Python's stock urllib
        # User-Agent before the request ever reaches the Worker -- same
        # issue already worked around in feedback.py for FormSubmit.
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0.0.0 Safari/537.36"),
        "X-Shared-Secret": config.CLOUD_SHARED_SECRET,
        "X-Install-Id": feedback.install_id(),
    }


# Reused HTTPS connections (2026-10-13). urllib opens a new connection --
# TCP + TLS handshake -- for every request, and Cloudflare often serves
# India from Singapore/Tokyo/Hong Kong rather than Mumbai (all evening on
# 2026-10-11, and mornings too), where each handshake costs ~0.2 s or more:
# measured 386 ms per request on a new connection vs 173 ms reused (SIN).
# A dictation makes two requests, and warm() opens one while the user is
# still speaking. Idle connections are pooled (not one shared one) so two
# overlapping dictations never wait on each other.
_pool = []
_pool_lock = threading.Lock()
_POOL_MAX = 2
_RETRYABLE = (http.client.RemoteDisconnected, http.client.BadStatusLine,
              http.client.CannotSendRequest, ConnectionResetError,
              ConnectionAbortedError, BrokenPipeError)


def _target():
    """(host, port, base path) for direct connections, or None to go
    through urllib: a non-HTTPS endpoint, or a system proxy -- urllib
    honours Windows' proxy settings, http.client doesn't."""
    u = urllib.parse.urlsplit(config.CLOUD_ENDPOINT_URL)
    if u.scheme != "https" or not u.hostname:
        return None
    try:
        if urllib.request.getproxies().get("https"):
            return None
    except Exception:
        return None
    return u.hostname, u.port or 443, u.path.rstrip("/")


def _take(host, port, timeout):
    """An idle pooled connection to host:port that hasn't sat longer than
    CLOUD_CONN_MAX_IDLE, or a new (not yet connected) one. Returns
    (conn, reused)."""
    now = time.monotonic()
    with _pool_lock:
        while _pool:
            conn, last = _pool.pop()
            if (conn.host, conn.port) == (host, port) and now - last < config.CLOUD_CONN_MAX_IDLE:
                conn.timeout = timeout
                if conn.sock is not None:
                    conn.sock.settimeout(timeout)
                return conn, conn.sock is not None
            conn.close()
    return http.client.HTTPSConnection(host, port, timeout=timeout), False


def _give_back(conn):
    with _pool_lock:
        if len(_pool) < _POOL_MAX:
            _pool.append((conn, time.monotonic()))
            return
    conn.close()


def warm():
    """Open a connection ahead of the next request (called when the hotkey
    goes down in Cloud mode), so the handshake happens while the user
    speaks. Never raises. Returns False if Cloud couldn't be reached (the
    app then says so while the user is still speaking), else True -- also
    when nothing was tested (a pooled connection, or a system proxy).
    With the user's own Groq key, Groq is warmed; the Worker only if Groq
    can't be reached (it's the fallback). With the user's Sarvam key and
    Indian English or Hindi, Sarvam is warmed first; Hindi has no fallback,
    so nothing else is warmed for it (its own failure says why)."""
    service = config.SPEECH_SERVICE
    if service == "hindi" and sarvam_direct.saved():
        sarvam_direct.warm()
        return True
    if service == "indian_english" and sarvam_direct.active() and sarvam_direct.warm():
        return True
    if groq_direct.active() and groq_direct.warm():
        return True
    try:
        target = _target()
        if target is None:
            return True
        host, port, _ = target
        conn, reused = _take(host, port, config.CLOUD_WARM_TIMEOUT)
        if not reused:
            conn.connect()
        _give_back(conn)
        return True
    except Exception:
        return False


def _post(route, body, headers, timeout):
    """POST to the Worker -> (status, response bytes). Raises on network
    failure. A reused connection the server has quietly closed fails on
    first use; that one is retried once on a new connection."""
    target = _target()
    if target is None:
        url = config.CLOUD_ENDPOINT_URL.rstrip("/") + route
        req = urllib.request.Request(url, data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()
    host, port, base = target
    for attempt in (0, 1):
        conn, reused = _take(host, port, timeout) if attempt == 0 else (
            http.client.HTTPSConnection(host, port, timeout=timeout), False)
        try:
            conn.request("POST", base + route, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
        except _RETRYABLE:
            conn.close()
            if reused:
                continue
            raise
        except Exception:
            conn.close()
            raise
        if resp.will_close:
            conn.close()
        else:
            _give_back(conn)
        return resp.status, data


# Seconds of trailing silence the last transcribe() on this thread cut off,
# for debug.log (app._process_audio_inner).
last_trim = threading.local()
# The last transcribe() on this thread: .via (which recognizer answered:
# "groq", "own-key", "workers-ai-...").
last_stt = threading.local()

def _pieces(audio, sample_rate, max_seconds):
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


def _speech_end(audio, sample_rate):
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


def _trim_trailing_silence(audio, sample_rate, speech_end=None, pad_ms=200,
                           min_keep_secs=0.3):
    """Drop trailing silence from `audio` before sending it to Cloud.

    Groq's hosted whisper-large-v3-turbo (like Whisper-family models
    generally) reliably hallucinates a stock closing phrase -- "Thank
    you." was the one observed live, 2026-09-19, 5-for-5 reproducible --
    when fed trailing silence, a known artifact of training on captioned
    video data. faster-whisper's own vad_filter already prevents this in
    Local mode; Cloud had no equivalent, so it's done here instead,
    client-side, before the audio ever leaves this device.

    Cuts after the last speech Silero VAD finds, plus `pad_ms`. Until
    1.3.16 this was a fixed loudness threshold (RMS 0.01), which cut real
    speech whenever the microphone was quiet: on the 59 human recordings
    at a tenth of the volume, 39 lost words at the end, up to 4.8 s of
    speech (user report 2026-10-15/20: sentences typed only 60-70%).
    VAD doesn't care about volume. Leaves `audio` unchanged when VAD
    fails or trimming would leave next to nothing.
    """
    if audio is None or audio.size == 0:
        return audio
    if speech_end is None:
        speech_end = _speech_end(audio, sample_rate)
    if not speech_end:
        return audio
    cutoff = min(audio.size, speech_end + int(sample_rate * pad_ms / 1000))
    if cutoff < sample_rate * min_keep_secs:
        return audio
    return audio[:cutoff]


def _has_speech(audio, sample_rate):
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
    return _speech_end(audio, sample_rate) != 0


def _wav_bytes(audio, sample_rate):
    """float32 numpy array in [-1, 1] -> 16-bit PCM WAV bytes, via the
    stdlib wave module (no new dependency needed)."""
    pcm = np.clip(audio, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


class SarvamUnavailable(RuntimeError):
    """A Hindi dictation Sarvam couldn't take. Its text is the reason for
    the user. Never retried on Groq: it can't write Hindi faithfully."""


def transcribe(audio, sample_rate, initial_prompt=None, indian_english=False,
               language="en", hindi=False, keyterms=None):
    """Same contract as Transcriber.transcribe(): returns the transcript
    string, raises on failure (the app.py call site already handles that
    the same way it handles a local transcription failure).
    `indian_english` (config.SPEECH_SERVICE) uses Groq's whisper-large-v3
    instead of turbo, on the user's own key or the Worker.
    `language` is the Whisper code (languages.code()); English for both
    accents.
    `hindi` (languages.sarvam_only): the user's own Sarvam key only, in
    config.HINDI_STYLE; raises SarvamUnavailable when that fails. Indian
    English tries Sarvam first when sarvam_direct.active(), then the routes
    below. `keyterms` (sarvam_direct.keyterms) bias Sarvam to names."""
    last_stt.via = ""
    end = _speech_end(audio, sample_rate)
    if end == 0:
        return ""
    trimmed = _trim_trailing_silence(audio, sample_rate, speech_end=end)
    last_trim.secs = (audio.size - trimmed.size) / sample_rate
    audio = trimmed
    if hindi:
        text = _hindi(audio, sample_rate, keyterms)
        last_stt.via = "sarvam"
        return text
    indian = indian_english and language == "en"
    if indian and sarvam_direct.active():
        text = _own_sarvam(lambda: sarvam_direct.transcribe(
            audio, sample_rate, "indian_english", "transcribe", keyterms,
            _timeout(audio, sample_rate)))
        if text is not None:
            last_stt.via = "sarvam"
            return text
    if groq_direct.active():
        model = groq_direct.INDIAN_STT_MODEL if indian else groq_direct.STT_MODEL
        text = _own_key(lambda: groq_direct.transcribe(
            _wav_bytes(audio, sample_rate), initial_prompt, _timeout(audio, sample_rate),
            language, model=model))
        if text is not None:
            last_stt.via = "own-key"
            return text
    result = _transcribe_once(audio, sample_rate, initial_prompt, language=language,
                              indian=indian)
    last_stt.via = result.get("via", "")
    return str(result.get("text", "")).strip()


# Set when Groq refused the user's own key; app.py shows it once per run
# (take_key_notice) so they know Talkative Cloud is being used instead.
_key_notice = {"pending": False, "shown": False}


# The same for Sarvam on Indian English: the reason, once per run.
_sarvam_notice = {"pending": "", "shown": False}


def take_key_notice():
    """A message for the user if their own Groq key was refused, or their
    Sarvam key refused or out of credit, since the last call and they
    haven't been told this run, else None."""
    if _key_notice["pending"] and not _key_notice["shown"]:
        _key_notice["pending"], _key_notice["shown"] = False, True
        return ("Groq refused your own key, so Talkative Cloud is being used. "
                "Check the key in Settings > Speech.")
    if _sarvam_notice["pending"] and not _sarvam_notice["shown"]:
        why = _sarvam_notice["pending"]
        _sarvam_notice["pending"], _sarvam_notice["shown"] = "", True
        instead = "your own Groq key is" if groq_direct.active() else "Talkative Cloud is"
        return f"{why}, so {instead} being used for Indian English."
    return None


def _own_sarvam(call):
    """Run one request on the user's own Sarvam key (Indian English).
    Returns its result, or None when it failed (the caller then uses the
    other routes). Never raises; never logs the key."""
    try:
        return call()
    except sarvam_direct.KeyRefused as exc:
        _sarvam_notice["pending"] = "Sarvam refused your key"
        logging.warning("Own Sarvam key: %s; using Groq", exc)
    except sarvam_direct.NoCredit as exc:
        _sarvam_notice["pending"] = "Your Sarvam credit is used up"
        logging.warning("Own Sarvam key: %s; using Groq", exc)
    except sarvam_direct.SarvamError as exc:
        logging.warning("Own Sarvam key: %s; using Groq", exc)
    except Exception as exc:
        logging.warning("Own Sarvam key: can't reach Sarvam (%s); using Groq",
                        type(exc).__name__)
    return None


def _hindi(audio, sample_rate, keyterms):
    """A Hindi dictation on the user's Sarvam key, or SarvamUnavailable."""
    if not sarvam_direct.saved():
        raise SarvamUnavailable("Hindi needs your own Sarvam key (Settings).")
    try:
        return sarvam_direct.transcribe(audio, sample_rate, "hindi", config.HINDI_STYLE,
                                        keyterms, _timeout(audio, sample_rate))
    except sarvam_direct.KeyRefused:
        why = "Sarvam refused your key."
    except sarvam_direct.NoCredit:
        why = "Your Sarvam credit is used up."
    except sarvam_direct.KeyLimited:
        why = "Sarvam is busy on your key right now."
    except sarvam_direct.SarvamError as exc:
        logging.warning("Own Sarvam key, Hindi: %s", exc)
        why = "Sarvam had a problem with that one."
    except Exception as exc:
        logging.warning("Own Sarvam key, Hindi: can't reach Sarvam (%s)",
                        type(exc).__name__)
        why = "Couldn't reach Sarvam. Check your internet connection."
    raise SarvamUnavailable(why)


def _own_key(call):
    """Run one request on the user's own Groq key. Returns its result, or
    None when it failed (the caller then uses Talkative Cloud). Never
    raises; never logs the key (exceptions here don't contain it)."""
    try:
        return call()
    except groq_direct.KeyRefused as exc:
        _key_notice["pending"] = True
        logging.warning("Own Groq key: %s; using Talkative Cloud", exc)
    except groq_direct.GroqError as exc:
        logging.warning("Own Groq key: %s; using Talkative Cloud", exc)
    except Exception as exc:
        logging.warning("Own Groq key: can't reach Groq (%s); using Talkative Cloud",
                        type(exc).__name__)
    return None


def _timeout(audio, sample_rate):
    # A stalled request used to wait 30 s before Talkative fell back (seen
    # live: 44.8 s with nothing typed yet). Groq answers in well under a
    # second; uploading a long recording on a slow link takes longer, so
    # the wait grows with its length.
    return min(30.0, config.CLOUD_TIMEOUT_BASE + 0.25 * len(audio) / sample_rate)


def friendly_error(exc):
    """Why a Cloud transcription failed, in words for the user."""
    text = str(exc)
    if isinstance(exc, SarvamUnavailable):
        return text
    if text == CLOUD_BUSY_MESSAGE:
        return "Talkative Cloud is busy right now."
    if text.startswith("Cloud transcription failed: HTTP"):
        return "Talkative Cloud had a problem with that one."
    if "timed out" in text.lower() or isinstance(exc, TimeoutError):
        return "Talkative Cloud took too long to answer."
    return "Couldn't reach Talkative Cloud. Check your internet connection."


def _transcribe_once(audio, sample_rate, initial_prompt, language="en", indian=False):
    """One /transcribe request -> the Worker's JSON. Raises on failure."""
    body = _wav_bytes(audio, sample_rate)
    headers = _headers("audio/wav")
    if language != "en":
        headers["X-Language"] = language
    if indian:
        headers["X-Stt-Model"] = "whisper-large-v3"
    if initial_prompt:
        # The bias prompt (sentence style + personal-dictionary vocabulary,
        # or developer mode's literal-symbol style) reaches Groq's `prompt`
        # field via the Worker. Base64 because headers must be ASCII and
        # dictionary words needn't be. Until 2026-09-25 this was accepted
        # and silently dropped, so Cloud mode never got any biasing. Too
        # long, the end is kept: it may hold the text before the cursor
        # (screen_context.py), which matters most, and Whisper keeps the
        # end of an over-long prompt too.
        headers["X-Prompt-B64"] = base64.b64encode(
            initial_prompt[-800:].encode("utf-8")).decode("ascii")
    timeout = _timeout(audio, sample_rate)
    status, data = _post("/transcribe", body, headers, timeout=timeout)
    if status == 429:
        raise RuntimeError(CLOUD_BUSY_MESSAGE)
    if status != 200:
        raise RuntimeError(f"Cloud transcription failed: HTTP {status}")
    return json.loads(data.decode("utf-8"))


def grammar_apply(text, language="en", strict=False):
    """Same contract as grammar_engine.apply(): on any failure or guard
    rejection, return `text` unchanged -- cleanup must never break
    dictation. The deterministic guards (grammar_engine.validate) run here client-side (the
    Worker's model output is trusted no more than the local model's).
    `strict`: the local engine's tighter leash (the cleanup tap)."""
    if not text:
        return text
    out = (_own_key(lambda: groq_direct.grammar(text, language=language))
           if groq_direct.active() else None)
    if out is not None:
        return (out if grammar_engine.validate(text, out, strict=strict, language=language)
                else text)
    try:
        body = json.dumps({"text": text}).encode("utf-8")
        headers = _headers("application/json")
        if language != "en":
            headers["X-Language"] = language
        status, data = _post("/grammar", body, headers, timeout=20)
        if status != 200:
            return text
        result = json.loads(data.decode("utf-8"))
        out = str(result.get("text", "")).strip()
    except Exception:
        return text
    if not grammar_engine.validate(text, out, strict=strict, language=language):
        return text
    return out


class RewriteFailed(RuntimeError):
    """A rewrite couldn't be done; str() is the reason, for the user."""


def rewrite(text, instruction):
    """The model's reply for rewriting `text` as `instruction` asks
    (rewrite.py checks it). The user's own Groq key first, then the
    Worker's /rewrite route. No Workers AI fallback: its small model
    can't follow instructions well enough. Raises RewriteFailed."""
    if groq_direct.active():
        out = _own_key(lambda: groq_direct.rewrite(text, instruction))
        if out is not None:
            last_stt.rewrite_via = "own-key"
            return out
    last_stt.rewrite_via = "worker"
    try:
        body = json.dumps({"text": text, "instruction": instruction}).encode("utf-8")
        status, data = _post("/rewrite", body, _headers("application/json"), timeout=30)
    except Exception as exc:
        if "timed out" in str(exc).lower() or isinstance(exc, TimeoutError):
            raise RewriteFailed("Talkative Cloud took too long to answer.") from None
        raise RewriteFailed("Couldn't reach Talkative Cloud. Check your internet "
                            "connection.") from None
    if status == 429:
        # Busy, or this install's 100 rewrites today are used up.
        raise RewriteFailed("Talkative Cloud can't take more rewrites right now. "
                            "Try again later, or add your own free Groq key in "
                            "Settings > Speech.")
    if status == 404:
        raise RewriteFailed("Talkative Cloud can't rewrite text yet.")
    if status != 200:
        raise RewriteFailed("Talkative Cloud had a problem with that one.")
    try:
        return str(json.loads(data.decode("utf-8")).get("text", ""))
    except Exception:
        raise RewriteFailed("Talkative Cloud had a problem with that one.") from None
