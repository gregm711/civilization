"""Local, explicit operator interface. No inbound network listener."""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from .store import Ledger
from .worker import step
from .commons import pulse, search
from .models import PROVIDERS, SEATS, verify


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog="python3 -m civ")
    parser.add_argument("--db", type=Path, default=Path(".state/city.sqlite"))
    cmds = parser.add_subparsers(dest="cmd", required=True)
    cmds.add_parser("doctor").add_argument("provider", nargs="?", choices=PROVIDERS)
    for name in ("status", "pause", "resume", "demo"):
        cmds.add_parser(name)
    for name in ("policy", "queue"):
        c = cmds.add_parser(name)
        c.add_argument("file", type=Path)
        if name == "policy":
            c.add_argument("--reason", default="Owner policy update")
        if name == "queue":
            c.add_argument("--due", type=int, default=0, help="UTC epoch seconds")
    for name in ("once", "watch", "pulse"):
        c = cmds.add_parser(name)
        c.add_argument("--subscriptions", required=True, action="store_true")
        if name == "watch":
            mode = c.add_mutually_exclusive_group()
            mode.add_argument(
                "--adaptive",
                action="store_true",
                help="use the owner budget and respond to new settlements",
            )
            mode.add_argument(
                "--pulse-hours", type=int, choices=range(1, 169), metavar="1..168"
            )
    c = cmds.add_parser("trace")
    c.add_argument("event")
    c.add_argument("--blind", action="store_true")
    cmds.add_parser("portfolio")
    c = cmds.add_parser("log-time")
    c.add_argument("event")
    c.add_argument("person")
    c.add_argument("minutes", type=int)
    c.add_argument("reason")
    cmds.add_parser("access")
    cmds.add_parser("research").add_argument("query")
    docs = cmds.add_parser("library")
    docs.add_argument("name", nargs="?")
    source = docs.add_mutually_exclusive_group()
    source.add_argument("--file", type=Path)
    source.add_argument("--url")
    source.add_argument("--remove", action="store_true")
    cmds.add_parser("commons")
    cmds.add_parser("contribute").add_argument("file", type=Path)
    cmds.add_parser("find").add_argument("terms")
    cmds.add_parser("release").add_argument("id")
    cmds.add_parser("retry").add_argument("id")
    c = cmds.add_parser("trial")
    c.add_argument("source")
    c.add_argument("target")
    c = cmds.add_parser("settle")
    for key in ("id", "ref", "gross", "cost", "note"):
        c.add_argument(key, type=int if key in ("gross", "cost") else str)
    cmds.add_parser("report").add_argument(
        "path", type=Path, nargs="?", default=Path(".state/report.html")
    )
    cmds.add_parser("inventory")
    cmds.add_parser("frontier").add_argument(
        "action", nargs="?", choices=("show", "on", "off", "refresh"), default="show"
    )
    cmds.add_parser("allocation")
    c = cmds.add_parser("assess")
    c.add_argument("allocation", type=int)
    c.add_argument("quality", type=int)
    c.add_argument("evidence")
    c = cmds.add_parser("measure-change")
    c.add_argument("event")
    c.add_argument("benefit", type=int)
    c.add_argument("cost", type=int)
    c.add_argument("evidence")
    c = cmds.add_parser("compare-model")
    c.add_argument("provider", choices=PROVIDERS)
    c.add_argument("candidate")
    c.add_argument("--subscriptions", action="store_true", required=True)
    cmds.add_parser("market").add_argument(
        "action", choices=("on", "off", "show"), nargs="?", default="show"
    )
    c = cmds.add_parser("market-news")
    c.add_argument("firm")
    c.add_argument("body")
    c = cmds.add_parser("list-business")
    for key in ("key", "name", "offer", "need"):
        c.add_argument(key)
    c = cmds.add_parser("review-request")
    c.add_argument("event")
    c.add_argument("state", choices=("declined", "investigate"))
    c.add_argument("reason")
    from . import cadence

    limit = cmds.add_parser("budget")
    limit.add_argument(
        "mode", nargs="?", choices=["show", "custom", *cadence.PRESETS], default="show"
    )
    for name in ("day", "week", "keep", "share"):
        limit.add_argument("--" + name, type=int)
    limit.add_argument("--explore", action="store_true")
    cmds.add_parser("subscriptions").add_argument("action", choices=("refresh", "show"))
    cmds.add_parser("load").add_argument("file", type=Path)
    cmds.add_parser("upgrades").add_argument(
        "action",
        choices=("on", "off", "rollback", "freeze", "status"),
        nargs="?",
        default="status",
    )
    cmds.add_parser("evolve").add_argument(
        "action", choices=("on", "off", "rollback", "status")
    )
    a = parser.parse_args()
    if a.cmd == "doctor":
        for s in (a.provider,) if a.provider else SEATS:
            verify(s)
            print(s, "subscription detected")
        return
    if a.cmd == "demo":
        from .report import demo

        demo()
        return
    db = Ledger(a.db)
    if a.cmd == "trace":
        from . import trace

        print(json.dumps(trace.read(db, a.event, a.blind), indent=2))
    elif a.cmd in ("portfolio", "log-time"):
        from . import portfolio

        if a.cmd == "log-time":
            portfolio.log_time(db, a.event, a.person, a.minutes, a.reason)
        print(json.dumps(portfolio.audit(db), indent=2))
    elif a.cmd == "library":
        from . import library

        if a.name or a.file or a.url is not None or a.remove:
            if not a.name or not (a.file or a.url or a.remove):
                parser.error("provide a name and one of --file, --url or --remove")
            library.register(
                db, a.name, a.file.read_text() if a.file else None, url=a.url
            )
        with db.db() as c:
            print(json.dumps(library.catalog(c), indent=2))
    elif a.cmd == "frontier":
        from . import frontier

        if a.action in ("on", "off"):
            frontier.control(db, a.action == "on")
        if a.action in ("on", "refresh"):
            frontier.poll(db, force=a.action == "refresh")
        print(json.dumps(db.snapshot()["frontier"], indent=2))
    elif a.cmd in ("allocation", "assess", "measure-change"):
        from . import allocation

        if a.cmd == "assess":
            allocation.review(db, a.allocation, a.quality, a.evidence)
        elif a.cmd == "measure-change":
            allocation.evaluate(db, a.event, a.benefit, a.cost, a.evidence)
        print(json.dumps(db.snapshot()["allocation"], indent=2))
    elif a.cmd == "compare-model":
        from . import compare

        print(json.dumps(compare.run(db, a.provider, a.candidate), indent=2))
    elif a.cmd in ("market", "list-business", "review-request", "market-news"):
        from . import market

        if a.cmd == "market-news":
            market.publish(db, a.firm, a.body)
        elif a.cmd == "list-business":
            market.list_business(db, a.key, a.name, a.offer, a.need)
        elif a.cmd == "review-request":
            market.review(db, a.event, a.state, a.reason)
        elif a.action != "show":
            market.control(db, a.action == "on")
        print(json.dumps(db.snapshot()["exchange"], indent=2))
    elif a.cmd == "budget":
        if a.mode == "custom":
            if None in (a.day, a.week, a.keep, a.share):
                parser.error("set --day --week --keep --share, optionally --explore")
            cadence.configure(
                db,
                dict(
                    day=a.day,
                    week=a.week,
                    keep=a.keep,
                    share=a.share,
                    explore=a.explore,
                ),
            )
        elif a.mode != "show":
            cadence.configure(db, cadence.PRESETS[a.mode])
        print(json.dumps(db.snapshot()["cadence"], indent=2))
    elif a.cmd == "subscriptions":
        from . import fleet

        data = (
            fleet.refresh(db)
            if a.action == "refresh"
            else db.snapshot()["subscriptions"]
        )
        print(json.dumps(data, indent=2))
    elif a.cmd == "load":
        from .inventory import publish

        print("Inventory revision", publish(db, json.loads(a.file.read_text())))
    elif a.cmd == "inventory":
        print(json.dumps(db.snapshot()["inventory"], indent=2))
    elif a.cmd == "upgrades":
        from . import upgrades

        with db.db() as c:
            if a.action != "status":
                upgrades.control(c, a.action)
            print(json.dumps(upgrades.summary(c), indent=2))
    elif a.cmd == "evolve":
        from . import evolution

        with db.db() as c:
            if a.action != "status":
                evolution.control(c, a.action)
            print(json.dumps(evolution.state(c)))
    elif a.cmd == "policy":
        db.set_policy(json.loads(a.file.read_text()), a.reason)
    elif a.cmd == "queue":
        print(
            "queued"
            if db.queue(json.loads(a.file.read_text()), a.due)
            else "already known"
        )
    elif a.cmd == "access":
        print(json.dumps(db.access(), indent=2, ensure_ascii=False))
    elif a.cmd == "status":
        print(json.dumps(db.snapshot(), indent=2, ensure_ascii=False))
    elif a.cmd in ("commons", "research", "contribute"):
        from . import commons

        if a.cmd == "contribute":
            print(commons.publish(db, json.loads(a.file.read_text()), int(time.time())))
        else:
            with db.db() as c:
                print(
                    json.dumps(
                        commons.research(c, a.query, 12)
                        if a.cmd == "research"
                        else commons.board(c, int(time.time())),
                        indent=2,
                    )
                )
    elif a.cmd == "find":
        with db.db() as c:
            print(
                json.dumps(search(c, a.terms, limit=20), indent=2, ensure_ascii=False)
            )
    elif a.cmd == "release":
        db.release(a.id)
    elif a.cmd == "retry":
        db.retry(a.id)
    elif a.cmd in ("pause", "resume"):
        db.pause(a.cmd == "pause")
    elif a.cmd == "trial":
        db.trial(a.source, a.target)
    elif a.cmd == "settle":
        db.resolve(a.id, a.ref, a.gross, a.cost, a.note)
    elif a.cmd == "report":
        from .report import report

        report(db.snapshot(), a.path)
    else:
        with db.db() as c:
            db.current(c)
            adaptive = a.cmd == "watch" and a.adaptive
            if adaptive and not cadence.config(c):
                parser.error("configure an owner budget first")
        while True:
            try:
                if adaptive:
                    from . import watch, fleet

                    print(
                        watch.tick(db, lambda: None, lambda: fleet.refresh(db)),
                        flush=True,
                    )
                elif a.cmd == "pulse":
                    pulse(db, int(time.time()), 3600)
                elif a.cmd == "watch" and a.pulse_hours:
                    pulse(db, int(time.time()), a.pulse_hours * 3600)
                result = None if adaptive else step(db)
                if result:
                    print(
                        json.dumps(result["decision"], ensure_ascii=False, indent=2),
                        flush=True,
                    )
                elif a.cmd != "watch":
                    print("Idle. Check due times, pause, active lease and quotas.")
            except Exception as e:
                if a.cmd != "watch":
                    raise
                print("Run failed.", type(e).__name__, file=sys.stderr, flush=True)
            if a.cmd != "watch":
                return
            time.sleep(60 if adaptive else 10)


if __name__ == "__main__":
    main()
