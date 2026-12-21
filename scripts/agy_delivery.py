#!/usr/bin/env python3
"""Dispatch Bosco jobs with sandboxed Antigravity CLI sessions in print mode."""
import json
from pathlib import Path
import subprocess
import sys
import os
import tempfile

import delivery
from validate_specs import prepare_review


# The CLI must maintain its session, but neither the project nor sibling
# paths should be writable. A shared server would escape this process tree.
POLICY = r"""
(version 1)
(allow default)
(deny file-write*)
(allow file-write* (subpath (param "SCRATCH")) (subpath (param "STATE"))
       (literal "/dev/null") (literal "/dev/ptmx") (regex #"^/dev/ttys?[0-9]*$"))
"""


def guarded(argv, cwd):
    if sys.platform != "darwin":
        raise ValueError("Antigravity review requires macOS Seatbelt")
    state = Path.home() / ".gemini/antigravity-cli"
    root = Path(cwd).resolve()
    if state.resolve() != state or state.is_relative_to(root) or root.is_relative_to(state):
        raise ValueError("Review workspace overlaps CLI state or state is redirected")
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp).resolve()
        if scratch.is_relative_to(root):
            raise ValueError("Review scratch inside project")
        return subprocess.run(["/usr/bin/sandbox-exec", "-D", f"STATE={state}", "-D",
                               f"SCRATCH={scratch}", "-p", POLICY, *argv], cwd=cwd,
                              env=dict(os.environ, TMPDIR=str(scratch), GIT_OPTIONAL_LOCKS="0"),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True)


def review(job, tool):
    if job["step"] not in ("challenger", "verifier") or job["step"] != job["role"]:
        raise ValueError("Expected a review job")
    if tool == "agy":
        return dispatch(job)
    if tool != "codex":
        raise ValueError("Unknown reviewer")
    prompt = (f"Delegate only to the installed {job['role']} role. Relay its JSON object verbatim. "
              "Perform no other work. Assigned task follows. " + instructions(job))
    with tempfile.TemporaryDirectory() as tmp:
        prepare_review(Path(job["worktree"]).resolve(), Path(tmp))
        proc = subprocess.run(["codex", "exec", "--sandbox", "read-only", "--subagents",
                               "-c", 'approval_policy="never"', "--json", prompt], cwd=job["worktree"],
                              env=dict(os.environ, BOSCO_CUE_INPUTS=tmp),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True)
    proc.check_returncode()
    events = [json.loads(line) for line in proc.stdout.splitlines()]
    items = [e["item"] for e in events if e["type"] == "item.completed"]
    if not any(i.get("tool") == "spawn_agent" and i.get("status") == "completed" for i in items):
        raise ValueError("No Codex delegation")
    answer, = [i["text"] for i in items if i.get("phase") == "final_answer"]
    return receipt(answer)


def instructions(job):
    step = job["step"]
    if step in ("challenger", "verifier"):
        fields = "verdict, blocking_findings (array of strings), checks_run (array of strings), revision"
        instruction = ("Review the proposed plan only. APPROVE or REVISE. Implementation is pending."
                       if step == "challenger" else "Use PASS, FAIL or BLOCKED. Run bosco-validate --strict --check-unowned "
                       "as a standalone command with no trailing dot or path. Run each project check "
                       "separately. List only exact successful commands, one per checks_run entry.")
        instruction += " Read only. Include the full revision and report every blocker."
    else:
        fields = "status, commit, changed_files (array of strings), checks_run (array of strings), handoff_notes"
        instruction = ("Use done or blocked. Include full commit SHA and all changes since the job revision. "
                       "Use git cherry-pick -n for pending integrations only. Review staged changes before local commit. List only exact successful checks.")
    return (job["prompt"] + "\nYou are the assigned agent for this step only. No delegation, pushes, "
              "external services or settings changes. Check git status and HEAD first. Avoid generated caches (python3 -B). " + instruction
              + " Return one JSON object only, without markdown, with these fields: " + fields)


def dispatch(job):
    argv = ["agy", "--no-server", "--agent", job["role"]]
    if os.environ.get("BOSCO_AGY_MODEL"):
        argv.extend(["--model", os.environ["BOSCO_AGY_MODEL"]])
    args = ["--output-format", "json", "--print", instructions(job)]
    if job["step"] in ("challenger", "verifier"):
        proc = guarded(argv + args, job["worktree"])
    else:
        proc = subprocess.run(argv + ["--sandbox"] + args, cwd=job["worktree"],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True)
    proc.check_returncode()
    data = json.loads(proc.stdout)
    if not isinstance(data, dict) or data.get("status") != "SUCCESS" or data.get("denied_actions"):
        raise ValueError("Antigravity failed or denied a tool")
    return receipt(data.get("response"))


def receipt(reply):
    if isinstance(reply, str):
        reply = reply.strip()
        if reply.startswith("```json") and reply.endswith("```"):
            reply = reply[7:-3]
        reply = json.loads(reply)
    if not isinstance(reply, dict) or not reply:
        raise ValueError("Missing agent receipt")
    return reply


def run(root, args):
    result = delivery.advance(root, args)
    while result["status"] == "PENDING":
        job = result["job"]
        try:
            reply = dispatch(job)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            return dict(status="BLOCKED", step=job["step"], reason=(
                f"Antigravity {type(error).__name__}. Inspect permissions and reconcile pending job by run ID."))
        result = delivery.advance(root, dict(run_id=args["run_id"], token=job["token"], reply=reply))
    return result


if __name__ == "__main__":
    if sys.argv[1:]:
        if len(sys.argv) != 3 or sys.argv[1] != "--review":
            sys.exit("Expected --review agy|codex")
        print(json.dumps(review(json.load(sys.stdin), sys.argv[2])))
        sys.exit(0)
    result = run(Path.cwd(), json.load(sys.stdin))
    print(json.dumps(result))
    sys.exit(0 if result["status"] == "PASS" else 1)
