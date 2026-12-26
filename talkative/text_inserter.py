import ctypes
import ctypes.wintypes as wt
import logging
import threading
import time

import pyperclip
from pynput.keyboard import Controller, Key, KeyCode

from . import config, paste_target, screen_context

log = logging.getLogger(__name__)

_controller = Controller()
# The V key itself, not the character "v": a Hindi, Russian or Greek layout
# has no "v", so Ctrl+"v" pasted nothing there.
_V_KEY = KeyCode.from_vk(0x56)
_paste_lock = threading.Lock()

# --- Win32 clipboard, every format -----------------------------------------
# pyperclip only knows text: a copied image or file list was replaced by an
# empty clipboard after every dictation, and copied formatted text lost its
# formatting (QA run 2026-10-11). These save and restore the raw data of
# every memory-backed format instead.
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32.OpenClipboard.argtypes = [wt.HWND]
_user32.OpenClipboard.restype = wt.BOOL
_user32.CloseClipboard.restype = wt.BOOL
_user32.EmptyClipboard.restype = wt.BOOL
_user32.EnumClipboardFormats.argtypes = [wt.UINT]
_user32.EnumClipboardFormats.restype = wt.UINT
_user32.GetClipboardData.argtypes = [wt.UINT]
_user32.GetClipboardData.restype = wt.HANDLE
_user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
_user32.SetClipboardData.restype = wt.HANDLE
_user32.RegisterClipboardFormatW.argtypes = [wt.LPCWSTR]
_user32.RegisterClipboardFormatW.restype = wt.UINT
_kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = wt.HGLOBAL
_kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
_kernel32.GlobalLock.restype = ctypes.c_void_p
_kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
_kernel32.GlobalSize.argtypes = [wt.HGLOBAL]
_kernel32.GlobalSize.restype = ctypes.c_size_t
_kernel32.GlobalFree.argtypes = [wt.HGLOBAL]

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002
# GDI-handle formats (not memory, can't be copied as bytes) and the text
# forms Windows synthesizes from CF_UNICODETEXT / CF_DIB on its own.
_SKIP = {1, 2, 3, 7, 9, 14, 0x80, 0x82, 0x83, 0x8E}
_SAVE_LIMIT = 64 * 2**20  # bigger than this: leave the clipboard alone

# Standard flags that keep an entry out of Win+V clipboard history, cloud
# clipboard sync and clipboard managers: dictated text is put there only
# to paste it, and may be private.
_PRIVATE = [("ExcludeClipboardContentFromMonitorProcessing", b"\0\0\0\0"),
            ("CanIncludeInClipboardHistory", b"\0\0\0\0"),
            ("CanUploadToCloudClipboard", b"\0\0\0\0")]


class _Open:
    """The clipboard, opened with a few retries (another app may hold it
    for a moment)."""

    def __enter__(self):
        for _ in range(25):
            if _user32.OpenClipboard(None):
                return self
            time.sleep(0.02)
        raise OSError("clipboard busy")

    def __exit__(self, *exc):
        _user32.CloseClipboard()


def _set(fmt, data):
    """Put one format on the open clipboard; False when it didn't get there."""
    h = _kernel32.GlobalAlloc(_GMEM_MOVEABLE, max(len(data), 1))
    if not h:
        return False
    p = _kernel32.GlobalLock(h)
    if not p:
        _kernel32.GlobalFree(h)
        return False
    ctypes.memmove(p, data, len(data))
    _kernel32.GlobalUnlock(h)
    if not _user32.SetClipboardData(fmt, h):
        _kernel32.GlobalFree(h)
        return False
    return True


def _save_clipboard():
    """[(format, bytes)] of everything copyable on the clipboard, or None
    if it can't be read (then it isn't restored either)."""
    saved, total = [], 0
    with _Open():
        fmt = 0
        while True:
            fmt = _user32.EnumClipboardFormats(fmt)
            if not fmt:
                break
            if fmt in _SKIP:
                continue
            h = _user32.GetClipboardData(fmt)
            if not h:
                continue
            size = _kernel32.GlobalSize(h)
            p = _kernel32.GlobalLock(h)
            if not p:
                continue
            try:
                saved.append((fmt, ctypes.string_at(p, size)))
            finally:
                _kernel32.GlobalUnlock(h)
            total += size
            if total > _SAVE_LIMIT:
                return None
    return saved


def _restore_clipboard(saved):
    with _Open():
        _user32.EmptyClipboard()
        for fmt, data in saved:
            _set(fmt, data)
        # Already in the user's history from when they copied it.
        for name, data in _PRIVATE:
            _set(_user32.RegisterClipboardFormatW(name), data)


