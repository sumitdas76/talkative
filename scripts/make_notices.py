"""Writes THIRD-PARTY-NOTICES.txt: the licence of every library and model
Talkative contains or downloads. Run it after changing a dependency:

    .venv\\Scripts\\python scripts\\make_notices.py [--check dist\\Talkative.exe]

--check: fails if the EXE holds a library this file doesn't cover, or one
that must stay out (FFmpeg with x264/x265, PortAudio's ASIO build).
"""
import importlib.metadata as md
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "THIRD-PARTY-NOTICES.txt"
TEXTS = ROOT / "scripts" / "licences"
# Every package in the EXE -> its top-level modules (as --check sees them).
PACKAGES = {
    "anyio": "anyio", "attrs": "attr attrs", "certifi": "certifi",
    "charset-normalizer": "charset_normalizer", "click": "click", "colorama": "colorama",
    "comtypes": "comtypes", "ctranslate2": "ctranslate2", "defusedxml": "defusedxml",
    "faster-whisper": "faster_whisper", "filelock": "filelock", "fsspec": "fsspec", "h11": "h11",
    "hf-xet": "hf_xet", "httpcore": "httpcore", "httpx": "httpx",
    "huggingface_hub": "huggingface_hub", "idna": "idna", "markdown-it-py": "markdown_it",
    "mdurl": "mdurl", "numpy": "numpy", "onnxruntime": "onnxruntime", "packaging": "packaging",
    "pillow": "PIL", "Pygments": "pygments", "pynput": "pynput", "pyperclip": "pyperclip",
    "pystray": "pystray", "pywin32": "pythoncom pywintypes win32timezone win32 pywin32_system32",
    "PyYAML": "yaml _yaml", "requests": "requests", "rich": "rich",
    "setuptools": "setuptools _distutils_hack pkg_resources", "sherpa_onnx": "sherpa_onnx", "six": "six",
    "sounddevice": "sounddevice _sounddevice _sounddevice_data", "tokenizers": "tokenizers",
    "tomli": "tomli", "tqdm": "tqdm", "typing_extensions": "typing_extensions",
    "uiautomation": "uiautomation", "urllib3": "urllib3", "winrt-runtime": "winrt",
    "pyinstaller": "pyi_splash",
}
BANNED = ("x264", "x265", "avcodec", "-asio.dll")
# Packages whose wheel holds no licence file.
OWN_TEXT = {"ctranslate2": "ctranslate2.txt", "tokenizers": "apache-2.0.txt"}

HEAD = """Talkative: third-party notices
==============================

Talkative itself is under the MIT License (see LICENSE). It contains, or
downloads when you choose them, the work below, each under its own licence.

pynput and pystray are under the GNU LGPL v3. Talkative's source and its
build script (scripts/build_exe.ps1) are public at
https://github.com/sumitdas76/talkative, so you can rebuild it with your
own version of either.


PART 1. MODELS AND ENGINES TALKATIVE DOWNLOADS
==============================================

English - Canary 180M Flash, by NVIDIA. CC BY 4.0
  (https://creativecommons.org/licenses/by/4.0/).
  https://huggingface.co/nvidia/canary-180m-flash
  Changed: converted to ONNX and quantised to int8 by the sherpa-onnx project
  (https://huggingface.co/csukuangfj/sherpa-onnx-nemo-canary-180m-flash-en-es-de-fr-int8).

Names and terms: Parakeet Unified EN 0.6B, by NVIDIA.
  Licensed by NVIDIA Corporation under the NVIDIA Open Model License
  (its text is at the end of Part 1).
  https://huggingface.co/nvidia/parakeet-unified-en-0.6b
  Changed: converted to ONNX and quantised to int8 by the sherpa-onnx project
  (https://huggingface.co/csukuangfj2/sherpa-onnx-nemo-parakeet-unified-en-0.6b-int8-non-streaming).

Names and terms, for Italian, Portuguese and Dutch: Parakeet TDT 0.6B v3, by
  NVIDIA. CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).
  https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3
  Changed: converted to ONNX and quantised to int8 by the sherpa-onnx project
  (https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8).

Mostly Hindi: SraVaani 1.0, by SPIRE Lab and ARTPARK, IISc Bangalore. MIT.
  https://huggingface.co/ARTPARK-IISc/SraVaani-1.0
  Changed: converted to ONNX and quantised to int8
  (https://huggingface.co/chrissmartin/sravaani-1.0-int8-onnx).
  Its licence is downloaded with it and is also in Part 2.

Hinglish: Maya Transcribe, by Maya Research. Apache License 2.0.
  https://huggingface.co/maya-research/maya-transcribe
  Based on Qwen3-ASR-0.6B by Qwen (Apache License 2.0).
  Changed: converted to GGUF and quantised to 8 bit by Talkative.
  Its LICENSE and NOTICE are downloaded with it.

Optimize Narration: "S1-mini" by "Superwhisper". Apache License 2.0 with a
  naming term. https://huggingface.co/superwhisper/s1-mini-GGUF
  Based on Qwen3-0.6B by Qwen (Apache License 2.0). Not changed.
  Its LICENSE and NOTICE are downloaded with it.

llama.cpp, which runs Maya Transcribe and S1-mini. MIT. Licence below; it is
  also downloaded with it, with that of the LLVM OpenMP library.

Older voice models, no longer offered but still used where installed:
  Whisper small.en by OpenAI (MIT), converted by SYSTRAN; Distil-Whisper
  large-v3.5 by Hugging Face (MIT); Qwen2.5-1.5B-Instruct by Qwen (Apache
  License 2.0), converted to CTranslate2 int8.
"""


