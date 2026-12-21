"""Disposable business replay using ordinary decisions, metering, holds and settlements."""

from pathlib import Path
import json
from tempfile import TemporaryDirectory
from . import commons, inventory, market, upgrades
from .store import Ledger
from .worker import step
from .operations import DAY, START


def design():
    return json.loads(
        (Path(__file__).parent.parent / "examples/workflow.json").read_text()
    )


class Script:
    """Simulated participants never see provider outcomes or the payoff schedule."""

    def __init__(self, day, source, capacity):
        self.day = day
        self.source = source
        self.capacity = capacity

    def __call__(self, seat, prompt):
        if "\nTask: " in prompt:
            answer = dict(
                work="Compare renewal demand with acquisition cost.",
                lesson="Verify the margin.",
                next="Check cancellations.",
                stop="No capacity.",
            )
            if "This is an output step." in prompt:
                repeat = "Task: Use the evidence" in prompt
                units = 1 if repeat else self.capacity - 1
                key = "renewal" if repeat else "new-sales"
                answer["actions"] = [
                    dict(
                        firm=key,
                        venture=key,
                        cash=units * 3,
                        resources={"offers": units},
                    )
                ]
            else:
                answer["search"] = "prior freight cost"
            return answer
        if "Clear the market." in prompt:
            decision = dict(
                winner=2,
                use=[2],
                case="Cheapest test",
                work="Prepare a sample.",
                lesson="Verify capacity.",
                next="Check settlement.",
                stop="Loss",
                amendment="Compare desks.",
                forecast=0,
            )
            if self.day == 1:
                decision["upgrade"] = dict(
                    module="workflow",
                    source=self.source,
                    hypothesis="Can two specialized desks make better use of available slots?",
                )
            return decision
        primary = (
            "Start a new business independently" not in prompt
            and "Match a published need" not in prompt
        )
        key = (
            ("inbox" if self.day == 1 else "new-sales")
            if primary
            else (
                "idea-" if "Start a new business independently" in prompt else "review-"
            )
            + str(self.day)
        )
        bid = dict(
            firm=key,
            venture=key,
            action="run",
            case="Fictional opportunity",
            offer="Check cost",
            need="Demand",
            stop="Insufficient return",
        )
        if primary:
            bid.update(
                cash=12 if self.day == 1 else self.capacity * 3,
                resources={} if self.day == 1 else {"offers": self.capacity},
            )
        return bid


def replay(delivered=True, repeat_value=16):
    """Two fictional products. Only the provider knows realized prices."""
    rows = []
    with TemporaryDirectory() as root:
        db = Ledger(Path(root) / "sandbox.sqlite")
        p = dict(
            goal="Grow fictional net receipts",
            arm="civilization",
            cash=90,
            hours=0,
            daily_calls=8,
            daily_per_seat=6,
            funding=dict(capital=40, reserve=8, reinvest=50),
        )
        db.set_policy(p)
        market.control(db, True)
        commons.publish(
            db,
            dict(
                kind="note",
                body="Freight costs are three dollars per offer.",
                basis="Fictional sample",
            ),
            START,
        )
        with db.db() as c:
            upgrades.control(c, "on", START)
        delivery = None
        for day in range(1, 11):
            now = START + day * DAY
            if day == 10:
                p = p | dict(goal="Protect liquidity", cash=6)
                db.set_policy(p)
            capacity = 2 + (
                2 if delivered and delivery and delivery <= day < delivery + 6 else 0
            )
            inventory.publish(
                db,
                [
                    dict(
                        name="offers",
                        unit="offers",
                        stamp=now,
                        ttl=DAY,
                        observed=capacity,
                        grant=capacity,
                    )
                ],
                now,
            )
            if day == 2:
                position = db.snapshot()["treasury"]
                rows.append(
                    dict(
                        day=day,
                        method="await confirmation",
                        calls=0,
                        supply=capacity,
                        used=0,
                        projects=[],
                        before=position["free"],
                        net=0,
                        balance=position["balance"],
                        after=position["free"],
                        version=1,
                        stage="trial",
                    )
                )
                continue
            if not commons.pulse(db, now, DAY):
                raise RuntimeError("missing scenario event")
            record = step(db, Script(day, design(), capacity), clock=lambda: now)
            event = record["event"]
            products = {
                x["bid"]["firm"]: x["bid"]
                for x in record["board"]
                if x["id"]
                in record["decision"].get("winners", [record["decision"]["winner"]])
            }
            cost = record["reserved"]["cash"]
            if "inbox" in products:
                delivery = day + 2
            # Outcomes come from reserved units, independent of the process that chose them.
            gross = sum(
                b.get("resources", {}).get("offers", 0)
                * (repeat_value if k == "renewal" else 7)
                for k, b in products.items()
            )
            db.resolve(
                event["id"],
                "fictional-" + str(day),
                gross,
                cost,
                "Simulated provider receipt",
                now=now,
            )
            status = db.snapshot()
            rows.append(
                dict(
                    day=day,
                    method=record["arm"],
                    calls=len(record["routing"]["seats"]),
                    supply=capacity,
                    used=record["resource_holds"].get("offers", 0),
                    projects=list(products),
                    before=event["limits"]["cash"],
                    net=gross - cost,
                    balance=status["treasury"]["balance"],
                    after=status["treasury"]["free"],
                    version=status["version"],
                    stage=status["upgrades"]["versions"][0]["state"],
                )
            )
    return rows


if __name__ == "__main__":
    import argparse
    from . import workflow

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", type=Path)
    parser.add_argument("--replies", type=Path)
    args = parser.parse_args()
    if args.replies and not args.workflow:
        parser.error("specify a workflow to test")
    if args.workflow:
        print(
            json.dumps(
                workflow.preview(
                    json.loads(args.workflow.read_text()),
                    json.loads(args.replies.read_text()) if args.replies else None,
                ),
                indent=2,
            )
        )
        raise SystemExit
    result = {
        "higher renewal value": replay(),
        "lower renewal value": replay(repeat_value=4),
        "failed provisioning": replay(False),
    }
    print(json.dumps(result,indent=2))