def _put_private_text(text):
    with _Open():
        _user32.EmptyClipboard()
        if not _set(_CF_UNICODETEXT, (text + "\0").encode("utf-16-le")):
            raise OSError("could not put the text on the clipboard")
        for name, data in _PRIVATE:
            _set(_user32.RegisterClipboardFormatW(name), data)


def copy_only(text):
    """Put text on the clipboard for the user to paste (nowhere to type it)."""
    pyperclip.copy(text.replace("\r\n", "\n").replace("\n", "\r\n"))


_MODIFIERS = {"Shift": 0x10, "Ctrl": 0x11, "Alt": 0x12, "LWin": 0x5B, "RWin": 0x5C}
_NOT_SEEN = "not seen"
_KEYS_HELD = "keys held"


class PasteResult:
    """What insert_text did. `outcome`: "clipboard" (clipboard mode),
    "verified", "retried+verified", "unverifiable" (the control doesn't
    show its text, so the paste couldn't be checked), "changed" (the text
    before the caret changed but not to the pasted tail: treated as
    typed), "not seen" (nothing changed after the retry; the text is
    still on the clipboard) or "keys held" (nothing was typed because a
    modifier is down; the user's clipboard is back, call again once it is
    up). Never holds the text itself."""

    def __init__(self, outcome, seconds=0.0, modifiers=(), window=""):
        self.outcome, self.seconds = outcome, seconds
        self.modifiers, self.window = list(modifiers), window

    @property
    def not_seen(self):
        return self.outcome == _NOT_SEEN

    @property
    def keys_held(self):
        return self.outcome == _KEYS_HELD

    def line(self):
        return (f"{self.outcome}, {self.seconds:.2f}s, modifiers down: "
                f"{','.join(self.modifiers) or 'none'}, window: {self.window or '?'}")


def held_modifiers():
    """Names of Shift/Ctrl/Alt/Win keys physically down right now."""
    return [n for n, vk in _MODIFIERS.items()
            if paste_target.user32.GetAsyncKeyState(vk) & 0x8000]


def _wait_modifiers_up():
    """Wait up to PASTE_MODIFIERS_WAIT for the modifiers to be let go (a
    Ctrl+V sent with Alt still down is Ctrl+Alt+V). Returns (names that
    were down at any point, all up now?)."""
    seen = []
    end = time.time() + config.PASTE_MODIFIERS_WAIT
    while True:
        held = held_modifiers()
        for n in held:
            if n not in seen:
                seen.append(n)
        if not held or time.time() >= end:
            return seen, not held
        time.sleep(0.03)


def _window_class():
    try:
        return paste_target.window_kind(paste_target._foreground())[0]
    except Exception:
        return ""


def _before_caret():
    """Raw text before the caret, or None when the control doesn't show it."""
    around = screen_context.around_caret()
    return None if around is None else around[0]


def _squash(s):
    return "".join(s.split())


def _tail(text):
    return _squash(text)[-20:]


def _seen(before, after, text):
    """The text now ends with the pasted text's tail, and something changed."""
    tail = _tail(text)
    return bool(tail) and after != before and _squash(after).endswith(tail)


def _restore_delay(text):
    extra = config.RESTORE_DELAY_PER_100_CHARS * len(text) / 100
    return min(config.CLIPBOARD_RESTORE_DELAY + extra, config.RESTORE_DELAY_MAX)


def _send_paste():
    _controller.press(Key.ctrl)
    _controller.press(_V_KEY)
    _controller.release(_V_KEY)
    _controller.release(Key.ctrl)


def _poll_for(before, text):
    """Poll up to PASTE_VERIFY_TIMEOUT. Returns (state, after): state is
    "seen", "unreadable" (the caret text vanished) or "no" (timed out)."""
    end = time.time() + config.PASTE_VERIFY_TIMEOUT
    after = before
    while True:
        time.sleep(config.PASTE_VERIFY_POLL)
        after = _before_caret()
        if after is None:
            return "unreadable", None
        if _seen(before, after, text):
            return "seen", after
        if time.time() >= end:
            return "no", after


def _press_enter():
    time.sleep(0.1)
    _controller.press(Key.enter)
    _controller.release(Key.enter)


def _put_back(previous):
    if previous is None:
        return
    try:
        _restore_clipboard(previous)
    except Exception:
        log.warning("Could not restore the clipboard after pasting", exc_info=True)


