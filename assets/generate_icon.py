"""Generates the Talkative app icon.

Run from the project root:  .venv\\Scripts\\python assets\\generate_icon.py
                            ... generate_icon.py --christmas   (icon.ico in winter)

Without --christmas icon.ico is the usual blue one: run it that way for the
first release after February. The windows' icon needs nothing: app_icon.py holds
both and goes by the date (winter.active), like the Settings look.

Produces:
  - assets/icon.ico              multi-resolution .ico for PyInstaller --icon
                                  and the installer's SetupIconFile
  - talkative/app_icon.py        base64 PNG + set_window_icon() helper, used
                                  to set the taskbar/title-bar icon on the
                                  app's Tk windows (Tk's own default icon is
                                  the "feather" PyInstaller/Tcl mark, not the
                                  EXE's resource icon, so windows need this
                                  set explicitly even after --icon is passed)

Re-run this after changing the design below; both output files are
generated, not hand-edited.
"""

import base64
import io
import os
import sys

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

# Brand blue already used elsewhere (tray idle dot, settings accent color).
BLUE_LIGHT = (94, 158, 214)
BLUE_DARK = (37, 76, 110)
WHITE = (255, 255, 255, 255)

SIZE = 512
CORNER_RADIUS = int(SIZE * 0.22)  # Fluent/Win11-style squircle


def _vertical_gradient(size, top, bottom):
    w, h = size
    grad = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / (h - 1)
        grad.putpixel(
            (0, y),
            tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)),
        )
    return grad.resize((w, h))


