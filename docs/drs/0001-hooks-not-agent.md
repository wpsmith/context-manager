# DR-0001: Enforce the methodology with hooks, not an agent

Status: Accepted · 2026-11-21

**Context.** The `advanced-context-manager` agent gives good advice, but advice only
helps if the model remembers it at turn 47, which is exactly when it doesn't.

**Decision.** Implement the methodology as Claude Code hooks packaged in a plugin.
Hooks run on every event whatever the model's attention state.

**Consequences.** Hooks can't rewrite earlier turns, so "age old results into
references" becomes "never let large results in" (DR-0003). Semantic work
(summaries) is delegated to Claude Code's native compactor (DR-0004), not a
hook-spawned model.
