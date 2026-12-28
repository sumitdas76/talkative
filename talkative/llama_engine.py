"""
llama.cpp's server (llama-server), shared by the models that run in it:
"S1-mini" (s1_cleanup.py) and Hindi - Accurate (maya.py).

One engine folder on disk, <models>/llama-engine (installs from before it
keep theirs in <models>/s1-mini/engine and are not asked to download it
again). It is downloaded once, from llama.cpp's own release, pinned and
checked file by file, and removed only when no model that needs it is left
(remove_model).

A Server is one hidden child process that listens on 127.0.0.1 only, on a
random port, behind a random key, and dies with Talkative (job object).
Its output goes nowhere: no transcript is ever written by it.
"""

import contextlib
import ctypes
import ctypes.wintypes as wt
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from . import model_manager

# The model folders (under <models>) that run in the engine.
USERS = ("s1-mini", "maya-q8")

# llama.cpp (MIT), its CPU build for Windows x64.
ENGINE_TAG = "b13683"
ENGINE_URL = ("https://github.com/ggml-org/llama.cpp/releases/download/"
              f"{ENGINE_TAG}/llama-{ENGINE_TAG}-bin-win-cpu-x64.zip")
ENGINE_SHA256 = "ccda6033fdd95d62093ff3239e4ffc5edaf4eb08691e7457c2bc840f85c8e545"
ENGINE_LICENSE_URL = f"https://raw.githubusercontent.com/ggml-org/llama.cpp/{ENGINE_TAG}/LICENSE"
ENGINE_LICENSE_SHA256 = "94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d"
# The only files taken out of the zip: the server, the libraries it loads
# (its import tables, plus the per-processor ones picked at run time) and
# the licence shipped inside. Each has its SHA-256, so a folder that
# already holds them can be checked without the zip (adopt()).
ENGINE_FILES = {
    "llama-server.exe":
        "fd56e3edf4594ecc323b504fd5a5c5df518d7c21dd87af86a4ca3049e68dba97",
    "llama-server-impl.dll":
        "3b72efd5b14f6f400c01cb999f9b7fe9da2dbc6bd026627f7c9be5393391309f",
    "llama-common.dll":
        "67e0e746e8a19fb2706c13f409dcc64ed20ee6d6e867a5919c0fea8ea5b23eb8",
    "llama.dll":
        "5c335293754cb6cbbc011e2bab6b978e4d57a446a952356bf7c5ce98e1e6d08a",
    "mtmd.dll":
        "60fce779abd04d35ae0dfb3eb382808ae5e049fbde2269d958c2f2670693f3b0",
    "ggml.dll":
        "82346111b06d70a8558bc53e276ecb10bb0cbd683107e887679fe7c2efe8467c",
    "ggml-base.dll":
        "40cab05049213b3ef85c9624e3f9274a78387271d24adcea01c1f619ea6e2091",
    "libomp.dll":
        "1e4222f195d84e7355109d778e751dfe3c085e42c947f7fe3d7853181329dd40",
    "LICENSE-LLVM-OpenMP":
        "fdad1758a9e1f9d5a81e18879b3406772115edc92c24bfa36b70c654f325e8e4",
    "ggml-cpu-alderlake.dll":
        "8c9b4caf3ca111fd7557a25f4913e390b1c75fb3819d27763cd7d66ccb6e82af",
    "ggml-cpu-cannonlake.dll":
        "8cfdf652602df83cc70e8babea358e614086182729e2c9acde3972bbfe7f1451",
    "ggml-cpu-cascadelake.dll":
        "a2d14949c34ee380dfa5c1e7191424c34d4b9ed9d70168ce41a8395c503ad6d0",
    "ggml-cpu-cooperlake.dll":
        "c41c895c47c055333127a8e61f6408cd15da45eee036c0a784cfd583e2073aec",
    "ggml-cpu-haswell.dll":
        "16dd20a37f807a6be04d6fe9cc16990a9138bdc4ce0267806cfd7d193424bc86",
    "ggml-cpu-icelake.dll":
        "4cb23a97c22d3d00a0ad329f2051d809da589e0e5f422994a59066728a8e6b90",
    "ggml-cpu-ivybridge.dll":
        "8c5347ef653bce6baa04c3ddaf5fb4ff48725304af7b2a158cbab0c0287edb91",
    "ggml-cpu-piledriver.dll":
        "7c07074d09e68b8bbd59b5fe847c8e7c089e62c2361c94df6228b4a380ab74d3",
    "ggml-cpu-sandybridge.dll":
        "6ebcb3b787628391043295608d16b342c9a06cfdcd8293a3b5d57920124c7afc",
    "ggml-cpu-sapphirerapids.dll":
        "f8210a5d3dbea18aa5619f905a9edd1ecbef4f52efe793fc32404984999d4693",
    "ggml-cpu-skylakex.dll":
        "4d0798cdd333f00ced0c95fb42fa22f476d51f86f3ed9629fc699132ff178a93",
    "ggml-cpu-sse42.dll":
        "9b48c867ee3aef45afc3d4d9580309b8ccf0fd7d1b9571eeb11bcdd439d02738",
    "ggml-cpu-x64.dll":
        "58f7b6cfb5967b9e535da99b7d57b471ea39cc9326fd881a660406995cb56b38",
    "ggml-cpu-zen4.dll":
        "81b142095bd74ca00bb15d3859bf932f1fc2756a2b3a73a3d90bd9ae13491e16",
}
# llama.cpp's licence at ENGINE_TAG, byte for byte (ENGINE_LICENSE_SHA256):
# the zip doesn't carry it, and adopt() needs no network with it here.
_LLAMA_LICENSE = """MIT License

Copyright (c) 2023-2026 The ggml authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


class DownloadCancelled(RuntimeError):
    pass


_download_lock = threading.Lock()
_downloading = {}  # model folder name -> downloads of that model under way


def _shared_dir():
    return model_manager.models_dir() / "llama-engine"


def _s1_dir():
    """Where the engine was before Maya needed it too."""
    return model_manager.models_dir() / "s1-mini" / "engine"


def engine_dir():
    shared, old = _shared_dir(), _s1_dir()
    if not (shared / "llama-server.exe").is_file() and (old / "llama-server.exe").is_file():
        return old
    return shared


def present():
    return (engine_dir() / "llama-server.exe").is_file()


def adopt():
    """True when the engine is all there and every file matches; adds
    llama.cpp's licence when it is missing. Hashing takes a moment, so call
    from a worker thread."""
    engine = engine_dir()
    wanted = {engine / name: sha for name, sha in ENGINE_FILES.items()}
    try:
        if not all(p.is_file() for p in wanted):
            return False
        if not all(model_manager._sha256(p) == sha for p, sha in wanted.items()):
            return False
        licence = engine / "LICENSE-llama.cpp"
        if not licence.is_file():
            licence.write_bytes(_LLAMA_LICENSE.encode("ascii"))
    except OSError:
        return False
    return True


def fetch(url, path, sha256, cancel=None, label="model"):
    """Download url to path, keeping it only if it matches sha256. A file
    already there with that hash is kept and not fetched again."""
    if path.is_file() and model_manager._sha256(path) == sha256:
        return
    part = path.with_name(path.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "Talkative"})
    try:
        with urllib.request.urlopen(request, timeout=30) as reply, open(part, "wb") as f:
            for chunk in iter(lambda: reply.read(1 << 20), b""):
                if cancel is not None and cancel.is_set():
                    raise DownloadCancelled("The download was cancelled.")
                f.write(chunk)
        if model_manager._sha256(part) != sha256:
            raise model_manager.DownloadCheckFailed(
                f"A downloaded {label} file didn't pass its safety check ({path.name}), "
                "so it was removed. Please try again.")
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)


def unpack_engine(archive, folder):
    """Take ENGINE_FILES, and nothing else, out of the zip. The names
    written are ours, never the archive's, so nothing can land outside
    `folder`."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        missing = [n for n in ENGINE_FILES if n not in z.namelist()]
        if missing:
            raise model_manager.DownloadCheckFailed(
                f"The engine's archive is missing {', '.join(missing[:3])}.")
        for name in ENGINE_FILES:
            (folder / name).write_bytes(z.read(name))


