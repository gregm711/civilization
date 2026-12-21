import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from civ import desk
from civ.store import Ledger
from tests.test_city import example
from tests.test_market import ExchangeMock
from civ import market
from civ.worker import step
from civ.commons import pulse


class DeskTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = Ledger(self.root / "test.sqlite")
        self.policy = example("mandate")
        self.db.set_policy(self.policy)
        self.cfg = dict(
            goal=self.policy["goal"],
            repos=dict(city=dict(root=str(self.root / "web"), where="city/web")),
            mailboxes=dict(team="local-link"),
            granola=True,
            phones="/unavailable",
        )
        self.file = self.root / "test.research.json"
        self.file.write_text(json.dumps(self.cfg))
        self.file.chmod(0o600)
        self.d = desk.Desk(self.cfg)

    def test_catalog_is_pointers_only(self):
        view = self.db.access()["codex_research"]
        self.assertEqual(view["repos"], {"city": "city/web"})
        self.assertNotIn("local-link", str(view))
        self.assertNotIn(str(self.root), str(view))
        self.assertIsNone(desk.config(self.db, {"goal": "different"}))
        self.file.chmod(0o644)
        with self.assertRaises(ValueError):
            desk.config(self.db, self.policy)
        self.file.unlink()
        self.assertIsNone(desk.config(self.db, self.policy))

    def test_scope_and_history(self):
        def git(*args):
            return (
                subprocess.check_output(["git", "-C", str(self.root), *args])
                .decode()
                .strip()
            )

        git("init", "-q")
        web = self.root / "web"
        web.mkdir()
        f = web / "README.md"
        f.write_text("old")
        (self.root / "outside.md").write_text("do not read")
        (web / "leak.md").symlink_to(self.root / "outside.md")
        (web / ".gitignore").write_text("ignore.md")
        (web / "ignore.md").write_text("ignored")
        (web / ".env").write_text("credentials")
        git("add", "web", "outside.md")
        git(
            "-c",
            "user.name=Example",
            "-c",
            "user.email=test@example.test",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "first record",
        )
        rev = git("rev-parse", "--short", "HEAD")
        f.write_text("new today")
        self.assertIn("first record", self.d.query("history", "city", path="README.md"))
        self.assertEqual(self.d.query("file", "city", path="README.md", rev=rev), "old")
        self.assertIn("new today", self.d.query("grep", "city", q="today"))
        self.assertEqual(self.d.query("file", "city", path="README.md"), "new today")
        for name in [
            "../outside.md",
            "leak.md",
            ".env",
            "/tmp/foo.md",
            ".git/config",
            "ignore.md",
        ]:
            with self.assertRaises(ValueError):
                self.d.query("file", "city", path=name)
        with self.assertRaises(ValueError):
            self.d.query("file", "city", path="README.md", rev="--help")
        self.assertNotIn("outside", self.d.query("find", "city"))

    def test_read_boundary(self):
        with patch(
            "civ.desk.apps",
            return_value={
                "emails": [dict(id="abc", subject="OK", snippet="email x@example.test")]
            },
        ) as app:
            out = desk.respond(
                self.d,
                dict(
                    method="tools/call",
                    params=dict(
                        name="inspect_source",
                        arguments=dict(op="mail", source="team", q="project"),
                    ),
                ),
            )
            self.assertNotIn("example.test", str(out))
            self.assertIn("OK", str(out))
            app.assert_called_once_with(
                "gmail.search_emails",
                dict(query="project", max_results=10, link_id="local-link"),
            )
        with self.assertRaises(ValueError):
            desk.apps("gmail.send_email", {})
        for op, src, q in [
            ("send", "team", "x"),
            ("file", "unknown", ""),
            ("transcript", "quo", "../../etc"),
            ("messages", "quo", "thread9"),
            ("calls", "aircall", "bad"),
        ]:
            with self.assertRaises(ValueError):
                self.d.query(op, src, q)
        with self.assertRaises(PermissionError):
            self.d.query("mail", "team", "password")
        self.assertNotIn("private-result", desk.public("api_key=private-result"))
        self.d.left = 0
        with self.assertRaises(PermissionError):
            self.d.query("catalog")

    def test_dispatch(self):
        self.db.set_policy(self.policy | dict(daily_per_seat=4))
        market.control(self.db, True)
        now = 1797840000
        pulse(self.db, now, 3600)
        calls = []

        class Reader(ExchangeMock):
            def __init__(self, profiles):
                super().__init__()

            def __call__(self, seat, prompt, **kw):
                blind = "Start a new business independently" in prompt
                calls.append((seat, blind, kw.get("research")))
                return super().__call__(seat, prompt)

        with (
            patch("civ.worker.Subscription", Reader),
            patch("civ.worker.verify"),
            patch("civ.allocation.SEATS", ("codex",)),
        ):
            step(self.db, clock=lambda: now)
        self.assertEqual(len(calls), 4)
        self.assertTrue(any(blind for _, blind, _ in calls))
        self.assertTrue(any(f for _, _, f in calls))
        for seat, blind, f in calls:
            self.assertEqual(f, self.file if seat == "codex" and not blind else None)

    def test_scoped_phone_reads(self):
        with patch("civ.desk.phone") as read:
            read.side_effect = [
                dict(data=[dict(id="PN1")]),
                dict(data=[dict(updatedAt="2026-01-01", participants=["fake-person"])]),
                dict(
                    data=[dict(createdAt="2026-01-01", direction="incoming", text="ok")]
                ),
                dict(
                    calls=[
                        dict(id=123, started_at=1234, direction="outgoing", duration=30)
                    ]
                ),
                dict(
                    transcription=dict(
                        content=dict(
                            utterances=[
                                dict(participant_type="external", text="checking")
                            ]
                        )
                    )
                ),
            ]
            self.assertEqual(self.d.query("lines", "quo"), "PN1")
            self.assertNotIn(
                "fake-person", self.d.query("threads", "quo", "PN1", "2026-01-01")
            )
            self.assertIn("ok", self.d.query("messages", "quo", "thread1"))
            self.assertIn("call1", self.d.query("calls", "aircall", "2026-01-01"))
            self.assertIn("checking", self.d.query("transcript", "aircall", "call1"))
            self.assertEqual(read.call_args.args[2], "calls/123/transcription")
        with self.assertRaises(ValueError):
            self.d.query("transcript", "aircall", "../123")

    def test_app_allowlist_and_redaction(self):
        with patch("civ.desk.apps") as app:
            app.return_value = {"items": [{"id": "1234", "content_preview": "fit"}]}
            self.assertRaises(ValueError, self.d.query, "mail", "instantly", "received")
            self.cfg["instantly"] = True
            self.assertIn("fit", self.d.query("mail", "instantly", "received"))
            self.assertEqual(app.call_args.args[0], "instantly_ai.list_emails")
            app.return_value = "meeting summary"
            self.assertIn("summary", self.d.query("note", "granola", "not_demo"))
            self.assertEqual(app.call_args.args[0], "granola.get_meetings")
            app.side_effect = RuntimeError("private error details")
            result = desk.respond(
                self.d,
                dict(
                    method="tools/call",
                    params=dict(
                        name="inspect_source",
                        arguments=dict(op="note", source="granola", q="not_demo"),
                    ),
                ),
            )
            self.assertTrue(result["isError"])
            self.assertNotIn("private error details", str(result))
        for tool in (
            "instantly_ai.reply_to_email",
            "granola.share_meeting",
            "gmail.forward_emails",
        ):
            with self.assertRaises(ValueError):
                desk.apps(tool, {})

    def test_sample_log_keeps_provenance_without_mail_contents(self):
        audit = self.root / "reads"
        args = dict(op="mail", source="team", q="sensitive inquiry")
        msg = dict(
            method="tools/call", params=dict(name="inspect_source", arguments=args)
        )
        with patch(
            "civ.desk.apps",
            return_value={"emails": [dict(id="abc", subject="private subject")]},
        ):
            result = desk.respond(self.d, msg, audit)
        with patch("civ.desk.apps", side_effect=PermissionError):
            desk.respond(self.d, msg, audit)
        content = audit.read_text()
        first, second = map(json.loads, content.splitlines())
        self.assertIn(first["sample"], str(result))
        self.assertEqual(first["source"], "team")
        self.assertEqual(second["state"], "unavailable")
        self.assertIsNone(second["sample"])
        for text in ("sensitive inquiry", "private subject", "local-link"):
            self.assertNotIn(text, content)
