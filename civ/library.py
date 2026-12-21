"""Owner-supplied archives and explicitly registered public documents."""

import re
import subprocess
from urllib.parse import urlsplit
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS library(name TEXT PRIMARY KEY,url TEXT,attempt INTEGER,issue TEXT);
CREATE TABLE IF NOT EXISTS documents(id INTEGER PRIMARY KEY,name TEXT,stamp INTEGER,body TEXT);
"""


def clean(text):
    from .commons import SECRET

    if (
        not isinstance(text, str)
        or not text.strip()
        or len(text) > 300000
        or "\x00" in text
        or SECRET.search(text)
    ):
        raise ValueError("provide a short, redacted text document")
    return text


def register(db, name, source=None, *, url=None):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{1,31}", name) or (
        source is not None and url is not None
    ):
        raise ValueError("choose one source with a short identifier")
    if url is not None:
        parts = urlsplit(clean(url))
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.hostname != parts.netloc
            or not re.fullmatch(r"[a-z0-9.-]+[.][a-z]{2,}", parts.hostname)
            or parts.query
            or parts.fragment
            or len(url) > 500
            or any(c in url for c in "{}[] ")
        ):
            raise ValueError("expected one fixed public HTTPS document")
    with db.db() as c:
        if c.execute("SELECT 1 FROM events WHERE status='working'").fetchone():
            raise ValueError("wait for current work or pause first")
        if source is None and url is None:
            c.execute("DELETE FROM library WHERE name=?", (name,))
            c.execute("DELETE FROM documents WHERE name=?", (name,))
            return
        c.execute(
            "INSERT INTO library(name,url) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET url=excluded.url,issue=NULL,attempt=NULL",
            (name, url),
        )
        if source is not None:
            c.execute(
                "INSERT INTO documents(name,stamp,body) VALUES(?,?,?)",
                (name, int(time.time()), clean(source)),
            )


def catalog(c):
    return [
        dict(r)
        for r in c.execute("""SELECT l.name,l.url IS NOT NULL AS refreshable,l.issue,max(d.stamp) AS observed
        FROM library l LEFT JOIN documents d USING(name) GROUP BY l.name ORDER BY l.name""")
    ]


def read(url):
    # The URL is an exact operator input. No question, cookie, substitution or redirect.
    out = subprocess.run(
        [
            "/usr/bin/curl",
            "-q",
            "-g",
            "-fsS",
            "--proto",
            "=https",
            "--max-time",
            "10",
            "--max-filesize",
            "300000",
            "--max-redirs",
            "0",
            "--location",
            "--",
            url,
        ],
        capture_output=True,
        timeout=12,
        check=True,
    )
    return out.stdout.decode("utf-8")


def poll(db, now, fetch=read):
    from .market import enabled

    with db.db() as c:
        if db.paused(c) or not enabled(c):
            return
        # A question can trigger a bounded refresh of a named document once per day.
        row = c.execute(
            """SELECT l.name,l.url FROM library l JOIN commons q
            ON instr(lower(q.body)||' ','read/'||l.name||' ')>0
            WHERE l.url IS NOT NULL AND q.kind='ask' AND q.owner=0
            AND (l.attempt IS NULL OR (l.attempt<q.stamp AND l.attempt<=?))
            AND NOT EXISTS(SELECT 1 FROM commons n WHERE n.kind='note' AND n.parent=q.id)
            ORDER BY q.id LIMIT 1""",
            (now - 86400,),
        ).fetchone()
        if not row:
            return
        name, url = row
        c.execute("UPDATE library SET attempt=? WHERE name=?", (now, name))
    try:
        text = clean(fetch(url))
    except (ValueError, OSError, subprocess.SubprocessError):
        text = None
    with db.db() as c:
        if (
            db.paused(c)
            or not enabled(c)
            or not c.execute(
                "SELECT 1 FROM library WHERE name=? AND url=? AND attempt=?",
                (name, url, now),
            ).fetchone()
        ):
            return
        c.execute(
            "UPDATE library SET issue=? WHERE name=?",
            (None if text else "Unavailable or sensitive", name),
        )
        if text:
            c.execute(
                "INSERT INTO documents(name,stamp,body) VALUES(?,?,?)",
                (name, now, text),
            )
            c.execute(
                "INSERT INTO market_news VALUES(NULL,?,'all',?)",
                (now, "New evidence in " + name),
            )


def search(c, consider):
    for r in c.execute("SELECT * FROM documents ORDER BY id DESC"):
        name = "document/" + r["name"] + "/" + str(r["id"])
        for i in range(0, len(r["body"]), 700):
            consider(name, r["stamp"], r["name"] + " " + r["body"][i : i + 800])
