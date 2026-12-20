import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from civ import cadence, fleet, meters, watch
from civ.store import Ledger
from civ.worker import step
from civ.commons import pulse
from tests.test_city import example, Mock


class CadenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Ledger(Path(tmp.name) / "app.sqlite")
        self.db.set_policy(example("mandate"))
        self.day = 1797811200  # Monday UTC
        self.now = self.day + 8 * 3600
        self.reset = self.day + 7 * 86400
        self.left = 90
        self.budget()
        fleet.path(self.db).write_text(
            json.dumps(
                [dict(provider=s, alias=s) for s in ["codex", "claude", "gemini"]]
            )
        )
        self.read()

    def budget(self, **changes):
        cadence.configure(self.db, cadence.PRESETS["balanced"] | changes, self.now)

    def read(self):
        def probe(p):
            return p["alias"], dict(
                stamp=self.now,
                plan="test",
                blocked=False,
                windows=[meters.window("week", self.left, self.reset)],
            )

        with patch("civ.fleet.time.time", return_value=self.now):
            return fleet.refresh(self.db, probe)

    def queue(self, name="example"):
        self.db.queue(dict(example("discovery"), id=name))

    def step(self, **changes):
        return step(self.db, Mock(**changes), clock=lambda: self.now)

    def status(self):
        with self.db.db() as c:
            return cadence.summary(c, self.now, self.db.current(c)[1])

    def test_weekly_stops_and_reset(self):
        self.budget(week=1)
        self.queue()
        self.step()
        self.now += 86400
        self.read()
        self.queue("next")
        self.assertIsNone(self.step())
        self.assertEqual(self.status()["remaining"], 0)
        self.now += 6 * 86400
        self.reset += 7 * 86400
        self.read()
        self.assertIsNotNone(self.step())

    def test_existing_usage_not_reset_by_changing_budget(self):
        self.queue()
        self.step()
        self.budget(day=1)
        self.queue("next")
        self.assertIsNone(self.step())
        self.assertEqual(self.status()["today"], 4)

    def test_reading_over_limit_blocks_calls(self):
        self.queue()
        self.step()
        self.now += 90
        self.left = 79
        snap = self.read()
        self.assertEqual(snap["ready"], 0)
        self.assertEqual(snap["profiles"][0]["windows"][0]["draw"], 11)
        self.left = 65
        snap = self.read()
        self.assertEqual(snap["profiles"][0]["windows"][0]["draw"], 11)
        self.queue("next")
        self.assertIsNone(self.step())
        self.now = self.reset + 1
        self.reset += 7 * 86400
        self.left = 98
        self.assertEqual(self.read()["ready"], 3)

    def test_idle_usage_not_debited_and_reserve_blocks(self):
        self.now += 30
        self.left = 50
        snap = self.read()
        self.assertEqual(snap["ready"], 0)
        self.assertEqual(snap["profiles"][0]["windows"][0]["draw"], 0)
        self.queue()
        self.assertIsNone(self.step())
        self.assertEqual(self.status()["today"], 0)

    def test_pause_and_lowering_invalidate_lease(self):
        self.queue()
        job = self.db.claim(self.now)
        self.db.charge(job, "codex", self.now)
        self.budget(day=0)
        with self.assertRaises(RuntimeError):
            self.db.charge(job, "claude", self.now)
        self.db.pause(True)
        self.budget()
        self.assertTrue(self.db.snapshot()["paused"])
        self.assertEqual(self.status()["today"], 1)

    def test_two_reserved_slots_after_exploration(self):
        self.assertFalse(pulse(self.db, self.now - 1, 3600))
        self.assertTrue(pulse(self.db, self.now, 3600))
        self.step(allocation={"internal": 1})
        self.assertFalse(pulse(self.db, self.now + 8 * 3600, 3600))
        self.assertEqual(self.status()["remaining"], 8)
        self.queue()
        self.step()
        cadence.notice(self.db, "mail", "nonurgent signal", self.now)
        self.assertIsNone(self.step())
        cadence.notice(self.db, "important", "urgent signal", self.now, urgent=True)
        self.assertEqual(self.step(allocation={})["event"]["signal"], "urgent signal")
        self.assertEqual(self.status()["remaining"], 0)

    def test_tight_day_skips_exploration(self):
        self.budget(day=2)
        self.assertFalse(pulse(self.db, self.now, 3600))
        self.queue()
        self.assertIsNotNone(self.step())

    def test_blocker_backoff_and_priority(self):
        for k in ("a", "b"):
            self.queue(k)
            self.step(next="wait for signed agreement")
        self.now += 86400
        self.assertFalse(pulse(self.db, self.now, 3600))
        self.assertEqual(self.status()["reason"], "repeated wake condition")
        self.read()
        self.queue("c")
        self.assertIsNotNone(self.step())

    def test_signal_only_mode_blocks_old_pulse(self):
        self.assertTrue(pulse(self.db, self.now, 3600))
        self.budget(explore=False)
        self.assertIsNone(self.step())
        self.queue()
        self.assertEqual(self.step()["event"]["id"], "example")

    def test_no_model_calls_for_baseline_or_flat_counts(self):
        self.budget(explore=False)

        def unexpected():
            self.fail("dispatch while idle")

        for delta in (0, 60, 960):
            watch.tick(
                self.db,
                unexpected,
                unexpected,
                lambda: {"opportunities": 5},
                clock=lambda: self.now + delta,
            )
        self.assertEqual(self.db.snapshot()["events"], [])
        self.assertTrue(
            watch.observe(self.db, "mail", dict(opportunities=6), self.now + 1000)
        )
        self.assertFalse(
            watch.observe(self.db, "mail", dict(opportunities=7), self.now + 1100)
        )
        self.assertEqual(len(self.db.snapshot()["events"]), 1)
        self.assertEqual(self.status()["lane"], "explore")
        self.now += 1200
        self.assertEqual(self.status()["lane"], "urgent")

    def test_monitor_and_charge_sleep_when_paused(self):
        self.db.pause(True)

        def unexpected():
            self.fail("must not poll")

        self.assertEqual(
            watch.tick(
                self.db, unexpected, unexpected, unexpected, clock=lambda: self.now
            ),
            "paused",
        )

    def test_settlement_wakes_once(self):
        watch.review(self.db, self.now)
        self.queue()
        self.step()
        self.db.resolve("example", "r", 100, 10, "test receipt")
        watch.review(self.db, self.now)
        watch.review(self.db, self.now)
        self.assertEqual(self.status()["lane"], "urgent")
        self.assertEqual(len(self.db.snapshot()["events"]), 2)

    def test_unavailable_pool_member_holds_its_pool_only(self):
        file = fleet.path(self.db)
        profiles = json.loads(file.read_text())
        profiles.append(
            dict(
                alias="other",
                provider="codex",
                pool="codex",
                directory="/nonexistent/invalid",
            )
        )
        file.write_text(json.dumps(profiles))
        snap = self.read()
        self.assertEqual(snap["ready"], 2)
        self.assertEqual(snap["profiles"][0]["issue"], "shared pool meter unavailable")
        self.queue()
        self.assertIsNone(self.step())

    def test_reset_announced_after_first_use(self):
        reset = self.reset
        self.reset = None
        self.read()
        self.queue()
        self.step()
        self.reset = reset
        self.left = 75
        self.assertEqual(self.read()["ready"], 0)
        self.now = reset + 1
        self.reset += 7 * 86400
        self.left = 100
        self.assertEqual(self.read()["ready"], 3)

    def test_watch_round_and_post_meter(self):
        self.queue()
        calls = []

        def after():
            calls.append("meter")
            self.left -= 11
            self.read()

        def execute(db, clock):
            return step(db, Mock(), clock=clock)

        def tick():
            return watch.tick(
                self.db,
                lambda: calls.append("inventory"),
                after,
                clock=lambda: self.now,
                run=execute,
            )

        self.assertEqual(tick(), "decision completed")
        self.assertEqual(calls, ["inventory", "meter"])
        self.queue("next")
        self.now += 1
        self.assertEqual(tick(), "waiting for limits or review")
        self.assertEqual(tick(), "cooldown")
        self.assertEqual(self.status()["today"], 4)
