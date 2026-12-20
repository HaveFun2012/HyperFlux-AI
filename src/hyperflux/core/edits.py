"""Small changes to the user's files, proposed by the model and made only with the user's OK.

A small local model can write wrong code, so nothing here changes a file on its own. The model
writes edit blocks (the exact lines to find, then what to put there); HyperFlux checks each one
and turns it into a diff, and the terminal asks the user before writing anything. The rules:

- Only a file the user read into this chat (with @file, /read, /review, /explain, /fix or /tests)
  can be changed, and only if it hasn't changed on disk since it was read.
- Every block must match exactly one place in that file; any block that doesn't means no change
  at all to that file. Big rewrites are refused.
- A small model often writes the whole new file as an ordinary code block instead. That is
  offered as a rewrite of the file only when it is clearly the whole file: a finished block in
  the file's own language, aimed at one file, that keeps every function and class the file had.
  In Python, a block made only of whole functions or classes (and imports) replaces the ones with
  the same names, and adds new ones. Code that matches the file as it is offers nothing, and the
  user is told so instead of seeing nothing at all.
- Never renames or deletes a file, and never runs anything. A new file is made only where the
  user named it and it didn't exist (HyperFlux Code in the desktop app), in a folder that already
  exists, never over an existing file.
- Keeps a copy of the file before each change, so /undo can put it back.
"""

import ast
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
    kind: str = "edit"  # "edit" an existing file, or "create" a new one (desktop only, with approval)
    whole: bool = False  # the answer wrote the whole file in a code block, not edit blocks
    retry: bool = False  # the answer showed code that can't be applied: offer to ask for a change


def fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_key(path):
    """How a file is known in opened_files: its real folder and its name."""
    path = Path(path)
    return str(path.parent.resolve() / path.name)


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
    key = file_key(path)
    files.pop(key, None)  # the newest read goes last
    files[key] = fingerprint(data)


# The fingerprint of a file that was named but didn't exist yet: it may be created.
ABSENT = "absent"


def remember_missing(engine, path):
    """Note a file the user named that doesn't exist yet, in a folder that does, so HyperFlux may
    offer to create it. Returns why it can't be, or ""."""
    files = getattr(engine, "opened_files", None)
    path = Path(path)
    if files is None:
        return "files can't be created here"
    if path.exists():
        return "it already exists"
    if not path.parent.is_dir():
        return "its folder doesn't exist, and HyperFlux doesn't make folders"
    if _protected(path):
        return "it would be in a Windows, program or HyperFlux folder"
    key = file_key(path)
    files.pop(key, None)
    files[key] = ABSENT
    return ""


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
        if not line or line.startswith("```") or _JUST_A_NAME.match(line.strip("`*_ :")):
            continue
        if re.match(r"^(?:>{5,9}|<{5,9}|={5,9})", line):
            return ""  # straight after another block: nothing said about this one
        line = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line)  # list markers
        return line.replace("**", "").strip().rstrip(":").strip()
    return ""


# A line that only names the file ("C:\\Projects\\2.py", "File: calc.py"): not a reason.
_JUST_A_NAME = re.compile(r"^(?:file:?\s*)?(?:[A-Za-z]:)?[^\s]*[\\/]?[^\s\\/]+\.\w{1,10}$", re.IGNORECASE)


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
    # realpath gives full names, so a short 8.3 name (C:\PROGRA~1) can't slip past the check.
    target = os.path.normcase(os.path.realpath(str(path)))
    return any(root and (target + os.sep).startswith(os.path.normcase(os.path.realpath(root.rstrip("\\/"))) + os.sep)
               for root in roots)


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
    """(path, current bytes or None for a file still to be created, problem) for a file that was
    read (or named) into the chat."""
    path = Path(key)
    expected = engine.opened_files.get(key)
    if _protected(path):
        return path, b"", "it is a Windows, program or HyperFlux file, which HyperFlux never changes"
    if expected == ABSENT:
        if path.exists():
            return path, b"", "a file with that name appeared after it was named; ask again"
        if not path.parent.is_dir():
            return path, b"", "its folder no longer exists"
        return path, None, ""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return path, b"", "it no longer exists"
    except OSError as error:
        return path, b"", f"it can't be opened ({error.strerror or error})"
    if fingerprint(data) != expected:
        return path, data, "it changed on disk after it was read; read it again and ask once more"
    if _decode(data) is None:
        return path, data, "it isn't plain UTF-8 text, so HyperFlux won't rewrite it"
    return path, data, ""


