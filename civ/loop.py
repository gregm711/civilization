"""Offline resource feedback experiment. No owner ledger or external adapters."""

import argparse
from copy import deepcopy
from dataclasses import dataclass, replace, asdict
import json
from pathlib import Path

from . import commons, inventory
from .operations import Economy, DAY, DAYS, START, SERVICES

# A unit is a seven-day lease. Prices and provisioning are synthetic assumptions.
CATALOG = {"contacts": ("inbox", 4, 24), "deliveries": ("delivery slot", 1, 36)}


@dataclass(frozen=True)
class Policy:
    goal: str = "profit"
    reinvest: int = 60
    floor: int = 40
    daily_spend: int = 120
    contacts: int = 16
    deliveries: int = 4
    human_minutes: int = 0
    halted: tuple = ()
    expansion: int = 72
    auto: bool = True

    def __post_init__(self):
        if (
            self.goal not in ("profit", "revenue", "conserve")
            or type(self.auto) is not bool
        ):
            raise ValueError("unknown objective or delegation")
        for k, v in vars(self).items():
            if k not in ("goal", "halted", "auto") and (
                type(v) is not int or not 0 <= v <= 100000
            ):
                raise ValueError("invalid owner limit")
        if (
            self.reinvest > 100
            or self.contacts > 100
            or not isinstance(self.halted, (list, tuple))
            or not all(isinstance(k, str) and k in SERVICES for k in self.halted)
        ):
            raise ValueError("invalid allocation")
        object.__setattr__(self, "halted", tuple(self.halted))


