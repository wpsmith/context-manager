---
description: Save the current task state to .ctx/state.md so it survives /clear and compaction
argument-hint: "[optional note to include]"
---

Write (overwrite) `.ctx/state.md` at the project root with the current task state. Use exactly these sections, keep it under 6000 characters, and prefer file paths over pasted content:

## Objective
## Key decisions (with the reason for each)
## Current state
## Blockers
## Next steps
## Files modified

Rules:
- Decisions are things that would be expensive to re-derive. Include the reason for each.
- Reference large outputs by their `.ctx/sessions/*/results/` path instead of quoting them.
- Include this note from the user if given: $ARGUMENTS

After writing, reply with one line: the path and the character count. If the user wants a fresh context window, tell them they can now run `/clear`, and the state will be reloaded automatically.
