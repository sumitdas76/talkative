"""Speech to text on the user's own Sarvam key (Speech tab, optional;
2026-11-28, PROJECT_CHECKS "Feature 2026-11-28" piece 2).

Sarvam's saaras:v4 is the best service we measured on Indian English
(8.7% word errors vs Groq large-v3's 15.1%, names 73% -> 100% with
keyterms) and the only one that types Hindi and Hinglish faithfully
(tools/sarvam_study/README.md). It is paid per second after the free
credit, so it is used only with the user's own key: the app calls
api.sarvam.ai directly, never through our Worker. The key is stored
DPAPI-encrypted (secret_store.py, settings key sarvam_key_dpapi), is sent
only to SARVAM_HOST, and is never logged. Audio is never logged either.

Errors: KeyRefused (401/403), NoCredit (402 / insufficient_quota_error),
KeyLimited (429), SarvamError (anything else Sarvam answers with), or a
network exception. cloud_client decides what to fall back to.
"""

import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.request
import uuid

from . import config, secret_store

SARVAM_HOST = "api.sarvam.ai"
_PATH = "/speech-to-text"
MODEL = "saaras:v4"
# Sarvam's REST endpoint takes at most 30 s; a little under it per piece.
MAX_PIECE_SECONDS = 29
MAX_KEYTERMS = 50
LANGUAGES = {"indian_english": "en-IN", "hindi": "hi-IN"}
# translit = Hindi in English letters, codemix = Hindi in Devanagari with
# English words in English, transcribe = all Devanagari (English words
# for English speech), translate = English.
MODES = ("transcribe", "translit", "codemix", "translate")
KEY_PATTERN = re.compile(r"sk_[A-Za-z0-9_-]{16,200}")
_MAX_REPLY = 200_000
_UA = "Talkative"


class SarvamError(RuntimeError):
    pass


class KeyRefused(SarvamError):
    pass


class NoCredit(SarvamError):
    pass


class KeyLimited(SarvamError):
    pass


_cache = {"stored": None, "key": ""}
_cache_lock = threading.Lock()


def valid_format(key):
    return bool(KEY_PATTERN.fullmatch(key or ""))


def key():
    """The saved key in plain text, or "" when none is saved (or it can't
    be decrypted, e.g. settings.json copied from another PC)."""
    stored = config.SARVAM_KEY_DPAPI
    with _cache_lock:
        if stored != _cache["stored"]:
            plain = secret_store.unprotect(stored) if stored else ""
            _cache["stored"], _cache["key"] = stored, plain if valid_format(plain) else ""
        return _cache["key"]


def saved():
    return bool(key())


def active():
    """Indian English goes to Sarvam first: a key is saved and switched on."""
    return config.USE_SARVAM_KEY and saved()


# One reused HTTPS connection, as groq_direct does: a new TLS handshake
# costs 0.2 s or more.
_idle = []
_idle_lock = threading.Lock()
_RETRYABLE = (http.client.RemoteDisconnected, http.client.BadStatusLine,
              http.client.CannotSendRequest, ConnectionResetError,
              ConnectionAbortedError, BrokenPipeError)


def _proxied():
    try:
        return bool(urllib.request.getproxies().get("https"))
    except Exception:
        return True


def _connect(timeout):
    return http.client.HTTPSConnection(SARVAM_HOST, 443, timeout=timeout)


def _take(timeout):
    now = time.monotonic()
    with _idle_lock:
        while _idle:
            conn, last = _idle.pop()
            if now - last < config.CLOUD_CONN_MAX_IDLE and conn.sock is not None:
                conn.timeout = timeout
                conn.sock.settimeout(timeout)
                return conn, True
            conn.close()
    return _connect(timeout), False


def _give_back(conn):
    with _idle_lock:
        if not _idle:
            _idle.append((conn, time.monotonic()))
            return
    conn.close()


def warm():
    """Open a connection to Sarvam ahead of the next request. True if it
    could be reached (or nothing was tested). Never raises."""
    if _proxied():
        return True
    try:
        conn, reused = _take(config.CLOUD_WARM_TIMEOUT)
        if not reused:
            conn.connect()
        _give_back(conn)
        return True
    except Exception:
        return False


