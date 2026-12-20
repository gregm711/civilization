"""A versioned operating method can change itself within an owner's experiment boundary."""

METHODS = {
    "baseline": "Choose your approach independently.",
    "challenge": "Name one way the apparent best opportunity can lose money. Offer a cheaper falsification test.",
    "reuse": "Start from an unresolved need or failed idea in history. Show how a different venture can reuse it.",
    "bottleneck": "Identify the binding resource. Compare two reallocations and specify a measurable stop condition.",
    "customer": "Work backward from a paying customer and a verifiable receipt. State what evidence is missing.",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS revisions(version INTEGER PRIMARY KEY,parent INTEGER,method TEXT,reason TEXT,source TEXT,stamp INTEGER);
"""


def state(c):
    params = dict(c.execute("SELECT name,value FROM controls"))
    v = params.get("method", 0)
    method = (
        c.execute(
            "SELECT method,reason FROM revisions WHERE version=?", (v,)
        ).fetchone()
        if v
        else None
    )
    return dict(
        enabled=bool(params.get("evolve")),
        version=v,
        method=method[0] if method else "baseline",
        generation=params.get("generation", 0),
        hypothesis=method[1][:600] if method else None,
    )


def control(c, action):
    old = state(c)
    if action in ("on", "off"):
        c.execute(
            "INSERT OR REPLACE INTO controls VALUES('evolve',?)", (int(action == "on"),)
        )
    elif action == "rollback":
        if not old["version"]:
            raise ValueError("already at baseline")
        parent = c.execute(
            "SELECT parent FROM revisions WHERE version=?", (old["version"],)
        ).fetchone()[0]
        c.execute("INSERT OR REPLACE INTO controls VALUES('method',?)", (parent,))
        c.execute("INSERT OR REPLACE INTO controls VALUES('evolve',0)")
    else:
        raise ValueError("unknown action")
    c.execute(
        "INSERT OR REPLACE INTO controls VALUES('generation',?)",
        (old["generation"] + 1,),
    )


def advance(c, event, decision, now):
    old = state(c)
    new = decision.get("next_method")
    if (
        old["enabled"]
        and isinstance(new, str)
        and new in METHODS
        and new != old["method"]
    ):
        v = c.execute(
            "INSERT INTO revisions(parent,method,reason,source,stamp) VALUES(?,?,?,?,?)",
            (old["version"], new, decision["amendment"], event, now),
        ).lastrowid
        c.execute("INSERT OR REPLACE INTO controls VALUES('method',?)", (v,))
        return v
