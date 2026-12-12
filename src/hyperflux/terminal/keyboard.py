"""Read a message from the terminal.

The message is typed in a framed box: a line above, the prompt, a line below and, under that, the
status line or suggestions ("/" commands and @files). Enter sends, Shift+Enter or Ctrl+Enter adds a line (so do line breaks in pasted text), Tab takes
the first suggestion, Up/Down bring back earlier messages and Esc clears. Typing within a row just
echoes; anything that changes the shape of the box redraws it from its top.
"""

import ctypes
import os
import sys
import time
from ctypes import wintypes

from hyperflux.terminal.ui import CONTINUATION, PROMPT, UI, console

POLL_MS = 100  # how often the window size is checked while waiting for a key
WAIT_TIMEOUT = 0x102
VK_RETURN, VK_BACK, VK_TAB, VK_ESCAPE, VK_UP, VK_DOWN = 0x0D, 0x08, 0x09, 0x1B, 0x26, 0x28
PICKED = "\x1b[38;2;103;232;249m"
OTHER = "\x1b[38;2;148;163;184m"
HISTORY = []  # sent messages, this session


def _read_simple_line(footer=""):
    if footer:
        console.print(f"[dim] {footer}[/dim]")
    try:
        return console.input(f"[user]{PROMPT}[/user]")
    finally:
        console.print()


def ask_yes_no(question):
    """Ask before changing a file: True only for y. n, Enter, Esc or Ctrl+C mean no, and so does
    anything that isn't a person at a Windows console: a change is never made without a yes."""
    if os.name != "nt" or not sys.stdin.isatty():
        return False
    import msvcrt
    while msvcrt.kbhit():  # keys pressed while the answer was written don't count
        msvcrt.getwch()
    console.file.write(f"\x1b[38;2;251;191;36m  {question}\x1b[0m  "
                       "\x1b[38;2;148;163;184my yes · n no\x1b[0m ")
    console.file.flush()
    while True:
        key = msvcrt.getwch()
        if key in ("\x00", "\xe0"):  # arrows and function keys come as two characters
            msvcrt.getwch()
            continue
        if key.lower() in ("y", "n", "\r", "\x1b", "\x03"):
            break
    yes = key.lower() == "y"
    console.file.write(("yes" if yes else "no") + "\n")
    console.file.flush()
    return yes


def ask_program_input():
    """Input lines for a program being run: typed one per line, an empty line to start it."""
    if not sys.stdin.isatty():
        return ""
    console.print("[dim]  Input for the program, one answer per line (an empty line runs it):[/dim]")
    lines = []
    while len(lines) < 50:
        try:
            line = console.input("[dim]  > [/dim]")
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            break
        lines.append(line)
    return "\n".join(lines)


