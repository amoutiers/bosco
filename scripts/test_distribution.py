import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Distribution(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.a = self.base / "a"
        self.b = self.base / "b"
        for dest in (self.a, self.b):
            shutil.copytree(ROOT, dest, ignore=shutil.ignore_patterns(".git", "__pycache__", ".worktrees"))
        self.home = self.base / "home"
        self.bin = self.home / ".local/bin"
        # Exercise role installation without contacting a marketplace.
        self.bin.mkdir(parents=True)
        codex = self.bin / "codex"
        codex.write_text("#!/bin/sh\nexit 0\n")
        codex.chmod(0o755)

    def run_cli(self, *args, success=True):
        env = dict(HOME=str(self.home), PATH=f"{self.bin}:{Path(sys.executable).parent}:{Path(shutil.which('cue')).parent}:/usr/bin:/bin", PYTHONDONTWRITEBYTECODE="1")
        result = subprocess.run(args, env=env, text=True, capture_output=True, cwd=self.base)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def install(self, root, *args, **kwargs):
        self.run_cli(sys.executable, root / "scripts/install.py", "--cli", "--antigravity", *args, **kwargs)

    def test_codex_role_migration_upgrade_and_rollback(self):
        agents = self.home / ".codex/agents"
        agents.mkdir(parents=True)
        lead = agents / "lead.toml"
        lead.symlink_to(self.a / "codex/agents/lead.toml")
        (agents / "private.toml").write_text("private")
        self.install(self.a)
        self.assertIn("lead.toml", self.run_cli("bosco-doctor", success=False))
        self.install(self.a, "--codex")
        for src in (self.a / "codex/agents").glob("*.toml"):
            self.assertFalse((agents / src.name).is_symlink())
            self.assertEqual((agents / src.name).read_bytes(), src.read_bytes())
        before = lead.stat().st_ino
        self.install(self.a, "--codex")
        self.assertEqual(lead.stat().st_ino, before)
        self.run_cli("bosco-doctor")
        with (self.b / "roles/lead.md").open("a") as source:
            source.write("\nUpdated lead instructions\n")
        verifier = agents / "verifier.toml"
        verifier.unlink()
        verifier.symlink_to(self.a / "codex/agents/verifier.toml")
        self.run_cli(sys.executable, self.b / "scripts/install.py", "--codex", success=False)
        self.install(self.b, "--codex", "--replace-from", self.a)
        self.assertFalse(verifier.is_symlink())
        self.assertIn("Updated lead", lead.read_text())
        self.run_cli("bosco-doctor")
        self.install(self.a, "--codex", "--replace-from", self.b)
        self.assertEqual(lead.read_bytes(), (self.a / "codex/agents/lead.toml").read_bytes())
        self.run_cli("bosco-doctor")
        self.assertEqual((agents / "private.toml").read_text(), "private")

    def test_codex_preserves_custom_roles_before_migrating_any_links(self):
        self.install(self.a, "--codex")
        agents = self.home / ".codex/agents"
        lead = agents / "lead.toml"
        lead.unlink()
        lead.symlink_to(self.a / "codex/agents/lead.toml")
        verifier = agents / "verifier.toml"
        with verifier.open("a") as f:
            f.write("# local edit\n")
        self.assertIn("verifier.toml", self.run_cli("bosco-doctor", success=False))
        self.install(self.a, "--codex", "--replace-from", self.b, success=False)
        self.assertTrue(lead.is_symlink())
        self.assertTrue(verifier.read_text().endswith("# local edit\n"))

    def test_codex_refuses_symlinked_agents_directory(self):
        agents = self.home / ".codex/agents"
        agents.parent.mkdir(parents=True)
        other = self.base / "other"
        other.mkdir()
        agents.symlink_to(other, target_is_directory=True)
        self.install(self.a, "--codex", success=False)
        self.assertEqual(list(other.iterdir()), [])

    def test_repeat_independent_and_rollback(self):
        self.install(self.a)
        self.install(self.a)
        before = self.run_cli("bosco-validate", "--version")
        self.assertIn("revision", before)
        self.assertIn("schema", before)
        self.run_cli("bosco-doctor")
        other = self.base / "other"
        self.home, self.bin = other, other / ".local/bin"
        self.install(self.b)
        self.assertEqual(before, self.run_cli("bosco-validate", "--version"))
        fixture = self.base / "bad.domain.cue"
        fixture.write_text('type: "domain"')
        result = self.run_cli("bosco-validate", "--json", fixture, success=False)
        self.home, self.bin = self.base / "home", self.base / "home/.local/bin"
        self.assertEqual(result, self.run_cli("bosco-validate", "--json", fixture, success=False))
        with (self.b / "scripts/validate_specs.py").open("a") as script:
            script.write("\n# candidate change\n")
        self.install(self.b, success=False)
        self.install(self.b, "--replace-from", self.a)
        self.assertNotEqual(before, self.run_cli("bosco-validate", "--version"))
        self.run_cli("bosco-doctor")
        self.install(self.a, "--replace-from", self.b)
        self.assertEqual(before, self.run_cli("bosco-validate", "--version"))
        self.run_cli("bosco-doctor")

    def test_mixed_cache(self):
        self.install(self.a)
        cache = self.home / ".codex/plugins/cache/bosco/bosco/0.1.0"
        shutil.copytree(self.b, cache)
        self.assertIn("lead.toml", self.run_cli("bosco-doctor", success=False))
        self.install(self.a, "--codex")
        self.run_cli("bosco-doctor")
        (cache / "scripts/validate_specs.py").write_text("# stale")
        self.assertIn("cache", self.run_cli("bosco-doctor", success=False))

    def test_cue_minimum_version(self):
        self.install(self.a)
        cue = self.bin / "cue"
        for version in ("v0.18.0", "v0.18.1", "v0.18.10+build.2", "v0.19.0", "v1.0.0"):
            with self.subTest(version=version):
                cue.write_text(f"#!/bin/sh\necho 'cue version {version}'\n")
                cue.chmod(0o755)
                self.run_cli("bosco-doctor")
        for version in ("v0.9.9", "v0.17.99", "v0.18.0-rc.1", "v0.18", "v0.18.0oops", "unknown"):
            with self.subTest(version=version):
                cue.write_text(f"#!/bin/sh\necho 'cue version {version}'\n")
                self.assertIn("requires CUE >= 0.18.0", self.run_cli("bosco-doctor", success=False))
        cue.write_text("#!/bin/sh\necho 'cue version v0.18.1'\nexit 1\n")
        self.run_cli("bosco-doctor", success=False)

    def test_generated_and_manifests(self):
        self.run_cli(sys.executable, ROOT / "scripts/install.py", "--check")
        (self.a / "agents/lead.md").write_text("stale")
        self.run_cli(sys.executable, self.a / "scripts/install.py", "--check", success=False)
        manifest = self.b / ".codex-plugin/plugin.json"
        manifest.write_text(json.dumps({"name": "bosco", "version": "0.0.1"}))
        self.run_cli(sys.executable, self.b / "scripts/install.py", "--check", success=False)
