from pathlib import Path
import tempfile
import unittest
from civ.inventory import publish, current
from civ.sources import row, mail_board, ceiling
from civ.store import Ledger
from civ.worker import step
from civ import evolution
from tests.test_city import Mock, example


class MailTests(unittest.TestCase):
    def test_overlap_and_reassignment(self):
        accounts = {"a": 20, "b": 20}
        campaigns = [
            dict(id="one", daily_limit=20, email_list=["a", "b"]),
            dict(id="two", daily_limit=20, email_list=["a"]),
        ]
        self.assertEqual(ceiling(accounts, campaigns), 40)
        self.assertEqual(ceiling({"a": 20}, campaigns), 20)
        self.assertEqual(ceiling(accounts, []), 0)
        self.assertIsNone(ceiling(accounts, [dict(campaigns[0], daily_limit=None)]))

    def test_inactive_history_missing_and_overlap(self):
        boxes = [dict(email=k, status=1, daily_limit=20) for k in ("a", "b")]
        camps = [
            dict(
                id=str(i),
                daily_limit=25,
                status=status,
                email_list=addresses,
                name="test",
            )
            for i, (status, addresses) in enumerate(
                [(1, ["a", "missing"]), (1, ["a"]), (2, ["b"])]
            )
        ]
        stats = [dict(campaign_id="2", campaign_name="test", emails_sent_count=10)]
        rows, detail = mail_board(boxes, camps, stats, lambda key, n: "studio")
        out = {x["name"]: x["observed"] for x in rows}
        self.assertEqual(out["shared"], 1)
        self.assertEqual(out["mail_cap"], 40)
        self.assertEqual(out["campaign_cap"], 20)
        self.assertEqual(out["mail_studio"], 10)
        self.assertEqual(detail[1]["groups"], [])
        with self.assertRaises(ValueError):
            mail_board(boxes * 2, camps, stats, lambda k, n: "studio")


class InventoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Ledger(Path(tmp.name) / "app.sqlite")
        self.db.set_policy(example("mandate"))
        self.t = 1810000000
        self.r = dict(row("credits", 18, "reveals"), stamp=self.t, ttl=600, grant=5)
        self.e = example("discovery")
        self.e["options"]["develop"]["resources"] = {"credits": 3}
        self.e["options"]["audit"]["resources"] = {"credits": 3}

    def queue(self, key="a"):
        self.db.queue(dict(self.e, id=key))

    def run_once(self, **changes):
        return step(self.db, Mock(**changes), lambda: self.t)

    def load(self):
        return publish(self.db, [self.r], self.t)

    def test_grant_cannot_exceed_stock(self):
        for r in [
            dict(self.r, grant=19),
            dict(self.r, observed=None),
            dict(self.r, grant=True),
            dict(self.r, raw="x"),
            dict(self.r, note="a@b"),
            dict(self.r, stamp=self.t + 1),
        ]:
            with self.assertRaises(ValueError):
                publish(self.db, [r], self.t)

    def test_cross_option_constraint(self):
        self.load()
        self.queue()
        with self.assertRaises(ValueError):
            self.run_once(allocation={"develop": 1, "audit": 1})
        self.assertFalse(self.db.snapshot()["reservations"])

    def test_persistent_hold(self):
        self.load()
        self.queue()
        self.run_once()
        self.load()
        self.queue("b")
        with self.assertRaises(ValueError):
            self.run_once()
        self.db.release("a")
        self.db.retry("b")
        self.assertEqual(self.run_once()["resource_holds"], {"credits": 3})
        self.db.resolve("b", "test", 1, 1, "simulated")
        self.assertFalse(self.db.snapshot()["reservations"])

    def test_unobserved_closed(self):
        self.queue()
        with self.assertRaises(ValueError):
            self.run_once()

    def test_stale_closed(self):
        self.load()
        self.queue()
        self.t += 600
        with self.db.db() as c:
            self.assertEqual(current(c, self.t)["rows"]["credits"]["free"], 0)
        with self.assertRaises(ValueError):
            self.run_once()

    def test_refresh_during_decision(self):
        self.load()
        self.queue()

        def brain(seat, prompt):
            if "You steward" in prompt:
                self.load()
            return Mock()(seat, prompt)

        with self.assertRaises(RuntimeError):
            step(self.db, brain, lambda: self.t)
        self.assertFalse(self.db.snapshot()["decisions"])

    def test_versioned_trial_and_rollback(self):
        with self.db.db() as c:
            evolution.control(c, "on")
        self.load()
        self.queue()
        a = self.run_once(next_method="challenge")
        self.assertEqual(a["next_revision"], 1)
        self.db.release("a")
        self.queue("b")
        b = self.run_once(next_method="change_permissions")
        self.assertEqual(b["event"]["method"]["method"], "challenge")
        self.assertEqual(b["event"]["method"]["hypothesis"], a["decision"]["amendment"])
        self.assertIsNone(b["next_revision"])
        self.assertEqual(self.db.snapshot()["version"], 1)
        with self.db.db() as c:
            evolution.control(c, "rollback")
            self.assertFalse(evolution.state(c)["enabled"])
            self.assertEqual(evolution.state(c)["version"], 0)
        self.assertEqual(len(self.db.snapshot()["revisions"]), 1)

    def test_disabled_cannot_self_enable(self):
        self.load()
        self.queue()
        self.run_once(next_method="customer")
        self.assertFalse(self.db.snapshot()["revisions"])

    def test_deltas_and_cycle_changes(self):
        self.load()
        self.t += 10
        self.r.update(stamp=self.t, observed=17)
        self.load()
        with self.db.db() as c:
            self.assertEqual(current(c, self.t)["rows"]["credits"]["change"], -1)
        self.t += 10
        self.r.update(stamp=self.t, observed=33, reset="updated")
        self.load()
        with self.db.db() as c:
            self.assertNotIn("change", current(c, self.t)["rows"]["credits"])

    def test_one_snapshot_is_one_boundary(self):
        self.load()
        self.queue()
        self.run_once()
        publish(self.db, [dict(self.r, name="other")], self.t)
        self.assertEqual(
            self.db.snapshot()["inventory"]["orphan_holds"], {"credits": 3}
        )
        self.load()
        self.assertEqual(self.db.snapshot()["inventory"]["rows"]["credits"]["held"], 3)

    def test_no_implicit_rights(self):
        self.r["grant"] = 0
        self.load()
        self.queue()
        with self.assertRaises(ValueError):
            self.run_once()

    def test_inventory_only_contains_metadata(self):
        self.load()
        self.queue()
        brain = Mock()
        step(self.db, brain, lambda: self.t)
        for _, prompt in brain.prompts:
            self.assertIn('"free":5', prompt)
            self.assertNotIn("private.json", prompt)
