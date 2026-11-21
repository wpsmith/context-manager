# SPEC-0001: context-manager plugin

Status: Implemented (v1–v4) · Date: 2026-11-21

## Problem

Long Claude Code sessions (30+ tool calls) degrade: large tool outputs fill the
window, compaction loses decisions, and nothing notices when the model starts
repeating itself. The `advanced-context-manager` agent describes the remedy
(offload, schema summaries, fresh windows, degradation signals) but only as
advice. This plugin enforces that methodology at runtime with hooks, no agent.

## Constraints (from Claude Code hook docs, v2.1.330)

- Hooks cannot edit earlier turns. They act on input as it arrives (`PostToolUse
  updatedToolOutput`), at lifecycle edges (`PreCompact`, `PostCompact`,
  `SessionStart`), and by adding context (`additionalContext`).
- `updatedToolOutput` must match the tool's output shape for built-in tools or it
  is silently ignored. MCP output is not validated.
- `PreCompact` stdout (exit 0) becomes instructions for the compaction summary.
- `additionalContext` over 10,000 chars is spilled to a file by Claude Code.

## Storage layout (all versions)

```
<project>/.ctx/                       # project = $CLAUDE_PROJECT_DIR, else input cwd
├── .gitignore                        # "*": never committed
├── state.md                          # model-authored task state (per project)
├── errors.log                        # hook's own failures (fail-open)
└── sessions/<session_id>/
    ├── ledger.jsonl                  # one row per tool call + markers
    ├── meta.json                     # model, nudge bands, counters
    ├── facts.json                    # hook-derived facts (written at PreCompact)
    ├── results/NNN-<tool>.txt        # offloaded full outputs
    └── compactions/NNN.md            # native compaction summaries
```

## Requirements

### Cross-cutting

| ID | Requirement |
|---|---|
| CM-X1 | Store root is `$CLAUDE_PROJECT_DIR/.ctx`, falling back to input `cwd`. On first write it creates `.ctx/.gitignore` containing `*`. |
| CM-X2 | Fail-open: invalid input or any internal error exits 0 with no stdout and appends a line to `.ctx/errors.log` when a root can be resolved. |
| CM-X3 | `CTX_HOOKS=0` makes every event a no-op that writes nothing. |
| CM-X4 | `CTX_DISABLE` (comma list of `offload,compact,rehydrate,pressure,dedupe,failstreak,stopgate`) disables individual features. |
| CM-X5 | Hook runs for the same session are serialized by an exclusive `flock` on `sessions/<id>/.lock` so ledger sequence numbers are unique under parallel tool calls. |
| CM-X6 | The plugin never returns `permissionDecision`; it must not change what is or isn't allowed. |

### v1: Ledger and ingestion-time offload

| ID | Requirement |
|---|---|
| CM-1.1 | Every `PostToolUse` and `PostToolUseFailure` appends one ledger row `{n, ts, tool, h, chars, ok}`; `n` is 1-based and increases by one per tool call; `h` is a 12-hex hash of the tool input; `ok` is false for failures. File paths touched by `Edit`/`Write`/`NotebookEdit` are recorded as `file`. |
| CM-1.2 | A `Bash` result whose `stdout`+`stderr` exceeds `CTX_OFFLOAD_CHARS` (default 8000) is written in full to `results/NNN-bash.txt`. The hook returns `updatedToolOutput` with the same keys as the original, with `stdout` replaced by head (≤40 lines, ≤2000 chars) + an omission marker naming the file path, line count and char count + tail (≤20 lines, ≤1000 chars), and `stderr` reduced to its tail (≤20 lines, ≤1000 chars). The ledger row carries `ref`. If the response has `persistedOutputPath` (Claude Code already saved the full output; DR-0011), no copy is written, `ref` is that path, and the tail, line count and char count come from the persisted file. |
| CM-1.3 | An `mcp__*` result whose serialized size exceeds `CTX_OFFLOAD_CHARS` is offloaded to `results/NNN-<tool-suffix>.txt`. The replacement keeps the response's type: a string becomes a stub string; a list of content blocks becomes a one-element `[{"type":"text","text":stub}]`; anything else becomes a stub string. |
| CM-1.4 | Results at or under the threshold, and tools other than `Bash`/`mcp__*`, produce no `updatedToolOutput`. |

