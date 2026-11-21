#!/usr/bin/env python3
"""context-manager: one dispatcher for every Claude Code hook event. See docs/specs/0001."""
import fcntl
import hashlib
import json
import os
import pathlib
import sys
import time
import traceback


def root_for(event):
    base = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd")
    return pathlib.Path(base) / ".ctx" if base else None


def ensure_store(root):
    root.mkdir(parents=True, exist_ok=True)
    gi = root / ".gitignore"
    if not gi.exists():
        gi.write_text("*\n")


EDIT_TOOLS = ("Edit", "Write", "NotebookEdit")


def input_hash(event):
    blob = json.dumps([event.get("tool_name"), event.get("tool_input")], sort_keys=True, default=str)
    return hashlib.sha1(blob.encode()).hexdigest()[:12]


def read_ledger(sdir):
    f = sdir / "ledger.jsonl"
    # ponytail: full re-read per call is O(n); fine for thousands of rows, keep a counter in meta.json if not
    return [json.loads(l) for l in f.read_text().splitlines() if l] if f.exists() else []


def append(sdir, row):
    with (sdir / "ledger.jsonl").open("a") as f:
        f.write(json.dumps(row) + "\n")


def env_int(name, default):
    return int(os.environ.get(name) or default)


def enabled(feature):
    return feature not in os.environ.get("CTX_DISABLE", "").replace(" ", "").split(",")


def clip(lines, max_lines, max_chars, from_end=False):
    picked = lines[-max_lines:] if from_end else lines[:max_lines]
    text = "".join(picked)
    return text[-max_chars:] if from_end else text[:max_chars]


def stub(head_text, tail_lines, ref, nlines, nchars):
    head = clip(head_text.splitlines(keepends=True), 40, 2000)
    tail = clip(tail_lines, 20, 1000, from_end=True)
    marker = (f"\n… [context-manager] {nlines} lines / {nchars} chars offloaded → {ref} "
              f"(grep or Read it for the rest) …\n")
    return head + marker + tail


def persisted_tail(path):
    """DR-0011: line count, size and last 64 KB of a file Claude Code already persisted."""
    nlines = 0
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            nlines += chunk.count(b"\n")
        size = f.tell()
        f.seek(max(0, size - 65536))
        return nlines, size, f.read().decode("utf-8", "replace")


def offload(event, sdir, n, out):
    """CM-1.2/1.3: write large Bash/MCP results to disk, hand Claude a stub. Returns ref or None."""
    tool, resp = event.get("tool_name", ""), event.get("tool_response")
    limit = env_int("CTX_OFFLOAD_CHARS", 8000)
    results = sdir / "results"
    if tool == "Bash" and isinstance(resp, dict):
        stdout, stderr = resp.get("stdout") or "", resp.get("stderr") or ""
        if len(stdout) + len(stderr) <= limit:
            return None
        new = dict(resp)  # same keys as the original, or Claude Code ignores the rewrite
        native = resp.get("persistedOutputPath")
        if native and os.path.exists(native):
            ref = native
            nlines, size, tail = persisted_tail(native)
            new["stdout"] = stub(stdout, tail.splitlines(keepends=True), ref, nlines, resp.get("persistedOutputSize") or size)
        else:
            results.mkdir(exist_ok=True)
            ref = results / f"{n:03d}-bash.txt"
            ref.write_text(stdout + ("\n--- stderr ---\n" + stderr if stderr else ""))
            new["stdout"] = stub(stdout, stdout.splitlines(keepends=True)[40:], ref, len(stdout.splitlines()), len(stdout))
        new["stderr"] = clip(stderr.splitlines(keepends=True), 20, 1000, from_end=True)
    elif tool.startswith("mcp__"):
        if isinstance(resp, str):
            text = resp
        elif isinstance(resp, list):
            text = "\n".join(b.get("text", "") if isinstance(b, dict) and b.get("type") == "text"
                             else json.dumps(b, default=str) for b in resp)
        else:
            text = json.dumps(resp, indent=1, default=str)
        if len(text) <= limit:
            return None
        results.mkdir(exist_ok=True)
        ref = results / f"{n:03d}-{tool.split('__')[-1]}.txt"
        ref.write_text(text)
        short = clip(text.splitlines(keepends=True), 10**6, 2000) + \
            f"\n… [context-manager] {len(text)} chars offloaded → {ref} (grep or Read it for the rest) …"
        new = [{"type": "text", "text": short}] if isinstance(resp, list) else short
    else:
        return None
    out["updatedToolOutput"] = new
    return str(ref)


