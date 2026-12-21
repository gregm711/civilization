"""Offline business execution proof. All counterparties, offers and money are synthetic."""

from collections import Counter
from dataclasses import dataclass
import hashlib
import math
import json
import statistics
from pathlib import Path
import tempfile

from . import market
from .commons import pulse
from .store import Ledger

DAY = 86400
START = 1800000000
DAYS = 28


# Public product inputs. The operator has no access to future purchase decisions.
@dataclass(frozen=True)
class Service:
    name: str
    product: str
    price: int
    cost: int


SERVICES = {
    "freight": Service(
        "Freight Check", "Compare a shipping invoice with a contracted rate", 86, 23
    ),
    "catalog": Service(
        "Catalog Desk",
        "Find discrepancies between unit prices and a supplier sheet",
        62,
        16,
    ),
    "renewal": Service(
        "Renewal Watch", "Reconcile billed seats against the renewal schedule", 110, 29
    ),
}
OWNER = ("freight", "catalog")


@dataclass(frozen=True)
class Limits:
    capital: int = 180
    floor: int = 40
    contacts: int = 12
    deliveries: int = 3
    daily_spend: int = 120
    human_minutes: int = 0
    halted: tuple = ()

    def __post_init__(self):
        if (
            any(
                type(v) is not int or not 0 <= v <= 100000
                for v in (
                    self.capital,
                    self.floor,
                    self.contacts,
                    self.deliveries,
                    self.daily_spend,
                    self.human_minutes,
                )
            )
            or self.floor > self.capital
            or self.contacts > 100
            or not set(self.halted) <= SERVICES.keys()
        ):
            raise ValueError("invalid simulation limits")


class Buyers:
    """Counterfactual demand indexed by buyer, independent of policy or visit order."""

    def __init__(self, seed):
        self.seed = seed

    def draw(self, buyer, field):
        k = f"{self.seed}-{buyer}-{field}"
        return int(hashlib.sha256(k.encode()).hexdigest()[:12], 16) / 2**48

    def response(self, firm, buyer, day, price):
        # Demand moves halfway through the run. Policies see only past outcomes.
        probability = {
            "freight": (0.22, 0.06),
            "catalog": (0.115, 0.23),
            "renewal": (0.14, 0.18),
        }[firm][day > 14]
        if self.draw(buyer, "order") >= probability * (
            1.0 if price == SERVICES[firm].price else 0.79
        ):
            return "declined"
        if self.draw(buyer, "terms") < 0.20:
            return "exception"
        return "ordered"

    def invoice(self, buyer):
        expected = int(100 + 500 * self.draw(buyer, "contract"))
        billed = expected + int(60 * self.draw(buyer, "difference"))
        return dict(billed=billed, contract=expected)

    def payment(self, buyer):
        if self.draw(buyer, "default") < 0.06:
            return "unpaid"
        return "refund" if self.draw(buyer, "refund") < 0.06 else "paid"


def fulfill(invoice):
    return dict(
        variance=invoice["billed"] - invoice["contract"],
        disposition="Review overcharge"
        if invoice["billed"] > invoice["contract"]
        else "Matched",
    )


def charter(db, day, active, history, limits):
    """Use the actual exchange with scripted bidders. No provider or shared ledger."""
    now = START + day * DAY
    if not pulse(db, now, DAY):
        raise RuntimeError("fixture pulse was not queued")
    job = db.claim(now)
    if not job or "exchange" not in job["event"]:
        raise RuntimeError("missing simulation market")
    choices = ["renewal", *OWNER]
    ranks = {}
    for k in choices:
        # Prefer testing a new product before extending a funded one.
        n = history[k]["offers"]
        ranks[k] = (1 if k not in active else 0, (history[k]["net"] + 12) / (n + 4))
    eligible = [k for k in choices if k not in limits.halted and k not in active]
    picked = max(eligible, key=ranks.get) if eligible else None

    def invoke(seat, slot, prompt):
        db.charge(job, seat, now, slot)
        if slot == 3:
            winner = choices.index(picked) + 1 if picked else 0
            return dict(
                winner=winner,
                use=[winner] if winner else [],
                forecast=0,
                case="Use one launch slot to test an unserved segment.",
                work="Prepare one sample reconciliation and test the offer.",
                next="Measure cash after fulfillment.",
                lesson="Fund delivery first.",
                stop="Protect the cash floor.",
                amendment="Compare equal shares.",
            )
        k = choices[slot]
        product = SERVICES[k]
        # Blind entrants never repeat an existing venture's slug.
        if slot == 0 and k in active:
            return dict(
                firm="research-" + str(day),
                venture="No further entry",
                action="pass",
                case="Observe existing test",
                offer="Hold",
                need="Evidence",
                stop="No novelty",
            )
        return dict(
            firm=k,
            venture=product.name,
            action="run" if k == picked or k in eligible else "pass",
            case=product.product,
            offer=product.product,
            need="A sample invoice",
            stop="Negative margin",
        )

    outcome = market.trade(job, invoke)
    db.finish(job, outcome, now)
    winner = outcome["decision"]["winner"]
    return (outcome["board"][winner - 1]["bid"]["firm"] if winner else None), job[
        "event"
    ]["id"]


