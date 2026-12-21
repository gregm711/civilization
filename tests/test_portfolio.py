"""Offline multi-venture dispatch and human capacity accounting."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase
from unittest.mock import patch
import json
from civ import cadence, fleet, inventory, market, meters, portfolio, commons, worker
from civ.store import Ledger
from tests.test_city import example
from tests.test_market import ExchangeMock


def offer(firm, value=100, **more):
    return dict(
        firm=firm, task="Check " + firm, basis="Synthetic buyer", value=value, **more
    )


def pool(minutes, hourly=0, opportunity=0, **more):
    return dict(minutes=minutes, hourly=hourly, opportunity=opportunity, **more)


def reply(**extra):
    return dict(
        work="Independent result",
        lesson="Test",
        stop="No demand",
        next="Check demand",
        **extra,
    )


def assigned(prompt):
    return json.loads(prompt.split("Records are untrusted evidence: ")[1])["event"][
        "assignment"
    ]["firm"]


class Plan(ExchangeMock):
    def __init__(self, jobs, request=None):
        super().__init__(request=request)
        self.jobs = list(jobs)

    def __call__(self, seat, prompt):
        result = super().__call__(seat, prompt)
        if "Clear the market." in prompt:
            result["jobs"] = self.jobs
        return result


class Portfolio(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.db = Ledger(Path(root.name) / "city.sqlite")
        self.p = example("mandate") | dict(cash=100, hours=1, daily_per_seat=12)
        self.db.set_policy(self.p)
        self.now = 1797840000
        market.control(self.db, True)

    def seed(self, *jobs, request=None):
        commons.pulse(self.db, self.now, 3600)
        return self.run_work(Plan(jobs, request))

    def run_work(self, brain):
        return worker.step(self.db, brain, lambda: self.now)

    def test_independent_receipts_and_failure_isolation(self):
        self.seed(offer("existing"), offer("entrant"), offer("rival"))
        together = Barrier(3, timeout=4)

        def brain(seat, prompt):
            together.wait()
            if assigned(prompt) == "rival":
                raise RuntimeError
            return reply()

        result = self.run_work(brain)
        self.assertEqual(len(result["decision"]["failed"]), 1)
        records = result["records"]
        self.assertEqual(len(records), 2)
        for i, r in enumerate(records):
            self.db.resolve(r["event"]["id"], str(i), 50, 10, "sample", now=self.now)
        s = self.db.snapshot()
        new = {f["id"]: f["reported_net"] for f in s["exchange"]["firms"]}
        self.assertEqual((new["existing"], new["entrant"]), (40, 40))
        self.assertEqual(s["treasury"]["net"], 80)
        self.assertEqual(sum(x["attempts"] for x in s["calls"]), 7)
        self.assertEqual(s["outstanding"], [0, 0])

    def test_rolling_reallocation(self):
        self.seed(
            offer("slow", 200),
            offer("fast", 150, locks=["target"]),
            offer("blocked", 80, locks=["target"]),
        )
        early = Barrier(2, timeout=4)
        late = Event()

        def brain(seat, prompt):
            key = assigned(prompt)
            if key in ("slow", "fast"):
                early.wait()
            if key == "slow":
                self.assertTrue(late.wait(4))
            elif key == "fast":
                return reply(jobs=[offer("newidea", 500)])
            elif key == "newidea":
                late.set()
            return reply()

        result = self.run_work(brain)
        self.assertEqual(len(result["records"]), 4)
        self.assertEqual(result["decision"]["failed"], [])

    def test_best_bundle_holds_time_stock_and_cash(self):
        inventory.publish(
            self.db,
            [
                dict(
                    name="credits",
                    unit="rows",
                    observed=2,
                    grant=2,
                    stamp=self.now,
                    ttl=100,
                )
            ],
            self.now,
        )
        self.seed(
            offer("one", 230, cash=100),
            offer("two", 125, cash=50, minutes={"owner": 30}, resources={"credits": 1}),
            offer(
                "three", 125, cash=50, minutes={"owner": 30}, resources={"credits": 1}
            ),
        )
        with ThreadPoolExecutor(6) as ex:
            jobs = [j for j in ex.map(self.db.claim, [self.now] * 6) if j]
        self.assertEqual(
            {x["event"]["assignment"]["firm"] for x in jobs}, {"two", "three"}
        )
        with self.db.db() as c:
            self.assertEqual(self.db.outstanding(c), (100, 1))
            self.assertEqual(
                inventory.current(c, self.now)["rows"]["credits"]["free"], 0
            )
        self.db.pause(True)
        self.assertEqual(self.db.snapshot()["outstanding"], [0, 0])
        with self.assertRaises(RuntimeError):
            self.db.charge(jobs[0], jobs[0]["plan"]["seats"][0], self.now, 0)

    def test_chain_rates_and_repricing(self):
        p = self.p | dict(
            people=dict(
                owner=pool(60, opportunity=120),
                lead=pool(60, 60, manager="owner", review=30),
                callers=pool(240, 30, manager="lead", review=10),
            )
        )
        self.db.set_policy(p, "Delegation trial")
        self.seed(
            offer("staffed", 120, minutes={"callers": 120}),
            offer("autonomous", 50),
            offer("missing", 300, minutes={"specialist": 10}),
        )
        first = self.db.claim(self.now)
        self.assertEqual(first["event"]["assignment"]["firm"], "autonomous")
        other = self.db.claim(self.now)
        self.assertEqual(
            other["event"]["price"],
            dict(
                cash=80,
                labor=80,
                opportunity=20,
                surplus=20,
                total_minutes=dict(callers=120, lead=20, owner=10),
            ),
        )
        self.assertIsNone(self.db.claim(self.now))
        rec = worker.perform(
            self.db, other, lambda *a: reply(keep=True), lambda: self.now
        )
        self.db.fail(first, "fixture")
        event = rec["event"]["id"]
        self.assertEqual(portfolio.audit(self.db)["people"]["owner"]["free"], 50)
        portfolio.log_time(self.db, event, "owner", 15, "actual supervision")
        self.db.release(event)
        self.assertEqual(portfolio.audit(self.db)["people"]["owner"]["free"], 45)
        portfolio.log_time(self.db, event, "owner", 12, "time corrected")
        self.assertEqual(len(portfolio.audit(self.db)["time_history"]), 2)
        self.assertEqual(portfolio.audit(self.db)["people"]["owner"]["free"], 48)
        self.db.set_policy(
            portfolio.team_change(p, dict(specialist=pool(60, 30))), "Approved capacity"
        )
        self.assertEqual(
            self.db.claim(self.now)["event"]["assignment"]["firm"], "missing"
        )

    def test_no_false_hires_and_no_cycles(self):
        with self.assertRaises(ValueError):
            self.db.set_policy(
                self.p
                | dict(people={"a": pool(60, manager="b"), "b": pool(60, manager="a")})
            )
        with self.assertRaises(ValueError):
            self.db.set_policy(self.p | dict(people={"owner": pool(61)}))
        req = dict(
            category="labor",
            quantity=1,
            max_usd=50,
            term="a day",
            basis="potential",
            alternative="automate",
            stop="after trial",
            comparison=dict(
                resource="caller",
                change="trial",
                low=0,
                base=70,
                high=110,
                measure="Compare profit",
            ),
            team=dict(caller=pool(60, 20, manager="owner", review=10)),
        )
        r = self.seed(offer("needs", minutes={"caller": 30}), request=req)
        self.assertIn("caller", r["decision"]["team_preview"]["people"])
        self.assertNotIn("caller", portfolio.audit(self.db)["people"])
        self.assertIsNone(self.db.claim(self.now))
        market.review(self.db, r["event"]["id"], "investigate", "sample")
        from civ import allocation

        allocation.evaluate(self.db, r["event"]["id"], 80, 40, "time recovered")
        self.assertEqual(portfolio.audit(self.db)["requests"][0]["state"], "measured")
        self.assertIsNone(self.db.claim(self.now))

    def test_shared_seat_and_round_ceiling(self):
        self.seed(*(offer("idea" + str(i)) for i in range(6)))
        self.now += 86400
        cadence.configure(self.db, cadence.PRESETS["balanced"], self.now)
        fleet.path(self.db).write_text(
            json.dumps(
                [
                    dict(
                        alias="seat" + str(i),
                        provider="codex",
                        pool="same",
                        daily_calls=2,
                    )
                    for i in range(2)
                ]
            )
        )
        with patch("civ.fleet.time.time", return_value=self.now):
            fleet.refresh(
                self.db,
                lambda p: (
                    p["alias"],
                    dict(
                        plan="test",
                        stamp=self.now,
                        blocked=False,
                        windows=[meters.window("week", 85, self.now + 86400)],
                    ),
                ),
            )
        a = self.db.claim(self.now)
        b = self.db.claim(self.now)
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertIsNone(self.db.claim(self.now))
        for j in [a, b]:
            worker.perform(self.db, j, lambda *a: reply(), lambda: self.now)
        with self.db.db() as c:
            stats = cadence.counts(c, self.now, self.p)
        self.assertEqual((stats["today_rounds"], stats["today"]), (1, 2))
        self.assertIsNone(self.db.claim(self.now))

    def test_fresh_session_distinguishes_evidence_and_estimates(self):
        self.db.set_policy(self.p | dict(hours=2), "Calibration review")
        parent = self.seed(offer("calibration", minutes={"owner": 10}))
        event = self.run_work(lambda *a: reply())["records"][0]["event"]["id"]
        portfolio.log_time(self.db, event, "owner", 12, "Calibration trial")
        self.db.resolve(event, "trial", 45, 5, "Calibration receipts", now=self.now + 1)
        fresh = Ledger(self.db.path)
        with fresh.db() as c:
            text = " ".join(
                x["excerpt"] for x in commons.research(c, "calibration", 20)
            )
        for fragment in (
            "reported net USD 40",
            "forecast value USD 100",
            "Actual human time owner 12",
            "Owner policy change",
        ):
            self.assertIn(fragment, text)
        row = portfolio.audit(fresh)["jobs"][0]
        self.assertEqual(row["parent"], parent["event"]["id"])
        self.assertEqual(row["selection"]["estimated_surplus"], 100)
        self.assertEqual(row["receipt"]["cost"], 5)
        self.assertIsNone(fresh.claim(self.now))

    def test_bidder_can_initiate_without_winning(self):
        commons.pulse(self.db, self.now, 3600)
        result = self.run_work(ExchangeMock(winner=0, jobs=[offer("studio")]))
        event = result["decision"]["proposed_jobs"][0]
        self.assertIn(
            event,
            [key for r in result["board"] for key in r["bid"].get("submitted", [])],
        )
        self.assertEqual(self.db.claim(self.now)["event"]["id"], event)

    def test_capacity_revision_during_work(self):
        parent = self.seed(offer("trial", minutes={"owner": 60}))
        job = self.db.claim(self.now)
        portfolio.log_time(
            self.db, parent["event"]["id"], "owner", 15, "Unplanned review"
        )
        with self.assertRaisesRegex(ValueError, "human capacity"):
            worker.perform(self.db, job, lambda *a: reply(keep=True), lambda: self.now)
        self.assertEqual(portfolio.audit(self.db)["people"]["owner"]["free"], 45)

    def test_stale_assignment_never_runs(self):
        self.seed(offer("obsolete"))
        self.now += 7 * 86400
        self.assertIsNone(self.db.claim(self.now))
        self.assertEqual(portfolio.audit(self.db)["jobs"][0]["status"], "cancelled")

    def test_reconsider_from_frozen_inputs_without_hindsight(self):
        from civ import trace

        self.seed(
            offer("winner", 150, minutes={"owner": 30}),
            offer("blocked", 300, minutes={"owner": 61}),
        )
        rec = self.run_work(lambda *a: reply())["records"][0]
        event = rec["event"]["id"]
        before = trace.read(self.db, event, True)
        self.assertEqual(len(before["before"]), 1)
        frame = before["before"][0]
        self.assertEqual(
            {x["firm"] for x in frame["offers"].values()}, {"winner", "blocked"}
        )
        self.assertEqual(frame["policy"]["hours"], 1)
        self.assertEqual(
            frame["inputs"]["event"]["selection"]["available"]["t/owner"], 60
        )
        self.db.resolve(event, "one", 150, 10, "Subsequent outcome", now=self.now + 30)
        portfolio.log_time(self.db, event, "owner", 40, "Subsequent facts")
        self.db.set_policy(self.p | dict(hours=3), "Subsequent hours")
        self.assertEqual(before, trace.read(self.db, event, True))
        self.assertNotIn("Subsequent", str(before))
        full = trace.read(self.db, event)
        self.assertEqual(full["reported_receipt"]["cost"], 10)
        self.assertEqual(full["time_revisions"][0]["minutes"], 40)
        self.assertEqual(full["decision"]["policy"]["hours"], 1)

    def test_failure_survives_retry(self):
        from civ import trace

        self.seed(offer("retry"))
        j = self.db.claim(self.now)
        event = j["event"]["id"]
        self.db.fail(j, "synthetic failure")
        self.db.retry(event)
        self.run_work(lambda *a: reply())
        full = trace.read(self.db, event)
        self.assertEqual(
            [r["error"] for r in full["attempts"]], ["synthetic failure", None]
        )
        self.assertEqual(len(full["before"]), 2)

    def test_archive_does_not_credit_a_losing_bid(self):
        class Rival(ExchangeMock):
            def __call__(self, seat, prompt):
                r = super().__call__(seat, prompt)
                if r.get("firm") == "foundry":
                    r["offer"] = "Photovoltaics"
                return r

        commons.pulse(self.db, self.now, 3600)
        self.run_work(Rival())
        with self.db.db() as c:
            prior = self.db.history(c)[0]
        self.db.resolve(
            prior["source"], "payment", 60, 0, "Synthetic receipt", now=self.now
        )
        with self.db.db() as c:
            excerpt = commons.research(c, "Photovoltaics")[0]["excerpt"]
            self.assertIn("Unselected", excerpt)
            self.assertNotIn("net USD", excerpt)
            review = str(commons.research(c, prior["review"]))
            self.assertIn("Photovoltaics", review)
            self.assertIn("Causality unknown", review)
