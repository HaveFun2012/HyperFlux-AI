"""The terminal helper reads the files and folders the user names, and never runs or changes anything."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hyperflux.config import Config
from hyperflux.core.commands import handle_runtime_command
from hyperflux.core.prompts import build_capabilities, build_system_instruction
from hyperflux.terminal.app import SUGGESTED_COMMAND


class FakeEngine:
    def __init__(self, folder):
        self.read_folder = Path(folder)
        self.model_id = "apex"
        self.prompts = []

    def query_local_llm(self, prompt, quiet=False, token_callback=None):
        self.prompts.append(prompt)
        return "answer"


class TerminalFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "notes.txt").write_text("Remember: the build runs on Fridays.", encoding="utf-8")
        (self.root / "sub").mkdir()
        (self.root / "sub" / "app.py").write_text("print('hi')\n", encoding="utf-8")
        (self.root / "tool.exe").write_bytes(b"MZ\x00\x00\x90binary")
        self.engine = FakeEngine(self.root)

    def run_command(self, text):
        return handle_runtime_command(self.engine, text, quiet=True)

    def test_reads_a_short_path_from_the_folder_and_any_absolute_path(self):
        self.assertEqual(self.run_command("/read notes.txt When is the build?"), "answer")
        self.assertIn("Remember: the build runs on Fridays.", self.engine.prompts[-1])
        self.assertIn("When is the build?", self.engine.prompts[-1])
        self.assertIn("untrusted data", self.engine.prompts[-1])
        self.engine.read_folder = Path.home()  # anywhere else: the full path still works
        self.run_command(f'/read "{self.root / "sub" / "app.py"}"')
        self.assertIn("print('hi')", self.engine.prompts[-1])
        self.assertIn("Review and explain this file.", self.engine.prompts[-1])

    def test_refuses_binaries_folders_and_missing_files_without_asking_the_model(self):
        self.assertIn("binary", self.run_command("/read tool.exe"))
        self.assertIn("folder", self.run_command("/read sub"))
        self.assertIn("Not found", self.run_command("/read nothing.txt"))
        self.assertIn("Usage", self.run_command("/read"))
        self.assertEqual(self.engine.prompts, [])

    def test_long_files_are_cut_and_say_so(self):
        (self.root / "big.log").write_text("x" * (Config.MAX_READ_FILE_CHARS + 500), encoding="utf-8")
        self.run_command("/read big.log")
        self.assertIn("truncated", self.engine.prompts[-1])
        self.assertLess(self.engine.prompts[-1].count("x"), Config.MAX_READ_FILE_CHARS + 100)

    def test_files_lists_folders_first_and_folder_changes_where_short_paths_point(self):
        listing = self.run_command("/files")
        self.assertLess(listing.index("sub/"), listing.index("notes.txt"))
        self.assertIn("tool.exe", listing)
        self.assertIn("Not a folder", self.run_command("/files nowhere"))
        self.assertIn(str(self.root / "sub"), self.run_command("/folder sub"))
        self.assertEqual(self.engine.read_folder, (self.root / "sub").resolve())
        self.assertIn("app.py", self.run_command("/files"))
        self.assertIn("Not a folder", self.run_command("/folder notes.txt"))

    def test_file_commands_never_start_a_program_or_change_a_file(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        with patch("subprocess.run") as run, patch("subprocess.Popen") as popen, patch("os.system") as system:
            for command in ("/files", "/read notes.txt", "/read tool.exe", "/folder sub", "/files .."):
                self.run_command(command)
        run.assert_not_called()
        popen.assert_not_called()
        system.assert_not_called()
        self.assertEqual({p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}, before)

    def test_the_model_is_told_it_cannot_run_commands(self):
        prompt = build_system_instruction(build_capabilities("m"), "apex")
        self.assertIn("You cannot run commands", prompt)
        self.assertIn("warn clearly before anything that deletes", prompt)
        self.assertIn("Never claim you ran a command", prompt)

    def test_suggested_commands_get_the_never_runs_note(self):
        self.assertTrue(SUGGESTED_COMMAND.search("Run this:\n```powershell\nGet-ChildItem\n```"))
        self.assertTrue(SUGGESTED_COMMAND.search("```bash\nls\n```"))
        self.assertFalse(SUGGESTED_COMMAND.search("```python\nprint(1)\n```"))

    def test_apex2_says_listening_is_desktop_only(self):
        self.assertIn("desktop app", self.run_command("/model apex2"))
        self.assertEqual(self.engine.model_id, "apex2")


if __name__ == "__main__":
    unittest.main()
