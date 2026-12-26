"""The winter look of the Settings window, 1 December to the last day of
February: the default scheme shows teal and coral, and every page lies on
a blurred snowy village (night in the dark theme, day in the light one) with
snow falling over it (backdrop.py puts it there and moves the snow). Other
schemes keep their colors. Nothing is saved: the season is decided when
Settings opens.

Until 2026-12-26 the village was a window picture on the right; the user:
"looks like a new window completely".
"""

import datetime

from PIL import Image, ImageColor, ImageDraw, ImageFilter

_SCALE = 2  # drawn this much larger, then downsampled
_BLUR = 2.8  # pixels of the finished picture


def active(today=None):
    """True from 1 December to the last day of February."""
    today = today or datetime.date.today()
    return today.month in (12, 1, 2)


# The shape of a palette.PALETTES entry, plus "side", the sidebar.
PALETTE = {
    "label": "Blue",
    "light": dict(bg="#f4f8f8", fg="#142629", field="#ffffff", raised="#dfe9ea",
                  border="#b2c8ca", hover="#cfdfe0", title="#b83a22", muted="#47605f",
                  side="#f6dcd6"),
    "dark": dict(bg="#16282c", fg="#eef6f5", field="#1c3237", raised="#233b41",
                 border="#3d5c63", hover="#2f5058", title="#ff8f78", muted="#afc6c8",
                 side="#3a1820"),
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
    "dark": dict(card="#0f2127", pick="#2f5058", quiet="#233b41", soft="#2f5058"),
}

