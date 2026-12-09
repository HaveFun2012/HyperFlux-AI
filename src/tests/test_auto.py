"""Auto picks a model per message; Cipher 1 thinks like an engineer."""

import unittest
from unittest.mock import patch

from hyperflux.core.auto import pick_model
from hyperflux.core.engine import HyperFluxEngine
from hyperflux.core.models import CODE_THINKING_GUIDANCE, REALITY_CHECK, THINKING_GUIDANCE
from hyperflux.core.prompts import REALITY_CHECK_HINT
from tests.test_models import _Stream

# (message, expected model). The desktop page's pickModel is checked against the same list.
SAMPLES = [
    ("hi", "flash"),
    ("What is the capital of Japan?", "flash"),
    ("how many legs does a spider have", "flash"),
    ("why is the sky blue?", "apex2"),
    ("Write me a short poem about the sea", "apex2"),
    ("Tell me about the history of Rome", "apex2"),
    ("my python script crashes with TypeError: 'NoneType' object is not subscriptable", "cipher"),
    ("explain @app.py", "cipher"),
    ("```js\nconsole.log(1)\n```", "cipher"),
    ("how do I reverse a list in c++", "cipher"),
    ("what does main() do in app.js", "cipher"),
    ("Prove that the square root of 2 is irrational.", "horizon"),
    ("Here is a riddle: what has keys but can't open locks?", "horizon"),
    ("Analyze the pros and cons of renting versus buying a house", "horizon"),
]


class AutoTests(unittest.TestCase):
    def test_picks(self):
        for message, expected in SAMPLES:
            self.assertEqual(pick_model(message)[0], expected, message)
        self.assertEqual(pick_model("what was said?", has_sound=True), ("apex2", "sound attached"))
        self.assertFalse(any(pick_model(word)[0] == "cipher" for word in ("terror", "mirror", "error rate")))

    def test_code_questions_skip_the_search_check_and_the_check_streams(self):
        from hyperflux.search import research
        self.assertEqual(research.search_need('Can you write a simple code with output of "Hello World".'), "no")
        self.assertEqual(research.search_need("Why does main() in app.js print Hello World twice?"), "no")
        with patch("hyperflux.core.kobold.stream_generate", return_value=("NO", "stop")) as stream, \
                patch("hyperflux.search.research.requests.post") as post:
            self.assertEqual(research.ask_model("system", "question"), "NO")
        stream.assert_called_once()
        post.assert_not_called()  # no non-streamed reply left behind for the next answer

    def test_quick_answers_only_for_the_bare_topic(self):
        from hyperflux.core.routing import brain_lookup
        brain = {"python": "Python is a programming language."}
        for message in ("python", "what is python?", "What's Python", "tell me about python."):
            self.assertEqual(brain_lookup(brain, message.lower()), brain["python"], message)
        for message in ('write a simple python code which outputs "hello world!".',
                        "my python script crashes", "is python or javascript better?", "py", ""):
            self.assertIsNone(brain_lookup(brain, message), message)

    def _engine(self):
        with patch.object(HyperFluxEngine, "_load_model_name"):
            engine = HyperFluxEngine()
        engine.model_id = "auto"
        return engine

    def _prompt(self, engine, question):
        with patch("hyperflux.core.kobold.requests.post", return_value=_Stream()) as post:
            engine.query_local_llm(question, quiet=True)
        return post.call_args.kwargs["json"]

    def test_auto_answers_with_the_picked_model_and_reports_it(self):
        engine = self._engine()
        picks = []
        engine.on_auto_pick = lambda model_id, reason: picks.append((model_id, reason))
        payload = self._prompt(engine, "fix this: def f(x) return x")
        self.assertIn("You are Cipher 1", payload["prompt"])
        self.assertEqual(engine.last_model_id, "cipher")
        self.assertEqual(engine.model_id, "auto")  # still Auto for the next message
        self.assertEqual(picks, [])  # quiet: nothing shown
        payload = self._prompt(engine, "Prove that there are infinitely many primes.")
        self.assertIn("You are Horizon 1", payload["prompt"])
        self.assertGreaterEqual(payload["max_length"], 6144)  # Horizon's own room
        self.assertIn("Auto", engine.handle_runtime_command("/model auto"))
        self.assertIn("think on", engine.handle_runtime_command("/think on").replace("Thinking is **on**", "think on"))

    def test_cipher_thinks_like_an_engineer_without_riddle_checks(self):
        with patch.object(HyperFluxEngine, "_load_model_name"):
            engine = HyperFluxEngine()
        engine.thinking_enabled = True
        prompt = self._prompt(engine, "Here is a riddle in my code: why does this loop never end?")["prompt"]
        self.assertIn(CODE_THINKING_GUIDANCE, prompt)
        self.assertNotIn(THINKING_GUIDANCE, prompt)
        self.assertNotIn(REALITY_CHECK_HINT, prompt)
        self.assertNotIn(REALITY_CHECK, prompt)
        engine.thinking_enabled = False  # a "riddle" doesn't force Cipher to think
        self.assertNotIn("<|think|>", self._prompt(engine, "Here is a riddle: what happens if I run this?")["prompt"])
        engine.model_id = "apex2"  # the other models keep their own thinking and checks
        engine.thinking_enabled = True
        prompt = self._prompt(engine, "Here is a riddle: what has keys but can't open locks?")["prompt"]
        self.assertIn(THINKING_GUIDANCE, prompt)
        self.assertIn(REALITY_CHECK_HINT, prompt)




