"""Versioned market programs, independent grading and reversible deployment."""

import json
import secrets
import time

from . import rules, workflow
from .council import encode

SCHEMA = """
CREATE TABLE IF NOT EXISTS software_drafts(
 event TEXT PRIMARY KEY, author TEXT, title TEXT, source TEXT, test TEXT);
CREATE TABLE IF NOT EXISTS programs(
 id INTEGER PRIMARY KEY, parent INTEGER, module TEXT, source TEXT, before TEXT,
 event TEXT, author TEXT, hypothesis TEXT, created INTEGER, test TEXT, state TEXT, reason TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_live_program ON programs(module) WHERE state='live';
CREATE UNIQUE INDEX IF NOT EXISTS one_challenger ON programs(state) WHERE state='trial';
CREATE TABLE IF NOT EXISTS transitions(
 version INTEGER, stamp INTEGER, state TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS program_results(
 version INTEGER,event TEXT,independent_uses INTEGER,seconds REAL,PRIMARY KEY(version,event));
CREATE TABLE IF NOT EXISTS observations(
 version INTEGER, event TEXT, stamp INTEGER, changed INTEGER, used INTEGER, delta REAL,
 valid INTEGER, guard INTEGER, PRIMARY KEY(version,event));
"""
GUIDE = (
    """
You can also improve the market itself. If you identify an inefficiency, optionally add
"upgrade":{"module":"team","source":"...","hypothesis":"observed problem, expected gain, failure mode"}.
Write a new ranking program for ONE listed module. Highest score wins. Use the current source or start from scratch.
Only listed numeric inputs, base (original score), decimal constants up to 10, + - * parentheses,
min(a,b), max(a,b), abs(a). Max 180 characters. Features are 0..1. Scarcity means cost. Novelty means sparse
history. Independent means different founder and reviewer providers. Match means keyword overlap. Return_rate
is smoothed net per award. Sharing controls which current offers reach the third bidder. Breadth is
fraction shared, diversity measures other providers, independent means no sharing. Seek useful, diverse work, customer evidence and low opportunity cost.
The evaluator compares alternatives on identical cases, then monitors a limited trial. No change to authority.
For a change outside those modules, the steward may instead provide an inert draft for owner review.
Optional "extension":{"title":"change and rationale","source":"standalone Python function or pseudocode","test":"specific acceptance test"}.
Do not include personal data or secrets. No external actions. The draft will never run automatically.
"""
    + workflow.GUIDE
)


def mode(c):
    row = c.execute("SELECT value FROM controls WHERE name='upgrades'").fetchone()
    return ("off", "frozen", "on")[row[0] if row else 0]


def generation(c):
    return c.execute("SELECT count(*) FROM transitions").fetchone()[0]


def transition(c, version, state, reason, now):
    c.execute(
        "UPDATE programs SET state=?,reason=? WHERE id=?", (state, reason, version)
    )
    c.execute("INSERT INTO transitions VALUES(?,?,?,?)", (version, now, state, reason))


def revert(c, r, reason, now):
    transition(c, r["id"], "reverted", reason, now)
    if r["state"] == "live":
        parent = r["parent"]
        while parent:
            if losses(c, parent) < 2:
                transition(c, parent, "live", "Restored parent", now)
                break
            transition(c, parent, "reverted", "Late losses prevent restoration", now)
            parent = c.execute(
                "SELECT parent FROM programs WHERE id=?", (parent,)
            ).fetchone()[0]


def current(c, state):
    return c.execute(
        "SELECT * FROM programs WHERE state=? ORDER BY id DESC LIMIT 1", (state,)
    ).fetchone()


def control(c, action, now=None):
    now = int(time.time()) if now is None else now
    if c.execute("SELECT 1 FROM events WHERE status='working'").fetchone():
        raise ValueError("wait for the active round or pause first")
    if action not in ("on", "freeze", "off", "rollback"):
        raise ValueError("unknown upgrade control")
    if action != "on":
        trial = current(c, "trial")
        if trial:
            revert(c, trial, "Stopped by owner", now)
        elif action == "rollback":
            live = current(c, "live")
            if not live:
                raise ValueError("already at original rules")
            revert(c, live, "Owner rollback", now)
    c.execute(
        "INSERT OR REPLACE INTO controls VALUES('upgrades',?)",
        ({"on": 2, "off": 0}.get(action, 1),),
    )


