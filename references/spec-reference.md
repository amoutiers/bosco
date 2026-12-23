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
| **Schema** | `*.schema.cue` | `#SchemaSpec` | `lead` + `adapters` |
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
  - **Exhaustive and exclusive ownership**. Paths in `contracts`, `depends_on`, and `inherits` are resolved relative to the spec. Entries in `owns` name files or use globs to match files. `--check-unowned` checks every requested subtree for unclaimed source files.
  - **Physical quality budgets** (`binding.quality_budgets`): `max_owns_per_spec`, `max_file_lines`, and `max_nesting_depth`.

## 4. Agent Roster & Spec-Driven Routing

Use the approved layers including planned specs (every agent uses `model: inherit` or the harness default):

- **`lead`**: Owns `*.feature.cue`, `*.contract.cue`, `*.schema.cue`, `*.policy.cue`, and **all shared contention files** (global wiring, registries, lockfiles, generated contracts). Coordinates waves and merges worker branches.
- **`challenger`** *(required for complex plans, read-only)*: Single pre-build adversarial review of `*.feature.cue` + `*.contract.cue` against `*.policy.cue`.
- **`domain`** *(isolated detached worktree)*: Triggered by `*.domain.cue`. Reads `*.policy.cue`, `*.feature.cue`, `*.domain.cue`.
- **`adapters`** *(isolated detached worktree)*: Triggered by `*.data.cue` or implementing `*.contract.cue`. Reads `*.policy.cue`, `*.domain.cue`, `*.contract.cue`, `*.data.cue`.
- **`client`** *(isolated detached worktree)*: Triggered when a consumer binds to `*.contract.cue` (state, effects, SDK/map/canvas engines). Reads `*.policy.cue`, `*.feature.cue`, `*.contract.cue`, `*.ui.cue`.
- **`ui`** *(isolated detached worktree)*: Triggered by `*.ui.cue`. Reads `*.policy.cue`, `*.feature.cue`, `*.contract.cue`, `*.ui.cue`.
- **`ops`** *(isolated detached worktree)*: Triggered by `*.ops.cue`. Reads `*.policy.cue`, `*.data.cue`, `*.contract.cue`, `*.ops.cue`.
- **`verifier`** *(read-only, current workspace)*: Always runs last. Runs `bosco-validate --strict --check-unowned`, audits all touched specs against the final diff, and executes project verification gates.

## 5. Targeted coverage

Use one repository per invocation. Pass `--repo-root` for projects without
Git or a root binding. Discovery indexes that root. Validation follows parent
specs, peer ownership claims, transitive references and explicit policy
`inherits`. A directory with any non-policy spec governs its subtree.
`--check-unowned` and `--qualify` reject unclaimed source files throughout
each requested subtree. `UNOWNED` means a spec governs the directory.
`UNMANAGED` means no spec governs it, including after the last spec was
removed. A target with no coverage also reports `EMPTY`.

When upgrading, claim each reported source or explicitly exempt legacy
areas with root binding `unmanaged_globs: ["legacy/**"]`. Outside governed
directories, an exact `verified_by.file` for a `test` or `suite` is excluded
as a test harness. Inside governed directories it still needs ownership.
Default file ignores and budget ignores
remain separate. Hidden and build directories are pruned from recursive
ownership scans. Strict delivery and freeze require generated contract
files. Use `--stage brief` before generation.

`--json` lists selected specs, covered, excluded, unmanaged and unowned paths
relative to the project. Each diagnostic carries a stable code, path and
human message. Use codes for automation. A successful schema-only check in
an unmanaged repository gives no coverage guarantee.

## 6. Verification protocol

Scenario and invariant `verified_by` accept a string, an object or a nonempty array. Every entry is mandatory.
Use `{kind:"test", target:"suite::case", file:"tests/core.py"}`.
Kinds are `file`, `test`, `suite`, `visual`, `manual` and `native`. Paths
are relative to the project root. A file reference names its path in
`target`. Other kinds use the project's stable name and optional source file.
For 0.1 strings, `::` denotes a named test, otherwise a slash or dot denotes
a file and a bare name denotes a test. Migrate ambiguous names explicitly.

Project CI discovers enabled checks with its own framework and exports a
JSON array outside the working tree. Match the entire normalized reference
exactly once. For example, for an immutable source snapshot:

```json
[{"ref":{"kind":"test","target":"suite::case","file":"tests/core.py"},
  "revision":"snapshot-42","resolved":true,"outcome":"PASS"}]
```

