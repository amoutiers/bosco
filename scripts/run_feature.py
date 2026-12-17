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
        fields = dict(verdict=text, blocking_findings=strings, checks_run=strings, revision=text)
    else:
        fields = dict(status=text, commit=text, changed_files=strings, checks_run=strings, handoff_notes=text)
    reply = await agent(prompt=job["prompt"], role=job["step"], type_name=job["role"], workspace="inherit",
                        schema={"type": "object", "properties": fields, "required": list(fields)})
    payload = dict(run_id=args["run_id"], token=job["token"], reply=reply)
