# DR-0007: Nudge, never block or approve

Status: Accepted · 2026-11-21

**Context.** Hooks can deny tool calls, block stopping, and approve permissions.

**Decision.**
- Never return `permissionDecision` (CM-X6). An `allow` would bypass the user's
  permission prompts. A context tool has no business changing security.
- Repeat detection (CM-4.1) adds a note instead of denying. Repeats are often
  legitimate (the earlier result was cleared by native micro-compaction, or
  the user changed a file outside Claude).
- Stop gate (CM-4.3) uses `additionalContext`, not `decision: "block"`: it's
  guidance, and the docs route it through the same loop protections without a
  hook-error notification. It respects `stop_hook_active` and fires at most once
  per call count.
- Every nudge fires once per band/streak (CM-3.4, CM-4.2) so it never spams.
