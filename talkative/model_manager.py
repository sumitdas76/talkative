"""
App-owned speech model storage.

Models live in %LOCALAPPDATA%\\Talkative\\models, or beside the EXE when
it was installed outside the user's profile (choose_models_dir; not the
shared Hugging Face cache), so deleting them from the UI can't surprise other tools and
"storage used" is accurate. Downloads go through faster-whisper's own
download helper pointed at this folder; the same folder is passed to
WhisperModel as download_root at load time.

Voice models (MODELS), each with the languages it types (languages.py asks
here which model a language needs):

- Canary 180M Flash, the default: English (9.9% word errors on 59 real
  English clips in about half a second; canary.py).
- Best, an optional download that listens for names on screen: Parakeet
  Unified EN 0.6B for English (since 1.4.0), Parakeet TDT 0.6B v3 for
  someone still on Italian, Portuguese or Dutch (pinned).
- Fast (small.en) and Accurate (distil-large-v3.5) are retired: never
  offered or downloaded again. Their files stay until the user deletes them
  in Settings, and an upgrade keeps using one while Canary downloads.
- SraVaani (tier "hindi_fast"): Hindi, the quick one.
- Maya (tier "hindi_accurate"): Hindi with better mixed Hindi and English,
  run by llama.cpp's server (maya.py). Our own conversion, hosted by
  us: see MAYA_BASE_URL. The translator is not listed yet.
"""

import hashlib
import logging
import os
import shutil
import threading
from pathlib import Path

from . import config, hardware, llama_engine
from .settings import settings_dir

# RAM figures shown in Settings > General > Local, measured 2026-11-11 with
# tools/grammar_eval/ram_probe.py (working set while loaded, 60 s
# dictation; loading briefly peaks higher). APP_RAM_MB is Talkative
# itself with no model (UI, hotkey hook, audio).
APP_RAM_MB = 200
# "S1-mini" by "Superwhisper" in llama.cpp's server: 1.25 GB working set
# (tools/hindi_study/p1_memory.py, 2026-12-25).
GRAMMAR_RAM_MB = 1300
# Below this much installed memory it isn't offered (hardware.fits).
GRAMMAR_MIN_RAM_GB = 7
# Bytes on disk once downloaded (MiB, measured 2026-11-11): the progress
# bar's 100%. A later model update may differ a little, so the bar stops
# at 99% until the download really ends.
GRAMMAR_DOWNLOAD_MB = 488

# Where our conversion of Maya (and its LICENSE and NOTICE) is downloaded
# from, one file per name (uploaded 2026-12-25). Empty: the model is only
# shown on a PC that already has it.
MAYA_BASE_URL = "https://github.com/sumitdas76/talkative-updates/releases/download/maya-q8-1"

