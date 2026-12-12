"""Changes to files: proposed by the model, checked by HyperFlux, made only with the user's yes."""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hyperflux import paths
from hyperflux.core import edits
from hyperflux.core.commands import read_to_fit
from hyperflux.core.prompts import EDIT_FORMAT, build_capabilities, build_system_instruction

CODE = "def add(a, b):\n    return a - b\n\n\ndef twice(x):\n    return x * 2\n"
FIX = (
    "The bug: add subtracts.\n\n"
    "Make add return the sum instead of the difference.\n"
    "```python\n"
    "<<<<<<< SEARCH\n"
    "def add(a, b):\n"
    "    return a - b\n"
    "=======\n"
    "def add(a, b):\n"
    "    return a + b\n"
    ">>>>>>> REPLACE\n"
    "```\n"
)


class FakeEngine:
    def __init__(self):
        self.opened_files = {}
        self.edit_history = []
        self.chat_history = [{"user": "/fix maths.py", "assistant": FIX}]


class _Files(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        backups = mock.patch.object(paths, "EDIT_BACKUP_DIR", self.folder / "backups")
        backups.start()
        self.addCleanup(backups.stop)
        self.file = self.folder / "maths.py"
        self.file.write_bytes(CODE.encode())
        self.engine = FakeEngine()

    def read(self, path=None):
        return read_to_fit(self.engine, path or self.file)


class EditTests(_Files):
    def test_parses_blocks_and_what_they_are_for(self):
        [(find, replace, reason)] = edits.parse_edit_blocks(FIX)
        self.assertEqual(find, ["def add(a, b):", "    return a - b"])
        self.assertEqual(replace, ["def add(a, b):", "    return a + b"])
        self.assertEqual(reason, "Make add return the sum instead of the difference.")

    def test_a_block_with_nothing_said_before_it_has_no_reason(self):
        text = FIX + "<<<<<<< SEARCH\ndef twice(x):\n=======\ndef double(x):\n>>>>>>> REPLACE\n"
        self.assertEqual(edits.parse_edit_blocks(text)[1][2], "")

    def test_blocks_are_shown_as_a_diff_not_raw_markers(self):
        shown = edits.show_edit_blocks(FIX)
        self.assertNotIn("<<<<<<<", shown)
        self.assertIn("```diff\n- def add(a, b):\n-     return a - b\n+ def add(a, b):\n+     return a + b\n```", shown)
        self.assertIn("writing a change", edits.show_edit_blocks("Fix:\n<<<<<<< SEARCH\ndef add"))

    def test_nothing_is_offered_for_a_file_that_was_not_read(self):
        [proposal] = edits.find_proposals(self.engine, FIX)
        self.assertIn("no file has been read", proposal.problem)

    def test_a_read_file_gets_a_checked_diff_but_is_not_changed_yet(self):
        self.read()
        [proposal] = edits.find_proposals(self.engine, FIX)
        self.assertEqual(proposal.problem, "")
        self.assertEqual((proposal.added, proposal.removed), (1, 1))
        self.assertIn("+    return a + b", proposal.diff)
        self.assertEqual(proposal.reasons, ["Make add return the sum instead of the difference."])
        self.assertEqual(self.file.read_bytes(), CODE.encode())

    def test_apply_keeps_line_ends_and_bom_and_undo_puts_it_back(self):
        original = b"\xef\xbb\xbf" + CODE.replace("\n", "\r\n").encode()
        self.file.write_bytes(original)
        self.read()
        [proposal] = edits.find_proposals(self.engine, FIX)
        done, note = edits.apply(self.engine, proposal)
        self.assertTrue(done)
        self.assertIn("Changed maths.py", note)
        expected = b"\xef\xbb\xbf" + CODE.replace("a - b", "a + b").replace("\n", "\r\n").encode()
        self.assertEqual(self.file.read_bytes(), expected)
        self.assertIn("Undone", edits.undo(self.engine))
        self.assertEqual(self.file.read_bytes(), original)
        self.assertIn("no change to undo", edits.undo(self.engine))

    def test_a_file_changed_on_disk_after_reading_is_not_touched(self):
        self.read()
        self.file.write_text(CODE + "# edited by hand\n")
        [proposal] = edits.find_proposals(self.engine, FIX)
        self.assertIn("changed on disk", proposal.problem)

    def test_lines_that_are_not_in_the_file_change_nothing(self):
        self.read()
        wrong = FIX.replace("return a - b\n=", "return a * b\n=")
        [proposal] = edits.find_proposals(self.engine, wrong)
        self.assertIn("didn't match", proposal.problem)

    def test_lines_found_twice_are_refused(self):
        self.file.write_text("x = 1\nx = 1\n")
        self.read()
        [proposal] = edits.find_proposals(self.engine, "<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n>>>>>>> REPLACE")
        self.assertIn("2 times", proposal.problem)

    def test_big_rewrites_are_refused(self):
        self.file.write_text("".join(f"line {n}\n" for n in range(100)))
        self.read()
        old = "".join(f"line {n}\n" for n in range(100))
        new = "".join(f"row {n}\n" for n in range(100))
        [proposal] = edits.find_proposals(self.engine, f"<<<<<<< SEARCH\n{old}=======\n{new}>>>>>>> REPLACE")
        self.assertIn("ask for a smaller change", proposal.problem)

    def test_windows_files_are_never_changed(self):
        with mock.patch.dict("os.environ", {"WINDIR": str(self.folder)}):
            self.read()
            [proposal] = edits.find_proposals(self.engine, FIX)
        self.assertIn("never changes", proposal.problem)

    def test_undo_refuses_when_the_file_changed_again(self):
        self.read()
        [proposal] = edits.find_proposals(self.engine, FIX)
        self.assertTrue(edits.apply(self.engine, proposal)[0])
        self.file.write_text("something else\n")
        self.assertIn("Not undone", edits.undo(self.engine))
        self.assertEqual(self.file.read_text(), "something else\n")


class ApprovalTests(_Files):
    def offer(self, answer_yes):
        from hyperflux.terminal import app
        with mock.patch.object(app.UI, "show"):
            app.offer_changes(self.engine, FIX, ask=lambda question: answer_yes)

    def test_no_means_the_file_stays_as_it_was(self):
        self.read()
        self.offer(False)
        self.assertEqual(self.file.read_bytes(), CODE.encode())
        self.assertIn("you said no", self.engine.chat_history[-1]["assistant"])

    def test_yes_changes_the_file_and_tells_the_model(self):
        self.read()
        self.offer(True)
        self.assertIn("return a + b", self.file.read_text())
        self.assertIn("[Changed maths.py", self.engine.chat_history[-1]["assistant"])

    def test_without_a_person_at_the_console_the_answer_is_no(self):
        from hyperflux.terminal.keyboard import ask_yes_no
        with mock.patch("sys.stdin") as stdin:
            stdin.isatty.return_value = False
            self.assertFalse(ask_yes_no("Change maths.py?"))


NEW_FILE = ("A calculator that adds two numbers.\n<<<<<<< SEARCH\n=======\n"
            "a = float(input())\nb = float(input())\nprint(a + b)\n>>>>>>> REPLACE")


class TerminalPathTests(_Files):
    """A full path typed in a terminal message is read; a new one can be created on y."""

    def setUp(self):
        super().setUp()
        from hyperflux.terminal import app
        self.app = app
        show = mock.patch.object(app.UI, "show")
        show.start()
        self.addCleanup(show.stop)

    def test_a_typed_path_to_an_existing_file_is_read(self):
        [entry] = self.app.named_files(self.engine, f"fix the bug in {self.file} please")
        self.assertIn("return a - b", entry["content"])
        self.assertIn(edits.file_key(self.file), self.engine.opened_files)

    def test_a_typed_path_to_a_new_file_is_created_only_on_yes(self):
        target = self.folder / "2.py"
        [entry] = self.app.named_files(self.engine, f"Can you build a simple calculator into {target}")
        self.assertTrue(entry["missing"])
        self.assertIn("not there yet", self.app._read_summary(entry))
        from hyperflux.core.commands import build_mentions_prompt
        self.assertIn("does not exist yet", build_mentions_prompt("build it", [entry]))
        questions = []
        self.app.offer_changes(self.engine, NEW_FILE, ask=lambda question: questions.append(question) or False)
        self.assertEqual(questions, ["Create 2.py?"])
        self.assertFalse(target.exists())
        self.engine.chat_history.append({"user": "build it", "assistant": "Here it is."})
        self.app.offer_changes(self.engine, NEW_FILE, ask=lambda question: True, get_input=lambda: "2\n3")
        self.assertEqual(target.read_text(), "a = float(input())\nb = float(input())\nprint(a + b)\n")
        # It was tested right away, with the typed input, and the model sees the real output.
        told = self.engine.chat_history[-1]["assistant"]
        self.assertIn("[HyperFlux ran python 2.py to test it", told)
        self.assertIn("5.0", told)
        self.assertIn("removed", edits.undo(self.engine))
        self.assertFalse(target.exists())


class WholeFileTests(_Files):
    """A small model often writes the whole new file as a code block instead of edit blocks."""

    def whole(self, body, before="Adds a multiply helper."):
        return f"{before}\n\n```python\n{body}```\n"

    def test_a_complete_new_version_is_offered_as_a_rewrite(self):
        self.read()
        new = CODE.replace("return a - b", "return a + b") + "\ndef times(a, b):\n    return a * b\n"
        [proposal] = edits.find_proposals(self.engine, self.whole(new))
        self.assertEqual(proposal.problem, "")
        written = proposal.new_bytes.decode()
        self.assertIn("return a + b", written)
        self.assertIn("def twice(x)", written)
        self.assertEqual(proposal.reasons, ["Adds a multiply helper."])
        self.assertTrue(edits.apply(self.engine, proposal)[0])
        self.assertIn("def times", self.file.read_text())

    def test_a_piece_of_the_file_is_never_taken_for_the_whole_file(self):
        self.read()
        [proposal] = edits.find_proposals(self.engine, self.whole("def times(a, b):\n    return a * b\n"))
        self.assertFalse(proposal.whole)  # added next to add() and twice(), which stay
        self.assertIn("def add(a, b)", proposal.new_bytes.decode())
        self.assertIn("def times(a, b)", proposal.new_bytes.decode())

    def test_commands_other_languages_and_unfinished_blocks_are_ignored(self):
        self.read()
        self.assertEqual(edits.find_proposals(self.engine, "```powershell\npython maths.py\n```"), [])
        self.assertEqual(edits.find_proposals(self.engine, "```python\n" + CODE), [])  # stopped half way
        [same] = edits.find_proposals(self.engine, self.whole(CODE))  # unchanged: said so, not silent
        self.assertIn("the same as what is already in maths.py", same.problem)

    def test_python_functions_are_put_in_place_by_name_and_nothing_else_is_dropped(self):
        self.file.write_text("import os\n\n\ndef add(a, b):\n    return a - b\n\n\nif __name__ == '__main__':\n"
                             "    print(add(1, 2))\n", newline="\n")
        self.read()
        answer = self.whole("import math\n\ndef add(a, b):\n    return a + b\n\ndef times(a, b):\n    return a * b\n")
        [proposal] = edits.find_proposals(self.engine, answer)
        self.assertEqual((proposal.problem, proposal.whole), ("", False))
        self.assertEqual(proposal.new_bytes.decode(), "import os\nimport math\n\n\ndef add(a, b):\n    return a + b\n\n\n"
                         "def times(a, b):\n    return a * b\n\n\nif __name__ == '__main__':\n    print(add(1, 2))\n")

    def test_a_piece_that_is_not_whole_functions_says_so_and_offers_to_ask_again(self):
        self.read()
        [note] = edits.find_proposals(self.engine, self.whole("x = add(1, 2)\ny = twice(x)\nprint(x, y)\n"))
        self.assertTrue(note.retry)
        self.assertIn("only part of maths.py", note.problem)

    def test_a_whole_script_keeps_its_imports_and_main_guard_or_is_not_taken(self):
        script = "import sys\n\n\ndef add(a, b):\n    return a - b\n\n\nif __name__ == '__main__':\n    print(add(1, 2))\n"
        self.file.write_text(script, newline="\n")
        self.read()
        [rewrite] = edits.find_proposals(self.engine, self.whole(script.replace("a - b", "a + b")))
        self.assertTrue(rewrite.whole and not rewrite.problem)
        [note] = edits.find_proposals(self.engine, self.whole("def add(a, b):\n    return a + b\n\nprint(add(1, 2))\n"))
        self.assertTrue(note.retry)  # it would drop the import and the main guard

    def test_the_reason_is_not_the_file_name_line(self):
        self.read()
        new = CODE.replace("return a - b", "return a + b")
        [proposal] = edits.find_proposals(self.engine, self.whole(new, "Fix add.\n\nC:\\Projects\\maths.py"))
        self.assertEqual(proposal.reasons, ["Fix add."])

    def test_a_new_named_file_can_be_written_from_a_code_block(self):
        target = self.folder / "calc.py"
        edits.remember_missing(self.engine, target)
        [proposal] = edits.find_proposals(self.engine, self.whole("print(1 + 1)\n", "A tiny calculator."))
        self.assertEqual((proposal.kind, proposal.problem), ("create", ""))

    def test_test_input_and_input_detection(self):
        self.assertEqual(edits.test_input("Try:\n```input\n3\n+\n4\n```"), "3\n+\n4\n")
        self.assertIsNone(edits.test_input("```python\nprint(1)\n```"))
        self.assertTrue(edits.reads_input("a.py", "x = input('n: ')"))
        self.assertFalse(edits.reads_input("a.py", "print(1)"))


class PromptTests(unittest.TestCase):
    def test_the_model_is_told_the_format_and_to_say_what_each_change_and_command_is_for(self):
        prompt = build_system_instruction(build_capabilities("test"))
        self.assertIn(EDIT_FORMAT, prompt)
        self.assertIn("never claim a file was changed", prompt)
        self.assertIn("say in one sentence what that change is for", prompt)
        self.assertIn("say in one sentence what it is for and what it changes", prompt)


if __name__ == "__main__":
    unittest.main()
