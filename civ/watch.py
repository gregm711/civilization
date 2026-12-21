"""Local scheduler. A wake does not imply a model call."""

from . import cadence, market, lab, allocation, frontier
from .commons import pulse
from .worker import step
import time


def review(db, now):
    """Only react to a newly recorded settlement, never backfill historic events."""
    with db.db() as c:
        if db.paused(c):
            return
        stamp, latest = cadence.last(c, "receipt")
        seq = c.execute("SELECT coalesce(max(rowid),0) FROM receipts").fetchone()[0]
        if latest is None:
            cadence.remember(c, "receipt", now, seq)
            return
    if seq <= latest:
        return
    cadence.notice(
        db,
        "settlement",
        "New owner-reported settlement evidence in the ledger. Compare actual net with the forecast and determine whether this changes a decision. No new permissions.",
        now,
        urgent=True,
    )
    with db.db() as c:
        cadence.remember(c, "receipt", now, seq)


def observe(db, name, signals, now):
    """Counts must be monotonic within a cycle. Seed silently on first observation."""
    if not signals or not all(type(n) is int and n >= 0 for n in signals.values()):
        raise ValueError("invalid counts")
    with db.db() as c:
        if db.paused(c):
            return False
        stamp, prev = cadence.last(c, name)
        if prev and stamp // cadence.DAY != now // cadence.DAY:
            prev = {k: 0 for k in signals}
        if not prev:
            cadence.remember(c, name, now, signals)
            return False
        delta = {
            k: n - prev[k] for k, n in signals.items() if k in prev and n > prev[k]
        }
        cadence.remember(
            c, name, now, {k: max(prev.get(k, 0), n) for k, n in signals.items()}
        )
    if not delta:
        return False
    # Labels come from a fixed collector map, never message content.
    return cadence.notice(
        db,
        name,
        "An aggregate counter increased since the previous observation. "
        + str(delta)
        + ". Confirm classification, duplicates and intent before recommending a change. These are signals only. Do not infer a sale or contact anyone.",
        now,
        urgent=bool(delta.get("opportunities")),
    )


def tick(db, refresh, after, monitor=None, clock=lambda: int(time.time()), run=step):
    """One bounded pass. Keep provider requests outside the database lock."""
    now = clock()
    with db.db() as c:
        if not cadence.config(c):
            raise ValueError("configure an owner budget before starting the watcher")
        if db.paused(c):
            return "paused"
        if c.execute(
            "SELECT 1 FROM events WHERE status='working' AND until_ts>?", (now,)
        ).fetchone():
            return "busy"
        c.execute(
            "UPDATE events SET status='failed',lease=NULL,error='expired lease' WHERE status='working' AND until_ts<=?",
            (now,),
        )
        last, _ = cadence.last(c, "monitor_attempt")
        poll = monitor is not None and now - last >= 900
        if poll:
            cadence.remember(c, "monitor_attempt", now, True)
    from . import library

    library.poll(db, now)
    frontier.poll(db, now)
    if poll:
        try:
            observed = monitor()
            observe(db, "mail", observed, now)
            result = "observed"
        except Exception as e:
            result = "unavailable (" + type(e).__name__ + ")"
        with db.db() as c:
            cadence.remember(c, "monitor", now, result)
    review(db, now)
    with db.db() as c:
        if market.enabled(c) and not db.paused(c):
            seq = c.execute("SELECT coalesce(max(seq),0) FROM market_news").fetchone()[
                0
            ]
            _, seen = cadence.last(c, "market_news")
        else:
            seq, seen = 0, 0
    if seq > (seen or 0):
        cadence.notice(
            db,
            "market",
            "New market evidence or owner review in the book. Evaluate the change against all feasible alternatives.",
            now,
        )
        with db.db() as c:
            if not db.paused(c):
                cadence.remember(c, "market_news", now, seq)
    pulse(db, now, 86400)
    lab.schedule(db, now)
    with db.db() as c:
        if db.paused(c):
            return "paused"
        row = cadence.first(c, now)
        if not row:
            return "waiting for evidence"
        reason = cadence.gate(c, now, db.current(c)[1], cadence.kind(c, row["id"]))
        if reason:
            if market.enabled(c):
                allocation.gap(c, row["id"], "owner budget", reason, 4, now)
            return reason
        _, retry = cadence.last(c, "retry")
        if retry and retry["at"] > now and row["id"] == retry["id"]:
            return "cooldown"
        # Prevent an outage or exhausted provider from causing minute-by-minute probes.
        cadence.remember(c, "retry", now, dict(at=now + 900, id=row["id"]))
        last_refresh = c.execute(
            "SELECT coalesce(max(stamp),0) FROM inventories"
        ).fetchone()[0]
    if now - last_refresh >= 600:
        refresh()
    try:
        decision = run(db, clock=clock)
    finally:
        with db.db() as c:
            ran = c.execute("SELECT 1 FROM attempts WHERE stamp>=?", (now,)).fetchone()
        if ran:
            after()
    if not decision:
        return "waiting for limits or review"
    with db.db() as c:
        cadence.remember(c, "retry", clock(), None)
    return "decision completed"
