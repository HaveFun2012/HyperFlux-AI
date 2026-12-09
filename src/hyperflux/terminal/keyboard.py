"""Read a message from the terminal (Enter sends, Ctrl+Enter adds a new line on Windows).

The message is typed inside a framed box: a line above, the prompt, a line below and a status line
under that. Typing within a row just echoes; anything that changes the shape of the box (a wrap, a
new line, deleting back over one) redraws the whole box from its top.
"""

import ctypes
import os
import sys
from ctypes import wintypes

from hyperflux.terminal.ui import CONTINUATION, PROMPT, UI, console


def _read_simple_line(footer=""):
    if footer:
        console.print(f"[dim] {footer}[/dim]")
    try:
        return console.input(f"[user]{PROMPT}[/user]")
    finally:
        console.print()


def rows_for(text, width):
    """Screen rows a typed line takes (a full last row counts once: the cursor moves on below it)."""
    return max(1, len(text) // width + 1)


class Composer:
    """The input box's text and where the cursor is, in screen rows below the box's top line."""

    def __init__(self, footer):
        self.lines = [""]
        self.footer = footer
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

    def open(self):
        UI.show_composer(self.footer)
        self.cursor_row = 1

    def redraw(self):
        console.file.write((f"\x1b[{self.cursor_row}A" if self.cursor_row else "") + "\r\x1b[J")
        console.file.write("\x1b[38;2;75;85;99m" + UI.rule()[: self.width] + "\x1b[0m\r\n")
        for index in range(len(self.lines)):
            full = self.full(index)
            prefix = PROMPT if index == 0 else CONTINUATION
            console.file.write("\x1b[38;2;103;232;249m" + prefix + "\x1b[0m" + full[len(prefix):])
            if len(full) % self.width == 0 or index < len(self.lines) - 1:
                console.file.write("\r\n")
        UI.draw_below(self.tail())
        self.cursor_row = self._measure()

    def type(self, character):
        self.lines[-1] += character
        console.file.write(character)
        if len(self.full(len(self.lines) - 1)) % self.width == 0:
            # the row is full: move on to the next one and redraw the bottom of the box below it
            console.file.write("\r\n")
            UI.draw_below("")
            self.cursor_row += 1
        else:
            console.file.flush()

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
            else:
                self.redraw()
        elif len(self.lines) > 1:
            self.lines.pop()
            self.redraw()

    def close(self):
        """Wipe the box; the caller prints the sent message in its place."""
        UI.close_composer(self.cursor_row)


def read_user_input(footer=""):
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

    box = Composer(footer)
    box.open()
    while True:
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

        control_pressed = bool(key.control_key_state & 0x000C)
        if key.virtual_key_code == 0x0D:
            if control_pressed:
                box.new_line()
            else:
                box.close()
                return box.text()
            continue

        if key.virtual_key_code == 0x08:
            box.backspace()
            continue

        character = key.unicode_char
        if character and character >= " " and character != "\x7f":
            box.type(character)
