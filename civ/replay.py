"""Executable interpretation of the workshop's two-slot proposal. Local CSV only."""

import argparse
import csv
import json
from pathlib import Path


def read(path, columns):
    with path.open(newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != ["id", *columns]:
            raise ValueError("wrong columns or order")
        result = {}
        for raw in reader:
            key = raw.pop("id")
            if not key or key in result or None in raw:
                raise ValueError("invalid or duplicate id")
            values = {k: int(v) for k, v in raw.items()}
            for k, (lo, hi) in columns.items():
                if not lo <= values[k] <= hi:
                    raise ValueError(k)
            result[key] = values
    if len(result) != 10:
        raise ValueError("expected ten completed cases")
    return result


def select(path):
    # Only discretionary, non-emergency opportunities belong in the fixture.
    rows = read(
        path,
        dict(
            request=(0, 1),
            license=(0, 1),
            access=(0, 1),
            remote=(0, 1),
            rework=(0, 1),
            urgency=(0, 2),
            value=(0, 2),
        ),
    )
    eligible = [
        k
        for k, r in rows.items()
        if r["request"]
        and r["license"]
        and r["access"]
        and not r["remote"]
        and not r["rework"]
    ]
    if len(eligible) < 2:
        raise ValueError("not enough eligible cases")
    ranked = sorted(
        eligible, key=lambda k: rows[k]["urgency"] + rows[k]["value"], reverse=True
    )
    return set(rows), eligible[:2], ranked[:2], eligible


def replay(cases, observations):
    ids, first, ranked, eligible = select(cases)
    actual = read(
        observations, dict(matched=(0, 1), settled=(0, 10**8), minutes=(1, 10000))
    )
    if ids != actual.keys():
        raise ValueError("case sets differ")

    def paid(k):
        return actual[k]["settled"] if actual[k]["matched"] else 0

    def result(pair, extra):
        minutes = sum(actual[k]["minutes"] for k in pair) + extra
        hits = sum(bool(paid(k)) for k in pair)

        def rate(fees):
            return round(fees * 60 / minutes - 30, 2)

        return dict(
            selected=pair,
            hits=hits,
            minutes=minutes,
            commission_net_per_hour=rate(sum(paid(k) for k in pair) * 0.08),
            flat_net_per_hour=rate(hits * 100),
        )

    logging_minutes = 5
    base = result(first, 0)
    candidate = result(ranked, logging_minutes)
    missed = [k for k in eligible if k not in ranked and paid(k)]
    stops = []
    if candidate["commission_net_per_hour"] <= base["commission_net_per_hour"]:
        stops.append("no commission uplift")
    if len(missed) > 1:
        stops.append("more than one missed settlement")
    if sum(not r["matched"] for r in actual.values()) > 5:
        stops.append("unmatched majority")
    if logging_minutes > 0.15 * (
        base["minutes"] - candidate["minutes"] + logging_minutes
    ):
        stops.append("logging overhead")
    return dict(fifo=base, ranked=candidate, missed=missed, stop=stops)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("cases", type=Path)
    cli.add_argument("observations", type=Path)
    args = cli.parse_args()
    print(json.dumps(replay(args.cases, args.observations), indent=2))