def summary(c):
    versions = []
    for r in c.execute("""SELECT * FROM programs WHERE state IN ('live','trial') OR
        id IN (SELECT id FROM programs ORDER BY id DESC LIMIT 16) ORDER BY id DESC"""):
        versions.append(
            dict(r)
            | dict(
                test=json.loads(r["test"]),
                observations=[
                    dict(o)
                    for o in c.execute(
                        """SELECT o.*,p.independent_uses,p.seconds,r.gross-r.cost AS net FROM observations o LEFT JOIN program_results p USING(version,event) LEFT JOIN receipts r ON r.event=o.event
                        WHERE o.version=? ORDER BY o.rowid DESC LIMIT 12""",
                        (r["id"],),
                    )
                ],
            )
        )
    return dict(
        mode=mode(c),
        versions=versions,
        drafts=[
            dict(x)
            for x in c.execute(
                "SELECT * FROM software_drafts ORDER BY rowid DESC LIMIT 12"
            )
        ],
        history=[
            dict(r)
            for r in c.execute("SELECT * FROM transitions ORDER BY rowid DESC LIMIT 24")
        ],
    )


def branch(c, now):
    if mode(c) == "off":
        return None
    versions = {
        r["module"]: dict(r)
        for r in c.execute("SELECT * FROM programs WHERE state='live'")
    }
    trial = current(c, "trial")
    turn = False
    if trial:
        if now >= trial["created"] + 14 * 86400:
            revert(c, trial, "Two weeks without sufficient evidence", now)
        else:
            versions[trial["module"]] = dict(trial)
            count = c.execute(
                "SELECT count(*) FROM observations WHERE version=? AND changed=1",
                (trial["id"],),
            ).fetchone()[0]
            if count >= 6:
                # While waiting for receipts, only the incumbent may act.
                versions.pop(trial["module"])
                if trial["parent"]:
                    versions[trial["module"]] = dict(
                        c.execute(
                            "SELECT * FROM programs WHERE id=?", (trial["parent"],)
                        ).fetchone()
                    )
            else:
                turn = bool(count % 2)
    return rules.Branch(versions, turn)


def brief(c, branch):
    return dict(
        modules={
            k: dict(
                inputs=fields, source=branch.versions.get(k, {}).get("source", "base")
            )
            for k, fields in rules.FIELDS.items()
        },
        workflow=branch.versions.get("workflow", {}).get("source", "base"),
        accepting=mode(c) == "on" and not current(c, "trial"),
        recent=[
            dict(r)
            for r in c.execute(
                "SELECT module,source,state,reason FROM programs ORDER BY id DESC LIMIT 4"
            )
        ],
    )


