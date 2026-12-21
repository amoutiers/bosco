import json
import subprocess
import unittest

import test_scope


class Lifecycle(unittest.TestCase):
    setUp = test_scope.Scope.setUp
    write = test_scope.Scope.write
    check_cli = test_scope.Scope.check_cli

    def test_upgrade_rename_retire(self):
        def git(*args):
            return subprocess.check_output(["git", "-C", self.root, "-c", "user.name=Fixture",
                "-c", "user.email=fixture@example.invalid", *args], text=True).strip()

        git("init", "-q")
        self.write(".agents/bosco.policy.cue", test_scope.POLICY + 'binding: unmanaged_globs:["missing.py"]')
        feature = self.write("app/a.feature.cue", test_scope.FEATURE + 'contracts:["../api/a.contract.cue"]')
        contract = self.write("api/a.contract.cue", test_scope.CONTRACT)
        self.write("api/out.py")
        self.write("missing.py")
        report = self.check_cli(".", "--require-verified-by", ok=True)
        self.assertEqual(report["contracts"], [dict(id="api", consumers=["view"],
                         compatibility={"policy":"coordinated"}, referenced_by=["app/a.feature.cue"])])
        git("add", ".")
        git("commit", "-qm", "Legacy specification")
        original = git("rev-parse", "HEAD")
        receipt = self.write(".git/acceptance.json", json.dumps([dict(ref=dict(kind="file", target="missing.py"),
                                                                    resolved=True, outcome="PASS", revision=original)]))
        self.check_cli(".", "--require-verified-by", "--evidence", str(receipt), ok=True)
        upgraded = feature.read_text().replace('"missing.py"', '{kind:"file",target:"missing.py"}') + '''
requirements:[{id:"REQ-01",statement:"Emit output.",scenarios:["SC-01"]}]
decisions:[{id:"DEC-01",choice:"Keep output.",rationale:"Legacy consumers."}]
'''
        feature.write_text(upgraded)
        self.check_cli(".", ok=True)
        feature.write_text(upgraded.replace('["SC-01"]', '["SC-02"]'))
        self.assertIn("REFERENCE", self.check_cli(".")["codes"])
        contract.rename(contract.with_name("renamed.contract.cue"))
        feature.write_text(upgraded)
        self.assertIn("REFERENCE", self.check_cli(".")["codes"])
        feature.write_text(upgraded.replace("a.contract", "renamed.contract"))
        self.check_cli(".", ok=True)
        git("add", ".")
        git("commit", "-qm", "Migrate and rename")
        self.check_cli(".", "--qualify", "--evidence", str(receipt))
        self.write("other/b.feature.cue", test_scope.FEATURE.replace('"entry"', '"retained"'))
        git("rm", "-qr", "app", "api")
        self.check_cli(".", ok=True)
        self.assertIn("DEC-01", git("show", "HEAD:app/a.feature.cue"))
        self.assertIn("a.contract", git("show", original + ":app/a.feature.cue"))
        self.assertEqual(json.loads(receipt.read_text())[0]["revision"], original)

    def test_duplicate_identity(self):
        self.write("mod/a.feature.cue", test_scope.FEATURE)
        self.write("else/b.feature.cue", test_scope.FEATURE)
        self.assertIn("DUPLICATE", self.check_cli("mod")["codes"])
