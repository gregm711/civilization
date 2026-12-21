import time
from . import fleet
from .models import SEATS, Subscription, verify
from .council import deliberate


def step(store, brain=None, clock=lambda: int(time.time())):
    if brain is None:
        fleet.prepare(store, clock())
    job = store.claim(clock())
    if job is None:
        return None
    try:
        p = job["policy"]
        selected = {}
        if brain is None:
            if job["routes"]:
                selected = fleet.selected(store, job["routes"])
            elif p["arm"] == "solo":
                verify(SEATS[job["lead"]])
            else:
                for s in SEATS:
                    verify(s)
            brain = Subscription(profiles=selected)

        def charge(seat, slot=None):
            if selected:
                fleet.verify_identity(store, selected[seat])
            store.charge(job, seat, clock(), slot)

        def invoke(seat, slot, prompt):
            try:
                charge(seat, slot)
            except (TypeError, AttributeError, ValueError) as e:
                raise RuntimeError("allocation check failed") from e
            started = time.monotonic()
            try:
                return brain(seat, prompt)
            finally:
                job.setdefault("seconds", {})[str(slot)] = round(
                    time.monotonic() - started, 3
                )

        if "lab" in job["event"]:
            from . import lab

            record = lab.execute(job, invoke)
        elif "exchange" in job["event"]:
            from . import commons, market

            def lookup(query):
                with store.db() as c:
                    return commons.research(c, query, 2)

            record = market.trade(job, invoke, lookup)
        else:
            record = deliberate(
                job["event"],
                brain,
                p["arm"],
                job["memory"],
                job["lead"],
                charge,
                p["goal"],
            )
        record["calls"] = getattr(brain, "calls", [])
        store.finish(job, record, clock())
        return record
    except Exception as exc:
        store.fail(job, type(exc).__name__)
        raise
