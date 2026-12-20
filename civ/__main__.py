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
from .models import SEATS, verify


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog="python3 -m civ")
    parser.add_argument("--db", type=Path, default=Path(".state/city.sqlite"))
    cmds = parser.add_subparsers(dest="cmd", required=True)
    for name in ("doctor", "status", "pause", "resume", "demo"):
        cmds.add_parser(name)
    for name in ("policy", "queue"):
        c = cmds.add_parser(name)
        c.add_argument("file", type=Path)
        if name == "queue":
            c.add_argument("--due", type=int, default=0, help="UTC epoch seconds")
    for name in ("once", "watch", "pulse"):
        c = cmds.add_parser(name)
        c.add_argument("--subscriptions", required=True, action="store_true")
        if name == "watch":
            c.add_argument(
                "--pulse-hours", type=int, choices=range(1, 169), metavar="1..168"
            )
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
    cmds.add_parser("subscriptions").add_argument("action", choices=("refresh", "show"))
    cmds.add_parser("load").add_argument("file", type=Path)
    cmds.add_parser("evolve").add_argument(
        "action", choices=("on", "off", "rollback", "status")
    )
    a = parser.parse_args()
    if a.cmd == "doctor":
        for s in SEATS:
            verify(s)
            print(s, "subscription detected")
        return
    if a.cmd == "demo":
        from .report import demo

        demo()
        return
    db = Ledger(a.db)
    if a.cmd == "subscriptions":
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
    elif a.cmd == "evolve":
        from . import evolution

        with db.db() as c:
            if a.action != "status":
                evolution.control(c, a.action)
            print(json.dumps(evolution.state(c)))
    elif a.cmd == "policy":
        db.set_policy(json.loads(a.file.read_text()))
    elif a.cmd == "queue":
        print(
            "queued"
            if db.queue(json.loads(a.file.read_text()), a.due)
            else "already known"
        )
    elif a.cmd == "status":
        print(json.dumps(db.snapshot(), indent=2, ensure_ascii=False))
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
        while True:
            try:
                if a.cmd == "pulse":
                    pulse(db, int(time.time()), 3600)
                elif a.cmd == "watch" and a.pulse_hours:
                    pulse(db, int(time.time()), a.pulse_hours * 3600)
                result = step(db)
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
            time.sleep(10)


if __name__ == "__main__":
    main()
