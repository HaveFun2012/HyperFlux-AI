"""The terminal's look: action lines, the status line, and the input box's geometry."""

import io
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from rich.console import Console

from hyperflux.terminal import keyboard, ui
from hyperflux.terminal.app import describe_action, footer_text, suggestions
from hyperflux.terminal.catalog import COMMANDS, help_text


class ActionTests(unittest.TestCase):
    def test_commands_that_look_at_something_get_an_action_line(self):
        self.assertEqual(describe_action('/read "C:\\My Files\\a.py" find the bug'), ("Read", "C:\\My Files\\a.py"))
        self.assertEqual(describe_action("/read notes.txt"), ("Read", "notes.txt"))
        self.assertEqual(describe_action("/files"), ("List", "this folder"))
        self.assertEqual(describe_action("/files Downloads"), ("List", "Downloads"))
        self.assertEqual(describe_action("/search gtx 1050 drivers"), ("Web search", "gtx 1050 drivers"))
        self.assertIsNone(describe_action("how do I delete tmp files?"))
        self.assertIsNone(describe_action("/read"))

    def test_status_line_shows_mode_thinking_and_folder(self):
        engine = SimpleNamespace(model_id="apex", thinking_enabled=True, read_folder=Path("C:/Work"))
        engine.last_context_tokens, engine.max_context_length, engine.last_generation_tps = None, 8096, None
        self.assertEqual(footer_text(engine), f"? for help · Apex 1 · think on · {Path('C:/Work')}")
        engine.last_context_tokens, engine.last_generation_tps = 2024, 6.34
        self.assertIn("memory 25% · 6.3 tok/s", footer_text(engine))
        engine.read_folder = Path("C:/" + "very-long-folder-name/" * 6)
        short = footer_text(engine, width=80)
        self.assertLessEqual(len(short), 80)
        self.assertIn("…", short)
        engine.model_id = "horizon"
        self.assertIn("always thinks", footer_text(engine))
        engine.model_id = "flash"
        self.assertIn("no thinking", footer_text(engine))


class SuggestionTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        root = Path(self.folder.name)
        (root / "notes.txt").write_text("x", encoding="utf-8")
        (root / "My Docs").mkdir()
        (root / "My Docs" / "plan.md").write_text("x", encoding="utf-8")
        (root / "src").mkdir()
        self.engine = SimpleNamespace(read_folder=root)

    def test_slash_shows_matching_commands_and_tab_adds_a_space(self):
        found = suggestions(self.engine, "/fi")
        self.assertEqual([completed for _label, completed in found], ["/fix ", "/files "])
        self.assertEqual([completed for _label, completed in suggestions(self.engine, "/fil")], ["/files "])
        self.assertEqual(len(suggestions(self.engine, "/")), len(COMMANDS))
        self.assertEqual(suggestions(self.engine, "/clear")[0][1], "/clear")  # no arguments: no space
        self.assertEqual(suggestions(self.engine, "hello /fi"), [])

    def test_at_completes_file_names_folders_first(self):
        found = suggestions(self.engine, "explain @")
        self.assertEqual([label for label, _ in found], ["My Docs\\", "src\\", "notes.txt"])
        self.assertEqual(suggestions(self.engine, "explain @no")[0][1], "explain @notes.txt")
        self.assertEqual(suggestions(self.engine, "read @My")[0][1], 'read @"My Docs\\')  # spaces get a quote
        self.assertEqual(suggestions(self.engine, 'read @"My Docs/p')[0][1], 'read @"My Docs/plan.md')
        # Windows paths keep their backslashes (Tab used to turn C:\\ into C:/).
        self.assertEqual(suggestions(self.engine, 'read @"My Docs\\p')[0][1], 'read @"My Docs\\plan.md')
        self.assertEqual(suggestions(self.engine, "mail me@exa"), [])  # not a mention

    def test_paths_complete_after_read_files_and_folder(self):
        self.assertEqual(suggestions(self.engine, "/read no")[0][1], "/read notes.txt")
        self.assertEqual(suggestions(self.engine, "/folder s")[0][1], "/folder src\\")
        self.assertEqual(suggestions(self.engine, "/read nothing-here"), [])

    def test_help_is_grouped_and_lists_every_command(self):
        text = help_text()
        for group in ("Files", "Chat", "Model", "Session", "Keys"):
            self.assertIn(f"[bold]{group}[/bold]", text)
        for command, *_rest in COMMANDS:
            self.assertIn(command, text)
        self.assertIn("never runs commands", text)


