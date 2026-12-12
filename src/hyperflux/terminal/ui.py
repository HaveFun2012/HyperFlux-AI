"""Terminal theme, shared console, and rendering helpers.

The layout follows modern coding CLIs (a welcome box, a framed input with a status line under it,
"●" answers and "⎿" result lines), but HyperFlux stays a chat and reading helper: it never runs
commands, and changes a file only when the user says yes to a change it shows (core/edits.py).
"""

import time
from pathlib import Path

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

from hyperflux.core.edits import show_edit_blocks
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
        text = Text(self.label.split(" ")[0].rstrip(".…") + "…", style="brand")
        text.append(f" {elapsed:.0f}s · esc to stop", style="dim")
        yield text


# A star that grows and shrinks. (It can't also move up and down: a terminal draws each
# character at a fixed height in its row.) No ✳ or ✴: Windows draws those as coloured emoji.
SPINNER_FRAMES = "·✢✶✻✽✻✶✢"
EMOJI_LOOKING = "✳✴❇✨"
SPINNER_FPS = 8


def spinner_frame(now=None):
    """The star for this moment: it grows and shrinks about once a second."""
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


RAIL = "│"


class _Step:
    """One step of a turn on a timeline: a dot, then the step; while more steps follow, a line
    runs down from the dot past the step's text to the next dot.

        ● Thought for 6s
        │
        ● Read  app.py
        │ ╭───────────────────╮
        │ │ IN   app.py       │
        │ │ OUT  87 lines     │
        │ ╰───────────────────╯
        │
        ● The answer…
    """

    def __init__(self, bullet, body, rail=True):
        self.bullet, self.body, self.rail = bullet, body, rail

    def __rich_console__(self, console, options):
        width = max(4, options.max_width - 2)
        bullet = console.render_lines(self.bullet, options.update(width=1, height=None), pad=False)[0]
        lines = console.render_lines(self.body, options.update(width=width, height=None), pad=False)
        rail = Segment(RAIL + " ", console.get_style("frame")) if self.rail else Segment("  ")
        for index, line in enumerate(lines or [[]]):
            yield Segments(([*bullet, Segment(" ")] if index == 0 else [rail]) + list(line))
            yield Segment.line()
        if self.rail:
            yield Segment(RAIL, console.get_style("frame"))
            yield Segment.line()


