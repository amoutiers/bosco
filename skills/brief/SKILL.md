---
name: brief
description: Use when the user invokes /bosco:brief or wants to turn a raw product idea, functional requirement, or feature change into validated colocated CUE specifications (*.feature.cue, *.contract.cue, *.ui.cue) ready for implementation approval.
---

# /bosco:brief

Turn a raw functional need into crisp, zero-ambiguity colocated CUE specifications ready for a single Go/No-Go checkpoint before implementation.

Read [spec-reference.md](../../references/spec-reference.md) if you need the CUE schema summary, inherited `#constraints`, or agent roster.

## Process

1. **Ground in Project Context**:
   - Read repository `AGENTS.md` and `.agents/bosco.policy.cue` (if missing, run `/bosco:audit` first to bootstrap the project policy).
   - Inspect existing colocated `*.cue` specs and sibling code in the target capability directory to avoid duplicating contracts or violating placement rules.

2. **Discover & Clarify Functional Needs (Zero Fluff)**:
   - Extract what is already known from the user's request and existing code.
   - Ask targeted, high-leverage questions ONLY for unresolved decisions that materially affect scope, UX, contracts, or risk:
     - **Problem & User Value**: what user problem this solves and what success looks like.
     - **Core Flows & Edge Cases**: primary interactions, failure modes, invalid inputs, empty/error states.
     - **Offline & Data Behavior**: required offline behavior, staleness, local asset/persistence impact.
     - **Boundaries & Out of Scope**: explicit exclusions so workers do not overbuild.
   - Keep questioning concise (prefer concrete options with a recommended default). Stop asking as soon as all ambiguities are resolved.

3. **Translate Directly into Colocated CUE Specs** (no disposable Markdown spec in between):
   - Author or update `<capability>.feature.cue`:
     - `problem`, `user_value`: concise product "why".
     - `decisions` (`DEC-01`, ...): settled functional or UX tradeoffs with rationale.
     - `must`, `must_not`, `out_of_scope`: normative functional requirements and exclusions.
     - `offline`: mode and explicit unavailable fallback.
     - `scenarios` (`SC-01`, ...): testable `given` / `when` / `then` acceptance criteria (and `verified_by` targets when known).
     - `done_when`: objective completion criteria.
   - Author or update `<capability>.contract.cue` when boundary operations, IPC/API payloads or error codes change.
   - Use `<capability>.schema.cue` for [versioned document formats](../../references/spec-reference.md#document-schemas) and review the derived cases before approval.
   - Author or update `<capability>.ui.cue` when visual states, accessibility, i18n, or catalog stories are affected.
   - Validate with `bosco-validate <feature_dir>` (and automatically via the `PreToolUse` hook on Antigravity and Claude Code). `#NoTodo` and `cue vet -c` guarantee zero `TODO`/`TBD` and compliance with inherited `#constraints`.

4. **Prepare the delivery record before approval**
   - Run `bosco-doctor`, validate the brief and commit the reviewed specs in an isolated project checkout. Stop on any conflict or failure.
   - Follow the [delivery protocol](../../references/spec-reference.md#7-delivery-protocol). Choose a fresh run ID, list affected directories and explicit roles from the work, including missing domain, data, client, UI or operations specs. Set `complex` for risk or cross-cutting changes.
   - Complete any read-only challenge before requesting approval. Resolve rejection under a new run ID.

5. **Human checkpoint**
   - Present the exact scope digest, base revision, contracts, decisions, scenarios, planned layers, exclusions and role roster. Stop and wait for an explicit Go.
   - A No-Go ends the run. Material changes, including inherited policies, require a new brief, challenge where applicable and approval.
