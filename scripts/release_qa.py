"""Automated release checks -- the "auto" rows of docs/RELEASE_QA.md.

usage (from the project root, with the project venv):
  .venv\\Scripts\\python scripts\\release_qa.py --exe <Talkative.exe> [--grammar] [--no-gui]

  --exe      the EXE to test; use the CI-built one for a release
             (default: dist\\Talkative.exe)
  --grammar  also run the grammar-guard evaluation (D5, ~3 min, needs the
             local grammar model)
  --no-gui   skip checks that open windows (F1, W1, W2, D12, F6, D26-D28)

Prints a PASS/FAIL/SKIP table and exits 1 if anything failed. Offline:
no Groq or Worker requests (prose is scored on classification only).
Needs a desktop session for the window checks.
"""
import shutil
import atexit
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import winreg
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
E2E = ROOT / "tools" / "e2e"
BASELINE = Path(__file__).with_name("release_qa_baseline.json")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Every app this script starts (and their children) inherits this: throwaway
# first-run folders must never be counted as users (usage_ping.py).
os.environ["TALKATIVE_NO_USAGE"] = "1"

results = []


def record(check_id, name, status, detail=""):
    results.append((check_id, name, status, detail))
    print(f"  {status:4}  {check_id:3} {name}" + (f" -- {detail}" if detail else ""), flush=True)


def _test_home():
    """A throwaway LOCALAPPDATA for the test scripts, with the real models
    folder linked in: the gate must never save over the real settings
    (2026-12-26). Made once, removed at exit; only the link goes, never
    the models."""
    global _home
    if _home is None:
        _home = Path(tempfile.mkdtemp(prefix="talkative_gate_"))
        (_home / "Talkative").mkdir()
        models = Path(os.environ["LOCALAPPDATA"]) / "Talkative" / "models"
        link = _home / "Talkative" / "models"
        if models.is_dir():
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(models)],
                           check=True, capture_output=True)

        def clean():
            if link.exists():
                os.rmdir(link)
            shutil.rmtree(_home, ignore_errors=True)

        atexit.register(clean)
    return str(_home)


_home = None


def run_py(args, cwd, timeout=600):
    """A hung test is a FAIL for its row, not the end of the gate
    (2026-11-23: settings_layout.py hung and the whole run crashed on
    TimeoutExpired with half the checks never run)."""
    try:
        # -u: tests that end with os._exit lose buffered output when piped
        # (F6 reported "0 passed" after 14/14, 2026-12-07).
        p = subprocess.run([PY, "-u", *args], cwd=cwd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8",
                                    LOCALAPPDATA=_test_home()))
    except subprocess.TimeoutExpired as exc:
        partial = exc.stdout or ""
        if isinstance(partial, bytes):
            partial = partial.decode("utf-8", "replace")
        return 124, f"{partial}\nTIMED OUT after {timeout} s"
    return p.returncode, p.stdout + p.stderr


# --------------------------------------------------------------------- G
def check_lint():
    """G3: Ruff, real errors and unused code (E9, F) -- the project's lint
    level since 2026-10-24, when Ruff was first set up."""
    code, out = run_py(["-m", "ruff", "check", "talkative", "main.py", "--select", "E9,F",
                        "--output-format", "concise"], ROOT, timeout=120)
    if "No module named ruff" in out:
        record("G3", "Lint (Ruff E9,F)", "SKIP", "ruff not installed: pip install ruff")
        return
    record("G3", "Lint (Ruff E9,F)", "PASS" if code == 0 else "FAIL", out.strip().splitlines()[-1])


# Shipped knowingly, and only while no fixed version exists: Pillow 13.0.0 is
# the newest (the user's decision, 2026-12-28).
_ACCEPTED_VULNS = {"CVE-2026-137940"}


def check_audit():
    """G4: no known vulnerable dependencies."""
    code, out = run_py(["-m", "pip_audit", "-r", "requirements-lock.txt", "-f", "json",
                        "--progress-spinner", "off"], ROOT, timeout=600)
    if "No module named pip_audit" in out:
        record("G4", "Dependency audit (pip-audit)", "SKIP", "pip install pip-audit")
        return
    try:
        found = json.loads(re.search(r'\{"dependencies".*\}', out, re.S).group())["dependencies"]
    except (AttributeError, ValueError):
        record("G4", "Dependency audit (pip-audit)", "FAIL", "no result: " + out[-200:])
        return
    bad, accepted = [], []
    for package in found:
        for v in package.get("vulns", []):
            ids = {v["id"], *v.get("aliases", [])}
            known = ids & _ACCEPTED_VULNS and not v.get("fix_versions")
            (accepted if known else bad).append(f"{package['name']} {v['id']}")
    record("G4", "Dependency audit (pip-audit)", "FAIL" if bad else "PASS",
           f"vulnerable: {bad}" if bad else f"accepted, no fixed version yet: {accepted}"
           if accepted else "none known")


