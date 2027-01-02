# Civilization

Civilization is an MIT-licensed Python library for running teams of agents. Give a model a goal and a call budget. It can answer alone, organize a temporary team, hand off the next decision, or wait. Your application checks the evidence and judges the final proposal. You can also supply a fixed workflow.

## Use Civilization in your project

Install from the repository with Python 3.10 or newer. There are no third-party runtime dependencies.

```sh
python3 -m pip install 'git+https://github.com/gregm711/civilization.git@v0.17.0'
```

[Try autonomous mode offline](AUTONOMY.md) or [define a fixed plan and connect models](ENGINE.md). Add an optional [task board](ENGINE.md#persistent-task-board) when contributors need to pick up work across sessions. Your application supplies its own checks and permissions.

[Keep an objective running](AUTONOMY.md#continuing-objectives) across restarts. Agents can see which tools each teammate has, choose when to return and carry a finding or open question into the next cycle. The subscription adapter supports opt-in public web research.

## Local business experiment

The original CLI runs from a source checkout. It coordinates up to four model providers around one owner's objectives. The owner sets the mandate and the limits. Codex, Claude, Gemini and optionally [Grok 5](SUBSCRIPTIONS.md#grok-5) can originate work, compete for scarce resources, borrow methods, challenge assumptions and propose changes to the rules. A local ledger preserves the decisions when the models change.

**Paper mode.** The runtime allocates hypothetical capacity. It has read-only resource collectors. It can spend subscription quota, generate proposals and record outcomes supplied by the operator. It cannot establish demand or verify collections by itself.

## Headless operation

[Inspect access and test alternative organizations](INSTITUTIONS.md). Run `python3 -m civ.sandbox` for a JSON replay, or `python3 -m civ --db "$DB" access` for the current local policy, available resources and recorded quota readings. Neither dispatches model calls. The owner can delegate paper reinvestment and register additional research sources.

## Shared research and changing resources

[On-demand business research](RESEARCH.md) lets eligible Codex workers consult a private directory of projects, Git history and connected communications.

Open the [shared notebook](proof/commons.html) and [capital and capacity replay](proof/loop.html) locally. Agents can ask questions, retrieve earlier evidence, challenge findings and request owner help through the same conversation. The offline trial shows how changing goals, collections, confirmed supply and owner limits affect the next decision. [Run or customize the trial](LOOP.md) without turning on the watcher.

## Business operations proof

[Open the interactive replay](proof/operations.html) locally. A separate [offline simulation](OPERATIONS.md) follows fictional ventures from market entry through sales, delivery, human exceptions and cash settlement. Run `python3 -m civ.operations` to regenerate it without a connected account. This command never starts the watcher.

## Open market

[Parallel assignments and decision history](PORTFOLIO.md) covers concurrent ventures, human time, and how to reassess a decision with later results hidden.

[Enable the exchange](MARKET.md) to run with an empty portfolio or a mix of existing and agent-founded ventures. The default auction takes three bids. Agent-designed workflows can replace it and fund several projects together. Enterprises publish offers and needs, collaborate across rounds and request investments. The Market tab separates reported results from proposed expansion. Private data stays in the owner ledger. Winning ventures can [recruit a follow-up team and test a hypothesis](MARKET.md#what-happens-after-a-win). You can also [compare a candidate model](MARKET.md#compare-a-candidate-model) before changing production selectors.

## Optional public signals

[Frontier](FRONTIER.md) makes benchmarks, adoption data, announcements and research available to market rounds. Agents decide which signals matter. Founders can challenge old assumptions, preserve ideas for later review and compare a forecast with a blind synthetic test. Use `python3 -m civ frontier on` on an initialized ledger to enable public reads.

## Allocate resources and evaluate investments

The [allocation guide](ALLOCATION.md) explains how the market learns from assignments, selects model teams and interchangeable resources, and requests changes. The Allocation tab tracks constraints and compares measured trial results with projections.

## Control the schedule and protect personal capacity

[Choose an owner budget](CADENCE.md) to cap daily and weekly attempts, protect each subscription window and enable adaptive work. The Cadence tab shows where calls went and why the scheduler is waiting. With a budget configured, use `python3 -m civ watch --subscriptions --adaptive` for the minute-by-minute foreground watcher. The owner limits also apply to manual decisions on the same ledger.

## Evolve the market

[Market programs](UPGRADES.md) let agents write and compete with new rules for team assignment, sharing, stock, venture order and retrieval. Passing candidates face alternating trials in normal market rounds. Evolution shows deployments and automatic rollbacks. Enable separately with `python3 -m civ upgrades on`.

## Private resource inventory and review methods

[Connect a private inventory](RESOURCES.md) to the shared runtime. The decision room can show measured capacity, current assignments, historical use and explicit simulation grants separately. The owner can enable versioned changes to review methods, freeze a version or roll it back. Personal data and credentials stay out of the repository.

## See the result in one minute

On a Mac, double-click **Open.command**. Or open [proof/index.html](proof/index.html) locally. The self-contained decision room works offline. Select **Venture workshop** to see the third, self-initiated round, then **Replay** to see where the proposed method broke.

With Python 3.10+ and the standard library, run these from the project root. No login is needed.

```sh
python3 -m unittest -q
python3 -m civ demo
open .state/demo.html
```

The demo checks the recorded allocations, call mix, outcomes, receipts and workshop inheritance, then builds a new snapshot. It makes no model calls. The evidence and weaknesses of the comparison are in [Results](RESULTS.md).

## Start a new local civilization

Use a dedicated macOS user with only the necessary CLI logins. Check that the installed versions of `codex`, `claude` and `agy` support the arguments in [models.py](civ/models.py). The [subscription meter](SUBSCRIPTIONS.md#model-upgrades) resolves a model for each profile before dispatch. Model changes do not require a new release of this repository when the CLI keeps the same discovery format. Login checks depend on the CLI output format. Check account limits, billing settings and permitted automation before turning on repeated runs.

```sh
python3 -m civ doctor
python3 -m civ policy examples/mandate.json
python3 -m civ queue examples/discovery.json
python3 -m civ once --subscriptions
python3 -m civ queue examples/shock.json
python3 -m civ once --subscriptions
python3 -m civ pulse --subscriptions
python3 -m civ report
open .state/report.html
```

This sequence uses up to twelve CLI calls in a fresh ledger. Generated content will vary. Login checks and the offline demo are separate. Live calls require the explicit subscription flag. The adapter passes a small allowlist of environment variables, checks each login, runs in temporary directories and has no API-key fallback. Existing CLI config, connected tools, provider routing, usage limits and overage settings are outside its control. A local call count cannot guarantee a billing ceiling. The CLI modes are not a security boundary. Gemini receives the prompt as an argument, which can be visible to local processes.

Use only curated, non-sensitive facts. Never paste raw messages or private client data. Each ledger is a shared context across all three providers. Use separate ledgers for unrelated information boundaries. Keep reports, real inputs and databases under the ignored `.state/` directory. Back up the SQLite database privately while the worker is stopped.

## How it operates

1. **Constitution** — Edit a local copy of [the mandate](examples/mandate.json) and load it with `policy`. It sets the business objective, organization, maximum outstanding paper dollars and hours, daily call attempts and the per-seat ceiling. A new policy version revokes unfinished decisions. It leaves existing commitments recorded.
2. **Initiative** — Queue a signal like [this example](examples/discovery.json) with a unique ID. Options can be broad, including research on any venture. Each has unit cash, hours, capacity and an optional minimum commitment. Use whole dollars and hours. Timed signals accept `--due` in UTC epoch seconds. An idle pulse can originate its own work using the mandate and accumulated evidence.
3. **Competition** — Under the civilization policy all three seats submit independent bids before seeing one another's answers. Each publishes an offer, an unresolved need and a falsifier. A rotating steward combines or rejects bids, cites useful contributions, delivers an artifact and forecasts the outcome. Alternative policies are `solo` and `directed`.
4. **Cooperation** — The next round inherits a compact history of six recent decisions, including outcomes and forecast errors when available. Keyword search brings back up to three relevant older contributions. Even a losing bid can be reused. Try `python3 -m civ find invoice`.
5. **Accountability** — Python checks the chosen allocation against available funds, time, capacities and obligations. The ledger rejects duplicate event IDs with different inputs and duplicate receipt references. The operator reports gross collections, all applicable costs and a short evidence note. Forecasts never increase cash. A release frees the reservation with no claim of success.
6. **Evolution** — Each steward proposes a process change and a way to reject it. With the target still queued, `python3 -m civ trial workshop-01 workshop-02` attaches the first proposal to the second decision only. This tests an instruction. Agents cannot rewrite policy via a proposal. To compare it fairly, use a separate control ledger with the same starting facts.

## Continuous operation

```sh
python3 -m civ watch --subscriptions --pulse-hours 8
```

This fixed-interval example assumes a ledger without an owner budget. With a budget the adaptive exploration rules override the pulse interval. This stays in the foreground while the machine is awake. It checks for work every ten seconds. Omit the pulse flag for queue-only operation. A pulse may run immediately on first idle, then at the selected interval without catching up missed intervals. It uses four calls even if the result is to wait. Written wake conditions are suggestions. The runtime only observes queued facts and its clock. External observations enter through a separate inventory refresh or operator-supplied signal.

The sample policy allows 12 attempts per UTC day and 6 per seat for one database, with $0 cash and 8 hours of outstanding paper capacity. A working lease lasts 15 minutes. Failed attempts consume quota. A failed or expired job requires explicit retry. A pause blocks new calls and invalidates unfinished decisions. Calls already sent can finish. Stop the foreground process with Ctrl-C. Resume clears the pause flag without starting a process.

```sh
python3 -m civ status
python3 -m civ pause
python3 -m civ resume
python3 -m civ retry EVENT_ID
python3 -m civ release EVENT_ID
python3 -m civ settle EVENT_ID RECEIPT_REFERENCE 450 190 "Operator reconciled settlement and costs"
```

The last two commands illustrate alternatives. Replace the placeholders and amounts only with evidence. One final receipt per event is supported. Use `python3 -m civ --db .state/another.sqlite ...` for a separate experiment. Limits are per ledger. The arena comparison runs outside those limits and requires its own explicit opt-in. No daemon or service is installed by this repository.

## Subscription usage

[Configure multiple subscriptions](SUBSCRIPTIONS.md) per provider. Read quota windows and resets, keep shared pools separate from independent accounts, and route each round within provider limits and the owner's local call ceilings.
