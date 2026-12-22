"""Files named in HyperFlux Code chats (desktop app): read at once, changed only with the user's OK.

When a Code message names a file ("build a calculator into C:\\Projects\\calc.py"), the page asks
the bridge to read it, so the answer can use it (or knows it doesn't exist yet). If the answer
proposes changes, the page asks the bridge to check them (core/edits.py) and shows each one with
Change / No buttons; only a click on Change writes it. Running a .py / .js file (also to test it
after a change) always asks first in a window of HyperFlux's own, not the page's, so nothing in the
page can answer for the user. A new file is created only if it was named, didn't exist, and its
folder does. The page reaches this through the bridge with the
desktop app's private token, so a website can't.
"""

import re
import threading
import uuid
from pathlib import Path
from types import SimpleNamespace

from hyperflux.core import edits, runner
from hyperflux.core.commands import load_text_file

MAX_FILES = 3  # files read for one message
READ_CHARS = 12000  # shared by the files of one message: what fits an 8K conversation with room to answer
_PATH_START = re.compile(r'"([A-Za-z]:[\\/][^"\r\n]+)"|(?<![\w/\\])([A-Za-z]:[\\/][^\s"<>|*?]*)')
_TRAILING = ".,;:!?)]}'`"
_FILE_NAME = re.compile(r"[\\/][^\\/ ]*\.\w{1,10}$")  # ends in a name with an extension, no spaces after


def _exists(candidate):
    try:
        return Path(candidate).exists()
    except (OSError, ValueError):
        return False


def _has_folder(candidate):
    try:
        return Path(candidate).parent.is_dir()
    except (OSError, ValueError):
        return False


def find_named_paths(text):
    """Full Windows paths in a message, in order, at most MAX_FILES. A path may contain spaces
    without quotes: the longest run of words that names something that exists wins, or else (for
    a new file) the longest run that ends in a file name inside a folder that exists, or else the
    longest that ends in a file name (so a missing folder is reported, not a cut-off path)."""
    text = str(text or "")
    found = []
    for match in _PATH_START.finditer(text):
        if match.group(1):
            candidate = match.group(1).strip()
        else:
            words = text[match.start(2):].splitlines()[0].split(" ")
            runs = [" ".join(words[:count]).rstrip(_TRAILING) for count in range(min(len(words), 8), 0, -1)]
            runs = [run for run in runs if run]
            candidate = (next((run for run in runs if _exists(run)), None)
                         or next((run for run in runs if _FILE_NAME.search(run) and _has_folder(run)), None)
                         or next((run for run in runs if _FILE_NAME.search(run)), None)
                         or runs[-1])
        candidate = candidate.rstrip(_TRAILING)
        if len(candidate) > 3 and candidate.casefold() not in (path.casefold() for path in found):
            found.append(candidate)
        if len(found) >= MAX_FILES:
            break
    return found