_SECRET_PATTERNS = [re.compile(p) for p in (
    r"gsk_[A-Za-z0-9]{20,}",                  # Groq API key
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"(?i)ocp-apim-subscription-key['\"]?\s*[:=]\s*['\"][A-Za-z0-9]{20,}",
)]
_SECRET_FILES = (".talkative_azure_key", ".talkative_admin_key")


def check_secrets():
    """G5: no secrets in the files the public repo tracks. Looks for known
    key shapes and for the exact contents of this PC's own secret files
    (Azure key, admin key), which must only ever live outside the repos.
    The Worker shared secret in config.py is public by design (a soft
    deterrent, see cloud-backend skill) and not counted."""
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True,
                           text=True).stdout.split()
    own = []
    for name in _SECRET_FILES:
        try:
            for line in (Path.home() / name).read_text(encoding="utf-8-sig").split():
                if len(line) >= 20:
                    own.append(line.strip())
        except OSError:
            pass
    hits = []
    for f in files:
        path = ROOT / f
        if path.suffix.lower() in (".png", ".jpg", ".ico", ".gif", ".exe", ".wav", ".flac"):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if any(p.search(text) for p in _SECRET_PATTERNS) or any(k in text for k in own):
            hits.append(f)
    record("G5", "No secrets in tracked files", "PASS" if not hits else "FAIL",
           f"{len(files)} files scanned, {len(own)} local secrets compared"
           + (f"; found in {hits}" if hits else ""))


def check_lock():
    """B8: CI installs requirements-lock.txt, not requirements.txt. On
    2026-12-07 sherpa-onnx was only in requirements.txt, so the CI EXE
    had no Best voice engine (caught by D54)."""
    def names(path):
        out = set()
        for line in (ROOT / path).read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip()
            if line:
                out.add(re.sub(r"[-_.]+", "-", re.split(r"[=<>!~\[; ]", line)[0]).lower())
        return out
    missing = sorted(names("requirements.txt") - names("requirements-lock.txt"))
    record("B8", "Every requirement is in the CI lock file", "FAIL" if missing else "PASS",
           f"missing from requirements-lock.txt: {missing}" if missing else "all pinned")


# --------------------------------------------------------------------- B
def check_version():
    app = re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "talkative" / "__init__.py").read_text(encoding="utf-8")).group(1)
    iss = re.search(r'#define MyAppVersion "([^"]+)"', (ROOT / "installer" / "Talkative.iss").read_text(encoding="utf-8-sig")).group(1)
    record("B1", "Version matches in app and installer", "PASS" if app == iss else "FAIL", f"app {app}, installer {iss}")


def check_tcl(exe):
    if not exe.exists():
        record("B2", "EXE bundles Tcl/Tk data", "SKIP", f"{exe} not found")
        return
    code, out = run_py(["-m", "PyInstaller.utils.cliutils.archive_viewer", "-l", str(exe)], ROOT)
    n = len(re.findall(r"_tcl_data|_tk_data", out))
    record("B2", "EXE bundles Tcl/Tk data", "PASS" if n >= 100 else "FAIL", f"{n} files")


def check_single_tk_root():
    """Real calls only (parsed, not grepped): docstrings mention tk.Tk()
    while explaining why there must be just one."""
    import ast

    hits = []
    for p in (ROOT / "talkative").glob("*.py"):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            f = getattr(node, "func", None) if isinstance(node, ast.Call) else None
            if (isinstance(f, ast.Attribute) and f.attr == "Tk" and isinstance(f.value, ast.Name)
                    and f.value.id in ("tk", "tkinter")):
                hits.append(f"{p.name}:{node.lineno}")
    record("B4", "Only one tk.Tk() root", "PASS" if len(hits) == 1 else "FAIL", ", ".join(hits))


