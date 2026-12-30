"""
Settings window (tkinter), opened from the tray menu: a sidebar of
pages on the left, the chosen page on the right.

Reads current config values, writes settings.json via settings.save, then
re-applies with settings.load_into_config and notifies the app through the
on_applied callback. Built as a tk.Toplevel on the shared overlay thread
(see overlay_thread.py -- multiple independent tk.Tk() roots across
threads caused real crashes), not its own Tk instance; only that thread
touches tkinter objects. A second open request while the window exists is
ignored.
"""

import ctypes
import logging
import math
import os
import threading
import time
import webbrowser
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

from pynput import keyboard
from PIL import Image, ImageColor, ImageDraw, ImageTk

from . import __version__, app_icon, audio_devices, backdrop, config, error_toast, feedback, fix_learning, history, mic_warmup, overlay_thread, packaging, palette, pill, settings, settings_speech, try_it_now, updater, winter
from .keynames import friendly as _friendly_key_name

log = logging.getLogger(__name__)

APP_NAME = "Talkative"

_open_lock = threading.Lock()
_is_open = False

_CHECKBOX_SIZE = 16  # on-screen box size; drawn at 4x and downscaled for crisp anti-aliasing

# A name of our own, not "Checkbutton.indicator" -- that name is already
# taken the moment the clam theme is activated (it's clam's own built-in
# element), so creating an element with that exact name always fails with
# "Duplicate element", even on the very first call in a fresh interpreter.
# Overriding a built-in glyph means a differently-named custom element
# plus redefining TCheckbutton's layout to reference it instead (done in
# _apply_theme, every call -- layout reassignment, unlike element
# creation, is idempotent and meant to be called repeatedly).
_CHECKBOX_ELEMENT = "SumitCheck.indicator"

# Module-level, not per-window: every Settings window now shares one
# persistent Tcl interpreter (overlay_thread.py), so a custom ttk element
# registered by one window's _apply_theme() is still registered the next
# time ANY window opens -- style.element_create errors on a duplicate
# name, it can't just be called again. The PhotoImage handles must
# likewise outlive any single _SettingsWindow instance (Tk drops a
# PhotoImage once nothing references it), so they're kept here and
# repainted in place via .paste() on every theme apply instead of being
# recreated.
_checkbox_images = None  # (unchecked_photo, checked_photo) once created


def _draw_checkbox_glyphs(field, border, accent, accent_fg):
    """Draw the checkbox indicator glyphs ourselves (same approach as the
    tray icons and app icon) instead of relying on the clam theme's
    built-in checkbutton bitmap, which renders as an X rather than a
    checkmark on this Tcl/Tk build and isn't something style.map colors
    can fix -- the glyph shape itself is baked into the theme resource.
    Returns (unchecked_image, checked_image) as plain PIL Images at final
    display size."""
    scale = 4
    size = _CHECKBOX_SIZE * scale
    radius = size // 5

    unchecked = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(unchecked)
    d.rounded_rectangle(
        (scale, scale, size - scale, size - scale), radius=radius,
        fill=field, outline=border, width=scale,
    )

    checked = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(checked)
    d.rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=accent)
    d.line(
        [(size * 0.22, size * 0.52), (size * 0.42, size * 0.72), (size * 0.8, size * 0.26)],
        fill=accent_fg, width=scale * 2, joint="curve",
    )

    small = (_CHECKBOX_SIZE, _CHECKBOX_SIZE)
    return unchecked.resize(small, Image.LANCZOS), checked.resize(small, Image.LANCZOS)


def _apply_checkbox_glyphs(style, field, border, accent, accent_fg):
    global _checkbox_images
    unchecked_pil, checked_pil = _draw_checkbox_glyphs(field, border, accent, accent_fg)
    if _checkbox_images is None:
        unchecked_photo = ImageTk.PhotoImage(unchecked_pil)
        checked_photo = ImageTk.PhotoImage(checked_pil)
        _checkbox_images = (unchecked_photo, checked_photo)
        style.element_create(
            _CHECKBOX_ELEMENT, "image", unchecked_photo,
            ("selected", checked_photo),
        )
    else:
        unchecked_photo, checked_photo = _checkbox_images
        unchecked_photo.paste(unchecked_pil)
        checked_photo.paste(checked_pil)

    # Swap clam's built-in indicator sub-element for ours in the layout
    # tree; everything else (padding, focus ring, label) stays exactly as
    # clam defines it. Safe to call every time -- unlike element_create,
    # layout reassignment is meant to be repeatable.
    style.layout("TCheckbutton", [
        ("Checkbutton.padding", {"sticky": "nswe", "children": [
            (_CHECKBOX_ELEMENT, {"side": "left", "sticky": ""}),
            ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                ("Checkbutton.label", {"sticky": "nswe"}),
            ]}),
        ]}),
    ])


# Toggle switches (2026-10-30, modern Settings): a second custom
# indicator, same trap and same fix as the checkbox above -- own element
# name, a layout that references it, created once per interpreter.
_SWITCH_SIZE = (36, 20)
_SWITCH_ELEMENT = "SumitSwitch.indicator"
_switch_images = None  # (off_photo, on_photo) once created


def _draw_switch_glyphs(line, accent, accent_fg):
    """Off: an outlined track with the knob on the left. On: an accent
    track with the knob on the right."""
    scale = 4
    w, h = _SWITCH_SIZE[0] * scale, _SWITCH_SIZE[1] * scale
    pad = scale  # room for the focus ring around the track
    knob = h - 2 * pad - 5 * scale

    off = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(off)
    d.rounded_rectangle((pad, pad, w - pad, h - pad), radius=(h - 2 * pad) // 2,
                        outline=line, width=round(1.5 * scale))
    x = pad + 5 * scale // 2
    d.ellipse((x, (h - knob) // 2, x + knob, (h + knob) // 2), fill=line)

    on = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(on)
    d.rounded_rectangle((pad, pad, w - pad, h - pad), radius=(h - 2 * pad) // 2, fill=accent)
    x = w - pad - 5 * scale // 2 - knob
    d.ellipse((x, (h - knob) // 2, x + knob, (h + knob) // 2), fill=accent_fg)

    return off.resize(_SWITCH_SIZE, Image.LANCZOS), on.resize(_SWITCH_SIZE, Image.LANCZOS)


def _apply_switch_glyphs(style, line, accent, accent_fg):
    global _switch_images
    off_pil, on_pil = _draw_switch_glyphs(line, accent, accent_fg)
    if _switch_images is None:
        off_photo, on_photo = ImageTk.PhotoImage(off_pil), ImageTk.PhotoImage(on_pil)
        _switch_images = (off_photo, on_photo)
        style.element_create(_SWITCH_ELEMENT, "image", off_photo, ("selected", on_photo))
    else:
        _switch_images[0].paste(off_pil)
        _switch_images[1].paste(on_pil)
    # Just the switch inside clam's focus ring; the setting's name is a
    # separate label to its left (see _setting_row).
    style.layout("Switch.TCheckbutton", [
        ("Checkbutton.padding", {"sticky": "nswe", "children": [
            ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                (_SWITCH_ELEMENT, {"sticky": ""}),
            ]}),
        ]}),
    ])


# Radio buttons (2026-11-23, user: "more prominent", a cleaner look):
# drawn like the checkbox, same create-once rule. Unselected: a clear ring
# that darkens on hover; selected: an accent disc with a white dot (as in
# Windows 11). The image is wider than the circle: the gap before the text.
_RADIO_SIZE = 18
_RADIO_IMAGE = (_RADIO_SIZE + 8, _RADIO_SIZE)
_RADIO_ELEMENT = "SumitRadio.indicator"
_radio_images = None  # photos once created, in _RADIO_STATES order
_RADIO_STATES = ("normal", "hover", "selected", "disabled", "disabled_selected")


def _draw_radio_glyphs(ring, ring_hover, fill, accent, accent_fg, faint):
    scale = 4
    w, h = _RADIO_IMAGE[0] * scale, _RADIO_IMAGE[1] * scale
    d0 = _RADIO_SIZE * scale
    pad = scale  # anti-aliased edge room
    box = (pad, pad, d0 - pad, d0 - pad)
    dot = d0 * 0.2
    c = d0 / 2
    inner = (c - dot, c - dot, c + dot, c + dot)
    width = round(2 * scale)
    out = []
    for state in _RADIO_STATES:
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        if state == "selected":
            d.ellipse(box, fill=accent)
            d.ellipse(inner, fill=accent_fg)
        elif state == "disabled_selected":
            d.ellipse(box, fill=faint)
            d.ellipse(inner, fill=fill)
        else:
            outline = {"normal": ring, "hover": ring_hover, "disabled": faint}[state]
            # Not filled: it lies on cards of several colours.
            d.ellipse(box, outline=outline, width=width)
        out.append(img.resize(_RADIO_IMAGE, Image.LANCZOS))
    return out


def _apply_radio_glyphs(style, ring, ring_hover, fill, accent, accent_fg, faint):
    global _radio_images
    pils = _draw_radio_glyphs(ring, ring_hover, fill, accent, accent_fg, faint)
    if _radio_images is None:
        _radio_images = tuple(ImageTk.PhotoImage(i) for i in pils)
        normal, hover, sel, dis, dis_sel = _radio_images
        style.element_create(
            _RADIO_ELEMENT, "image", normal,
            ("disabled selected", dis_sel), ("disabled", dis),
            ("selected", sel), ("active", hover),
        )
    else:
        for photo, pil in zip(_radio_images, pils):
            photo.paste(pil)
    for name in ("TRadiobutton", "Card.TRadiobutton"):
        style.layout(name, [
            ("Radiobutton.padding", {"sticky": "nswe", "children": [
                (_RADIO_ELEMENT, {"side": "left", "sticky": ""}),
                ("Radiobutton.focus", {"side": "left", "sticky": "w", "children": [
                    ("Radiobutton.label", {"sticky": "nswe"}),
                ]}),
            ]}),
        ])


# Section cards (2026-11-23): each settings section is a rounded surface on
# the page's canvas color, instead of sections split by lines. The image
# element's border keeps the corners while it stretches.
_SECTION_ELEMENT = "SumitSection.background"
_SECTION_IMAGE = (40, 40)
_section_image = None


# Over the winter village the page's own color isn't drawn (backdrop.py), so
# corner pixels blended with that color would show as dark or white specks.
_over_village = False


def _finish_round(img, size, outer):
    """A rounded shape, drawn large on nothing, at its real size on `outer`."""
    img = img.resize(size, Image.LANCZOS)
    if _over_village:
        img.putalpha(img.getchannel("A").point(lambda a: 0 if a < 110 else min(255, a + 70)))
    base = Image.new("RGBA", size, outer)
    base.alpha_composite(img)
    return base


# Tk fills a card by laying the picture's middle side by side: 16 pixels at a
# time took up to 40 ms a card, most of the time the window needed to appear
# (2026-12-28). The middle is one flat color, so it can be made long.
_LONG = (280, 120)


def _lengthen(img, border):
    """`img`, a small rounded shape, with its middle stretched to _LONG;
    corners and edges stay as they are."""
    (w, h), (long_w, long_h) = img.size, _LONG
    mid = w // 2
    wide = Image.new("RGBA", (long_w, h))
    wide.paste(img.crop((mid, 0, mid + 1, h)).resize((long_w, h), Image.NEAREST))
    wide.paste(img.crop((0, 0, border, h)), (0, 0))
    wide.paste(img.crop((w - border, 0, w, h)), (long_w - border, 0))
    mid = h // 2
    tall = Image.new("RGBA", (long_w, long_h))
    tall.paste(wide.crop((0, mid, long_w, mid + 1)).resize((long_w, long_h), Image.NEAREST))
    tall.paste(wide.crop((0, 0, long_w, border)), (0, 0))
    tall.paste(wide.crop((0, h - border, long_w, h)), (0, long_h - border))
    return tall


def _draw_section_glyph(canvas, card, edge):
    scale = 4
    w, h = _SECTION_IMAGE[0] * scale, _SECTION_IMAGE[1] * scale
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle(
        (0, 0, w - 1, h - 1), radius=10 * scale, fill=card, outline=edge, width=scale)
    return _finish_round(img, _SECTION_IMAGE, canvas)


def _apply_section_glyph(style, canvas, card, edge):
    global _section_image
    pil = _lengthen(_draw_section_glyph(canvas, card, edge), 14)
    if _section_image is None:
        _section_image = ImageTk.PhotoImage(pil)
        style.element_create(_SECTION_ELEMENT, "image", _section_image,
                             border=14, sticky="nsew",
                             width=_SECTION_IMAGE[0], height=_SECTION_IMAGE[1])
    else:
        _section_image.paste(pil)
    style.layout("Section.TFrame", [(_SECTION_ELEMENT, {"sticky": "nswe"})])


# Rounded buttons and inner cards (2026-11-29, user: the look of Framer's
# site): one stretchable rounded-rectangle image per state, same
# create-once rule as the glyphs above (element names live as long as the
# shared interpreter; later applies repaint the photos in place).
_round_images = {}  # element name -> [photo per state]


def _draw_round(outer, fill, edge, radius, size=40, edge_width=1):
    scale = 4
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, s - 1, s - 1), radius=radius * scale, fill=fill,
                        outline=edge or fill, width=edge_width * scale)
    return _finish_round(img, (size, size), outer)


def _apply_round(style, element, layout_name, states, radius, children, outer,
                 edge_width=1, size=40):
    """`states`: [(state spec or None for the default, fill, edge)], first
    match wins as in ttk's own maps. Lays `layout_name` out as the rounded
    background with `children` inside."""
    pils = [_lengthen(_draw_round(outer, fill, edge, radius, size, edge_width), radius + 2)
            for _, fill, edge in states]
    if element not in _round_images:
        photos = [ImageTk.PhotoImage(p) for p in pils]
        _round_images[element] = photos
        default = next(p for (spec, _, _), p in zip(states, photos) if spec is None)
        style.element_create(
            element, "image", default,
            *[(spec, p) for (spec, _, _), p in zip(states, photos) if spec],
            border=radius + 2, padding=0, sticky="nsew", width=size, height=size)
    else:
        for photo, pil in zip(_round_images[element], pils):
            photo.paste(pil)
    opts = {"sticky": "nswe"}
    if children:
        opts["children"] = children
    style.layout(layout_name, [(element, opts)])


