# DR-0009: What counts as a mutation for repeat detection

Status: Accepted · 2026-11-21

**Decision.** The dedupe window resets on `Edit`, `Write`, `NotebookEdit`, any
`Bash` call (it can change anything, and parsing commands for side effects is
a losing game), and the compact marker. Only read-only tools are checked.
Re-running `npm test` after an edit is always legitimate, and `Bash` is
excluded from checks entirely.
