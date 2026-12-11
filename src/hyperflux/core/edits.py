"""Small changes to the user's files, proposed by the model and made only with the user's OK.

A small local model can write wrong code, so nothing here changes a file on its own. The model
writes edit blocks (the exact lines to find, then what to put there); HyperFlux checks each one
and turns it into a diff, and the terminal asks the user before writing anything. The rules:

- Only a file the user read into this chat (with @file, /read, /review, /explain, /fix or /tests)
  can be changed, and only if it hasn't changed on disk since it was read.
- Every block must match exactly one place in that file; any block that doesn't means no change
  at all to that file. Big rewrites are refused.
- Never creates, renames or deletes a file, and never runs anything.
- Keeps a copy of the file before each change, so /undo can put it back.
"""

import difflib
import hashlib
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from hyperflux import paths
from hyperflux.config import Config

# <<<<<<< SEARCH / ======= / >>>>>>> REPLACE, the format coding tools use for small edits.
_OPEN = r"^[ \t]*<{5,9}[ \t]*SEARCH[^\n]*\n"
_MIDDLE = r"^[ \t]*={5,9}[ \t]*\n"
_CLOSE = r"^[ \t]*>{5,9}[ \t]*REPLACE[ \t]*$"
EDIT_BLOCK = re.compile(_OPEN + r"(.*?)" + _MIDDLE + r"(.*?)" + _CLOSE, re.MULTILINE | re.DOTALL)
# The same block with the code fence a model often puts around it, for display.
_FENCED_BLOCK = re.compile(r"(?:^[ \t]*```[^\n`]*\n)?" + _OPEN + r"(.*?)" + _MIDDLE + r"(.*?)" + _CLOSE
                           + r"(?:\n[ \t]*```[ \t]*$)?", re.MULTILINE | re.DOTALL)
_UNFINISHED = re.compile(r"(?:^[ \t]*```[^\n`]*\n)?^[ \t]*<{5,9}[ \t]*SEARCH.*\Z", re.MULTILINE | re.DOTALL)


@dataclass
class Proposal:
    """One file's change, checked and ready to show. `problem` says why it can't be made."""
    path: Path
    problem: str = ""
    old_bytes: bytes = b""
    new_bytes: bytes = b""
    diff: str = ""
    added: int = 0
    removed: int = 0
    blocks: int = 0
    reasons: list = field(default_factory=list)  # what each change is for, in the model's words


def fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def remember_read(engine, path, data=None):
    """Note that the user read `path` into the chat, and what it held, so a change to it can be
    offered later. Files too big to edit safely are not noted."""
    files = getattr(engine, "opened_files", None)
    if files is None:
        return
    path = Path(path)
    try:
        if data is None:
            if path.stat().st_size > Config.MAX_EDIT_FILE_BYTES:
                return
            data = path.read_bytes()
    except OSError:
        return
    if len(data) > Config.MAX_EDIT_FILE_BYTES:
        return
    key = str(path.resolve())
    files.pop(key, None)  # the newest read goes last
    files[key] = fingerprint(data)


def parse_edit_blocks(text):
    """[(find, replace, reason)] for every complete edit block in an answer, blank edge lines
    removed. reason is the line the model wrote just before the block to say what it is for
    ("" when it said nothing)."""
    text = str(text).replace("\r\n", "\n")
    blocks = []
    for match in EDIT_BLOCK.finditer(text):
        blocks.append((_trim_blank_edges(match.group(1)), _trim_blank_edges(match.group(2)),
                       _reason_before(text[:match.start()])))
    return blocks


def _reason_before(text):
    """The last line of prose before an edit block: its purpose. Not a fence or another block."""
    for line in reversed(text.split("\n")):
        line = line.strip()
        if not line or line.startswith("```"):
            continue
        if re.match(r"^(?:>{5,9}|<{5,9}|={5,9})", line):
            return ""  # straight after another block: nothing said about this one
        line = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line)  # list markers
        return line.replace("**", "").strip().rstrip(":").strip()
    return ""


def _trim_blank_edges(text):
    lines = text.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def show_edit_blocks(text):
    """An answer with its edit blocks drawn as -/+ diff code (the raw markers look broken in
    Markdown). A block still being written becomes a short note until it is finished."""
    def as_diff(match):
        old, new = _trim_blank_edges(match.group(1)), _trim_blank_edges(match.group(2))
        body = "\n".join(["- " + line for line in old] + ["+ " + line for line in new])
        return f"```diff\n{body}\n```"
    shown = _FENCED_BLOCK.sub(as_diff, str(text).replace("\r\n", "\n"))
    return _UNFINISHED.sub("*(writing a change…)*", shown)


def _find_once(lines, find):
    """Where `find` (a list of lines) starts in `lines`, if it is there exactly once.
    Spaces at line ends don't count. Returns (index, count)."""
    if not find:
        return None, 0
    wanted = [line.rstrip() for line in find]
    stripped = [line.rstrip() for line in lines]
    found = [i for i in range(len(lines) - len(find) + 1) if stripped[i:i + len(find)] == wanted]
    return (found[0] if len(found) == 1 else None), len(found)