# --------------------------------------------------------------------- F1 / B3
def _run_values():
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        out, i = {}, 0
        while True:
            try:
                name, value, _ = winreg.EnumValue(k, i)
            except OSError:
                return out
            out[name] = value
            i += 1


def _windows_of(exe_path):
    import win32gui
    import win32process

    ps = subprocess.run(["powershell", "-NoProfile", "-Command",
                         f"Get-Process Talkative -ErrorAction SilentlyContinue | "
                         f"Where-Object {{ $_.Path -eq '{exe_path}' }} | ForEach-Object {{ $_.Id }}"],
                        capture_output=True, text=True).stdout.split()
    pids = {int(p) for p in ps}
    found = []

    def cb(h, _):
        if win32gui.IsWindowVisible(h) and win32process.GetWindowThreadProcessId(h)[1] in pids:
            l, t, r, b = win32gui.GetWindowRect(h)
            if r - l > 50 and b - t > 50:
                found.append(win32gui.GetWindowText(h))
    win32gui.EnumWindows(cb, None)
    return pids, found


def check_fresh_launch(exe):
    if not exe.exists():
        record("F1", "Fresh launch: one window, no crash", "SKIP", f"{exe} not found")
        return
    box = Path(tempfile.mkdtemp(prefix="talkative_qa_"))
    copy = box / "Talkative.exe"      # own path, so it can't be mistaken for the real app
    copy.write_bytes(exe.read_bytes())
    # Only one copy may run per sign-in (single_instance.py): with the real
    # copy running, the test copy would just show "already running" -- a
    # window also titled "Talkative", which would pass this check wrongly.
    # Stop it first (the user's standing OK for tests, 2026-10-13).
    stopped = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-Process Talkative -ErrorAction SilentlyContinue | "
                              "ForEach-Object { $_.Path; Stop-Process -Id $_.Id -Force }"],
                             capture_output=True, text=True).stdout.split()
    if stopped:
        print(f"  stopped the running copy for F1: {sorted(set(stopped))}")
        time.sleep(2)
    before = _run_values()
    subprocess.Popen([str(copy)], cwd=box, env=dict(os.environ, LOCALAPPDATA=str(box)))
    wins = []
    try:
        for _ in range(90):
            time.sleep(1)
            _, wins = _windows_of(str(copy))
            if wins:
                break
        time.sleep(4)                  # let any second window appear too
        _, wins = _windows_of(str(copy))
    finally:
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"Get-Process Talkative -ErrorAction SilentlyContinue | "
                        f"Where-Object {{ $_.Path -eq '{copy}' }} | Stop-Process -Force"], capture_output=True)
    after = _run_values()
    crashed = [w for w in wins if "exception" in w.lower()]
    record("B3", "EXE starts without a crash dialog", "FAIL" if crashed or not wins else "PASS",
           crashed[0] if crashed else ("no window within 90 s" if not wins else ""))
    # A fresh launch must never ADD or CHANGE a startup entry. It may remove
    # an existing "Talkative" value: the isolated LOCALAPPDATA has default
    # settings (start_with_windows off) and sync_autostart mirrors them into
    # the shared HKCU Run key. The real copy re-adds it at its next launch.
    changed = {n for n, v in after.items() if before.get(n) != v}
    removed = set(before) - set(after)
    ok = wins == ["Talkative"] and not changed and removed <= {"Talkative"}
    detail = f"windows {wins}"
    if changed or removed - {"Talkative"}:
        detail += f"; Windows startup list CHANGED: {sorted(changed | removed)}"
    elif removed:
        detail += "; removed this PC's Talkative startup entry (default settings) -- relaunch the real copy to restore it"
    record("F1", "Fresh launch: exactly one window, startup list untouched", "PASS" if ok else "FAIL", detail)


# --------------------------------------------------------------------- D1 / F4
def check_hotkeys():
    code, out = run_py(["hotkey_test.py"], ROOT / "tools", timeout=120)
    ok = len(re.findall(r"^OK ", out, re.M))
    bad = re.findall(r"^BAD (.*)$", out, re.M)
    gate = "before the first-run choice" in out and not any("first-run" in b for b in bad)
    record("D1", "Hotkeys, key repeat", "PASS" if code == 0 and ok and not bad else "FAIL",
           f"{ok} OK" + (f", BAD: {bad}" if bad else ""))
    record("F4", "Nothing recorded before the first-run choice", "PASS" if gate else "FAIL")


