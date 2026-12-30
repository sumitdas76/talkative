"""
The sound of an audio or video file as 16 kHz mono float32, about a second at
a time, so a 3-hour file never sits in memory whole.

    with media_file.open_media(path) as media:
        media.duration           # seconds, 0.0 when the file doesn't say
        for block in media.chunks():
            ...

Windows' own decoder (Media Foundation) reads most types; libsndfile (the
soundfile package) reads .ogg and .opus, and .wav, .flac and .mp3 where
Windows has no decoder (N editions). Use a MediaFile on one thread only.
Nothing here logs or puts a file name in an error.
"""

import ctypes
import math
import os
import uuid

import numpy as np

RATE = 16000
BLOCK = RATE  # samples in each block handed out

_SOUNDFILE_ONLY = {".ogg", ".opus"}
_SOUNDFILE_TOO = {".wav", ".flac", ".mp3"}
EXTENSIONS = frozenset({".mp3", ".m4a", ".aac", ".mp4", ".mov", ".avi", ".mkv", ".webm", ".wav",
                        ".flac", ".amr", ".3gp", ".wma", ".ogg", ".opus"})
# A file that only points at other files (or addresses), whatever its name.
_PLAYLIST_STARTS = (b"#extm3u", b"<asx", b"[playlist]", b"<?wpl", b"<playlist", b"[reference]",
                    b"http:", b"https:", b"rtsp:", b"mms:")
# A hole in the sound longer than this is filled with silence, so times stay
# those of the video.
_GAP_SECONDS = 0.2


class MediaError(Exception):
    """.label is the short text to show."""

    label = "Can't open this file"

    def __init__(self):
        super().__init__(self.label)


class CantOpen(MediaError):
    pass


class NoSound(MediaError):
    label = "No sound in this video"


class NoDecoder(MediaError):
    label = "No decoder on this PC"


class Unsupported(MediaError):
    label = "File type not supported"


