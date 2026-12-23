# B14 · Document contracts, business workflows and evidence

Decision proposal, 23 December 2026. Study only. No runtime, policy or
project migration is approved by this document.

Inspected Bosco `22fb832`, genealogie `f1b37281` and navrouteedge
`ce22c73ed`. Paths prefixed G and N below refer to the latter two checkouts.
The probes used the repository [CUE definitions](../schemas/specs.cue),
not an installed plugin. The seven existing suffixes remain sufficient
for both pilots if the two extensions below prove viable.

| Candidate | Recommendation | New enforceable property |
| --- | --- | --- |
| B15 schema | Compare mandatory checks with a document variant | Bind versioned declarations to compatible readers and writers |
| B16 workflow | Add optional state machines to feature | Check graph consistency and link transitions to scenarios |
| B17 evidence | Keep project rules in domain and data | No shared extra check established |

## Observed limits

I exported the three G specs with `cue export`, modified one field at a
time in memory and piped JSON to
`cue vet -c schemas/specs.cue -d '#ContractSpec' json: -`, substituting
`#DataSpec` or `#FeatureSpec` for the other rows. These are structural
probes. They do not execute either application's tests.

| Input | Change | Observed |
| --- | --- | --- |
| G data/models/yaml-v1.contract.cue | Unchanged | Accepted |
| Same | Remove operations, transport or error_model separately | Each rejected |
| Same | Set transport to file | Rejected |
| G cli/src/models/models.data.cue | Set schema_version to v1 | Accepted |
| Same | Copy compatibility from the contract | Rejected |
| G cli/src/cli/genealogy.feature.cue | Add states ready and done | Rejected |
| Same | Set must to a transition from ready to unknown | Accepted |

The last two probes demonstrate a vocabulary gap. They do not imply that
a text checker could infer the intended graph.

## B15 · Prove coverage before choosing a representation

### First gate · Distinguish obligations from shared checks

Astra requested revision. Reproduce the baseline from Bosco `22fb832`.

```sh
PYTHONPATH=scripts python3 -B - <<'PY'
from decisions import select, decide
ref = dict(kind="contract", target="sample.contract.cue")
row = dict(ref=ref, resolved=True, outcome="PASS")
shared = select([ref] * 3, [])
assert len(shared) == 1 and decide(shared, [row])[0] == "PASS"
distinct = select([dict(kind="suite", target="read-" + v)
                   for v in ("v1", "v2", "v3")], [])
assert len(distinct) == 3
try:
    decide(distinct, [dict(row, ref=distinct[0]["ref"])])
except ValueError:
    print("Incomplete distinct checks rejected")
else:
    raise AssertionError("Incomplete coverage accepted")
PY
```

[Selection](../scripts/decisions.py) keys mandatory references by encoded
value before checking the response count. [Delivery](../scripts/delivery.py)
lines 115-119 and [validation](../scripts/validate_specs.py) lines 736-741
derive one contract check per path. The current model has no profile axis.
Mapping three profiles onto that one reference would lose information.
This experiment does not establish a false verdict on an existing project.

Freeze the expected coverage independently of the runner response.
Each obligation identifies the contract, stage, profile, participant,
direction and case. Bind the expected set and fixture identities to the
approved attempt. Reject duplicate obligations before deduplication.
At freeze compare declarations and producer cases. Delivery must include
those checks and every approved consumer case. On resume recheck the
same scope and reject stale receipts after any relevant change.

Compare two prototypes on the same fixtures.

1. Use distinct mandatory suite targets in the existing protocol. Require
   a one-to-one mapping from expected cases to targets and validated
   results. Verify that removing a target from the plan is detectable.
2. Keep the loader operation contract and add a separate document contract
   on which it depends. Give declarations one owner. Derive the expected
   matrix from the document contract. Either use distinct checks or
   reconcile a verified case manifest against that matrix before acceptance.

| Mutation | Required result |
| --- | --- |
| Complete matching controls | PASS at each applicable stage |
| Missing v2, repeated v1, extra or swapped case | Reject incomplete or contradictory coverage |
| Single aggregate PASS without case results | Block acceptance |
| Missing extractor or unsupported variant | BLOCKED with an explicit reason |
| Resolved case reports a discrepancy | FAIL even if the aggregate says PASS |
| Changed fixture, participant or stage on resume | Reject the old receipt for that attempt |
| One ordinary suite referenced by two scenarios | Preserve shared execution and both links |

