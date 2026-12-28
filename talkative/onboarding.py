"""
The setup window: downloads this PC's voice model, with a progress bar.

Talkative is Local-only since 1.3.28 (PROJECT_CHECKS "Feature
2026-12-05"), so there is no Cloud/Local choice any more. Two cases use
this window, each with its own wording:

- "first": a fresh install. The model for this PC
  (model_manager.default_size) downloads at once; dictation starts when
  it's ready, and the try-it-now box opens after the model loads.
- "move": an install that used Talkative Cloud. Dictation keeps going
  through the Worker until the model is ready (app._set_up_local), then
  moves to this PC for good. One line says when a saved Groq key or a
  language was dropped.

The download itself runs in app._set_up_local, not here: closing the
window (Hide or the X) leaves it running, and it's tried again every
app.MOVE_RETRY_SECONDS after a failure. This window only polls
`status()` and draws it.

- "upgrade": the model used before is retired (model_manager). It keeps
  working until the new one is ready (app._start_upgrade).

Built as a tk.Toplevel on the shared overlay thread (overlay_thread.py:
several tk.Tk() roots across threads crashed the app).
"""

import threading

from . import app_icon, cloud_client, config, hardware, model_manager, overlay_thread, settings

_lock = threading.Lock()
_window = None
CLOSE_AFTER_READY_MS = 2500


def is_open():
    return _window is not None


def show(kind, status, on_retry, notes=(), on_hide=None):
    """Open the window (once at a time). `status()` returns a dict with
    "state" ("downloading" | "failed" | "ready") and "error" (text);
    `on_retry()` starts the download again at once; `notes` are extra
    lines (a dropped key or language); `on_hide()` runs when the user
    closes it before the model is ready."""
    global _window
    with _lock:
        if _window is not None:
            return
        _window = "opening"
    overlay = overlay_thread.get()
    overlay._ready.wait(timeout=3)
    if overlay._failed:
        _window = None
        return
    overlay.build(lambda: _build(overlay, kind, status, on_retry, list(notes), on_hide))


def _texts(kind, info, notes):
    memory = model_manager.gb(model_manager.APP_RAM_MB + info["ram_mb"])
    if kind == "upgrade":
        title = "Talkative has a new voice model"
        lines = [
            (f"Talkative is downloading a new voice model "
             f"({info['download_gb']} GB, one time). Until it's ready, dictation "
             "works as before."),
            ("Your old model's files stay on this PC. You can delete them in "
             "Settings, then Speech."),
            f"Talkative will use about {memory} of memory.",
        ]
    elif kind == "move":
        title = "Talkative is moving to this PC"
        lines = [
            "Talkative is downloading its voice model "
            f"({info['download_gb']} GB, one time). "
            + ("Dictation works again when that finishes." if cloud_client.ended() else
               "Until that finishes, dictation still goes online as before."),
            "After that, your voice is turned into text on this PC and works "
            "without internet. It stays here unless you use your own Groq key "
            "or send diagnostic data.",
            f"Talkative will use about {memory} of memory.",
        ]
    else:
        title = "Setting up Talkative on this PC"
        lines = [
            "Talkative turns your voice into text on this PC, not on a server. "
            "Your voice stays here unless you turn on an online option later.",
            f"It needs one {info['download_gb']} GB download, the voice model. "
            "After that you can dictate with the internet off.",
            f"Talkative will use about {memory} of memory.",
        ]
    return title, lines + list(notes)


def _usage_question(tk, ttk, body):
    """The one optional question of a new install, unticked. A click saves
    at once, so closing the window can't lose the answer."""
    var = tk.BooleanVar(body, value=config.USAGE_COUNT)

    def picked():
        config.USAGE_COUNT = var.get()
        settings.save({"usage_count": config.USAGE_COUNT})

    box = ttk.Checkbutton(body, text="Send an anonymous usage count (optional)",
                          variable=var, command=picked)
    box.pack(anchor="w", pady=(14, 2))
    box.var = var  # Tk doesn't keep it alive
    ttk.Label(body, wraplength=440, justify="left", style="Muted.TLabel",
              text="Once a day: the version, how it was installed, and roughly how "
                   "many dictations. No ID and nothing you say. You can change "
                   "this in Settings, then About.").pack(anchor="w")


