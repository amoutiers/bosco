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
import subprocess
import json
import delivery
import test_scope
from test_verification import runner


class TestInstallation(unittest.TestCase):
    def test_read_only_roles(self):
        for role in ("challenger", "verifier"):
            self.assertIn('sandbox_mode = "read-only"', install.render_codex_agent(role, role, role))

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
    write = test_scope.Scope.write

    def git(self, *args, root=None):
        return subprocess.check_output(["git", "-C", root or self.root, *args], text=True).strip()

    def setUp(self):
        test_scope.Scope.setUp(self)
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.write(".agents/bosco.policy.cue", test_scope.POLICY + '''
binding: {roles:{
 domain:{paths:["mod/domain.md","mod/shared/**"],checks:["generate"]}
 adapters:{paths:["mod/adapters.md"],checks:["generate"]}
 client:{paths:["mod/client.md"],checks:["generate"]}
},contention_files:["mod/shared.md","mod/shared/**"],contract_freeze:commands:["generate"]}
''')
        self.write("mod/a.feature.cue", test_scope.FEATURE.replace("missing.py", "test_api"))
        env = patch.dict(os.environ, BOSCO_RUNNER=str(runner(self.root, "for row in rows: row.update(discrepancies=[])")))
        env.start()
        self.addCleanup(env.stop)
        self.write("mod/a.contract.cue", test_scope.CONTRACT)
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.args = dict(run_id="one", goal="Implement", feature_dir="mod", roles=["domain", "adapters", "client"])
        self.steps = ["domain", "adapters", "freeze", "client", "integration", "verifier"]

    def advance(self, **args):
        return delivery.advance(self.root, {"run_id": "one", **args})

    def reply(self, job, **reply):
        return self.advance(token=job["token"], reply=reply)

    def start(self):
        challenge = self.advance(**self.args)["job"]
        self.assertEqual(challenge["step"], "challenger")
        waiting = self.reply(challenge, verdict="APPROVE", blocking_findings=[])
        self.assertEqual(waiting["status"], "NOT_RUN")
        self.assertEqual(self.advance(approval="other"), waiting)
        return self.advance(approval=waiting["scope"])

    def complete(self, job, fail=False, generate=True, shared=False):
        step = job["step"]
        if step == "verifier":
            return self.reply(job, verdict="FAIL" if fail else "PASS", revision=job["revision"],
                              blocking_findings=["bad logic"] if fail else [],
                              checks_run=["bosco-validate --strict --check-unowned"])
        work = Path(job["worktree"])
        if step in delivery.ROLES:
            self.assertNotEqual(work, self.root)
            (work / "mod" / ("shared.md" if shared else step + ".md")).write_text(job["token"])
        else:
            for h in reversed(json.loads(job["prompt"].split("\n")[-1])["history"]):
                if h["step"] not in delivery.ROLES:
                    break
                self.git("cherry-pick", h["reply"]["commit"])
            if step == "freeze" and generate:
                self.write("mod/out.py")
        self.git("add", ".", root=work)
        if self.git("status", "--porcelain", root=work):
            self.git("commit", "-qm", step, root=work)
        return self.reply(job, status="done", checks_run=["generate"], commit=delivery.head(work),
                          changed_files=self.git("diff", "--name-only", job["revision"], "HEAD", root=work).splitlines())

    def test_rejection_and_pending_recovery(self):
        job = self.advance(**self.args)["job"]
        self.assertEqual(self.advance()["pending"], job)
        self.assertEqual(self.reply(job, verdict="REVISE")["status"], "FAIL")
        self.assertEqual(self.advance()["status"], "FAIL")

    def test_material_change_reopens_approval(self):
        challenge = self.advance(**self.args)["job"]
        waiting = self.reply(challenge, verdict="APPROVE", blocking_findings=[])
        self.assertEqual(self.advance(approval=waiting["scope"], roles=["ui"])["status"], "BLOCKED")
        self.write("mod/a.contract.cue", test_scope.CONTRACT + '\nnotes:"revised"')
        self.git("commit", "-qam", "new contract")
        self.assertEqual(self.advance(approval=waiting["scope"])["status"], "BLOCKED")

    def test_unverified_pass_and_not_run(self):
        self.args.update(verify_only=True, roles=[])
        waiting = self.advance(**self.args)
        job = self.advance(approval=waiting["scope"])["job"]
        self.assertEqual(self.reply(job, verdict="PASS")["status"], "BLOCKED")
        waiting = self.advance(**dict(self.args, run_id="two"))
        job = self.advance(run_id="two", approval=waiting["scope"])["job"]
        self.assertEqual(self.advance(run_id="two", token=job["token"], reply=dict(verdict="NOT_RUN"))["status"], "NOT_RUN")

    def test_blocked_stops_each_stage(self):
        for i, stage in enumerate(self.steps):
            with self.subTest(stage=stage):
                if i:
                    self.tearDown()
                    self.setUp()
                result = self.start()
                for step in self.steps[:i]:
                    result = self.complete(result["job"])
                self.assertEqual(result["job"]["step"], stage)
                self.assertEqual(self.reply(result["job"], status="blocked")["status"], "BLOCKED")
                self.assertEqual(self.advance()["status"], "BLOCKED")

    def test_resume_and_correction_limit(self):
        result = self.start()
        for _ in range(3):
            for step in self.steps:
                self.assertEqual(result["job"]["step"], step)
                self.assertEqual(self.advance()["pending"], result["job"])
                result = self.complete(result["job"], fail=True)
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["rounds"], 2)

    def test_concurrent_edit(self):
        job = self.start()["job"]
        self.write("concurrent.md", "preserve")
        self.assertEqual(self.complete(job)["status"], "BLOCKED")
        self.assertEqual((self.root / "concurrent.md").read_text(), "preserve")

    def test_role_boundaries(self):
        for i, (name, checks, reason) in enumerate([
            ("shared/deep/file.md", ["generate"], "Lead-only"),
            ("client.md", ["generate"], "role"),
            ("domain.md", ["wrong"], "checks"),
            ("new.domain.cue", ["generate"], "specifications"),
        ]):
            with self.subTest(name=name):
                self.args["run_id"] = "one"
                if i:
                    self.setUp()
                job = self.start()["job"]
                work = Path(job["worktree"])
                path = work / "mod" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("edit")
                self.git("add", ".", root=work)
                self.git("commit", "-qm", "edit", root=work)
                result = self.reply(job, status="done", checks_run=checks, commit=delivery.head(work),
                                    changed_files=["mod/" + name])
                self.assertIn(reason, result.get("reason", ""))

    def test_literal_json_and_unresolved_parameters(self):
        for i, value in enumerate(('{"version":2,"meta":{"total":5}}', '{}', '{unknown}',
                                   '{broken', '}', '$var', '<name>', '{"key":"{name}"}')):
            with self.subTest(value=value):
                command = "check {feature_dir} '" + value + "'"
                self.write(".agents/bosco.policy.cue", test_scope.POLICY + """
binding: roles: client: {paths:["mod/client.md"], checks:%s}
""" % json.dumps([command]))
                self.git("commit", "-qam", "Check parameters")
                result = self.advance(**dict(self.args, run_id=str(i), roles=["client"]))
                if i < 2:
                    self.assertEqual(result["status"], "PENDING", result)
                    plan = json.loads(result["job"]["prompt"].splitlines()[-1])["plan"]
                    self.assertEqual(plan["grants"]["client"]["checks"], ["check mod '" + value + "'"])
                else:
                    self.assertIn("Unresolved command", result.get("reason", ""))

    def test_inactive_role_can_be_absent_or_have_checks_only(self):
        self.write(".agents/bosco.policy.cue", test_scope.POLICY + """
binding: roles: {
    adapters: {checks:["generate"]}
    client: {paths:["mod/client.md"], checks:["generate"]}
}
""")
        self.git("commit", "-qam", "Only the client requires a path grant")
        result = self.advance(**dict(self.args, roles=["client"]))
        self.assertEqual(result["status"], "PENDING", result)
        self.assertEqual(result["job"]["step"], "challenger")

    def test_missing_and_overlapping_grants(self):
        self.assertEqual(self.advance(**dict(self.args, roles=["ui"]))["status"], "BLOCKED")
        policy = self.root / ".agents/bosco.policy.cue"
        policy.write_text(policy.read_text().replace("mod/client.md", "mod/*.md"))
        self.git("commit", "-qam", "overlap")
        self.assertEqual(self.advance(**dict(self.args, run_id="overlap"))["status"], "BLOCKED")

    def test_shared_edit(self):
        self.assertEqual(self.complete(self.start()["job"], shared=True)["status"], "BLOCKED")

    def test_freeze_requires_contract_verifier(self):
        runner(self.root)
        result = self.start()
        for _ in range(3):
            result = self.complete(result["job"])
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("discrepancies", result["reason"])

    def test_failed_generation(self):
        result = self.start()
        for _ in range(3):
            result = self.complete(result["job"], generate=False)
        self.assertIn("generation failed", result["reason"])

    def test_qualification_rejects_missing_result_on_resume(self):
        runner(self.root, """for row in rows: row.update(discrepancies=[])
if request["scope"]["stage"] == "delivery": rows.pop()""")
        result = self.start()
        for step in self.steps:
            result = self.complete(result["job"])
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("UNRESOLVED", result["reason"])
        self.assertEqual(result, self.advance())

    def test_interrupted_then_corrected(self):
        result = self.start()
        self.assertEqual(self.advance()["pending"], result["job"])
        for step in self.steps:
            result = self.complete(result["job"], fail=True)
        for step in self.steps:
            result = self.complete(result["job"])
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["rounds"], 1)

    def test_deletion_and_rename_check_original_path(self):
        for rename in (False, True):
            with self.subTest(rename=rename):
                if rename:
                    self.setUp()
                self.write("mod/client.md", "owned by client")
                self.git("add", ".")
                self.git("commit", "-qm", "seed sibling")
                job = self.start()["job"]
                work = Path(job["worktree"])
                paths = ["mod/client.md"]
                if rename:
                    paths.append("mod/domain.md")
                    self.git("mv", *paths, root=work)
                else:
                    self.git("rm", *paths, root=work)
                self.git("commit", "-qm", "remove sibling", root=work)
                result = self.reply(job, status="done", checks_run=["generate"],
                                    commit=delivery.head(work), changed_files=paths)
                self.assertIn("Outside role grant", result["reason"])

    def test_pass_is_terminal(self):
        result = self.start()
        for step in self.steps:
            self.assertEqual(result["job"]["step"], step)
            result = self.complete(result["job"])
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(self.advance(), result)
        self.write("mod/stale.py")
        self.assertEqual(self.advance()["status"], "BLOCKED")

    def guarded_bridge(self, scope, code, reply):
        run = subprocess.run

        def dispatch(argv, **kwargs):
            if argv[-2:] != ["--review", "agy"]:
                return run(argv, **kwargs)
            self.assertTrue(argv[1].endswith("agy_delivery.py"))
            job = json.loads(kwargs["input"])
            self.assertEqual(job["role"], reply[0])
            return subprocess.CompletedProcess(argv, 0, json.dumps(reply[1]))

        with patch.object(subprocess, "run", side_effect=dispatch) as cli:
            try:
                asyncio.run(eval(code, scope))
            finally:
                self.assertTrue(any(c.args[0][-2:] == ["--review", "agy"] for c in cli.call_args_list))

    def test_bridge_rejection_nonzero(self):
        script = Path(__file__).with_name("run_feature.py")
        code = compile(script.read_text(), str(script), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)

        scope = dict(__file__=str(script), WORKSPACES=[str(self.root)], args=self.args,
                     agent=None, phase=lambda _: None)
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as exited:
            self.guarded_bridge(scope, code, ("challenger", {"verdict":"REVISE", "blocking_findings":["scope"]}))
        self.assertEqual(exited.exception.code, 1)

    def test_native_verifier_requires_literal_commands(self):
        script = Path(__file__).with_name("run_feature.py")
        code = compile(script.read_text(), str(script), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
        waiting = self.advance(**dict(self.args, verify_only=True, roles=[]))
        args = dict(run_id="one", approval=waiting["scope"])
        required = "bosco-validate --strict --check-unowned"

        scope = dict(__file__=str(script), WORKSPACES=[str(self.root)], args=args,
                     agent=None, phase=lambda _: None)
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            self.guarded_bridge(scope, code, ("verifier", dict(verdict="PASS", revision=self.git("rev-parse","HEAD"), blocking_findings=[], checks_run=[required + " ."])))
        self.assertEqual(self.advance()["status"], "BLOCKED")

    def test_native_agent_receipt_vocabulary(self):
        script = Path(__file__).with_name("run_feature.py")
        code = compile(script.read_text(), str(script), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
        calls = []

        async def agent(**kwargs):
            calls.append(kwargs["type_name"])
            fields = kwargs["schema"]["properties"]
            self.assertEqual(fields["status"]["enum"], ["done", "blocked"])
            self.assertIn("done", kwargs["prompt"])
            return dict(status="blocked")

        scope = dict(__file__=str(script), WORKSPACES=[str(self.root)], args=self.args,
                     agent=agent, phase=lambda _: None)
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            self.guarded_bridge(scope, code, ("challenger", dict(verdict="APPROVE", blocking_findings=[])))
        state = json.loads((self.root / ".git/bosco/one.json").read_text())
        scope["args"] = dict(run_id="one", approval=state["scope"])
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            asyncio.run(eval(code, scope))
        self.assertEqual(calls, ["domain"])