MODELS = {
    # Canary 180M Flash (NVIDIA, CC-BY-4.0), int8 by sherpa-onnx. Files from
    # a pinned revision, each checked against its SHA-256 after download.
    # Not in updater.MANAGED (pinned).
    "canary": {
        "size": "canary-180m-flash-int8",
        "engine": "canary",
        "repo": "csukuangfj/sherpa-onnx-nemo-canary-180m-flash-en-es-de-fr-int8",
        "revision": "9077164e0d3dd1d5353743e89ceaa1d3a770838c",
        "files": {
            "encoder.int8.onnx": "7a75b4e2a5857a6dcc0819503bbe3fad66943db4a3ccf21d3f27c633667d303f",
            "decoder.int8.onnx": "e41a2ab9c0c2fe81a1e8ade5a45fb02a74bc4db7d1f91b89a54a25e2cf79cba2",
            "tokens.txt": "2dae6fc7815f9640645e0c765522b278ee0cef49b482d91f6913e334628d3e77",
        },
        "languages": ("us_english",),
        "min_ram_gb": 0,  # the default: always offered
        "label": "Canary",
        # The Speech page's card: title, one line, an example, and the
        # measured wait after 10 s of speech (six-core CPU, 2026-12-26:
        # median 0.93 s and 0.77 s on two clips).
        "card_title": "Small and light",
        "card_line": "Recommended for most users. Supports accents.",
        "card_sample": "Can we move the meeting to Friday?",
        "wait_10s": "About 1 second",
        "tagline": "Fast and light",
        "approx": "about 0.2 GB",
        "download_gb": 0.2,
        "download_mb": 198,
        # Peak on the benchmark clips, 874 MB (tools/light_models, 2026-12-20).
        "ram_mb": 900,
        "load_note": "a few seconds",
        "points": ["Text in about a second", "Good with accents"],
        "advice": "Works on this PC, no internet needed.",
    },
    # Parakeet Unified EN 0.6B (NVIDIA Open Model License), int8 by
    # sherpa-onnx. Not in updater.MANAGED (pinned). It took the place of
    # Parakeet TDT 0.6B v3 in 1.4.0 (tools/accent_study/RESULTS.md); `size`,
    # the folder's and the saved setting's name, stays, so people who have v3
    # are offered this as an update of it and v3 keeps working until then
    # (update_available). Unified types only English, so the languages of
    # 1.3.28 keep v3 ("multilingual"), in the corrected files of 2026-12-14
    # (the ones before dropped speech, sherpa-onnx #4509).
    "best": {
        "size": "parakeet-tdt-0.6b-v3-int8",
        "engine": "sherpa",
        "repo": "csukuangfj2/sherpa-onnx-nemo-parakeet-unified-en-0.6b-int8-non-streaming",
        "revision": "8a99bd99ad2c56dae89215b4523bfa090521a173",
        "files": {
            "encoder.int8.onnx": "8bc29bba33af21aabbfb181a1e256bf70af9e0865294653b6beb2623bb711e4c",
            "encoder.int8.weights": "f1cf4caab697aaa20988a590f8c85f9ad9f45858f5f80a5715e1aed758198523",
            "decoder.int8.onnx": "a5e223392c90e75f8144cdb5eb95af7625db389e39edef2bd1a9c872b3298fe6",
            "joiner.int8.onnx": "869f43f7d24595c55581ad3bf249a935fb8a71389fbdaa7504b9f46f93140f8a",
            "tokens.txt": "dc0b4584ab2e4ddbf888425c076c61b736e7356a015250db7d307e6f1a8188ff",
            "ort.config": "50e7833bd35c72db4196a611dfa432ad0446a7c2fa06dbaa93b6d4ae2c864b14",
        },
        "multilingual": {
            "repo": "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
            "revision": "1b9656b62082e659d631466eedad15e7fa75b2e0",
            "files": {
                "encoder.int8.onnx": "75746d7d8c3c386eb12e4a853f97bc821c577f2635aba078777ed3466c5dfd2f",
                "decoder.int8.onnx": "0222a86147299d4dee90edf95b6d13827edb42ad8b7c9cf0b2582f030937c0b5",
                "joiner.int8.onnx": "cbd02f3696e9944970111fb439d9c3fd365a80374565f13f2b9c7007d253fc98",
                "tokens.txt": "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d",
            },
        },
        "languages": ("us_english", "italian", "portuguese", "dutch"),
        "min_ram_gb": 7,
        "label": "Best",
        "card_title": "Names and terms",
        # Not "the words in your Auto Text list": those reach the model only
        # with ENABLE_RECOGNITION_BIAS, off by default. Names in the text
        # before the cursor do (hotwords.terms).
        "card_line": "Everything in Small and light. Also recognizes names.",
        "card_sample": "Send it to Ananya and Payel.",
        "update_line": "Update available. Fixes missing sentences.",
        "wait_10s": "About 1 second",  # measured 0.76 s
        "tagline": "Fast and accurate",
        "approx": "about 0.7 GB",
        "download_gb": 0.7,
        "download_mb": 640,
        # Peak on the benchmark clips, 1564 MB (tools/light_models).
        "ram_mb": 1600,
        "load_note": "a few seconds",
        "points": ["Text in about a second", "Listens for your own words and names"],
        "advice": "Pick this if names matter to you.",
    },
    # Retired (see the module docstring): no "repo", never downloaded.
    "fast": {
        "size": "small.en",
        "retired": True,
        "english_only": True,
        "languages": ("us_english",),
        "min_ram_gb": 0,
        "label": "Fast",
        "download_gb": 0.5,
        "download_mb": 464,
        "ram_mb": 400,
        "load_note": "a few seconds",
    },
    "accurate": {
        "size": "distil-whisper/distil-large-v3.5-ct2",
        "retired": True,
        "english_only": True,
        "languages": ("us_english",),
        "min_ram_gb": 0,
        "label": "Accurate",
        "download_gb": 1.5,
        "download_mb": 1446,
        "ram_mb": 900,
        "load_note": "about 10 to 20 seconds",
    },
    # SraVaani 1.0 (SPIRE Lab and ARTPARK, IISc; MIT), int8 ONNX by
    # chrissmartin. Hindi only.
    "hindi_fast": {
        "size": "sravaani-1.0-int8",
        "engine": "sravaani",
        "repo": "chrissmartin/sravaani-1.0-int8-onnx",
        "revision": "f860704c4fc3fc6435cc975d2ccf306a6830691c",
        "files": {
            "encoder.int8.onnx": "c9093ff79ea6608a4caff06b2097ad24996b9a77f590efaa0fc05f7965177bb3",
            "decoder_joint.onnx": "f59a9ddf8a8f23fac860043eadebe32724078c6d3b48f0ca9e37cf138096ab63",
            "LICENSE": "e210d035b71bd2c1a1c9f76e1f65a35191b474862495dccdb3734293dcb6feeb",
        },
        "languages": ("hindi",),
        "min_ram_gb": 5.5,
        "label": "Hindi - Fast",
        "card_title": "Mostly Hindi",
        "card_line": "Hindi with some English words.",
        "card_sample": "कल शाम को घर आ जाना।",
        "wait_10s": "Under 1 second",  # measured 0.30 s
        "tagline": "",
        "approx": "about 0.7 GB",
        "download_gb": 0.7,
        "download_mb": 650,
        "ram_mb": 1000,
        "load_note": "a few seconds",
        "points": ["Hindi and Hinglish", "Text in under a second"],
        "advice": "Works on this PC, no internet needed.",
    },
    # Maya Transcribe (Maya Research, Apache-2.0), our 8 bit GGUF of it.
    "hindi_accurate": {
        "size": "maya-q8",
        "engine": "maya",
        "files": {
            "maya-q8.gguf": "fa6e5aaa9756c13caa60bed02e7585e97089c2046bac67333e71727b6d5e0bab",
            "mmproj-q8.gguf": "7e14614c35d9d53a258a2c19bbbadefe9e0ef710d902d9dc6c00f8ee5e484e4b",
            "LICENSE": "a44a6081c73ad75f0255bb2bb5cab74ef1829565a895a24e53a4f11290ab7655",
            "NOTICE": "24c95d88caf5edbab06bf67f89b494235ee11d6c05ec2e8fa947cd5efeb378d7",
        },
        "languages": ("hindi",),
        "min_ram_gb": 11,
        "label": "Hindi - Accurate",
        "card_title": "Hinglish",
        "card_line": "Hindi and English in one sentence.",
        "card_sample": "Client को बोलो design ready है।",
        "wait_10s": "About 2.5 seconds",  # measured 1.63 s and 2.23 s
        "tagline": "",
        "approx": "about 0.9 GB",
        "download_gb": 0.9,
        "download_mb": 815,
        "ram_mb": 1400,
        "load_note": "a few seconds",
        "points": ["Better with mixed Hindi and English", "About 1 second for every 4 you speak"],
        "advice": "Pick this if you mix in a lot of English.",
    },
}
DEFAULT_TIER = "canary"

