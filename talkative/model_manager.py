"""
App-owned speech model storage.

Models live in %LOCALAPPDATA%\\Talkative\\models, or beside the EXE when
it was installed outside the user's profile (choose_models_dir; not the
shared Hugging Face cache), so deleting them from the UI can't surprise other tools and
"storage used" is accurate. Downloads go through faster-whisper's own
download helper pointed at this folder; the same folder is passed to
WhisperModel as download_root at load time.

Voice models (MODELS): Fast (small.en) and, since 2026-11-29, Best
(Parakeet TDT 0.6B v3 on sherpa-onnx: 8.3% word errors in about 0.4 s on
59 real clips, against Fast's 16.4% in 1.3 s). Best is the default for a
new Local setup when the PC has the memory (default_size). Accurate
(distil-large-v3.5, 12.4% in about 5 s, back from 2026-11-11) is retired:
Best beats it on errors, speed and download. Its card only shows while
its files are on the PC, so its users can keep it until they switch and
delete it themselves.
"""

import hashlib
import os
import shutil
from pathlib import Path

from .settings import settings_dir

# RAM figures shown in Settings > General > Local, measured 2026-11-11 with
# tools/grammar_eval/ram_probe.py (working set while loaded, 60 s
# dictation; loading briefly peaks higher). APP_RAM_MB is Talkative
# itself with no model (UI, hotkey hook, audio).
APP_RAM_MB = 200
GRAMMAR_RAM_MB = 1700
# Bytes on disk once downloaded (MiB, measured 2026-11-11): the progress
# bar's 100%. A later model update may differ a little, so the bar stops
# at 99% until the download really ends.
GRAMMAR_DOWNLOAD_MB = 1486

MODELS = {
    "fast": {
        "size": "small.en",
        "label": "Fast",
        "tagline": "Instant response",
        "approx": "about 0.5 GB",
        "download_gb": 0.5,
        "download_mb": 464,
        "ram_mb": 400,
        # Shown while switching to it (load measured 2026-11-11: ~1.5 s / 12 s).
        "load_note": "a few seconds",
        # Card bullets in Settings; download size and RAM are added after.
        # Card text kept to one line per bullet (2026-11-23), so General
        # fits 1366x768 without scrolling.
        "points": ["Text in 1–2 seconds", "Less accurate with accents"],
        "advice": "Pick this if the PC is short on memory.",
    },
    # Parakeet TDT 0.6B v3 (NVIDIA, CC-BY-4.0), int8 by sherpa-onnx; added
    # 2026-11-29 (docs/PROJECT_CHECKS.md "Feature 2026-11-29"). Not a
    # Hugging Face faster-whisper repo: four ONNX/text files from a pinned
    # revision, each checked against its SHA-256 after download. Not in
    # updater.MANAGED (pinned, like Accurate).
    "best": {
        "size": "parakeet-tdt-0.6b-v3-int8",
        "engine": "sherpa",
        "repo": "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
        "revision": "ed5d745623472f97cfc2e6c2916ee248798fc5a8",
        "files": {
            "encoder.int8.onnx": "1afbe69c1ffdabee94755f42e4daf1d93549131a3da11356bda84fcef0f2c479",
            "decoder.int8.onnx": "0222a86147299d4dee90edf95b6d13827edb42ad8b7c9cf0b2582f030937c0b5",
            "joiner.int8.onnx": "cbd02f3696e9944970111fb439d9c3fd365a80374565f13f2b9c7007d253fc98",
            "tokens.txt": "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d",
        },
        "label": "Best",
        "tagline": "Fast and accurate",
        "approx": "about 0.7 GB",
        "download_gb": 0.7,
        "download_mb": 640,
        # Working set 730 MB loaded, 1690 MB peak on a 60 s dictation
        # (tools/parakeet_study/lang_parakeet.py, 2026-11-29).
        "ram_mb": 1700,
        "load_note": "a few seconds",
        "points": ["Text in under a second", "About half Fast's mistakes"],
        "advice": "Best results if this PC has the memory.",
    },
    "accurate": {
        "size": "distil-whisper/distil-large-v3.5-ct2",
        "english_only": True,
        # Retired 2026-11-29 (Best replaces it): no card unless downloaded.
        "retired": True,
        "label": "Accurate",
        "tagline": "Fewer mistakes",
        "approx": "about 1.5 GB",
        "download_gb": 1.5,
        "download_mb": 1446,
        "ram_mb": 900,
        "load_note": "about 10 to 20 seconds",
        "points": ["Text in about 5 seconds", "About 25% fewer mistakes"],
        "advice": "Retired: Best is faster and makes fewer mistakes.",
    },
}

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
    """"sherpa" for Parakeet, "whisper" for faster-whisper models."""
    return MODELS.get(tier_for_size(size) or "", {}).get("engine", "whisper")


