import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from civ import allocation as alloc, inventory, market
from civ.commons import pulse
from civ.store import Ledger
from civ.worker import step
from tests.test_city import example
from tests import test_market as fixtures


class AllocationTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.db = Ledger(Path(d.name) / "local.sqlite")
        self.p = example("mandate")
        self.db.set_policy(self.p)
        market.control(self.db, True)
        self.now = 1797840000

    def run_trade(self, **kw):
        self.now += 3601
        self.assertTrue(pulse(self.db, self.now, 3600))
        return step(self.db, fixtures.ExchangeMock(**kw), clock=lambda: self.now)

    def plan(self, snap=None):
        with self.db.db() as c:
            return alloc.plan(c, dict(id="example"), snap, {}, self.p, 0, self.now)

    def summary(self):
        with self.db.db() as c:
            return alloc.summary(c, self.now)

    def grant(self):
        inventory.publish(
            self.db,
            [
                dict(
                    name=k,
                    unit="credits",
                    stamp=self.now,
                    observed=n,
                    grant=n,
                    ttl=86400,
                )
                for k, n in [("alpha", 20), ("beta", 4)]
            ],
            now=self.now,
        )

    def test_evidence_moves_role_not_all_work(self):
        initial = self.plan()
        self.assertEqual(initial["alternatives"], 81)
        self.assertNotEqual(initial["seats"][0], initial["seats"][-1])
        new = next(s for s in ("claude", "codex", "gemini") if s != initial["seats"][0])
        with self.db.db() as c:
            for i in range(6):
                value = c.execute(
                    """INSERT INTO allocations(event,lease,slot,stamp,resource,task,units,mode,state)
                 VALUES(?,?,?,?,?,'found',1,'fixed','complete')""",
                    (str(i), str(i), "0", self.now, alloc.model(new)),
                ).lastrowid
                c.execute(
                    "INSERT INTO assessments VALUES(?,100,'owner test',?)",
                    (value, self.now),
                )
        self.assertEqual(self.plan()["seats"][0], new)
        with patch.dict(alloc.MODELS, {new: "future-version"}):
            self.assertEqual(self.plan()["seats"][0], initial["seats"][0])
        self.now += 91 * 86400
        self.assertEqual(self.plan()["seats"], initial["seats"])

    def test_routing_stays_under_caps_and_counts_each_blocker_once(self):
        self.p["daily_per_seat"] = 1
        self.assertIsNone(self.plan())
        self.assertIsNone(self.plan())
        self.assertEqual(self.summary()["pressure"][0]["events"], 1)
        self.assertEqual(self.summary()["pressure"][0]["units"], 4)

    def test_two_subscriptions_prefer_earlier_replenishment(self):
        def account(k, reset):
            return dict(
                provider="codex",
                alias=k,
                pool=k,
                pool_cap=None,
                headroom=20,
                reserve=50,
                pool_calls=0,
                calls=0,
                windows=[
                    dict(
                        name="weekly",
                        applies=True,
                        reset=reset,
                        left=70,
                        draw=1,
                        allowance=5,
                    )
                ],
            )

        rows = [account("a", self.now + 86400), account("b", self.now + 60)]
        snap = dict(profiles=rows)
        self.assertEqual(self.plan(snap)["routes"], {"codex": "b"})
        rows[1]["issue"] = "at reserve"
        self.assertEqual(self.plan(snap)["routes"], {"codex": "a"})
        rows[0]["pool_cap"] = 3
        self.assertIsNone(self.plan(snap))

    def test_full_path_metered(self):
        fixtures.MarketTests.metered(self)
        self.assertTrue(pulse(self.db, self.now, 3600))
        r = step(self.db, fixtures.ExchangeMock(), clock=lambda: self.now)
        self.assertEqual(set(r["routes"]), {"codex", "claude"})
        self.assertNotIn("gemini", r["routing"]["seats"])
        self.assertEqual(sum(x["attempts"] for x in self.db.snapshot()["calls"]), 4)
        rows = self.summary()["recent"]
        self.assertEqual(len(rows), 5)
        self.assertTrue(
            all(
                x["seconds"] is not None and x["instance"]
                for x in rows
                if x["slot"].isdigit()
            )
        )
        self.assertEqual(len(self.summary()["pressure"]), 1)
        self.assertIn("covered", self.summary()["pressure"][0]["reason"])
        self.assertTrue(self.summary()["latest"])

    def test_paper_substitution_scored_and_review_changes_choice(self):
        self.grant()
        ask = dict(purpose="research", substitutes=dict(alpha=2, beta=2))
        first = self.run_trade(**ask)
        self.assertEqual(first["resource_holds"], {"alpha": 2})
        r = next(x for x in self.summary()["recent"] if x["resource"] == "stock:alpha")
        with patch("time.time", return_value=self.now):
            alloc.review(self.db, r["id"], 0, "poor coverage")
        self.db.release(first["event"]["id"])
        second = self.run_trade(**ask)
        self.assertEqual(second["resource_holds"], {"beta": 2})
        self.assertEqual(second["routing"]["mode"], "explore")
        self.assertFalse(self.db.snapshot()["receipts"])

    def test_no_grant_no_substitution_and_shared_requests(self):
        self.grant()
        details = dict(
            resource="stock:alpha",
            change="swap",
            low=-10,
            base=50,
            high=200,
            measure="Compare with unassisted baseline",
        )
        t = fixtures.ASK | dict(category="data", comparison=details)
        r = self.run_trade(winner=0, substitutes=dict(alpha=30, beta=8), request=t)
        self.assertFalse(r["resource_holds"])
        self.assertEqual(len(self.summary()["pressure"]), 2)
        self.assertEqual(self.db.snapshot()["exchange"]["requests"][0]["firm"], "all")
        self.run_trade(winner=0, request=t)
        self.assertEqual(len(self.db.snapshot()["exchange"]["requests"]), 1)
        k = r["event"]["id"]
        with self.assertRaises(ValueError):
            alloc.evaluate(self.db, k, 45, 30, "test")
        market.review(self.db, k, "investigate", "trial manually")
        alloc.evaluate(self.db, k, 45, 30, "observed matched cohort")
        self.assertEqual(self.summary()["trials"][0]["incremental_net"], 15)
        self.assertEqual(self.summary()["trials"][0]["vs_projection"], -5)
        self.assertFalse(self.db.snapshot()["receipts"])
        self.assertEqual(self.db.snapshot()["outstanding"], [0, 0])
        self.assertEqual(
            self.run_trade()["event"]["exchange"]["evidence"]["trials"][0][
                "incremental_net"
            ],
            15,
        )
        with self.assertRaises(ValueError):
            market.check_request(t | dict(comparison=details | dict(high=0)))

    def test_economic_feedback_is_shared_only(self):
        r = self.run_trade()
        self.assertTrue(all(s["settled"] == 0 for s in self.summary()["performance"]))
        self.db.resolve(r["event"]["id"], "receipt", 80, 120, "direct costs")
        info = self.db.snapshot()
        self.assertEqual(
            sum(x["reported_net"] or 0 for x in info["exchange"]["firms"]), -40
        )
        team = next(
            s
            for s in self.summary()["performance"]
            if s["resource"].startswith("team:")
        )
        self.assertEqual(team["settled"], 1)
        self.assertLess(team["quality"], 0.5)
        self.assertEqual(len(info["receipts"]), 1)

    def test_bad_decision_does_not_train_or_grant(self):
        with self.assertRaises(ValueError):
            self.run_trade(cash=100)
        self.assertTrue(
            all(r["state"] == "incomplete" for r in self.summary()["recent"])
        )
        self.assertFalse(self.summary()["performance"])
        self.assertFalse(self.db.snapshot()["reservations"])

    def test_local_review_has_no_execution_authority(self):
        from civ import review

        self.run_trade(request=fixtures.ASK)
        with (
            patch("builtins.print"),
            patch("builtins.input", side_effect=["1", "i", "test alternative"]),
        ):
            review.menu(self.db)
        with (
            patch("builtins.print"),
            patch("builtins.input", side_effect=["1", "80", "95", "comparison"]),
        ):
            review.menu(self.db)
        self.assertEqual(self.summary()["trials"][0]["incremental_net"], -15)
        self.assertFalse(self.db.snapshot()["receipts"])
        self.assertEqual(self.db.snapshot()["policy"], self.p)