def _blank(lines):
    return lines is None or not any(line.strip() for line in lines)


# Finished code blocks: ```lang ... ```. The language names each file type may use.
_CODE_BLOCK = re.compile(r"^[ \t]*```[ \t]*([\w+#.-]*)[^\n]*\n(.*?)^[ \t]*```[ \t]*$", re.MULTILINE | re.DOTALL)
_LANGUAGES = {
    ".py": {"python", "py", "python3"}, ".js": {"javascript", "js", "node", "nodejs"},
    ".ts": {"typescript", "ts"}, ".html": {"html"}, ".htm": {"html"}, ".css": {"css"},
    ".json": {"json"}, ".java": {"java"}, ".c": {"c"}, ".cpp": {"cpp", "c++"}, ".cs": {"csharp", "cs", "c#"},
    ".go": {"go"}, ".rs": {"rust", "rs"}, ".rb": {"ruby", "rb"}, ".php": {"php"},
}
# Top-level functions and classes, so a block that drops some isn't taken for the whole file.
_DEFINITIONS = {
    ".py": re.compile(r"^(?:async\s+)?(?:def|class)\s+(\w+)", re.MULTILINE),
    ".js": re.compile(r"^(?:export\s+)?(?:async\s+)?(?:function\s*\*?\s*(\w+)|class\s+(\w+)|(?:const|let|var)\s+(\w+)\s*=)", re.MULTILINE),
}
# Programs that read typed input (so a test run needs to be given some).
_READS_INPUT = {
    ".py": re.compile(r"\binput\s*\(|sys\.stdin|fileinput"),
    ".js": re.compile(r"process\.stdin|readline|\bprompt\s*\("),
}


def _names(suffix, text):
    pattern = _DEFINITIONS.get(suffix)
    if not pattern:
        return set()
    return {next(group for group in match.groups() if group) for match in pattern.finditer(text)}


def _anchors(suffix, lines):
    """Lines a whole new version of the file must still have: Python's top-level imports and
    its `if __name__ == "__main__":` line."""
    if suffix != ".py":
        return set()
    return {line.strip() for line in lines
            if re.match(r"^(?:import\s|from\s+\S+\s+import\s|if\s+__name__\s*==)", line)}


def reads_input(path, text):
    """Whether a program seems to wait for typed input."""
    pattern = _READS_INPUT.get(Path(path).suffix.lower())
    return bool(pattern and pattern.search(text))


def test_input(answer):
    """The lines the model gave to type when testing (a ```input block), or None."""
    for match in _CODE_BLOCK.finditer(str(answer).replace("\r\n", "\n")):
        if match.group(1).lower() in ("input", "stdin"):
            return match.group(2)
    return None


