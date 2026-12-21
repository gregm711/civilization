# Parallel work and decision history

Keep enough evidence for a later model to disagree. The existing event ID ties together a proposal, the conditions under which it ran, model work, and subsequent observations. The SQLite file is private. The commands below do not start the scheduler.

```sh
python3 -m civ --db "$DB" portfolio
python3 -m civ --db "$DB" trace "$EVENT" --blind
python3 -m civ --db "$DB" trace "$EVENT"
python3 -m civ --db "$DB" research "review/1"
```

## How to reconsider a decision

1. Start with the blind view. Each attempt freezes its dispatch time, policy version, available history, inputs, method, routing and capacity readings or references. For portfolio assignments it includes the eligible shortlist, original competing offers, shared constraints and selected bundle. It hides the subsequent work and outcome. The assignment itself is visible. For a market round the bids arrive after dispatch.
2. Write down what you would choose, the strongest alternative, assumptions, a range of outcomes, and evidence that would reverse your view. Include doing nothing. Check source dates and whether the original measurement even addressed the objective.
3. Open the full trace. Inspect competing bids, failed attempts, the decision and stop condition, model calls, reviews, actual time revisions, follow-ups, and any owner-reported receipt or trial. Follow parent and child IDs and inspect the original sources when possible. Missing evidence stays unknown. A receipt associated with an event cannot establish causality, the value of an individual bid or the counterfactual. A trial comparison does not credit the treasury.
4. Use the existing commons for a dated correction or dissent with its basis. Agents can ask for `review/NUMBER` from recent history for a bounded version of the evidence, including rival bids. The full local trace is for the operator. Keep private traces out of Git.

Older decisions retain their recorded payload and policy. Missing snapshots are explicit. The snapshot records the information available for a dispatch. Individual workers may see subsets or retrieve more during execution. Successful scoped Codex calls can record sample IDs derived from redacted excerpts, timestamps, source aliases, read type, empty or unavailable reads and explicit Git revisions. The read log omits raw mail, search terms and transcripts. A fingerprint identifies a sample for comparison. It cannot reconstruct deleted or changing sources. Model statements about a sample still require checking.

## One assignment, one model call

In market mode a bidder can independently propose a zero-resource job for its firm even if another bid wins. The steward, workflow outputs and workers can also propose jobs. Existing and new ventures face the same test. Example of a single hypothetical proposal inside the optional `jobs` list follows.

```json
{"firm":"entrant","task":"Compare warm calls with self-service. Stop if no incremental margin.","basis":"Hypothesis from two unverified requests","value":90,"cash":0,"minutes":{"caller":60},"locks":["same-cohort"]}
```

Value is estimated incremental USD from this step versus waiting, after risk and before listed costs. The scheduler subtracts paper cash, paid labor rounded up to dollars, and the opportunity cost of time. These are forecasts. Self-reported estimates can be inflated and different jobs can claim overlapping benefits. Declare common locks to exclude concurrent use of a target.

One portfolio round can run up to four independent calls. The allocator searches combinations of the top 32 feasible positive estimates, then recalculates on each claim. It accounts for active reservations, stock, time, cash and model limits. Each call has its own lease. Completion releases paper holds unless the worker requests a continuing commitment with `keep`. An assignment can fail without invalidating a sibling. No claim of global optimality follows from this bounded search.

Other owner, market and experiment decisions retain their own scheduling and priority. Under adaptive cadence, work requires exploration enabled and shares the existing call and round ceilings, including protected capacity. Identical tasks for one firm are deduplicated for seven days within a policy version. Queued work expires after seven days. Changing the goal cancels queued assignments. Changing capacity reprices pending work.

## Human time

An optional `people` field in the local policy uses aliases for individuals or groups. Example for a policy with at least one owner hour follows.

```json
{
  "owner":{"minutes":60,"hourly":0,"opportunity":120},
  "lead":{"minutes":60,"hourly":60,"opportunity":0,"manager":"owner","review":30},
  "caller":{"minutes":240,"hourly":30,"opportunity":0,"manager":"lead","review":10}
}
```

Each pool has a cumulative minute allowance, paid USD per hour, and extra opportunity cost per hour. Use distinct capacity for each pool. Enter direct minutes only. Here 120 caller minutes also require 20 lead and 10 owner minutes. That costs $80 in wages and $20 in opportunity cost. Review time rounds up at each level. The owner defaults to the policy hours at zero price. An explicit owner allowance can tighten that ceiling. Whole-hour decisions share the same time supply. Actual minutes persist across policy versions. Increase the cumulative allowance to grant more time.

A labor request can include a `team` patch alongside its existing investment comparison. A pool row replaces the previous definition. A null row proposes removal. Managers must exist and cycles are invalid. The preview models the proposed capacity. Owner review, changed policy, logged time and measured benefit remain separate. Nothing here hires, terminates, schedules a person, contacts a customer or pays a bill.

```sh
python3 -m civ --db "$DB" policy "$POLICY" --reason "Increase supervised trial capacity after review"
python3 -m civ --db "$DB" log-time "$EVENT" caller 55 "Confirmed trial time"
```

Time entries are absolute totals for that event and pool. Corrections preserve earlier entries. Use `settle` once per actual receipt, including paid labor in actual costs. Logging time alone moves no cash. Use `release` to return unused outstanding capacity. Run `python3 -B -m unittest tests.test_portfolio` for isolated examples.
