"""Common evidence, scarcity and opportunity costs for real calls and paper stock."""

from collections import Counter
import itertools
import json
import math
import re
import time

from .models import MODELS, SEATS, roster

DAY = 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS allocations(
 id INTEGER PRIMARY KEY, event TEXT, lease TEXT, slot TEXT, stamp INTEGER, resource TEXT,
 instance TEXT, task TEXT, units INTEGER, mode TEXT, state TEXT, peer INTEGER,
 seconds REAL, UNIQUE(lease,slot));
CREATE INDEX IF NOT EXISTS allocation_time ON allocations(stamp);
CREATE TABLE IF NOT EXISTS assessments(
 allocation INTEGER PRIMARY KEY, quality INTEGER, evidence TEXT, stamp INTEGER);
CREATE TABLE IF NOT EXISTS pressure(
 event TEXT,resource TEXT,reason TEXT,units INTEGER,stamp INTEGER,
 PRIMARY KEY(event,resource,reason));
CREATE INDEX IF NOT EXISTS pressure_time ON pressure(stamp);
CREATE TABLE IF NOT EXISTS evaluations(
 event TEXT PRIMARY KEY, benefit INTEGER, cost INTEGER, evidence TEXT, stamp INTEGER);
"""


def model(seat, selector=None):
    return "model:" + seat + ":" + (selector or MODELS[seat])


def skill(text, default):
    words = re.findall("[a-z]+", text.lower())
    for k, terms in {
        "pricing": "price pricing margin economics cost financial cash break breakeven revenue",
        "verification": "test check audit disprove verify critique risk challenge counterexample",
        "building": "build prototype implement code engineering develop design",
        "research": "research investigate competitor market source discovery",
        "sales": "pitch sales copy offer outreach distribution acquisition buyer",
    }.items():
        if set(words) & set(terms.split()):
            return k
    return default


def tasks(event):
    if "assignment" in event:
        return ["work/" + skill(event["signal"], "general")]
    if "workflow" in event:
        return ["work/" + n["id"] for n in event["workflow"]["steps"]]
    if "lab" in event:
        plan = event["lab"]["plan"]
        kind = plan["test"]["kind"]
        return [
            "specialist/capability"
            if i == 0 and kind == "capability"
            else "specialist/" + skill(role, kind)
            for i, role in enumerate(plan["roles"])
        ] + ["review"]
    return ["found", "develop", "combine", "allocate"]


def gap(c, event, resource, reason, units, now):
    c.execute(
        """INSERT INTO pressure VALUES(?,?,?,?,?)
        ON CONFLICT(event,resource,reason) DO UPDATE SET units=max(pressure.units,excluded.units)""",
        (event, resource, reason, units, now),
    )


def review(db, allocation, quality, evidence):
    if (
        type(quality) is not int
        or not 0 <= quality <= 100
        or not 1 <= len(evidence.strip()) <= 360
    ):
        raise ValueError("expected quality 0..100 and short evidence")
    with db.db() as c:
        if not c.execute(
            "SELECT 1 FROM allocations WHERE id=? AND state IN ('complete','paper')",
            (allocation,),
        ).fetchone():
            raise ValueError("unknown or unfinished allocation")
        c.execute(
            "INSERT INTO assessments VALUES(?,?,?,?)",
            (allocation, quality, evidence, int(time.time())),
        )


def evaluate(db, event, benefit, cost, evidence):
    """Record a completed owner trial, without creating a receipt or executing a purchase."""
    if (
        type(benefit) is not int
        or type(cost) is not int
        or not -(10**9) <= benefit <= 10**9
        or not 0 <= cost <= 10**9
        or not 1 <= len(evidence.strip()) <= 360
    ):
        raise ValueError("invalid incremental result")
    with db.db() as c:
        r = c.execute(
            "SELECT firm FROM petitions WHERE event=? AND state='investigate'", (event,)
        ).fetchone()
        if not r:
            raise ValueError("review the request before recording a comparison")
        now = int(time.time())
        c.execute(
            "INSERT INTO evaluations VALUES(?,?,?,?,?)",
            (event, benefit, cost, evidence, now),
        )
        c.execute("UPDATE petitions SET state='measured' WHERE event=?", (event,))
        c.execute(
            "INSERT INTO market_news(stamp,firm,body) VALUES(?,?,?)",
            (
                now,
                r["firm"],
                f"Owner comparison {event}: incremental USD {benefit - cost} after cost, not a receipt. "
                + evidence,
            ),
        )


def stats(c, now):
    """Shrink sparse observations toward neutral. Economic evidence is shared, never additive."""
    result = {}
    rows = c.execute(
        """SELECT a.*,q.quality,r.gross,r.cost,CASE WHEN a.task='allocate' THEN json_extract(d.payload,'$.decision.forecast') END AS forecast
       FROM allocations a LEFT JOIN assessments q ON q.allocation=a.id
       LEFT JOIN receipts r ON r.event=a.event LEFT JOIN decisions d ON d.event=a.event WHERE a.stamp>=? AND a.stamp<=?
       AND a.state IN ('complete','paper','failed')""",
        (now - 90 * DAY, now),
    )
    for r in rows:
        key = (r["resource"], r["task"])
        s = result.setdefault(
            key,
            dict(
                n=0,
                units=0,
                failures=0,
                reviews=0,
                settled=0,
                positive=0,
                weight=0,
                points=0,
            ),
        )
        s["n"] += 1
        s["units"] += r["units"]
        decay = 0.5 ** ((now - r["stamp"]) / (30 * DAY))

        def add(value, weight):
            s["points"] += value * weight * decay
            s["weight"] += weight * decay

        if r["state"] == "failed":
            s["failures"] += 1
            add(0, 1)
            continue
        if r["quality"] is not None:
            s["reviews"] += 1
            add(r["quality"] / 100, 2)
        if r["peer"] in (0, 1):
            add(r["peer"], 0.2)
        if r["gross"] is not None and r["peer"] not in (0, -1):
            net = r["gross"] - r["cost"]
            s["settled"] += 1
            s["positive"] += int(net > 0)
            add(0.5 + 0.5 * net / (abs(net) + 250), 0.5)
            if r["forecast"] is not None:
                add(1 / (1 + abs(r["forecast"] - net) / max(100, abs(net))), 0.4)
    for s in result.values():
        s["quality"] = round((2 + s.pop("points")) / (4 + s["weight"]), 5)
        s["weight"] = round(s["weight"], 4)
    return result


def value(s, scarcity, mode):
    """Contextual upper confidence score for comparable alternatives only."""
    quality = s.get("quality", 0.5)
    uncertainty = 1 / math.sqrt(1 + s.get("n", 0))
    bonus = {"use": 0.035, "explore": 0.35, "challenge": 0.6}[mode]
    return quality + bonus * uncertainty - 0.22 * scarcity


def urgency(reset, now):
    # Capacity that replenishes soon has less opportunity cost.
    return 1 if not reset else max(0.1, min(1, (reset - now) / 86400))


def pool_costs(c, snapshot, now):
    if not snapshot:
        return {}
    costs = {}
    for r in snapshot["profiles"]:
        if r.get("issue"):
            continue
        pressure = []
        for w in r["windows"]:
            if not w["applies"]:
                continue
            margin = max(
                0,
                min(
                    w["left"] - r["reserve"], w.get("allowance", 100) - w.get("draw", 0)
                ),
            )
            data = c.execute(
                """SELECT sum(d.points),sum(a.n) FROM draws d JOIN
              (SELECT reading,pool,count(*) n FROM attempts WHERE stamp>=? GROUP BY reading,pool) a
              ON a.reading=d.reading AND a.pool=d.pool WHERE d.pool=? AND d.window=?""",
                (now - 30 * DAY, r["pool"], w["name"]),
            ).fetchone()
            typical = data[0] / data[1] if data[1] and data[0] else 1
            pressure.append(urgency(w["reset"], now) * typical / (typical + margin))
        if r["pool_cap"]:
            pressure.append(
                1
                / (1 + r["pool_cap"] - r["pool_calls"])
                * urgency(now - now % DAY + DAY, now)
            )
        costs[r["pool"]] = max([costs.get(r["pool"], 0), *pressure])
    return costs


def mode_for(c):
    # Interleave exploratory rounds rather than reserving a particular agent.
    n = c.execute(
        "SELECT count(DISTINCT lease) FROM allocations WHERE mode IN ('use','explore','challenge')"
    ).fetchone()[0]
    return {1: "explore", 5: "challenge", 8: "explore"}.get(n % 10, "use")


def plan(c, event, snapshot, used, p, lead, now, branch=None):
    labels = tasks(event)
    memory = stats(c, now)
    prices = pool_costs(c, snapshot, now)
    mode = mode_for(c)
    providers = roster(snapshot) if snapshot else SEATS
    order = providers[lead:] + providers[:lead]
    # The marginal price is specific to the required group size and shared pool.
    choices = {}
    for seat in order:
        assigned = Counter()
        for n in range(1, len(labels) + 1):
            if used.get(seat, 0) + n > p["daily_per_seat"]:
                break
            if not snapshot:
                choices[seat, n] = (None, 0)
            else:
                profiles = [
                    x
                    for x in snapshot["profiles"]
                    if not x.get("issue")
                    and x["provider"] == seat
                    and (
                        x["pool_cap"] is None
                        or x["pool_calls"] + assigned[x["pool"]] < x["pool_cap"]
                    )
                ]
                if not profiles:
                    break
                best = min(
                    profiles,
                    key=lambda x: (
                        prices[x["pool"]],
                        -x["headroom"],
                        x["pool_calls"],
                        x["calls"],
                        x["alias"],
                    ),
                )
                assigned[best["pool"]] += 1
                choices[seat, n] = (best["alias"], prices[best["pool"]])
    # Providers can roll out different versions to accounts in the same round.
    catalog = {r["alias"]: r.get("model") for r in (snapshot or {}).get("profiles", [])}

    def resource(seat, n):
        return model(seat, catalog.get(choices[seat, n][0]))

    def resources(layout):
        seen = Counter()
        for s in layout:
            seen[s] += 1
            yield resource(s, seen[s])

    best = None
    alternatives = []
    features = []
    feasible = 0

    def layouts():
        if len(labels) <= 6:
            yield from itertools.product(order, repeat=len(labels))
            return
        # Bound search for large proposed organizations. Try each provider order.
        for preference in itertools.permutations(order):
            counts = Counter()
            layout = []
            for task in labels:
                feasible = [s for s in preference if (s, counts[s] + 1) in choices]
                if not feasible:
                    return
                seat = max(
                    feasible,
                    key=lambda s: value(
                        memory.get((resource(s, counts[s] + 1), task), {}),
                        choices[s, counts[s] + 1][1],
                        mode,
                    )
                    - 0.035 * counts[s],
                )
                counts[seat] += 1
                layout.append(seat)
            yield tuple(layout)

    for layout in layouts():
        counts = Counter(layout)
        if any((s, n) not in choices for s, n in counts.items()):
            continue
        feasible += 1
        fee = {
            s: sum(choices[s, i][1] for i in range(1, n + 1)) / n
            for s, n in counts.items()
        }
        keys = list(resources(layout))
        rows = [memory.get((k, t), {}) for k, t in zip(keys, labels)]
        scores = [value(row, fee[s], mode) for row, s in zip(rows, layout)]
        team = "team:" + ",".join(keys)
        team_key = "|".join(labels)
        combined = value(memory.get((team, team_key), {}), 0, mode)
        rank = (
            sum(scores)
            + 0.4 * combined
            + 0.12 * len(counts)
            - 0.15 * (layout[0] == layout[-1])
            - 0.035 * sum(n * n for n in counts.values())
            + 0.09 * len(set(layout[:-1]))
        )
        # On challenger rounds prefer less-tested combinations even with equal evidence.
        if mode == "challenge":
            rank += 0.3 / (1 + memory.get((team, team_key), {}).get("n", 0))
        choice = (rank, list(layout), counts, team, team_key, fee)
        if branch and "team" in branch.versions:
            alternatives.append(choice)
            n = len(rows)
            features.append(
                dict(
                    base=rank / n,
                    quality=sum(x.get("quality", 0.5) for x in rows) / n,
                    scarcity=sum(fee[s] for s in layout) / n,
                    novelty=sum(1 / math.sqrt(1 + x.get("n", 0)) for x in rows) / n,
                    independent=int(layout[0] != layout[-1]),
                    diversity=len(counts) / len(providers),
                )
            )
        if best is None or rank > best[0]:
            best = choice
    if features:
        best = alternatives[branch.rank("team", features)[0]]
    for seat in order:
        if (seat, 1) in choices:
            continue
        reason = (
            "provider call cap"
            if used.get(seat, 0) >= p["daily_per_seat"]
            else "unavailable or protected"
        )
        if snapshot and reason != "provider call cap":
            reasons = sorted(
                {
                    r.get("issue", "pool cap")
                    for r in snapshot["profiles"]
                    if r["provider"] == seat
                }
            )
            reason = ", ".join(reasons) or "no profile"
        gap(
            c,
            event["id"],
            model(seat),
            ("covered by other resources: " if best else "deferred: ") + reason,
            1,
            now,
        )
    if not best:
        gap(
            c,
            event["id"],
            "intelligence",
            "deferred: too few eligible attempts",
            len(labels),
            now,
        )
        return None
    _, layout, counts, team, team_key, fee = best
    routes = {}
    if snapshot:
        for seat in counts:
            slots = [i for i, s in enumerate(layout) if s == seat]
            aliases = [choices[seat, n + 1][0] for n in range(len(slots))]
            if len(set(aliases)) == 1:
                routes[seat] = aliases[0]
            else:
                routes.update({str(i): alias for i, alias in zip(slots, aliases)})
    return dict(
        seats=layout,
        routes=routes,
        mode=mode,
        tasks=labels,
        team=team,
        context=team_key,
        costs={s: round(v, 4) for s, v in fee.items()},
        alternatives=feasible,
        estimates=[
            dict(
                resource=k,
                task=t,
                quality=memory.get((k, t), {}).get("quality", 0.5),
                samples=memory.get((k, t), {}).get("n", 0),
                scarcity=round(fee[s], 4),
            )
            for k, s, t in zip(resources(layout), layout, labels)
        ],
    )


def charge(c, job, seat, now, slot):
    plan = job.get("plan")
    if not plan or slot is None:
        return
    if plan["seats"][slot] != seat:
        raise ValueError("assignment does not match routing")
    c.execute(
        """INSERT INTO allocations(event,lease,slot,stamp,resource,instance,task,units,mode,state)
       VALUES(?,?,?,?,?,?,?,?,?,'started')""",
        (
            job["event"]["id"],
            job["key"],
            str(slot),
            now,
            plan["estimates"][slot]["resource"],
            job["routes"].get(str(slot), job["routes"].get(seat)),
            plan["tasks"][slot],
            1,
            plan["mode"],
        ),
    )


def finish(c, job, record, now):
    event, key = job["event"]["id"], job["key"]
    d = record["decision"]
    plan = job.get("plan")

    def add(k, task, n, kind):
        c.execute(
            """INSERT INTO allocations(event,lease,slot,stamp,resource,task,units,mode,state)
           VALUES(?,?,?,?,?,?,?,?,?)""",
            (event, key, k, now, k, task, n, plan["mode"] if plan else "fixed", kind),
        )

    if plan:
        for slot in range(len(plan["seats"])):
            board = record["board"]
            peer = None
            if "workflow" in job["event"]:
                peer = None
            elif slot < len(board):
                # Self-citations are never a vote. Losing work has no economic attribution.
                if plan["seats"][slot] != record["chair"]:
                    peer = int(slot + 1 in d["use"])
                elif slot + 1 not in d["use"]:
                    peer = -1
            invalid = slot < len(board) and "bid" not in board[slot]
            c.execute(
                "UPDATE allocations SET state=?,peer=?,seconds=? WHERE lease=? AND slot=?",
                (
                    "failed" if invalid else "complete",
                    peer,
                    job.get("seconds", {}).get(str(slot)),
                    key,
                    str(slot),
                ),
            )
        add(plan["team"], plan["context"], 1, "complete")
        record["routing"] = plan
        for k, reason, n in record.get("shortages", []):
            gap(c, event, k, reason, n, now)
    for k, n in {
        **record["reserved"],
        **{"stock:" + k: n for k, n in record["resource_holds"].items()},
    }.items():
        if n:
            add(k, record.get("purpose", "general"), n, "paper")


def trial(row):
    terms = json.loads(row["terms"])
    result = dict(row) | dict(terms=terms, incremental_net=row["benefit"] - row["cost"])
    if terms.get("comparison"):
        result["projected_net"] = terms["comparison"]["base"] - terms["max_usd"]
        result["vs_projection"] = result["incremental_net"] - result["projected_net"]
    return result


def summary(c, now):
    from .fleet import selectors

    metrics = stats(c, now)
    available = selectors(c)
    return dict(
        models={s: model(s, ", ".join(ids)) for s, ids in available.items()},
        selectors=[model(s, v) for s, ids in available.items() for v in ids],
        next_mode=mode_for(c),
        performance=[
            dict(resource=k, task=t, **v) for (k, t), v in sorted(metrics.items())
        ],
        pressure=[
            dict(r)
            for r in c.execute(
                """SELECT resource,reason,count(*) events,sum(units) units
        FROM pressure WHERE stamp>=? GROUP BY resource,reason ORDER BY events DESC,resource LIMIT 40""",
                (now - 30 * DAY,),
            )
        ],
        latest=[
            dict(event=r["event"], **json.loads(r["payload"])["routing"])
            for r in c.execute("""SELECT d.event,d.payload FROM decisions d WHERE EXISTS
            (SELECT 1 FROM allocations a WHERE a.event=d.event AND a.state='complete') ORDER BY d.seq DESC LIMIT 8""")
        ],
        recent=[
            dict(r)
            for r in c.execute(
                """SELECT a.*,q.quality FROM allocations a LEFT JOIN assessments q ON a.id=q.allocation ORDER BY a.id DESC LIMIT 60"""
            )
        ],
        trials=[
            trial(r)
            for r in c.execute(
                """SELECT v.*,p.terms FROM evaluations v JOIN petitions p USING(event) ORDER BY v.stamp DESC LIMIT 12"""
            )
        ],
    )


def brief(c, now):
    data = summary(c, now)
    rows = data["performance"]
    return dict(
        selectors=data["selectors"],
        outcomes=sorted(
            rows, key=lambda x: (x["reviews"] + x["settled"], x["n"]), reverse=True
        )[:24],
        pressure=data["pressure"][:12],
        trials=data["trials"][:4],
        guidance="Quality is a sparse routing estimate, not a probability. Settlements are shared associations. Substitution and protected quotas are not lost sales. Do not sum outcomes across rows.",
    )


def stock(b, option, event, shortages, stock_evidence, branch=None, slot=0):
    """Choose a substitute only from an expressly interchangeable group of stock."""
    subject = b.get("purpose", "general")
    if not isinstance(subject, str) or not re.fullmatch(
        "[a-z][a-z0-9_-]{0,35}", subject
    ):
        raise ValueError("bad task")
    stock = event.get("inventory", {}).get("resources", {})
    grants = option["resources"]
    if not isinstance(grants, dict):
        raise ValueError("bad demand")
    for key, n in grants.items():
        available = stock.get(key, {}).get("free", 0)
        if key in stock and type(n) is int and available < n <= 10**8:
            shortages.append(
                ("stock:" + key, "insufficient paper grant", n - available)
            )
    for key in ("cash", "hours"):
        n = option[key]
        if type(n) is int and event["limits"][key] < n <= 10**8:
            shortages.append((key, "paper limit", n - event["limits"][key]))
    alternatives = b.get("substitutes", {})
    if not alternatives:
        return
    if not isinstance(alternatives, dict) or not 2 <= len(alternatives) <= 8:
        raise ValueError("invalid substitutes")
    eligible = []
    book = event["exchange"]["evidence"]
    for k, n in alternatives.items():
        if not k.isidentifier() or type(n) is not int or not 1 <= n <= 10**8:
            raise ValueError("invalid quantity")
        row = stock.get(k, {})
        supply = row.get("free", 0) - grants.get(k, 0)
        if supply < n:
            if k in stock:
                shortages.append(
                    ("stock:" + k, "alternative unavailable", n - max(0, supply))
                )
            continue
        stats = stock_evidence.get(("stock:" + k, subject), {})
        eligible.append(
            (
                value(stats, n / supply, book["mode"]),
                k,
                n,
                dict(
                    quality=stats.get("quality", 0.5),
                    scarcity=n / supply,
                    novelty=1 / math.sqrt(1 + stats.get("n", 0)),
                ),
            )
        )
    if not eligible:
        raise ValueError("no eligible substitute")
    eligible.sort(reverse=True)
    i = 0
    if branch and "stock" in branch.versions:
        i = branch.rank(
            "stock", [dict(features, base=v) for v, _, _, features in eligible], slot
        )[0]
    _, k, n, _ = eligible[i]
    option["resources"] = dict(grants)
    option["resources"][k] = grants.get(k, 0) + n
    b["selected_stock"] = k
    b["resources"] = option["resources"]


def request_details(req):
    """Optional structured comparison. The cost ceiling covers the entire stated term."""
    if "comparison" not in req:
        return
    x = req["comparison"]
    if (
        not isinstance(x, dict)
        or set(x) != {"resource", "change", "low", "base", "high", "measure"}
        or x["change"] not in ("add", "release", "swap", "reallocate", "trial")
        or not isinstance(x["resource"], str)
        or not re.fullmatch("[a-zA-Z0-9_:.+-]{1,110}", x["resource"])
        or not isinstance(x["measure"], str)
        or not 1 <= len(x["measure"].strip()) <= 360
        or any(
            type(x[k]) is not int or abs(x[k]) > 10**9 for k in ("low", "base", "high")
        )
        or not x["low"] <= x["base"] <= x["high"]
    ):
        raise ValueError("invalid marginal comparison")


GUIDE = """
All scarce resources compete under the same rules. In bids, optionally name a reusable lowercase purpose (one slug).
For a task needing any ONE of several explicitly equivalent resources, put quantities in substitutes, e.g. {"source_a":2,"source_b":1}.
These are additional to required resources. Use exact inventory keys only, never assume grants, never substitute between
restricted uses. The router chooses at most one. Study shared evidence, propose better combinations and identify the real bottleneck.
"""
INVEST = """
Even when no bid can be funded, one portfolio-wide request is allowed. Any scarce resource including a specific model, human time or a channel can be expanded, swapped, released, or reallocated.
Compare doing nothing and the best available substitute first. A local call ceiling cannot be fixed by buying another seat.
Include this object INSIDE a request if there is evidence for a bounded trial:
"comparison":{"resource":"exact stock:key or model:provider:selector or proposed slug","change":"add|release|swap|reallocate|trial",
"low":0,"base":0,"high":0,"measure":"how to measure additional value vs the alternative"}.
Use one change name. The three numbers are estimated incremental contribution in USD over the term BEFORE the proposed
total max_usd, after all other costs. Allow negative outcomes. Give assumptions and evidence in basis. Zero cost is allowed
for internal changes. Never invent observed prices or demand. Avoid repeating pending or declined requests without new evidence.
"""