# Written into a sherpa model's folder once every file passed its hash
# check; is_downloaded looks for it, so a partial or bad download never
# counts as installed.
VERIFIED_MARKER = ".verified"

class DownloadCheckFailed(RuntimeError):
    """A downloaded file didn't match its pinned SHA-256."""


def tier_for_size(size):
    for tier, info in MODELS.items():
        if info["size"] == size:
            return tier
    return None


def engine(size):
    """"canary", "sherpa" (Parakeet), "sravaani", "maya" or, for
    faster-whisper models, "whisper"."""
    return MODELS.get(tier_for_size(size) or "", {}).get("engine", "whisper")


def has_own_files(size):
    """True for a model stored as plain files checked by SHA-256 (sherpa-onnx
    models), False for a faster-whisper repo."""
    return bool(MODELS.get(tier_for_size(size) or "", {}).get("files"))


def sherpa_dir(size, base=None):
    """The folder a sherpa model's files live in (whether or not they are
    there yet)."""
    base = models_dir() if base is None else Path(base)
    return Path(base) / size


def voice_tiers():
    """Tiers to show, in order: every current one, plus a retired one
    while its files are still on the PC."""
    return [t for t, i in MODELS.items() if not i.get("retired") or is_downloaded(i["size"])]


def pinned(size):
    """The MODELS entry of `size` with the files to download for the dictation
    language: Best has other ones for Italian, Portuguese and Dutch."""
    info = MODELS.get(tier_for_size(size) or "", {})
    if "multilingual" in info and config.SPEECH_SERVICE in info["languages"][1:]:
        return dict(info, **info["multilingual"])
    return info