class _Resampler:
    """Streaming windowed-sinc resampler to RATE."""

    def __init__(self, rate):
        g = math.gcd(rate, RATE)
        self.up, self.down = RATE // g, rate // g
        if self.up == self.down:
            return
        cutoff = 0.94 * min(1.0, self.up / self.down)
        self.half = half = math.ceil(16 / cutoff)
        t = np.arange(-half + 1, half + 1) - (np.arange(self.up) / self.up)[:, None]
        table = np.sinc(cutoff * t) * (0.5 + 0.5 * np.cos(np.pi * np.clip(t / half, -1, 1)))
        self.table = (table / table.sum(axis=1, keepdims=True)).astype(np.float32)
        self.buf = np.zeros(half, dtype=np.float32)
        self.base = -half  # input index of buf[0]
        self.total = 0  # input samples seen
        self.n = 0  # next output sample

    def process(self, x, final=False):
        if self.up == self.down:
            return x
        self.total += x.size
        tail = [np.zeros(self.half, dtype=np.float32)] if final else []
        self.buf = np.concatenate([self.buf, x, *tail])
        end = ((self.base + self.buf.size - self.half) * self.up + self.down - 1) // self.down
        if final:
            end = min(end, (self.total * self.up + self.down - 1) // self.down)
        if end <= self.n:
            return np.zeros(0, dtype=np.float32)
        pos = np.arange(self.n, end, dtype=np.int64) * self.down
        first = pos // self.up - self.base - self.half + 1
        taps = self.buf[first[:, None] + np.arange(2 * self.half)]
        out = np.einsum("ij,ij->i", taps, self.table[pos % self.up])
        self.n = end
        keep = end * self.down // self.up - self.half + 1 - self.base
        keep = max(0, min(keep, self.buf.size))
        self.buf = self.buf[keep:].copy()
        self.base += keep
        return out


def _blocks(pcm):
    """(rate, mono float32) stretches at any rate, as RATE blocks of BLOCK."""
    rate, resampler = 0, None
    held, size = [], 0

    def take(x):
        nonlocal size
        if x.size:
            held.append(x)
            size += x.size

    def full():
        nonlocal held, size
        if size < BLOCK:
            return
        joined = np.concatenate(held)
        whole = joined.size - joined.size % BLOCK
        rest = joined[whole:].copy()
        held, size = [rest], rest.size
        for i in range(0, whole, BLOCK):
            yield joined[i:i + BLOCK].copy()

    for new_rate, x in pcm:
        if new_rate != rate:
            if resampler:
                take(resampler.process(np.zeros(0, dtype=np.float32), final=True))
            rate, resampler = new_rate, _Resampler(new_rate)
        take(resampler.process(np.nan_to_num(x, posinf=1.0, neginf=-1.0)))
        yield from full()
    if resampler:
        take(resampler.process(np.zeros(0, dtype=np.float32), final=True))
    yield from full()
    if size:
        yield np.concatenate(held).astype(np.float32)


def _usable(rate, channels):
    return 1000 <= rate <= 768000 and 1 <= channels <= 64


# Six channels, weights in the WAVE order FL FR FC LFE BL BR: centre (the
# dialogue) and front in full, surrounds lower, no LFE; their sum divides so
# full-scale channels can't clip. Ogg files come as FL FC FR BL BR LFE.
_SIX = np.array((1, 1, 1, 0, 0.5, 0.5), dtype=np.float32)
_SIX /= _SIX.sum()
_SIX_OGG = _SIX[[0, 2, 1, 4, 5, 3]]


def _mono(data, six=_SIX):
    """(samples, channels) as one channel."""
    return data @ six if data.shape[1] == 6 else data.mean(axis=1)


# --- libsndfile ---------------------------------------------------------

class _SoundFile:
    def __init__(self, path):
        try:
            import soundfile
        except (ImportError, OSError):
            raise NoDecoder from None
        try:
            self._f = soundfile.SoundFile(path)
        except Exception:  # noqa: BLE001  (its messages carry the file name)
            raise CantOpen from None
        if not _usable(self._f.samplerate, self._f.channels):
            self.close()
            raise CantOpen
        ogg = os.path.splitext(path)[1].lower() in _SOUNDFILE_ONLY
        self._six = _SIX_OGG if ogg else _SIX
        frames = self._f.frames
        self.duration = frames / self._f.samplerate if 0 < frames < 2 ** 60 else 0.0

    def pcm(self):
        rate = self._f.samplerate
        while True:
            try:
                data = self._f.read(rate, dtype="float32", always_2d=True)
            except Exception:  # noqa: BLE001
                raise CantOpen from None
            if not len(data):
                return
            yield rate, _mono(data, self._six)

    def close(self):
        self._f.close()


# --- Media Foundation ---------------------------------------------------

def _guid(text):
    return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


_MAJOR_TYPE = _guid("48eba18e-f8c9-4687-bf11-0a74c9f96a8f")
_SUBTYPE = _guid("f7e34c9a-42e8-4714-b74b-cb29d72c35e5")
_AUDIO = _guid("73647561-0000-0010-8000-00aa00389b71")
_FLOAT = _guid("00000003-0000-0010-8000-00aa00389b71")
_CHANNELS = _guid("37e48bf5-645e-4c5b-89de-ada9e29b696a")
_SAMPLE_RATE = _guid("5faeeae7-0290-4c31-9e8a-c534f68d9dba")
_DURATION = _guid("6c990d33-bb8e-477a-8598-0d5d96fcd88a")

_FIRST_AUDIO = 0xFFFFFFFD
_ALL_STREAMS = 0xFFFFFFFE
_MEDIA_SOURCE = 0xFFFFFFFF
_F_ERROR, _F_END, _F_TYPE_CHANGED = 0x1, 0x2, 0x20
_NO_SUCH_STREAM = 0xC00D36B3
_NO_CODEC = {0xC00D5212, 0xC00D36B4, 0xC00D36E6, 0x80040154}

_DWORD = ctypes.c_uint32
_PTR = ctypes.c_void_p
_OUT = ctypes.POINTER(ctypes.c_void_p)
_GUIDP = ctypes.c_void_p


class _PropVariant(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("pad", ctypes.c_ushort * 3),
                ("value", ctypes.c_ulonglong), ("extra", ctypes.c_ulonglong)]


def _call(obj, index, types, *args):
    """Method number `index` of a COM object; returns the HRESULT unsigned."""
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    method = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[index])
    return method(obj, *args) & 0xFFFFFFFF


