import json
import subprocess
import unittest

import test_scope


class Verification(unittest.TestCase):
    setUp = test_scope.Scope.setUp
    write = test_scope.Scope.write
    check_cli = test_scope.Scope.check_cli

    def test_missing_legacy(self):
        self.write("mod/a.feature.cue", test_scope.FEATURE)
        self.assertIn("VERIFICATION", self.check_cli("mod", "--require-verified-by")["codes"])
        self.write("missing.py")
        self.check_cli("mod", "--require-verified-by", ok=True)

    def test_resolution_and_results(self):
        self.write("tests.py")
        ref = dict(kind="test", target="test_core", file="tests.py")
        self.write("mod/a.feature.cue", test_scope.FEATURE.replace('"missing.py"', json.dumps(ref)))
        self.write("mod/src/core.py")
        self.write("mod/a.domain.cue", test_scope.DOMAIN.replace('"core_test"', json.dumps(ref)))
        result = dict(ref=ref, resolved=True, outcome="PASS", revision="abc")
        for change, state in [
            ({}, "PASS"), (dict(resolved=False), "UNRESOLVED"), (dict(revision="old"), "STALE"),
            (dict(ref=dict(ref, target="renamed")), "UNRESOLVED"),
            *((dict(outcome=o), o) for o in ("FAIL", "SKIPPED", "BLOCKED", "NOT_RUN", "DISABLED")),
        ]:
            with self.subTest(state=state):
                runner(self.root, "rows = []" if "ref" in change else f"rows[0].update({change!r})")
                data = self.check_cli("mod", "--qualify", "--runner", str(self.root / ".git/runner"), "--revision", "abc",
                                      ok=state == "PASS")
                self.assertEqual([x["state"] for x in data["verification"]], [state, state])
        self.write("checks.json", json.dumps([result, result]))
        self.check_cli("mod", "--qualify", "--evidence", "checks.json", "--revision", "abc")

    def test_manual_unresolved(self):
        self.write("mod/a.feature.cue", test_scope.FEATURE.replace('"missing.py"', '{kind:"manual",target:"device"}'))
        data = self.check_cli("mod", ok=True)
        self.assertEqual(data["verification"][0]["state"], "DECLARED")
        self.check_cli("mod", "--qualify", "--revision", "abc")

    def test_git_head_and_dirty_tree(self):
        def git(*args):
            return subprocess.check_output(["git", *args], cwd=self.root, text=True).strip()
        git("init", "-q")
        self.write("mod/a.feature.cue", test_scope.FEATURE)
        self.write("missing.py")
        git("add", ".")
        git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "base")
        rev = git("rev-parse", "HEAD")
        self.write(".git/checks.json", json.dumps([dict(ref=dict(kind="file", target="missing.py"),
                                                       resolved=True, revision=rev, outcome="PASS")]))
        self.check_cli("mod", "--qualify", "--evidence", ".git/checks.json")
        self.check_cli("mod", "--qualify", "--runner", str(runner(self.root)), ok=True)
        self.write("missing.py", "# changed")
        self.check_cli("mod", "--qualify", "--runner", str(runner(self.root)), "--revision", rev)

    def test_multiple_refs_and_trust(self):
        self.write("mod/a.feature.cue", test_scope.FEATURE.replace('"missing.py"', '["front","back"]'))
        self.write("mod/a.domain.cue", test_scope.DOMAIN.replace('"core_test"', '["front","back"]'))
        self.write("mod/src/core.py")
        self.write(".agents/bosco.policy.cue", test_scope.POLICY + '''
binding: acceptance: {
 architecture: {applicable:true}
 native: {applicable:true}
 visual: {applicable:false, reason:"No rendering"}
}
''')
        args = ["mod", "--qualify", "--revision", "abc", "--runner", str(self.root / ".git/runner")]
        for edit in ["", "rows.pop(0)", "rows.pop(1)", "rows.pop()", "rows.append(rows[0])",
                     "rows[0]['producer']='other'", "rows[0]['scope']=[]", "rows[0]['output']=''",
                     "rows[0]['revision']='old'",
                     *[f"rows[0]['outcome']='{v}'" for v in ("SKIPPED","FAIL","BLOCKED","DISABLED","NOT_RUN")]]:
            with self.subTest(edit=edit):
                runner(self.root, edit)
                report = self.check_cli(*args, ok=not edit)
                self.assertEqual(len(report["verification"]), 6)
                if edit.startswith("rows.pop(") and edit != "rows.pop()":
                    self.assertIn("PARTIAL", [v["coverage"] for v in report["verification"]])

    def test_nested_snapshot_does_not_inherit_parent_revision(self):
        subprocess.run(["git","init","-q"], cwd=self.root, check=True)
        subprocess.run(["git","-c","user.name=Fixture","-c","user.email=fixture@example.invalid",
                        "commit","--allow-empty","-qm","outer"], cwd=self.root, check=True)
        nested = self.root / "snapshot"
        self.write("snapshot/.git/placeholder")
        import verification
        self.assertEqual(verification.current_revision(nested, "snapshot-id"), "snapshot-id")


def runner(root, edit=""):
    """Synthetic trusted producer for protocol tests only."""
    script = root / ".git/runner"
    script.write_text("""#!/usr/bin/env python3
import json, sys
request = json.load(sys.stdin)
rows = [dict(ref=ref, revision=request["revision"], scope=request["scope"], producer=request["producer"],
             resolved=True, outcome="PASS", output="fixture log") for ref in request["checks"]]
""" + edit + "\nprint(json.dumps(rows))\n")
    script.chmod(0o755)
    return script
