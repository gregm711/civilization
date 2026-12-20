# Keeping capability estimates current

Each market round asks what newly feasible work a buyer might pay for. A founder can propose an ambitious business without seeing portfolio history. The steward has to consider a cheap test before dismissing it on capability grounds. Keep the questions separate.

* **What changed?** Cite a dated benchmark or report. Identify the old assumption it challenges. Notice saturation, falling costs and pressure from competitors.
* **What can we do now?** Identify a useful deliverable, the riskiest step and a test within existing limits.
* **What might become feasible in 6–18 months?** Record a conditional opportunity and a concrete observation that would change the decision. This horizon is a planning choice.
* **Will it pay?** Test buyer demand and delivery costs separately. Only owner-reported settlements affect collections.

For example, a jump in mathematical reasoning might suggest automated reconciliation of complex supplier quotes. A team can test whether its own model correctly handles hidden unit conversions on synthetic quotes today. Pricing, access to real quotes, liability and willingness to pay remain open questions. A better score alone never authorizes a purchase.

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
* [OpenAI](https://openai.com/news/rss.xml), [Anthropic](https://www.anthropic.com/news) and [Google DeepMind](https://deepmind.google/blog/rss.xml) publish company announcements.
* [METR](https://metr.org/feed.xml) and [Hugging Face Papers](https://huggingface.co/papers) supply evaluation research and recent papers. The collector reads metadata and short excerpts. It does not independently reproduce published results.

The report shows up to eight recent items per news source within 30 days. Prompts get the latest, a relevant release or benchmark headline if available, and a rotating additional item. The ledger retains distinct source snapshots for up to 180 days between cleanups, plus the evidence used for each decision.

## Reconsider ideas and test assumptions

A founder can add a `frontier` object containing `source`, `assumption`, `now`, `future` and `trigger`. Only source IDs present in that round qualify for the tracker. The dashboard shows the latest twelve linked bids, even when they lost. The other bidders and steward see the newest and a rotating older bid from the last 90, plus an additional one with a changed benchmark when available. They interpret the trigger. No condition automatically awards resources.

A winning venture can request a [bounded experiment](MARKET.md#what-happens-after-a-win) of kind `capability`. The steward supplies a forecast, a minimum useful percentage, a task and three to five synthetic cases with short answers. The first specialist sees the task and inputs without the separate key, forecast, portfolio or public feeds. Python compares answers ignoring case and whitespace, then records the score, gap in percentage points and configured model selector. A reviewer sees the key and is asked to challenge ambiguous or unrealistic cases. Additional specialists can critique the test.

Later rounds see up to four recent synthetic scores from plans created in the past 30 days, including the skill category. The independent entrant receives no firm names or previous task text in this summary. Other bidders can also see recent hypotheses and reviews. Selectors can be moving aliases. Small samples, correlated models, easy questions and faulty keys can all mislead. Use these results to design the next test. They do not prove production reliability or automatically change model routing, permissions or spending limits.

Run `python3 -m unittest tests.test_frontier -v` for offline checks.
