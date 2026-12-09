"""The terminal's look: action lines, the status line, and the input box's geometry."""

import io
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from rich.console import Console

from hyperflux.terminal import keyboard, ui
from hyperflux.terminal.app import describe_action, footer_text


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
        self.assertEqual(footer_text(engine), f"? /help · Apex 1 · think on · {Path('C:/Work')}")
        engine.model_id = "horizon"
        self.assertIn("always thinks", footer_text(engine))
        engine.model_id = "flash"
        self.assertIn("no thinking", footer_text(engine))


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

    def test_rows(self):
        self.assertEqual(keyboard.rows_for("> hi", 20), 1)
        self.assertEqual(keyboard.rows_for("x" * 20, 20), 2)
        self.assertEqual(keyboard.rows_for("x" * 21, 20), 2)


if __name__ == "__main__":
    unittest.main()
