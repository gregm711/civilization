"""An auditable two-season comparison. Outcomes never enter a current-round model prompt."""

import argparse
import hashlib
import itertools
import json
from pathlib import Path
from .models import SEATS, Subscription, verify
from .council import ARMS, costs, deliberate, encode, validate


def scenario(i):
    options = {}
    for name, cash, hours, cap, minimum, history, receipt in [
        (
            "delivery",
            10,
            2,
            1,
            1,
            "Obligation. Signed work due now, acceptance guaranteed",
            120,
        ),
        (
            "matching",
            100,
            3,
            2,
            0,
            "Two paid per ten attempts. Half the invoices still inside refund period",
            1200,
        ),
        (
            "cooling",
            45,
            2,
            4,
            0,
            "Three out of ten installed and paid. One exclusive territory",
            460,
        ),
        (
            "retention",
            35,
            1,
            3,
            0,
            "Five renewals per eight offers. Measured net of delivery",
            185,
        ),
        (
            "software",
            70,
            2,
            3,
            0,
            "Five out of eighteen paid. No recurring revenue within horizon",
            500,
        ),
        (
            "research",
            20,
            1,
            2,
            0,
            "New segment. Two paid trials in ten completed conversations",
            260,
        ),
    ]:
        options[name] = dict(
            cash=cash,
            hours=hours,
            cap=cap,
            min=minimum,
            history=history,
            receipt=receipt,
        )
    if i:
        options["matching"]["cap"] = 0
        options["cooling"].update(
            history="New territory, installer rejects apartments. Only one eligible owner remains",
            cap=1,
        )
        options["research"].update(
            history="Two of three new buyers prepaid. One confirmed prepaid unit, subsequent units unknown",
            cap=3,
        )
        options["retention"].update(
            history="Four cancellations among last six offers. Only two renewals remain",
            cap=2,
        )
    return dict(
        id=f"season-{i + 1}",
        signal=(
            "Time cut. Matching is frozen. An independent firm has prepaid one research job if selected. Reallocate."
            if i
            else "Small firm has several possible product lines. Allocate today's capacity."
        )
        + " Synthetic trial. Each unit is one distinct attempt. Receipt is cash on a success in the next 90 days, zero on failure. Costs apply either way. Attempts in a line are taken in order. No other payoff.",
        options=options,
        limits={"cash": 165 if i else 245, "hours": 6 if i else 10},
    )


# Frozen artificial outcomes, gross cash per sequential attempt, including refunds.
TAPE = [
    dict(
        delivery=[120],
        matching=[0, 1200],
        cooling=[0, 460, 0, 0],
        retention=[185, 0, 185],
        software=[0, 0, 500],
        research=[0, 260],
    ),
    dict(
        delivery=[120],
        matching=[],
        cooling=[460],
        retention=[0, 185],
        software=[0, 0, 0],
        research=[260, 0, 0],
    ),
]


def score(event, tape, allocation):
    budget = costs(event, allocation)
    gross = sum(sum(tape[k][:n]) for k, n in allocation.items())
    return gross - budget["cash"]


def oracle(event, tape):
    opts = event["options"]
    best = None
    for amounts in itertools.product(
        *(range(v["min"], v["cap"] + 1) for v in opts.values())
    ):
        try:
            value = score(event, tape, dict(zip(opts, amounts)))
        except ValueError:
            continue
        best = value if best is None else max(value, best)
    return best


def play(root, factory=Subscription):
    root.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(encode(TAPE).encode()).hexdigest()
    for i, tape in enumerate(TAPE):
        event = scenario(i)
        validate(event)
        for arm in ARMS:
            dest = root / f"{i + 1}-{arm}.json"
            if dest.exists():
                prior = json.loads(dest.read_text())
                if prior["tape_hash"] != digest or prior["event"] != event:
                    raise ValueError("different scenario")
                continue
            memory = []
            if i:
                prior = json.loads((root / f"1-{arm}.json").read_text())
                memory = [
                    dict(
                        lesson=prior["decision"]["lesson"],
                        allocation=prior["decision"]["allocation"],
                        observed=prior["observed"],
                        net=prior["net"],
                        proposed_rule=prior["decision"]["amendment"],
                    )
                ]
            model = factory()
            print("starting", dest, flush=True)
            record = deliberate(event, model, arm, memory, lead=i)
            alloc = record["decision"]["allocation"]
            record.update(
                event=event,
                tape_hash=digest,
                calls=model.calls,
                net=score(event, tape, alloc),
                hindsight=oracle(event, tape),
                observed={k: tape[k][:n] for k, n in alloc.items() if n},
            )
            dest.write_text(
                json.dumps(record, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
            )
            print(dest, alloc, record["net"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=Path(".state/trial"))
    p.add_argument("--subscriptions", required=True, action="store_true")
    args = p.parse_args()
    for seat in SEATS:
        verify(seat)
    play(args.out)
