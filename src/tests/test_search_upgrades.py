"""Searching several engines at once, recent results first, and double-checking an answer."""

import time
import unittest

from hyperflux.search import providers, research


def result(title, url, body="text"):
    return {"title": title, "url": url, "body": body}


class FusionTests(unittest.TestCase):
    def test_pages_several_engines_rank_high_come_first(self):
        bing = [result("A", "https://a.com"), result("B", "https://b.com"), result("C", "https://c.com")]
        ddg = [result("C", "https://www.c.com/"), result("D", "https://d.com")]
        fused = providers.fuse([bing, ddg], 4)
        self.assertEqual([r["title"] for r in fused][:2], ["C", "A"])  # C is in both lists
        self.assertEqual(len(fused), 4)

    def test_the_same_page_in_another_language_counts_once(self):
        title = "Genshin Impact – Step Into a Vast Magical World"
        fused = providers.fuse([[result(title, "https://g.com/en"), result(title, "https://g.com/ja")]], 5)
        self.assertEqual(len(fused), 1)

    def test_a_slow_or_broken_engine_does_not_hold_up_the_search(self):
        def slow(query, count):
            time.sleep(3)
            return [result("Slow", "https://slow.com")]

        def broken(query, count):
            raise ValueError("bad page")

        engines = [("fast", lambda q, n: [result("Fast", "https://fast.com", "a body")]), ("slow", slow), ("broken", broken)]
        started = time.monotonic()
        found = providers.fetch_search_results("query", 5, engines=engines, wait=0.3)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual([r["title"] for r in found], ["Fast"])

    def test_every_engine_failing_is_an_error(self):
        def broken(query, count):
            raise ValueError("down")
        with self.assertRaises(RuntimeError):
            providers.fetch_search_results("query", 3, engines=[("a", broken), ("b", broken)], wait=0.1)


class FreshnessTests(unittest.TestCase):
    def test_recent_results_rank_higher_for_current_questions(self):
        self.assertEqual(research.freshness("Version 7.3 released 2026", year=2026), 1.0)
        self.assertEqual(research.freshness("Guide from 2021", year=2026), -1.0)
        self.assertEqual(research.freshness("No year here", year=2026), 0.0)


class DoubleCheckTests(unittest.TestCase):
    def fake_ask(self, system, user, max_length=80, temperature=0.2):
        if "List the facts" in system:
            return "Python was first released in 1991.\nPython was created by James Gosling.\nIt is great."
        if "James Gosling" in user:
            return "DIFFERENT [1]: Python was created by Guido van Rossum"
        return "SUPPORTED [1]"

    def fake_gather(self, claim, queries, fetch=None, read=None):
        return {"sources": [{"n": 1, "title": "History of Python", "url": "https://en.wikipedia.org/wiki/History_of_Python"}],
                "context": "[1] History of Python\nPython was released in 1991 by Guido van Rossum.", "pages_read": 1}

    def test_each_fact_is_searched_and_marked(self):
        original = research.gather_sources
        research.gather_sources = self.fake_gather
        try:
            checked = research.double_check("Tell me about Python", "Python came out in 1991 and was made by James Gosling.",
                                            ask=self.fake_ask)
        finally:
            research.gather_sources = original
        verdicts = [(c["verdict"], c["note"]) for c in checked["claims"]]
        self.assertEqual(verdicts[0], ("supported", ""))
        self.assertEqual(verdicts[1], ("different", "Python was created by Guido van Rossum"))
        self.assertEqual(checked["claims"][0]["sources"][0]["title"], "History of Python")

    def test_verdicts_and_claims_are_read_strictly(self):
        self.assertEqual(research.parse_verdict("UNCLEAR"), ("unclear", [], ""))
        self.assertEqual(research.parse_verdict("noise\nSUPPORTED [2, 3]"), ("supported", [2, 3], ""))
        self.assertEqual(research.parse_verdict("I think so"), ("unclear", [], ""))
        self.assertEqual(research.parse_claims("NONE"), [])
        self.assertEqual(research.parse_claims("1. Paris is the capital of France.\n- ok"), ["Paris is the capital of France."])

    def test_nothing_found_is_unclear_not_supported(self):
        verdict = research._verdict_for("A claim here", {"sources": [], "context": ""}, self.fake_ask, "today")
        self.assertEqual(verdict["verdict"], "unclear")


if __name__ == "__main__":
    unittest.main()
