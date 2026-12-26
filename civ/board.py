"""One trusted host, many contributors. A board holds work for one objective."""

from contextlib import contextmanager
import json
import secrets
import sqlite3
import time

from .engine import _json, _label


_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks(
 id TEXT PRIMARY KEY, question TEXT, rubric TEXT, parents TEXT, points INTEGER,
 worker TEXT, lease TEXT, expires INTEGER);
CREATE TABLE IF NOT EXISTS submissions(
 id INTEGER PRIMARY KEY, task TEXT, author TEXT, kind TEXT, answer TEXT,
 evidence TEXT, submitted INTEGER, reviewer TEXT, accepted INTEGER, reason TEXT,
 reviewed INTEGER, outcome TEXT, observed INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS unresolved_or_accepted
 ON submissions(task) WHERE accepted IS NULL OR accepted=1;
"""


def _text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 8000:
        raise ValueError("expected nonempty text of at most 8000 characters")
    return value


class Board:
    """Local SQLite board. Only the host may bind identities or issue verdicts."""

    def __init__(self, path, *, clock=time.time):
        self.path, self.clock = path, clock
        if str(path) in ("", ":memory:"):
            raise ValueError("provide a persistent SQLite path")
        with self._db() as c:
            c.executescript(_SCHEMA)

    @contextmanager
    def _db(self, *, write=False):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        try:
            with c:
                c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield c
        finally:
            c.close()

    def post(self, task, question, rubric, *, after=(), points=1):
        """The question, dependencies, acceptance test and credit are fixed up front."""
        if (
            not _label(task)
            or type(points) is not int
            or not 0 <= points <= 10000
            or not isinstance(after, (list, tuple))
            or not all(map(_label, after))
            or len(set(after)) != len(after)
        ):
            raise ValueError("invalid task")
        with self._db(write=True) as c:
            if any(
                not c.execute("SELECT 1 FROM tasks WHERE id=?", (k,)).fetchone()
                for k in after
            ):
                raise ValueError("post dependencies first")
            c.execute(
                "INSERT INTO tasks(id,question,rubric,parents,points) VALUES(?,?,?,?,?)",
                (task, _text(question), _text(rubric), _json(after), points),
            )

    def claim(self, task, worker, *, seconds=1800):
        """Return a private work packet and lease. A lost lease expires automatically."""
        if not _label(worker) or type(seconds) is not int or not 1 <= seconds <= 86400:
            raise ValueError("invalid worker or duration")
        with self._db(write=True) as c:
            now = int(self.clock())
            row = c.execute(
                """SELECT * FROM tasks WHERE id=? AND (expires IS NULL OR expires<=?)
                AND NOT EXISTS (SELECT 1 FROM submissions WHERE task=tasks.id
                AND (accepted IS NULL OR accepted=1))""",
                (task, now),
            ).fetchone()
            if not row:
                raise ValueError("task unavailable")
            parents = {}
            for key in json.loads(row["parents"]):
                parent = c.execute(
                    "SELECT id,author,kind,answer,evidence FROM submissions WHERE task=? AND accepted=1",
                    (key,),
                ).fetchone()
                if not parent:
                    raise ValueError("dependency unresolved")
                parents[key] = dict(parent) | {"answer": json.loads(parent["answer"])}
            lease = secrets.token_urlsafe()
            c.execute(
                "UPDATE tasks SET worker=?,lease=?,expires=? WHERE id=?",
                (worker, lease, now + seconds, task),
            )
            return dict(
                lease=lease,
                expires=now + seconds,
                work=dict(
                    task=task,
                    question=row["question"],
                    rubric=row["rubric"],
                    parents=parents,
                ),
            )

    def submit(self, lease, answer, evidence, *, kind="finding"):
        """Contributor identity comes from the lease. A submission never grants credit."""
        if not _label(kind) or not isinstance(answer, dict) or not answer:
            raise ValueError("expected a kind and a nonempty answer object")
        payload = _json(answer)
        if len(payload) > 64000:
            raise ValueError("answer too large")
        with self._db(write=True) as c:
            now = int(self.clock())
            row = c.execute(
                "SELECT * FROM tasks WHERE lease=? AND expires>?", (lease, now)
            ).fetchone()
            if not row:
                raise ValueError("invalid or expired lease")
            c.execute(
                "UPDATE tasks SET worker=NULL,lease=NULL,expires=NULL WHERE id=?",
                (row["id"],),
            )
            return c.execute(
                """INSERT INTO submissions(task,author,kind,answer,evidence,submitted)
                VALUES(?,?,?,?,?,?)""",
                (row["id"], row["worker"], kind, payload, _text(evidence), now),
            ).lastrowid

    def read(self, submission):
        """Private evidence for the host or a reviewer it authorizes."""
        with self._db() as c:
            row = c.execute(
                """SELECT s.*, t.question,t.rubric,t.parents FROM submissions s
                    JOIN tasks t ON s.task=t.id WHERE s.id=?""",
                (submission,),
            ).fetchone()
            if not row:
                raise ValueError("unknown submission")
            return dict(row) | dict(
                answer=json.loads(row["answer"]), parents=json.loads(row["parents"])
            )

    def review(self, submission, reviewer, accepted, reason):
        """One independent decision per submission. Rejection reopens the task."""
        if not _label(reviewer) or type(accepted) is not bool:
            raise ValueError("invalid review")
        with self._db(write=True) as c:
            changed = c.execute(
                """UPDATE submissions SET reviewer=?,accepted=?,reason=?,reviewed=?
                WHERE id=? AND author!=? AND accepted IS NULL""",
                (
                    reviewer,
                    accepted,
                    _text(reason),
                    int(self.clock()),
                    submission,
                    reviewer,
                ),
            )
            if changed.rowcount != 1:
                raise ValueError("expected pending work by another contributor")

    def observe(self, submission, outcome):
        """Record a later observation without changing the verdict or points."""
        with self._db(write=True) as c:
            changed = c.execute(
                """UPDATE submissions SET outcome=?,observed=?
                WHERE id=? AND accepted=1 AND outcome IS NULL""",
                (_text(outcome), int(self.clock()), submission),
            )
            if changed.rowcount != 1:
                raise ValueError("expected accepted work without an observation")

    def snapshot(self):
        """Public metadata only. Choose publishable task IDs and aliases."""
        with self._db() as c:
            now = self.clock()
            tasks = [
                dict(
                    id=r["id"],
                    after=json.loads(r["parents"]),
                    points=r["points"],
                    status="leased" if (r["expires"] or 0) > now else "open",
                )
                for r in c.execute(
                    "SELECT id,parents,points,expires FROM tasks ORDER BY rowid"
                )
            ]
            history = [
                dict(r)
                for r in c.execute(
                    """SELECT id,task,author,kind,submitted,reviewer,accepted,reviewed,observed
                FROM submissions ORDER BY id"""
                )
            ]
        state = {t["id"]: t for t in tasks}
        credits = {}
        for record in history:
            task = state[record["task"]]
            verdict = record.pop("accepted")
            record["status"] = (
                "pending"
                if verdict is None
                else ("accepted" if verdict else "rejected")
            )
            if verdict is None or verdict:
                task["status"] = record["status"]
            if verdict:
                author = record["author"]
                credits[author] = credits.get(author, 0) + task["points"]
        for task in tasks:
            if any(state[p]["status"] != "accepted" for p in task["after"]):
                task["status"] = "blocked"
        return dict(tasks=tasks, submissions=history, credits=credits)
