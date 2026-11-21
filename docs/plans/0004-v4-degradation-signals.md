# PLAN-0004: v4 – degradation signals and status

Spec: CM-4.1..4.4, CM-X6 · DRs: 0007, 0009

## Steps
1. CM-4.1 repeat detection for read-only tools; reset on mutation/compact; never deny.
2. CM-4.2 failure streak once per streak.
3. CM-4.3 Stop gate honoring `stop_hook_active` and once-per-count.
4. CM-4.4 `ctx.py status` + `commands/status.md`.
5. E2E (`CTX_E2E=1`) against `../sandbox` with real `claude -p`.

## TDD log
- **Slice 6 (4.1–4.4).** RED (3 FAIL, 3 ERROR) → GREEN. Mutants killed:
  ignoring the `dedupe` toggle, ignoring the `failstreak` toggle, ignoring
  `stop_hook_active`, not resetting the dedupe window on mutation.
- **Status cwd fallback.** Found in review: `!` commands in plugin markdown
  don't get `CLAUDE_PROJECT_DIR`. A new test was RED → GREEN (falls back to the
  process cwd).
- **E2E #1 (offload + resume).** RED against an empty plugin (no ledger). The
  first real run **failed**: Claude Code had already persisted the 342 KB
  output and handed the hook only the first ~30k chars, so the stub's "tail"
  was line 535 of 6000. This led to DR-0011, a spec update to CM-1.2, a new unit
  test (RED → GREEN), and a refactor while green. The E2E now covers both bands
  and passes: the model reports the true last timestamp, and `--resume` loads
  `state.md`.
- **E2E #2 (compaction).** RED with the PreCompact handler removed (the native
  default 9-section summary has no `## Objective`) → GREEN with it: the native
  compactor emits exactly our six sections and `PostCompact` archives them.
