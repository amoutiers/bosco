"""Public contract forms and document qualification through both protocols."""
import os
import subprocess
import unittest
from unittest.mock import patch

import delivery
import documents
import test_protocol
import validate_specs
import test_scope
from test_verification import runner

DOC = '''type: "schema"
id: "station-format"
summary: "Station catalogue compatibility."
producer: "creator"
consumers: ["reader", "inspector"]
current: "v3"
compatibility: {
    policy: "versioned"
    readable: ["v1", "v2", "v3"]
    rejected: ["v4"]
}
write_cases: {
    current: {readback: "accept", malformed: "reject"}
    previous: upgrade: "reject"
}
done_when: ["All profile checks pass."]
'''

EDIT = '''
for row in rows:
    row["discrepancies"] = []
    row["observations"] = dict(request["scope"]["document_cases"][row["ref"]["target"]])
'''


class Documents(unittest.TestCase):
    setUp = test_scope.Scope.setUp
    write = test_scope.Scope.write
    check_cli = test_scope.Scope.check_cli

    def test_contract_rejects_document_variant(self):
        self.write("mod/a.contract.cue", DOC.replace('type: "schema"', 'type: "contract"\nvariant: "document"'))
        self.check_cli("mod")

    def test_shapes(self):
        path = self.write("mod/a.schema.cue", DOC)
        spec = self.check_cli("mod", ok=True)["surfaces"]["mod/a.schema.cue"]
        self.assertEqual(len(documents.cases(spec, "freeze")), 4)
        cases = documents.cases(spec, "delivery")
        self.assertEqual(len(cases), 12)
        self.assertEqual(cases["v4/reader/read/validate"], "reject")
        self.assertEqual(cases["v2/inspector/read/validate"], "accept")
        for mutation in [DOC + 'transport: "library"', DOC.replace('"v4"', '"v1"'),
                         DOC.replace('"v4"', '"v4","v4"'), DOC.replace('current: "v3"', 'current: "v4"'),
                         DOC.replace('"inspector"', '"reader"'), DOC.replace('type: "schema"', 'type: "contract"'),
                         DOC.replace('readback:', '"bad/name":'),
                         DOC.replace('readback: "accept", malformed: "reject"', '')]:
            with self.subTest(mutation=mutation):
                path.write_text(mutation)
                self.check_cli("mod")

    def test_legacy_runner(self):
        self.write("mod/a.schema.cue", DOC)
        for stage in ("freeze", "delivery"):
            args = ["mod", "--qualify", "--revision", "snapshot", "--stage", stage]
            for change in ("", 'del row["observations"]', 'row["observations"].popitem()',
                           'row["observations"]["extra"] = "accept"',
                           'row["observations"]["v3/creator/write/readback"] = "reject"'):
                with self.subTest(stage=stage, change=change):
                    self.check_cli(*args, "--runner", str(runner(self.root, EDIT + change)),
                                   ok=not change)

    def test_duplicate_observation(self):
        self.write("mod/a.schema.cue", DOC)
        script = runner(self.root, EDIT)
        script.write_text(script.read_text().replace(
            "print(json.dumps(rows))",
            """print(json.dumps(rows).replace('"observations": {', '"observations": {"v3/creator/write/readback": "reject",'))"""))
        report = self.check_cli("mod", "--qualify", "--runner", str(script), "--revision", "snapshot")
        self.assertIn("Duplicate field", str(report["failures"]))

    def test_baseline(self):
        def git(*args):
            subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                            *args], cwd=self.root, check=True)
        git("init", "-q")
        path = self.write("mod/a.schema.cue", DOC)
        git("add", ".")
        git("commit", "-qm", "approved")
        for old in ['"v2", ', ', "inspector"', '    previous: upgrade: "reject"']:
            path.write_text(DOC.replace(old, ""))
            for option in ("--base", "--approved-base"):
                self.assertIn("Removed document", str(self.check_cli(".", option, "HEAD")))
        path.write_text(DOC.replace('"v2", ', '"v2", "v0", '))
        self.check_cli(".", "--base", "HEAD", ok=True)
        path.unlink()
        self.assertIn("Removed or replaced", str(self.check_cli(".", "--base", "HEAD")))


class DocumentProtocol(unittest.TestCase):
    def setUp(self):
        fixture = test_protocol.Protocol("test_explicit_and_no_reuse")
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.fixture = fixture
        root = fixture.root
        (root/"total/doc.schema.cue").write_text(DOC)
        subprocess.run(["git", "add", "."], cwd=root, check=True)
        subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                        "commit", "-qm", "approved"], cwd=root, check=True)
        self.original = fixture.runner.read_text()

    def produce(self, change, name):
        fixture = self.fixture
        marker = "sys.stdout.buffer.write"
        edit = '''
for row in rows:
    if row["ref"]["kind"] == "contract":
        row["observations"] = dict(req["scope"]["document_cases"][row["ref"]["target"]])
        ''' + change + "\n"
        fixture.runner.write_text(self.original.replace(marker, edit + marker))
        return test_protocol.settings(fixture.base, fixture.root, fixture.runner, name)

    def test_receipt_requires_complete_observations(self):
        for stage in ("freeze", "delivery"):
            for name, change, expected in (
                ("matched", "pass", "PASS"),
                ("old", 'del row["observations"]', "BLOCKED"),
                ("missing", 'row["observations"].popitem()', "BLOCKED"),
                ("wrong", 'row["observations"]["v3/creator/write/readback"]="reject"', "BLOCKED"),
                ("failed", 'row.update(outcome="FAIL", discrepancies=["mismatch"])', "FAIL"),
            ):
                with self.subTest(stage=stage, name=name):
                    config = self.produce(change, name + stage)
                    report = validate_specs.validate_report(
                        [self.fixture.root/"total"], self.fixture.root, stage=stage, qualify=True,
                        runner=str(self.fixture.runner), v2=config, approved_base="HEAD")
                    self.assertEqual(report["decision"], expected, report)
                    self.assertEqual(report["scope"]["approved_base"], report["revision"])

    def test_approval_and_replay(self):
        cfg = self.produce("pass", "docs")
        with patch.dict(os.environ, BOSCO_RUNNER=str(self.fixture.runner)):
            def step(**kw):
                return delivery.advance(self.fixture.root, dict(run_id="docs", qualification_v2=cfg, **kw))
            start = step(feature_dir="total", roles=[], goal="verify", verify_only=True,
                         approved_base="HEAD")
            plan = start["plan"]
            self.assertEqual(plan["approved_base"], plan["base"])
            for stage, count in (("freeze", 4), ("delivery", 12)):
                self.assertEqual(len(plan["document_cases"][stage]["total/doc.schema.cue"]), count)
            job = step(approval=start["scope"])["job"]
            result = step(token=job["token"], reply=dict(verdict="PASS", blocking_findings=[],
                          revision=job["revision"], checks_run=["bosco-validate --strict --check-unowned",
                                                              "python3 -B acceptance.py"]))
            self.assertEqual(result["status"], "PASS", result)
            self.assertEqual(step()["status"], "PASS")
