import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from civ.arena import scenario
from civ.commons import pulse, search
from civ.council import ARMS, costs, deliberate, validate
from civ.models import SEATS, clean_env, parse
from civ.store import Ledger
from civ.worker import step

ROOT = Path(__file__).resolve().parents[1]


def example(name):
    return json.loads((ROOT / "examples" / f"{name}.json").read_text())


class Mock:
    def __init__(self, **overrides):
        self.prompts = []
        self.final = overrides

    def __call__(self, seat, prompt):
        self.prompts.append((seat, prompt))
        allocation = {"develop": 1} if '"develop":' in prompt else {}
        if "You steward this round" in prompt:
            result = dict(
                allocation=allocation,
                venture="Reconciliation",
                case="prioritize paid",
                forecast=50,
                use=[1, 2],
                work="Reconcile invoices",
                stop="No balance due",
                lesson="Check for unpaid invoices",
                next="Wait for request",
                amendment="Try blinded scoring",
            )
            result.update(self.final)
            return result
        if "Direct a swarm" in prompt:
            return dict(first="one", second="two", strategy="split")
        return dict(
            allocation=allocation,
            venture="Studio",
            case="collect",
            offer="Reusable checklist",
            need="Licensed installer",
            stop="No match",
        )


class CouncilTests(unittest.TestCase):
    def test_information_flows(self):
        for arm in ARMS:
            b = Mock()
            result = deliberate(example("discovery"), b, arm)
            seats = [s for s, p in b.prompts]
            self.assertEqual(len(seats), 4)
            self.assertEqual(seats.count("codex"), 4 if arm == "solo" else 2)
            self.assertIn("Reusable checklist", b.prompts[-1][1])
            if arm == "civilization":
                self.assertEqual(set(seats), set(SEATS))
                self.assertTrue(all("Board:" not in p for s, p in b.prompts[:-1]))
            if arm == "solo":
                self.assertIn("Reusable checklist", b.prompts[1][1])
            if arm == "directed":
                self.assertIn("plan", result["board"][0])

    def test_resource_bounds(self):
        e = scenario(0)
        for allocation in [
            {},
            {"delivery": True},
            {"delivery": -1},
            {"delivery": 2},
            {"delivery": 1, "other": 0},
            {"delivery": 1, "matching": 2, "software": 1},
            {"delivery": 1, "cooling": 4, "retention": 1},
        ]:
            with self.assertRaises(ValueError):
                costs(e, allocation)
        self.assertEqual(costs(e, {"delivery": 1}), dict(hours=2, cash=10))
        e["options"]["matching"]["cap"] = 1.5
        with self.assertRaises(ValueError):
            validate(e)

    def test_advisory_bad_bid_and_invalid_final(self):
        for changes in [
            dict(forecast=float("nan")),
            dict(use=[1, 1]),
            dict(use=[False]),
            dict(allocation={"spend": 1}),
        ]:
            with self.assertRaises(ValueError):
                deliberate(example("discovery"), Mock(**changes))

        def broken(seat, prompt):
            r = Mock()(seat, prompt)
            if "offer" in r:
                r["allocation"] = {"develop": 100}
            return r

        r = deliberate(example("discovery"), broken)
        self.assertIn("warning", r["board"][0]["bid"])

    def test_transport(self):
        with patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "x",
                "GEMINI_API_KEY": "x",
                "ANTHROPIC_API_KEY": "x",
                "STRIPE_KEY": "x",
            },
        ):
            self.assertFalse(any("KEY" in k for k in clean_env()))
        self.assertEqual(parse('```json\n{"ok":true}\n```'), {"ok": True})
        with self.assertRaises(ValueError):
            parse("[]")


class CityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Ledger(Path(tmp.name) / "s.sqlite")
        self.p = example("mandate")
        self.db.set_policy(self.p)
        self.e = example("discovery")
        self.t = 1800000000

    def queue(self, id="one", due=0):
        return self.db.queue(dict(self.e, id=id), due)

    def run_step(self, b=None):
        return step(self.db, b or Mock(), lambda: self.t)

    def test_queue_restarts_and_due(self):
        self.assertTrue(self.queue(due=self.t + 1))
        self.assertFalse(self.queue())
        with self.assertRaises(ValueError):
            self.db.queue(dict(self.e, id="one", signal="changed"))
        self.assertIsNone(self.run_step())
        self.t += 1
        self.run_step()
        self.db = Ledger(self.db.path)
        self.assertIsNone(self.run_step())
        self.assertFalse(self.queue())
        self.assertEqual(len(self.db.snapshot()["decisions"]), 1)

    def test_concurrency_and_expiry(self):
        self.queue()
        with ThreadPoolExecutor(6) as pool:
            jobs = [j for j in pool.map(self.db.claim, [self.t] * 6) if j]
        self.assertEqual(len(jobs), 1)
        self.assertIsNone(self.db.claim(self.t + 900))
        self.assertEqual(self.db.snapshot()["events"][0]["status"], "failed")
        self.db.retry("one")
        new = self.db.claim(self.t + 901)
        with self.assertRaises(RuntimeError):
            self.db.charge(jobs[0], "codex", self.t + 901)
        self.assertNotEqual(jobs[0]["key"], new["key"])

    def test_pause_and_policy_revoke(self):
        self.queue()
        j = self.db.claim(self.t)
        self.db.pause(True)
        self.db.pause(False)
        with self.assertRaises(RuntimeError):
            self.db.finish(j, {}, self.t)
        self.db.retry("one")
        j = self.db.claim(self.t)
        self.db.set_policy(dict(self.p, hours=2))
        with self.assertRaises(RuntimeError):
            self.db.charge(j, "codex", self.t)
        with self.assertRaises(RuntimeError):
            self.db.finish(j, {}, self.t)

    def test_daily_total(self):
        self.db.set_policy(dict(self.p, daily_calls=4))
        self.queue()
        self.queue("other")
        self.run_step()
        self.assertIsNone(self.run_step())
        self.t += 86400
        self.assertEqual(self.run_step()["chair"], "claude")

    def test_seat_and_lease_limits(self):
        self.db.set_policy(dict(self.p, daily_per_seat=2))
        self.queue()
        self.queue("two")
        j = self.db.claim(self.t)
        for _ in range(2):
            self.db.charge(j, "codex", self.t)
        with self.assertRaises(RuntimeError):
            self.db.charge(j, "codex", self.t)
        for s in SEATS[1:]:
            self.db.charge(j, s, self.t)
        with self.assertRaises(RuntimeError):
            self.db.charge(j, "claude", self.t)
        self.db.fail(j, "over")
        self.assertIsNone(self.run_step())

    def test_invalid_run_has_cost_and_requires_retry(self):
        self.queue()
        with self.assertRaises(ValueError):
            self.run_step(Mock(use=[4]))
        self.assertEqual(sum(c["attempts"] for c in self.db.snapshot()["calls"]), 4)
        self.assertIsNone(self.run_step())
        self.db.retry("one")
        self.run_step()
        self.assertEqual(self.db.snapshot()["events"][0]["attempt"], 2)

    def test_shared_reservations(self):
        self.db.set_policy(dict(self.p, hours=1))
        self.queue()
        self.run_step()
        self.queue("two")
        with self.assertRaises(ValueError):
            self.run_step()
        self.db.release("one")
        self.db.retry("two")
        b = Mock()
        self.run_step(b)
        self.assertIn('"status":"released"', b.prompts[0][1])
        self.assertEqual(self.db.snapshot()["outstanding"], [0, 1])

    def test_settlement_and_transfer(self):
        self.queue()
        self.run_step()
        self.db.resolve("one", "proof", 45, 20, "confirmed")
        self.assertEqual(self.db.snapshot()["outstanding"], [0, 0])
        self.queue("two")
        b = Mock()
        self.run_step(b)
        self.assertIn('"observed_net":25', b.prompts[0][1])
        self.assertIn('"forecast_error":25', b.prompts[0][1])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.resolve("two", "proof ", 9, 0, "same")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.resolve("one", "other", 45, 20, "again")
        with self.db.db() as c:
            self.assertEqual(search(c, "licensed", exclude={"two"})[0]["source"], "one")

    def test_experimental_rule_scope(self):
        self.queue()
        self.run_step()
        self.queue("two")
        self.db.trial("one", "two")
        self.assertEqual(
            self.run_step()["event"]["process_trial"]["proposal"], "Try blinded scoring"
        )
        self.queue("three")
        self.assertNotIn("process_trial", self.run_step()["event"])
        self.assertEqual(self.db.snapshot()["version"], 1)

    def test_initiative(self):
        self.db.pause(True)
        self.assertFalse(pulse(self.db, self.t, 3600))
        self.db.pause(False)
        self.assertTrue(pulse(self.db, self.t, 3600))
        self.assertFalse(pulse(self.db, self.t, 3600))
        result = self.run_step(Mock(allocation={"internal": 1}))
        self.assertEqual(result["reserved"], dict(cash=0, hours=0))
        self.assertFalse(pulse(self.db, self.t + 90, 3600))
        self.assertTrue(pulse(self.db, self.t + 90000, 3600))
        self.assertEqual(len(self.db.snapshot()["events"]), 2)
