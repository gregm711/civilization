# Market self-improvement

A bidder or steward can write a new program and compete with the running version. Programs live in the private ledger. The public interface here is the source language, evaluator and host. Each round gets an isolated copy of its selected programs. Copying the programs duplicates neither provider calls nor account access.

## Owner controls

Run these from the repository with `DB` set to the path of an initialized ledger. New ledgers start with upgrades off. The market must be enabled for programs to run.

```sh
python3 -m civ --db "$DB" upgrades status
python3 -m civ --db "$DB" upgrades on
python3 -m civ --db "$DB" upgrades freeze
python3 -m civ --db "$DB" upgrades rollback
python3 -m civ --db "$DB" upgrades off
```

These are separate actions. Freeze discards the challenger, keeps deployed programs under monitoring and stops new trials. Rollback discards the challenger if present, otherwise restores the most recent deployed program's parent, then freezes new trials. Off bypasses all programs and discards pending trials. Turning it back on restores eligible deployed versions. Use `pause` for an immediate stop, including invalidating any in-flight decision. Program controls require an idle worker. Already charged calls remain charged.

The Evolution tab shows programs, parent versions, authors, simulated scores, trial results and recent transitions. Decisions shows which programs changed choices. The separate `evolve` control governs the five preset review methods. Automatic method switching waits during a program trial to reduce confounding.

## What can change

| Module | Choices | Limits |
| --- | --- | --- |
| workflow | Replace the auction with a [task graph](INSTITUTIONS.md) or return to the auction | Bounded calls, typed outputs and atomic reservations. |
| team | Assign agents to the four market roles | The host filters for healthy providers and owner limits before scoring. |
| sharing | Let the third bidder receive neither, either or both current offers and needs | The founder stays blind. Only short excerpts pass between bidders. Four calls per market round. |
| stock | Rank explicitly interchangeable resources | Required grants stay required. Only feasible paper substitutes enter the comparison. |
| ventures | Reorder the first eight venture listings | The tail rotates. Proven leads, new evidence and open entry retain their access. |
| memory | Rank older relevant work for reuse | Recent history stays intact. Only eligible matches enter the comparison. |

The clock, credentials, owner policy, quotas, access, commitments, settlement records, evaluator and rollback logic stay in the host. Broader changes can be submitted as inert software drafts with an acceptance test for owner review. The runtime never installs packages, runs draft Python, modifies the Git checkout or deploys arbitrary patches. Model changes continue to use the separate [comparison process](MARKET.md#compare-a-candidate-model).

## How a rule competes

For example, a bidder might prefer evidence of settlement over keyword overlap alone.

```json
{
  "upgrade": {
    "module": "memory",
    "source": "match + .4 * settled + .2 * cited",
    "hypothesis": "Test whether retrieving more prior settlements helps later decisions use commercial evidence."
  }
}
```

For the five ranking modules the source is a short arithmetic expression over numeric features, including the original score `base`. The interpreter accepts addition, subtraction, multiplication, unary minus, parentheses, two-argument min and max, and one-argument abs. It bounds source length, syntax tree size and numeric constants. It never passes source to a Python evaluator. See [the interpreter and features](civ/rules.py) and [deployment controller](civ/upgrades.py).

1. **Fork.** Record the candidate, proposer, event, hypothesis, incumbent program and parent version. Invalid proposals have no authority. Identical proposals against the same parent are suppressed for 30 days.
2. **Compare.** A workflow receives a dry run with synthetic replies. For ranking programs reuse the same random seed across competitors in a round. Each pair sees 288 identical synthetic choices across three noise levels. The protected scorer estimates usefulness from module-specific evidence such as scarcity, quality and diversity. Simulated scores are points on a 100-point scale. Require at least 12 changed choices, one point of average gain, no losing block and a positive gain after subtracting two standard errors. Only the strongest qualifying discounted result enters trial.
3. **Try.** Score parent and candidate against the same feasible inputs. Alternate which one acts when their choices differ, starting with the parent. End after six differing decisions, twelve market rounds or fourteen days checked on the next market claim. Identical choices supply no evidence of improvement.
4. **Promote.** Ranking programs must first pass the existing comparison of projected gain, valid bids, independent citations and model time. Every challenger, including a workflow, must then have independent settlements for all six changed decisions. While waiting, the incumbent acts. The challenger must earn positive aggregate net, beat the incumbent's total, win at least two of three pairs and match or beat net per call. Missing observations never count as wins. The owner can freeze trials, roll back or disable upgrades.
5. **Monitor.** A projected drop over five points blocks that change immediately. Revert on a blocked comparison, an affected failed round, fewer than two valid bids after intervention, an average drop over one point across three changed decisions, or two linked negative settlements. Parent versions remain recoverable. Late losses can prevent restoring an older version.

These thresholds are starting assumptions. The simulated outcomes are noisy versions of a hand-written preference score. The ranking screen also uses that score and measures bid validity, citations and elapsed model time on different tasks. This is a small observational test. It can favor the evaluator's assumptions and cannot establish incremental profit. The outcome check uses operator-reported net. Sequential assignments share history and vary in difficulty. A passing result does not establish causation. Two negative settlements are a conservative stop signal with uncertain attribution. Check actual business results separately.

## Reproduce the checks

`python3 -m unittest tests.test_upgrades -v` runs offline with simulated model replies. The sharing example proposes a new collaboration rule, alternates it against the original, checks actual prompt visibility and call count, then injects two negative settlements to verify reversion. The tests also cover rejected programs, insufficient observations, failed rounds, parent restoration, quota enforcement and inert software drafts.