Record missing or renamed checks as unresolved. Record disabled checks as
`DISABLED`. Other outcomes are `PASS`, `FAIL`, `NOT_RUN`, `BLOCKED` and
`SKIPPED`. For manual or visual checks the integration retains the operator
receipt or capture and reports the observed outcome. Bosco trusts this
producer and never executes commands in a spec or evidence file.

* Basic validation reports declarations and existing file targets.
* `--require-verified-by` requires resolution. Supply `--evidence results.json`
  for named checks. Use `NOT_RUN` for discovery without execution.
* Legacy arrays support discovery only. For qualification, choose a trusted
  executable outside worker control with `--runner /absolute/path` or
  `BOSCO_RUNNER`. Delivery pins its SHA-256 at approval. Protect its dependencies
  and receipts too. Never execute arbitrary strings received from a spec.
  Map known references to project checks or independently authenticated local
  results. Reject unknown checks. A dishonest runner can fabricate results.
* Run `--qualify --role domain` with one role option per implementation role
  and the same ordered directories as delivery. Use a clean Git HEAD or pass
  `--revision` for immutable exports. The executable receives JSON on stdin
  with `revision`, `producer` (executable digest), `scope` (paths, specs, roles,
  stage) and `checks` (distinct normalized references). Exit zero and print
  the array above with the exact producer and scope on each row plus nonempty
  `output` containing the actual log or receipt. Preserve the JSON report.
  Every row must resolve and pass on that revision.
* Static, verifier and selected role commands are suite targets. Required UI
  checks use kind visual and target the UI id. Declare independent gates in
  `binding.acceptance`, e.g. `architecture:{applicable:true}` and
  `native:{applicable:false, reason:"No device interface"}`. Each declared
  gate needs an explicit decision. Targets use the gate name and suite kind
  except native and visual which use their own kind.

## 7. Delivery protocol

On macOS or Linux, start in a clean, isolated Git project with its binding.
Run `bosco-doctor` and stop on conflicts. Use a fresh run ID per approval.
Antigravity passes the object below to `scripts/run_feature.py` via
`run_workflow`. Claude Code and Codex feed one JSON object per invocation to
`python3 /absolute/plugin/scripts/delivery.py` on stdin from the project root.
The latter emits a single JSON response. Only verified PASS returns exit 0.
Inspect the response even on exit 1.

```json
{"run_id":"export-01","goal":"Export a report","feature_dir":"report",
 "extra_dirs":["view"],"roles":["domain","adapters","client","ui"],"complex":true}
```

* List exactly the affected roles, even when their specs are pending. Set
  `verify_only:true` with an empty roster for a read-only audit. Contracts,
  multiple layers or directories automatically require challenge for builds.