class DesktopFiles:
    """What HyperFlux Code in the desktop app has read and changed while it runs."""

    def __init__(self, confirm_run=None):
        # confirm_run(command, folder, input) -> True only when the user says yes. Without it nothing runs.
        self._confirm_run = confirm_run or (lambda *_: False)
        self.opened_files = {}  # file_key -> fingerprint, or edits.ABSENT for one to create
        self.edit_history = []
        self._pending = {}  # proposal id -> Proposal, waiting for Change / No
        self._applied = {}  # proposal id -> history entry, for Undo
        self._lock = threading.Lock()

    def read(self, text, recent=(), limit=READ_CHARS):
        """Read the files a message names (or, if it names none, the ones the chat used last).
        limit: characters for all of them together (less with a small conversation memory)."""
        named = find_named_paths(text) or [path for path in recent if isinstance(path, str)][:MAX_FILES]
        share = max(2000, min(int(limit), READ_CHARS) // max(1, len(named)))
        results = []
        with self._lock:
            for typed in named:
                path = Path(typed)
                entry = {"path": str(path), "name": path.name, "exists": False, "content": "",
                         "truncated": False, "lines": 0, "problem": "", "creatable": False}
                if path.is_file():
                    content, truncated, problem = load_text_file(path, share)
                    entry.update(exists=True, content=content, truncated=truncated, problem=problem)
                    if not problem:
                        edits.remember_read(self, path)
                        entry["lines"] = 0 if not content.strip() else content.rstrip("\n").count("\n") + 1
                elif path.exists():
                    entry["problem"] = "a folder, not a file"
                else:
                    why = edits.remember_missing(self, path)
                    entry["creatable"] = not why
                    entry["problem"] = "" if not why else f"not found, and it can't be created: {why}"
                results.append(entry)
        return results

    def propose(self, answer, chat_paths):
        """Check the changes an answer proposes to this chat's files. Nothing is written."""
        with self._lock:
            keys = {edits.file_key(path) for path in chat_paths if isinstance(path, str)}
            view = SimpleNamespace(opened_files={key: value for key, value in self.opened_files.items()
                                                 if key in keys}, edit_history=[])
            shown = []
            for proposal in edits.find_proposals(view, answer):
                entry = {"id": "", "path": str(proposal.path), "name": proposal.path.name, "kind": proposal.kind,
                         "problem": proposal.problem, "diff": proposal.diff, "added": proposal.added,
                         "removed": proposal.removed, "reasons": proposal.reasons, "whole": proposal.whole, "retry": proposal.retry,
                         "runnable": False, "reads_input": False, "test_input": None}
                if not proposal.problem and runner.RUNTIMES.get(proposal.path.suffix.lower()):
                    # For the test run after a change: the model's test input, and whether it needs any.
                    entry.update(runnable=True, test_input=edits.test_input(answer),
                                 reads_input=edits.reads_input(proposal.path, proposal.new_bytes.decode("utf-8", "replace")))
                if not proposal.problem:
                    entry["id"] = uuid.uuid4().hex
                    self._pending[entry["id"]] = proposal
                shown.append(entry)
            return shown

    def apply(self, proposal_id):
        """The user clicked Change (or Create): write it, if it is still safe to."""
        with self._lock:
            proposal = self._pending.pop(str(proposal_id), None)
            if proposal is None:
                return False, "That change is no longer waiting: it was already decided, or HyperFlux restarted."
            done, note = edits.apply(self, proposal, undo_hint="Undo puts it back.")
            if done:
                self._applied[proposal_id] = self.edit_history[-1]
            return done, note

    def decline(self, proposal_id):
        with self._lock:
            proposal = self._pending.pop(str(proposal_id), None)
        name = proposal.path.name if proposal else "the file"
        verb = "created" if proposal and proposal.kind == "create" else "changed"
        return True, f"Not {verb}: you said no, so {name} is as it was."

    def run(self, path, stdin_text, chat_paths):
        """Run a .py / .js file from this chat, if the user says yes (core/runner.py)."""
        keys = {edits.file_key(item) for item in chat_paths if isinstance(item, str)}
        if not isinstance(path, str) or edits.file_key(path) not in keys:
            return {"command": "", "folder": "", "output": "", "exit_code": None, "seconds": 0,
                    "timed_out": False, "problem": "that file isn't part of this chat",
                    "summary": "Not run: that file isn't part of this chat."}
        with self._lock:
            view = SimpleNamespace(opened_files={edits.file_key(path): self.opened_files.get(edits.file_key(path))})
        stdin_text = str(stdin_text or "")[:4000]
        approval = runner.approve(view, path, stdin_text, self._confirm_run)
        result = runner.run_file(view, path, stdin_text, approval=approval)
        result["summary"] = runner.summary(result)
        return result

    def undo(self, proposal_id):
        with self._lock:
            entry = self._applied.get(str(proposal_id))
            if entry is None:
                return False, "That change can't be undone from here any more (HyperFlux may have restarted)."
            note = edits.undo(self, entry)
            done = note.startswith("Undone")
            if done:
                self._applied.pop(str(proposal_id), None)
            return done, note
