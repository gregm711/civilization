"""Owner limits, signal priority and bounded initiative. All times are UTC."""

import datetime as dt
import json
import re
import time

DAY = 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS budgets(version INTEGER PRIMARY KEY,stamp INTEGER,spec TEXT);
CREATE TABLE IF NOT EXISTS agenda(event TEXT PRIMARY KEY,kind TEXT,created INTEGER);
CREATE TABLE IF NOT EXISTS wakes(name TEXT PRIMARY KEY, stamp INTEGER, value TEXT);
CREATE TABLE IF NOT EXISTS draws(reading INTEGER,pool TEXT,window TEXT,reset INTEGER,points REAL,
 PRIMARY KEY(reading,pool,window));
"""
PRESETS = {
    "light": dict(day=1, week=5, keep=75, share=5, explore=False),
    "balanced": dict(day=3, week=14, keep=50, share=10, explore=True),
    "signals": dict(day=3, week=14, keep=50, share=10, explore=False),
}


def configure(db, settings, now=None):
    if (
        set(settings) != set(PRESETS["balanced"])
        or type(settings["explore"]) is not bool
    ):
        raise ValueError("unexpected budget")
    for k, limit in (("day", 1000), ("week", 7000), ("keep", 100), ("share", 100)):
        if type(settings[k]) is not int or not 0 <= settings[k] <= limit:
            raise ValueError(k)
    with db.db() as c:
        db.current(c)
        c.execute(
            "INSERT INTO budgets(stamp,spec) VALUES(?,?)",
            (int(time.time()) if now is None else now, json.dumps(settings)),
        )
        c.execute(
            "UPDATE events SET status='failed',error='budget changed',lease=NULL WHERE status='working'"
        )


def config(c):
    r = c.execute(
        "SELECT version,spec FROM budgets ORDER BY version DESC LIMIT 1"
    ).fetchone()
    return dict(version=r[0], **json.loads(r[1])) if r else None


def remember(c, name, now, value):
    c.execute(
        "INSERT OR REPLACE INTO wakes VALUES(?,?,?)", (name, now, json.dumps(value))
    )


def last(c, name):
    r = c.execute("SELECT stamp,value FROM wakes WHERE name=?", (name,)).fetchone()
    return (r[0], json.loads(r[1])) if r else (0, None)


def start_week(day):
    return day - ((day // DAY + 3) % 7) * DAY


def counts(c, now, p):
    limits = config(c)
    if not limits:
        return None
    day = now - now % DAY
    week = start_week(day)
    a, b = c.execute(
        "SELECT count(*),coalesce(sum(stamp>=?),0) FROM usage WHERE stamp>=?",
        (day, week),
    ).fetchone()
    day_cap = min(p["daily_calls"], 4 * limits["day"])
    week_cap = 4 * limits["week"]
    # Short teams consume one round while preserving exact call counts.
    today_rounds, week_rounds = c.execute(
        """SELECT count(DISTINCT CASE WHEN u.stamp>=? THEN coalesce(w.batch,u.lease) END),
          count(DISTINCT coalesce(w.batch,u.lease)) FROM usage u LEFT JOIN dispatches w ON w.lease=u.lease WHERE u.stamp>=?""",
        (day, week),
    ).fetchone()
    return dict(
        rounds_available=max(
            0,
            min(
                limits["day"] - today_rounds,
                limits["week"] - week_rounds,
                (day_cap - b + 3) // 4,
                (week_cap - a + 3) // 4,
            ),
        ),
        today_rounds=today_rounds,
        this_week_rounds=week_rounds,
        **limits,
        day_cap=day_cap,
        week_cap=week_cap,
        today=b,
        this_week=a,
        remaining=max(0, min(day_cap - b, week_cap - a)),
        day_reset=day + DAY,
        week_reset=week + 7 * DAY,
    )


def blockers(text):
    words = set(re.findall("[a-z0-9]{5,}", text.lower()))
    return words - set(
        "owner review verified evidence until after before while about their other needs missing observed existing first decision should current round grant authorization authorized check return waiting trigger receive available supply updated changed when portfolio settled events information experiment blocked".split()
    )


def initiative(c, now):
    # A material queued task never waits on an exploratory cooldown.
    rows = c.execute(
        "SELECT event,stamp,payload FROM decisions ORDER BY seq DESC LIMIT 8"
    ).fetchall()
    day = now - now % DAY
    next_at = day + 8 * 3600
    recent = c.execute(
        "SELECT max(stamp) FROM usage WHERE substr(event,1,6)='pulse_'"
    ).fetchone()[0]
    if recent is not None:
        next_at = max(next_at, recent - recent % DAY + DAY + 8 * 3600)
    evidence = c.execute("SELECT coalesce(max(stamp),0) FROM receipts").fetchone()[0]
    reason = "daily exploration"
    streak = 0
    for row in rows:
        if row["stamp"] <= evidence or not row["event"].startswith("pulse_"):
            break
        answer = json.loads(row["payload"])["decision"]
        if answer.get("allocation"):
            break
        streak += 1
    from .market import enabled

    # Only empty autonomous rounds can cool the entire exchange.
    if not enabled(c) and len(rows) >= 2 and rows[0]["stamp"] > evidence:
        a, b = [json.loads(r["payload"])["decision"].get("next", "") for r in rows[:2]]
        common = blockers(a) & blockers(b)
        if a.strip() and (a == b or len(common) >= 2):
            streak = max(streak, 1)
            reason = "repeated wake condition"
    if streak and rows:
        if reason == "daily exploration":
            reason = "no actionable exploration"
        next_at = max(next_at, rows[0]["stamp"] + min(7, 2**streak) * DAY)
    if next_at % DAY < 8 * 3600:
        next_at = next_at - next_at % DAY + 8 * 3600
    return next_at, reason


def kind(c, event):
    r = c.execute("SELECT kind FROM agenda WHERE event=?", (event,)).fetchone()
    if r:
        return r[0]
    return "explore" if event.startswith("pulse_") else "owner"


def first(c, now):
    from .market import enabled

    allow_team = bool(enabled(c) and (config(c) or {}).get("explore"))
    return c.execute(
        """SELECT e.* FROM events e LEFT JOIN agenda a ON e.id=a.event
      WHERE e.status='queued' AND e.due<=? AND (? OR coalesce(a.kind,'')!='experiment')
        AND (? OR coalesce(a.kind,'')!='work') AND NOT EXISTS (SELECT 1 FROM work_items w WHERE w.event=e.id AND w.created<=?)
      ORDER BY CASE WHEN a.kind='urgent' THEN 0 WHEN substr(e.id,1,6)='pulse_' THEN 3
        WHEN a.kind='work' THEN 5 WHEN a.kind='experiment' THEN 4 WHEN a.kind='signal' THEN 2 ELSE 1 END,e.due,e.rowid LIMIT 1""",
        (
            now,
            allow_team,
            enabled(c) and (not config(c) or config(c)["explore"]),
            now - 7 * DAY,
        ),
    ).fetchone()


def reserve_rounds(s):
    return max(0, min(2, s["day"] - 1, s["week"] - 1, (s["day_cap"] - 1) // 4))


def discretionary(s, lane):
    reserve = (
        reserve_rounds(s)
        if lane == "explore"
        else int(lane == "signal" and s["day_cap"] >= 8)
    )
    return max(0, s["remaining"] - 4 * reserve)


def gate(c, now, p, lane):
    s = counts(c, now, p)
    if not s:
        return None
    available_rounds = s["rounds_available"]
    if available_rounds < 1:
        return "daily or weekly call ceiling"
    if s["keep"] == 100 or s["share"] == 0:
        return "all capacity protected"
    if lane == "experiment":
        if not s["explore"] or available_rounds < 2:
            return "holding final round for urgent or owner work"
        if c.execute(
            "SELECT 1 FROM usage u JOIN agenda a ON a.event=u.event WHERE a.kind='experiment' AND u.stamp>=?",
            (now - now % DAY,),
        ).fetchone():
            return "one experiment per day"
    if lane == "explore":
        if not s["explore"]:
            return "signals only"
        from .market import enabled

        # A small exchange may choose a one-call investigation. Preserve emergency
        # slots when they actually fit, instead of excluding all initiative.
        reserve = reserve_rounds(s) if enabled(c) else 2
        if available_rounds <= reserve:
            return "holding remaining rounds for new evidence"
        if now < initiative(c, now)[0]:
            return "exploration cooldown"
    if lane in ("work", "signal") and available_rounds < 2 and s["day_cap"] >= 8:
        return "holding final round for urgent or owner work"
    return None


def record_draws(c, rows, now):
    """One debit per sampled pool/window/round reading. Do not charge idle intervals."""
    if not config(c):
        return
    for r in rows:
        if r.get("issue"):
            continue
        alias, pool = r["alias"], r["pool"]
        # Pair the latest active reading with the first post-run sample.
        prior = c.execute(
            """SELECT readings.seq,observations FROM readings JOIN attempts ON attempts.reading=readings.seq
            WHERE attempts.alias=? AND attempts.stamp>=? AND attempts.stamp >= (SELECT min(stamp) FROM budgets) ORDER BY readings.seq DESC LIMIT 1""",
            (alias, now - 8 * DAY),
        ).fetchone()
        if not prior:
            continue
        old = next((v for v in json.loads(prior[1]) if v["alias"] == alias), None)
        if not old:
            continue
        for w in r["windows"]:
            if not w["applies"]:
                continue
            before = next((x for x in old["windows"] if x["name"] == w["name"]), None)
            if not before:
                continue
            if before["reset"] and before["reset"] <= now:
                continue
            amount = max(0, round(before["left"] - w["left"], 4))
            c.execute(
                "INSERT OR IGNORE INTO draws VALUES(?,?,?,?,?)",
                (prior[0], pool, w["name"], before["reset"] or w["reset"], amount),
            )


def protect(c, rows, now):
    rule = config(c)
    if not rule:
        return
    for r in rows:
        r["reserve"] = max(r["reserve"], rule["keep"])
        if r.get("issue"):
            continue
        for w in r["windows"]:
            if not w["applies"]:
                continue
            total = c.execute(
                """SELECT coalesce(sum(points),0) FROM draws WHERE pool=? AND window=?
                AND (reset IS NULL OR reset>?)""",
                (r["pool"], w["name"], now),
            ).fetchone()[0]
            w.update(draw=round(total, 4), allowance=rule["share"])
            if total >= rule["share"]:
                r["budget_hold"] = True


def summary(c, now, p):
    s = counts(c, now, p)
    if not s:
        return None
    next_at, reason = initiative(c, now)
    row = first(c, now)
    lane = kind(c, row["id"]) if row else "explore"
    waiting = gate(c, now, p, lane)
    if c.execute("SELECT 1 FROM controls WHERE name='pause' AND value=1").fetchone():
        waiting = "paused"
    elif c.execute(
        "SELECT 1 FROM events WHERE status='working' AND until_ts>?", (now,)
    ).fetchone():
        waiting = "working"
    history = [
        dict(r)
        for r in c.execute(
            """SELECT coalesce(a.kind,CASE WHEN substr(u.event,1,6)='pulse_' THEN 'explore' ELSE 'owner' END) AS lane,
      count(*) AS calls FROM usage u LEFT JOIN agenda a ON u.event=a.event WHERE stamp>=? GROUP BY lane""",
            (s["week_reset"] - 7 * DAY,),
        )
    ]
    return dict(
        **s,
        at=now,
        earliest_exploration=next_at,
        reason=reason,
        lane=lane,
        state=waiting or "eligible for provider checks",
        weekly_mix=history,
        monitor=last(c, "monitor"),
        heartbeat=last(c, "heartbeat"),
        next_check=last(c, "retry")[1],
    )


def focus(c, now):
    date = dt.datetime.fromtimestamp(now, dt.timezone.utc)
    prior = c.execute(
        "SELECT max(stamp) FROM usage WHERE substr(event,1,6)='pulse_'"
    ).fetchone()[0]
    if prior and dt.datetime.fromtimestamp(prior, dt.timezone.utc).month != date.month:
        return "Review the portfolio and reallocate paper capacity for the new month."
    if prior and prior < start_week(now - now % DAY):
        return "Review last week's decisions and outcomes. Identify duplicate work and propose one test of an improved institution."
    # Weighted fair selection over discretionary work. Urgent and existing work are separate.
    topics = {
        "discovery": (
            20,
            "Discover an original opportunity and the cheapest evidence that could disprove it.",
        ),
        "capability": (15, "Develop a reusable capability for multiple projects."),
        "institution": (
            10,
            "Test a change to the decision process using prior outcomes.",
        ),
    }
    seen = dict(
        c.execute(
            "SELECT value,count(*) FROM wakes WHERE name LIKE 'topic:%' GROUP BY value"
        )
    )
    k = min(topics, key=lambda key: (seen.get(json.dumps(key), 0) + 1) / topics[key][0])
    remember(c, "topic:" + str(now), now, k)
    return topics[k][1]


def notice(db, name, signal, now, urgent=False):
    """Coalesce repeated automatic signals while the previous notice remains queued."""
    if (
        not re.fullmatch("[a-z0-9_]{1,30}", name)
        or not signal.strip()
        or len(signal) > 2000
    ):
        raise ValueError("invalid notice")
    with db.db() as c:
        if db.paused(c) or not config(c):
            return False
        prefix = f"notice_{name}_"
        prior = c.execute(
            "SELECT id FROM events WHERE status='queued' AND substr(id,1,?)=?",
            (len(prefix), prefix),
        ).fetchone()
        key = prior[0] if prior else prefix + str(now)
        body = dict(
            id=key,
            signal=signal,
            options={
                "review": dict(
                    cap=1, cash=0, hours=0, description="Internal evidence review only"
                )
            },
            limits=dict(cash=0, hours=0),
        )
        if prior:
            c.execute("UPDATE events SET body=? WHERE id=?", (json.dumps(body), key))
            if urgent:
                c.execute("UPDATE agenda SET kind='urgent' WHERE event=?", (key,))
            return False
        if not c.execute(
            "INSERT OR IGNORE INTO events(id,body,due,status) VALUES(?,?,?,'queued')",
            (key, json.dumps(body), now),
        ).rowcount:
            return False
        c.execute(
            "INSERT INTO agenda VALUES(?,?,?)",
            (key, "urgent" if urgent else "signal", now),
        )
        return True
