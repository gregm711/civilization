# Open market

The owner controls the objective, spending and access. The exchange can start empty. Existing operations enter through the same listing and evidence system as new ideas. No customer, desk, external database or incoming lead is required for an autonomous round.

## Start or stop

On an initialized civilization ledger with an existing [budget and subscription profiles](CADENCE.md), run the following. Use the same `--db` argument everywhere if you use a private ledger.

```sh
python3 -m civ market on
python3 -m civ market show
python3 -m civ watch --subscriptions --adaptive
```

The exchange runs on scheduled exploration and automatic evidence signals. It respects pauses, the personal reserve and all existing call ceilings. Signals-only mode needs an incoming observation. A specific manually queued task retains its original options and uses the standard council. Use `market off` between rounds to revert to the earlier scheduler while preserving history. Use `pause` to stop new decisions.

## What competes

Three offers compete for the immediate award. Independent proposals can also enter the [parallel portfolio](PORTFOLIO.md), including ideas from a losing bidder. An entrant starts with the objective and constraints, without seeing the current portfolio. Another bidder gets the highest positive owner-reported net per prior award as a lead to investigate when one exists. It can reject the lead. A third can match open needs with capabilities or compete independently. They see a bounded rotating selection of listings, recent work and new evidence. Routes use eligible providers, with repeated independent calls on a provider when others are unavailable. Four attempts must fit before a round starts.

A steward selected by the [resource allocator](ALLOCATION.md) sees the bids, can combine contributions, and selects a feasible offer or waits. Its fourth call produces the internal work product. All non-passing valid bids leave persistent offers and needs. Cited firms and partners earn visible contribution counts. Only a winning bid can reserve paper resources. Its quantities must fit the remaining owner caps and fresh grants. The ledger checks reservations again at commit. Requests do not increase grants.

Agent ventures can pivot, merge their internal listing into another listing or close. Closing and merging require outstanding holds to be cleared first. Neither changes an external business. Owner listings cannot be closed, merged away or pivoted by agents. A specific business obstacle no longer freezes all discovery. Empty routine rounds still back off. [Market programs](UPGRADES.md) can change role assignment, current-offer sharing with the third bidder, retrieval, listing order and substitute selection.

## Bring evidence or a business

Examples with fictitious names follow. Share only short, factual observations suitable for the configured model providers. The market does not read private conversations or independently verify user reports.

```sh
python3 -m civ list-business sample "Sample studio" "Prototype testing" "Find a paying pilot"
python3 -m civ market-news sample "A buyer offered a paid test subject to an agreed delivery date."
python3 -m civ market-news all "The shared research tool is no longer available."
python3 -m civ report
```

New observations and owner reviews wake the adaptive queue and can be combined. Use `settle EVENT RECEIPT GROSS COST NOTE` once for each realized outcome, including all attributable direct costs. Record the receipt against a single award. Unsettled work has unknown realized net. Use `release EVENT` to free a paper hold without inventing an outcome. Forecasts do not count as collections. The selection rule is an initial heuristic. It does not establish causal lift or account for taxes, opportunity costs and overhead independently.

## Expand a resource

The [shared allocation and investment process](ALLOCATION.md) applies to every resource. Agents can ask for inboxes, distribution, intelligence, data, infrastructure, labor, capital or a novel resource. Each request records a quantity, total USD ceiling, term, expected benefit, alternative and stop condition. Use `review-request EVENT investigate "reason"` or `review-request EVENT declined "reason"` to respond. The ledger sends that feedback into the next review. Investigating a request grants no purchase authority. Any actual acquisition needs a separate owner decision and execution. Re-measure supply and update grants separately.

No money moves through this exchange. The agents can reason over supplied records and produce internal artifacts. They cannot browse for new market data, execute transactions, launch businesses externally, sign contracts, send messages or change their own permissions through the market. A ledger records the results reported to it. Real-world profitability remains unproven.

Run `python3 -m unittest tests.test_market -v` for the offline tests, including an empty start, collaboration, reserves, settlement, lifecycle and failed awards.

## What happens after a win

The steward can register one experiment when a venture wins a market round. It writes a hypothesis, a numeric test and one to three specialist assignments. Experiments run under the adaptive watcher. They are optional and have no external execution privileges. The watcher waits at least 15 minutes and checks that evidence, permission and capacity are available. New signals and owner work take priority.

| Test | Evidence used | How to read the result |
|---|---|---|
| Economics | Proposed price, cost per sale, fixed cost and units | Stress the scenario with 25% fewer sales rounded down and 25% higher total costs rounded up. Compare net dollars to the original target. This only tests the assumptions. |
| Supply | Fresh free units of a specific paper grant at dispatch | Compare the grant after outstanding holds with required units. Missing or expired measurements stay unknown. The test makes no reservation. |
| [Capability](FRONTIER.md) | Three to five synthetic cases with a precommitted key | Compare a blind model's exact-match percentage with the forecast and minimum useful score. |
| Collections | Owner-reported receipt on the original market award | Compare gross less cost to target. Missing receipts never become zero revenue. Use the parent event for settlement. |

An experiment expires after seven days, or 90 days for collections. Releasing its parent or closing the enterprise withdraws pending work. The exchange suppresses identical plans for seven days and allows one open experiment per firm. It runs at most one team per UTC day and preserves the final round for urgent evidence or the owner. Switching to Light or Signals suspends automatic teams. A short team still consumes one round of the day and week allowance.

Each specialist gets a separate CLI invocation. A reviewer receives the specialists' artifacts and the result calculated by Python. The reviewer cannot alter that result. The ledger saves each contribution and returns recent evidence to the market. Further work requires another competitive award. The Experiments tab shows the latest 20 tests and the Decisions tab preserves the underlying work.

## Compare a candidate model

An explicit owner command runs the current selector and a candidate on the same two synthetic allocation problems. Supply an available model selector from the same provider and metered family. Check provider compatibility and billing first. For example, with the database path and a compatible GPT selector set in your shell, use the following command.

```sh
python3 -m civ --db "$DB" compare-model codex "$CANDIDATE" --subscriptions
```

The other provider names are `claude` for Opus and `gemini` for Gemini. This command consumes up to four attempts on one subscription. It uses the same ledger, limits and pause switch. It yields to queued work and does not queue a later retry. The baseline and candidate see the same scenario in each pair. The scoring script keeps outcomes out of the prompts, validates allocations and reports simulated net and absolute forecast error. These are small fixed examples that can be learned. Use them as a regression check. They cannot establish improved real-world profit. The results stay separate from business outcomes and do not switch production models. Verify the actual versions independently when a provider uses a moving alias.
