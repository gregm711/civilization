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
- The budget covers 1–32 adapter calls per run including planning, revisions and failed attempts. The runner refuses an entire over-budget plan. Concurrency defaults to four workers and is capped at eight. The application controls provider retries, tool access, timeouts, external actions, long-term budgets and pause. A run starts fresh each time. Save useful outcomes in your ledger and pass reviewed observations into later runs. Waiting returns immediately. Use the optional Objective below to schedule another cycle.

## Continuing objectives

Use an `Objective` for work that should resume without a new brief. It keeps one durable goal, the last accepted result, any outstanding wait reason, a cycle number and a due time. The application supplies fresh inputs, tools and checks. No process starts on import.

This example works offline. Run it twice within a minute. The first run waits for a measurement. The second invocation skips the model until the requested time arrives. Run it again after a minute to see the handoff.

```python
import json
from civ import Civilization, Objective

mission = Objective("survey.sqlite", "Identify outstanding map corrections")

def reply(agent, prompt):
    p = json.loads(prompt)
    if not p["continuation"]["previous"]:
        return {"wait": "Need the latest field survey", "revisit_in": 60}
    return {"result": {"count": len(p["inputs"])}}

world = Civilization.autonomous(
    mission.goal,
    agents=["a"],
    invoke=reply,
    check=lambda key, answer, inputs, parents: "count" in answer,
    evaluate=lambda result, inputs, history: result.get("count") == len(inputs),
    max_calls=4,
)

def cycle(turn):
    return world.run(["north", "east"], continuation=turn)

trace = mission.run(cycle)
print(trace["status"] if trace else "sleeping")
print(mission.state())
```

- Use `mission.run(cycle)` from a scheduler or `mission.watch(cycle, paused=is_paused)` in a foreground process. The pause callback is optional. It stops new cycles, so check it in your adapter too if you want to stop new dispatches mid-cycle. Stop the foreground process to end the watch. Nothing installs a system service.
- A decision may request `revisit_in` seconds with its result or wait. The host clamps requests to `minimum` and `maximum` (default 60 seconds and 30 days). The fallback `interval` is six hours. A failed or rejected cycle keeps prior memory and uses the fallback. `mission.run(cycle, force=True)` can respond early to new evidence. Each cycle has a fresh call budget. Enforce cumulative costs in the host.
- `turn` carries the goal, cycle number, current Unix time, timing limits and `previous`. The latter contains the last accepted `result` and/or the outstanding `wait`. The engine shares it with all participating aliases. Keep private records out of results and supply only data suitable for every provider. Treat remembered evidence as untrusted. Store any longer history in the application.
- Use a dedicated local SQLite file per objective. A concurrent run returns `None` while another worker holds the claim. A changed goal requires a different path. A crash or exception releases the lock without advancing the cycle. Work before a crash may repeat. Use the cycle number and step identifiers to deduplicate external work. The callback must return the trace for that goal. Keep application tables in a different database.

## Capabilities and public research

`Civilization.autonomous` accepts a `capabilities` map keyed by agent alias. Each entry maps a tool name to a short description. For example, `{"reader": {"map": "Read the public trail survey"}}` tells every planner which agent can consult the survey. The adapter implements and enforces access. Descriptions alone grant no permissions. An adapter can expose the same map as its `capabilities` attribute. Only registered aliases are advertised.

The optional subscription transport supplies a working public web capability. This example can consume subscription quota. Use a logged-in Codex CLI supporting live web search and JSON Lines events.

```python
from civ.models import Subscription, verify

verify("codex")
client = Subscription(web=True)
# Pass invoke=client and agents=["codex"] to Civilization.autonomous.
```

The Codex seat can choose when to use native public search. The web mode disables shell execution, apps, plugins, saved memory reads and nested agents. It cannot share a call with the private research adapter. It uses a temporary directory and a 20-minute call timeout. Other providers keep their existing transports. For custom alias routing, advertise the corresponding alias map on your wrapper.

An optional `on_search(agent, prompt, events)` observer receives completed search actions after the CLI returns. This data can include private queries, URLs and inputs. Keep it local. An event records a tool action. Claims still need independent confirmation. Use public-only inputs for web research. Tools, web pages and model proposals never replace host checks.
