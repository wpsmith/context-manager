"""End-to-end: real Claude Code, plugin loaded with --plugin-dir, against ../sandbox.
Opt-in because it spends tokens:  CTX_E2E=1 python3 -m unittest tests.test_e2e -v"""
import json
import os
import pathlib
import shutil
import subprocess
import unittest

PLUGIN = pathlib.Path(__file__).resolve().parents[1]
SANDBOX = PLUGIN.parent / "sandbox"
MODEL = os.environ.get("CTX_E2E_MODEL", "haiku")


@unittest.skipUnless(os.environ.get("CTX_E2E") == "1" and shutil.which("claude"), "set CTX_E2E=1")
class EndToEnd(unittest.TestCase):
    def claude(self, prompt, *opts):
        env = {k: v for k, v in os.environ.items() if not k.startswith("CTX_")}
        p = subprocess.run(["claude", "-p", "--plugin-dir", str(PLUGIN), "--model", MODEL,
                            "--output-format", "json", "--allowedTools", "Bash", *opts, "--", prompt],
                           cwd=SANDBOX, env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        return json.loads(p.stdout)

    def setUp(self):
        shutil.rmtree(SANDBOX / ".ctx", ignore_errors=True)

    def test_large_bash_output_is_offloaded_and_state_rehydrates_on_resume(self):
        first = self.claude("Run these two Bash commands, separately, once each: "
                            "`head -n 700 data/skus.csv` then `cat logs/app.log`. "
                            "Then reply with only the final line's timestamp of the log.")
        sid = first["session_id"]
        sdir = SANDBOX / ".ctx" / "sessions" / sid
        rows = [json.loads(l) for l in (sdir / "ledger.jsonl").read_text().splitlines()]
        refs = [r["ref"] for r in rows if r.get("ref")]
        self.assertEqual(len(refs), 2, rows)
        own, native = refs  # 8k-30k band: our copy; above the native ceiling: Claude Code's (DR-0011)
        self.assertTrue(own.startswith(str(sdir / "results")), own)
        self.assertEqual(len(pathlib.Path(own).read_text().splitlines()), 700)
        self.assertEqual(len(pathlib.Path(native).read_text().splitlines()), 6000)
        last_ts = (SANDBOX / "logs" / "app.log").read_text().splitlines()[-1].split()[0]
        self.assertIn(last_ts, first["result"])  # tail survived in the stub

        (SANDBOX / ".ctx" / "state.md").write_text(
            "## Objective\nAdd reservations to Inventory. Codeword: PELICAN-42\n")
        resumed = self.claude("What is the codeword in your context-manager task state? "
                              "Reply with only the codeword.", "--resume", sid)
        self.assertIn("PELICAN-42", resumed["result"])

    def test_compaction_follows_schema_and_is_archived(self):
        sid = self.claude("Run `wc -l logs/app.log` with Bash and reply with the number only.")["session_id"]
        self.claude("/compact", "--resume", sid)
        summary = (SANDBOX / ".ctx" / "sessions" / sid / "compactions" / "001.md").read_text()
        for heading in ("## Objective", "## Key decisions", "## Current state", "## Blockers",
                        "## Next steps", "## Files modified"):
            self.assertIn(heading, summary)


if __name__ == "__main__":
    unittest.main()