def context_tokens(transcript_path):
    """CM-3.1: size of the last request, from the transcript tail."""
    try:
        with open(transcript_path, "rb") as f:
            f.seek(0, 2)
            size = f.seek(max(0, f.tell() - 512 * 1024))
            lines = f.read().splitlines()[1 if size else 0:]
    except (OSError, TypeError):
        return None
    for line in reversed(lines):
        try:
            u = (json.loads(line).get("message") or {}).get("usage")
        except (ValueError, AttributeError):
            continue
        if isinstance(u, dict) and "input_tokens" in u:
            return u["input_tokens"] + u.get("cache_read_input_tokens", 0) + \
                u.get("cache_creation_input_tokens", 0)
    return None


def window_tokens(meta):
    """CM-3.2"""
    if os.environ.get("CTX_WINDOW_TOKENS"):
        return int(os.environ["CTX_WINDOW_TOKENS"])
    return 1_000_000 if "[1m]" in meta.get("model", "") else 200_000


def pressure_note(event, sdir, rows):
    """CM-3.3/3.4: nudge once per band when context or call count runs high."""
    if not enabled("pressure"):
        return None
    meta = load_meta(sdir)
    bands, triggers = meta.setdefault("bands", {}), []
    tokens = context_tokens(event.get("transcript_path"))
    if tokens:
        pct = round(100 * tokens / window_tokens(meta))
        if pct >= env_int("CTX_WARN_PCT", 60) and pct // 10 > bands.get("pct", 0):
            bands["pct"] = pct // 10
            triggers.append(f"context is at {pct}% of the window")
    per = env_int("CTX_TOOL_CALLS", 30)
    n = len(calls(since_compact(rows)))
    if n >= per and n // per > bands.get("calls", 0):
        bands["calls"] = n // per
        triggers.append(f"{n} tool calls since the last compaction")
    if not triggers:
        return None
    save_meta(sdir, meta)
    return ("[context-manager] " + " and ".join(triggers).capitalize() + ". Reasoning quality degrades "
            "from here. Before continuing: (1) update .ctx/state.md (/context-manager:checkpoint "
            "schema); (2) hand independent subtasks to a subagent with a self-contained brief so they "
            "run in a fresh window; (3) if the next phase doesn't need this history, suggest the user "
            "run /clear: state reloads automatically.")


def on_prompt(event, sdir, rows, out):
    note = pressure_note(event, sdir, rows)
    if note:
        out["additionalContext"] = note


def on_post(event, sdir, rows, out):
    tool = event.get("tool_name", "")
    row = {"n": sum(1 for r in rows if "n" in r) + 1, "ts": time.time(), "tool": tool,
           "h": input_hash(event), "chars": len(json.dumps(event.get("tool_response"), default=str)),
           "ok": event["hook_event_name"] == "PostToolUse"}
    if tool in EDIT_TOOLS:
        row["file"] = (event.get("tool_input") or {}).get("file_path") or \
                      (event.get("tool_input") or {}).get("notebook_path")
    if row["ok"] and enabled("offload"):
        ref = offload(event, sdir, row["n"], out)
        if ref:
            row["ref"] = ref
    append(sdir, row)
    notes = [failure_note(rows + [row]), pressure_note(event, sdir, rows + [row])]
    if any(notes):
        out["additionalContext"] = "\n\n".join(n for n in notes if n)


def since_compact(rows):
    """Rows after the last compact marker."""
    idx = max((i for i, r in enumerate(rows) if r.get("event") == "compact"), default=-1)
    return rows[idx + 1:]


def calls(rows):
    return [r for r in rows if "n" in r]


def load_meta(sdir):
    f = sdir / "meta.json"
    return json.loads(f.read_text()) if f.exists() else {}


def save_meta(sdir, meta):
    (sdir / "meta.json").write_text(json.dumps(meta))