def section(title, text):
    return f"\n\n{'-' * 72}\n{title}\n{'-' * 72}\n\n{text.strip()}\n"


def read(path):
    return Path(path).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def package_text(name):
    dist = md.distribution(name)
    wanted = ("licen", "copying", "notice", "thirdparty")
    files = [f for f in dist.files or [] if any(w in f.name.lower() for w in wanted)
             and f.suffix.lower() in ("", ".txt", ".md", ".rst", ".lgpl", ".apache", ".bsd")
             # setuptools carries build tools that aren't in the EXE.
             and "_vendor" not in str(f)]
    seen, parts = set(), []
    for f in files:
        text = read(f.locate()).strip()
        if text and text not in seen:
            seen.add(text)
            parts.append(text)
    if name in OWN_TEXT:
        parts.append(read(TEXTS / OWN_TEXT[name]).strip())
    if not parts:
        raise SystemExit(f"{name}: no licence text found")
    lic = dist.metadata.get("License-Expression") or ""
    return f"{name} {dist.version}" + (f" ({lic})" if lic else ""), "\n\n".join(parts)


def build():
    out = [HEAD, section("llama.cpp", read(TEXTS / "llama.txt")),
           section("NVIDIA Open Model License (Parakeet Unified EN 0.6B)",
                   read(TEXTS / "nvidia-open-model.txt")),
           "\n\nPART 2. DATA INSIDE TALKATIVE\n=============================",
           section("Hindi word lists and SraVaani", read(ROOT / "talkative/data/hindi/NOTICE.txt")),
           "\n\nPART 3. SOFTWARE INSIDE TALKATIVE\n=================================="]
    base = Path(sys.base_prefix)
    out.append(section("Python, with OpenSSL, SQLite, libffi and zlib", read(base / "LICENSE.txt")))
    out.append(section("Tcl/Tk", read(base / "tcl/tk8.6/license.terms")))
    out.append(section("PortAudio (used by sounddevice)", read(TEXTS / "portaudio.txt")))
    out.append(section("Silero VAD (used by faster-whisper)", read(TEXTS / "silero.txt")))
    out.append(section("NVIDIA cuDNN and Intel OpenMP runtime (come with CTranslate2)",
                       "cudnn64_9.dll: Copyright NVIDIA Corporation, under the NVIDIA cuDNN licence,\n"
                       "https://docs.nvidia.com/deeplearning/cudnn/eula.html\n"
                       "libiomp5md.dll: Copyright Intel Corporation."))
    out += [section(*package_text(p)) for p in sorted(PACKAGES, key=str.lower)]
    out.append(section("Apache License 2.0 (sherpa-onnx, tokenizers and others above)",
                       read(TEXTS / "apache-2.0.txt")))
    return "".join(out)


def check(exe):
    from PyInstaller.archive.readers import CArchiveReader
    archive = CArchiveReader(exe)
    names = [n.replace("\\", "/") for n in archive.toc]
    pyz = archive.open_embedded_archive(next(n for n in archive.toc if n.lower().startswith("pyz")))
    mods = {n.split(".")[0] for n in pyz.toc} - set(sys.stdlib_module_names)
    known = {m for v in PACKAGES.values() for m in v.split()} | {"talkative"}
    bad = [n for n in names if any(b in n.lower() for b in BANNED)]
    missing = sorted(m for m in mods - known if not m.startswith(("pyi", "_pyi")))
    print("must stay out:", bad or "none", "| not covered:", missing or "none")
    has = "THIRD-PARTY-NOTICES.txt" in names
    print("notices inside:", has)
    return not bad and not missing and has


if __name__ == "__main__":
    if sys.argv[1:2] == ["--check"]:
        sys.exit(0 if check(sys.argv[2]) else 1)
    OUT.write_text(build(), encoding="utf-8", newline="\n")
    print(OUT.name, OUT.stat().st_size, "bytes")
