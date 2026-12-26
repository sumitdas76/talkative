"""
Settings > Speech: the voice models that turn speech into text on this
PC. Mixed into settings_window._SettingsWindow, so `self` is the Settings
window.

Local-only since 1.3.28 (PROJECT_CHECKS "Feature 2026-12-05"): the Online
card, the own Groq / Sarvam keys with their guides and the Easy / Expert
switch went with online processing. What's here: the language, the voice
model cards for that language (pick one), for Hindi how to write it, the
optional grammar model (English only), any other model files still on the
PC, and the memory it all uses. A model this PC is too small for gets one
line instead of a card (model_manager.offered).

At the bottom, English only and optional: the user's own Groq key
(groq_direct.py). Only one of the two sections, offline and online, is
unfolded at a time, so the window stays short.

The model cards, the grammar switch, the Hindi style and the Groq key act
at once; a language picked in the list is saved with Save, or with the
model picked for it.
"""

import logging
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from . import (
    config,
    grammar_engine,
    groq_direct,
    hindi_text,
    languages,
    model_manager,
    secret_store,
    settings,
    updater,
)

APP_NAME = "Talkative"
GROQ_KEYS_URL = "https://console.groq.com/keys"

# The line at the top of the page.
_OFFLINE_INTRO = ("Your voice is turned into text on this PC. It works "
                  "without internet, and nothing you say leaves this PC.")
_GROQ_INTRO = ("Your voice is turned into text on this PC. It works "
               "without internet. If you turn on your own Groq key below, "
               "English is sent to Groq instead.")

# Text width on the page.
_WRAP = 640

# Hindi's output styles (hindi_text): (id, label), and the sentence each is
# shown with, converted by the same rules that type a dictation.
_HINDI_STYLES = (("roman", "English letters"), ("devanagari", "Hindi letters"),
                 ("mixed", "Mixed"))
_HINDI_EXAMPLE = "कल की मीटिंग 5:30 बजे है।"
_HINDI_FONT = ("Nirmala UI", 10)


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


