import time
from .models import SEATS, Subscription, verify
from .council import deliberate


def step(store, brain=None, clock=lambda: int(time.time())):
    job = store.claim(clock())
    if job is None:
        return None
    try:
        p = job["policy"]
        if brain is None:
            if p["arm"] == "solo":
                verify(SEATS[job["lead"]])
            else:
                for s in SEATS:
                    verify(s)
            brain = Subscription()

        def charge(seat):
            store.charge(job, seat, clock())

        record = deliberate(
            job["event"], brain, p["arm"], job["memory"], job["lead"], charge, p["goal"]
        )
        record["calls"] = getattr(brain, "calls", [])
        store.finish(job, record, clock())
        return record
    except Exception as exc:
        store.fail(job, type(exc).__name__)
        raise