def languages_of(size):
    """The language ids (languages.py) this model types. Best on this PC in
    its English version types only that."""
    info = MODELS.get(tier_for_size(size) or "", {})
    if "multilingual" in info and _marker_revision(sherpa_dir(size)) == info["revision"]:
        return ("us_english",)
    return info.get("languages", ("us_english",))


def tiers_for(service):
    """Current tiers that type language `service`, the default first."""
    return [t for t, i in MODELS.items()
            if not i.get("retired") and service in i["languages"]]


def fits(tier, ram=None):
    """Whether this PC has the installed memory for `tier`."""
    return hardware.fits(MODELS[tier]["min_ram_gb"], ram)


def available(tier):
    """False for a model there is nowhere to download from yet and that
    isn't on this PC: it isn't mentioned at all."""
    if MODELS[tier].get("engine") != "maya" or MAYA_BASE_URL:
        return True
    return is_downloaded(MODELS[tier]["size"])


def offered(tier, ram=None):
    """Whether Settings shows this model: it fits the PC, or it is already
    on it (never hidden, so it can still be used and deleted)."""
    return available(tier) and (fits(tier, ram) or is_downloaded(MODELS[tier]["size"]))


def is_hindi(size):
    return "hindi" in languages_of(size)


def grammar_offered(installed, ram=None):
    return installed or hardware.fits(GRAMMAR_MIN_RAM_GB, ram)


def too_big(label):
    """The one line shown instead of a model this PC can't hold."""
    return f"{label} needs more memory than this PC has."


def low_free_memory(size):
    """True when there is less free memory right now than the model needs
    at its peak: only worth a warning, free memory changes by the minute."""
    free = hardware.free_ram_mb()
    info = MODELS.get(tier_for_size(size) or "")
    return bool(free and info and free < info["ram_mb"])


def model_for_language(service, previous=""):
    """A downloaded model that types `service`: the one used before if it
    does, else the first; None when there is none."""
    sizes = [MODELS[t]["size"] for t in tiers_for(service)]
    sizes.sort(key=lambda s: s != previous)
    return next((s for s in sizes if is_downloaded(s)), None)


def default_size():
    """The voice model for a new Local setup."""
    return MODELS[DEFAULT_TIER]["size"]