def _build(overlay, kind, status, on_retry, notes, on_hide):
    global _window
    try:
        import tkinter as tk
        from tkinter import ttk

        size = config.MODEL_SIZE
        tier = model_manager.tier_for_size(size) or model_manager.DEFAULT_TIER
        info = model_manager.MODELS[tier]
        title, lines = _texts(kind, info, notes)

        root = tk.Toplevel(overlay.root)
        _window = root
        root.title("Talkative")
        app_icon.set_window_icon(root)
        root.configure(bg=overlay_thread.bg_color())
        root.resizable(False, False)
        root.attributes("-topmost", True)

        body = ttk.Frame(root, padding=(20, 16, 20, 0))
        body.pack(fill="x")
        ttk.Label(body, text=title, font=("Segoe UI", 12, "bold")).pack(
            anchor="w", pady=(0, 8))
        for i, line in enumerate(lines):
            ttk.Label(body, text=line, wraplength=440, justify="left",
                      style="TLabel" if i == 0 else "Muted.TLabel").pack(
                anchor="w", pady=(0, 6))
        if kind == "first":
            ttk.Label(body, text=hardware.local_fit(), wraplength=440,
                      justify="left", style="Muted.TLabel").pack(anchor="w", pady=(0, 6))

        bar = ttk.Progressbar(body, mode="determinate", maximum=100, length=440)
        bar.pack(fill="x", pady=(8, 4))
        state_label = ttk.Label(body, text="", wraplength=440, justify="left")
        state_label.pack(anchor="w")

        if kind == "first":
            _usage_question(tk, ttk, body)

        buttons = ttk.Frame(root, padding=(20, 12, 20, 16))
        buttons.pack(fill="x")
        hide_btn = ttk.Button(buttons, text="Hide")
        hide_btn.pack(side="right")
        retry_btn = ttk.Button(buttons, text="Try again")
        state = {"shown": None, "closed": False}
        # Windows' own error reds, readable on each theme.
        error_fg = ("#ff99a4" if overlay_thread._effective_theme() == "dark"
                    else "#c42b1c")

        def close(hidden):
            global _window
            if state["closed"]:
                return
            state["closed"] = True
            _window = None
            try:
                root.destroy()
            except tk.TclError:
                pass
            if hidden and on_hide:
                on_hide()

        def retry():
            state["shown"] = None
            on_retry()

        retry_btn.config(command=retry)
        hide_btn.config(command=lambda: close(True))
        root.protocol("WM_DELETE_WINDOW", lambda: close(True))

        def poll():
            if state["closed"]:
                return
            now = status()
            shown = now["state"]
            if shown == "ready":
                if state["shown"] != "ready":
                    bar.config(value=100)
                    state_label.config(foreground="", text=(
                        "Ready. Dictation now runs on this PC." if kind == "move"
                        else "Ready. Talkative now uses the new voice model."
                        if kind == "upgrade"
                        else "Ready. Talkative is starting the voice model."))
                    retry_btn.pack_forget()
                    hide_btn.config(text="Close")
                    state["shown"] = "ready"
                    root.after(CLOSE_AFTER_READY_MS, lambda: close(False))
            elif shown == "failed":
                if state["shown"] != "failed":
                    then = ("Dictation keeps working as before meanwhile."
                            if kind == "upgrade" or (kind == "move" and not cloud_client.ended())
                            else "Talkative tries again in a few minutes.")
                    state_label.config(foreground=error_fg, text=(
                        f"The download stopped: {now.get('error') or 'no connection'}. "
                        f"{then}"))
                    retry_btn.pack(side="right", padx=(0, 8))
                    state["shown"] = "failed"
            else:
                if retry_btn.winfo_manager():
                    retry_btn.pack_forget()
                state["shown"] = "downloading"
                done = model_manager.speech_download_mb(size)
                needed = info["download_mb"]
                pct = model_manager.download_percent(done, needed)
                bar.config(value=pct)
                state_label.config(foreground="", text=(
                    f"Downloading… {pct}% ({min(int(done), needed)} of {needed} MB)"))
            root.after(500, poll)

        poll()
    except Exception:
        _window = None
