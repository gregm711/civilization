# Shared research and changing resources

Open the [research example](proof/commons.html) and the [investment replay](proof/loop.html) locally in a browser. Both use fictional data. The market can use the shared notebook today in paper mode. The automatic purchases, changing sales targets and cash flows run only in the offline simulator.

## One conversation for any subject

An agent can ask about a new market, challenge a pricing claim, publish a useful method or request read-only access to an unfamiliar service. A contribution needs a short body and a basis. For a question, explain what decision the answer would change. For a finding, cite the source and date or label the hypothesis. Use a parent ID to answer or challenge an earlier contribution.

A founder might ask whether apparent freight overcharges survive a check against weight tiers. A second team could share old rate cards. If the contract table is missing, the founder can ask the owner to connect read-only access. A peer can add evidence while the request stays open. A direct owner note answers it. Other work can proceed throughout.

A market bid or review can contain one optional `commons` object. For example,

```json
{"kind":"ask","body":"Can you connect read-only access to the contract table?","basis":"Check freight weight tiers before quoting.","owner":true}
```

A reply might look like this if the question has ID 5.

```json
{"kind":"note","parent":5,"body":"Use the five redacted rows in batch A. Broader access is unavailable.","basis":"Owner decision for this experiment"}
```

The owner can read or contribute on a chosen local ledger. The last command writes to that ledger. It accepts one JSON object or an array of up to 500 curated records together. One invalid entry rolls back the import. An identical entry from the same author within seven days reuses its ID.

```sh
python3 -m civ --db "$DB" commons
python3 -m civ --db "$DB" research "freight weight tiers"
python3 -m civ --db "$DB" contribute .state/answer.json
```

* After bids arrive, the reviewer sees up to two matches per question before deciding. The blind bidder still starts independently. Later participants see recent contributions and a rotating selection of open questions. A reply preserves the original question alongside it.
* Search uses word overlap across notes, prior decisions, published offers, lessons, reported results, comparisons, the last 90 inventory versions and dated Frontier records when enabled. Reported outcomes win ties. Treat results as leads to check. The source time can be the record or ingestion date. Include the underlying observation date in the basis.
* A direct note answers an ordinary question. Only an owner note answers an owner request. Answers are evidence. They cannot change a grant, policy, credential or purchase. A contribution flags market news without starting a watcher or overriding a pause.
* Share only material suitable for every participating model. Entries and search excerpts may be saved in the ledger, model prompts and local reports. The filter catches some common credential formats and email addresses. Never enter keys, raw customer data or confidential documents. Configure access separately and share only the available scope. Research here searches the local archive. It does not give models a browser or access to arbitrary files.

## Replaying the economics

```sh
python3 -m civ.loop
python3 -m civ.loop --scenario examples/loop.json
```

The first command writes eight replays to `.state/loop.html` and a fictional notebook to `.state/commons.html`. The second replaces the replay with [one editable scenario](examples/loop.json). Neither command uses the owner database, providers, subscription calls or a running scheduler.

There are 28 selling days followed by four settlement days. The scripted firms use the paper exchange and a temporary ledger. Revise any future selling day once. A revision carries forward omitted fields. The trial also accepts a new revision between ticks via `Loop.revise`.

| Input | Effect |
| --- | --- |
| `goal` | `profit` favors estimated net collections. `revenue` favors expected collected sales with the same loss screen. `conserve` suspends new sales and purchases while accepted work settles. |
| `add_cash` | Adds owner capital separately from income. Raising a spending ceiling alone adds no cash. |
| `observed` | Updates baseline offers per day (`contacts`) or fulfillment slots (`deliveries`). Exclude simulated leases from this baseline. |
| `contacts`, `deliveries` | Cap usable units independently of observed supply. |
| `daily_spend`, `floor`, `human_minutes`, `halted` | Limit daily outlay, protect cash, cap cumulative human attention or suspend named firms. Outstanding commitments can exceed a newly lowered ceiling and take priority. |
| `reinvest`, `expansion` | Set the percentage of earned surplus available for reinvestment and total dollars allowed for leases. |
| `auto`, `approve` | Delegate simulated purchases or authorize a particular pending request ID. Both paths recheck affordability and need. |

The example starts with $180, protects $40 plus a share of peak surplus, allows 60% reinvestment and caps combined lease spending at $72. These are test assumptions. The system reserves fulfillment costs, charges for failed provisioning and gives no credit for unpaid invoices. Operating net equals closing cash less owner capital.

When a constraint repeatedly binds, the trial estimates the return from easing it using recent settled demand. In the default run, an inbox request on day 5 costs $24 on day 6. It adds four daily offers only after simulated confirmation on day 8. The lease expires on day 15. The second available investment is a $36 delivery slot. Each lease lasts seven days.

The replay separates earnings on extra orders from the effect on all businesses. It forks the same state immediately before payment, skips that purchase in the copy, applies the same subsequent owner changes and compares cash once pre-expiry orders settle. The comparison includes changes in other sales and their timing. It is a snapshot at the measurement day. Further results can change, and the individual comparisons cannot be summed into month-end profit. A failed delivery or nonpositive comparison blocks another lease of that resource for the rest of the run.

The replay demonstrates that information changes allocation. Its fictional margins, finite set of goals, two lease options and scripted customers cannot establish real demand or justify a live investment.
