"""
"Transcribe a file...": pick an audio or video file, watch it being typed,
copy it or save it as text or subtitles. Opened from the tray menu and from
Settings > Speech; one window at a time, on the shared Tk root
(overlay_thread), in Settings' colors.

The file is read and typed by a worker thread (media_file, file_transcript),
with this PC's voice model lent by the app (app._FileModel): never Groq. The
Tk thread only shows what the worker has written into its Job. Nothing is
kept: not in History, and errors.log gets the file type and length only.
"""

import logging
import os
import re
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

from . import (
    app_icon,
    config,
    error_toast,
    file_transcript,
    hindi_text,
    hotwords,
    languages,
    media_file,
    model_manager,
    overlay_thread,
    subtitles,
    text_inserter,
)
from .dictionary import apply_dictionary

APP_NAME = "Talkative"
TITLE = "Transcribe a file"
_WIDTH, _HEIGHT = 660, 480
_ALLOWED = "Only transcribe recordings you are allowed to use."
_ON_PC = "Stays on this PC."
_MESSAGES = {
    "empty": "No speech found",
    "no_model": "No voice model yet",
    "failed": "Couldn't transcribe this file",
}


class NoVoiceModel(Exception):
    """No voice model on this PC types the chosen language."""


class Job:
    """One file. Written by its worker thread, read by the Tk thread."""

    def __init__(self, path, service):
        self.path, self.service = path, service
        self.cancel = threading.Event()
        self.phase = "reading"  # then working, done, empty, no_model, failed, error
        self.message = ""       # the label of a media_file.MediaError
        self.duration = 0.0
        self.done = self.total = 0.0
        self.pieces = 0
        self.started = 0.0
        self.segments = []
        self.model = None


# Jobs whose thread is still running (a cancelled one finishes its piece).
_jobs = set()
_jobs_lock = threading.Lock()
# One file is typed at a time, also just after a Cancel.
_run_lock = threading.Lock()
_window = None


def _polish(service):
    """What is done to each piece's text: files keep every word said."""
    if service == "us_english":
        return file_transcript.polish_english
    if service == "hindi":
        return lambda text: apply_dictionary(
            hindi_text.convert(text, config.HINDI_STYLE, keep_words=True))
    return apply_dictionary


def _terms():
    if not config.ENABLE_RECOGNITION_BIAS:
        return ()
    return hotwords.terms(config.DICTIONARY.values())


def _work(job, controller):
    model = None
    try:
        with _run_lock:
            if job.cancel.is_set():
                return
            with media_file.open_media(job.path) as media:
                job.duration = media.duration
                model = job.model = controller.model(job.service, job.cancel.is_set)
                model.prepare()
                job.started = time.monotonic()
                job.phase = "working"

                def progress(done, total):
                    job.done, job.total = done, total if job.duration else 0.0
                    job.pieces += 1

                job.segments = file_transcript.transcribe(
                    media.chunks(), model, duration=media.duration, hotwords=_terms(),
                    polish=_polish(job.service), progress=progress,
                    cancelled=job.cancel.is_set)
            job.phase = "done" if job.segments else "empty"
    except file_transcript.Cancelled:
        pass
    except NoVoiceModel:
        job.phase = "no_model"
    except media_file.MediaError as exc:
        _log_failure(job, exc)
        job.message, job.phase = exc.label, "error"
    except Exception as exc:  # noqa: BLE001
        _log_failure(job, exc)
        job.phase = "failed"
    finally:
        if model is not None:
            model.close()
        job.model = None
        with _jobs_lock:
            _jobs.discard(job)


def _log_failure(job, exc):
    # Never the file's name or words: an exception's message can hold both.
    kind = os.path.splitext(job.path)[1].lower()
    logging.getLogger(__name__).warning(
        "File transcription failed: %s file, %.0f s, %s",
        kind if kind in media_file.EXTENSIONS else "other", job.duration, type(exc).__name__)


def running():
    with _jobs_lock:
        return any(not job.cancel.is_set() for job in _jobs)


def busy():
    """A file being typed, or text not saved yet: an update must wait."""
    with _jobs_lock:
        working = bool(_jobs)
    window = _window
    return working or bool(window and window.unsaved)