def _release(obj):
    if obj:
        _call(obj, 2, ())


def _check(hr):
    if hr & 0x80000000:
        raise NoDecoder if hr in _NO_CODEC else CantOpen


class _MediaFoundation:
    def __init__(self, path):
        self._reader = ctypes.c_void_p()
        self._com = self._started = False
        self.duration = 0.0
        try:
            self._open(path)
        except BaseException:
            self.close()
            raise

    def _open(self, path):
        try:
            self._ole = ctypes.WinDLL("ole32")
            self._plat = ctypes.WinDLL("mfplat")
            readwrite = ctypes.WinDLL("mfreadwrite")
        except OSError:
            raise NoDecoder from None
        # RPC_E_CHANGED_MODE (a thread already set up differently) is fine.
        self._com = self._ole.CoInitializeEx(None, 0) >= 0
        _check(self._plat.MFStartup(0x00020070, 1) & 0xFFFFFFFF)  # 1: no sockets
        self._started = True
        create = readwrite.MFCreateSourceReaderFromURL
        create.argtypes = [ctypes.c_wchar_p, _PTR, _OUT]
        _check(create(path, None, ctypes.byref(self._reader)) & 0xFFFFFFFF)

        native = ctypes.c_void_p()
        hr = _call(self._reader, 5, (_DWORD, _DWORD, _OUT), _FIRST_AUDIO, 0, ctypes.byref(native))
        if hr == _NO_SUCH_STREAM:
            raise NoSound
        _check(hr)
        _release(native)
        _check(_call(self._reader, 4, (_DWORD, ctypes.c_int), _ALL_STREAMS, 0))
        _check(_call(self._reader, 4, (_DWORD, ctypes.c_int), _FIRST_AUDIO, 1))

        # Float samples at the file's own rate and channels; _blocks does the rest.
        wanted = ctypes.c_void_p()
        _check(self._plat.MFCreateMediaType(ctypes.byref(wanted)) & 0xFFFFFFFF)
        try:
            _check(_call(wanted, 24, (_GUIDP, _GUIDP), _MAJOR_TYPE, _AUDIO))
            _check(_call(wanted, 24, (_GUIDP, _GUIDP), _SUBTYPE, _FLOAT))
            hr = _call(self._reader, 7, (_DWORD, _PTR, _PTR), _FIRST_AUDIO, None, wanted)
            if hr & 0x80000000:
                raise NoDecoder
        finally:
            _release(wanted)
        self._read_format()

        value = _PropVariant()
        hr = _call(self._reader, 12, (_DWORD, _GUIDP, ctypes.POINTER(_PropVariant)),
                   _MEDIA_SOURCE, _DURATION, ctypes.byref(value))
        if not hr & 0x80000000 and value.vt == 21:  # VT_UI8, in 100 ns
            self.duration = value.value / 1e7

    def _read_format(self):
        current = ctypes.c_void_p()
        _check(_call(self._reader, 6, (_DWORD, _OUT), _FIRST_AUDIO, ctypes.byref(current)))
        rate, channels = _DWORD(), _DWORD()
        try:
            _check(_call(current, 7, (_GUIDP, ctypes.POINTER(_DWORD)),
                         _SAMPLE_RATE, ctypes.byref(rate)))
            _check(_call(current, 7, (_GUIDP, ctypes.POINTER(_DWORD)),
                         _CHANNELS, ctypes.byref(channels)))
        finally:
            _release(current)
        if not _usable(rate.value, channels.value):
            raise CantOpen
        self._rate, self._channels = rate.value, channels.value

    def _read(self):
        """(flags, time in seconds, the sample's bytes)."""
        stream, flags = _DWORD(), _DWORD()
        time, sample = ctypes.c_longlong(), ctypes.c_void_p()
        _check(_call(self._reader, 9,
                     (_DWORD, _DWORD, ctypes.POINTER(_DWORD), ctypes.POINTER(_DWORD),
                      ctypes.POINTER(ctypes.c_longlong), _OUT),
                     _FIRST_AUDIO, 0, ctypes.byref(stream), ctypes.byref(flags),
                     ctypes.byref(time), ctypes.byref(sample)))
        data = b""
        if sample:
            buffer = ctypes.c_void_p()
            try:
                _check(_call(sample, 41, (_OUT,), ctypes.byref(buffer)))
                start, length = ctypes.c_void_p(), _DWORD()
                _check(_call(buffer, 3, (_OUT, _PTR, ctypes.POINTER(_DWORD)),
                             ctypes.byref(start), None, ctypes.byref(length)))
                data = ctypes.string_at(start, length.value)
                _call(buffer, 4, ())
            finally:
                _release(buffer)
                _release(sample)
        return flags.value, time.value / 1e7, data

    def pcm(self):
        at = 0.0  # seconds handed out
        while True:
            flags, time, data = self._read()
            if flags & _F_ERROR:
                raise CantOpen
            if flags & _F_TYPE_CHANGED:
                self._read_format()
            rate, channels = self._rate, self._channels
            if data:
                gap = time - at
                if _GAP_SECONDS < gap <= self.duration:
                    for left in range(int(gap * rate), 0, -rate):
                        yield rate, np.zeros(min(left, rate), dtype=np.float32)
                    at = time
                x = np.frombuffer(data, dtype=np.float32)
                x = _mono(x[:x.size - x.size % channels].reshape(-1, channels))
                at += x.size / rate
                yield rate, x
            if flags & _F_END:
                return

    def close(self):
        _release(self._reader)
        self._reader = ctypes.c_void_p()
        if self._started:
            self._plat.MFShutdown()
            self._started = False
        if self._com:
            self._ole.CoUninitialize()
            self._com = False


