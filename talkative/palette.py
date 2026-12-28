"""Talkative's colors, in one place: the Settings window (both themes),
its header band and the listening line all read from here.

PALETTES holds the three schemes shown to the user on 2026-10-26 after
the first restyle read as "the generic AI look" (indigo/violet/pink,
Linear's #5E6AD2 territory). Each is inspired by a different product
direction, not copied from it. The user chose to let people pick one:
config.COLOR_SCHEME, Settings > General > Appearance. Every text/
background pair is checked for at least 4.5:1 contrast
(tools/e2e/palette_contrast_test.py).
"""

PALETTES = {
    # The icon's own steel blue (sampled from assets/icon-256.png: #5997cd
    # top, #295276 bottom), the default since 2026-11-23 so the icon, the
    # installer panel and the app read as one brand (user: "go with
    # blue"). Kept clear of the indigo/violet "generic AI" range above.
    "blue": {
        "label": "Blue",
        "light": dict(bg="#f4f7fb", fg="#141b24", field="#ffffff", raised="#e3eaf3",
                      border="#b3c1d3", hover="#d5dfeb", title="#1f4f7a", muted="#4a5666"),
        "dark": dict(bg="#0f1620", fg="#e8eef5", field="#16202c", raised="#1e2a38",
                     border="#3a4b60", hover="#283646", title="#8cc2f0", muted="#a8b4c2"),
        "accent": "#2a6197", "accent_fg": "#ffffff", "accent_hover": "#1f4a75",
        "header": ("#295276", "#3a6c9c"), "header_fg": "#ffffff",
        "line": "#5cb3ff", "line_halo": "#0f1620",
    },
    # Warm editorial: cream paper, ink, deep forest green (in the spirit
    # of Wispr Flow's site), an orange listening line.
    "forest": {
        "label": "Forest",
        "light": dict(bg="#fbf8ee", fg="#1a1a1a", field="#ffffff", raised="#ece5d3",
                      border="#c2b99f", hover="#e0d7c0", title="#034f46", muted="#55513f"),
        "dark": dict(bg="#0f1f1c", fg="#f1eedf", field="#172a26", raised="#1f3530",
                     border="#3b574f", hover="#29443d", title="#93d4bf", muted="#b3bdb2"),
        "accent": "#035c51", "accent_fg": "#ffffff", "accent_hover": "#023f37",
        "header": ("#034f46", "#0b6b5c"), "header_fg": "#fbf8ee",
        "line": "#ff9f43", "line_halo": "#12221f",
    },
    # Graphite and coral (in the spirit of Raycast): near-black, one
    # warm red accent and line.
    "coral": {
        "label": "Coral",
        "light": dict(bg="#f6f6f7", fg="#16181d", field="#ffffff", raised="#e6e7ea",
                      border="#b6b9c1", hover="#d8dadf", title="#b42f29", muted="#4d515b"),
        "dark": dict(bg="#15171c", fg="#ececef", field="#1d2027", raised="#262a33",
                     border="#3e4350", hover="#30353f", title="#ff8f86", muted="#a9adb7"),
        "accent": "#c9342d", "accent_fg": "#ffffff", "accent_hover": "#a92a24",
        "header": ("#1b1d23", "#2a2d36"), "header_fg": "#ffffff",
        "line": "#ff6363", "line_halo": "#15171c",
    },
    # Calm teal on slate, a teal line.
    "teal": {
        "label": "Teal",
        "light": dict(bg="#f3f7f7", fg="#132022", field="#ffffff", raised="#e0eaea",
                      border="#adc2c2", hover="#d0dfdf", title="#0a6661", muted="#465a5b"),
        "dark": dict(bg="#0f191b", fg="#e6f0ef", field="#162325", raised="#1e2f31",
                     border="#385255", hover="#283d40", title="#6fd9cc", muted="#a5b9b8"),
        "accent": "#0b6f69", "accent_fg": "#ffffff", "accent_hover": "#08544f",
        "header": ("#0b5f5a", "#13807a"), "header_fg": "#ffffff",
        "line": "#2dd4bf", "line_halo": "#0f191b",
    },
}

DEFAULT = "blue"


def get():
    """The chosen scheme; an unknown name (hand-edited settings.json)
    falls back to the default."""
    from . import config
    return PALETTES.get(config.COLOR_SCHEME, PALETTES[DEFAULT])


# Neutral surfaces (2026-11-29, user: "look at the Framer website"): the
# window's greys no longer carry the scheme's tint. Framer's site is near
# black / white surfaces with hairline edges and ONE accent used only on
# what you can click or have chosen; a scheme now sets that accent (and
# `title`, its readable text form), the listening line and the header.
NEUTRAL = {
    "light": dict(bg="#f3f3f4", fg="#121214", field="#ffffff", raised="#ececee",
                  border="#cfcfd4", hover="#e2e2e6", muted="#5c5c64"),
    "dark": dict(bg="#0a0a0b", fg="#f3f3f4", field="#141416", raised="#202024",
                 border="#3a3a40", hover="#2a2a2f", muted="#9d9da6"),
}
for _p in PALETTES.values():
    for _mode in ("light", "dark"):
        _p[_mode] = {**NEUTRAL[_mode], "title": _p[_mode]["title"]}


def _blend(a, b, t):
    """`a` moved the fraction `t` of the way to `b`."""
    return "#" + "".join(
        f"{round(int(a[i:i + 2], 16) * (1 - t) + int(b[i:i + 2], 16) * t):02x}"
        for i in (1, 3, 5))


# The online (Groq) strip's blue, used nowhere else.
NET = {
    "light": dict(net="#d3e4fb", netb="#1c4f96", netk="#ffffff", nett="#0f2747"),
    "dark": dict(net="#28487c", netb="#a9ccff", netk="#0d2040", nett="#f1f6ff"),
}
# The grammar strip's violet: it works with both, so neither one's colour.
GRAMMAR = {
    "light": dict(gram="#e7dffa", gramb="#5a3c9c", gramk="#ffffff", gramt="#2a1a4d"),
    "dark": dict(gram="#4a3a75", gramb="#d5c4ff", gramk="#24123f", gramt="#f7f3ff"),
}


def speech_colors(pal, mode, surfaces=None):
    """The Speech page's soft fills (no outlines there): a card, the chosen
    card, a quiet button, a button on a card, the online strip. `surfaces`:
    fixed values (winter.SPEECH) instead of the scheme's."""
    m = pal[mode]
    if surfaces is None:
        card = "#e8e8eb" if mode == "light" else "#1a1a1d"
        pick = _blend(card, pal["accent"], 0.20 if mode == "light" else 0.34)
        surfaces = dict(card=card, pick=pick,
                        quiet="#dededf" if mode == "light" else m["raised"],
                        soft="#ffffff" if mode == "light" else m["hover"])
    return {**surfaces, **NET[mode], **GRAMMAR[mode], "page": m["bg"], "fg": m["fg"], "muted": m["muted"],
            "ring": m["title"]}
