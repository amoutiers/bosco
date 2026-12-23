#!/usr/bin/env python3
"""One durable delivery transition per call, shared by native agents and run_workflow."""
import fcntl
import hashlib
import json
import os
import verification
import documents
import protocol
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

from validate_specs import (export_cue_json, validate_report, detect_spec_type,
                            segments, intersects, _matches_any_glob)

ROLES = ("domain", "adapters", "client", "ui", "ops")
FINAL = ("PASS", "FAIL", "BLOCKED", "NOT_RUN")


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args], text=True).strip()


def head(root):
    if git(root, "status", "--porcelain", "--untracked-files=all"):
        raise ValueError(f"Uncommitted edits in {root}. Reconcile before resuming.")
    return git(root, "rev-parse", "HEAD")


def inside(root, name):
    return (root / name).resolve().relative_to(root).as_posix()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def save(path, state):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(state, out, indent=2)
    Path(out.name).replace(path)


def unresolved(command):
    if re.search(r"<[^>]+>|\$\w+|\{[\w.-]+\}", command):
        return True
    # Skip complete JSON objects only. A stray brace still blocks approval.
    offset = 0
    while match := re.search(r"[{}]", command[offset:]):
        try:
            _, offset = json.JSONDecoder().raw_decode(command, offset + match.start())
        except json.JSONDecodeError:
            return True
    return False


def prepare(root, args, revision):
    dirs = [inside(root, d) for d in [args["feature_dir"], *args.get("extra_dirs", [])]]
    roles = args.get("roles")
    if not args.get("goal") or not isinstance(roles, list) or set(roles) - set(ROLES):
        raise ValueError("Provide a goal and explicit affected roles, including planned layers")
    if args.get("binding", ".agents/bosco.policy.cue") != ".agents/bosco.policy.cue":
        raise ValueError("Use the canonical project binding")
    if not roles and not args.get("verify_only"):
        raise ValueError("No implementation roles")
    binding_path = root / ".agents/bosco.policy.cue"
    policy, error = export_cue_json(binding_path.read_text())
    if error:
        raise ValueError(error)
    report = validate_report([root / d for d in dirs], root, stage="brief", approved_base=args.get("approved_base"))
    if report["failures"] or not any(not p.endswith(".policy.cue") for p in report["specs"]):
        raise ValueError(f"Invalid or missing brief: {report['failures']}")
    binding = policy.get("binding", {})
    grants = {}
    rules = binding.get("roles", {})
    for pattern in binding.get("contention_files", []):
        segments(pattern)
    for role in ROLES:
        rule = rules.get(role, {})
        paths = rule.get("paths", [])
        if role in roles and (not paths or not rule.get("checks")):
            raise ValueError(f"Missing role rule: {role}")
        for pattern in paths:
            if not segments(pattern):
                raise ValueError("Empty grant")
            for other, grant in grants.items():
                if any(intersects(segments(pattern), segments(p), "**") for p in grant.get("paths", [])):
                    raise ValueError(f"Ambiguous grant for {role} and {other}: {pattern}")
        grants[role] = rule
    contracts = [p for p in report["specs"] if p.endswith((".contract.cue", ".schema.cue"))]
    plan = dict(producer=verification.producer(os.environ.get("BOSCO_RUNNER")),
                required=[v["ref"] for v in report["verification"]] + verification.project_checks(binding, roles, dirs[0]),
                acceptance=binding.get("acceptance", {}), grants=grants, goal=args["goal"], dirs=dirs, roles=[r for r in ROLES if r in roles],
                verify_only=bool(args.get("verify_only")), base=revision, specs=report["specs"],
                complex=bool(args.get("complex") or contracts or len(dirs) > 1 or len(set(roles)) > 1),
                shared=binding.get("contention_files", []),
                checks=binding.get("roles", {}).get("verifier", {}).get("checks", [])
                + binding.get("static_analysis_checks", []),
                generation=binding.get("contract_freeze", {}).get("commands", []),
                contracts={p: git(root, "rev-parse", f"HEAD:{p}") for p in contracts})
    if "document_cases" in report:
        plan["document_cases"] = dict(freeze=documents.matrix(report["surfaces"], "freeze"),
                                      delivery=report["document_cases"])
    if "approved_base" in report:
        plan["approved_base"] = report["approved_base"]
    for commands in [plan["checks"], plan["generation"], *(g.get("checks", []) for g in grants.values())]:
        for i, command in enumerate(commands):
            commands[i] = command.replace("{feature_dir}", dirs[0])
            if unresolved(commands[i]):
                raise ValueError(f"Unresolved command: {command}")
    if "qualification_v2" in args:
        options = args["qualification_v2"]
        protocol.prepare(root, options, os.environ.get("BOSCO_RUNNER"))
        if options["id"] != args["run_id"]:
            raise ValueError("Wrong delivery ID")
        plan["qualification_v2"] = options
        contracts = [dict(kind="contract",target=key) for key in report["surfaces"]]
        rules = binding.get("qualification_v2",[]) + options["rules"]
        plan["frozen_checks"] = dict(
            delivery=protocol.ordered(plan["required"] + contracts,rules),
            freeze=protocol.ordered(contracts,[]) if contracts else [])
    return dict(plan=plan, scope=digest(plan), head=revision, history=[], round=0)


