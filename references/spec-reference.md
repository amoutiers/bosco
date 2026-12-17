# Bosco Reference: Colocated Typed CUE Specs & Agent Roster

Shared reference loaded on demand by `/bosco:brief`, `/bosco:build`, and `/bosco:audit` across Antigravity, Claude Code, and Codex.

## 1. Colocated Typed Specifications (`*.<type>.cue`)

Place specs directly inside the directories they govern (no `package` declaration or `cue.mod` required). Inherit executable `#constraints` downward from `.agents/*.policy.cue` and any ancestor `*.policy.cue` up to the repository root. Create a spec file only when a real responsibility exists.

Every `*.<type>.cue` file is validated with `cue vet -c` against Bosco's `schemas/specs.cue` unified with every applicable ancestor policy's `#constraints.<type>`.

| Type | File Pattern | CUE Definition | Primary Owner |
| :--- | :--- | :--- | :--- |
| **Policy** | `*.policy.cue` | `#PolicySpec` (+ `#constraints`) | `lead` (user approval required) |
| **Feature** | `*.feature.cue` | `#FeatureSpec` | `lead` |
| **Domain** | `*.domain.cue` | `#DomainSpec` | `domain` |
| **Contract** | `*.contract.cue` | `#ContractSpec` | `lead` + `adapters` |
| **Data** | `*.data.cue` | `#DataSpec` | `adapters` |
| **UI** | `*.ui.cue` | `#UiSpec` | `ui` |
| **Ops** | `*.ops.cue` | `#OpsSpec` | `ops` |

## 2. Executable Project Policies (`#constraints`)

Any `*.policy.cue` file may declare a `#constraints` definition using open structs (`...`) to mathematically enforce project-specific or module-specific invariants on all child specs:

```cue
import "list"

#constraints: {
	feature: {
		offline: {
			mode:             "required"
			when_unavailable: string & !=""
		}
		...
	}
	domain: {
		pure: true
		...
	}
	ui: {
		i18n: true
		visual_verification: {
			required:        true
			catalog_stories: true
			viewports:       list.Contains("1024x768")
			...
		}
		...
	}
}
```

## 3. Automated Enforcement Rules

- **At write/edit time (`PreToolUse` hook on Antigravity & Claude Code)**: active only in Bosco-enabled repositories (containing `.agents/bosco.policy.cue` or bootstrapping it). Blocks any write/edit to `*.<type>.cue` failing `cue vet -c` (closed schema, required fields, ID patterns `POL-XX`/`DEC-XX`/`SC-XX`/`INV-XX`, `#NoTodo` ban on `TODO`/`TBD`/`FIXME`/`XXX`, cross-layer isolation `domain` !-> `ui`/`data` and `ui` !-> `domain`/`data`, inherited `#constraints`), duplicate local IDs, `max_owns_per_spec`, or placement rules.
- **At verification/CI/pre-commit time (`bosco-validate --strict --check-unowned`)**:
  ```sh
  bosco-validate --strict --check-unowned <dir>
  ```
  Additionally enforces:
  - **Acyclic spec dependency graph** across `depends_on` and `contracts`.
  - **Exhaustive and exclusive ownership**. Paths in `contracts`, `depends_on`, and `inherits` are resolved relative to the spec. Entries in `owns` name files or use globs to match files. `--check-unowned` checks spec-governed directories and their subdirectories for unclaimed source files.
  - **Physical quality budgets** (`binding.quality_budgets`): `max_owns_per_spec`, `max_file_lines`, and `max_nesting_depth`.

## 4. Agent Roster & Spec-Driven Routing

Only spawn the agents whose spec types are affected (every agent uses `model: inherit` or the harness default):

- **`lead`**: Owns `*.feature.cue`, `*.contract.cue`, `*.policy.cue`, and **all shared contention files** (global wiring, registries, lockfiles, generated contracts). Coordinates waves and merges worker branches.
- **`challenger`** *(optional, read-only)*: Single pre-build adversarial review of `*.feature.cue` + `*.contract.cue` against `*.policy.cue`.
- **`domain`** *(isolated worktree/share workspace)*: Triggered by `*.domain.cue`. Reads `*.policy.cue`, `*.feature.cue`, `*.domain.cue`.
- **`adapters`** *(isolated worktree/share workspace)*: Triggered by `*.data.cue` or implementing `*.contract.cue`. Reads `*.policy.cue`, `*.domain.cue`, `*.contract.cue`, `*.data.cue`.
- **`client`** *(isolated worktree/share workspace)*: Triggered when a consumer binds to `*.contract.cue` (state, effects, SDK/map/canvas engines). Reads `*.policy.cue`, `*.feature.cue`, `*.contract.cue`, `*.ui.cue`.
- **`ui`** *(isolated worktree/share workspace)*: Triggered by `*.ui.cue`. Reads `*.policy.cue`, `*.feature.cue`, `*.contract.cue`, `*.ui.cue`.
- **`ops`** *(isolated worktree/share workspace)*: Triggered by `*.ops.cue`. Reads `*.policy.cue`, `*.data.cue`, `*.contract.cue`, `*.ops.cue`.
- **`verifier`** *(read-only, current workspace)*: Always runs last. Runs `bosco-validate --strict --check-unowned`, audits all touched specs against the final diff, and executes project verification gates.

## 5. Targeted coverage

Use one repository per invocation. Pass `--repo-root` for projects without
Git or a root binding. Discovery indexes that root. Validation follows parent
specs, peer ownership claims, transitive references and explicit policy
`inherits`. A directory with any non-policy spec governs its subtree.
`--check-unowned` fails on unclaimed files there and on targets with no
governing spec. Explicitly exempt legacy areas with root binding
`unmanaged_globs: ["legacy/**"]`. Default file ignores and budget ignores
remain separate. Hidden and build directories are pruned from recursive
ownership scans. Strict delivery and freeze require generated contract
files. Use `--stage brief` before generation.

`--json` lists selected specs, covered, excluded, unmanaged and unowned paths
relative to the project. Each diagnostic carries a stable code, path and
human message. Use codes for automation. A successful schema-only check in
an unmanaged repository gives no coverage guarantee.
