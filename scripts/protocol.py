"""Explicit caller selection of a versioned qualification attempt."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

import decisions
import receipts as r
import verification


def ordered(required,rules):
    return sorted(decisions.select(required,rules),key=r.encode)


def config(path):
    if path is None:
        return None
    data = r.decode(r.read(path.parent, path.name, r.META))
    r.require(isinstance(data,dict))
    return data


def prepare(root, options, runner):
    r.require(isinstance(options,dict) and set(options) == {
        "version","id","root","policy","producer","dependencies","parameters","rules"})
    r.require(type(options["version"]) is int and options["version"] == 2, "wrong_protocol")
    r.require(re.fullmatch(r"[a-zA-Z0-9_-]{1,96}",options["id"]))
    base = Path(options["root"])
    r.require(base.is_absolute() and base.resolve(strict=True) == base and base.is_dir()
              and not base.is_relative_to(root), "untrusted_root")
    r.require(options["producer"] and verification.producer(runner) == options["producer"],
              "changed_producer")
    policy = root/".agents/bosco.policy.cue"
    r.require(r.digest(policy.read_bytes()) == options["policy"], "changed_policy")
    r.require(isinstance(options["rules"],list) and isinstance(options["dependencies"],dict)
              and isinstance(options["parameters"],dict))
    check_environment(options)
    return base


def execute(root, report, runner, options, binding, attempt=None):
    runner = runner or os.environ.get("BOSCO_RUNNER")
    base = prepare(root, options, runner)
    stage = report["scope"]["stage"]
    name = options["id"]
    if attempt:
        name += "." + stage + "." + attempt["token"]
    folder = base/name
    rules = [] if stage == "freeze" else binding.get("qualification_v2", []) + options["rules"]
    required = [item["ref"] for item in report["verification"]]
    checks = decisions.select(required, rules)
    if attempt:
        r.require(sorted(checks,key=r.encode)==attempt["checks"],"changed_obligations")
    for rule in checks:
        if rule["purpose"] == "regression":
            r.require({rule["comparator"],rule["baseline"]} <= set(options["dependencies"].values()),
                      "changed_dependency")
    request = dict(version=2, id=name, directory=str(folder), revision=report["revision"],
                   scope=report["scope"], approval=attempt and attempt["approval"],
                   round=attempt and attempt["round"], delivery=attempt and options["id"],
                   requirements=checks, checks=[c["ref"] for c in checks],
                   acceptance=report["acceptance"], producer=options["producer"],
                   policy=options["policy"], dependencies=options["dependencies"],
                   parameters=options["parameters"])
    raw = r.encode(request)
    r.require(len(raw) <= r.META)
    if attempt and attempt.get("resume"):
        r.require(r.read(folder,"request.json",r.META) == raw, "attempt_mismatch")
        output = r.read(folder,"receipt.json",r.META)
    else:
        folder.mkdir(mode=0o700)
        r.atomic(folder/"request.json",raw)
        with tempfile.TemporaryFile() as stdout:
            result = subprocess.run([runner], input=raw, stdout=stdout, stderr=subprocess.DEVNULL, cwd=root)
            r.require(result.returncode == 0, "execution_failed")
            stdout.seek(0)
            output = stdout.read(r.META+1)
        r.require(r.read(folder,"receipt.json",r.META) == output, "unpublished_result")
    verification.current_revision(root, report["revision"])
    prepare(root, options, runner)
    r.require(folder.resolve() == folder and r.read(folder,"request.json",r.META) == raw)
    manifest = {}
    rows = r.verify(folder,request,output,manifest)
    report["receipt"] = dict(id=name, request=r.digest(raw), wrapper=r.digest(output),
                             manifest=r.decode(output)["sha256"])
    decisions.apply(report,request,rows)
    reasons(report,request,rows,manifest)


def invalid(report, root, stage, exc):
    code = {"execution_failed":"execution_failed","unavailable_inputs":"unavailable_inputs",
            "changed_dependency":"changed_environment","changed_producer":"changed_environment",
            "changed_policy":"changed_environment","unsupported_environment":"unsupported_environment"}
    reason = code.get(str(exc), "invalid_evidence")
    report.update(decision="BLOCKED", capabilities={}, reasons=[
        dict(code=reason, stage=stage, source="bosco", scope=report.get("scope",{}).get("paths",[]))])
    report["failures"].setdefault(str(root), []).append("Verification evidence: "+reason)


def reasons(report, request, rows, manifest):
    reasons = []
    failed = {a["path"] for a in manifest["artifacts"] if a["exit"]}
    for check,row,files in zip(request["requirements"], rows, manifest["links"], strict=True):
        if row["resolved"] and row["outcome"]=="PASS":
            continue
        if failed.intersection(files):
            code = "execution_failed"
        elif not row["resolved"] or row["reason"] in ("missing_inputs","unavailable_inputs"):
            code = "unavailable_inputs"
        else:
            code = "measured_breach" if row["outcome"] == "FAIL" else "pending_acceptance"
        reasons.append(dict(code=code,stage=request["scope"]["stage"],scope=request["scope"]["paths"],
                            ref=row["ref"],capabilities=check["capabilities"],purpose=check["purpose"],
                            source="runner",artifacts=files,attempt=request["id"]))
    report["reasons"]=reasons


def runtime_inputs():
    """Called by the approving process. Pin this snapshot before allowing any worker."""
    import shutil
    import sys
    import doctor
    cue=shutil.which("cue")
    r.require(cue and sys.version_info >= (3,10), "unsupported_environment")
    paths=[Path(sys.executable).resolve(),Path(cue).resolve()]
    for pattern in ("scripts/*.py","schemas/*.cue","plugin.json"):
        paths.extend(p for p in doctor.ROOT.glob(pattern) if not p.name.startswith("test_"))
    return {str(p):file_digest(p) for p in sorted(paths)}


def file_digest(path):
    import hashlib
    r.require(path.is_absolute() and path.resolve()==path and path.is_file(), "changed_dependency")
    h=hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()


def check_environment(options):
    deps=options["dependencies"]
    runtime=runtime_inputs()
    r.require(runtime.items()<=deps.items(),"changed_dependency")
    for path,sha in deps.items():
        if path not in runtime:
            r.require(file_digest(Path(path))==sha,"changed_dependency")
    for name,value in options["parameters"].items():
        r.require(re.fullmatch("[A-Z_][A-Z_0-9]*",name) and
                  not re.search("TOKEN|SECRET|PASS|KEY|CREDENTIAL",name) and
                  isinstance(value,str) and os.environ.get(name)==value,"changed_dependency")


def recheck(root, state):
    options=state["plan"]["qualification_v2"]
    base=prepare(root,options,os.environ.get("BOSCO_RUNNER"))
    for name in ("freeze","qualification"):
        if name not in state:
            continue
        previous=state[name]
        if "receipt" not in previous:
            r.require(previous["failures"],"missing_receipt")
            continue
        receipt=previous["receipt"]
        stage="freeze" if name=="freeze" else "delivery"
        r.require(re.fullmatch(re.escape(options["id"]+"."+stage+".")+r"[a-f0-9]{24}",receipt["id"]))
        folder=base/receipt["id"]
        raw=r.read(folder,"request.json",r.META)
        wrapper=r.read(folder,"receipt.json",r.META)
        r.require(r.digest(raw)==receipt["request"] and r.digest(wrapper)==receipt["wrapper"])
        request=r.decode(raw)
        r.require(request["id"]==receipt["id"] and request["delivery"]==options["id"]
                  and request["approval"]==state["scope"] and request["revision"]==previous["revision"]
                  and request["scope"]["stage"]==stage)
        rows=r.verify(folder,request,wrapper)
        decision,caps=decisions.decide(request["requirements"],rows)
        r.require(previous["decision"]==decision and previous["capabilities"]==caps)
        if state.get("result",{}).get("status")=="PASS":
            r.require(decision=="PASS")
    if state.get("result",{}).get("status")=="PASS":
        r.require("receipt" in state.get("qualification",{}))
        if state["plan"]["contracts"] and not state["plan"]["verify_only"]:
            r.require("receipt" in state.get("freeze",{}))
