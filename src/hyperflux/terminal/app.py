"""Terminal chat loop.

Looks and feels like a modern coding CLI (a "/" command menu, @file mentions, history, Esc to stop),
but HyperFlux never runs commands or creates or deletes files. It changes a file only when the
model proposes a change, HyperFlux shows it as a diff, and the user presses y (core/edits.py).
"""

import ctypes
import os
import re
import sys
import threading
import time
from pathlib import Path

import requests
from rich.text import Text

from hyperflux.config import Config
from hyperflux.core import edits, kobold, runner
from hyperflux.core.commands import (
    _resolve,
    build_mentions_prompt,
    find_mentions,
    mentioned_files,
    read_to_fit,
    split_path_argument,
)
from hyperflux.core.engine import HyperFluxEngine, _thought_label
from hyperflux.core.models import get_model
from hyperflux.desktop.files import find_named_paths
from hyperflux.search.bridge import search_bridge_is_running, start_search_bridge
from hyperflux.terminal.catalog import help_text, matching_commands
from hyperflux.terminal.keyboard import ask_program_input, ask_yes_no, read_user_input
from hyperflux.terminal.ui import UI, console

HELP_TEXT = help_text()

# An answer with a shell code block suggests commands: say that HyperFlux didn't run them.
SUGGESTED_COMMAND = re.compile(r"```(?:powershell|pwsh|ps1|ps|cmd|bat|batch|bash|sh|zsh|shell|console|terminal)\b", re.IGNORECASE)

# What a command looks at, shown as an action line before the answer: name, what it reads.
_ACTIONS = (
    (re.compile(r"^/(?:read|review|explain|fix|tests)\s+(?:\"([^\"]+)\"|'([^']+)'|(\S+))", re.IGNORECASE), "Read"),
    (re.compile(r"^/files(?:\s+(.+))?$", re.IGNORECASE), "List"),
    (re.compile(r"^/search\s+(.+)$", re.IGNORECASE), "Web search"),
)
# After a quote, a name may contain spaces; without one, it ends at the first space.
_PATH_ARGUMENT = re.compile(r'^(/(?:read|review|explain|fix|tests|files|folder|run)\s+)("?)((?(2)[^"]*|[^"\s]*))$', re.IGNORECASE)
_AT_WORD = re.compile(r'(^|\s)@("?)((?(2)[^"]*|[^"\s]*))$')
_UNREACHABLE = "Can't reach the model server on localhost:5001. Open the HyperFlux desktop app so your model is running, then try again."


def describe_action(user_input):
    """("Read", "app.py") for /read app.py, and so on; None for an ordinary message."""
    text = user_input.strip()
    for pattern, name in _ACTIONS:
        match = pattern.match(text)
        if match:
            target = next((group for group in match.groups() if group), "") or ("this folder" if name == "List" else "")
            return name, target.strip().strip('"').strip("'")
    return None


def _shorten_left(text, room):
    return text if len(text) <= room else "…" + text[-max(1, room - 1):]


def footer_text(engine, width=None):
    """The status line under the input box: mode, thinking, memory used, speed, folder."""
    model = get_model(engine.model_id)
    thinking = {"never": "no thinking", "always": "always thinks"}.get(
        model["thinking"], "think on" if engine.thinking_enabled else "think off")
    parts = ["? for help", model["short"], thinking]
    used = getattr(engine, "last_context_tokens", None)
    if used:
        parts.append(f"memory {min(100, round(100 * used / max(1, engine.max_context_length)))}%")
    speed = getattr(engine, "last_generation_tps", None)
    if speed:
        parts.append(f"{speed:.1f} tok/s")
    text = " · ".join(parts)
    folder = str(engine.read_folder)
    room = (width or 10**6) - len(text) - 5
    return text + " · " + (_shorten_left(folder, room) if room > 12 else "")


def suggestions(engine, text):
    """What Tab would complete: "/" commands, then file names after @, /read, the code commands, /files or /folder."""
    if "\n" in text:
        return []
    commands = matching_commands(text)
    if commands:
        return [(f"{command:<14}{description}", command + (" " if arguments else ""))
                for command, arguments, description, _group in commands]
    match = _PATH_ARGUMENT.match(text) or _AT_WORD.search(text)
    if not match:
        return []
    head = text[:match.start(2)] if match.re is _PATH_ARGUMENT else text[:match.end(1)] + "@"
    partial = match.group(3)
    # Keep the slash the user typed: \ on Windows unless they used /.
    sep = "/" if "/" in partial and "\\" not in partial else "\\"
    folder_part, _, name_part = partial.replace("\\", "/").rpartition("/")
    folder_part = folder_part.replace("/", sep)
    if re.fullmatch(r"[A-Za-z]:", folder_part):  # "C:" alone means the current folder on C:, not its root
        folder_part += sep
    folder = _resolve(engine, folder_part) if folder_part else Path(engine.read_folder)
    try:
        entries = sorted((e for e in os.scandir(folder) if e.name.lower().startswith(name_part.lower())),
                         key=lambda e: (not e.is_dir(), e.name.lower()))[:40]
    except OSError:
        return []
    found = []
    for entry in entries:
        is_folder = entry.is_dir()
        path = (folder_part.rstrip(sep) + sep if folder_part else "") + entry.name + (sep if is_folder else "")
        quoted = '"' + path if " " in path else path
        found.append((entry.name + (sep if is_folder else ""), head + quoted))
    return found


