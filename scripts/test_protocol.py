import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import delivery
import protocol
import receipts as r
import test_qualification
import validate_specs


def settings(base, root, runner, name="run"):
    rules = [dict(ref=dict(kind="suite",target="detail"),purpose="diagnostic",capabilities=[])]
    return dict(version=2, id=name, root=str(base), rules=rules, parameters={},
                producer=r.digest(runner.read_bytes()), dependencies=protocol.runtime_inputs(),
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

    def test_actionable_diagnostic(self):
        report=self.cli()
        failure=report["reasons"][-1]
        self.assertEqual((failure["code"],failure["purpose"]),("measured_breach","diagnostic"))
        self.assertEqual(failure["artifacts"],["checks.log"])
        self.assertEqual(failure["stage"],"delivery")
        self.assertEqual(failure["ref"]["target"],"detail")
        self.assertEqual(report["decision"],"PASS")

    def test_malformed_receipt_does_not_expose_runner_output(self):
        self.runner.write_text("#!/bin/sh\necho 'sensitive-value'\n")
        report=self.cli_with_new_pin()
        self.assertNotIn("sensitive-value",json.dumps(report))
        self.assertEqual(report["decision"],"BLOCKED")
        self.assertEqual(report["reasons"][-1]["code"],"invalid_evidence")

    def cli_with_new_pin(self):
        self.config["producer"]=r.digest(self.runner.read_bytes())
        return self.cli()

    def test_environment_pins_and_baseline(self):
        path=self.base/"helper"
        path.write_text("before")
        self.config["dependencies"][str(path)]=r.digest(path.read_bytes())
        path.write_text("after")
        self.assertTrue(self.cli()["failures"])
        path.write_text("before")
        self.config.update(id="regression",rules=[dict(ref=dict(kind="suite",target="detail"),
            purpose="regression",baseline="a"*64,comparator="b"*64,capabilities=["proof"])])
        self.assertEqual(self.cli()["decision"],"BLOCKED")

    def test_receipt_reconciliation(self):
        with patch.dict(os.environ,BOSCO_RUNNER=str(self.runner)):
            def step(**kw):
                return delivery.advance(self.root,dict(run_id="run",qualification_v2=self.config,**kw))
            start=step(feature_dir="total",roles=[],verify_only=True,goal="verify")
            job=step(approval=start["scope"])["job"]
            token=job["token"]
            reply=dict(verdict="PASS",blocking_findings=[],revision=job["revision"],
                       checks_run=["bosco-validate --strict --check-unowned","python3 -B acceptance.py"])
            state=self.root/".git/bosco-v2/run.json"
            original=json.loads(state.read_bytes())
            self.assertEqual(step(token=token,reply=reply)["status"],"PASS")
            original["pending"]["started"]=True
            state.write_text(json.dumps(original))
            self.assertEqual(step(token=token,reply=reply)["status"],"PASS")
            folder=self.base/("run.delivery."+token)
            (folder/"checks.log").write_text("changed")
            self.assertEqual(step()["status"],"BLOCKED")
            (folder/"receipt.json").unlink()
            state.write_text(json.dumps(original))
            self.assertEqual(step(token=token,reply=reply)["status"],"BLOCKED")
            self.assertFalse((folder/"receipt.json").exists())
            state.write_text(json.dumps(original))
            folder.rename(self.base/"lost")
            self.assertEqual(step(token=token,reply=reply)["status"],"BLOCKED")
            self.assertFalse(folder.exists())

    def test_dependency_changes_during_execution(self):
        path=self.base/"helper"
        path.write_text("before")
        self.config["dependencies"][str(path)]=r.digest(path.read_bytes())
        self.runner.write_text(self.runner.read_text()+f"\nPath({str(path)!r}).write_text('after')\n")
        self.assertEqual(self.cli_with_new_pin()["decision"],"BLOCKED")

    def test_legacy_isolation(self):
        import subprocess
        import sys
        import zipfile
        import io
        # Run the actual pre-protocol code when the historical Git object is available.
        source=Path(delivery.__file__).resolve().parents[1]
        archive=subprocess.run(["git","archive","--format=zip","614aa84","scripts","schemas"],
                               cwd=source,capture_output=True)
        if archive.returncode:
            self.skipTest("Historical snapshot absent")
        old=self.base/"legacy"
        zipfile.ZipFile(io.BytesIO(archive.stdout)).extractall(old)
        folder=self.root/".git/bosco-v2"
        folder.mkdir()
        state=folder/"run.json"
        for value in (dict(pending=dict(token="a")),dict(result=dict(status="PASS"))):
            state.write_text(json.dumps(value))
            p=subprocess.run([sys.executable,"-B",str(old/"scripts/delivery.py")],cwd=self.root,
                             input='{"run_id":"run"}',text=True,capture_output=True)
            self.assertEqual(json.loads(p.stdout)["status"],"BLOCKED")
            self.assertEqual(json.loads(state.read_bytes()),value)
        state.unlink()
        (self.root/".git/bosco/run.json").write_text('{"result":{"status":"PASS"}}')
        self.assertEqual(delivery.advance(self.root,dict(run_id="run",qualification_v2=self.config))["status"],
                         "BLOCKED")

    def test_mixed_cli_and_delivery(self):
        import subprocess
        import sys
        pinned=self.root/"acceptance.py"
        self.config["dependencies"][str(pinned)]=r.digest(pinned.read_bytes())
        self.config["dependencies"][str(self.runner)]=r.digest(self.runner.read_bytes())
        statuses={"timing":"PASS","heights":"BLOCKED","physical":"FAIL","numerical":"FAIL",
                  "d51":"FAIL","d51-replay":"PASS","detail":"FAIL"}
        self.runner.write_text(self.runner.read_text().replace(
            '"FAIL" if ref["target"]=="detail" else "PASS"',f'{statuses!r}.get(ref["target"],"PASS")'))
        self.config["producer"]=self.config["dependencies"][str(self.runner)]=r.digest(self.runner.read_bytes())
        for name in set(statuses)-{"detail"}:
            rule=dict(ref=dict(kind="suite",target=name),purpose="mandatory",capabilities=[name])
            if name=="d51-replay":
                rule.update(purpose="regression",baseline=r.digest(pinned.read_bytes()),
                            comparator=self.config["producer"])
            self.config["rules"].append(rule)
        approval=self.base/"config.json"
        approval.write_bytes(r.encode(self.config))
        with patch.dict(os.environ,BOSCO_RUNNER=str(self.runner)):
            cmd=[sys.executable,"-B",str(Path(validate_specs.__file__)),"--json","--qualify",
                 "--qualification-v2",str(approval),"total"]
            proc=subprocess.run(cmd,cwd=self.root,capture_output=True,text=True)
            self.assertEqual(proc.returncode,1)
            report=json.loads(proc.stdout)
            self.assertEqual(report["decision"],"FAIL",report["failures"])
            self.assertEqual(report["capabilities"],{k:v for k,v in statuses.items() if k!="detail"})
            def step(**kw):
                return delivery.advance(self.root,dict(run_id="trial",
                    qualification_v2=self.config|dict(id="trial"),**kw))
            start=step(feature_dir="total",roles=[],verify_only=True,goal="Mixed fixture")
            job=step(approval=start["scope"])["job"]
            result=step(token=job["token"],reply=dict(verdict="PASS",blocking_findings=[],
                revision=job["revision"],checks_run=["bosco-validate --strict --check-unowned",
                                                      "python3 -B acceptance.py"]))
            self.assertNotEqual(result["status"],"PASS")
            self.assertEqual(result["decision"],"FAIL")
            self.assertEqual(result["capabilities"],report["capabilities"])

    def test_v2_contract_diagnostic_and_freeze(self):
        import protocol
        scope=dict(paths=["total"],stage="freeze",contracts={},roles=[])
        report=dict(scope=scope,acceptance={},revision=delivery.head(self.root),failures={},
                    verification=[dict(spec="total/a.contract.cue",id="contract",
                        ref=dict(kind="contract",target="total/a.contract.cue"))])
        protocol.execute(self.root,report,str(self.runner),self.config,{})
        self.assertEqual(len(report["verification"]),1)
        self.assertEqual(report["decision"],"PASS")
        self.config["id"]="next"
        self.runner.write_text(self.runner.read_text().replace("discrepancies=[]",'discrepancies=["wrong_dto"]'))
        self.config["producer"]=r.digest(self.runner.read_bytes())
        with self.assertRaises(ValueError):
            protocol.execute(self.root,report,str(self.runner),self.config,{})

    def test_reject_changed_obligations_before_execution(self):
        with patch.dict(os.environ,BOSCO_RUNNER=str(self.runner)):
            start=delivery.advance(self.root,dict(run_id="run",qualification_v2=self.config,
                feature_dir="total",roles=[],verify_only=True,goal="verify"))
            plan=start["plan"]
            self.assertTrue(plan["frozen_checks"])
            plan["frozen_checks"]["delivery"]=[]
            result=delivery.qualify(self.root,plan,delivery.head(self.root),attempt=dict(
                token="a"*24,approval=delivery.digest(plan),round=0))
            self.assertTrue(result["failures"])
            self.assertFalse((self.base/("run.delivery."+"a"*24)).exists())

    def test_corrupt_manifest_blocks_both_paths(self):
        self.runner.write_text(self.runner.read_text()+'\n(folder/"manifest.json").write_text("{}")\n')
        report=self.cli_with_new_pin()
        self.assertEqual(report["decision"],"BLOCKED")
        self.assertEqual(report["reasons"][0]["code"],"invalid_evidence")
        with patch.dict(os.environ,BOSCO_RUNNER=str(self.runner)):
            def step(**kw):
                return delivery.advance(self.root,dict(run_id="delivery",
                    qualification_v2=self.config|dict(id="delivery"),**kw))
            start=step(feature_dir="total",roles=[],verify_only=True,goal="Rejected fixture")
            job=step(approval=start["scope"])["job"]
            result=step(token=job["token"],reply=dict(verdict="PASS",blocking_findings=[],
                revision=job["revision"],checks_run=["bosco-validate --strict --check-unowned",
                                                      "python3 -B acceptance.py"]))
            self.assertEqual(result["status"],"BLOCKED")
            self.assertEqual(result["reasons"][0]["code"],"invalid_evidence")