def check_tap_mode():
    code, out = run_py(["toggle_test.py"], E2E, timeout=120)
    passed = len(re.findall(r"^PASS ", out, re.M))
    bad = re.findall(r"^FAIL (.*)$", out, re.M)
    record("D8", "Tap mode: tap on/off, hold, shortcut dropped, auto-stop",
           "PASS" if code == 0 and passed and not bad else "FAIL",
           f"{passed} passed" + (f", FAIL: {bad}" if bad else ""))


def check_tray():
    code, out = run_py(["tray_test.py"], E2E, timeout=120)
    passed = len(re.findall(r"^PASS ", out, re.M))
    bad = re.findall(r"^FAIL (.*)$", out, re.M)
    record("W2", "Tray icon: lost icon comes back, concurrent updates safe, errors.log works",
           "PASS" if code == 0 and passed and not bad else "FAIL",
           f"{passed} passed" + (f", FAIL: {bad}" if bad else ""))


def check_defaults():
    sys.path.insert(0, str(ROOT))
    from talkative import config
    texts = {
        "LICENSE": (ROOT / "LICENSE").read_text(encoding="utf-8"),
        "version_info.py": (ROOT / "scripts" / "version_info.py").read_text(encoding="utf-8"),
        "Talkative.iss": (ROOT / "installer" / "Talkative.iss").read_text(encoding="utf-8"),
    }
    old_name = [n for n, t in texts.items() if "Chatterjee" in t]
    ok = config.DICTIONARY == {} and not old_name
    record("B7", "New installs: empty dictionary, publisher/copyright Sumit Das",
           "PASS" if ok else "FAIL",
           ("" if config.DICTIONARY == {} else f"default dictionary has {len(config.DICTIONARY)} entries; ")
           + (f"old name in {old_name}" if old_name else ""))


def _script_check(check_id, name, script, timeout=180):
    code, out = run_py([script], E2E, timeout=timeout)
    passed = len(re.findall(r"^PASS ", out, re.M))
    bad = re.findall(r"^(?:FAIL |ABORT)(.*)$", out, re.M)
    if not passed and not bad:  # it stopped before its first check: say why
        bad = [line.strip() for line in out.splitlines() if line.strip()][-1:]
    record(check_id, name, "PASS" if code == 0 and passed and not bad else "FAIL",
           f"{passed} passed" + (f", FAIL: {bad}" if bad else ""))


def check_hotkey_rules():
    sys.path.insert(0, str(ROOT))
    from talkative.settings_window import _hotkey_problem as p
    must_pass = [["ctrl_r"], ["ctrl_l", "alt_l"], ["f9"]]
    must_block = [["a"], ["space"], ["shift", "a"], ["shift_r"]]
    wrong = [c for c in must_pass if p(c)] + [c for c in must_block if not p(c)]
    record("W3", "Settings refuses typing-key hotkeys",
           "PASS" if not wrong else "FAIL", f"wrong: {wrong}" if wrong else "")


def check_text_rules():
    """D17: number formatting and spoken bullets; D20: spoken corrections
    replace only the corrected words."""
    for check_id, script in (("D17", "numbers_test.py"), ("D17", "bullets_test.py"),
                             ("D17", "articles_test.py"),
                             ("D20", "self_correction_test.py"), ("D29", "you_know_test.py"),
                             ("D27", "fix_learning_test.py"),
                             ("D44", "context_symbols_test.py"), ("D44", "context_retry_test.py"),
                             ("D49", "focus_types_test.py"),
                             ("W10", "local_models_test.py"),
                             ("W11", "settings_small_screen_test.py"),
                             ("D50", "still_working_test.py"),
                             ("D51", "single_instance_test.py"),
                             ("D52", "packaging_test.py"),
                             ("D56", "languages_test.py"),
                             ("D61", "local_only_migration_test.py"),
                             ("D61", "cloud_ended_test.py"),
                             ("D62", "paste_verify_test.py"),
                             ("D63", "repress_paste_test.py"),
                             ("D57", "usage_ping_test.py"),
                             ("W13", "history_page_test.py"),
                             ("W14", "pill_preview_test.py"),
                             ("D58", "models_dir_test.py"),
                             ("D56", "language_guards_test.py"),
                             ("D54", "parakeet_test.py"),
                             ("D70", "models_fix_test.py"),
                             ("D71", "own_groq_key_test.py"),
                             ("D64", "hotwords_test.py"),
                             ("D66", "sravaani_test.py"),
                             ("D28", "continuation_question_test.py"),
                             ("B9", "season_icon_test.py"),
                             ("D72", "review_fixes_test.py"),
                             ("D73", "review_text_test.py"),
                             ("D73", "text_rules_test.py"),
                             ("D70", "models_1_4_test.py"),
                             ("D74", "hindi_text_test.py"),
                             ("D74", "hindi_app_test.py"),
                             ("D68", "number_check_test.py"),
                             ("D69", "maya_test.py"),
                             ("D21", "hook_thread_test.py"),
                             ("W5", "safe_files_test.py"),
                             ("D45", "slow_mic_test.py"),
                             ("D28", "dev_prose_test.py")):
        code, out = run_py([script], ROOT / "tools",
                           timeout=300 if script in ("maya_test.py", "hindi_app_test.py") else 90)
        last = out.strip().splitlines()[-1] if out.strip() else "no output"
        record(check_id, f"Text rules: {script[:-8]}", "PASS" if code == 0 else "FAIL", last)


