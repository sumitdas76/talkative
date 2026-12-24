"""
TRIAL (2026-12-24, feat/canary-only): "S1-mini" by "Superwhisper" (0.6B,
Apache 2.0 plus a naming clause: it must be credited by exactly that name)
as the Optimize Narration engine, in place of the CTranslate2 Qwen model.

It runs in llama.cpp's llama-server, a hidden child process that listens on
127.0.0.1 only, behind a random key, and dies with Talkative (job object).
Files: <models>/s1-mini/model.gguf and <models>/s1-mini/engine/.

check() is the leash: the model may punctuate, capitalise, write numbers as
digits and carry out a spoken correction, and nothing else. Any lost or new
number, any new word, or words gone with no correction spoken: the text is
used as it was.
"""

import ctypes
import ctypes.wintypes as wt
import json
import re
import secrets
import socket
import subprocess
import threading
import time
import urllib.request

from . import config, hardware, model_manager
from .numbers import format_numbers

_SYSTEM = (
    "You are a text normalizer for speech-to-text transcripts. The input begins with a "
    "control line specifying the styling, structure, and context settings; clean the "
    "transcript to match those settings and output only the cleaned text.")
_CONTROL = "[Styling: semi-formal] [Structure: prose] [Context: general]\n"
MAX_WORDS = 600  # the model is made for up to ~1,000 tokens

_lock = threading.Lock()
_proc = _job = _port = _key = None


def model_dir():
    return model_manager.models_dir() / "s1-mini"


def is_installed():
    d = model_dir()
    return (d / "model.gguf").is_file() and (d / "engine" / "llama-server.exe").is_file()


