"""
TRIAL (2026-12-24, feat/canary-only): "S1-mini" by "Superwhisper" (0.6B,
Apache 2.0 plus a naming clause: it must be credited by exactly that name)
as the Optimize Narration engine, in place of the CTranslate2 Qwen model.

It runs in llama.cpp's llama-server (llama_engine.py, shared with Hindi -
Accurate). Files: <models>/s1-mini/model.gguf with its LICENSE and NOTICE,
and the engine's own folder. download() takes them from the publisher's own
repository and llama.cpp's own release, both pinned and checked against
their SHA-256; only then is the folder marked verified, and only a verified
folder counts as installed.

check() is the leash: the model may punctuate, capitalise, write numbers as
digits and carry out a spoken correction, and nothing else. Any lost or new
number, any new word, a currency sign nobody said, a changed -ing or -ed
ending, or words gone with no correction spoken: the text is used as it was.
"""

import re

from . import config, hardware, llama_engine, model_manager
from .numbers import format_numbers

_SYSTEM = (
    "You are a text normalizer for speech-to-text transcripts. The input begins with a "
    "control line specifying the styling, structure, and context settings; clean the "
    "transcript to match those settings and output only the cleaned text.")
_CONTROL = "[Styling: semi-formal] [Structure: prose] [Context: general]\n"
MAX_WORDS = 600  # the model is made for up to ~1,000 tokens

_server = llama_engine.Server()

# "S1-mini" by "Superwhisper": the publisher's own GGUF.
_REPO = "https://huggingface.co/superwhisper/s1-mini-GGUF/resolve"
REVISION = "34add00a48a2e5d24e5a4ee5405a99620a3a240c"
# name in the repository -> (name here, SHA-256)
MODEL_FILES = {
    "s1-mini-q4_k_m.gguf": (
        "model.gguf", "3b41ebe2502cbd03e811d5d16b022f5ab551eda58d62597d152f89535003c634"),
    "LICENSE": ("LICENSE", "f715982df6ce767ae64864d74b95644e5d658aab54717dbceeb252eb3cbcb421"),
    "NOTICE": ("NOTICE", "6eb1e98a0d0046dd1b71da19d3b64ebccc12622e7d62e5efcad10298b4d66292"),
}

DownloadCancelled = llama_engine.DownloadCancelled


def model_dir():
    return model_manager.models_dir() / "s1-mini"


def adopt():
    """A folder that holds every file, matching, but no verified marker (put
    there by hand, or by the 1.4.0 trials): check it once and write the
    marker, instead of downloading 0.5 GB again. Hashing takes a few
    seconds, so call from a worker thread. True when installed."""
    d = model_dir()
    if is_installed():
        return True
    wanted = {d / name: sha for name, sha in MODEL_FILES.values()}
    try:
        # Cheap first: every file there, before any is read.
        if not all(p.is_file() for p in wanted) or not llama_engine.present():
            return False
        if not all(model_manager._sha256(p) == sha for p, sha in wanted.items()):
            return False
        if not llama_engine.adopt():
            return False
        (d / model_manager.VERIFIED_MARKER).write_text(
            f"{REVISION}\n{llama_engine.ENGINE_TAG}\n", encoding="utf-8")
    except OSError:
        return False
    return True


def is_installed():
    d = model_dir()
    return ((d / model_manager.VERIFIED_MARKER).is_file() and (d / "model.gguf").is_file()
            and llama_engine.present())


def download(cancel=None):
    """Blocking (call from a worker thread). Raises on failure or when
    `cancel` (a threading.Event) is set; until everything is in place and
    checked, is_installed() stays False."""
    unload()
    d = model_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / model_manager.VERIFIED_MARKER).unlink(missing_ok=True)
    with llama_engine.needed(d.name):
        llama_engine.ensure(cancel)
        for remote, (name, sha256) in MODEL_FILES.items():
            llama_engine.fetch(f"{_REPO}/{REVISION}/{remote}", d / name, sha256, cancel,
                               '"S1-mini"')
    (d / model_manager.VERIFIED_MARKER).write_text(
        f"{REVISION}\n{llama_engine.ENGINE_TAG}\n", encoding="utf-8")


def _generate(text, timeout):
    r = _server.call("/v1/chat/completions", {
        "messages": [{"role": "system", "content": _SYSTEM},
                     {"role": "user", "content": _CONTROL + text}],
        "temperature": 0, "cache_prompt": True,
        "max_tokens": 64 + 3 * len(text.split())}, timeout)
    return re.sub(r"\s*\n+\s*", " ", r["choices"][0]["message"]["content"]).strip()


def loaded():
    return _server.loaded()


def load():
    """Start the engine; True when it answers. Never raises."""
    epoch = _server.epoch
    if loaded():
        return True
    if not is_installed():
        return False
    return _server.start(
        ["-m", str(model_dir() / "model.gguf"), "-t", str(hardware.cpu_threads()),
         "-c", "4096", "-np", "1", "--jinja",
         "--chat-template-kwargs", '{"enable_thinking":false}'],
        lambda: _generate("so the meeting is on friday", 30), epoch=epoch)


def unload():
    """Stop the engine. Doesn't wait for a start that is under way."""
    _server.stop()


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


# A currency sign may only appear if it was in the text or the money was said.
_CURRENCY = {"$": r"\bdollars?\b|\bbucks?\b", "\u20ac": r"\beuros?\b",
             "\u00a3": r"\bpounds?\b", "\u20b9": r"\brupees?\b|\brs\b",
             "\u00a5": r"\byen\b|\byuan\b"}


def _root(word):
    """(word without -ing/-ed/-es/-s, a silent e and a doubled consonant;
    the -ing or -ed it had)."""
    ending = next((e for e in ("ing", "ed") if word.endswith(e) and len(word) - len(e) >= 2), "")
    if ending:
        root = word[:-len(ending)]
    else:
        root = word[:-2] if word.endswith("es") else word.removesuffix("s")
    if len(root) > 2 and root[-1] == root[-2]:
        root = root[:-1]
    return root.rstrip("e") or root, ending


def _ending_changed(inp_words, out_words):
    """A word that came back with -ing or -ed added or taken off ("finish"
    -> "finishing"): that changes what was meant. Plain -s agreement
    fixes pass."""
    had = set(inp_words)
    for new in set(out_words) - had:
        root, ending = _root(new)
        for old in had - set(out_words):
            other_root, other = _root(old)
            if other_root == root and other != ending:
                return f"{old} -> {new}"
    return None


def check(inp, out):
    """None when `out` may replace `inp`, else why not."""
    if not out:
        return "empty"
    for sign, spoken in _CURRENCY.items():
        if sign in out and sign not in inp and not re.search(spoken, inp, re.IGNORECASE):
            return f"currency sign {sign} added"
    corrected = bool(_CUE.search(inp))
    a, b = _words(inp), _words(out)
    changed = _ending_changed(a, b)
    if changed:
        return f"ending changed ({changed})"
    di, do = _digits(inp), _digits(out)
    if di != do:
        it = iter(di)
        if not (corrected and all(c in it for c in do)):
            return f"numbers {di} -> {do}"
    from .grammar_engine import (
        _STOPWORDS,
        _VERB_FORMS,
        _answer_ok,
        _base,
        _hedge_ok,
        _no_invented_second_person,
        _opposites_ok,
    )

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
