__version__ = "1.4.1"
import os as _os
import sys as _sys
import types as _types

# Model downloads over plain HTTPS, not Hugging Face's Xet engine: Xet
# writes each file in a few big pieces at the end, so the Settings
# progress bars (which read bytes on disk) jumped 0% -> 69% -> done.
# Over HTTPS the file grows steadily; same speed here (2026-11-11, 0.5 GB
# in 18 s). Must be set before huggingface_hub is first imported.
_os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
_os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
# Someone signed in to Hugging Face on this PC: their token isn't sent with
# Talkative's downloads, which are all public (PRIVACY.md).
_os.environ.setdefault("HF_HUB_DISABLE_IMPLICIT_TOKEN", "1")

# faster-whisper imports PyAV (FFmpeg) only to open audio files, which
# Talkative never does: it hands over the recording itself. The EXE leaves
# PyAV out, because its wheel carries the GPL x264 and x265 encoders.
if getattr(_sys, "frozen", False):
    _sys.modules.setdefault("av", _types.ModuleType("av"))