def _in_out(rows):
    """The small "IN / OUT" box under a step, like a coding CLI shows a tool call."""
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="dim", no_wrap=True)
    grid.add_column(ratio=1)
    for label, value in rows:
        grid.add_row(label, value)
    return Panel(grid, box=box.ROUNDED, border_style="frame", padding=(0, 1), expand=True)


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
        console.print(Padding(Text("Reads the files you name and suggests commands. Never runs them; changes a file only if you say yes.",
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
        """What you sent, in a rounded box above the steps that answer it."""
        UI.show(Panel(Text(text, style="#E2E8F0"), box=box.ROUNDED, border_style="frame",
                      padding=(0, 1), expand=True), "")

    @staticmethod
    def render_action(name: str, target: str, result: str = "read only", detail: str = ""):
        """A step saying what HyperFlux looked at: "● Read  app.py" with an IN / OUT box, like
        a coding CLI shows a tool call. Auto (no box) only says which model it picked, and why."""
        head = Text()
        head.append(name, style="bold white")
        if name == "Auto":
            head.append(f"  {target}", style="#67E8F9")
            head.append(f"  {result}", style="dim")
            UI.show(_Step(Text("●", style="success"), head))
            return
        if target:
            head.append(f"  {Path(target).name if name == 'Read' else target}", style="dim")
        UI.show(_Step(Text("●", style="success"),
                      Group(head, _in_out([("IN", Text(detail or target or name)), ("OUT", Text(result, style="dim"))]))))

    @staticmethod
    def render_edit(proposal):
        """A proposed change: "● Edit  app.py  +2 −1", then the diff in a box (red lines go,
        green lines come in). Nothing is written until the user says yes."""
        head = Text()
        creating = proposal.kind == "create"
        head.append("Create" if creating else "Edit", style="bold white")
        head.append(f"  {proposal.path.name}", style="dim")
        head.append(f"  +{proposal.added}", style="success")
        if not creating:
            head.append(f" −{proposal.removed}", style="error")
        body = Text()
        for index, line in enumerate(proposal.diff.split("\n")):
            style = ("#86EFAC" if line.startswith("+") else "#FCA5A5" if line.startswith("-")
                     else "dim" if line.startswith("@@") else "#CBD5E1")
            body.append(("\n" if index else "") + line, style=style)
        # What the change is for, in the model's words; a warning when it didn't say.
        purpose = Text()
        reasons = [reason for reason in proposal.reasons if reason]
        if reasons:
            for index, reason in enumerate(dict.fromkeys(reasons)):
                purpose.append(("\n" if index else "") + "For: ", style="dim")
                purpose.append(reason, style="#E2E8F0")
        if len(reasons) < len(proposal.reasons):
            purpose.append(("\n" if reasons else "") + "The answer didn't say what "
                           + ("one of these changes" if reasons else "this change") + " is for. Read the diff closely.",
                           style="note")
        warning = Text(f"Check the {'new file' if creating else 'change'} before you say yes: a small model can be wrong, even when it "
                       "sounds sure. /undo puts the file back.", style="note")
        UI.show(_Step(Text("●", style="note"),
                      Group(head, Text(str(proposal.path), style="dim"), purpose,
                            Panel(body, box=box.ROUNDED, border_style="frame", padding=(0, 1), expand=True),
                            warning),
                      rail=False))

    @staticmethod
    def render_run(path, result, summary):
        """"● Run  calc.py  finished in 0.2 s", the command, and what it printed."""
        failed = bool(result["problem"]) or result["timed_out"] or result["exit_code"] != 0
        head = Text()
        head.append("Run", style="bold white")
        head.append(f"  {Path(path).name}", style="dim")
        head.append(f"  {summary}", style="error" if failed else "success")
        output = Text(result["output"] or "(it printed nothing)", style="#CBD5E1" if result["output"] else "dim")
        UI.show(_Step(Text("●", style="error" if failed else "#60A5FA"),
                      Group(head, Text(f"{result['command']}   (in {result['folder']})", style="dim"),
                            Panel(output, box=box.ROUNDED, border_style="frame", padding=(0, 1), expand=True)),
                      rail=False))

    @staticmethod
    def render_note(text: str):
        UI.show(Padding(_bulleted(Text("⎿", style="dim"), Text(text, style="note")), (0, 0, 0, 2)), "")

    @staticmethod
    def assistant_panel(text: str, status: str = "", thinking: str = ""):
        """The assistant turn while it streams and when it is done. `thinking` is shown dimmed
        while the model thinks; once the answer starts, callers pass a short "Thought for Ns"."""
        working = status.startswith(("Thinking", "Generating", "Working")) or not (status or text)
        if working and not text:
            # The clock keeps counting while the model reads the prompt or thinks between tokens;
            # the star turns. Only the latest thought lines, so the screen doesn't jump around.
            parts: list[RenderableType] = [_Ticking(status or "Working...")]
            if thinking:
                recent = "\n".join(render_math_for_terminal(thinking).splitlines()[-THINKING_PREVIEW_LINES:])
                parts.append(Text(recent, style="italic #94A3B8"))
            panel = Group(_Step(_Spinner(), Group(*parts), rail=False))
            panel.hyperflux_working = True  # LiveTail adds "Writing…" only once the answer starts
            return panel
        steps = []
        if status:  # "Thought for 6s": a step of its own, folded away like in coding CLIs
            steps.append(_Step(Text("●", style="dim"), Text(status.replace("...", "…"), style="dim")))
        # The terminal can't draw LaTeX, so show maths as plain symbols (3/4 × 2).
        steps.append(_Step(Text("●", style="brand"),
                           Markdown(render_math_for_terminal(show_edit_blocks(text)), code_theme="monokai") if text else Text(""),
                           rail=False))
        panel = Group(*steps)
        panel.hyperflux_working = False
        return panel

    @staticmethod
    def render_assistant_response(text: str):
        UI.show(UI.assistant_panel(text), "")

    @staticmethod
    def render_error(text):
        UI.show(_Step(Text("●", style="error"), Text(text, style="error"), rail=False), "")