@contextlib.contextmanager
def needed(user):
    """Held while `user` (a folder in USERS) downloads, so deleting the
    other model can't take the engine away underneath it."""
    _downloading[user] = _downloading.get(user, 0) + 1
    try:
        yield
    finally:
        _downloading[user] -= 1


def ensure(cancel=None):
    """Put the engine on this PC unless it is already there and matching.
    Blocking; raises on failure or cancel."""
    with _download_lock:
        if adopt():
            return
        engine = engine_dir()
        engine.mkdir(parents=True, exist_ok=True)
        archive = model_manager.models_dir() / "llama-engine.zip"
        fetch(ENGINE_URL, archive, ENGINE_SHA256, cancel, "engine")
        unpack_engine(archive, engine)
        archive.unlink(missing_ok=True)
        fetch(ENGINE_LICENSE_URL, engine / "LICENSE-llama.cpp", ENGINE_LICENSE_SHA256,
              cancel, "engine")


def _in_use(without):
    for user in USERS:
        if user == without:
            continue
        folder = model_manager.models_dir() / user
        if _downloading.get(user) or any(folder.glob("*.gguf")) or any(folder.glob("*.part")):
            return True
    return False


def remove_model(folder):
    """Delete a model's folder, and the engine with it only when no other
    model needs it. The model's server must be stopped."""
    folder = Path(folder)
    old, shared = _s1_dir(), _shared_dir()
    keep = None
    used = _in_use(without=folder.name)
    if used and old.parent == folder and old.is_dir() and engine_dir() == old:
        try:
            shutil.rmtree(shared, ignore_errors=True)
            old.replace(shared)
        except OSError:
            keep = old  # the other model is running from it
    if keep is None:
        shutil.rmtree(folder, ignore_errors=True)
    elif folder.is_dir():
        for p in folder.iterdir():
            if p == keep:
                continue
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                with contextlib.suppress(OSError):
                    p.unlink()
    if not used:
        shutil.rmtree(shared, ignore_errors=True)
        shutil.rmtree(old, ignore_errors=True)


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
        raise OSError("could not tie the engine to Talkative")
    return job