def compete(c, event, record, now):
    """An independent test decides among proposals, including losing bidders."""
    proposals = [(b["seat"], b.get("bid", {})) for b in record["board"]] + [
        (record["chair"], record["decision"])
    ]
    draft = record["decision"].get("extension")
    if isinstance(draft, dict) and all(
        isinstance(draft.get(k), str) and draft[k].strip() and len(draft[k]) <= n
        for k, n in [("title", 180), ("source", 2400), ("test", 600)]
    ):
        c.execute(
            "INSERT INTO software_drafts VALUES(?,?,?,?,?)",
            (event, record["chair"], draft["title"], draft["source"], draft["test"]),
        )
    seed = secrets.randbits(48)
    contenders = []
    seen = set()
    for author, proposal in proposals:
        patch = proposal.get("upgrade")
        if patch is None:
            continue
        try:
            if not isinstance(patch, dict) or set(patch) != {
                "module",
                "source",
                "hypothesis",
            }:
                raise ValueError
            name, src, why = (patch[k] for k in ("module", "source", "hypothesis"))
            if name == "workflow":
                src = workflow.parse(src)
                if src != "base":
                    policy = json.loads(
                        c.execute(
                            "SELECT spec FROM policy ORDER BY version DESC LIMIT 1"
                        ).fetchone()[0]
                    )
                    from . import cadence

                    budget = cadence.config(c)
                    cap = min(policy["daily_calls"], 3 * policy["daily_per_seat"])
                    if budget:
                        cap = min(cap, budget["day"] * 4, budget["week"] * 4)
                    if len(json.loads(src)["steps"]) > cap:
                        raise ValueError("exceeds full daily allowance")
                    preview = workflow.preview(json.loads(src))
            if (
                not all(isinstance(x, str) and x.strip() for x in (name, src, why))
                or len(why) > 480
            ):
                raise ValueError
            if name != "workflow":
                rules.build(name, src)
        except ValueError:
            record.setdefault("invalid_upgrades", []).append(author)
            continue
        if (name, src) in seen:
            continue
        seen.add((name, src))
        old = c.execute(
            "SELECT * FROM programs WHERE module=? AND state='live'", (name,)
        ).fetchone()
        before = old["source"] if old else "base"
        parent = old["id"] if old else 0
        if (
            src == before
            or c.execute(
                "SELECT 1 FROM programs WHERE module=? AND source=? AND parent=? AND created>?",
                (name, src, parent, now - 30 * 86400),
            ).fetchone()
        ):
            continue
        result = (
            dict(
                passed=True,
                lower=0,
                **(preview if src != "base" else {"steps": 4}),
            )
            if name == "workflow"
            else rules.compare(name, before, src, seed)
        )
        v = c.execute(
            """INSERT INTO programs(parent,module,source,before,event,author,hypothesis,created,test)
             VALUES(?,?,?,?,?,?,?,?,?)""",
            (parent, name, src, before, event, author, why, now, encode(result)),
        ).lastrowid
        if result["passed"]:
            contenders.append((result["lower"], v))
        else:
            transition(c, v, "rejected", "Insufficient simulated improvement", now)
    for i, (_, v) in enumerate(sorted(contenders, reverse=True)):
        if i:
            transition(c, v, "outbid", "Another program had stronger evidence", now)
        else:
            transition(
                c,
                v,
                "trial",
                "Compare against the incumbent on alternating rounds. Await independent outcomes.",
                now,
            )


def observe(c, r, event, entries, valid, now):
    changed = [x for x in entries if x["changed"]]
    used = any(x["used"] for x in entries)
    guard = any(x["guard"] for x in entries)
    delta = sum(x["delta"] for x in changed) / max(1, len(changed))
    v = r["id"]
    c.execute(
        "INSERT INTO observations VALUES(?,?,?,?,?,?,?,?)",
        (v, event, now, int(bool(changed)), int(used), delta, valid, int(guard)),
    )
    rows = c.execute(
        """SELECT o.*,p.independent_uses,p.seconds FROM observations o LEFT JOIN program_results p USING(version,event)
        WHERE o.version=? AND o.changed=1 ORDER BY o.rowid DESC LIMIT 6""",
        (v,),
    ).fetchall()
    if guard or (r["module"] != "workflow" and used and valid < 2):
        revert(
            c,
            r,
            "Protected score fell over five points or fewer than two valid bids",
            now,
        )
    elif len(rows) >= 3 and sum(x["delta"] for x in rows[:3]) < -3:
        revert(c, r, "Recent matched comparisons regressed", now)
    elif r["state"] == "trial":
        if len(rows) == 6:
            gain = sum(x["delta"] for x in rows) / 6
            integrity = sum(x["valid"] * (1 if x["used"] else -1) for x in rows)

            def total(key, used):
                return sum(x[key] for x in rows if x["used"] == used)

            useful = total("independent_uses", 1) >= total("independent_uses", 0)
            bounded = total("seconds", 1) <= 1.5 * total("seconds", 0) + 3
            if r["module"] == "workflow" or (
                gain >= 1 and integrity >= 0 and useful and bounded
            ):
                c.execute(
                    "UPDATE programs SET reason=? WHERE id=?",
                    ("Six decisions complete. Waiting for independent settlements.", v),
                )
            else:
                revert(c, r, "Live comparison failed to support adoption", now)
        elif (
            c.execute(
                "SELECT count(*) FROM observations WHERE version=?", (v,)
            ).fetchone()[0]
            >= 12
        ):
            revert(c, r, "Too few different choices in twelve rounds", now)


