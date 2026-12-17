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

## Execution

Use the [delivery protocol](../../references/spec-reference.md#7-delivery-protocol) on every harness, including narrow changes. Run `bosco-doctor` first and stop on conflicts. Require a reviewed plan, explicit Go for its digest and a clean, isolated project checkout. Never infer approval from a run ID.

1. Resume the approved run. Dispatch only the returned job, with its exact prompt and workspace. Workers edit separate detached worktrees. Only lead edits contention files. The engine serializes handoffs.
2. Lead integrates authorized upstream commits, runs generation and freezes contracts before dependent clients, UI or ops. Block on failure, stale artifacts or overlapping changes. Integration never grants permission to merge branches or publish.
3. Require a fresh independent read-only verifier on the integrated revision. Report successful commands verbatim, all blocking findings and any unavailable checks. For full qualification, also require current project evidence with `--qualify`.
4. Only PASS completes delivery. A verifier FAIL permits at most two targeted correction rounds. Correct only the findings. BLOCKED and NOT_RUN stop dispatch. Reconcile interrupted work before resuming. Reopen approval for changed scope or specs.