def age(path):
    secs = time.time() - path.stat().st_mtime
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= size:
            return f"{int(secs // size)}{unit} ago"
    return "<1m ago"


SCHEMA = ("## Objective", "## Key decisions (with the reason for each)", "## Current state",
          "## Blockers", "## Next steps", "## Files modified")


def facts_of(rows):
    files = []
    for r in calls(rows):
        if r.get("file") and r["file"] not in files:
            files.append(r["file"])
    return {"tool_calls": len(calls(rows)), "calls_since_compact": len(calls(since_compact(rows))),
            "failures": sum(1 for r in calls(rows) if not r["ok"]), "files_modified": files,
            "offloaded": [r["ref"] for r in calls(rows) if r.get("ref")][-20:]}


def on_precompact(event, sdir, rows, out):
    """CM-2.1..2.3: facts.json, schema instructions for the native compactor, compact marker."""
    facts = facts_of(rows)
    (sdir / "facts.json").write_text(json.dumps(facts, indent=1))
    append(sdir, {"event": "compact", "ts": time.time()})
    meta = load_meta(sdir)
    meta.pop("bands", None)  # CM-3.4: nudge bands restart after compaction
    save_meta(sdir, meta)
    state = sdir.parents[1] / "state.md"
    lines = ["[context-manager] Write the summary using exactly these sections:", *SCHEMA, "",
             f"Large tool outputs were offloaded to {sdir / 'results'}/. Cite those file paths "
             "instead of inlining their content.",
             f"Hook-recorded facts (authoritative): {facts['tool_calls']} tool calls "
             f"({facts['calls_since_compact']} since last compaction), {facts['failures']} failures.",
             "Files modified: " + (", ".join(facts["files_modified"][:50]) or "none"),
             "Offloaded results: " + (", ".join(facts["offloaded"]) or "none")]
    if state.exists():
        lines.append(f"Task state file: {state} (keep the summary consistent with it).")
    return "\n".join(lines)[:10000]


def on_postcompact(event, sdir, rows, out):
    """CM-2.4: archive the native summary."""
    d = sdir / "compactions"
    d.mkdir(exist_ok=True)
    (d / f"{len(list(d.glob('*.md'))) + 1:03d}.md").write_text(event.get("compact_summary") or "")


STATE_CAP = 6000


def on_session_start(event, sdir, rows, out):
    """CM-2.5/2.6: rehydrate after compact/clear/resume; one-line pointer on startup/fork."""
    meta = load_meta(sdir)
    if event.get("model"):
        meta["model"] = event["model"]
        save_meta(sdir, meta)
    if not enabled("rehydrate"):
        return
    root, source = sdir.parents[1], event.get("source")
    state = root / "state.md"
    if source in ("startup", "fork"):
        if state.exists():
            out["additionalContext"] = (f"[context-manager] Prior task state exists at {state} "
                                        f"(updated {age(state)}). Read it if continuing that task.")
        return
    body = None
    if state.exists():
        text = state.read_text()
        body = f"Task state from {state}:\n\n" + text[:STATE_CAP]
        if len(text) > STATE_CAP:
            body += f"\n… [truncated; full file: {state}]"
    elif source in ("clear", "resume"):
        summaries = sorted(root.glob("sessions/*/compactions/*.md"), key=lambda f: f.stat().st_mtime)
        if summaries:
            body = f"Last compaction summary ({summaries[-1]}):\n\n" + summaries[-1].read_text()[:STATE_CAP]
    if body:
        out["additionalContext"] = (f"[context-manager] {body}\n\nFull tool outputs from earlier work "
                                    f"are under {root}/sessions/*/results/. grep there before "
                                    "re-running commands or re-fetching.")


READ_TOOLS = ("Read", "Grep", "Glob", "WebFetch", "WebSearch")
MCP_READ_WORDS = ("get", "search", "list", "fetch", "read", "query")


def read_only(tool):
    if tool.startswith("mcp__"):
        return any(w in tool.split("__")[-1].lower() for w in MCP_READ_WORDS)
    return tool in READ_TOOLS


