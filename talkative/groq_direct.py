"""English transcription on the user's own free Groq key (Settings >
Speech, optional). Off unless a key is saved and switched on; then the
recording goes straight from this PC to api.groq.com, and the offline
model is used whenever Groq fails (app._groq_transcribe). There is no
shared key and no Talkative server in between.

The key is stored DPAPI-encrypted (secret_store.py), is sent only to
GROQ_HOST, and is never logged.

Errors: KeyRefused (401/403), KeyLimited (429), GroqError (anything else
Groq answers with), or a network exception -- callers fall back on all of
them.
"""

import datetime
import http.client
import json
import math
import re
import threading
import time
import urllib.error
import urllib.request
import uuid

from . import config, secret_store

GROQ_HOST = "api.groq.com"
GROQ_PORT = 443
_Connection = http.client.HTTPSConnection
_BASE = "/openai/v1"
STT_MODEL = "whisper-large-v3-turbo"
KEY_PATTERN = re.compile(r"gsk_[A-Za-z0-9]{20,200}")
_MAX_REPLY = 1_000_000
_UA = "Talkative"
# After a 429, seconds Groq is left alone: Retry-After, else the default.
_LIMIT_DEFAULT = 60.0
_LIMIT_MAX = 3600.0
# "Almost at the limit" from this many requests left (or a fifth of a smaller
# limit). A free key allows 100 a day since 2026-12-14.
NEAR_LEFT = 20
_DAY_LIMIT = 100


class GroqError(RuntimeError):
    pass


class KeyRefused(GroqError):
    pass


class KeyLimited(GroqError):
    retry_after = _LIMIT_DEFAULT


_cache = {"stored": None, "key": ""}
_cache_lock = threading.Lock()

# What Groq said about the saved key, forgotten when the key changes.
_state_lock = threading.Lock()
_state = {"stored": None, "refused": False, "until": 0.0, "left": None, "day": None,
          "limit": None}


def _current():
    """_state for the key saved now. Call with _state_lock held."""
    if _state["stored"] != config.GROQ_KEY_DPAPI:
        _state.update(stored=config.GROQ_KEY_DPAPI, refused=False, until=0.0,
                      left=None, day=None, limit=None)
    return _state


def reset():
    """A key was checked and works: try Groq again."""
    with _state_lock:
        _current().update(refused=False, until=0.0)


def refused():
    with _state_lock:
        return _current()["refused"]


def left_today():
    """Requests left today on the key, as Groq last said today, or None."""
    with _state_lock:
        state = _current()
        return state["left"] if state["day"] == datetime.date.today() else None


