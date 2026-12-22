import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import delivery
import receipts as r
import test_qualification
import validate_specs


def settings(base, root, runner, name="run"):
    rules = [dict(ref=dict(kind="suite",target="detail"),purpose="diagnostic",capabilities=[])]
    return dict(version=2, id=name, root=str(base), rules=rules, parameters={},
                producer=r.digest(runner.read_bytes()), dependencies={},
                policy=r.digest((root/".agents/bosco.policy.cue").read_bytes()))


class Protocol(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base/"repo"
        self.root.mkdir()
        test_qualification.seed(self.root)
        self.runner = self.base/"runner"
        self.runner.write_text(f"""#!/usr/bin/env python3
import sys
from pathlib import Path
sys.path.insert(0,{str(Path(r.__file__).parent)!r})
from receipts import decode,publish
req=decode(sys.stdin.buffer.read())
folder=Path(req["directory"])
(folder/"checks.log").write_text("ok")
rows=[dict(ref=ref, resolved=True, outcome="FAIL" if ref["target"]=="detail" else "PASS",
           reason="measured", discrepancies=[]) for ref in req["checks"]]
sys.stdout.buffer.write(publish(folder,req,rows,[["checks.log"] for _ in rows],{{}}))
""")
        self.runner.chmod(0o700)
        self.config = settings(self.base,self.root,self.runner)

    def cli(self):
        return validate_specs.validate_report([self.root/"total"], self.root, qualify=True,
                                              runner=str(self.runner), v2=self.config)

    def test_explicit_and_no_reuse(self):
        report = self.cli()
        self.assertFalse(report["failures"], report)
        self.assertEqual(report["decision"], "PASS")
        self.assertEqual(report["verification"][-1]["coverage"], "NONE")
        self.assertTrue(self.cli()["failures"])
        self.config.update(version=1,id="bad")
        self.assertTrue(self.cli()["failures"])

    def test_delivery(self):
        with patch.dict(os.environ,BOSCO_RUNNER=str(self.runner)):
            def step(**kw):
                return delivery.advance(self.root,dict(run_id="run", qualification_v2=self.config, **kw))
            start=step(feature_dir="total", roles=[], goal="verify", verify_only=True)
            self.assertIn("qualification_v2",start["plan"])
            job=step(approval=start["scope"])["job"]
            result=step(token=job["token"],reply=dict(verdict="PASS",blocking_findings=[],
                revision=job["revision"],checks_run=["bosco-validate --strict --check-unowned",
                                                      "python3 -B acceptance.py"]))
            self.assertEqual(result["status"],"PASS",result)
            self.assertTrue((self.root/".git/bosco-v2/run.json").is_file())
            self.assertFalse((self.root/".git/bosco/run.json").exists())
