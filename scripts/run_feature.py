"""Deterministic run_workflow orchestrator for bosco.

Invoked via Antigravity's run_workflow tool after user approval of *.feature.cue / *.contract.cue.

Expected `args` keys:
  - feature_dir (str, required): repository-relative directory of the target capability/module
  - goal (str, required): concise goal statement for this feature run
  - binding (str, optional): path to project binding file (default: ".agents/bosco.policy.cue")
  - extra_dirs (list[str], optional): additional directories to scan for typed specs
  - roles (list[str], optional): explicit subset of ["domain", "adapters", "client", "ui", "ops"];
                                 if omitted, inferred from colocated *.<type>.cue files
  - run_challenger (bool, optional): run read-only `challenger` audit before coding (default: False)
  - verify_only (bool, optional): skip implementation waves and run only `verifier` (default: False)
"""

from pathlib import Path

ROOT = Path(WORKSPACES[0]) if WORKSPACES else Path(".")
feature_dir = args["feature_dir"]
goal = args["goal"]
binding = args.get("binding", ".agents/bosco.policy.cue")
extra_dirs = args.get("extra_dirs", [])
run_challenger = bool(args.get("run_challenger", False))
verify_only = bool(args.get("verify_only", False))

SPEC_TYPES = ("policy", "feature", "domain", "contract", "data", "ui", "ops")


def collect_specs(rel_dirs):
    found = {t: [] for t in SPEC_TYPES}
    # Always collect ancestor *.policy.cue files from feature_dir up to repo root
    cur = (ROOT / feature_dir).resolve()
    root_resolved = ROOT.resolve()
    while True:
        if cur.exists() and cur.is_dir():
            for p in sorted(cur.glob("*.policy.cue")):
                rel = str(p.relative_to(root_resolved))
                if rel not in found["policy"]:
                    found["policy"].append(rel)
        if cur == root_resolved or cur.parent == cur:
            break
        cur = cur.parent

    # Include .agents/*.policy.cue binding if present
    agents_dir = root_resolved / ".agents"
    if agents_dir.exists():
        for p in sorted(agents_dir.glob("*.policy.cue")):
            rel = str(p.relative_to(root_resolved))
            if rel not in found["policy"]:
                found["policy"].append(rel)

    # Collect all typed specs inside target directories
    for d in rel_dirs:
        base = ROOT / d
        if not base.exists():
            continue
        for t in SPEC_TYPES:
            for p in sorted(base.rglob(f"*.{t}.cue")):
                rel = str(p.relative_to(ROOT))
                if rel not in found[t]:
                    found[t].append(rel)
    return found


def infer_roles(specs):
    inferred = []
    if specs["domain"]:
        inferred.append("domain")
    if specs["data"] or specs["contract"]:
        inferred.append("adapters")
    if specs["contract"] and specs["ui"]:
        inferred.append("client")
    if specs["ui"]:
        inferred.append("ui")
    if specs["ops"]:
        inferred.append("ops")
    return inferred


WORKER_SCHEMA = {
    "type": "object",
    "properties": {
        "role": {"type": "string"},
        "status": {"type": "string", "enum": ["done", "blocked"]},
        "branch": {"type": "string"},
        "commit": {"type": "string"},
        "changed_files": {"type": "array", "items": {"type": "string"}},
        "handoff_notes": {"type": "string"},
        "checks_run": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["role", "status", "changed_files", "handoff_notes", "checks_run"],
}

CHALLENGER_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["APPROVE", "REVISE"]},
        "blocking_findings": {"type": "array", "items": {"type": "string"}},
        "advisory_notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "blocking_findings"],
}

VERIFIER_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["PASS", "FAIL"]},
        "checks_run": {"type": "array", "items": {"type": "string"}},
        "blocking_findings": {"type": "array", "items": {"type": "string"}},
        "non_blocking_notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "checks_run", "blocking_findings"],
}

scan_dirs = [feature_dir] + list(extra_dirs)
specs = collect_specs(scan_dirs)
active_roles = args.get("roles") or infer_roles(specs)

