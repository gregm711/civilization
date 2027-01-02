"""A dated view before dispatch and a separate account of what followed."""

import json
from . import cadence
from .council import encode

SCHEMA = """
CREATE TABLE IF NOT EXISTS dispatches(
 lease TEXT PRIMARY KEY,event TEXT,batch TEXT,stamp INTEGER,seat TEXT,pool TEXT,
 version INTEGER,context TEXT,error TEXT);
CREATE INDEX IF NOT EXISTS batches ON dispatches(batch);
CREATE INDEX IF NOT EXISTS dispatch_event ON dispatches(event);
CREATE TRIGGER IF NOT EXISTS dispatch_failed AFTER UPDATE OF status ON events
 WHEN OLD.lease IS NOT NULL AND NEW.status='failed'
 BEGIN UPDATE dispatches SET error=NEW.error WHERE lease=OLD.lease; END;
"""


def capture(c, job, now, pool=None):
    """Freeze inputs before any call, even when a later call or commit fails."""
    if not job:
        return
    context = {
        k: job[k]
        for k in (
            "event",
            "memory",
            "plan",
            "routes",
            "reading",
            "inventory_revision",
            "method",
            "lead",
        )
    }
    if job.get("panel") and not job.get("plan"):
        context["panel"] = job["panel"]
    context["cadence"] = cadence.counts(c, now, job["policy"])
    seat = job["plan"]["seats"][0] if job.get("batch") else None
    c.execute(
        "INSERT INTO dispatches VALUES(?,?,?,?,?,?,?,?,NULL)",
        (
            job["key"],
            job["event"]["id"],
            job.get("batch"),
            now,
            seat,
            pool,
            job["version"],
            encode(context),
        ),
    )
    return job


def read(db, event, blind=False):
    """Reconstruct from the local ledger. Never call a provider or open a live source."""
    with db.db() as c:

        def rows(sql):
            return [dict(r) for r in c.execute(sql, (event,))]

        def one(sql):
            return next(iter(rows(sql)), None)

        signal = one("SELECT body FROM events WHERE id=?")
        if not signal:
            raise ValueError("unknown event")
        frames = rows("""SELECT d.stamp,d.version,d.context,p.spec,h.why FROM dispatches d
            JOIN policy p USING(version) LEFT JOIN changes h USING(version)
            WHERE d.event=? ORDER BY d.rowid""")
        for frame in frames:
            frame["policy"] = json.loads(frame.pop("spec"))
            context = json.loads(frame.pop("context"))
            frame["inputs"] = context
            selection = context["event"].get("selection")
            if selection:
                # Only immutable proposals. Never substitute their current outcomes or prices.
                frame["offers"] = {
                    k: json.loads(
                        c.execute(
                            "SELECT spec FROM work_items WHERE event=?", (k,)
                        ).fetchone()[0]
                    )
                    for k in selection["candidates"]
                }
        out = dict(
            event=event,
            original=json.loads(signal["body"]),
            before=frames,
            limits=[
                "Dispatch inputs include the assignment. Individual participants may see subsets.",
                "Historical observations can be incomplete, selected or stale. Recheck the source.",
                "Missing outcomes are unknown. A linked receipt alone cannot identify a causal effect.",
            ],
        )
        if not frames:
            out["limits"].append(
                "No dispatch snapshot. Earlier inputs cannot be reconstructed reliably."
            )
        if blind:
            return out
        d = one("SELECT seq,stamp,version,payload FROM decisions WHERE event=?")
        if d:
            d["record"] = json.loads(d.pop("payload"))
            d["policy"] = json.loads(
                c.execute(
                    "SELECT spec FROM policy WHERE version=?", (d["version"],)
                ).fetchone()[0]
            )
        out.update(
            decision=d,
            attempts=rows(
                "SELECT lease,batch,stamp,seat,pool,error FROM dispatches WHERE event=? ORDER BY rowid"
            ),
            calls=rows("SELECT * FROM usage WHERE event=? ORDER BY rowid"),
            allocations=rows("""SELECT a.*,s.quality,s.evidence,s.stamp reviewed FROM allocations a
                                LEFT JOIN assessments s ON s.allocation=a.id WHERE a.event=? ORDER BY a.id"""),
            reported_receipt=one("SELECT * FROM receipts WHERE event=?"),
            time_revisions=rows(
                "SELECT * FROM time_history WHERE event=? ORDER BY rowid"
            ),
            change_review=one("SELECT state,reason FROM petitions WHERE event=?"),
            reported_comparison=one("SELECT * FROM evaluations WHERE event=?"),
            followups=rows(
                "SELECT w.event,e.status FROM work_items w JOIN events e ON w.event=e.id WHERE w.parent=?"
            ),
            current=one("SELECT status,error FROM events WHERE id=?"),
        )
        return out


def digest(c, seq):
    """Small, filtered read for the same archive agents can already ask questions of."""
    from .commons import SECRET

    r = c.execute(
        """SELECT d.*,r.gross,r.cost,r.stamp observed FROM decisions d
        LEFT JOIN receipts r USING(event) WHERE d.seq=?""",
        (seq,),
    ).fetchone()
    if not r:
        return []
    record = json.loads(r["payload"])
    d = record["decision"]
    entries = []

    def add(text, stamp=None):
        if not SECRET.search(text):
            entries.append(
                dict(
                    source=f"review/{seq}",
                    stamp=stamp or r["stamp"],
                    excerpt=text[:480],
                )
            )

    add(f"Policy {r['version']} · signal · " + record["event"]["signal"])
    for row in record["board"][:8]:
        b = row.get("bid")
        if b:
            add(
                f"Bid {row['id']} · {b['venture']} · {b['offer']} · {b.get('case', '')} · {b.get('warning', '')}"
            )
    add(
        f"Model forecast USD {d['forecast']} · selected {d.get('winners', d.get('winner'))} · {d.get('case', '')}"
    )
    add(
        "Stop condition · "
        + d.get("stop", "unknown")
        + " · next · "
        + d.get("next", "unknown")
    )
    if r["gross"] is not None:
        add(
            f"Owner-reported gross USD {r['gross']} less USD {r['cost']} cost. Causality unknown.",
            r["observed"],
        )
    else:
        add("No receipt recorded. Outcome unknown.", r["stamp"])
    for person, n, stamp in c.execute(
        "SELECT person,minutes,stamp FROM time_logs WHERE event=? LIMIT 8",
        (r["event"],),
    ):
        add(f"Reported minutes · {person} {n}", stamp)
    return entries
