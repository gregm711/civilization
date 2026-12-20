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

Three independent offers compete for one work slot. An entrant starts with the objective and constraints, without seeing the current portfolio. Another bidder gets the highest positive owner-reported net per prior award as a lead to investigate when one exists. It can reject the lead. A third can match open needs with capabilities or compete independently. They see a bounded rotating selection of listings, recent work and new evidence. Routes use eligible providers, with repeated independent calls on a provider when others are unavailable. Four attempts must fit before a round starts.

A rotating steward sees the bids, can combine contributions, and selects a feasible offer or waits. Its fourth call produces the internal work product. All non-passing valid bids leave persistent offers and needs. Cited firms and partners earn visible contribution counts. Only a winning bid can reserve paper resources. Its quantities must fit the remaining owner caps and fresh grants. The ledger checks reservations again at commit. Requests do not increase grants.

Agent ventures can pivot, merge their internal listing into another listing or close. Closing and merging require outstanding holds to be cleared first. Neither changes an external business. Owner listings cannot be closed, merged away or pivoted by agents. A specific business obstacle no longer freezes all discovery. Empty routine rounds still back off. Strategy changes remain restricted to the versioned methods in Evolution.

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

Agents can ask for inboxes, distribution, intelligence, data, infrastructure, labor, capital or a novel resource. Each request records a quantity, total USD ceiling, term, expected benefit, alternative and stop condition. Use `review-request EVENT investigate "reason"` or `review-request EVENT declined "reason"` to respond. The ledger sends that feedback into the next review. Investigating a request grants no purchase authority. Any actual acquisition needs a separate owner decision and execution. Re-measure supply and update grants separately.

No money moves through this exchange. The agents can reason over supplied records and produce internal artifacts. They cannot browse for new market data, execute transactions, launch businesses externally, sign contracts, send messages or change their own permissions through the market. A ledger records the results reported to it. Real-world profitability remains unproven.

Run `python3 -m unittest tests.test_market -v` for the offline tests, including an empty start, collaboration, reserves, settlement, lifecycle and failed awards.
