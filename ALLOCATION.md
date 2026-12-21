# Allocating a scarce resource

The market asks the same questions of a model, an inbox, a data source and a block of human time.

1. What work can it do, and what is the best available alternative?
2. How much is actually available under current permissions and commitments?
3. What evidence supports this particular assignment?
4. If more capacity were available, how much additional value would it create after costs?

A subscription can help win a large contract and still be a poor investment at the margin. A second seat only helps if the current seat prevents valuable work and there is spare room under the owner and provider ceilings.

## How selection works

The Allocation tab shows recent assignments, evidence, constraints and measured comparisons. The learning rule applies to automatic market and experiment rounds. Manual tasks retain their existing council configuration. The initial history is empty. Earlier council decisions and synthetic comparisons supply no performance ratings.

* Up to six calls, every feasible team is considered. Larger workflows use a bounded search over provider preferences. First enforce owner reserves, metering freshness, active windows, provider ceilings, shared pool limits and pinned per-call assignments. Choose a profile by scarcity, headroom and local usage. Compare complete ordered teams, giving a preference to diversity and separating the first entrant and judge when practical. Some providers may still contribute and judge in the same round.
* A candidate receives a task-specific quality estimate, a bonus for uncertainty and a penalty for using scarce capacity. Teams also receive a smaller score based on their joint history. Across ten attempted adaptive rounds, seven emphasize prior evidence, two give more weight to unfamiliar options and one emphasizes unfamiliar teams. These are starting weights, with no extra calls for exploration. No ticket automatically tries a new model outside the configured selectors.
* Model scarcity uses remaining points above the personal floor, unused owner allowance, measured draw per call, time until reset and remaining local pool calls. It is a relative opportunity cost. Usage readings can include concurrent work. Shared pools use the strictest pressure. Replenishment never relaxes the hard limits before a valid reading.
* Paper cash, owner hours and inventory reservations are logged against a bid's purpose. Required stock remains required. A bidder may explicitly offer an additional interchangeable group, such as `"purpose":"research","substitutes":{"source_a":2,"source_b":1}`. The same quality, uncertainty and scarcity rule selects one feasible substitute. Here scarcity is the fraction of remaining free grants required. The collective still chooses between business proposals and their cash and time requirements. Grants never authorize real consumption.
* The role ledger records model selector, local profile, time, work and outcome. Experiment tasks use coarse labels inferred from the role text. A different selector starts fresh. The [subscription meter](SUBSCRIPTIONS.md#model-upgrades) resolves the selected model for each profile. Provider changes behind an unchanged ID may be invisible. The separate [model check](MARKET.md#compare-a-candidate-model) compares a candidate with the current resolved selection. A selector is not proof of a provider's internal model version.

## Evidence and limits

Quality starts at 50 on a 100-point scale with four neutral observations. Owner ratings have weight 2. Invalid bids count as failures with weight 1. An independent provider's citation carries a weak 0.2 signal. There is no vote for self-citation. A linked settlement supplies a bounded 0.5 signal to contributing roles, the team and reserved resources. A steward's forecast accuracy supplies another 0.4 signal when a receipt arrives. Evidence halves in weight every 30 days and leaves the routing estimate after 90 days. The underlying records persist. These heuristics estimate useful assignments, not probabilities of success.

One receipt remains one receipt. Never add linked outcomes across resources. Neither a forecast nor a simulated experiment is realized profit. Owner scores and measured trials are optional. Unfinished rounds are excluded from ratings. Any spent calls still count. The market receives a compact summary of recent performance, constraints and trials.

The constraint log groups the same event, resource and reason once over 30 days. A covered exclusion means another route was available. A deferral means work had to wait at that point. A single event can hit several constraints and later finish. Neither count establishes forgone revenue. If no worker can run, the ledger can record the shortage without spending inference. An investment proposal must wait until the market can run.

## Compare a change against the best alternative

The market may request an addition, release, swap, reallocation or trial. A request can cover the whole portfolio even if no individual bid wins. Structured proposals state the resource, unit count, term, total cost ceiling, alternative, low/base/high incremental contribution before the proposed cost, measurement and stop rule. The dashboard subtracts the full cost ceiling. Estimates are supplied by the proposer and may be wrong. Identical pending requests are suppressed.

For a subscription, compare completed work with the best substitute at the same budget. Include time saved, displaced work, actual incremental costs and delays. Check whether the owner ceiling would still bind. For inboxes, compare matched campaigns over the same period and include fulfillment costs, refunds and sender health. A high usage percentage alone is insufficient.

The following CLI operations apply to the selected private database. Replace placeholders with actual evidence. Short explanations may be shared with later agents. Never include private identifying details or secrets.

```sh
python3 -m civ --db "$DB" allocation
python3 -m civ --db "$DB" assess "$ASSIGNMENT_ID" "$QUALITY_0_TO_100" "$EVIDENCE"
python3 -m civ --db "$DB" review-request "$EVENT" investigate "$REASON"
python3 -m civ --db "$DB" measure-change "$EVENT" "$INCREMENTAL_BENEFIT_USD" "$ADDITIONAL_COST_USD" "$EVIDENCE"
```

Use `declined` in place of `investigate` to decline. Investigating grants no execution authority. Record a completed comparison once. Use whole USD for the stated term. Benefit may be negative and must already reflect the alternative and all costs except the separately reported trial cost. The measured difference returns to subsequent bidders. It cannot create a receipt, change a budget, acquire a subscription or release an existing commitment.
