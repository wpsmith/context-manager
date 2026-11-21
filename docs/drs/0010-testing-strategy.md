# DR-0010: Testing strategy

Status: Accepted · 2026-11-21

**Decision.**
- Unit tests drive `hooks/ctx.py` exactly as Claude Code does: a subprocess
  with JSON on stdin and env vars, asserting on stdout JSON and files written.
  No mocks and no imports of internals, so the tests survive refactors.
  Stdlib `unittest`, no install.
- End-to-end: the real dependency is Claude Code itself (no container image
  applies). `tests/test_e2e.py` runs `claude -p --plugin-dir` against the
  sandbox and is opt-in (`CTX_E2E=1`) because it spends tokens.
