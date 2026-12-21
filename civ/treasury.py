"""Paper liquidity. Only the operator can supply capital or record a receipt."""


def validate(policy):
    if "funding" not in policy:
        return
    f = policy["funding"]
    if (
        not isinstance(f, dict)
        or set(f) != {"capital", "reserve", "reinvest"}
        or any(type(n) is not int or not 0 <= n <= 10**10 for n in f.values())
        or f["reinvest"] > 100
    ):
        raise ValueError(
            "expected cumulative capital, reserve and reinvestment percent"
        )


def position(c, policy, held):
    net = c.execute("SELECT coalesce(sum(gross-cost),0) FROM receipts").fetchone()[0]
    f = policy.get("funding")
    # An unfunded ledger is a reservation sandbox. It never gains spending authority.
    if f is None:
        limit = policy["cash"]
        balance = None
    else:
        balance = f["capital"] + net
        locked = max(0, net) * (100 - f["reinvest"])
        limit = min(
            policy["cash"], max(0, balance - f["reserve"] - (locked + 99) // 100)
        )
    return dict(
        funding=f,
        net=net,
        balance=balance,
        ceiling=policy["cash"],
        limit=limit,
        held=held,
        free=max(0, limit - held),
    )