def choose_voice_model(saved, current, ram=None, service="us_english"):
    """The voice model to run with at startup. `saved` is what
    settings.load_into_config applied, `current` is config.MODEL_SIZE after
    it, `service` the dictation language.
    - Hindi: the Hindi model, if the PC can hold it (or has it).
    - A saved Canary stays.
    - A saved Best that is downloaded stays (when it types the language).
    - Never saved, only Best on the PC: Best.
    - Anything else (a saved Fast or Accurate, a Best that is gone): Canary,
      or Best when the language needs it and the PC can hold it."""
    canary, best = MODELS["canary"]["size"], MODELS["best"]["size"]
    saved_size = saved.get("model_size")
    hindi, accurate = MODELS["hindi_fast"], MODELS["hindi_accurate"]
    if service in hindi["languages"]:
        # The Hindi model picked before; else Fast, else whichever is there.
        if saved_size == accurate["size"] and is_downloaded(saved_size):
            return saved_size
        if not is_downloaded(hindi["size"]) and is_downloaded(accurate["size"]):
            return accurate["size"]
        if offered("hindi_fast", ram):
            return hindi["size"]
    if saved_size == canary:
        return canary
    if service in MODELS["best"]["languages"]:
        if is_downloaded(best) and (saved_size == best or service != "us_english"):
            return best
        if service not in MODELS["canary"]["languages"] and fits("best", ram):
            return best
    if not saved_size and not is_downloaded(canary) and is_downloaded(best):
        return best
    return canary


def old_model(saved_size, chosen, service="us_english"):
    """For an upgrade: a model already on the PC to keep dictating with
    while `chosen` downloads, or None. Only when the saved choice is not a
    current one (a model the user deleted isn't quietly replaced). The one
    used before comes first; one that types the language before one that
    doesn't."""
    current = {i["size"] for i in MODELS.values() if not i.get("retired")}
    if saved_size in current or is_downloaded(chosen):
        return None
    sizes = [saved_size] + [MODELS[t]["size"] for t in ("best", "accurate", "fast")]
    have = [s for s in sizes
            if tier_for_size(s) and s != chosen and not is_hindi(s) and is_downloaded(s)]
    have.sort(key=lambda s: service not in languages_of(s))
    return have[0] if have else None


def english_only(size):
    """True when the model only knows English, so the language is fixed
    instead of detected (detection costs time and can guess wrong)."""
    info = MODELS.get(tier_for_size(size) or "", {})
    return size.endswith(".en") or bool(info.get("english_only"))


def ram_mb(size, grammar_on):
    """About how much RAM Talkative uses in Local mode with this voice
    model, plus the grammar model when it's switched on."""
    info = MODELS[tier_for_size(size) or DEFAULT_TIER]
    return APP_RAM_MB + info["ram_mb"] + (GRAMMAR_RAM_MB if grammar_on else 0)


def gb(mb):
    """'0.6 GB' style text for a size in MB."""
    return f"{mb / 1000:.1f} GB"


_models_dir = None


def _under(path, parent):
    try:
        Path(path).resolve().relative_to(Path(parent).resolve())
        return True
    except (ValueError, OSError):
        return False


# Written into a models folder beside the EXE when the app makes it; the
# uninstaller deletes that folder only when this file is in it, so it can
# never remove a folder of the user's that happens to be called "models".
MODELS_MARKER = ".talkative-models"


def _writable(d):
    """d (the folder the models would go in, usually not there yet) can be
    created: probed in its parent, which is left as it was."""
    try:
        probe = d.parent / ".talkative-write-test"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def _has_models(d):
    """Any non-empty folder in d; False (not an error) when d can't be read."""
    try:
        return d.is_dir() and any(p.is_dir() and any(p.iterdir()) for p in d.iterdir())
    except OSError:
        return False


def choose_models_dir(exe=None, frozen=None, store=None, profile=None, default=None):
    """Where the models live (2026-11-23, user: let people pick where
    Talkative installs, and have the models follow, so installing on D:
    really keeps the gigabytes off C:).

    - Installed copy outside the user's profile (the installer's "Install
      location"): <install folder>\\models.
    - Otherwise, from source, the Store build, or the default install
      under %LOCALAPPDATA%\\Programs: %LOCALAPPDATA%\\Talkative\\models.
    - Models already in %LOCALAPPDATA%\\Talkative\\models are kept there
      (no surprise re-download for existing installs), and an install
      folder that can't be written falls back there too.
    Arguments are for tests; the app calls models_dir()."""
    import sys

    from . import packaging
    default = Path(default) if default else settings_dir() / "models"
    exe = Path(exe or sys.executable)
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    store = packaging.is_store_build() if store is None else store
    profile = profile or os.environ.get("USERPROFILE", "")
    if not frozen or store or (profile and _under(exe, profile)):
        return default
    # Only an installed copy (the installer's uninstaller sits beside it):
    # a portable EXE in Downloads or on a stick, or the dev root copy, keeps
    # using %LOCALAPPDATA% and leaves nothing beside itself (neutral QA
    # 2026-11-23).
    if not (exe.parent / "unins000.exe").exists():
        return default
    if _has_models(default):
        return default
    beside = exe.parent / "models"
    return beside if _writable(beside) else default


