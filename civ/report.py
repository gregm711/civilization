"""Offline proof verifier and self-contained local activity report."""

from collections import Counter
import hashlib
import json
from pathlib import Path
from .arena import scenario, score, oracle, TAPE
from .council import ARMS, costs, encode
from .models import SEATS
from .replay import replay

ROOT = Path(__file__).resolve().parents[1]


def verify_proof(folder):
    records = []
    for i, tape in enumerate(TAPE):
        event = scenario(i)
        best = oracle(event, tape)
        for arm in ARMS:
            d = json.loads((folder / f"{i + 1}-{arm}.json").read_text())
            a = d["decision"]["allocation"]
            checks = [
                d["event"] == event,
                d["arm"] == arm,
                d["chair"] == SEATS[i],
                len(d["calls"]) == 4,
                len(d["board"]) == 3,
                d["reserved"] == costs(event, a),
                d["observed"] == {k: tape[k][:n] for k, n in a.items() if n},
                d["net"] == score(event, tape, a),
                d["hindsight"] == best,
                d["tape_hash"] == hashlib.sha256(encode(TAPE).encode()).hexdigest(),
                sorted(c["seat"] for c in d["calls"])
                == sorted([SEATS[i]] * 4 if arm == "solo" else [*SEATS, SEATS[i]]),
            ]
            if not all(checks):
                raise ValueError("Invalid comparison record")
            records.append(d)
    return records


def verify_workshop(workshop):
    seats = Counter()
    history = []
    events = workshop["events"]
    if len(events) != 3 or len(workshop["decisions"]) != 3 or workshop["receipts"]:
        raise ValueError("expected three unresolved workshop records")
    hours = 0
    for i, (event, d) in enumerate(zip(events, workshop["decisions"])):
        usage = Counter(c["seat"] for c in d["calls"])
        spend = costs(d["event"], d["decision"]["allocation"])
        if (
            event["id"] != d["event"]["id"]
            or event["status"] != "decided"
            or usage != Counter([*SEATS, SEATS[i]])
            or d["chair"] != SEATS[i]
            or d["arm"] != "civilization"
            or d["reserved"] != spend
            or spend["cash"] != 0
            or d["inherited"] != history[::-1]
        ):
            raise ValueError("invalid workshop decision")
        if i < 2:
            expected = json.loads(
                (
                    ROOT / "examples" / ("discovery.json" if i == 0 else "shock.json")
                ).read_text()
            )
            if d["event"] != expected:
                raise ValueError("unexpected workshop input")
        elif not event["id"].startswith("pulse_") or spend["hours"]:
            raise ValueError("expected autonomous pulse")
        history.append(event["id"])
        seats.update(usage)
        hours += spend["hours"]
    if (
        workshop["outstanding"] != [0, hours]
        or dict(seats) != {s["seat"]: s["attempts"] for s in workshop["calls"]}
        or hours > workshop["policy"]["hours"]
        or sum(seats.values()) > workshop["policy"]["daily_calls"]
    ):
        raise ValueError("workshop accounting mismatch")


def summarize(runs):
    for arm in ARMS:
        group = [d for d in runs if d["arm"] == arm]
        calls = [c for d in group for c in d["calls"]]
        yield dict(
            arm=arm,
            net=sum(d["net"] for d in group),
            calls=len(calls),
            input_chars=sum(c["input_chars"] for c in calls),
            output_chars=sum(c["output_chars"] for c in calls),
            cli_seconds=round(sum(c["seconds"] for c in calls), 1),
            distinct_bids=[
                len({encode(b["bid"]["allocation"]) for b in d["board"] if "bid" in b})
                for d in group
            ],
            mean_absolute_error=round(
                sum(abs(d["net"] - d["decision"]["forecast"]) for d in group)
                / len(group),
                2,
            ),
        )


def report(data, path):
    path = Path(path)
    if path.suffix != ".html":
        raise ValueError("report must end in .html")
    path.parent.mkdir(parents=True, exist_ok=True)
    text = Path(__file__).with_name("template.html").read_text()
    path.write_text(text.replace("/*SNAPSHOT*/", encode(data).replace("<", "\\u003c")))
    print(path.resolve())


def demo():
    runs = verify_proof(ROOT / "proof")
    workshop = json.loads((ROOT / "proof" / "workshop.json").read_text())
    verify_workshop(workshop)
    for summary in summarize(runs):
        print(json.dumps(summary))
    replay_result = replay(
        ROOT / "examples/cases.csv", ROOT / "examples/observations.csv"
    )
    report(
        dict(workshop, experiment=runs, replay=replay_result), Path(".state/demo.html")
    )