def limit_state():
    """"reached" while Groq is left alone because the limit is used up,
    "near" when few requests are left today, else ""."""
    with _state_lock:
        state = _current()
        if time.monotonic() < state["until"]:
            return "reached"
        near = min(NEAR_LEFT, (state["limit"] or _DAY_LIMIT) // 5)
        if (state["left"] is not None and state["day"] == datetime.date.today()
                and state["left"] <= near):
            return "near"
    return ""


def usage():
    """(used, limit, near) requests today, for the bar above the listening
    animation, or None while Groq hasn't said or isn't used."""
    state, left = limit_state(), left_today()
    with _state_lock:
        limit = _current()["limit"]
    if state == "reached" or left is None or not limit or left > limit:
        return None
    return limit - left, limit, state == "near"


def minutes_until_retry():
    """Whole minutes, at least 1, until Groq is tried again."""
    with _state_lock:
        return max(1, math.ceil((_current()["until"] - time.monotonic()) / 60))


def valid_format(key):
    return bool(KEY_PATTERN.fullmatch(key or ""))


def key():
    """The saved key in plain text, or "" when none is saved (or it can't
    be decrypted, e.g. settings.json copied from another PC)."""
    stored = config.GROQ_KEY_DPAPI
    with _cache_lock:
        if stored != _cache["stored"]:
            plain = secret_store.unprotect(stored) if stored else ""
            _cache["stored"], _cache["key"] = stored, plain if valid_format(plain) else ""
        return _cache["key"]


def saved():
    """A key is saved (whether or not it's switched on)."""
    return bool(key())


def active():
    """A key is saved and switched on."""
    return config.USE_OWN_GROQ_KEY and saved()


def blocked():
    """Why Groq isn't being tried right now, or "" when it may be."""
    with _state_lock:
        state = _current()
        if state["refused"]:
            return "key refused"
        if time.monotonic() < state["until"]:
            return "limit reached"
    return ""


# One reused HTTPS connection: a new TLS handshake costs 0.2 s or more
# from India.
_idle = []
_idle_lock = threading.Lock()
_RETRYABLE = (http.client.RemoteDisconnected, http.client.BadStatusLine,
              http.client.CannotSendRequest, ConnectionResetError,
              ConnectionAbortedError, BrokenPipeError)


def _proxied():
    try:
        return bool(urllib.request.getproxies().get("https"))
    except Exception:  # noqa: BLE001
        return True


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the key to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


def _new(timeout):
    return _Connection(GROQ_HOST, GROQ_PORT, timeout=timeout)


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
    return _new(timeout), False


def _give_back(conn):
    with _idle_lock:
        if len(_idle) < 2:
            _idle.append((conn, time.monotonic()))
            return
    conn.close()


def warm():
    """Open a connection to Groq ahead of the next request. Sends nothing.
    Never raises."""
    if _proxied():
        return
    try:
        conn, reused = _take(config.CLOUD_WARM_TIMEOUT)
        if not reused:
            conn.connect()
        _give_back(conn)
    except Exception:  # noqa: BLE001, S110
        pass  # the request itself will say what is wrong


def _request(method, path, body, headers, timeout):
    """-> (status, response headers dict (lower-case), body bytes). Raises
    on network failure."""
    if _proxied():
        req = urllib.request.Request(f"https://{GROQ_HOST}{path}", data=body,
                                     headers=headers, method=method)
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(req, timeout=timeout) as r:
                return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(_MAX_REPLY)
        except urllib.error.HTTPError as exc:
            return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read(_MAX_REPLY)
    for attempt in (0, 1):
        conn, reused = _take(timeout) if attempt == 0 else (_new(timeout), False)
        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read(_MAX_REPLY + 1)
            if len(data) > _MAX_REPLY:
                raise GroqError("Groq's answer was too long")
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
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, data


def _retry_after(value):
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return _LIMIT_DEFAULT
    return min(_LIMIT_MAX, seconds) if seconds > 0 else _LIMIT_DEFAULT


def _call(method, path, body, content_type, timeout, api_key):
    headers = {"Authorization": f"Bearer {api_key}", "User-Agent": _UA}
    if content_type:
        headers["Content-Type"] = content_type
    status, rheaders, data = _request(method, _BASE + path, body, headers, timeout)
    if status in (401, 403):
        raise KeyRefused(f"Groq refused the key (HTTP {status})")
    if status == 429:
        error = KeyLimited("Groq limit reached on your key")
        error.retry_after = _retry_after(rheaders.get("retry-after"))
        raise error
    if status != 200:
        raise GroqError(f"Groq answered HTTP {status}")
    try:
        result = json.loads(data.decode("utf-8"))
    except ValueError:
        raise GroqError("Groq's answer wasn't readable") from None
    if not isinstance(result, dict):
        raise GroqError("Groq's answer wasn't readable")
    return result, rheaders


def check_key(candidate, timeout=10.0):
    """Try `candidate` against Groq's model list (costs no transcription).
    Returns None if it works, else a short reason for the user. Never raises."""
    candidate = (candidate or "").strip()
    if not valid_format(candidate):
        return "That doesn't look like a Groq key. It starts with gsk_."
    try:
        result, _ = _call("GET", "/models", None, None, timeout, candidate)
        ids = {m.get("id") for m in result.get("data", []) if isinstance(m, dict)}
    except KeyRefused:
        return "Groq refused this key. Copy it again from console.groq.com/keys."
    except KeyLimited:
        return None  # the key is real, it's just busy right now
    except GroqError:
        return "Groq had a problem checking the key. Try again in a minute."
    except Exception:  # noqa: BLE001
        return "Couldn't reach Groq. Check your internet connection."
    if ids and STT_MODEL not in ids:
        return "This key can't use Groq's Whisper model."
    return None


def transcribe(wav_bytes, prompt, timeout):
    """English speech in `wav_bytes` -> text, on the saved key."""
    api_key = key()
    if not api_key:
        raise KeyRefused("no key saved")
    with _state_lock:
        stored = _current()["stored"]
    boundary = uuid.uuid4().hex
    parts = []

    def field(name, value):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
                     f"\r\n\r\n{value}\r\n".encode())

    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                 f'filename="audio.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode("ascii"))
    parts.append(wav_bytes)
    parts.append(b"\r\n")
    field("model", STT_MODEL)
    field("language", "en")
    field("response_format", "json")
    # Too long, the end is kept: it may hold the text before the cursor.
    prompt = (prompt or "")[-800:].strip()
    if prompt:
        field("prompt", prompt)
    parts.append(f"--{boundary}--\r\n".encode("ascii"))
    try:
        result, rheaders = _call(
            "POST", "/audio/transcriptions", b"".join(parts),
            f"multipart/form-data; boundary={boundary}", timeout, api_key)
    except KeyRefused:
        _note(stored, refused=True)
        raise
    except KeyLimited as exc:
        _note(stored, until=time.monotonic() + exc.retry_after)
        raise
    left = rheaders.get("x-ratelimit-remaining-requests", "")
    limit = rheaders.get("x-ratelimit-limit-requests", "")
    limit = int(limit) if limit.isdigit() and int(limit) else None
    if left == "0":
        # That was the last one. The offline model takes over now, without a
        # refused request first; Groq is tried again after the time one
        # request takes to come back when the day's are spread evenly.
        wait = min(_LIMIT_MAX, max(_LIMIT_DEFAULT, 86400 / (limit or _DAY_LIMIT)))
        _note(stored, left=None, limit=limit, until=time.monotonic() + wait)
    elif left.isdigit():
        _note(stored, left=int(left), limit=limit, day=datetime.date.today())
    return str(result.get("text") or "").strip()


def _note(stored, **values):
    """Record what Groq said, unless the key changed during the request."""
    with _state_lock:
        state = _current()
        if state["stored"] == stored:
            state.update(values)
