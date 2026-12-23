# B15 · Document coverage pilot

See [B15 bis](bis/README.md) for the later comparison of obligations omitted before approval.

Initial decision on [B14](../spec-model-study.md) at Bosco `22fb832`. Retain
the operation contract and check the approved case list inside its
project comparator. Defer a new document variant. The isolated CUE matrix
caught no additional mutation over explicit mandatory targets when both
were checked against the same approved baseline. A suite rule by itself
does not run at freeze.

## Native follow-up

The command below now also runs [native.py](native.py) after the original
experiment. Two disposable document schemas use the same Rust observations
and the native v2 receipt verifier. Freeze checks five producer cases and
delivery checks all 14 cases. The new schemas live only in a fixture.
See the [protocol](../../references/spec-reference.md#document-schemas).

## Reproduce

From the Bosco checkout with Git history available for both projects,
CUE, Python 3.10+, Rust 2024 and cached Cargo dependencies, run

```sh
sh docs/b15/run.sh /path/to/genealogie /path/to/navrouteedge
python3 -B -m unittest discover -s scripts
```

The first command requires genealogie `f1b37281` and navrouteedge
`ce22c73ed`. Use disposable checkouts of those revisions if needed.
The script builds one temporary offline Cargo project. Dependency
resolution uses the local cache and a temporary lockfile. It reads
declarations from Git and uses the two local Rust libraries. There is
no production installation, project migration or change to runtime pins.

## Observations

[probe.rs](probe.rs) produced 14 case IDs after successful assertions.
The five producer checks run in the freeze comparison. Delivery adds
nine consumer checks. Rust executes once before both comparisons.

- YAML checks the seven declaration names. The loader accepts the four
  fixture models, six from `262d120b` and seven current models. It rejects
  an extra fifth declaration and the legacy union in a seven-file set.
- SQLite reads actual DDL from `32d5132dd`, `fd1d9fc60` and the current
  project. It rejects version 4 and in-place creation over v1 and v2.
  Clean creation passes validation. A pre-existing incomplete constituents
  table survives creation and fails validation as expected. A passing
  negative case means the probe saw the expected rejection.

[compare.py](compare.py) compares [flat targets](required.txt) and a
[standalone matrix](profiles.cue) through Bosco selection, receipt
publication, verification and decision functions. The flat list is the
fixed expectation. Both plans pass all controls and reject missing,
duplicate, unexpected and reassigned cases, swapped links, empty aggregate
results and replay after a stage, dependency or case change. The pilot
performs semantic reconciliation on top of receipt verification.
Neither representation detects a requirement omitted from the original
approved baseline. The matrix is a prototype outside Bosco discovery.

[stages.py](stages.py) exercises the real v2 validator with a temporary
operation contract, a pinned test producer and reference project.
The producer compares the captured Rust IDs with the approved list
before publishing its contract result. Other fixture checks are synthetic.
Each trial uses a fresh producer digest and receipt.

| Trial | Freeze | Delivery |
| --- | --- | --- |
| Complete | PASS | PASS |
| Missing extractor | BLOCKED | BLOCKED |
| Missing YAML producer | FAIL | FAIL |
| Missing SQLite v2 writer case | FAIL | FAIL |
| Missing SQLite v2 reader case | PASS | FAIL |
| Mandatory suite rule routed | No | Yes |

The reader-only omission is outside the producer stage. This distinction
explains why a project comparator needs stage-aware expectations.
Bosco still trusts the producer to report the cases it actually ran.
A trusted runner must bind the approved list, fixtures and executable
dependencies before the attempt. This experiment embeds captured results
in a test runner for fault injection. It does not qualify either production
project, replay a historical production receipt or establish that a new
wire format would work with legacy consumers. The existing operation
format is unchanged. The Bosco regression suite passed all 90 tests.
