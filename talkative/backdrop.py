"""The winter village behind the Settings window, with falling snow.

Tk's widgets can't be see-through. Windows can do it for them: the page and
the sidebar become layered child windows (Windows 8 and later) in which one
color, their own background, is not drawn, so whatever lies behind shows
there. Text, cards and controls stay solid, only a touch translucent. If
Windows refuses, the plain background color simply stays.

Mouse messages fall through the undrawn color too, onto this canvas:
_pass_on hands them to the widget that is there.
"""

import ctypes
import math
import random
import time
import tkinter as tk

from PIL import ImageTk

from . import winter

# 0-255: how solid the cards and text are over the village.
_SOLID = 250
_FRAME_MS = 33
# (sprite size, opacity, pixels a second, sideways drift, how many per
# 100,000 pixels of window), far to near.
_LAYERS = ((4, 0.60, 16, 5, 7), (6, 0.80, 28, 9, 5), (9, 0.95, 44, 14, 2.5))

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
_user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
_user32.SetLayeredWindowAttributes.argtypes = [
    ctypes.c_void_p, ctypes.c_uint, ctypes.c_ubyte, ctypes.c_uint]
_GWL_EXSTYLE, _WS_EX_LAYERED = -20, 0x80000


def _see_through(widget, color):
    """`color` (#rrggbb) is no longer drawn in `widget` and what's in it."""
    hwnd = widget.winfo_id()
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    style = _user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
    _user32.SetWindowLongW(hwnd, _GWL_EXSTYLE, style | _WS_EX_LAYERED)
    return bool(_user32.SetLayeredWindowAttributes(hwnd, r | g << 8 | b << 16, _SOLID, 3))


def _motion_wanted():
    """Not over Remote Desktop, where every frame would be sent. Windows'
    "Animation effects" switch is not asked: it is off on many PCs for
    speed (the user's too), and the snow was asked for (2026-12-26)."""
    return not _user32.GetSystemMetrics(0x1000)


class Backdrop:
    def __init__(self, root, side, content):
        self._root, self._side, self._content = root, side, content
        self._shown = self._look = None
        self._flakes = []
        self._over = None
        self._last = time.perf_counter()
        self.moving = _motion_wanted()
        self.canvas = tk.Canvas(root, highlightthickness=0, bd=0)
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.lower(self.canvas)
        self._scene = self.canvas.create_image(0, 0, anchor="nw")
        self._sprites = [ImageTk.PhotoImage(winter.flake(size, opacity), master=root)
                         for size, opacity, *_ in _LAYERS]
        self.canvas.bind("<Configure>", lambda e: self._draw())
        self.canvas.bind("<Motion>", self._pass_on)
        self.canvas.bind("<Leave>", self._pass_on)
        self.canvas.bind("<Button-1>", self._pass_on)
        self.canvas.bind("<ButtonRelease-1>", self._pass_on)
        if self.moving:
            root.after(_FRAME_MS, self._fall)

    def recolor(self, dark, page, side):
        """The theme's colors: which ones not to draw, and the picture."""
        self._look = (dark, page, side)
        self.canvas.configure(bg=page)
        self.on = _see_through(self._content, page) and _see_through(self._side, side)
        self._draw()

    def _draw(self):
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        want = (width, height, self._look)
        if self._look is None or width < 100 or height < 100 or want == self._shown:
            return
        resized = self._shown is None or self._shown[:2] != want[:2]
        self._shown = want
        dark, page, side = self._look
        self._photo = ImageTk.PhotoImage(
            winter.draw(width, height, dark, page, side, self._side.winfo_width()),
            master=self._root)
        self.canvas.itemconfigure(self._scene, image=self._photo)
        if resized:
            self._scatter(width, height)

    def _scatter(self, width, height):
        self.canvas.delete("flake")
        rnd = random.Random(7)
        self._flakes = []
        for (_size, _op, speed, drift, density), sprite in zip(_LAYERS, self._sprites):
            for _ in range(round(density * width * height / 100_000)):
                x, y = rnd.uniform(0, width), rnd.uniform(0, height)
                item = self.canvas.create_image(x, y, image=sprite, tags="flake")
                self._flakes.append([item, x, y, speed * rnd.uniform(0.8, 1.2), drift,
                                     rnd.uniform(0, 6.3)])

    def _fall(self):
        try:
            now = time.perf_counter()
            # A long gap (hidden, or the PC slept) mustn't throw the snow down.
            dt, self._last = min(0.1, now - self._last), now
            if self.canvas.winfo_viewable() and self._shown:
                height = self._shown[1]
                coords = self.canvas.coords
                for flake in self._flakes:
                    item, x, _y, speed, drift, phase = flake
                    flake[2] += speed * dt
                    if flake[2] > height + 8:
                        flake[2] = -8
                    coords(item, x + drift * math.sin(now * 0.6 + phase), flake[2])
                # Drawn here, not when Tk next has time, so its cost is known:
                # on a slow or busy PC the snow gets fewer frames instead of
                # keeping the window (and any root.update()) from finishing.
                self.canvas.update_idletasks()
                delay = max(_FRAME_MS, round(4000 * (time.perf_counter() - now)))
            else:
                delay = 500
            self._root.after(delay, self._fall)
        except tk.TclError:
            pass  # Settings closed

    # ---------------- the mouse ----------------

    def _under(self, x, y):
        """The deepest widget at this point of the window, the canvas aside."""
        at = None
        inside = [self._side, self._content]
        while inside:
            for w in reversed(inside):
                if (w.winfo_ismapped() and w.winfo_toplevel() is self._root
                        and 0 <= x - w.winfo_rootx() < w.winfo_width()
                        and 0 <= y - w.winfo_rooty() < w.winfo_height()):
                    at, inside = w, w.winfo_children()
                    break
            else:
                break
        return at

    def _pass_on(self, event):
        kind = event.type
        w = None if kind == tk.EventType.Leave else self._under(event.x_root, event.y_root)
        if w is not self._over:
            for widget, name in ((self._over, "<Leave>"), (w, "<Enter>")):
                if widget is not None and widget.winfo_exists():
                    widget.event_generate(name)
            self._over = w
        self.canvas.configure(cursor=str(w["cursor"]) if w is not None else "")
        clicks = {tk.EventType.ButtonPress: "<Button-1>",
                  tk.EventType.ButtonRelease: "<ButtonRelease-1>"}
        if w is not None and kind in clicks:
            w.event_generate(clicks[kind],
                             x=event.x_root - w.winfo_rootx(),
                             y=event.y_root - w.winfo_rooty())