def steps(plan):
    if plan["verify_only"]:
        return ["verifier"]
    upstream = [r for r in plan["roles"] if r in ("domain", "adapters")]
    consumers = [r for r in plan["roles"] if r not in upstream]
    freeze = bool(plan["contracts"] or plan["generation"] or upstream and consumers)
    return upstream + (["freeze"] if freeze else []) + consumers + ["integration", "verifier"]


def request(root, directory, state, step):
    plan = state["plan"]
    revision = state["head"]
    token = secrets.token_hex(12)
    work = root
    role = step
    if step in ROLES:
        work = directory / token
        git(root, "worktree", "add", "--quiet", "--detach", str(work), revision)
        instructions = ("Edit only this detached worktree. Commit your changes there. Leave shared files, "
                        "policies, contracts and approved intent to lead. Return commit, changed_files and checks_run.")
    elif step in ("integration", "freeze"):
        role = "lead"
        instructions = ("Integrate only listed worker commits not yet integrated. Respect concurrent changes. "
                        "Only lead edits shared files. Commit and return commit, changed_files and checks_run. ")
        if step == "freeze":
            instructions += "Run all generation commands, check artifacts and freeze before consumers."
    elif step == "challenger":
        instructions = "Read-only pre-approval challenge. Report APPROVE or REVISE with blocking_findings."
    else:
        instructions = ("Independent read-only verification. Inspect implementation against specs and diff from base. "
                        "Run bosco-validate --strict --check-unowned and every project gate. Return verdict, "
                        "checks_run (exact successful commands), blocking_findings and revision.")
    context = dict(plan=plan, revision=revision, worktree=str(work), history=state["history"])
    return dict(token=token, step=step, role=role, worktree=str(work), revision=revision,
                prompt=instructions + "\n" + json.dumps(context))


def qualify(root, plan, revision, stage="delivery", attempt=None):
    runner = os.environ.get("BOSCO_RUNNER")
    if not runner or verification.producer(runner) != plan["producer"]:
        return {"failures": ["Missing or changed trusted runner. Reopen approval."]}
    if "qualification_v2" in plan:
        if not attempt:
            return {"failures": ["Missing approved attempt"]}
        attempt = dict(attempt, checks=plan["frozen_checks"][stage])
    report = validate_report([root / d for d in plan["dirs"]], root, qualify=True,
                           revision=revision, stage=stage, roles=plan["roles"], runner=runner,
                           v2=plan.get("qualification_v2"), attempt=attempt, approved_base=plan.get("approved_base"))
    if not report["failures"] and report.get("document_cases") != plan.get("document_cases", {}).get(stage):
        raise ValueError("Changed document obligations. Reopen approval.")
    return report


