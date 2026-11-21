# DR-0011: Defer to Claude Code's native output persistence above its inline ceiling

Status: Accepted · 2026-11-21 · Found by the E2E test, not the unit tests

**Observation.** With a 342 KB `cat logs/app.log`, Claude Code 2.1.330 saved
the full output itself (`tool_response.persistedOutputPath`,
`persistedOutputSize: 342580`) and passed the hook only the first ~30k chars
(the `BASH_MAX_OUTPUT_LENGTH` read-back window). v1 then wrote a *truncated*
copy and built its "tail" from line 535 of 6000, which is wrong exactly where
verdicts live.

**Decision.** When `persistedOutputPath` is present:
- don't write a copy; `ref` = the native path (one source of truth, no
  duplicate disk use);
- build the tail from the end of the persisted file, and report the persisted
  file's size and line count in the marker;
- still return the head+tail stub: native gives Claude only a head preview, and
  the tail is our value-add.

Below the native ceiling (8k–30k chars by default), native inlines the full
output. That band is where our own offload saves the most context.

**Ceiling.** Line counting streams the persisted file (≤ 64 MiB by native
cap): a few ms per MB.
