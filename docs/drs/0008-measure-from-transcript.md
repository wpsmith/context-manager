# DR-0008: Measure context from the transcript's last usage block

Status: Accepted · 2026-11-21

**Decision.** Context tokens = `input_tokens + cache_read_input_tokens +
cache_creation_input_tokens` of the last `message.usage` in the transcript,
read from the final 512 KB only (verified against a live 2.1.330 transcript).
Window size from `CTX_WINDOW_TOKENS`, else 1M if the SessionStart `model`
contains `[1m]`, else 200k.

**Ceiling.** The value lags by one model call and excludes the current tool
result. Good enough for a 60% warning; use a statusline-provided figure if one
becomes available to hooks.
