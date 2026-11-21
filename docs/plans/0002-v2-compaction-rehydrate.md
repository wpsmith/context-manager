# PLAN-0002: v2 – compaction lifecycle and rehydration

Spec: CM-2.1..2.6 · DRs: 0004, 0005, 0006

## Steps
1. CM-2.1 `facts.json` from ledger at PreCompact.
2. CM-2.2 PreCompact stdout = schema + facts + results dir (≤10k).
3. CM-2.3 compact marker; "since compact" counters restart.
4. CM-2.4 PostCompact archives `compact_summary`.
5. CM-2.5 SessionStart compact/clear/resume rehydrate (+ cap, + fallback).
6. CM-2.6 SessionStart startup/fork pointer; records model.
7. `commands/checkpoint.md` slash command (writes state.md in schema).

## TDD log
- **Slice 4 (2.1–2.6).** RED (5 FAIL, 3 ERROR) → GREEN except CM-2.6: the
  pointer said "just now", which isn't an age as the spec requires. The
  implementation was changed to "<1m ago"; the test was left as written.
- **Checkpoint command.** RED (file missing) → GREEN. The test compares the
  command's headings with the headings PreCompact actually emits, so schema
  drift between the two fails CI.
- **E2E.** See PLAN-0004: `/compact` in `-p` mode through the plugin produced a
  summary in our schema, citing offloaded paths and hook facts. The same run
  with PreCompact disabled produced the default format.