def _child_env():
    """The server needs Microsoft's C++ runtime (vcruntime140, msvcp140),
    which not every PC has. The built app carries it in its own folder, so
    that goes last on the server's search path: a PC that has the runtime
    uses its own. LLAMA_* settings of the user's own are not passed on: one
    could make the server write a log of what was dictated."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("LLAMA_")}
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        env["PATH"] = env.get("PATH", "") + os.pathsep + bundled
    return env


class Server:
    """One llama-server process. Nothing here raises from start()."""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc = self._job = self._port = self._key = None
        self._epoch = 0  # bumped by stop(), so a start that is under way gives up

    @property
    def epoch(self):
        return self._epoch

    def loaded(self):
        proc = self._proc
        return proc is not None and proc.poll() is None

    def crashed(self):
        """It was started and ended by itself (stop() forgets the process)."""
        proc = self._proc
        return proc is not None and proc.poll() is not None

    def died(self, wait=1.0):
        """Whether the process is gone. A request can fail a moment before
        Windows has finished ending it, so give it `wait` seconds."""
        proc = self._proc
        if proc is None:
            return True
        try:
            proc.wait(wait)
        except subprocess.TimeoutExpired:
            return False
        return True

    def call(self, path, body=None, timeout=10.0):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self._port}{path}", json.dumps(body).encode() if body else None,
            {"Content-Type": "application/json", "Authorization": f"Bearer {self._key}"})
        # No proxy: this never leaves the PC.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as r:
            return json.load(r)

    def start(self, args, ready, timeout=60.0, epoch=None):
        """Start the server with `args` and wait until `ready()` gets an
        answer out of it. True when it does. epoch: self.epoch as it was
        when the caller decided to start."""
        epoch = self._epoch if epoch is None else epoch
        with self._lock:
            if epoch != self._epoch:
                return False
            if self.loaded():
                return True
            self._close()
            try:
                with socket.socket() as s:
                    s.bind(("127.0.0.1", 0))
                    self._port = s.getsockname()[1]
                self._key = secrets.token_hex(16)
                env = _child_env()
                # In the environment, not the command line.
                env["LLAMA_API_KEY"] = self._key
                # One step above normal: on a PC with every core busy, its
                # threads otherwise wait for each other until the request
                # times out (33 s, against 2.6 s; 2026-12-26).
                self._proc = subprocess.Popen(
                    [str(engine_dir() / "llama-server.exe"), *args,
                     "--host", "127.0.0.1", "--port", str(self._port),
                     "--no-ui", "--no-slots"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, env=env,
                    creationflags=(subprocess.CREATE_NO_WINDOW
                                   | subprocess.ABOVE_NORMAL_PRIORITY_CLASS))
                self._job = _kill_with_us(self._proc)
                end = time.time() + timeout
                while time.time() < end and self.loaded() and epoch == self._epoch:
                    try:
                        self.call("/health", timeout=1)
                        ready()
                        return True
                    except OSError:
                        time.sleep(0.25)
            except Exception:
                pass
            self._close()
            return False

    def _close(self):
        if self._proc is not None:
            self._proc.kill()
            self._proc.wait(5)
        if self._job:
            ctypes.WinDLL("kernel32").CloseHandle(wt.HANDLE(self._job))
        self._proc = self._job = None

    def stop(self):
        """Doesn't wait for a start that is under way: the process is
        killed first, which ends start()'s wait at once."""
        self._epoch += 1
        proc = self._proc
        if proc is not None:
            proc.kill()
        with self._lock:
            self._close()
