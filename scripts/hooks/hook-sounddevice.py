"""PyInstaller hook, used instead of the stock one: PortAudio without its
ASIO build. Talkative never uses ASIO, and that DLL holds Steinberg code
under its own licence."""
from pathlib import Path

import _sounddevice_data

_dir = Path(next(iter(_sounddevice_data.__path__))) / "portaudio-binaries"
_dest = "_sounddevice_data/portaudio-binaries"
binaries = [(str(_dir / "libportaudio64bit.dll"), _dest)]
datas = [(str(_dir / "README.md"), _dest)]