def models_dir():
    """Chosen once per run (see choose_models_dir), so it can't change
    under a download or a loaded model."""
    global _models_dir
    if _models_dir is None:
        _models_dir = choose_models_dir()
    _models_dir.mkdir(parents=True, exist_ok=True)
    if _models_dir != settings_dir() / "models":
        marker = _models_dir / MODELS_MARKER
        if not marker.exists():
            try:
                marker.write_text("Talkative's speech and grammar models.\n", encoding="utf-8")
            except OSError:
                pass
    return _models_dir


def _repo_dir(size, base=None):
    if has_own_files(size):
        d = sherpa_dir(size, base)
        return d if d.is_dir() else None
    base = models_dir() if base is None else Path(base)
    if "/" in size:  # a Hugging Face repo id: "distil-whisper/distil-large-v3.5-ct2"
        repo = base / ("models--" + size.replace("/", "--"))
        return repo if repo.is_dir() else None
    return next(base.glob(f"models--*faster-whisper-{size}"), None)


def is_downloaded(size):
    repo = _repo_dir(size)
    if repo is None:
        return False
    if has_own_files(size):
        info = MODELS[tier_for_size(size)]
        if info.get("engine") == "maya" and not llama_engine.present():
            return False
        names = info["files"]
        if "multilingual" in info and _marker_revision(repo) != info["revision"]:
            names = info["multilingual"]["files"]
        return (repo / VERIFIED_MARKER).exists() and all(
            (repo / name).is_file() for name in names)
    return any(repo.glob("snapshots/*/model.bin"))


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_files(folder, files):
    """Names in `files` ({name: sha256}) that are missing from `folder`
    or don't match their hash."""
    folder = Path(folder)
    return [name for name, want in files.items()
            if not (folder / name).is_file() or _sha256(folder / name) != want]


def _stop_if(cancel):
    if cancel is not None and cancel.is_set():
        raise llama_engine.DownloadCancelled("The download was cancelled.")


def _progress_that_stops(cancel):
    """The library has no way to stop a download, but it reports every piece
    it gets to a progress bar: this one raises once `cancel` is set."""
    from huggingface_hub import constants
    from huggingface_hub.utils import tqdm

    # Pieces of 10 MB would keep Cancel waiting on a slow connection.
    constants.DOWNLOAD_CHUNK_SIZE = 1 << 20

    class Progress(tqdm):
        def update(self, n=1):
            _stop_if(cancel)
            return super().update(n)

    return Progress


def _download_sherpa(info, base=None, cancel=None):
    from huggingface_hub import snapshot_download

    d = sherpa_dir(info["size"], base)
    d.mkdir(parents=True, exist_ok=True)
    (d / VERIFIED_MARKER).unlink(missing_ok=True)
    snapshot_download(info["repo"], revision=info["revision"],
                      allow_patterns=list(info["files"]), local_dir=str(d),
                      tqdm_class=_progress_that_stops(cancel) if cancel else None)
    _stop_if(cancel)
    bad = check_files(d, info["files"])
    _stop_if(cancel)
    if bad:
        shutil.rmtree(d, ignore_errors=True)
        raise DownloadCheckFailed(
            "The downloaded voice model didn't pass its safety check "
            f"({', '.join(bad)}), so it was removed. Please try again.")
    # An unfinished download of Best's other version may have left files here.
    for name in MODELS["best"]["files"]:
        if info.get("engine") == "sherpa" and name not in info["files"]:
            (d / name).unlink(missing_ok=True)
    if info.get("engine") == "sherpa":
        from . import parakeet

        parakeet.write_bpe_vocab(d)  # hotwords need it (Best)
    (d / VERIFIED_MARKER).write_text(info["revision"] + "\n", encoding="utf-8")