def check_pipeline():
    code, out = run_py(["pipeline_test.py"], ROOT / "tools", timeout=300)
    ok_lines = len(re.findall(r"^OK ", out, re.M))
    bad = re.findall(r"^BAD (.*)$", out, re.M)
    ok = code == 0 and ok_lines == 2 and not bad
    record("D2", "Dictation pipeline: text pasted, right speech prompt", "PASS" if ok else "FAIL",
           f"{ok_lines} OK" + (f", BAD: {bad}" if bad else "") + ("" if code == 0 else f"; exit {code}"))


def check_layout():
    code, out = run_py(["settings_layout.py"], ROOT / "tools", timeout=180)
    tabs = re.findall(r"^\s+(\S[^\n]*?)\s+needs .*?(OK|PROBLEM)$", out, re.M)
    probs = [t for t, s in tabs if s == "PROBLEM"]
    ok = code == 0 and tabs and not probs
    record("W1", "Settings tabs fit", "PASS" if ok else "FAIL",
           f"{len(tabs)} tabs" + (f", PROBLEM: {probs}" if probs else ""))


def check_settings_design():
    """W16/W17: the Speech page and the other Settings pages."""
    for check_id, name, script in (
            ("W16", "Settings > Speech: card states, delete rules, one window size, seasons",
             "speech_winter_test.py"),
            ("W17", "Settings pages: same keys saved, diagnostic question, keyboard, page heights",
             "settings_pages_test.py"),
            ("W18", "Settings opens in one go", "settings_open_test.py"),
            ("D71", "Own Groq key in Settings", "own_groq_key_settings_test.py")):
        code, out = run_py([script], ROOT / "tools", timeout=200)
        passed = len(re.findall(r"^PASS\b", out, re.M))
        bad = re.findall(r"^FAIL (.*)$", out, re.M)
        record(check_id, name, "PASS" if code == 0 and passed and not bad else "FAIL",
               f"{passed} passed" + (f", FAIL: {bad}" if bad else ""))


def check_voice_engines(exe):
    """D54: a real transcription with each downloaded Local voice model in
    the EXE (`--transcribe-file`): a voice engine missing from the build
    (sherpa-onnx, CTranslate2) only shows once Local is in use."""
    code, out = run_py(["frozen_voice_test.py", "--exe", str(exe)], ROOT / "tools", timeout=900)
    passed = re.findall(r"^PASS  (\w+)", out, re.M)
    skipped = re.findall(r"^SKIP  (\w+)", out, re.M)
    bad = re.findall(r"^FAIL  (.*)$", out, re.M)
    status = "FAIL" if code or bad else ("PASS" if passed else "SKIP")
    detail = f"transcribed: {passed}" + (f", not downloaded: {skipped}" if skipped else "")
    record("D54", "Local voice models transcribe in the EXE (Canary, Best)", status,
           detail + (f", FAIL: {bad}" if bad else ""))


def check_audio_race():
    """Rapid mic start/stop while another thread lists devices: the
    pattern that crashed on PortAudio (2026-10-03/04). Real microphone."""
    code, out = run_py(["audio_race_test.py", "30"], E2E, timeout=200)
    ok = code == 0 and "exit code 0 " in out
    record("D14", "Microphone start/stop under load doesn't crash", "PASS" if ok else "FAIL",
           out.strip().splitlines()[-1][:120] if out.strip() else f"exit {code}")


