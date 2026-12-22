"""Run a code file from the chat, only when the user clicks Run (or says yes to /run).

HyperFlux never runs a command the model writes. It runs one kind of thing: a .py file with the
Python installed on this PC, or a .js file with Node.js, built here as `python <file>` /
`node <file>`. Only a file read, changed or created in this chat, unchanged since HyperFlux last
saw it, outside Windows and program folders. It runs in the file's folder with no window, gets
the input the user typed (if any), and is stopped (with anything it started) after a time limit.
The code still runs with the user's own permissions, which is why every run needs their yes:
run_file() refuses without an Approval, and only approve() makes one, by asking the user. Each
approval is for one run of one file, exactly as it was when they said yes, with that input.
"""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from hyperflux.core import edits

TIME_LIMIT = 15  # seconds
OUTPUT_LIMIT = 20000  # characters kept of what it prints
RUNTIMES = {".py": "Python", ".js": "Node.js"}
_found = {}


def _works(command):
    """True if `command --version` answers (the Microsoft Store stand-ins for python don't)."""
    try:
        result = subprocess.run(command + ["--version"], capture_output=True, text=True, timeout=10,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and bool((result.stdout + result.stderr).strip())


def _all_on_path(name):
    """Every `name` program on PATH, in order (shutil.which only gives the first)."""
    found = []
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        program = shutil.which(name, path=folder) if folder else None
        if program and program not in found:
            found.append(program)
    return found


def find_runtime(suffix):
    """The command that runs a .py or .js file on this PC, or None. Looked up once."""
    if suffix in _found:
        return _found[suffix]
    candidates = []
    if suffix == ".py":
        # A real python.exe starts fastest; the py launcher and the WindowsApps stand-ins are slower
        # (or, for the stand-ins, only open the Microsoft Store), so they come last.
        found = _all_on_path("python") + _all_on_path("python3")
        candidates += [[path] for path in found if "windowsapps" not in path.casefold()]
        if shutil.which("py"):
            candidates.append([shutil.which("py"), "-3"])
        candidates += [[path] for path in found if "windowsapps" in path.casefold()]
    elif suffix == ".js" and shutil.which("node"):
        candidates.append([shutil.which("node")])
    _found[suffix] = next((command for command in candidates if _works(command)), None)
    return _found[suffix]


def check_runnable(engine, path):
    """Why `path` may not be run, or "" if it may."""
    path = Path(path)
    if path.suffix.lower() not in RUNTIMES:
        return "HyperFlux only runs .py (Python) and .js (Node.js) files"
    expected = (getattr(engine, "opened_files", None) or {}).get(edits.file_key(path))
    if expected is None or expected == edits.ABSENT:
        return "it wasn't read, changed or created in this chat"
    if edits._protected(path):
        return "it is in a Windows, program or HyperFlux folder"
    try:
        data = path.read_bytes()
    except OSError:
        return "it can't be opened"
    if edits.fingerprint(data) != expected:
        return "it changed on disk since HyperFlux last saw it; read it again first"
    if find_runtime(path.suffix.lower()) is None:
        return f"{RUNTIMES[path.suffix.lower()]} isn't installed on this PC"
    return ""


class Approval:
    """The user's yes to one run. Made only by approve()."""

    def __init__(self, path, fingerprint, stdin_text):
        self._for = (edits.file_key(path), fingerprint, stdin_text)
        self._used = False

    def use(self, path, fingerprint, stdin_text):
        """True once, and only for the run that was approved."""
        valid = not self._used and self._for == (edits.file_key(path), fingerprint, stdin_text)
        self._used = True
        return valid


def approve(engine, path, stdin_text, ask):
    """Ask the user about this run. ask(command, folder, stdin_text) -> True only for a yes.
    Returns an Approval, or None (they said no, or the file may not be run at all)."""
    path = Path(path)
    if check_runnable(engine, path):
        return None
    fingerprint = engine.opened_files[edits.file_key(path)]
    if ask(describe_command(path), str(path.parent), stdin_text) is not True:
        return None
    return Approval(path, fingerprint, stdin_text)


def describe_command(path):
    """What the user is asked to approve: the command, shown the simple way."""
    path = Path(path)
    return ("python " if path.suffix.lower() == ".py" else "node ") + path.name


def _stop(process):
    """Stop the program and anything it started."""
    if os.name == "nt":
        try:
            from hyperflux.desktop.process_tree import descendant_pids, terminate_pid
            for pid in reversed(descendant_pids(process.pid)):
                terminate_pid(pid)
        except Exception:  # noqa: BLE001 - best effort; the program itself is still stopped below
            pass
    process.kill()


def run_file(engine, path, stdin_text="", time_limit=TIME_LIMIT, approval=None):
    """Run an approved file. Returns {command, folder, output, exit_code, seconds, timed_out, problem}."""
    path = Path(path)
    result = {"command": describe_command(path), "folder": str(path.parent), "output": "", "exit_code": None,
              "seconds": 0.0, "timed_out": False, "problem": check_runnable(engine, path)}
    if not result["problem"]:
        # The file is checked against the fingerprint here too, so it can't change after the yes.
        if not isinstance(approval, Approval) or not approval.use(
                path, engine.opened_files[edits.file_key(path)], stdin_text):
            result["problem"] = "you didn't approve it"
    if result["problem"]:
        return result
    command = find_runtime(path.suffix.lower()) + [path.name]
    environment = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    started = time.monotonic()
    try:
        process = subprocess.Popen(command, cwd=path.parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, env=environment,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as error:
        result["problem"] = f"it couldn't be started ({error.strerror or error})"
        return result
    text = str(stdin_text or "")
    if text and not text.endswith("\n"):
        text += "\n"
    try:
        output, _ = process.communicate(text.encode("utf-8"), timeout=time_limit)
    except subprocess.TimeoutExpired:
        _stop(process)
        output, _ = process.communicate()
        result["timed_out"] = True
    result["seconds"] = round(time.monotonic() - started, 2)
    result["exit_code"] = process.returncode
    decoded = (output or b"").decode("utf-8", errors="replace").replace("\r\n", "\n")
    if len(decoded) > OUTPUT_LIMIT:
        decoded = decoded[:OUTPUT_LIMIT] + "\n[…more output left out]"
    result["output"] = decoded
    return result


def summary(result):
    """One line: how the run ended."""
    if result["problem"]:
        return f"Not run: {result['problem']}."
    if result["timed_out"]:
        return f"Stopped after {TIME_LIMIT} s (it may be waiting for input, or never ending)."
    ok = "finished" if result["exit_code"] == 0 else f"failed (exit code {result['exit_code']})"
    return f"{ok} in {result['seconds']} s"


if __name__ == "__main__":  # python -m hyperflux.core.runner: which runtimes this PC has
    for suffix, name in RUNTIMES.items():
        print(name, find_runtime(suffix) or "not found", file=sys.stdout)