class EarlierFilesTests(unittest.TestCase):
    def test_reading_a_new_file_leaves_earlier_file_contents_out(self):
        from hyperflux.core.engine import HyperFluxEngine
        from hyperflux.core.prompts import FILE_LEFT_OUT, build_file_prompt
        engine = HyperFluxEngine.__new__(HyperFluxEngine)
        engine.max_context_length, engine.model_id, engine.max_length = 8192, "cipher", 1024
        engine.last_model_id = None
        old = build_file_prompt("Explain this code.", "1.py", "aktif = 1\nwhile aktif == 1:\n    pass\n", False)
        engine.chat_history = [{"user": old, "assistant": "It loops."}, {"user": "why?", "assistant": "Because."}]
        new = build_file_prompt("Explain this code.", "index.html", "<html></html>", False)
        prompt = engine._build_context_prompt("system", new, thinking=False)
        self.assertNotIn("aktif", prompt)
        self.assertIn(FILE_LEFT_OUT, prompt)
        self.assertIn("File: 1.py", prompt)
        self.assertIn("<html></html>", prompt)
        self.assertIn("Answer about this file (index.html) only", prompt)
        self.assertIn("don't copy it back", prompt)
        # a follow-up question without a new file still sees the file
        self.assertIn("aktif", engine._build_context_prompt("system", "and line 2?", thinking=False))

    def test_a_server_that_was_still_loading_is_asked_its_context_before_answering(self):
        from unittest.mock import patch
        from hyperflux.core import kobold
        from hyperflux.core.engine import HyperFluxEngine
        with patch.object(kobold, "fetch_model_name", return_value=None), \
             patch.object(kobold, "fetch_max_context", return_value=None):
            engine = HyperFluxEngine()
        self.assertFalse(engine.context_checked)
        self.assertEqual(engine.max_context_length, 16384)
        sent = {}

        def fake_stream(payload, on_token):
            sent.update(payload)
            return "ok", "stop"
        with patch.object(kobold, "fetch_model_name", return_value="gemma"), \
             patch.object(kobold, "fetch_max_context", return_value=8096), \
             patch.object(kobold, "stream_generate", fake_stream):
            self.assertTrue(engine.check_server_again())  # what the terminal does before a message
            engine.query_local_llm("hello", quiet=True)
        self.assertTrue(engine.context_checked)
        self.assertEqual(sent["max_context_length"], 8096)


class FileRoomTests(unittest.TestCase):
    def engine(self):
        from unittest.mock import patch
        from hyperflux.core import kobold
        from hyperflux.core.engine import HyperFluxEngine
        with patch.object(kobold, "fetch_model_name", return_value="gemma"), \
             patch.object(kobold, "fetch_max_context", return_value=8096):
            return HyperFluxEngine()

    def test_files_get_what_the_answer_and_instructions_leave(self):
        from unittest.mock import patch
        from hyperflux.core import kobold
        engine = self.engine()
        self.assertEqual(engine.reply_budget("cipher"), 2048)
        with patch.object(kobold, "count_tokens", return_value=2600):
            self.assertEqual(engine.file_token_room(), 8096 - 2048 - 2600 - 300)

    def test_a_file_is_cut_by_real_tokens_and_a_short_one_is_left_whole(self):
        from unittest.mock import patch
        from hyperflux.core import kobold
        engine = self.engine()
        count = lambda text: len(text) // 4  # a stand-in tokenizer: 4 characters a token
        with patch.object(kobold, "count_tokens", side_effect=count):
            self.assertEqual(engine.fit_to_tokens("a" * 4000, 1000), ("a" * 4000, False))
            text, cut = engine.fit_to_tokens("a" * 20000, 1000)
        self.assertTrue(cut)
        self.assertLessEqual(len(text) // 4, 1000)
        self.assertGreater(len(text), 3500)
        with patch.object(kobold, "count_tokens", return_value=None):  # no server: the estimate
            text, cut = engine.fit_to_tokens("a" * 20000, 1000)
        self.assertEqual((len(text), cut), (1000 * 3, True))


if __name__ == "__main__":
    unittest.main()
