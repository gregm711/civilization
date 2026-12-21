"""A real ledger and scheduler with offline model replies and no provider access."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from civ import market, upgrades, rules, allocation, commons
from civ.store import Ledger
from civ.worker import step
from tests.test_city import example
from tests import test_market as fixtures


def program(
    module="sharing", source="diversity + quality - .3*breadth + .5*independent"
):
    return dict(
        module=module,
        source=source,
        hypothesis="Share complementary offers to improve decisions.",
    )


class Proposer(fixtures.ExchangeMock):
    def __init__(self, number, proposal=None, rival=None):
        super().__init__()
        self.number = number
        self.proposal = proposal
        self.rival = rival

    def __call__(self, seat, prompt):
        x = super().__call__(seat, prompt)
        if "winner" in x:
            if self.rival:
                x["upgrade"] = self.rival
        elif x["firm"] == "foundry":
            x["firm"] += str(self.number)
            x["offer"] = "Complementary founder offer"
        elif x["firm"] == "studio" and self.proposal:
            x["upgrade"] = self.proposal
        return x


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.db = Ledger(Path(root.name) / "market.sqlite")
        self.db.set_policy(example("mandate"))
        market.control(self.db, True)
        self.now = 1797840000
        self.n = 0
        self.control("on")

    def control(self, action):
        with self.db.db() as c:
            upgrades.control(c, action, self.now)

    def trade(self, *args):
        self.now += 86400
        self.n += 1
        self.assertTrue(commons.pulse(self.db, self.now, 3600))
        self.brain = Proposer(self.n, *args)
        with patch("civ.upgrades.secrets.randbits", return_value=222):
            return step(self.db, self.brain, clock=lambda: self.now)

    def versions(self):
        return self.db.snapshot()["upgrades"]["versions"]

    def test_no_authority_and_malformed_proposals(self):
        self.control("off")
        self.trade(program())
        self.assertFalse(self.versions())
        self.control("on")
        for source in [
            'open("file")',
            "base.__class__",
            "max(base,0,1)",
            "[base]",
            "base**10",
            "abs",
            "base / 0",
            "1e999",
            "cap",
            "lambda",
            "1+" * 100 + "0",
            [],
            None,
        ]:
            with self.subTest(source=source):
                result = self.trade(program(source=source))
                self.assertEqual(len(result["invalid_upgrades"]), 1)
        self.assertFalse(self.versions())
        self.assertEqual(self.db.snapshot()["policy"], example("mandate"))

    def test_compete_and_freeze(self):
        self.trade(program(), program("memory", "match+.4*settled+.2*cited"))
        states = {x["module"]: x["state"] for x in self.versions()}
        self.assertEqual(states, {"memory": "trial", "sharing": "outbid"})
        self.assertEqual(self.versions()[0]["test"]["cases"], 288)
        self.control("freeze")
        self.trade(program())
        self.assertEqual(self.versions()[0]["state"], "reverted")
        self.assertEqual(len(self.versions()), 2)
        self.assertFalse(any("Write a new ranking" in s for s in self.brain.prompts))

    def test_rejected_and_sparse(self):
        self.trade(program("stock", "scarcity"))
        self.assertEqual(self.versions()[0]["state"], "rejected")
        self.trade(program("stock", "quality-.5*scarcity+.15*novelty"))
        self.assertEqual(self.versions()[0]["state"], "trial")
        self.now += 14 * 86400
        self.trade()
        self.assertEqual(self.versions()[0]["state"], "reverted")

    def deploy(self):
        self.trade(program())
        self.assertEqual(self.versions()[0]["state"], "trial")
        self.assertTrue(any("Write a new ranking" in s for s in self.brain.prompts))
        for i in range(6):
            r = self.trade()
            trace = r["rule_trace"]["sharing"]
            self.assertTrue(trace["changed"], trace)
            self.assertEqual(trace["used"], i % 2 == 1)
            self.assertEqual(len(self.brain.prompts), 4)
            third = next(p for p in self.brain.prompts if "Match a published need" in p)
            self.assertEqual("Peer offers:" in third, trace["used"])
            first = next(
                p
                for p in self.brain.prompts
                if "Start a new business independently" in p
            )
            self.assertNotIn("Peer offers:", first)
        self.assertEqual(self.versions()[0]["state"], "trial")
        self.assertFalse(self.db.snapshot()["receipts"])
        for row in self.versions()[0]["observations"]:
            self.db.resolve(
                row["event"],
                "ref-" + row["event"],
                100 if row["used"] else 20,
                10,
                "fixture",
                now=self.now,
            )
        self.assertEqual(self.versions()[0]["state"], "live", self.versions()[0])
        self.assertEqual(sum(r["attempts"] for r in self.db.snapshot()["calls"]), 28)
        return [self.trade()["event"]["id"] for _ in range(2)]

    def test_promotion_and_late_losses(self):
        used = self.deploy()
        self.db.resolve(used[0], "loss1", 1, 10, "fixture")
        self.assertEqual(self.versions()[0]["state"], "live")
        self.db.resolve(used[1], "loss2", 1, 8, "fixture")
        self.assertEqual(self.versions()[0]["state"], "reverted")
        self.assertFalse(self.trade()["rule_trace"])

    def test_owner_reversion(self):
        self.deploy()
        self.control("rollback")
        self.assertEqual(self.db.snapshot()["upgrades"]["mode"], "frozen")
        self.assertEqual(self.versions()[0]["state"], "reverted")

    def test_bad_round_reverts(self):
        self.trade(program())
        self.trade()
        with patch("civ.market.commit", side_effect=RuntimeError("artificial failure")):
            with self.assertRaises(RuntimeError):
                self.trade()
        self.assertEqual(self.versions()[0]["state"], "reverted")
        self.assertEqual(len(self.db.snapshot()["decisions"]), 2)

    def test_guard_and_modules(self):
        for k in rules.FIELDS:
            with self.subTest(k=k):
                self.assertFalse(rules.compare(k, "base", "base", 123)["passed"])
        b = rules.Branch(
            {"stock": dict(source="scarcity", before="base", id=1, state="live")}, False
        )
        rows = [
            dict(base=0.9, scarcity=0.01, quality=0.9, novelty=0),
            dict(base=0.1, scarcity=1, quality=0.1, novelty=0),
        ]
        self.assertEqual(b.rank("stock", rows), [0, 1])
        self.assertTrue(b.trace["stock"]["guard"])

    def test_only_eligible_options_and_no_retroactive_changes(self):
        self.trade(program("team", "quality-.5*scarcity+.3*independent+.2*diversity"))
        with self.db.db() as c:
            b = upgrades.branch(c, self.now)
            p = self.db.current(c)[1]
            self.assertIsNone(
                allocation.plan(
                    c,
                    dict(id="none"),
                    None,
                    {s: 6 for s in allocation.SEATS},
                    p,
                    0,
                    self.now,
                    b,
                )
            )
            self.assertIsNotNone(
                allocation.plan(
                    c, dict(id="some"), None, {"codex": 6}, p, 0, self.now, b
                )
            )
            self.assertEqual(b.trace["team"]["options"], 16)
        self.assertEqual(self.versions()[0]["observations"], [])

    def test_source_drafts_remain_inert(self):
        draft = dict(
            title="A new scheduler",
            source="raise RuntimeError('never executed')",
            test="Fewer idle rounds",
        )
        with self.db.db() as c:
            upgrades.compete(
                c,
                "sample",
                dict(chair="gemini", board=[], decision=dict(extension=draft)),
                self.now,
            )
        self.assertEqual(
            self.db.snapshot()["upgrades"]["drafts"][0]["source"], draft["source"]
        )
        self.assertFalse(self.versions())

    def test_restores_parent_and_keeps_lineage(self):
        self.deploy()
        with self.db.db() as c:
            parent = upgrades.current(c, "live")
            upgrades.transition(c, parent["id"], "retired", "fixture", self.now)
            c.execute("""INSERT INTO programs(parent,module,source,before,event,author,hypothesis,created,test,state)
                VALUES(1,'sharing','base','diversity','fixture','mock','fixture',0,'{}','live')""")
        self.control("rollback")
        new, old = self.versions()
        self.assertEqual(new["parent"], old["id"])
        self.assertEqual((new["state"], old["state"]), ("reverted", "live"))

    def test_stock_choice_never_exceeds_grant(self):
        b = rules.Branch(
            {
                "stock": dict(
                    source="quality-.5*scarcity", before="base", id=1, state="live"
                )
            },
            False,
        )
        event = dict(
            inventory=dict(resources={"a": dict(free=1), "b": dict(free=3)}),
            exchange=dict(evidence=dict(mode="use")),
            limits=dict(cash=0, hours=0),
        )
        opt = dict(resources={}, cash=0, hours=0)
        allocation.stock(dict(substitutes={"a": 2, "b": 2}), opt, event, [], {}, b)
        self.assertEqual(opt["resources"], {"b": 2})
        self.assertFalse(b.trace)
