"""Offline regression cases from the architecture audit."""

import sqlite3
import json
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path

from civ import (
    commons,
    library,
    cadence,
    fleet,
    inventory,
    market,
    meters,
    upgrades,
    workflow,
)
from civ.store import Ledger
from civ.worker import step
from civ.sandbox import replay, design
from tests.test_city import example
from tests.test_market import ExchangeMock
from tests import test_lab


class Institutions(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.db = Ledger(Path(root.name) / "mock.sqlite")
        self.now = 1797840000
        self.p = example("mandate") | dict(
            cash=80, funding=dict(capital=30, reserve=10, reinvest=50)
        )
        self.db.set_policy(self.p)
        market.control(self.db, True)
        with self.db.db() as c:
            upgrades.control(c, "on", self.now)

    def trade(self, brain=None):
        self.now += 86400
        self.assertTrue(commons.pulse(self.db, self.now, 3600))
        return step(self.db, brain or ExchangeMock(), clock=lambda: self.now)

    def profiles(self, caps, shared=False):
        profiles = [
            dict(
                provider="codex",
                alias="unit" + str(i),
                daily_calls=n,
                pool=("quota" if shared else f"pool{i}"),
            )
            for i, n in enumerate(caps)
        ]
        fleet.path(self.db).write_text(json.dumps(profiles))
        with patch("civ.fleet.time.time", return_value=self.now):
            fleet.refresh(
                self.db,
                lambda p: (
                    p["alias"],
                    dict(
                        plan="test",
                        model="gpt-9." + p["alias"][-1],
                        stamp=self.now,
                        blocked=False,
                        windows=[meters.window("week", 85, self.now + 86400)],
                    ),
                ),
            )

    def test_multiple_accounts(self):
        self.profiles([2, 2])
        self.assertTrue(commons.pulse(self.db, self.now, 3600))
        r = step(self.db, ExchangeMock(), clock=lambda: self.now)
        self.assertEqual(
            list(r["routes"].values()), ["unit0", "unit0", "unit1", "unit1"]
        )
        with self.db.db() as c:
            self.assertEqual(
                dict(c.execute("SELECT alias,count(*) FROM attempts GROUP BY alias")),
                dict(unit0=2, unit1=2),
            )
            self.assertEqual(
                dict(
                    c.execute(
                        "SELECT instance,count(*) FROM allocations WHERE instance IS NOT NULL GROUP BY instance"
                    )
                ),
                dict(unit0=2, unit1=2),
            )

    def test_shared_pool_cannot_multiply(self):
        self.profiles([2, 2], True)
        self.assertTrue(commons.pulse(self.db, self.now, 3600))
        job = self.db.claim(self.now)
        self.assertEqual(len(job["plan"]["seats"]), 1)

    def test_single_call(self):
        self.db.set_policy(self.p | dict(daily_calls=1))
        for cap in (1, 2):
            cadence.configure(
                self.db, cadence.PRESETS["balanced"] | dict(day=cap), self.now
            )
            self.profiles([2])
            self.assertTrue(commons.pulse(self.db, self.now, 3600))
            result = step(
                self.db,
                lambda s, p: dict(
                    work="memo", lesson="test", next="check", stop="limit"
                ),
                clock=lambda: self.now,
            )
            self.assertEqual(result["arm"], "workflow")
            self.assertEqual(len(result["routing"]["seats"]), 1)
            self.assertFalse(commons.pulse(self.db, self.now + 3600, 3600))
            self.now += 2 * 86400

    def test_access_without_probes(self):
        self.profiles([2, 2])
        self.db.pause(True)
        with (
            patch("subprocess.Popen", side_effect=AssertionError),
            patch("socket.socket", side_effect=AssertionError),
        ):
            access = self.db.access(self.now)
        self.assertTrue(access["paused"])
        self.assertFalse(access["external_writes"])
        self.assertEqual(access["treasury"]["free"], 20)
        self.assertEqual(len(access["profiles"]), 2)
        self.assertNotIn("directory", json.dumps(access))
        self.assertNotIn("identity", json.dumps(access))

    def test_treasury(self):
        def free():
            return self.db.snapshot()["treasury"]["free"]

        self.assertEqual(free(), 20)
        first = self.trade(ExchangeMock(cash=12))
        self.assertEqual(free(), 8)
        self.db.resolve(first["event"]["id"], "a", 62, 12, "settled")
        self.assertEqual(free(), 45)
        second = self.trade(ExchangeMock(cash=20))
        self.assertEqual(second["event"]["limits"]["cash"], 45)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.resolve(second["event"]["id"], "a", 1000, 0, "replay")
        self.assertEqual(free(), 25)
        self.db.resolve(second["event"]["id"], "b", 0, 20, "loss")
        self.assertEqual(free(), 35)
        self.db.set_policy(self.p | dict(cash=2))
        self.assertEqual(free(), 2)
        self.db.set_policy(self.p | dict(cash=1000))
        self.assertEqual(free(), 35)
        with self.assertRaises(ValueError):
            self.db.set_policy(
                self.p | dict(funding=dict(capital=100, reserve=0, reinvest=101))
            )

    def test_pending_reply(self):
        self.trade(
            ExchangeMock(
                commons=dict(
                    kind="ask",
                    owner=True,
                    body="Which archive?",
                    basis="Freight historical evidence",
                )
            )
        )
        q = self.db.snapshot()["commons"]["open"][0]
        ref = commons.publish(
            self.db,
            dict(
                kind="note",
                parent=q["id"],
                body="Use dataset ARCHIVE33",
                basis="Decision",
            ),
            self.now,
        )
        commons.publish(
            self.db,
            [dict(kind="note", body=f"Other {i}", basis="sample") for i in range(100)],
            self.now,
        )

        class Read(ExchangeMock):
            def __call__(self, seat, prompt):
                r = super().__call__(seat, prompt)
                if "winner" in r:
                    r["acknowledge"] = [ref, 999]
                return r

        brain = Read()
        out = self.trade(brain)
        self.assertIn("ARCHIVE33", brain.prompts[-1])
        self.assertNotIn(
            "ARCHIVE33",
            next(p for p in brain.prompts if "Start a new business independently" in p),
        )
        self.assertEqual(out["acknowledged"], [ref])
        self.assertFalse(self.db.snapshot()["commons"]["pending_replies"])

    def test_archives(self):
        library.register(self.db, "rates", "Earlier portfolio variance 14%")
        with self.db.db() as c:
            self.assertIn("14%", commons.research(c, "variance")[0]["excerpt"])
        with self.assertRaises(ValueError):
            library.register(self.db, "bad", url="file:///private")
        with self.assertRaises(ValueError):
            library.register(self.db, "bad", "api_key=sampleCredential")
        library.register(self.db, "freight", url="https://example.com/rates.txt")
        self.trade(
            ExchangeMock(
                commons=dict(kind="ask", body="read/freight rate tiers", basis="Quote")
            )
        )
        self.db.pause(True)
        library.poll(self.db, self.now, lambda u: self.fail("paused fetch"))
        self.db.pause(False)
        calls = []
        library.poll(
            self.db, self.now, lambda u: calls.append(u) or "Rate tiers updated to 37"
        )
        library.poll(self.db, self.now + 1, lambda u: self.fail("duplicate"))
        with self.db.db() as c:
            self.assertIn("37", commons.research(c, "tiers updated")[0]["excerpt"])
        self.assertEqual(calls, ["https://example.com/rates.txt"])
        library.register(self.db, "freight")
        with self.db.db() as c:
            self.assertFalse(commons.research(c, "updated"))

    def candidate(self, source):
        return self.trade(
            ExchangeMock(
                upgrade=dict(
                    module="workflow", source=source, hypothesis="Compare costs"
                )
            )
        )

    def test_graph_validation(self):
        for steps in [
            [],
            [dict(id="a", task="self", after=["a"])],
            [dict(id="a", task="x", provider="codex")],
            [dict(id="a", task="x")] * 2,
        ]:
            with self.assertRaises(ValueError):
                workflow.parse(dict(name="method", steps=steps))
        self.assertIn("invalid_upgrades", self.candidate(dict(name="oops", steps=[])))

    def test_multi_action_is_atomic(self):
        self.candidate(design())
        self.trade()
        inventory.publish(
            self.db,
            [
                dict(
                    name="data",
                    unit="rows",
                    stamp=self.now + 86400,
                    ttl=60,
                    observed=1,
                    grant=1,
                )
            ],
            self.now + 86400,
        )

        def fake(s, p):
            key = "alpha" if "Task: Use" in p else "beta"
            return dict(
                work="analysis",
                lesson="ok",
                next="wait",
                stop="cost",
                actions=[dict(firm=key, venture=key, resources=dict(data=1))],
            )

        with self.assertRaisesRegex(ValueError, "shared resource"):
            self.trade(fake)
        info = self.db.snapshot()
        self.assertEqual(info["upgrades"]["versions"][0]["state"], "reverted")
        self.assertFalse(info["reservations"])
        self.assertNotIn("alpha", [f["id"] for f in info["exchange"]["firms"]])

    def test_large_team_and_knowledge_flow(self):
        self.db.set_policy(self.p | dict(daily_calls=32, daily_per_seat=12))
        source = dict(
            name="Many to one",
            steps=[dict(id=f"a{i}", task=f"Inspect segment {i}") for i in range(29)]
            + [dict(id="write", task="Summarize", after=["a0", "a1"])],
        )
        library.register(self.db, "historic", "Unusual benchmark 17")
        self.candidate(source)
        self.trade()

        def fake(s, p):
            if "Task: Inspect segment 0\n" in p:
                return dict(work="unique finding", search="unusual benchmark")
            if "Task: Summarize" in p:
                self.assertIn("unique finding", p)
                self.assertIn("benchmark 17", p)
            else:
                self.assertNotIn("unique finding", p)
            return dict(work="report", lesson="evidence", next="review", stop="cost")

        r = self.trade(fake)
        self.assertEqual(len(r["artifacts"]), 30)
        self.assertLessEqual(
            max(r["routing"]["seats"].count(k) for k in set(r["routing"]["seats"])), 12
        )

    def test_sandbox(self):
        with (
            patch("subprocess.Popen", side_effect=AssertionError),
            patch("socket.socket", side_effect=AssertionError),
        ):
            up = replay()
            down = replay(repeat_value=4)
            missing = replay(False)
        self.assertEqual([d["supply"] for d in up], [2, 2, 4, 4, 4, 4, 4, 4, 2, 2])
        self.assertTrue(all(d["supply"] == 2 for d in missing))
        self.assertEqual([up[7]["stage"], down[7]["stage"]], ["live", "reverted"])
        self.assertEqual(up[-1]["stage"], "retired")
        self.assertEqual(up[-1]["before"], 6)
        self.assertTrue(all(x["after"] == y["before"] for x, y in zip(up[:8], up[1:9])))
        for case in (up, down, missing):
            self.assertEqual(sum(x["net"] for x in case) + 40, case[-1]["balance"])

    def test_preview_isolated_and_no_writes(self):
        sample = Path(__file__).resolve().parents[1] / "examples/workflow-replies.json"
        replies = json.loads(sample.read_text())
        self.assertEqual(workflow.preview(design(), replies)["reserved"]["cash"], 12)
        replies["sales"]["actions"][0]["resources"]["offers"] = 4
        with self.assertRaisesRegex(ValueError, "shared resource"):
            workflow.preview(design(), replies)
        self.assertFalse(self.db.snapshot()["decisions"])
        self.assertFalse(self.db.snapshot()["upgrades"]["versions"])

    def test_fallback_is_never_trial_evidence(self):
        self.candidate(design())
        self.trade()
        self.now += 86400
        self.profiles([1])
        self.assertTrue(commons.pulse(self.db, self.now, 3600))
        result = step(
            self.db,
            lambda s, p: dict(work="fact", lesson="method", next="read", stop="risk"),
            clock=lambda: self.now,
        )
        self.assertEqual(len(result["routing"]["seats"]), 1)
        self.assertNotIn("rule_trace", result)
        self.db.resolve(result["event"]["id"], "big", 900, 0, "Fictional fallback")
        trial = self.db.snapshot()["upgrades"]["versions"][0]
        self.assertEqual(len(trial["observations"]), 1)
        self.assertFalse(trial["observations"][0]["used"])

    def test_receipt_during_decision_rechecks_funds(self):
        first = self.trade(ExchangeMock(cash=5))

        class Pending(ExchangeMock):
            def __call__(brain, seat, prompt):
                answer = super().__call__(seat, prompt)
                if "winner" in answer:
                    self.db.resolve(
                        first["event"]["id"], "loss", 0, 22, "Unexpected cost"
                    )
                return answer

        with self.assertRaisesRegex(ValueError, "settlement changed"):
            self.trade(Pending(cash=10))
        self.assertEqual(self.db.snapshot()["outstanding"], [0, 0])

    def test_partial_settlements_cannot_activate(self):
        self.candidate(design())
        ids = []
        for i in range(6):
            r = self.trade(
                (
                    lambda s, p: dict(
                        work="research", lesson="test", next="check", stop="limit"
                    )
                )
                if i % 2
                else None
            )
            ids.append(r["event"]["id"])
        for i, key in enumerate(ids[:-1]):
            self.db.resolve(
                key, "sample" + str(i), 90 if i % 2 else 1, 0, "fixture", now=self.now
            )
        self.assertEqual(self.trade()["arm"], "market")
        self.assertEqual(
            self.db.snapshot()["upgrades"]["versions"][0]["state"], "trial"
        )
        self.db.resolve(ids[-1], "last", 90, 0, "fixture", now=self.now)
        self.assertEqual(self.db.snapshot()["upgrades"]["versions"][0]["state"], "live")

    def test_split_profile_dispatch(self):
        self.profiles([2, 2])
        self.assertTrue(commons.pulse(self.db, self.now, 3600))
        seen = []

        class Brain(ExchangeMock):
            def __init__(self, profiles):
                self.profiles = profiles
                super().__init__()

            def __call__(self, seat, prompt):
                seen.append(
                    (self.profiles[seat]["alias"], self.profiles[seat]["model"])
                )
                return super().__call__(seat, prompt)

        with (
            patch("civ.worker.Subscription", Brain),
            patch("civ.fleet.verify_identity") as check,
        ):
            record = step(self.db, clock=lambda: self.now)
        self.assertEqual(
            sorted(seen), [("unit0", "gpt-9.0")] * 2 + [("unit1", "gpt-9.1")] * 2
        )
        keys = [r["resource"] for r in record["routing"]["estimates"]]
        self.assertEqual(
            keys, ["model:codex:gpt-9.0"] * 2 + ["model:codex:gpt-9.1"] * 2
        )
        with self.db.db() as c:
            charged = [
                r[0]
                for r in c.execute(
                    "SELECT resource FROM allocations WHERE slot IN ('0','1','2','3') ORDER BY slot"
                )
            ]
        self.assertEqual(charged, keys)
        self.assertEqual(check.call_count, 4)


class PolicyTests(TestCase):
    def test_prior_experiment_cancelled(self):
        ctx = test_lab.LabTests()
        ctx.setUp()
        self.addCleanup(ctx.doCleanups)
        ctx.tick(test_lab.Team())
        ctx.later()
        test_lab.lab.schedule(ctx.db, ctx.now)
        ctx.db.set_policy(
            example("mandate") | dict(goal="Retention only. Stop all pricing.")
        )
        self.assertEqual(ctx.experiments()[0]["state"], "withdrawn")
        self.assertIsNone(ctx.tick(test_lab.Team()))
        self.assertEqual(sum(x["attempts"] for x in ctx.db.snapshot()["calls"]), 4)

    def test_specialists_receive_notes(self):
        ctx = test_lab.LabTests()
        ctx.setUp()
        self.addCleanup(ctx.doCleanups)
        ctx.tick(test_lab.Team())
        ctx.later()
        commons.publish(
            ctx.db, dict(kind="note", body="ARCHIVE42", basis="source"), ctx.now
        )
        # Direct claim avoids dispatching the higher priority owner news first.
        test_lab.lab.schedule(ctx.db, ctx.now)
        team = test_lab.Team()
        step(ctx.db, team, clock=lambda: ctx.now)
        self.assertTrue(team.prompts)
        self.assertTrue(all("ARCHIVE42" in p for p in team.prompts))
