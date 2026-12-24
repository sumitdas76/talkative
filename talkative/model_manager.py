"""
App-owned speech model storage.

Models live in %LOCALAPPDATA%\\Talkative\\models, or beside the EXE when
it was installed outside the user's profile (choose_models_dir; not the
shared Hugging Face cache), so deleting them from the UI can't surprise other tools and
"storage used" is accurate. Downloads go through faster-whisper's own
download helper pointed at this folder; the same folder is passed to
WhisperModel as download_root at load time.

Voice model (MODELS): Canary 180M Flash only, since 2026-12-24 (9.9% word
errors on 59 real clips in about half a second; canary.py). Fast (small.en),
Best (Parakeet v3) and Accurate (distil-large-v3.5) are gone; files of
theirs already on a PC are left alone.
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
        "english_only": True,
        "label": "Canary",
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
    """"canary" for Canary, "whisper" for faster-whisper models."""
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
    """Tiers to show as cards, in order: every current one, plus a retired
    one while its files are still on the PC."""
    return [t for t, i in MODELS.items() if not i.get("retired") or is_downloaded(i["size"])]


def default_size(ram=None):
    """The voice model for a new Local setup."""
    return MODELS[DEFAULT_TIER]["size"]


def choose_voice_model(saved, current, ram=None):
    """The voice model to run with at startup: the saved one while it is
    still offered, else the default (a saved Fast, Best or Accurate)."""
    return current if tier_for_size(current) else default_size()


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
    (d / VERIFIED_MARKER).write_text(info["revision"] + "\n", encoding="utf-8")


def download(size):
    """Blocking download into the app model folder (call from a worker
    thread). Raises on failure; a partial download is not reported as
    downloaded by is_downloaded (it checks for model.bin, or a sherpa
    model's verified marker)."""
    if has_own_files(size):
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
    if has_own_files(size):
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
        if info.get("files") or is_downloaded(size):
            continue
        source = _repo_dir(size, base=old_hub)
        if source is not None and any(source.glob("snapshots/*/model.bin")):
            try:
                shutil.copytree(source, models_dir() / source.name, dirs_exist_ok=True)
            except Exception:
                pass
