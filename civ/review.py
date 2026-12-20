"""Interactive, local evidence entry. No purchase or permission controls."""

import json
from . import allocation, market


def menu(db):
    data = db.snapshot()
    proposals = (data.get("exchange") or {}).get("requests", [])
    active = [r for r in proposals if r["state"] in ("pending", "investigate")]
    tasks = [
        r
        for r in data["allocation"]["recent"]
        if r["state"] in ("paper", "complete") and r["quality"] is None
    ]
    print("RESOURCE REVIEW\n")
    print(
        "Investigate records interest only. No option authorizes spending or external action."
    )
    print(
        "Use short evidence without identifying details. It can appear in later model prompts."
    )
    for i, r in enumerate(active, 1):
        print(i, r["state"], r["event"], json.dumps(r["terms"], sort_keys=True))
    if not active:
        print("No outstanding resource requests.")
    choice = input(
        "Request number, R to rate completed work, or Return to exit > "
    ).strip()
    if not choice:
        return
    if choice.lower() == "r":
        for x in tasks:
            print(x["id"], x["event"], x["resource"], x["task"])
        if not tasks:
            print("No recent assignments awaiting feedback.")
            return
        k = int(input("Assignment ID > "))
        if k not in [x["id"] for x in tasks]:
            raise ValueError("unknown allocation")
        score = int(input("Quality score 0 to 100 > "))
        allocation.review(db, k, score, input("Supporting evidence > "))
    else:
        k = int(choice)
        if not 1 <= k <= len(active):
            raise ValueError("unknown request")
        row = active[k - 1]
        if row["state"] == "pending":
            value = (
                input("I to investigate, D to decline, Return to exit > ")
                .lower()
                .strip()
            )
            if value not in ("i", "d"):
                return
            market.review(
                db,
                row["event"],
                "investigate" if value == "i" else "declined",
                input("Reason > "),
            )
        else:
            print(
                "Only record a completed trial. Use the proposal's time horizon and whole USD."
            )
            benefit = int(
                input("Incremental benefit over best alternative before trial cost > ")
            )
            cost = int(input("Actual total additional cost > "))
            print(
                f"Incremental net USD {benefit - cost}. This is separate from receipts."
            )
            allocation.evaluate(
                db,
                row["event"],
                benefit,
                cost,
                input("Evidence including the comparison > "),
            )
    print("Feedback recorded.")
