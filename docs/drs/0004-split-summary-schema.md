# DR-0004: Split the summary: hook-derived facts and model-authored state

Status: Accepted · 2026-11-21

**Context.** The agent's Stage-3 summary has factual fields (files modified,
tool counts, errors) and judgement fields (objective, decisions, blockers). A
hook can compute the first without a model; the second needs one. Spawning
`claude -p` inside a hook is slow, costs tokens, and brings the agent back.

**Decision.**
- Facts: computed from the ledger into `facts.json` at `PreCompact`.
- Judgement: two sources. (1) `PreCompact` stdout becomes the native
  compactor's instructions, so we hand it the schema plus the facts and the
  native summary comes out in our schema at zero extra cost. `PostCompact`
  archives it. (2) `.ctx/state.md`, written by Claude when nudged (DR-0007) or
  via `/context-manager:checkpoint`.
- `state.md` is the source of truth when present; archived compaction
  summaries are the fallback.
