"""Terminal theme, shared console, and rendering helpers.

The layout follows modern coding CLIs (a welcome box, a framed input with a status line under it,
"●" answers and "⎿" result lines), but HyperFlux stays a chat and reading helper: it never runs
commands or changes files.
"""

import time

from rich import box
from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.markdown import Markdown
from rich.padding import Padding
from rich.panel import Panel
from rich.segment import Segment, Segments
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

from hyperflux.core.formatting import render_math_for_terminal

custom_theme = Theme({
    "brand": "bold #A78BFA",
    "dim": "#94A3B8",
    "user": "bold #67E8F9",
    "assistant": "#E5E7EB",
    "code": "#67E8F9",
    "success": "bold #34D399",
    "error": "bold #F87171",
    "frame": "#4B5563",
    "note": "#FBBF24",
})

console = Console(theme=custom_theme)
THINKING_PREVIEW_LINES = 8
PROMPT = "> "
CONTINUATION = "  "


class _Ticking:
    """A working status that counts up each time the live display redraws ("Working… 12s · esc to stop")."""

    def __init__(self, label):
        self.label = label

    def __rich_console__(self, console, options):
        elapsed = time.monotonic() - (UI.turn_started or time.monotonic())
        text = Text(self.label.rstrip(".…").split(" ")[0] + "…", style="brand")
        text.append(f" {elapsed:.0f}s · esc to stop", style="dim")
        yield text


# A small star that bobs: "*" is drawn near the top of the line and "∗" (the asterisk operator)
# is the same star in the middle, so switching between them moves it up and down.
# No ✳ or ✴ anywhere: Windows draws those as coloured emoji, not as text.
SPINNER_FRAMES = "***∗∗∗"
EMOJI_LOOKING = "✳✴❇✨"
SPINNER_FPS = 8


def spinner_frame(now=None):
    """The star for this moment: up for a moment, then centred, a little over once a second."""
    now = time.monotonic() if now is None else now
    return SPINNER_FRAMES[int(now * SPINNER_FPS) % len(SPINNER_FRAMES)]


class _Spinner:
    """The working bullet: drawn again on every live refresh, so it turns."""

    def __rich_console__(self, console, options):
        yield Text(spinner_frame(), style="brand")


def _writing_line():
    """"✶ Writing… 14s · esc to stop", under an answer that is still coming in."""
    elapsed = max(0.0, time.monotonic() - (UI.turn_started or time.monotonic()))
    line = Text(spinner_frame() + " ", style="brand")
    line.append("Writing…", style="brand")
    line.append(f" {elapsed:.0f}s · esc to stop", style="dim")
    return line


class LiveTail:
    """What the live display draws while an answer streams: the answer's latest lines that fit the
    window, and a "Writing…" line under them once the answer has started. A live area taller than
    the window gets cut off at the bottom ("…"), so a long answer looked stuck; the full answer is
    printed once it is done."""

    RESERVE = 2  # rows left free below the live area

    def __init__(self, renderable):
        self.renderable = renderable
        self._laid_out = None  # (width, lines): the answer only changes when a new view comes in

    def __rich_console__(self, console, options):
        writing = not getattr(self.renderable, "hyperflux_working", True)
        room = max(4, console.size.height - self.RESERVE - (2 if writing else 0))
        if writing and self._laid_out and self._laid_out[0] == options.max_width:
            lines = self._laid_out[1]
        else:
            # Without an answer yet the view holds the turning star, so it is drawn every time.
            lines = console.render_lines(self.renderable, options.update(height=None), pad=False)
            if writing:
                self._laid_out = (options.max_width, lines)
        if len(lines) > room:
            hidden = len(lines) - (room - 1)
            yield Text(f"  ↑ {hidden} more line{'s' if hidden != 1 else ''} above · all of it is shown when done",
                       style="dim", no_wrap=True, overflow="ellipsis")
            lines = lines[-(room - 1):]
        for line in lines:
            yield Segments(line)
            yield Segment.line()
        if writing:
            yield Text("")
            yield _writing_line()


