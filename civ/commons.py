"""Cross-event discovery. One ledger is one information-sharing boundary."""

import json
from . import cadence, market
import re


def postings(c):
    for row in c.execute("""SELECT event,payload,gross,cost FROM decisions
             LEFT JOIN receipts USING(event) ORDER BY seq DESC"""):
        d = json.loads(row["payload"])
        answer = d["decision"]
        for b in d["board"]:
            if "bid" in b:
                yield dict(
                    source=row["event"],
                    author=b["seat"],
                    venture=b["bid"]["venture"],
                    cited=b["id"] in answer["use"],
                    offer=b["bid"]["offer"],
                    need=b["bid"]["need"],
                    resolved=row["gross"] is not None,
                )
        yield dict(
            source=row["event"],
            author=d["chair"],
            venture=answer["venture"],
            cited=True,
            offer=answer["work"],
            need=answer["next"],
            resolved=row["gross"] is not None,
        )


def search(c, query, limit=5, exclude=(), branch=None):
    terms = set(re.findall(r"[a-z]{4,}", query.lower())) - set(
        "with this work proposed that which only from other when facts what must their they will were into your have then".split()
    )
    ranks = []
    for r in postings(c):
        if r["source"] in exclude:
            continue
        tokens = set(
            re.findall(
                r"[a-z]{4,}",
                (r["venture"] + " " + r["need"] + " " + r["offer"]).lower(),
            )
        )
        overlap = len(tokens & terms)
        if overlap or not query:
            ranks.append((overlap, r))
    if ranks and branch and "memory" in branch.versions:
        top = max(1, max(n for n, _ in ranks))
        rows = [
            dict(
                base=(n + 0.01 * r["cited"]) / top,
                match=n / top,
                cited=int(r["cited"]),
                settled=int(r["resolved"]),
            )
            for n, r in ranks
        ]
        order = branch.rank("memory", rows, limit=limit)
        return [ranks[i][1] for i in order[:limit]]
    return [
        item
        for _, item in sorted(ranks, key=lambda x: (x[0], x[1]["cited"]), reverse=True)[
            :limit
        ]
    ]


def pulse(db, now, interval):
    """Originates internal work without assigning a business. No backfill on wake."""
    if interval < 3600:
        raise ValueError("minimum pulse interval is one hour")
    with db.db() as c:
        if db.paused(c):
            return False
        if c.execute(
            "SELECT 1 FROM events WHERE status='working' OR (status='queued' AND due<=? AND substr(id,1,4)!='lab_')",
            (now,),
        ).fetchone():
            return False
        adaptive = cadence.config(c)
        if adaptive:
            if cadence.gate(c, now, db.current(c)[1], "explore"):
                return False
        else:
            last = c.execute("SELECT value FROM controls WHERE name='pulse'").fetchone()
            if last and now - last[0] < interval:
                return False
        c.execute("INSERT OR REPLACE INTO controls VALUES('pulse',?)", (now,))
        body = {
            "id": f"pulse_{now}",
            "signal": "Initiate work on your own. Look for overlooked profit, a useful innovation, unresolved requests or missing evidence in the commons. Form a new venture if warranted, revise an existing institution, or help a different team. State whose previous method or need you used and what it changed. Produce a usable internal artifact. No new market facts have arrived. Do not invent them. If blocked, specify the observation needed and allocate nothing.",
            "options": {
                "internal": {
                    "cap": 1,
                    "hours": 0,
                    "cash": 0,
                    "description": "One internal research artifact within this round's model calls. No outside actions.",
                }
            },
            "limits": {"cash": 0, "hours": 0},
        }
        if market.enabled(c):
            body["signal"] = (
                "Open exchange. Any business may enter. Start or advance the best experiment, combine capabilities, or wait. Protect actual commitments. Treat earlier obstacles as local to their ventures. No new market facts or execution permissions."
            )
        elif adaptive:
            body["signal"] += (
                " "
                + cadence.focus(c, now)
                + " Avoid repeating unresolved requests. If no productive work is possible, return an empty allocation."
            )
        c.execute(
            "INSERT INTO events(id,body,due,status) VALUES(?,?,?,'queued')",
            (
                body["id"],
                json.dumps(
                    body, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                ),
                now,
            ),
        )
        return True