def finish(c, job, record, now):
    branch = job.get("branch")
    if branch is None:
        return
    event = job["event"]["id"]
    record["rule_trace"] = dict(sorted(branch.trace.items()))
    valid = sum("bid" in b for b in record["board"])
    uses = sum(
        b["seat"] != record["chair"]
        and "bid" in b
        and b["id"] in record["decision"]["use"]
        for b in record["board"]
    )
    for r in branch.versions.values():
        entries = [x for x in branch.trace.values() if x["version"] == r["id"]]
        if r["module"] == "stock":
            # Do not attribute settlement evidence to a losing stock substitution.
            winner = branch.trace.get("stock" + str(record["decision"]["winner"]))
            entries = [x for x in entries if x is winner or x["guard"]]
        if entries or r["state"] == "trial":
            c.execute(
                "INSERT INTO program_results VALUES(?,?,?,?)",
                (r["id"], event, uses, sum(job.get("seconds", {}).values())),
            )
            observe(c, r, event, entries, valid, now)
    if job["event"]["exchange"]["programs"]["accepting"] and not any(
        x["guard"] for x in branch.trace.values()
    ):
        compete(c, event, record, now)


def failure(c, job, now):
    branch = job.get("branch")
    if branch is None:
        return
    for v in {x["version"] for x in branch.trace.values() if x["used"]}:
        r = c.execute(
            "SELECT * FROM programs WHERE id=? AND state IN ('trial','live')", (v,)
        ).fetchone()
        if r:
            revert(c, r, "Round failed after rule changed a choice", now)


def losses(c, version):
    return c.execute(
        """SELECT count(*) FROM observations o JOIN receipts r ON r.event=o.event
                  WHERE o.version=? AND o.used AND r.gross<r.cost""",
        (version,),
    ).fetchone()[0]


def economic_test(c, trial, now):
    rows = c.execute(
        """SELECT o.used,r.gross-r.cost AS net,
             (SELECT count(*) FROM usage u WHERE u.event=o.event) AS calls
             FROM observations o LEFT JOIN receipts r ON r.event=o.event
             WHERE o.version=? AND o.changed=1 ORDER BY o.rowid""",
        (trial["id"],),
    ).fetchall()
    if len(rows) != 6 or any(r["net"] is None for r in rows):
        return
    if now >= trial["created"] + 14 * 86400:
        revert(c, trial, "Settlements arrived after trial expiry", now)
        return
    parent, child = rows[::2], rows[1::2]
    if any(a["used"] or not b["used"] for a, b in zip(parent, child)):
        revert(c, trial, "Incomplete control pairs", now)
        return
    a, b = [sum(x["net"] for x in arm) for arm in (parent, child)]
    n, m = [sum(x["calls"] for x in arm) for arm in (parent, child)]
    wins = sum(x["net"] > y["net"] for x, y in zip(child, parent))
    reason = f"Reported net {b} vs {a}, calls {m} vs {n}, {wins}/3 pairs ahead."
    if b <= 0 or b <= a or wins < 2 or not m or not n or b * n < a * m:
        revert(c, trial, reason, now)
        return
    if trial["parent"]:
        transition(c, trial["parent"], "retired", "Succeeded by a tested program", now)
    transition(c, trial["id"], "live", reason, now)


def feedback(c, event, now):
    """Only the settlement path can promote a tested program."""
    for r in c.execute(
        """SELECT p.* FROM programs p JOIN observations o ON p.id=o.version
            WHERE o.event=? AND o.used AND p.state IN ('live','trial')""",
        (event,),
    ).fetchall():
        if losses(c, r["id"]) >= 2:
            trial = current(c, "trial")
            if trial and trial["parent"] == r["id"]:
                revert(c, trial, "Parent failed monitoring", now)
            revert(c, r, "Two linked negative settlements. Attribution uncertain.", now)

    trial = current(c, "trial")
    if (
        trial
        and c.execute(
            "SELECT 1 FROM observations WHERE version=? AND event=?",
            (trial["id"], event),
        ).fetchone()
    ):
        economic_test(c, trial, now)
