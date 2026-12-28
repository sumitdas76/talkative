"""The small "Groq 88/100" bar just above the listening animation while
dictation goes to the user's own Groq key (user request, 2026-12-28): how
many of today's requests are used. pill.py shows and hides it together with
the animation, whichever style is chosen, in a window of its own that never
takes focus or clicks (smooth_overlay.py).

It isn't there until Groq has answered once today (only Groq knows the
count), and not while the limit is used up (the model on this PC types then).
"""

import os
from pathlib import Path

WIDTH, HEIGHT = 176, 20
GAP = 2  # between the bar and the animation
_SS = 4  # drawn at 4x and scaled down (smooth edges)
_BACK, _INK, _TRACK = (22, 24, 29, 225), (240, 241, 244, 255), (78, 82, 92, 255)
_WARN = "#ffc857"  # as "Almost at the limit" in Settings


def image(used, limit, color, near):
    from PIL import Image, ImageDraw, ImageFont

    w, h = WIDTH * _SS, HEIGHT * _SS
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=_BACK)
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    try:
        font = ImageFont.truetype(str(fonts / "seguisb.ttf"), 11 * _SS)
    except OSError:
        font = ImageFont.load_default(11 * _SS)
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
