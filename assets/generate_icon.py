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

from PIL import Image, ImageDraw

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


PINE_LIGHT = (38, 128, 104)
PINE_DARK = (12, 58, 56)
HAT = (214, 40, 44, 255)
HAT_FOLD = (168, 24, 32, 255)


def _curve(p0, c1, c2, p1, n=40):
    out = []
    for i in range(n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
        out.append(tuple(a * w + b * x + c * y + d * z for w, x, y, z in zip(p0, c1, c2, p1)))
    return out


def build_christmas_icon(small=False):
    """The same mic in a Santa hat, in the snow (user, 2026-12-28). `small`:
    for 48 pixels and less, with bolder shapes and without the snow."""
    k = 2
    n = SIZE * k
    bg = _vertical_gradient((n, n), PINE_LIGHT, PINE_DARK).convert("RGBA")

    def over(draw_on):
        layer = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        draw_on(ImageDraw.Draw(layer))
        bg.alpha_composite(layer)

    def at(*values):
        return tuple(v * k for v in values)

    if not small:
        for x, y, size, a in ((70, 120, 9, 230), (430, 300, 10, 230), (110, 250, 7, 180),
                              (395, 190, 7, 180), (75, 345, 8, 200), (455, 110, 8, 200),
                              (150, 60, 7, 190), (400, 60, 6, 160), (448, 215, 6, 150),
                              (120, 170, 5, 150)):
            over(lambda d: d.ellipse(at(x - size, y - size, x + size, y + size),
                                     fill=(255, 255, 255, a)))
        over(lambda d: d.ellipse(at(-160, 432, 330, 640), fill=(214, 232, 236, 255)))
        over(lambda d: d.ellipse(at(150, 440, 700, 660), fill=WHITE))

    cx = SIZE // 2
    top, head_w, head_h, arc_r, lift, line, stand = (
        (150, 150, 196, 122, 40, 34, 44) if small else (158, 134, 186, 106, 34, 24, 46))
    d = ImageDraw.Draw(bg)
    d.rounded_rectangle(at(cx - head_w / 2, top, cx + head_w / 2, top + head_h),
                        radius=head_w / 2 * k, fill=WHITE)
    arc_y = top + head_h - lift
    d.arc(at(cx - arc_r, arc_y - arc_r, cx + arc_r, arc_y + arc_r), 25, 155,
          fill=WHITE, width=line * k)
    stand_top = arc_y + arc_r - 8
    foot = stand_top + stand
    _round_line(d, (at(cx, stand_top), at(cx, foot)), WHITE, line * k)
    _round_line(d, (at(cx - 64, foot), at(cx + 64, foot)), WHITE, line * k)

    grow = 1.18 if small else 1.0

    def hat(x, y):
        return (cx + x * grow) * k, (top + 52 + y * grow) * k

    d.polygon(_curve(hat(-84, 0), hat(-78, -70), hat(-30, -140), hat(40, -138))
              + _curve(hat(40, -138), hat(98, -134), hat(126, -90), hat(138, -30))
              + _curve(hat(138, -30), hat(112, -62), hat(92, -72), hat(72, -72))
              + _curve(hat(72, -72), hat(82, -44), hat(84, -20), hat(84, 0)), fill=HAT)
    d.polygon(_curve(hat(72, -72), hat(92, -72), hat(112, -62), hat(138, -30))
              + _curve(hat(138, -30), hat(120, -92), hat(80, -104), hat(44, -98))
              + _curve(hat(44, -98), hat(58, -90), hat(68, -82), hat(72, -72)), fill=HAT_FOLD)
    (x0, y0), (x1, y1) = hat(-98, -22), hat(98, 26)
    d.rounded_rectangle((x0, y0, x1, y1), radius=(y1 - y0) / 2, fill=WHITE)
    # The fur's shadow, or it would melt into the white mic.
    (x0, y0), (x1, y1) = hat(-head_w / 2 / grow, 26), hat(head_w / 2 / grow, 40 if small else 36)
    over(lambda d: d.rectangle((x0, y0, x1, y1), fill=(110, 140, 150, 210)))
    ball = (30 if small else 27) * grow * k
    x, y = hat(140, -14)
    ImageDraw.Draw(bg).ellipse((x - ball, y - ball, x + ball, y + ball), fill=WHITE)

    icon = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    icon.paste(bg, (0, 0), _rounded_mask((n, n), CORNER_RADIUS * k))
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
