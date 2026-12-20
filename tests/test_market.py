"""Offline exchange. No subscriptions, mail, network or real receipts."""

import tempfile
import json
from unittest.mock import patch
import unittest
from pathlib import Path

from civ import market, inventory, cadence, fleet, meters, watch
from civ.commons import pulse
from civ.worker import step
from civ.store import Ledger
from tests.test_city import example, Mock

ASK = dict(
    category="inboxes",
    quantity=2,
    max_usd=30,
    term="one month",
    basis="Hypothesis, contribution exceeds $30",
    alternative="Share idle stock",
    stop="Cancel by day 30",
)


class ExchangeMock:
    def __init__(self, winner=2, request=None, **bid):
        self.winner = winner
        self.request = request
        self.bid = bid
        self.prompts = []

    def __call__(self, seat, prompt):
        self.prompts.append(prompt)
        if "Clear the market." in prompt:
            return dict(
                winner=self.winner,
                use=[2, 3],
                request=self.request,
                forecast=200,
                case="test a sale",
                work="Example cost model",
                next="buyer validation",
                stop="no buyer",
                lesson="compare",
                amendment="test method",
                next_method="reuse",
            )
        blind = "Start a new business independently" in prompt
        key = (
            "foundry"
            if blind
            else ("validation" if "Match a published need" in prompt else "studio")
        )
        b = dict(
            firm=key,
            venture=key.title(),
            action="run",
            case="test",
            offer="Research",
            need="Buyers",
            stop="no demand",
        )
        if key == "studio":
            b.update(self.bid)
        return b


class MarketTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.db = Ledger(Path(d.name) / "example.sqlite")
        self.db.set_policy(example("mandate"))
        market.control(self.db, True)
        self.now = 1797840000

    def run_trade(self, brain=None):
        self.now += 3601
        self.assertTrue(pulse(self.db, self.now, 3600))
        return step(self.db, brain or ExchangeMock(), clock=lambda: self.now)

    def book(self):
        return self.db.snapshot()["exchange"]

    def test_empty_start_settle_collaborate_and_reinvest(self):
        result = self.run_trade()
        self.assertEqual(result["arm"], "market")
        self.assertEqual(len(self.book()["firms"]), 3)
        f = {x["id"]: x for x in self.book()["firms"]}
        self.assertEqual(f["validation"]["contributions"], 1)
        self.assertEqual(f["studio"]["collaborators"], ["validation"])
        self.assertIsNone(f["studio"]["reported_net"])
        self.db.resolve(result["event"]["id"], "fake-proof", 120, 25, "fixture")
        b = ExchangeMock(partner="validation")
        result = self.run_trade(b)
        self.assertEqual(result["event"]["exchange"]["leader"], "studio")
        self.assertEqual(sum(f["reported_net"] or 0 for f in self.book()["firms"]), 95)
        self.assertEqual(len(b.prompts), 4)
        blind = next(p for p in b.prompts if "Start a new business independently" in p)
        self.assertNotIn("Example cost model", blind)
        self.assertTrue(any("Example cost model" in p for p in b.prompts))
        self.assertEqual(len(self.db.snapshot()["decisions"]), 2)

    def test_zero_resource_bid_with_request(self):
        r = self.run_trade(ExchangeMock(request=ASK))
        self.assertEqual(self.db.snapshot()["outstanding"], [0, 0])
        self.assertEqual(self.book()["requests"][0]["state"], "pending")
        with self.assertRaises(ValueError):
            market.review(self.db, r["event"]["id"], "approved", "spend")
        market.review(self.db, r["event"]["id"], "investigate", "verify first")
        self.assertIn(
            "verify first", self.run_trade()["event"]["exchange"]["news"][0]["body"]
        )
        self.assertEqual(self.db.snapshot()["policy"]["cash"], 0)

    def test_rejects_invalid_award_and_overspend(self):
        for changes in (
            dict(cash=3),
            dict(resources={"lead": 1}),
            dict(request=ASK | {"max_usd": -1}),
        ):
            with self.assertRaises(ValueError):
                self.run_trade(ExchangeMock(**changes))
        self.assertFalse(self.book()["firms"])
        self.assertFalse(self.book()["requests"])
        self.assertEqual(sum(r["attempts"] for r in self.db.snapshot()["calls"]), 12)

    def test_limited_grants_and_release(self):
        inventory.publish(
            self.db,
            [
                dict(
                    name="lead",
                    observed=8,
                    grant=2,
                    unit="credits",
                    stamp=self.now,
                    ttl=25000,
                )
            ],
            now=self.now,
        )
        r = self.run_trade(ExchangeMock(resources={"lead": 2}))
        self.assertEqual(r["resource_holds"], {"lead": 2})
        with self.assertRaises(ValueError):
            self.run_trade(ExchangeMock(action="close"))
        self.db.release(r["event"]["id"])
        self.run_trade(ExchangeMock(action="close"))
        self.assertEqual(
            next(f["status"] for f in self.book()["firms"] if f["id"] == "studio"),
            "closed",
        )

    def test_pivot_merge_and_owner_protection(self):
        market.list_business(self.db, "legacy", "Legacy", "sales", "testing")
        self.run_trade()
        self.run_trade(ExchangeMock(action="pivot", venture="New studio"))
        self.run_trade(ExchangeMock(action="merge", partner="validation"))
        f = next(f for f in self.book()["firms"] if f["id"] == "studio")
        self.assertEqual(
            (f["status"], f["name"], f["successor"]),
            ("merged", "New studio", "validation"),
        )
        with self.assertRaises(ValueError):
            market.proposal(
                dict(
                    firm="legacy",
                    venture="Legacy",
                    action="close",
                    case="exit",
                    offer="x",
                    need="y",
                    stop="z",
                ),
                {"legacy": {"founder": "owner"}},
            )

    def metered(self):
        cadence.configure(self.db, cadence.PRESETS["balanced"], self.now)
        fleet.path(self.db).write_text(
            json.dumps(
                [dict(provider=k, alias=k) for k in ("codex", "gemini", "claude")]
            )
        )
        with patch("civ.fleet.time.time", return_value=self.now):
            fleet.refresh(
                self.db,
                lambda p: (
                    p["alias"],
                    dict(
                        stamp=self.now,
                        plan="fixture",
                        blocked=False,
                        windows=[
                            meters.window(
                                "week",
                                10 if p["provider"] == "gemini" else 80,
                                self.now + 86400,
                            )
                        ],
                    ),
                ),
            )

    def test_news_wakes_once_with_one_pool_at_reserve(self):
        self.metered()
        market.publish(self.db, "all", "Fixture market signal")
        ticks = []

        def execute(db, clock):
            ticks.append(step(db, ExchangeMock(), clock=clock))
            return ticks[-1]

        def tick():
            return watch.tick(
                self.db, lambda: None, lambda: None, run=execute, clock=lambda: self.now
            )

        self.assertEqual(tick(), "decision completed")
        self.assertEqual(tick(), "waiting for evidence")
        self.assertEqual(len(ticks), 1)
        self.assertEqual(set(ticks[0]["routes"]), {"claude", "codex"})
        self.assertEqual(self.db.snapshot()["calls"][0]["attempts"], 2)
        self.assertEqual(
            ticks[0]["event"]["exchange"]["news"][0]["body"], "Fixture market signal"
        )

    def test_signal_has_no_priority_for_legacy_firm(self):
        market.list_business(self.db, "old", "Old desk", "sales", "receipts")
        self.metered()
        cadence.notice(self.db, "sample", "sales changed", self.now, urgent=True)
        r = step(self.db, ExchangeMock(winner=1), clock=lambda: self.now)
        self.assertEqual(r["decision"]["venture"], "Foundry")
        self.assertEqual(r["decision"]["allocation"], {"bid1": 1})

    def test_pause_disable_owner_work(self):
        self.db.pause(True)
        self.assertFalse(pulse(self.db, self.now, 3600))
        self.db.pause(False)
        self.db.queue(example("discovery"))
        self.assertEqual(
            step(self.db, Mock(), clock=lambda: self.now)["arm"], "civilization"
        )
        market.control(self.db, False)
        self.assertIsNone(self.book())
        self.assertEqual(self.run_trade(Mock(allocation={}))["arm"], "civilization")

    def test_unavailable_provider_and_single_profile_cap(self):
        from civ import allocation

        p = example("mandate")
        with self.db.db() as c:
            plan = allocation.plan(
                c, {"id": "fixture"}, None, {"claude": 6, "gemini": 6}, p, 0, self.now
            )
            self.assertEqual(plan["seats"], ["codex"] * 4)
            self.assertIsNone(
                allocation.plan(
                    c,
                    {"id": "fixture"},
                    None,
                    {"claude": 6, "gemini": 6, "codex": 3},
                    p,
                    0,
                    self.now,
                )
            )

    def test_legacy_blocker_does_not_stop_exchange(self):
        for k in ("one", "two"):
            self.db.queue(dict(example("discovery"), id=k))
            step(self.db, Mock(next="waiting on stripe access"), clock=lambda: self.now)
        with self.db.db() as c:
            self.assertEqual(cadence.initiative(c, self.now)[1], "daily exploration")
