import time
from . import desk, fleet, portfolio
from .models import SEATS, Subscription, verify
from .council import deliberate


def step(store, brain=None, clock=lambda: int(time.time())):
    if brain is None:
        fleet.prepare(store, clock())
    job = store.claim(clock())
    if job is None:
        return None
    if job.get("batch"):
        return portfolio.run(store, job, brain, clock, perform)
    return perform(store, job, brain, clock)


def perform(store, job, brain, clock):
    try:
        p = job["policy"]
        research = None
        selected = {}
        clients = {}
        if brain is None:
            if "exchange" in job["event"] and "lab" not in job["event"]:
                research = desk.config(store, p)
            if job["routes"]:
                selected = fleet.selected(store, job["routes"])
            elif job.get("batch"):
                verify(job["plan"]["seats"][0])
            elif p["arm"] == "solo":
                verify(SEATS[job["lead"]])
            else:
                for s in SEATS:
                    verify(s)
            brain = Subscription(
                profiles={k: v for k, v in selected.items() if not k.isdigit()}
            )
            clients = {
                k: Subscription(profiles={p["provider"]: p})
                for k, p in selected.items()
                if k.isdigit()
            }

        def charge(seat, slot=None):
            if selected:
                fleet.verify_identity(store, selected[fleet.route_key(job, seat, slot)])
            store.charge(job, seat, clock(), slot)

        def invoke(seat, slot, prompt):
            try:
                charge(seat, slot)
            except (TypeError, AttributeError, ValueError) as e:
                raise RuntimeError("allocation check failed") from e
            started = time.monotonic()
            try:
                client = clients.get(str(slot), brain)
                # Preserve the independent entrant's blind control.
                if (
                    research
                    and seat == "codex"
                    and (job.get("batch") or slot != 0 or "workflow" in job["event"])
                ):
                    return client(seat, prompt, research=research)
                return client(seat, prompt)
            finally:
                job.setdefault("seconds", {})[str(slot)] = round(
                    time.monotonic() - started, 3
                )

        if job.get("batch"):
            record = portfolio.execute(job, invoke)
        elif "lab" in job["event"]:
            from . import lab

            record = lab.execute(job, invoke)
        elif "exchange" in job["event"]:
            from . import commons, market

            def lookup(query):
                with store.db() as c:
                    return commons.research(c, query, 2)

            if "workflow" in job["event"]:
                from . import workflow

                record = workflow.execute(job, invoke, lookup)
            else:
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
                panel=job["panel"],
            )
        record["calls"] = list(getattr(brain, "calls", [])) + [
            x for client in clients.values() for x in getattr(client, "calls", [])
        ]
        store.finish(job, record, clock())
        return record
    except Exception as exc:
        store.fail(job, type(exc).__name__)
        raise