def _protected(path: Path) -> bool:
    """Windows, installed programs, and HyperFlux's own installed files are never changed."""
    roots = [os.environ.get(name) for name in ("WINDIR", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")]
    if getattr(sys, "frozen", False):
        roots.append(str(paths.RESOURCE_ROOT))
    target = os.path.normcase(str(path))
    return any(root and (target + os.sep).startswith(os.path.normcase(root.rstrip("\\/")) + os.sep) for root in roots)


def _decode(data: bytes):
    """(text with \\n line ends, BOM, line end) or None if it isn't clean UTF-8 text."""
    bom = b"\xef\xbb\xbf" if data.startswith(b"\xef\xbb\xbf") else b""
    try:
        text = data[len(bom):].decode("utf-8")
    except UnicodeDecodeError:
        return None
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), bom, newline


def _check_file(engine, key):
    """(path, current bytes, problem) for a file that was read into the chat."""
    path = Path(key)
    if _protected(path):
        return path, b"", "it is a Windows, program or HyperFlux file, which HyperFlux never changes"
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return path, b"", "it no longer exists"
    except OSError as error:
        return path, b"", f"it can't be opened ({error.strerror or error})"
    if fingerprint(data) != engine.opened_files.get(key):
        return path, data, "it changed on disk after it was read; read it again and ask once more"
    if _decode(data) is None:
        return path, data, "it isn't plain UTF-8 text, so HyperFlux won't rewrite it"
    return path, data, ""


def find_proposals(engine, answer):
    """The changes an answer proposes, one Proposal per file, checked but not made."""
    blocks = parse_edit_blocks(answer)
    files = list(getattr(engine, "opened_files", {}) or {})
    if not blocks:
        return []
    if not files:
        return [Proposal(Path("(no file)"), "no file has been read into this chat, so there is nothing to change")]

    checked = {key: _check_file(engine, key) for key in files}
    texts = {key: _decode(data)[0].split("\n") for key, (_, data, problem) in checked.items() if not problem}
    # Each block goes to the file where its lines are found; the newest file wins a tie.
    by_file, unmatched = {}, 0
    for find, replace, reason in blocks:
        homes = [key for key in reversed(files) if key in texts and _find_once(texts[key], find)[1]]
        if not homes:
            blocked = [key for key in reversed(files) if checked[key][2]]
            if blocked:  # it may belong to a file that can't be changed: say why
                by_file.setdefault(blocked[0], [])
            else:
                unmatched += 1
            continue
        by_file.setdefault(homes[0], []).append((find, replace, reason))

    proposals = []
    for key, file_blocks in by_file.items():
        path, data, problem = checked[key]
        if problem:
            proposals.append(Proposal(path, problem))
            continue
        proposals.append(_build(path, data, file_blocks))
    if unmatched:
        proposals.append(Proposal(Path(files[-1]), f"{unmatched} change{'s' if unmatched != 1 else ''} didn't match "
                                  "the file's current lines exactly, so nothing was changed"))
    return proposals


def _build(path, data, blocks):
    text, bom, newline = _decode(data)
    lines = text.split("\n")
    for number, (find, replace, _reason) in enumerate(blocks, 1):
        start, count = _find_once(lines, find)
        if start is None:
            why = "isn't in the file" if count == 0 else f"is in the file {count} times, so it's unclear which to change"
            label = f"change {number}" if len(blocks) > 1 else "the change"
            return Proposal(path, f"the code {label} replaces {why}; nothing was changed")
        lines[start:start + len(find)] = replace
    new_text = "\n".join(lines)
    if new_text == text:
        return Proposal(path, "the change leaves the file as it is")
    diff = list(difflib.unified_diff(text.split("\n"), new_text.split("\n"), lineterm="", n=2))[2:]
    added = sum(1 for line in diff if line.startswith("+"))
    removed = sum(1 for line in diff if line.startswith("-"))
    if added + removed > Config.MAX_EDIT_CHANGED_LINES:
        return Proposal(path, f"it changes {added + removed} lines, more than the {Config.MAX_EDIT_CHANGED_LINES} "
                              "HyperFlux allows in one go; ask for a smaller change")
    new_bytes = bom + new_text.replace("\n", newline).encode("utf-8")
    return Proposal(path, "", data, new_bytes, "\n".join(diff), added, removed, len(blocks),
                    [reason for _find, _replace, reason in blocks])


def apply(engine, proposal):
    """Write an approved change, after a copy of the file is kept for /undo. Returns a note."""
    key = str(proposal.path.resolve())
    try:
        if proposal.path.read_bytes() != proposal.old_bytes:
            return f"Not changed: {proposal.path.name} changed on disk while you were deciding."
        paths.EDIT_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        backup = paths.EDIT_BACKUP_DIR / f"{datetime.now():%Y-%m-%d %H%M%S%f} {proposal.path.name}"
        backup.write_bytes(proposal.old_bytes)
        proposal.path.write_bytes(proposal.new_bytes)
    except OSError as error:
        return f"Not changed: {proposal.path.name} couldn't be written ({error.strerror or error})."
    engine.opened_files[key] = fingerprint(proposal.new_bytes)
    engine.edit_history.append((proposal.path, backup, fingerprint(proposal.new_bytes)))
    return f"Changed {proposal.path.name} (+{proposal.added} −{proposal.removed}). /undo puts it back."


def undo(engine):
    """Put back the file the last approved change was made to, if nothing else changed it since."""
    history = getattr(engine, "edit_history", [])
    if not history:
        return "There is no change to undo in this session."
    path, backup, written = history[-1]
    try:
        if fingerprint(path.read_bytes()) != written:
            return f"Not undone: {path.name} has changed since HyperFlux changed it. Its old copy is in {backup}."
        old = backup.read_bytes()
        path.write_bytes(old)
    except OSError as error:
        return f"Not undone: {error.strerror or error}. The old copy is in {backup}."
    history.pop()
    engine.opened_files[str(path.resolve())] = fingerprint(old)
    return f"Undone: {path.name} is back to how it was before the change."