def _whole_file_blocks(answer, files, texts):
    """({file key: (lines, reason, how)}, {file key: note}) for code blocks aimed at one of the
    chat's files. how is "whole" (a whole new version) or "merged" (Python functions put in place
    by name). The notes say why a block aimed at a file gives no change. Only used when the
    answer has no edit blocks."""
    text = str(answer).replace("\r\n", "\n")
    chosen, notes = {}, {}
    for match in _CODE_BLOCK.finditer(text):
        language = match.group(1).lower()
        lines = _trim_blank_edges(match.group(2))
        if not language or not lines:
            continue
        homes = [key for key in files if language in _LANGUAGES.get(Path(key).suffix.lower(), ())]
        if len(homes) > 1:  # several files of this kind: only one the answer names just before
            before = text[max(0, match.start() - 300):match.start()] + "\n".join(lines[:2])
            homes = [key for key in homes if Path(key).name.casefold() in before.casefold()]
        if len(homes) != 1:
            continue
        key = homes[0]
        old = texts.get(key)
        reason = _reason_before(text[:match.start()])
        how = "whole"
        if old is not None and not _blank(old):
            suffix = Path(key).suffix.lower()
            new_text = "\n".join(lines)
            kept = sum(1 for line in old if line.strip())
            # A Python block of only functions / classes / imports is put in place by name, which
            # never drops the rest of the file. Anything else must be the whole file: it keeps
            # every function, class and (Python) import and main guard, and isn't a short piece.
            merged = _merge_python(old, lines) if suffix == ".py" else None
            if merged is not None:
                lines, how = merged, "merged"
            elif not _names(suffix, "\n".join(old)) <= _names(suffix, new_text) or len(lines) * 2 < kept \
                    or not _anchors(suffix, old) <= {line.strip() for line in lines}:
                if len(lines) >= 3 and key not in chosen:
                    notes[key] = notes.get(key) or "piece"
                continue
            if [line.rstrip() for line in lines] == [line.rstrip() for line in _trim_blank_edges("\n".join(old))]:
                if key not in chosen:
                    notes[key] = "same"
                continue
        chosen[key] = (lines, reason, how)  # the last version wins
        notes.pop(key, None)
    return chosen, notes


def _merge_python(old_lines, block_lines):
    """The file with the block's whole top-level functions and classes put in place of the ones
    with the same names (new ones go before `if __name__ == ...`, or at the end), and its imports
    added if missing. None when the block is anything else, or either part isn't valid Python."""
    try:
        old_tree = ast.parse("\n".join(old_lines))
        new_tree = ast.parse("\n".join(block_lines))
    except (SyntaxError, ValueError):
        return None
    body = new_tree.body
    allowed = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom)
    if not body or not all(isinstance(node, allowed) for node in body) or \
            not any(isinstance(node, allowed[:3]) for node in body):
        return None

    def span(node):  # 0-based [start, end) lines, decorators included
        start = min([node.lineno] + [item.lineno for item in getattr(node, "decorator_list", [])]) - 1
        return start, node.end_lineno

    existing = {node.name: span(node) for node in old_tree.body if isinstance(node, allowed[:3])}
    result = list(old_lines)
    replacements, additions, imports = [], [], []
    for node in body:
        start, end = span(node)
        piece = block_lines[start:end]
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if not any(line.strip() == piece[0].strip() for line in old_lines):
                imports.extend(piece)
        elif node.name in existing:
            replacements.append((existing[node.name], piece))
        else:
            additions.append(piece)
    # From the bottom up, so earlier line numbers stay right.
    for (start, end), piece in sorted(replacements, key=lambda item: item[0][0], reverse=True):
        result[start:end] = piece
    if additions:
        main = next((node for node in reversed(old_tree.body) if isinstance(node, ast.If)
                     and "__name__" in ast.unparse(node.test)), None)
        offset = sum(len(piece) - (end - start) for (start, end), piece in replacements
                     if main is not None and start < main.lineno - 1)
        at = (main.lineno - 1 + offset) if main is not None else len(result)
        added = [line for piece in additions for line in piece + ["", ""]][:-2]
        end = at
        while at > 0 and not result[at - 1].strip():
            at -= 1
        while end < len(result) and not result[end].strip():
            end += 1
        result[at:end] = ([""] * 2 if at else []) + added + ([""] * 2 if end < len(result) else [])
    if imports:
        last = max((node.end_lineno for node in old_tree.body if isinstance(node, (ast.Import, ast.ImportFrom))), default=0)
        result[last:last] = imports + ([] if last else [""])
    return _trim_blank_edges("\n".join(result))


