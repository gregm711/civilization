"""Private subscription profiles. Aliases select credentials, pools share budgets."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import time
from .models import PROVIDERS, SEATS, MODELS
from . import meters, cadence

TTL = 900
SCHEMA = """
CREATE TABLE IF NOT EXISTS fleet_secret (singleton INTEGER PRIMARY KEY, salt BLOB);
CREATE TABLE IF NOT EXISTS bindings (alias TEXT PRIMARY KEY, provider TEXT, identity TEXT, pool TEXT);
CREATE TABLE IF NOT EXISTS readings (seq INTEGER PRIMARY KEY, observed INTEGER, config TEXT, observations TEXT);
CREATE TABLE IF NOT EXISTS attempts (event TEXT, lease TEXT, stamp INTEGER, provider TEXT, alias TEXT, pool TEXT, reading INTEGER);
CREATE INDEX IF NOT EXISTS attempts_time ON attempts(stamp);
"""


def path(db):
    return db.path.with_suffix(".subscriptions.json")


def profiles(db):
    file = path(db)
    if not file.exists():
        with db.db() as c:
            if c.execute("SELECT 1 FROM readings LIMIT 1").fetchone():
                raise ValueError("missing subscription profile file")
        return {}
    return validate(json.loads(file.read_text()))


def validate(raw):
    if not isinstance(raw, list) or not raw:
        raise ValueError("expected profiles")
    out = {}
    for r in raw:
        if set(r) - {
            "alias",
            "provider",
            "pool",
            "directory",
            "reserve",
            "daily_calls",
            "enabled",
        }:
            raise ValueError("unexpected subscription setting")
        alias = r["alias"]
        pool = r.get("pool", alias)
        if (
            any(not re.fullmatch("[a-z][a-z0-9_-]{0,31}", v) for v in (pool, alias))
            or alias in out
            or r["provider"] not in PROVIDERS
        ):
            raise ValueError("invalid subscription profile")
        p = {"reserve": 0, "daily_calls": None, "enabled": True, "pool": pool, **r}
        if (
            type(p["enabled"]) is not bool
            or type(p["reserve"]) is not int
            or not 0 <= p["reserve"] <= 100
        ):
            raise ValueError("invalid profile controls")
        if p["daily_calls"] is not None and (
            type(p["daily_calls"]) is not int or not 0 <= p["daily_calls"] <= 10**6
        ):
            raise ValueError("invalid call cap")
        if "directory" in p:
            d = Path(p["directory"]).expanduser()
            if not d.is_absolute():
                raise ValueError("use an absolute profile directory")
            p["directory"] = str(d.resolve())
        if any(
            x["provider"] != p["provider"] and x["pool"] == pool for x in out.values()
        ):
            raise ValueError("a quota pool must belong to one provider")
        out[alias] = p
    return out


def digest(profiles):
    return hashlib.sha256(json.dumps(profiles, sort_keys=True).encode()).hexdigest()


def fingerprint(salt, p, identity):
    return hmac.digest(salt, (p["provider"] + "\0" + identity).encode(), "sha256").hex()


def refresh(db, probe=meters.inspect):
    profiles_by_name = profiles(db)
    if not profiles_by_name:
        raise ValueError("create a local subscription profile file first")
    with db.db() as c:
        c.execute("INSERT OR IGNORE INTO fleet_secret VALUES(1,?)", (os.urandom(32),))
        salt = c.execute("SELECT salt FROM fleet_secret").fetchone()[0]

    def measure(p):
        row = {k: v for k, v in p.items() if k != "directory"}
        if not p["enabled"]:
            return row | {"issue": "disabled"}
        try:
            if p.get("directory") and not Path(p["directory"]).is_dir():
                raise FileNotFoundError
            identity, data = probe(p)
            return row | data | dict(key=fingerprint(salt, p, identity))
        except Exception as exc:
            return row | dict(issue="meter unavailable (" + type(exc).__name__ + ")")

    with ThreadPoolExecutor(4) as executor:
        rows = list(executor.map(measure, profiles_by_name.values()))
    if profiles(db) != profiles_by_name:
        raise RuntimeError("profile file changed")
    now = int(time.time())
    with db.db() as c:
        if c.execute(
            "SELECT 1 FROM events WHERE status='working' AND until_ts>?", (now,)
        ).fetchone():
            raise RuntimeError("wait for active round")
        seen = set()
        prior = c.execute(
            "SELECT observations FROM readings ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        prev = {r["alias"]: r for r in json.loads(prior[0])} if prior else {}
        for r in rows:
            key = r.pop("key", None)
            if not key:
                continue
            alias = r["alias"]
            pin = c.execute(
                "SELECT identity,pool FROM bindings WHERE alias=?", (alias,)
            ).fetchone()
            existing = c.execute(
                "SELECT pool FROM bindings WHERE identity=?", (key,)
            ).fetchone()
            if pin and tuple(pin) != (key, r["pool"]):
                r["issue"] = "account or pool changed"
            elif existing and existing[0] != r["pool"] or key in seen:
                r["issue"] = "duplicate account"
            else:
                seen.add(key)
                c.execute(
                    "INSERT OR IGNORE INTO bindings VALUES(?,?,?,?)",
                    (alias, r["provider"], key, r["pool"]),
                )
                old = prev.get(alias, {})
                if old.get("model") and r.get("model") and old["model"] != r["model"]:
                    r["previous_model"] = old["model"]
                elif old.get("previous_model"):
                    r["previous_model"] = old["previous_model"]
                for w in r["windows"]:
                    last = next(
                        (x for x in old.get("windows", []) if x["name"] == w["name"]),
                        None,
                    )
                    if (
                        not old.get("issue")
                        and last
                        and w["reset"]
                        and last["reset"] == w["reset"]
                        and r["stamp"] > old["stamp"]
                    ):
                        w.update(
                            delta_used=round(last["left"] - w["left"], 4),
                            since=old["stamp"],
                        )
        cadence.record_draws(c, rows, now)
        c.execute(
            "INSERT INTO readings(observed,config,observations) VALUES(?,?,?)",
            (now, digest(profiles_by_name), json.dumps(rows, allow_nan=False)),
        )
        return status(c, now)


def status(c, now):
    latest = c.execute("SELECT * FROM readings ORDER BY seq DESC LIMIT 1").fetchone()
    if not latest:
        return None
    rows = json.loads(latest["observations"])
    cadence.protect(c, rows, now)
    day = now - now % 86400
    used = dict(
        c.execute(
            "SELECT alias,count(*) FROM attempts WHERE stamp>=? GROUP BY alias", (day,)
        )
    )
    pool_used = dict(
        c.execute(
            "SELECT pool,count(*) FROM attempts WHERE stamp>=? GROUP BY pool", (day,)
        )
    )
    # An unreadable member could hide a stricter reserve or an unmeasured draw.
    unavailable = (
        {r["pool"] for r in rows if r.get("issue") and r["enabled"]}
        if cadence.config(c)
        else set()
    )
    pools = {}
    for r in rows:
        r["calls"] = used.get(r["alias"], 0)
        if r.get("issue"):
            continue
        active = [w for w in r["windows"] if w["applies"]]
        if r["pool"] in unavailable:
            r["issue"] = "shared pool meter unavailable"
        elif r.get("budget_hold"):
            r["issue"] = "owner window allocation reached"
        elif not active or r["blocked"]:
            r["issue"] = "blocked by provider"
        elif not r["stamp"] <= now < r["stamp"] + TTL or any(
            w["reset"] is not None and w["reset"] <= now for w in active
        ):
            r["issue"] = "refresh required"
        else:
            left = min(w["left"] for w in active)
            r["headroom"] = round(left - r["reserve"], 4)
            if r["headroom"] <= 0:
                r["issue"] = "at reserve"
        pools.setdefault(r["pool"], []).append(r)
    for pool, group in pools.items():
        limits = [r["daily_calls"] for r in group if r["daily_calls"] is not None]
        cap = min(limits) if limits else None
        headroom = min(r.get("headroom", 0) for r in group)
        for r in group:
            r.update(pool_calls=pool_used.get(pool, 0), pool_cap=cap, headroom=headroom)
            if r.get("issue"):
                continue
            if headroom <= 0:
                r["issue"] = "shared pool unavailable"
            elif cap is not None and r["pool_calls"] >= cap:
                r["issue"] = "local pool limit"
    totals = dict(
        c.execute(
            "SELECT seat,count(*) FROM usage WHERE stamp>=? GROUP BY seat", (day,)
        )
    )
    return dict(
        as_of=now,
        by_provider=totals,
        local_calls=sum(totals.values()),
        unassigned=sum(totals.values()) - sum(used.values()),
        seq=latest["seq"],
        stamp=latest["observed"],
        ttl=TTL,
        profiles=rows,
        pools=len(pools),
        ready=len({r["pool"] for r in rows if not r.get("issue")}),
    )


def route(snapshot, needs):
    """Keep one account per provider during a round. Do not retry on another identity."""
    chosen = {}
    for provider, n in needs.items():
        if not n:
            continue
        options = [
            r
            for r in snapshot["profiles"]
            if r["provider"] == provider
            and not r.get("issue")
            and (r["pool_cap"] is None or r["pool_calls"] + n <= r["pool_cap"])
        ]
        if not options:
            return None
        best = min(
            options,
            key=lambda r: (-r["headroom"], r["pool_calls"], r["calls"], r["alias"]),
        )
        chosen[provider] = best["alias"]
    return chosen


def selectors(c):
    """Last observed model IDs, without identity, paths or usage data."""
    row = c.execute(
        "SELECT observations FROM readings ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    if not row:
        return {seat: [MODELS[seat]] for seat in SEATS}
    result = {}
    for p in json.loads(row[0]):
        if p.get("model") and not p.get("issue"):
            result.setdefault(p["provider"], set()).add(p["model"])
    return {seat: sorted(values) for seat, values in result.items()}


def public(snapshot):
    return [
        dict(
            alias=r["alias"],
            provider=r["provider"],
            pool=r["pool"],
            model=r.get("model"),
            previous_model=r.get("previous_model"),
            status=r.get("issue", "ready"),
            calls=r["calls"],
            remaining={
                w["name"]: w["left"] for w in r.get("windows", []) if w["applies"]
            }
            if not r.get("issue")
            else {},
        )
        for r in snapshot["profiles"]
    ]


def check_config(c, config):
    row = c.execute("SELECT config FROM readings ORDER BY seq DESC LIMIT 1").fetchone()
    if (row and (not config or row[0] != digest(config))) or (not row and config):
        raise ValueError("refresh subscriptions after configuration changes")


def route_key(job, seat, slot):
    if slot is not None and str(slot) in job.get("routes", {}):
        return str(slot)
    return seat


def charge(c, job, seat, now, slot=None):
    if not job.get("routes"):
        return
    snapshot = status(c, now)
    alias = job["routes"][route_key(job, seat, slot)]
    r = next(x for x in snapshot["profiles"] if x["alias"] == alias)
    if snapshot["seq"] != job["reading"] or r.get("issue") or r["provider"] != seat:
        raise RuntimeError("subscription unavailable")
    c.execute(
        "INSERT INTO attempts VALUES(?,?,?,?,?,?,?)",
        (job["event"]["id"], job["key"], now, seat, alias, r["pool"], snapshot["seq"]),
    )


def verify_identity(db, p):
    if p["provider"] == "codex":
        info = meters.rpc(p)
        identity, _ = meters.who(p, info)
        windows, blocked = meters.codex_windows(info[2])
        if (
            blocked
            or not windows
            or any(w["left"] <= p.get("reserve", 0) for w in windows)
        ):
            raise RuntimeError("Codex currently unavailable")
    else:
        identity, _ = meters.who(p)
        if p["provider"] == "grok":
            _, weekly = meters.grok_usage(p)
            if weekly["left"] <= p.get("reserve", 0):
                raise RuntimeError("Grok currently unavailable")
    with db.db() as c:
        key = c.execute("SELECT salt FROM fleet_secret").fetchone()[0]
        expected = c.execute(
            "SELECT identity FROM bindings WHERE alias=?", (p["alias"],)
        ).fetchone()[0]
    if not hmac.compare_digest(fingerprint(key, p, identity), expected):
        raise RuntimeError("account changed")


def prepare(db, now):
    """Poll on demand. Idle loops must never run usage commands once per tick."""
    config = profiles(db)
    if not config:
        return
    with db.db() as c:
        if (
            db.paused(c)
            or c.execute(
                "SELECT 1 FROM events WHERE status='working' AND until_ts>?", (now,)
            ).fetchone()
        ):
            return
        if not c.execute(
            "SELECT 1 FROM events WHERE status='queued' AND due<=?", (now,)
        ).fetchone():
            return
        if (
            c.execute(
                "SELECT count(*) FROM usage WHERE stamp>=?", (now - now % 86400,)
            ).fetchone()[0]
            + 1
            > db.current(c)[1]["daily_calls"]
        ):
            return
        row = cadence.first(c, now)
        if row and cadence.gate(c, now, db.current(c)[1], cadence.kind(c, row["id"])):
            return
        data = c.execute(
            "SELECT seq,observed,config,observations FROM readings ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        if (
            data
            and data["config"] == digest(config)
            and 0 <= now - data["observed"] < 120
            and all(
                r.get("model") or r.get("issue")
                for r in json.loads(data["observations"])
            )
        ):
            if not c.execute(
                "SELECT 1 FROM attempts WHERE reading=?", (data["seq"],)
            ).fetchone():
                return
    refresh(db)


def selected(db, routes):
    config = profiles(db)
    with db.db() as c:
        check_config(c, config)
        latest = c.execute(
            "SELECT observations FROM readings ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        for r in json.loads(latest[0]):
            config[r["alias"]]["model"] = r.get("model")
        rule = cadence.config(c)
        if rule:
            for p in config.values():
                p["reserve"] = max(p["reserve"], rule["keep"])
    return {provider: config[alias] for provider, alias in routes.items()}
