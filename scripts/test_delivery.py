import ast
import asyncio
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import install


class TestInstallation(unittest.TestCase):
    def test_codex_refuses_existing_file_directory_or_foreign_link(self) -> None:
        role = ("lead", "orchestrator", "Lead", "Lead instructions")
        for kind in ("file", "directory", "link"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                target = root / ".codex" / "agents" / "lead.toml"
                target.parent.mkdir(parents=True)
                original = target
                if kind == "directory":
                    target.mkdir()
                    original = target / "custom"
                elif kind == "link":
                    original = root / "custom"
                    target.symlink_to(original)
                original.write_text("custom configuration")
                with patch.object(install.Path, "home", return_value=root):
                    with patch.dict(os.environ, {"CODEX_HOME": str(root / ".codex")}), patch.object(install.shutil, "which", return_value=None):
                        with self.assertRaises((FileExistsError, SystemExit)):
                            install.install_codex([role])
                self.assertEqual(target.is_symlink(), kind == "link")
                self.assertEqual(original.read_text(), "custom configuration")

    def test_antigravity_keeps_other_agents_on_reinstall(self) -> None:
        role = ("lead", "orchestrator", "Lead", "Lead instructions")
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            root = Path(tmp)
            with patch.object(install.Path, "home", return_value=root):
                agents = root / ".gemini" / "config" / "plugins" / "bosco" / "agents"
                lead = agents / "lead" / "agent.md"
                lead.parent.mkdir(parents=True)
                lead.write_text("custom lead instructions")
                with self.assertRaises(FileExistsError):
                    install.install_antigravity([role])
                self.assertEqual(lead.read_text(), "custom lead instructions")

                lead.write_text(install.render_antigravity_agent(*role))
                install.install_antigravity([role])
                custom = agents / "custom" / "agent.md"
                custom.parent.mkdir()
                custom.write_text("custom instructions")
                install.install_antigravity([(*role[:3], "Updated instructions")])
            self.assertEqual(custom.read_text(), "custom instructions")
            self.assertIn("Updated instructions", lead.read_text())


class TestWorkflow(unittest.TestCase):
    def test_blocked_stage_stops_delivery_and_failed_verification_exits(self) -> None:
        script = Path(__file__).with_name("run_feature.py")
        code = compile(script.read_text(), str(script), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
        stages = [
            "Worker: domain", "Worker: adapters", "Lead: Contract Freeze",
            "Worker: client", "Lead: Final Integration", "Independent Verifier",
        ]
        for failing in [*stages, None]:
            with self.subTest(failing=failing), tempfile.TemporaryDirectory() as tmp:
                calls = []

                async def agent(role, **kwargs):
                    calls.append(role)
                    if role == "Independent Verifier":
                        return {"verdict": "FAIL" if role == failing else "PASS"}
                    return {"role": role, "status": "blocked" if role == failing else "done",
                            "handoff_notes": "worker result"}

                async def parallel(items, call):
                    return [await call(item) for item in items]

                scope = dict(
                    WORKSPACES=[tmp],
                    args={"feature_dir": "feature", "goal": "Test", "roles": ["domain", "adapters", "client"]},
                    agent=agent, parallel=parallel, log=lambda _: None, phase=lambda _: None,
                )
                with redirect_stdout(io.StringIO()):
                    if failing:
                        with self.assertRaises(SystemExit) as exited:
                            asyncio.run(eval(code, scope))
                        self.assertNotIn(exited.exception.code, (0, None))
                    else:
                        asyncio.run(eval(code, scope))
                self.assertEqual(calls, stages[:stages.index(failing) + 1] if failing else stages)