class Loop(Economy):
    def __init__(self, seed=101, changes=(), provision=True):
        super().__init__(seed=seed, settled_stop=True)
        self.policy = Policy()
        self.supply = dict(contacts=6, deliveries=3)
        if type(provision) is not bool or type(seed) is not int:
            raise ValueError("use an integer seed and boolean provisioning result")
        self.provision = provision
        self.changes = {}
        self.version = 0
        self.requests = []
        self.audit = []
        self.peak = 0
        self.blocked = set()
        self.shadow = None
        for change in changes:
            self.revise(change)

    def revise(self, change):
        """Owner input between ticks. Past days remain immutable."""
        if (
            not isinstance(change, dict)
            or type(change.get("day")) is not int
            or not self.day < change["day"] <= DAYS
            or change["day"] in self.changes
        ):
            raise ValueError("use one dated revision per future selling day")
        self.changes[change["day"]] = deepcopy(change)
        if self.shadow:
            self.shadow.revise(change)

    def log_change(self, db, body, basis, author="treasury", kind="note", parent=None):
        if db is None:
            return
        item = dict(
            body=body,
            basis=basis,
            kind=kind,
            owner=kind == "ask" and not self.policy.auto,
        )
        if parent:
            item["parent"] = parent
        with db.db() as c:
            ref = commons.post(c, author, None, item, self.now)
        self.audit.append(dict(day=self.day, ref=ref, author=author, **item))
        return ref

    def before_day(self, db):
        self.now = START + self.day * DAY
        self.approve = None
        if self.day == 1 or self.day in self.changes:
            change = self.changes.get(self.day, {}).copy()
            change.pop("day", None)
            cash = change.pop("add_cash", 0)
            self.approve = change.pop("approve", None)
            supply = change.pop("observed", {})
            if (
                type(cash) is not int
                or not 0 <= cash <= 100000 - self.limits.capital
                or not isinstance(supply, dict)
                or set(supply) - CATALOG.keys()
                or any(type(v) is not int or not 0 <= v <= 100 for v in supply.values())
                or set(change) - set(vars(self.policy))
            ):
                raise ValueError("invalid cash, capacity or policy field")
            if self.approve is not None and (
                type(self.approve) is not int
                or not any(
                    r["id"] == self.approve and r["state"] == "requested"
                    for r in self.requests
                )
            ):
                raise ValueError("no matching open request")
            self.policy = replace(self.policy, **change)
            self.supply.update(supply)
            self.cash += cash
            self.limits = replace(
                self.limits,
                capital=self.limits.capital + cash,
                halted=self.policy.halted,
            )
            self.version += 1
            self.log_change(
                db,
                f"Policy {self.version} · {self.policy.goal} · owner capital +${cash}",
                json.dumps(
                    dict(change, observed=supply, approve=self.approve), sort_keys=True
                )[:220],
                "owner",
            )
            if db is not None:
                with db.db() as c:
                    original = db.current(c)[1]
                db.set_policy(
                    original
                    | dict(
                        goal=f"Simulation only. Objective {self.policy.goal}. Owner revision {self.version}."
                    )
                )
        p = self.policy
        self.left = max(0, p.human_minutes - self.minutes_used)
        # Only new requests consume discretionary human time after a change.
        if p.goal == "conserve" or not p.deliveries or not p.daily_spend:
            self.left = 0
        self.limits = replace(
            self.limits, human_minutes=p.human_minutes, daily_spend=p.daily_spend
        )

        if db is not None and self.day in (1, 4, 7):
            # Today's baseline must already be visible when a market opens.
            inventory.publish(db, self.resource_rows()[1], self.now)

    def can_confirm(self, firm):
        p = self.policy
        committed = sum(o["state"] == "ordered" for o in self.orders.values())
        slots = next(
            r["grant"] for r in self.resource_rows()[1] if r["name"] == "deliveries"
        )
        return (
            firm not in p.halted
            and committed < slots
            and self.reserved + SERVICES[firm].cost <= p.daily_spend
            and self.cash - self.reserved - SERVICES[firm].cost >= p.floor
        )

    def score(self, k, price):
        base = super().score(k, price)
        if base is None:
            return None
        # Same feasibility and loss screen for every objective.
        if self.policy.goal == "revenue":
            rows = [
                o
                for o in self.orders.values()
                if o["firm"] == k
                and o["price"] == price
                and self.day - 10 <= o["start"] <= self.day - 3
            ]
            return (price * sum(o["state"] == "paid" for o in rows) + 40) / (
                len(rows) + 4
            ) + base * 0.12
        return base

    def opportunity(self):
        # Use only matured orders and past binding constraints. Never read future demand.
        recent = self.days[-5:]
        if len(recent) < 4 or self.day + 8 > DAYS or self.policy.goal == "conserve":
            return
        mature = [
            o
            for o in self.orders.values()
            if self.day - 12 <= o["start"] <= self.day - 3
        ]
        if not mature:
            return
        margin = sum(
            (o["price"] if o["state"] == "paid" else 0)
            - 3
            - (
                SERVICES[o["firm"]].cost
                if o["state"] in ("paid", "refund", "unpaid")
                else 0
            )
            for o in mature
        ) / len(mature)
        options = []
        for k, (label, units, cost) in CATALOG.items():
            hits = sum(x["binding"] == k for x in recent)
            extra = min(units, getattr(self.policy, k) - self.supply[k])
            if hits < 2 or extra < 1 or k in self.blocked:
                continue
            gain = round(margin * extra * 7 * hits / len(recent) - cost, 2)
            if gain > 0:
                options.append((gain, k, hits))
        return max(options, default=None)

    def purchases(self, db):
        r = self.requests[-1] if self.requests else None
        if r and r["state"] == "ordered" and self.day >= r["ready"]:
            r["state"] = "verified" if self.provision else "failed"
            self.log_change(
                db,
                r["label"] + " · " + r["state"],
                "Simulated provider observation",
                parent=r["ref"],
            )
            if not self.provision:
                self.blocked.add(r["resource"])
        if r and r["state"] == "verified" and self.day >= r["expires"]:
            r["state"] = "measuring"
            self.log_change(
                db,
                "Lease expired",
                "Capacity removed while final deliveries settle",
                parent=r["ref"],
            )
        if (
            r
            and r["state"] == "measuring"
            and self.day >= r["expires"] + 2
            and all(
                o["state"] not in ("ordered", "invoiced", "exception")
                for branch in (self, self.shadow)
                for o in branch.orders.values()
                if o["start"] < r["expires"]
            )
        ):
            # Direct contribution of work beyond the old capacity is only a proxy.
            orders = [self.orders[b] for b in r["extra"]]
            value = (
                sum(
                    (o["price"] if o["state"] == "paid" else 0)
                    - 3
                    - (
                        SERVICES[o["firm"]].cost
                        if o["state"] in ("paid", "refund", "unpaid")
                        else 0
                    )
                    for o in orders
                )
                - r["cost"]
            )
            # This isolated branch started before payment and has seen no future data.
            delta = self.cash - self.shadow.cash
            self.shadow = None
            r.update(
                state="measured", measured=self.day, direct_net=value, matched_net=delta
            )
            if delta <= 0:
                self.blocked.add(r["resource"])
            self.log_change(
                db,
                f"Extra work net ${value}, portfolio change ${delta} · "
                + ("do not repeat" if delta <= 0 else "eligible for another bid"),
                "Paired cash difference through settlement versus no purchase.",
                parent=r["ref"],
            )
        if r and r["state"] in ("ordered", "verified", "measuring"):
            return
        best = self.opportunity()
        if r and r["state"] == "requested":
            if self.day - r["day"] >= 4 or not best or best[1] != r["resource"]:
                r["state"] = "withdrawn"
                self.log_change(
                    db,
                    "Unfunded request withdrawn",
                    "Recheck current constraints and economics",
                    parent=r["ref"],
                )
                return
        elif best:
            gain, k, hits = best
            label, units, cost = CATALOG[k]
            r = dict(
                id=len(self.requests) + 1,
                day=self.day,
                label=label,
                resource=k,
                units=units,
                cost=cost,
                forecast=gain,
                state="requested",
                extra=[],
            )
            self.requests.append(r)
            r["ref"] = self.log_change(
                db,
                f"Request {r['id']} · one {label} for ${cost} for seven days",
                f"Constraint bound on {hits} recent days. Estimated incremental net ${gain}.",
                kind="ask",
            )
        else:
            return
        p = self.policy
        if self.approve == r["id"]:
            r["approved"] = self.day
        if "approved" not in r and not p.auto:
            return
        if (
            r["cost"] > self.expansion_left
            or r["cost"] > p.daily_spend - self.today_cost
            or self.free_cash < r["cost"]
            or self.delivered_today > min(self.supply["deliveries"], p.deliveries)
            or not min(p.deliveries, p.contacts)
            or set(self.active) <= set(p.halted)
        ):
            return
        self.shadow = deepcopy(self)
        self.cash -= r["cost"]
        self.today_cost += r["cost"]
        self.shared_cost += r["cost"]
        self.log.append(
            dict(
                day=self.day,
                action="Capacity purchase",
                firm=None,
                amount=-r["cost"],
                balance=self.cash,
            )
        )
        r.update(
            state="ordered", paid=self.day, ready=self.day + 2, expires=self.day + 9
        )
        self.log_change(
            db,
            f"Approved and paid ${r['cost']} · awaiting delivery",
            "Delegated allowance" if "approved" not in r else "Specific owner decision",
            "treasury" if "approved" not in r else "owner",
            parent=r["ref"],
        )

    @property
    def free_cash(self):
        holds = sum(
            SERVICES[o["firm"]].cost
            for o in self.orders.values()
            if o["state"] == "exception"
        )
        return max(0, self.cash - self.reserved - holds - self.protected)

    @property
    def expansion_left(self):
        # Funding only from earned, collected surplus after delivery obligations.
        earned = self.cash - self.limits.capital - self.reserved + self.shared_cost
        return max(
            0,
            min(self.policy.expansion, earned * self.policy.reinvest // 100)
            - self.shared_cost,
        )

    def resource_rows(self):
        p = self.policy
        capacities = dict(self.supply)
        for r in self.requests:
            if r["state"] == "verified":
                capacities[r["resource"]] += r["units"]
        return capacities, [
            dict(
                name=k,
                observed=v,
                grant=min(v, getattr(p, k)),
                unit="units per day",
                stamp=self.now,
                ttl=DAY,
            )
            for k, v in capacities.items()
        ]

    def before_sales(self, db):
        p = self.policy
        self.peak = max(self.peak, self.cash - self.limits.capital - self.reserved)
        self.protected = p.floor + (self.peak * (100 - p.reinvest) + 99) // 100
        if db is not None:
            if self.shadow:
                other = self.shadow
                other.day = self.day
                other.active = self.active.copy()
                other.before_day(None)
                start = len(other.log)
                other.service()
                other.today_cost = sum(
                    -x["amount"]
                    for x in other.log[start:]
                    if x["action"] == "Delivered and invoiced"
                )
            self.purchases(db)
            if self.shadow:
                self.shadow.before_sales(None)
                if self.day <= DAYS:
                    self.shadow.sell()
        capacities, rows = self.resource_rows()
        if db is None:
            self.limits = replace(self.limits, **{r["name"]: r["grant"] for r in rows})
            if p.goal == "conserve" or self.delivered_today > self.limits.deliveries:
                self.limits = replace(self.limits, contacts=0)
            return
        inventory.publish(db, rows, self.now)
        with db.db() as c:
            state = inventory.current(c, self.now)
        grants = {k: x["free"] for k, x in state["rows"].items()}
        if p.goal == "conserve" or self.delivered_today > grants["deliveries"]:
            grants["contacts"] = 0
        self.limits = replace(self.limits, **grants)
        self.snapshot = dict(
            version=self.version,
            goal=p.goal,
            capital=self.limits.capital,
            protected=self.protected,
            authorization=asdict(p),
            supply=capacities,
            grants=grants,
            available=self.free_cash,
            revision=state["revision"],
            investable=min(self.expansion_left, self.free_cash),
            invested=self.shared_cost,
        )

    def advance(self, db):
        super().advance(db)
        row = self.days[-1]
        today = [(k, o) for k, o in self.orders.items() if o["start"] == self.day]
        used = sum(o["state"] in ("ordered", "exception") for o in self.orders.values())
        constraint = None
        if (
            self.day <= DAYS
            and self.free_cash >= 3 + min(s.cost for s in SERVICES.values())
            and row["spent"] + 3 <= self.policy.daily_spend
        ):
            if (
                row["offers"] >= self.limits.contacts > 0
                and used < self.limits.deliveries
            ):
                constraint = "contacts"
            elif (
                used >= self.limits.deliveries > 0
                and row["offers"] < self.limits.contacts
            ):
                constraint = "deliveries"
        for r in self.requests:
            if r["state"] == "verified":
                k = r["resource"]
                affected = (
                    today
                    if k == "contacts"
                    else [(b, o) for b, o in today if o["state"] == "ordered"]
                )
                r["extra"].extend(b for b, o in affected[self.supply[k] :])
        row.update(
            self.snapshot, binding=constraint, net=self.cash - self.limits.capital
        )

    def run(self):
        result = super().run()
        return dict(
            result,
            requests=self.requests,
            audit=self.audit,
            shared_cost=self.shared_cost,
        )


def notebook(target):
    """Use the actual shared archive in a disposable, fictional research example."""
    from .store import Ledger
    from . import market
    from .report import report
    import tempfile

    with tempfile.TemporaryDirectory() as root:
        db = Ledger(Path(root) / "example.sqlite")
        db.set_policy(
            dict(
                goal="Fictional research exercise. No real accounts, keys, firms or external actions.",
                arm="civilization",
                cash=0,
                hours=0,
                daily_calls=0,
                daily_per_seat=0,
            )
        )
        market.control(db, True)
        with db.db() as c:

            def add(author, body, basis, **extra):
                return commons.post(
                    c,
                    author,
                    None,
                    dict(body=body, basis=basis, **(dict(kind="note") | extra)),
                    START,
                )

            prior = add(
                "analyst",
                "Five synthetic rate cards contain two duplicate lanes.",
                "Fixture batch A, five records",
            )
            add(
                "reviewer",
                "One lane may use a different weight tier. Check the contract table.",
                "Hypothesis from batch A",
                parent=prior,
            )
            q = add(
                "researcher",
                "Can we use the historic rate cards for a pricing test?",
                "Need a baseline for freight invoices",
                kind="ask",
                owner=True,
            )
            add(
                "owner",
                "Use only the five fictional rate cards in batch A.",
                "Simulated scope decision",
                parent=q,
            )
            add(
                "operator",
                "Can you connect read-only access to the freight contract table?",
                "Check weight tiers before quoting. No raw key in this thread.",
                kind="ask",
                owner=True,
            )
            add(
                "founder",
                "How common were duplicate lanes in prior rate cards?",
                "Decide whether reconciliation is valuable.",
                kind="ask",
            )
        report(dict(db.snapshot(), fictional=True), target)


def scenarios():
    return {
        "Reinvest from collections": {},
        "Owner adds capital and changes goals": {
            "changes": [
                {"day": 9, "add_cash": 150, "goal": "revenue"},
                {"day": 13, "contacts": 2, "daily_spend": 18},
                {"day": 17, "goal": "conserve"},
                {"day": 20, "goal": "profit", "daily_spend": 120, "contacts": 14},
            ]
        },
        "Owner approves only the first inbox": {
            "changes": [{"day": 1, "auto": False}, {"day": 6, "approve": 1}]
        },
        "Work shifts across businesses": {
            "changes": [
                {"day": 9, "goal": "revenue", "add_cash": 150},
                {"day": 18, "goal": "conserve"},
                {"day": 21, "goal": "profit"},
            ]
        },
        "Provider fails to deliver": {"provision": False},
        "Delivery becomes the bottleneck": {
            "changes": [{"day": 1, "observed": {"deliveries": 1, "contacts": 12}}]
        },
        "Capacity rises, then falls": {
            "changes": [
                {"day": 1, "expansion": 0},
                {"day": 8, "observed": {"contacts": 12}},
                {"day": 18, "observed": {"contacts": 2}},
            ]
        },
        "Keep all profits protected": {"changes": [{"day": 1, "reinvest": 0}]},
    }


def demo(configs):
    data = {}
    for name, config in configs.items():
        run = Loop(**config).run()
        data[name] = {
            k: run[k]
            for k in ("net", "cash", "days", "requests", "audit", "shared_cost")
        }
    return data


def render(data, path):
    template = Path(__file__).with_name("loop.html").read_text()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        template.replace(
            "/*DATA*/",
            json.dumps(data, separators=(",", ":"), allow_nan=False).replace(
                "<", "\\u003c"
            ),
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenario",
        type=Path,
        help="Offline scenario JSON with a seed and dated changes",
    )
    args = parser.parse_args()
    configs = (
        scenarios()
        if not args.scenario
        else {"Custom simulation": json.loads(args.scenario.read_text())}
    )
    render(demo(configs), Path(".state/loop.html"))
    print(".state/loop.html")
    if not args.scenario:
        notebook(Path(".state/commons.html"))
