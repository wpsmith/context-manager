# DR-0002: One stdlib Python script dispatches every event

Status: Accepted · 2026-11-21

**Options.** (a) one script per event in bash; (b) one Python dispatcher; (c) Node.

**Decision.** (b) `hooks/ctx.py`, Python 3 stdlib only, branching on
`hook_event_name`. JSON handling and file locking are awkward in bash; Node adds
a runtime most Python-heavy machines already have but isn't guaranteed. No
third-party packages means nothing to install.

**Consequences.** Every tool call pays one Python start (~30–60 ms). Exec form
(`args`) in `hooks.json` avoids shell quoting of `${CLAUDE_PLUGIN_ROOT}`. File
locking uses `fcntl`, so Windows is unsupported (CM-X5); add `msvcrt` if needed.
