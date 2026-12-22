"""Version 2 purposes and independent coverage, frozen by the caller."""
import re
from receipts import encode, require
from verification import KINDS


def select(required, additions):
    checks = {encode(ref): dict(ref=ref, purpose="mandatory", capabilities=[]) for ref in required}
    seen = set()
    for spec in additions:
        require(isinstance(spec,dict))
        ref = spec["ref"]
        key = encode(ref)
        require(key not in seen and (key not in checks or spec["purpose"] == "mandatory"),
                "duplicate_or_demoted_check")
        seen.add(key)
        caps = spec["capabilities"]
        require(isinstance(caps,list) and len(caps) == len(set(caps)) and
                all(re.fullmatch("[a-z][a-z0-9_-]*", c) for c in caps))
        require(spec["purpose"] in ("mandatory","diagnostic","regression"))
        require(bool(caps) == (spec["purpose"] != "diagnostic"), "invalid_capability_set")
        fields = {"ref","purpose","capabilities"}
        if spec["purpose"] == "regression":
            fields.update(("baseline","comparator"))
            require(all(re.fullmatch("[a-f0-9]{64}",spec.get(k,"")) for k in ("baseline","comparator")))
        require(set(spec) == fields)
        checks[key] = spec
    require(any(c["purpose"] != "diagnostic" for c in checks.values()), "no_obligations")
    for c in checks.values():
        ref = c["ref"]
        require(isinstance(ref,dict) and set(ref) <= {"kind","target","file"} and
                ref.get("kind") in KINDS and isinstance(ref.get("target"),str) and
                ref["target"].strip() and isinstance(ref.get("file",""),str))
    return list(checks.values())


def reduce_states(states):
    return "FAIL" if "FAIL" in states else "PASS" if set(states) == {"PASS"} else "BLOCKED"


def decide(checks, rows):
    groups = {}
    required = []
    for check, row in zip(checks, rows, strict=True):
        require(row["ref"] == check["ref"])
        if check["purpose"] == "diagnostic":
            continue
        outcome = row["outcome"] if row["resolved"] else "BLOCKED"
        required.append(outcome)
        for capability in check["capabilities"]:
            groups.setdefault(capability, []).append(outcome)
    return reduce_states(required), {k:reduce_states(v) for k,v in groups.items()}


def apply(report, request, rows):
    checks = request["requirements"]
    decision, capabilities = decide(checks, rows)
    report.update(decision=decision, capabilities=capabilities)
    for check, row in zip(checks, rows, strict=True):
        matches = [item for item in report["verification"] if item["ref"] == row["ref"]]
        if not matches:
            matches = [dict(spec=".agents/bosco.policy.cue", id=row["ref"]["target"], ref=row["ref"])]
            report["verification"].extend(matches)
        state = row["outcome"] if row["resolved"] else "UNRESOLVED"
        for item in matches:
            item.update(state=state, purpose=check["purpose"], outcome=row["outcome"],
                        reason=row["reason"], revision=request["revision"])
            if state != "PASS" and check["purpose"] != "diagnostic":
                report["failures"].setdefault(item["spec"], []).append(
                    f"Verification {item['id']}: {state} {row['reason']}")
    groups = {}
    for item in report["verification"]:
        if item["purpose"] != "diagnostic":
            groups.setdefault((item["spec"],item["id"]), []).append(item)
        else:
            item["coverage"] = "NONE"
    for group in groups.values():
        passed = sum(i["state"] == "PASS" for i in group)
        for item in group:
            item["coverage"] = "COMPLETE" if passed == len(group) else "PARTIAL" if passed else "NONE"