Adopt the variant only if it catches an additional omission or contradiction
that the first approach misses. Otherwise retain existing references.

### Pilot boundaries and positive controls

G `cli/src/models/mod.rs:13-22,106-132` accepts exact sets of four, six
or seven declarations, subject to the Finder metadata exception. All
share the v1 directory. The active seven files are owned by the contract
one level above. A single version string cannot identify those sets.
The existing library operation describes the loader accurately, but a
different reader should be able to consume the format without implementing
that Rust function.

N `libs/navrouteedge-tides-schema/src/lib.rs:7-30,97-98` reads SQLite
versions 1 through 3. Creation accepts an empty-version database or the
current version. Its DDL lives in the adjacent `schema.sql`. A reader
accepting v1 does not establish that the current creator can update v1.
Version zero is an initialization condition. Exclude it from claims of
read compatibility.

G `test/fixtures/english_yaml_v1/data/models/v1/union.yml:13` contains
`children`. Combine that declaration with the filiation model in a
disposable fixture. Even with correct filenames and count, the loader
must reject it under `cli/src/models/contract.rs:75-82`.

N counterexample reproduced in SQLite memory. Start at user_version 0,
create only `constituents(id INTEGER PRIMARY KEY)`, execute the repository
DDL and set user_version to 3. Both steps succeed, yet only id remains.
The validator requires name and speed_deg_per_hour too (`lib.rs:38-45`).
This exercised SQL directly. Run the Rust creator and validator in sequence
in the pilot and require rejection of the malformed database. Distinguish
the tides-v2-zstd container from the SQLite version.

Run disposable pilots outside the pinned project scopes.

- G strict validation with `--require-verified-by` checked 17 specs and
  failed on the models and feature targets. Seven scenarios lack references
  and command strings are interpreted as unresolved files. Supply a
  resolvable positive control before interpreting a negative result.
- N `scripts/ci/bosco/pilot.py:66-71` pins six specs. In the same directory
  `tide_trial.py:17-18,39-62` pins runtime identity and limits the trial to
  delivery and IPC. Use an isolated runner with explicit variant dispatch
  and positive controls at both stages. Leave existing pins intact.
- Replay historical receipts with their historical runtime identity.
  Qualify the candidate runtime separately with fresh receipts. Two
  unchanged failures cannot demonstrate backward compatibility.

**Candidate document variant.** Keep producer, consumers, compatibility, ownership
and reverse references on contract. Preserve the existing operation form
when the discriminator is absent, including its exported representation.
Require an explicit document variant for format, versioned profiles,
declaration paths, participation by direction and verification references.
Disallow mixed operation and document payloads. Treat the declaration
files as authoritative and avoid restating every YAML field or SQL column.

- Lead owns the specification. A declaration has one owner. Reference
  already owned files through dependencies or transfer ownership explicitly.
  Keep runtime reads and migrations in data and pure invariants in domain.
- Strict checks should reject duplicate profiles, missing declarations,
  paths outside the repository, unknown participant/profile references
  and compatibility claims without corresponding checks. A file may
  participate in multiple profiles without multiple ownership claims.
- At freeze, verify available declarations and producer outputs. At delivery,
  require each claimed reader/writer combination to run against its fixtures.
  Missing project extractors must block qualification. File presence alone
  cannot establish semantic compatibility.
- Pilot G with the exact three sets plus an unexpected fifth declaration.
  Pilot N with reads of 1, 2 and 3, rejection of 4 and a refused creation
  on both v1 and v2 databases. Use historical shapes without later tables.

**Challenge.** Adding file to transport leaves mandatory operations and
errors. Extending data alone loses the existing contract surface and
freeze path. A separate schema suffix would require new handling in
[discovery and contract links](../scripts/validate_specs.py) at lines
36-45, 545-551 and 809-815. Reconsider that cost only if an independent
schema needs its own lifecycle across several contracts and a shared
document contract cannot express it.

