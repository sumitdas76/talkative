"""
Settings > Speech (2026-11-28; PROJECT_CHECKS "Feature 2026-11-28" piece 2,
mock-up v10): where the voice becomes text. Mixed into
settings_window._SettingsWindow, so `self` is the Settings window.

Easy shows two choices, Online and On this PC. Expert adds the language
list, which key Online uses (Talkative's shared key, the user's own free
Groq key, or their own Sarvam key for Indian English), how Hindi is
written, and the local model cards. Going back to Easy keeps the Expert
choices and says so (user's decision). The right-hand column has the
step-by-step guide for whichever own key is picked, with its key box.

What acts at once and what waits for Save: the key choice and checked
keys act at once (as the own Groq key block did on General); Online /
On this PC, the language and the Hindi style are saved with Save and
apply. The model cards act at once, as they always did.

Keys: pasted or picked up from the clipboard while a guide is open (only
a value matching that service's key pattern; nothing else is kept or
logged), checked live, then stored DPAPI-encrypted (secret_store.py).
"""

import base64
import io
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from . import config, error_toast, grammar_engine, groq_direct, guide_images, languages, model_manager, sarvam_direct, secret_store, settings, updater

APP_NAME = "Talkative"

# Text width in the left column, and the Instructions column's width.
_LEFT_WRAP = 520
_INSTR_W = 380
# The three English-ish entries get their own radio; the rest of
# languages.IDS go in the "Another language" list.
_MAIN_LANGS = ("us_english", "indian_english", "hindi")

_CLOUD_EASY = "Free, fast and accurate, with grammar clean-up. Needs internet."
_CLOUD_EXPERT = "Fast and accurate. Needs internet."

# Hindi styles (config.HINDI_STYLE), each with how one sentence comes out.
_HINDI_STYLES = [
    ("translit", "Hindi in English letters", "kal ki meeting 3 baje hai"),
    ("transcribe", "Hindi script", "कल की मीटिंग 3 बजे है"),
    ("codemix", "Hindi script, English words in English", "कल की meeting 3 बजे है"),
    ("translate", "Translate to English", "Tomorrow's meeting is at 3."),
]

# The key guides. Each step: a heading and its lines, where a line is
# ("text", s), ("muted", s), ("link", label, url) or ("img", name, width).
_GUIDES = {
    "groq": {
        "title": "Get your free Groq key",
        "saved_title": "Your Groq key",
        "steps": [
            ("Sign up at Groq with your Google account", [
                ("muted", "Click Continue with Google and pick your account. It's free. "
                          "Don't add a card: the free plan is plenty for dictation."),
                ("link", "Open Groq sign-up", "https://console.groq.com/keys"),
                ("img", "groq_signup", 220),
            ]),
            ("Click Create API Key", [
                ("muted", "On the API keys page, the button is at the top right."),
                ("link", "Open the API keys page", "https://console.groq.com/keys"),
                ("img", "groq_create_button", 196),
            ]),
            ("Name it and click Submit", [
                ("muted", "Type Talkative as the display name and leave No expiration. "
                          "Groq may check you're human for a second first."),
                ("img", "groq_create_box", 320),
            ]),
            ("Copy the key", [
                ("muted", "It starts with gsk_. Groq shows it only once."),
                ("muted", f"{APP_NAME} notices the copied key and fills it in below while "
                          "this page is open. Or paste it yourself."),
            ]),
        ],
        "notes": [],
        "key_label": "Your Groq key",
        "prefix": "gsk_",
        "checking": "Checking with Groq…",
    },
    "sarvam": {
        "title": "Get your Sarvam key",
        "saved_title": "Your Sarvam key",
        "steps": [
            ("Sign up at Sarvam with your Google account", [
                ("muted", "Click Continue with Google and pick your account. New accounts "
                          "get Rs 100 of free credit, about 3 hours of speech. No card needed."),
                ("link", "Open Sarvam sign-up", "https://dashboard.sarvam.ai"),
            ]),
            ("Click Create API Key", [
                ("muted", "On the API keys page, the button is at the top right."),
                ("link", "Open the API keys page", "https://indus.sarvam.ai/key-management"),
                ("img", "sarvam_create_button", 278),
            ]),
            ("Name it and click Create key", [
                ("muted", "Type Talkative as the name."),
                ("img", "sarvam_create_box", 280),
            ]),
            ("Copy the key", [
                ("muted", "It starts with sk_. Sarvam shows it only once."),
                ("muted", f"{APP_NAME} notices the copied key and fills it in below while "
                          "this page is open. Or paste it yourself."),
            ]),
            ("Turn off data retention", [
                ("muted", "Sarvam keeps API data until you set a period. In Sarvam's "
                          "dashboard open Settings, then Workspace, then Data policy, "
                          "and pick No retention (0 days)."),
                ("link", "Open Sarvam's dashboard", "https://dashboard.sarvam.ai"),
            ]),
        ],
        "notes": [
            ("link", "See your credit and keys at sarvam.ai",
             "https://indus.sarvam.ai/key-management"),
        ],
        "key_label": "Your Sarvam key",
        "prefix": "sk_",
        "checking": "Checking with Sarvam…",
    },
}
_MODULES = {"groq": groq_direct, "sarvam": sarvam_direct}


def _lang_group(service):
    """The language radio a speech_service id belongs to."""
    return service if service in _MAIN_LANGS else "other"


def _card_title_row(parent):
    """A model card's first line, one fixed height in every card (a radio,
    or a title and a switch), so the lines under it match across cards."""
    row = ttk.Frame(parent, style="CardBody.TFrame")
    row.pack(fill="x")
    # A strut sets the height; the row still grows to fit its text.
    ttk.Frame(row, style="CardBody.TFrame", width=1, height=26).pack(side="left")
    return row


def _card_points(parent, lines):
    """Short bullet lines for a model card: a frame of '•' + text rows,
    the text wrapping under itself rather than under the bullet."""
    box = ttk.Frame(parent, style="CardBody.TFrame")
    box.columnconfigure(1, weight=1)
    for row, line in enumerate(lines):
        ttk.Label(box, text="•", style="CardMuted.TLabel").grid(
            row=row, column=0, sticky="nw", padx=(0, 6))
        ttk.Label(box, text=line, style="CardMuted.TLabel", wraplength=185).grid(
            row=row, column=1, sticky="w")
    return box


def _check(name, candidate):
    """(saved blob or None, message): the live check, then the encrypted
    save. Runs on a worker thread; never raises."""
    if name == "groq":
        reason = groq_direct.check_key(candidate)
    else:
        state, message = sarvam_direct.check_key(candidate)
        reason = None if state == sarvam_direct.OK else message
    if reason:
        return None, reason
    try:
        blob = secret_store.protect(candidate)
    except Exception:
        return None, "Couldn't store the key safely on this PC."
    # Saved here, not on the Tk thread: closing Settings before the check
    # answered used to lose a key that had passed (neutral QA 2026-11-23).
    if name == "groq":
        config.GROQ_KEY_DPAPI = blob
        config.USE_OWN_GROQ_KEY = True
        settings.save({"groq_key_dpapi": blob, "use_own_groq_key": True})
    else:
        config.SARVAM_KEY_DPAPI = blob
        config.USE_SARVAM_KEY = True
        settings.save({"sarvam_key_dpapi": blob, "use_sarvam_key": True})
    return blob, "Key works. Your dictations now use it."


