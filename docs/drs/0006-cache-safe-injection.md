# DR-0006: Where injected context goes (prompt-cache safety)

Status: Accepted · 2026-11-21

**Decision.**
- `SessionStart(startup|fork)`: one-line pointer only, never the full state.
  This text precedes the whole conversation, so it should be small and rarely
  change.
- `SessionStart(compact|clear|resume)`: full `state.md`. The cache is already
  invalidated at these points, so this costs nothing extra in cache terms.
- Turn-varying signals (pressure, repeats, failures) only via
  `UserPromptSubmit`/`PreToolUse`/`PostToolUse`/`Stop` `additionalContext`,
  which is appended at the end and leaves the cached prefix intact.
- Injected state capped at 6000 chars, below Claude Code's 10,000-char spill
  threshold.
