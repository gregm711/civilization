"""One local ledger. Locks cover state transitions, never inference."""

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .council import ARMS, costs, encode, validate
from .models import PROVIDERS, SEATS, roster
from .commons import search
from . import (
    inventory,
    evolution,
    fleet,
    cadence,
    market,
    lab,
    compare,
    allocation,
    frontier,
    upgrades,
    commons,
    treasury,
    desk,
    portfolio,
    trace,
    library,
    workflow,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS policy(version INTEGER PRIMARY KEY, spec TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,body TEXT NOT NULL,due INTEGER NOT NULL,
 status TEXT NOT NULL,lease TEXT,until_ts INTEGER,attempt INTEGER DEFAULT 0,error TEXT);
CREATE TABLE IF NOT EXISTS usage(event TEXT,seat TEXT,stamp INTEGER,lease TEXT);
CREATE TABLE IF NOT EXISTS decisions(seq INTEGER PRIMARY KEY,event TEXT UNIQUE,
 stamp INTEGER,version INTEGER,payload TEXT,cash INTEGER,hours INTEGER);
CREATE TABLE IF NOT EXISTS receipts(event TEXT PRIMARY KEY,ref TEXT UNIQUE,
 gross INTEGER,cost INTEGER,note TEXT,stamp INTEGER);
CREATE TABLE IF NOT EXISTS trials(target TEXT PRIMARY KEY,source TEXT NOT NULL,proposal TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS controls(name TEXT PRIMARY KEY,value INTEGER);
"""


def policy_ok(p):
    if (
        not isinstance(p, dict)
        or not isinstance(p.get("goal"), str)
        or not p["goal"].strip()
        or len(p["goal"]) > 2000
        or p.get("arm") not in ARMS
    ):
        raise ValueError("invalid goal or arm")
    for k in ["cash", "hours", "daily_calls", "daily_per_seat"]:
        if type(p.get(k)) is not int or not 0 <= p[k] <= 100000000:
            raise ValueError(k)
    treasury.validate(p)
    portfolio.check_people(p)
    if set(p) - {"funding", "people"} != set(
        "goal arm cash hours daily_calls daily_per_seat".split()
    ):
        raise ValueError("unexpected policy keys")


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.db() as c:
            c.executescript(
                SCHEMA
                + inventory.SCHEMA
                + evolution.SCHEMA
                + fleet.SCHEMA
                + cadence.SCHEMA
                + market.SCHEMA
                + lab.SCHEMA
                + compare.SCHEMA
                + allocation.SCHEMA
                + frontier.SCHEMA
                + upgrades.SCHEMA
                + commons.SCHEMA
                + library.SCHEMA
                + portfolio.SCHEMA
                + trace.SCHEMA
            )

    @contextmanager
    def db(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            with c:
                c.execute("BEGIN IMMEDIATE")
                yield c
        finally:
            c.close()

    def set_policy(self, p, reason="Owner policy update"):
        policy_ok(p)
        commons.checked(dict(kind="note", body=reason, basis="owner policy"))
        with self.db() as c:
            prior = c.execute(
                "SELECT spec FROM policy ORDER BY version DESC LIMIT 1"
            ).fetchone()
            if prior and json.loads(prior[0]) == p:
                return
            if prior:
                # A proposal made under a superseded mandate needs a fresh decision.
                c.execute("""UPDATE events SET status='cancelled',error='superseded policy'
                    WHERE status='queued' AND id IN (SELECT child FROM experiments)""")
                c.execute(
                    "UPDATE experiments SET state='withdrawn' WHERE state IN ('pending','queued','failed')"
                )
                if json.loads(prior[0])["goal"] != p["goal"]:
                    for row in c.execute(
                        "SELECT id FROM programs WHERE state='live'"
                    ).fetchall():
                        upgrades.transition(
                            c,
                            row["id"],
                            "retired",
                            "Objective changed. Revalidate before reuse.",
                            int(time.time()),
                        )
                trial = upgrades.current(c, "trial")
                if trial:
                    upgrades.revert(
                        c,
                        trial,
                        "Policy changed. Reconsider under current terms.",
                        int(time.time()),
                    )
            version = c.execute(
                "INSERT INTO policy(spec) VALUES(?)", (encode(p),)
            ).lastrowid
            c.execute(
                "INSERT INTO changes VALUES(?,?,?)", (version, int(time.time()), reason)
            )
            if prior:
                if (
                    json.loads(prior[0])["goal"] == p["goal"]
                    and p["arm"] == "civilization"
                ):
                    c.execute(
                        "UPDATE work_items SET version=? WHERE event IN (SELECT id FROM events WHERE status='queued')",
                        (version,),
                    )
                else:
                    c.execute(
                        "UPDATE events SET status='cancelled',error='objective changed' WHERE status='queued' AND id IN (SELECT event FROM work_items)"
                    )

    def pause(self, action):
        with self.db() as c:
            c.execute(
                "INSERT OR REPLACE INTO controls VALUES('pause',?)", (int(action),)
            )
            if action:
                c.execute(
                    "UPDATE events SET status='failed',error='paused during run',lease=NULL WHERE status='working'"
                )

    def queue(self, event, due=0):
        if (
            not isinstance(event, dict)
            or not isinstance(event.get("id"), str)
            or set(event) != set("id signal options limits".split())
            or event["id"].startswith(("pulse_", "lab_", "compare_", "work_"))
        ):
            raise ValueError(
                "expected id, signal, options and limits with a non-reserved id"
            )
        validate(event)
        with self.db() as c:
            prior = c.execute(
                "SELECT body FROM events WHERE id=?", (event["id"],)
            ).fetchone()
            if prior:
                if prior[0] != encode(event):
                    raise ValueError("event id collision")
                return False
            c.execute(
                "INSERT INTO events(id,body,due,status) VALUES (?,?,?,'queued')",
                (event["id"], encode(event), due),
            )
            return True

    @staticmethod
    def current(c):
        row = c.execute("SELECT * FROM policy ORDER BY version DESC LIMIT 1").fetchone()
        if not row:
            raise ValueError("initialize a policy first")
        return row[0], json.loads(row[1])

    @staticmethod
    def paused(c):
        return bool(
            c.execute(
                "SELECT 1 FROM controls WHERE name='pause' AND value=1"
            ).fetchone()
        )

    @staticmethod
    def outstanding(c):
        cash = c.execute("""SELECT coalesce(sum(cash),0) FROM decisions
        JOIN events ON events.id=decisions.event WHERE events.status='decided'""").fetchone()[
            0
        ]
        cash += c.execute(
            """SELECT coalesce(sum(json_extract(price,'$.cash')),0) FROM work_items w JOIN events e ON w.event=e.id WHERE e.status='working'"""
        ).fetchone()[0]
        policy = Ledger.current(c)[1]
        owner = portfolio.people(c, policy)["owner"]
        return cash, policy["hours"] - owner["free"] // 60

    @staticmethod
    def history(c):
        # Latest work plus resolved experiments, even if a newer untested venture exists.
        rows = c.execute("""SELECT seq,event,payload,gross,cost,note,status FROM decisions LEFT JOIN receipts USING(event) JOIN events ON events.id=decisions.event
        ORDER BY max(decisions.stamp,coalesce(receipts.stamp,0)) DESC,seq DESC LIMIT 6""")
        history = []
        for r in rows:
            record = json.loads(r["payload"])
            d = record["decision"]
            history.append(
                dict(
                    source=r["event"],
                    review=f"review/{r['seq']}",
                    status=r["status"],
                    steward=record["chair"],
                    venture=d["venture"][:180],
                    lesson=d["lesson"][:400],
                    stop=d.get("stop", "")[:260],
                    next=d.get("next", "")[:260],
                    proposal=d["amendment"][:300],
                    forecast=d["forecast"],
                    work=d["work"][:600],
                    market=[
                        dict(
                            seat=b["seat"],
                            offers=b["bid"]["offer"][:220],
                            needs=b["bid"]["need"][:180],
                        )
                        for b in record["board"]
                        if "bid" in b
                    ],
                    observed_net=r["gross"] - r["cost"]
                    if r["gross"] is not None
                    else None,
                    forecast_error=d["forecast"] - (r["gross"] - r["cost"])
                    if r["gross"] is not None
                    else None,
                    evidence=r["note"]
                    or "no observed outcome, keep separate from collections",
                )
            )
        return history

    def trial(self, source, target):
        """Apply one proposed process change to one queued decision, never to policy."""
        with self.db() as c:
            prior = c.execute(
                "SELECT payload FROM decisions WHERE event=?", (source,)
            ).fetchone()
            if (
                not prior
                or not c.execute(
                    "SELECT 1 FROM events WHERE id=? AND status='queued'", (target,)
                ).fetchone()
            ):
                raise ValueError("expected a prior decision and queued target")
            proposal = json.loads(prior[0])["decision"]["amendment"]
            c.execute("INSERT INTO trials VALUES(?,?,?)", (target, source, proposal))

    def claim(self, now, *, batch=None):
        config = fleet.profiles(self)
        with self.db() as c:
            if self.paused(c):
                return
            version, p = self.current(c)
            c.execute(
                "UPDATE events SET status='failed',error='expired lease',lease=NULL WHERE status='working' AND until_ts<=?",
                (now,),
            )
            c.execute(
                """UPDATE events SET status='cancelled',error='assignment expired' WHERE status='queued'
              AND id IN (SELECT event FROM work_items WHERE created<=?)""",
                (now - 7 * cadence.DAY,),
            )
            running = c.execute("""SELECT r.batch FROM events e LEFT JOIN dispatches r ON r.lease=e.lease
                WHERE e.status='working' LIMIT 1""").fetchone()
            if running and (
                not running["batch"] or batch and batch != running["batch"]
            ):
                return
            row = cadence.first(c, now)
            if row and cadence.kind(c, row["id"]) == "work":
                return portfolio.claim(
                    self,
                    c,
                    now,
                    p,
                    version,
                    config,
                    batch or (running and running["batch"]),
                )
            if running or batch:
                return
            if not row or cadence.gate(c, now, p, cadence.kind(c, row["id"])):
                return
            if cadence.config(c) and not config:
                return
            event = json.loads(row["body"])
            inventory_revision = inventory.prepare(c, event, now)
            updates = frontier.packet(c, now)
            if updates:
                event["frontier"] = updates
            method = evolution.state(c)
            if method["enabled"] or method["version"]:
                event["method"] = method
            available = self.outstanding(c)
            funds = treasury.position(c, p, available[0])
            allowed = p | dict(cash=funds["limit"])
            for resource, used in zip(("cash", "hours"), available):
                event["limits"][resource] = min(
                    event["limits"][resource], max(0, allowed[resource] - used)
                )
            try:
                validate(event)
            except ValueError:
                c.execute(
                    "UPDATE events SET status='failed',error='obligation exceeds available resources' WHERE id=?",
                    (row["id"],),
                )
                return
            used = dict(
                c.execute(
                    "SELECT seat,count(*) FROM usage WHERE stamp>=? GROUP BY seat",
                    (now - now % 86400,),
                )
            )
            fleet.check_config(c, config)
            snapshot = fleet.status(c, now)
            providers = roster(snapshot)
            lead = c.execute("SELECT count(*) FROM decisions").fetchone()[0] % len(
                providers
            )
            exchange = (
                market.enabled(c)
                and p["arm"] == "civilization"
                and cadence.kind(c, row["id"]) in ("explore", "signal", "urgent")
            )
            experiment = cadence.kind(c, row["id"]) == "experiment"
            if experiment:
                if not market.enabled(c) or p["arm"] != "civilization":
                    return
                try:
                    size = lab.prepare(c, event, now)
                except ValueError:
                    c.execute(
                        "UPDATE events SET status='cancelled',error='inactive experiment' WHERE id=?",
                        (row["id"],),
                    )
                    c.execute(
                        "UPDATE experiments SET state='withdrawn' WHERE child=?",
                        (row["id"],),
                    )
                    return
                if not size:
                    return
            plan = None
            stock_evidence = {}
            branch = upgrades.branch(c, now) if exchange else None
            budget = cadence.counts(c, now, p)
            remaining = min(
                p["daily_calls"] - sum(used.values()),
                budget["remaining"] if budget else p["daily_calls"],
            )
            if exchange:
                if budget:
                    remaining = cadence.discretionary(
                        budget, cadence.kind(c, row["id"])
                    )
                workflow.select(event, branch)
            if exchange or experiment:
                if len(allocation.tasks(event)) <= remaining:
                    plan = allocation.plan(
                        c, event, snapshot, used, p, lead, now, branch
                    )
                if not plan and exchange and remaining >= 1:
                    # Fallback is not evidence for or against a different workflow.
                    if "workflow" in event:
                        allocation.gap(
                            c,
                            event["id"],
                            "intelligence",
                            "workflow could not fit",
                            len(allocation.tasks(event)),
                            now,
                        )
                    if branch and branch.versions:
                        branch = None
                    event["workflow"] = workflow.SINGLE
                    plan = allocation.plan(c, event, snapshot, used, p, lead, now)
                if not plan:
                    return
                layout = plan["seats"]
                if exchange:
                    market.open_book(c, event, allowed, available, layout, branch)
                    event["exchange"]["treasury"] = funds
                    event["exchange"]["portfolio"] = portfolio.summary(c, p)
                    event["exchange"]["call_allowance"] = remaining
                    event["exchange"]["commons"] = commons.board(c, now, True)
                    if branch:
                        event["exchange"]["programs"] = upgrades.brief(c, branch)
                    if updates:
                        event["exchange"]["prior_bets"] = frontier.revisit(
                            c, now, updates["records"]
                        )
                    stock_evidence = {
                        key: s
                        for key, s in allocation.stats(c, now).items()
                        if key[0].startswith("stock:")
                    }
                    event["exchange"]["evidence"] = dict(
                        allocation.brief(c, now), mode=plan["mode"]
                    )
                else:
                    event["lab"]["seats"] = layout

            # Rotate the same three council roles across the enrolled providers.
            panel = providers[lead:] + providers[:lead]
            if not plan and providers != SEATS:
                ready = {
                    r["provider"] for r in snapshot["profiles"] if not r.get("issue")
                }
                panel = tuple(s for s in panel if s in ready)[:3]
                if len(panel) < (1 if p["arm"] == "solo" else 3):
                    return

            def need(seat):
                if exchange or experiment:
                    return layout.count(seat)
                if p["arm"] == "solo":
                    return 4 if panel[0] == seat else 0
                return panel.count(seat) + int(panel[0] == seat)

            size = len(layout) if plan else 4
            if remaining < size or any(
                used.get(s, 0) + need(s) > p["daily_per_seat"] for s in providers
            ):
                return
            routes = {}
            if snapshot:
                routes = (
                    plan["routes"]
                    if plan
                    else fleet.route(snapshot, {s: need(s) for s in providers})
                )
                if not routes:
                    return
                event["subscriptions"] = fleet.public(snapshot)
            key = uuid.uuid4().hex
            c.execute(
                "UPDATE events SET status='working',lease=?,until_ts=?,attempt=attempt+1,error=NULL WHERE id=?",
                (key, now + max(900, size * 200), row["id"]),
            )
            memory = self.history(c)
            older = search(c, event["signal"], 3, {x["source"] for x in memory}, branch)
            if older:
                memory.append(dict(source="archive", relevant_offers=older))
            trial = c.execute(
                "SELECT source,proposal FROM trials WHERE target=?", (event["id"],)
            ).fetchone()
            if trial:
                event["process_trial"] = dict(trial)
            return trace.capture(
                c,
                dict(
                    key=key,
                    branch=branch,
                    generation=upgrades.generation(c) if branch else None,
                    plan=plan,
                    stock_evidence=stock_evidence,
                    routes=routes,
                    reading=snapshot["seq"] if snapshot else None,
                    event=event,
                    version=version,
                    policy=p,
                    memory=memory,
                    lead=lead,
                    panel=panel,
                    inventory_revision=inventory_revision,
                    method=method,
                ),
                now,
            )

    def check(self, c, job, now):
        if (
            "lab" in job["event"]
            and c.execute(
                "SELECT 1 FROM events WHERE id=? AND status='released'",
                (job["event"]["lab"]["parent"],),
            ).fetchone()
        ):
            raise RuntimeError("parent released")
        if (
            self.paused(c)
            or evolution.state(c) != job["method"]
            or (job.get("branch") and upgrades.generation(c) != job["generation"])
            or self.current(c)[0] != job["version"]
            or not c.execute(
                "SELECT 1 FROM events WHERE lease=? AND status='working' AND until_ts>?",
                (job["key"], now),
            ).fetchone()
        ):
            raise RuntimeError("lease or policy changed")

    def charge(self, job, seat, now, slot=None):
        with self.db() as c:
            self.check(c, job, now)
            day = now - now % 86400
            total, indiv = c.execute(
                "SELECT count(*),coalesce(sum(seat=?),0) FROM usage WHERE stamp>=?",
                (seat, day),
            ).fetchone()
            p = job["policy"]
            budget = cadence.counts(c, now, p)
            if budget and budget["remaining"] < 1:
                raise RuntimeError("owner ceiling reached")
            if (
                seat not in PROVIDERS
                or total >= p["daily_calls"]
                or indiv >= p["daily_per_seat"]
                or c.execute(
                    "SELECT count(*) FROM usage WHERE lease=?", (job["key"],)
                ).fetchone()[0]
                >= (len(job["plan"]["seats"]) if job.get("plan") else 4)
            ):
                raise RuntimeError("quota exhausted")
            fleet.charge(c, job, seat, now, slot)
            allocation.charge(c, job, seat, now, slot)
            c.execute(
                "INSERT INTO usage VALUES(?,?,?,?)",
                (job["event"]["id"], seat, now, job["key"]),
            )

    def finish(self, job, record, now):
        with self.db() as c:
            self.check(c, job, now)
            work = bool(job.get("batch"))
            if work:
                # Remove this lease's temporary holds inside the same transaction that
                # checks and installs its final commitment. Other leases stay visible.
                c.execute("DELETE FROM holds WHERE event=?", (job["event"]["id"],))
                c.execute(
                    "UPDATE events SET status='finishing' WHERE lease=?", (job["key"],)
                )
            spend = costs(job["event"], record["decision"]["allocation"])
            if record["decision"]["allocation"]:
                free = portfolio.people(c, job["policy"])
                minutes = (
                    job["event"]["price"]["total_minutes"]
                    if work
                    else {"owner": 60 * spend["hours"]}
                )
                if any(n > free[k]["free"] for k, n in minutes.items()):
                    raise ValueError("human capacity changed")
            if (
                spend["cash"]
                > treasury.position(c, job["policy"], self.outstanding(c)[0])["free"]
            ):
                raise ValueError("settlement changed available capital")
            if spend != record["reserved"]:
                raise ValueError("bad reservation")
            record["resource_holds"] = inventory.reserve(
                c, job, record["decision"]["allocation"], now
            )
            if "exchange" in job["event"] or "lab" in job["event"]:
                commons.capture(c, job["event"]["id"], record, now)
                commons.acknowledge(c, job, record)
            if "exchange" in job["event"]:
                portfolio.propose(c, job, record, now)
                market.commit(c, job["event"]["id"], record, now)
                if not work:
                    frontier.capture(c, job["event"], record, now)
                    upgrades.finish(c, job, record, now)
            if "lab" in job["event"]:
                lab.finish(c, job["event"], record, now)
            allocation.finish(c, job, record, now)
            # Keep the review method constant while a challenger is being measured.
            trial = upgrades.current(c, "trial") or (
                job.get("branch")
                and any(r["state"] == "trial" for r in job["branch"].versions.values())
            )
            record["next_revision"] = (
                None
                if trial or work
                else evolution.advance(c, job["event"]["id"], record["decision"], now)
            )
            record.update(
                event=job["event"],
                routes=job["routes"],
                reading=job["reading"],
                inherited=[x["source"] for x in job["memory"]],
            )
            c.execute(
                "INSERT INTO decisions(event,stamp,version,payload,cash,hours) VALUES(?,?,?,?,?,?)",
                (
                    job["event"]["id"],
                    now,
                    job["version"],
                    encode(record),
                    spend["cash"],
                    spend["hours"],
                ),
            )
            c.execute(
                "UPDATE events SET status=?,lease=NULL WHERE lease=?",
                (
                    "released"
                    if "lab" in job["event"]
                    or (work and not record["decision"]["allocation"])
                    else "decided",
                    job["key"],
                ),
            )

    def fail(self, job, reason):
        with self.db() as c:
            if c.execute(
                "SELECT 1 FROM events WHERE status='working' AND lease=?", (job["key"],)
            ).fetchone():
                upgrades.failure(c, job, int(time.time()))
            c.execute(
                "UPDATE allocations SET state='incomplete' WHERE lease=? AND state='started'",
                (job["key"],),
            )
            c.execute(
                "UPDATE events SET status='failed',lease=NULL,error=? WHERE lease=?",
                (reason, job["key"]),
            )

    def retry(self, event):
        if event.startswith("compare_"):
            raise ValueError("start a new model comparison")
        with self.db() as c:
            if not c.execute(
                "UPDATE events SET status='queued',error=NULL WHERE status='failed' AND id=?",
                (event,),
            ).rowcount:
                raise ValueError("expected failed event")

    def resolve(self, event, ref, gross, cost, note, *, now=None):
        now = int(time.time()) if now is None else now
        ref = ref.strip()
        if (
            not ref
            or len(ref) > 180
            or not note.strip()
            or len(note) > 600
            or any(type(n) is not int or not 0 <= n <= 10**10 for n in (gross, cost))
        ):
            raise ValueError("invalid evidence")
        with self.db() as c:
            if event.startswith(("lab_", "compare_")):
                raise ValueError("settle the original award")
            if not c.execute(
                "SELECT 1 FROM decisions WHERE event=?", (event,)
            ).fetchone():
                raise ValueError("unknown decision")
            c.execute(
                "INSERT INTO receipts VALUES(?,?,?,?,?,?)",
                (event, ref, gross, cost, note, now),
            )
            c.execute("UPDATE events SET status='settled' WHERE id=?", (event,))
            upgrades.feedback(c, event, now)

    def release(self, event):
        with self.db() as c:
            if not c.execute(
                "UPDATE events SET status='released' WHERE id=? AND status='decided'",
                (event,),
            ).rowcount:
                raise ValueError("expected open paper reservation")

    def access(self, now=None):
        """One local observation. Never probe providers or return credentials."""
        now = int(time.time()) if now is None else now
        with self.db() as c:
            version, p = self.current(c)
            held = self.outstanding(c)
            meters = fleet.status(c, now)
            observed = inventory.current(c, now)
            exchange = market.enabled(c) and p["arm"] == "civilization"
            return dict(
                as_of=now,
                paused=self.paused(c),
                policy_version=version,
                objective=p["goal"],
                paper_only=True,
                external_writes=False,
                market=exchange,
                upgrades=upgrades.mode(c),
                frontier=frontier.enabled(c),
                sources=library.catalog(c),
                codex_research=desk.catalog(self, p),
                portfolio=portfolio.summary(c, p),
                treasury=treasury.position(c, p, held[0]),
                hours_free=max(0, p["hours"] - held[1]),
                daily_calls=p["daily_calls"],
                daily_per_provider=p["daily_per_seat"],
                cadence=cadence.summary(c, now, p),
                profiles=fleet.public(meters) if meters else [],
                inventory=inventory.compact(observed) if observed else None,
            )

    def snapshot(self):
        with self.db() as c:
            version, p = self.current(c)

            def rows(sql):
                return [dict(r) for r in c.execute(sql)]

            return dict(
                version=version,
                policy=p,
                paused=self.paused(c),
                inventory=inventory.current(c, int(time.time())),
                exchange=market.snapshot(c),
                allocation=allocation.summary(c, int(time.time())),
                frontier=frontier.snapshot(c, int(time.time())),
                comparisons=[
                    dict(row) | {"report": json.loads(row["report"])}
                    for row in c.execute(
                        "SELECT * FROM model_checks ORDER BY stamp DESC LIMIT 10"
                    )
                ],
                cadence=cadence.summary(c, int(time.time()), p),
                subscriptions=fleet.status(c, int(time.time())),
                evolution=evolution.state(c),
                upgrades=upgrades.summary(c),
                commons=commons.board(c, int(time.time())),
                revisions=rows("SELECT * FROM revisions ORDER BY version"),
                reservations=rows(
                    "SELECT holds.* FROM holds JOIN events ON events.id=holds.event WHERE status IN ('decided','working')"
                ),
                treasury=treasury.position(c, p, self.outstanding(c)[0]),
                outstanding=list(self.outstanding(c)),
                events=rows("SELECT id,status,due,attempt,error FROM events"),
                calls=rows("SELECT seat,count(*) AS attempts FROM usage GROUP BY seat"),
                decisions=[
                    json.loads(x[0])
                    for x in c.execute("SELECT payload FROM decisions ORDER BY seq")
                ],
                trials=rows("SELECT * FROM trials"),
                receipts=rows("SELECT * FROM receipts"),
            )