def check_guard_eval():
    """Invented endings / lost negations (2026-10-04): the cached model
    outputs in guard_eval.json must still be caught, with no new false
    alarms on the hand-written and everyday sets."""
    code, out = run_py(["guard_eval.py"], ROOT / "tools" / "grammar_eval", timeout=1800)
    rows = {m[0]: tuple(int(x) for x in m[1:]) for m in
            re.findall(r"^(\S+/\S+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)$", out, re.M)}
    cut, hard, prose = rows.get("local/cut"), rows.get("local/hard"), rows.get("local/prose")
    ok = (code == 0 and cut and hard and prose and cut[4] >= 9
          and hard[3] + hard[4] == 0 and prose[3] + prose[4] == 0)
    record("D15", "Grammar: invented endings caught, no new false alarms", "PASS" if ok else "FAIL",
           f"cut endings caught {cut[4] if cut else '?'} (min 9), hard {hard[3:] if hard else '?'}, "
           f"prose {prose[3:] if prose else '?'}")


# --------------------------------------------------------------------- D5
def check_grammar():
    """"S1-mini", the model Optimize Narration runs, with the app's own checks."""
    code, out = run_py(["s1_eval.py"], ROOT / "tools" / "grammar_eval", timeout=600)
    if "S1-mini not installed" in out:
        record("D5", "Grammar (S1-mini) vs baseline", "SKIP", "S1-mini isn't on this PC")
        return
    m = re.search(r"(\d+) cases \| refused (\d+) \| failed (\d+) \| reworded (\d+) \| "
                  r"accepted with a meaning flag (\d+)", out)
    if not m:
        record("D5", "Grammar (S1-mini) vs baseline", "FAIL", "evaluation didn't finish: " + out[-300:])
        return
    n, rej, failed, reworded, harm = (int(x) for x in m.groups())
    base = json.loads(BASELINE.read_text(encoding="utf-8"))["grammar"]
    # What reaches the user is what counts: a rejected output is replaced by
    # the input (safe), so the gate is "no meaning-changing output accepted",
    # plus a cap on rejections so the leash can't quietly stop cleaning up.
    ok = (n == base["cases"] and not failed and reworded >= base["min_reworded"]
          and harm <= base["max_accepted_meaning_flags"] and rej <= base["max_rejections"])
    record("D5", "Grammar (S1-mini) vs baseline", "PASS" if ok else "FAIL",
           f"{n} cases: accepted with a meaning flag {harm} (max {base['max_accepted_meaning_flags']}), "
           f"rejections {rej} (max {base['max_rejections']}), reworded {reworded} (min {base['min_reworded']}), failed {failed}, baseline cases {base['cases']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=str(ROOT / "dist" / "Talkative.exe"))
    ap.add_argument("--grammar", action="store_true")
    ap.add_argument("--no-gui", action="store_true")
    a = ap.parse_args()
    exe = Path(a.exe).resolve()
    print(f"Release QA -- {exe}\n", flush=True)
    check_lint()
    check_audit()
    check_secrets()
    check_lock()
    check_version()
    check_tcl(exe)
    check_single_tk_root()
    check_defaults()
    if a.no_gui:
        record("F1", "Fresh launch: one window, no crash", "SKIP", "--no-gui")
        record("W1", "Settings tabs and help window fit", "SKIP", "--no-gui")
        record("W2", "Tray icon checks", "SKIP", "--no-gui")
        record("D12", "Overlapping pastes keep the clipboard", "SKIP", "--no-gui")
        record("D16", "Clipboard formats survive a dictation", "SKIP", "--no-gui")
        record("W4", "Tray device submenus", "SKIP", "--no-gui")
        record("F6", "Setup window: progress, failure, Try again, Hide", "SKIP", "--no-gui")
        record("D26", "Text before the cursor read in Notepad and Edge", "SKIP", "--no-gui")
        record("D27", "Corrections noticed in Notepad", "SKIP", "--no-gui")
        record("D28", "Quick continuation joins the sentence", "SKIP", "--no-gui")
    else:
        check_fresh_launch(exe)
    check_voice_engines(exe)
    check_hotkeys()
    check_tap_mode()
    # D10 (Local -> Cloud sticks) retired 2026-12-06: Cloud is gone; the
    # move back to Local is D61 (local_only_migration_test.py).
    _script_check("D11", "Overlapping dictations are typed in spoken order", "order_test.py")
    _script_check("D13", "Cloud busy/offline: Local fallback or retry, never lost", "cloud_busy_test.py", 300)
    _script_check("P4", "Leftover temp copies removed, a copy in use never touched", "temp_cleanup_test.py", 60)
    check_audio_race()
    _script_check("D21", "Lost hotkey release dropped, wake-up reset", "lost_release_test.py", 60)
    _script_check("D22", "Cloud connections reused, stale one retried, proxy falls back",
                  "cloud_conn_test.py", 120)
    _script_check("D24", "Win/Alt left held after the chord: every repeat masked", "alt_mask_test.py", 60)
    _script_check("D25", "Cloud silence trim never cuts quiet speech", "cloud_trim_test.py", 180)
    _script_check("W5", "settings.json saved atomically, one save at a time", "settings_save_test.py", 60)
    _script_check("W6", "Local models (General tab) show a background grammar download", "grammar_tile_test.py", 60)
    _script_check("W9", "Optimize Narration is opt-in: off by default, off = not loaded, used or updated",
                  "local_grammar_optin_test.py", 60)
    _script_check("D32", "Mic pre-roll: quick re-press keeps the first word, nothing reused, mic closes",
                  "preroll_test.py", 60)
    _script_check("D31", "Diagnostic data: off sends nothing; on never sends screen text",
                  "diagnostics_test.py", 60)
    _script_check("D34", "Microphone changes followed without a restart (Windows notifies, no polling)",
                  "mic_watch_test.py", 90)
    _script_check("D35", "Feedback image: types and 5 MB limit, multipart body intact",
                  "feedback_image_test.py", 60)
    _script_check("D38", "Color schemes: every text pair readable (4.5:1)", "palette_contrast_test.py", 30)
    _script_check("D39", "Processing shown; every not-typed case says why; text kept on the clipboard",
                  "not_typed_test.py", 60)
    _script_check("D40", "Mic and Cloud problems reported mid-speech, no false alarm",
                  "live_problem_test.py", 90)
    _script_check("D42", "Paste when Windows loses sight of the text box", "focus_glitch_test.py", 60)
    _script_check("D43", "Messages appear at the text cursor", "toast_place_test.py", 60)
    check_hotkey_rules()
    check_pipeline()
    check_text_rules()
    if not a.no_gui:
        check_layout()
        check_settings_design()
        check_tray()
        _script_check("W4", "Tray Microphone/Headphones submenus list devices", "tray_devices_test.py", 60)
        _script_check("D12", "Overlapping pastes keep the user's clipboard", "clipboard_race_test.py", 90)
        _script_check("D16", "Clipboard image/files/rich text survive; dictation kept out of history",
                      "clipboard_formats_test.py", 60)
        _script_check("F6", "Setup window: progress, plain failure reason, Try again, Hide, closes when ready",
                      "setup_window_test.py", 60)
        _script_check("D26", "Text before the cursor read, corrections noticed, in Edge (guest profile)",
                      "browser_context_e2e.py", 150)
        _script_check("D27", "Corrections noticed in Notepad", "fix_learning_e2e.py", 90)
        _script_check("D33", "Mid-sentence dictation: lowercase start, no stray full stop (rules + Notepad)",
                      "cursor_fit_e2e.py", 120)
        _script_check("D28", "Quick continuation joins the sentence; slow one, names, '?' don't",
                      "continuation_e2e.py", 120)
        _script_check("D62", "Real Notepad: every paste seen, clipboard back",
                      "paste_verify_notepad_test.py", 120)
        _script_check("D41", "Switched windows before the text was ready: it goes where you dictated",
                      "paste_target_test.py", 90)
    if a.grammar:
        check_grammar()
        check_guard_eval()
    else:
        record("D5", "Grammar (S1-mini) vs baseline", "SKIP", "add --grammar")
        record("D15", "Grammar: invented endings caught", "SKIP", "add --grammar")
    failed = [r for r in results if r[2] == "FAIL"]
    print(f"\n{len(results)} checks: {sum(r[2] == 'PASS' for r in results)} passed, "
          f"{len(failed)} failed, {sum(r[2] == 'SKIP' for r in results)} skipped."
          "\nManual items: see docs/RELEASE_QA.md.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