class SpeechTab:
    """The Speech page's builders and handlers (see the module docstring)."""

    # ---------------- layout ----------------

    def _tab_speech(self, f):
        self._local_error = []
        self._use_after_download = None
        self._language_after = None  # (tier, language) its button asked for
        self.var_speech_service = tk.StringVar(
            value=config.SPEECH_SERVICE if languages.valid(config.SPEECH_SERVICE)
            else "us_english")
        self._languages = languages.offered(self.var_speech_service.get())
        self._intro = ttk.Label(f, text=_OFFLINE_INTRO, style="CanvasMuted.TLabel",
                                wraplength=_WRAP)
        self._intro.pack(anchor="w", pady=(0, 10))

        card = ttk.Frame(f, style="Section.TFrame", padding=(16, 12, 16, 12))
        card.pack(fill="x")
        self._local_head = ttk.Frame(card)
        self._local_head.pack(fill="x")
        ttk.Label(self._local_head, text="Offline, on this PC",
                  style="Section.TLabel").pack(side="left")
        # Only while folded: the model in use, and the way back.
        self._offline_sum = ttk.Label(self._local_head, text="", style="Muted.TLabel")
        self.offline_fold = ttk.Button(self._local_head, text="Show",
                                       command=self._groq_toggle)
        # What the chosen model still needs (an empty frame when nothing).
        slot = ttk.Frame(card)
        slot.pack(fill="x")
        self.local_status = ttk.Label(slot, text="", wraplength=_WRAP, justify="left")
        self._local_status_shown = None
        models = self._offline_body = ttk.Frame(card)
        models.pack(fill="x")
        self._build_groq(f)  # first: _build_models starts the poll
        self._build_models(models)
        self._render_speech()

    def _build_local_lang(self, parent):
        """The language list (languages.py). Saved with Save."""
        row = ttk.Frame(parent)
        row.pack(side="right")
        ttk.Label(row, text="Language", style="Muted.TLabel").pack(side="left")
        self.local_lang_combo = ttk.Combobox(
            row, state="readonly", width=12,
            values=[languages.LABELS[i] for i in self._languages])
        self.local_lang_combo.set(languages.LABELS[self.var_speech_service.get()])
        self.local_lang_combo.pack(side="left", padx=(8, 0))
        self.local_lang_combo.bind("<<ComboboxSelected>>", self._local_lang_picked)

    def _local_lang_picked(self, _event=None):
        self.local_lang_combo.selection_clear()
        i = self.local_lang_combo.current()
        self.var_speech_service.set(self._languages[i] if i >= 0 else "us_english")
        self._build_tiles()
        self._render_speech()

    def _speech_widest(self):
        """The Speech page's width (settings_window sizes the window to
        it before showing it)."""
        self._render_speech()
        self.root.update_idletasks()
        return self._pages["Speech"].winfo_reqwidth()

    def _render_speech(self):
        for tier in self._tiles:
            self._render_model_tile(tier)
        self._render_others()
        self._render_local_download()
        self._show_groq()
        if getattr(self, "page", None) in getattr(self, "_pages", {}):
            self._fit_scroll()

    # ---------------- Save ----------------

    def _speech_values(self, values):
        """Add the Speech page's Save-time values to `values`."""
        values["speech_service"] = self.var_speech_service.get()

    # ---------------- what the chosen model still needs ----------------

    def _active_size(self):
        """The voice model loaded now, or None."""
        active = getattr(self.model_controller, "active", None)
        if active is not None:
            return active()
        if self.model_controller is None or self.model_controller.has_model():
            return config.MODEL_SIZE
        return None

    def _local_need(self):
        """What dictation still needs, naming the model; "" when the chosen
        voice model is downloaded and types the chosen language. The button
        for it is on the model's card."""
        service, size = self.var_speech_service.get(), config.MODEL_SIZE
        tier = languages.needed_tier(service, size)
        if tier is not None:
            # One already on this PC that types it, before one to download.
            have = model_manager.model_for_language(service, config.PREVIOUS_VOICE_MODEL)
            tier = model_manager.tier_for_size(have) if have else tier
            info = model_manager.MODELS[tier]
            need = (f"{languages.LABELS[service]} needs the "
                    f"{info['label']} voice model.")
            state = self._model_tile_state(tier, info["size"])
            if not model_manager.offered(tier):
                return f"{need} {model_manager.too_big(info['label'])}"
            if state == "download":
                return f"{need} It is downloading."
            if state == "load":
                return f"{need} It is loading."
            if model_manager.is_downloaded(info["size"]):
                return f"{need} Pick it below."
            return f"{need} Download it below ({info['download_gb']} GB)."
        if model_manager.is_downloaded(size):
            return ""
        tier = model_manager.tier_for_size(size) or model_manager.DEFAULT_TIER
        info = model_manager.MODELS[tier]
        chosen = info["label"]
        old = model_manager.tier_for_size(self._active_size() or "")
        until = (f" Dictation uses {model_manager.MODELS[old]['label']} until then."
                 if old and old != tier else "")
        if self._model_tile_state(tier, info["size"]) == "download":
            return (f"Downloading the {chosen} voice model."
                    + (until or " Dictation starts when it's ready."))
        if until:
            return f"The {chosen} voice model isn't downloaded yet.{until}"
        current = [t for t in model_manager.tiers_for(service) if model_manager.offered(t)]
        others = [model_manager.MODELS[t]["label"] for t in current
                  if t != tier and model_manager.is_downloaded(model_manager.MODELS[t]["size"])]
        if others:
            return (f"The {chosen} voice model isn't downloaded. Download it below, "
                    f"or pick {others[0]}.")
        names = " or ".join(model_manager.MODELS[t]["label"] for t in current)
        return f"Dictation needs a voice model. Download {names} below."

    def _render_local_download(self):
        text = self._local_need()
        if text != self._local_status_shown:
            self._local_status_shown = text
            self.local_status.pack_forget()
            self.local_status.config(text=text)
            if text:
                self.local_status.pack(anchor="w", pady=(6, 4))
            else:
                # Tk keeps a frame at its last size when its last child goes.
                self.local_status.master.configure(width=1, height=1)
        while self._local_error:
            messagebox.showerror(APP_NAME, self._local_error.pop(0), parent=self.root)

    # ---------------- Hindi ----------------

    def _build_hindi_style(self, f):
        """"How to write it", shown while Hindi is the language. Acts at
        once, like the model cards."""
        self._hindi_slot = ttk.Frame(f)
        self._hindi_slot.pack(fill="x")
        box = self._hindi_box = ttk.Frame(f, style="Card.TFrame", padding=(14, 12))
        ttk.Label(box, text="How to write it", style="CardTitle.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 4))
        self.var_hindi_style = tk.StringVar(value=config.HINDI_STYLE)
        for col, (style, label) in enumerate(_HINDI_STYLES):
            box.columnconfigure(col, weight=1, uniform="hindi")
            ttk.Radiobutton(box, text=label, value=style, variable=self.var_hindi_style,
                            style="Card.TRadiobutton",
                            command=self._hindi_style_picked).grid(row=1, column=col, sticky="w")
            ttk.Label(box, text=hindi_text.convert(_HINDI_EXAMPLE, style),
                      style="CardMuted.TLabel", font=_HINDI_FONT, wraplength=240).grid(
                row=2, column=col, sticky="nw", padx=(24, 8))

    def _show_hindi_style(self):
        if self.var_speech_service.get() == "hindi":
            self._hindi_box.pack(in_=self._hindi_slot, fill="x", pady=(0, 8))
            self._hindi_box.lift()
        else:
            self._hindi_box.pack_forget()
            self._hindi_slot.configure(width=1, height=1)

    def _hindi_style_picked(self):
        config.HINDI_STYLE = self.var_hindi_style.get()
        settings.save({"hindi_style": config.HINDI_STYLE})

    # ---------------- own Groq key (optional, English only) ----------------
    # Acts at once. The checking thread saves the key and writes
    # _groq_result; the poll loop is what touches widgets.

    def _build_groq(self, f):
        self._groq_busy = False
        self._groq_result = ""
        self._groq_clear = False  # empty the entry after a saved key
        self._groq_state = None
        self._groq_open = False
        self._groq_slot = ttk.Frame(f, style="Canvas.TFrame")
        self._groq_slot.pack(fill="x")
        box = self._groq_box = ttk.Frame(f, style="Section.TFrame",
                                         padding=(18, 10, 18, 12))
        head = ttk.Frame(box)
        head.pack(fill="x")
        ttk.Label(head, text="Online with your own Groq key (optional)",
                  style="Section.TLabel").pack(side="left")
        self._groq_on = ttk.Label(head, text="", style="Muted.TLabel")
        self._groq_on.pack(side="left", padx=(12, 0))
        self.groq_fold = ttk.Button(head, command=self._groq_toggle)
        self.groq_fold.pack(side="right")

        body = self._groq_body = ttk.Frame(box)
        ttk.Label(body, wraplength=_WRAP,
                  text="Your voice is sent from this PC straight to Groq. Without a "
                       "key, everything stays on this PC.").pack(anchor="w", pady=(6, 0))
        ttk.Label(body, wraplength=_WRAP, style="Muted.TLabel",
                  text="A free key allows about 100 dictations a day. After that, "
                       "Talkative uses the offline model.").pack(anchor="w")
        self.groq_link = ttk.Button(
            body, text="Get a free key",
            command=lambda: webbrowser.open(GROQ_KEYS_URL))
        self.groq_link.pack(anchor="w", pady=(8, 0))
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(8, 0))
        ttk.Label(row, text="Groq key").pack(side="left")
        self.var_groq_key = tk.StringVar()
        self.groq_entry = ttk.Entry(row, textvariable=self.var_groq_key, show="•",
                                    width=44)
        self.groq_entry.pack(side="left", padx=(10, 10))
        self.groq_entry.bind("<Return>", lambda e: self._groq_check())
        self.groq_check = ttk.Button(row, text="Check and use", command=self._groq_check)
        self.groq_check.pack(side="left")
        self.groq_status = ttk.Label(body, text="", wraplength=_WRAP)
        self.groq_status.pack(anchor="w", pady=(6, 0))

        saved = self._groq_saved = ttk.Frame(body)
        self.var_use_groq = tk.BooleanVar(value=config.USE_OWN_GROQ_KEY)
        ttk.Label(saved, text="Use Groq for English").pack(side="left")
        self.groq_switch = ttk.Checkbutton(
            saved, variable=self.var_use_groq, style="Switch.TCheckbutton",
            command=self._groq_switched)
        self.groq_switch.pack(side="left", padx=(10, 0))
        self.groq_remove = ttk.Button(saved, text="Remove key", command=self._groq_forget)
        self.groq_remove.pack(side="right")
        self.groq_left = ttk.Label(saved, text="", style="Muted.TLabel")
        self.groq_left.pack(side="left", padx=(16, 0))
        self._render_groq()

    def _show_groq(self):
        """The section, and the line at the top, follow the language."""
        if self.var_speech_service.get() == "us_english":
            self._groq_box.pack(in_=self._groq_slot, fill="x", pady=(10, 0))
            self._groq_box.lift()
            intro = _GROQ_INTRO
        else:
            self._groq_box.pack_forget()
            self._groq_slot.configure(width=1, height=1)
            intro = _OFFLINE_INTRO
        self._intro.config(text=intro)
        self._fold_offline()

    def _fold_offline(self):
        """Fold the offline section to one line while the online one is
        open, and unfold it otherwise. What dictation still needs
        (local_status) stays visible either way."""
        fold = self._groq_open and self.var_speech_service.get() == "us_english"
        if fold:
            tier = model_manager.tier_for_size(config.MODEL_SIZE)
            self._offline_sum.config(
                text=f"{model_manager.MODELS[tier]['label']} voice model" if tier else "")
        if fold == (not self._offline_body.winfo_manager()):
            return
        if fold:
            self._offline_body.pack_forget()
            self._local_notes.pack_forget()
            self._offline_sum.pack(side="left", padx=(12, 0))
            self.offline_fold.pack(side="right")
        else:
            self._offline_sum.pack_forget()
            self.offline_fold.pack_forget()
            self._local_notes.pack(side="right")
            self._offline_body.pack(fill="x")

    def _groq_toggle(self):
        """Either section's button: open the other one."""
        self._groq_open = not self._groq_open
        self._groq_state = None
        self._render_groq()
        self._fold_offline()
        # The button just pressed may be gone; keep the keyboard's place.
        self.groq_fold.focus_set()
        self._scroll_canvas.yview_moveto(0)
        self.root.update_idletasks()
        self._fit_scroll()

    def _render_groq(self):
        saved = groq_direct.saved()
        state = (self._groq_open, saved, config.GROQ_KEY_DPAPI, config.USE_OWN_GROQ_KEY,
                 groq_direct.left_today(), groq_direct.refused(), self._groq_busy,
                 self._groq_result)
        if state == self._groq_state:
            return
        self._groq_state = state
        self.groq_fold.config(text="Hide" if self._groq_open else "Show")
        if self._groq_open:
            self._groq_body.pack(fill="x")
        else:
            self._groq_body.pack_forget()
        self._groq_on.config(text="On" if saved and config.USE_OWN_GROQ_KEY
                             and not groq_direct.refused() else "")
        if self._groq_clear:
            self._groq_clear = False
            self.var_groq_key.set("")
        busy = "disabled" if self._groq_busy else "normal"
        self.groq_check.config(state=busy)
        self.groq_remove.config(state=busy)
        if self._groq_busy:
            status = "Checking the key…"
        elif groq_direct.refused():
            status = "Groq refused the saved key. Paste a new one."
        elif self._groq_result:
            status = self._groq_result
        elif saved:
            status = "A key is saved on this PC, encrypted."
        elif config.GROQ_KEY_DPAPI:
            status = "The saved key can't be read on this PC. Paste it again."
        else:
            status = ""
        self.groq_status.config(text=status)
        if config.GROQ_KEY_DPAPI:
            self.var_use_groq.set(saved and config.USE_OWN_GROQ_KEY)
            self.groq_switch.config(state="normal" if saved else "disabled")
            self._groq_saved.pack(fill="x", pady=(8, 0))
        else:
            self._groq_saved.pack_forget()
        left = groq_direct.left_today()
        self.groq_left.config(
            text="" if left is None else f"{left} requests left today")

    def _groq_check(self):
        if self._groq_busy:
            return
        candidate = self.var_groq_key.get().strip()
        if not candidate:
            self._groq_result = "Paste your Groq key first."
            self._render_groq()
            return
        self._groq_busy = True
        self._render_groq()

        def work():
            try:
                problem = groq_direct.check_key(candidate)
                if problem is None:
                    stored = secret_store.protect(candidate)
                    settings.save({"groq_key_dpapi": stored, "use_own_groq_key": True})
                    config.GROQ_KEY_DPAPI, config.USE_OWN_GROQ_KEY = stored, True
                    groq_direct.reset()
                    self._groq_clear = True
                    problem = "The key works. Talkative now uses Groq for English."
                self._groq_result = problem
            except Exception as exc:  # noqa: BLE001
                logging.getLogger(__name__).warning(
                    "could not save the Groq key (%s)", type(exc).__name__)
                self._groq_result = "Couldn't save the key on this PC."
            finally:
                self._groq_busy = False

        threading.Thread(target=work, daemon=True).start()

    def _groq_switched(self):
        config.USE_OWN_GROQ_KEY = self.var_use_groq.get()
        settings.save({"use_own_groq_key": config.USE_OWN_GROQ_KEY})

    def _groq_forget(self):
        settings.forget(("groq_key_dpapi", "use_own_groq_key"))
        config.GROQ_KEY_DPAPI, config.USE_OWN_GROQ_KEY = "", False
        self._groq_result = "Key removed. Everything stays on this PC."
        self._render_groq()

    # Model cards. Worker threads only write _model_ops / _model_errors;
    # a ~300ms poll loop on the Tk thread reads them and is the only thing
    # that touches widgets.

    def _build_models(self, f):
        self._model_ops = {}     # tier -> "download" | "load" | "delete"
        self._model_errors = []  # messages appended by workers, shown by the poll
        self._tiles = {}

        outer = ttk.Frame(f)
        outer.pack(fill="x", pady=(2, 6))
        self._outer = outer
        self._build_hindi_style(f)
        # Two groups side by side (2026-11-29, Framer's look): the voice
        # models for the chosen language (pick one), and the grammar model
        # (optional) on its own to the right. Each a heading row, then its
        # cards, all starting on one line, a hairline between the groups.
        outer.rowconfigure(1, weight=1)
        head = ttk.Frame(outer)
        head.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(head, text="VOICE MODEL", style="Cap.TLabel").pack(side="left")
        self._pick_one = ttk.Label(head, text="pick one", style="Muted.TLabel")
        self._build_local_lang(head)
        self._tiles_row = ttk.Frame(outer)
        self._tiles_row.grid(row=1, column=0, sticky="nsew")
        self._tiles_row.rowconfigure(1, weight=1)
        # One radio per voice card: picking one switches at once (no Save),
        # like the grammar switch.
        self.var_voice = tk.StringVar(
            value=model_manager.tier_for_size(config.MODEL_SIZE) or model_manager.DEFAULT_TIER)
        # A line for each model this PC is too small for.
        self._hidden_label = ttk.Label(outer, text="", style="Muted.TLabel",
                                       justify="left", wraplength=600)

        grammar_shown = model_manager.grammar_offered(
            grammar_engine.is_installed() or grammar_engine.is_downloading())
        divider = ttk.Separator(outer, orient="vertical")
        ghead = ttk.Frame(outer)
        ttk.Label(ghead, text="GRAMMAR", style="Cap.TLabel").pack(side="left")
        ttk.Label(ghead, text="optional", style="Muted.TLabel").pack(side="left", padx=(8, 0))
        gcard = self._build_grammar_section(outer)
        self._grammar_shown = grammar_shown
        if grammar_shown:
            divider.grid(row=0, column=1, rowspan=2, sticky="ns", padx=14)
            ghead.grid(row=0, column=2, sticky="ew", pady=(0, 8))
            gcard.grid(row=1, column=2, sticky="nsew")
        self._build_tiles()

        # Model files on the PC that have no card here.
        self._others = ttk.Frame(f)
        self._others_shown = None
        self._others_slot = ttk.Frame(f)
        self._others_slot.pack(fill="x")

        # Total for the chosen combination.
        self.ram_label = ttk.Label(f, text="", wraplength=640)
        self._ram_text = None

        notes = self._local_notes = ttk.Frame(self._local_head)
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

    def _build_tiles(self):
        """(Re)build the voice cards for the chosen language: one per model
        that types it and that this PC can hold, or already has."""
        for child in self._tiles_row.winfo_children():
            child.destroy()
        self._tiles = {}
        service = self.var_speech_service.get()
        every = model_manager.tiers_for(service)
        tiers = [t for t in every if model_manager.offered(t)]
        n_tiles = max(1, len(tiers))
        for col in range(2):
            used = col < n_tiles
            self._tiles_row.columnconfigure(col, weight=int(used),
                                            uniform="tile" if used else "")
        if self._grammar_shown:
            self._outer.columnconfigure(0, weight=n_tiles, uniform="side")
            self._outer.columnconfigure(2, weight=1, uniform="side")
        else:
            self._outer.columnconfigure(0, weight=1)
        if len(tiers) > 1:
            self._pick_one.pack(side="left", padx=(8, 0))
        else:
            self._pick_one.pack_forget()
        for col, tier in enumerate(tiers):
            info = model_manager.MODELS[tier]
            box = ttk.Frame(self._tiles_row, style="Card.TFrame", padding=(14, 12))
            box.grid(row=1, column=col, sticky="nsew", padx=(0 if col == 0 else 10, 0))
            title_row = _card_title_row(box)
            radio = ttk.Radiobutton(
                title_row, text=" - ".join(p for p in (info["label"], info["tagline"]) if p),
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
            # Status and buttons packed from the bottom: the cards stretch
            # to one height, so the buttons line up.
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
            action = ttk.Button(btn_row, style="Card.TButton")
            delete = ttk.Button(
                btn_row, text="Delete", style="Card.TButton",
                command=lambda t=tier, i=info: self._model_delete(t, i),
            )
            self._tiles[tier] = {
                "info": info, "box": box, "latency": points, "radio": radio,
                "btn_row": btn_row,
                "version_label": version_label,
                "status": status, "bar": bar,
                "action": action, "delete": delete, "state": None,
            }
        # The line above the cards already says it for the language's model.
        said = languages.needed_tier(self.var_speech_service.get(), config.MODEL_SIZE)
        hidden = [model_manager.too_big(model_manager.MODELS[t]["label"])
                  for t in every
                  if t not in tiers and t != said and model_manager.available(t)]
        if not self._grammar_shown:
            hidden.append(model_manager.too_big('"S1-mini" by "Superwhisper"'))
        self._hidden_label.config(text="\n".join(hidden))
        if hidden:
            self._hidden_label.grid(row=2, column=0, sticky="w", pady=(8, 0))
        else:
            self._hidden_label.grid_remove()
        self._show_hindi_style()

    # Model files with no card: a retired model, a model that doesn't type
    # the chosen language, the grammar model used before "S1-mini".

    def _other_items(self):
        """(key, text, size on disk in MB) for each."""
        items = []
        for tier in model_manager.voice_tiers():
            info = model_manager.MODELS[tier]
            if tier in self._tiles or not model_manager.is_downloaded(info["size"]):
                continue
            why = ("retired voice model" if info.get("retired") else
                   f"not used for {languages.LABELS[self.var_speech_service.get()]}")
            items.append((tier, f"{info['label']} ({why})", info["download_mb"]))
        if grammar_engine.old_model_dir() is not None:
            name = 'Old grammar model (replaced by "S1-mini" by "Superwhisper")'
            items.append(("old_grammar", name,
                          model_manager.folder_mb(grammar_engine.old_model_dir())))
        return items

    def _render_others(self):
        items = self._other_items()
        active = model_manager.tier_for_size(self._active_size() or "")
        state = (tuple((k, t) for k, t, _ in items), active, config.MODEL_SIZE,
                 tuple(sorted(self._model_ops)))
        if state == self._others_shown:
            return
        self._others_shown = state
        for child in self._others.winfo_children():
            child.destroy()
        if not items:
            self._others.pack_forget()
            self._others_slot.configure(width=1, height=1)
            return
        self._others.pack(in_=self._others_slot, fill="x", pady=(4, 8))
        self._others.lift()
        ttk.Label(self._others, text="OTHER MODELS ON THIS PC", style="Cap.TLabel").pack(
            anchor="w", pady=(0, 4))
        for key, text, mb in items:
            row = ttk.Frame(self._others)
            row.pack(fill="x", pady=(2, 0))
            ttk.Label(row, text=f"{text}, {model_manager.gb(mb)}").pack(side="left")
            if key == "old_grammar":
                button = ttk.Button(row, text="Delete", command=self._old_grammar_delete)
                button.pack(side="right")
                continue
            info = model_manager.MODELS[key]
            if key in self._model_ops:
                ttk.Label(row, text="Deleting…", style="Muted.TLabel").pack(side="right")
            elif key == active and info["size"] != config.MODEL_SIZE:
                chosen = model_manager.tier_for_size(config.MODEL_SIZE)
                ttk.Label(row, style="Muted.TLabel", text=(
                    f"In use until {model_manager.MODELS[chosen]['label']} is ready"
                )).pack(side="right")
            else:
                ttk.Button(row, text="Delete",
                           command=lambda t=key, i=info: self._model_delete(t, i)
                           ).pack(side="right")

    def _old_grammar_delete(self):
        if messagebox.askyesno(
            APP_NAME, "Delete the old grammar model?\n\nTalkative no longer uses it.",
            parent=self.root,
        ):
            grammar_engine.delete_old_model()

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
            'Uses "S1-mini" by "Superwhisper"',
            "Fixes small grammar slips",
            "0.5 GB download",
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
        cancel = ttk.Button(btn_row, text="Cancel", command=grammar_engine.cancel_download,
                            style="Card.TButton")
        self._grammar_tile = {
            "cancel": cancel,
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
        # The app's own setup download (new install, or the move from
        # Cloud): shown as downloading, so nobody starts a second one.
        setting_up = getattr(self.model_controller, "setting_up", None)
        if setting_up is not None and setting_up() == size:
            return "download"
        if not model_manager.is_downloaded(size):
            return "none"
        if size == self._active_size():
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

        if state == "none":
            status.config(text="Not downloaded.")
            action.config(
                text="Download",
                command=lambda: self._card_download(tier, info),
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
        english = self.var_speech_service.get() == "us_english"
        if state == tile["state"] and english == tile.get("english"):
            return
        tile["state"], tile["english"] = state, english

        bar, status, switch = tile["bar"], tile["status"], tile["switch"]
        download, delete = tile["download"], tile["delete"]
        cancel = tile["cancel"]
        cancel.pack_forget()
        download.config(state="normal" if english else "disabled")
        switch.config(state="normal" if english else "disabled")
        download.pack_forget()
        delete.pack_forget()
        switch.pack_forget()
        if state == "download":
            bar.config(mode="determinate", maximum=100, value=0)
            bar.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(4, 0))
            if config.GRAMMAR_BACKEND == "s1":
                cancel.pack(side="left")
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
            status.config(text="Not downloaded. Off." if english else "English only.")
            download.pack(side="left")
            return
        self.var_local_grammar.set(state == "on")
        switch.pack(side="right")
        status.config(text="English only." if not english else
                      "On." if state == "on" else "Off. Delete frees 0.5 GB.")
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
            except grammar_engine.DownloadCancelled:
                pass  # the card goes back to Download
            except Exception as exc:
                self._model_errors.append(
                    f'Could not download "S1-mini" by "Superwhisper":\n{exc}'
                )
            finally:
                self._grammar_op = None

        threading.Thread(target=work, daemon=True).start()

    def _grammar_delete(self):
        if not messagebox.askyesno(
            APP_NAME,
            'Remove "S1-mini" by "Superwhisper"?\n\n'
            "This frees about 0.5 GB. “Cleaned up” dictations will keep "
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
        self._render_others()
        self._render_local_download()
        self._render_ram()
        self._render_groq()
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
        """'With the Canary voice model and Optimize Narration on, Talkative
        uses about 2.3 GB of RAM.' -- for the voice model the chosen
        language will be typed with."""
        service, size = self.var_speech_service.get(), config.MODEL_SIZE
        if not languages.local_ok(service, size):
            size = (model_manager.model_for_language(service, config.PREVIOUS_VOICE_MODEL)
                    or model_manager.MODELS[model_manager.tiers_for(service)[0]]["size"])
        tier = model_manager.tier_for_size(size) or model_manager.DEFAULT_TIER
        combo = f"{model_manager.MODELS[tier]['label']} voice model"
        grammar = False
        if service == "us_english":
            grammar = config.ENABLE_GRAMMAR_ENGINE and grammar_engine.is_installed()
            combo += f" and Optimize Narration {'on' if grammar else 'off'}"
        text = (f"With the {combo}, {APP_NAME} uses about "
                f"{model_manager.gb(model_manager.ram_mb(size, grammar))} of RAM.")
        if text == self._ram_text:
            return
        self._ram_text = text
        self.ram_label.config(text=text)
        self.ram_label.pack(anchor="w", pady=(0, 4))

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
            done = grammar_engine.downloaded_mb()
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
        for tile in self._tiles.values():
            # A model that isn't downloaded can be picked too: picking it
            # downloads it, then switches (2026-11-29, user: a radio you
            # can't click, in a grey you can't see, looked broken).
            ok = not busy
            want = "normal" if ok else "disabled"
            if str(tile["radio"].cget("state")) != want:
                tile["radio"].config(state=want)

    def _want_language(self, tier, info):
        """A language picked in the list but not saved yet goes with the
        model picked for it: saved once the switch to that model works."""
        service = self.var_speech_service.get()
        wanted = (service != config.SPEECH_SERVICE
                  and service in model_manager.languages_of(info["size"]))
        self._language_after = (tier, service) if wanted else None

    def _card_download(self, tier, info):
        # The model the language or the app is waiting for is used as soon
        # as it is here; any other is only downloaded.
        service = self.var_speech_service.get()
        if (info["size"] == config.MODEL_SIZE
                or languages.needed_tier(service, config.MODEL_SIZE) == tier):
            self._use_after_download = tier
            self._want_language(tier, info)
        self._model_download(tier, info)

    def _voice_picked(self, tier, info):
        if info["size"] == config.MODEL_SIZE or self._model_ops:
            return
        self._want_language(tier, info)
        if not model_manager.is_downloaded(info["size"]):
            self._use_after_download = tier
            self._model_download(tier, info)
            return
        self._model_use(tier, info)

    def _model_use(self, tier, info):
        if self.model_controller is None:
            return
        self._model_ops[tier] = "load"
        # Picked through a language's button: the model is built for that
        # language, which is saved once the switch works.
        pending, self._language_after = self._language_after, None
        before = config.SPEECH_SERVICE
        if pending and pending[0] == tier:
            config.SPEECH_SERVICE = pending[1]

        def done(ok):
            if pending and pending[0] == tier:
                if ok:
                    settings.save({"speech_service": pending[1]})
                else:
                    config.SPEECH_SERVICE = before
            self._model_ops.pop(tier, None)

        self.model_controller.reload(info["size"], on_done=done)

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
        # The model to switch to first: a downloaded one that types the same
        # language, the default first.
        other_tiers = [t for t in model_manager.tiers_for(config.SPEECH_SERVICE)
                       if t != tier
                       and model_manager.is_downloaded(model_manager.MODELS[t]["size"])]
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

