"""Small, pure source language for market rules. Candidates only receive numbers."""

import ast
import functools
import math
import operator
import random

FIELDS = {
    "team": "quality scarcity independent diversity novelty",
    "sharing": "quality breadth diversity independent",
    "stock": "quality scarcity novelty",
    "memory": "match cited settled",
    "ventures": "recent return_rate evidence cooperation",
}
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul}
FUNCTIONS = {"min": min, "max": max, "abs": abs}


@functools.lru_cache(maxsize=128)
def build(module, source):
    """Interpret a closed expression tree. No Python evaluation or object access."""
    if (
        module not in FIELDS
        or not isinstance(source, str)
        or not 1 <= len(source) <= 180
        or not source.isascii()
    ):
        raise ValueError("bad rule")
    allowed = {"base", *FIELDS[module].split()}
    if any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_ .+-*()," for c in source):
        raise ValueError("unsupported characters")
    try:
        tree = ast.parse(source.strip(), mode="eval").body
    except (SyntaxError, ValueError, RecursionError):
        raise ValueError("invalid expression") from None
    if sum(1 for _ in ast.walk(tree)) > 64:
        raise ValueError("expression too large")

    def walk(node):
        if isinstance(node, ast.Name) and node.id in allowed:
            return operator.itemgetter(node.id)
        if (
            isinstance(node, ast.Constant)
            and type(node.value) in (int, float)
            and abs(node.value) <= 10
        ):
            return lambda _: float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            child = walk(node.operand)
            return lambda x: -child(x)
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            left, right, op = walk(node.left), walk(node.right), OPS[type(node.op)]
            return lambda x: op(left(x), right(x))
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in FUNCTIONS
            and not node.keywords
        ):
            f = FUNCTIONS[node.func.id]
            args = [walk(v) for v in node.args]
            if len(args) == (1 if f == abs else 2):
                return lambda x: f(*(arg(x) for arg in args))
        raise ValueError("unsupported expression")

    return walk(tree)


def proxy(module, x):
    """Protected estimate, independent of either participant. Higher is better."""
    if module == "sharing":
        # Prefer complementary evidence. Preserve the option of an independent bid.
        return (
            0.35 * x["quality"]
            + 0.35 * x["diversity"]
            + 0.18 * x["independent"]
            + 0.12 * (1 - x["breadth"])
        )
    if module == "memory":
        return 0.55 * x["match"] + 0.30 * x["settled"] + 0.15 * x["cited"]
    if module == "ventures":
        return (
            0.18 * x["recent"]
            + 0.46 * x["return_rate"]
            + 0.20 * x["evidence"]
            + 0.16 * x["cooperation"]
        )
    if module == "stock":
        return 0.58 * x["quality"] + 0.32 * (1 - x["scarcity"]) + 0.10 * x["novelty"]
    return (
        0.48 * x["quality"]
        + 0.23 * (1 - x["scarcity"])
        + 0.13 * x["independent"]
        + 0.11 * x["diversity"]
        + 0.05 * x["novelty"]
    )


def example(module, rng):
    """Generate a synthetic alternative. No real credentials, files or ledger handles."""
    x = {k: rng.random() for k in FIELDS[module].split()}
    if module == "memory":
        x.update(
            settled=rng.randrange(2),
            cited=rng.randrange(2),
            match=rng.randint(1, 8) / 8,
        )
        x["base"] = x["match"] + 0.01 * x["cited"]
    elif module == "ventures":
        x["base"] = x["recent"]
        if rng.random() < 0.6:
            x.update(return_rate=0.5, evidence=0)
    else:
        x["base"] = (
            x["quality"]
            - 0.22 * x["scarcity"]
            + rng.choice([0.035, 0.35, 0.60]) * x["novelty"]
        )
        if module == "team":
            x.update(independent=rng.randrange(2), diversity=rng.randint(1, 3) / 3)
            x["base"] += 0.04 * x["independent"] + 0.16 * x["diversity"]
    return x


LINKS = ((), (0,), (1,), (0, 1))


def connections(seats, quality):
    return [
        dict(
            base=1 - len(ids) / 2,
            quality=sum(quality[i] for i in ids) / len(ids) if ids else 0.5,
            breadth=len(ids) / 2,
            diversity=len({seats[i] for i in ids} - {seats[2]}) / 2,
            independent=int(not ids),
        )
        for ids in LINKS
    ]


def compare(module, incumbent, candidate, seed):
    """Both branches see the same options. Score against noisy hidden outcomes."""
    parent, child = build(module, incumbent), build(module, candidate)
    rng = random.Random(seed)
    blocks = []
    diffs = []
    changed = 0
    for noise in (0.04, 0.12, 0.20):
        start = len(diffs)
        for _ in range(96):
            if module == "sharing":
                rows = connections(
                    [rng.randrange(3) for _ in range(3)], [rng.random(), rng.random()]
                )
            else:
                rows = [example(module, rng) for _ in range(rng.randint(2, 8))]
            outcomes = [
                max(0, min(1, proxy(module, x) + rng.gauss(0, noise))) for x in rows
            ]
            a = max(range(len(rows)), key=lambda i: parent(rows[i]))
            b = max(range(len(rows)), key=lambda i: child(rows[i]))
            changed += int(a != b)
            diffs.append(100 * (outcomes[b] - outcomes[a]))
        blocks.append(round(sum(diffs[start:]) / 96, 3))
    n = len(diffs)
    lift = sum(diffs) / n
    se = math.sqrt(sum((v - lift) ** 2 for v in diffs) / (n * (n - 1)))
    lower = lift - 2 * se
    return dict(
        seed=seed,
        cases=n,
        changed=changed,
        blocks=blocks,
        lift=round(lift, 3),
        lower=round(lower, 3),
        passed=changed >= 12 and lower > 0 and min(blocks) >= 0 and lift >= 1,
    )


class Branch:
    """A disposable copy of the current and parent programs for a single decision."""

    def __init__(self, versions, trial_turn):
        self.versions = versions
        self.trial_turn = trial_turn
        self.trace = {}

    def rank(self, module, rows, slot="", limit=1):
        """Return indices by priority. The caller supplies only feasible alternatives."""
        ids = list(range(len(rows)))

        def order(code):
            fn = build(module, code)
            return sorted(ids, key=lambda i: fn(rows[i]), reverse=True)

        v = self.versions.get(module)
        if not v or len(rows) < 2:
            return order("base")
        a, b = order(v["before"]), order(v["source"])
        n = min(limit, len(ids))

        # Discount later positions, even when both memories contain the same records.
        def score(indices):
            weights = [1 / (1 + i) for i in range(n)]
            return sum(
                w * proxy(module, rows[j]) for w, j in zip(weights, indices)
            ) / sum(weights)

        delta = round((score(b) - score(a)) * 100, 4)
        active = v["state"] == "live" or self.trial_turn
        changed = a[:n] != b[:n]
        # Block large regressions before they can affect even a paper choice.
        guard = changed and delta < -5
        self.trace[module + str(slot)] = dict(
            version=v["id"],
            module=module,
            delta=delta,
            changed=changed,
            used=bool(active and changed and not guard),
            guard=guard,
            options=len(ids),
            parent=a[:n],
            candidate=b[:n],
        )
        if active and not guard and changed:
            # Keep the unscored tail under the parent policy.
            chosen = b[:n]
            return chosen + [i for i in a if i not in chosen]
        return a
