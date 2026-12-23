# Bosco changelog

## 0.3.0 (unreleased)

### Upgrade from 0.2.0

- Review role grants as repository-relative paths. Keep approved specs
  unchanged during implementation. Return the exact successful checks
  and list every changed path at handoff.
- Supply a trusted local executable through `BOSCO_RUNNER` or the
  validator's `--runner` option. Use structured `verified_by` arrays and
  explicit acceptance checks in the project binding. Regenerate evidence
  for the revision being qualified. Legacy receipts remain discoverable
  but cannot qualify a delivery by themselves.
- For contract changes, implement the project comparison described in
  the [delivery protocol](references/spec-reference.md). Bosco checks the
  producer, generated output and consumers at freeze and final delivery.
- Regenerate and install the CLI and roles together. Run `bosco-doctor`
  and requalify in an isolated checkout. For rollback, restore the 0.2.0
  installation, matching project revision, runner and retained evidence.

### Changes

- [Commit policies](README.md#conventional-commits) are optional. Writing
  agents receive the approved types and scopes. The new `bosco-commits`
  command checks messages and history, installs a Git hook and previews
  the next version and changelog.
- Impact analysis considers both revisions. Scoped budgets explain their
  limits and reject conflicting exceptions.
- Guarded reviews support installed Codex and agy roles on macOS.
  Read-only Codex sessions can validate immutable CUE inputs. Delivery
  accepts literal JSON in commands and handles inactive roles without
  path grants.

### Qualification history

The [live scenarios](docs/production-readiness-plan.md) used the earlier
0.2.0 candidate, with supervised agy delivery. They do not qualify 0.3.0.
Historical reports retain the original commit IDs. After rewording,
the same trees correspond to the following commits.

| Original | Reworded | Milestone |
| --- | --- | --- |
| `9ddc07b` | `839dfeb` | 0.2.0 release |
| `4e1c66c` | `479a769` | Initial assurance candidate |
| `0c09528` | `0642ab5` | Guarded candidate |
| `614aa84` | `af3f3cc` | Supervised replay report |