def shutdown():
    """Talkative is quitting: the worker stops at its next piece (its thread
    is a daemon, so it never holds up the exit)."""
    with _jobs_lock:
        for job in _jobs:
            job.cancel.set()


def open_window(controller):
    """From any thread. controller: model(service, cancelled),
    available(service), open_settings()."""
    overlay = overlay_thread.get()
    overlay._ready.wait(timeout=3)
    if overlay._failed:
        return

    def build():
        global _window
        if _window is not None:
            _window.show()
            return
        window = FileWindow(controller, overlay)
        try:
            window.build()
        except Exception:
            logging.getLogger(__name__).exception("could not open the file window")
            if getattr(window, "root", None) is not None:
                window.root.destroy()
            return
        _window = window

    overlay.build(build)


def _clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def _left(seconds):
    if seconds < 50:
        return "Under 1 min left"
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return f"About {minutes} min left"
    return f"About {minutes // 60} h {minutes % 60} min left"


class FileWindow:
    def __init__(self, controller, overlay):
        self.controller, self.overlay = controller, overlay
        self.root = None
        self.job = None
        self.state = ""
        self.segments = []
        self.name = ""
        self.folder = ""
        self.unsaved = False
        self._look = None
        self._dialog_open = False

    # ---------------- building ----------------

    def build(self):
        self.root = root = tk.Toplevel(self.overlay.root)
        root.withdraw()
        root.title(TITLE)
        root.resizable(False, False)
        app_icon.set_window_icon(root)
        self._apply_look()

        page = ttk.Frame(root, style="Canvas.TFrame", padding=(28, 18, 28, 14),
                         width=_WIDTH, height=_HEIGHT)
        page.pack(fill="both", expand=True)
        page.pack_propagate(False)

        head = ttk.Frame(page, style="Canvas.TFrame")
        head.pack(fill="x", pady=(0, 12))
        ttk.Label(head, text=TITLE, style="PageTitle.TLabel").pack(side="left")
        self._build_languages(head)

        foot = ttk.Frame(page, style="Canvas.TFrame")
        foot.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Label(foot, text=_ALLOWED, style="CanvasMuted.TLabel").pack(side="left")
        ttk.Label(foot, text=_ON_PC, style="CanvasMuted.TLabel").pack(side="right")

        self.card = ttk.Frame(page, style="Section.TFrame", padding=(16, 14, 16, 14))
        self.card.pack(fill="both", expand=True)
        self._build_start()
        self._build_busy()
        self._build_done()

        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", lambda e: self.close())
        self.show_state("idle" if self.controller.available(self.var_language.get())
                        else "no_model")
        self._place()
        self.show()
        self._poll()

    def _button(self, parent, text, command, style="TButton"):
        button = ttk.Button(parent, text=text, command=command, style=style)
        button.bind("<Return>", lambda e: button.invoke())
        return button

    def _build_languages(self, head):
        ids = ["us_english"]
        if config.SPEECH_SERVICE not in ("us_english", "hindi"):
            ids.append(config.SPEECH_SERVICE)
        if model_manager.model_for_language("hindi"):
            ids.append("hindi")
        self.var_language = tk.StringVar(
            value=config.SPEECH_SERVICE if config.SPEECH_SERVICE in ids else "us_english")
        self.language_buttons = {}
        if len(ids) < 2:
            return
        seg = ttk.Frame(head, style="Seg.TFrame", padding=3)
        seg.pack(side="right")
        for service in ids:
            label = languages.LABELS[service] + (" (beta)" if service in languages.BETA else "")
            button = ttk.Radiobutton(seg, text=label, value=service, variable=self.var_language,
                                     style="Seg.TRadiobutton", command=self._language_picked)
            button.pack(side="left")
            button.bind("<Return>", lambda e, b=button: b.invoke())
            self.language_buttons[service] = button

    def _build_start(self):
        """Nothing picked, and every message with one way on."""
        self.start_frame = f = ttk.Frame(self.card)
        inner = ttk.Frame(f)
        inner.place(relx=0.5, rely=0.5, anchor="center")
        self.message = ttk.Label(inner, style="Section.TLabel", justify="center")
        self.message.pack()
        self.detail = ttk.Label(inner, style="Muted.TLabel", justify="center")
        self.detail.pack(pady=(4, 16))
        row = ttk.Frame(inner)
        row.pack()
        self.settings_button = self._button(row, "Open Settings", self.controller.open_settings)
        self.choose_button = self._button(row, "Choose a file", self.choose, "Accent.TButton")
        self.choose_button.pack(side="right")

    def _build_busy(self):
        self.busy_frame = f = ttk.Frame(self.card)
        inner = ttk.Frame(f)
        inner.place(relx=0.5, rely=0.5, anchor="center")
        self.busy_name = ttk.Label(inner, style="Section.TLabel")
        self.busy_name.pack()
        self.bar = ttk.Progressbar(inner, length=380, maximum=100)
        self.bar.pack(pady=(14, 8))
        row = ttk.Frame(inner)
        row.pack(fill="x")
        self.percent = ttk.Label(row)
        self.percent.pack(side="left")
        self.time_left = ttk.Label(row, style="Muted.TLabel")
        self.time_left.pack(side="right")
        self.cancel_button = self._button(inner, "Cancel", self.cancel)
        self.cancel_button.pack(pady=(16, 0))

    def _build_done(self):
        self.done_frame = f = ttk.Frame(self.card)
        top = ttk.Frame(f)
        top.pack(fill="x", pady=(0, 8))
        self.done_name = ttk.Label(top, style="Section.TLabel")
        self.done_name.pack(side="left")
        self.saved_note = ttk.Label(top, style="Muted.TLabel")
        self.saved_note.pack(side="right")

        row = ttk.Frame(f)
        row.pack(side="bottom", fill="x", pady=(10, 0))
        self.copy_button = self._button(row, "Copy", self.copy)
        self.copy_button.pack(side="left")
        self.srt_button = self._button(row, "Save subtitles", self.save_subtitles)
        self.text_button = self._button(row, "Save text", self.save_text, "Accent.TButton")
        self.srt_button.pack(side="right")
        self.text_button.pack(side="right", padx=8)
        self.new_button = self._button(row, "New file", self.choose)
        self.new_button.pack(side="left", padx=8)

        box = ttk.Frame(f)
        box.pack(fill="both", expand=True)
        self.text = tk.Text(box, wrap="word", bd=0, highlightthickness=2, padx=10, pady=8,
                            width=1, height=1, undo=False)
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.text.yview,
                               style="File.Vertical.TScrollbar")

        def scrolled(first, last):  # no scrollbar when it all fits
            scroll.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                scroll.pack_forget()
            elif not scroll.winfo_ismapped():
                scroll.pack(side="right", fill="y", before=self.text)

        self.text.configure(yscrollcommand=scrolled)
        self.text.pack(side="left", fill="both", expand=True)
        # Tab moves on instead of typing a tab into a read-only box.
        self.text.bind("<Tab>", lambda e: (e.widget.tk_focusNext().focus_set(), "break")[1])
        self.text.bind("<Shift-Tab>",
                       lambda e: (e.widget.tk_focusPrev().focus_set(), "break")[1])
        self._color_text()

    # ---------------- look ----------------

    def _look_now(self):
        return config.THEME, config.COLOR_SCHEME, overlay_thread._effective_theme()

    def _apply_look(self):
        from . import settings_window

        self._look = self._look_now()
        self.colors = settings_window.window_styles(self.root)
        self.root.configure(bg=self.colors["bg"])
        style = ttk.Style(self.root)
        field = self.colors["field"]
        style.configure("File.Vertical.TScrollbar", troughcolor=field, bordercolor=field)

    def _color_text(self):
        c = self.colors
        self.text.configure(bg=c["field"], fg=c["fg"], highlightbackground=c["field"],
                            highlightcolor=c["ring"], selectbackground=c["accent"],
                            selectforeground=c["accent_fg"], inactiveselectbackground=c["accent"],
                            insertbackground=c["fg"])

    def _place(self):
        root = self.root
        root.update_idletasks()
        try:
            left, top, right, bottom = error_toast._work_area(*root.winfo_pointerxy())
        except Exception:
            left, top = 0, 0
            right, bottom = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = root.winfo_reqwidth(), root.winfo_reqheight() + 40  # title bar
        root.geometry(f"+{left + max(0, (right - left - w) // 2)}"
                      f"+{top + max(0, (bottom - top - h) // 2)}")

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    # ---------------- states ----------------

    def show_state(self, state, message=""):
        self.state = state
        frame = {"reading": self.busy_frame, "working": self.busy_frame,
                 "done": self.done_frame}.get(state, self.start_frame)
        for other in (self.start_frame, self.busy_frame, self.done_frame):
            if other is not frame:
                other.pack_forget()
        frame.pack(fill="both", expand=True)
        for button in self.language_buttons.values():
            button.state(["disabled" if frame is self.busy_frame else "!disabled"])

        if frame is self.busy_frame:
            self.busy_name.config(text=self._short(self.name))
            if state == "reading":
                self.bar.config(mode="indeterminate")
                self.bar.start(12)
                self.percent.config(text="Reading…")
                self.time_left.config(text="")
            self.cancel_button.focus_set()
        else:
            self.bar.stop()
        if frame is self.done_frame:
            self.done_name.config(text=self._short(self.name))
            self.saved_note.config(text="")
            self.text.config(state="normal",
                             font=("Nirmala UI" if self.job_service == "hindi"
                                   else "Segoe UI", 11))
            self.text.delete("1.0", "end")
            # Tk shapes a long run in parts and can split a Hindi letter
            # from its vowel sign. A new tag ends a run, here at a space.
            words = re.findall(r"\S+\s*|\s+", subtitles.to_txt(self.segments).rstrip("\n"))
            for i in range(0, len(words), 6):
                self.text.insert("end", "".join(words[i:i + 6]), (f"run{i // 6 % 2}",))
            self.text.config(state="disabled")
            self.text_button.focus_set()
        if frame is self.start_frame:
            title = message or _MESSAGES.get(state, "Audio or video")
            detail = {"idle": "Best with clear speech.",
                      "no_model": "Download one in Settings, under Speech.",
                      "failed": "Details are in errors.log."}.get(state, "")
            self.message.config(text=title)
            self.detail.config(text=detail)
            if state == "no_model":
                self.settings_button.pack(side="left", padx=(0, 8))
            else:
                self.settings_button.pack_forget()
            self.choose_button.config(
                text="Choose a file" if state == "idle" else "Choose another file")
            self.choose_button.focus_set()

    @staticmethod
    def _short(name):
        return name if len(name) <= 48 else name[:30] + "…" + name[-16:]

    def _language_picked(self):
        if self.state in ("idle", "no_model"):
            self.show_state("idle" if self.controller.available(self.var_language.get())
                            else "no_model")

    # ---------------- a file ----------------

    def choose(self):
        if self._dialog_open or not self._may_discard("Discard the unsaved text?"):
            return
        self._dialog_open = True
        try:
            patterns = " ".join("*" + ext for ext in sorted(media_file.EXTENSIONS))
            path = filedialog.askopenfilename(
                parent=self.root, title=TITLE,
                filetypes=[("Audio and video", patterns), ("All files", "*.*")])
        finally:
            self._dialog_open = False
        if path:
            self.start(os.path.normpath(path))

    def start(self, path):
        if self.job is not None:
            self.job.cancel.set()
        self.segments, self.unsaved = [], False
        self.name, self.folder = os.path.basename(path), os.path.dirname(path)
        self.job = job = Job(path, self.var_language.get())
        self.job_service = job.service
        with _jobs_lock:
            _jobs.add(job)
        self.show_state("reading")
        threading.Thread(target=_work, args=(job, self.controller), daemon=True,
                         name="transcribe-file").start()

    def cancel(self):
        if self.job is not None:
            self.job.cancel.set()
            self.job = None
        self.show_state("idle")

    def _poll(self):
        try:
            if not self.root.winfo_exists():
                return
            if self._look_now() != self._look:
                self._apply_look()
                self._color_text()
            self._follow()
            self.root.after(150, self._poll)
        except tk.TclError:
            pass  # closed

    def _follow(self):
        job = self.job
        if job is None:
            return
        phase = job.phase
        if phase in ("reading", "working"):
            if phase != self.state:
                self.show_state(phase)
            if phase == "working":
                self._show_progress(job)
            else:
                self.percent.config(text=getattr(job.model, "waiting", "") or "Reading…")
            return
        self.job = None
        if phase == "done":
            self.segments, self.unsaved = job.segments, True
        self.show_state(phase, job.message)

    def _show_progress(self, job):
        waiting = getattr(job.model, "waiting", "")
        if not job.total:  # the file doesn't say how long it is
            if str(self.bar.cget("mode")) != "indeterminate":
                self.bar.config(mode="indeterminate")
                self.bar.start(12)
            self.percent.config(text=waiting or "Working…")
            self.time_left.config(text=f"{_clock(job.done)} done" if job.done else "")
            return
        if str(self.bar.cget("mode")) != "determinate":
            self.bar.stop()
            self.bar.config(mode="determinate")
        share = min(1.0, job.done / job.total)
        self.bar.config(value=100 * share)
        self.percent.config(text=waiting or f"{int(100 * share)}%")
        left = ""
        if job.pieces >= 2 and share and not waiting:
            left = _left((time.monotonic() - job.started) / share * (1 - share))
        self.time_left.config(text=left)

    # ---------------- the text ----------------

    def copy(self):
        text_inserter.copy_only(subtitles.to_txt(self.segments).rstrip("\n"))
        self.saved_note.config(text="Copied")

    def save_text(self):
        self._save("Save text", ".txt", "Text", subtitles.to_txt)

    def save_subtitles(self):
        self._save("Save subtitles", ".srt", "Subtitles", subtitles.to_srt)

    def _save(self, title, ext, kind, render):
        if self._dialog_open:
            return
        self._dialog_open = True
        try:
            # The system dialog asks before writing over a file.
            path = filedialog.asksaveasfilename(
                parent=self.root, title=title, defaultextension=ext,
                initialdir=self.folder or None,
                initialfile=os.path.splitext(self.name)[0] + ext,
                filetypes=[(kind, "*" + ext)], confirmoverwrite=True)
        finally:
            self._dialog_open = False
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig") as f:
                f.write(render(self.segments))
        except OSError as exc:
            logging.getLogger(__name__).warning("Could not save a transcript: %s",
                                                type(exc).__name__)
            self.saved_note.config(text="Couldn't save there")
            return
        self.unsaved = False
        self.saved_note.config(text="Saved")

    # ---------------- closing ----------------

    def _may_discard(self, question):
        return not self.unsaved or self._ask(question, "Discard")

    def _ask(self, question, yes):
        """A question in the window's colors, Keep as the safe answer."""
        if self._dialog_open:
            return False
        self._dialog_open = True
        try:
            win, answer = self._question(question, yes)
            win.transient(self.root)
            win.update_idletasks()
            x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_reqwidth()) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_reqheight()) // 3
            win.geometry(f"+{max(0, x)}+{max(0, y)}")
            win.deiconify()
            win.keep_button.focus_set()
            win.grab_set()
            self.root.wait_window(win)
            return answer[0]
        except tk.TclError:
            return False
        finally:
            self._dialog_open = False

    def _question(self, question, yes):
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.title(APP_NAME)
        win.resizable(False, False)
        win.configure(bg=self.colors["bg"])
        answer = [False]
        box = ttk.Frame(win, style="Canvas.TFrame", padding=(24, 18, 24, 16))
        box.pack(fill="both", expand=True)
        ttk.Label(box, text=question, style="DialogHead.TLabel").pack(anchor="w", pady=(0, 16))
        row = ttk.Frame(box, style="Canvas.TFrame")
        row.pack(anchor="e")

        def close(yes=False):
            answer[0] = yes
            win.destroy()

        win.yes_button = self._button(row, yes, lambda: close(True), "Canvas.TButton")
        win.yes_button.pack(side="left", padx=(0, 8))
        win.keep_button = self._button(row, "Keep", close, "Canvas.Accent.TButton")
        win.keep_button.pack(side="left")
        win.bind("<Escape>", lambda e: close())
        win.protocol("WM_DELETE_WINDOW", close)
        return win, answer

    def close(self):
        global _window
        if self._dialog_open:
            return
        if self.job is not None and self.job.phase == "working":
            if not self._ask("Stop transcribing?", "Stop"):
                return
        elif not self._may_discard("Close without saving?"):
            return
        if self.job is not None:
            self.job.cancel.set()
            self.job = None
        self.unsaved = False
        _window = None
        self.root.destroy()
