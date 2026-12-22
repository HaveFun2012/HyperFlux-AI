"""HyperFlux Code in the desktop app: named files are read at once, changed or created only on a click."""

import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import requests

from hyperflux import paths
from hyperflux.desktop.files import DesktopFiles, find_named_paths
from hyperflux.search.bridge import create_search_bridge

CALCULATOR = (
    "A small calculator that reads two numbers and an operator.\n"
    "<<<<<<< SEARCH\n"
    "=======\n"
    "a = float(input('First number: '))\n"
    "b = float(input('Second number: '))\n"
    "print(a + b)\n"
    ">>>>>>> REPLACE\n"
)


class _Folder(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="hf code "))  # a space, like real folders
        self.addCleanup(shutil.rmtree, self.folder, True)
        backups = mock.patch.object(paths, "EDIT_BACKUP_DIR", self.folder / "backups")
        backups.start()
        self.addCleanup(backups.stop)
        self.files = DesktopFiles(confirm_run=lambda *details: True)


class FindPathsTests(_Folder):
    def test_finds_a_path_at_the_end_of_a_sentence(self):
        target = self.folder / "2.py"
        text = f"Can you build a simple calculator into {target}?"
        self.assertEqual(find_named_paths(text), [str(target)])

    def test_a_new_file_in_a_folder_with_spaces_needs_no_quotes(self):
        target = self.folder / "calc.py"
        self.assertEqual(find_named_paths(f"write {target} and make it nice"), [str(target)])

    def test_an_existing_file_with_spaces_in_its_name(self):
        target = self.folder / "my notes.txt"
        target.write_text("hi")
        self.assertEqual(find_named_paths(f"explain {target} please"), [str(target)])

    def test_quoted_paths_and_no_paths(self):
        self.assertEqual(find_named_paths('fix "C:\\A B\\c d.py" now'), ["C:\\A B\\c d.py"])
        self.assertEqual(find_named_paths("what is a closure?"), [])


