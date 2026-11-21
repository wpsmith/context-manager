# PLAN-0001: v1 – ledger and ingestion-time offload

Spec: SPEC-0001 CM-X1..X6, CM-1.1..1.4 · DRs: 0002, 0003, 0005, 0010

## Steps (red → green per slice)
1. Test harness `tests/helpers.py`: runs `hooks/ctx.py` as a subprocess with JSON stdin.
2. CM-X3 kill switch → CM-X2 fail-open → CM-X1 store root + `.gitignore`.
3. CM-1.1 ledger row per Post/PostFailure; sequence numbers; `file` for edits.
4. CM-1.2 Bash offload (shape preserved, head/tail, marker, ref).
5. CM-1.3 MCP offload by response type.
6. CM-1.4 no rewrite under threshold / for other tools.
7. CM-X5 parallel runs produce unique `n`.
8. CM-X4 `CTX_DISABLE=offload`.
9. Plugin wiring: `.claude-plugin/plugin.json`, `hooks/hooks.json`, `claude plugin validate`.

## TDD log
- **Slice 1 (X1–X3).** RED against a missing file, then against an empty stub
  (3 failing). X3 and X2-invalid-JSON pass on a no-op stub, so they were
  mutation-checked after behavior existed: removing either guard fails its test.
  GREEN.
- **Slice 2 (1.1, X5).** RED exposed a **test-harness bug**: a helper named
  `fail` shadowed `TestCase.fail`, so `assertEqual` failures on lists were
  silently swallowed. Renamed to `failed_call`. Now RED for real (2 FAIL,
  2 ERROR) → GREEN.
  The parallel-process race test passed even with the lock removed (process
  start-up staggers too much to race). Replaced it with a deterministic test:
  the test holds `.lock`, so the hook must block. That test fails without the
  lock. Spec CM-X5 updated to name the lock file.
- **Slice 3 (1.2–1.4, X4).** RED (3 FAIL, 2 ERROR) → GREEN. X4 mutation
  (ignore `CTX_DISABLE`) fails its test.
- **Wiring.** RED (no hooks.json; validate fails) → GREEN. `claude plugin
  validate` passes; directory-only warnings (LICENSE, author) left on purpose:
  internal plugin, no personal data in the manifest. `network.hosts: []`
  declares no network access.
