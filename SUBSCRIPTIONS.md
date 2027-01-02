# Multiple subscriptions

An [owner budget](CADENCE.md) can impose a common reserve and measured draw threshold across subscription windows. It also caps total attempts across all profiles in the ledger. An enabled profile with a missing reading holds its shared pool under an owner budget.

Each database has a private sidecar configuration. For `life.sqlite` use `life.subscriptions.json` beside it. Keep both files outside Git. Start with [the single-account example](examples/profiles.json). Without a profile file, standalone calls discover a model on the signed-in CLI. Enroll profiles for version-aware routing and quotas. Once enrolled, deleting its configuration stops dispatch.

## Grok 5

Sign in with `grok login` and run `python3 -m civ doctor grok` to check the default login. For the local ledger, append `{"alias":"grok1","provider":"grok"}` to the private profile array and refresh subscriptions. For the library, pass `"grok"` as the provider to [Subscription](ENGINE.md#connect-real-models).

The adapter reads `grok models` and selects the exact `grok-5` entry when available, otherwise `grok-5-beta`. It rejects other models, incomplete responses and extra model calls. The prompt goes to a fresh single-turn CLI session over standard input with built-in tools, subagents, web search and cross-session memory disabled. No Grok API key is required. The CLI may retain local session records.

With Grok enabled, a council rotates three roles across the ready providers. The chair makes the final decision, keeping the total at four calls. The market can assign work to any eligible profile. Existing ledgers without Grok and recorded arena comparisons keep the original provider set.

## Monitor

From the runtime repository, substitute the real path to your ledger.

```sh
DB=/path/to/life.sqlite
python3 -m civ --db "$DB" subscriptions refresh
python3 -m civ --db "$DB" subscriptions show
python3 -m civ --db "$DB" report .state/current.html
```

Open the **Subscriptions** tab. Each profile shows an observation time, reset times when supplied, percentage remaining, margin to reserve, local attempts and restrictions. Readings expire after 15 minutes. Reset windows also expire when the recorded reset time arrives. A static HTML snapshot needs a refresh to display new data.

The scheduler checks before work is due. It reuses recent observations for up to two minutes if there have been no attempts since that reading. The Life wrapper also requests a fresh reading after an attempted round. CLI checks can take a minute. Running `show` only reads SQLite. The separate arena experiment and login-only `doctor` use the original default CLI sessions, outside the subscription scheduler.

| Provider | Usage source | Dispatch constraint |
| --- | --- | --- |
| Codex | Local app server account and rate-limit reads | Uses provider durations for primary and secondary windows, individual limit if present and service restrictions |
| Claude Code | First-party subscription status and the local `/usage` command | Applies general and Opus windows to the current Opus selector. Other model windows remain visible. A meter result must report zero turns and zero cost |
| Grok CLI | `grok whoami --format json` and `grok usage --json` | Checks the weekly included allowance and reset. Rechecks the reserve before ledger dispatch. Paid overages add no capacity. |
| AGY | Google OAuth login status and `agy usage --json` | Uses both Gemini weekly and five-hour buckets. The separate Claude and GPT group does not add credit to either native subscription |

The meter targets the shipped model selectors. Revisit which windows apply if changing model families. Provider percentages include other work and can change between checks. Deltas compare the same window and reset instant. A change is measured in percentage points and can include replenishment or usage elsewhere. Provider quota provides no conversion to tokens, calls, cost or profit. Local attempts are precharged in SQLite and count even if a command fails. The local count excludes monitoring. Older calls without an account label stay unattributed.

## Model upgrades

Each subscription refresh resolves a model separately for every enabled profile. The next eligible round uses that reading. Refreshes do not install CLI software or start model turns. The watcher remains subject to its existing pause and budget rules. To inspect the selections locally, use `subscriptions show` or `access`. An explicit `subscriptions refresh` checks the providers even while paused.

* **Codex** reads the account's visible [model list](https://developers.openai.com/codex/app-server/). It follows a listed upgrade of the provider default when eligible, otherwise the eligible default. It excludes known lightweight variants.
* **Claude Code** runs the local `/usage` check with [the Opus alias](https://code.claude.com/docs/en/model-config) and reads the concrete Opus ID from initialization. The check requires zero turns and zero cost. Calls use that ID. If Claude reports model usage and the requested model is absent, the call fails without an automatic retry.
* **Antigravity** reads `agy models` and takes the first eligible native Gemini High entry. [The picker](https://antigravity.google/docs/models/) currently puts Neon first on eligible plans. Order is a heuristic. Other providers, orchestrators and known lightweight variants are excluded.

The CLI catalog determines availability. A public benchmark cannot grant access or change a model selector. A recommendation can lag a release or change in either direction. A missing or unreadable selection holds the profile until a valid refresh. A change in provider naming or access may require updating the integration. Changing the CLI binary remains a separate operator action.

The ledger preserves the resolved ID at dispatch and any model IDs reported by Claude or Grok on successful calls. It cannot verify the provider's underlying weights. The allocator tracks outcomes by resolved ID and task. Two accounts on different versions retain their own attribution, including when one round uses both. A new version inherits the shared research and decision history and starts with a fresh performance estimate. A refresh does not reset consumption, move capacity between subscriptions or relax personal reserves. The model selector and reasoning effort are distinct. Existing effort settings remain in effect.

## Add independently authorized sessions

Use a distinct alias per profile. Each additional profile needs its own signed-in CLI context. The example below shows multiple profiles. Add more entries in the same array. Use only accounts and automation your provider and organization permit. Check that each session is on the intended subscription with the intended overage settings. Do not put passwords, tokens or email addresses in this file.

```json
[
  {"alias":"codex1","provider":"codex"},
  {"alias":"codex2","provider":"codex","directory":"~/.civilization/codex2","reserve":15},
  {"alias":"claude1","provider":"claude"},
  {"alias":"claude2","provider":"claude","directory":"~/.civilization/claude2","daily_calls":4},
  {"alias":"agy1","provider":"gemini"},
  {"alias":"agy2","provider":"gemini","directory":"~/.civilization/agy2"},
  {"alias":"grok1","provider":"grok"}
]
```

| Directory controls | Corresponding login command after creating a private directory |
| --- | --- |
| Codex CLI home | `CODEX_HOME="$HOME/.civilization/codex2" codex login` |
| Claude Code configuration | `CLAUDE_CONFIG_DIR="$HOME/.civilization/claude2" claude auth login` |
| Grok CLI home | `GROK_HOME="$HOME/.civilization/grok2" grok login` |
| AGY user home | `HOME="$HOME/.civilization/agy2" env -u XDG_CONFIG_HOME agy login` |

Use absolute paths or paths starting with `~/`. With no directory the existing default CLI context is used. Profile paths are machine-local. AGY uses an embedded server for alternate homes. An isolated directory alone does not guarantee an independent subscription or an isolated operating system user. The CLI may also use system credentials. Check the subscription report after refreshing and confirm that the second account registers independently. Never copy credential files.

The first successful reading pins the provider identity to a private keyed digest in that ledger. Identity is checked again before each dispatch. An unexpected login change blocks the profile. Keep aliases stable. Use a fresh alias for a replacement subscription. Set `enabled` to false for retired profiles. An alias unexpectedly pointing to an already active account cannot add another pool.

## Shared pools and allocation

Set the same `pool` value on profiles sharing one quota within a provider. With different authorized accounts, a common organization or family quota may be invisible to the CLI. Operators must declare shared pools in that case. A pool defaults to its alias. The scheduler respects the lowest observed applicable headroom and strictest configured daily call cap across active members of each shared pool. Unknown login state or unverifiable output excludes the affected profile.

* `reserve` is a percentage remaining threshold from 0 to 100. At or below this value the profile is held. The default is 0. A single model call may cross the threshold.
* `daily_calls` in a profile is an optional additional UTC-day ceiling on the pool. The mandate's existing daily budget and per-provider limit still apply. Adding subscriptions never raises them.
* The exchange and follow-up labs can assign different accounts of one provider to separate calls. Each assignment stays pinned. Manual councils and model comparisons retain one profile per provider.
* The exchange may fall back to one call. When even that cannot fit, work stays queued. A failed attempt after dispatch requires operator review and retry. No automatic retry on another login is made.

The routing unit remains a provider seat. Additional subscriptions increase the set of eligible accounts. They do not change the number of participants or the four-call protocol. The ledger does not coordinate separate machines, separate databases or interactive use of those accounts. Use one ledger as the allocator for its profiles.
