---
name: audit
description: Use when the user invokes /bosco:audit or wants to bootstrap .agents/bosco.policy.cue, migrate an existing module to colocated CUE specs, or run a strict compliance and anti-spaghetti audit (--strict --check-unowned).
---

# /bosco:audit

Bootstrap Bosco in a repository, migrate existing modules to colocated CUE specifications, or run strict spec/ownership/quality-budget audits.

Read [spec-reference.md](../../references/spec-reference.md) for the 7 spec types, `#constraints`, and enforcement rules.

## Modes

### 1. Bootstrap Project Policy (`.agents/bosco.policy.cue`)

When `.agents/bosco.policy.cue` does not exist yet:
1. Read repository `AGENTS.md`, architecture rules, CI/Taskfile gates, and design/UX policies.
2. Draft `.agents/bosco.policy.cue` (`#PolicySpec`) with:
   - Normative `rules` (`POL-01`, ...).
   - Executable `#constraints` (`feature`, `domain`, `contract`, `data`, `ui`, `ops`) encoding non-negotiable project invariants.
   - `binding`: `contention_files`, `contract_freeze`, `quality_budgets` (`max_owns_per_spec`, `max_file_lines`, `max_nesting_depth`), `static_analysis_checks`, `roles`, and `placement` globs.
3. Validate with `bosco-validate .agents/bosco.policy.cue` and confirm the policy with the user.

### 2. Migrate an Existing Module to Colocated `*.cue` Specs

When adopting Bosco on an existing capability/module:
1. Inventory the module's real files (domain, adapters/data, contracts/IPC, client/UI, ops) and existing tests.
2. Create ONLY the spec files corresponding to actual responsibilities (`*.feature.cue`, `*.domain.cue`, `*.contract.cue`, `*.data.cue`, `*.ui.cue`, `*.ops.cue`), assigning every production source file explicitly in `owns`.
3. Run the strict audit below to catch orphan files, cycles, ownership collisions, or structural budget violations.

### 3. Strict Compliance & Anti-Spaghetti Audit

Run:
```sh
bosco-validate --strict --check-unowned <target_dir>
```

Report findings concisely grouped by category:
- **Schema / Policy violations**: failing `cue vet -c` or inherited `#constraints`.
- **Ownership & Graph errors**: cycles, missing paths, duplicate ownership, or unowned source files.
- **Physical quality budget violations**: files exceeding `max_file_lines`, `max_nesting_depth`, or `max_owns_per_spec`.

Do not weaken budgets or add ignores without explicit user approval. Recommend `/bosco:build` (Mode B) to remediate violations, or `/bosco:frame` if functional contracts need revision.
