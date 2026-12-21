import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import agy_delivery as agy


class TestAgy(unittest.TestCase):
    def setUp(self):
        platform = patch.object(agy.sys, "platform", "darwin")
        platform.start()
        self.addCleanup(platform.stop)
        self.job = dict(step="verifier", role="verifier", token="once", revision="123",
                        worktree="/fixture", prompt="Check fixture")
        self.reply = dict(verdict="PASS", revision="123", blocking_findings=[], checks_run=["check"])

    def result(self, code=0, **kwargs):
        data = {"status": "SUCCESS", "response": json.dumps(self.reply), **kwargs}
        return subprocess.CompletedProcess([], code, json.dumps(data), "")

    def test_denial_or_invalid_output_stops_with_pending_job(self):
        for result in (self.result(denied_actions=[{"action": "command"}]),
                       self.result(response=""), self.result(response="{}{}"),
                       self.result(status="ERROR"), self.result(1)):
            with self.subTest(result=result), patch.object(subprocess, "run", return_value=result), \
                    patch.object(agy.delivery, "advance", side_effect=[dict(status="PENDING", job=self.job)]) as advance:
                response = agy.run(Path.cwd(), {"run_id": "test"})
                self.assertEqual(response["status"], "BLOCKED")
                self.assertEqual(advance.call_count, 1)

    def test_scoped_dispatch_and_terminal_result(self):
        for role in ("domain", "lead", "challenger", "verifier"):
            job = dict(self.job, role=role, step="freeze" if role == "lead" else role)
            expected = dict(status="NOT_RUN")
            with self.subTest(role=role), patch.object(subprocess, "run", return_value=self.result()) as cli, \
                    patch.object(agy.delivery, "advance", side_effect=[dict(status="PENDING", job=job), expected]) as advance:
                self.assertEqual(agy.run(Path.cwd(), {"run_id": "test"}), expected)
                cli.assert_called_once()
                argv = cli.call_args.args[0]
                if role in ("challenger", "verifier"):
                    self.assertEqual(argv[0], "/usr/bin/sandbox-exec")
                    self.assertNotIn("--sandbox", argv)
                else:
                    self.assertIn("--sandbox", argv)
                self.assertIn("--no-server", argv)
                self.assertEqual(argv[argv.index("--agent")+1], role)
                self.assertTrue(argv[-1].startswith(job["prompt"]))
                self.assertEqual(cli.call_args.kwargs["cwd"], job["worktree"])
                self.assertEqual(advance.call_args.args[1], dict(run_id="test", token="once", reply=self.reply))

    def test_no_dispatch_for_unapproved_or_interrupted_run(self):
        for status in ("NOT_RUN", "BLOCKED"):
            with patch.object(agy.delivery, "advance", return_value=dict(status=status)), \
                    patch.object(subprocess, "run") as cli:
                self.assertEqual(agy.run(Path.cwd(), {"run_id": "test"})["status"], status)
                cli.assert_not_called()

    def test_verifier_receives_literal_required_command(self):
        with patch.object(subprocess, "run", return_value=self.result()) as cli:
            agy.dispatch(self.job)
            prompt = cli.call_args.args[0][-1]
            self.assertIn("bosco-validate --strict --check-unowned", prompt)
            self.assertIn("no trailing dot", prompt)

class Review(unittest.TestCase):
    def test_review_launchers(self):
        for role in ("challenger", "verifier"):
            job = dict(role=role, step=role, worktree="/fixture", prompt="Review")
            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                    [], 0, '{"type":"item.completed","item":{"tool":"spawn_agent","status":"completed"}}\n{"type":"item.completed","item":{"type":"agent_message","phase":"final_answer","text":"{\\"verdict\\":\\"PASS\\"}"}}', "")) as cli:
                self.assertEqual(agy.review(job, "codex"), {"verdict":"PASS"})
                argv = cli.call_args.args[0]
                self.assertEqual(argv[:5], ["codex", "exec", "--sandbox", "read-only", "--subagents"])
                self.assertIn(role, argv[-1])
            with patch.object(agy.sys, "platform", "linux"), patch.object(subprocess, "run") as cli:
                with self.assertRaises(ValueError):
                    agy.dispatch(job)
                cli.assert_not_called()

    @unittest.skipUnless(agy.sys.platform == "darwin", "macOS Seatbelt")
    def test_sandbox_blocks_child_writes(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            (root / "existing").write_text("ok")
            cmd = ["sh", "-c", 'cat existing && touch "$TMPDIR/test" && ! touch inside && ! touch ../outside && ! rm existing']
            result = agy.guarded(cmd, root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "ok")
            self.assertEqual(result.stderr.count("Operation not permitted"), 3)
