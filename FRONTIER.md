# Optional public signals

Frontier gives agents dated observations they can use, challenge, or ignore. The owner sets the objective and limits. A change in a benchmark or adoption survey creates no task, scoring bonus, new permission, or spending authority. A hypothesis can point in either direction, and no forecast horizon is required.

## Read the evidence

Frontier is opt-in per ledger. Use an initialized ledger with an owner policy. Replace `$DB` with its path. The dashboard opens on this tab with the fragment `#frontier`.

```sh
python3 -m civ --db "$DB" frontier on
python3 -m civ --db "$DB" frontier show
python3 -m civ --db "$DB" frontier refresh
python3 -m civ --db "$DB" frontier off
```

The [adaptive watcher](CADENCE.md) checks due sources every six hours while awake. Failed sources retry after an hour. The last successful data remains usable for up to 48 hours. A pause stops new fetches. Turning Frontier off stops checks and omits the packet from subsequent rounds, preserving historical decisions. A refresh by itself spends zero model calls and schedules zero rounds. Additional prompt text consumes context and can increase subscription usage.

The collector reads fixed public endpoints with `/usr/bin/curl`. It sends no portfolio data, cookies from a browser, prompts or subscription credentials. It parses data without executing page scripts or following links. Dashboard links open only on click. Treat every headline, excerpt and benchmark as an untrusted claim. A successful fetch verifies availability only. Sites can change format or publish misleading results.

* [Singularity Index](https://singularity-index.org/) supplies AI evaluation series. The packet includes monthly values and a comparison up to three observations back. It excludes historical series and observations older than the month containing the 120-day cutoff. Different systems, tools and budgets can set each record.
* [Diffusion Index](https://benalibrown.com/diffusion/) supplies [published data](https://benalibrown.com/diffusion/data.json). Packets include the publisher’s four composite growth series relative to January 2023 and up to three underlying series rotating daily across the list of recent observations. The age windows are 120 days for monthly and composite series, 180 days for quarterly series and 540 days for annual series, at month precision. Every valid series is searchable through the existing archive, including older observations. Try `python3 -m civ --db "$DB" research "construction firms"`. The archive stores the latest and a prior reading from each refresh, with units, dates and source. The collector omits editorial commentary and future projections. The [method](https://benalibrown.com/diffusion/method) describes differences in coverage, scaling and survey timing. The runtime does not calculate or optimize a gap between indexes.
* [OpenAI](https://openai.com/news/rss.xml), [Anthropic](https://www.anthropic.com/news) and [Google DeepMind](https://deepmind.google/blog/rss.xml) publish company announcements.
* [METR](https://metr.org/feed.xml) and [Hugging Face Papers](https://huggingface.co/papers) supply evaluation research and recent papers. The collector reads metadata and short excerpts. It does not independently reproduce published results.

The report shows up to eight recent items per news source within 30 days. Prompts get the latest, a relevant release or benchmark headline if available, and a rotating additional item. The ledger retains distinct source snapshots for up to 180 days between cleanups, plus the evidence used for each decision.

## Reconsider ideas and test assumptions

A founder can add a `frontier` object containing `source`, `assumption`, `now`, `future` and `trigger`. Only source IDs present in that round qualify for the tracker. The dashboard shows the latest twelve linked bids, even when they lost. The other bidders and steward see the newest and a rotating older bid from the last 90, plus an additional one with a changed observation in the packet when available. They interpret the trigger. No condition automatically awards resources.

A winning venture can request a [bounded experiment](MARKET.md#what-happens-after-a-win) of kind `capability`. The steward supplies a forecast, a minimum useful percentage, a task and three to five synthetic cases with short answers. The first specialist sees the task and inputs without the separate key, forecast, portfolio or public feeds. Python compares answers ignoring case and whitespace, then records the score, gap in percentage points and configured model selector. A reviewer sees the key and is asked to challenge ambiguous or unrealistic cases. Additional specialists can critique the test.

Later rounds see up to four recent synthetic scores from plans created in the past 30 days, including the skill category. The independent entrant receives no firm names or previous task text in this summary. Other bidders can also see recent hypotheses and reviews. Selectors can be moving aliases. Small samples, correlated models, easy questions and faulty keys can all mislead. Use these results to design the next test. They do not prove production reliability or automatically change model routing, permissions or spending limits.

Run `python3 -m unittest tests.test_frontier -v` for offline checks.