class FlowTests(_Folder):
    def test_files_share_the_room_the_conversation_has(self):
        paths_ = [self.folder / "a.txt", self.folder / "b.txt"]
        for path in paths_:
            path.write_text("x" * 20000)
        def sizes(text, **limit):
            return [entry["content"].count("x") for entry in self.files.read(text, **limit)]
        self.assertEqual(sizes(str(paths_[0])), [12000])
        self.assertEqual(sizes(f'"{paths_[0]}" and "{paths_[1]}"'), [6000, 6000])
        self.assertEqual(sizes(str(paths_[0]), limit=3000), [3000])

    def test_a_missing_file_is_reported_and_can_be_created_after_a_click(self):
        target = self.folder / "2.py"
        [entry] = self.files.read(f"build a calculator into {target}")
        self.assertFalse(entry["exists"])
        self.assertTrue(entry["creatable"])
        [proposal] = self.files.propose(CALCULATOR, [str(target)])
        self.assertEqual((proposal["kind"], proposal["problem"], proposal["added"]), ("create", "", 3))
        self.assertEqual(proposal["reasons"], ["A small calculator that reads two numbers and an operator."])
        self.assertFalse(target.exists())  # nothing until the click
        done, note = self.files.apply(proposal["id"])
        self.assertTrue(done, note)
        self.assertIn("print(a + b)", target.read_text())
        done, note = self.files.undo(proposal["id"])
        self.assertTrue(done, note)
        self.assertFalse(target.exists())

    def test_a_whole_file_code_block_is_offered_with_what_a_test_run_needs(self):
        target = self.folder / "2.py"
        target.write_text("def add(a, b):\n    return a - b\n\nprint(add(float(input()), 2))\n")
        self.files.read(f"fix {target}")
        answer = ("Make add return the sum.\n\n```python\ndef add(a, b):\n    return a + b\n\n"
                  "print(add(float(input()), 2))\n```\n\nTest it with:\n```input\n3\n```\nIt prints 5.0.")
        [proposal] = self.files.propose(answer, [str(target)])
        self.assertEqual(proposal["problem"], "")
        self.assertTrue(proposal["whole"] and proposal["runnable"] and proposal["reads_input"])
        self.assertEqual(proposal["test_input"], "3\n")
        self.assertTrue(self.files.apply(proposal["id"])[0])
        result = self.files.run(str(target), proposal["test_input"], [str(target)])
        self.assertEqual((result["exit_code"], result["output"].strip()), (0, "5.0"))

    def test_no_leaves_everything_as_it_was_and_the_change_cannot_be_applied_later(self):
        target = self.folder / "2.py"
        self.files.read(str(target))
        [proposal] = self.files.propose(CALCULATOR, [str(target)])
        self.assertIn("you said no", self.files.decline(proposal["id"])[1])
        self.assertFalse(self.files.apply(proposal["id"])[0])
        self.assertFalse(target.exists())

    def test_creating_never_overwrites_a_file_that_appeared_meanwhile(self):
        target = self.folder / "2.py"
        self.files.read(str(target))
        [proposal] = self.files.propose(CALCULATOR, [str(target)])
        target.write_text("mine\n")
        done, note = self.files.apply(proposal["id"])
        self.assertFalse(done)
        self.assertEqual(target.read_text(), "mine\n")

    def test_an_existing_file_is_edited_and_undone(self):
        target = self.folder / "calc.py"
        target.write_text("print(1 - 2)\n")
        [entry] = self.files.read(f"fix {target}")
        self.assertEqual((entry["exists"], entry["lines"]), (True, 1))
        answer = "Add instead of subtract.\n<<<<<<< SEARCH\nprint(1 - 2)\n=======\nprint(1 + 2)\n>>>>>>> REPLACE"
        [proposal] = self.files.propose(answer, [str(target)])
        self.assertEqual(proposal["kind"], "edit")
        self.assertTrue(self.files.apply(proposal["id"])[0])
        self.assertEqual(target.read_text(), "print(1 + 2)\n")
        self.assertTrue(self.files.undo(proposal["id"])[0])
        self.assertEqual(target.read_text(), "print(1 - 2)\n")

    def test_only_this_chats_files_can_be_changed(self):
        other = self.folder / "other.py"
        self.files.read(str(other))
        self.assertEqual(self.files.propose(CALCULATOR, [str(self.folder / "mine.py")])[0]["problem"],
                         "no file has been read into this chat, so there is nothing to change")

    def test_a_follow_up_without_a_path_rereads_the_chats_file(self):
        target = self.folder / "calc.py"
        target.write_text("x = 1\n")
        [entry] = self.files.read("now add division", recent=[str(target)])
        self.assertEqual(entry["path"], str(target))

    def test_a_missing_folder_is_never_made(self):
        [entry] = self.files.read(str(self.folder / "nope" / "2.py"))
        self.assertFalse(entry["creatable"])
        self.assertIn("doesn't make folders", entry["problem"])


class BridgeTests(_Folder):
    def setUp(self):
        super().setUp()
        self.server = create_search_bridge(object(), "127.0.0.1", 0, log_token="secret", file_manager=self.files)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def post(self, route, body, token="secret"):
        return requests.post(f"{self.base}{route}?token={token}", data=json.dumps(body),
                             headers={"Content-Type": "application/json"}, timeout=5)

    def test_without_the_desktop_token_nothing_is_read_or_written(self):
        target = self.folder / "secret.txt"
        target.write_text("private")
        for route in ("/files/read", "/files/apply"):
            response = self.post(route, {"text": str(target), "id": "x"}, token="wrong")
            self.assertEqual(response.status_code, 403)
            self.assertNotIn("private", response.text)

    def test_read_propose_and_apply_through_the_bridge(self):
        target = self.folder / "2.py"
        files = self.post("/files/read", {"text": f"build it into {target}"}).json()["files"]
        self.assertTrue(files[0]["creatable"])
        [proposal] = self.post("/files/propose", {"answer": CALCULATOR, "paths": [str(target)]}).json()["proposals"]
        result = self.post("/files/apply", {"id": proposal["id"]}).json()
        self.assertTrue(result["done"], result)
        self.assertTrue(target.exists())


if __name__ == "__main__":
    unittest.main()
