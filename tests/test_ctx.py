"""Black-box tests for hooks/ctx.py, driven exactly like Claude Code drives it:
JSON on stdin, env vars, assertions on stdout and files. Test names carry SPEC-0001 IDs."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest

CTX = pathlib.Path(__file__).resolve().parents[1] / "hooks" / "ctx.py"


class Hook(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.proj = pathlib.Path(self._tmp.name)
        self.sid = "sess-1"
        self.store = self.proj / ".ctx"
        self.sdir = self.store / "sessions" / self.sid
        self.env = {}

    def tearDown(self):
        self._tmp.cleanup()

    def run_hook(self, event, raw=None, env=None, args=()):
        payload = {"session_id": self.sid, "cwd": str(self.proj),
                   "transcript_path": str(self.proj / "t.jsonl"), **event}
        e = {k: v for k, v in os.environ.items() if not k.startswith("CTX_")}
        e.update({"CLAUDE_PROJECT_DIR": str(self.proj), **self.env, **(env or {})})
        p = subprocess.run([sys.executable, str(CTX), *args],
                           input=raw if raw is not None else json.dumps(payload),
                           capture_output=True, text=True, env=e, timeout=20)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = p.stdout.strip()
        try:
            return json.loads(out) if out else None
        except json.JSONDecodeError:
            return out

    def ctx_of(self, out):
        return (out or {}).get("hookSpecificOutput", {}).get("additionalContext", "")

    # --- event builders ---
    def post(self, tool="Read", inp=None, resp="ok", event="PostToolUse", **kw):
        return self.run_hook({"hook_event_name": event, "tool_name": tool,
                              "tool_input": inp or {"file_path": "/x"},
                              "tool_response": resp, "tool_use_id": "t"}, **kw)

    def failed_call(self, tool="Bash", inp=None, **kw):
        return self.post(tool, inp or {"command": "false"}, "boom", event="PostToolUseFailure", **kw)

    def ledger(self):
        f = self.sdir / "ledger.jsonl"
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []


class CrossCutting(Hook):
    def test_CM_X3_kill_switch_is_noop(self):
        out = self.post(env={"CTX_HOOKS": "0"})
        self.assertIsNone(out)
        self.assertFalse(self.store.exists())

    def test_CM_X2_invalid_input_fails_open(self):
        self.assertIsNone(self.run_hook({}, raw="not json"))

    def test_CM_X2_internal_error_is_logged_not_raised(self):
        # a non-string session_id can't form a path; the hook must swallow it
        out = self.run_hook({"hook_event_name": "PostToolUse", "tool_name": "Read",
                             "session_id": 123, "tool_input": {}, "tool_response": "x"})
        self.assertIsNone(out)
        self.assertTrue((self.store / "errors.log").exists())

    def test_CM_X1_store_root_and_gitignore(self):
        self.post()
        self.assertEqual((self.store / ".gitignore").read_text().strip(), "*")
        self.assertTrue((self.sdir / "ledger.jsonl").exists())

    def test_CM_X1_falls_back_to_cwd(self):
        self.post(env={"CLAUDE_PROJECT_DIR": ""})
        self.assertTrue((self.sdir / "ledger.jsonl").exists())


class Ledger(Hook):
    def test_CM_1_1_rows_are_sequenced_and_hash_inputs(self):
        self.post("Read", {"file_path": "/a"}, "abc")
        self.post("Read", {"file_path": "/a"}, "abc")
        self.post("Read", {"file_path": "/b"}, "abcdef")
        rows = self.ledger()
        self.assertEqual([r["n"] for r in rows], [1, 2, 3])
        self.assertEqual(rows[0]["h"], rows[1]["h"])
        self.assertNotEqual(rows[0]["h"], rows[2]["h"])
        self.assertRegex(rows[0]["h"], r"^[0-9a-f]{12}$")
        self.assertTrue(all(r["ok"] for r in rows))
        self.assertGreater(rows[2]["chars"], rows[0]["chars"])

    def test_CM_1_1_failures_are_recorded_not_ok(self):
        self.failed_call()
        self.assertEqual(self.ledger()[0]["ok"], False)

    def test_CM_1_1_edits_record_file(self):
        self.post("Edit", {"file_path": "/src/a.py", "old_string": "x", "new_string": "y"}, {})
        self.assertEqual(self.ledger()[0]["file"], "/src/a.py")

    def test_CM_X5_hook_waits_for_session_lock(self):
        import fcntl
        self.sdir.mkdir(parents=True)
        payload = json.dumps({"session_id": self.sid, "cwd": str(self.proj),
                              "hook_event_name": "PostToolUse", "tool_name": "Read",
                              "tool_input": {}, "tool_response": "x"})
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.proj)}
        with (self.sdir / ".lock").open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            p = subprocess.Popen([sys.executable, str(CTX)], stdin=subprocess.PIPE, env=env,
                                 stdout=subprocess.DEVNULL, text=True)
            p.stdin.write(payload); p.stdin.close()
            with self.assertRaises(subprocess.TimeoutExpired):
                p.wait(timeout=1.0)
            self.assertEqual(self.ledger(), [])
        p.wait(timeout=10)
        self.assertEqual([r["n"] for r in self.ledger()], [1])


def big_lines(n, prefix="line"):
    return "".join(f"{prefix} {i}\n" for i in range(1, n + 1))


class Offload(Hook):
    def bash(self, stdout, stderr="", **kw):
        resp = {"stdout": stdout, "stderr": stderr, "interrupted": False, "isImage": False,
                "extra": "kept"}
        return self.post("Bash", {"command": "seq 5000"}, resp, **kw)

    def updated(self, out):
        return (out or {}).get("hookSpecificOutput", {}).get("updatedToolOutput")

    def test_CM_1_2_large_bash_is_offloaded_with_head_tail_and_ref(self):
        out = self.updated(self.bash(big_lines(5000), stderr=big_lines(100, "err")))
        ref = self.ledger()[0]["ref"]
        full = pathlib.Path(ref).read_text()
        self.assertIn("line 5000", full)
        self.assertIn("err 100", full)
        self.assertTrue(ref.endswith("results/001-bash.txt"))
        # shape preserved: same keys, non-text fields untouched
        self.assertEqual(set(out), {"stdout", "stderr", "interrupted", "isImage", "extra"})
        self.assertEqual(out["extra"], "kept")
        self.assertTrue(out["stdout"].startswith("line 1\n"))
        self.assertIn("line 40\n", out["stdout"])
        self.assertNotIn("line 41\n", out["stdout"])
        self.assertIn("line 5000", out["stdout"])
        self.assertIn(ref, out["stdout"])
        self.assertIn("5000 lines", out["stdout"])
        self.assertIn("err 100", out["stderr"])
        self.assertNotIn("err 80\n", out["stderr"])
        self.assertLess(len(out["stdout"]) + len(out["stderr"]), 5000)

    def test_CM_1_2_natively_persisted_output_is_referenced_not_copied(self):
        persisted = self.proj / "native-tool-result.txt"
        full = big_lines(6000)
        persisted.write_text(full)
        resp = {"stdout": full[:30000], "stderr": "", "interrupted": False, "isImage": False,
                "persistedOutputPath": str(persisted), "persistedOutputSize": len(full)}
        out = self.updated(self.post("Bash", {"command": "cat big"}, resp))
        self.assertEqual(self.ledger()[0]["ref"], str(persisted))
        self.assertFalse((self.sdir / "results").exists())
        self.assertIn("line 6000\n", out["stdout"])      # true tail, not end of the 30k window
        self.assertIn("6000 lines", out["stdout"])
        self.assertIn(f"{len(full)} chars", out["stdout"])
        self.assertEqual(out["persistedOutputPath"], str(persisted))

    def test_CM_1_2_single_huge_line_is_char_capped(self):
        out = self.updated(self.bash("x" * 50000))
        self.assertLess(len(out["stdout"]), 4000)

    def test_CM_1_2_threshold_is_configurable(self):
        self.assertIsNotNone(self.updated(self.bash("y" * 600, env={"CTX_OFFLOAD_CHARS": "500"})))

    def test_CM_1_3_mcp_string_and_block_responses_keep_type(self):
        s = self.updated(self.post("mcp__jira__jira_search", {"jql": "x"}, "J" * 20000))
        self.assertIsInstance(s, str)
        self.assertIn("results/001-jira_search.txt", s)
        blocks = self.updated(self.post("mcp__jira__jira_get_issue", {"k": "A-1"},
                                        [{"type": "text", "text": "K" * 20000}]))
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["type"], "text")
        self.assertIn("results/002-jira_get_issue.txt", blocks[0]["text"])
        self.assertIn("K" * 20000, pathlib.Path(self.ledger()[1]["ref"]).read_text())

    def test_CM_1_3_mcp_other_shapes_become_string(self):
        s = self.updated(self.post("mcp__x__y", {}, {"rows": ["Z" * 20000]}))
        self.assertIsInstance(s, str)

    def test_CM_1_4_small_or_other_tools_untouched(self):
        self.assertIsNone(self.updated(self.bash("small")))
        self.assertIsNone(self.updated(self.post("Read", {"file_path": "/f"}, "R" * 50000)))
        self.assertNotIn("ref", self.ledger()[0])

    def test_CM_X4_disable_offload(self):
        self.assertIsNone(self.updated(self.bash(big_lines(5000), env={"CTX_DISABLE": "pressure,offload"})))


class Compaction(Hook):
    def precompact(self, **kw):
        return self.run_hook({"hook_event_name": "PreCompact", "trigger": "auto",
                              "custom_instructions": None}, **kw)

    def session_start(self, source, **extra):
        return self.run_hook({"hook_event_name": "SessionStart", "source": source, **extra})

    def write_state(self, text):
        self.store.mkdir(parents=True, exist_ok=True)
        (self.store / "state.md").write_text(text)

    def seed(self):
        self.post("Edit", {"file_path": "/src/a.py"}, {})
        self.post("Write", {"file_path": "/src/b.py"}, {})
        self.post("Edit", {"file_path": "/src/a.py"}, {})
        self.failed_call()
        self.post("Bash", {"command": "seq"}, {"stdout": "q" * 9000, "stderr": "",
                                               "interrupted": False, "isImage": False})

    def test_CM_2_1_facts_derived_from_ledger(self):
        self.seed()
        self.precompact()
        f = json.loads((self.sdir / "facts.json").read_text())
        self.assertEqual(f["tool_calls"], 5)
        self.assertEqual(f["calls_since_compact"], 5)
        self.assertEqual(f["failures"], 1)
        self.assertEqual(f["files_modified"], ["/src/a.py", "/src/b.py"])
        self.assertEqual(len(f["offloaded"]), 1)
        self.assertTrue(f["offloaded"][0].endswith("005-bash.txt"))

    def test_CM_2_2_precompact_stdout_is_schema_instructions(self):
        self.seed()
        out = self.precompact()
        self.assertIsInstance(out, str)
        for heading in ("Objective", "Key decisions", "Current state", "Blockers",
                        "Next steps", "Files modified"):
            self.assertIn(heading, out)
        self.assertIn(str(self.sdir / "results"), out)
        self.assertIn("/src/b.py", out)
        self.assertIn("instead of", out)  # cite offloaded paths instead of inlining
        self.assertLessEqual(len(out), 10000)

    def test_CM_2_3_marker_restarts_since_compact_counters(self):
        self.seed()
        self.precompact()
        self.assertEqual(self.ledger()[-1], {"event": "compact", "ts": self.ledger()[-1]["ts"]})
        self.post()
        self.precompact()
        f = json.loads((self.sdir / "facts.json").read_text())
        self.assertEqual((f["tool_calls"], f["calls_since_compact"]), (6, 1))

    def test_CM_2_4_postcompact_archives_summary(self):
        for s in ("first summary", "second summary"):
            self.run_hook({"hook_event_name": "PostCompact", "trigger": "auto", "compact_summary": s})
        self.assertEqual((self.sdir / "compactions" / "002.md").read_text(), "second summary")

    def test_CM_2_5_compact_clear_resume_inject_state(self):
        self.write_state("## Objective\nShip reservations")
        for source in ("compact", "clear", "resume"):
            ctx = self.ctx_of(self.session_start(source))
            self.assertIn("Ship reservations", ctx, source)
            self.assertIn(".ctx", ctx)

    def test_CM_2_5_state_is_capped_with_pointer(self):
        self.write_state("S" * 9000)
        ctx = self.ctx_of(self.session_start("clear"))
        self.assertLess(len(ctx), 7000)
        self.assertIn(str(self.store / "state.md"), ctx)

    def test_CM_2_5_clear_falls_back_to_newest_compaction(self):
        for sid, s in (("old", "older summary"), ("new", "newest summary")):
            d = self.store / "sessions" / sid / "compactions"; d.mkdir(parents=True)
            (d / "001.md").write_text(s)
            os.utime(d / "001.md", (1000 if sid == "old" else 2000,) * 2)
        self.assertIn("newest summary", self.ctx_of(self.session_start("clear")))
        self.assertIsNone(self.session_start("compact"))  # summary already in context

    def test_CM_2_5_nothing_to_inject(self):
        self.assertIsNone(self.session_start("clear"))

    def test_checkpoint_command_uses_the_compaction_schema(self):
        headings = [l for l in self.precompact().splitlines() if l.startswith("## ")]
        cmd = (CTX.parents[1] / "commands" / "checkpoint.md").read_text()
        self.assertEqual(len(headings), 6)
        for h in headings:
            self.assertIn(h, cmd)
        self.assertIn(".ctx/state.md", cmd)

    def test_CM_2_6_startup_pointer_only_and_records_model(self):
        self.assertIsNone(self.session_start("startup", model="claude-opus-5-5[1m]"))
        self.assertEqual(json.loads((self.sdir / "meta.json").read_text())["model"],
                         "claude-opus-5-5[1m]")
        self.write_state("## Objective\nSecret detail")
        ctx = self.ctx_of(self.session_start("fork"))
        self.assertIn("state.md", ctx)
        self.assertIn("ago", ctx)
        self.assertNotIn("Secret detail", ctx)
        self.assertEqual(len(ctx.splitlines()), 1)


class Pressure(Hook):
    def transcript(self, *totals):
        """Write a transcript whose assistant entries carry the given context sizes."""
        with (self.proj / "t.jsonl").open("w") as f:
            for t in totals:
                f.write(json.dumps({"type": "assistant", "message": {"usage": {
                    "input_tokens": 2, "cache_read_input_tokens": t - 1002,
                    "cache_creation_input_tokens": 1000, "output_tokens": 50}}}) + "\n")
                f.write(json.dumps({"type": "user", "message": {"content": "next"}}) + "\n")

    def prompt(self, **kw):
        return self.ctx_of(self.run_hook({"hook_event_name": "UserPromptSubmit", "prompt": "go"}, **kw))

    def test_CM_3_1_uses_last_usage_entry(self):
        self.transcript(190_000, 130_000)
        self.assertIn("65%", self.prompt())
        self.transcript(190_000, 10_000)
        self.assertEqual(self.prompt(), "")

    def test_CM_3_1_missing_transcript_is_harmless(self):
        self.assertEqual(self.prompt(), "")
        self.assertFalse((self.store / "errors.log").exists())

    def test_CM_3_2_window_from_model_or_env(self):
        self.transcript(130_000)
        self.run_hook({"hook_event_name": "SessionStart", "source": "startup",
                       "model": "claude-opus-5-5[1m]"})
        self.assertEqual(self.prompt(), "")  # 13% of 1M
        self.assertIn("87%", self.prompt(env={"CTX_WINDOW_TOKENS": "150000"}))

    def test_CM_3_3_nudge_names_trigger_and_remedies(self):
        self.transcript(130_000)
        ctx = self.prompt()
        for remedy in (".ctx/state.md", "subagent", "/clear"):
            self.assertIn(remedy, ctx)

    def test_CM_3_3_tool_call_trigger_fires_on_post_tool_use(self):
        self.env = {"CTX_TOOL_CALLS": "5"}
        notes = [self.ctx_of(self.post("Read", {"file_path": f"/{i}"})) for i in range(5)]
        self.assertEqual(notes[:4], [""] * 4)
        self.assertIn("5 tool calls", notes[4])

    def test_CM_3_4_once_per_band_and_reset_at_compaction(self):
        self.transcript(130_000)
        self.assertIn("65%", self.prompt())
        self.assertEqual(self.prompt(), "")
        self.transcript(146_000)
        self.assertIn("73%", self.prompt())
        self.run_hook({"hook_event_name": "PreCompact", "trigger": "auto"})
        self.assertIn("73%", self.prompt())

    def test_CM_3_4_call_bands(self):
        self.env = {"CTX_TOOL_CALLS": "3"}
        notes = [self.ctx_of(self.post("Read", {"file_path": f"/{i}"})) for i in range(7)]
        self.assertEqual([bool(n) for n in notes], [False, False, True, False, False, True, False])

    def test_CM_X4_disable_pressure(self):
        self.transcript(190_000)
        self.assertEqual(self.prompt(env={"CTX_DISABLE": "pressure"}), "")


class Signals(Hook):
    def pre(self, tool="Read", inp=None):
        return self.run_hook({"hook_event_name": "PreToolUse", "tool_name": tool,
                              "tool_input": inp or {"file_path": "/a"}, "tool_use_id": "t"})

    def stop(self, active=False):
        return self.run_hook({"hook_event_name": "Stop", "stop_hook_active": active,
                              "last_assistant_message": "done"})

    def test_CM_4_1_repeat_read_gets_note_never_a_decision(self):
        self.post("Read", {"file_path": "/a"})
        out = self.pre("Read", {"file_path": "/a"})
        self.assertIn("#1", self.ctx_of(out))
        self.assertNotIn("permissionDecision", out["hookSpecificOutput"])  # CM-X6
        self.assertIsNone(self.pre("Read", {"file_path": "/b"}))

    def test_CM_4_1_mutation_or_compaction_resets_window(self):
        for mutate in (lambda: self.post("Edit", {"file_path": "/a"}, {}),
                       lambda: self.post("Bash", {"command": "touch a"}, {"stdout": ""}),
                       lambda: self.run_hook({"hook_event_name": "PreCompact", "trigger": "auto"})):
            self.post("Read", {"file_path": "/a"})
            mutate()
            self.assertIsNone(self.pre("Read", {"file_path": "/a"}))

    def test_CM_4_1_only_read_only_tools(self):
        self.post("Bash", {"command": "ls"}, {"stdout": ""})
        self.assertIsNone(self.pre("Bash", {"command": "ls"}))
        self.post("mcp__jira__jira_create_issue", {"s": 1}, "ok")
        self.assertIsNone(self.pre("mcp__jira__jira_create_issue", {"s": 1}))

    def test_CM_4_1_mcp_read_repeat_points_at_offloaded_ref(self):
        self.post("mcp__jira__jira_search", {"jql": "x"}, "J" * 20000)
        ctx = self.ctx_of(self.pre("mcp__jira__jira_search", {"jql": "x"}))
        self.assertIn("001-jira_search.txt", ctx)

    def test_CM_4_2_failure_streak_fires_once_per_streak(self):
        notes = [self.ctx_of(self.failed_call()) for _ in range(4)]
        self.assertEqual([bool(n) for n in notes], [False, False, True, False])
        self.assertIn("3 consecutive", notes[2])
        self.assertIn(".ctx/state.md", notes[2])
        self.post()
        notes = [self.ctx_of(self.failed_call()) for _ in range(3)]
        self.assertTrue(notes[2])

    def test_CM_4_3_stop_gate_when_state_is_stale(self):
        for i in range(15):
            self.post("Read", {"file_path": f"/{i}"})
        out = self.stop()
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "Stop")
        self.assertIn("## Objective", self.ctx_of(out))
        self.assertIsNone(self.stop())             # once per call count
        self.post("Read", {"file_path": "/x"})
        self.assertIsNone(self.stop(active=True))  # loop protection

    def test_CM_4_3_fresh_state_or_few_calls_no_gate(self):
        for i in range(14):
            self.post("Read", {"file_path": f"/{i}"})
        self.assertIsNone(self.stop())
        self.post("Read", {"file_path": "/14"})
        time.sleep(0.01)
        (self.store / "state.md").write_text("## Objective\nfresh")
        self.assertIsNone(self.stop())

    def test_CM_X4_disable_signals(self):
        self.env = {"CTX_DISABLE": "dedupe,failstreak,stopgate"}
        self.post("Read", {"file_path": "/a"})
        self.assertIsNone(self.pre("Read", {"file_path": "/a"}))
        self.assertEqual([self.ctx_of(self.failed_call()) for _ in range(3)][2], "")
        for i in range(15):
            self.post("Read", {"file_path": f"/{i}"})
        self.assertIsNone(self.stop())

    def test_CM_4_4_status_report(self):
        self.post("Bash", {"command": "seq"}, {"stdout": "q" * 9000, "stderr": ""})
        self.post()
        out = self.run_hook({}, raw="", args=("status",))
        self.assertIn("sessions: 1", out)
        self.assertIn("tool calls: 2", out)
        self.assertIn("offloaded: 1", out)
        self.assertIn("9", out)  # chars kept out of context
        self.assertIn("state.md: absent", out)

    def test_CM_4_4_status_falls_back_to_process_cwd(self):
        self.post()
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
        p = subprocess.run([sys.executable, str(CTX), "status"], cwd=self.proj, env=env,
                           capture_output=True, text=True, timeout=20)
        self.assertIn("tool calls: 1", p.stdout, p.stderr)

    def test_CM_4_4_status_command_runs_ctx_status(self):
        cmd = (CTX.parents[1] / "commands" / "status.md").read_text()
        self.assertIn('"${CLAUDE_PLUGIN_ROOT}/hooks/ctx.py" status', cmd)


PLUGIN = CTX.parents[1]
EVENTS = {"SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse",
          "PostToolUseFailure", "PreCompact", "PostCompact", "Stop"}


class PluginWiring(unittest.TestCase):
    def test_every_event_routes_to_ctx_py_in_exec_form(self):
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
        self.assertEqual(set(hooks), EVENTS)
        for event, groups in hooks.items():
            (h,) = [h for g in groups for h in g["hooks"]]
            self.assertEqual(h["args"], ["${CLAUDE_PLUGIN_ROOT}/hooks/ctx.py"], event)
            self.assertEqual(h["command"], "python3")

    @unittest.skipUnless(__import__("shutil").which("claude"), "claude CLI not installed")
    def test_claude_plugin_validate_passes(self):
        p = subprocess.run(["claude", "plugin", "validate", str(PLUGIN)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
