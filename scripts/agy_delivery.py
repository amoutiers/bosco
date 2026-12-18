#!/usr/bin/env python3
"""Dispatch Bosco jobs with sandboxed Antigravity CLI sessions in print mode."""
import json
from pathlib import Path
import subprocess
import sys

import delivery


def dispatch(job):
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
    prompt = (job["prompt"] + "\nYou are the assigned agent for this step only. No delegation, pushes, "
              "external services or settings changes. Check git status and HEAD first. Avoid generated caches (python3 -B). " + instruction
              + " Return one JSON object only, without markdown, with these fields: " + fields)
    proc = subprocess.run(["agy", "--agent", job["role"], "--sandbox", "--output-format", "json",
                           "--print", prompt], cwd=job["worktree"], stdin=subprocess.DEVNULL,
                          capture_output=True, text=True)
    proc.check_returncode()
    data = json.loads(proc.stdout)
    if not isinstance(data, dict) or data.get("status") != "SUCCESS" or data.get("denied_actions"):
        raise ValueError("Antigravity failed or denied a tool")
    reply = data.get("response")
    if isinstance(reply, str):
        reply = reply.strip()
        if reply.startswith("```json") and reply.endswith("```"):
            reply = reply[7:-3]
        reply = json.loads(reply)
    if not isinstance(reply, dict) or not reply:
        raise ValueError("Missing Antigravity receipt")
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
    result = run(Path.cwd(), json.load(sys.stdin))
    print(json.dumps(result))
    sys.exit(0 if result["status"] == "PASS" else 1)
