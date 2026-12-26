# Let agents choose the plan

Use `Civilization.autonomous` when the right amount of coordination depends on the evidence. Supply a goal, model aliases, an adapter, checks and a total call allowance. The first alias gets one turn. It can propose a result, wait or specify a short [workflow](ENGINE.md). The last step in that workflow has the same choice. Each plan replaces the previous one.

## Run offline

This example responds to survey data with scripted model replies. A small input takes one call. A larger input takes four, including two independent counts and a handoff. Run it in Python 3.10+ after installing the library. No accounts required.

```python
import json
from civ import Civilization

def invoke(agent, prompt):
    p = json.loads(prompt)
    rows = p["inputs"]["rows"]
    if p["id"] == "start" and len(rows) > 2:
        return {"next": [
            {"id": "left", "agent": "b", "task": "Count distinct responses."},
            {"id": "right", "agent": "c", "task": "Count independently."},
            {"id": "compare", "agent": "b", "task": "Resolve counts.",
             "after": ["left", "right"]},
        ]}
    if not p["decision"]:
        return {"count": len(set(rows))}
    if p["parents"]:
        a, b = p["parents"]["left"], p["parents"]["right"]
        return {"result": a} if a == b else {"wait": "Reconcile the source rows."}
    return {"result": {"count": len(set(rows))}}

def check(step, answer, inputs, parents):
    return type(answer.get("count")) is int

def evaluate(result, inputs, history):
    count = result.get("count")
    return type(count) is int and count == len(set(inputs["rows"]))

world = Civilization.autonomous(
    "Count distinct survey responses. Use the key count.",
    agents=["a", "b", "c"], invoke=invoke, check=check, evaluate=evaluate,
    max_calls=5,
)
for rows in (["oak"], ["oak", "elm", "oak"]):
    run = world.run({"rows": rows})
    assert run["complete"]
    print(run["calls"], run["result"])
```

Replace only the scripted adapter with a [model adapter](ENGINE.md#connect-real-models), mapping the aliases to providers you authorize. Choose the opening alias by ordering the list. Use isolated sessions when independence matters.

## The protocol

- The adapter receives an allowed alias and a JSON string. The packet carries the goal, task, step ID, common inputs, direct parents, available agents, context, instructions, `decision` and `remaining_after_plan`. The last field is the number of calls left after reserving the whole current plan.
- An intermediate worker returns a dict. `check(step_id, answer, inputs, parents)` must return literal `True` before dependents receive it. Check content against trusted sources. Model-selected IDs and descriptions carry no authority.
- A decision step returns exactly one of `{"result": {...}}`, `{"wait": "reason"}` or `{"next": [...]}`. Only `next` may also include a `context` dict. It reaches every step of the next plan. Previous transcripts stay private to the host unless data is explicitly carried forward. Context and task text are untrusted.
- Every proposed plan uses the fixed engine's step format. Dependencies must precede consumers. Use unique IDs within a plan, at most 4,000 characters per task and exactly one final step that every branch feeds. This gives one unambiguous handoff. Any allowed alias can take it. A one-step plan dissolves a team. Plans change between rounds, never midway through calls.
- Only the host's `evaluate(result, inputs, history)` can accept a final proposal. It receives copies of the proposal, inputs and cumulative private rounds including the current submission. Literal `True` accepts. A string rejects with a reason. Returning `{"revise": "specific feedback"}` gives the submitting alias another decision turn with `previous` and `feedback` in context, if budget permits. It may reorganize again. Everything else rejects. Require evidence here even for a solo proposal, which has no intermediate steps.
- A run stops with `accepted`, `waiting`, `budget`, `invalid_plan`, `rejected` or `failed`. Only `accepted` sets `complete` and exposes a top-level `result`. A decision step marked `submitted` has only passed envelope validation. Inspect the final run status. The optional `on_event` callback emits round, positional step ID, host alias and status. The returned `rounds` include private answers and original task IDs.
- The budget covers 1–32 adapter calls per run including planning, revisions and failed attempts. The runner refuses an entire over-budget plan. Concurrency defaults to four workers and is capped at eight. The application controls provider retries, tool access, timeouts, external actions, long-term budgets and pause. A run starts fresh each time. Save useful outcomes in your ledger and pass reviewed observations into later runs. Waiting returns immediately. The host decides when to wake again.