class ComposerTests(unittest.TestCase):
    """The box is redrawn from its top, so where the cursor is must always be known exactly."""

    def setUp(self):
        self.screen = io.StringIO()
        fake = Console(file=self.screen, width=20, color_system=None, force_terminal=True)
        for module in (ui, keyboard):
            patcher = patch.object(module, "console", fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.box = keyboard.Composer("? /help")
        self.box.open()

    def type(self, text):
        for character in text:
            self.box.type(character)

    def test_typing_within_a_row_only_echoes(self):
        self.type("hello")
        self.assertEqual(self.box.cursor_row, 1)
        self.assertTrue(self.screen.getvalue().endswith("hello"))

    def test_a_full_row_moves_the_cursor_down(self):
        self.type("x" * 18)  # "> " + 18 = exactly one 20-column row
        self.assertEqual(self.box.cursor_row, 2)
        self.type("y")
        self.assertEqual(self.box.cursor_row, 2)
        self.box.backspace()  # back to a full row: redrawn, the cursor stays below it
        self.assertEqual(self.box.cursor_row, 2)
        self.box.backspace()
        self.assertEqual(self.box.cursor_row, 1)

    def test_new_lines_and_joining_them_back(self):
        self.type("first")
        self.box.new_line()
        self.type("second")
        self.assertEqual(self.box.cursor_row, 2)
        self.assertEqual(self.box.text(), "first\nsecond")
        for _ in range(len("second")):
            self.box.backspace()
        self.box.backspace()  # at the start of the second line: it goes away
        self.assertEqual(self.box.text(), "first")
        self.assertEqual(self.box.cursor_row, 1)

    def test_closing_moves_up_to_the_top_line(self):
        self.type("abc")
        self.box.new_line()
        self.box.close()
        self.assertTrue(self.screen.getvalue().endswith("\x1b[2A\r\x1b[J"))

    def test_tab_takes_the_first_suggestion(self):
        self.box.suggest = lambda text: [("files", "/files ")] if text == "/fi" else []
        self.type("/fi")
        self.assertEqual(len(self.box.suggestions), 1)
        self.box.complete()
        self.assertEqual(self.box.text(), "/files ")
        self.assertEqual(self.box.suggestions, [])

    def test_up_and_down_walk_the_history_and_esc_clears(self):
        self.box.history = ["first", "second\nline"]
        self.box.history_index = 2
        self.box.older()
        self.assertEqual(self.box.text(), "second\nline")
        self.assertEqual(self.box.cursor_row, 2)
        self.box.older()
        self.assertEqual(self.box.text(), "first")
        self.box.older()  # nothing older
        self.assertEqual(self.box.text(), "first")
        self.box.newer()
        self.box.newer()
        self.assertEqual(self.box.text(), "")
        self.type("draft")
        self.box.clear()
        self.assertEqual(self.box.text(), "")

    def test_sending_remembers_the_message_once(self):
        self.box.history = []
        self.type("hello")
        self.assertEqual(self.box.close(), "hello")
        self.assertEqual(self.box.history, ["hello"])

    def test_rows(self):
        self.assertEqual(keyboard.rows_for("> hi", 20), 1)
        self.assertEqual(keyboard.rows_for("x" * 20, 20), 2)
        self.assertEqual(keyboard.rows_for("x" * 21, 20), 2)




class ResizeRedrawTests(unittest.TestCase):
    def setUp(self):
        self.saved = ui.UI.log, ui.UI.drawn_width
        ui.UI.log = []

    def tearDown(self):
        ui.UI.log, ui.UI.drawn_width = self.saved

    def test_redraw_reprints_the_chat_at_the_new_width(self):
        narrow = Console(file=io.StringIO(), width=40, force_terminal=True, color_system=None, theme=ui.custom_theme)
        with patch.object(ui, "console", narrow):
            ui.UI.header("Gemma", None, "Cipher 1")
            ui.UI.render_user_message("explain this")
            ui.UI.render_assistant_response("word " * 30)
            self.assertEqual(ui.UI.drawn_width, 40)
        wide = Console(file=io.StringIO(), width=120, force_terminal=True, color_system=None, theme=ui.custom_theme)
        with patch.object(ui, "console", wide):
            ui.UI.redraw("Gemma", None, "Cipher 1")
        output = wide.file.getvalue()
        # screen first, then scrollback, or Windows Terminal keeps the old layout
        self.assertTrue(output.startswith("\x1b[H\x1b[2J\x1b[3J"))
        self.assertEqual(ui.UI.drawn_width, 120)
        self.assertIn("explain this", output)
        # laid out again: the 150-character answer now fits on two lines, not five
        answer_lines = [line for line in output.splitlines() if "word" in line]
        self.assertEqual(len(answer_lines), 2)

    def test_a_drag_redraws_once_after_the_size_settles(self):
        watch = keyboard.ResizeWatch()
        self.assertFalse(watch.settled(80, 80, 0.0))
        self.assertFalse(watch.settled(100, 80, 0.0))
        self.assertFalse(watch.settled(120, 80, 0.1))   # still moving
        self.assertFalse(watch.settled(120, 80, 0.3))
        self.assertTrue(watch.settled(120, 80, 0.45))
        self.assertFalse(watch.settled(120, 120, 0.6))  # drawn at the new width: nothing to do


class PathWithSpacesTests(unittest.TestCase):
    def test_unquoted_path_with_spaces_is_found(self):
        import tempfile
        from hyperflux.core.commands import split_path_argument
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "My Project" / "app 1.py"
            target.parent.mkdir()
            target.write_text("print(1)\n", encoding="utf-8")
            engine = SimpleNamespace(read_folder=Path(folder))
            self.assertEqual(split_path_argument(engine, f"{target} why does it fail"),
                             (str(target), "why does it fail"))
            self.assertEqual(split_path_argument(engine, "My Project/app 1.py"), ("My Project/app 1.py", ""))
            self.assertEqual(split_path_argument(engine, '"My Project/app 1.py" check it'),
                             ("My Project/app 1.py", "check it"))
            self.assertEqual(split_path_argument(engine, "missing.py note"), ("missing.py", "note"))
            self.assertIsNone(split_path_argument(engine, "   "))


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.saved = ui.UI.log
        ui.UI.log = []
        self.screen = Console(file=io.StringIO(), width=70, force_terminal=True, color_system=None,
                              theme=ui.custom_theme)

    def tearDown(self):
        ui.UI.log = self.saved

    def test_a_turn_is_steps_on_a_line_with_an_in_out_box_for_a_read(self):
        with patch.object(ui, "console", self.screen):
            ui.UI.render_user_message("/explain app.py")
            ui.UI.render_action("Read", "C:\\Work\\app.py", "87 lines")
            self.screen.print(ui.UI.assistant_panel("It adds two numbers.", "Thought for 6s"))
        lines = self.screen.file.getvalue().splitlines()
        self.assertIn("/explain app.py", lines[1])                        # the message, in its box
        read = next(i for i, line in enumerate(lines) if line.startswith("● Read  app.py"))
        self.assertIn("IN   C:\\Work\\app.py", lines[read + 2])
        self.assertIn("OUT  87 lines", lines[read + 3])
        self.assertTrue(all(line.startswith("│") for line in lines[read + 1:read + 6]))  # the line runs on
        self.assertIn("● Thought for 6s", lines)
        answer = next(line for line in lines if "It adds two numbers." in line)
        self.assertTrue(answer.startswith("● "))
        self.assertFalse(lines[-1].startswith("│"))                     # nothing after the answer

    def test_thinking_shows_a_turning_star_and_the_latest_thoughts(self):
        self.screen.print(ui.UI.assistant_panel("", "Thinking... 3s", "Goal: explain.\nFacts: 87 lines"))
        output = self.screen.file.getvalue()
        self.assertIn("Thinking…", output)
        self.assertNotIn("Thinking...…", output)
        self.assertIn("Facts: 87 lines", output)


class LongAnswerTests(unittest.TestCase):
    ANSWER = "\n\n".join(f"part {number}." for number in range(1, 41))

    def screen(self):
        return Console(file=io.StringIO(), width=60, height=12, force_terminal=True, color_system=None,
                       theme=ui.custom_theme)

    def test_a_streaming_answer_taller_than_the_window_shows_its_latest_lines(self):
        screen = self.screen()
        screen.print(ui.LiveTail(ui.UI.assistant_panel(self.ANSWER)))
        shown = screen.file.getvalue().splitlines()
        self.assertLessEqual(len(shown), 12 - ui.LiveTail.RESERVE)
        self.assertIn("more lines above", shown[0])
        self.assertIn("part 40.", shown[-3])  # then a blank line and "Writing…"
        self.assertIn("Writing…", shown[-1])
        self.assertNotIn("part 1.", screen.file.getvalue())

    def test_the_whole_answer_is_printed_when_it_is_done(self):
        screen = self.screen()
        with ui.TailLive(ui.UI.assistant_panel(""), console=screen, auto_refresh=False) as live:
            live.update(ui.UI.assistant_panel(self.ANSWER), refresh=True)
        output = screen.file.getvalue()
        self.assertIn("part 1.", output)
        self.assertIn("part 40.", output)

    def test_a_streaming_answer_has_a_writing_line_and_the_star_turns(self):
        screen = self.screen()
        screen.print(ui.LiveTail(ui.UI.assistant_panel("part 1.")))
        self.assertIn("Writing…", screen.file.getvalue())
        self.assertIn("esc to stop", screen.file.getvalue())
        waiting = self.screen()
        waiting.print(ui.LiveTail(ui.UI.assistant_panel("", "Working...")))
        self.assertNotIn("Writing…", waiting.file.getvalue())  # nothing written yet: the star shows instead
        frames = {ui.spinner_frame(step / ui.SPINNER_FPS) for step in range(len(ui.SPINNER_FRAMES))}
        self.assertEqual(frames, set("·✢✶✻✽"))  # the star grows and shrinks
        self.assertFalse(set(ui.SPINNER_FRAMES) & set(ui.EMOJI_LOOKING))  # drawn as plain stars

    def test_new_tokens_wait_for_the_steady_refresh_instead_of_redrawing_at_once(self):
        live = ui.TailLive(ui.UI.assistant_panel(""), console=self.screen())
        with patch.object(ui.TailLive, "refresh") as redraw:
            for count in range(50):
                live.update(ui.UI.assistant_panel("part " * count), refresh=True)
        redraw.assert_not_called()
        screen = self.screen()
        screen.print(live.latest)
        self.assertEqual(screen.file.getvalue().count("part"), 49)  # the newest view is kept

    def test_the_finished_answer_has_no_writing_line(self):
        screen = self.screen()
        with ui.TailLive(ui.UI.assistant_panel(""), console=screen, auto_refresh=False) as live:
            live.update(ui.UI.assistant_panel("done."), refresh=True)
        printed_after = screen.file.getvalue().rsplit("Writing…", 1)[-1]
        self.assertIn("done.", printed_after)


if __name__ == "__main__":
    unittest.main()
