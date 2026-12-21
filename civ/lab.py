"""Follow a funded market decision with one bounded, falsifiable experiment."""

import json
import math
from concurrent.futures import ThreadPoolExecutor
from .council import RULES, encode, words

DAY = 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS experiments(
 parent TEXT PRIMARY KEY, firm TEXT, plan TEXT, created INTEGER, expires INTEGER,
 child TEXT UNIQUE, state TEXT, result TEXT, report TEXT);
CREATE INDEX IF NOT EXISTS tests_by_firm ON experiments(firm,state);
"""
GUIDE = """
Add "experiment": null or, only when worthwhile, recruit a team for one subsequent internal round.
Choose 1 to 3 distinct, concrete assignments. Give them one hypothesis and precommit a test now.
Use exactly one of these tests. USD integers, units and targets are whole numbers.
{"kind":"economics","price":100,"variable":50,"fixed":200,"units":6,"target":50}
  Model net at stated volume AND under 25% fewer sales and 25% higher costs. Test stressed net >= target.
  State all assumptions and their basis. A passing simulation never validates demand.
{"kind":"supply","key":"exact_inventory_key","target":1}
  Test fresh free paper units >= target at the next check. No new reservation.
{"kind":"collections","target":1}
  Wait for owner-reported net USD for this exact parent award. Missing evidence is unknown.
{"kind":"capability","skill":"extraction","task":"...","cases":[{"input":"...","answer":"..."}],"forecast":40,"target":80}
  Pick one skill from extraction, reasoning, coding, classification, calculation or other.
  If feasibility is uncertain, predict percent correct and set a useful threshold. Write 3-5 distinct,
  challenging synthetic cases representative of the buyer's task, at least two different short exact answers.
  No sensitive data. First specialist solves blind, seeing only task and inputs. Keep the key out of both.
  Use additional roles to challenge the key or task realism. Small synthetic tests only inform the next bid.