def check_reply(root, state, job, reply):
    if not isinstance(reply, dict):
        raise ValueError("Invalid agent reply")
    step = job["step"]
    plan = state["plan"]
    attempt = dict(token=job["token"], approval=state["scope"], round=state["round"],
                   resume=job.get("started", False))
    verdict = reply.get("verdict", reply.get("status"))
    if verdict in ("BLOCKED", "NOT_RUN", "blocked"):
        return verdict.upper()
    if step not in ("freeze", "integration") and head(root) != job["revision"]:
        raise ValueError("Concurrent change or read-only violation. Reopen approval.")
    if step == "challenger":
        return "APPROVE" if verdict == "APPROVE" and reply.get("blocking_findings") == [] else "FAIL"
    checks = reply.get("checks_run", [])
    if not isinstance(checks, list) or not all(isinstance(c, str) and c.strip() for c in checks):
        raise ValueError("Invalid check receipt")
    if step == "verifier":
        if reply.get("revision") != state["head"]:
            return "BLOCKED"
        if verdict == "FAIL" and reply.get("blocking_findings"):
            return "FAIL"
        required = ["bosco-validate --strict --check-unowned", *plan["checks"]]
        if (verdict != "PASS" or reply.get("blocking_findings") != []
                or not set(required).issubset(checks)):
            return "BLOCKED"
        report = qualify(root, plan, state["head"], attempt=attempt)
        state["qualification"] = report
        if report["failures"]:
            state["reason"] = str(report["failures"])
            return "BLOCKED"
        return "PASS"
    if verdict != "done" or not checks:
        return "BLOCKED"
    work = Path(job["worktree"])
    commit = head(work)
    if commit != reply.get("commit"):
        raise ValueError("Handoff revision mismatch")
    git(work, "merge-base", "--is-ancestor", job["revision"], commit)
    changed = subprocess.check_output(["git", "diff", "--no-renames", "--name-only", "-z",
                                       job["revision"], commit], cwd=work).decode().split(chr(0))[:-1]
    if step in ROLES and not set(plan["grants"][step]["checks"]).issubset(checks):
        raise ValueError(f"Missing role checks: {step}")
    if step in ROLES and not changed and not state["round"]:
        raise ValueError("No implementation changes")
    if sorted(changed) != sorted(reply["changed_files"]):
        raise ValueError("Handoff file mismatch")
    for path in changed:
        if chr(92) in path or inside(work, path) != path:
            raise ValueError(f"Noncanonical path: {path}")
        if detect_spec_type(Path(path)):
            raise ValueError("Approved specifications changed. Reopen approval.")
        shared = _matches_any_glob(path, plan["shared"])
        if shared and step in ROLES:
            raise ValueError(f"Lead-only file: {path}")
        if step in ROLES and not _matches_any_glob(path, plan["grants"][step]["paths"]):
            raise ValueError(f"Outside role grant: {path}")
        if not shared and not any(Path(path).is_relative_to(d) for d in plan["dirs"]):
            raise ValueError(f"Outside approved scope: {path}")
    if step in ("integration", "freeze"):
        for receipt in reversed(state["history"]):
            if receipt["step"] not in ROLES:
                break
            for path in receipt["reply"]["changed_files"]:
                if git(root, "diff", "--name-only", receipt["reply"]["commit"], commit, "--", path):
                    raise ValueError(f"Unintegrated worker change: {path}")
        if step == "freeze":
            if not set(plan["generation"]).issubset(checks):
                raise ValueError("Missing generation receipt")
            for path in plan["contracts"]:
                contract, error = export_cue_json((root / path).read_text())
                if error or any(not (root / path).parent.joinpath(f).is_file()
                                for f in contract.get("generated_artifacts", [])):
                    raise ValueError("Contract generation failed")
            if plan["contracts"]:
                report = qualify(root, plan, commit, "freeze", attempt)
                state["freeze"] = report
                if report["failures"]:
                    state["reason"] = str(report["failures"])
                    return "BLOCKED"
        state["head"] = commit
    return "done"