# A corrected version of a model already on the PC is downloaded beside it,
# so dictation goes on with the old files, and put in place when the model is
# next loaded.
UPDATE_SUFFIX = ".new"


def _marker_revision(folder):
    try:
        return (folder / VERIFIED_MARKER).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def update_available(size):
    """True when `size` is on the PC in an older revision than the pinned one
    and the new one isn't here yet."""
    want = pinned(size).get("revision")
    if not want or not is_downloaded(size):
        return False
    return (_marker_revision(sherpa_dir(size)) != want
            and _marker_revision(sherpa_dir(size + UPDATE_SUFFIX)) != want)


def apply_update(size, base=None):
    """Put a downloaded new revision in place of the old files. False when
    there is none, or when the old files are in use: then the old ones stay
    and it is tried again at the next load."""
    want = pinned(size).get("revision")
    folder = sherpa_dir(size, base)
    new, old = sherpa_dir(size + UPDATE_SUFFIX, base), sherpa_dir(size + ".old", base)
    if not want or _marker_revision(new) != want:
        return False
    shutil.rmtree(old, ignore_errors=True)
    try:
        if folder.exists():
            folder.rename(old)
        new.rename(folder)
    except OSError as exc:
        if old.exists() and not folder.exists():
            old.rename(folder)
        logging.getLogger(__name__).info("new voice model files not in place yet: %s", exc)
        return False
    shutil.rmtree(old, ignore_errors=True)
    return True


# Voice models being downloaded now: size -> the event that cancels it, or
# None for the setup's own download, which has no Cancel. Kept here, not in the
# Settings window, so a window opened again still shows the download.
_downloads = {}
_downloads_lock = threading.Lock()


def downloading(size):
    return size in _downloads


def can_cancel(size):
    cancel = _downloads.get(size)
    return cancel is not None and not cancel.is_set()


def cancelling(size):
    cancel = _downloads.get(size)
    return cancel is not None and cancel.is_set()


def cancel_download(size):
    cancel = _downloads.get(size)
    if cancel is not None:
        cancel.set()


def download(size, cancel=None):
    """Blocking download into the app model folder (call from a worker
    thread). Raises on failure; a partial download is not reported as
    downloaded by is_downloaded (it checks for model.bin, or a sherpa
    model's verified marker).

    With `cancel` (a threading.Event), cancel_download(size) stops it: the
    unfinished files are deleted and llama_engine.DownloadCancelled is raised. A
    version already here is not touched by cancelling its update."""
    with _downloads_lock:
        # Two at once would write the same files, and cancelling one would
        # delete the other's.
        if size in _downloads:
            raise RuntimeError("This model is already being downloaded.")
        _downloads[size] = cancel
    updating = False
    try:
        updating = has_own_files(size) and update_available(size)
        _download(size, cancel)
    except Exception as exc:
        if cancel is None or not cancel.is_set():
            raise
        # Whatever stopped it (a dropped connection too), the user wanted out.
        _discard_unfinished(size, updating)
        raise llama_engine.DownloadCancelled("The download was cancelled.") from exc
    finally:
        _downloads.pop(size, None)


def _discard_unfinished(size, updating):
    if updating:
        shutil.rmtree(sherpa_dir(size + UPDATE_SUFFIX), ignore_errors=True)
    elif not has_own_files(size) or is_downloaded(size):
        return
    elif engine(size) == "maya":
        if _marker_revision(sherpa_dir(size)):
            return  # only the engine was missing: the checked model stays
        llama_engine.remove_model(sherpa_dir(size))  # the engine too, unless "S1-mini" needs it
    else:
        shutil.rmtree(sherpa_dir(size), ignore_errors=True)