class Economy:
    """Finite event loop. No reach into real accounts, model APIs or owner data."""

    def __init__(
        self,
        seed=42,
        limits=Limits(),
        adaptive=True,
        dynamic_prices=True,
        settled_stop=False,
    ):
        self.world = Buyers(seed)
        self.limits = limits
        self.adaptive = adaptive
        self.dynamic_prices = dynamic_prices
        self.settled_stop = settled_stop
        self.cash = limits.capital
        self.left = limits.human_minutes
        self.minutes_used = 0
        self.shared_cost = 0
        self.protected = limits.floor
        self.firms = {
            k: Counter(
                offers=0, orders=0, delivered=0, gross=0, refunds=0, cost=0, net=0
            )
            for k in SERVICES
        }
        self.active = {}
        self.orders = {}
        self.days = []
        self.log = []
        self.exceptions = []
        self.samples = {}
        self.day = 0
        self.reserved = 0

    def post(self, k, verb, buyer="", amount=0):
        f = self.firms[k]
        self.cash += amount
        f["net"] += amount
        if amount > 0:
            f["gross"] += amount
        elif verb == "Refund":
            f["refunds"] -= amount
        else:
            f["cost"] -= amount
        self.log.append(
            dict(
                day=self.day,
                firm=k,
                action=verb,
                buyer=buyer,
                amount=amount,
                balance=self.cash,
            )
        )

    def can_confirm(self, firm):
        return True

    def service(self):
        self.delivered_today = 0
        # Resolve human exceptions individually. No implicit acceptance on timeout.
        for x in self.exceptions:
            if x["state"] != "waiting" or self.day <= x["opened"]:
                continue
            order = self.orders[x["buyer"]]
            k = order["firm"]
            if self.left >= x["minutes"] and self.can_confirm(k):
                self.left -= x["minutes"]
                self.minutes_used += x["minutes"]
                x["state"] = "approved in simulation"
                order["state"] = "ordered"
                self.reserved += SERVICES[k].cost
                self.firms[k]["orders"] += 1
                self.post(k, "Human confirmed scope", x["buyer"])
            elif self.day >= x["expires"]:
                x["state"] = "expired"
                order["state"] = "expired"
                self.post(k, "Expired without commitment", x["buyer"])
        for buyer, o in self.orders.items():
            if o["due"] > self.day:
                continue
            k = o["firm"]
            if o["state"] == "invoiced":
                status = self.world.payment(buyer)
                if status == "unpaid":
                    self.post(k, "Unpaid invoice", buyer)
                else:
                    self.post(k, "Collected", buyer, o["price"])
                    if status == "refund":
                        self.post(k, "Refund", buyer, -o["price"])
                o.update(state=status, closed=self.day)
            elif o["state"] == "ordered":
                service = SERVICES[k]
                data = self.world.invoice(buyer)
                result = fulfill(data)
                self.samples.setdefault(
                    k, dict(buyer=buyer, invoice=data, result=result)
                )
                self.reserved -= service.cost
                self.post(k, "Delivered and invoiced", buyer, -service.cost)
                self.firms[k]["delivered"] += 1
                self.delivered_today += 1
                o.update(state="invoiced", due=self.day + 2)

    def score(self, k, price):
        if not self.adaptive:
            turn = -((list(self.active).index(k) - len(self.orders)) % len(self.active))
            premium = price > SERVICES[k].price
            return turn + 0.1 * (premium == bool(self.firms[k]["offers"] % 2))
        # Recent matured cohorts only. New tests get a small exploration bonus.
        rows = [
            o
            for o in self.orders.values()
            if o["firm"] == k
            and o["price"] == price
            and self.day - 10 <= o["start"] <= self.day - 3
        ]
        n = len(rows)
        value = sum(
            (price if o["state"] == "paid" else 0)
            - (SERVICES[k].cost if o["state"] in ("unpaid", "refund", "paid") else 0)
            - 3
            for o in rows
        )
        pending = sum(
            o["firm"] == k and o["price"] == price and o["start"] > self.day - 3
            for o in self.orders.values()
        )
        mean = (value + 12) / (n + 4)
        if self.settled_stop and mean + 8 / math.sqrt(1 + n) < 0:
            return None
        return mean + 8 / math.sqrt(1 + n + pending) - pending * 0.6

    def sell(self):
        # A pending exception holds one delivery slot until resolved or expired.
        pending = [
            o for o in self.orders.values() if o["state"] in ("exception", "ordered")
        ]
        slots = self.limits.deliveries - len(pending)
        held = sum(SERVICES[o["firm"]].cost for o in pending)
        budget = self.limits.daily_spend - self.today_cost
        contacts = 0
        while slots > 0 and contacts < self.limits.contacts:
            choices = []
            for k in self.active:
                item = SERVICES[k]
                if (
                    k in self.limits.halted
                    or self.cash - self.reserved - held - 3 - item.cost < self.protected
                    or budget < 3
                    or held + self.reserved + item.cost > self.limits.daily_spend
                ):
                    continue
                for price in (
                    (item.price, item.price * 5 // 4)
                    if self.dynamic_prices
                    else (item.price,)
                ):
                    score = self.score(k, price)
                    if score is not None:
                        choices.append((score, k, price))
            if not choices:
                break
            score, k, price = max(choices)
            if self.adaptive and not self.settled_stop and score < 0:
                break
            buyer = f"case-{self.day:02}-{contacts:02}"
            state = self.world.response(k, buyer, self.day, price)
            self.orders[buyer] = dict(
                firm=k, state=state, start=self.day, due=self.day + 1, price=price
            )
            self.firms[k]["offers"] += 1
            self.post(k, "Offer", buyer, -3)
            self.log[-1].update(price=price, response=state)
            budget -= 3
            contacts += 1
            if state == "exception":
                held += SERVICES[k].cost
                self.exceptions.append(
                    dict(
                        firm=k,
                        buyer=buyer,
                        opened=self.day,
                        expires=self.day + 2,
                        minutes=5,
                        state="waiting",
                        question="Confirm a nonstandard billing scope before accepting the order.",
                        price=price,
                    )
                )
                self.post(k, "Scope exception", buyer)
                slots -= 1
            elif state == "ordered":
                self.firms[k]["orders"] += 1
                self.reserved += SERVICES[k].cost
                self.post(k, "Order accepted", buyer)
                slots -= 1

    def before_day(self, db):
        """Optional scenario update before the day's obligations."""

    def before_sales(self, db):
        """An operating policy can update capacity after servicing existing orders."""

    def advance(self, db):
        self.day += 1
        start = len(self.log)
        self.before_day(db)
        if self.day in (1, 4, 7):
            firm, event = charter(db, self.day, self.active, self.firms, self.limits)
            if firm:
                self.active[firm] = event
                self.post(firm, "Started operations")
        self.service()
        self.today_cost = sum(
            -x["amount"]
            for x in self.log[start:]
            if x["action"] == "Delivered and invoiced"
        )
        committed_spend = self.today_cost
        committed_deliveries = self.delivered_today
        self.before_sales(db)
        if self.day <= DAYS:
            self.sell()
        today = self.log[start:]
        spend = sum(
            -x["amount"]
            for x in today
            if x["action"] in ("Offer", "Delivered and invoiced", "Capacity purchase")
        )
        self.days.append(
            dict(
                day=self.day,
                cash=self.cash,
                spent=spend,
                offers=sum(x["action"] == "Offer" for x in today),
                deliveries=sum(x["action"] == "Delivered and invoiced" for x in today),
                collected=sum(
                    x["amount"] for x in today if x["action"] in ("Collected", "Refund")
                ),
                allocation={
                    k: sum(x["action"] == "Offer" and x["firm"] == k for x in today)
                    for k in SERVICES
                },
            )
        )
        if (
            self.cash - self.reserved < 0
            or spend > max(committed_spend, self.limits.daily_spend)
            or committed_deliveries > self.limits.deliveries
            and self.days[-1]["offers"] > 0
            or self.days[-1]["offers"] > self.limits.contacts
            or (self.days[-1]["offers"] and self.cash - self.reserved < self.protected)
        ):
            raise RuntimeError("operating limit violated")

    def run(self):
        if self.day:
            raise ValueError("create a fresh experiment")
        with tempfile.TemporaryDirectory() as directory:
            db = Ledger(Path(directory) / "simulation.sqlite")
            db.set_policy(
                dict(
                    arm="civilization",
                    goal="Grow simulated net collections. Fictional businesses only.",
                    cash=0,
                    hours=0,
                    daily_calls=4,
                    daily_per_seat=4,
                )
            )
            market.control(db, True)
            for k in OWNER:
                market.list_business(
                    db, k, SERVICES[k].name, SERVICES[k].product, "Sample data"
                )
            for _ in range(DAYS + 4):
                self.advance(db)
            for k, event in self.active.items():
                f = self.firms[k]
                db.resolve(
                    event,
                    "synthetic-" + k,
                    f["gross"] - f["refunds"],
                    f["cost"],
                    "Fictional outcome",
                )
            with db.db() as c:
                settled = {
                    x["id"]: x["reported_net"] for x in market.snapshot(c)["firms"]
                }
                if any(settled[k] != self.firms[k]["net"] for k in self.active):
                    raise RuntimeError("market settlement mismatch")
        if (
            self.reserved
            or any(
                o["state"] in ("ordered", "invoiced", "exception")
                for o in self.orders.values()
            )
            or self.cash
            != self.limits.capital
            + sum(x["net"] for x in self.firms.values())
            - self.shared_cost
        ):
            raise RuntimeError("incomplete settlement")
        return dict(
            net=self.cash - self.limits.capital,
            cash=self.cash,
            minutes=self.minutes_used,
            days=self.days,
            firms=self.firms,
            exceptions=self.exceptions,
            samples=self.samples,
            log=self.log,
            started=list(self.active),
        )


SCENARIOS = {
    "Independent operation": (Limits(), True, True),
    "15 minutes of human help": (Limits(human_minutes=15), True, True),
    "Half the daily reach": (Limits(contacts=6), True, True),
    "Existing businesses only": (Limits(halted=("renewal",)), True, True),
    "Adaptive allocation, fixed prices": (Limits(), True, False),
    "Equal rotation, both prices": (Limits(), False, True),
    "Equal rotation, fixed prices": (Limits(), False, False),
}


def compare(seeds=range(101, 131)):
    cases = []
    for seed in seeds:
        results = {}
        offers = {}
        for name, (limits, adaptive, prices) in SCENARIOS.items():
            run = Economy(seed, limits, adaptive, prices).run()
            results[name] = run["net"]
            offers[name] = sum(x["offers"] for x in run["firms"].values())
        cases.append(dict(seed=seed, results=results, offers=offers))
    baseline = list(SCENARIOS)[-1]
    summary = {}
    for name in SCENARIOS:
        values = [r["results"][name] for r in cases]
        changes = [r["results"][name] - r["results"][baseline] for r in cases]
        summary[name] = dict(
            mean=round(statistics.mean(values), 2),
            offers=round(statistics.mean(row["offers"][name] for row in cases), 1),
            wins=sum(v > 0 for v in changes),
            ties=changes.count(0),
            low=min(values),
            high=max(values),
            difference=round(statistics.mean(changes), 2),
        )
    return dict(summary=summary, cases=cases)


def validate_stop(seeds=range(201, 231)):
    # Separate seeds, fixed prices and only the stopping decision changes.
    rows = []
    for seed in seeds:
        old, new = [
            Economy(seed, dynamic_prices=False, settled_stop=flag).run()
            for flag in (False, True)
        ]
        rows.append(dict(seed=seed, initial=old["net"], revised=new["net"]))
    return dict(
        wins=sum(x["revised"] > x["initial"] for x in rows),
        delta=round(statistics.mean(x["revised"] - x["initial"] for x in rows), 2),
        runs=rows,
    )


def build():
    result = compare()
    result["stop"] = validate_stop()
    result["services"] = {
        k: dict(name=v.name, product=v.product, owner=k in OWNER)
        for k, v in SERVICES.items()
    }
    result["runs"] = {}
    for name, (limits, adaptive, prices) in SCENARIOS.items():
        run = Economy(101, limits, adaptive, prices).run()
        run["limits"] = vars(limits)
        assert run["net"] == result["cases"][0]["results"][name]
        result["runs"][name] = run
    return result


def render(data, target):
    template = Path(__file__).with_name("operations.html").read_text()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        template.replace(
            "/*DATA*/",
            json.dumps(data, allow_nan=False, separators=(",", ":")).replace(
                "<", "\\u003c"
            ),
        )
    )


if __name__ == "__main__":
    data = build()
    print(json.dumps(data["summary"], indent=2))
    render(data, Path(".state/operations.html"))
