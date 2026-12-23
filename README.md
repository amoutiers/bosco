<p align="center">
  <img src="assets/logo.svg" alt="Bosco logo" width="180" />
</p>

# Bosco

Universal, stack-agnostic specification and multi-agent delivery plugin for **Antigravity**, **Claude Code**, and **Codex**.

Bosco replaces drifting prose specifications with **colocated typed CUE specs** (`*.<type>.cue`) stored directly beside the code they govern. It enforces executable project invariants via inherited CUE `#constraints`, catches structural debt with language-agnostic anti-spaghetti checks, and coordinates 8 specialized agent roles (`lead`, `challenger`, `domain`, `adapters`, `client`, `ui`, `ops`, `verifier`) from functional framing to verified delivery.

All agent definitions use `model: inherit` (or the harness default on Codex) with zero hardcoded model versions.

## Why "Bosco"?

On a ship, the **bosco** (French for *boatswain*, or *bosun*) is the senior deck petty officer in charge of the hull, rigging, anchors, and deck crew. They translate the officers' orders into coordinated deck work, inspect the equipment, and keep the vessel shipshape.

In the same way, this plugin keeps a codebase shipshape: it turns high-level intent into executable specifications, checks structural integrity, and coordinates a specialized crew of agents from framing to verified delivery.

## Prerequisites

- **Python 3.10+** (`python3 --version`)
- **CUE CLI v0.18.0 or later** (stable releases). Check the version on `PATH` with `cue version`.
- **`~/.local/bin` on `PATH`** to invoke `bosco-validate` directly from any repository
- At least one supported harness: **Antigravity**, **Claude Code**, or **Codex**

## Quick Start

### 1. Install Bosco across your local harnesses

From the root of this repository:

```sh
python3 scripts/install.py
```

Expected effects:
- Generates Claude Code agents ([agents/](agents/)) and Codex agents ([codex/agents/](codex/agents/)) from the canonical definitions in [roles/](roles/).
- Links `~/.local/bin/bosco-validate` to [scripts/validate_specs.py](scripts/validate_specs.py).
- Syncs the Antigravity plugin into `~/.gemini/config/plugins/bosco/`.
- Validates and installs `bosco@bosco` in Claude Code (when `claude` is on `PATH`).
- Copies the eight Codex role files into `$CODEX_HOME/agents` (default `~/.codex/agents`) and registers `bosco@bosco` when `codex` is on `PATH`.

Codex CLI 0.177.3 lists symlinked roles but refuses to launch them.
Run `python3 scripts/install.py --codex` to migrate legacy links pointing
into this checkout. No role entries in `config.toml` are needed. Start a
fresh Codex session after installation.

If a destination contains a conflicting file, directory, or symlink, the installer stops and reports the path. Review the existing item before moving it aside and retrying.

You can also target individual harnesses:

```sh
python3 scripts/install.py --generate-only
python3 scripts/install.py --cli --antigravity
python3 scripts/install.py --claude
python3 scripts/install.py --codex
```

Verify the installation:

```sh
bosco-validate --version
bosco-doctor
bosco-validate --help
python3 -m unittest discover -s scripts
```

The test suite exits `0` and prints `OK`. On Claude Code, `claude plugin details bosco@bosco` lists 3 skills, 8 agents, and 1 `PreToolUse` hook.

In **Codex CLI**, use `$bosco:audit`, `$bosco:brief` and `$bosco:build` for the
three commands below. Quote the prompt with single quotes in a shell, for
example `codex exec '$bosco:audit Check this repository'`. In the local
0.177.3 test, slash commands in a plain `codex exec` prompt did not load
the skill instructions.

### 2. Bootstrap a repository

Inside a target project, invoke **`/bosco:audit`** to generate `.agents/bosco.policy.cue` from the project's architecture rules and quality gates.

**Example** (illustrative minimal `.agents/bosco.policy.cue`):

```cue
import "list"

type:    "policy"
id:      "my-project-bosco-binding"
summary: "Executable architecture policies and quality budgets for my-project."
scope:   "project"

rules: [
	{
		id:        "POL-01"
		severity:  "must"
		statement: "Keep domain logic pure and decoupled from I/O and UI frameworks."
	},
]

#constraints: {
	domain: {
		pure: true
		...
	}
	ui: {
		visual_verification: {
			required:  true
			viewports: list.Contains("1024x768")
			...
		}
		...
	}
}

binding: {
	contention_files: ["Cargo.toml", "package.json"]
	quality_budgets: {
		max_file_lines:    400
		max_owns_per_spec: 10
		max_nesting_depth: 6
	}
	roles: {
		domain: {paths:["src/core/**"], checks:["test-core"]}
		verifier: {
			checks: ["bosco-validate --strict --check-unowned"]
		}
	}
}
```

