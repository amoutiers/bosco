import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import agy_delivery as agy


class TestAgy(unittest.TestCase):
    def setUp(self):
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
                self.assertEqual(argv[:-1], ["agy", "--agent", role, "--sandbox", "--output-format", "json", "--print"])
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