def insert_text(text, take_back=0, append_space=None, press_enter=None,
                ignore_held=False):
    """Copy text to the clipboard, paste it via simulated Ctrl+V into
    whatever control currently has focus, check that it arrived, then
    restore the user's previous clipboard. Returns a PasteResult. In
    "clipboard" mode, only copy -- the user pastes manually, and the
    clipboard is not restored.
    Verification (2026-12-20: Windows 11 Notepad read the clipboard after
    the restore and pasted nothing): the text before the caret is read
    before Ctrl+V and polled afterwards until it ends with the pasted
    text's tail. Nothing inserted at all -> Ctrl+V once more. Still
    nothing -> the clipboard keeps the dictation and
    the result is "not seen" (the caller says so; Enter is not pressed).
    A control that doesn't show its text can't be checked: the restore
    delay then grows with the text length.
    Nothing is sent while a modifier is held (the user already dictating the
    next one): Ctrl+V would be Ctrl+Alt+V, a Backspace would delete a word
    or undo, and our Ctrl release would end the recording in progress. The
    result is then "keys held" and the caller tries again; `ignore_held`
    pastes regardless.
    `take_back` Backspaces go first (continuation.py: the full stop that
    ended the last dictation, when this one carries on its sentence).
    `append_space` overrides config.APPEND_SPACE (None = use it):
    continuation.fit_to_cursor knows when text already follows.
    `press_enter` overrides config.PRESS_ENTER_AFTER: a rewrite never
    presses Enter (in a chat app it would send the rewritten message before
    the user could look at it -- neutral QA 2026-11-23)."""
    # Windows line breaks: a bare "\n" (bullet lists) shows as nothing in
    # older Win32 edit controls.
    text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    if config.INSERT_MODE == "clipboard":
        pyperclip.copy(text)
        return PasteResult("clipboard")

    if config.APPEND_SPACE if append_space is None else append_space:
        text = text + " "
    enter = config.PRESS_ENTER_AFTER if press_enter is None else press_enter

    # One paste at a time, from saving the clipboard to restoring it. Two
    # dictations finishing close together used to interleave: the second
    # saved the first one's text as "the user's clipboard" and put that
    # back, so whatever the user had copied was lost (reproduced by
    # tools/e2e/clipboard_race_test.py, 2026-10-04). Called from the
    # processing thread, never the hotkey listener, so the wait is fine.
    with _paste_lock:
        try:
            previous = _save_clipboard()
        except Exception:
            log.warning("Could not save the clipboard before pasting", exc_info=True)
            previous = None

        try:
            _put_private_text(text)
        except Exception:
            log.warning("Could not put the text on the clipboard privately; "
                        "using plain copy", exc_info=True)
            try:
                pyperclip.copy(text)
            except Exception:
                # The text never reached the clipboard: nothing to paste.
                # The caller says it wasn't typed.
                _put_back(previous)
                raise

        started = time.time()
        mods, up = _wait_modifiers_up()

        def held():
            _put_back(previous)
            return PasteResult(_KEYS_HELD, time.time() - started, mods, _window_class())

        if not up and not ignore_held:
            return held()

        for _ in range(take_back):
            _controller.press(Key.backspace)
            _controller.release(Key.backspace)
        if take_back:
            # Without a moment here the target app (Windows 11 Notepad,
            # measured) still handles the Backspaces when Ctrl goes down,
            # and the paste arrives as a plain "v".
            time.sleep(0.08)

        before = _before_caret()
        # Reading the caret takes a moment: pressed again meanwhile? (Not
        # after Backspaces: a second try would delete more.)
        if (not take_back and not ignore_held and held_modifiers()):
            more, up = _wait_modifiers_up()
            mods += [n for n in more if n not in mods]
            if not up:
                return held()
        _send_paste()

        outcome = "unverifiable"
        if before is not None:
            state, after = _poll_for(before, text)
            if state == "seen":
                outcome = "verified"
            elif state == "no" and after == before:
                # Nothing at all arrived: the one retry.
                more, up = _wait_modifiers_up()
                mods += [n for n in more if n not in mods]
                if not up and not take_back and not ignore_held:
                    return held()
                _send_paste()
                state, after = _poll_for(before, text)
                if state == "seen":
                    outcome = "retried+verified"
                elif state == "unreadable":
                    outcome = "unverifiable"
                elif after == before:
                    outcome = _NOT_SEEN
                else:
                    outcome = "changed"
            elif state == "no":
                # Text changed but the tail doesn't match (browsers, Electron,
                # autocorrect show partial or altered text): assume it landed.
                outcome = "changed"
            # "unreadable": the control stopped showing its text; unverifiable.
        result = PasteResult(outcome, time.time() - started, mods, _window_class())

        if result.not_seen:
            # Leave the dictation on the clipboard: the caller tells the user.
            return result

        if enter:
            _press_enter()
        if outcome == "unverifiable":
            time.sleep(_restore_delay(text))
        else:  # verified, retried+verified, changed
            time.sleep(config.PASTE_SETTLE)
        _put_back(previous)
        return result
