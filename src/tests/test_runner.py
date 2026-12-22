"""Running a code file from the chat: only .py / .js files from the chat, only after a yes or a click."""

import shutil
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from hyperflux.core import edits, runner
from hyperflux.desktop.files import DesktopFiles

CALCULATOR = "a = float(input('First: '))\nb = float(input('Second: '))\nprint('Sum:', a + b)\n"


@unittest.skipUnless(runner.find_runtime(".py"), "Python isn't installed on this PC")
class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="hf run "))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.engine = SimpleNamespace(opened_files={}, edit_history=[], chat_history=[])
        self.file = self.folder / "calc.py"
        self.file.write_text(CALCULATOR)

    def seen(self, path=None):
        edits.remember_read(self.engine, path or self.file)

    def yes(self, path, typed=""):
        return runner.approve(self.engine, path, typed, lambda *details: True)

    def test_nothing_runs_without_a_yes(self):
        self.seen()
        self.file.write_text("open('ran.txt', 'w').write('x')\n")
        self.seen()
        ran = self.folder / "ran.txt"
        no = runner.approve(self.engine, self.file, "", lambda *details: False)
        for approval in (None, True, no):
            self.assertIn("didn't approve", runner.run_file(self.engine, self.file, approval=approval)["problem"])
        self.assertFalse(ran.exists())
        yes = self.yes(self.file)
        self.assertIn("didn't approve", runner.run_file(self.engine, self.file, "other input", approval=yes)["problem"])
        yes = self.yes(self.file)
        self.assertEqual(runner.run_file(self.engine, self.file, approval=yes)["problem"], "")
        self.assertTrue(ran.exists())
        # One yes is one run.
        self.assertIn("didn't approve", runner.run_file(self.engine, self.file, approval=yes)["problem"])

    def test_the_desktop_never_runs_a_file_unless_the_window_said_yes(self):
        files = DesktopFiles()
        files.read(str(self.file))
        self.assertIn("didn't approve", files.run(str(self.file), "1\n2", [str(self.file)])["problem"])

    def test_runs_with_the_input_typed_and_shows_the_output(self):
        self.seen()
        result = runner.run_file(self.engine, self.file, "3\n4", approval=self.yes(self.file, "3\n4"))
        self.assertEqual((result["problem"], result["exit_code"], result["timed_out"]), ("", 0, False))
        self.assertIn("Sum: 7.0", result["output"])
        self.assertEqual(result["command"], "python calc.py")
        self.assertIn("finished", runner.summary(result))

    def test_a_program_that_never_ends_is_stopped(self):
        endless = self.folder / "loop.py"
        endless.write_text("while True:\n    pass\n")
        self.seen(endless)
        started = time.monotonic()
        result = runner.run_file(self.engine, endless, time_limit=2, approval=self.yes(endless))
        self.assertTrue(result["timed_out"])
        self.assertLess(time.monotonic() - started, 10)
        self.assertIn("Stopped after", runner.summary(result))

    def test_only_files_from_this_chat_and_unchanged(self):
        self.assertIn("wasn't read", runner.check_runnable(self.engine, self.file))
        self.seen()
        self.file.write_text(CALCULATOR + "print('extra')\n")
        self.assertIn("changed on disk", runner.check_runnable(self.engine, self.file))

    def test_never_batch_files_or_programs(self):
        for name in ("go.bat", "go.cmd", "go.ps1", "go.exe"):
            script = self.folder / name
            script.write_text("echo hi")
            self.seen(script)
            self.assertIn("only runs .py", runner.check_runnable(self.engine, script))

    def test_a_file_hyperflux_has_not_created_yet_is_not_run(self):
        edits.remember_missing(self.engine, self.folder / "new.py")
        self.assertIn("wasn't read", runner.check_runnable(self.engine, self.folder / "new.py"))

    def test_terminal_run_asks_first_and_keeps_the_output_for_a_fix(self):
        from hyperflux.terminal import app
        self.seen()
        self.engine.read_folder = self.folder
        with mock.patch.object(app.UI, "show"):
            app.run_command(self.engine, "calc.py", ask=lambda question: False, get_input=lambda: "1\n2")
            self.assertEqual(self.engine.chat_history, [])
            app.run_command(self.engine, "calc.py", ask=lambda question: True, get_input=lambda: "1\n2")
        self.assertIn("Sum: 3.0", self.engine.chat_history[-1]["assistant"])
        self.assertIn("HyperFlux ran python calc.py", self.engine.chat_history[-1]["assistant"])

    def test_desktop_runs_only_this_chats_files(self):
        files = DesktopFiles(confirm_run=lambda *details: True)
        files.read(str(self.file))
        self.assertIn("isn't part of this chat", files.run(str(self.file), "", [])["problem"])
        result = files.run(str(self.file), "2\n5", [str(self.file)])
        self.assertIn("Sum: 7.0", result["output"])
        self.assertIn("finished", result["summary"])


if __name__ == "__main__":
    unittest.main()