_BUTTON_CHILDREN = [("Button.padding", {"sticky": "nswe", "children": [
    ("Button.label", {"sticky": "nswe"})]})]


def _window_picture(hwnd, x, y, w, h):
    """What the window `hwnd` shows inside the screen rectangle x, y, w, h
    (its client area), as a PIL image, via PrintWindow: works even where
    another window overlaps it. None on failure. Same logical pixels as Tk
    (the app isn't DPI-aware)."""
    import ctypes
    from ctypes import wintypes
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    H = ctypes.c_void_p
    for f in (u.GetWindowDC, g.CreateCompatibleDC, g.CreateCompatibleBitmap, g.SelectObject):
        f.restype = H
    u.GetWindowDC.argtypes = [H]
    g.CreateCompatibleDC.argtypes = [H]
    g.CreateCompatibleBitmap.argtypes = [H, ctypes.c_int, ctypes.c_int]
    g.SelectObject.argtypes = [H, H]
    u.PrintWindow.argtypes = [H, H, ctypes.c_uint]
    g.GetDIBits.argtypes = [H, H, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
                            ctypes.c_void_p, ctypes.c_uint]
    g.DeleteObject.argtypes = [H]
    g.DeleteDC.argtypes = [H]
    u.ReleaseDC.argtypes = [H, H]
    u.GetWindowRect.argtypes = [H, ctypes.c_void_p]

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("a", ctypes.c_long),
                    ("b", ctypes.c_long), ("c", wintypes.DWORD), ("d", wintypes.DWORD)]

    r = wintypes.RECT()
    if not u.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    ww, wh = r.right - r.left, r.bottom - r.top
    if ww <= 0 or wh <= 0:
        return None
    hdc = u.GetWindowDC(hwnd)
    mdc = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, ww, wh)
    try:
        g.SelectObject(mdc, bmp)
        if not u.PrintWindow(hwnd, mdc, 2):  # PW_RENDERFULLCONTENT
            return None
        buf = ctypes.create_string_buffer(ww * wh * 4)
        bih = BIH(ctypes.sizeof(BIH), ww, -wh, 1, 32, 0, 0, 0, 0, 0, 0)
        if not g.GetDIBits(mdc, bmp, 0, wh, buf, ctypes.byref(bih), 0):
            return None
        whole = Image.frombuffer("RGBA", (ww, wh), buf, "raw", "BGRA", 0, 1).convert("RGB")
    finally:
        g.DeleteObject(bmp)
        g.DeleteDC(mdc)
        u.ReleaseDC(hwnd, hdc)
    left, top = x - r.left, y - r.top
    if left < 0 or top < 0 or left + w > ww or top + h > wh:
        return None
    return whole.crop((left, top, left + w, top + h))


def _fonts(root):
    """Windows 11's UI font (Segoe UI Variable) when it's installed, else
    Segoe UI (Windows 10)."""
    import tkinter.font as tkfont
    have = set(tkfont.families(root))

    def pick(*names):
        return next((n for n in names if n in have), names[-1])
    return {
        "text": pick("Segoe UI Variable Text", "Segoe UI"),
        "semi": pick("Segoe UI Variable Text Semibold", "Segoe UI Semibold"),
        "display": pick("Segoe UI Variable Display Semib", "Segoe UI Semibold"),
    }


# Sidebar item backgrounds (2026-10-30, user: highlighted on hover "just
# like Claude", no lines): rounded rectangles stretched behind the label
# via the image element's border, plain for normal, a soft fill on hover
# or keyboard focus, a stronger one for the chosen page. Same create-once
# rule as the checkbox.
_NAV_ELEMENT = "SumitNav.background"
_NAV_IMAGE = (40, 32)
_nav_images = None  # (normal, hover, chosen) photos once created


def _draw_nav_glyphs(sidebar, hover, chosen, edge, bar):
    """The chosen page (2026-11-23, user: a better light-mode menu): a
    raised pill with a hairline edge and a short accent bar on its left,
    as in Windows 11 Settings. The bar sits inside the image's fixed
    border with only straight rows in the stretched middle, so it stays one
    piece when the pill stretches."""
    scale = 4
    w, h = _NAV_IMAGE[0] * scale, _NAV_IMAGE[1] * scale
    out = []
    for fill in (sidebar, hover, chosen):
        if fill == sidebar:
            # Exactly the sidebar's color, to the last corner pixel: over the
            # winter village only that very color isn't drawn.
            out.append(Image.new("RGBA", _NAV_IMAGE, sidebar))
            continue
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        if fill == chosen:
            d.rounded_rectangle((0, 0, w - 1, h - 1), radius=7 * scale, fill=fill,
                                outline=edge, width=scale)
            d.rounded_rectangle((3 * scale, 7 * scale, 6 * scale, h - 7 * scale),
                                radius=2 * scale, fill=bar)
        else:
            d.rounded_rectangle((0, 0, w - 1, h - 1), radius=7 * scale, fill=fill)
        out.append(_finish_round(img, _NAV_IMAGE, sidebar))
    return out


def _apply_nav_glyphs(style, sidebar, hover, chosen, edge, bar):
    global _nav_images
    pils = _draw_nav_glyphs(sidebar, hover, chosen, edge, bar)
    if _nav_images is None:
        _nav_images = tuple(ImageTk.PhotoImage(p) for p in pils)
        normal, over, picked = _nav_images
        style.element_create(
            _NAV_ELEMENT, "image", normal,
            ("selected", picked), ("active", over), ("focus", over),
            border=10, sticky="nsew",
        )
    else:
        for photo, pil in zip(_nav_images, pils):
            photo.paste(pil)
    style.layout("Nav.TLabel", [
        (_NAV_ELEMENT, {"sticky": "nswe", "children": [
            ("Label.padding", {"sticky": "nswe", "children": [
                ("Label.label", {"sticky": "w"}),
            ]}),
        ]}),
    ])


# Pictures beside the choices in Settings > Appearance: one width, so their
# labels line up, and a gap before the label.
_CHOICE_W, _CHOICE_GAP = 32, 7


def _with_gap(img):
    out = Image.new("RGBA", (img.width + _CHOICE_GAP, img.height), (0, 0, 0, 0))
    out.paste(img, (0, 0))
    return out


def _swatch(pal):
    """A small rounded chip: the accent, then the listening line's color."""
    scale, w, h = 4, _CHOICE_W, 14
    colors = [pal["accent"], pal["line"]]
    img = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    part = w * scale / len(colors)
    for i, color in enumerate(colors):
        draw.rectangle((round(i * part), 0, round((i + 1) * part), h * scale), fill=color)
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, w * scale - 1, h * scale - 1), radius=4 * scale, fill=255)
    img.putalpha(mask)
    return _with_gap(img.resize((w, h), Image.LANCZOS))


def _anim_glyph(style, color):
    """A small still drawing of a listening style, for its radio in
    Settings > Appearance: a wave, seven bars, or a dot in a ring."""
    scale, w, h = 4, _CHOICE_W, 14
    img = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    mid = h * scale / 2
    if style == "bars":
        heights = (0.3, 0.6, 0.9, 1.0, 0.75, 0.45, 0.25)
        bw, gap = 2.4 * scale, 2.2 * scale
        x0 = (w * scale - (7 * bw + 6 * gap)) / 2
        for i, f in enumerate(heights):
            x = x0 + i * (bw + gap)
            half = max(bw / 2, f * (mid - scale))
            d.rounded_rectangle((x, mid - half, x + bw, mid + half), radius=bw / 2, fill=color)
    elif style == "pulse":
        # A dot with signal arcs either side, (( . )). Not a dot in a ring:
        # beside a radio button that read as a second, selected radio
        # (user, 2026-11-28).
        cx = w * scale / 2
        rgb = ImageColor.getrgb(color)[:3]
        r = 2.6 * scale
        d.ellipse((cx - r, mid - r, cx + r, mid + r), fill=color)
        for radius, alpha in ((6.0, 255), (10.5, 140)):
            rr = radius * scale
            box = (cx - rr, mid - rr, cx + rr, mid + rr)
            for start, end in ((-42, 42), (138, 222)):
                d.arc(box, start, end, fill=rgb + (alpha,), width=round(1.5 * scale))
    else:
        pts = []
        for i in range(61):
            x = i / 60
            env = math.sin(math.pi * x) ** 1.5
            pts.append((x * (w - 2) * scale + scale, mid - math.sin(x * 4 * math.tau) * env * (mid - scale)))
        d.line(pts, fill=color, width=round(1.5 * scale), joint="curve")
    return _with_gap(img.resize((w, h), Image.LANCZOS))


def _icon(kind, color):
    """The Speech page's small drawings: "pc", "lock" or "cloud"."""
    scale = 4
    w, h = {"pc": (20, 18), "lock": (14, 16), "cloud": (36, 28)}[kind]
    img = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def box(*v):
        return tuple(n * scale for n in v)

    line = round(1.7 * scale)
    if kind == "pc":
        d.rounded_rectangle(box(1, 1, 19, 13), radius=2 * scale, outline=color, width=line)
        d.line(box(10, 13, 10, 16.5), fill=color, width=line)
        d.line(box(5.5, 16.5, 14.5, 16.5), fill=color, width=line)
    elif kind == "lock":
        d.arc(box(3.5, 1, 10.5, 10), 180, 360, fill=color, width=line)
        d.line(box(4.3, 5, 4.3, 8), fill=color, width=line)
        d.line(box(9.7, 5, 9.7, 8), fill=color, width=line)
        d.rounded_rectangle(box(1.5, 7, 12.5, 15), radius=2 * scale, fill=color)
    else:
        # The outline of a cloud: its shape filled, then emptied again
        # slightly smaller; an arrow up inside.
        for fill, t in ((color, 0), ((0, 0, 0, 0), 2.6)):
            for cx, cy, r in ((9, 18, 8), (18, 12, 11), (27, 18, 8)):
                d.ellipse(box(cx - r + t, cy - r + t, cx + r - t, cy + r - t), fill=fill)
            d.rectangle(box(9, 18, 27, 26 - t), fill=fill)
        d.line(box(18, 22, 18, 13), fill=color, width=10)
        d.line(box(14, 16.5, 18, 12.5, 22, 16.5), fill=color, width=10, joint="curve")
        w, h = 24, 19  # level with the PC beside the other section title
    return img.resize((w, h), Image.LANCZOS)


# The open window, for test scripts.
_window = None

# Sidebar pages, top to bottom; About sits at the bottom of the sidebar.
# Feedback got its own page on 2026-10-30 (was the bottom of About).
# Audio and Output share one page since 2026-10-31 (user request), which
# also shows the devices in use. Dictation became History on 2026-11-23.
# Speech (2026-11-28) holds what General's Processing section did, first
# as in the mock-up; General moved down to the settings people rarely change.
# History and Feedback were pages of their own until 2026-11-29; the
# user asked for them inside General.
_PAGES = ["Speech", "Auto Text", "Hotkeys", "Audio & Output", "General", "About"]
# About's two columns: text width in each.
_ABOUT_WRAP = 370
# The muted line under each page's title (Speech builds its own).
_LINES = {
    "Auto Text": "Replaces a spoken word or phrase with the text you set.",
    "Hotkeys": "Key and recording mode for dictation.",
    "Audio & Output": "Microphone, playback device and text output.",
    "General": "Startup, appearance, history and feedback.",
    "About": "Version, updates, privacy and credits.",
}


# Theme, color scheme and listening style apply at once while Settings is
# open (previews); closing without Save puts back what they were. Reloading
# settings.json alone didn't: a key that was never saved (listen_style for
# everyone updating to 1.3.25) kept the unsaved choice until a restart
# (neutral QA 2026-11-23).
_APPEARANCE = ("THEME", "COLOR_SCHEME", "LISTEN_STYLE")
_appearance_at_open = {}


def _on_closed():
    global _is_open, _window
    _window = None
    for name, value in _appearance_at_open.items():
        setattr(config, name, value)
    # Then whatever was saved wins (Save and apply writes these keys).
    settings.load_into_config()
    with _open_lock:
        _is_open = False


def open_settings(on_applied=None, model_controller=None):
    global _is_open
    with _open_lock:
        if _is_open:
            return
        _appearance_at_open.clear()
        _appearance_at_open.update({n: getattr(config, n) for n in _APPEARANCE})
        _is_open = True

    overlay = overlay_thread.get()
    overlay._ready.wait(timeout=3)
    if overlay._failed:
        with _open_lock:
            _is_open = False
        return

    def _build():
        try:
            _SettingsWindow(on_applied, model_controller, overlay).build()
        except Exception:
            _on_closed()

    overlay.build(_build)


def window_styles(window):
    """Settings' ttk styles and colors for another window on the shared root
    (file_window). An open Settings window has applied them already."""
    theme = _window if _is_open else None
    if theme is None:
        theme = _SettingsWindow.__new__(_SettingsWindow)
        theme.root, theme._icons, theme._backdrop = window, {}, None
        theme._winter = winter.active()
        theme._apply_theme()
    return {name: getattr(theme, "_" + name)
            for name in ("bg", "fg", "field", "ring", "accent", "accent_fg")}


# Keys people type with. A hotkey made only of these would start (in tap
# mode: toggle) dictation in the middle of ordinary typing.
_TYPING_KEYS = {"space", "enter", "tab", "backspace"}


def _key_names(keys):
    return [getattr(k, "name", None) or getattr(k, "char", None) for k in keys]


def _hotkey_problem(normal):
    """Why this hotkey can't be saved, or None. A list of key names
    (settings.json format)."""
    def typing_only(names):
        # Shift counts too: Shift + A is a capital A, and Shift alone goes
        # down with every capital letter.
        return names and all(
            n in _TYPING_KEYS or len(n) == 1 or n.startswith("shift") for n in names)

    if typing_only(normal):
        return ("A hotkey can't be only letters, numbers, Shift, Space or Enter -- "
                "dictation would start while you type. Pick a key like "
                "Right Ctrl, or a pair such as Ctrl + Alt. Your previous "
                "hotkey is kept.")
    return None