Validate the policy file:

```sh
bosco-validate --strict .agents/bosco.policy.cue
```

Expected output: `OK: 1 CUE spec(s) validated.` (exit code `0`).

### 3. Brief and build a feature

1. Run **`/bosco:brief`** with a raw product idea or change request. Bosco asks only high-leverage clarifying questions, writes zero-ambiguity `*.feature.cue` / `*.contract.cue` (and `*.ui.cue` if needed), optionally runs `challenger`, and stops at a single **Go/No-Go checkpoint**.
2. After your approval, run **`/bosco:build`**. Bosco dispatches the approved roles, including planned layers, through the [delivery protocol](references/spec-reference.md#7-delivery-protocol) and finishes with an independent read-only **`verifier`** audit.

## Skills

| Skill | Purpose | Source |
| :--- | :--- | :--- |
| **`/bosco:brief`** | Clarify a raw functional need into validated colocated CUE specs (`problem`, `user_value`, `decisions`, `scenarios`, `must`/`must_not`, `out_of_scope`) and stop for one Go/No-Go checkpoint. | [skills/brief/SKILL.md](skills/brief/SKILL.md) |
| **`/bosco:build`** | Implement approved CUE specs in isolated worktrees (or run targeted structural remediation) through `verifier` PASS (max 2 fix rounds). | [skills/build/SKILL.md](skills/build/SKILL.md) |
| **`/bosco:audit`** | Bootstrap `.agents/bosco.policy.cue`, migrate an existing module to colocated `*.cue` specs, or run strict compliance and anti-spaghetti audits. | [skills/audit/SKILL.md](skills/audit/SKILL.md) |

## Colocated CUE Spec Types

All 7 closed schemas are defined in [schemas/specs.cue](schemas/specs.cue). Detailed rules and agent routing live in [references/spec-reference.md](references/spec-reference.md).

| File Pattern | CUE Schema | Primary Owner | Governs |
| :--- | :--- | :--- | :--- |
| `*.policy.cue` | `#PolicySpec` | `lead` (user-approved) | Project/module rules, executable `#constraints`, quality budgets, placement |
| `*.feature.cue` | `#FeatureSpec` | `lead` | Product `problem`/`user_value`, `decisions` (`DEC-XX`), `scenarios` (`SC-XX`), `offline`, `done_when` |
| `*.domain.cue` | `#DomainSpec` | `domain` | Pure invariants (`INV-XX` + `verified_by`), algorithms, ports, domain errors |
| `*.contract.cue` | `#ContractSpec` | `lead` + `adapters` | Boundary operations, payloads, error model, compatibility policy |
| `*.data.cue` | `#DataSpec` | `adapters` | Persistence, migrations, integrity, retries, external I/O |
| `*.ui.cue` | `#UiSpec` | `ui` | Visual states, design system primitives, i18n, accessibility, visual checks |
| `*.ops.cue` | `#OpsSpec` | `ops` | Batch/ingestion jobs, infra manifests, limits, observability, runbooks |

## Validation & Anti-Spaghetti Enforcement

### Real-time `PreToolUse` hook (Antigravity & Claude Code)

[scripts/spec_hook.py](scripts/spec_hook.py) auto-detects both Antigravity (`write_file`/`edit_file`) and Claude Code (`Write`/`Edit`/`MultiEdit`) payloads.

- **Scoped to Bosco repos**: passes through immediately (`allow`) in repositories that do not contain `.agents/bosco.policy.cue` (unless creating `.agents/bosco.policy.cue` itself), so unrelated CUE files in other projects are never blocked.
- **Blocks invalid writes**: rejects closed-schema violations, `TODO`/`TBD`/`FIXME`/`XXX` (`#NoTodo`), inherited `#constraints` failures, duplicate local IDs (`POL-XX`, `DEC-XX`, `SC-XX`, `INV-XX`), cross-layer isolation violations (`domain` !-> `ui`/`data`, `ui` !-> `domain`/`data`), `max_owns_per_spec`, and placement violations.

### Strict CLI validation (`bosco-validate`)

```sh
# Basic schema + inherited #constraints + dependency cycle check
bosco-validate <dir>

# Strict mode: verify owned/referenced paths exist, detect ownership collisions,
# enforce physical quality budgets (max_file_lines, max_nesting_depth, max_owns_per_spec),
# and reject orphan source files in spec-governed directories
bosco-validate --strict --check-unowned <dir>

# Optional flags: resolve all SC and INV references using the project inventory
bosco-validate --strict --check-unowned --require-verified-by --evidence /path/to/checks.json --json <dir>
# Require passing results on the current clean revision
bosco-validate --qualify --runner /absolute/trusted-runner --role domain <dir>
```

Exit codes: `0` when all discovered specs pass; `1` when any check fails.

For **Codex** (which has no `PreToolUse` write hook) and CI pipelines, run `bosco-validate --strict --check-unowned` in your repository's pre-commit hook or CI workflow.

## Multi-Harness Compatibility

| Capability | Antigravity | Claude Code | Codex |
| :--- | :--- | :--- | :--- |
| Manifests | [plugin.json](plugin.json), [.antigravity-plugin/plugin.json](.antigravity-plugin/plugin.json) | [.claude-plugin/plugin.json](.claude-plugin/plugin.json), [.claude-plugin/marketplace.json](.claude-plugin/marketplace.json) | [.codex-plugin/plugin.json](.codex-plugin/plugin.json), [.agents/plugins/marketplace.json](.agents/plugins/marketplace.json) |
| Skills | [`/bosco:*`](skills/) | [`/bosco:*`](skills/) | [`$bosco:*`](skills/) |
| Agents (8 roles) | Generated in `~/.gemini/config/plugins/bosco/agents/<role>/agent.md` | Generated in [agents/](agents/) (`<role>.md`) | Generated in [codex/agents/](codex/agents/) (`<role>.toml`), copied to `$CODEX_HOME/agents/` |
| `PreToolUse` hook | [hooks.json](hooks.json) | [hooks/hooks.json](hooks/hooks.json) | Use `bosco-validate` in pre-commit / CI |
| Multi-wave execution | [scripts/run_feature.py](scripts/run_feature.py) (`run_workflow`) or [sandboxed CLI roles](scripts/agy_delivery.py) | Native agents via delivery.py | Native agents via delivery.py |

### Antigravity permissions and unattended runs

For native workflows, review the exact installed `scripts/run_feature.py`,
workspace and arguments. Grant one-time access for the file and script
execution in an interactive client or ACP. Review each child agent's tools
separately. A [command prefix cannot authorize a workflow script](https://antigravity.google/docs/dynamic-workflows/).
A successful CLI exit or empty answer does not establish a Bosco verdict.

For print mode, start with [agy_delivery.py](scripts/agy_delivery.py) in a
clean, isolated project. It uses the [same JSON protocol](references/spec-reference.md#7-delivery-protocol)
and starts a fresh `agy --no-server --agent <role>` in the assigned worktree
for each job. Use a configured test home with the Bosco CLI and Antigravity
roles installed. Store input files outside the project.

```sh
bosco-doctor && python3 -B /path/to/bosco/scripts/agy_delivery.py < /path/to/plan.json
# After NOT_RUN, review the plan and approve its exact digest before continuing.
bosco-doctor && python3 -B /path/to/bosco/scripts/agy_delivery.py < /path/to/approval.json
```

Only Bosco PASS exits zero. Inspect JSON on other exits. A denied tool,
CLI failure or unreadable response leaves the job pending. Resume by run
ID to inspect the job and reconcile its effects before submitting a receipt.
Never switch dispatch methods automatically after a failed attempt.
No global permission override or settings edit is needed.

## Maintaining Bosco

### Single-source editing workflow

- Edit canonical role instructions **only** in [roles/](roles/).
- Re-run `python3 scripts/install.py` after editing roles, skills, schemas, or scripts to regenerate [agents/](agents/), [codex/agents/](codex/agents/), and refresh installed harness targets.

### Running tests and manifest validation

```sh
python3 -m unittest discover -s scripts
claude plugin validate --strict .
```

### Release checks and rollback

Use one immutable checkout per release. Run `python3 scripts/install.py --check`
to compare manifests, schema version and generated roles. The CLI reports Git
HEAD when available and a SHA-256 of runtime files even in plugin caches.
Run `bosco-doctor` before delivery. Resolve every conflicting executable,
agent file or divergent plugin cache it lists, including retained older versions.
Use the installer output directory for Antigravity validation. The repository
itself contains Claude-format agents.

For CLI and Antigravity links, run the destination checkout's
`python3 scripts/install.py --cli --antigravity --replace-from /path/to/old`.
Reverse the checkout paths to roll back. The previous checkout must still
exist. Only matching links can switch. Registration and cache changes in
Claude and Codex are separate harness operations. Use a fresh profile or
uninstall the old plugin and re-register the intended marketplace before
reinstalling. For Codex use
`python3 scripts/install.py --codex --replace-from /path/to/old`.
This replaces legacy links to the old checkout and files matching its
generated roles byte for byte. If you edited the roles in place, keep a
copy of the previous checkout for comparison or review and move the stale
installed files aside. Check the doctor again after any partial failure.

For the legacy 0.1.0 installer, retain a separate working profile and the
pre-migration project revision. Restore both together. The old schema rejects
structured verification references and tracked requirements. See the
[qualification record](docs/production-readiness-plan.md) for tested limits.

### Uninstall / recovery

Because `scripts/install.py` writes symlinks and registers user-scoped plugins, you can cleanly remove Bosco at any time:

- **CLI**: `rm -f ~/.local/bin/bosco-validate ~/.local/bin/bosco-doctor`
- **Antigravity**: `rm -rf ~/.gemini/config/plugins/bosco`
- **Claude Code**: `claude plugin uninstall bosco@bosco`
- **Codex**: `codex plugin remove bosco@bosco` and remove only the eight unchanged Bosco files from `$CODEX_HOME/agents` after comparing them with [codex/agents/](codex/agents/). Preserve any customized roles.

## License

MIT

### Guarded review jobs

For a pending challenger or verifier, feed the job object alone on stdin to
`python3 -B /path/to/bosco/scripts/agy_delivery.py --review codex` or
`--review agy`. Submit the returned object as the reply only on exit zero.
Codex starts a fresh read-only parent with approvals disabled and delegates
to the installed role. The Antigravity bridge and print dispatcher use
macOS sandbox-exec around an embedded CLI, including child commands.
Set BOSCO_AGY_MODEL to select an installed model for these CLI calls.
The CLI session directory (~/.gemini/antigravity-cli), private temporary
storage and terminal devices remain writable. Keep projects outside those
locations. Nested Seatbelt profiles cannot be applied, so only writable
roles use agy's own --sandbox. Unsupported hosts block agy review.
These controls cover local file writes by the launched processes. They
do not isolate network services, external tools or unrelated processes.
Native delegation alone has no equivalent qualification.

Codex review stages CUE inputs outside the checkout. The validator checks
the prepared module against the current spec, policies and schema, then
runs CUE itself without creating files. Changed or missing inputs fail
validation. Project checks must also work without temporary writes.

### Conventional Commits

Opt in per repository with a tracked `.agents/bosco.commits.json`. This
policy is independent of feature specs. For example, a small CLI project
could use the following file.

```json
{
  "types": {"feat": "minor", "fix": "patch", "docs": "none"},
  "require_scope": false,
  "scopes": ["cli", "api"],
  "pre_major": true
}
```

The keys of `types` are the permitted lowercase types. Map each one to
`none`, `patch`, `minor` or `major`. Omit `scopes` or use an empty array
to allow any scope matching `[A-Za-z0-9_][A-Za-z0-9_./-]*`. Both flags
default to false. Write `fix(cli): handle empty input`. Use a blank line
before the body. A `!` before the colon or a `BREAKING CHANGE: ...` or
`BREAKING-CHANGE: ...` line requests a major bump. With `pre_major` enabled,
major bumps on 0.x become minor bumps. The largest bump wins. A range of
only `none` commits produces no release.

Bosco includes this policy in the approved plan, asks writing agents to
compose the message and checks every new commit before accepting each
handoff. Projects without the file retain their existing delivery behavior.
After installing the CLI, run these commands from the project root.

```sh
bosco-commits install-hook
bosco-commits check --base v0.2.0 --head HEAD
bosco-commits release
```

Install once per clone from the primary checkout. The installer refuses
to replace a foreign hook. For a custom hook, invoke
`bosco-commits message "$1" || exit 1` from your existing `commit-msg`.
The Git hook is shared across worktrees. Keep the policy on each active
branch using it. In CI, fetch full history and run the same `check`
against the incoming head, excluding the base and its ancestors. Omit
`--base` to validate all reachable commits, including merge commits.
Use conventional merge titles or a linear history.

`release` prints a Markdown changelog preview from the highest stable
`vX.Y.Z` tag in the current history. For a reworded release, it accepts
a unique ancestor with the same tree and author timestamp. Use `--tag vX.Y.Z` to choose a stable release explicitly.
After a history rewrite, also pass `--base <replacement-commit>` for the
equivalent ancestor. Bosco checks that its tree matches the tag. The preview
does not edit files, create tags or publish anything.