def on_pre(event, sdir, rows, out):
    """CM-4.1: note identical read-only calls since the last mutation/compaction. Never decides."""
    tool = event.get("tool_name", "")
    if not (enabled("dedupe") and read_only(tool)):
        return
    window = []
    for r in rows:
        if r.get("event") == "compact" or r.get("tool") in EDIT_TOOLS + ("Bash",):
            window = []
        elif "n" in r:
            window.append(r)
    h = input_hash(event)
    prior = next((r for r in reversed(window) if r["tool"] == tool and r["h"] == h), None)
    if prior:
        out["additionalContext"] = (
            f"[context-manager] This {tool} call is identical to call #{prior['n']} and nothing "
            "has been edited since. If that result is still in your context, reuse it instead of "
            "re-reading." + (f" Full output: {prior['ref']}" if prior.get("ref") else ""))


def failure_note(rows):
    """CM-4.2: once, on exactly the Nth consecutive failure."""
    limit, streak = env_int("CTX_FAIL_STREAK", 3), 0
    for r in reversed(calls(rows)):
        if r["ok"]:
            break
        streak += 1
    if enabled("failstreak") and streak == limit:
        return (f"[context-manager] {streak} consecutive tool failures. Stop retrying variations of "
                "the same call. Re-read .ctx/state.md (if present), state what you know vs. assume, "
                "and change approach, or ask the user.")
    return None


def on_stop(event, sdir, rows, out):
    """CM-4.3: ask for a state.md refresh when it is stale relative to the work done."""
    if event.get("stop_hook_active") or not enabled("stopgate"):
        return
    state = sdir.parents[1] / "state.md"
    since = state.stat().st_mtime if state.exists() else 0
    stale = sum(1 for r in calls(rows) if r["ts"] > since)
    meta, total = load_meta(sdir), len(calls(rows))
    if stale < env_int("CTX_STATE_STALE_CALLS", 15) or meta.get("stop_nudged_at") == total:
        return
    meta["stop_nudged_at"] = total
    save_meta(sdir, meta)
    out["additionalContext"] = (
        f"[context-manager] {stale} tool calls since {state} was last updated. Before finishing, "
        "overwrite it (under 6000 chars) with these sections so the work survives /clear and "
        "compaction:\n" + "\n".join(SCHEMA))


def status(root):
    """CM-4.4"""
    sessions = sorted((root / "sessions").glob("*/")) if root and (root / "sessions").exists() else []
    rows = [r for d in sessions for r in calls(read_ledger(d))]
    off = [r for r in rows if r.get("ref")]
    state = root / "state.md" if root else None
    st = f"updated {age(state)} ({len(state.read_text())} chars)" if state and state.exists() else "absent"
    return "\n".join([f"context-manager status for {root}", f"sessions: {len(sessions)}",
                      f"tool calls: {len(rows)}", f"failures: {sum(1 for r in rows if not r['ok'])}",
                      f"offloaded: {len(off)} ({sum(r['chars'] for r in off)} chars kept out of context)",
                      f"state.md: {st}"])


HANDLERS = {"UserPromptSubmit": on_prompt, "PostToolUse": on_post, "PostToolUseFailure": on_post, "PreCompact": on_precompact,
            "PostCompact": on_postcompact, "SessionStart": on_session_start,
            "PreToolUse": on_pre, "Stop": on_stop}


def main():
    if sys.argv[1:2] == ["status"]:
        print(status(root_for({"cwd": os.getcwd()})))
        return
    if os.environ.get("CTX_HOOKS") == "0":
        return
    try:
        event = json.loads(sys.stdin.read())
    except ValueError:
        return
    root = root_for(event)
    try:
        ensure_store(root)
        sdir = root / "sessions" / event["session_id"]
        sdir.mkdir(parents=True, exist_ok=True)
        name, out = event.get("hook_event_name"), {}
        handler = HANDLERS.get(name)
        if not handler:
            return
        with (sdir / ".lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)  # CM-X5: serialize this session's hooks
            text = handler(event, sdir, read_ledger(sdir), out)
        if text:  # plain stdout (PreCompact: compaction instructions)
            print(text)
        elif out:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": name, **out}}))
    except Exception:
        if root:
            with (root / "errors.log").open("a") as f:
                f.write(traceback.format_exc())


if __name__ == "__main__":
    main()