**Compatibility risk.** The [sample comparator](../scripts/test_contract.py)
indexes operations directly. Exercise an old comparator against a document
contract and require an explicit unsupported result. Preserve existing
operation checks, including old JSON reports and retained receipts. Inspect
[delivery](../scripts/delivery.py), [verification](../scripts/verification.py)
and [receipt validation](../scripts/receipts.py) before changing any wire
format. Never treat an unsupported comparison as an empty successful one.

## B16 · Pilot a state machine within feature

[Comparison and runtime witnesses](b16/README.md) support retaining an optional graph for multi-step features. No runtime type was added.

N paths below are relative to
`apps/desktop/features/geospatial/charts/catalog/backend/application/`.
`model.rs:167-189` defines nine states and five terminal outcomes including
Interrupted. `folder_tests.rs:344` asserts Selecting to Rejected. Treat
interruption as terminal for that operation. A later retry can start a
new operation. Do not infer transitions from enum ordering.

G `cli/src/sources/crops/workflow/mod.rs:133-171` locks the repository
and recovers prior work before checking the new manifest digest.
Consequently a failed approval must prevent publication of the new plan,
but may follow recovery of a previous plan. Model the two attempts separately.
Use the rejection and resumption tests in
`cli/src/cli/commands/crops_tests.rs` as witnesses.

N `model.rs:196-231` and `service_tests.rs:95-115,154-179` distinguish
observations from changes. Group traces by attempt_id and order them by
sequence. A progress update may advance sequence without changing state.
A repeated terminal snapshot is not a transition. Test a genuine illegal
restart separately. G `cli/src/cli/commands/crops_tests.rs:29-31,96-117`
covers replay with the same approval on macOS. Add recovery of attempt A
followed by rejection of a different manifest B. Verify which files each
attempt changed and record unsupported platforms as untested.

**Proposed boundary.** An optional named graph on feature references
existing scenario IDs. Each graph describes one operation with an initial
state, terminal outcomes and transitions carrying an event, source,
destination and scenario references. Keep guards and effects in project
tests. Feature owns no implementation files. Domain owns transition rules,
data owns durable journals and ops owns operational recovery procedures.

- Reject duplicate IDs, unknown endpoints or scenarios, outgoing edges
  from terminal states, unreachable states and reachable regions with no
  path to completion for finite operations. Allow retry cycles with exits.
  A path to completion does not prove eventual completion.
- Test a legal rejection, an illegal restart of a terminal operation, an
  isolated retry loop and a retry with an exit. Require project traces
  before claiming the implementation follows a declared graph.
- Keep human review in scenarios where outcomes depend on judgment.
  G `.agents/skills/genealogy-verification/SKILL.md:31-48` requires a
  limited verdict when independent reading is unavailable. A graph cannot
  establish what a reviewer actually saw.

**Challenge.** Domain invariants can describe guards but cannot reference
typed graph edges today. Ops covers recovery without defining product
states. Start with one catalog operation. Reconsider a workflow suffix
only after demonstrating reuse across independently delivered features
that cannot share an existing feature dependency.

## B17 · Leave evidence semantics with the project

G `cli/src/sources/mod.rs:78-85,127-140` checks files and passages.
Correct bytes can still support a mistaken identity. N
`docs/bosco-tides-qualification-plan.md` records a failed worldwide
decision despite passing aggregate limits. An intact report can describe
a failed product. These are distinct decisions requiring different rules.

Keep provenance and source integrity in data, admissibility in domain,
and human review in feature scenarios with verification references.
Use the existing [B08 to B13 protocol](qualification-evidence-plan.md)
for software verification. A valid receipt confirms the recorded check
and outcome within its scope. It cannot certify historical truth.

Reopen only with two projects exhibiting the same missing machine-checkable
relationship between a claim, its sources and a decision. First test
whether a structured verification reference would cover it.

## Delivery gates

1. B15 starts with the coverage gate and positive controls above.
   Compare both prototypes before selecting a schema. Reject ambiguous
   shapes and compare unchanged consumers against successful baselines.
2. B16 independently. Measure duplication against scenario-only specs
   and test graph failures separately from runtime trace failures.
3. B17 records the deferral. No generic evidence parser or new role.
4. Include targeted hook, routing, impact, qualification and documentation
   tests with each change. B18 consolidates cross-runtime checks. B19
   measures validation time and spec size on both pilots and requires
   explicit approval before migrating either project.

No independent approval, application test run or migration is claimed
by this study.
