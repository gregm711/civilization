import unittest
import tempfile
from unittest.mock import patch
from pathlib import Path
from civ import market, watch, lab, cadence, inventory, compare
from civ.store import Ledger
from civ.worker import step
from tests import test_market as fixtures
from tests.test_city import example

PLAN = dict(
    hypothesis="Test if 8 units clear $150",
    roles=["Build a pricing sheet", "Look for cost omissions"],
    test=dict(kind="economics", price=100, variable=50, fixed=100, units=8, target=150),
)


class Team(fixtures.ExchangeMock):
    def __init__(self, plan=PLAN):
        super().__init__()
        self.plan = plan

    def __call__(self, seat, prompt):
        if "Independently perform" in prompt:
            self.prompts.append(prompt)
            return dict(work="Price schedule", risk="Higher costs", need="real order")
        if "Review the independent" in prompt:
            self.prompts.append(prompt)
            return dict(
                work="Discount table",
                next="test buyer demand",
                lesson="fixed costs",
                stop="insufficient sales",
                use=[1],
            )
        a = super().__call__(seat, prompt)
        if "winner" in a:
            a["experiment"] = self.plan
        return a


class LabTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.db = Ledger(Path(t.name) / "lab.sqlite")
        self.db.set_policy(example("mandate"))
        self.now = 1797840000
        market.control(self.db, True)
        fixtures.MarketTests.metered(self)

    def tick(self, team):
        out = []

        def run(db, clock):
            out.append(step(db, team, clock))
            return out[-1]

        watch.tick(self.db, lambda: None, lambda: None, clock=lambda: self.now, run=run)
        return out[0] if out else None

    def later(self, delta=901):
        self.now += delta
        fixtures.MarketTests.metered(self)

    def experiments(self):
        return self.db.snapshot()["exchange"]["experiments"]

    def test_full_cycle_and_no_recursive_work(self):
        parent = self.tick(Team())
        self.assertEqual(self.experiments()[0]["state"], "pending")
        self.assertIsNone(self.tick(Team()))
        self.later()
        team = Team()
        child = self.tick(team)
        self.assertEqual(child["arm"], "lab")
        self.assertEqual(len(team.prompts), 3)
        self.assertEqual(child["event"]["lab"]["parent"], parent["event"]["id"])
        self.assertFalse(any("Measured result" in p for p in team.prompts[:-1]))
        result = self.experiments()[0]["result"]
        self.assertEqual(
            (result["base_net"], result["value"], result["passed"]), (300, 100, False)
        )
        self.assertIsNone(self.tick(team))
        self.assertEqual(sum(r["attempts"] for r in self.db.snapshot()["calls"]), 7)
        self.assertEqual(len(self.experiments()), 1)
        with self.assertRaises(ValueError):
            self.db.resolve(child["event"]["id"], "fake", 1, 0, "fiction")
        self.later(86400)
        next_round = self.tick(Team())
        self.assertEqual(
            next_round["event"]["exchange"]["experiments"][0]["result"], result
        )
        self.assertIn("duplicate", next_round["decision"]["experiment_hold"])

    def test_expiry_pause_and_protected_capacity(self):
        self.tick(Team())
        self.later()
        self.db.pause(True)
        self.assertIsNone(self.tick(Team()))
        self.db.pause(False)
        cadence.configure(self.db, cadence.PRESETS["signals"], self.now)
        self.assertIsNone(self.tick(Team()))
        cadence.configure(self.db, cadence.PRESETS["balanced"] | dict(week=2), self.now)
        self.assertIsNone(self.tick(Team()))
        self.now += 8 * 86400
        lab.schedule(self.db, self.now)
        self.assertEqual(self.experiments()[0]["state"], "expired")

    def test_unknown_collections_and_net_only(self):
        plan = PLAN | dict(
            roles=["Review a payment"], test=dict(kind="collections", target=100)
        )
        parent = self.tick(Team(plan))
        self.later()
        self.assertIsNone(self.tick(Team()))
        self.assertIsNone(self.experiments()[0]["result"])
        self.db.resolve(parent["event"]["id"], "receipt", 115, 20, "fixture")
        self.assertTrue(lab.schedule(self.db, self.now))
        child = step(self.db, Team(), clock=lambda: self.now)
        self.assertEqual(child["event"]["lab"]["result"]["value"], 95)
        self.assertEqual(len(child["event"]["lab"]["seats"]), 2)

    def test_supply_stale_and_withdrawn(self):
        self.tick(Team(PLAN | dict(test=dict(kind="supply", key="demo", target=2))))
        self.later()
        self.assertIsNone(self.tick(Team()))
        inventory.publish(
            self.db,
            [
                dict(
                    name="demo",
                    unit="spots",
                    stamp=self.now,
                    ttl=5,
                    observed=10,
                    grant=2,
                )
            ],
            now=self.now,
        )
        self.assertTrue(lab.schedule(self.db, self.now))
        self.now += 10
        self.assertIsNone(self.tick(Team()))
        self.assertEqual(self.experiments()[0]["state"], "pending")
        self.db.release(self.experiments()[0]["parent"])
        self.tick(Team())
        self.assertEqual(self.experiments()[0]["state"], "withdrawn")

    def test_malformed_experiment_cannot_run(self):
        for p in [
            dict(roles=["x"] * 5),
            dict(test=dict(kind="shell")),
            dict(test=PLAN["test"] | dict(target=True)),
        ]:
            with self.assertRaises(ValueError):
                lab.valid(PLAN | p)
        parent = self.tick(Team(PLAN | dict(roles=[])))
        self.assertIn("Invalid", parent["decision"]["experiment_hold"])
        self.assertEqual(self.experiments(), [])

    def test_model_check_isolated_and_bounded(self):
        requests = []

        def create(models, profiles):
            def run(provider, prompt):
                requests.append((models[provider], prompt))
                return dict(allocation={"delivery": 1}, forecast=110)

            return run

        def compare_now():
            with patch("civ.fleet.refresh"), patch("civ.fleet.verify_identity"):
                return compare.run(
                    self.db,
                    "codex",
                    "gpt-99-fixture",
                    clock=lambda: self.now,
                    factory=create,
                )

        r = compare_now()
        self.assertEqual(len(requests), 4)
        self.assertEqual(requests[0][1], requests[1][1])
        self.assertEqual(requests[2][1], requests[3][1])
        self.assertEqual(r["cases"][r["candidate"]][0]["absolute_error"], 0)
        info = self.db.snapshot()
        self.assertEqual(info["calls"][0]["attempts"], 4)
        self.assertEqual(len(info["comparisons"]), 1)
        self.assertFalse(info["decisions"])
        with self.assertRaises(ValueError):
            compare_now()
        self.db.pause(True)
        with self.assertRaises(ValueError):
            compare_now()

    def test_pending_team_cannot_displace_signals_or_run_after_release(self):
        parent = self.tick(Team())
        self.later()
        lab.schedule(self.db, self.now)
        cadence.configure(self.db, cadence.PRESETS["signals"], self.now)
        self.assertIsNone(self.db.claim(self.now))
        cadence.configure(self.db, cadence.PRESETS["balanced"], self.now)
        job = self.db.claim(self.now)
        self.db.release(parent["event"]["id"])
        with self.assertRaises(RuntimeError):
            self.db.charge(job, job["event"]["lab"]["seats"][0], self.now)
        self.db.fail(job, "withdrawn")
        self.assertEqual(sum(x["attempts"] for x in self.db.snapshot()["calls"]), 4)

    def test_three_specialists_and_a_reviewer_use_four_attempts(self):
        self.tick(Team(PLAN | dict(roles=["one", "two", "three"])))
        self.later()
        r = self.tick(Team())
        self.assertEqual(len(r["board"]), 3)
        self.assertEqual(len(r["event"]["lab"]["seats"]), 4)
        with self.db.db() as c:
            budget = cadence.counts(c, self.now, self.db.current(c)[1])
        self.assertEqual((budget["rounds_available"], budget["today"]), (1, 8))
