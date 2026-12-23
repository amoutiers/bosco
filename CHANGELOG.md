# Bosco changelog

## 0.3.0

- Guarded delivery enforces repository-relative role grants, immutable approved
  specs and revision-bound check receipts. It compares producer and consumer
  contracts at freeze and final delivery.
- Impact analysis considers both revisions. Scoped budgets explain their limits
  and reject conflicting exceptions.
- Qualification verifies versioned runner artifacts, binds each attempt to its
  dependencies and rechecks retained receipts. Decisions are made per capability.
- Guarded review supports Codex and agy. Read-only Codex sessions can validate
  immutable CUE inputs. Delivery also accepts literal JSON command arguments
  and handles inactive roles without path grants.
- B15 and B16 document experiments with versioned document formats and workflow
  graphs, with selected Rust cases on macOS.

### Upgrade from 0.2.0

- Review role grants as repository-relative paths. Keep approved specs unchanged
  during implementation and list every changed path at handoff.
- Supply a trusted local executable through `BOSCO_RUNNER` or the validator's
  `--runner` option. Use structured `verified_by` arrays and explicit acceptance
  checks in the project binding. Regenerate evidence for the revision being
  qualified. Legacy receipts alone cannot qualify a delivery.
- For contract changes, implement the project comparison described in the
  [delivery protocol](references/spec-reference.md).
- Install the CLI and roles together, run `bosco-doctor` and requalify in an
  isolated checkout. For rollback, restore the 0.2.0 installation, matching
  project revision, runner and retained evidence.
