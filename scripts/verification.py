"""Consume project-produced check results without executing project commands."""
import documents
import json
import hashlib
import os
from pathlib import Path
import subprocess

KINDS = {"contract", "file", "test", "suite", "visual", "manual", "native"}
OUTCOMES = {"PASS", "FAIL", "SKIPPED", "BLOCKED", "NOT_RUN", "DISABLED"}


def normalize(ref):
    if isinstance(ref, str):
        return {"kind": "test" if "::" in ref or "/" not in ref and "." not in ref else "file",
                "target": ref}
    return ref


def test_file(root, ref):
    """Only explicit test and suite source paths identify external test harnesses."""
    if (isinstance(ref, dict) and ref.get("kind") in ("test", "suite")
            and isinstance(ref.get("file"), str) and ref["file"]):
        return (root / ref["file"]).resolve()
    return None


def read_evidence(path):
    if not path:
        return {}
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    return parse_rows(rows)


def parse_rows(rows):
    if not isinstance(rows, list):
        raise ValueError("expected an array of check results")
    checks = {}
    for row in rows:
        if not isinstance(row, dict) or type(row.get("resolved")) is not bool:
            raise ValueError("expected a boolean resolved field")
        ref = row.get("ref")
        if (not isinstance(ref, dict) or ref.get("kind") not in KINDS or not ref.get("target")
                or not isinstance(ref["target"], str) or set(ref) - {"kind", "target", "file"}
                or "file" in ref and not isinstance(ref["file"], str)):
            raise ValueError("invalid check reference")
        key = json.dumps(ref, sort_keys=True)
        if key in checks:
            raise ValueError(f"duplicate check result for {key}")
        if (row.get("outcome") not in OUTCOMES or not isinstance(row.get("revision"), str)
                or not row["revision"].strip()):
            raise ValueError("invalid check outcome or revision")
        checks[key] = row
    return checks


def current_revision(root, requested):
    if (root / ".git").exists():
        head = subprocess.run(["git", "rev-parse", "--show-toplevel", "HEAD"], cwd=root, capture_output=True, text=True)
        if head.returncode == 0 and Path(head.stdout.splitlines()[0]).resolve() == root.resolve():
            revision = head.stdout.splitlines()[-1]
            status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                                    cwd=root, capture_output=True, text=True)
            if status.returncode or status.stdout:
                raise ValueError("qualification requires a clean working tree")
            if requested and requested != revision:
                raise ValueError("requested revision differs from HEAD")
            return revision
    if not requested or not requested.strip():
        raise ValueError("provide --revision for an immutable source snapshot")
    return requested


def inspect_checks(root, spec, data, checks, revision, required, qualify, report):
    errors = []
    for item in data.get("scenarios", []) + data.get("invariants", []):
        for ref in references(item):
            row = checks.get(json.dumps(ref, sort_keys=True))
            state = "DECLARED" if ref else "MISSING"
            if ref:
                file = ref["target"] if ref["kind"] == "file" else ref.get("file")
                path = (root / file).resolve() if file else None
                if path and (not path.is_relative_to(root) or not path.is_file()):
                    state = "UNRESOLVED"
                elif row and not row["resolved"]:
                    state = "UNRESOLVED"
                elif row and revision and row["revision"] != revision:
                    state = "STALE"
                elif row or ref["kind"] == "file":
                    state = "RESOLVED"
                elif required and not qualify:
                    state = "UNRESOLVED"
            report.append(dict(spec=spec.relative_to(root).as_posix(), id=item["id"], ref=ref,
                               state=state, outcome=row and row["outcome"], revision=row and row["revision"]))
            if (required or qualify) and state in {"UNRESOLVED", "MISSING", "STALE"}:
                errors.append(f"Verification {item['id']}: {state} {ref}")
    return errors


def references(item):
    value = item.get("verified_by")
    return [normalize(ref) for ref in (value if isinstance(value, list) else [value])]


def producer(runner):
    if not runner:
        return None
    path = Path(runner)
    if not path.is_absolute():
        raise ValueError("Trusted runner must be an absolute path")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def project_checks(binding, roles, feature):
    checks = list(binding.get("static_analysis_checks", []))
    for role in sorted(set(roles) | {"verifier"}):
        rule = binding.get("roles", {}).get(role, {})
        if role != "verifier" and not rule.get("checks"):
            raise ValueError(f"Missing role rule: {role}")
        checks.extend(rule.get("checks", []))
    refs = [dict(kind="suite", target=c.replace("{feature_dir}", feature)) for c in checks]
    for name, decision in binding.get("acceptance", {}).items():
        if decision["applicable"]:
            refs.append(dict(kind=name if name in ("visual","native") else "suite", target=name))
    return refs


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field in runner output")
    return result


def execute(root, report, runner):
    runner = runner or os.environ.get("BOSCO_RUNNER")
    identity = producer(runner)
    if not identity:
        raise ValueError("Qualification requires a trusted runner")
    items = report["verification"]
    expected = {json.dumps(v["ref"], sort_keys=True): v["ref"] for v in items if v["ref"]}
    request = dict(revision=report["revision"], scope=report["scope"], producer=identity,
                   checks=list(expected.values()))
    proc = subprocess.run([runner], input=json.dumps(request), text=True, capture_output=True, cwd=root)
    if proc.returncode:
        raise ValueError(f"Runner exited {proc.returncode}")
    current_revision(root, report["revision"])
    rows = parse_rows(json.loads(proc.stdout, object_pairs_hook=_unique_fields))
    if rows.keys() - expected.keys():
        raise ValueError("Unexpected check result")
    for key, row in rows.items():
        if row.get("producer") != identity or row.get("scope") != request["scope"]:
            raise ValueError(f"Untrusted producer or wrong scope: {key}")
        if not isinstance(row.get("output"), str) or not row["output"].strip():
            raise ValueError(f"Missing output: {key}")
    groups = {}
    for item in items:
        row = rows.get(json.dumps(item["ref"], sort_keys=True))
        state = "UNRESOLVED"
        if row and row["resolved"] and item["state"] != "UNRESOLVED":
            state = row["outcome"] if row["revision"] == report["revision"] else "STALE"
        if row and item["ref"]["kind"] == "contract":
            documents.check_row(row, request["scope"])
            discrepancies = row.get("discrepancies")
            if not isinstance(discrepancies, list):
                raise ValueError(f"Missing contract discrepancies: {item['spec']}")
            if discrepancies:
                state = "FAIL"
                report["failures"].setdefault(item["spec"], []).append(
                    f"Verification contract discrepancies: {discrepancies}")
        if row:
            item.update(row)
        item["state"] = state
        groups.setdefault((item["spec"], item["id"]), []).append(item)
        if state != "PASS":
            report["failures"].setdefault(item["spec"], []).append(
                f"Verification {item['id']}: {state} {item['ref']}")
    for group in groups.values():
        passed = sum(v["state"] == "PASS" for v in group)
        for v in group:
            v["coverage"] = "COMPLETE" if passed == len(group) else "PARTIAL" if passed else "NONE"


def verified_execution(root, report, runner, approval, binding, attempt=None):
    """Separate from discovery and legacy execution. No fallback on protocol errors."""
    import protocol
    protocol.execute(root, report, runner, approval, binding, attempt)
