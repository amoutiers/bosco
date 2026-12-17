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
                self.write("checks.json", json.dumps([dict(result, **change)]))
                data = self.check_cli("mod", "--qualify", "--evidence", "checks.json", "--revision", "abc",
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
        self.check_cli("mod", "--qualify", "--evidence", ".git/checks.json", ok=True)
        self.write("missing.py", "# changed")
        self.check_cli("mod", "--qualify", "--evidence", ".git/checks.json", "--revision", rev)
