---
name: build
description: Use when the user invokes /bosco:build or approves colocated CUE specifications (*.feature.cue, *.contract.cue, *.domain.cue, *.data.cue, *.ui.cue, *.ops.cue) for multi-wave feature implementation or direct structural/spec remediation.
---

# /bosco:build

Execute feature implementation or targeted remediation from validated colocated CUE specifications through independent verification (`verifier`).

Read [spec-reference.md](../../references/spec-reference.md) for the CUE spec types, automated rules, and agent routing table.

## Prerequisites

- Repository `.agents/bosco.policy.cue` exists.
- For new features or behavior changes: `*.feature.cue` (and `*.contract.cue` if applicable) are already briefed and approved (otherwise run `/bosco:brief` first).
- For direct remediation of an existing module (budget or spec violations): run `bosco-validate --strict --check-unowned <dir>` to identify exact violations before dispatching workers.

## Execution Modes

### Mode A: Standard Feature Build (Multi-Wave)

Infer active roles deterministically from the `*.<type>.cue` files under `feature_dir` (`domain`, `adapters`, `client`, `ui`, `ops`):

1. **Wave 1 (Parallel Upstream)**: `domain` implements pure core + `*.domain.cue` + TDD tests; `ui` builds catalog/fixture stories in parallel when not blocked by `client`.
2. **Wave 2 (Contract Freeze)**: `adapters` implements persistence/I/O + `*.data.cue` + thin handlers for `*.contract.cue`; `lead` merges Wave 1/2a, updates shared contention files, and runs the project's contract freeze/generation command.
3. **Wave 3 (Parallel Downstream)**: `client` binds typed clients/state/effects; `ui` wires components and runs visual verification; `ops` implements jobs/infra/runbooks + `*.ops.cue`.
4. **Integration & Verification**: `lead` merges remaining worker commits and reconciles contention files; `verifier` audits specs vs diff, runs `bosco-validate --strict --check-unowned`, and runs project verification gates (`PASS` or `FAIL`).

**Harness execution:**
- **Antigravity**: if `run_workflow` is available, run `scripts/run_feature.py` (resolved relative to this plugin, e.g. `~/.gemini/config/plugins/bosco/scripts/run_feature.py`) with `{"feature_dir": "...", "goal": "...", "binding": ".agents/bosco.policy.cue", "run_challenger": false}`.
- **Claude Code / Codex**: orchestrate the exact same waves using native parallel subagent calls in isolated worktrees (`Agent` with `isolation: "worktree"` in Claude Code; subagents + git worktrees in Codex), keeping shared contention files strictly on the coordinator/`lead`.

### Mode B: Small Change or Targeted Remediation

For narrow changes touching 1 to 3 independent layers (or fixing strict quality-budget alerts on an existing module):
- Dispatch only the affected role subagents (`domain`, `adapters`, `client`, `ui`, `ops`) directly (in parallel when owned files are disjoint; keep shared contention files on the coordinator/`lead`).
- Always finish with `verifier` (read-only) running:
  ```sh
  bosco-validate --strict --check-unowned <feature_dir>
  ```
  plus the project verification gates declared in `.agents/bosco.policy.cue`.

## Fix Loop Limit

- Maximum **2 targeted fix rounds** after a `verifier` `FAIL`.
- If still blocked after 2 rounds, stop and escalate the exact blocker to the user.
