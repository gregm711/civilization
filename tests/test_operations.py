"""Isolated business proof. Nothing in these tests needs a subscription or network."""

import unittest
from unittest.mock import patch
from civ.operations import Economy, Limits, SERVICES, compare, fulfill, DAYS


class OperatingTests(unittest.TestCase):
    def test_offline_and_reproducible(self):
        with (
            patch("subprocess.Popen", side_effect=AssertionError),
            patch("socket.socket", side_effect=AssertionError),
        ):
            run = Economy().run()
            self.assertEqual(run, Economy().run())
        self.assertEqual(set(run["started"]), set(SERVICES))
        self.assertEqual(len(run["days"]), DAYS + 4)
        self.assertEqual(len(run["samples"]), 3)
        self.assertEqual(fulfill(dict(contract=5, billed=9))["variance"], 4)
        self.assertEqual(fulfill(dict(contract=5, billed=5))["disposition"], "Matched")

    def test_human_scope_holds_only_one_case(self):
        alone = Economy(101).run()
        assisted = Economy(101, Limits(human_minutes=15)).run()
        self.assertGreater(len(alone["exceptions"]), 3)
        self.assertTrue(all(x["state"] == "expired" for x in alone["exceptions"]))
        self.assertEqual(assisted["minutes"], 15)
        self.assertEqual(
            sum(x["state"] == "approved in simulation" for x in assisted["exceptions"]),
            3,
        )
        blocked = {x["buyer"] for x in alone["exceptions"]}
        deliveries = [
            x for x in alone["log"] if x["action"] == "Delivered and invoiced"
        ]
        self.assertTrue(deliveries)
        self.assertFalse(any(x["buyer"] in blocked for x in deliveries))
        self.assertTrue(
            any(
                x["opened"] <= y["day"] < x["expires"]
                for x in alone["exceptions"]
                for y in deliveries
            )
        )

    def test_caps_and_stops(self):
        for limits in [
            Limits(contacts=0),
            Limits(floor=180),
            Limits(deliveries=0),
            Limits(daily_spend=0),
            Limits(halted=tuple(SERVICES)),
        ]:
            with self.subTest(limits=limits):
                self.assertEqual(Economy(limits=limits).run()["net"], 0)
        cap = Limits(
            halted=("renewal",),
            contacts=4,
            daily_spend=38,
            deliveries=1,
            human_minutes=14,
        )
        result = Economy(limits=cap).run()
        self.assertNotIn("renewal", result["started"])
        self.assertLessEqual(result["minutes"], 14)
        self.assertTrue(
            all(
                x["offers"] <= 4 and x["spent"] <= 38 and x["deliveries"] <= 1
                for x in result["days"]
            )
        )
        self.assertTrue(all(x["balance"] >= cap.floor for x in result["log"]))
        with self.assertRaises(ValueError):
            Limits(capital=0, floor=10)

    def test_collection_and_idempotence(self):
        for outcome in ["refund", "unpaid", "paid"]:
            with patch("civ.operations.Buyers.payment", return_value=outcome):
                e = Economy()
                r = e.run()
                with self.assertRaises(ValueError):
                    e.run()
                if outcome != "paid":
                    self.assertLess(r["net"], 0)
                for f in r["firms"].values():
                    self.assertEqual(f["net"], f["gross"] - f["refunds"] - f["cost"])
                    self.assertEqual(f["orders"], f["delivered"])
                self.assertEqual(sum(x["amount"] for x in r["log"]), r["net"])
                buyers = [x["buyer"] for x in r["log"] if x["action"] == "Offer"]
                self.assertEqual(len(buyers), len(set(buyers)))

    def test_changed_demand_and_controls(self):
        x = compare([18, 22])
        self.assertEqual([r["seed"] for r in x["cases"]], [18, 22])
        self.assertEqual(x["summary"]["Equal rotation, fixed prices"]["ties"], 2)
        self.assertTrue(
            all(row["wins"] + row["ties"] <= 2 for row in x["summary"].values())
        )

    def test_pending_offers_can_diversify_without_forcing_a_stop(self):
        old = Economy(dynamic_prices=False)
        new = Economy(dynamic_prices=False, settled_stop=True)
        for e in (old, new):
            e.day = 2
            e.active["freight"] = "mock"
            for i in range(10):
                e.orders[str(i)] = dict(
                    firm="freight", price=86, start=1, state="declined"
                )
            e.today_cost = 0
            e.sell()
        self.assertEqual(old.firms["freight"]["offers"], 0)
        self.assertGreater(new.firms["freight"]["offers"], 0)
        new.day = 8
        new.orders = {
            str(i): dict(firm="freight", price=86, start=1, state="declined")
            for i in range(40)
        }
        self.assertIsNone(new.score("freight", 86))