class SpeechTab:
    """The Speech page's builders and handlers (see the module docstring)."""

    # ---------------- layout ----------------

    def _tab_speech(self, f):
        self._local_error = []
        self._packs = {}          # widget -> pack options, for _show()
        self._guide_photos = []   # PhotoImages must outlive the build
        self.var_ui = tk.StringVar(
            value=config.SPEECH_UI if config.SPEECH_UI in ("easy", "expert") else "easy")
        self.var_processing = tk.StringVar(value=config.PROCESSING_MODE)
        self.var_speech_service = tk.StringVar(value=config.SPEECH_SERVICE)
        self.var_engine = tk.StringVar(
            value="cloud" if config.PROCESSING_MODE == "cloud" else "local")
        self.var_lang = tk.StringVar(value=_lang_group(config.SPEECH_SERVICE))
        self.var_hindi_style = tk.StringVar(
            value=config.HINDI_STYLE if config.HINDI_STYLE in languages.HINDI_STYLES
            else "translit")
        self.var_key_choice = tk.StringVar(value=self._service_now(config.SPEECH_SERVICE))

        # Easy / Expert, on the page title's line.
        seg = ttk.Frame(self._title_rows["Speech"], style="Seg.TFrame", padding=3)
        seg.pack(side="right", anchor="s", pady=(0, 2))
        self.ui_buttons = {}
        for text, value in (("Easy", "easy"), ("Expert", "expert")):
            b = ttk.Radiobutton(seg, text=text, value=value, variable=self.var_ui,
                                style="Seg.Toolbutton", command=self._ui_changed)
            b.pack(side="left", padx=1)
            self.ui_buttons[value] = b
        ttk.Label(f, text="Where your voice is turned into text.",
                  style="CanvasMuted.TLabel").pack(anchor="w", pady=(0, 10))

        cols = ttk.Frame(f, style="Canvas.TFrame")
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(1, weight=1)
        left = ttk.Frame(cols, style="Canvas.TFrame")
        left.grid(row=0, column=0, sticky="nw", padx=(0, 20))
        right = ttk.Frame(cols, style="Canvas.TFrame")
        right.grid(row=0, column=1, sticky="new")
        self._wide_columns.append((right, 14))
        ttk.Frame(right, style="Canvas.TFrame", width=_INSTR_W, height=1).pack(side="bottom")

        self._build_online_card(left)
        self._build_local_card(left)
        self._build_instructions(right)
        self._render_speech()
        self.root.after(1000, self._watch_clipboard)

    def _card(self, parent, first=False):
        card = ttk.Frame(parent, style="Section.TFrame", padding=(16, 10, 16, 12))
        card.pack(fill="x", pady=(0 if first else 10, 0))
        return card

    def _show(self, widget, on, **opts):
        """Pack `widget` (with the options it was first shown with) or hide it."""
        if opts:
            self._packs[widget] = opts
        if on:
            if not widget.winfo_manager():
                widget.pack(**self._packs.get(widget, {"anchor": "w", "fill": "x"}))
        elif widget.winfo_manager():
            widget.pack_forget()
            # Tk keeps a frame at its last size when its last child goes,
            # which left the hidden section's height as a gap.
            parent = widget.master
            if not parent.pack_slaves() and not parent.grid_slaves():
                parent.configure(width=1, height=1)

    def _slot(self, parent, style=None, **opts):
        """An always-packed frame holding one widget that comes and goes,
        so its place in the column never changes."""
        slot = ttk.Frame(parent, style=style) if style else ttk.Frame(parent)
        slot.pack(**({"anchor": "w", "fill": "x"} | opts))
        return slot

    def _choice(self, parent, text, var, value, command, desc=None, pady=1):
        """A radio with an optional muted line under it, lined up with its text."""
        box = ttk.Frame(parent)
        box.pack(anchor="w", fill="x", pady=pady)
        radio = ttk.Radiobutton(box, text=text, variable=var, value=value, command=command)
        radio.pack(anchor="w")
        label = None
        if desc is not None:
            label = ttk.Label(box, text=desc, style="Muted.TLabel",
                              wraplength=_LEFT_WRAP - 60, justify="left")
            label.pack(anchor="w", padx=(24, 0))
        return box, radio, label

    def _build_online_card(self, parent):
        card = self._card(parent, first=True)
        self.cloud_radio = ttk.Radiobutton(
            card, text="Online", variable=self.var_engine, value="cloud",
            style="Head.TRadiobutton", command=self._engine_changed)
        self.cloud_radio.pack(anchor="w")
        self.cloud_desc = ttk.Label(card, text="", style="Muted.TLabel",
                                    wraplength=_LEFT_WRAP, justify="left")
        self.cloud_desc.pack(anchor="w", padx=(24, 0))

        # Easy: what Expert has set, if anything.
        slot = self._slot(card)
        self.easy_cloud_note = ttk.Frame(slot, padding=(24, 6, 0, 0))
        self.easy_cloud_text = ttk.Label(self.easy_cloud_note, text="",
                                         wraplength=_LEFT_WRAP - 24, justify="left")
        self.easy_cloud_text.pack(anchor="w")
        self._link_label(self.easy_cloud_note, "Change in Expert mode",
                         self._go_expert).pack(anchor="w")

        # Expert: language, service, Hindi style.
        slot = self._slot(card)
        self.cloud_details = ttk.Frame(slot, padding=(24, 8, 0, 0))
        d = self.cloud_details
        ttk.Label(d, text="LANGUAGE", style="Cap.TLabel").pack(anchor="w", pady=(0, 2))
        self._choice(d, "English", self.var_lang, "us_english", self._lang_changed)
        self._choice(d, "Indian English", self.var_lang, "indian_english",
                     self._lang_changed, "Tuned for Indian accents.")
        self._choice(d, "Hindi and Hinglish", self.var_lang, "hindi", self._lang_changed,
                     "Needs your own Sarvam key. Written in English letters, Hindi "
                     "script, or translated to English.")
        other = ttk.Frame(d)
        other.pack(anchor="w", fill="x", pady=1)
        ttk.Radiobutton(other, text="Another language:", variable=self.var_lang,
                        value="other", command=self._lang_changed).pack(side="left")
        self._other_ids = [i for i in languages.IDS if i not in _MAIN_LANGS]
        self.other_combo = ttk.Combobox(
            other, values=[languages.LABELS[i] for i in self._other_ids],
            state="readonly", width=16)
        start = config.SPEECH_SERVICE if config.SPEECH_SERVICE in self._other_ids \
            else self._other_ids[0]
        self.other_combo.set(languages.LABELS[start])
        self.other_combo.pack(side="left", padx=(6, 0))
        self.other_combo.bind("<<ComboboxSelected>>", self._other_picked)

        slot = self._slot(d, pady=(10, 0))
        self.svc_frame = ttk.Frame(slot)
        ttk.Label(self.svc_frame, text="SERVICE", style="Cap.TLabel").pack(
            anchor="w", pady=(0, 2))
        _, _, self.shared_desc = self._choice(
            self.svc_frame, "Shared free key", self.var_key_choice, "shared",
            self._key_choice_changed, "")
        self._choice(self.svc_frame, "Your own free Groq key", self.var_key_choice, "own",
                     self._key_choice_changed,
                     "Free. Your own daily limit, and your audio goes straight to Groq.")
        slot = self._slot(self.svc_frame)
        self.sarvam_choice = ttk.Frame(slot)
        row = ttk.Frame(self.sarvam_choice)
        row.pack(anchor="w")
        ttk.Radiobutton(row, text="Your own Sarvam key", variable=self.var_key_choice,
                        value="sarvam", command=self._key_choice_changed).pack(side="left")
        ttk.Label(row, text="Most accurate", style="Badge.TLabel").pack(side="left", padx=(8, 0))
        ttk.Label(self.sarvam_choice, style="Muted.TLabel", wraplength=_LEFT_WRAP - 60,
                  justify="left",
                  text="Best for Indian voices and Indian names. Rs 100 free credit "
                       "(about 3 hours of speech), then about Rs 30 an hour plus GST.",
                  ).pack(anchor="w", padx=(24, 0))

        slot = self._slot(d, pady=(10, 0))
        self.hindi_frame = ttk.Frame(slot)
        ttk.Label(self.hindi_frame, text="WRITE IT AS", style="Cap.TLabel").pack(
            anchor="w", pady=(0, 2))
        for value, label, example in _HINDI_STYLES:
            self._choice(self.hindi_frame, label, self.var_hindi_style, value,
                         self._render_speech, example)

        self.fallback_note = ttk.Label(d, text="", style="Muted.TLabel",
                                       wraplength=_LEFT_WRAP - 24, justify="left")
        self.fallback_note.pack(anchor="w", pady=(10, 0))

    def _build_local_card(self, parent):
        card = self._card(parent)
        self.local_radio = ttk.Radiobutton(
            card, text="On this PC", variable=self.var_engine, value="local",
            style="Head.TRadiobutton", command=self._engine_changed)
        self.local_radio.pack(anchor="w")
        ttk.Label(card, text="Fully offline. Nothing leaves this PC.",
                  style="Muted.TLabel", wraplength=_LEFT_WRAP).pack(anchor="w", padx=(24, 0))

        slot = self._slot(card)
        self.local_status_row = ttk.Frame(slot, padding=(24, 6, 0, 0))
        self.local_status = ttk.Label(self.local_status_row, text="",
                                      wraplength=_LEFT_WRAP - 150, justify="left")
        self.local_status.pack(side="left")
        self.easy_dl_btn = ttk.Button(self.local_status_row, text="Download",
                                      style="Accent.TButton", command=self._easy_download)
        self._packs[self.easy_dl_btn] = {"side": "left", "padx": (12, 0)}

        slot = self._slot(card)
        self.easy_local_note = ttk.Frame(slot, padding=(24, 6, 0, 0))
        self.easy_local_text = ttk.Label(self.easy_local_note, text="",
                                         wraplength=_LEFT_WRAP - 24, justify="left")
        self.easy_local_text.pack(anchor="w")
        self._link_label(self.easy_local_note, "Change in Expert mode",
                         self._go_expert).pack(anchor="w")

        slot = self._slot(card)
        self.local_details = ttk.Frame(slot, padding=(24, 8, 0, 0))
        self._local_head = ttk.Frame(self.local_details)
        self._local_head.pack(fill="x")
        models = ttk.Frame(self.local_details)
        models.pack(fill="x")
        self._build_models(models)

    def _link_label(self, parent, text, command):
        link = ttk.Label(parent, text=text, cursor="hand2", foreground=self._link,
                         takefocus=True)
        for seq in ("<Button-1>", "<Return>", "<space>"):
            link.bind(seq, lambda e: command())
        self._links = getattr(self, "_links", []) + [link]
        return link

    # ---------------- instructions column ----------------

    def _build_instructions(self, parent):
        ttk.Label(parent, text="Instructions", style="InstrTitle.TLabel").pack(
            anchor="w", pady=(2, 8))
        slot = self._slot(parent, style="Canvas.TFrame")
        self.instr_none = ttk.Frame(slot, style="Section.TFrame", padding=(18, 14))
        self.instr_none_text = ttk.Label(self.instr_none, text="", style="Muted.TLabel",
                                         wraplength=_INSTR_W - 40, justify="left")
        self.instr_none_text.pack(anchor="w")
        self._guides = {}
        for name in ("groq", "sarvam"):
            slot = self._slot(parent, style="Canvas.TFrame")
            self._guides[name] = self._build_guide(slot, name)

    def _picture(self, name, width):
        img = Image.open(io.BytesIO(base64.b64decode(guide_images.IMAGES[name])))
        width = min(width, _INSTR_W - 80)
        if img.width != width:
            img = img.resize((width, round(img.height * width / img.width)), Image.LANCZOS)
        photo = ImageTk.PhotoImage(img)
        self._guide_photos.append(photo)
        return photo

    def _guide_lines(self, parent, lines, wrap):
        for line in lines:
            kind = line[0]
            if kind in ("text", "muted"):
                ttk.Label(parent, text=line[1], wraplength=wrap, justify="left",
                          style="Muted.TLabel" if kind == "muted" else "TLabel",
                          ).pack(anchor="w", pady=(0, 4))
            elif kind == "link":
                url = line[2]
                ttk.Button(parent, text=line[1],
                           command=lambda u=url: webbrowser.open(u)).pack(anchor="w", pady=(0, 6))
            elif kind == "img":
                frame = ttk.Frame(parent, style="Shot.TFrame", padding=1)
                frame.pack(anchor="w", pady=(0, 8))
                ttk.Label(frame, image=self._picture(line[1], line[2]), padding=0).pack()

    def _build_guide(self, parent, name):
        spec = _GUIDES[name]
        box = ttk.Frame(parent, style="Section.TFrame", padding=(18, 14, 18, 16))
        g = {"box": box, "name": name}
        g["title"] = ttk.Label(box, text=spec["title"], style="Section.TLabel",
                               wraplength=_INSTR_W - 40)
        g["title"].pack(anchor="w", pady=(0, 10))

        # The steps as a carousel (user, 2026-11-28): one step and its
        # screenshot at a time, Back / dots / Next underneath. Every slide
        # sits in the same grid cell, so the area keeps the tallest slide's
        # height and the window doesn't jump while paging.
        g["steps"] = steps = ttk.Frame(box)
        steps.pack(anchor="w", fill="x")
        stage = ttk.Frame(steps)
        stage.pack(anchor="w", fill="x")
        stage.columnconfigure(0, weight=1)
        stage.rowconfigure(0, weight=1)
        count = len(spec["steps"])
        g["slides"], g["index"] = [], 0
        for i, (heading, lines) in enumerate(spec["steps"]):
            slide = ttk.Frame(stage)
            slide.grid(row=0, column=0, sticky="nsew")
            top = ttk.Frame(slide)
            top.pack(anchor="w", fill="x", pady=(0, 6))
            ttk.Label(top, text=f"STEP {i + 1} OF {count}", style="Cap.TLabel").pack(
                side="left", anchor="center")
            ttk.Label(slide, text=heading, style="Sub.TLabel", wraplength=_INSTR_W - 40,
                      justify="left").pack(anchor="w", pady=(0, 4))
            self._guide_lines(slide, lines, _INSTR_W - 40)
            g["slides"].append(slide)
        # Pin the stage to the biggest slide before hiding all but one, so
        # the window doesn't jump while paging.
        stage.update_idletasks()
        stage.rowconfigure(0, weight=1,
                           minsize=max(s.winfo_reqheight() for s in g["slides"]))
        stage.columnconfigure(0, weight=1,
                              minsize=max(s.winfo_reqwidth() for s in g["slides"]))

        nav = ttk.Frame(steps)
        nav.pack(fill="x", pady=(8, 10))
        g["back"] = ttk.Button(nav, text="‹ Back", width=8,
                               command=lambda n=name: self._guide_go(n, -1))
        g["back"].pack(side="left")
        g["next"] = ttk.Button(nav, text="Next ›", width=8, style="Accent.TButton",
                               command=lambda n=name: self._guide_go(n, +1))
        g["next"].pack(side="right")
        dots = ttk.Frame(nav)
        dots.pack(side="left", expand=True)
        g["dots"] = []
        for i in range(count):
            d = ttk.Label(dots, text="●", style="Dot.TLabel", cursor="hand2", padding=(3, 0))
            d.pack(side="left")
            d.bind("<Button-1>", lambda e, n=name, i=i: self._guide_show(n, i))
            g["dots"].append(d)
        self._guide_show(name, 0, g)

        # The key box: entry + Paste + Check and use, or "in use" + Remove.
        g["entry_row"] = entry_row = ttk.Frame(box)
        entry_row.pack(anchor="w", fill="x", pady=(4, 0))
        ttk.Label(entry_row, text=spec["key_label"]).pack(anchor="w")
        line = ttk.Frame(entry_row)
        line.pack(anchor="w", pady=(2, 0))
        g["var"] = tk.StringVar()
        g["entry"] = ttk.Entry(line, textvariable=g["var"], show="•", width=22)
        g["entry"].pack(side="left", padx=(0, 6))
        g["entry"].bind("<Return>", lambda e, n=name: self._check_key(n))
        ttk.Button(line, text="Paste", command=lambda n=name: self._paste_key(n)).pack(
            side="left", padx=(0, 6))
        g["check"] = ttk.Button(entry_row, text="Check and use", style="Accent.TButton",
                                command=lambda n=name: self._check_key(n))
        g["check"].pack(anchor="w", pady=(6, 0))

        g["saved_row"] = saved_row = ttk.Frame(box)
        g["left"] = ttk.Label(saved_row, text="", wraplength=_INSTR_W - 40, justify="left")
        g["left"].pack(anchor="w")
        ttk.Button(saved_row, text="Remove key",
                   command=lambda n=name: self._remove_key(n)).pack(anchor="w", pady=(6, 0))

        g["status"] = ttk.Label(box, text="", wraplength=_INSTR_W - 40, justify="left")
        g["status"].pack(anchor="w", pady=(6, 0))
        if spec["notes"]:
            notes = ttk.Frame(box)
            notes.pack(anchor="w", fill="x", pady=(8, 0))
            self._guide_lines(notes, spec["notes"], _INSTR_W - 40)
        g["result"] = []   # (blob or None, message) from the check thread
        return g

    def _guide_show(self, name, index, g=None):
        g = g or self._guides[name]
        last = len(g["slides"]) - 1
        g["index"] = index = max(0, min(index, last))
        for i, slide in enumerate(g["slides"]):
            if i == index:
                slide.grid()
            else:
                slide.grid_remove()
        g["back"].state(["disabled"] if index == 0 else ["!disabled"])
        g["next"].state(["disabled"] if index == last else ["!disabled"])
        for i, d in enumerate(g["dots"]):
            d.configure(style="DotOn.TLabel" if i == index else "Dot.TLabel")

    def _guide_go(self, name, step):
        self._guide_show(name, self._guides[name]["index"] + step)

    # ---------------- state ----------------

    def _service_now(self, service):
        """Which service radio matches what's in force for `service`."""
        if service == "indian_english" and sarvam_direct.active():
            return "sarvam"
        if groq_direct.active():
            return "own"
        return "shared"

    def _ui_changed(self):
        # Only how the page looks: saved at once, nothing else changes.
        config.SPEECH_UI = self.var_ui.get()
        settings.save({"speech_ui": config.SPEECH_UI})
        self._render_speech()

    def _go_expert(self):
        self.var_ui.set("expert")
        self._ui_changed()

    def _engine_changed(self):
        self.var_processing.set("local" if self.var_engine.get() == "local" else "cloud")
        self._render_speech()

    def _lang_changed(self):
        lang = self.var_lang.get()
        if lang == "other":
            label = self.other_combo.get()
            lang = next((i for i in self._other_ids if languages.LABELS[i] == label),
                        self._other_ids[0])
        self.var_speech_service.set(lang)
        # Picking a language picks Online (Local is English only).
        self.var_engine.set("cloud")
        self.var_processing.set("cloud")
        choice = self.var_key_choice.get()
        if lang == "indian_english" and sarvam_direct.active():
            self.var_key_choice.set("sarvam")
        elif lang != "indian_english" and choice == "sarvam":
            self.var_key_choice.set("own" if groq_direct.active() else "shared")
        self._render_speech()

    def _other_picked(self, _event=None):
        self.other_combo.selection_clear()
        self.var_lang.set("other")
        self._lang_changed()

    def _key_choice_changed(self):
        """Acts at once. A saved key is kept when another choice is picked:
        people swap between keys to have enough for the day."""
        choice = self.var_key_choice.get()
        own = {"shared": False, "own": True}.get(choice, config.USE_OWN_GROQ_KEY)
        use_sarvam = choice == "sarvam"
        config.USE_OWN_GROQ_KEY, config.USE_SARVAM_KEY = own, use_sarvam
        settings.save({"use_own_groq_key": own, "use_sarvam_key": use_sarvam})
        status = ""
        if choice == "own" and groq_direct.saved():
            status = "Your Groq key is in use."
        elif choice == "sarvam" and sarvam_direct.saved():
            status = "Your Sarvam key is in use for Indian English."
        elif choice == "shared" and (groq_direct.saved() or sarvam_direct.saved()):
            status = "Using the shared key. Your own key is kept: pick it again to switch back."
        self.shared_desc_status = status
        self._render_speech()

    def _expert_note(self):
        """'Using Indian English with your own Sarvam key (set in Expert
        mode).' for Easy, or "" when Expert changed nothing."""
        if self.var_engine.get() == "local":
            bits = []
            tier = model_manager.tier_for_size(config.MODEL_SIZE) or "fast"
            if config.MODEL_SIZE != model_manager.default_size():
                bits.append(f"the {model_manager.MODELS[tier]['label']} voice model")
            if config.ENABLE_GRAMMAR_ENGINE and grammar_engine.is_installed():
                bits.append("Optimize Narration")
            return f"Using {' and '.join(bits)} (set in Expert mode)." if bits else ""
        bits = []
        service = self.var_speech_service.get()
        if service == "indian_english":
            bits.append("Indian English")
        elif service == "hindi":
            bits.append("Hindi and Hinglish")
        elif service != "us_english":
            bits.append(languages.LABELS.get(service, service))
        choice = self.var_key_choice.get()
        if service == "hindi" or (choice == "sarvam" and service == "indian_english"):
            bits.append("your own Sarvam key")
        elif choice == "own":
            bits.append("your own Groq key")
        return f"Using {' with '.join(bits)} (set in Expert mode)." if bits else ""

    def _build_local_lang(self, parent):
        """Local's language: English, or with Best also Italian, Portuguese
        or Dutch (languages.LOCAL_PARAKEET). Same setting as Online's
        language (speech_service), saved with Save."""
        row = ttk.Frame(parent)
        row.pack(side="right")
        ttk.Label(row, text="Language", style="Muted.TLabel").pack(side="left")
        self._local_lang_ids = ["us_english", *languages.LOCAL_PARAKEET]
        self.local_lang_combo = ttk.Combobox(
            row, state="readonly", width=12,
            values=["English"] + [languages.LABELS[i] for i in languages.LOCAL_PARAKEET])
        self.local_lang_combo.pack(side="left", padx=(8, 0))
        self.local_lang_combo.bind("<<ComboboxSelected>>", self._local_lang_picked)
        # Gridded under the voice cards by _build_models.
        self.local_lang_note = ttk.Label(parent.master, text="", style="Muted.TLabel")
        self._local_lang_state = None

    def _render_local_lang(self):
        best = model_manager.engine(config.MODEL_SIZE) == "sherpa"
        service = self.var_speech_service.get()
        if not best:
            label, state = "English", "disabled"
            note = "Best also takes Italian, Portuguese and Dutch."
        else:
            label = (languages.LABELS[service] if service in languages.LOCAL_PARAKEET
                     else "English")
            state = "readonly"
            note = ("" if languages.local_ok(service) else
                    "Other languages are Online only, so Local types English.")
        key = (label, state, note)
        if key == self._local_lang_state:
            return
        self._local_lang_state = key
        self.local_lang_combo.set(label)
        self.local_lang_combo.config(state=state)
        self.local_lang_note.config(text=note)

    def _local_lang_picked(self, _event=None):
        self.local_lang_combo.selection_clear()
        i = self.local_lang_combo.current()
        lang = self._local_lang_ids[i] if i >= 0 else "us_english"
        if lang == "us_english":
            if self.var_speech_service.get() not in languages.LOCAL_ENGLISH:
                self.var_speech_service.set("us_english")
                self.var_lang.set("us_english")
        else:
            self.var_speech_service.set(lang)
            self.var_lang.set("other")
            self.other_combo.set(languages.LABELS[lang])
        self._local_lang_state = None
        self._render_speech()

    def _speech_widest(self):
        """The Speech page's width in its widest view (Expert, On this PC:
        the model cards), measured before the window shows; the current
        view is put back, nothing is saved. Only that view is drawn (the
        other three are narrower): about 0.2 s, while the window is hidden."""
        ui, engine = self.var_ui.get(), self.var_engine.get()
        self.var_ui.set("expert")
        self.var_engine.set("local")
        self._render_speech()
        self.root.update_idletasks()
        widest = self._pages["Speech"].winfo_reqwidth()
        self.var_ui.set(ui)
        self.var_engine.set(engine)
        self._render_speech()
        return widest

    def _render_speech(self):
        expert = self.var_ui.get() == "expert"
        cloud = self.var_engine.get() == "cloud"
        lang = self.var_lang.get()
        service = self.var_speech_service.get()
        hindi = lang == "hindi"
        choice = self.var_key_choice.get()

        self.cloud_desc.config(text=_CLOUD_EXPERT if expert else _CLOUD_EASY)
        note = "" if expert else self._expert_note()
        self.easy_cloud_text.config(text=note)
        self._show(self.easy_cloud_note, bool(note) and cloud)
        self.easy_local_text.config(text=note)
        self._show(self.easy_local_note, bool(note) and not cloud)
        self._show(self.cloud_details, expert and cloud)
        self._show(self.local_details, expert and not cloud)
        self._show(self.svc_frame, not hindi)
        self._show(self.sarvam_choice, service == "indian_english")
        self._show(self.hindi_frame, hindi)
        self.shared_desc.config(
            text="Free. Good with Indian accents; names come out right when they are "
                 "on screen or in your Personal Dictionary."
            if service == "indian_english" else
            "Free. The daily limit is shared by everyone who uses Talkative.")
        self.fallback_note.config(
            text="Hindi always goes to Sarvam. If Sarvam can't take a dictation, nothing "
                 "is typed and the tray menu offers Retry." if hindi else
            "If your own key stops working or its credit runs out, the shared free key "
            "is used instead.")

        show = {
            "groq": expert and cloud and not hindi and choice == "own",
            "sarvam": expert and cloud and (
                hindi or (service == "indian_english" and choice == "sarvam")),
        }
        for name, g in self._guides.items():
            self._show(g["box"], show[name])
            self._render_guide(name)
        if expert:
            text = ('Pick "Your own free Groq key", "Your own Sarvam key" or Hindi and '
                    "Hinglish, and the steps to get a key appear here.")
            if not cloud:
                text = ("Pick a voice model on the left and download it. Optimize "
                        "Narration is optional: most dictations don't need it.")
        else:
            from .keynames import friendly
            key = " + ".join(friendly(k) for k in config.HOTKEY) or "your hotkey"
            text = (f"Nothing to set up. Hold {key}, speak, and let go. For other "
                    "languages, your own keys and more models, switch to Expert.")
        self.instr_none_text.config(text=text)
        self._show(self.instr_none, not any(show.values()))
        self._render_local_download()
        self._render_local_lang()
        if getattr(self, "page", None) in getattr(self, "_pages", {}):
            self._fit_scroll()
            # Expert's model cards make the page wider than Easy's, which
            # _place_on_screen measured: stack the Instructions column under
            # the choices once the window outgrows the screen (1366 wide).
            self.root.update_idletasks()
            try:
                left, _, right, _ = error_toast._work_area(
                    self.root.winfo_rootx() + 20, self.root.winfo_rooty() + 20)
            except Exception:
                left, right = 0, self.root.winfo_screenwidth()
            if self.root.winfo_reqwidth() + 16 > right - left:
                self._stack_general()
                self._fit_scroll()

    def _render_guide(self, name, status=None):
        g = self._guides[name]
        if status is not None:
            g["status"].config(text=status)
        saved = _MODULES[name].saved()
        spec = _GUIDES[name]
        g["title"].config(text=spec["saved_title"] if saved else spec["title"])
        # The steps are for getting a key; with one in use they're noise.
        self._show(g["steps"], not saved, anchor="w", fill="x")
        self._show(g["entry_row"], not saved, anchor="w", fill="x", pady=(4, 0))
        if saved:
            text = "Using your key."
            if name == "groq":
                left = groq_direct.left_today.get(groq_direct.STT_MODEL)
                if left is not None:
                    text += f" About {left:,} transcriptions left today."
            g["left"].config(text=text)
        self._show(g["saved_row"], saved, anchor="w", fill="x", before=g["status"])

    # ---------------- keys ----------------

    def _visible_guide(self):
        for name, g in self._guides.items():
            if g["box"].winfo_manager() and not _MODULES[name].saved():
                return name
        return None

    def _clipboard_key(self, name):
        try:
            text = self.root.clipboard_get().strip()
        except tk.TclError:
            return ""
        return text if _MODULES[name].valid_format(text) else ""

    def _watch_clipboard(self):
        """Once a second, only while a guide waits for a key: a copied key
        that matches that service's pattern fills the box. Nothing else
        read from the clipboard is kept."""
        try:
            if not self.root.winfo_exists():
                return
        except tk.TclError:
            return
        name = self._visible_guide()
        if name and self.page == "Speech":
            g = self._guides[name]
            found = self._clipboard_key(name)
            if found and g["var"].get().strip() != found:
                g["var"].set(found)
                self._render_guide(name, "Found your key on the clipboard. "
                                         "Click Check and use.")
        self.root.after(1000, self._watch_clipboard)

    def _paste_key(self, name):
        found = self._clipboard_key(name)
        if found:
            self._guides[name]["var"].set(found)
            self._render_guide(name, "Pasted. Click Check and use.")
        else:
            prefix = _GUIDES[name]["prefix"]
            self._render_guide(name, f"The clipboard doesn't hold a key that starts "
                                     f"with {prefix}. Copy it again.")

    def _check_key(self, name):
        g = self._guides[name]
        candidate = g["var"].get().strip()
        if not candidate:
            self._render_guide(name, "Paste your key first.")
            return
        g["check"].state(["disabled"])
        self._render_guide(name, _GUIDES[name]["checking"])
        threading.Thread(target=lambda: g["result"].append(_check(name, candidate)),
                         daemon=True).start()
        self.root.after(150, lambda: self._poll_key(name))

    def _poll_key(self, name):
        try:
            if not self.root.winfo_exists():
                return
        except tk.TclError:
            return   # Settings closed meanwhile; a good key was saved anyway
        g = self._guides[name]
        if not g["result"]:
            self.root.after(150, lambda: self._poll_key(name))
            return
        blob, message = g["result"].pop()
        g["check"].state(["!disabled"])
        if blob:
            g["var"].set("")
            if name == "groq" and self.var_key_choice.get() == "shared":
                self.var_key_choice.set("own")
            if name == "sarvam" and self.var_speech_service.get() == "indian_english":
                self.var_key_choice.set("sarvam")
        self._render_guide(name, message)
        self._render_speech()

    def _remove_key(self, name):
        if name == "groq":
            config.GROQ_KEY_DPAPI = ""
            settings.save({"groq_key_dpapi": ""})
            groq_direct.left_today.clear()
            if self.var_key_choice.get() == "own":
                self.var_key_choice.set("shared")
        else:
            config.SARVAM_KEY_DPAPI = ""
            settings.save({"sarvam_key_dpapi": ""})
            if self.var_key_choice.get() == "sarvam":
                self.var_key_choice.set("shared")
        self._render_guide(name, "Key removed. The shared key is used again."
                           if name == "groq" or self.var_lang.get() != "hindi"
                           else "Key removed. Hindi needs a Sarvam key.")
        self._render_speech()

    # ---------------- Save ----------------

    def _speech_values(self, values):
        """Add the Speech page's Save-time values to `values`. Hindi without
        a saved Sarvam key can't work, so the previous language is kept."""
        service = self.var_speech_service.get()
        if service in languages.SARVAM_ONLY and not sarvam_direct.saved():
            messagebox.showwarning(
                APP_NAME, "Hindi and Hinglish need your own Sarvam key. Add it under "
                          "Instructions on the Speech page first. Your previous language "
                          "is kept.", parent=self.root)
            service = config.SPEECH_SERVICE if config.SPEECH_SERVICE not in \
                languages.SARVAM_ONLY else "us_english"
            self.var_speech_service.set(service)
            self.var_lang.set(_lang_group(service))
            self._render_speech()
        values["processing_mode"] = self.var_processing.get()
        values["speech_service"] = service
        values["hindi_style"] = self.var_hindi_style.get()

    # ---------------- Local: what the chosen model still needs ----------------

    def _local_need_text(self):
        """What Local still needs, naming the model; "" when the chosen
        voice model is downloaded (the cards then say "Downloaded")."""
        if self.var_engine.get() != "local" or model_manager.is_downloaded(config.MODEL_SIZE):
            return ""
        tier = model_manager.tier_for_size(config.MODEL_SIZE) or "fast"
        info = model_manager.MODELS.get(tier, model_manager.MODELS["fast"])
        if self.var_ui.get() == "easy":
            if self._model_ops.get(tier) == "download":
                return f"Downloading the {info['label']} voice model…"
            return (f"Needs a one-time {info['download_gb']} GB download. Uses about "
                    f"{model_manager.gb(info['ram_mb'])} of memory.")
        chosen = info["label"]
        current = [model_manager.MODELS[t] for t in model_manager.voice_tiers()
                   if not model_manager.MODELS[t].get("retired")]
        others = [i["label"] for i in current
                  if i["label"] != chosen and model_manager.is_downloaded(i["size"])]
        if others:
            return (f"The {chosen} voice model isn't downloaded. Download it below, "
                    f"or pick {others[0]}.")
        names = " or ".join(i["label"] for i in current)
        return f"Local needs a voice model. Download {names} below."

    def _render_local_download(self):
        text = self._local_need_text()
        self.local_status.config(text=text)
        self._show(self.local_status_row, bool(text))
        tier = model_manager.tier_for_size(config.MODEL_SIZE) or "fast"
        self._show(self.easy_dl_btn, bool(text) and self.var_ui.get() == "easy"
                   and not self._model_ops.get(tier))
        while self._local_error:
            messagebox.showerror(APP_NAME, self._local_error.pop(0), parent=self.root)

    def _easy_download(self):
        tier = model_manager.tier_for_size(config.MODEL_SIZE) or "fast"
        self._model_download(tier, model_manager.MODELS[tier])
        self._render_local_download()

    # Local models (General > Processing > Local). Worker threads only write _model_ops / _model_errors;
    # a ~300ms poll loop on the Tk thread reads them and is the only thing
    # that touches widgets.

    def _build_models(self, f):
        self._model_ops = {}     # tier -> "download" | "load" | "delete"
        self._model_errors = []  # messages appended by workers, shown by the poll
        self._tiles = {}

        outer = ttk.Frame(f)
        outer.pack(fill="x", pady=(2, 6))
        # Voice models on one panel with their language (pick one), the
        # grammar model on its own to the right (optional; user, 2026-11-29),
        # each card with its download size, RAM and our advice. Column
        # count follows however many tiers exist.
        tiers = model_manager.voice_tiers()
        n_tiles = len(tiers)
        # Two groups side by side (2026-11-29, Framer's look): each a
        # heading row, then its cards, all cards starting on one line so
        # their text lines up across the groups; space and a hairline
        # between the groups instead of a tinted panel round the voices.
        outer.columnconfigure(0, weight=n_tiles, uniform="side")
        outer.columnconfigure(2, weight=1, uniform="side")
        outer.rowconfigure(1, weight=1)
        head = ttk.Frame(outer)
        head.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(head, text="VOICE MODEL", style="Cap.TLabel").pack(side="left")
        ttk.Label(head, text="pick one", style="Muted.TLabel").pack(side="left", padx=(8, 0))
        self._build_local_lang(head)
        ttk.Separator(outer, orient="vertical").grid(row=0, column=1, rowspan=2,
                                                     sticky="ns", padx=14)
        tiles_row = ttk.Frame(outer)
        tiles_row.grid(row=1, column=0, sticky="nsew")
        for col in range(n_tiles):
            tiles_row.columnconfigure(col, weight=1, uniform="tile")
        tiles_row.rowconfigure(1, weight=1)

        # One radio per voice card: picking one switches at once (no Save),
        # like the grammar switch; disabled until that model is downloaded.
        self.var_voice = tk.StringVar(
            value=model_manager.tier_for_size(config.MODEL_SIZE) or "fast")
        for col, tier in enumerate(tiers):
            info = model_manager.MODELS[tier]
            box = ttk.Frame(tiles_row, style="Card.TFrame", padding=(14, 12))
            box.grid(row=1, column=col, sticky="nsew", padx=(0 if col == 0 else 10, 0))
            title_row = _card_title_row(box)
            radio = ttk.Radiobutton(
                title_row, text=f"{info['label']} - {info['tagline']}",
                variable=self.var_voice, value=tier, style="Card.TRadiobutton",
                command=lambda t=tier, i=info: self._voice_picked(t, i),
            )
            radio.pack(side="left")
            points = _card_points(box, info["points"] + [
                f"{info['download_gb']} GB download",
                f"Uses about {model_manager.gb(info['ram_mb'])} of RAM"])
            points.pack(anchor="w", fill="x", pady=(2, 0))
            ttk.Label(box, text=info["advice"], style="Card.TLabel",
                      wraplength=200).pack(anchor="w", pady=(6, 0))
            # Status and buttons packed from the bottom: the three cards
            # stretch to one height, so the buttons line up.
            btn_row = ttk.Frame(box, style="CardBody.TFrame")
            btn_row.pack(side="bottom", anchor="w", pady=(6, 0))
            # Status and version share a line ("In use.  Version 1").
            state_row = ttk.Frame(box, style="CardBody.TFrame")
            state_row.pack(side="bottom", anchor="w", pady=(8, 0))
            status = ttk.Label(state_row, text="", style="Card.TLabel", wraplength=200)
            status.pack(side="left")
            version_label = ttk.Label(state_row, text="", style="CardMuted.TLabel")
            version_label.pack(side="left", padx=(8, 0))
            bar = ttk.Progressbar(box, mode="indeterminate", length=100)
            latency = points
            action = ttk.Button(btn_row, style="Card.TButton")
            delete = ttk.Button(
                btn_row, text="Delete", style="Card.TButton",
                command=lambda t=tier, i=info: self._model_delete(t, i),
            )
            self._tiles[tier] = {
                "info": info, "box": box, "latency": latency, "radio": radio,
                "btn_row": btn_row,
                "version_label": version_label,
                "status": status, "bar": bar,
                "action": action, "delete": delete, "state": None,
            }

        ghead = ttk.Frame(outer)
        ghead.grid(row=0, column=2, sticky="ew", pady=(0, 8))
        ttk.Label(ghead, text="GRAMMAR", style="Cap.TLabel").pack(side="left")
        ttk.Label(ghead, text="optional", style="Muted.TLabel").pack(side="left", padx=(8, 0))
        self._build_grammar_section(outer).grid(row=1, column=2, sticky="nsew")
        # Under the voice cards: what the language choice can do.
        self.local_lang_note.grid(in_=outer, row=2, column=0, sticky="w", pady=(8, 0))

        # Total for the chosen combination, only while Local is picked
        # (Cloud keeps no model in memory).
        self.ram_label = ttk.Label(f, text="", wraplength=640)
        self._ram_text = None

        notes = ttk.Frame(self._local_head)
        notes.pack(side="right")
        self.storage_label = ttk.Label(notes, style="Muted.TLabel", text="")
        self.storage_label.pack(side="left")
        self.update_label = ttk.Label(notes, style="Muted.TLabel", text="")
        self.update_label.pack(side="left", padx=(12, 0))
        self.undo_btn = ttk.Button(
            f, text="Undo last update", command=self._undo_update
        )
        self._undoing = False
        self._poll_models()

    def _build_grammar_section(self, f):
        # Opt-in since 2026-11-11 (measured: rarely helps, often more than
        # half of Local's wait). Like the voice model card, it acts at once
        # -- the switch doesn't wait for Save -- and it only shows once the
        # model is downloaded, so it never claims "on" for a missing model.
        # Same padding and title row as the voice cards, so the lines match.
        card = ttk.Frame(f, style="Card.TFrame", padding=(14, 12))
        box = ttk.Frame(card, style="CardBody.TFrame")
        box.pack(fill="both", expand=True)
        box.columnconfigure(0, weight=1)
        title_row = _card_title_row(box)
        title_row.pack_forget()
        title_row.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(title_row, text="Optimize Narration", style="CardTitle.TLabel").pack(
            side="left")
        self.var_local_grammar = tk.BooleanVar(value=config.ENABLE_GRAMMAR_ENGINE)
        switch = ttk.Checkbutton(title_row, variable=self.var_local_grammar,
                                 style="Card.Switch.TCheckbutton",
                                 command=self._grammar_switched)
        _card_points(box, [
            "Fixes small grammar slips",
            "2 to 6 seconds slower",
            "1.5 GB download",
            f"Uses about {model_manager.gb(model_manager.GRAMMAR_RAM_MB)} of RAM",
        ]).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(2, 0))
        ttk.Label(
            box, text="Most dictations don't need it.",
            style="Card.TLabel", wraplength=200,
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        # Row 3 takes the spare height, so status and buttons sit at the
        # bottom, level with the voice cards'.
        box.rowconfigure(3, weight=1)
        status = ttk.Label(box, text="", wraplength=200, style="Card.TLabel")
        status.grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 0))
        bar = ttk.Progressbar(box, mode="indeterminate", length=100)
        btn_row = ttk.Frame(box, style="CardBody.TFrame")
        btn_row.grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))
        download = ttk.Button(
            btn_row, text="Download and turn on", command=self._grammar_download,
            style="Card.TButton")
        delete = ttk.Button(btn_row, text="Delete", command=self._grammar_delete,
                            style="Card.TButton")
        self._grammar_tile = {
            "box": box, "status": status, "bar": bar, "switch": switch,
            "download": download, "delete": delete, "state": None,
        }
        self._grammar_op = None
        return card

    def _grammar_switched(self):
        on = self.var_local_grammar.get()
        config.ENABLE_GRAMMAR_ENGINE = on
        settings.save({"local_grammar": on})
        self._grammar_tile["state"] = None  # re-render the status line

        def work():
            if on:
                grammar_engine.load_if_used()
            else:
                grammar_engine.unload()

        threading.Thread(target=work, daemon=True).start()

    def _model_tile_state(self, tier, size):
        op = self._model_ops.get(tier)
        if op is not None:
            return op
        if not model_manager.is_downloaded(size):
            return "none"
        if size == config.MODEL_SIZE and (
            self.model_controller is None or self.model_controller.has_model()
        ):
            return "in_use"
        return "not_in_use"

    def _render_model_tile(self, tier):
        tile = self._tiles[tier]
        info = tile["info"]
        state = self._model_tile_state(tier, info["size"])

        # Refreshed every poll regardless of whether the overall state
        # changed, so it updates live if a background update swaps the
        # files in without the tile ever passing through "download".
        key = f"speech-{tier}"
        if state in ("in_use", "not_in_use") and key in updater.MANAGED:
            # Accurate isn't in the update manifest: fixed Hugging Face repo.
            ver = updater.installed_version(key)
            tile["version_label"].config(text=f"Version {ver}" if ver else "")
        else:
            tile["version_label"].config(text="")

        if state == tile["state"]:
            return
        tile["state"] = state

        bar, status = tile["bar"], tile["status"]
        action, delete = tile["action"], tile["delete"]
        action.pack_forget()
        delete.pack_forget()
        if state == "download":
            bar.config(mode="determinate", maximum=100, value=0)
            # Packed from the bottom just above the buttons: under the
            # status line, as in the grammar card.
            bar.pack(side="bottom", fill="x", pady=(4, 0), after=tile["btn_row"])
            self._show_download_progress(tier)
            return
        if state == "load":
            # How long a load takes can't be measured as it goes (unlike a
            # download's bytes), so a moving bar plus the usual time.
            status.config(text=f"Loading the {info['label']} model… "
                               f"this takes {info['load_note']}.")
            bar.config(mode="indeterminate")
            bar.pack(side="bottom", fill="x", pady=(4, 0), after=tile["btn_row"])
            bar.start(12)
            return
        bar.stop()
        bar.pack_forget()

        if state == "none" and info.get("retired"):
            status.config(text="Deleted.")  # retired: never offered again
        elif state == "none":
            status.config(text="Not downloaded.")
            action.config(
                text="Download",
                command=lambda: self._model_download(tier, info),
            )
            action.pack(side="left")
        elif state == "delete":
            status.config(text="Deleting…")
        elif state == "in_use":
            status.config(text="In use.")
            delete.pack(side="left")
        else:  # not_in_use: picked with the card's radio button
            # Short: it shares a line with "Version N", and a longer text
            # widened all three cards (window 908 -> 1055 px).
            status.config(text="Downloaded.")
            delete.pack(side="left")

    def _grammar_tile_state(self):
        if self._grammar_op is not None:
            return self._grammar_op
        if grammar_engine.is_downloading():
            return "download"   # started elsewhere (Local setup's background stage)
        return "installed" if grammar_engine.is_installed() else "none"

    def _render_grammar_tile(self):
        tile = self._grammar_tile
        state = self._grammar_tile_state()
        if state == "installed":
            state = "on" if config.ENABLE_GRAMMAR_ENGINE else "off"
        if state == tile["state"]:
            return
        tile["state"] = state

        bar, status, switch = tile["bar"], tile["status"], tile["switch"]
        download, delete = tile["download"], tile["delete"]
        download.pack_forget()
        delete.pack_forget()
        switch.pack_forget()
        if state == "download":
            bar.config(mode="determinate", maximum=100, value=0)
            bar.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(4, 0))
            self._show_download_progress(None)
            return
        if state == "delete":
            status.config(text="Deleting…")
            bar.config(mode="indeterminate")
            bar.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(4, 0))
            bar.start(12)
            return
        bar.stop()
        bar.grid_remove()

        if state == "none":
            status.config(text="Not downloaded. Off.")
            download.pack(side="left")
            return
        self.var_local_grammar.set(state == "on")
        switch.pack(side="right")
        status.config(text="On." if state == "on" else
                      "Off. Delete frees 1.5 GB.")
        delete.pack(side="left")

    def _grammar_download(self):
        self._grammar_op = "download"

        def work():
            try:
                grammar_engine.download()
                # The button says "Download and turn on".
                config.ENABLE_GRAMMAR_ENGINE = True
                settings.save({"local_grammar": True})
                grammar_engine.load_if_used()
            except Exception as exc:
                self._model_errors.append(
                    f"Could not download Optimize Narration:\n{exc}"
                )
            finally:
                self._grammar_op = None

        threading.Thread(target=work, daemon=True).start()

    def _grammar_delete(self):
        if not messagebox.askyesno(
            APP_NAME,
            "Remove the Optimize Narration files?\n\n"
            "This frees about 1.5 GB. “Cleaned up” dictations will keep "
            "working with basic rules only. You can download it again "
            "any time from here.",
            icon="warning", parent=self.root,
        ):
            return
        self._grammar_op = "delete"

        def work():
            try:
                grammar_engine.delete()
            finally:
                config.ENABLE_GRAMMAR_ENGINE = False
                settings.save({"local_grammar": False})
                self._grammar_op = None

        threading.Thread(target=work, daemon=True).start()

    def _poll_models(self):
        try:
            if not self.root.winfo_exists():
                return
        except tk.TclError:
            return  # the window is gone: stop polling
        for tier in self._tiles:
            self._render_model_tile(tier)
            if self._tiles[tier]["state"] == "download":
                self._show_download_progress(tier)
        self._sync_voice_radios()
        self._render_grammar_tile()
        if self._grammar_tile["state"] == "download":
            self._show_download_progress(None)
        self._render_local_download()
        self._render_ram()
        while self._model_errors:
            messagebox.showerror(APP_NAME, self._model_errors.pop(0), parent=self.root)
        self.storage_label.config(
            text=f"Models use {model_manager.storage_used_mb():.0f} MB."
        )
        status = updater.get_status()
        if status["downloading"]:
            self.update_label.config(text="An update is downloading in the background…")
        elif status["last_check"]:
            self.update_label.config(text=f"Last checked for updates: {status['last_check']}")
        else:
            self.update_label.config(text="Updates are checked automatically.")
        grace = status["grace"]
        if grace and not self._undoing:
            self.undo_btn.config(
                text=f"Undo last update (available for your next "
                     f"{max(0, grace.get('words_left', 0))} words)",
                state="normal",
            )
            self.undo_btn.pack(anchor="w", pady=(6, 0))
        elif self._undoing:
            self.undo_btn.config(text="Undoing…", state="disabled")
        else:
            self.undo_btn.pack_forget()
        self.root.after(300, self._poll_models)

    def _render_ram(self):
        """'With Fast and Optimize Narration on, Talkative uses about 2.3 GB
        of RAM.' -- for the voice model in use and the grammar switch, shown
        only while Local is picked."""
        text = ""
        if self.var_engine.get() == "local":
            size = config.MODEL_SIZE
            tier = model_manager.tier_for_size(size) or "fast"
            grammar = config.ENABLE_GRAMMAR_ENGINE and grammar_engine.is_installed()
            label = model_manager.MODELS[tier]["label"]
            combo = f"{label} voice model and Optimize Narration {'on' if grammar else 'off'}"
            text = (f"With the {combo}, {APP_NAME} uses about "
                    f"{model_manager.gb(model_manager.ram_mb(size, grammar))} of RAM.")
        if text == self._ram_text:
            return
        self._ram_text = text
        if text:
            self.ram_label.config(text=text)
            self.ram_label.pack(anchor="w", pady=(0, 4))
        else:
            self.ram_label.pack_forget()

    def _undo_update(self):
        if self._undoing or self.model_controller is None:
            return
        if not messagebox.askyesno(
            APP_NAME,
            "Go back to the previous version? This update will not be "
            "offered again.",
            parent=self.root,
        ):
            return
        self._undoing = True

        def work():
            try:
                self.model_controller.undo_update()
            finally:
                self._undoing = False

        threading.Thread(target=work, daemon=True).start()

    def _model_download(self, tier, info):
        self._model_ops[tier] = "download"

        def work():
            ok = False
            try:
                model_manager.download(info["size"])
                ok = True
            except Exception as exc:
                self._model_errors.append(
                    f"Could not download the {info['label']} model:\n{exc}"
                )
            finally:
                self._model_ops.pop(tier, None)
            # A model picked before it was downloaded is switched to here,
            # not in the window's poll, so it still happens when Settings
            # was closed during the download (review 2026-12-05).
            if ok and self._use_after_download == tier:
                self._use_after_download = None
                if not self._model_ops and model_manager.is_downloaded(info["size"]):
                    self._model_use(tier, info)

        threading.Thread(target=work, daemon=True).start()

    def _show_download_progress(self, tier):
        """'Downloading… 37% (530 of 1446 MB)' and the bar's value, for a
        voice model `tier` or (None) the grammar model. Measured from the
        model's own folder, so two downloads at once don't mix."""
        if tier is None:
            tile = self._grammar_tile
            done = model_manager.folder_mb(grammar_engine.engine_dir())
            needed = model_manager.GRAMMAR_DOWNLOAD_MB
        else:
            tile = self._tiles[tier]
            done = model_manager.speech_download_mb(tile["info"]["size"])
            needed = tile["info"]["download_mb"]
        pct = model_manager.download_percent(done, needed)
        tile["bar"].config(value=pct)
        # Two short lines, never wider than the card: on one line the text's
        # width changed with its digits, and through the cards' shared
        # widths that resized the whole window several times a second
        # (user report 2026-11-29: "keeps on oscillating").
        tile["status"].config(
            text=f"Downloading… {pct}%\n{min(int(done), needed)} of {needed} MB")

    def _sync_voice_radios(self):
        """Radios follow the model actually in use (so a failed switch
        snaps back), and can only pick a downloaded model while nothing
        is downloading, loading or deleting."""
        busy = bool(self._model_ops) or self.model_controller is None
        if not busy:
            in_use = model_manager.tier_for_size(config.MODEL_SIZE)
            if in_use and self.var_voice.get() != in_use:
                self.var_voice.set(in_use)
        for tier, tile in self._tiles.items():
            size = tile["info"]["size"]
            # A model that isn't downloaded can be picked too: picking it
            # downloads it, then switches (2026-11-29, user: a radio you
            # can't click, in a grey you can't see, looked broken).
            ok = not busy and (
                not tile["info"].get("retired") or size == config.MODEL_SIZE)
            want = "normal" if ok else "disabled"
            if str(tile["radio"].cget("state")) != want:
                tile["radio"].config(state=want)

    def _voice_picked(self, tier, info):
        if info["size"] == config.MODEL_SIZE or self._model_ops:
            return
        if not model_manager.is_downloaded(info["size"]):
            self._use_after_download = tier
            self._model_download(tier, info)
            return
        self._model_use(tier, info)

    def _model_use(self, tier, info):
        if self.model_controller is None:
            return
        self._model_ops[tier] = "load"
        self.model_controller.reload(
            info["size"], on_done=lambda ok: self._model_ops.pop(tier, None)
        )

    def _model_delete_worker(self, tier, size):
        self._model_ops[tier] = "delete"

        def work():
            try:
                model_manager.delete(size)
            finally:
                self._model_ops.pop(tier, None)

        threading.Thread(target=work, daemon=True).start()

    def _model_delete(self, tier, info):
        size = info["size"]
        # The model to switch to first: a downloaded current one, Best first.
        other_tiers = sorted(
            (t for t, i in model_manager.MODELS.items()
             if t != tier and not i.get("retired") and model_manager.is_downloaded(i["size"])),
            key=lambda t: t != "best")
        other_tier = other_tiers[0] if other_tiers else None
        other = model_manager.MODELS[other_tier] if other_tier else None

        if size != config.MODEL_SIZE:
            if messagebox.askyesno(
                APP_NAME,
                f"Delete the {info['label']} model?\n\n"
                "You can download it again at any time.",
                parent=self.root,
            ):
                self._model_delete_worker(tier, size)
            return

        if self.model_controller is None:
            messagebox.showinfo(
                APP_NAME, "The model currently in use can't be deleted.",
                parent=self.root,
            )
            return

        if other is not None and model_manager.is_downloaded(other["size"]):
            if not messagebox.askyesno(
                APP_NAME,
                f"The {info['label']} model is currently in use.\n\n"
                f"“{APP_NAME}” will switch to the {other['label']} model "
                f"first, then delete {info['label']}. Continue?",
                parent=self.root,
            ):
                return
            self._model_ops[other_tier] = "load"
            self._model_ops[tier] = "delete"

            def done(ok):
                self._model_ops.pop(other_tier, None)
                if ok:
                    try:
                        model_manager.delete(size)
                    finally:
                        self._model_ops.pop(tier, None)
                else:
                    self._model_ops.pop(tier, None)

            self.model_controller.reload(other["size"], on_done=done)
            return

        if config.PROCESSING_MODE == "cloud":
            question = (
                f"Delete the {info['label']} model?\n\n"
                "Cloud dictation keeps working. Local mode needs it, so "
                "you'd download it again before switching to Local."
            )
        else:
            question = (
                f"The {info['label']} model is the only model downloaded.\n\n"
                "Deleting it turns dictation off until you download a model "
                "again. Delete anyway?"
            )
        if messagebox.askyesno(
            APP_NAME, question, icon="warning", parent=self.root,
        ):
            self.model_controller.unload()
            self._model_delete_worker(tier, size)