log(f"Target: {feature_dir} | Active roles: {active_roles}")
for stype, files in specs.items():
    if files:
        log(f"  specs[{stype}]: {', '.join(files)}")


def worker_prompt(role, allowed_spec_types, extra_context=""):
    spec_lines = []
    for st in allowed_spec_types:
        if specs.get(st):
            spec_lines.append(f"- {st}: {', '.join(specs[st])}")
    spec_block = "\n".join(spec_lines) if spec_lines else "- (none yet; create colocated spec if owned by your role)"
    return (
        f"Goal: {goal}\n"
        f"Target directory: {feature_dir}\n"
        f"Project binding: read `AGENTS.md` and `{binding}` first.\n"
        f"Allowed specs to read:\n{spec_block}\n\n"
        "Instructions:\n"
        "1. Follow your role rules and context isolation strictly.\n"
        "2. Do not edit shared contention files listed in the project binding.\n"
        "3. Run your role's focused tests/checks and commit your verified changes on your workspace branch.\n"
        "4. Return your branch name, commit SHA, changed files, checks run, and handoff notes.\n"
        + (f"\nAdditional context:\n{extra_context}\n" if extra_context else "")
    )


def require_done(*results):
    for result in results:
        if result["status"] == "blocked":
            raise SystemExit(f"{result['role']} blocked: {result['handoff_notes']}")


if run_challenger and not verify_only:
    phase("Challenge Specs")
    challenge = await agent(
        prompt=(
            f"Audit the specs under `{feature_dir}` for goal: {goal}\n"
            f"Read `AGENTS.md`, `{binding}`, and these specs:\n"
            f"- policy: {specs['policy']}\n"
            f"- feature: {specs['feature']}\n"
            f"- contract: {specs['contract']}\n"
            "Return APPROVE or REVISE with concrete blocking findings only."
        ),
        schema=CHALLENGER_SCHEMA,
        role="Spec Challenger",
        type_name="challenger",
        workspace="inherit",
    )
    log(f"Challenger verdict: {challenge['verdict']}")
    if challenge["verdict"] == "REVISE":
        log("Stopping before implementation due to challenger blocking findings.")
        print(challenge)
        raise SystemExit(0)

