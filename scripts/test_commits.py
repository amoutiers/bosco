import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import commits
import delivery


class Commits(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.path = self.root / commits.FILE
        self.path.parent.mkdir()
        self.policy = {"types": {"add": "minor", "fix": "patch", "docs": "none"},
                       "scopes": ["cli"], "require_scope": True, "pre_major": True}
        self.path.write_text(json.dumps(self.policy))
        self.git("add", ".")
        self.git("commit", "-qm", "docs(cli): start")
        self.git("tag", "v0.2.0")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True).strip()

    def cli(self, *args, ok=True):
        p = subprocess.run([sys.executable, commits.__file__, *args], cwd=self.root,
                           text=True, capture_output=True)
        self.assertEqual(p.returncode == 0, ok, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def test_strict_policy_and_subject(self):
        for msg in ("fix: x", "feat(cli): x", "fix(x): x", "fix(cli):  ", "fix(cli):x", "fix(cli):  x"):
            with self.assertRaises(ValueError):
                commits.parse(msg, self.policy)
        for override in ({"typo": 1}, {"types": {"x": "typo"}}, {"require_scope": "no"},
                         {"scopes": ["a)"]}, {"types": {}}):
            self.path.write_text(json.dumps(self.policy | override))
            with self.assertRaises(ValueError):
                commits.load(self.root)
        self.path.unlink()
        self.assertIsNone(commits.load(self.root))
        self.cli("check", ok=False)

    def test_real_hook_and_history(self):
        self.cli("install-hook")
        self.cli("install-hook")
        with self.assertRaises(subprocess.CalledProcessError):
            self.git("commit", "--allow-empty", "-qm", "bad")
        self.git("commit", "--allow-empty", "-qm", "fix(cli): ok")
        self.cli("check", "--base", "v0.2.0")
        self.assertIn("0.2.1", self.cli("release"))
        self.git("commit", "--allow-empty", "-qnm", "bad")
        self.git("commit", "--allow-empty", "-qm", "docs(cli): ok")
        self.assertIn("bad", self.cli("check", "--base", "v0.2.0", ok=False))
        self.cli("release", ok=False)

    def test_existing_hook(self):
        hook = self.root / ".git/hooks/commit-msg"
        hook.write_text("custom")
        self.cli("install-hook", ok=False)
        self.assertEqual(hook.read_text(), "custom")

    def test_version_and_changelog(self):
        self.git("commit", "--allow-empty", "-qm", "docs(cli): help")
        self.assertIn("No release", self.cli("release"))
        self.git("commit", "--allow-empty", "-qm", "add(cli): output")
        self.assertIn("0.3.0", self.cli("release"))
        self.git("tag", "v1.2.3")
        self.git("commit", "--allow-empty", "-qm", "fix(cli): switch", "-m", "BREAKING CHANGE: migrate")
        result = self.cli("release")
        self.assertIn("2.0.0", result)
        self.assertIn("migrate", result)
        self.assertIn("0.3.0", self.cli("release", "--base", "v0.2.0"))

    def test_delivery_enforces_approved_policy(self):
        state = dict(plan={"commits": self.policy}, head=self.git("rev-parse", "HEAD"), history=[])
        job = delivery.request(self.root, self.root, state, "integration")
        self.assertIn("Conventional Commits", job["prompt"])
        self.git("commit", "--allow-empty", "-qm", "invalid")
        with self.assertRaisesRegex(ValueError, "invalid"):
            delivery.check_reply(self.root, state, job, dict(status="done", checks_run=["test"],
                                 commit=self.git("rev-parse", "HEAD"), changed_files=[]))

    def test_release_base_must_match_tag(self):
        self.path.write_text("{}")
        self.git("commit", "-qam", "fix(cli): edit")
        self.path.write_text(json.dumps(self.policy))
        self.assertIn("differs", self.cli("release", "--tag", "v0.2.0", "--base", "HEAD", ok=False))

    def test_optional_scope_and_breaking_marker(self):
        self.policy.update(scopes=[], require_scope=False, pre_major=False)
        self.path.write_text(json.dumps(self.policy))
        self.git("commit", "--allow-empty", "-qm", "fix!: new interface")
        self.assertIn("1.0.0", self.cli("release"))
        self.cli("check")

    def test_preview_follows_rewritten_release_without_moving_tags(self):
        old = self.git("rev-parse", "v0.2.0")
        self.git("commit", "--amend", "-qm", "docs(cli): reword")
        (self.root / "fix").touch()
        self.git("add", "fix")
        self.git("commit", "-qm", "fix(cli): resolve")
        self.git("tag", "v0.3.0-rc.1")
        self.assertIn("0.2.1", self.cli("release"))
        self.assertEqual(self.git("rev-parse", "v0.2.0"), old)