def find_proposals(engine, answer):
    """The changes an answer proposes, one Proposal per file, checked but not made."""
    blocks = parse_edit_blocks(answer)
    files = list(getattr(engine, "opened_files", {}) or {})
    if not blocks:
        return _whole_file_proposals(engine, answer, files)
    if not files:
        return [Proposal(Path("(no file)"), "no file has been read into this chat, so there is nothing to change")]

    checked = {key: _check_file(engine, key) for key in files}
    # Lines of each file that can be changed; None for one still to be created.
    texts = {key: (None if data is None else _decode(data)[0].split("\n"))
             for key, (_, data, problem) in checked.items() if not problem}
    # Each block goes to the file where its lines are found; the newest file wins a tie. A block
    # with nothing to find writes a new or empty file.
    by_file, unmatched = {}, 0
    for find, replace, reason in blocks:
        if find:
            homes = [key for key in reversed(files)
                     if key in texts and texts[key] is not None and _find_once(texts[key], find)[1]]
        else:
            homes = [key for key in reversed(files) if key in texts and _blank(texts[key])]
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


def _whole_file_proposals(engine, answer, files):
    if not files:
        return []
    checked = {key: _check_file(engine, key) for key in files}
    texts = {key: (None if data is None else _decode(data)[0].split("\n"))
             for key, (_, data, problem) in checked.items() if not problem}
    proposals = []
    chosen, notes = _whole_file_blocks(answer, [key for key in files if key in texts], texts)
    for key, why in notes.items():
        name = Path(key).name
        if why == "same":
            proposals.append(Proposal(Path(key), f"the code in the answer is the same as what is already in {name}, "
                                                 "so there is nothing to change"))
        else:
            proposals.append(Proposal(Path(key), f"the answer shows only part of {name}, not as a change HyperFlux "
                                                 "can apply (an edit block or the whole file)", retry=True))
    for key, (lines, reason, how) in chosen.items():
        path, data, _problem = checked[key]
        if data is None:
            proposal = _build(path, None, [([], lines, reason)])
        else:
            old_text, bom, newline = _decode(data)
            new_text = "\n".join(lines) + "\n"
            if new_text.rstrip("\n") == old_text.rstrip("\n"):
                continue  # the answer only showed the file as it is
            proposal = _rewrite(path, data, old_text, bom, newline, new_text, reason)
        proposal.whole = how == "whole"
        proposals.append(proposal)
    return proposals


def _rewrite(path, data, text, bom, newline, new_text, reason):
    """A whole new version of an existing file, as a diff."""
    diff = list(difflib.unified_diff(text.split("\n"), new_text.split("\n"), lineterm="", n=2))[2:]
    added = sum(1 for line in diff if line.startswith("+"))
    removed = sum(1 for line in diff if line.startswith("-"))
    if added + removed > Config.MAX_NEW_FILE_LINES:
        return Proposal(path, f"the new version changes {added + removed} lines, more than the "
                              f"{Config.MAX_NEW_FILE_LINES} HyperFlux allows in one go; ask for a smaller change")
    new_bytes = bom + new_text.replace("\n", newline).encode("utf-8")
    return Proposal(path, "", data, new_bytes, "\n".join(diff), added, removed, 1, [reason])


def _build(path, data, blocks):
    reasons = [reason for _find, _replace, reason in blocks]
    if data is None:  # a new file: its whole content, from blocks with nothing to find
        lines = [line for _find, replace, _reason in blocks for line in replace]
        if not lines:
            return Proposal(path, "the new file would be empty")
        if len(lines) > Config.MAX_NEW_FILE_LINES:
            return Proposal(path, f"the new file would have {len(lines)} lines, more than the "
                                  f"{Config.MAX_NEW_FILE_LINES} HyperFlux writes in one go; ask for a smaller start")
        new_text = "\n".join(lines) + "\n"
        diff = "\n".join("+" + line for line in lines)
        return Proposal(path, "", None, new_text.encode("utf-8"), diff, len(lines), 0, len(blocks), reasons, "create")
    text, bom, newline = _decode(data)
    lines = text.split("\n")
    if _blank(lines):  # an empty file: blocks with nothing to find fill it
        lines = [line for _find, replace, _reason in blocks for line in replace] + [""]
    else:
        for number, (find, replace, _reason) in enumerate(blocks, 1):
            start, count = _find_once(lines, find)
            if start is None:
                why = ("is empty, which only works for a new or empty file" if not find
                       else "isn't in the file" if count == 0
                       else f"is in the file {count} times, so it's unclear which to change")
                label = f"change {number}" if len(blocks) > 1 else "the change"
                return Proposal(path, f"the code {label} replaces {why}; nothing was changed")
            lines[start:start + len(find)] = replace
    new_text = "\n".join(lines)
    if new_text == text:
        return Proposal(path, "the change leaves the file as it is")
    diff = list(difflib.unified_diff(text.split("\n"), new_text.split("\n"), lineterm="", n=2))[2:]
    added = sum(1 for line in diff if line.startswith("+"))
    removed = sum(1 for line in diff if line.startswith("-"))
    limit = Config.MAX_NEW_FILE_LINES if _blank(text.split("\n")) else Config.MAX_EDIT_CHANGED_LINES
    if added + removed > limit:
        return Proposal(path, f"it changes {added + removed} lines, more than the {limit} "
                              "HyperFlux allows in one go; ask for a smaller change")
    new_bytes = bom + new_text.replace("\n", newline).encode("utf-8")
    return Proposal(path, "", data, new_bytes, "\n".join(diff), added, removed, len(blocks), reasons)


