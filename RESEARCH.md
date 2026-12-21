# On-demand business research

A private ledger can point Codex at the records behind each business. No crawler, embedding store or copy of Git history is required. The existing market compares the current business with redesigned offers, distribution and delivery, and with starting something new. A decision confers no authority to execute.

## Scope

For a ledger named `example.sqlite`, configure `example.research.json` beside it. Keep it private to the local user (mode 0600) and outside version control. The goal must exactly match the current policy. Changing the goal disables the reader until the operator rebinds its scope. Remove the file to disable future calls. Stop active workers separately if immediate revocation is needed.

```json
{
  "goal": "The current owner objective including permission for business research",
  "repos": {
    "product": {"root": "/absolute/path/to/project/web", "where": "project/web"}
  },
  "mailboxes": {"work": "connector-link-id"},
  "granola": true,
  "instantly": true,
  "phones": "/absolute/path/to/owner-managed-credentials.env"
}
```

Every source is optional. Use only trusted project trees and narrow roots. The phone settings file supplies QUO_API_KEY, AIRCALL_API_ID and AIRCALL_API_TOKEN to the local reader. Gmail, Granola and Instantly use the installed Codex apps through an ephemeral local app-server thread with an explicit list of read methods. Reading invokes no model turn. The operator's app connections, plan and local CLI must support the requested methods. The Codex CLI and Git must be available on PATH. Inspect the alias catalog with `python3 -m civ --db example.sqlite access`. It shows configured locations. Check the actual tool response for availability.

## How an agent uses it

A portfolio-aware Codex market or workflow call receives a scoped [MCP server](https://developers.openai.com/codex/mcp). Start with `inspect_source(op="catalog")`. To look up a specific change, use `op="history", source="product", path="HANDOFF.md"` and then `op="file"` with the same path and an optional commit hash in `rev`. Use `find` for filenames and `grep` for literal text. Reads cover selected source and documentation formats, local changes, untracked files visible to Git and prior committed versions. Hidden paths, ignored untracked files, symlinks, large files and paths outside the chosen tree are excluded.

Use Gmail and Instantly for specific conversations, Granola for meetings, and the phone APIs for calls, transcripts and Quo texts. Lookups are bounded samples. Check timestamps and ask for missing evidence if the source is incomplete, inaccessible or rate limited. A maximum of 16 requests per worker and the normal worker timeout apply. Lookups do not add model calls. The independent market entrant, lab controls and other providers do not receive this tool. They can ask for findings in the shared notebook.

## Data boundary

Only configure sources appropriate to the model and workspace. Excerpts enter that Codex session and may contain personal or commercial information. Pattern filters remove common contact and credential formats but cannot guarantee anonymity. Source text is untrusted evidence. Workers must report dated, non-identifying findings only. The ledger stores the worker's answer and call accounting. The reader does not save a local mailbox, transcript or repository index. Normal application logs and provider retention policies still apply. Keep names, access settings, business records and personal data out of commits.

The reader offers no arbitrary command, URL, write, send or purchase operation. The worker disables the general shell, web search, apps and plugins in the research call and uses a dedicated read-only service. Git reads use literal paths. Credential files and connection IDs stay in the private service. A host with access to your account is trusted infrastructure.