Example "experiment":{"hypothesis":"...","roles":["build a useful prototype specification","find a counterexample"],"test":{"kind":"collections","target":100}}
No speculative busywork. Skip if already tested without new evidence. No external actions or new permissions.
"""


def normalize(text):
    return " ".join(text.casefold().split())


def validate_probe(t):
    def short(s, n):
        return isinstance(s, str) and 0 < len(s.strip()) and len(s) <= n

    if (
        set(t) != {"kind", "skill", "task", "cases", "forecast", "target"}
        or t["skill"]
        not in (
            "extraction",
            "reasoning",
            "coding",
            "classification",
            "calculation",
            "other",
        )
        or not short(t["task"], 400)
        or type(t["forecast"]) is not int
        or not 0 <= t["forecast"] <= 100
        or type(t["target"]) is not int
        or not 1 <= t["target"] <= 100
        or not isinstance(t["cases"], list)
        or not 3 <= len(t["cases"]) <= 5
        or not all(
            isinstance(x, dict)
            and set(x) == {"input", "answer"}
            and short(x["input"], 350)
            and short(x["answer"], 80)
            for x in t["cases"]
        )
        or len({normalize(x["input"]) for x in t["cases"]}) != len(t["cases"])
        or len({normalize(x["answer"]) for x in t["cases"]}) < 2
    ):
        raise ValueError("invalid capability test")


def valid(plan):
    if not isinstance(plan, dict) or set(plan) != {"roles", "hypothesis", "test"}:
        raise ValueError("invalid plan")
    words(plan, "hypothesis")
    roles = plan["roles"]
    if (
        not isinstance(roles, list)
        or not 1 <= len(roles) <= 3
        or not all(isinstance(s, str) and 1 <= len(s.strip()) <= 240 for s in roles)
        or len(set(roles)) != len(roles)
        or len(plan["hypothesis"]) > 600
    ):
        raise ValueError("invalid team")
    t = plan["test"]
    if not isinstance(t, dict):
        raise ValueError("missing test")
    if t.get("kind") == "capability":
        return validate_probe(t)
    numeric = {
        "economics": {"price", "variable", "fixed", "units", "target"},
        "supply": {"target"},
        "collections": {"target"},
    }
    kind = t.get("kind")
    if (
        not isinstance(kind, str)
        or kind not in numeric
        or set(t) != numeric[kind] | ({"kind", "key"} if kind == "supply" else {"kind"})
    ):
        raise ValueError("unknown test")
    if (
        any(type(t[k]) is not int or not 0 <= t[k] <= 10**8 for k in numeric[kind])
        or not t["target"]
    ):
        raise ValueError("invalid amount")
    if kind == "economics" and (not t["price"] or not t["units"]):
        raise ValueError("invalid economics")
    if kind == "supply" and (
        not isinstance(t["key"], str)
        or not t["key"].isidentifier()
        or len(t["key"]) > 61
    ):
        raise ValueError("invalid stock")


def propose(c, parent, firm, decision, now):
    plan = decision.get("experiment")
    if plan is None:
        return
    try:
        valid(plan)
    except ValueError:
        decision["experiment"] = None
        decision["experiment_hold"] = "Invalid test, no team scheduled"
        return
    if c.execute(
        "SELECT 1 FROM experiments WHERE firm=? AND (state IN ('pending','queued') OR (plan=? AND created>?))",
        (firm, encode(plan), now - 7 * DAY),
    ).fetchone():
        decision["experiment_hold"] = "Open or duplicate experiment"
        return
    c.execute(
        "INSERT INTO experiments VALUES(?,?,?,?,?,NULL,'pending',NULL,NULL)",
        (
            parent,
            firm,
            encode(plan),
            now,
            now + (90 if plan["test"]["kind"] == "collections" else 7) * DAY,
        ),
    )


def measure(c, r, stock):
    t = json.loads(r["plan"])["test"]
    kind = t["kind"]
    if kind == "capability":
        return dict(
            kind=kind,
            target=t["target"],
            forecast=t["forecast"],
            skill=t["skill"],
            basis="Exact match on synthetic cases with a model-authored key",
        )
    details = {}
    if kind == "economics":
        p, v, f, n = (t[k] for k in ("price", "variable", "fixed", "units"))
        low = n * 3 // 4
        observed = p * low - ((v * low + f) * 5 + 3) // 4
        details = dict(
            base_net=(p - v) * n - f,
            stressed_units=low,
            breakeven_units=math.ceil(f / (p - v)) if p > v else None,
            basis="scenario only, no buyer evidence",
        )
    elif kind == "supply":
        data = (stock or {}).get("rows", {}).get(t["key"])
        if not data or data["stale"] or data["observed"] is None:
            return None
        observed = data["free"]
        details = dict(
            revision=stock["revision"], basis="available simulation grant", key=t["key"]
        )
    else:
        row = c.execute(
            "SELECT gross-cost FROM receipts WHERE event=?", (r["parent"],)
        ).fetchone()
        if not row:
            return None
        observed = row[0]
        details = dict(basis="owner-reported parent net USD")
    return dict(
        kind=kind,
        value=observed,
        target=t["target"],
        passed=observed >= t["target"],
        **details,
    )


def schedule(db, now):
    from . import market, cadence

    with db.db() as c:
        rule = cadence.config(c)
        if (
            db.paused(c)
            or not market.enabled(c)
            or not rule
            or db.current(c)[1]["arm"] != "civilization"
        ):
            return
        for r in c.execute("""SELECT x.*,e.status parent_state,f.status firm_state,w.status child_state FROM experiments x
            JOIN events e ON x.parent=e.id JOIN enterprises f ON x.firm=f.id
            LEFT JOIN events w ON x.child=w.id WHERE x.state IN ('pending','queued')""").fetchall():
            reason = None
            if r["child_state"] == "working":
                continue
            if r["parent_state"] == "released" or r["firm_state"] in (
                "closed",
                "merged",
            ):
                reason = "withdrawn"
            elif now >= r["expires"]:
                reason = "expired"
            elif r["child_state"] == "failed":
                reason = "failed"
            if reason:
                c.execute(
                    "UPDATE experiments SET state=? WHERE parent=?",
                    (reason, r["parent"]),
                )
                c.execute(
                    "UPDATE events SET status='cancelled',error=? WHERE id=? AND status='queued'",
                    (reason, r["child"]),
                )
        if (
            not rule["explore"]
            or c.execute("SELECT 1 FROM experiments WHERE state='queued'").fetchone()
        ):
            return
        if cadence.gate(c, now, db.current(c)[1], "experiment"):
            return
        # Let an eligible daily discovery open first. A pending team cannot starve it.
        if not cadence.gate(c, now, db.current(c)[1], "explore"):
            return
        for row in c.execute(
            "SELECT rowid,* FROM experiments WHERE state='pending' AND created<=? ORDER BY created,rowid",
            (now - 900,),
        ).fetchall():
            kind = json.loads(row["plan"])["test"]["kind"]
            if (
                kind == "collections"
                and not c.execute(
                    "SELECT 1 FROM receipts WHERE event=?", (row["parent"],)
                ).fetchone()
            ):
                continue
            if kind == "supply":
                from .inventory import current

                if measure(c, row, current(c, now)) is None:
                    continue
            key = "lab_" + str(row["rowid"])
            body = dict(
                id=key,
                signal="Test a funded hypothesis. Report disconfirming evidence.",
                limits=dict(cash=0, hours=0),
                options={"test": dict(cap=1, cash=0, hours=0)},
            )
            c.execute(
                "INSERT INTO events(id,body,due,status) VALUES(?,?,?,'queued')",
                (key, encode(body), now),
            )
            c.execute("INSERT INTO agenda VALUES(?,'experiment',?)", (key, now))
            c.execute(
                "UPDATE experiments SET state='queued',child=? WHERE parent=?",
                (key, row["parent"]),
            )
            return key


def prepare(c, event, now):
    from .inventory import current

    row = c.execute(
        """SELECT x.*,d.payload,e.status parent_state,f.status firm_state
      FROM experiments x JOIN decisions d ON x.parent=d.event JOIN events e ON x.parent=e.id
      JOIN enterprises f ON f.id=x.firm WHERE x.child=?""",
        (event["id"],),
    ).fetchone()
    if (
        not row
        or row["state"] not in ("queued", "failed")
        or c.execute(
            "SELECT version FROM decisions WHERE event=?", (row["parent"],)
        ).fetchone()[0]
        != c.execute("SELECT max(version) FROM policy").fetchone()[0]
        or row["parent_state"] == "released"
        or row["firm_state"] in ("closed", "merged")
        or row["expires"] <= now
    ):
        raise ValueError("inactive experiment")
    outcome = measure(c, row, current(c, now))
    if outcome is None:
        c.execute(
            "UPDATE experiments SET state='pending',child=NULL WHERE parent=?",
            (row["parent"],),
        )
        c.execute("DELETE FROM agenda WHERE event=?", (event["id"],))
        c.execute("DELETE FROM events WHERE id=?", (event["id"],))
        return None
    parent = json.loads(row["payload"])
    plan = json.loads(row["plan"])
    c.execute("UPDATE experiments SET state='queued' WHERE child=?", (event["id"],))
    event["lab"] = dict(
        parent=row["parent"],
        firm=row["firm"],
        plan=plan,
        work=parent["decision"]["work"],
        case=parent["decision"]["case"],
        result=outcome,
    )
    from . import commons

    event["lab"]["commons"] = commons.board(c, now, True, row["parent"])
    event["lab"]["prior_evidence"] = (
        commons.research(c, plan["hypothesis"][:480], 3)
        if not commons.SECRET.search(plan["hypothesis"])
        else []
    )
    return len(plan["roles"]) + 1


def execute(job, invoke):
    packet = job["event"]["lab"]
    order = packet["seats"]
    from . import commons

    base = (
        RULES
        + commons.GUIDE
        + "\nOwner objective and constraints: "
        + job["policy"]["goal"]
        + "\n"
    )
    context = encode({k: v for k, v in packet.items() if k not in ("result", "seats")})

    if job["event"].get("frontier"):
        from . import frontier

        base += (
            frontier.RULES
            + "\nPublic evidence: "
            + encode(job["event"]["frontier"])
            + "\n"
        )

    test = packet["plan"]["test"]
    result = packet["result"]

    def work(i):
        seat = order[i]
        if i == 0 and test["kind"] == "capability":
            cases = test["cases"]
            reply = invoke(
                seat,
                i,
                RULES
                + '\nBlind task. Solve each input in order. Return {"answers":["short answer",...]} without explanation.\n'
                + encode(dict(task=test["task"], inputs=[x["input"] for x in cases])),
            )
            answers = reply.get("answers") if isinstance(reply, dict) else None
            if (
                not isinstance(answers, list)
                or len(answers) != len(cases)
                or not all(isinstance(a, str) and len(a) <= 200 for a in answers)
            ):
                raise ValueError("invalid blind answers")
            correct = sum(
                normalize(a) == normalize(x["answer"]) for a, x in zip(answers, cases)
            )
            value = round(100 * correct / len(cases), 2)
            result.update(
                value=value,
                correct=correct,
                total=len(cases),
                model=job["plan"]["estimates"][i]["resource"].split(":", 2)[2],
                gap_points=round(value - test["forecast"], 2),
                passed=value >= test["target"],
            )
            return dict(
                id=1,
                seat=seat,
                bid=dict(
                    venture=packet["firm"],
                    case="Blind task",
                    offer=encode(answers),
                    need="Check relevance and answer key",
                    stop="Ambiguous or unrealistic test",
                    allocation={},
                ),
            )
        reply = invoke(
            seat,
            i,
            base
            + """Independently perform the assigned internal task. Build an artifact or falsify the hypothesis.
