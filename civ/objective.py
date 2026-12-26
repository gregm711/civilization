"""A durable clock and handoff for one continuing objective."""

import json
import sqlite3
import time
from pathlib import Path

from .engine import _json


class Objective:
    """One private database per goal. No worker starts until run or watch is called."""

    def __init__(
        self,
        path,
        goal,
        *,
        interval=21600,
        minimum=60,
        maximum=2592000,
        clock=time.time,
    ):
        if (
            not isinstance(goal, str)
            or not goal.strip()
            or str(path) in ("", ":memory:")
        ):
            raise ValueError("provide a persistent path and a goal")
        if (
            not all(type(n) is int for n in (interval, minimum, maximum))
            or not 0 < minimum <= interval <= maximum
        ):
            raise ValueError("expected 0 < minimum <= interval <= maximum in seconds")
        self.path = Path(path)
        self.goal = goal
        self.clock = clock
        self.interval, self.minimum, self.maximum = interval, minimum, maximum
        db = sqlite3.connect(self.path)
        try:
            with db:
                db.execute("""CREATE TABLE IF NOT EXISTS objective(
                    id INTEGER PRIMARY KEY CHECK(id=1), goal TEXT NOT NULL,
                    cycle INTEGER, due INTEGER, memory TEXT)""")
                row = db.execute("SELECT goal FROM objective").fetchone()
                if not row:
                    db.execute(
                        "INSERT OR IGNORE INTO objective VALUES(1,?,0,0,'{}')", (goal,)
                    )
                self._read(db)
        finally:
            db.close()

    def _read(self, db):
        goal, cycle, due, memory = db.execute(
            "SELECT goal,cycle,due,memory FROM objective"
        ).fetchone()
        if goal != self.goal:
            raise ValueError("different objective already stored at this path")
        return dict(goal=goal, cycle=cycle, due=due, previous=json.loads(memory))

    def state(self):
        db = sqlite3.connect(self.path)
        try:
            return self._read(db)
        finally:
            db.close()

    def run(self, step, *, force=False):
        """Call step(turn) once if due. Return its trace or None if busy or early."""
        db = sqlite3.connect(self.path, timeout=0.1)
        try:
            # A separate objective database keeps the application's ledger writable.
            # SQLite releases the claim on process exit. Never expire a live worker.
            try:
                db.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if "locked" in str(exc):
                    return None
                raise
            state = self._read(db)
            now = int(self.clock())
            if not force and now < state["due"]:
                return None
            cycle = state["cycle"] + 1
            turn = dict(
                goal=self.goal,
                cycle=cycle,
                now=now,
                previous=state["previous"],
                minimum=self.minimum,
                maximum=self.maximum,
                interval=self.interval,
            )
            trace = step(json.loads(_json(turn)))
            if trace.get("goal") != self.goal:
                raise ValueError("run belongs to another goal")
            status = trace["status"]
            previous = state["previous"]
            delay = self.interval
            if status in ("accepted", "waiting"):
                if status == "accepted":
                    previous = dict(result=trace["result"])
                else:
                    previous["wait"] = trace["reason"]
                previous["at"] = now
                requested = trace.get("revisit_in")
                if type(requested) is int and requested > 0:
                    delay = max(self.minimum, min(requested, self.maximum))
            due = int(self.clock()) + delay
            db.execute(
                "UPDATE objective SET cycle=?, due=?, memory=? WHERE id=1",
                (cycle, due, _json(previous)),
            )
            db.commit()
            return trace
        finally:
            db.close()

    def watch(self, step, *, paused=lambda: False, sleep=time.sleep):
        """Run in the foreground. Check the host pause and clock between cycles."""
        while True:
            if not paused():
                self.run(step)
            remaining = self.state()["due"] - int(self.clock())
            sleep(min(60, remaining) if remaining > 0 else 5)
