# DR-0005: state.md is per project; raw results are per session

Status: Accepted · 2026-11-21

**Context.** The point of `/clear` + rehydrate is to carry task state into a
new context. Whether `session_id` survives `/clear` isn't documented, so keying
state by session risks losing it on exactly the path that matters.

**Decision.** `.ctx/state.md` lives at project level; ledgers/results live under
`sessions/<id>/`. The fallback compaction summary is the newest across all
sessions. **Ceiling:** one active task per project. Two concurrent sessions in
the same repo share `state.md`; use worktrees for parallel tasks.

**Gitignore.** `.ctx/.gitignore` contains `*`, so the store never gets committed
without editing the user's own `.gitignore`.