def _rounded_mask(size, radius):
    mask = Image.new("L", size, 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
    return mask


def _round_line(draw, xy, fill, width):
    (x0, y0), (x1, y1) = xy
    draw.line((x0, y0, x1, y1), fill=fill, width=width)
    r = width / 2
    draw.ellipse((x0 - r, y0 - r, x0 + r, y0 + r), fill=fill)
    draw.ellipse((x1 - r, y1 - r, x1 + r, y1 + r), fill=fill)


def build_icon():
    bg = _vertical_gradient((SIZE, SIZE), BLUE_LIGHT, BLUE_DARK)
    mask = _rounded_mask((SIZE, SIZE), CORNER_RADIUS)
    icon = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    icon.paste(bg, (0, 0), mask)

    d = ImageDraw.Draw(icon)
    cx = SIZE // 2

    # Mic head (capsule).
    head_w, head_h = 132, 208
    head_top = 104
    d.rounded_rectangle(
        (cx - head_w // 2, head_top, cx + head_w // 2, head_top + head_h),
        radius=head_w // 2,
        fill=WHITE,
    )

    # Pickup bracket: a thick arc cradling the mic head from below.
    arc_r = 108
    arc_cy = head_top + head_h - 34
    d.arc(
        (cx - arc_r, arc_cy - arc_r, cx + arc_r, arc_cy + arc_r),
        start=25,
        end=155,
        fill=WHITE,
        width=24,
    )

    # Stand + base.
    stand_top = arc_cy + arc_r - 6
    stand_bottom = stand_top + 56
    _round_line(d, ((cx, stand_top), (cx, stand_bottom)), WHITE, 24)
    _round_line(d, ((cx - 66, stand_bottom), (cx + 66, stand_bottom)), WHITE, 24)

    return icon


PINE_LIGHT = (72, 164, 138)
PINE_DARK = (16, 72, 70)
HAT = (222, 58, 62)
FUR = (255, 251, 246)
MIC = (250, 252, 253)


def _curve(p0, c1, c2, p1, n=40):
    out = []
    for i in range(n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
        out.append(tuple(a * w + b * x + c * y + d * z for w, x, y, z in zip(p0, c1, c2, p1)))
    return out


def _rounded(mask, radius):
    """The shape with every corner rounded off: blurred, then made firm again."""
    soft = np.asarray(mask.filter(ImageFilter.GaussianBlur(radius)), float) / 255
    return Image.fromarray((np.clip((soft - 0.5) * radius * 0.9 + 0.5, 0, 1) * 255).astype("uint8"))


def _blurred(mask, radius):
    """Gaussian blur in full precision: Pillow's rounds to 256 steps, which
    shows as rings once it is turned into light and shade."""
    pad = int(radius * 3)
    a = np.pad(np.asarray(mask, float) / 255, pad, mode="edge")
    fy, fx = np.fft.fftfreq(a.shape[0])[:, None], np.fft.rfftfreq(a.shape[1])[None, :]
    keep = np.exp(-2 * (np.pi * radius) ** 2 * (fx ** 2 + fy ** 2))
    return np.fft.irfft2(np.fft.rfft2(a) * keep, a.shape)[pad:-pad, pad:-pad]


def _plump(canvas, mask, color, depth, light=0.5, shadow=0.35, drop=10):
    """Lay the shape on the canvas like a soft cushion: lit from the top left,
    shaded towards its edges, with a blurred shadow under it."""
    n = canvas.width
    if shadow:
        blur = ImageChops.offset(mask, 0, drop).filter(ImageFilter.GaussianBlur(drop * 1.3))
        dark = Image.new("RGBA", (n, n), (8, 40, 42, 0))
        dark.putalpha(blur.point(lambda v: int(v * shadow)))
        canvas.alpha_composite(dark)
    height = np.zeros((n, n))
    for r, part in ((depth, 0.6), (depth / 2.5, 0.4)):
        height += part * r * _blurred(mask, r)
    gy, gx = np.gradient(height)
    lit = np.clip((gx * 0.55 + gy * 0.85) * light, -0.42, 0.3)[..., None]
    base = np.array(color, float)[None, None, :]
    # Shade towards a deeper tone of the same color, never towards grey.
    deep = base * np.array([0.62, 0.66, 0.74])
    rgb = np.where(lit > 0, base + (255 - base) * lit, base + (base - deep) * lit * 2.2)
    layer = Image.fromarray(np.clip(rgb, 0, 255).astype("uint8")).convert("RGBA")
    layer.putalpha(mask)
    canvas.alpha_composite(layer)


def build_christmas_icon(small=False):
    """The same mic in a Santa hat, in the snow (user, 2026-12-28): soft,
    rounded and shaded, no flat cut-outs (their wish too). `small`: for 48
    pixels and less, with bolder shapes and without the snow."""
    k = 2
    n = SIZE * k

    def shape(draw_on, soften=0):
        mask = Image.new("L", (n, n), 0)
        draw_on(ImageDraw.Draw(mask))
        return _rounded(mask, soften * k) if soften else mask

    def box(*values):
        return tuple(v * k for v in values)

    # A warm glow behind the mic, darker towards the corners.
    y, x = np.mgrid[0:n, 0:n] / n
    far = np.clip(np.hypot(x - 0.46, (y - 0.36) * 0.95) / 0.8, 0, 1)[..., None] ** 1.25
    rgb = np.array(PINE_LIGHT) * (1 - far) + np.array(PINE_DARK) * far
    bg = Image.fromarray(rgb.astype("uint8")).convert("RGBA")

    if not small:
        for x, y, size, a, blur in (
                (70, 128, 11, 235, 2), (436, 296, 12, 235, 2), (112, 262, 8, 190, 2),
                (398, 176, 8, 170, 3), (72, 352, 9, 200, 2), (452, 118, 10, 200, 3),
                (152, 62, 8, 190, 2), (396, 56, 17, 80, 7), (40, 232, 20, 75, 8),
                (470, 212, 18, 75, 8), (124, 176, 14, 70, 7)):
            flake = shape(lambda d: d.ellipse(box(x - size, y - size, x + size, y + size), fill=a))
            layer = Image.new("RGBA", (n, n), (255, 255, 255, 0))
            layer.putalpha(flake.filter(ImageFilter.GaussianBlur(blur * k)))
            bg.alpha_composite(layer)
        _plump(bg, shape(lambda d: d.ellipse(box(-190, 424, 330, 700), fill=255)),
               (214, 233, 238), 34 * k, 0.55, 0.2)
        _plump(bg, shape(lambda d: d.ellipse(box(140, 434, 720, 720), fill=255)),
               (244, 250, 252), 34 * k, 0.55, 0.2)

    cx = SIZE // 2
    top, head_w, head_h, arc_r, lift, line, stand = (
        (146, 162, 204, 126, 44, 38, 42) if small else (152, 146, 196, 112, 38, 29, 44))
    arc_y = top + head_h - lift
    foot = arc_y + arc_r - 8 + stand

    def frame(d):
        d.arc(box(cx - arc_r, arc_y - arc_r, cx + arc_r, arc_y + arc_r), 22, 158,
              fill=255, width=line * k)
        for side in (22, 158):  # round ends
            a = np.radians(side)
            r, c = line / 2, (arc_r - line / 2)
            ex, ey = cx + c * np.cos(a), arc_y + c * np.sin(a)
            d.ellipse(box(ex - r, ey - r, ex + r, ey + r), fill=255)
        _round_line(d, (box(cx, foot - stand), box(cx, foot)), 255, line * k)
        _round_line(d, (box(cx - 60, foot), box(cx + 60, foot)), 255, line * k)

    _plump(bg, shape(frame, 5), MIC, 9 * k, 0.5, 0.35)
    _plump(bg, shape(lambda d: d.rounded_rectangle(
        box(cx - head_w / 2, top, cx + head_w / 2, top + head_h),
        radius=head_w / 2 * k, fill=255)), MIC, 30 * k, 0.55, 0.4)

    grow = 1.16 if small else 1.0

    def hat(x, y):
        return (cx + x * grow) * k, (top + 54 + y * grow) * k

    # One plump, slouching cone; its tip is rounded and hidden by the ball.
    cone = shape(lambda d: d.polygon(
        _curve(hat(-88, 8), hat(-92, -78), hat(-44, -146), hat(30, -144))
        + _curve(hat(30, -144), hat(102, -142), hat(150, -92), hat(150, -22))
        + _curve(hat(150, -22), hat(148, 4), hat(112, 8), hat(88, 8)), fill=255), 9)
    _plump(bg, cone, HAT, 26 * k, 0.75, 0.3)
    # Where the tip folds over: a soft crease, not a line.
    crease = shape(lambda d: d.line(
        _curve(hat(84, -58), hat(78, -84), hat(60, -100), hat(34, -106)), fill=150,
        width=round(13 * grow) * k))
    crease = ImageChops.multiply(crease.filter(ImageFilter.GaussianBlur(8 * k)), cone)
    layer = Image.new("RGBA", (n, n), (120, 10, 24, 0))
    layer.putalpha(crease)
    bg.alpha_composite(layer)

    def tufts(d, points, r):
        for i, (px, py) in enumerate(points):
            q = r * (1, 1.09, 0.95)[i % 3] * grow * k
            d.ellipse((px - q, py - q, px + q, py + q), fill=255)

    def band(d):
        (x0, y0), (x1, y1) = hat(-96, -22), hat(96, 26)
        d.rounded_rectangle((x0, y0, x1, y1), radius=(y1 - y0) / 2, fill=255)
        for edge in (-14, 18):
            tufts(d, [hat(x, edge) for x in range(-88, 89, 22)], 15)

    def ball(d):
        tufts(d, [hat(136 + 21 * np.cos(a), 0 + 21 * np.sin(a))
                  for a in np.linspace(0, 2 * np.pi, 13)[:-1]] + [hat(136, 0)], 14.5 if small else 13)

    _plump(bg, shape(band, 4), FUR, 13 * k, 0.5, 0.5, 9)
    _plump(bg, shape(ball, 4), FUR, 14 * k, 0.5, 0.45, 9)

    icon = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    icon.paste(bg, (0, 0), _rounded_mask((n, n), int(SIZE * 0.27) * k))
    return icon.resize((SIZE, SIZE), Image.LANCZOS)


def save_ico(icon, path, small=None):
    """`small`: the drawing for 48 pixels and less, if it has its own."""
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    images = [(small if small and s <= 48 else icon).resize((s, s), Image.LANCZOS) for s in sizes]
    images[-1].save(path, format="ICO", sizes=[(s, s) for s in sizes], append_images=images[:-1])


def _png_base64(icon):
    buf = io.BytesIO()
    icon.resize((64, 64), Image.LANCZOS).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def save_runtime_module(icon, christmas, path):

    contents = '''"""App icon for Tk windows (taskbar + title bar).

Generated by assets/generate_icon.py -- do not hand-edit. Embedded as a
base64 PNG (not a bundled asset file) so PyInstaller needs no extra
--add-data entry, matching this codebase's "no image assets" packaging
preference.
"""

from . import winter

_ICON_PNG_BASE64 = (
    "{b64}"
)
# In winter, with the Settings look (winter.active).
_CHRISTMAS_PNG_BASE64 = (
    "{christmas}"
)

_photo = None  # keep a reference alive; Tk drops PhotoImages with no owner


def set_window_icon(root):
    """Set the taskbar/title-bar icon for a Tk root or Toplevel.

    Safe to call on any Tk window; failures are swallowed since a missing
    icon is cosmetic, never functional.
    """
    global _photo
    try:
        import tkinter as tk

        _photo = tk.PhotoImage(
            data=_CHRISTMAS_PNG_BASE64 if winter.active() else _ICON_PNG_BASE64)
        root.iconphoto(True, _photo)
    except Exception:
        pass
'''.format(b64=_png_base64(icon), christmas=_png_base64(christmas))

    with open(path, "w", encoding="utf-8") as f:
        f.write(contents)


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    icon, small = build_icon(), build_christmas_icon(small=True)
    save_runtime_module(icon, small, os.path.join(root, "talkative", "app_icon.py"))
    if "--christmas" in sys.argv[1:]:
        icon = build_christmas_icon()
        save_ico(icon, os.path.join(root, "assets", "icon.ico"), small)
    else:
        small = None
        save_ico(icon, os.path.join(root, "assets", "icon.ico"))
    # Also drop a PNG preview for quick visual review at real sizes.
    preview_sizes = [16, 32, 48, 128, 256]
    strip = Image.new("RGBA", (sum(preview_sizes) + 20, 260), (30, 30, 30, 255))
    x = 5
    for s in preview_sizes:
        thumb = (small if small and s <= 48 else icon).resize((s, s), Image.LANCZOS)
        strip.paste(thumb, (x, 260 - s - 5), thumb)
        x += s + 5
    strip.save(os.path.join(root, "assets", "icon_preview.png"))
    print("Wrote assets/icon.ico, talkative/app_icon.py, assets/icon_preview.png")


if __name__ == "__main__":
    main()
