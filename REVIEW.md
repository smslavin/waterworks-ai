# Review instructions

Use for every change before merge (`/code-review`, or any review pass). Tag each
finding with its pass.

## Passes

- **Bugs**: logic errors, broken edge cases, async/race issues (startup races between
  services, SSE ordering), regressions in multi-agent vs single-agent paths.
- **Safety**: anything on the actuation path (`control-mcp`, `chat-ui/control.py`,
  `chat-ui/tool_dispatch.py`). Can a tool run without a consumed grant? Does every new
  `@mcp.tool` declare `annotations=`? Does every new chat-ui route appear in
  `auth.py`'s gated or reviewed-open lists? Does anything write under `data/` or the
  real `audit.jsonl` from a test?
- **Plan compliance**: the diff matches `docs/plans/gh-<n>-*.md` for the issue the PR closes: files, order, proof.
  Unplanned files changed, or "Proof" items not demonstrated, are Important.
- **Boundaries**: framework logic added here that belongs in fieldworks-core;
  edits to anything under "Don't relitigate these" / "What not to touch" in CLAUDE.md;
  a CLAUDE.md statement this change made false.

## What Important means

Important: would break behavior, bypass the approval flow or auth gate, lose or corrupt
plant data or the audit chain, or contradict the accepted plan. Everything else,
including style and naming, is a Nit.

## Cap the nits

At most five nits; summarize the rest as a count.

## Do not report

`chat-ui/static/` (build output), `mcp-aggregator/server/` (submodule), lockfiles,
and anything black, bandit, eslint, oxlint or vue-tsc already enforce in CI.