def rows_for(text, width):
    """Screen rows a typed line takes (a full last row counts once: the cursor moves on below it)."""
    return max(1, len(text) // width + 1)


class Composer:
    """The input box's text and where the cursor is, in screen rows below the box's top line.

    suggest(text) -> [(label, completed_text)]: what Tab would complete to, first one picked.
    """

    def __init__(self, footer, suggest=None, history=None):
        self.lines = [""]
        self.footer = footer
        self.suggest = suggest
        self.history = history if history is not None else []
        self.history_index = len(self.history)
        self.suggestions = []
        self.cursor_row = 1  # the top line is row 0

    @property
    def width(self):
        return max(10, console.size.width)

    def full(self, index):
        return (PROMPT if index == 0 else CONTINUATION) + self.lines[index]

    def text(self):
        return "\n".join(self.lines)

    def tail(self):
        """What is on the cursor's own screen row."""
        full = self.full(len(self.lines) - 1)
        return full[(len(full) // self.width) * self.width:]

    def _measure(self):
        last = len(self.lines) - 1
        above = sum(rows_for(self.full(i), self.width) for i in range(last))
        return 1 + above + len(self.full(last)) // self.width

    def _below(self):
        """The suggestion lines to draw under the box, or None for the status line."""
        if not self.suggestions:
            return None
        lines = []
        for index, (label, _completed) in enumerate(self.suggestions[:6]):
            lines.append(("  ❯ " + label, PICKED) if index == 0 else ("    " + label, OTHER))
        if len(self.suggestions) > 6:
            lines.append((f"    …and {len(self.suggestions) - 6} more", OTHER))
        lines.append(("  Tab to complete", OTHER))
        return lines

    def _refresh_suggestions(self, redraw_below=True):
        before = bool(self.suggestions)
        self.suggestions = self.suggest(self.text()) if self.suggest else []
        if redraw_below and (before or self.suggestions):
            UI.draw_below(self.tail(), self._below())

    def open(self):
        UI.show_composer(self.footer)
        self.cursor_row = 1

    def redraw(self):
        self._refresh_suggestions(redraw_below=False)
        console.file.write((f"\x1b[{self.cursor_row}A" if self.cursor_row else "") + "\r\x1b[J")
        console.file.write("\x1b[38;2;75;85;99m" + UI.rule()[: self.width] + "\x1b[0m\r\n")
        for index in range(len(self.lines)):
            full = self.full(index)
            prefix = PROMPT if index == 0 else CONTINUATION
            console.file.write(PICKED + prefix + "\x1b[0m" + full[len(prefix):])
            if len(full) % self.width == 0 or index < len(self.lines) - 1:
                console.file.write("\r\n")
        UI.draw_below(self.tail(), self._below())
        self.cursor_row = self._measure()

    def set_text(self, text):
        self.lines = text.split("\n") or [""]
        self.redraw()

    def type(self, character):
        self.lines[-1] += character
        console.file.write(character)
        if len(self.full(len(self.lines) - 1)) % self.width == 0:
            # the row is full: move on to the next one and redraw the bottom of the box below it
            console.file.write("\r\n")
            self.cursor_row += 1
            self._refresh_suggestions(redraw_below=False)
            UI.draw_below("", self._below())
        else:
            console.file.flush()
            self._refresh_suggestions()

    def new_line(self):
        self.lines.append("")
        self.redraw()

    def backspace(self):
        if self.lines[-1]:
            before = len(self.full(len(self.lines) - 1))
            self.lines[-1] = self.lines[-1][:-1]
            if before % self.width > 1:
                console.file.write("\b \b")
                console.file.flush()
                self._refresh_suggestions()
            else:
                self.redraw()
        elif len(self.lines) > 1:
            self.lines.pop()
            self.redraw()

    def complete(self):
        """Tab: take the picked suggestion."""
        if self.suggestions:
            self.set_text(self.suggestions[0][1])

    def clear(self):
        """Esc: empty the box."""
        if self.text():
            self.history_index = len(self.history)
            self.set_text("")

    def older(self):
        if self.history and self.history_index > 0:
            self.history_index -= 1
            self.set_text(self.history[self.history_index])

    def newer(self):
        if self.history_index < len(self.history):
            self.history_index += 1
            self.set_text(self.history[self.history_index] if self.history_index < len(self.history) else "")

    def close(self):
        """Wipe the box; the caller prints the sent message in its place."""
        UI.close_composer(self.cursor_row)
        text = self.text()
        if text.strip() and (not self.history or self.history[-1] != text):
            self.history.append(text)
        return text


class ResizeWatch:
    """Says when the window has a new width that has stopped changing for SETTLE seconds, so a drag
    that goes through many sizes redraws once, at the end."""

    SETTLE = 0.3

    def __init__(self):
        self.width = None
        self.since = 0.0

    def settled(self, width, drawn_width, now):
        if drawn_width is None or width == drawn_width:
            self.width = None
            return False
        if width != self.width:
            self.width, self.since = width, now
            return False
        if now - self.since < self.SETTLE:
            return False
        self.width = None
        return True


def read_user_input(footer="", suggest=None, on_resize=None):
    """The typed message. on_resize() reprints the chat; it is called when the window's width changes
    (checked a few times a second while waiting for keys), and what was typed is put back after."""
    if os.name != "nt" or not sys.stdin.isatty():
        return _read_simple_line(footer)

    class KeyEventRecord(ctypes.Structure):
        _fields_ = [
            ("key_down", wintypes.BOOL),
            ("repeat_count", wintypes.WORD),
            ("virtual_key_code", wintypes.WORD),
            ("virtual_scan_code", wintypes.WORD),
            ("unicode_char", wintypes.WCHAR),
            ("control_key_state", wintypes.DWORD),
        ]

    class EventRecord(ctypes.Union):
        _fields_ = [("key_event", KeyEventRecord)]

    class InputRecord(ctypes.Structure):
        _anonymous_ = ("event",)
        _fields_ = [("event_type", wintypes.WORD), ("event", EventRecord)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_std_handle = kernel32.GetStdHandle
    get_std_handle.argtypes = [wintypes.DWORD]
    get_std_handle.restype = wintypes.HANDLE
    get_console_mode = kernel32.GetConsoleMode
    get_console_mode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    get_console_mode.restype = wintypes.BOOL
    read_console_input = kernel32.ReadConsoleInputW
    read_console_input.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(InputRecord),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    read_console_input.restype = wintypes.BOOL

    input_handle = get_std_handle(wintypes.DWORD(-10))
    if not input_handle or input_handle == wintypes.HANDLE(-1).value:
        return _read_simple_line(footer)
    console_mode = wintypes.DWORD()
    if not get_console_mode(input_handle, ctypes.byref(console_mode)):
        return _read_simple_line(footer)

    wait_for_input = kernel32.WaitForSingleObject
    wait_for_input.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    wait_for_input.restype = wintypes.DWORD
    peek_console_input = kernel32.PeekConsoleInputW
    peek_console_input.argtypes = read_console_input.argtypes
    peek_console_input.restype = wintypes.BOOL
    waiting = (InputRecord * 16)()

    def typing_waiting():
        """True when another key press is already queued: the text is being pasted."""
        count = wintypes.DWORD()
        if not peek_console_input(input_handle, waiting, len(waiting), ctypes.byref(count)):
            return False
        return any(waiting[i].event_type == 0x0001 and waiting[i].key_event.key_down for i in range(count.value))

    if on_resize is not None and UI.drawn_width not in (None, console.size.width):
        on_resize()  # the window changed size while the last answer was being written
    box = Composer(footer, suggest, HISTORY)
    box.open()
    resize = ResizeWatch()
    last_key = 0.0
    while True:
        if on_resize is not None:
            if resize.settled(console.size.width, UI.drawn_width, time.monotonic()):
                typed, history_index = box.text(), box.history_index
                on_resize()
                box.open()
                box.history_index = history_index
                if typed:
                    box.set_text(typed)
            if wait_for_input(input_handle, POLL_MS) == WAIT_TIMEOUT:
                continue
        record = InputRecord()
        events_read = wintypes.DWORD()
        if not read_console_input(
            input_handle, ctypes.byref(record), 1, ctypes.byref(events_read)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        if not events_read.value or record.event_type != 0x0001:
            continue

        key = record.key_event
        if not key.key_down:
            continue

        # Keys less than 15 ms apart come from a paste, not from fingers: that also catches a line
        # break at the very end of pasted text, when nothing is queued behind it any more.
        now = time.monotonic()
        burst, last_key = now - last_key < 0.015, now
        control_pressed = bool(key.control_key_state & 0x000C)
        shift_pressed = bool(key.control_key_state & 0x0010)
        code = key.virtual_key_code
        character = key.unicode_char
        if code == VK_RETURN or character in ("\r", "\n"):
            # Ctrl+Enter or Shift+Enter add a line. So does a line break inside pasted text: more
            # keys are already waiting behind it, which never happens when Enter is pressed.
            if control_pressed or shift_pressed or burst or typing_waiting():
                box.new_line()
                continue
            return box.close()
        if code == VK_BACK:
            box.backspace()
        elif code == VK_TAB:
            if burst or typing_waiting():
                for _ in range(4):  # a tab inside pasted code: keep the indent
                    box.type(" ")
            else:
                box.complete()
        elif code == VK_ESCAPE:
            box.clear()
        elif code == VK_UP:
            box.older()
        elif code == VK_DOWN:
            box.newer()
        else:
            if character and character >= " " and character != "\x7f":
                box.type(character)