# --- public -------------------------------------------------------------

class MediaFile:
    def __init__(self, source):
        self._source = source
        self.duration = source.duration

    def chunks(self):
        """The whole file, once, in blocks of at most BLOCK samples."""
        yield from _blocks(self._source.pcm())

    def close(self):
        if self._source:
            self._source.close()
            self._source = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _local_file(path):
    """The absolute path of a local file with a known extension."""
    text = os.fspath(path)
    if "://" in text or text.startswith(("\\\\", "//")):
        raise Unsupported
    ext = os.path.splitext(text)[1].lower()
    if ext not in EXTENSIONS:
        raise Unsupported
    try:
        full = os.path.abspath(text)
        if not os.path.isfile(full):
            raise CantOpen
        with open(full, "rb") as f:
            head = f.read(512)
    except (OSError, ValueError):
        raise CantOpen from None
    if not head:
        raise CantOpen
    head = head.removeprefix(b"\xef\xbb\xbf").lstrip().lower()
    if head.startswith(_PLAYLIST_STARTS):
        raise Unsupported
    return full, ext


def open_media(path):
    """A MediaFile for `path`; raises a MediaError."""
    full, ext = _local_file(path)
    if ext in _SOUNDFILE_ONLY:
        return MediaFile(_SoundFile(full))
    try:
        return MediaFile(_MediaFoundation(full))
    except (CantOpen, NoDecoder) as failed:
        if ext not in _SOUNDFILE_TOO:
            raise
        try:
            return MediaFile(_SoundFile(full))
        except MediaError:
            raise failed from None
