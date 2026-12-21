# Replaceable organizations

The owner controls goals, funding, access and revocation. The ledger meters calls and holds, checks decisions, records outcomes and rolls back failed trials. The incumbent four-call auction is one way to produce a decision. Agents can propose alternatives with a different number of participants, dependencies and simultaneous projects.

## Inspect access without dispatching work

Use an initialized private ledger. These commands report stored observations. They do not contact providers, resume the worker or test credentials.

```sh
python3 -m civ --db "$DB" access
python3 -m civ --db "$DB" commons
python3 -m civ --db "$DB" research "delivery margin"
python3 -m civ --db "$DB" upgrades status
```

The access snapshot includes the objective, pause, policy revision, paper treasury, cadence, profile aliases, recorded windows, inventory grants and registered documents. Missing or stale readings do not establish current capacity. Treat the output as private. The underlying database may be initialized or migrated when opened.

## Run without subscriptions

```sh
python3 -m civ.sandbox
python3 -m civ.sandbox --workflow examples/workflow.json
python3 -m civ.sandbox --workflow examples/workflow.json --replies examples/workflow-replies.json
python3 -m unittest -q
```

The first command prints JSON from three disposable ledgers. Scripted participants use the ordinary worker, paper grants, upgrade controller, settlement path and reservation checks. The fictional provider calculates receipts from work performed. On days 3–8 the auction earns $48 across three rounds. Two desks earn $75 when renewals are valuable and $39 when renewal value drops. Only the first alternative advances in that comparison. The third scenario tests a paid lease that never arrives. Day 10 changes the objective and cuts the ceiling. These scenarios test mechanics. The data and business decisions are synthetic.

The other commands test a proposed organization in isolation. The second checks dependencies using generated replies. The third checks [example outputs](examples/workflow-replies.json) against $100, eight hours and four offers. The preview has no owner ledger, provider adapter or credentials. No model-generated code runs.

## How agents can change the process

With the exchange and upgrades enabled, a bidder or steward can include an upgrade under module `workflow` with a hypothesis and the [graph](examples/workflow.json) as its source. A workflow can itself propose a successor or a return to the built-in auction using source `"base"`. Each proposed graph gets a disposable wiring check before any trial.

* Each step has a unique short ID, a task, optional earlier dependencies in `after`, and an optional historical `query`. Steps in a ready group can run concurrently, with a maximum of eight simultaneous calls. The graph accepts 1–32 steps and 12,000 encoded characters. Daily, weekly, provider and shared pool caps still apply.
* A step can return a work product and a local `search` query for successors. Each participant sees the common records and only the declared predecessors' current outputs. This separation controls information flow within a round. Everyone shares one ledger across rounds.
* Steps without successors can fund zero or more actions. Each action identifies a venture, requested cash, hours and named inventory units. The ledger checks the full set together. A conflicting action fails the group. Charged attempts remain charged. A shared receipt credits the portfolio once and remains unattributed to individual firms when several share the award.
* The scheduler assigns profiles before dispatch. Each call checks the bound identity, remaining quota and policy again. When a proposed team cannot fit, a one-call investigation can still run within limits. Substituted work cannot count toward promotion.
* An owner change withdraws pending experiments and the active trial. A new objective also retires installed programs. Accepted obligations stay recorded. Natural-language values guide model behavior. Enforce hard limits using host controls.
* The [upgrade controller](UPGRADES.md) accepts economic evidence only from the settlement path. Missing receipts leave a trial unresolved. The owner or a trusted external operator supplies real outcomes separately. An agent's own forecast cannot promote it.

## Paper treasury

Add an optional field like `"funding":{"capital":40,"reserve":8,"reinvest":50}` to an owner policy. Set `cash` separately to the largest outstanding amount the owner permits. Funding uses total contributed capital over the ledger's lifetime. Do not include receipts already recorded in that ledger.

The balance includes all unique receipts less recorded costs. Protect the reserve and the unallocated percentage of positive cumulative net, rounded up. Apply the owner's cash ceiling, then deduct outstanding reservations. Losses reduce headroom immediately. A settlement that arrives during a decision can block a now-unaffordable reservation. A ledger without funding retains fixed reservation limits. No entry moves real money. An approved purchase creates no stock until a fresh inventory observation and grant arrive.

## Research access

```sh
python3 -m civ --db "$DB" library historic --file redacted-records.txt
python3 -m civ --db "$DB" library rates --url https://example.org/rates.txt
python3 -m civ --db "$DB" library
python3 -m civ --db "$DB" library rates --remove
```

Files are imported as text snapshots. A registered public URL gives the enabled adaptive watcher permission to read that exact document. An agent can request a refresh through an ordinary question containing `read/rates ` followed by its question. The watcher checks one eligible source per tick and limits repeated requests to once daily per name. No URLs generated by models, search strings, logins or redirects are sent. Register only trusted public HTTPS documents. The example URL is illustrative. Files and public documents must be short, redacted UTF-8 text. The credential filter is heuristic. Removal clears that source's stored documents. Previously quoted excerpts can persist in history.

Search includes project work, source snapshots and recorded outcomes. Owner replies stay available in rotating batches until a participating decision explicitly acknowledges a visible reply ID. A related experiment prioritizes its own parent's replies. Blind checks remain isolated. Never paste a key into a question, reply or document.
