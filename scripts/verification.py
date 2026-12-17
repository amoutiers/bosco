"""Consume project-produced check results without executing project commands."""
import json
from pathlib import Path
import subprocess

KINDS = {"file", "test", "suite", "visual", "manual", "native"}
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
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True)
        if head.returncode == 0:
            status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                                    cwd=root, capture_output=True, text=True)
            if status.returncode or status.stdout:
                raise ValueError("qualification requires a clean working tree")
            if requested and requested != head.stdout.strip():
                raise ValueError("requested revision differs from HEAD")
            return head.stdout.strip()
    if not requested or not requested.strip():
        raise ValueError("provide --revision for an immutable source snapshot")
    return requested


def inspect_checks(root, spec, data, checks, revision, required, qualify, report):
    errors = []
    for item in data.get("scenarios", []) + data.get("invariants", []):
        ref = normalize(item.get("verified_by"))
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
            elif row and revision:
                state = row["outcome"]
            elif row or ref["kind"] == "file":
                state = "RESOLVED"
            elif required:
                state = "UNRESOLVED"
        report.append(dict(spec=spec.relative_to(root).as_posix(), id=item["id"], ref=ref,
                           state=state, outcome=row and row["outcome"], revision=row and row["revision"]))
        if (qualify and state != "PASS") or (required and state in {"UNRESOLVED", "DISABLED", "MISSING", "STALE"}):
            errors.append(f"Verification {item['id']}: {state} {ref}")
    return errors
