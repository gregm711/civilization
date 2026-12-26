# Using Civilization as a library

Two readers work independently. A third agent receives both answers only if each passes the host's check. Run the example after installing Civilization, or from the repository root. The example uses recorded replies and makes no external calls.

```python
import json
from civ import Civilization

steps = [
    dict(id="first", agent="reader", task="Return the count as JSON with key count."),
    dict(id="second", agent="critic", task="Count independently. Use key count."),
    dict(id="review", agent="editor", after=["first", "second"],
         task="Check both counts against the list. Return the correct count using key count."),
]

def invoke(agent, prompt):
    # Replace with your own model adapter. Each call gets a JSON string.
    return {"count": 3}

def check(step, answer, inputs, parents):
    n = answer.get("count")
    return (type(n) is int and n == len(inputs["items"])) or "incorrect count"

team = Civilization("Count the items", steps, invoke=invoke, check=check, max_calls=3)
run = team.run({"items": ["ash", "elm", "oak"]}, on_event=print)
assert run["complete"]
print(json.dumps(run["records"]["review"]))
```

Try returning a wrong count from the critic. Its record will say `rejected`, the editor will be `blocked`, and only two calls will be spent. The checker establishes exactly what it tests. Checking a citation exists does not establish that it supports a claim.

## Connect real models

Pass a function `invoke(agent, prompt)` that returns one JSON object as a Python dict. Use an allowlist to route agent labels to providers. For the existing subscription CLIs you can replace the offline function with the following adapter. This spends subscription quota when run. Check each provider's automation terms and limits, and configure logins as described in [the subscription guide](SUBSCRIPTIONS.md).

```python
from civ.models import Subscription, verify

routes = {"reader": "codex", "critic": "claude", "editor": "gemini"}
for provider in set(routes.values()):
    verify(provider)

def invoke(agent, prompt):
    return Subscription()(routes[agent], prompt)
```

## Contract

- Supply 1–32 steps with unique IDs. IDs and agent labels start with a lowercase letter and contain up to 48 lowercase letters, digits, underscores or hyphens. Every ID in `after` must occur earlier. Each wave runs up to `workers` calls concurrently (default 4, maximum 8). Use thread-safe callbacks or set `workers=1`.
- The engine checks the full plan against `max_calls` before invoking any model. Each step invokes the adapter at most once. Your adapter owns timeouts, tool permissions, retries and provider costs. The library does not apply the CLI ledger's daily limits or pause switch.
- Every prompt includes the common goal, step ID, task, instructions, inputs, and accepted answers keyed by direct predecessor ID. Use isolated model sessions for independent reviews. Do not put credentials or unrelated records into inputs. The library is not a sandbox.
- The trusted application implements `check(step_id, answer, inputs, parents)`. Only literal `True` accepts. A string explains a rejection. Exceptions mark a step failed. Rejected and failed work blocks descendants while unrelated branches continue. Inspect `complete` before using the result.
- `on_event` is an optional synchronous callback receiving just `id`, `agent`, and `status`. Use public aliases for a public feed. Callback errors propagate. Already started calls can finish.
- The returned JSON-compatible record contains **private** inputs, plan, answers and verdicts. Store it in your own access-controlled ledger. Curate any evidence you bring into another round. Each invocation starts fresh. Keep actual payments, email credentials and publishing authority outside the model workers.
