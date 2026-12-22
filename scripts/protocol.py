"""Explicit caller selection of a versioned qualification attempt."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

import decisions
import receipts as r
import verification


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
    request = dict(version=2, id=name, directory=str(folder), revision=report["revision"],
                   scope=report["scope"], approval=attempt and attempt["approval"],
                   round=attempt and attempt["round"], delivery=attempt and options["id"],
                   requirements=checks, checks=[c["ref"] for c in checks],
                   acceptance=report["acceptance"], producer=options["producer"],
                   policy=options["policy"], dependencies=options["dependencies"],
                   parameters=options["parameters"])
    raw = r.encode(request)
    r.require(len(raw) <= r.META)
    if folder.exists() and attempt and attempt.get("resume"):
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
    rows = r.verify(folder,request,output)
    report["receipt"] = dict(id=name, request=r.digest(raw), wrapper=r.digest(output),
                             manifest=r.decode(output)["sha256"])
    decisions.apply(report,request,rows)