Return JSON {"work":"usable output","risk":"one failure mode","need":"missing evidence"}. No external actions.\nAssignment: """
            + packet["plan"]["roles"][i]
            + "\nRecords: "
            + context,
        )
        words(reply, "work risk need")
        return dict(
            id=i + 1,
            seat=seat,
            bid=dict(
                venture=packet["firm"],
                case=packet["plan"]["roles"][i],
                commons=reply.get("commons"),
                offer=reply["work"],
                need=reply["need"],
                stop=reply["risk"],
                allocation={},
            ),
        )

    with ThreadPoolExecutor(len(order) - 1) as pool:
        board = list(pool.map(work, range(len(order) - 1)))
    seat = order[-1]
    report = invoke(
        seat,
        len(order) - 1,
        base
        + """Review the independent artifacts against the recorded result. State limitations.
For a blind task check the key and realism. Report any ambiguity and avoid generalizing from this sample.
Produce a usable combined artifact. Passing a scenario is no proof of demand. No spending, authority or recursive follow-up.
Return JSON {"work":"deliverable","lesson":"lesson","next":"specific outside evidence or stop","stop":"failure condition","use":[1]}.
Cite only worker ids actually used.\nRecords: """
        + context
        + "\nMeasured result: "
        + encode(result)
        + "\nWorkers: "
        + encode(board),
    )
    words(report, "work lesson next stop")
    ids = report.get("use", [])
    if not isinstance(ids, list) or any(
        type(i) is not int or not 1 <= i <= len(board) for i in ids
    ):
        raise ValueError("bad team credit")
    d = dict(
        commons=report.get("commons"),
        acknowledge=report.get("acknowledge"),
        venture=packet["firm"],
        allocation={"test": 1},
        forecast=0,
        use=sorted(set(ids)),
        case=packet["plan"]["hypothesis"] + " · " + encode(result),
        work=report["work"],
        lesson=report["lesson"],
        next=report["next"],
        stop=report["stop"],
        amendment="Return evidence to open bidding.",
    )
    return dict(
        arm="lab", chair=seat, board=board, decision=d, reserved=dict(cash=0, hours=0)
    )


def finish(c, event, record, now):
    lab = event["lab"]
    if not c.execute(
        """UPDATE experiments SET state='complete',result=?,report=?
              WHERE child=? AND state='queued' AND expires>?""",
        (encode(lab["result"]), record["decision"]["work"], event["id"], now),
    ).rowcount:
        raise ValueError("experiment expired")


def history(c, limit=20):
    result = []
    for row in c.execute(
        """SELECT x.*,e.status event_state,e.error FROM experiments x LEFT JOIN events e ON e.id=x.child ORDER BY x.rowid DESC LIMIT ?""",
        (limit,),
    ):
        d = dict(row)
        for k in ("plan", "result"):
            if d[k]:
                d[k] = json.loads(d[k])
        if d["event_state"] in ("failed", "working"):
            d["state"] = d["event_state"]
        result.append(d)
    return result