* For PENDING invoke a fresh agent of the given role with the exact prompt.
  For Codex challenger and verifier use the [guarded launcher](../README.md#guarded-review-jobs). Never fall back to unguarded review.
  Workers must use only the assigned absolute worktree. No shared writable
  sessions. The Antigravity bridge handles dispatch and reply. Native callers
  submit `{"run_id":"export-01","token":"…","reply":{…}}`. The challenge
  returns `verdict` and `blocking_findings`. Workers and lead return `status`
  (done or blocked), `commit`, `changed_files`, `checks_run` and `handoff_notes`.
  Lead applies authorized commits without overwriting existing changes.
  Verifier returns `revision`, `verdict`, `blocking_findings` and `checks_run`.
  Record exact successful commands. Require the strict command shown above
  and all verifier and static checks. Corrections follow the same gates.
* NOT_RUN with a plan requests human review. Only after explicit Go submit
  `{"run_id":"export-01","approval":"<scope digest>"}`. The digest binds the
  revision, contracts and plan. Never continue a rejected plan.
* Resume with only the run ID. If BLOCKED with a pending job, inspect its
  worktree and receipts. Submit the original observed result using its token.
  Never repeat a side effect whose outcome is unknown. A terminal result is
  replayed without dispatch. Review changed approvals under a new run ID.
  Preserve local receipts and worktree locations under the Git directory's
  `bosco/` until acceptance. Remove detached worktrees with Git only after
  confirming their changes are integrated and retention is authorized.

Set BOSCO_RUNNER before preparation and keep it through delivery. Declare
disjoint repository-relative role paths. A star stays within a segment and
a double-star segment spans zero or more segments. Shared paths are lead-only.
Use `{feature_dir}` for the first approved directory. Commit all typed specs
before approval. Start a new run for intent changes. Git checks detect edits
afterwards. Use read-only roles only on a harness that prevents writes both
inside and outside the project. The coordinator cannot enforce OS isolation.

## 8. Lifecycle and migration

The release version also identifies the schema. Upgrade from 0.1.0 in a
clean branch. Retain the original commit and acceptance results. Validate
the existing files, resolve duplicate project-wide `(type,id)` pairs, then
convert ambiguous string references before enabling qualification. Existing
`must` and `must_not` remain valid. Give individually tracked requirements
permanent local IDs with a scenario link, for example:

```cue
requirements: [{id:"REQ-01", statement:"Emit one record.", scenarios:["SC-01"]}]
```

* Identify clauses by spec type, stable spec ID and local ID. Preserve IDs
  through moves and wording changes. Never renumber or recycle retired IDs.
  For a semantic replacement allocate a new ID and record old and new IDs,
  reason and acceptance revision in a decision or retirement commit.
* Before moving or retiring a contract, inspect `contracts` in the JSON
  report, including reverse paths, named external consumers and compatibility.
  For coordinated changes approve the full consumer set together. For backward
  compatibility run the old consumer tests. For versioned changes keep the old
  interface until migration and sunset approval. Update paths, generated files,
  checks and dependent implementations in the same delivery.
* Amend policies only with approval. Revalidate all descendants, reopen stale
  plans and rerun affected checks. On removal delete the obsolete live specs
  and owned implementation together. Run full strict validation for dangling
  spec references and unclaimed sources. Also check imports and other runtime
  references with project tools. When removing the last capability, review the
  intentional empty scope explicitly.
* Preserve approved decisions, release identity, full Git revisions, test
  inventory, outcomes and manual receipts in the project's retained acceptance
  store. A local runner journal alone is temporary. Retrieve former specs with
  `git show <revision>:<path>`. Keep only active specs in discovery.

## Contract comparison

The trusted executable also implements the contract verifier. Each contract
check has kind `contract` and target equal to the repository-relative spec
path. Look it up in `scope.contracts`. Resolve artifact paths relative to that
spec. Map the declared producer and consumer identities to actual sources using
project configuration. Compare the producer and generated outputs at freeze
and include every consumer at delivery. Return a mandatory `discrepancies`
array with file, operation and mismatch details. Any entry blocks even when
the outcome says PASS. Use BLOCKED if extraction is unavailable.

Run `--qualify --stage freeze` to check only this surface before consumers
exist. Normal qualification repeats the comparison on the integrated tree.
See [the JSON comparator](../scripts/test_contract.py) for a minimal example
where filenames identify participants and the entire operations array serves
as the extracted surface. Projects supply their own extraction and comparison.

### Document schemas

Use `*.schema.cue` for a versioned document format. Describe the loader API
in `*.contract.cue` and link to the schema via `depends_on`. Reserve the
`contracts` field for operation contracts.

```cue
type: "schema"
id: "station-format"
summary: "Station catalogue compatibility."
producer: "creator"
consumers: ["reader"]
current: "v3"
compatibility: {
    policy: "versioned"
    readable: ["v1", "v2", "v3"]
    rejected: ["v4"]
}
write_cases: {
    current: {readback: "accept", malformed: "reject"}
    previous: upgrade: "reject"
}
done_when: ["All profile checks pass."]
```

Profile and participant names use kebab case. Consumers share the read set.
Use an empty rejected list if there are no negative read fixtures.
Declare at least one current write case. The optional previous group
applies to every other readable profile. Each group maps unique case
names to expected results. Negative cases exercise real rejection paths.
The project owns the fixtures, extraction and interpretation of its format.

Inspect `document_cases` in the JSON report. Freeze includes writer cases.
Delivery repeats these and adds each consumer crossed with each readable
and rejected profile. The plan records both matrices. The runner receives
the applicable matrix in `scope.document_cases[ref.target]`. Both types share the `contract` verification kind. Dispatch on
`scope.contracts[ref.target].type` (`schema` or `contract`) before accessing operations.

For each successful document check, add `observations` to the result row
beside `discrepancies: []`. Return a map of case IDs to measured
`accept` or `reject` values. IDs have the form
`profile/participant/read/validate` or `profile/participant/write/case`.
For example the v4 read above must produce `"v4/reader/read/validate": "reject"`.
Use measured outcomes from pinned inputs. Copying expected values cannot
establish compatibility. A missing, extra or wrong value invalidates a
claimed PASS, including during v2 receipt replay. Report real mismatches
as FAIL with discrepancies, unavailable extraction as BLOCKED. Existing
operation results keep their original shape. See the [Rust observation
pilot](../docs/b15/native.py) for an isolated example.

Use `--approved-base <commit>` on validation or qualification, or pass
`approved_base` when creating a delivery plan. Supply the last approved
project revision from your acceptance store. Bosco resolves it to a commit
and pins it in the plan. The project-wide comparison rejects missing or
replaced document schemas, dropped consumers, readable profiles, negative
fixtures and write expectations. A rejected profile may become readable.
A changed producer also requires review. The same comparison runs during
`--base` impact analysis. Without either input Bosco checks the current
claims alone. It cannot infer an earlier compatibility promise.

## Change impact

From the repository root run `bosco-validate --base HEAD --check-unowned --json`.
The comparison includes untracked files and both sides of renames. Inspect
`impact` for direct changes, transitive links, deleted specs and validation
dependencies. Inspect `fallback` for uncertainty such as ownership globs,
removed claims, policy changes or broken links. Maintain explicit depends_on
or contracts edges for logical consumers. Names alone do not describe imports.
Use whole-project qualification for delivery.

## Budget exceptions

Use `binding.quality_budgets.overrides`, for example
`[{scope:"mod/table.py",owner:"data",reason:"Lookup table",max_file_lines:800}]`.
Use spec paths for max_owns_per_spec and source paths for max_file_lines
or max_nesting_depth. An explicit limit overrides ignores and defaults for
that metric only. Generated artifacts without ordinary ownership keep their
historical exemption for unspecified metrics. Overlapping scopes conflict
regardless of order. Unmatched files retain the global policy.

### Opt-in qualification receipts, protocol 2

Use `--qualify --qualification-v2 /absolute/approval.json --runner /absolute/runner`
for a standalone run. Delivery takes the same object as `qualification_v2`
on every transition, with `id` equal to `run_id`. Keep the caller, runner
and private evidence root outside workers' control. Legacy arrays cannot
satisfy this protocol. Unversioned operation keeps its original semantics.

- Use canonical UTF-8 JSON with Python `json.dumps` sorted keys,
  `ensure_ascii=False`, `allow_nan=False`, separators comma and colon,
  no BOM, whitespace or trailing newline. Reject duplicate keys. The
  shared vector `{"a":true,"é":1}` has bytes `7b2261223a747275652c22c3a9223a317d`.
  Digests are lowercase SHA-256 over exact bytes.
- The [caller](../scripts/protocol.py) takes exactly `version` (integer 2),
  `id` (1 to 96 ASCII letters, digits, hyphens or underscores), `root`
  (existing canonical absolute private directory outside the checkout),
  `producer` and `policy` digests, `dependencies` (absolute file to digest),
  `parameters` (effective environment), and `rules` (ordered additional
  [qualification checks](../schemas/specs.cue)). The approved policy may
  also define `binding.qualification_v2`. Original obligations stay mandatory.
  Only explicit inapplicable acceptance entries with reasons are excluded.
- Stdin contains the reserved request. The runner explicitly checks the
  version, revision, scope, identity and requested checks. Each check has
  exactly one result, in request order. Use the [receipt helper](../scripts/receipts.py)
  to publish the final wrapper and return identical bytes on stdout.
  The request digest binds the full identity including the stage. Results
  carry `ref`, `resolved`, `outcome`, `reason` and `discrepancies`
  (a list of code strings, empty outside a failing contract). Successful
  [document schemas](#document-schemas) also require `observations`.
- The manifest binds the request digest, dependency map, results, per-row
  artifact path lists and artifact records. Record each log's literal argv
  and exit. Use data records for structured observations. Include no
  credentials. The caller checks exact bytes, scope and all outcomes.
  Each nonempty file is limited to 256 MiB, total 512 MiB, metadata 8 MiB.
  Reject links, repeated paths and unattached artifacts. Do not execute
  a command named by a receipt. A trusted runner owns the interpretation
  of project data. Rejected evidence carries no verified coverage.
- Use separate IDs and roots when rolling back. Only delivery may
  reconcile an interrupted attempt using the same immutable request.
  Diagnostics cannot cancel another failure. A passing regression proves
  reproduction of the approved baseline under its pinned comparator.

Before approval use `protocol.runtime_inputs()` from the reviewed checkout
to collect the required Python, CUE, Bosco script, schema and plugin
digests. Extend that map with trusted helper, input and tool paths, including
the baseline and comparator files of every regression check. Review the
map independently and retain it outside the worker tree. Record only
nonsensitive effective environment names and values in `parameters`.
The caller compares them and all declared digests before and after each
attempt and on delivery resume. Scripts selected by a runner must be
trusted independently, including indirect imports. A digest alone does
not isolate an untrusted process.

Inspect `decision`, `capabilities` and `reasons` separately. A delivery
can be BLOCKED because a capability measured FAIL. Missing approval,
invalid evidence or a changed environment must never be treated as an
executed failure of the product. A diagnostic breach remains visible
even when all mandatory obligations pass.
