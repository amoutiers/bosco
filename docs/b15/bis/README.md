# B15 bis · What does a schema buy?

**Recommendation.** Keep the operation contract for APIs. For a common
Bosco representation of formats, prefer a document variant of contract.
The benefit measured here comes from deriving cases from structured
claims. A separate schema suffix adds no detection in these fixtures.
A project can already implement the same check using a companion file
and its own comparator. No production schema or runtime changed.

## Experiment

Run the [B15 commands](../README.md#reproduce) from the worktree root.
The same offline Rust probe now records the actual accept/reject bit
for each of nine reads in addition to the 14 successful assertions.
The five producer checks still use the original Rust assertions.
[trial.py](trial.py) uses these observations independently of the
[compatibility declarations](claims.cue). Removing a case changes the
simulated plan and observations in memory. It does not rerun or modify
the applications for every mutation.

The control has a library contract with human-readable version notes
and a manual list of case IDs with expected read outcomes. Its fixed
baseline is [required.txt](../required.txt) plus the three explicit
negative expectations in the trial. A second control keeps the library
contract and lets project code consume a separate profile. Both use the
real Bosco contract definition. The other two forms use isolated CUE
[definitions](forms.cue) and the same Python derivation as the project
control. CUE checks their shapes. It does not execute the derivation.

Each declared consumer must read each supported profile and reject each
named incompatible fixture. The YAML publisher must list the current
declarations. The SQLite project requires refusal of in-place upgrades
of older supported versions, successful current creation and malformed
database rejection at readback. These last rules are specific to the
projects. A version number alone cannot determine a migration policy.

## Results

| Representation | Authoring omissions detected | Missing results after approval | Spec bytes | Total input bytes |
| --- | ---: | ---: | ---: | ---: |
| Current contract and manual list | 0/14 | 14/14 | 798 | 1396 |
| Document contract | 14/14 | 14/14 | 629 | 629 |
| Standalone schema | 14/14 | 14/14 | 583 | 583 |
| Current contract and project profile | 14/14 | 14/14 | 736 | 1119 |

An authoring omission removes one case from both the manual bindings
and the reported results before approval, leaving the compatibility
claim unchanged. Only the manual control accepts that matching pair.
After approval all four retain an independent expectation. This explains
the difference from [B15](../README.md), where the full approved list was
available from the start. The counts measure the pilot comparator.
They are not native Bosco qualification decisions.

Bytes are compact, sorted UTF-8 JSON across both formats. Totals include
the manual expectation map or companion profile where applicable. They
exclude the common runner, derivation code, CUE definitions, fixtures
and evidence. They estimate declaration volume, not model tokens, work
time or production savings. The 46-byte difference between typed forms
comes from their discriminators.

## Evolution and blind spots

| Independent SQLite edit | New or changed obligations in each derived approach |
| --- | --- |
| Add one consumer | Four reads including rejection of v4 |
| Add one older readable version | One read and one refused upgrade |
| Move v4 from rejected to readable while v3 remains the writer version | Change v4 read expectation and require refusal of in-place creation |

The third edit is a synthetic compatibility policy. The read case keeps
its ID, so a comparator limited to names misses the changed outcome.
The manual control generates zero updates for all three edits. It can
reach parity by editing the list and expected outcomes explicitly.
The project control repeats producer and consumer names across two
surfaces and checks their agreement. Both typed forms share one format
declaration across readers. The experiment assumes identical read
support for all consumers. Independent support ranges need a separate
experiment.

Both typed prototypes reject contradictory profile membership in the
derivation step. Both also accept silent removal of v2 when the claim
and all v2 observations disappear together. Require comparison against
the previous approved declaration before accepting dropped support.
No representation can infer an unrecorded original promise.

## Integration decision

A document variant can reuse the existing contract links, reverse
references and freeze routing in [validate_specs.py](../../../scripts/validate_specs.py)
and [delivery.py](../../../scripts/delivery.py). It still needs explicit
dispatch before an operation-only comparator reads operations.
A standalone suffix needs discovery, placement, contract-reference and
qualification changes. Revisit it if format identity or retirement must
be governed independently of every contract using the format. No such
lifecycle was exercised here.

The original B15 stage tests still use an operation contract. This
trial does not demonstrate end-to-end routing of either proposed CUE
form or migration of existing receipts. A production design must retain
the existing operation shape, declare per-project derivation rules,
bind expectations to approval and reject unsupported comparators.
