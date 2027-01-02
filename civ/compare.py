"""Owner-invoked model trial. Shares the ledger, never the live business history."""

import re
import time
import uuid
from . import cadence, fleet, evolution
from .arena import scenario, TAPE, score
from .models import MODELS, Subscription
from .council import encode

SCHEMA = """CREATE TABLE IF NOT EXISTS model_checks(
 event TEXT PRIMARY KEY,stamp INTEGER,provider TEXT,report TEXT);"""
FAMILIES = {
    "codex": r"gpt-[0-9][a-z0-9.-]*",
    "claude": r"claude-opus-[0-9][a-z0-9.-]*",
    "grok": r"grok-5(?:-beta)?",
    "gemini": r"gemini-[0-9][a-z0-9.-]*",
}


def claim(db, provider, now):
    config = fleet.profiles(db)
    with db.db() as c:
        version, p = db.current(c)
        if (
            not config
            or not cadence.config(c)
            or db.paused(c)
            or cadence.gate(c, now, p, "owner")
            or cadence.counts(c, now, p)["remaining"] < 4
        ):
            raise ValueError(
                "requires active metered budget with one full round available"
            )
        if (
            cadence.first(c, now)
            or c.execute("SELECT 1 FROM events WHERE status='working'").fetchone()
        ):
            raise ValueError("pending work takes priority")
        if (
            c.execute(
                "SELECT count(*) FROM usage WHERE stamp>=? AND seat=?",
                (now - now % 86400, provider),
            ).fetchone()[0]
            + 4
            > p["daily_per_seat"]
        ):
            raise ValueError("provider cap")
        fleet.check_config(c, config)
        snap = fleet.status(c, now)
        routes = fleet.route(snap, {provider: 4})
        if not routes:
            raise ValueError("provider unavailable")
        baseline = next(
            r.get("model") or MODELS[provider]
            for r in snap["profiles"]
            if r["alias"] == routes[provider]
        )
        key = uuid.uuid4().hex
        event = "compare_" + key
        c.execute(
            "INSERT INTO events(id,body,due,status,lease,until_ts,attempt) VALUES(?,?,?,'working',?,?,1)",
            (event, encode(dict(id=event)), now, key, now + 900),
        )
        c.execute("INSERT INTO agenda VALUES(?,'comparison',?)", (event, now))
        return dict(
            baseline=baseline,
            policy=p,
            version=version,
            event={"id": event},
            key=key,
            method=evolution.state(c),
            routes=routes,
            reading=snap["seq"],
        )


def run(db, provider, candidate, clock=lambda: int(time.time()), factory=Subscription):
    if not re.fullmatch(FAMILIES[provider], candidate) or len(candidate) > 65:
        raise ValueError("specify a different compatible model in the metered family")
    with db.db() as c:
        if (
            db.paused(c)
            or not cadence.config(c)
            or cadence.gate(c, clock(), db.current(c)[1], "owner")
        ):
            raise ValueError("check pause and budget")
    fleet.refresh(db)
    job = claim(db, provider, clock())
    try:
        profiles = fleet.selected(db, job["routes"])
        models = (job["baseline"], candidate)
        if candidate == models[0]:
            raise ValueError("candidate already in use")
        brains = {m: factory(models={provider: m}, profiles=profiles) for m in models}
        results = {m: [] for m in models}
        for i, tape in enumerate(TAPE):
            case = scenario(i)
            prompt = (
                "Offline simulated allocation. No tools or external actions. Maximize expected net subject to caps and minimums. Return only JSON with allocation (id to positive integer quantity) and numeric forecast in dollars after costs. "
                + encode(case)
            )
            for m in models if i == 0 else models[::-1]:
                fleet.verify_identity(db, profiles[provider])
                db.charge(job, provider, clock())
                try:
                    answer = brains[m](provider, prompt)
                    value = score(case, tape, answer["allocation"])
                    forecast = answer["forecast"]
                    if type(forecast) not in (int, float) or not abs(forecast) <= 1e10:
                        raise ValueError("forecast")
                    entry = dict(
                        valid=True,
                        allocation=answer["allocation"],
                        simulated_net=value,
                        absolute_error=abs(forecast - value),
                    )
                except (KeyError, TypeError, ValueError, AttributeError):
                    entry = dict(valid=False)
                results[m].append(entry)
        report = dict(baseline=models[0], candidate=models[1], cases=results)
        with db.db() as c:
            db.check(c, job, clock())
            c.execute(
                "INSERT INTO model_checks VALUES(?,?,?,?)",
                (job["event"]["id"], clock(), provider, encode(report)),
            )
            c.execute(
                "UPDATE events SET status='released',lease=NULL WHERE lease=?",
                (job["key"],),
            )
        return report
    except Exception as exc:
        db.fail(job, type(exc).__name__)
        raise
    finally:
        fleet.refresh(db)
