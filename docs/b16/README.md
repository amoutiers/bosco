# B16 · Where should a finite workflow live?

Keep an optional named graph in the feature when ordering matters. Keep
scenarios alone for simple rejection cases. The embedded prototype has one
feature shape with mandatory scenarios, with or without a graph. A separate
workflow adds a reference back to the feature that defines its scenario IDs.
Neither pilot needs to share a graph across features. Revisit the suffix if
multiple features must evolve independently around a shared lifecycle.

## Comparison

Run `python3 -B docs/b16/trial.py` from Bosco with CUE on PATH.
The script extends a temporary copy of the real feature definition and
vets both alternatives against the same [graph](forms.cue). The workflow
prototype models a single sibling feature. File discovery, policy routing,
ownership and qualification are outside the experiment.

| Selected paths | Scenario baseline | Embedded total | Separate total | Edges |
| --- | ---: | ---: | ---: | ---: |
| Catalog rejection | 288 | 509 | 554 | 1 |
| Crop publication and recovery | 676 | 1219 | 1262 | 4 |

Sizes are compact JSON bytes for equivalent hand-written slices, including
the feature in all columns. These are lower bounds for the separate file,
which has no owner or summary. Each graph repeats a source and event per
scenario and gives the outcome a state name. The graph almost doubles the
crop slice. Its value lies in checking paths across scenarios. File size
does not measure readability.

Both forms reject 9 mutations per pilot after structural CUE validation.
The Python checks reject duplicate state, terminal and edge IDs, unknown
boundary, endpoint and scenario, a terminal restart, an unreachable state
and a retry region without an exit. Both accept the original and a retry
with an exit. Removing a referenced scenario also breaks the link.
The scenarios alone contain no graph on which to perform these checks.

Both accept contradictory prose and removal of the publication branch
together with its state. A synthetic publication trace catches that omission.
A complete path through a graph does not guarantee eventual completion.
Snapshot controls group by attempt and order by sequence. They tolerate
unchanged observations and reject duplicate sequences, illegal changes
and a restart after termination. They cannot verify event labels, guards,
file effects or transitions hidden between observations.

## Runtime witnesses

The traces in the comparison are synthetic. The following independent
Rust tests passed on macOS. They establish selected outcomes only.

* Généalogie f1b37281. Run `python3 -B docs/b16/crops.py ../genealogie`
  with cached Cargo dependencies and sips. The script extracts the pinned
  CLI and fixture into a temporary directory. It runs the two original
  crops tests and one derived from the resume test. After A writes the crop
  and journal, applying B with a different manifest and A's digest fails.
  The crop and journal are gone, the record and original match their prior
  bytes, and replaying A succeeds. Recovery precedes approval in
  `cli/src/sources/crops/workflow/mod.rs` lines 133–171. The model labels
  rollback, refusal and replay as separate attempts. Other platforms untested.
* NavRouteEdge ce22c73ed. From that checkout run the command below.
  The folder test asserts the observed Selecting to Rejected sequence
  in `apps/desktop/features/geospatial/charts/catalog/backend/application/folder_tests.rs`
  lines 324–346. The other tests cover idempotent confirmation and
  interruption after reopening. They are additional controls outside the
  one-edge model. No full nine-state graph was inferred from the enum.

```sh
cargo test --offline --locked -p navrouteedge-back --lib -- \
  folder_rejects_an_unrelated_anchor_before_preparing \
  confirmation_is_idempotent_and_cancel_after_publication_returns_commit \
  restart_abandons_ready_candidate_and_keeps_previous_generation
```
