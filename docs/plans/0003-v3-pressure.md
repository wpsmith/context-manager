# PLAN-0003: v3 – context pressure nudges

Spec: CM-3.1..3.4 · DRs: 0006, 0007, 0008

## Steps
1. CM-3.1/3.2 token measurement + window selection (fixture transcripts).
2. CM-3.3 nudge on UserPromptSubmit and PostToolUse for pct and call triggers.
3. CM-3.4 once-per-band; bands reset at compaction.

## TDD log
- **Slice 5 (3.1–3.4).** RED (6 FAIL) → GREEN on the first implementation.
  The fixtures write real transcript-shaped JSONL (`message.usage`, the same
  format as the live 2.1.330 transcript inspected during design). Percentages
  are rounded: the CM-3.2 test expects 130k/150k = 87%, so `round()`, not
  `int()`. The guard tests (missing transcript, `CTX_DISABLE=pressure`) pass on
  absence, so both were mutation-checked: removing either guard fails its test.