# The village is drawn in these, then moved toward the page's color
# ("fade"), so the text on it stays readable (palette_contrast_test.py).
_SCENE = {
    "dark": dict(s1="#0d2a38", s2="#8a3f4c", ridge="#1d4a53", ridge2="#163b42",
                 h="#6b3a34", h2="#264c56", sn="#6d929b", sh="#365c66", ground="#41666f", lit="#d99f4e",
                 tree="#17493f", bulbs=("#ff8f78", "#ffd58a", "#ff5a4a"), fade=0.46),
    "light": dict(s1="#b4dbe4", s2="#fbc9bf", ridge="#b5d3d6", ridge2="#9cc5c6",
                  h="#d88a72", h2="#e5ab90", sn="#ffffff", sh="#d9e9ec", ground="#ffffff", lit="#fff0b8",
                  tree="#6fa898", bulbs=("#e0573c", "#ffd873", "#c8321f"), fade=0.52),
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
    """Draws in the finished picture's pixels, from the bottom up: y is the
    height above the bottom edge, so the ground stays put in any window."""

    def __init__(self, width, height, colors):
        self.c = colors
        self.w, self.h = width, height
        self.img = Image.new("RGB", (width * _SCALE, height * _SCALE), colors["s1"])
        self.d = ImageDraw.Draw(self.img)

    def pt(self, p):
        return (p[0] * _SCALE, (self.h - p[1]) * _SCALE)

    def poly(self, points, fill):
        self.d.polygon([self.pt(p) for p in points], fill=self.c.get(fill, fill))

    def rect(self, x, y, w, h, fill):
        """`y` is the bottom edge."""
        self.d.rectangle(self.pt((x, y + h)) + self.pt((x + w, y)),
                         fill=self.c.get(fill, fill))

    def circle(self, x, y, r, fill):
        self.d.ellipse(self.pt((x - r, y + r)) + self.pt((x + r, y - r)),
                       fill=self.c.get(fill, fill))

    def sky(self):
        top, bottom = (ImageColor.getrgb(self.c[k]) for k in ("s1", "s2"))
        height = self.h * _SCALE
        for y in range(height):
            # The red glow is at its full by the ridge, not behind the snow.
            t = min(1.0, y / (height * 0.62)) ** 1.3
            self.d.line([(0, y), (self.w * _SCALE, y)], fill=tuple(
                round(a + (b - a) * t) for a, b in zip(top, bottom)))

    def land(self, heights, fill):
        """Rolling ground through `heights`, evenly spaced across the width."""
        step = self.w / (len(heights) - 1)
        mids = [((i + 0.5) * step, (a + b) / 2)
                for i, (a, b) in enumerate(zip(heights, heights[1:]))]
        curves = [((i * step, heights[i]), mids[i]) for i in range(1, len(mids))]
        self.poly(_path((0, 0), (0, heights[0]), mids[0], *curves,
                        (self.w, heights[-1]), (self.w, 0)), fill)

    def firs(self, base, size, fill):
        """A line of far-off firs along the ridge."""
        x, i = -10, 0
        while x < self.w + 20:
            h = size * (0.7 + 0.3 * ((i * 7) % 5) / 4)
            foot = base + 10 * ((i * 3) % 4) / 3
            self.poly([(x - h * 0.24, foot - 30), (x, foot + h), (x + h * 0.24, foot - 30)], fill)
            x += size * (0.30 + 0.22 * ((i * 5) % 3))
            i += 1

    def house(self, x, y, w, h, fill):
        roof = w * 0.42
        self.poly([(x, y), (x, y + h), (x + w / 2, y + h + roof), (x + w, y + h),
                   (x + w, y)], fill)
        self.rect(x + w * 0.70, y + h + roof * 0.35, w * 0.11, roof * 0.6, fill)
        self.poly([(x - 8, y + h - 4), (x + w / 2, y + h + roof + 9), (x + w + 8, y + h - 4),
                   (x + w + 2, y + h - 9), (x + w / 2, y + h + roof - 7), (x - 2, y + h - 9)],
                  "sn")
        for row in range(int(h // 34)):
            for col in range(2):
                self.rect(x + w * (0.18 + col * 0.40), y + h - 32 - row * 34, w * 0.22, 19,
                          "lit")

    def tree(self, x, y, h, lights=False):
        for i in range(4):
            top = y + h * (1 - i * 0.19)
            half = h * (0.13 + i * 0.075)
            foot = top - h * 0.36
            self.poly(_path((x, top), (x + half, foot), ((x, foot - h * 0.06), (x - half, foot))),
                      "tree")
            self.poly(_path((x, top), (x + half * 0.5, top - h * 0.18),
                            ((x, top - h * 0.12), (x - half * 0.5, top - h * 0.18))), "sn")
        if lights:
            for i in range(17):
                row = i % 4
                across = ((i * 37) % 100) / 50 - 1
                self.circle(x + across * h * (0.09 + row * 0.07), y + h * (0.74 - row * 0.19),
                            h * 0.021, self.c["bulbs"][i % 3])
            self.circle(x, y + h * 1.02, h * 0.045, "lit")


def _toward(a, b, t):
    a, b = ImageColor.getrgb(a), ImageColor.getrgb(b)
    return "#%02x%02x%02x" % tuple(round(p * (1 - t) + q * t) for p, q in zip(a, b))


def on_card(muted, fg):
    """Muted text on a card in winter: stronger than on a plain page."""
    return _toward(muted, fg, 0.4)


def on_scene(muted, fg):
    """Muted text that lies on the village itself: stronger still."""
    return _toward(muted, fg, 0.75)


def draw(width, height, dark, page, side, side_width):
    """The village behind the whole window, `width` x `height` pixels, toned
    toward the `page` color; the left `side_width` pixels, under the page
    names, toward `side`."""
    colors = _SCENE["dark" if dark else "light"]
    scene = _Scene(width, height, colors)
    scene.sky()
    scene.land([200, 250, 190, 270, 230, 290, 210], "ridge")
    scene.firs(170, 105, "ridge2")
    scene.land([95, 125, 100, 130, 105, 120], "sh")
    right = width - side_width
    for at, base, w, h, fill in ((0.02, 62, 92, 74, "h2"), (0.17, 48, 104, 60, "h"),
                                 (0.40, 60, 88, 70, "h2"), (0.55, 46, 112, 62, "h"),
                                 (0.79, 60, 96, 80, "h2"), (0.91, 44, 108, 64, "h")):
        scene.house(side_width + at * right, base, w, h, fill)
    for at, base, h in ((0.135, 44, 84), (0.33, 40, 110), (0.50, 46, 78), (0.72, 40, 116)):
        scene.tree(side_width + at * right, base, h)
    scene.land([52, 34, 46, 26, 40, 30, 48], "ground")
    scene.tree(side_width * 0.52, 56, 122, lights=True)
    img = scene.img.resize((width, height), Image.LANCZOS)
    img = img.filter(ImageFilter.GaussianBlur(_BLUR))
    page, side = ImageColor.getrgb(page), ImageColor.getrgb(side)
    out = Image.blend(img, Image.new("RGB", img.size, page), colors["fade"])
    panel = img.crop((0, 0, side_width, height))
    out.paste(Image.blend(panel, Image.new("RGB", panel.size, side), colors["fade"] + 0.12),
              (0, 0))
    return out


def flake(size, opacity):
    """A soft snowflake, `size` pixels across, with a transparent edge."""
    big = Image.new("L", (size * 8, size * 8), 0)
    ImageDraw.Draw(big).ellipse((8, 8, size * 8 - 8, size * 8 - 8), fill=round(255 * opacity))
    alpha = big.filter(ImageFilter.GaussianBlur(size * 0.9)).resize((size, size), Image.LANCZOS)
    out = Image.new("RGBA", (size, size), "#ffffff")
    out.putalpha(alpha)
    return out
