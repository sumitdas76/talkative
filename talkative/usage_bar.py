"""The small "Groq 88/100" bar just above the listening animation while
dictation goes to the user's own Groq key (user request, 2026-12-28): how
many of today's requests are used. pill.py shows and hides it together with
the animation, whichever style is chosen, in a window of its own that never
takes focus or clicks (smooth_overlay.py).

It isn't there until Groq has answered once today (only Groq knows the
count). When the model on this PC does the work, also while Groq's limit is
used up, it says "Local, unlimited" instead (user request, same day).
"""

import os
from pathlib import Path

WIDTH, HEIGHT = 176, 20
GAP = 2  # between the bar and the animation
_SS = 4  # drawn at 4x and scaled down (smooth edges)
_BACK, _INK, _TRACK = (22, 24, 29, 225), (240, 241, 244, 255), (78, 82, 92, 255)
_WARN = "#ffc857"  # as "Limit almost reached" in Settings
LOCAL = "local"  # pill.show's `usage` for a dictation typed on this PC
_LOCAL_TEXT = "Local, unlimited"


def _font():
    from PIL import ImageFont

    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    try:
        return ImageFont.truetype(str(fonts / "seguisb.ttf"), 11 * _SS)
    except OSError:
        return ImageFont.load_default(11 * _SS)


def picture(usage, color):
    """For `usage`: LOCAL, or Groq's (used, limit, near)."""
    if usage == LOCAL:
        return local_image(color)
    used, limit, near = usage
    return image(used, limit, color, near)


def local_image(color):
    """A dot in the animation's color and the words, no wider than they need."""
    from PIL import Image, ImageDraw

    w, h = WIDTH * _SS, HEIGHT * _SS
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    font = _font()
    pad, dot, space = 10 * _SS, 6 * _SS, 6 * _SS
    wide = 2 * pad + dot + space + d.textlength(_LOCAL_TEXT, font=font)
    x = (w - wide) / 2
    d.rounded_rectangle((x, 0, x + wide, h - 1), radius=h // 2, fill=_BACK)
    x += pad
    d.ellipse((x, (h - dot) / 2, x + dot, (h + dot) / 2), fill=color)
    d.text((x + dot + space, h / 2), _LOCAL_TEXT, font=font, fill=_INK, anchor="lm")
    return img.resize((WIDTH, HEIGHT), Image.LANCZOS)


def image(used, limit, color, near):
    from PIL import Image, ImageDraw

    w, h = WIDTH * _SS, HEIGHT * _SS
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=_BACK)
    font = _font()
    ink = _WARN if near else _INK
    pad, space, mid = 10 * _SS, 7 * _SS, h / 2
    count = f"{used}/{limit}"
    d.text((pad, mid), "Groq", font=font, fill=_INK, anchor="lm")
    d.text((w - pad, mid), count, font=font, fill=ink, anchor="rm")
    x0 = pad + d.textlength("Groq", font=font) + space
    x1 = w - pad - d.textlength(count, font=font) - space
    r = 2.5 * _SS
    d.rounded_rectangle((x0, mid - r, x1, mid + r), radius=r, fill=_TRACK)
    share = min(1.0, max(0.0, used / limit)) if limit else 0.0
    if share:
        # Never shorter than its own round ends.
        end = max(x0 + 2 * r, x0 + (x1 - x0) * share)
        d.rounded_rectangle((x0, mid - r, end, mid + r), radius=r,
                            fill=_WARN if near else color)
    return img.resize((WIDTH, HEIGHT), Image.LANCZOS)
