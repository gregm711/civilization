# How much intelligence to allocate

Set a limit on what this ledger can start, then protect the capacity you want for other work. The owner controls both settings. A model proposal cannot raise them.

| Mode | Full rounds per UTC day | Per UTC week | Minimum remaining before starting | Stop at observed draw | Routine exploration |
| --- | ---: | ---: | ---: | ---: | --- |
| Light | 1 | 5 | 75% | 5 points | Off |
| Balanced | 3 | 14 | 50% | 10 points | On |
| Signals | 3 | 14 | 50% | 10 points | Off |

After setting a mandate and connecting [subscription profiles](SUBSCRIPTIONS.md), choose one preset or custom limits. Use the same database for every command. The following example allows at most one four-call round per day and four per week.

```sh
python3 -m civ budget custom --day 1 --week 4 --keep 70 --share 5
python3 -m civ budget show
python3 -m civ watch --subscriptions --adaptive
```

Run the following from another terminal as needed.

```sh
python3 -m civ pause
python3 -m civ budget light
python3 -m civ resume
python3 -m civ report
```

Use `budget balanced` or `budget signals` to switch modes. Custom budgets require all four integers. Add `--explore` to opt into routine work. Set the day, week or share to zero, or keep to 100, to block new inference. Pause also stops the adaptive watcher's automatic collection. Saving a budget preserves both the pause flag and prior usage. Changing the budget or pausing invalidates a running decision. Dispatched calls can finish. Check failed events before explicitly retrying.

## What gets enforced

* Each budgeted round contributes four attempts to the daily and weekly ceilings. A workflow can use more or fewer attempts within these totals. The ledger checks room for the selected team before starting and charges each attempt before dispatch, including failures. The hard ceilings cover local attempts in this database. Days start at midnight UTC and weeks start on Monday. The mandate and per-provider and per-pool caps can only reduce available capacity. Adding accounts never multiplies the ledger allowance.
* The stricter of the owner and profile reserves applies. For example, with 50% protected, a subscription reporting 49% left in its five-hour window is unavailable even with 90% left for the week. Every applicable window must clear its floor. The exchange and labs may split calls over verified independent accounts. An unreadable enabled member holds its shared pool under a budget.
* The draw tracks positive drops in percentage points from the reading used for a round to the first successful follow-up reading, once per pool and window. A change from 84% to 81% counts as 3 points. The debit expires at the reported reset. Without a known reset the debit stays in force. Older usage still counts toward local ceilings and provider headroom. Draw tracking starts when the first budget is saved.
* Percentages are estimates. Meter updates can lag, include concurrent work, move across a reset or omit a window. A running round can overshoot. A local budget cannot reserve provider capacity, block overage billing or constrain other ledgers, third-party tools or standalone benchmarks. Pause for a strict stop on new work here.

## When the system runs

The foreground adaptive watcher checks once a minute. Idle checks require no model calls. It observes new operator-recorded settlements after establishing a baseline. It accepts manually queued work. A private installation can supply read-only aggregate counters and refresh inventory via `civ.watch.tick`. The portable foreground command has no inbox or inventory collector attached. It does refresh subscription meters around eligible work. An unsuccessful eligibility check defers that event for 15 minutes.

Urgent evidence goes first, followed by owner requests, routine signals and exploration. Repeated queued signals from one source share a review. With a daily budget of at least two rounds the last round is reserved for urgent evidence or the owner. All lanes respect the same ceilings.

In [market mode](MARKET.md), automatic decisions use the auction or a workflow. A repeated blocker in one business does not impose a market-wide cooldown. The exchange replaces the topic rotation below and preserves the empty-round backoff.

At most one routine exploration starts per UTC day from 08:00 onward, with two rounds reserved for new evidence when possible. In market mode a small budget reduces the reserve so that exploration can still get one slot. There is no catch-up burst. Repeated wake conditions in recent decisions trigger a 48-hour hold based on textual overlap. Empty explorations back off for two, four and then seven days. New evidence can still run. Weekly and monthly reviews use an eligible exploration slot. Other discretionary work rotates between discovery, reusable capabilities and testing improvements to the process.

The Cadence tab shows the latest check, reason for waiting, attempts by priority, remaining local capacity and provider readings. Open a freshly generated report to see changes. Judge the schedule by new evidence that changed a decision, repeated blockers, missed opportunities and how often it interfered with personal work. Lower the cap if it repeats itself. Increase it only when worthwhile work consistently waits for a local limit.

## Follow-up teams

In market mode the adaptive watcher can use one discretionary round per UTC day for a registered experiment. Each team uses two to four calls, including the reviewer. Each started round counts toward the daily and weekly round ceilings even if it uses fewer calls or fails. Attempts remain separately metered. The scheduler checks for the actual team size before starting and preserves a final round for urgent or owner work. See [experiment rules](MARKET.md#what-happens-after-a-win).

A [portfolio round](PORTFOLIO.md) groups up to four independently metered assignments. They share a round ID for daily and weekly ceilings. Each attempted call still debits its subscription and call allowance. Adaptive assignments require exploration enabled and preserve the urgent reserve.
