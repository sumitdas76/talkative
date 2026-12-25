"""What this PC can do, for sizing the local models to it.

Talkative runs on anything from an old dual-core laptop with DDR4 to a
current desktop, with or without an NVIDIA GPU. Nothing here guesses from
CPU model names: it reads core count and RAM from Windows, asks
CTranslate2 whether a CUDA device is usable, and the engines measure their
own speed at load (see grammar_engine.load()) -- so an unfamiliar or slow
machine adapts to what it actually does, not to what it was expected to do.

Pure Windows APIs through ctypes: no new dependencies.
"""

import ctypes
import functools
import os
from ctypes import wintypes

from . import config


@functools.lru_cache(maxsize=None)
def physical_cores():
    """Physical CPU cores (hyper-threads not counted). CTranslate2 runs
    fastest with one thread per physical core -- measured 2026-09-27 on a
    6-core/12-thread Ryzen: 6 threads beat both the default 4 and 12."""
    try:
        class _Info(ctypes.Structure):
            _fields_ = [("mask", ctypes.c_size_t), ("relationship", wintypes.DWORD),
                        ("_union", ctypes.c_ubyte * 16)]

        k32 = ctypes.windll.kernel32
        size = wintypes.DWORD(0)
        k32.GetLogicalProcessorInformation(None, ctypes.byref(size))
        buf = (_Info * (size.value // ctypes.sizeof(_Info)))()
        if not k32.GetLogicalProcessorInformation(buf, ctypes.byref(size)):
            raise OSError
        cores = sum(1 for info in buf if info.relationship == 0)  # RelationProcessorCore
        if cores:
            return cores
    except Exception:
        pass
    return max(1, (os.cpu_count() or 2) // 2)


def cpu_threads():
    """Threads for a model on the CPU: one per physical core, at least 2,
    at most 8 (beyond that memory bandwidth, not cores, is the limit)."""
    return max(2, min(8, physical_cores()))


def _memory_status():
    """(installed, free) physical memory in bytes, as Windows reports it."""

    class _Mem(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD),
                    ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                    ("total_page", ctypes.c_ulonglong), ("avail_page", ctypes.c_ulonglong),
                    ("total_virtual", ctypes.c_ulonglong), ("avail_virtual", ctypes.c_ulonglong),
                    ("avail_ext", ctypes.c_ulonglong)]

    m = _Mem()
    m.length = ctypes.sizeof(_Mem)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
        raise OSError("GlobalMemoryStatusEx failed")
    return m.total, m.avail


def _simulated_ram_gb():
    """For tests only, never shown to users: config.SIMULATED_RAM_GB or the
    TALKATIVE_SIMULATE_RAM_GB environment variable."""
    value = config.SIMULATED_RAM_GB
    if value is None:
        value = os.environ.get("TALKATIVE_SIMULATE_RAM_GB")
    try:
        return None if value in (None, "") else float(value)
    except ValueError:
        return None


@functools.lru_cache(maxsize=None)
def _installed_ram_gb():
    try:
        return round(_memory_status()[0] / 2**30, 1)
    except Exception:  # noqa: BLE001
        return 0.0


def ram_gb():
    """Installed memory in GB (what Windows can use: a little under the
    size on the box), 0.0 when it can't be read."""
    simulated = _simulated_ram_gb()
    return _installed_ram_gb() if simulated is None else simulated


def free_ram_mb():
    """Memory free right now in MB, 0 when it can't be read."""
    try:
        return int(_memory_status()[1] / 2**20)
    except Exception:
        return 0


def fits(min_ram_gb, ram=None):
    """Whether a model needing `min_ram_gb` installed memory is offered.
    Unknown memory offers everything.

    Where the minimums come from (model_manager): measured peak of the
    model, plus about 0.2 GB for Talkative, plus about 4.5 GB that Windows
    11 and a browser with a few tabs want. Windows reports less than the box
    says (graphics take some: an "8 GB" PC shows 7.0 to 7.9, this 32 GB one
    28.7), so each minimum sits below the nominal size it is meant to admit.
    - Canary 0.9 GB: no minimum. It is the default; hiding it would leave a
      small PC with nothing.
    - Best 1.6 GB: 1.6 + 0.2 + 4.5 = 6.3, set to 7 (8 GB PCs; as 1.3.30).
    - "S1-mini" 1.3 GB, beside Canary's 0.9: 2.4 + 4.5 = 6.9, set to 7.
    - SraVaani 1.0 GB: 1.0 + 0.2 + 4.5 = 5.7, set to 5.5 (6 GB PCs)."""
    ram = ram_gb() if ram is None else ram
    return not ram or ram >= min_ram_gb


@functools.lru_cache(maxsize=None)
def cuda_devices():
    """NVIDIA GPUs CTranslate2 can see. Seeing one does not mean the CUDA
    libraries (cuBLAS/cuDNN) are installed -- callers must still fall back
    to the CPU if loading or the first run on the GPU fails."""
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count()
    except Exception:
        return 0


def summary():
    return {"physical_cores": physical_cores(), "logical_cores": os.cpu_count(),
            "ram_gb": ram_gb(), "cuda_devices": cuda_devices()}


def local_fit(ram=None, cores=None):
    """One plain sentence for the first-run screen on how Local mode suits
    this PC (backlog "Step 2", 2026-09-27): no specs, no Recommended badge
    on the privacy choice -- the user decides. Thresholds from what Local
    measured on 2026-10-04: ~2.3 GB of memory at peak; ~1.3 s speech + 1.7 s
    cleanup per short dictation on a 6-core Ryzen. Windows reports an
    "8 GB" PC as about 7.7 GB, so the cut-offs sit just below each size.
    An NVIDIA card isn't mentioned: that path has never run on a real
    GPU, and the CUDA libraries may be missing (backlog nvidia-untested)."""
    ram = ram_gb() if ram is None else ram
    cores = physical_cores() if cores is None else cores
    if ram and ram < 7:
        return ("On this PC: memory is tight for Local (it needs about 2.3 GB), "
                "so other apps may slow down while Talkative runs.")
    if cores <= 2:
        return ("On this PC: Local works, but each dictation will take a few "
                "seconds longer than on a newer processor.")
    if ram and ram < 15:
        return ("On this PC: a good fit. With other apps open, Local's 2.3 GB "
                "of memory may be noticeable.")
    return "On this PC: a good fit."