def _request(body, headers, timeout):
    """-> (status, body bytes). Raises on network failure."""
    if _proxied():
        req = urllib.request.Request(f"https://{SARVAM_HOST}{_PATH}", data=body,
                                     headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read(_MAX_REPLY + 1)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(_MAX_REPLY + 1)
    for attempt in (0, 1):
        conn, reused = _take(timeout) if attempt == 0 else (_connect(timeout), False)
        try:
            conn.request("POST", _PATH, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read(_MAX_REPLY + 1)
        except _RETRYABLE:
            conn.close()
            if reused:
                continue
            raise
        except Exception:
            conn.close()
            raise
        if resp.will_close or len(data) > _MAX_REPLY:
            conn.close()
        else:
            _give_back(conn)
        return resp.status, data


def _body(wav_bytes, fields):
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
                     f"\r\n\r\n{value}\r\n".encode("utf-8"))
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                 f'filename="audio.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode("ascii"))
    parts.append(wav_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode("ascii"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def clean_keyterms(terms):
    """Up to MAX_KEYTERMS distinct, non-empty, single-line terms, in the
    order given (personal dictionary first, then screen words)."""
    out, seen = [], set()
    for t in terms or ():
        t = " ".join(str(t).split())[:100]
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
            if len(out) == MAX_KEYTERMS:
                break
    return out


# A capitalised word on screen is likely a name worth biasing towards
# (names went from 73% to 100% right with keyterms, tools/sarvam_study).
_SCREEN_WORD = re.compile(r"\b[A-Z][A-Za-z0-9'-]{2,}")
_SCREEN_TERMS = 20


def keyterms(dictionary_terms, screen_text=""):
    """Personal dictionary typed forms first, then up to _SCREEN_TERMS
    capitalised words from the screen, nearest the cursor first (the
    screen text ends at the cursor). Common sentence starters are dropped."""
    words = _SCREEN_WORD.findall(screen_text or "")
    screen = [w for w in reversed(words) if w.lower() not in _STARTERS][:_SCREEN_TERMS]
    return clean_keyterms(list(dictionary_terms or ()) + screen)


_STARTERS = {
    "the", "this", "that", "these", "those", "there", "then", "and", "but", "for",
    "you", "your", "she", "they", "our", "its", "his", "her", "what", "when",
    "where", "why", "how", "who", "which", "can", "could", "would", "should",
    "will", "please", "thanks", "thank", "yes", "not", "also", "just", "here",
    "hello", "dear", "regards", "today", "tomorrow", "yesterday", "okay",
}


def transcribe_wav(wav_bytes, language="indian_english", mode="transcribe",
                   keyterms=None, timeout=30.0, api_key=None):
    """One WAV (at most 30 s) -> text. Raises the errors in the module
    docstring."""
    api_key = api_key or key()
    if not api_key:
        raise KeyRefused("no key saved")
    if language not in LANGUAGES:
        raise ValueError(f"unknown language {language!r}")
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    fields = {"model": MODEL, "language_code": LANGUAGES[language], "mode": mode}
    terms = clean_keyterms(keyterms)
    if terms:
        fields["keyterms"] = json.dumps(terms, ensure_ascii=False)
    body, content_type = _body(wav_bytes, fields)
    status, data = _request(body, {"api-subscription-key": api_key,
                                   "Content-Type": content_type, "User-Agent": _UA}, timeout)
    if len(data) > _MAX_REPLY:
        raise SarvamError("Sarvam's answer was too long")
    if status in (401, 403):
        raise KeyRefused(f"Sarvam refused the key (HTTP {status})")
    if status == 402 or b"insufficient_quota" in data:
        raise NoCredit("Sarvam credit used up")
    if status == 429:
        raise KeyLimited("Sarvam limit reached on your key")
    if status != 200:
        raise SarvamError(f"Sarvam answered HTTP {status}")
    try:
        result = json.loads(data.decode("utf-8"))
    except ValueError:
        raise SarvamError("Sarvam's answer wasn't readable") from None
    if not isinstance(result, dict):
        raise SarvamError("Sarvam's answer wasn't readable")
    return " ".join(str(result.get("transcript") or "").split())


def transcribe(audio, sample_rate, language="indian_english", mode="transcribe",
               keyterms=None, timeout=30.0):
    """float32 audio -> text. Audio over MAX_PIECE_SECONDS goes in pieces
    cut at pauses (cloud_client._pieces), joined with a space."""
    from . import cloud_client  # cloud_client imports this module

    texts = []
    for piece in cloud_client._pieces(audio, sample_rate, MAX_PIECE_SECONDS):
        text = transcribe_wav(cloud_client._wav_bytes(piece, sample_rate), language,
                              mode, keyterms, timeout)
        if text:
            texts.append(text)
    return " ".join(texts)


# check_key() results: (state, message for the user).
OK, BAD_FORMAT, REFUSED, NO_CREDIT, ERROR, OFFLINE = (
    "ok", "format", "refused", "no_credit", "error", "offline")


def check_key(candidate, timeout=15.0):
    """Try `candidate` with 1 s of silence (Sarvam has no free check call;
    this costs about Rs 0.01). Returns (state, message); message is "" for
    OK. Never raises."""
    candidate = (candidate or "").strip()
    if not valid_format(candidate):
        return BAD_FORMAT, "That doesn't look like a Sarvam key. It starts with sk_."
    from . import cloud_client
    import numpy as np

    silence = cloud_client._wav_bytes(np.zeros(16000, dtype=np.float32), 16000)
    try:
        transcribe_wav(silence, timeout=timeout, api_key=candidate)
    except KeyRefused:
        return REFUSED, "Sarvam refused this key. Copy it again from dashboard.sarvam.ai."
    except NoCredit:
        return NO_CREDIT, "This key works, but its Sarvam credit is used up."
    except KeyLimited:
        return OK, ""  # the key is real, it's just busy right now
    except SarvamError:
        return ERROR, "Sarvam had a problem checking the key. Try again in a minute."
    except Exception:
        return OFFLINE, "Couldn't reach Sarvam. Check your internet connection."
    return OK, ""
