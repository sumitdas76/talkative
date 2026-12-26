"""The winter look of the Settings window, 1 December to the last day of
February: the default scheme shows teal and coral, and a window onto a
snowy street (night in the dark theme, day in the light one) sits on the
right of every page. Other schemes keep their colors. Nothing is saved:
the season is decided when Settings opens.

Design: docs/mockups/speech_winter_window.html.
"""

import datetime

from PIL import Image, ImageDraw

# Width of the window picture.
VIEW_WIDTH = 230
_SCALE = 3  # drawn this much larger, then downsampled


def active(today=None):
    """True from 1 December to the last day of February."""
    today = today or datetime.date.today()
    return today.month in (12, 1, 2)


# The shape of a palette.PALETTES entry, plus "side", the sidebar.
PALETTE = {
    "label": "Blue",
    "light": dict(bg="#f4f8f8", fg="#142629", field="#ffffff", raised="#dfe9ea",
                  border="#b2c8ca", hover="#cfdfe0", title="#b83a22", muted="#47605f",
                  side="#e4eded"),
    "dark": dict(bg="#16282c", fg="#eef6f5", field="#1c3237", raised="#233b41",
                 border="#3d5c63", hover="#2f5058", title="#ff8f78", muted="#afc6c8",
                 side="#112023"),
}
# The accent differs between the two themes (dark text on the dark theme's
# lighter coral).
ACCENTS = {
    "light": dict(accent="#b83a22", accent_fg="#ffffff", accent_hover="#9a2f1b"),
    "dark": dict(accent="#ff8f78", accent_fg="#33100a", accent_hover="#ffab99"),
}
# The Speech page's surfaces (palette.speech_colors).
SPEECH = {
    "light": dict(card="#e8f0f0", pick="#f8d9cf", quiet="#dfe9ea", soft="#ffffff"),
    "dark": dict(card="#1c3237", pick="#2f5058", quiet="#233b41", soft="#2f5058"),
}

_SCENE = {
    "dark": dict(s1="#14343f", s2="#4d8088", h="#0f262d", h2="#1d414a", sn="#e6f1f2",
                 sh="#b4ced3", lit="#ffd58a", fr="#eee6d8", fr2="#c9bda8"),
    "light": dict(s1="#86c3d0", s2="#e2f2f2", h="#a4503c", h2="#c97a5c", sn="#ffffff",
                  sh="#cfe2e6", lit="#fff0c4", fr="#fffdf8", fr2="#d8d0c0"),
}


def _quad(p0, c, p1, steps=20):
    out = []
    for i in range(1, steps + 1):
        t = i / steps
        a, b, d = (1 - t) ** 2, 2 * (1 - t) * t, t * t
        out.append((a * p0[0] + b * c[0] + d * p1[0], a * p0[1] + b * c[1] + d * p1[1]))
    return out


def _path(start, *parts):
    """Points of an outline: each part is a corner (x, y) or a curve
    ((control x, y), (end x, y))."""
    points = [start]
    for part in parts:
        if isinstance(part[0], tuple):
            points += _quad(points[-1], part[0], part[1])
        else:
            points.append(part)
    return points


