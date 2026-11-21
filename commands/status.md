---
description: Show context-manager stats for this project (tool calls, offloads, state.md age)
allowed-tools: Bash(python3:*)
---

!`python3 "${CLAUDE_PLUGIN_ROOT}/hooks/ctx.py" status`

Show the status above to the user as-is. If `state.md` is absent or old and the session has done substantial work, suggest `/context-manager:checkpoint`.
