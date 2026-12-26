from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from civ import Board


class BoardTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "board.sqlite"
        self.now = 500
        self.b = Board(self.path, clock=lambda: self.now)
        self.b.post("test", "private question", "private criteria", points=4)
        self.b.post("write", "Summarize", "Cite the result", after=["test"])

    def submit(self, author="author"):
        ticket = self.b.claim("test", author)
        self.assertNotIn(ticket["lease"], json.dumps(ticket["work"]))
        return self.b.submit(
            ticket["lease"],
            {"result": "private result"},
            "private basis",
            kind="refutation",
        )

    def test_rejected_work_can_be_replaced_but_not_rewritten(self):
        first = self.submit()
        with self.assertRaises(ValueError):
            self.b.review(first, "author", True, "self")
        with self.assertRaises(ValueError):
            self.b.claim("test", "other")
        with self.assertRaises(ValueError):
            self.b.claim("write", "other")
        self.b.review(first, "reviewer", False, "private objection")
        with self.assertRaises(ValueError):
            self.b.observe(first, "outcome")
        second = self.submit("other")
        with self.assertRaises(ValueError):
            self.b.review(first, "reviewer", True, "late")
        self.b.review(second, "judge", True, "private reason")
        board = Board(self.path)
        self.assertEqual(board.snapshot()["credits"], {"other": 4})
        board.observe(second, "private outcome")
        with self.assertRaises(ValueError):
            board.observe(second, "replaced")
        with self.assertRaises(ValueError):
            board.claim("test", "late")
        self.assertEqual(board.read(first)["reason"], "private objection")
        self.assertEqual(board.read(second)["outcome"], "private outcome")
        view = board.snapshot()
        self.assertEqual(view["credits"], {"other": 4})
        self.assertNotIn("private", json.dumps(view))
        self.assertEqual(
            [s["status"] for s in view["submissions"]], ["rejected", "accepted"]
        )
        self.assertEqual(view["tasks"][1]["status"], "open")
        packet = board.claim("write", "editor")["work"]["parents"]
        self.assertEqual(packet["test"]["id"], second)
        self.assertEqual(packet["test"]["evidence"], "private basis")

    def test_only_one_live_lease_across_concurrent_claims(self):
        def claim(i):
            try:
                return self.b.claim("test", f"worker-{i}", seconds=10)
            except ValueError:
                return None

        with ThreadPoolExecutor(6) as pool:
            tickets = list(filter(None, pool.map(claim, range(6))))
        self.assertEqual(len(tickets), 1)
        first = tickets[0]["lease"]
        self.assertNotIn(first, json.dumps(self.b.snapshot()))
        self.now += 10
        self.assertEqual(self.b.snapshot()["tasks"][0]["status"], "open")
        second = self.b.claim("test", "next")["lease"]
        for key, evidence in [(first, "late"), (second, " ")]:
            with self.assertRaises(ValueError):
                self.b.submit(key, {"a": 1}, evidence)
        self.b.submit(second, {"a": 1}, "ok")
        with self.assertRaises(ValueError):
            self.b.submit(second, {"a": 1}, "again")

    def test_unknown_parent_and_unverified_claim(self):
        with self.assertRaises(ValueError):
            self.b.post("new", "task", "test", after=["missing"])
        with self.assertRaises(ValueError):
            self.b.claim("write", "author")
        sid = self.submit()
        self.assertEqual(self.b.snapshot()["credits"], {})
        with self.assertRaises(ValueError):
            self.b.review(sid, "reader", 1, "ambiguous")
        self.assertEqual(self.b.snapshot()["tasks"][1]["status"], "blocked")