class _Scene:
    """Draws in the mockup's 280 x 660 units, filling the picture from the
    bottom up (the sky is cut at the top, or the sides are, as needed)."""

    def __init__(self, width, height, colors):
        self.c = colors
        self.w, self.h = width * _SCALE, height * _SCALE
        self.s = max(self.w / 280, self.h / 660)
        self.dx = (self.w - 280 * self.s) / 2
        self.dy = self.h - 660 * self.s
        self.img = Image.new("RGB", (self.w, self.h), colors["s1"])
        self.d = ImageDraw.Draw(self.img)

    def pt(self, p):
        return (self.dx + p[0] * self.s, self.dy + p[1] * self.s)

    def poly(self, points, fill):
        self.d.polygon([self.pt(p) for p in points], fill=self.c.get(fill, fill))

    def rect(self, x, y, w, h, fill, radius=0):
        box = self.pt((x, y)) + self.pt((x + w, y + h))
        self.d.rounded_rectangle(box, radius=radius * self.s, fill=self.c.get(fill, fill))

    def circle(self, x, y, r, fill):
        self.d.ellipse(self.pt((x - r, y - r)) + self.pt((x + r, y + r)),
                       fill=self.c.get(fill, fill))

    def sky(self):
        top, bottom = (Image.new("RGB", (1, 1), self.c[k]).getpixel((0, 0))
                       for k in ("s1", "s2"))
        for y in range(self.h):
            t = y / max(1, self.h - 1)
            self.d.line([(0, y), (self.w, y)], fill=tuple(
                round(a + (b - a) * t) for a, b in zip(top, bottom)))

    def house(self, x, y, w, h, fill):
        self.poly([(x, y), (x, y - h), (x + w / 2, y - h - w * 0.5), (x + w, y - h),
                   (x + w, y)], fill)
        self.poly(_path(
            (x - 7, y - h + 5), (x + w / 2, y - h - w * 0.5 - 9), (x + w + 7, y - h + 5),
            ((x + w * 0.8, y - h + 3), (x + w / 2, y - h - w * 0.5 + 12)),
            ((x + w * 0.2, y - h + 3), (x - 7, y - h + 5))), "sn")
        for row in range(int(h // 48)):
            for col in range(2):
                self.rect(x + w * (0.2 + col * 0.38), y - h + 14 + row * 46, w * 0.22, 26,
                          "lit", radius=2)

    def tree(self, x, y, h, fill):
        for i in range(3):
            top = y - h + i * h * 0.24
            w = h * (0.17 + i * 0.09)
            base = top + h * 0.42
            self.poly(_path((x, top), (x + w, base), ((x, base + h * 0.05), (x - w, base))),
                      fill)
            self.poly(_path(
                (x, top), (x + w * 0.52, top + h * 0.22),
                ((x + w * 0.2, top + h * 0.17), (x, top + h * 0.23)),
                ((x - w * 0.25, top + h * 0.16), (x - w * 0.52, top + h * 0.22))), "sn")


def draw(width, height, dark):
    """The picture, `width` x `height` pixels."""
    colors = _SCENE["dark" if dark else "light"]
    scene = _Scene(width, height, colors)
    scene.sky()
    scene.house(150, 470, 96, 130, "h2")
    scene.house(12, 490, 112, 150, "h")
    scene.house(216, 500, 100, 110, "h")
    scene.poly(_path((0, 476), ((90, 456), (160, 480)), ((230, 504), (280, 474)),
                     (280, 660), (0, 660)), "sh")
    scene.poly(_path((0, 520), ((120, 490), (280, 530)), (280, 660), (0, 660)), "sn")
    scene.tree(74, 566, 120, "#24564c")
    scene.rect(198, 396, 6, 156, "#1b2a2c")
    scene.poly([(190, 368), (212, 368), (208, 398), (194, 398)], "lit")
    scene.poly(_path((186, 370), ((201, 350), (216, 370))), "sn")
    for i in range(46):
        scene.circle((i * 83) % 280, (i * 137) % 520 + 14, 1.4 + i % 3, "sn")

    # The window frame, in the picture's own size so it is never cut off.
    d, W, H, k = scene.d, scene.w, scene.h, scene.w / 280
    fr, fr2, sn = colors["fr"], colors["fr2"], colors["sn"]
    edge, bar = 14 * k, 5 * k
    sill, ledge = H - 52 * k, H - 28 * k
    middle = round(H * 0.46)
    for box in ((0, 0, W, 16 * k), (0, 0, edge, H), (W - edge, 0, W, H),
                (W / 2 - bar, 0, W / 2 + bar, sill), (0, middle - bar, W, middle + bar)):
        d.rectangle(box, fill=fr)
    d.rectangle((W / 2 + bar, 16 * k, W / 2 + bar + 3 * k, middle - bar), fill=fr2)
    d.rectangle((W / 2 + bar, middle + bar, W / 2 + bar + 3 * k, sill), fill=fr2)
    d.rectangle((edge, middle + bar, W - edge, middle + bar + 3 * k), fill=fr2)

    def pile(points):
        d.polygon([(x * k, y) for x, y in points], fill=sn)

    # Snow on the sill and in the corners of the upper panes.
    s = sill
    pile(_path((14, s), (14, s - 36 * k), ((50, s - 24 * k), (74, s - 8 * k)),
               ((104, s + 2 * k), (135, s))))
    pile(_path((145, s), ((200, s - 4 * k), (226, s - 20 * k)),
               ((246, s - 38 * k), (266, s - 42 * k)), (266, s)))
    m = middle - bar
    pile(_path((14, m), (14, m - 24 * k), ((34, m - 8 * k), (62, m))))
    pile(_path((266, m), (266, m - 30 * k), ((246, m - 8 * k), (212, m))))
    d.rectangle((0, sill - 2 * k, W, ledge), fill=fr)
    d.rectangle((0, ledge, W, H), fill=fr2)
    return scene.img.resize((width, height), Image.LANCZOS)
