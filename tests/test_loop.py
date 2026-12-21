import tempfile
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from civ.loop import Loop, scenarios
from civ import commons, market, inventory
from civ.store import Ledger
from civ.worker import step
from tests.test_city import example
from tests import test_market as fixtures


class FeedbackTests(unittest.TestCase):
    def test_marginal_and_expiry(self):
        with (
            patch("subprocess.Popen", side_effect=AssertionError),
            patch("socket.socket", side_effect=AssertionError),
        ):
            result = Loop().run()
        r = result["requests"][0]
        self.assertEqual((r["paid"], r["ready"], r["expires"]), (6, 8, 15))
        by_day = {x["day"]: x for x in result["days"]}
        for i, n in [(6, 6), (7, 6), (8, 10), (14, 10), (15, 6)]:
            self.assertEqual(by_day[i]["grants"]["contacts"], n)
        self.assertEqual(
            result["net"],
            sum(v["net"] for v in result["firms"].values()) - result["shared_cost"],
        )
        self.assertEqual(r["matched_net"], 322)
        self.assertGreater(r["matched_net"], 0)
        self.assertLess(result["requests"][1]["matched_net"], 0)
        self.assertEqual(result["shared_cost"], 48)

    def test_approval_and_delivery_are_distinct(self):
        auto_off = [dict(day=1, auto=False)]
        self.assertEqual(Loop(changes=auto_off).run()["shared_cost"], 0)
        approve = auto_off + [dict(day=6, approve=1)]
        r = Loop(changes=approve).run()
        self.assertEqual(r["shared_cost"], 24)
        failed = Loop(changes=approve, provision=False).run()
        self.assertEqual(failed["requests"][0]["state"], "failed")
        self.assertTrue(all(x["supply"]["contacts"] == 6 for x in failed["days"]))
        self.assertEqual(failed["shared_cost"], 24)
        with self.assertRaises(ValueError):
            Loop(changes=[dict(day=1, approve=42)]).run()

    def test_owner_change_no_cash_invention(self):
        r = Loop(
            changes=[
                dict(day=1, goal="conserve"),
                dict(day=4, add_cash=500, daily_spend=800, expansion=900),
            ]
        ).run()
        self.assertEqual((r["net"], r["cash"], r["days"][4]["investable"]), (0, 680, 0))
        r = Loop(
            changes=[
                dict(day=4, goal="revenue"),
                dict(day=8, goal="conserve", daily_spend=0, human_minutes=0),
                dict(day=10, goal="profit", contacts=2, daily_spend=100),
            ]
        ).run()
        self.assertTrue(all(x["offers"] == 0 for x in r["days"][7:9]))
        self.assertTrue(all(x["offers"] <= 2 for x in r["days"][9:]))
        self.assertEqual(r["days"][3]["goal"], "revenue")
        self.assertTrue(any(x["offers"] for x in r["days"][9:]))
        for invalid in [
            dict(day=2, goal="no limits"),
            dict(day=1, spend=10),
            dict(day=2, add_cash=True),
            dict(day=5, reinvest=101),
        ]:
            with self.assertRaises(ValueError):
                Loop(changes=[invalid]).run()

    def test_caps_bind_actual_usage(self):
        for name, x in scenarios().items():
            r = Loop(**x).run()
            for d in r["days"]:
                self.assertLessEqual(d["offers"], d["grants"]["contacts"], name)
                self.assertLessEqual(d["grants"]["contacts"], d["supply"]["contacts"])
                self.assertLessEqual(
                    d["grants"]["contacts"], d["authorization"]["contacts"]
                )
                self.assertEqual(d["net"], d["cash"] - d["capital"])
            if "Delivery" in name:
                self.assertEqual(r["requests"][0]["resource"], "deliveries")
            if "protect" in name:
                self.assertEqual(r["shared_cost"], 0)


class CommonsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Ledger(Path(tmp.name) / "test.sqlite")
        self.db.set_policy(example("mandate"))
        market.control(self.db, True)
        self.now = 1797840000

    def trade(self, x=None):
        self.now += 86400
        self.assertTrue(commons.pulse(self.db, self.now, 86400))
        return step(self.db, fixtures.ExchangeMock(commons=x), clock=lambda: self.now)

    def test_question_gets_history_and_owner_response(self):
        first = self.trade()
        self.db.resolve(first["event"]["id"], "sample", 100, 10, "fictional")
        q = dict(
            kind="ask",
            owner=True,
            body="Can we connect a read-only tariff archive for the cost model?",
            basis="Unverified rates",
        )
        self.trade(q)
        b = self.db.snapshot()["commons"]
        self.assertEqual(len(b["open"]), 1)
        self.assertIn("Reported net USD 90", b["open"][0]["matches"][0]["excerpt"])
        reply = dict(
            kind="note",
            body="Use the tariff table from June.",
            basis="Operator sample",
            parent=b["open"][0]["id"],
        )
        self.trade(reply)
        self.assertTrue(self.db.snapshot()["commons"]["open"])
        ref = commons.publish(self.db, reply, self.now)
        self.assertEqual(commons.publish(self.db, reply, self.now), ref)
        ctx = self.trade()["event"]["exchange"]["commons"]
        self.assertFalse(ctx["open"])
        self.assertEqual(ctx["recent"][0]["author"], "owner")
        self.assertEqual(self.db.snapshot()["policy"], example("mandate"))

    def test_rejects_sensitive_notes_and_searches_history(self):
        q = dict(kind="note", body="api_key=sampleCredential", basis="test")
        with self.assertRaises(ValueError):
            commons.publish(self.db, q, self.now)
        r = self.trade(q)
        self.assertNotIn("sampleCredential", json.dumps(r))
        inventory.publish(
            self.db,
            [
                dict(
                    name="inbox", stamp=self.now, ttl=600, unit="mailboxes", observed=12
                )
            ],
            self.now,
        )
        with self.db.db() as c:
            self.assertIn("12 mailboxes", commons.research(c, "inbox")[0]["excerpt"])

    def test_research_before_award_and_atomic_import(self):
        data = [
            dict(
                kind="note", body="Freight variance was 17 percent", basis="Sample 2021"
            ),
            *[
                dict(kind="note", body=f"Other observations {i}", basis="Sample")
                for i in range(7)
            ],
        ]
        with self.assertRaises(ValueError):
            commons.publish(self.db, [data[0], {}], self.now)
        self.assertEqual(self.db.snapshot()["commons"]["recent"], [])
        self.assertEqual(len(commons.publish(self.db, data, self.now)), 8)
        brain = fixtures.ExchangeMock(
            commons=dict(
                kind="ask", body="Historic freight variance?", basis="Compare sample"
            )
        )
        self.assertTrue(commons.pulse(self.db, self.now, 86400))
        record = step(self.db, brain, clock=lambda: self.now)
        self.assertIn("17 percent", record["board"][1]["archive"][0]["excerpt"])
        self.assertIn("17 percent", brain.prompts[-1])
        self.assertFalse(any("17 percent" in p for p in brain.prompts[:-1]))