### v2: Compaction lifecycle and rehydration

| ID | Requirement |
|---|---|
| CM-2.1 | `PreCompact` writes `facts.json` `{tool_calls, calls_since_compact, failures, files_modified, offloaded}` derived only from the ledger (`offloaded` = last 20 refs). |
| CM-2.2 | `PreCompact` prints compaction instructions to stdout: the summary schema (Objective, Key decisions, Current state, Blockers, Next steps, Files modified), the facts, the results directory, and an instruction to cite offloaded paths instead of inlining them. Output ≤ 10,000 chars. |
| CM-2.3 | `PreCompact` appends a `{"event":"compact"}` marker to the ledger; counters "since compact" and the dedupe window restart after it, and nudge bands reset. |
| CM-2.4 | `PostCompact` saves `compact_summary` to `compactions/NNN.md`. |
| CM-2.5 | `SessionStart` with `source` `compact`, `clear` or `resume` injects `additionalContext` containing `state.md` (capped at 6000 chars with a pointer to the full file) and a retrieval hint (grep `.ctx/` before re-fetching). For `clear`/`resume` only, if `state.md` is absent, the newest `compactions/*.md` across all sessions is injected instead. With neither, nothing is emitted. |
| CM-2.6 | `SessionStart` with `source` `startup` or `fork` emits only a one-line pointer to `state.md` and its age when it exists, else nothing. It records `model` in `meta.json`. |

### v3: Context pressure nudges

| ID | Requirement |
|---|---|
| CM-3.1 | Context tokens = `input_tokens + cache_read_input_tokens + cache_creation_input_tokens` of the last transcript entry carrying `message.usage` (reading only the transcript tail). |
| CM-3.2 | Window = `CTX_WINDOW_TOKENS` if set, else 1,000,000 when the recorded model id contains `[1m]`, else 200,000. |
| CM-3.3 | On `UserPromptSubmit` and `PostToolUse`, if usage ≥ `CTX_WARN_PCT` (default 60) % or tool calls since compact ≥ `CTX_TOOL_CALLS` (default 30), emit `additionalContext` naming the trigger and the three remedies: update `.ctx/state.md`, delegate independent subtasks to a subagent, or ask the user to `/clear` (state rehydrates). |
| CM-3.4 | Each nudge fires once per band: percent bands of 10 points; call bands of `CTX_TOOL_CALLS`. Bands reset at compaction. |

### v4: Degradation signals

| ID | Requirement |
|---|---|
| CM-4.1 | `PreToolUse` for a read-only tool (`Read`, `Grep`, `Glob`, `WebFetch`, `WebSearch`, or `mcp__*` whose final segment contains get/search/list/fetch/read/query) whose tool+input hash already appears in the ledger after the last mutation (`Edit`, `Write`, `NotebookEdit`, `Bash`) or compact marker emits `additionalContext` naming the earlier call number and its `ref` if any. It never denies. |
| CM-4.2 | On the `CTX_FAIL_STREAK`-th (default 3) consecutive failed call, `PostToolUseFailure` emits `additionalContext` telling Claude to stop retrying, re-read `.ctx/state.md`, and change approach. It fires once per streak. |
| CM-4.3 | `Stop` with `stop_hook_active` false, when ≥ `CTX_STATE_STALE_CALLS` (default 15) tool calls have happened since `state.md` was last modified (or ever, if absent) and no stop nudge was issued at the current call count, emits `hookSpecificOutput.additionalContext` asking Claude to update `state.md` using the schema. |
| CM-4.4 | `ctx.py status` prints the session count, total tool calls, offloaded count, bytes kept out of context, and `state.md` age for the project. |

## Acceptance

- Every requirement has at least one unit test in `tests/test_ctx.py` named with
  its ID and seen failing before implementation.
- An opt-in end-to-end test (`CTX_E2E=1`) runs real `claude -p` with
  `--plugin-dir` against `../sandbox` and observes offload and rehydration.

## Removal plan (Bitter Lesson)

Each feature is independently disabled by `CTX_DISABLE`. As native compaction and
long-context quality improve, remove in this order: `stopgate`, `pressure`,
`dedupe`, `failstreak`, `rehydrate`, `compact`. Keep `offload` and the ledger
longest: they're cheap and useful for audits.