def _kill_with_us(proc):
    """Put the child in a job that Windows ends when this process goes,
    however it goes."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wt.HANDLE
    k.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
    k.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
    job = k.CreateJobObjectW(None, None)
    info = (ctypes.c_byte * 144)()  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, 64-bit
    ctypes.c_uint32.from_buffer(info, 16).value = 0x2000  # KILL_ON_JOB_CLOSE
    if not (job and k.SetInformationJobObject(job, 9, info, len(info))
            and k.AssignProcessToJobObject(job, int(proc._handle))):
        raise OSError("could not tie the cleanup engine to Talkative")
    return job


def _call(path, body=None, timeout=10.0):
    req = urllib.request.Request(
        f"http://127.0.0.1:{_port}{path}", json.dumps(body).encode() if body else None,
        {"Content-Type": "application/json", "Authorization": f"Bearer {_key}"})
    # No proxy: this never leaves the PC.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        return json.load(r)


def _generate(text, timeout):
    r = _call("/v1/chat/completions", {
        "messages": [{"role": "system", "content": _SYSTEM},
                     {"role": "user", "content": _CONTROL + text}],
        "temperature": 0, "cache_prompt": True,
        "max_tokens": 64 + 3 * len(text.split())}, timeout)
    return re.sub(r"\s*\n+\s*", " ", r["choices"][0]["message"]["content"]).strip()


def loaded():
    return _proc is not None and _proc.poll() is None


def load():
    """Start the engine; True when it answers. Never raises."""
    global _proc, _job, _port, _key
    with _lock:
        if loaded():
            return True
        if not is_installed():
            return False
        try:
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                _port = s.getsockname()[1]
            _key = secrets.token_hex(16)
            d = model_dir()
            _proc = subprocess.Popen(
                [str(d / "engine" / "llama-server.exe"), "-m", str(d / "model.gguf"),
                 "--host", "127.0.0.1", "--port", str(_port), "--api-key", _key,
                 "-t", str(hardware.cpu_threads()), "-c", "4096", "-np", "1", "--jinja",
                 "--chat-template-kwargs", '{"enable_thinking":false}'],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            _job = _kill_with_us(_proc)
            end = time.time() + 60
            while time.time() < end and loaded():
                try:
                    _call("/health", timeout=1)
                    _generate("so the meeting is on friday", 30)
                    return True
                except OSError:
                    time.sleep(0.25)
        except Exception:
            pass
        _stop()
        return False


def _stop():
    global _proc, _job
    if _proc is not None:
        _proc.kill()
        _proc.wait(5)
    if _job:
        ctypes.WinDLL("kernel32").CloseHandle(wt.HANDLE(_job))
    _proc = _job = None


def unload():
    with _lock:
        _stop()


# ---------------------------------------------------------------- the leash

_ONES = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_ONES.update({w: str((i + 2) * 10) for i, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split())})
_ONES.update({w: str(i + 1) for i, w in enumerate(
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth "
    "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth "
    "twentieth".split())})
_ONES["thirtieth"] = "30"
_CUE = re.compile(r"\b(?:no|sorry|i mean|wait|instead|rather|actually|scratch that|make that)\b",
                  re.I)
_SAME = {"mr": "mister", "mrs": "missus", "dr": "doctor", "vs": "versus", "ok": "okay"}
_MAY_GO = set("double triple um uh like so well you know actually basically percent rupees dollars hundred "
              "thousand lakh crore million gonna wanna and the a of".split())
_NOT = re.compile(r"\b(?:not|never|nor|none|nothing|nobody|cannot)\b|n't\b", re.I)


def _digits(text):
    """Every digit said or written, in order: "C three B two" and "C3B2"
    are both "32"; "forty two thousand five hundred" is "42500"."""
    # "double zero" is said twice, before format_numbers sees it.
    text = re.sub(r"\b(double|triple) (\w+)", lambda m: " ".join(
        [m[2]] * (2 if m[1].lower() == "double" else 3)) if m[2].lower() in _ONES else m[0],
        text, flags=re.I)
    text = format_numbers(text)
    text = re.sub(r"[A-Za-z]+", lambda m: _ONES.get(m[0].lower(), m[0]), text)
    return "".join(re.findall(r"\d", re.sub(r"(\d+)\.(\d+)", r"\1\2", text)))


def _words(text):
    text = text.lower().replace("’", "'")
    out = []
    for w in re.findall(r"[a-z]+(?:'[a-z]+)?", text):
        w = _SAME.get(w, w)
        if w not in _ONES:
            out.append(w)
    return out


def check(inp, out):
    """None when `out` may replace `inp`, else why not."""
    if not out:
        return "empty"
    corrected = bool(_CUE.search(inp))
    a, b = _words(inp), _words(out)
    di, do = _digits(inp), _digits(out)
    if di != do:
        it = iter(di)
        if not (corrected and all(c in it for c in do)):
            return f"numbers {di} -> {do}"
    from .grammar_engine import (
        _STOPWORDS, _VERB_FORMS, _answer_ok, _base, _hedge_ok, _no_invented_second_person, _opposites_ok)

    def known(w, others):
        heads = {o.split("'")[0] for o in others}
        stems = {o[:4] for o in others if len(o) >= 4}
        bases = {_base(o) for o in others}
        return (w in others or w.replace("'", "") in {o.replace("'", "") for o in others}
                or any(w in g and g & others for g in _VERB_FORMS)
                or w.split("'")[0] in heads or _base(w) in bases
                or (len(w) >= 4 and w[:4] in stems))

    joined = "".join(a)
    new = [w for w in b if not known(w, set(a)) and w not in _STOPWORDS and w not in joined]
    if new:
        return f"new words {new[:4]}"
    lost = [w for w in a if not known(w, set(b)) and w not in _MAY_GO and w not in _STOPWORDS
            and w not in "".join(b)
            # a word broken off and said again: "my partici my participant"
            and not any(len(w) >= 3 and o.startswith(w) for o in b)]
    if corrected:
        if len(b) < 0.3 * len(a):
            return "too much removed"
        # What the speaker ended on is what they settled on.
        last = re.findall(r"[a-z']+|\d+", inp.lower())[-1]
        if last in _ONES or last.isdigit():
            if di[-1:] != do[-1:]:
                return "ending lost"
        else:
            tail = [w for w in a if w not in _STOPWORDS and w not in _MAY_GO][-1:]
            if tail and not known(tail[0], set(b)):
                return "ending lost"
    elif lost or len(set(b)) < 0.6 * len(set(a) - _MAY_GO):
        return f"lost words {lost[:4]}"
    if len(_NOT.findall(out)) < len(_NOT.findall(inp)):
        return "negation lost"
    if re.search(r"\bno\b", inp, re.I) and not re.search(r"\bno\b", out, re.I) and not lost:
        return "'no' lost"
    if not (_no_invented_second_person(inp, out) and _opposites_ok(inp, out)
            and _hedge_ok(inp, out) and (corrected or _answer_ok(inp, out))):
        return "meaning check"
    return None


def apply(text):
    """(text to use, why the model's version was not used or None)."""
    if not text or not loaded():
        return text, None
    if len(text.split()) > MAX_WORDS:
        return text, "too long"
    try:
        out = _generate(text, config.GRAMMAR_MAX_SECONDS)
    except Exception as exc:
        return text, f"failed: {type(exc).__name__}"
    why = check(text, out)
    return (text, f"rejected ({why}): {out}") if why else (out, None)


def apply_first(spoken, ruled):
    """The model gets the text before the correction rules (`spoken`): it
    follows a change of mind better than they do ("Let's meet on Tuesday,
    no wait Thursday at..." lost its start to the rules). The rules' text
    (`ruled`) is used when its version is refused, or when it left a
    correction standing that the rules would have carried out."""
    if not loaded():
        return ruled, None
    out, why = apply(spoken)
    if why is None and not (ruled != spoken
                            and len(_CUE.findall(out)) >= len(_CUE.findall(spoken)) > 0):
        return out, None
    if ruled != spoken or why is None:
        again, why2 = apply(ruled)
        return again, why or why2
    return ruled, why