class TailLive(Live):
    """A live display that shows only what fits the window while it runs (LiveTail), then prints
    the last thing it showed in full when it stops."""

    def __init__(self, renderable, **kwargs):
        self.latest = renderable
        super().__init__(LiveTail(renderable), transient=True, **kwargs)

    def update(self, renderable, *, refresh=False):
        """Keep the newest view; the steady refresh draws it. Drawing on every token as well
        made the bottom rows stutter and kept the CPU busy re-laying out the whole answer."""
        self.latest = renderable
        super().update(LiveTail(renderable), refresh=refresh and not self.auto_refresh)

    def refresh(self):
        # Ask the terminal to show each redraw in one go (synchronized output; terminals that
        # don't know it ignore it), so a half-drawn frame never flashes.
        self.console.file.write("\x1b[?2026h")
        try:
            super().refresh()
        finally:
            self.console.file.write("\x1b[?2026l")
            self.console.file.flush()

    def stop(self):
        was_running = self.is_started
        super().stop()
        if was_running and self.latest is not None:
            self.console.print(self.latest)


def _bulleted(bullet: Text, body: RenderableType) -> Table:
    """A bullet in its own narrow column, so wrapped lines stay indented under the text."""
    grid = Table.grid(padding=(0, 1))
    grid.add_column(width=1, no_wrap=True)
    grid.add_column(ratio=1)
    grid.add_row(bullet, body)
    return grid


