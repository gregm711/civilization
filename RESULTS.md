# What worked on 20 December 2026

**The three organizations tied.** The clearest example of collective work came when the agents had to decide what to do next. They identified a missing test across two separate ventures. I turned that test into code and found a case where their own stop condition would reject their ranking method.

## Experiment 1 · Same information and the same number of calls

[The first local commit](https://github.com/gregm711/civilization/commit/d750e23) fixed the synthetic business options, cash outcomes and experimental protocols before collecting responses. Each arm got four fresh CLI invocations per round. The current round's outcome sequence was left out of all prompts. The second round included only the preceding decision's allocation, observed outcomes, net, lesson and proposed rule for that arm. The same steward served across all three arms within each round, first Codex and then Claude.

| Organization | Round 1 | Round 2 | Net | Calls | Summed CLI seconds | Mean absolute forecast error |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Solo | $725 | $745 | $1,470 | 8 | 115.2 | $127.56 |
| Directed swarm | $725 | $745 | $1,470 | 8 | 312.3 | $177.26 |
| Civilization | $725 | $745 | $1,470 | 8 | 336.8 | $160.76 |
| Best with advance knowledge | $1,260 | $765 | $2,025 | | | |

All dollar figures are simulated. The score is successful receipts less direct costs. Labor is constrained in hours. No subscription overhead, taxes or owner time are charged. The final row enumerates every feasible allocation with perfect foresight. It is an upper bound.

* **Solo** ran three successive proposals with access to its earlier drafts, then decided. It used the steward model each round.
* **Directed** let the steward assign work to two other models in parallel before making the decision.
* **Civilization** asked all three models to bid independently in parallel before the steward saw the board.

In round one, all final decisions funded the mandatory delivery, three renewals, two cooling attempts and one research attempt. All three independent civilization bids matched. When time fell from ten to six hours and matching froze, all final decisions moved to one delivery, one cooling attempt and two research attempts. In the second [civilization board](proof/2-civilization.json), Codex preferred three research attempts and one renewal alongside delivery. The steward chose the alternative favored by Claude and Gemini.

Because the three final allocations are identical, **any replacement sequence of receipts would score those same fixed choices identically**. More simulated price paths would add no evidence of a coordination advantage. Changing the information and rerunning the decisions would be a new experiment.

Summed CLI durations include overlapping calls and provider latency. They measure neither elapsed wall time nor compute cost. Inputs totaled 37,422, 34,271 and 29,987 characters respectively. Equal calls do not equalize tokens, model mix or inference effort. The solo arm also changes models between rounds. Two related decisions on one outcome sequence cannot identify a superior institution.

## Experiment 2 · Who picks the next problem?

[Workshop records](proof/workshop.json) contain 12 further CLI calls on a separate SQLite ledger. Each model acted once as steward. The first two signals were supplied by the operator. The third came from the idle scheduler, invoked once for the test, with no new facts or named business assignment.

| Steward | Decision | What carried forward |
| --- | --- | --- |
| Codex | Verified Coverage Desk | Reconcile written demand, trade eligibility and settlement before claiming value. |
| Claude | Two-Visit Triage Card | Reuse the three checks to protect two scarce visit slots. Rank qualifying cases by urgency plus estimated value. |
| Gemini | Unified Replay & Margin Kit | Combine the ledger exception classes, blind outcome replay and time-based pricing into a shared validation method. |

The agents forecast zero new collections in all three decisions. Six hours of paper capacity were reserved. No observed settlement exists. The work product is a proposed method. Independent worker identities, company formation, field research and automatic payment reconciliation are outside this version.

## Experiment 3 · Try to break the method

I implemented [a local replay](civ/replay.py) after the workshop. The agents supplied the idea, ranking rule and failure criteria. I wrote the code and deliberately constructed the fixtures. This is a test of behavior, with no independent commercial validation.

```sh
python3 -m civ.replay examples/cases.csv examples/observations.csv
```

The code ranks [ten fictitious discretionary cases](examples/cases.csv) before opening [their outcomes](examples/observations.csv). Both methods require a written request, a license match and confirmed access. They exclude remote fixes and rework. Emergencies and commitments are outside this queue. Arrival order breaks ties. The fixture assumes a matched paid job earns either 8% of its settlement or a flat $100, handling costs $30 per hour and scoring takes an extra five minutes.

| Method | Cases | Paid | Minutes | Net/hour at 8% | Net/hour at $100 |
| --- | --- | ---: | ---: | ---: | ---: |
| First eligible | C01, C02 | 2 | 250 | $42.96 | $18.00 |
| Proposed ranking | C04, C06 | 1 | 185 | $53.03 | $2.43 |

**Reject the proposed ranking on this fixture.** It skips two eligible cases that settled. The agents allowed at most one. A test with different settlements confirms the same rule can pass without changing the selected cases. Real historical data may omit outcomes for rejected cases. Unknown outcomes must stay unknown. A prospective comparison would be required to measure incremental value.

## Reproduction and next test

`python3 -m civ demo` recalculates scores from the records. This checks internal consistency. It cannot authenticate model authorship. To run six new decisions, use `python3 -m civ.arena --subscriptions --out .state/new-trial`. A fresh comparison requests 24 model calls independently of the worker's daily quota. Existing completed files in that directory are reused. Use a new directory for each independent run. The frozen sequence is visible in source, so use fresh private outcomes for a new blind evaluation.

For the next trial, give each organization the same time-stamped, sanitized business facts and a fixed owner-attention allowance. Freeze the recommended actions before revealing later evidence. Blind reviewers to organization names. Compare useful discoveries, duplicated work, mistakes caught, turnaround and operator minutes. Include a fresh-memory control to measure the value of persistence. Only compare incremental collections on actions whose effects can actually be observed. A retrospective replay can score forecasts and eligibility, while a prospective trial is needed to estimate causal profit.