def _download(size, cancel):
    if engine(size) == "maya":
        from . import maya

        maya.download(sherpa_dir(size), MODELS[tier_for_size(size)]["files"], MAYA_BASE_URL,
                      cancel=cancel)
        return
    if has_own_files(size):
        info = pinned(size)
        if update_available(size):
            _download_sherpa(dict(info, size=size + UPDATE_SUFFIX), cancel=cancel)
            apply_update(size)
            return
        _download_sherpa(info, cancel=cancel)
        return
    from faster_whisper.utils import download_model

    download_model(size, cache_dir=str(models_dir()))


def adopt(size):
    """Maya files put there by hand, without the verified marker: check them
    once and mark them. Hashing takes a few seconds, so call from a worker
    thread."""
    repo = _repo_dir(size)
    if engine(size) != "maya" or repo is None or (repo / VERIFIED_MARKER).exists():
        return
    from . import maya

    files = MODELS[tier_for_size(size)]["files"]
    try:
        if (all((repo / n).is_file() for n in files) and not check_files(repo, files)
                and llama_engine.adopt()):
            maya.mark_verified(repo)
    except OSError:
        pass


def shown_name(tier):
    """What the user sees this voice model called: its card's title (the
    retired ones have no card and keep their old name)."""
    info = MODELS[tier]
    return info.get("card_title", info["label"])


def can_delete(size, in_use=()):
    """Whether voice model `size` may be deleted: not one in use (`in_use`,
    a size or several: the chosen one and the loaded one) and not the last
    voice model on the PC."""
    protected = {in_use} if isinstance(in_use, str) else set(in_use)
    if size in protected:
        return False
    return any(i["size"] != size and is_downloaded(i["size"]) for i in MODELS.values())


def delete(size, in_use=()):
    """Delete voice model `size`; False, with nothing touched, when
    can_delete says no."""
    if not can_delete(size, in_use):
        return False
    repo = _repo_dir(size)
    if has_own_files(size):
        shutil.rmtree(sherpa_dir(size + UPDATE_SUFFIX), ignore_errors=True)
    if repo is None:
        return True
    if engine(size) == "maya":
        llama_engine.remove_model(repo)  # the engine too, unless "S1-mini" needs it
    else:
        shutil.rmtree(repo, ignore_errors=True)
    return True


def folder_mb(path):
    """MiB of files under `path` (0 if missing), partial downloads included."""
    total = 0
    if path is None or not Path(path).is_dir():
        return 0.0
    for p in Path(path).rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total / (1024 * 1024)


def download_percent(done_mb, needed_mb, finished=False):
    """0-100 for a progress bar; never 100 before the download ends."""
    if finished:
        return 100
    if needed_mb <= 0:
        return 0
    return max(0, min(99, int(done_mb / needed_mb * 100)))


def speech_download_mb(size):
    """MiB of this voice model on disk so far (its Hugging Face cache
    folder holds the partial files while downloading)."""
    if has_own_files(size):
        updating = update_available(size)
        return folder_mb(sherpa_dir(size + UPDATE_SUFFIX if updating else size))
    if "/" in size:
        return folder_mb(models_dir() / ("models--" + size.replace("/", "--")))
    return folder_mb(_repo_dir(size))


def storage_used_mb():
    total = 0
    for path in models_dir().rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            pass
    return total / (1024 * 1024)


def migrate_from_hf_cache():
    """One-time copy of already-downloaded faster-whisper models from the
    shared Hugging Face cache into the app folder, so existing users don't
    re-download. The shared cache is left untouched (other tools may use
    it)."""
    old_hub = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".cache" / "huggingface" / "hub"
    if not old_hub.is_dir():
        return
    for info in MODELS.values():
        size = info["size"]
        if info.get("files") or info.get("retired") or is_downloaded(size):
            continue
        source = _repo_dir(size, base=old_hub)
        if source is not None and any(source.glob("snapshots/*/model.bin")):
            try:
                shutil.copytree(source, models_dir() / source.name, dirs_exist_ok=True)
            except Exception:
                pass