def transition(root, args):
    root = root.resolve()
    run = args["run_id"]
    if not re.fullmatch("[a-zA-Z0-9_-]+", run):
        raise ValueError("Invalid run ID")
    gitdir = Path(git(root, "rev-parse", "--absolute-git-dir"))
    v2 = "qualification_v2" in args
    directory = gitdir / ("bosco-v2" if v2 else "bosco")
    if v2 and (gitdir/"bosco"/(run+".json")).exists():
        raise ValueError("Legacy delivery ID")
    if not v2 and (gitdir/"bosco-v2"/(run+".json")).exists():
        raise ValueError("Version 2 delivery requires explicit version 2 caller")
    directory.mkdir(exist_ok=True)
    with (directory / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = directory / (run + ".json")
        if not path.exists():
            state = prepare(root, args, head(root))
            state["input"] = {k: args[k] for k in ("goal", "roles", "feature_dir", "extra_dirs", "complex", "verify_only", "approved_base") if k in args}
            save(path, state)
        state = json.loads(path.read_text())
        plan = state["plan"]
        if v2 and (plan.get("qualification_v2") != args["qualification_v2"] or digest(plan) != state["scope"]):
            raise ValueError("Changed v2 approval")
        for key in ("goal", "roles", "feature_dir", "extra_dirs", "complex", "verify_only", "approved_base"):
            if key in args and args[key] != state["input"].get(key):
                raise ValueError("Changed scope. Prepare a new run for approval.")
        if v2:
            protocol.recheck(root, state)
        if "result" in state:
            if state["result"]["status"] == "PASS" and head(root) != state["head"]:
                raise ValueError("Verified revision changed. Reopen approval.")
            return state["result"]
        job = state.get("pending")
        if job:
            if job["token"] != args.get("token") or "reply" not in args:
                return dict(status="BLOCKED", reason="Reconcile pending job before resuming", pending=job)
            reply = args["reply"]
            if v2 and not job.get("started"):
                state["pending"] = {**job, "started": True}
                save(path, state)
            status = check_reply(root, state, job, reply)
            state["history"].append(dict(step=job["step"], round=state["round"], reply=reply,
                                         worktree=job["worktree"], status=status))
            del state["pending"]
            if status == "FAIL" and job["step"] == "verifier" and state["round"] < 2 and not plan["verify_only"]:
                state["round"] += 1
            elif status in FINAL:
                state["result"] = dict(status=status, revision=state["head"], rounds=state["round"])
                if v2:
                    evidence = state.get("qualification",state.get("freeze",{}))
                    state["result"].update(decision=evidence.get("decision","BLOCKED"),
                        capabilities=evidence.get("capabilities",{}),reasons=evidence.get("reasons",[]))
                if "reason" in state:
                    state["result"]["reason"] = state["reason"]
            save(path, state)
            if "result" in state:
                return state["result"]
        elif "reply" in args:
            raise ValueError("Unexpected or replayed reply")
        if head(root) != state["head"]:
            raise ValueError("Revision changed. Reopen approval.")
        if plan["complex"] and not state["history"] and not plan["verify_only"]:
            step = "challenger"
        elif not state.get("approved") and args.get("approval") != state["scope"]:
            return dict(status="NOT_RUN", scope=state["scope"], plan=plan)
        else:
            state["approved"] = True
            completed = {h["step"] for h in state["history"] if h["round"] == state["round"]}
            step = next(s for s in steps(plan) if s not in completed)
        state["pending"] = request(root, directory, state, step)
        save(path, state)
        return dict(status="PENDING", job=state["pending"])


def advance(root, args):
    try:
        return transition(root, args)
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as error:
        return dict(status="BLOCKED", reason=str(error))


if __name__ == "__main__":
    result = advance(Path.cwd(), json.load(sys.stdin))
    print(json.dumps(result))
    sys.exit(0 if result["status"] == "PASS" else 1)