if not verify_only:
    # Wave 1: Pure domain + optional early UI stories/scaffolding
    wave1 = []
    if "domain" in active_roles:
        wave1.append((
            "domain",
            worker_prompt("domain", ["policy", "feature", "domain"]),
        ))
    if "ui" in active_roles and "client" not in active_roles:
        wave1.append((
            "ui",
            worker_prompt("ui", ["policy", "feature", "contract", "ui"]),
        ))

    wave1_results = []
    if wave1:
        phase("Wave 1: Core & Upstream")
        wave1_results = await parallel(
            wave1,
            lambda item: agent(
                prompt=item[1],
                schema=WORKER_SCHEMA,
                role=f"Worker: {item[0]}",
                type_name=item[0],
                workspace="share",
            ),
        )
        for r in wave1_results:
            log(f"Wave 1 [{r['role']}]: {r['status']} ({r.get('commit', 'no-commit')})")
        require_done(*wave1_results)

    # Wave 2: Adapters + Contract Freeze by lead
    wave2_handoff = "\n".join(
        f"- {r['role']} ({r.get('branch', '')} @ {r.get('commit', '')}): {r['handoff_notes']}"
        for r in wave1_results
    )

    adapters_result = None
    if "adapters" in active_roles:
        phase("Wave 2a: Adapters & Contract Implementation")
        adapters_result = await agent(
            prompt=worker_prompt(
                "adapters",
                ["policy", "domain", "contract", "data"],
                extra_context=f"Wave 1 handoffs:\n{wave2_handoff}",
            ),
            schema=WORKER_SCHEMA,
            role="Worker: adapters",
            type_name="adapters",
            workspace="share",
        )
        log(f"Wave 2a [adapters]: {adapters_result['status']} ({adapters_result.get('commit', 'no-commit')})")
        require_done(adapters_result)

    # Contract Freeze / Integration of Wave 1 + Wave 2a before downstream consumers
    downstream_roles = [r for r in ("client", "ui", "ops") if r in active_roles and not (r == "ui" and "client" not in active_roles)]
    if (wave1_results or adapters_result) and downstream_roles:
        phase("Wave 2b: Contract Freeze (lead)")
        to_merge = list(wave1_results) + ([adapters_result] if adapters_result else [])
        merge_summary = "\n".join(
            f"- {r['role']}: branch={r.get('branch', '')} commit={r.get('commit', '')} notes={r['handoff_notes']}"
            for r in to_merge
        )
        freeze_result = await agent(
            prompt=(
                f"Goal: {goal}\n"
                f"Read `AGENTS.md` and `{binding}`.\n"
                "Merge the completed upstream worker commits into the current feature branch, "
                "update required contention/wiring files, execute the project's contract freeze/generation command, "
                "and commit the frozen contract so downstream workers can consume it.\n\n"
                f"Upstream worker commits:\n{merge_summary}"
            ),
            schema=WORKER_SCHEMA,
            role="Lead: Contract Freeze",
            type_name="lead",
            workspace="inherit",
        )
        log(f"Contract freeze: {freeze_result['status']} ({freeze_result.get('commit', 'no-commit')})")
        require_done(freeze_result)
        downstream_context = f"Frozen contract commit: {freeze_result.get('commit', '')}\nNotes: {freeze_result['handoff_notes']}"
    else:
        downstream_context = wave2_handoff

    # Wave 3: Parallel Downstream (client, ui, ops)
    wave3_results = []
    if downstream_roles:
        phase("Wave 3: Downstream Consumers & Ops")
        role_specs = {
            "client": ["policy", "feature", "contract", "ui"],
            "ui": ["policy", "feature", "contract", "ui"],
            "ops": ["policy", "data", "contract", "ops"],
        }
        wave3_results = await parallel(
            downstream_roles,
            lambda r: agent(
                prompt=worker_prompt(r, role_specs[r], extra_context=downstream_context),
                schema=WORKER_SCHEMA,
                role=f"Worker: {r}",
                type_name=r,
                workspace="share",
            ),
        )
        for r in wave3_results:
            log(f"Wave 3 [{r['role']}]: {r['status']} ({r.get('commit', 'no-commit')})")
        require_done(*wave3_results)

    # Final Integration by lead
    remaining_to_merge = wave3_results if downstream_roles else (
        list(wave1_results) + ([adapters_result] if adapters_result else [])
    )
    if remaining_to_merge:
        phase("Integration (lead)")
        final_merge_summary = "\n".join(
            f"- {r['role']}: branch={r.get('branch', '')} commit={r.get('commit', '')} notes={r['handoff_notes']}"
            for r in remaining_to_merge
        )
        integration = await agent(
            prompt=(
                f"Goal: {goal}\n"
                f"Read `AGENTS.md` and `{binding}`.\n"
                "Merge the remaining worker commits into the current feature branch, "
                "update any contention files, registries, or generated architecture rules, "
                "and ensure all colocated specs accurately match the integrated code.\n\n"
                f"Worker commits:\n{final_merge_summary}"
            ),
            schema=WORKER_SCHEMA,
            role="Lead: Final Integration",
            type_name="lead",
            workspace="inherit",
        )
        log(f"Integration: {integration['status']} ({integration.get('commit', 'no-commit')})")
        require_done(integration)

# Final Verification Gate
phase("Verification (verifier)")
final_specs = collect_specs(scan_dirs)
verification = await agent(
    prompt=(
        f"Audit the completed implementation in `{feature_dir}` for goal: {goal}\n"
        f"Read `AGENTS.md`, `{binding}`, and all colocated specs:\n{final_specs}\n"
        "Run the project verification gates defined in the binding and return PASS or FAIL."
    ),
    schema=VERIFIER_SCHEMA,
    role="Independent Verifier",
    type_name="verifier",
    workspace="inherit",
)
log(f"Verifier verdict: {verification['verdict']}")
print(verification)
if verification["verdict"] == "FAIL":
    raise SystemExit(1)
