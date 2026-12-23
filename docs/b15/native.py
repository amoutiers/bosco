"""Replay B15 Rust observations through the native document contract in a temporary project."""
import json
from pathlib import Path
import subprocess

from test_protocol import Protocol, settings
import receipts
import validate_specs


# This trusted fixture reports Rust outcomes, never the expected values from the request.
PRODUCER = '''
from pathlib import Path
from receipts import decode, encode, publish

request = decode(sys.stdin.buffer.read())
folder = Path(request["directory"])
rows = []
for ref in request["checks"]:
    row = dict(ref=ref, resolved=True, outcome="PASS", reason="measured", discrepancies=[])
    if ref["kind"] == "contract":
        cases = observed[ref["target"]]
        row["observations"] = {name: outcome for name, outcome in cases.items()
                               if request["scope"]["stage"] == "delivery" or "/write/" in name}
    rows.append(row)
(folder/"results.json").write_bytes(encode(observed))
sys.stdout.buffer.write(publish(folder, request, rows, [["results.json"] for _ in rows], {}))
'''


def main():
    claims = Path(__file__).parent / "bis/claims.cue"
    formats = json.loads(subprocess.check_output(["cue", "export", claims]))
    fixture = Protocol("test_explicit_and_no_reuse")
    try:
        fixture.setUp()
        observed = {}
        for name, spec in formats.items():
            writes = ({"current": {"declarations": "accept"}} if spec.pop("production") == "declarations"
                      else {"current": {"readback": "accept", "reject_malformed_on_readback": "reject"},
                            "previous": {"refuse_upgrade": "reject"}})
            spec.update(type="schema", id=name, write_cases=writes,
                        summary=f"Validate {name} profiles.", done_when=["Check all profiles."])
            path = f"total/{name}.schema.cue"
            (fixture.root/path).write_text(json.dumps(spec))
            observed[path] = {}
        subprocess.run(["git", "add", "total"], cwd=fixture.root, check=True)
        subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                        "commit", "-qm", "Document profiles"], cwd=fixture.root, check=True)
        readings = dict(line.split() for line in Path("readings").read_text().splitlines())
        for case in Path("results").read_text().splitlines():
            name, key = case.split("/", 1)
            if "/read/" in key:
                accepted = json.loads(readings[case])
            else:
                # The probe emits write case IDs only after checking the exact result.
                accepted = key.endswith(("/readback", "/declarations"))
            observed[f"total/{name}.schema.cue"][key] = "accept" if accepted else "reject"
        fixture.runner.write_text(
            f"#!/usr/bin/env python3\nimport sys\nsys.path.insert(0,{str(Path(receipts.__file__).parent)!r})\n"
            f"observed={observed!r}\n" + PRODUCER)
        for stage, count in (("freeze", 5), ("delivery", 14)):
            config = settings(fixture.base, fixture.root, fixture.runner, stage)
            config["rules"] = []
            report = validate_specs.validate_report(
                [fixture.root/"total"], fixture.root, qualify=True, stage=stage, approved_base="HEAD",
                runner=str(fixture.runner), v2=config)
            if report.get("decision") != "PASS" or report["failures"] or "receipt" not in report:
                raise RuntimeError(report["failures"])
            if sum(map(len, report["document_cases"].values())) != count:
                raise RuntimeError("Unexpected document coverage")
            print("native", stage, count, "PASS")
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()