def apply(engine, proposal, undo_hint="/undo puts it back."):
    """Write an approved change (a copy of the file is kept first), or create an approved new
    file (only if it still doesn't exist). Returns (done, note); the history entry is the last
    item of engine.edit_history when done."""
    key = file_key(proposal.path)
    name = proposal.path.name
    if proposal.kind == "create":
        try:
            if not proposal.path.parent.is_dir():
                return False, f"Not created: the folder for {name} no longer exists."
            with proposal.path.open("xb") as target:  # never over a file that appeared meanwhile
                target.write(proposal.new_bytes)
        except FileExistsError:
            return False, f"Not created: a file named {name} appeared while you were deciding."
        except OSError as error:
            return False, f"Not created: {name} couldn't be written ({error.strerror or error})."
        engine.opened_files[key] = fingerprint(proposal.new_bytes)
        engine.edit_history.append((proposal.path, None, fingerprint(proposal.new_bytes)))
        return True, f"Created {name} ({proposal.added} lines). {undo_hint}"
    try:
        if proposal.path.read_bytes() != proposal.old_bytes:
            return False, f"Not changed: {name} changed on disk while you were deciding."
        paths.EDIT_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        backup = paths.EDIT_BACKUP_DIR / f"{datetime.now():%Y-%m-%d %H%M%S%f} {name}"
        backup.write_bytes(proposal.old_bytes)
        proposal.path.write_bytes(proposal.new_bytes)
    except OSError as error:
        return False, f"Not changed: {name} couldn't be written ({error.strerror or error})."
    engine.opened_files[key] = fingerprint(proposal.new_bytes)
    engine.edit_history.append((proposal.path, backup, fingerprint(proposal.new_bytes)))
    return True, f"Changed {name} (+{proposal.added} −{proposal.removed}). {undo_hint}"


def undo(engine, entry=None):
    """Put back the file a change was made to (the last one, or `entry`), if nothing else changed
    it since. A file HyperFlux created is removed again, only if it is exactly as it was written."""
    history = getattr(engine, "edit_history", [])
    if entry is None:
        if not history:
            return "There is no change to undo in this session."
        entry = history[-1]
    path, backup, written = entry
    try:
        if fingerprint(path.read_bytes()) != written:
            where = f" Its old copy is in {backup}." if backup else ""
            return f"Not undone: {path.name} has changed since HyperFlux {'changed' if backup else 'created'} it.{where}"
        if backup is None:
            path.unlink()
            restored = ABSENT
        else:
            old = backup.read_bytes()
            path.write_bytes(old)
            restored = fingerprint(old)
    except FileNotFoundError:
        return f"Not undone: {path.name} is gone."
    except OSError as error:
        return f"Not undone: {error.strerror or error}." + (f" The old copy is in {backup}." if backup else "")
    if entry in history:
        history.remove(entry)
    engine.opened_files[file_key(path)] = restored
    return (f"Undone: {path.name} is back to how it was before the change." if backup
            else f"Undone: {path.name}, which HyperFlux created, was removed.")
