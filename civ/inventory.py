"""Append-only aggregate observations and owner-limited paper allocations."""

import json
import math
import re
import time
from .council import encode

SCHEMA = """
CREATE TABLE IF NOT EXISTS inventories(revision INTEGER PRIMARY KEY, stamp INTEGER, data TEXT);
CREATE TABLE IF NOT EXISTS holds(event TEXT, resource TEXT, units INTEGER, PRIMARY KEY(event,resource));
"""


def number(n):
    return type(n) in (int, float) and math.isfinite(n) and 0 <= n <= 1e12


def publish(db, records, now=None):
    now = int(time.time()) if now is None else now
    rows = {}
    for r in records:
        if (
            not isinstance(r, dict)
            or not {"name", "observed", "unit", "stamp", "ttl"} <= r.keys()
            or not isinstance(r["unit"], str)
            or not r["unit"].strip()
        ):
            raise ValueError("incomplete resource")
        k = r["name"]
        if (
            not isinstance(k, str)
            or not re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,60}", k)
            or k in rows
        ):
            raise ValueError("invalid resource name")
        if set(r) - set(
            "name observed unit limit used note reset stamp ttl grant".split()
        ):
            raise ValueError("unexpected field")
        for f in ("note", "unit", "reset"):
            if r.get(f) is not None and (
                not isinstance(r[f], str)
                or len(r[f]) > 310
                or "@" in r[f]
                or "://" in r[f]
            ):
                raise ValueError("unsafe label")
        for f in ("observed", "limit", "used"):
            if r.get(f) is not None and not number(r[f]):
                raise ValueError("invalid quantity")
        if (
            type(r["stamp"]) is not int
            or not 0 <= r["stamp"] <= now
            or type(r["ttl"]) is not int
            or not 1 <= r["ttl"] <= 604800
        ):
            raise ValueError("invalid observation time")
        grant = r.get("grant", 0)
        if (
            type(grant) is not int
            or grant < 0
            or grant > 0
            and (not number(r["observed"]) or grant > r["observed"])
        ):
            raise ValueError("invalid paper grant")
        rows[k] = dict(r, grant=grant)
    data = encode(rows)
    if not rows or len(data.encode()) > 60000:
        raise ValueError("inventory size")
    with db.db() as c:
        return c.execute(
            "INSERT INTO inventories(stamp,data) VALUES(?,?)", (now, data)
        ).lastrowid


def current(c, now):
    data = c.execute(
        "SELECT revision,stamp,data FROM inventories ORDER BY revision DESC LIMIT 1"
    ).fetchone()
    if not data:
        return None
    revision, stamp, raw = data
    rows = json.loads(raw)
    previous = c.execute(
        "SELECT data FROM inventories WHERE revision<? ORDER BY revision DESC LIMIT 1",
        (revision,),
    ).fetchone()
    previous = json.loads(previous[0]) if previous else {}
    held = dict(
        c.execute(
            "SELECT resource,sum(units) FROM holds JOIN events ON holds.event=events.id WHERE status IN ('decided','working') GROUP BY resource"
        )
    )
    for name, r in rows.items():
        prior = previous.get(name)
        if (
            prior
            and prior["unit"] == r["unit"]
            and prior.get("reset") == r.get("reset")
            and prior["stamp"] < r["stamp"]
            and number(prior["observed"])
            and number(r["observed"])
        ):
            r["change"] = round(r["observed"] - prior["observed"], 4)
            r["previous_stamp"] = prior["stamp"]
        expires = r["stamp"] + r["ttl"]
        stale = not r["stamp"] <= now < expires
        r.update(
            stale=stale,
            held=held.get(name, 0),
            free=max(0, r["grant"] - held.get(name, 0)) if not stale else 0,
        )
    return dict(
        revision=revision,
        stamp=stamp,
        rows=rows,
        orphan_holds={k: v for k, v in held.items() if k not in rows},
    )


def compact(snapshot):
    result = {}
    for k, r in snapshot["rows"].items():
        if r["stale"]:
            result[k] = {"stale": True, "free": 0}
            continue
        result[k] = {
            f: r[f]
            for f in (
                "observed",
                "unit",
                "limit",
                "used",
                "note",
                "reset",
                "change",
                "previous_stamp",
                "held",
                "free",
            )
            if r.get(f) not in (None, "")
        }
    return dict(
        revision=snapshot["revision"],
        as_of_utc_epoch=snapshot["stamp"],
        resources=result,
        orphan_holds=snapshot["orphan_holds"],
    )


def prepare(c, event, now):
    snapshot = current(c, now)
    if snapshot:
        event["inventory"] = compact(snapshot)
    for opt in event["options"].values():
        for key, units in opt.get("resources", {}).items():
            free = (snapshot or {}).get("rows", {}).get(key, {}).get("free", 0)
            opt["cap"] = min(opt["cap"], free // units)
    return snapshot["revision"] if snapshot else None


def reserve(c, job, allocation, now):
    totals = {}
    for option, n in allocation.items():
        for k, units in job["event"]["options"][option].get("resources", {}).items():
            totals[k] = totals.get(k, 0) + units * n
    snapshot = current(c, now)
    if (snapshot or {}).get("revision") != job.get("inventory_revision"):
        raise RuntimeError("inventory changed")
    for k, n in totals.items():
        if not n:
            continue
        if n > (snapshot or {}).get("rows", {}).get(k, {}).get("free", 0):
            raise ValueError("resource unavailable")
        c.execute("INSERT INTO holds VALUES (?,?,?)", (job["event"]["id"], k, n))
    return totals
