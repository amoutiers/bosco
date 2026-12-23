"""Exercise contract coverage through Bosco v2 in a disposable reference repo."""
from pathlib import Path
import subprocess

from test_protocol import Protocol, settings
from test_scope import CONTRACT
import receipts as r
import validate_specs


# Pin expected and observed case lists in the producer for each isolated trial.
# Unrelated checks in the reference repository are synthetic routing controls.
PRODUCER = '''
from receipts import decode, encode, publish
from pathlib import Path

request = decode(sys.stdin.buffer.read())
folder = Path(request["directory"])
stage = request["scope"]["stage"]
def select(cases):
    return sorted(c for c in cases if stage == "delivery" or "/write/" in c)

expected = select(approved)
actual = select(observed)
(folder/"cases.json").write_bytes(encode(dict(expected=expected, observed=actual)))
rows = []
for ref in request["checks"]:
    contract = ref["kind"] == "contract"
    missing = contract and not available
    mismatch = contract and not missing and actual != expected
    rows.append(dict(ref=ref, resolved=not missing,
                     outcome="BLOCKED" if missing else "FAIL" if mismatch else "PASS",
                     reason="missing_inputs" if missing else "measured",
                     discrepancies=["case_mismatch"] if mismatch else []))
sys.stdout.buffer.write(publish(folder, request, rows, [["cases.json"] for _ in rows], {}))
'''


def trial(fixture, stage, label, approved, observed, wanted):
    fixture.runner.write_text(
        f"#!/usr/bin/env python3\nimport sys\nsys.path.insert(0,{str(Path(r.__file__).parent)!r})\n"
        f"approved={approved!r}\nobserved={observed!r}\navailable={label != 'missing'!r}\n"
        + PRODUCER)
    rule = dict(ref=dict(kind="suite", target="read-v2"), purpose="mandatory",
                capabilities=["formats"])
    config = settings(fixture.base, fixture.root, fixture.runner, stage + "-" + label)
    config["rules"] = [rule]
    report = validate_specs.validate_report(
        [fixture.root / "total"], fixture.root, qualify=True, stage=stage,
        runner=str(fixture.runner), v2=config)
    refs = [item["ref"] for item in report["verification"]]
    if report.get("decision") != wanted or "receipt" not in report:
        raise RuntimeError(report["failures"])
    if (rule["ref"] in refs) != (stage == "delivery"):
        raise RuntimeError("Stage routing changed. Reassess B15.")
    if dict(kind="contract", target="total/api.contract.cue") not in refs:
        raise RuntimeError("Missing contract check")
    print(stage, label, wanted, "suite routed", rule["ref"] in refs)


def main():
    fixture = Protocol("test_explicit_and_no_reuse")
    try:
        fixture.setUp()
        contract = fixture.root / "total/api.contract.cue"
        contract.write_text(CONTRACT.replace('generated_artifacts:["out.py"]', ""))
        subprocess.run(["git", "add", "total/api.contract.cue"], cwd=fixture.root, check=True)
        subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                        "commit", "-qm", "Contract fixture"], cwd=fixture.root, check=True)
        approved = Path(__file__).with_name("required.txt").read_text().splitlines()
        observed = Path("results").read_text().splitlines()
        for stage in ("freeze", "delivery"):
            trial(fixture, stage, "complete", approved, observed, "PASS")
            trial(fixture, stage, "missing", approved, [], "BLOCKED")
            for label, case in [("yaml", "yaml/seven/publisher/write/declarations"),
                                ("sqlite", "sqlite/v2/creator/write/refuse_upgrade")]:
                trial(fixture, stage, label, approved, [c for c in observed if c != case], "FAIL")
            trial(fixture, stage, "reader", approved,
                  [c for c in observed if c != "sqlite/v2/validator/read/validate"],
                  "PASS" if stage == "freeze" else "FAIL")
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()
