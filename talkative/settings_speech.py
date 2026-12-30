"""
Settings > Speech: the voice models that turn speech into text on this
PC. Mixed into settings_window._SettingsWindow, so `self` is the Settings
window.

Design (2026-12-26): docs/mockups/speech_winter_window.html, plan
docs/PLAN_SPEECH_WINTER.md. Top to bottom: the language (the switch beside
the page title) and one line saying where your voice goes; two model cards,
pick one, each with its wait, download size and memory; then for English
the optional grammar model and the own Groq key (groq_direct.py), or for
Hindi how to write it. No outlines: soft fills, a stronger one on the
chosen card, an outline only for keyboard focus. Model files nothing uses
any more sit beside the Save button.

A model in use can't be deleted, nor the last one (model_manager.
can_delete), and every delete asks first.

The model cards, the grammar switch, the Hindi style and the Groq key act
at once; a language picked at the top is saved with Save, or with the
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
    llama_engine,
    model_manager,
    secret_store,
    settings,
    updater,
)

APP_NAME = "Talkative"
GROQ_KEYS_URL = "https://console.groq.com/keys"

# The line under the page title.
# Settings text is label-like ("Local", "Download", "Requires..."), not
# conversational (user's decision, 2026-12-28).
_LOCAL_LINE = "Status: Local. Audio stays on this PC."
_GROQ_LINE = "Status: Online. Audio is sent to Groq."
_GROQ_DIAG_LINE = ("Status: Online. Audio is sent to Groq, and to the developer "
                   "as diagnostic data.")
_GROQ_PAUSED = "Status: Local. Groq limit reached. Audio stays on this PC."
_DIAG_LINE = ("Status: Local. Diagnostic data is on: recordings are sent to "
              "the developer.")
# Beside the two section titles.
_OFFLINE_NOTE = "Runs on this PC. No internet required. Unlimited."
_OFFLINE_WAITS = "Backup. Used only when Groq is unavailable."
_ONLINE_NOTE = "Runs on Groq servers. Requires internet and an API key."

# Under "Text display" on each card, after the model's own time.
_WAIT_FOR = " for\n10 seconds of speech"
# The model isn't named here (user, 2026-12-28); its licence wants the name
# kept, so About > Credits, README and the notices file carry it.
_GRAMMAR_TEXT = "Runs on this PC. Download: 0.5 GB."
# What the engine really makes of these words (run through it, not made up).
_GRAMMAR_EXAMPLE = ("Example: \u201csend it to ravi on monday no wait tuesday\u201d "
                    "\u2192 \u201cSend it to Ravi on Tuesday.\u201d")
# Groq's value among the voice radios; the others are model tiers.
_GROQ = "groq"
_LANGUAGE_NAMES = {"us_english": "English", "hindi": "Hindi"}

# Hindi's output styles (hindi_text): (id, label), and the sentence each is
# shown with, converted by the same rules that type a dictation.
_HINDI_BETA = "Beta: recognition errors are possible. Review the text before sending."
_HINDI_STYLES = (("roman", "English letters"), ("devanagari", "Hindi letters"),
                 ("mixed", "Mixed"))
_HINDI_EXAMPLE = "कल की मीटिंग 5:30 बजे है।"
_HINDI_FONT = "Nirmala UI"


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
        self._build_local_lang(self._title_rows["Speech"])
        # Beside the title, so the page (and the window) is no taller.
        self.transcribe_button = ttk.Button(
            self._title_rows["Speech"], text="Transcribe a file…", style="Canvas.TButton",
            command=self._open_file_window)
        self.transcribe_button.pack(side="right", padx=(0, 10))
        self.transcribe_button.bind("<Return>", lambda e: self.transcribe_button.invoke())

        line = ttk.Frame(f, style="Canvas.TFrame")
        line.pack(fill="x", pady=(0, 14))
        self._intro_icon = ttk.Label(line, image=self._icons["lock"], style="Canvas.TLabel")
        self._intro = ttk.Label(line, style="Canvas.TLabel", wraplength=640, justify="left")
        self._intro.pack(side="left", anchor="w")
        self._intro_state = None

        self._offline_tag, self._offline_note = self._mode_head(f, "pc", "Local")
        self._build_models(f)

    def _mode_head(self, parent, icon, title, pady=(0, 8)):
        """A section title, Local or Online: (its Active / Inactive tag,
        the note beside it), filled in by _render_modes."""
        head = ttk.Frame(parent, style="Canvas.TFrame")
        head.pack(fill="x", pady=pady)
        ttk.Label(head, image=self._icons[icon], style="Canvas.TLabel").pack(
            side="left", padx=(0, 8))
        ttk.Label(head, text=title, style="SpeechHead.TLabel").pack(side="left")
        tag = ttk.Label(head, style="PageOff.TLabel")
        tag.pack(side="left", padx=(8, 0))
        note = ttk.Label(head, style="CanvasMuted.TLabel")
        note.pack(side="left", padx=(10, 0))
        return tag, note

    def _open_file_window(self):
        transcribe = getattr(self.model_controller, "transcribe", None)
        if transcribe is not None:
            transcribe()

    def _build_local_lang(self, parent):
        """English / Hindi, one switch (a third segment for someone whose
        saved language is neither). Saved with Save."""
        seg = ttk.Frame(parent, style="Seg.TFrame", padding=3)
        seg.pack(side="right")
        self.lang_buttons = {}
        for i in self._languages:
            label = languages.LABELS[i] + (" (beta)" if i in languages.BETA else "")
            b = ttk.Radiobutton(seg, text=label, value=i,
                                variable=self.var_speech_service, style="Seg.TRadiobutton",
                                command=self._local_lang_picked)
            b.pack(side="left")
            b.bind("<Return>", lambda e, b=b: b.invoke())
            self.lang_buttons[i] = b

    def _local_lang_picked(self, _event=None):
        self._build_tiles()
        self._render_speech()

    def _measure_speech(self):
        """The Speech page's size, the largest over its languages
        (settings_window sizes the window to it before showing it, so
        nothing moves when the language changes)."""
        chosen = self.var_speech_service.get()
        width = height = 0
        for service in [i for i in self._languages if i != chosen] + [chosen]:
            self.var_speech_service.set(service)
            self._build_tiles()
            self._render_speech()
            self.root.update_idletasks()
            page = self._pages["Speech"]
            width = max(width, page.winfo_reqwidth())
            height = max(height, page.winfo_reqheight())
        return width, height

    def _render_speech(self):
        self._show_lower()
        self._sync_voice_radios()
        for tier in self._tiles:
            self._render_model_tile(tier)
        self._render_grammar_tile()
        self._render_groq()
        self._render_intro()
        self._render_old()
        if getattr(self, "page", None) in getattr(self, "_pages", {}):
            self._fit_scroll()

    # ---------------- Save ----------------

    def _speech_values(self, values):
        """Add the Speech page's Save-time values to `values`."""
        values["speech_service"] = self.var_speech_service.get()

    # ---------------- where your voice goes ----------------

    def _groq_in_use(self):
        """English goes to the user's own Groq key right now (app._groq_on,
        and the limit isn't used up)."""
        return self._groq_chosen() and groq_direct.limit_state() != "reached"

    def _groq_chosen(self):
        return bool(self.var_speech_service.get() == "us_english"
                    and config.USE_OWN_GROQ_KEY and groq_direct.saved()
                    and not groq_direct.refused())

    def _intro_line(self):
        """(kind, text) for the line under the title. What dictation still
        needs comes first; then whatever leaves this PC, said plainly."""
        need = self._local_need()
        if need:
            return "need", need
        if self._groq_in_use():
            if groq_direct.limit_state() == "near":
                return "need", (f"{_GROQ_LINE} Limit almost reached: "
                                f"{self._groq_left_text()}.")
            return "online", _GROQ_DIAG_LINE if config.SEND_DIAGNOSTICS else _GROQ_LINE
        if config.SEND_DIAGNOSTICS:
            return "diagnostics", _DIAG_LINE
        if self._groq_chosen():
            return "need", _GROQ_PAUSED
        return "local", _LOCAL_LINE

    @staticmethod
    def _groq_left_text():
        left = groq_direct.left_today()
        if left is None:
            return ""
        return f"{left} {'request' if left == 1 else 'requests'} left today"

    def _render_modes(self):
        """The tags of the Local and Online titles: one Active at a time."""
        online = self._groq_in_use()
        if online:
            offline = ("Inactive", "PageOff.TLabel", _OFFLINE_WAITS)
        elif self._local_need():
            offline = ("Not ready", "PageOff.TLabel", _OFFLINE_NOTE)
        else:
            offline = ("Active", "PageTag.TLabel", _OFFLINE_NOTE)
        for tag, note, (text, style, line) in (
                (self._offline_tag, self._offline_note, offline),
                (self._online_tag, self._online_note,
                 ("Active", "PageNetTag.TLabel", _ONLINE_NOTE) if online
                 else ("Inactive", "PageOff.TLabel", _ONLINE_NOTE))):
            if (str(tag.cget("text")), str(note.cget("text"))) != (text, line):
                tag.config(text=text, style=style)
                note.config(text=line)

    def _render_intro(self):
        self._render_modes()
        state = self._intro_line()
        if state != self._intro_state:
            self._intro_state = state
            kind, text = state
            self._intro.config(text=text, style={"online": "Online.TLabel",
                                                 "need": "Need.TLabel"}.get(kind, "Canvas.TLabel"))
            if kind == "local":
                self._intro_icon.pack(side="left", padx=(0, 8), before=self._intro)
            else:
                self._intro_icon.pack_forget()
        while self._local_error:
            messagebox.showerror(APP_NAME, self._local_error.pop(0), parent=self.root)

    # ---------------- what the chosen model still needs ----------------

    def _active_size(self):
        """The voice model loaded now, or None."""
        active = getattr(self.model_controller, "active", None)
        if active is not None:
            return active()
        if self.model_controller is None or self.model_controller.has_model():
            return config.MODEL_SIZE
        return None

    def _protected(self):
        """The voice models in use: the chosen one and the loaded one."""
        return {s for s in (config.MODEL_SIZE, self._active_size()) if s}

    def _not_deletable(self):
        """_protected, and the models a file is being typed with."""
        lent = getattr(self.model_controller, "files_in_use", None)
        return self._protected() | set((lent() if lent else None) or ())

    def _local_need(self):
        """What dictation still needs, naming the model; "" when the chosen
        voice model is downloaded and types the chosen language. The button
        for it is on the model's card."""
        service, size = self.var_speech_service.get(), config.MODEL_SIZE

        def name(tier):
            return f"“{model_manager.MODELS[tier]['card_title']}”" \
                if "card_title" in model_manager.MODELS[tier] \
                else model_manager.shown_name(tier)

        tier = languages.needed_tier(service, size)
        if tier is not None:
            # One already on this PC that types it, before one to download.
            have = model_manager.model_for_language(service, config.PREVIOUS_VOICE_MODEL)
            tier = model_manager.tier_for_size(have) if have else tier
            info = model_manager.MODELS[tier]
            need = f"{languages.LABELS[service]} requires the {name(tier)} model."
            state = self._model_tile_state(tier, info["size"])
            if not model_manager.offered(tier):
                return f"{need} Not enough memory on this PC."
            if state == "download":
                return f"{need} Download in progress."
            if state == "load":
                return f"{need} Loading."
            if model_manager.is_downloaded(info["size"]):
                return f"{need} Select it below."
            return f"{need} Download it below ({info['download_gb']} GB)."
        if model_manager.is_downloaded(size):
            return ""
        tier = model_manager.tier_for_size(size) or model_manager.DEFAULT_TIER
        info = model_manager.MODELS[tier]
        chosen = name(tier)
        old = model_manager.tier_for_size(self._active_size() or "")
        until = f" {name(old)} is used until then." if old and old != tier else ""
        if self._model_tile_state(tier, info["size"]) == "download":
            return f"Downloading {chosen}." + (until or " Dictation starts when complete.")
        if until:
            return f"{chosen} is not downloaded.{until}"
        current = [t for t in model_manager.tiers_for(service) if model_manager.offered(t)]
        others = [name(t) for t in current
                  if t != tier and model_manager.is_downloaded(model_manager.MODELS[t]["size"])]
        if others:
            return f"{chosen} is not downloaded. Download it, or select {others[0]}."
        return (f"Voice model required. Download "
                f"{' or '.join(name(t) for t in current)} below.")

    # ---------------- cards ----------------

    def _part(self, parts, widget, style):
        """A widget inside a pickable card, restyled with the card."""
        widget.configure(style=style)
        parts.append((widget, style))
        return widget

    def _pick_card(self, parent, parts, padding=(16, 12)):
        box = ttk.Frame(parent, style="Pick.TFrame", padding=padding)
        return box

    def _paint(self, box, parts, selected, off=False):
        """`off`: greyed, for the models that wait while Groq is on."""
        box.state(["selected" if selected else "!selected"])
        prefix = "Sel." if selected else "Off." if off else ""
        for widget, style in parts:
            widget.configure(style=prefix + style)

    def _clickable(self, box, parts, radio):
        """A click anywhere on the card picks it; its outline shows while
        the radio button has the keyboard."""
        def click(_e):
            if radio.winfo_manager():
                radio.invoke()

        for widget in [box] + [w for w, _ in parts if not isinstance(w, ttk.Radiobutton)]:
            widget.bind("<Button-1>", click)
        radio.bind("<Return>", lambda e=None: radio.invoke())
        radio.bind("<FocusIn>", lambda e=None: box.state(["focus"]))
        radio.bind("<FocusOut>", lambda e=None: box.state(["!focus"]))

    # ---------------- Hindi ----------------

    def _build_hindi_style(self, f):
        """"Write it in", shown while Hindi is the language. Acts at once,
        like the model cards."""
        box = self._hindi_box = ttk.Frame(f, style="Canvas.TFrame")
        ttk.Label(box, text="Output script", style="SpeechHead.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        self.var_hindi_style = tk.StringVar(value=config.HINDI_STYLE)
        self._style_cards = {}
        for col, (style, label) in enumerate(_HINDI_STYLES):
            box.columnconfigure(col, weight=1, uniform="hindi")
            parts = []
            card = self._pick_card(box, parts, padding=(14, 9))
            card.grid(row=1, column=col, sticky="nsew", padx=(col * 4, 8 - col * 4))
            head = self._part(parts, ttk.Frame(card), "PickIn.TFrame")
            head.pack(fill="x")
            self._part(parts, ttk.Label(head, text=label), "PickHead.TLabel").pack(side="left")
            radio = self._part(parts, ttk.Radiobutton(
                head, value=style, variable=self.var_hindi_style,
                command=self._hindi_style_picked), "Pick.TRadiobutton")
            radio.pack(side="right")
            example = self._part(
                parts, ttk.Label(card, text=hindi_text.convert(_HINDI_EXAMPLE, style),
                                 font=(_HINDI_FONT, 11), wraplength=230), "PickText.TLabel")
            example.pack(anchor="w", pady=(2, 0))
            self._clickable(card, parts, radio)
            self._style_cards[style] = (card, parts, radio)
        ttk.Label(box, text=_HINDI_BETA, style="CanvasMuted.TLabel").grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(10, 0))
        self._paint_hindi()

    def _paint_hindi(self):
        for style, (card, parts, _radio) in self._style_cards.items():
            self._paint(card, parts, style == self.var_hindi_style.get())

    def _hindi_style_picked(self):
        config.HINDI_STYLE = self.var_hindi_style.get()
        settings.save({"hindi_style": config.HINDI_STYLE})
        self._paint_hindi()

    def _show_lower(self):
        """What goes under the cards: for English the grammar model and the
        online strip, for Hindi how to write it."""
        service = self.var_speech_service.get()
        self._render_modes()
        show = {"us_english": self._english_box, "hindi": self._hindi_box}.get(service)
        for box in (self._english_box, self._hindi_box):
            if box is not show and box.winfo_manager():
                box.pack_forget()
        if show is None:
            self._lower.configure(width=1, height=1)
        elif not show.winfo_manager():
            show.pack(fill="x")

    # ---------------- own Groq key (optional, English only) ----------------
    # Acts at once. The checking thread saves the key and writes
    # _groq_result; the poll loop is what touches widgets.

    def _build_groq(self, f):
        self._groq_busy = False
        self._groq_result = ""
        self._groq_clear = False  # empty the entry after a saved key
        self._groq_state = None
        self._groq_open = False   # the key field instead of the description
        self._online_tag, self._online_note = self._mode_head(f, "cloud", "Online")
        net = self._groq_box = ttk.Frame(f, style="Net.TFrame", padding=(16, 8))
        net.pack(fill="x")
        net.columnconfigure(1, weight=1)
        body = ttk.Frame(net, style="NetIn.TFrame")
        body.grid(row=0, column=1, sticky="w")
        # A strut: the strip keeps one height in every state.
        ttk.Frame(net, style="NetIn.TFrame", width=1, height=65).grid(row=0, column=3)

        top = ttk.Frame(body, style="NetIn.TFrame")
        top.grid(row=0, column=0, sticky="w")
        self._groq_info = ttk.Frame(top, style="NetIn.TFrame")
        ttk.Label(self._groq_info, text="Groq", style="NetTitle.TLabel").pack(
            side="left")
        self._groq_tag = ttk.Label(self._groq_info, style="NetTag.TLabel")
        self.groq_left = ttk.Label(self._groq_info, style="Net.TLabel")
        self.groq_left.pack(side="left", padx=(12, 0))
        self._groq_form = ttk.Frame(top, style="NetIn.TFrame")
        ttk.Label(self._groq_form, text="API key", style="Net.TLabel").pack(side="left")
        self.var_groq_key = tk.StringVar()
        self.groq_entry = ttk.Entry(self._groq_form, textvariable=self.var_groq_key,
                                    show="•", width=34, style="Net.TEntry")
        self.groq_entry.pack(side="left", padx=(8, 8))
        self.groq_entry.bind("<Return>", lambda e: self._groq_check())
        self.groq_check = ttk.Button(self._groq_form, text="Verify and use",
                                     style="Go.Net.TButton", command=self._groq_check)
        self.groq_check.pack(side="left")

        bottom = ttk.Frame(body, style="NetIn.TFrame")
        bottom.grid(row=1, column=0, sticky="w", pady=(2, 0))
        self.groq_status = ttk.Label(bottom, style="Net.TLabel", wraplength=480,
                                     justify="left")
        self.groq_status.pack(side="left")
        self.groq_link = ttk.Button(
            bottom, text="Get a free key", style="Link.Net.TButton",
            command=lambda: webbrowser.open(GROQ_KEYS_URL))

        buttons = ttk.Frame(net, style="NetIn.TFrame")
        buttons.grid(row=0, column=2, sticky="e", padx=(12, 0))
        self.groq_btn = ttk.Button(buttons, style="Go.Net.TButton", command=self._groq_toggle)
        self.groq_remove = ttk.Button(buttons, text="Remove key", style="Soft.Net.TButton",
                                      command=self._groq_forget)
        # One choice with the models' radios: picking one clears the others.
        self.groq_radio = ttk.Radiobutton(buttons, variable=self.var_voice, value=_GROQ,
                                          style="Net.TRadiobutton", command=self._groq_picked)
        self.groq_radio.pack(side="right", padx=(12, 0))
        self._clickable(net, [(w, "") for w in (
            body, top, self._groq_info, *self._groq_info.winfo_children(), bottom,
            self.groq_status)], self.groq_radio)

    def _groq_toggle(self):
        """Add key: the key field. Cancel: back to the description."""
        self._groq_open = not self._groq_open
        self._groq_result = ""
        if not self._groq_open:
            self.var_groq_key.set("")
        self._render_groq()
        (self.groq_entry if self._groq_open else self.groq_btn).focus_set()

    def _render_groq(self):
        saved = groq_direct.saved()
        stored = bool(config.GROQ_KEY_DPAPI)
        refused = groq_direct.refused()
        left = groq_direct.left_today()
        limit = groq_direct.limit_state()
        minutes = groq_direct.minutes_until_retry() if limit == "reached" else 0
        state = (self._groq_open, saved, config.GROQ_KEY_DPAPI, config.USE_OWN_GROQ_KEY,
                 left, refused, self._groq_busy, self._groq_result, limit, minutes)
        if state == self._groq_state:
            return
        self._groq_state = state
        if self._groq_clear:
            self._groq_clear = False
            self.var_groq_key.set("")
        on = saved and config.USE_OWN_GROQ_KEY and not refused
        busy = "disabled" if self._groq_busy else "normal"
        for widget in (self.groq_check, self.groq_remove, self.groq_radio):
            widget.config(state=busy)
        for widget in (self._groq_info, self._groq_form, self.groq_link, self.groq_btn,
                       self.groq_remove):
            widget.pack_forget()

        reached, near = on and limit == "reached", on and limit == "near"
        self._groq_tag.config(
            text="Limit reached" if reached else "Limit almost reached" if near else "In use",
            style="NetWarn.TLabel" if reached or near else "NetTag.TLabel")
        if on:
            self._groq_tag.pack(side="left", padx=(8, 0), before=self.groq_left)
        else:
            self._groq_tag.pack_forget()
        self._groq_box.state(["selected" if on and not reached else "!selected"])
        self.groq_left.config(text=self._groq_left_text() if on and not reached else "")
        if self._groq_open:
            self._groq_form.pack(side="left")
            self.groq_link.pack(side="left", padx=(10, 0))
            self.groq_btn.config(text="Cancel")
            self.groq_btn.pack(side="left")
        else:
            self._groq_info.pack(side="left")
            if not saved or refused:
                self.groq_btn.config(text="Add key")
                self.groq_btn.pack(side="left")
            if stored:
                self.groq_remove.pack(side="left", padx=(8, 0))

        if self._groq_busy:
            status = "Verifying the API key…"
        elif self._groq_result:
            status = self._groq_result
        elif refused:
            status = "API key rejected by Groq. Enter a new key."
        elif stored and not saved:
            status = "The saved API key cannot be read on this PC. Enter it again."
        elif self._groq_open:
            status = "Free key limit: about 100 requests per day."
        elif reached:
            status = ("Local model in use. Next Groq attempt in about "
                      f"{minutes} {'minute' if minutes == 1 else 'minutes'}.")
        elif near:
            status = "At the limit, dictation switches to the local model."
        elif on:
            status = "If Groq is unavailable, the local model is used."
        elif saved:
            status = "API key saved. Select to use Groq."
        else:
            sent = ("audio, the Auto Text list" if config.ENABLE_RECOGNITION_BIAS
                    else "audio")
            status = (f"Sends {sent} and the text before the cursor "
                      "to Groq (US). Requires a free API key.")
        self.groq_status.config(text=status)

    def _groq_check(self):
        if self._groq_busy:
            return
        candidate = self.var_groq_key.get().strip()
        if not candidate:
            self._groq_result = "Enter an API key."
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
                    self._groq_open = False
                    self._use_after_download = self._groq_off_after = None
                    problem = "API key verified. Groq is in use."
                self._groq_result = problem
            except Exception as exc:  # noqa: BLE001
                logging.getLogger(__name__).warning(
                    "could not save the Groq key (%s)", type(exc).__name__)
                self._groq_result = "The API key could not be saved."
            finally:
                self._groq_busy = False

        threading.Thread(target=work, daemon=True).start()

    def _groq_picked(self):
        """Groq's radio. Without a usable key it opens the key field, and
        the mark stays on the model in use until a key works."""
        if groq_direct.saved() and not groq_direct.refused():
            # A model still downloading doesn't take over afterwards.
            self._use_after_download = self._groq_off_after = None
            self._groq_open = False
            self._use_groq(True)
        elif self._groq_open:
            self.groq_entry.focus_set()
        else:
            self._groq_toggle()
        self._render_speech()

    def _use_groq(self, on):
        """Also called from the download thread: no widgets here."""
        config.USE_OWN_GROQ_KEY = on
        settings.save({"use_own_groq_key": on})
        self._groq_result = ""

    def _groq_forget(self):
        settings.forget(("groq_key_dpapi", "use_own_groq_key"))
        config.GROQ_KEY_DPAPI, config.USE_OWN_GROQ_KEY = "", False
        self._groq_result = "API key removed."
        self._render_speech()
        self.groq_btn.focus_set()

    # Model cards. Worker threads only write _model_ops / _model_errors;
    # a ~300ms poll loop on the Tk thread reads them and is the only thing
    # that touches widgets.

    def _build_models(self, f):
        self._ui_thread = threading.current_thread()
        self._model_ops = {}     # tier -> "download" | "load" | "delete"
        self._model_errors = []  # messages appended by workers, shown by the poll
        self._tiles = {}
        self._groq_off_after = None  # a model picked over Groq, still downloading
        # One radio per voice card and one for Groq: picking one switches at
        # once (no Save), like the grammar switch.
        self.var_voice = tk.StringVar(
            value=model_manager.tier_for_size(config.MODEL_SIZE) or model_manager.DEFAULT_TIER)
        cards = self._tiles_row = ttk.Frame(f, style="Canvas.TFrame")
        cards.pack(fill="x")
        for col in (0, 1):
            cards.columnconfigure(col, weight=1, uniform="tile")

        lower = self._lower = ttk.Frame(f, style="Canvas.TFrame")
        lower.pack(fill="x", pady=(14, 0))
        self._english_box = ttk.Frame(lower, style="Canvas.TFrame")
        self._build_groq(self._english_box)
        self._build_grammar_section(self._english_box)
        self._build_hindi_style(lower)
        self._build_old(self._bar)
        self._build_tiles()

        self._undoing = False
        self._render_speech()
        self._poll_models()

    def _build_tiles(self):
        """(Re)build the voice cards for the chosen language: one per model
        that types it and that this PC can hold, or already has. A model it
        can't hold gets one line in the empty place."""
        for child in self._tiles_row.winfo_children():
            child.destroy()
        self._tiles = {}
        service = self.var_speech_service.get()
        every = model_manager.tiers_for(service)
        tiers = [t for t in every if model_manager.offered(t)]
        for col, tier in enumerate(tiers[:2]):
            self._build_tile(tier, col)
        hidden = [f"{model_manager.MODELS[t]['card_title']}: not enough memory on this PC."
                  for t in every if t not in tiers and model_manager.available(t)]
        if hidden and len(tiers) < 2:
            ttk.Label(self._tiles_row, text="\n".join(hidden), style="CanvasMuted.TLabel",
                      wraplength=300, justify="left").grid(
                row=0, column=len(tiers), sticky="w", padx=(12, 0))

    def _build_tile(self, tier, col):
        info = model_manager.MODELS[tier]
        parts = []
        box = self._pick_card(self._tiles_row, parts)
        box.grid(row=0, column=col, sticky="nsew", padx=(col * 6, 6 - col * 6))
        head = self._part(parts, ttk.Frame(box), "PickIn.TFrame")
        head.pack(fill="x")
        # A strut: one title-row height with or without buttons.
        self._part(parts, ttk.Frame(head, width=1, height=32), "PickIn.TFrame").pack(
            side="left")
        self._part(parts, ttk.Label(head, text=info["card_title"]),
                   "PickTitle.TLabel").pack(side="left")
        tag = ttk.Label(head, text="In use", style="Tag.TLabel")
        radio = self._part(parts, ttk.Radiobutton(
            head, variable=self.var_voice, value=tier,
            command=lambda t=tier, i=info: self._voice_picked(t, i)), "Pick.TRadiobutton")
        action = ttk.Button(head, text="Download", style="Get.TButton",
                            command=lambda t=tier, i=info: self._card_download(t, i))
        delete = ttk.Button(head, text="Delete", style="Soft.TButton",
                            command=lambda t=tier, i=info: self._model_delete(t, i))
        # The line, with Update beside it: neither the title row (Delete) nor
        # the figures leave room for it. Same height with or without.
        row = self._part(parts, ttk.Frame(box), "PickIn.TFrame")
        row.pack(fill="x")
        self._part(parts, ttk.Frame(row, width=1, height=30), "PickIn.TFrame").pack(side="left")
        line = self._part(parts, ttk.Label(row, text=info["card_line"], wraplength=360),
                          "PickMuted.TLabel")
        line.pack(side="left")
        update = ttk.Button(row, text="Update", style="Get.TButton",
                            command=lambda t=tier, i=info: self._card_download(t, i))
        sample = self._part(parts, ttk.Label(box, text=info["card_sample"], wraplength=360),
                            "PickSample.TLabel")
        if model_manager.is_hindi(info["size"]):
            sample.configure(font=(_HINDI_FONT, 13))
        sample.pack(anchor="w", pady=(2, 0))

        # The two figures; while something is happening to the model, its
        # progress takes their place, with Cancel beside a download. Same
        # height either way.
        mid = self._part(parts, ttk.Frame(box), "PickIn.TFrame")
        mid.pack(fill="x", pady=(8, 0))
        self._part(parts, ttk.Frame(mid, width=1, height=44), "PickIn.TFrame").pack(side="left")
        facts = self._part(parts, ttk.Frame(mid), "PickIn.TFrame")
        figures = (("Text display", info["wait_10s"] + _WAIT_FOR),
                   ("Download", f"{info['download_gb']} GB"))
        for i, (name, value) in enumerate(figures):
            if i:
                self._part(parts, ttk.Frame(facts, width=1, height=34),
                           "PickLine.TFrame").grid(row=0, column=2 * i - 1, sticky="ns")
            cell = self._part(parts, ttk.Frame(facts), "PickIn.TFrame")
            cell.grid(row=0, column=2 * i, sticky="nw",
                      padx=(0 if i == 0 else 10, 0 if i == 2 else 10))
            self._part(parts, ttk.Label(cell, text=name), "PickCap.TLabel").pack(anchor="w")
            self._part(parts, ttk.Label(cell, text=value),
                       "PickText.TLabel" if i == 0 else "PickValue.TLabel").pack(anchor="w")
        busy = self._part(parts, ttk.Frame(mid), "PickIn.TFrame")
        status = self._part(parts, ttk.Label(busy, wraplength=360), "PickText.TLabel")
        status.pack(anchor="w")
        bar = ttk.Progressbar(busy, mode="indeterminate", length=240)
        bar.pack(anchor="w", pady=(4, 0))
        cancel = ttk.Button(mid, text="Cancel", style="Soft.TButton",
                            command=lambda t=tier, i=info: self._model_cancel(t, i))
        self._clickable(box, parts, radio)
        self._tiles[tier] = {
            "info": info, "box": box, "parts": parts, "radio": radio, "tag": tag,
            "facts": facts, "busy": busy, "status": status, "bar": bar,
            "action": action, "delete": delete, "line": line, "update": update,
            "cancel": cancel, "state": None, "look": None,
        }

    # Model files nothing uses any more: a retired model, the grammar model
    # used before "S1-mini". Beside the Save button, on this page only.

    def _build_old(self, bar):
        self._old_box = ttk.Frame(bar, style="Canvas.TFrame")
        self._old_label = ttk.Label(self._old_box, style="CanvasMuted.TLabel")
        self._old_label.pack(side="left")
        self.old_delete = ttk.Button(self._old_box, text="Delete", style="Canvas.TButton",
                                     command=self._old_delete)
        self.old_delete.pack(side="left", padx=(10, 0))
        self._old_shown = None

    def _old_items(self):
        """(key, name, size on disk in MB) for each that may be deleted: not
        in use, and never the last voice model."""
        items = []
        for tier, info in model_manager.MODELS.items():
            if (info.get("retired") and model_manager.is_downloaded(info["size"])
                    and tier not in self._model_ops
                    and model_manager.can_delete(info["size"], self._protected())):
                items.append((tier, f"{info['label']} voice model", info["download_mb"]))
        d = grammar_engine.old_model_dir()
        if d is not None:
            items.append(("old_grammar", "old grammar model", model_manager.folder_mb(d)))
        return items

    def _render_old(self):
        items = self._old_items() if getattr(self, "page", None) == "Speech" else []
        total = model_manager.gb(sum(mb for _, _, mb in items))
        shown = total if items else ""
        if shown == self._old_shown:
            return
        self._old_shown = shown
        if items:
            self._old_label.config(text=f"Unused old models: {total}")
            self._old_box.pack(side="left", before=self.saved_label, padx=(0, 12))
        else:
            self._old_box.pack_forget()

    # ---------------- delete ----------------

    def _delete_dialog(self, text):
        """"Are you certain?" with Keep as the safe answer: Enter, Esc and
        closing it all keep. -> (window, [True once Delete is pressed])."""
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.title("Are you certain?")
        win.resizable(False, False)
        win.configure(bg=self._bg)
        answer = [False]
        box = ttk.Frame(win, style="Canvas.TFrame", padding=(24, 18, 24, 16))
        box.pack(fill="both", expand=True)
        ttk.Label(box, text="Are you certain?", style="DialogHead.TLabel").pack(anchor="w")
        ttk.Label(box, text=text, style="Canvas.TLabel", wraplength=380,
                  justify="left").pack(anchor="w", pady=(8, 16))
        row = ttk.Frame(box, style="Canvas.TFrame")
        row.pack(anchor="e")

        def close(delete=False):
            answer[0] = delete
            win.destroy()

        win.delete_button = ttk.Button(row, text="Delete", style="Canvas.TButton",
                                       command=lambda: close(True))
        win.delete_button.pack(side="left", padx=(0, 8))
        win.keep_button = ttk.Button(row, text="Keep", style="Canvas.Accent.TButton",
                                     command=close)
        win.keep_button.pack(side="left")
        for key in ("<Return>", "<KP_Enter>", "<Escape>"):
            win.bind(key, lambda e: close())
        win.protocol("WM_DELETE_WINDOW", close)
        return win, answer

    def _show_dialog(self, win):
        """Over the middle of Settings, with the keyboard on Keep."""
        win.transient(self.root)
        win.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_reqheight()) // 3
        win.geometry(f"+{max(0, x)}+{max(0, y)}")
        win.deiconify()
        win.keep_button.focus_set()
        win.grab_set()

    def _ask_delete(self, text):
        win, answer = self._delete_dialog(text)
        self._show_dialog(win)
        self.root.wait_window(win)
        return answer[0]

    def _delete_question(self, tier, info):
        text = (f"Delete “{info.get('card_title', info['label'])}” "
                f"({info['download_gb']} GB)?\n\n"
                "You can download it again at any time.")
        for language in info["languages"]:
            if language not in _LANGUAGE_NAMES:
                continue
            others = [t for t, i in model_manager.MODELS.items()
                      if t != tier and language in i["languages"]
                      and model_manager.is_downloaded(i["size"])]
            if not others:
                text += (f" To dictate in {_LANGUAGE_NAMES[language]} again you will "
                         "need to download it.")
        return text

    def _model_delete(self, tier, info):
        size = info["size"]

        def allowed():
            return (not self._model_ops
                    and model_manager.can_delete(size, self._not_deletable()))

        if not allowed() or not self._ask_delete(self._delete_question(tier, info)):
            return
        # Things may have moved while the question was on screen.
        if not allowed():
            messagebox.showinfo(
                APP_NAME, "Model in use. Not deleted.", parent=self.root)
            return
        self._model_ops[tier] = "delete"

        def work():
            try:
                model_manager.delete(size, in_use=self._not_deletable())
            finally:
                self._model_ops.pop(tier, None)

        threading.Thread(target=work, daemon=True).start()

    def _old_delete(self):
        items = self._old_items()
        if not items:
            return
        names = ", ".join(name for _, name, _ in items)
        total = model_manager.gb(sum(mb for _, _, mb in items))
        if not self._ask_delete(f"Delete the old models ({total}): {names}?\n\n"
                                "Talkative no longer uses them."):
            return
        asked = {key for key, _, _ in items}
        for key, _, _ in self._old_items():
            if key not in asked:
                continue
            if key == "old_grammar":
                grammar_engine.delete_old_model()
            else:
                model_manager.delete(model_manager.MODELS[key]["size"],
                                     in_use=self._not_deletable())
        self._render_old()

    # ---------------- grammar ----------------

    def _build_grammar_section(self, f):
        # Opt-in since 2026-11-11 (measured: rarely helps, often more than
        # half of Local's wait). Like the voice model card, it acts at once
        # -- the switch doesn't wait for Save -- and it only shows once the
        # model is downloaded, so it never claims "on" for a missing model.
        self._grammar_shown = model_manager.grammar_offered(
            grammar_engine.is_installed() or grammar_engine.is_downloading())
        self.var_local_grammar = tk.BooleanVar(value=config.ENABLE_GRAMMAR_ENGINE)
        self._grammar_op = None
        # Its own strip, marked for both sections: the same step cleans up
        # what the offline models and Groq hear (app._process_audio_inner).
        box = ttk.Frame(f, style="Slim.TFrame", padding=(16, 7))
        box.pack(fill="x", pady=(16, 0))
        ttk.Frame(box, style="SlimIn.TFrame", width=1, height=48).pack(side="left")
        body = ttk.Frame(box, style="SlimIn.TFrame")
        body.pack(side="left")
        head = ttk.Frame(body, style="SlimIn.TFrame")
        head.pack(anchor="w")
        ttk.Label(head, text="Grammar check", style="SlimTitle.TLabel").pack(side="left")
        ttk.Label(head, text="Applies to", style="SlimMuted.TLabel").pack(
            side="left", padx=(14, 6))
        for name in ("Local", "Online"):
            ttk.Label(head, text=name, style="SlimTag.TLabel").pack(side="left", padx=(0, 6))
        ttk.Label(body, text=_GRAMMAR_EXAMPLE, style="SlimMuted.TLabel").pack(
            anchor="w", pady=(2, 0))
        line = ttk.Frame(body, style="SlimIn.TFrame")
        line.pack(anchor="w", pady=(2, 0))
        status = ttk.Label(line, text=_GRAMMAR_TEXT, style="SlimMuted.TLabel")
        status.pack(side="left")
        bar = ttk.Progressbar(line, mode="indeterminate", length=90)
        buttons = ttk.Frame(box, style="SlimIn.TFrame")
        buttons.pack(side="right")
        switch = ttk.Checkbutton(buttons, variable=self.var_local_grammar,
                                 style="Slim.Switch.TCheckbutton",
                                 command=self._grammar_switched)
        download = ttk.Button(buttons, text="Download", command=self._grammar_download,
                              style="Slim.TButton")
        delete = ttk.Button(buttons, text="Delete", command=self._grammar_delete,
                            style="Slim.TButton")
        cancel = ttk.Button(buttons, text="Cancel", command=grammar_engine.cancel_download,
                            style="Slim.TButton")
        if not self._grammar_shown:
            status.config(text="Not enough memory on this PC.")
        self._grammar_tile = {
            "cancel": cancel,
            "box": box, "status": status, "bar": bar, "switch": switch,
            "download": download, "delete": delete, "state": None,
        }
        return box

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
        if model_manager.downloading(size):
            return "download"  # started before this window was opened
        # The app's own setup download (new install, or the move from
        # Cloud): shown as downloading, so nobody starts a second one.
        setting_up = getattr(self.model_controller, "setting_up", None)
        if setting_up is not None and setting_up() == size:
            return "download"
        if not model_manager.is_downloaded(size):
            return "none"
        if size in self._protected():
            return "in_use"
        return "not_in_use"

    def _render_model_tile(self, tier):
        tile = self._tiles[tier]
        info = tile["info"]
        state = self._model_tile_state(tier, info["size"])

        if state != tile["state"]:
            tile["state"] = state
            bar, status = tile["bar"], tile["status"]
            bar.stop()
            busy = state in ("download", "load", "delete")
            (tile["facts"] if busy else tile["busy"]).pack_forget()
            (tile["busy"] if busy else tile["facts"]).pack(side="left", fill="x")
            if state == "download":
                bar.config(mode="determinate", maximum=100, value=0)
                self._show_download_progress(tier)
            elif state in ("load", "delete"):
                # How long a load takes can't be measured as it goes (unlike
                # a download's bytes), so a moving bar plus the usual time.
                status.config(text="Deleting…" if state == "delete" else
                              f"Loading… this takes {info['load_note']}.")
                bar.config(mode="indeterminate")
                bar.start(12)

        # While Groq does the work every card is greyed and the model that
        # would take over says Backup. Every card always has its radio
        # (user, 2026-12-28): picking one leaves Groq.
        off = self._groq_in_use()
        backup = state == "in_use" and off
        selected = not off and (state == "in_use" or self.var_voice.get() == tier)
        deletable = (state == "not_in_use"
                     and model_manager.can_delete(info["size"], self._not_deletable()))
        # A corrected version of a model that is already here: offered on its
        # card, and the old files go on working until it is downloaded.
        update = (state in ("in_use", "not_in_use")
                  and model_manager.update_available(info["size"]))
        cancel = state == "download" and model_manager.can_cancel(info["size"])
        look = (state, selected, backup, off, deletable, update, cancel)
        if look == tile["look"]:
            return
        tile["look"] = look
        for widget in (tile["tag"], tile["radio"], tile["action"], tile["delete"], tile["update"],
                       tile["cancel"]):
            widget.pack_forget()
        tile["radio"].pack(side="right")
        if state == "in_use":
            tile["tag"].config(text="Backup" if backup else "In use",
                               style="Backup.TLabel" if backup else "Tag.TLabel")
            tile["tag"].pack(side="left", padx=(8, 0))
        elif state == "none":
            tile["action"].pack(side="right", padx=(0, 10))
        elif deletable:
            tile["delete"].pack(side="right", padx=(0, 10))
        if update:
            tile["update"].pack(side="right")
        if cancel:
            tile["cancel"].pack(side="right")
        tile["line"].config(text=info.get("update_line", "Update available.")
                            if update else info["card_line"])
        self._paint(tile["box"], tile["parts"], selected, off)

    def _grammar_tile_state(self):
        if self._grammar_op is not None:
            return self._grammar_op
        if grammar_engine.is_downloading():
            return "download"   # started elsewhere (Local setup's background stage)
        return "installed" if grammar_engine.is_installed() else "none"

    def _render_grammar_tile(self):
        if not self._grammar_shown:
            return
        tile = self._grammar_tile
        state = self._grammar_tile_state()
        if state == "installed":
            state = "on" if config.ENABLE_GRAMMAR_ENGINE else "off"
        if state == tile["state"]:
            return
        tile["state"] = state

        bar, status, switch = tile["bar"], tile["status"], tile["switch"]
        download, delete, cancel = tile["download"], tile["delete"], tile["cancel"]
        for widget in (cancel, download, delete, switch):
            widget.pack_forget()
        bar.stop()
        bar.pack_forget()
        if state in ("download", "delete"):
            bar.config(mode="indeterminate" if state == "delete" else "determinate",
                       maximum=100, value=0)
            bar.pack(side="left", padx=(12, 0))
            if state == "delete":
                status.config(text="Deleting…")
                bar.start(12)
                return
            if config.GRAMMAR_BACKEND == "s1":
                cancel.pack(side="right")
            self._show_download_progress(None)
            return
        status.config(text=_GRAMMAR_TEXT)
        if state == "none":
            download.pack(side="right")
            return
        self.var_local_grammar.set(state == "on")
        delete.pack(side="right", padx=(12, 0))
        switch.pack(side="right")

    def _grammar_download(self):
        self._grammar_op = "download"

        def work():
            try:
                grammar_engine.download()
                # Downloading it from here also turns it on.
                config.ENABLE_GRAMMAR_ENGINE = True
                settings.save({"local_grammar": True})
                grammar_engine.load_if_used()
            except grammar_engine.DownloadCancelled:
                pass  # the row goes back to Download
            except Exception as exc:
                self._model_errors.append(
                    f"Could not download Grammar check:\n{exc}"
                )
            finally:
                self._grammar_op = None

        threading.Thread(target=work, daemon=True).start()

    def _grammar_delete(self):
        if not self._ask_delete(
            "Delete Grammar check (0.5 GB)?\n\n"
            "Dictation keeps working without it. You can download it again at any time."
        ) or self._grammar_op is not None:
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
        self._sync_voice_radios()
        for tier in self._tiles:
            self._render_model_tile(tier)
            if self._tiles[tier]["state"] == "download":
                self._show_download_progress(tier)
        self._render_grammar_tile()
        if self._grammar_shown and self._grammar_tile["state"] == "download":
            self._show_download_progress(None)
        self._render_groq()
        self._render_intro()
        self._render_old()
        self._render_undo()
        while self._model_errors:
            messagebox.showerror(APP_NAME, self._model_errors.pop(0), parent=self.root)
        self.root.after(300, self._poll_models)

    def _render_undo(self):
        """"Undo last update" (a model update), on the About page while it
        can still be undone."""
        button = getattr(self, "undo_btn", None)
        if button is None:
            return  # About isn't built yet
        grace = updater.get_status()["grace"]
        if self._undoing:
            button.config(text="Undoing…", state="disabled")
        elif grace:
            button.config(text=f"Undo last update (available for your next "
                               f"{max(0, grace.get('words_left', 0))} words)",
                          state="normal")
            button.pack(anchor="w", pady=(6, 0))
        else:
            button.pack_forget()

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
        cancel = threading.Event()

        def work():
            ok = False
            try:
                model_manager.download(info["size"], cancel=cancel)
                ok = not cancel.is_set()  # pressed too late: it is here, but not switched to
            except llama_engine.DownloadCancelled:
                pass  # the card goes back to Download
            except Exception as exc:
                self._model_errors.append(
                    f"Could not download “{info['card_title']}”:\n{exc}"
                )
            finally:
                self._model_ops.pop(tier, None)
            # A model picked before it was downloaded is switched to here,
            # not in the window's poll, so it still happens when Settings
            # was closed during the download (review 2026-12-05).
            if ok and self._use_after_download == tier:
                self._use_after_download = None
                if self._groq_off_after == tier:
                    self._groq_off_after = None
                    self._use_groq(False)
                if not self._model_ops and model_manager.is_downloaded(info["size"]):
                    self._model_use(tier, info)

        threading.Thread(target=work, daemon=True).start()

    def _model_cancel(self, tier, info):
        """Stop this download. The model in use stays, also when this one was
        picked to take over once it was here."""
        model_manager.cancel_download(info["size"])
        if self._use_after_download == tier:
            self._use_after_download = None
        if self._groq_off_after == tier:
            self._groq_off_after = None
        if self._language_after and self._language_after[0] == tier:
            self._language_after = None
        self._render_model_tile(tier)
        self._show_download_progress(tier)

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
            if model_manager.cancelling(tile["info"]["size"]):
                tile["status"].config(text="Cancelling…")
                return
            done = model_manager.speech_download_mb(tile["info"]["size"])
            needed = tile["info"]["download_mb"]
        pct = model_manager.download_percent(done, needed)
        tile["bar"].config(value=pct)
        # The window's size is fixed while Settings is open, so text whose
        # width changes with its digits can't shake it.
        tile["status"].config(
            text=f"Downloading… {pct}% ({min(int(done), needed)} of {needed} MB)")

    def _sync_voice_radios(self):
        """Radios follow the model actually in use (so a failed switch
        snaps back), and can only pick a downloaded model while nothing
        is downloading, loading or deleting."""
        busy = bool(self._model_ops) or self.model_controller is None
        loading = next((t for t, op in self._model_ops.items() if op == "load"), None)
        in_use = (_GROQ if self._groq_chosen()
                  else loading or model_manager.tier_for_size(config.MODEL_SIZE))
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
        if model_manager.downloading(info["size"]):
            return
        # The model the language or the app is waiting for is used as soon
        # as it is here; any other is only downloaded.
        service = self.var_speech_service.get()
        if (info["size"] == config.MODEL_SIZE
                or languages.needed_tier(service, config.MODEL_SIZE) == tier):
            self._use_after_download = tier
            self._want_language(tier, info)
        self._model_download(tier, info)

    def _voice_picked(self, tier, info):
        if self._model_ops or model_manager.downloading(info["size"]):
            return
        here = model_manager.is_downloaded(info["size"])
        groq = self._groq_chosen()
        if groq and here:
            self._use_groq(False)
            self._render_speech()
        if info["size"] == config.MODEL_SIZE and (here or not groq):
            return
        self._want_language(tier, info)
        if not here:
            # Groq goes on working until the model is here.
            self._use_after_download = tier
            self._groq_off_after = tier if groq else None
            self._model_download(tier, info)
            return
        self._model_use(tier, info)

    def _model_use(self, tier, info):
        if self.model_controller is None:
            return
        self._model_ops[tier] = "load"
        # Say "Loading…" now, not at the next poll: a fast load could keep
        # the window from drawing until it is over.
        # Not from the download thread: Settings may be closed by then, and an
        # error here kept the switch from happening (review 2026-12-28).
        if threading.current_thread() is self._ui_thread and tier in self._tiles:
            self._sync_voice_radios()
            self._render_model_tile(tier)
            self.root.update_idletasks()
        # Picked through a language's button: the model is built for that
        # language, which is saved once the switch works.
        pending, self._language_after = self._language_after, None
        before = config.SPEECH_SERVICE
        if pending and pending[0] == tier:
            config.SPEECH_SERVICE = pending[1]

        def done(ok):
            if pending and pending[0] == tier:
                if ok:
                    # Closing Settings meanwhile read the old language back
                    # from the file (review 2026-12-28).
                    config.SPEECH_SERVICE = pending[1]
                    settings.save({"speech_service": pending[1]})
                else:
                    config.SPEECH_SERVICE = before
            self._model_ops.pop(tier, None)

        self.model_controller.reload(info["size"], on_done=done)
