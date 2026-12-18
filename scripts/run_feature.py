"""Antigravity run_workflow bridge. Native harnesses use delivery.py over JSON."""
import json
from pathlib import Path
import subprocess
import sys

root = Path(WORKSPACES[0])
runner = Path(globals().get("__file__", Path.home() / ".gemini/config/plugins/bosco/scripts/run_feature.py"))
payload = args
strings = {"type": "array", "items": {"type": "string"}}
text = {"type": "string"}
while True:
    result = subprocess.run([sys.executable, str(runner.with_name("delivery.py").resolve())],
                            input=json.dumps(payload), cwd=root, capture_output=True, text=True)
    response = json.loads(result.stdout)
    if response["status"] != "PENDING":
        print(response)
        if response["status"] != "PASS":
            raise SystemExit(1)
        break
    job = response["job"]
    phase(job["step"])
    if job["role"] in ("challenger", "verifier"):
        choices = (["APPROVE", "REVISE", "BLOCKED"] if job["role"] == "challenger"
                   else ["PASS", "FAIL", "BLOCKED", "NOT_RUN"])
        fields = dict(verdict=dict(type="string", enum=choices), blocking_findings=strings,
                      checks_run=strings, revision=text)
    else:
        choices = ["done", "blocked"]
        fields = dict(status=dict(type="string", enum=choices), commit=text, changed_files=strings,
                      checks_run=strings, handoff_notes=text)
    prompt = (job["prompt"] + "\nPerform only this assigned step. Use only the specified worktree. "
              "Report the full revision or commit and exact successful commands. "
              "Allowed outcomes: " + ", ".join(choices))
    if job["role"] == "verifier":
        prompt += ("\nRun this standalone command with no trailing dot or path in the worktree root."
                   "\nbosco-validate --strict --check-unowned\n"
                   "Run each project check separately. List only exact successful commands, "
                   "one per checks_run entry.")
    reply = await agent(prompt=prompt, role=job["step"], type_name=job["role"], workspace="inherit",
                        schema={"type": "object", "properties": fields, "required": list(fields)})
    payload = dict(run_id=args["run_id"], token=job["token"], reply=reply)