class UI:
    turn_started = None  # set when a message is sent, for the live timer
    _footer = ""
    # Everything the chat printed, as Rich renderables ("" = a blank line), so it can be printed
    # again at a new width when the window changes size. Rich lays them out when printed.
    log: list = []
    drawn_width = None  # the console width the screen was last laid out for

    @staticmethod
    def show(*items):
        """Print these and remember them for a redraw."""
        for item in items:
            console.print(item)
        UI.log.append(items)

    @staticmethod
    def remember(*items):
        """Remember something already on screen (an answer drawn live) for a redraw."""
        UI.log.append(items)

    @staticmethod
    def clear_screen():
        """Clear the screen, then the scrollback: Windows Terminal moves the screen into the
        scrollback when it is cleared, so the other order leaves the old layout above."""
        console.file.write("\x1b[H\x1b[2J\x1b[3J\x1b[H")
        console.file.flush()

    @staticmethod
    def redraw(model_name, folder=None, mode=None, server_ok=True):
        """Clear the screen and its scrollback, then print the welcome box and the whole chat again
        at the current width."""
        UI.clear_screen()
        UI.header(model_name, folder, mode, server_ok)
        for items in UI.log:
            for item in items:
                console.print(item)

    @staticmethod
    def header(model_name, folder=None, mode=None, server_ok=True):
        """The welcome box."""
        UI.drawn_width = console.size.width
        lines = Text()
        lines.append("✻ ", style="brand")
        lines.append("Welcome to HyperFlux", style="bold white")
        lines.append(" · code terminal\n\n", style="dim")
        lines.append("  Ask about code · @file to read a file · /review /explain /fix /tests · ? for help\n\n",
                     style="dim")
        if folder is not None:
            lines.append("  folder  ", style="dim")
            lines.append(f"{folder}\n", style="white")
        lines.append("  model   ", style="dim")
        if server_ok:
            lines.append(str(model_name), style="bold #67E8F9")
            if mode:
                lines.append(f" · {mode}", style="#67E8F9")
        else:
            lines.append("not connected", style="note")
            lines.append(" · open the HyperFlux desktop app to start your model", style="dim")
        console.print()
        console.print(Panel(lines, box=box.ROUNDED, border_style="brand", padding=(0, 1), expand=False))
        console.print(Padding(Text("Reads the files you name and suggests commands. Never runs them or changes files.",
                                   style="dim"), (0, 0, 0, 1)))
        console.print()

    # ----- the input box --------------------------------------------------------------------
    @staticmethod
    def rule() -> str:
        return "─" * max(10, console.size.width)

    @staticmethod
    def show_composer(footer: str = ""):
        """Top line, the prompt, then the bottom line and status drawn below it; the cursor is left
        after the prompt. Relative cursor moves keep this right when the screen scrolls."""
        UI._footer = footer
        console.print(Text(UI.rule(), style="frame"))
        UI.draw_below(PROMPT)

    @staticmethod
    def draw_below(current_line_text: str, suggestions=None):
        """Redraw the bottom line and what is under it (the status line, or up to six suggestions
        with the first one picked), then put the cursor back at the end of the typed line."""
        width = console.size.width
        below = suggestions or [(" " + UI._footer, "\x1b[38;2;148;163;184m")]
        console.file.write("\r\x1b[J")
        if current_line_text.startswith(PROMPT):
            console.file.write("\x1b[38;2;103;232;249m" + PROMPT + "\x1b[0m" + current_line_text[len(PROMPT):])
        else:
            console.file.write(current_line_text)
        console.file.write("\n\x1b[38;2;75;85;99m" + UI.rule() + "\x1b[0m")
        for text, colour in below:
            console.file.write("\n" + colour + text[: max(0, width - 1)] + "\x1b[0m")
        column = len(current_line_text) % max(1, width)
        console.file.write(f"\x1b[{1 + len(below)}A\r" + (f"\x1b[{column}C" if column else ""))
        console.file.flush()

    @staticmethod
    def close_composer(physical_lines: int):
        """Wipe the input box (top line, typed lines, bottom line and status) once it is sent."""
        console.file.write(f"\x1b[{physical_lines}A\r\x1b[J" if physical_lines else "\r\x1b[J")
        console.file.flush()

    @staticmethod
    def hide_composer():
        """Clear the live prompt line."""
        console.file.write("\r\x1b[2K")
        console.file.flush()

    # ----- conversation -----------------------------------------------------------------------
    @staticmethod
    def render_user_message(text: str):
        message = Text(PROMPT, style="dim")
        message.append(text.replace("\n", "\n" + CONTINUATION), style="#CBD5E1")
        UI.show(message, "")

    @staticmethod
    def render_action(name: str, target: str, result: str = "read only"):
        """A line saying what HyperFlux looked at, like "● Read(app.py)" / "⎿ read only"."""
        line = Text()
        line.append(name, style="bold white")
        line.append(f"({target})" if target else "", style="white")
        UI.show(_bulleted(Text("●", style="success"), line),
                Padding(_bulleted(Text("⎿", style="dim"), Text(result, style="dim")), (0, 0, 0, 2)), "")

    @staticmethod
    def render_note(text: str):
        UI.show(Padding(_bulleted(Text("⎿", style="dim"), Text(text, style="note")), (0, 0, 0, 2)), "")

    @staticmethod
    def assistant_panel(text: str, status: str = "", thinking: str = ""):
        """The assistant turn while it streams and when it is done. `thinking` is shown dimmed
        while the model thinks; once the answer starts, callers pass a short "Thought for Ns"."""
        parts: list[RenderableType] = []
        working = status.startswith(("Thinking", "Generating", "Working"))
        if status:
            # The clock keeps counting while the model reads the prompt or thinks between tokens.
            parts.append(_Ticking(status) if working else
                         Text(status.replace("...", "…"), style="brand" if working else "dim"))
        if thinking:
            # Only the latest lines, so a long thought doesn't push the screen around.
            recent = "\n".join(render_math_for_terminal(thinking).splitlines()[-THINKING_PREVIEW_LINES:])
            parts.append(Padding(Text(recent, style="italic #94A3B8"), (0, 0, 0, 2)))
        if text:
            # The terminal can't draw LaTeX, so show maths as plain symbols (3/4 × 2).
            parts.append(Markdown(render_math_for_terminal(text), code_theme="monokai"))
        if not parts:
            parts.append(Text("Working…", style="brand"))
            working = True
        # A turning star while it works, "●" once the answer is there.
        bullet = _Spinner() if working and not text else Text("●", style="brand")
        panel = _bulleted(bullet, Group(*parts))
        panel.hyperflux_working = working and not text  # LiveTail adds "Writing…" only after this
        return panel

    @staticmethod
    def render_assistant_response(text: str):
        UI.show(UI.assistant_panel(text), "")

    @staticmethod
    def render_error(text):
        UI.show(_bulleted(Text("●", style="error"), Text(text, style="error")), "")