def sherpa_dir(size, base=None):
    """The folder a sherpa model's files live in (whether or not they are
    there yet)."""
    base = models_dir() if base is None else Path(base)
    return Path(base) / size


def voice_tiers():
    """Tiers to show as cards, in order: every current one, plus a retired
    one while its files are still on the PC."""
    return [t for t, i in MODELS.items() if not i.get("retired") or is_downloaded(i["size"])]


# Best needs about 1.9 GB with the app at its peak; Windows reports an
# "8 GB" PC as about 7.7 GB, so 8 GB and up get Best by default.
BEST_MIN_RAM_GB = 7


def default_size(ram=None):
    """The voice model for a new Local setup: Best when the PC has the
    memory, else Fast (also when the memory can't be read)."""
    from . import hardware

    ram = hardware.ram_gb() if ram is None else ram
    return MODELS["best" if ram and ram >= BEST_MIN_RAM_GB else "fast"]["size"]


def choose_voice_model(saved, current, ram=None):
    """The voice model to run with at startup. `saved` is what
    settings.load_into_config applied, `current` is config.MODEL_SIZE
    after it.
    - A model the user chose (saved) stands, unless it is retired and its
      files are gone.
    - Never chosen, but a model is on the PC (installs from before
      model_size was saved): that model, the default first.
    - Otherwise a new Local setup: default_size()."""
    info = MODELS.get(tier_for_size(current) or "")
    if "model_size" in saved and not (info and info.get("retired") and not is_downloaded(current)):
        return current
    if "model_size" not in saved:
        if is_downloaded(current):
            return current
        for t in voice_tiers():
            if is_downloaded(MODELS[t]["size"]):
                return MODELS[t]["size"]
    return default_size(ram)


def english_only(size):
    """True when the model only knows English, so the language is fixed
    instead of detected (detection costs time and can guess wrong)."""
    info = MODELS.get(tier_for_size(size) or "", {})
    return size.endswith(".en") or bool(info.get("english_only"))


def ram_mb(size, grammar_on):
    """About how much RAM Talkative uses in Local mode with this voice
    model, plus the grammar model when it's switched on."""
    info = MODELS.get(tier_for_size(size) or "fast", MODELS["fast"])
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
    if engine(size) == "sherpa":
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
    if engine(size) == "sherpa":
        info = MODELS[tier_for_size(size)]
        return (repo / VERIFIED_MARKER).exists() and all(
            (repo / name).is_file() for name in info["files"])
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


def _download_sherpa(info, base=None):
    from huggingface_hub import snapshot_download

    from . import parakeet

    d = sherpa_dir(info["size"], base)
    d.mkdir(parents=True, exist_ok=True)
    (d / VERIFIED_MARKER).unlink(missing_ok=True)
    snapshot_download(info["repo"], revision=info["revision"],
                      allow_patterns=list(info["files"]), local_dir=str(d))
    bad = check_files(d, info["files"])
    if bad:
        shutil.rmtree(d, ignore_errors=True)
        raise DownloadCheckFailed(
            "The downloaded voice model didn't pass its safety check "
            f"({', '.join(bad)}), so it was removed. Please try again.")
    parakeet.write_bpe_vocab(d)
    (d / VERIFIED_MARKER).write_text(info["revision"] + "\n", encoding="utf-8")


def download(size):
    """Blocking download into the app model folder (call from a worker
    thread). Raises on failure; a partial download is not reported as
    downloaded by is_downloaded (it checks for model.bin, or a sherpa
    model's verified marker)."""
    if engine(size) == "sherpa":
        _download_sherpa(MODELS[tier_for_size(size)])
        return
    from faster_whisper.utils import download_model

    download_model(size, cache_dir=str(models_dir()))


def delete(size):
    repo = _repo_dir(size)
    if repo is not None:
        shutil.rmtree(repo, ignore_errors=True)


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
    if engine(size) == "sherpa":
        return folder_mb(sherpa_dir(size))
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
        if info.get("engine") == "sherpa" or is_downloaded(size):
            continue
        source = _repo_dir(size, base=old_hub)
        if source is not None and any(source.glob("snapshots/*/model.bin")):
            try:
                shutil.copytree(source, models_dir() / source.name, dirs_exist_ok=True)
            except Exception:
                pass
