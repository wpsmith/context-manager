# context-manager

A Claude Code plugin that applies the `advanced-context-manager` methodology through hooks instead of an agent. Hooks run on every event regardless of how full the context is, so the methodology holds at turn 47, when the model would otherwise have forgotten it. It uses Python 3 stdlib only and makes no network calls.

| Version | What it does | Hook events |
|---|---|---|
| v1 | Offloads large `Bash`/MCP output to `.ctx/` and gives Claude head + tail + path. Defers to Claude Code's own saved copy above its ~30k inline ceiling. Logs every tool call. | PostToolUse, PostToolUseFailure |
| v2 | Hands the native compactor a fixed summary schema plus hook-recorded facts, archives each summary, and reloads `.ctx/state.md` after `/compact`, `/clear` or `--resume`. | PreCompact, PostCompact, SessionStart |
| v3 | Nudges once per band when context passes 60% (then 70%, …) or every 30 tool calls: checkpoint, delegate, or `/clear`. | UserPromptSubmit, PostToolUse |
| v4 | Degradation signals: notes identical repeated reads, flags 3 failures in a row, asks for a `state.md` refresh before stopping when it's stale. Adds `/context-manager:status`. | PreToolUse, PostToolUseFailure, Stop |

It never approves, denies or blocks anything (DR-0007).

## Use

```bash
claude --plugin-dir /path/to/context-manager            # one session
# or add it to a marketplace and: claude plugin install context-manager@<marketplace>
```

Commands: `/context-manager:checkpoint [note]` writes `.ctx/state.md`. `/context-manager:status` shows tool calls, offloads and the age of `state.md`.

A fresh context window without an agent: run `/context-manager:checkpoint`, then `/clear`. The state reloads automatically.

## Configuration (env vars)

| Variable | Default | Meaning |
|---|---|---|
| `CTX_HOOKS` | on | `0` turns everything off |
| `CTX_DISABLE` | none | comma list: `offload,compact,rehydrate,pressure,dedupe,failstreak,stopgate` |
| `CTX_OFFLOAD_CHARS` | 8000 | offload threshold |
| `CTX_WARN_PCT` | 60 | context % that triggers a nudge |
| `CTX_WINDOW_TOKENS` | 200k (1M for `[1m]` models) | window size override |
| `CTX_TOOL_CALLS` | 30 | tool calls per nudge band |
| `CTX_FAIL_STREAK` | 3 | consecutive failures before the warning |
| `CTX_STATE_STALE_CALLS` | 15 | calls since `state.md` before the Stop nudge |

## Storage

`<project>/.ctx/` contains its own `.gitignore` (`*`), so it's never committed. Layout: `state.md` (per project), `sessions/<id>/{ledger.jsonl, meta.json, facts.json, results/, compactions/}`.

## Limits

- One active task per project (`state.md` is shared). Use worktrees for parallel tasks.
- `Read`/`Grep`/`Glob` output isn't rewritten: their shapes are undocumented and a mismatch is silently ignored (DR-0003).
- Context % lags by one model call (DR-0008). macOS/Linux only (`fcntl`).
- Each hook call costs about 0.15 s (Python start-up).

## Tests

```bash
python3 -m unittest tests.test_ctx                    # 48 black-box unit tests, ~1 min
CTX_E2E=1 python3 -m unittest tests.test_e2e -v       # real `claude -p` against ../sandbox (spends tokens)
```

Docs: [spec](docs/specs/0001-context-manager.md) · [plans](docs/plans/) (with TDD logs) · [decision records](docs/drs/).
