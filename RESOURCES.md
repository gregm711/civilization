# Resource-aware operation

Keep the versioned runtime in Git. Give each owner a separate private directory with a mandate, an SQLite file, an inventory refresh program and a report. Point the program to credentials in their existing stores. Never commit the owner directory. A worker reads the aggregate snapshot through SQLite. Contact lists, raw provider responses, credential paths and operator-only assignments stay outside its prompt.

## Measure, authorize, reserve

An inventory entry has three different meanings.

* **Observed** is the latest measurement in the stated unit. A count of senders is a count, even if nobody can use them today.
* **Grant** is the owner's ceiling for concurrent simulated holds against that particular stock. It defaults to zero. Grant only genuinely available quantities. Usage counters, percentages, staff identities and historical activity are informative.
* **Free** equals the grant minus open reservations, floored at zero. Stale and missing readings supply zero. A settlement or release frees a paper hold. Actual consumption comes from a subsequent provider reading.

On refresh, publish a complete snapshot with one canonical name per pool. Two credentials pointing to one team must share a pool. Keep a stable name even if its key rotates. Record a failed source as unknown. Avoid adding together counts with different units or overlapping scopes. A change between comparable readings describes movement across the entire pool. It cannot establish which project consumed it. Reset changes suppress deltas.

## Run a local demonstration

The following creates an isolated paper ledger without contacting a provider. Reuse the same database flag with each command.

```sh
python3 -m civ --db .state/lab.sqlite policy examples/mandate.json
python3 - <<'PY'
from civ.inventory import publish
from civ.sources import row
from civ.store import Ledger
import time
r = row('research_credits', 50, 'credits remaining', limit=100, used=50)
r.update(stamp=int(time.time()), ttl=3600, grant=8)
publish(Ledger('.state/lab.sqlite'), [r])
PY
python3 -m civ --db .state/lab.sqlite queue examples/allocation.json
python3 -m civ --db .state/lab.sqlite inventory
python3 -m civ --db .state/lab.sqlite report .state/lab.html
```

The two options consume the same stock. Every single option is capped before the models see it. The combined reservation is checked again inside the transaction that commits the decision. The ledger rejects a changed inventory version and rechecks freshness at commit. Use `load FILE.json` for an array of aggregate records with timestamps in UTC seconds, a TTL in seconds and optional grants. Only load trusted, curated metadata. Text validation is not a secret scanner.

For a model round, use `once --subscriptions` with the same database flag. The stock grant has no effect on API access. Each database is an independent accounting boundary. Sharing an account across several ledgers requires one authoritative allocator.

## Read-only adapters

[The collectors](civ/sources.py) return a pair of aggregate rows and operator-only details. Call them from a private program. Supply a project classification function accepting a campaign ID and name and returning a safe, short project label. Keep inbox addresses and raw campaign names in a separate local report. A report containing these details is private even if it works offline.

| Source | What the collector measures |
| --- | --- |
| Instantly | Workspace upload slots and enrichment, active capped inboxes, live campaign membership, overlapping senders, campaign and per-inbox analytics across seven complete UTC dates |
| Apollo | [Team credit balances and reset windows](https://docs.apollo.io/reference/view-credit-usage-stats) by pool, without enriching anyone |
| HeyReach | Active campaign assignments, authentication and cooldown flags, configured invitations by sender |
| Quo and FullEnrich | Phone-line count and credit balance. Desk-specific restrictions belong in the owner's overlay. |
| Codex, Claude, Gemini, Grok | Window readings from enrolled profiles are shown separately under Subscriptions. See [usage and routing](SUBSCRIPTIONS.md). |
| GitHub and Supabase | Core request window and project status counts |

Instantly's daily ceiling uses a maximum flow from active capped mailboxes to the campaigns that reference them. Duplicate assignments cannot multiply capacity. It ignores delivery schedules, follow-ups, ramping, real demand, send health and permissions. Unmatched addresses contribute no verified capacity. A missing campaign cap or an unenumerated sender list makes the calculation unknown. Historical project attribution uses provider campaign analytics and local classification rules. Do not add inbox counts to campaign counts.

## Versioned evolution

Enable with `evolve on`. Outside a market program trial, each successful decision may select a method for the next one from [the allowed methods](civ/evolution.py). A change stores its parent, decision, rationale and timestamp. The next round evaluates the prior proposal as a hypothesis. The internal archive and direct outcomes persist across changes. A method can be useful without constituting proof of improvement.

* `evolve status` shows the current version.
* `evolve off` freezes it.
* `evolve rollback` moves back one parent and freezes automatic changes. History remains intact.
* `trial SOURCE TARGET` can still attach a specific proposal to a queued event.

[Market programs](UPGRADES.md) have a separate bounded deployment path. Changes to collectors, credentials, tool access, budgets and approval rules require separate review. Replay the fixtures and run `python3 -m unittest -q` before upgrading the base. Keep a private backup of the owner's directory. Refresh readings after recovery.
