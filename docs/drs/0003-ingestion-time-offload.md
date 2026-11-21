# DR-0003: Offload at ingestion; only Bash and MCP

Status: Accepted · 2026-11-21

**Context.** `PostToolUse.updatedToolOutput` replaces what Claude sees. For
built-in tools a value that doesn't match the tool's output schema is silently
ignored; MCP output isn't validated.

**Decision.** Offload `Bash` (documented shape: `stdout`, `stderr`,
`interrupted`, `isImage`; we copy the original dict and only replace
`stdout`/`stderr`) and `mcp__*`. Don't touch `Read`/`Grep`/`Glob`: their shapes
are undocumented, a mismatch fails silently, and Claude already controls their
size via `limit`/`offset`/`head_limit`. Rejected: rewriting Bash commands in
`PreToolUse` to `tee` into files: breaks pipes, exit codes, and interactive
commands.

**Stub.** Head 40 lines/2000 chars + marker with path, line count, char count +
tail 20 lines/1000 chars. Tail is kept because test runners and builds put the
verdict at the end. Threshold 8000 chars (≈2k tokens) via `CTX_OFFLOAD_CHARS`.