def _stop_generation():
    """Ask KoboldCpp to stop the answer it is writing (Esc or Ctrl+C). The answer so far is kept."""
    try:
        requests.post(Config.KOBOLD_API_URL.rsplit("/api/v1/generate", 1)[0] + "/api/extra/abort", json={}, timeout=3)
    except requests.RequestException:
        pass


class EscWatcher:
    """While an answer is written, Esc stops it (like "esc to interrupt"). Windows console only."""

    def __init__(self):
        self.pressed = False
        self._done = threading.Event()
        self._thread = None

    def __enter__(self):
        if os.name == "nt" and sys.stdin.isatty():
            self._thread = threading.Thread(target=self._watch, name="HyperFluxEsc", daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *exc):
        self._done.set()
        if self._thread is not None:
            self._thread.join(0.5)
        return False

    def _watch(self):
        from ctypes import wintypes

        class KeyEventRecord(ctypes.Structure):
            _fields_ = [("key_down", wintypes.BOOL), ("repeat_count", wintypes.WORD),
                        ("virtual_key_code", wintypes.WORD), ("virtual_scan_code", wintypes.WORD),
                        ("unicode_char", wintypes.WCHAR), ("control_key_state", wintypes.DWORD)]

        class EventRecord(ctypes.Union):
            _fields_ = [("key_event", KeyEventRecord)]

        class InputRecord(ctypes.Structure):
            _anonymous_ = ("event",)
            _fields_ = [("event_type", wintypes.WORD), ("event", EventRecord)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetStdHandle.restype = wintypes.HANDLE
        handle = kernel32.GetStdHandle(wintypes.DWORD(-10))
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.ReadConsoleInputW.argtypes = [wintypes.HANDLE, ctypes.POINTER(InputRecord), wintypes.DWORD,
                                               ctypes.POINTER(wintypes.DWORD)]
        while not self._done.is_set():
            if kernel32.WaitForSingleObject(handle, 100) != 0:
                continue
            record, count = InputRecord(), wintypes.DWORD()
            if not kernel32.ReadConsoleInputW(handle, ctypes.byref(record), 1, ctypes.byref(count)):
                return
            key = record.key_event
            if record.event_type == 0x0001 and key.key_down and key.virtual_key_code == 0x1B:
                self.pressed = True
                _stop_generation()
                return


def _header(engine, server_ok=True):
    if server_ok:
        engine._load_model_name()  # the server may still have been loading when the engine started
    UI.header(engine.model_name, engine.read_folder, get_model(engine.model_id)["short"], server_ok)


def _read_summary(entry):
    """The "⎿" line for a file that was read: its size, or why it wasn't."""
    if entry.get("missing"):
        return "not there yet · it can be created if you say yes"
    if entry["problem"]:
        return entry["problem"]
    lines = entry["content"].count("\n") + 1
    return f"{lines:,} line{'s' if lines != 1 else ''}" + (" · cut to fit the memory" if entry["truncated"] else "")


def named_files(engine, text, skip=()):
    """Full paths typed in a message ("build a calculator into C:\\Projects\\calc.py"), read like
    @files. One that doesn't exist yet, in a folder that does, is noted so the answer may offer
    to create it (only if the user says yes)."""
    found = [typed for typed in find_named_paths(text)
             if str(Path(typed)).casefold() not in {str(path).casefold() for path in skip}]
    files = []
    for typed in found:
        path = Path(typed)
        entry = {"name": typed, "path": path, "content": "", "truncated": False, "problem": "", "missing": False}
        if path.exists():
            entry["content"], entry["truncated"], entry["problem"] = read_to_fit(engine, path, max(1, len(found)))
        else:
            why = edits.remember_missing(engine, path)
            entry["missing"] = not why
            entry["problem"] = "" if not why else f"not found, and it can't be created: {why}"
        files.append(entry)
    return files


def _answer_with_mentions(engine, user_input):
    """A message with @files or full paths: read them (shown as action lines), then ask about them."""
    files = mentioned_files(engine, user_input) if find_mentions(user_input) else []
    files += named_files(engine, user_input, skip=[entry["path"] for entry in files])
    for entry in files:
        UI.render_action("Read", entry["name"], _read_summary(entry))
    if all(entry["problem"] and not entry.get("missing") for entry in files):
        return "None of those files could be read, so there was nothing to look at. Check the names with /files."
    engine.response_rendered_live = False
    return engine.query_local_llm(build_mentions_prompt(user_input, files), remember_as=user_input)


def offer_changes(engine, answer, ask=ask_yes_no, get_input=ask_program_input):
    """Show each change the answer proposes and make it only if the user says yes. For a changed
    .py / .js file it then asks whether to run it once as a test, and shows the real output."""
    for proposal in edits.find_proposals(engine, answer):
        if proposal.problem:
            UI.render_note(f"Not changed: {proposal.path.name}: {proposal.problem}.")
            continue
        UI.render_edit(proposal)
        creating = proposal.kind == "create"
        testable = proposal.path.suffix.lower() in runner.RUNTIMES
        if testable:
            UI.render_note(f"Afterwards HyperFlux asks whether to test it with {runner.describe_command(proposal.path)}.")
        done = False
        if ask(f"{'Create' if creating else 'Change'} {proposal.path.name}?"):
            done, note = edits.apply(engine, proposal)
        else:
            note = (f"Not created: you said no, so there is no {proposal.path.name}." if creating
                    else f"Not changed: you said no, so {proposal.path.name} is as it was.")
        UI.render_note(note)
        # Tell the model what happened, so it doesn't assume the file changed (or didn't).
        if engine.chat_history:
            engine.chat_history[-1]["assistant"] += f"\n\n[{note}]"
        if done and testable:
            _test_after_change(engine, proposal, answer, get_input, ask)


def _test_after_change(engine, proposal, answer, get_input, ask):
    """If the user says yes, run a just-changed file once, with the answer's test input (or what the user types if
    it waits for input), and show and remember what it really printed."""
    if runner.check_runnable(engine, proposal.path) or not ask(f"Run {proposal.path.name} once to test it?"):
        UI.render_note("Not tested.")
        return
    stdin = edits.test_input(answer)
    if stdin is None and edits.reads_input(proposal.path, proposal.new_bytes.decode("utf-8", "replace")):
        UI.render_note(f"{proposal.path.name} waits for typed input; type what to test it with.")
        stdin = get_input()
    stdin = stdin or ""
    approval = runner.approve(engine, proposal.path, stdin, lambda *_: True)  # they just said yes
    result = runner.run_file(engine, proposal.path, stdin, approval=approval)
    UI.render_run(proposal.path, result, runner.summary(result))
    if engine.chat_history:
        engine.chat_history[-1]["assistant"] += (
            f"\n[HyperFlux ran {result['command'] or proposal.path.name} to test it: {runner.summary(result)}]"
            f"\nOutput:\n{result['output'][-4000:] or '(nothing)'}")


def run_command(engine, argument, ask=ask_yes_no, get_input=ask_program_input):
    """/run <file>: run a .py / .js file from this chat, after a warning and a yes. HyperFlux
    builds the command itself (python file.py / node file.js); the output goes into the chat
    memory, so "fix it" works next."""
    target = argument.strip().strip('"').strip("'")
    if not target:
        UI.render_note("Usage: /run <file>   e.g. /run calc.py   (a .py or .js file read, changed or created in this chat)")
        return
    path = _resolve(engine, target)
    problem = runner.check_runnable(engine, path)
    if problem:
        UI.render_note(f"Not run: {problem}.")
        return
    command = runner.describe_command(path)
    UI.render_note(f"This runs {command} in {path.parent} on your PC, with your permissions, and stops it after "
                   f"{runner.TIME_LIMIT} s. Only run code you have checked.")
    if not ask(f"Run {path.name}?"):
        UI.render_note("Not run: you said no.")
        return
    stdin = get_input()
    approval = runner.approve(engine, path, stdin, lambda *_: True)  # they just said yes
    result = runner.run_file(engine, path, stdin, approval=approval)
    UI.render_run(path, result, runner.summary(result))
    engine.chat_history.append({
        "user": f"/run {path}",
        "assistant": f"[HyperFlux ran {command} for the user: {runner.summary(result)}]\nOutput:\n{result['output'][-4000:] or '(nothing)'}",
    })


def _start_bridge(engine):
    address = f"{Config.SEARCH_BRIDGE_HOST}:{Config.SEARCH_BRIDGE_PORT}"
    try:
        bridge = start_search_bridge(
            engine,
            Config.SEARCH_BRIDGE_HOST,
            Config.SEARCH_BRIDGE_PORT,
            Config.SEARCH_RESULT_COUNT,
        )
    except OSError:
        if not search_bridge_is_running(Config.SEARCH_BRIDGE_HOST, Config.SEARCH_BRIDGE_PORT):
            console.print(Text(f"  Web search is unavailable (nothing answers on {address}).", style="dim"))
        return None
    return bridge


def run_terminal():
    engine = HyperFluxEngine()
    engine.on_auto_pick = lambda model_id, reason: UI.render_action("Auto", get_model(model_id)["short"], reason)
    transcript = []
    search_bridge = _start_bridge(engine)
    server_ok = kobold.fetch_model_name() is not None
    _header(engine, server_ok)

    def redraw():
        """Clear the screen and reprint the whole chat at the window's current size."""
        nonlocal server_ok
        if not server_ok:  # it may have finished loading since the terminal opened
            server_ok = kobold.fetch_model_name() is not None
            if server_ok:
                engine._load_model_name()
        UI.redraw(engine.model_name, engine.read_folder, get_model(engine.model_id)["short"], server_ok)

    while True:
        try:
            user_input = read_user_input(footer_text(engine, console.size.width),
                                         lambda typed: suggestions(engine, typed),
                                         on_resize=redraw).rstrip("\r\n")
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]Session ended.[/dim]\n")
            break
        command = user_input.strip().lower()
        if not command:
            continue
        if command in {"exit", "quit", "/exit", "/quit"}:
            console.print("[dim]Session ended.[/dim]\n")
            break
        if command == "/restart-ui":
            redraw()
            continue
        if command == "/clear":
            engine.chat_history = []
            engine.last_reasoning = ""
            engine.last_context_tokens = None
            engine.opened_files.clear()  # a change can only be offered for a file read in this chat
            transcript = []
            UI.log.clear()
            UI.clear_screen()
            server_ok = kobold.fetch_model_name() is not None
            _header(engine, server_ok)
            continue
        if command == "/run" or command.startswith("/run "):
            UI.render_user_message(user_input)
            run_command(engine, user_input.strip()[4:])
            continue
        if command == "/undo":
            UI.render_user_message(user_input)
            UI.render_note(edits.undo(engine))
            continue
        if command in {"/help", "?"}:
            UI.render_user_message(user_input)
            UI.show(HELP_TEXT, "")
            continue

        if not engine.context_checked:
            # The server was still loading at start: learn its memory size before sizing prompts.
            server_ok = engine.check_server_again() or server_ok
        UI.render_user_message(user_input)
        action = describe_action(user_input)
        if action and action[0] == "Read":
            target = action[1]
            arguments = user_input.strip().split(None, 1)
            if user_input.strip().startswith("/") and len(arguments) == 2:
                target = (split_path_argument(engine, arguments[1]) or (target,))[0]
            entry = {"path": _resolve(engine, target)}
            entry["content"], entry["truncated"], entry["problem"] = read_to_fit(engine, entry["path"])
            UI.render_action("Read", target, _read_summary(entry))
        elif action:
            UI.render_action(*action)
        UI.turn_started = time.monotonic()
        stopped = False
        try:
            with EscWatcher() as watcher:
                if not command.startswith("/") and (find_mentions(user_input) or find_named_paths(user_input)):
                    response = _answer_with_mentions(engine, user_input)
                else:
                    response = engine.process_chat(user_input)
            stopped = watcher.pressed
        except KeyboardInterrupt:
            _stop_generation()
            UI.render_note("Stopped. Nothing was run or changed.")
            continue
        text = str(response)
        if text.startswith("[error]Pipeline Error") and "onnection" in text:
            UI.render_error(_UNREACHABLE)
            continue
        if not engine.response_rendered_live:
            UI.render_assistant_response(response)
        else:
            # Already on screen; keep it (with any sources list) for a redraw at a new width.
            console.print()
            UI.remember(UI.assistant_panel(text, _thought_label(engine.last_thought_seconds)), "")
        if stopped:
            UI.render_note("Stopped by Esc. The answer above is as far as it got; nothing was run or changed.")
        if not stopped:  # a cut-off answer may hold half a change: offer none of it
            offer_changes(engine, text)
        if SUGGESTED_COMMAND.search(text):
            UI.render_note("Not run: HyperFlux only suggests commands. Double-check each one before you run it: "
                           "what it is for, and which files, folders or settings it touches. A small model can "
                           "be wrong, even when it sounds sure.")
        transcript.append((user_input, response))

    if search_bridge is not None:
        search_bridge.shutdown()
        search_bridge.server_close()