def _hotkey_display(key):
    return _friendly_key_name(key)


class _SettingsWindow(settings_speech.SpeechTab):
    def __init__(self, on_applied, model_controller, overlay):
        self.on_applied = on_applied
        self.model_controller = model_controller
        self.overlay = overlay
        self.pending_hotkey = None
        self._capturing = False

    def build(self):
        global _window
        self.root = tk.Toplevel(self.overlay.root)
        # Built hidden and faded in once complete (2026-11-29, user: the
        # inner sections drew after the outer ones, over a few seconds).
        self.root.withdraw()
        self.root.title(f"{APP_NAME} Settings")
        app_icon.set_window_icon(self.root)
        # No explicit .geometry() call -- same fix as onboarding.py's
        # Continue-button clipping (2026-09-19): a hardcoded WxH doesn't
        # account for actual content height, and content has grown since
        # 600x480 was chosen (confirmed live 2026-09-20: the General tab's
        # Processing box, added in 1.3.0, pushed the real required height
        # to 531px, squeezing the Save/Close bar down to ~1px on every
        # tab). Leaving geometry() uncalled keeps Tk's own pack-based
        # propagation active, so the window sizes to its actual content
        # and keeps re-sizing correctly as content changes later (e.g. the
        # Models tab's download progress bar appearing).
        self.root.minsize(720, 460)
        # The winter look (winter.py): decided once, when Settings opens.
        self._winter = winter.active()
        self._backdrop = None
        self._icons = {}
        self._apply_theme()

        # Sidebar of pages on the left, the chosen page on the right
        # (2026-10-30: the top tab strip read as "Windows XP"). Every page
        # is gridded into the same cell and raised when chosen, so the
        # window sizes to the largest page and doesn't jump on a switch.
        self._build_sidebar()
        content = ttk.Frame(self.root, style="Canvas.TFrame")
        content.pack(side="left", fill="both", expand=True)
        self._content = content
        if self._winter:
            # The snowy village behind the sidebar and every page.
            self._backdrop = backdrop.Backdrop(self.root, self._side, content)
            self._backdrop.recolor(*self._backdrop_look)

        # The Save bar is packed first, at the bottom, so it always shows;
        # the page above it scrolls when the screen is too short for it
        # (2026-11-18, user report: on 1366x768 screens Save and Close
        # were off the bottom -- the General page alone needs ~850 px).
        bar = self._bar = ttk.Frame(content, padding=(28, 8, 28, 12), style="Canvas.TFrame")
        bar.pack(side="bottom", fill="x")
        self.saved_label = ttk.Label(bar, text="", style="Canvas.TLabel")
        self.saved_label.pack(side="left")
        ttk.Button(bar, text="Close", command=self._close,
                   style="Canvas.TButton").pack(side="right")
        ttk.Button(bar, text="Save and apply", command=self._save,
                   style="Canvas.Accent.TButton").pack(side="right", padx=8)

        viewport = ttk.Frame(content, style="Canvas.TFrame")
        viewport.pack(fill="both", expand=True)
        self._scroll_canvas = canvas = tk.Canvas(
            viewport, bg=self._bg, highlightthickness=0, bd=0, yscrollincrement=20,
            width=0, height=0)
        self._scrollbar = ttk.Scrollbar(viewport, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=self._scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        area = ttk.Frame(canvas, style="Canvas.TFrame")
        self._area = area
        self._area_item = canvas.create_window(0, 0, window=area, anchor="nw")
        area.columnconfigure(0, weight=1)
        area.rowconfigure(0, weight=1)
        builders = {
            "Speech": self._tab_speech,
            "General": self._page_general,
            "Auto Text": self._tab_dictionary,
            "Hotkeys": self._tab_hotkeys,
            "Audio & Output": self._tab_audio_output,
            "About": self._tab_about,
        }
        self._pages = {}
        self._wide_columns = []  # (second column, gap above it when stacked)
        self._title_rows = {}
        for name in _PAGES:
            page = ttk.Frame(area, padding=(28, 16, 28, 8), style="Canvas.TFrame")
            page.grid(row=0, column=0, sticky="nsew")
            # A row, so a page can put a control beside its title.
            title_row = ttk.Frame(page, style="Canvas.TFrame")
            title_row.pack(fill="x", pady=(0, 6))
            ttk.Label(title_row, text=name, style="PageTitle.TLabel").pack(side="left")
            self._title_rows[name] = title_row
            body = ttk.Frame(page, style="Canvas.TFrame")
            body.pack(fill="both", expand=True)
            if name in _LINES:
                ttk.Label(body, text=_LINES[name], style="CanvasMuted.TLabel").pack(
                    anchor="w", pady=(0, 10))
            builders[name](body)
            self._pages[name] = page

        self._page_cap = None
        self._page_h = None  # the Speech page's height, the window's
        self.page = "Speech"
        canvas.bind("<Configure>", lambda e: self._fit_scroll())
        # Bound on the window itself, so it covers every widget in it
        # (each one's bindtags include its toplevel), not the shared root.
        self.root.bind("<MouseWheel>", self._on_wheel)
        self.root.bind("<FocusIn>", self._scroll_to_focus)
        self.select_page("Speech")
        self._place_on_screen()
        self._watch_page_size()
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        _window = self
        self._fade_in()

    def _fade_in(self, started=None):
        """Show the finished window, 0 -> 1 opacity over ~150 ms.

        Windows only draws a window once it is shown, so it is shown fully
        transparent and drawn to the end first (user report, 2026-12-28: it
        came "in phases": at 80% opacity most of it wasn't drawn yet)."""
        try:
            if started is None:
                self.root.update_idletasks()
                self.root.attributes("-alpha", 0.0)
                self.root.deiconify()
                self.root.lift()
                self._draw_all()
                self.root.focus_force()
                started = time.perf_counter()
            t = min(1.0, (time.perf_counter() - started) / 0.15)
            self.root.attributes("-alpha", 1 - (1 - t) ** 2)
            if t < 1.0:
                self.root.after(16, lambda: self._fade_in(started))
        except tk.TclError:
            pass  # closed while fading in

    def _draw_all(self):
        """Everything drawn, the village included, before anyone sees it."""
        for _ in range(3):  # sizes settle, the village is drawn to them, then the rest
            self.root.update()
        try:
            ctypes.windll.dwmapi.DwmFlush()  # ... and it has reached the screen
        except (AttributeError, OSError):
            pass

    # ---------------- fitting small screens ----------------

    def _place_on_screen(self):
        """Cap the page height to the screen's work area (minus the Save
        bar and the title bar), then put the window where all of it shows."""
        self.root.update_idletasks()
        # The window is as tall as the Speech page and at least as wide, in
        # either language, so nothing moves when an option changes.
        self._page_min_w, self._page_h = self._measure_speech()
        self._fit_scroll()  # page sizes are known only now
        self.root.update_idletasks()
        try:
            x, y = self.root.winfo_pointerxy()
            left, top, right, bottom = error_toast._work_area(x, y)
        except Exception:
            left, top = 0, 0
            right, bottom = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        # The title bar and frame aren't part of Tk's size; ~40 px on
        # Windows 11 at any scale (Tk works in the same logical pixels).
        frame = 40
        # Everything in the right-hand column that isn't the page: the bar.
        fixed = self._content.winfo_reqheight() - int(self._scroll_canvas["height"])
        self._page_cap = max(200, bottom - top - frame - fixed)
        self._fit_scroll()
        self.root.update_idletasks()
        # Too wide for this screen (1366x768 at 125% is 1093 wide here):
        # the side-by-side columns go back to one above the other.
        if self.root.winfo_reqwidth() + 16 > right - left:
            self._stack_columns()
            self._remeasure()
        w = self.root.winfo_reqwidth()
        h = self.root.winfo_reqheight() + frame
        x = left + max(0, (right - left - w) // 2)
        y = top + max(0, (bottom - top - h) // 2)
        self.root.geometry(f"+{x}+{y}")

    def _remeasure(self):
        self.root.update_idletasks()
        self._page_min_w = 0
        self._page_min_w, self._page_h = self._measure_speech()
        self._fit_scroll()
        self.root.update_idletasks()

    def _stack_columns(self):
        """The side-by-side columns (Audio & Output, About) one above the
        other, for screens too narrow for them."""
        for second, gap in self._wide_columns:
            second.grid(row=1, column=0, columnspan=2, sticky="new", pady=(gap, 0))
            # An emptied column in a "uniform" group would keep its width.
            second.master.columnconfigure(1, weight=0, uniform="")

    def _fit_scroll(self):
        """Size the page area: as tall as the Speech page (so the window
        stays short and doesn't jump) but no taller than the screen allows;
        a scrollbar shows only when the chosen page doesn't fit. It sits
        over the page's right margin, so it never changes the width."""
        canvas = self._scroll_canvas
        page = self._pages[self.page]
        need = page.winfo_reqheight()
        # Only the chosen page is on screen (select_page), so the widest
        # page sets the width.
        want_w = max(p.winfo_reqwidth() for p in self._pages.values())
        # Never narrower than before while open: a page that grows for a
        # moment (a longer status line) mustn't make the window jump back.
        want_w = max(want_w, getattr(self, "_page_min_w", 0))
        self._page_min_w = want_w
        want_h = self._page_h or max(p.winfo_reqheight() for p in self._pages.values())
        if self._page_cap:
            want_h = min(want_h, self._page_cap)
        if int(canvas["width"]) != want_w or int(canvas["height"]) != want_h:
            canvas.configure(width=want_w, height=want_h)
        ch = canvas.winfo_height() if canvas.winfo_ismapped() else want_h
        cw = canvas.winfo_width() if canvas.winfo_ismapped() else want_w
        h = max(ch, need)
        canvas.itemconfigure(self._area_item, width=cw, height=h)
        canvas.configure(scrollregion=(0, 0, cw, h))
        # Against the height the area is being given too, not only the one
        # it has: while it grows, the old height flashed the scrollbar on
        # and off (a Best download, 2026-11-29).
        if need > max(ch, want_h) + 1:
            if not self._scrollbar.winfo_manager():
                self._scrollbar.place(relx=1.0, rely=0, relheight=1.0, anchor="ne")
        elif self._scrollbar.winfo_manager():
            self._scrollbar.place_forget()
            canvas.yview_moveto(0)

    def _watch_page_size(self):
        # Pages grow and shrink as they change (a download bar appears, a
        # card's text changes); there's no event for a requested-size
        # change, so check a few times a second while the window is open.
        try:
            if not self.root.winfo_exists():
                return
            self._fit_scroll()
            self.root.after(300, self._watch_page_size)
        except tk.TclError:
            pass

    def _on_wheel(self, event):
        # Tables, text boxes and dropdowns scroll themselves.
        if event.widget.winfo_class() in ("Treeview", "Text", "TCombobox", "Listbox"):
            return
        if not self._scrollbar.winfo_ismapped():
            return
        if self._pages[self.page].winfo_reqheight() <= self._scroll_canvas.winfo_height() + 1:
            return
        self._scroll_canvas.yview_scroll(int(-event.delta / 120) * 3, "units")

    def _scroll_to_focus(self, event):
        """Tab onto a control below the fold scrolls it into view."""
        w, canvas = event.widget, self._scroll_canvas
        if not self._scrollbar.winfo_ismapped() or not isinstance(w, tk.Misc):
            return
        if not str(w).startswith(str(self._area) + "."):
            return
        y = w.winfo_rooty() - self._area.winfo_rooty()
        top = canvas.canvasy(0)
        view = canvas.winfo_height()
        total = float(canvas.cget("scrollregion").split()[3])
        if y < top:
            canvas.yview_moveto(max(0, y - 12) / total)
        elif y + w.winfo_height() > top + view:
            canvas.yview_moveto((y + w.winfo_height() + 12 - view) / total)

    def _build_sidebar(self):
        # The side padding is the margin around each item's highlight
        # (2026-10-30, user: highlights "less wide").
        side = self._side = ttk.Frame(self.root, style="Sidebar.TFrame",
                                      padding=(16, 18, 16, 12))
        side.pack(side="left", fill="y")
        ttk.Label(side, text=APP_NAME, style="SidebarTitle.TLabel").pack(
            anchor="w", padx=(12, 32))
        ttk.Label(side, text="Settings", style="SidebarMuted.TLabel").pack(
            anchor="w", padx=12, pady=(0, 16))
        bold = tkfont.Font(root=self.root, family=_fonts(self.root)["semi"], size=10)
        widest = max(bold.measure(name) for name in _PAGES)
        ttk.Frame(side, style="Sidebar.TFrame", width=widest + 58, height=1).pack()
        self._nav = {}
        for name in _PAGES:
            label = ttk.Label(side, text=name, style="Nav.TLabel", takefocus=True)
            label.pack(side="bottom" if name == "About" else "top", fill="x", pady=1)
            pick = lambda e=None, n=name: self.select_page(n)
            label.bind("<Button-1>", pick)
            label.bind("<Return>", pick)
            label.bind("<space>", pick)
            # Up/Down move through the pages, as in Windows' own Settings.
            label.bind("<Up>", lambda e=None, n=name: self._nav_step(n, -1))
            label.bind("<Down>", lambda e=None, n=name: self._nav_step(n, 1))
            for event, state in (("<Enter>", "active"), ("<Leave>", "!active"),
                                 ("<FocusIn>", "focus"), ("<FocusOut>", "!focus")):
                label.bind(event, lambda e=None, l=label, s=state: l.state([s]))
            self._nav[name] = label

    def _nav_step(self, name, step):
        i = min(max(_PAGES.index(name) + step, 0), len(_PAGES) - 1)
        self.select_page(_PAGES[i])
        self._nav[_PAGES[i]].focus_set()
        return "break"

    def select_page(self, name):
        # Only the chosen page is gridded (was: all seven stacked in one
        # cell and the chosen one raised). Hidden pages stacked underneath
        # were restyled and repainted too, so a Light/Dark switch took ~0.9 s
        # and the window changed color piece by piece (user, 2026-11-23).
        for n, page in self._pages.items():
            if n != name:
                page.grid_remove()
        self._pages[name].grid()
        for n, label in self._nav.items():
            label.state(["selected" if n == name else "!selected"])
        self.page = name
        self._scroll_canvas.yview_moveto(0)
        self._render_old()  # beside Save on the Speech page only
        self._fit_scroll()

    def _section(self, parent, title, first=False, grow=False):
        """A page section: a soft rounded card without an outline, like the
        Speech page's, its heading (None: a plain strip), and the frame its
        settings go in. `grow`: fill the parent's height (side-by-side
        cards line up)."""
        card = ttk.Frame(parent, style="Section.TFrame", padding=(16, 8, 16, 8))
        card.pack(fill="both" if grow else "x", expand=grow, pady=(0 if first else 12, 0))
        if title:
            ttk.Label(card, text=title, style="Section.TLabel").pack(anchor="w", pady=(0, 4))
        body = ttk.Frame(card)
        body.pack(fill="x")
        return body

    def _heading(self, parent, text, online=False, pady=(12, 8)):
        """A heading on the page itself, above a pair of choice cards;
        `online`: with the "Uses internet" badge."""
        row = ttk.Frame(parent, style="Canvas.TFrame")
        row.pack(fill="x", pady=pady)
        ttk.Label(row, text=text, style="SpeechHead.TLabel").pack(side="left")
        if online:
            ttk.Label(row, text="Uses internet", style="PageNetTag.TLabel").pack(
                side="left", padx=(8, 0))

    def _card_head(self, parent, text, online=False):
        """A card's own heading row, with the badge for what sends
        something out."""
        row = ttk.Frame(parent)
        row.pack(anchor="w", pady=(0, 2))
        ttk.Label(row, text=text, style="Section.TLabel").pack(side="left")
        if online:
            ttk.Label(row, text="Uses internet", style="CardNetTag.TLabel").pack(
                side="left", padx=(8, 0))

    def _choice_cards(self, parent, var, choices, wrap, command=None, stacked=False):
        """Either/or as two cards, side by side (`stacked`: one above the
        other), like the Speech page's: [(value, title, line or None)], the
        radio at the top right, the chosen card tinted. `command` runs
        after a pick."""
        row = ttk.Frame(parent, style="Canvas.TFrame")
        row.pack(fill="x")
        cards = []
        for col, (value, title, line) in enumerate(choices):
            parts = []
            box = self._pick_card(row, parts, padding=(14, 8))
            if stacked:
                row.columnconfigure(0, weight=1)
                box.grid(row=col, column=0, sticky="nsew", pady=(col * 8, 0))
            else:
                row.columnconfigure(col, weight=1, uniform="choice")
                box.grid(row=0, column=col, sticky="nsew",
                         padx=(col * 6, 6 - col * 6))
            head = self._part(parts, ttk.Frame(box), "PickIn.TFrame")
            head.pack(fill="x")
            radio = self._part(parts, ttk.Radiobutton(
                head, value=value, variable=var,
                command=command or ""), "Pick.TRadiobutton")
            radio.pack(side="right", anchor="n")
            self._part(parts, ttk.Label(head, text=title, wraplength=wrap, justify="left"),
                       "PickHead.TLabel").pack(side="left")
            if line:
                self._part(parts, ttk.Label(box, text=line, wraplength=wrap, justify="left"),
                           "PickCap.TLabel").pack(anchor="w", pady=(2, 0))
            self._clickable(box, parts, radio)
            cards.append((value, box, parts, radio))

        def paint(*_):
            for value, box, parts, _radio in cards:
                self._paint(box, parts, var.get() == value)

        var.trace_add("write", paint)
        paint()
        return {value: (box, radio) for value, box, _parts, radio in cards}

    def _segmented(self, parent, var, choices, command, style="CardSeg"):
        """A segmented switch inside a card: [(label, value, image)]."""
        seg = ttk.Frame(parent, style="CardSeg.TFrame", padding=2)
        buttons = {}
        for label, value, image in choices:
            extra = {"image": image, "compound": "left"} if image else {}
            b = ttk.Radiobutton(seg, text=label, value=value, variable=var,
                                command=command, style="CardSeg.TRadiobutton", **extra)
            b.pack(side="left")
            b.bind("<Return>", lambda e, b=b: b.invoke())
            buttons[value] = b
        return seg, buttons

    def _setting_row(self, parent, title, desc=None, wrap=None):
        """A row with the setting's name (and a muted line under it) on
        the left; the caller grids its control at column 1, on the right."""
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=3)
        row.columnconfigure(0, weight=1)
        text = ttk.Frame(row)
        text.grid(row=0, column=0, sticky="w")
        ttk.Label(text, text=title).pack(anchor="w")
        if desc:
            ttk.Label(text, text=desc, style="Muted.TLabel",
                      wraplength=wrap or 0, justify="left").pack(anchor="w")
        return row

    def _close(self):
        self.root.destroy()
        _on_closed()

    # ---------------- theme ----------------

    def _effective_theme(self):
        if config.THEME in ("light", "dark"):
            return config.THEME
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                light, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return "light" if light else "dark"
        except Exception:
            return "light"

    def _apply_theme(self):
        # clam in both modes: the native vista theme draws tabs itself and
        # ignores color styling, and the active tab must stand out.
        global _over_village
        _over_village = self._winter
        style = ttk.Style(self.root)
        if style.theme_use() != "clam":
            style.theme_use("clam")
        # Colors from palette.py (2026-10-26, user request: "more
        # colorful", then "not the generic AI look").
        pal = palette.get()
        mode = "dark" if self._effective_theme() == "dark" else "light"
        # In winter the default scheme is teal and coral; the saved choice
        # and the other schemes are left as they are.
        frosty = self._winter and pal is palette.PALETTES[palette.DEFAULT]
        if frosty:
            pal = {**pal, **winter.PALETTE, **winter.ACCENTS[mode]}
        plain_muted = pal[mode]["muted"]
        if self._winter:
            pal = {**pal, mode: {**pal[mode],
                                 "muted": winter.on_card(plain_muted, pal[mode]["fg"])}}
        m = pal[mode]
        bg, fg, field, raised = m["bg"], m["fg"], m["field"], m["raised"]
        border, hover, title = m["border"], m["hover"], m["title"]
        accent, accent_fg, accent_hover = pal["accent"], pal["accent_fg"], pal["accent_hover"]

        muted = m["muted"]
        # The sidebar sits between the page and the raised color; the
        # chosen page's item is raised, hover halfway to it.
        dark = self._effective_theme() == "dark"
        if dark:
            sidebar = pill._mix(bg, raised, 0.5)
            nav_hover = pill._mix(sidebar, raised, 0.45)
            nav_chosen = pill._mix(raised, hover, 0.5)
        else:
            # Light (2026-11-23): a quiet sidebar close to the page, the
            # chosen page a white pill, hover halfway between.
            sidebar = pill._mix(bg, raised, 0.28)
            nav_chosen = field
            nav_hover = pill._mix(sidebar, raised, 0.35)
        if "side" in m:
            sidebar = m["side"]
            nav_hover = pill._mix(sidebar, nav_chosen, 0.5)

        # The Speech page's surfaces on every page (2026-12-26): soft fills
        # and no outlines; `field` (inputs, tables, quiet buttons) is the
        # fill of a button on a card.
        surfaces = palette.speech_colors(pal, mode, winter.SPEECH[mode] if frosty else None)
        canvas, card = bg, surfaces["card"]
        # Muted text on the page itself, not on a card.
        page_muted = winter.on_scene(plain_muted, fg) if self._winter else muted
        surfaces["page_muted"] = page_muted
        field, ring = surfaces["soft"], surfaces["ring"]
        inset = pill._mix(field, raised, 0.45)
        edge = card
        fonts = _fonts(self.root)
        text_font, semi = fonts["text"], fonts["semi"]

        self.root.configure(bg=canvas)
        style.configure(".", background=card, foreground=fg,
                        fieldbackground=field, bordercolor=border,
                        lightcolor=card, darkcolor=card, font=(text_font, 10))
        style.configure("Canvas.TFrame", background=canvas)
        style.configure("Canvas.TLabel", background=canvas)
        _apply_section_glyph(style, canvas, card, edge)
        style.configure("Sidebar.TFrame", background=sidebar)
        style.configure("SidebarTitle.TLabel", background=sidebar, foreground=fg,
                        font=(fonts["display"], 14))
        style.configure("SidebarMuted.TLabel", background=sidebar, foreground=page_muted)
        style.configure("Nav.TLabel", foreground=page_muted, padding=(16, 7))
        style.map("Nav.TLabel", foreground=[("selected", fg), ("active", fg), ("focus", fg)],
                  font=[("selected", (semi, 10))])
        _apply_nav_glyphs(style, sidebar, nav_hover, nav_chosen,
                          edge=pill._mix(nav_chosen, border, 0.5),
                          bar=title if dark else accent)
        style.configure("PageTitle.TLabel", background=canvas,
                        font=(fonts["display"], 22))
        # Headings in the text color, not the accent (2026-11-29, Framer's
        # look): color is kept for what you can click or have chosen.
        style.configure("Section.TLabel", foreground=fg, font=(semi, 11))
        style.configure("Sub.TLabel", font=(semi, 10))
        style.configure("TSeparator", background=edge)
        # Speech page: the muted line under the title, small capitals headings.
        style.configure("CanvasMuted.TLabel", background=canvas, foreground=page_muted)
        style.configure("Cap.TLabel", foreground=muted, font=(semi, 8))
        # Boxes inside a section (the model cards, the dictation example):
        # a slightly tinted panel with a hairline edge.
        style.configure("Card.TFrame", background=inset, bordercolor=edge,
                        lightcolor=edge, darkcolor=edge, relief="solid", borderwidth=1)
        # Rounded like the sections they sit in (2026-11-29).
        _apply_round(style, "SumitCard.background", "Card.TFrame",
                     [(None, inset, edge)], radius=10, children=[], outer=card)
        style.configure("CardBody.TFrame", background=inset)
        style.configure("Card.TLabel", background=inset)
        style.configure("CardTitle.TLabel", background=inset, font=(semi, 10))
        style.configure("CardMuted.TLabel", background=inset, foreground=muted)
        style.configure("CardCap.TLabel", background=inset, foreground=muted, font=(semi, 8))
        # A switch inside a card (Optimize Narration): the layout comes from
        # Switch.TCheckbutton, only the background differs.
        style.configure("Card.Switch.TCheckbutton", background=inset)
        style.map("Card.Switch.TCheckbutton", background=[("active", inset)])
        # Voice models grouped on one tinted panel (pick one of them), the
        # grammar card outside it (user, 2026-11-29): the panel sits between
        # the section and the cards in tone.
        group = pill._mix(card, accent, 0.10 if dark else 0.06)
        group_edge = pill._mix(edge, accent, 0.4)
        style.configure("Group.TFrame", background=group, bordercolor=group_edge,
                        lightcolor=group_edge, darkcolor=group_edge, relief="solid",
                        borderwidth=1)
        style.configure("GroupBody.TFrame", background=group)
        style.configure("GroupCap.TLabel", background=group, foreground=muted, font=(semi, 8))
        style.configure("GroupMuted.TLabel", background=group, foreground=muted)
        # The voice model choice in each card (Fast / Best).
        style.configure("Card.TRadiobutton", background=inset, font=(semi, 10))
        style.map("Card.TRadiobutton", background=[("active", inset)],
                  foreground=[("disabled", muted)])
        # Flat buttons: clam's light/dark edge colors set to the face
        # color remove its bevel.
        style.configure("TButton", background=raised, lightcolor=raised, darkcolor=raised,
                        bordercolor=border, padding=(16, 5))
        style.map(
            "TButton",
            background=[("disabled", raised), ("active", hover)],
            lightcolor=[("active", hover)], darkcolor=[("active", hover)],
            foreground=[("disabled", pill._mix(muted, raised, 0.35))],
        )
        # Rounded, borderless buttons (2026-11-29): a soft filled face,
        # darker on hover and press, an accent edge for keyboard focus.
        press = pill._mix(hover, fg, 0.08)
        clear = (0, 0, 0, 0)
        _apply_round(style, "SumitBtn.background", "TButton", [
            ("disabled", pill._mix(raised, card, 0.4), None),
            ("pressed", press, None),
            ("active", hover, None),
            ("focus", raised, accent if not dark else title),
            (None, raised, None),
        ], radius=8, children=_BUTTON_CHILDREN, outer=clear)
        # The rounded face's corners show the style's background: one style
        # per surface a button sits on (section card, model card, page).
        style.configure("TButton", padding=(14, 3))
        style.map("TButton", background=[], lightcolor=[], darkcolor=[])
        for name, under in (("TButton", card), ("Card.TButton", inset),
                            ("Canvas.TButton", canvas)):
            style.configure(name, background=under, lightcolor=under, darkcolor=under,
                            bordercolor=under)
        # The main action ("Save and apply") in the accent color.
        style.configure("Accent.TButton", background=accent, foreground=accent_fg,
                        bordercolor=accent, lightcolor=accent, darkcolor=accent,
                        font=(semi, 10))
        style.map(
            "Accent.TButton",
            background=[("disabled", raised), ("active", accent_hover)],
            lightcolor=[("disabled", raised), ("active", accent_hover)],
            darkcolor=[("disabled", raised), ("active", accent_hover)],
            bordercolor=[("disabled", border)],
            foreground=[("disabled", pill._mix(muted, raised, 0.35))],
        )
        _apply_round(style, "SumitAccentBtn.background", "Accent.TButton", [
            ("disabled", raised, None),
            ("pressed", pill._mix(accent_hover, "#000000", 0.15), None),
            ("active", accent_hover, None),
            ("focus", accent, fg),
            (None, accent, None),
        ], radius=8, children=_BUTTON_CHILDREN, outer=clear)
        style.map("Accent.TButton", background=[], lightcolor=[], darkcolor=[],
                  bordercolor=[])
        for name, under in (("Accent.TButton", card), ("Canvas.Accent.TButton", canvas)):
            style.configure(name, background=under, lightcolor=under, darkcolor=under,
                            bordercolor=under)
        # Section titles ("Dictation style", "Feedback"...) in color.
        style.configure("TLabelframe", background=card, bordercolor=border)
        style.configure("TLabelframe.Label", background=card, foreground=title,
                        font=(semi, 10))
        # Radiobutton/checkbutton row background was never mapped for the
        # "active" (hover) state, so clam's built-in light default painted
        # every row white on hover regardless of theme.
        style.configure("TCheckbutton", background=card, foreground=fg)
        style.configure("TRadiobutton", background=card, foreground=fg, padding=(0, 1))
        style.map(
            "TCheckbutton",
            background=[("active", card)],
            foreground=[("disabled", border)],
        )
        _apply_checkbox_glyphs(style, field, border, accent, accent_fg)
        _apply_switch_glyphs(style, muted, accent, accent_fg)
        style.map(
            "TRadiobutton",
            background=[("active", card)],
            foreground=[("disabled", border)],
        )
        # Our own radio glyph (see _draw_radio_glyphs). In dark mode the
        # accent is dark, so the selected disc uses the heading color with
        # the page color as its dot, which stays clear on both themes.
        dark = self._effective_theme() == "dark"
        _apply_radio_glyphs(
            style, ring=pill._mix(border, fg, 0.7), ring_hover=fg, fill=field,
            accent=title if dark else accent, accent_fg=canvas if dark else accent_fg,
            faint=border)
        # Tables, entries and dropdowns: a soft fill and no outline, except
        # for the keyboard.
        def outline(color):
            return [("focus", color)]

        style.configure("Treeview", background=field, foreground=fg,
                        fieldbackground=field, rowheight=27, bordercolor=field,
                        lightcolor=field, darkcolor=field)
        # The header row on its own tinted band, in the text color: on the
        # rows' background it read as one more row (user, 2026-12-28).
        head = pill._mix(field, accent, 0.30 if dark else 0.20)
        head_on = pill._mix(field, accent, 0.40 if dark else 0.28)
        if dark and self._winter:  # coral over teal turns brown
            head, head_on = (pill._mix(field, "#000000", m) for m in (0.45, 0.35))
        style.configure("Treeview.Heading", background=head, foreground=fg,
                        lightcolor=head, darkcolor=head, bordercolor=head,
                        relief="flat", padding=(2, 5), font=(semi, 10))
        style.map("Treeview.Heading", background=[("active", head_on)],
                  lightcolor=[("active", head_on)],
                  darkcolor=[("active", head_on)])
        style.configure("TCombobox", lightcolor=field, darkcolor=field, bordercolor=field,
                        padding=(8, 4), arrowcolor=fg)
        style.configure("TEntry", lightcolor=field, darkcolor=field, bordercolor=field,
                        padding=(8, 4), insertcolor=fg)
        style.map(
            "Treeview",
            background=[("selected", accent)],
            foreground=[("selected", accent_fg)],
            bordercolor=outline(ring), lightcolor=outline(ring),
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", field), ("disabled", raised)],
            foreground=[("disabled", pill._mix(muted, raised, 0.35)), ("readonly", fg)],
            background=[("active", field), ("readonly", field)],
            arrowcolor=[("disabled", border)],
            bordercolor=outline(ring), lightcolor=outline(ring),
        )
        # The dropdown list popup is a plain Tk Listbox, not a ttk widget --
        # styled via the option database, not style.configure. Left
        # unmapped it stays white-on-black in dark mode.
        self.root.option_add("*TCombobox*Listbox.background", field)
        self.root.option_add("*TCombobox*Listbox.foreground", fg)
        self.root.option_add("*TCombobox*Listbox.selectBackground", accent)
        self.root.option_add("*TCombobox*Listbox.selectForeground", accent_fg)
        style.map(
            "TEntry",
            fieldbackground=[("disabled", raised), ("readonly", field)],
            foreground=[("disabled", border)],
            bordercolor=outline(ring), lightcolor=outline(ring),
        )
        style.configure("TProgressbar", background=accent, troughcolor=field,
                        bordercolor=border, lightcolor=accent, darkcolor=accent)
        self._apply_speech_styles(style, surfaces, fonts, accent, accent_fg, accent_hover)
        self._apply_page_styles(style, surfaces, fonts, accent, accent_fg)
        self._accent, self._accent_fg = accent, accent_fg
        self._card, self._ring = card, ring
        # Text in the accent color was unreadable on dark backgrounds;
        # links and code samples use the heading color (checked by D38).
        self._link = title
        self._bg, self._fg, self._field = bg, fg, field
        self._border = border
        # Secondary text that must stay readable on this theme's background
        # (plain "grey" is faint on dark and nearly invisible on light).
        self._muted = m["muted"]
        # Hint text everywhere in Settings uses this style (was a fixed
        # "grey"), so it is readable on both themes and follows a live
        # Light/Dark switch.
        style.configure("Muted.TLabel", foreground=self._muted)
        # feedback_text is a raw tk.Text (not ttk), so it needs its colors
        # reapplied by hand on every theme switch, not just at creation.
        # A slim scrollbar in the page's colors: just the thumb, no arrows.
        style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {
            "sticky": "ns", "children": [
                ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        thumb = pill._mix(canvas, fg, 0.22)
        style.configure("Vertical.TScrollbar", background=thumb, troughcolor=canvas,
                        bordercolor=canvas, lightcolor=thumb, darkcolor=thumb,
                        arrowsize=9, gripcount=0)
        style.map("Vertical.TScrollbar", background=[("active", muted)],
                  lightcolor=[("active", muted)], darkcolor=[("active", muted)])
        if hasattr(self, "_scroll_canvas"):
            self._scroll_canvas.configure(bg=bg)
        self._backdrop_look = (dark, canvas, sidebar)
        if self._backdrop is not None:
            self._backdrop.recolor(*self._backdrop_look)
        if hasattr(self, "feedback_text"):
            self.feedback_text.configure(
                bg=field, fg=fg, insertbackground=fg,
                selectbackground=accent, selectforeground=accent_fg,
                highlightbackground=field, highlightcolor=ring,
            )
        if hasattr(self, "_anim_imgs"):
            line = palette.get()["line"]
            for name, img in self._anim_imgs.items():
                img.paste(_anim_glyph(name, line))
                self._anim_on[name].paste(_anim_glyph(name, accent_fg))

    def _apply_speech_styles(self, style, c, fonts, accent, accent_fg, accent_hover):
        """The Speech page (design: docs/mockups/speech_winter_window.html):
        soft fills and no outlines, except for keyboard focus."""
        text, semi = fonts["text"], fonts["semi"]
        page, card, pick, fg, muted = c["page"], c["card"], c["pick"], c["fg"], c["muted"]
        net, netb, netk, nett = c["net"], c["netb"], c["netk"], c["nett"]
        clear = (0, 0, 0, 0)

        def frame(name, element, states, radius=10, under=page):
            _apply_round(style, element, name, states, radius=radius, children=[],
                         outer=clear, edge_width=2)
            style.configure(name, background=under)

        def label(name, background, foreground, font=(text, 10)):
            style.configure(name, background=background, foreground=foreground, font=font)

        label("SpeechHead.TLabel", page, fg, (semi, 11))
        label("Note.TLabel", page, c["page_muted"], (text, 9))
        label("Online.TLabel", page, netb, (semi, 10))
        label("Need.TLabel", page, c["ring"], (semi, 10))
        label("DialogHead.TLabel", page, fg, (semi, 12))

        # The pickable cards, and everything on them, three times: plain,
        # chosen ("Sel." in front) and waiting while Groq is on ("Off.").
        frame("Pick.TFrame", "SumitPick.background", [
            ("selected focus", pick, c["ring"]), ("focus", card, c["ring"]),
            ("selected", pick, None), (None, card, None)])
        plain = fg
        for prefix, under, quiet, fg in (("", card, muted, plain), ("Sel.", pick, plain, plain),
                                         ("Off.", card, muted, muted)):
            style.configure(prefix + "PickIn.TFrame", background=under)
            style.configure(prefix + "PickLine.TFrame",
                            background=pill._mix(under, fg, 0.22 if not prefix else 0.35))
            label(prefix + "PickTitle.TLabel", under, fg, (semi, 13))
            label(prefix + "PickHead.TLabel", under, fg, (semi, 11))
            label(prefix + "PickMuted.TLabel", under, quiet)
            label(prefix + "PickSample.TLabel", under, fg, (text, 13))
            label(prefix + "PickText.TLabel", under, fg)
            label(prefix + "PickCap.TLabel", under, quiet, (text, 9))
            label(prefix + "PickValue.TLabel", under, fg, (semi, 11))
            style.configure(prefix + "Pick.TRadiobutton", background=under, padding=0)
            style.map(prefix + "Pick.TRadiobutton", background=[("active", under)])
        fg = plain

        for name, element, fill, ink in (
                ("Tag.TLabel", "SumitTag.background", accent, accent_fg),
                ("Backup.TLabel", "SumitBackup.background", c["quiet"], fg),
                ("NetWarn.TLabel", "SumitNetWarn.background", "#ffc857", "#2b1d00"),
                ("NetTag.TLabel", "SumitNetTag.background", netb, netk),
                ("SlimTag.TLabel", "SumitSlimTag.background", c["gramb"], c["gramk"])):
            _apply_round(style, element, name, [(None, fill, None)], radius=6, children=[
                ("Label.padding", {"sticky": "nswe", "children": [
                    ("Label.label", {"sticky": "nswe"})]})], outer=clear, size=18)
            style.configure(name, background=(net if name.startswith("Net") else
                                              c["gram"] if name.startswith("Slim") else
                                              card if name == "Backup.TLabel" else pick),
                            foreground=ink, font=(semi, 9), padding=(8, 1))

        def button(name, element, fill, hover, ink, under, ring, height=30):
            _apply_round(style, element, name, [
                ("pressed", pill._mix(hover, fg, 0.10), None), ("active", hover, None),
                ("focus", fill, ring), (None, fill, None),
            ], radius=8, children=_BUTTON_CHILDREN, outer=clear, edge_width=2,
                size=height)
            style.configure(name, background=under, lightcolor=under, darkcolor=under,
                            bordercolor=under, foreground=ink, padding=(12, 4))
            style.map(name, background=[], lightcolor=[], darkcolor=[], bordercolor=[],
                      foreground=[("disabled", pill._mix(ink, fill, 0.45))])

        soft, soft_hover = c["soft"], pill._mix(c["soft"], fg, 0.08)
        button("Soft.TButton", "SumitSoft.background", soft, soft_hover, fg, card, c["ring"])
        button("Get.TButton", "SumitGet.background", accent, accent_hover, accent_fg, card, fg)
        button("Go.Net.TButton", "SumitNetGo.background", netb, pill._mix(netb, nett, 0.25),
               netk, net, nett, height=36)
        button("Soft.Net.TButton", "SumitNetSoft.background", pill._mix(net, netb, 0.18),
               pill._mix(net, netb, 0.30), nett, net, netb, height=36)
        button("Link.Net.TButton", "SumitNetLink.background", net, pill._mix(net, netb, 0.18),
               netb, net, netb, height=20)
        style.configure("Link.Net.TButton", padding=(6, 0))

        frame("Net.TFrame", "SumitNet.background", [
            ("selected focus", net, nett), ("focus", net, nett),
            ("selected", net, netb), (None, net, None)])
        style.configure("NetIn.TFrame", background=net)
        style.configure("Net.TRadiobutton", background=net, padding=0)
        style.map("Net.TRadiobutton", background=[("active", net)])
        label("Net.TLabel", net, nett)
        # The key field: clam draws its own blue focus ring otherwise.
        style.configure("Net.TEntry", bordercolor=netb, lightcolor=page, darkcolor=page)
        style.map("Net.TEntry", bordercolor=[("focus", netb)], lightcolor=[("focus", netb)],
                  darkcolor=[("focus", netb)])
        label("NetTitle.TLabel", net, nett, (semi, 12))

        # The grammar strip, in its own colour: for Local and Online alike.
        gram, gramb, gramt = c["gram"], c["gramb"], c["gramt"]
        frame("Slim.TFrame", "SumitSlimBox.background", [(None, gram, None)])
        style.configure("SlimIn.TFrame", background=gram)
        label("SlimTitle.TLabel", gram, gramt, (semi, 12))
        label("SlimMuted.TLabel", gram, gramt)
        button("Slim.TButton", "SumitSlim.background", pill._mix(gram, gramb, 0.18),
               pill._mix(gram, gramb, 0.30), gramt, gram, gramb, height=36)
        style.configure("Slim.Switch.TCheckbutton", background=gram)
        style.map("Slim.Switch.TCheckbutton", background=[("active", gram)])

        # English / Hindi.
        frame("Seg.TFrame", "SumitSegBox.background", [(None, card, None)])
        _apply_round(style, "SumitSeg.background", "Seg.TRadiobutton", [
            ("selected focus", accent, fg), ("selected", accent, None),
            ("focus", card, c["ring"]), ("active", c["quiet"], None), (None, card, None),
        ], radius=8, children=[("Radiobutton.padding", {"sticky": "nswe", "children": [
            ("Radiobutton.label", {"sticky": "nswe"})]})], outer=clear, edge_width=2)
        style.configure("Seg.TRadiobutton", background=card, foreground=fg, font=(semi, 10),
                        padding=(18, 4))
        style.map("Seg.TRadiobutton", background=[],
                  foreground=[("selected", accent_fg)])

        for kind, color in (("pc", fg), ("lock", fg), ("cloud", netb)):
            picture = _icon(kind, color)
            if kind in self._icons:
                self._icons[kind].paste(picture)
            else:
                self._icons[kind] = ImageTk.PhotoImage(picture, master=self.root)

    def _apply_page_styles(self, style, c, fonts, accent, accent_fg):
        """What the other pages add to the Speech page's styles."""
        semi = fonts["semi"]
        fg, card, soft, ring = c["fg"], c["card"], c["soft"], c["ring"]
        clear = (0, 0, 0, 0)
        radio = [("Radiobutton.padding", {"sticky": "nswe", "children": [
            ("Radiobutton.label", {"sticky": "nswe"})]})]

        # A segmented switch and colour-scheme chips, both on a card.
        _apply_round(style, "SumitCardSegBox.background", "CardSeg.TFrame",
                     [(None, soft, None)], radius=10, children=[], outer=clear, edge_width=2)
        style.configure("CardSeg.TFrame", background=card)
        _apply_round(style, "SumitCardSeg.background", "CardSeg.TRadiobutton", [
            ("selected focus", accent, fg), ("selected", accent, None),
            ("focus", soft, ring), ("active", c["quiet"], None), (None, soft, None),
        ], radius=8, children=radio, outer=clear, edge_width=2)
        style.configure("CardSeg.TRadiobutton", background=soft, foreground=fg,
                        font=(semi, 10), padding=(14, 3))
        style.map("CardSeg.TRadiobutton", background=[],
                  foreground=[("selected", accent_fg)])
        _apply_round(style, "SumitChip.background", "Chip.TRadiobutton", [
            ("selected focus", c["pick"], fg), ("selected", c["pick"], ring),
            ("focus", soft, ring), ("active", c["quiet"], None), (None, soft, None),
        ], radius=8, children=radio, outer=clear, edge_width=2)
        style.configure("Chip.TRadiobutton", background=card, foreground=fg,
                        padding=(10, 3))
        style.map("Chip.TRadiobutton", background=[])

        # "Uses internet", as on the Groq strip, on a card and on the page.
        for name, under in (("CardNetTag.TLabel", card), ("PageNetTag.TLabel", c["page"])):
            style.layout(name, style.layout("NetTag.TLabel"))
            style.configure(name, background=under, foreground=c["netk"], font=(semi, 9),
                            padding=(8, 1))
        # Active / Inactive beside the Speech page's section titles.
        for name, source, ink in (("PageTag.TLabel", "Tag.TLabel", accent_fg),
                                  ("PageOff.TLabel", "Backup.TLabel", fg)):
            style.layout(name, style.layout(source))
            style.configure(name, background=c["page"], foreground=ink, font=(semi, 9),
                            padding=(8, 1))
        # The hotkey, large; and in its place while keys are awaited.
        style.configure("Key.TLabel", background=card, foreground=fg,
                        font=(fonts["display"], 18))
        style.layout("KeyWait.TLabel", style.layout("Tag.TLabel"))
        style.configure("KeyWait.TLabel", background=card, foreground=accent_fg,
                        font=(semi, 13), padding=(12, 5))
        style.configure("CardIcon.TLabel", background=card)

    # ---------------- pages ----------------

    def _page_general(self, f):
        self._tab_general(f)
        self._tab_history(f)
        self._build_feedback_strip(f)

    def _tab_general(self, f):
        self.var_autostart = tk.BooleanVar(value=config.START_WITH_WINDOWS)
        self.var_theme = tk.StringVar(value=config.THEME)
        start = self._section(f, None, first=True)
        row = self._setting_row(start, "Start with Windows")
        ttk.Checkbutton(row, variable=self.var_autostart,
                        style="Switch.TCheckbutton").grid(row=0, column=1, sticky="e")

        look = self._section(f, None)
        look.columnconfigure(1, weight=1)

        def add_row(row, title):
            gap = (0 if row == 0 else 12, 0)
            ttk.Label(look, text=title).grid(row=row, column=0, sticky="w",
                                             pady=gap, padx=(0, 24))
            cell = ttk.Frame(look)
            cell.grid(row=row, column=1, sticky="w", pady=gap)
            return cell

        seg, _ = self._segmented(
            add_row(0, "Theme"), self.var_theme,
            [("Light", "light", None), ("Dark", "dark", None),
             ("Same as Windows", "system", None)], self._theme_changed)
        seg.pack()
        # Color schemes (2026-10-26: the user chose to let people pick),
        # each shown with a swatch of its accent and pill colors.
        self.var_scheme = tk.StringVar(value=config.COLOR_SCHEME)
        self._swatches = {name: ImageTk.PhotoImage(_swatch(pal))
                          for name, pal in palette.PALETTES.items()}
        chips = add_row(1, "Color scheme")
        for name, pal in palette.PALETTES.items():
            chip = ttk.Radiobutton(
                chips, text=pal["label"], value=name, variable=self.var_scheme,
                image=self._swatches[name], compound="left", style="Chip.TRadiobutton",
                command=self._theme_changed)
            chip.pack(side="left", padx=(0, 8))
            chip.bind("<Return>", lambda e, b=chip: b.invoke())
        # Why "Blue" is teal and coral in winter (winter.py).
        self._winter_note = ttk.Label(chips, style="Muted.TLabel",
                                      text="Winter colors until the end of February")
        self._show_winter_note()
        # Listening animation (2026-11-23, user request): each choice with a
        # small drawing of it in the scheme's line color; picking one plays
        # it at the bottom of the screen for a few seconds.
        self.var_listen = tk.StringVar(
            value=config.LISTEN_STYLE if config.LISTEN_STYLE in pill.STYLES else "line")
        styles = ("line", "bars", "pulse")
        self._anim_imgs = {s: ImageTk.PhotoImage(_anim_glyph(s, palette.get()["line"]))
                           for s in styles}
        self._anim_on = {s: ImageTk.PhotoImage(_anim_glyph(s, self._accent_fg))
                         for s in styles}
        seg, _ = self._segmented(
            add_row(2, "Listening animation"), self.var_listen,
            [(label, s, (self._anim_imgs[s], "selected", self._anim_on[s]))
             for s, label in (("line", "Line"), ("bars", "Bars"), ("pulse", "Pulse"))],
            self._listen_style_changed)
        seg.pack()

    def _show_winter_note(self):
        if self._winter and self.var_scheme.get() == palette.DEFAULT:
            self._winter_note.pack(side="left", padx=(8, 0))
        else:
            self._winter_note.pack_forget()

    def _listen_style_changed(self):
        """Applies at once (like the color scheme) and plays a preview;
        saved with Save and apply."""
        config.LISTEN_STYLE = self.var_listen.get()
        pill.preview()

    def _theme_changed(self):
        config.THEME = self.var_theme.get()
        config.COLOR_SCHEME = self.var_scheme.get()
        self._show_winter_note()
        # A cross-fade (2026-11-23, user: the switch "looks very jagged"):
        # a picture of the window as it was covers it while every control
        # restyles underneath, then fades out. Without a picture (it
        # couldn't be taken), the switch is applied as before.
        cover = self._cover_with_snapshot()
        self._apply_theme()
        if cover is not None:
            self.root.update_idletasks()
            self._fade_out(cover)

    def _cover_with_snapshot(self):
        """A borderless window over the Settings window's inside, showing
        what it looks like now; None if that couldn't be done."""
        try:
            self.root.update_idletasks()
            x, y = self.root.winfo_rootx(), self.root.winfo_rooty()
            w, h = self.root.winfo_width(), self.root.winfo_height()
            shot = _window_picture(int(self.root.wm_frame(), 16), x, y, w, h)
            if shot is None:
                return None
            cover = tk.Toplevel(self.root)
            cover.overrideredirect(True)
            cover.geometry(f"{w}x{h}+{x}+{y}")
            cover.attributes("-alpha", 1.0)
            cover._photo = ImageTk.PhotoImage(shot)  # kept while it shows
            tk.Label(cover, image=cover._photo, bd=0, highlightthickness=0).pack()
            cover.update()
            return cover
        except Exception:
            log.debug("theme cross-fade: no snapshot", exc_info=True)
            return None

    def _fade_out(self, cover, step=0):
        steps = 12  # ~200 ms at 16 ms a step
        try:
            if step >= steps or not cover.winfo_exists():
                cover.destroy()
                return
            t = (step + 1) / steps
            cover.attributes("-alpha", (1 - t) ** 2)  # fast at first, gentle at the end
            self.root.after(16, lambda: self._fade_out(cover, step + 1))
        except tk.TclError:
            pass

    def _tab_dictionary(self, f):
        words = self._section(f, None, first=True)
        self.dict_tree = ttk.Treeview(
            words, columns=("spoken", "typed"), show="headings", height=6
        )
        self.dict_tree.heading("spoken", text="You say", anchor="w")
        self.dict_tree.heading("typed", text="Talkative types", anchor="w")
        self.dict_tree.column("spoken", width=180)
        self.dict_tree.column("typed", width=360)
        self.dict_tree.pack(fill="both", expand=True)
        for spoken, typed in config.DICTIONARY.items():
            self.dict_tree.insert("", "end", values=(spoken, typed))

        row = ttk.Frame(words)
        row.pack(fill="x", pady=(8, 0))
        row.columnconfigure(0, weight=1)
        row.columnconfigure(1, weight=2)
        ttk.Label(row, text="You say", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(row, text="Talkative types", style="Muted.TLabel").grid(
            row=0, column=1, sticky="w")
        self.dict_spoken = ttk.Entry(row, width=18)
        self.dict_spoken.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        self.dict_typed = ttk.Entry(row, width=32)
        self.dict_typed.grid(row=1, column=1, sticky="ew", padx=(0, 8))
        ttk.Button(row, text="Add", style="Soft.TButton",
                   command=self._dict_add).grid(row=1, column=2, padx=(0, 8))
        ttk.Button(row, text="Remove selected", style="Soft.TButton",
                   command=self._dict_remove).grid(row=1, column=3)

        # Pairs fix_learning.py noticed the user correcting. Add puts one in
        # the table above (saved with Save, like a typed entry).
        box = self._section(f, None)
        self.fix_empty = ttk.Label(
            box, style="Muted.TLabel", wraplength=640,
            text="No suggestions. Names and terms you correct after dictation "
                 "appear here.",
        )
        self.fix_head = ttk.Label(box, text="Suggestions from your corrections",
                                  style="Section.TLabel")
        self.fix_tree = ttk.Treeview(
            box, columns=("heard", "typed", "times"), show="headings", height=2
        )
        self.fix_tree.heading("heard", text="Typed as", anchor="w")
        self.fix_tree.heading("typed", text="Corrected to", anchor="w")
        self.fix_tree.heading("times", text="Times")
        self.fix_tree.column("heard", width=190)
        self.fix_tree.column("typed", width=270)
        self.fix_tree.column("times", width=60, anchor="center")
        self.fix_buttons = ttk.Frame(box)
        ttk.Button(self.fix_buttons, text="Add to Auto Text", style="Soft.TButton",
                   command=self._fix_add).pack(side="left")
        ttk.Button(self.fix_buttons, text="Dismiss", style="Soft.TButton",
                   command=self._fix_dismiss).pack(side="left", padx=8)
        self._fix_render()

    def _dict_add(self):
        spoken = self.dict_spoken.get().strip()
        typed = self.dict_typed.get().strip()
        if not spoken or not typed:
            return
        self.dict_tree.insert("", "end", values=(spoken, typed))
        self.dict_spoken.delete(0, "end")
        self.dict_typed.delete(0, "end")

    def _dict_remove(self):
        for item in self.dict_tree.selection():
            self.dict_tree.delete(item)

    def _fix_render(self):
        self.fix_tree.delete(*self.fix_tree.get_children())
        items = fix_learning.pending()
        for s in items:
            self.fix_tree.insert("", "end", values=(s["heard"], s["typed"], s.get("count", 1)))
        if items:
            self.fix_empty.pack_forget()
            self.fix_head.pack(anchor="w", pady=(0, 4))
            self.fix_tree.pack(fill="x")
            self.fix_buttons.pack(anchor="w", pady=(6, 0))
        else:
            self.fix_head.pack_forget()
            self.fix_tree.pack_forget()
            self.fix_buttons.pack_forget()
            self.fix_empty.pack(anchor="w")

    def _fix_selected(self):
        return [self.fix_tree.item(i, "values")[:2] for i in self.fix_tree.selection()]

    def _fix_add(self):
        picked = self._fix_selected()
        if not picked:
            return
        for heard, typed in picked:
            self.dict_tree.insert("", "end", values=(heard, typed))
        # Saved now, not with the window's Save: the suggestion is gone
        # from its list, so closing without saving would lose it.
        config.DICTIONARY = dict(config.DICTIONARY, **dict(picked))
        settings.save({"dictionary": config.DICTIONARY})
        for heard, typed in picked:
            fix_learning.remove(heard, typed)
        self._fix_render()

    def _fix_dismiss(self):
        for heard, typed in self._fix_selected():
            fix_learning.remove(heard, typed, dismiss=True)
        self._fix_render()

    def _tab_history(self, f):
        # Was the "Dictation" page until 2026-11-23: its Dictation style
        # choice (Cleaned up / As spoken) was removed from Settings at the
        # user's request; a saved cleanup_mode still applies.
        box = self._section(f, None)
        box.columnconfigure(0, weight=1)
        text = ttk.Frame(box)
        text.grid(row=0, column=0, sticky="w")
        self.var_history = tk.BooleanVar(value=config.ENABLE_HISTORY)
        ttk.Label(text, text="Dictation history",
                  style="Section.TLabel").pack(anchor="w")
        line = ttk.Frame(text)
        line.pack(anchor="w")
        ttk.Label(line, text="Stored only on this PC.",
                  style="Muted.TLabel").pack(side="left")
        self.history_status = ttk.Label(line, text="", style="Muted.TLabel")
        self.history_status.pack(side="left", padx=(8, 0))
        buttons = ttk.Frame(box)
        buttons.grid(row=0, column=1, sticky="e")
        ttk.Button(buttons, text="View history…", style="Soft.TButton",
                   command=self._open_history_viewer).pack(side="left")
        self.history_delete_btn = ttk.Button(
            buttons, text="Delete history", style="Soft.TButton",
            command=self._history_delete)
        self.history_delete_btn.pack(side="left", padx=(8, 0))
        ttk.Checkbutton(buttons, variable=self.var_history,
                        style="Switch.TCheckbutton").pack(side="left", padx=(16, 0))
        self._history_refresh()

    def _history_refresh(self):
        """Delete is only offered when something is saved; the line below
        the buttons says how much (history keeps the last
        history.MAX_ENTRIES dictations)."""
        n = len(history.load())
        self.history_delete_btn.state(["!disabled"] if n else ["disabled"])
        self.history_status.config(
            text=(f"{n} saved dictation{'s' if n != 1 else ''}." if n
                  else "No saved dictations."))

    def _history_delete(self):
        n = len(history.load())
        if not n or not messagebox.askyesno(
            "Delete history",
            f"Delete all {n} saved dictation{'s' if n != 1 else ''} from this "
            "PC? This cannot be undone.",
            parent=self.root,
        ):
            return
        if not history.clear():
            messagebox.showerror(
                "Delete history", "History could not be deleted. The file may be open "
                "in another program. Try again.", parent=self.root)
        self._history_refresh()

    def _open_history_viewer(self):
        win = tk.Toplevel(self.root)
        win.configure(bg=self._card)
        win.title("Dictation history")
        app_icon.set_window_icon(win)
        win.geometry("480x360")
        win.transient(self.root)

        ttk.Label(
            win, padding=(12, 10, 12, 4),
            text="Dictations, most recent first.",
        ).pack(anchor="w")

        tree = ttk.Treeview(
            win, columns=("when", "text"), show="headings", height=10,
        )
        tree.heading("when", text="When")
        tree.heading("text", text="Text")
        tree.column("when", width=130)
        tree.column("text", width=320)
        tree.pack(fill="both", expand=True, padx=12, pady=4)

        def refresh():
            tree.delete(*tree.get_children())
            entries = list(reversed(history.load()))
            if not entries:
                tree.insert("", "end", values=("", "No saved dictations."))
                return
            for entry in entries:
                tree.insert("", "end", values=(entry.get("time", ""), entry.get("text", "")))

        refresh()

        def clear():
            if messagebox.askyesno(
                "Clear history", "Delete all saved dictation history? "
                "This cannot be undone."
            ):
                history.clear()
                refresh()
                self._history_refresh()

        bar = ttk.Frame(win, padding=(12, 4, 12, 10))
        bar.pack(fill="x")
        ttk.Button(bar, text="Clear history", command=clear).pack(side="left")
        ttk.Button(bar, text="Close", command=win.destroy).pack(side="right")

    def _tab_hotkeys(self, f):
        strip = self._section(f, None, first=True)
        strip.columnconfigure(0, weight=1)
        text = ttk.Frame(strip)
        text.grid(row=0, column=0, sticky="w")
        ttk.Label(text, text="Hotkey", style="Section.TLabel").pack(anchor="w")
        self.hotkey_hint = ttk.Label(text, style="Muted.TLabel")
        self.hotkey_hint.pack(anchor="w")
        self.hotkey_label = ttk.Label(strip)
        self.hotkey_label.grid(row=0, column=1, sticky="e", padx=16, ipady=2)
        self.hotkey_btn = ttk.Button(strip, style="Soft.TButton",
                                     command=self._capture_hotkey)
        self.hotkey_btn.grid(row=0, column=2, sticky="e")
        self._show_hotkey(_hotkey_display(config.HOTKEY))

        # Toggle is for long dictations where
        # holding a key the whole time gets tiring.
        self.var_hotkey_mode = tk.StringVar(
            value="toggle" if config.HOTKEY_MODE == "toggle" else "hold"
        )
        ttk.Frame(f, style="Canvas.TFrame", height=12).pack()
        self._mode_cards = self._choice_cards(f, self.var_hotkey_mode, [
            ("hold", "Hold to talk", "Hold the key while speaking. Release to stop."),
            ("toggle", "Tap to talk",
             "Tap to start. Tap again to stop. Holding also works."),
        ], wrap=270)
        ttk.Label(
            f, wraplength=620, style="Note.TLabel", justify="left",
            text="Maximum recording time: "
                 f"{config.TOGGLE_MAX_SECONDS // 60} minutes. Press Esc "
                 "to cancel a dictation.",
        ).pack(anchor="w", pady=(8, 0))

    def _show_hotkey(self, text, waiting=False):
        """The hotkey strip: the key, or (waiting) what is being pressed."""
        self.hotkey_label.config(text=text, style="KeyWait.TLabel" if waiting else "Key.TLabel")
        self.hotkey_btn.config(text="Listening…" if waiting else "Change")
        self.hotkey_hint.config(
            text="Hold the new key or keys, then release." if waiting
            else "Click Change, then hold the new key or keys.")

    def _capture_hotkey(self):
        if self._capturing:
            return
        self._capturing = True
        self._show_hotkey("Hold 1 or 2 keys…", waiting=True)

        pressed = []   # currently-held key names during this capture, max 2
        chosen = []    # the largest simultaneous combination seen so far

        def refresh():
            shown = " + ".join(_friendly_key_name(n) for n in pressed)
            text = shown if shown else "Hold 1 or 2 keys…"
            self.root.after(0, lambda: self._show_hotkey(text, waiting=True))

        def on_press(key):
            name = getattr(key, "name", None) or getattr(key, "char", None)
            if not name or name in pressed or len(pressed) >= 2:
                return
            pressed.append(name)
            if len(pressed) > len(chosen):
                chosen[:] = pressed
            refresh()

        def on_release(key):
            name = getattr(key, "name", None) or getattr(key, "char", None)
            if name in pressed:
                pressed.remove(name)
            if pressed or not chosen:
                return
            self.pending_hotkey = list(chosen)
            self._capturing = False
            picked = " + ".join(_friendly_key_name(n) for n in chosen)
            self.root.after(0, lambda: self._show_hotkey(picked))
            return False  # stop this capture listener

        keyboard.Listener(on_press=on_press, on_release=on_release).start()

    def _tab_audio_output(self, f):
        self._tab_audio(f)
        self._tab_output(f)
        self._refresh_devices()

    def _tab_audio(self, f):
        cols = ttk.Frame(f, style="Canvas.TFrame")
        cols.pack(fill="x")
        cols.columnconfigure(0, weight=1, uniform="audio")
        cols.columnconfigure(1, weight=1, uniform="audio")
        left = ttk.Frame(cols, style="Canvas.TFrame")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        right = ttk.Frame(cols, style="Canvas.TFrame")
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        self._wide_columns.append((right, 12))

        mic = self._section(left, None, first=True, grow=True)
        head = ttk.Frame(mic)
        head.pack(fill="x", pady=(0, 4))
        ttk.Label(head, text="Microphone", style="Section.TLabel").pack(side="left")
        ttk.Button(head, text="Test microphone", style="Soft.TButton",
                   command=try_it_now.open_check).pack(side="right")
        # One entry per microphone (audio_devices.inputs, as in the tray
        # menu), not one per Windows audio system.
        self._audio_values = [None]
        names = ["System default"]
        for index, name in audio_devices.inputs():
            self._audio_values.append(index)
            names.append(name)
        if config.INPUT_DEVICE not in self._audio_values:
            # Saved from an older list (another audio system): keep it.
            self._audio_values.append(config.INPUT_DEVICE)
            names.append(mic_warmup.device_key(config.INPUT_DEVICE) or str(config.INPUT_DEVICE))

        self.audio_combo = ttk.Combobox(mic, values=names, state="readonly", width=24)
        self.audio_combo.current(self._audio_values.index(config.INPUT_DEVICE))
        self.audio_combo.pack(fill="x", pady=(0, 4))
        self.mic_in_use = ttk.Label(mic, wraplength=350, justify="left", text="")
        self.mic_in_use.pack(anchor="w")
        self._input_seen = config.INPUT_DEVICE
        ttk.Label(
            mic, wraplength=350, style="Muted.TLabel", justify="left",
            text="Select another microphone if no speech is detected. "
                 "Applies from the next dictation.",
        ).pack(anchor="w", pady=(2, 0))

        out = self._section(right, None, first=True, grow=True)
        head = ttk.Frame(out)
        head.pack(fill="x", pady=(0, 4))
        ttk.Label(head, text="Headphones", style="Section.TLabel").pack(side="left")
        ttk.Frame(head, width=1, height=30).pack(side="right")  # level with Microphone
        self._output_devices = audio_devices.outputs()
        self.output_combo = ttk.Combobox(
            out, values=[n for _, n, _ in self._output_devices] or ["No playback devices found"],
            state="readonly", width=24)
        current = next((i for i, d in enumerate(self._output_devices) if d[2]), 0)
        self.output_combo.current(current)
        self._output_start = current
        self.output_combo.pack(fill="x", pady=(0, 4))
        self.output_in_use = ttk.Label(out, wraplength=350, justify="left", text="")
        self.output_in_use.pack(anchor="w")
        ttk.Label(
            out, wraplength=350, style="Muted.TLabel", justify="left",
            text="Changes the Windows playback device for all apps.",
        ).pack(anchor="w", pady=(2, 0))

    def _mic_status(self):
        """'In use now: <mic> -- starts instantly' (what the recorder uses:
        the saved choice, or the Windows default)."""
        device = config.INPUT_DEVICE
        name = mic_warmup.device_key(device)
        if name is None:
            return "In use: no microphone found"
        long_names = [n for _, n in audio_devices.inputs()]
        name = next((n for n in long_names if n.startswith(name)), name)
        if device is None:
            name += " (Windows default)"
        slow = mic_warmup.slow_ms(device)
        measured = mic_warmup.measured_ms(device)
        if slow is not None:
            minutes = round(config.SLOW_MIC_KEEP_SECONDS / 60)
            speed = (f"start-up time {slow / 1000:.1f} s, kept ready for {minutes} "
                     "minutes after each dictation")
        elif measured is not None:
            speed = "no start-up delay"
        elif mic_warmup.is_bluetooth(device):
            speed = "Bluetooth, start-up time not measured"
        else:
            speed = "start-up time not measured yet"
        return f"In use: {name}, {speed}."

    def _refresh_devices(self):
        """Keep the "In use now" lines current while Settings is open
        (a mic plugged in, the Windows default changed, the check done)."""
        try:
            if not self.root.winfo_exists():
                return
            if getattr(self, "page", None) == "Audio & Output":
                if config.INPUT_DEVICE != self._input_seen:
                    # Changed in the Test microphone box (or the tray):
                    # follow it, so Save doesn't put the old one back.
                    self._input_seen = config.INPUT_DEVICE
                    if config.INPUT_DEVICE in self._audio_values:
                        self.audio_combo.current(self._audio_values.index(config.INPUT_DEVICE))
                self.mic_in_use.config(text=self._mic_status())
                default = next((n for _, n, d in audio_devices.outputs() if d), None)
                self.output_in_use.config(
                    text=f"In use: {default}." if default else "In use: none found.")
        except Exception:
            logging.getLogger(__name__).debug("device refresh failed", exc_info=True)
        self.root.after(2000, self._refresh_devices)

    def _tab_output(self, f):
        self.var_insert = tk.StringVar(value=config.INSERT_MODE)
        self.var_space = tk.BooleanVar(value=config.APPEND_SPACE)
        self.var_enter = tk.BooleanVar(value=config.PRESS_ENTER_AFTER)

        self._heading(f, "Text output", pady=(10, 6))
        self._insert_cards = self._choice_cards(f, self.var_insert, [
            ("type", "Type into the active application",
             "Text is inserted at the cursor."),
            ("clipboard", "Copy to clipboard only", "Paste with Ctrl+V."),
        ], wrap=270)

        box = self._section(f, None)
        cols = ttk.Frame(box)
        cols.pack(fill="x")
        for col, (text, var) in enumerate((
                ("Add a space after the inserted text", self.var_space),
                ("Press Enter after inserting the text", self.var_enter))):
            cols.columnconfigure(col, weight=1, uniform="after")
            cell = ttk.Frame(cols)
            cell.grid(row=0, column=col, sticky="ew", padx=(col * 20, 20 - col * 20))
            row = self._setting_row(cell, text)
            ttk.Checkbutton(row, variable=var,
                            style="Switch.TCheckbutton").grid(row=0, column=1, sticky="e")
        ttk.Label(
            box, wraplength=640, style="Muted.TLabel", justify="left",
            text="Undo: Ctrl+Z in the target application removes the whole "
                 "dictation.",
        ).pack(anchor="w", pady=(2, 0))

    def _tab_about(self, f):
        self._star_card(f)
        # Two columns under the star card (2026-11-23, user request, like
        # General): Version and Privacy left, the two sending choices right.
        cols = ttk.Frame(f, style="Canvas.TFrame")
        cols.pack(fill="x", pady=(12, 0))
        cols.columnconfigure(0, weight=1, uniform="about")
        cols.columnconfigure(1, weight=1, uniform="about")
        left = ttk.Frame(cols, style="Canvas.TFrame")
        left.grid(row=0, column=0, sticky="new", padx=(0, 6))
        right = ttk.Frame(cols, style="Canvas.TFrame")
        right.grid(row=0, column=1, sticky="new", padx=(6, 0))
        self._wide_columns.append((right, 12))
        ver = self._section(left, None, first=True)
        row = ttk.Frame(ver)
        row.pack(fill="x")
        row.columnconfigure(0, weight=1)
        text = ttk.Frame(row)
        text.grid(row=0, column=0, sticky="w")
        ttk.Label(text, text=f"{APP_NAME} {__version__}",
                  style="Section.TLabel").pack(anchor="w")
        self.check_updates_label = ttk.Label(
            text, style="Muted.TLabel", wraplength=210, justify="left",
            text=("Updated through the Microsoft Store."
                  if packaging.is_store_build() else ""),
        )
        self.check_updates_label.pack(anchor="w")
        self.check_updates_btn = ttk.Button(
            row, text="Check for updates", style="Soft.TButton", command=self._check_updates
        )
        self.check_updates_btn.grid(row=0, column=1, sticky="e")
        # Shown by the Speech page's poll while a model update can be undone.
        self.undo_btn = ttk.Button(ver, text="Undo last update", style="Soft.TButton",
                                   command=self._undo_update)

        box = self._section(left, None)
        head = ttk.Frame(box)
        head.pack(anchor="w", pady=(0, 2))
        ttk.Label(head, image=self._icons["lock"], style="CardIcon.TLabel").pack(
            side="left", padx=(0, 8))
        ttk.Label(head, text="Privacy", style="Section.TLabel").pack(side="left")
        # Short on purpose (2026-10-27, user request); the details --
        # history, feedback, diagnostics -- are in PRIVACY.md.
        ttk.Label(
            box, wraplength=_ABOUT_WRAP, justify="left",
            text="Speech is processed on this PC. Audio and text are sent out "
                 "only if online mode (Speech page) or diagnostic data is "
                 "turned on.",
        ).pack(anchor="w")
        link = ttk.Label(box, text="Privacy policy", cursor="hand2",
                         foreground=self._link, takefocus=True)
        link.pack(anchor="w", pady=(2, 0))
        open_policy = lambda e=None: webbrowser.open(config.PRIVACY_URL)  # noqa: E731
        for seq in ("<Button-1>", "<Return>", "<space>"):
            link.bind(seq, open_policy)

        self._heading(right, "Diagnostic data", online=True, pady=(0, 6))
        self.var_diagnostics = tk.BooleanVar(value=config.SEND_DIAGNOSTICS)
        self._diag_cards = self._choice_cards(right, self.var_diagnostics, [
            (True, "Send diagnostic data", None),
            (False, "Do not send diagnostic data", None),
        ], wrap=320, stacked=True)
        # The question is asked only when "Send" is picked.
        self._diag_cards[True][1].config(command=self._diagnostics_changed)
        ttk.Label(
            right, wraplength=_ABOUT_WRAP, style="Note.TLabel", justify="left",
            text="Includes the recording, the recognized text and the typed "
                 "text of each dictation. Visible only to the developer. "
                 "Deleted after 30 days. Diagnostic ID: "
                 + feedback.install_id()[:8],
        ).pack(anchor="w", pady=(6, 0))

        # Anonymous usage count (usage_ping.py): asked in the setup window,
        # off unless ticked; no identifier is sent.
        count = self._section(right, None)
        row = ttk.Frame(count)
        row.pack(fill="x")
        row.columnconfigure(0, weight=1)
        head = ttk.Frame(row)
        head.grid(row=0, column=0, sticky="w")
        ttk.Label(head, text="Send anonymous usage count",
                  style="Section.TLabel").pack(side="left")
        ttk.Label(head, text="Uses internet", style="CardNetTag.TLabel").pack(
            side="left", padx=(8, 0))
        self.var_usage = tk.BooleanVar(value=config.USAGE_COUNT)
        ttk.Checkbutton(row, variable=self.var_usage,
                        style="Switch.TCheckbutton").grid(row=0, column=1, sticky="e")
        ttk.Label(
            count, wraplength=_ABOUT_WRAP, style="Muted.TLabel", justify="left",
            text="Sent once a day: version, installation type and approximate "
                 "number of dictations. No ID and no dictated text.",
        ).pack(anchor="w", pady=(2, 0))

        # Credits for the bundled engines and downloaded models (CC BY 4.0
        # asks for attribution, the licence and the change made; added with
        # the Best voice model, 2026-11-29).
        box = self._section(f, None)
        head = ttk.Frame(box)
        head.pack(fill="x")
        ttk.Label(head, text="Credits", style="Section.TLabel").pack(side="left")
        link = ttk.Label(head, text="Licences", cursor="hand2",
                         foreground=self._link, takefocus=True)
        link.pack(side="right")
        open_credits = lambda e=None: webbrowser.open(config.CREDITS_URL)  # noqa: E731
        for seq in ("<Button-1>", "<Return>", "<space>"):
            link.bind(seq, open_credits)
        ttk.Label(
            box, wraplength=760, style="Muted.TLabel", justify="left",
            text="English: Canary 180M Flash (CC BY 4.0) and Parakeet Unified EN 0.6B "
                 "(NVIDIA Open Model License) by NVIDIA; Italian, Portuguese and "
                 "Dutch: Parakeet TDT 0.6B v3 by NVIDIA (CC BY 4.0). All converted "
                 "to int8 by the sherpa-onnx project.\n"
                 "Hindi: SraVaani 1.0 by SPIRE Lab and ARTPARK, IISc (MIT), and "
                 "Maya Transcribe by Maya Research (Apache 2.0), both converted "
                 "to 8 bit.\n"
                 'Grammar check: "S1-mini" by "Superwhisper".',
        ).pack(anchor="w")

    def _star_card(self, f):
        """A quiet request for a GitHub star (user's request, 2026-11-23):
        one card here, never a popup or a reminder."""
        card = self._section(f, None, first=True)
        card.columnconfigure(0, weight=1)
        text = ttk.Frame(card)
        text.grid(row=0, column=0, sticky="w")
        # In Sumit's own voice, person to person (user's request).
        ttk.Label(text, text=f"Enjoying {APP_NAME}?",
                  style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            text, wraplength=620, style="Muted.TLabel", justify="left",
            text=f"If {APP_NAME} saves you some typing, I'd be grateful for a "
                 "star on GitHub. It helps more people find it, and more "
                 "people means more of the features you ask for.",
        ).pack(anchor="w")
        sign = ttk.Frame(text)
        sign.pack(anchor="w")
        ttk.Label(sign, text="Thanks, Sumit", style="Muted.TLabel").pack(side="left")
        open_repo = lambda e=None: webbrowser.open(config.REPO_URL)  # noqa: E731
        repo = ttk.Label(sign, text=config.REPO_URL.replace("https://", ""),
                         foreground=self._link, cursor="hand2",
                         takefocus=True)
        repo.pack(side="left", padx=(16, 0))
        for seq in ("<Button-1>", "<Return>", "<space>"):
            repo.bind(seq, open_repo)
        ttk.Button(card, text="★  Star on GitHub", style="Get.TButton",
                   command=open_repo).grid(row=0, column=1, sticky="e", padx=(12, 0))

    def _check_updates(self):
        self.check_updates_btn.config(state="disabled")
        self.check_updates_label.config(text="Checking…")

        def show(text):
            if self.check_updates_btn.winfo_exists():
                self.check_updates_btn.config(state="normal")
                self.check_updates_label.config(text=text)

        def work():
            try:
                text = updater.check_now()
            except Exception:
                logging.getLogger(__name__).exception("manual update check failed")
                text = "Update check failed. Try again."
            self.overlay.build(lambda: show(text))

        threading.Thread(target=work, daemon=True).start()

    def _diagnostics_changed(self):
        if config.SEND_DIAGNOSTICS:
            return
        ok = messagebox.askyesno(
            APP_NAME,
            "Send diagnostic data?\n\n"
            "Every dictation will send the developer:\n"
            "• the voice recording\n"
            "• the recognized text, each cleanup step and the typed text\n"
            "• Talkative settings and version\n\n"
            "Used only to find and fix problems. Deleted after 30 days. Never "
            "shared or sold. Can be turned off here at any time.\n\n"
            "Do not turn this on if you dictate confidential information.",
            parent=self.root,
        )
        if not ok:
            self.var_diagnostics.set(False)

    def _build_feedback_strip(self, f):
        """Feedback as a strip; its button opens the box in place. Open from
        the start when there is a reply to read."""
        strip = self._section(f, None)
        head = ttk.Frame(strip)
        head.pack(fill="x")
        head.columnconfigure(0, weight=1)
        text = ttk.Frame(head)
        text.grid(row=0, column=0, sticky="w")
        self._card_head(text, "Send feedback", online=True)
        ttk.Label(
            text, style="Muted.TLabel",
            text="Send a message to the developer. Replies appear here.",
        ).pack(anchor="w")
        self.feedback_open_btn = ttk.Button(head, style="Soft.TButton",
                                            command=self._toggle_feedback)
        self.feedback_open_btn.grid(row=0, column=1, sticky="e")
        self.feedback_box = ttk.Frame(strip)
        self._build_feedback_section(self.feedback_box)
        self._show_feedback(bool(config.FEEDBACK_LAST_REPLY))

    def _show_feedback(self, show):
        if show:
            self.feedback_box.pack(fill="x")
        else:
            self.feedback_box.pack_forget()
        self.feedback_open_btn.config(text="Hide" if show else "Write a message")

    def _toggle_feedback(self):
        show = not self.feedback_box.winfo_manager()
        self._show_feedback(show)
        if show:
            self.root.update_idletasks()
            self._fit_scroll()
            self._scroll_canvas.yview_moveto(1.0)
            self.feedback_text.focus_set()

    def _build_feedback_section(self, box):
        self.feedback_text = tk.Text(
            box, height=5, wrap="word", font=("Segoe UI", 10),
            bg=self._field, fg=self._fg, insertbackground=self._fg,
            selectbackground=self._accent, selectforeground=self._accent_fg,
            relief="flat", borderwidth=0, padx=8, pady=6,
            highlightthickness=1, highlightbackground=self._field,
            highlightcolor=self._ring,
        )
        self.feedback_text.pack(fill="x", pady=(8, 8))
        row = ttk.Frame(box)
        row.pack(anchor="w")
        self.feedback_send_btn = ttk.Button(
            row, text="Send", style="Get.TButton", command=self._send_feedback
        )
        self.feedback_send_btn.pack(side="left")
        # A screenshot can go with the message (2026-10-26, user request).
        self.feedback_image = None
        self.feedback_attach_btn = ttk.Button(
            row, text="Attach image…", style="Soft.TButton",
            command=self._attach_feedback_image
        )
        self.feedback_attach_btn.pack(side="left", padx=(8, 0))
        self.feedback_status = ttk.Label(row, text="", style="Muted.TLabel")
        self.feedback_status.pack(side="left", padx=8)
        self.feedback_image_row = ttk.Frame(box)
        self.feedback_image_label = ttk.Label(
            self.feedback_image_row, text="", style="Muted.TLabel"
        )
        self.feedback_image_label.pack(side="left")
        ttk.Button(
            self.feedback_image_row, text="Remove", style="Soft.TButton",
            command=lambda: self._set_feedback_image(None),
        ).pack(side="left", padx=8)

        if config.FEEDBACK_LAST_REPLY:
            reply_box = ttk.Frame(box)
            reply_box.pack(fill="x", pady=(10, 0))
            ttk.Label(reply_box, text="Sumit replied:",
                      style="Sub.TLabel").pack(anchor="w")
            ttk.Label(reply_box, text=config.FEEDBACK_LAST_REPLY,
                      wraplength=500).pack(anchor="w")

    def _attach_feedback_image(self):
        types = " ".join("*" + ext for ext in config.FEEDBACK_IMAGE_TYPES)
        path = filedialog.askopenfilename(
            parent=self.root, title="Attach an image",
            filetypes=[("Images", types)],
        )
        if not path:
            return
        problem = feedback.image_problem(path)
        if problem:
            self.feedback_status.config(text=problem)
            return
        self._set_feedback_image(path)

    def _set_feedback_image(self, path):
        self.feedback_image = path
        self.feedback_status.config(text="")
        if path:
            self.feedback_image_label.config(text="Attached: " + os.path.basename(path))
            self.feedback_image_row.pack(anchor="w", pady=(4, 0))
        else:
            self.feedback_image_row.pack_forget()

    def _send_feedback(self):
        message = self.feedback_text.get("1.0", "end").strip()
        image = self.feedback_image
        if not message and not image:
            return
        self.feedback_send_btn.config(state="disabled")
        self.feedback_attach_btn.config(state="disabled")
        # FormSubmit is slow with a file (40 s measured), so say so.
        self.feedback_status.config(
            text="Sending… (an image can take up to a minute)" if image else "Sending…"
        )

        def done(ok, error):
            def update():
                self.feedback_send_btn.config(state="normal")
                self.feedback_attach_btn.config(state="normal")
                if ok:
                    self.feedback_text.delete("1.0", "end")
                    self._set_feedback_image(None)
                    self.feedback_status.config(text="Sent ✓")
                else:
                    log.warning("feedback send failed: %s", error)
                    self.feedback_status.config(
                        text="Sending failed. Try again later."
                    )
            self.root.after(0, update)

        feedback.send(message or "(image only)", on_done=done, image=image)

    # ---------------- save ----------------

    def _save(self):
        dictionary = {}
        for item in self.dict_tree.get_children():
            spoken, typed = self.dict_tree.item(item, "values")
            if spoken and typed:
                dictionary[spoken] = typed

        values = {
            "start_with_windows": self.var_autostart.get(),
            "theme": self.var_theme.get(),
            "color_scheme": self.var_scheme.get(),
            "listen_style": self.var_listen.get(),
            "send_diagnostics": self.var_diagnostics.get(),
            "enable_history": self.var_history.get(),
            "insert_mode": self.var_insert.get(),
            "append_space": self.var_space.get(),
            "press_enter_after": self.var_enter.get(),
            "hotkey_mode": self.var_hotkey_mode.get(),
            "dictionary": dictionary,
        }
        values["usage_count"] = self.var_usage.get()
        self._speech_values(values)
        problem = _hotkey_problem(self.pending_hotkey or _key_names(config.HOTKEY))
        if problem:
            # Keep the current key; everything else still saves.
            messagebox.showwarning(APP_NAME, problem, parent=self.root)
            self.pending_hotkey = None
            self._show_hotkey(_hotkey_display(config.HOTKEY))
        if self.pending_hotkey:
            values["hotkey"] = self.pending_hotkey
        try:
            values["input_device"] = self._audio_values[self.audio_combo.current()]
        except Exception:
            pass
        try:
            pick = self.output_combo.current()
            if self._output_devices and pick != self._output_start:
                if audio_devices.set_default_output(self._output_devices[pick][0]):
                    self._output_start = pick
                else:
                    messagebox.showwarning(APP_NAME, "The playback device could not be changed.",
                                           parent=self.root)
        except Exception:
            logging.getLogger(__name__).exception("playback device switch failed")

        settings.save(values)
        settings.load_into_config()
        if self.on_applied:
            self.on_applied()

        self.saved_label.config(text="Saved ✓")
        self.root.after(2500, lambda: self.saved_label.config(text=""))
