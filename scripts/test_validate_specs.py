#!/usr/bin/env python3
"""Unit tests for CUE-backed validate_specs.py and spec_hook.py."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

from validate_specs import validate_paths, validate_spec_content  # noqa: E402


class TestCueSpecValidator(unittest.TestCase):
    def test_missing_target_fails_even_alongside_existing_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing"
            res = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "validate_specs.py"),
                 "--strict", "--check-unowned", "--json", tmp, str(missing)],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn(str(missing), json.loads(res.stdout)["failures"])

    def test_unknown_policy_constraint_type_is_rejected(self) -> None:
        errors, _ = validate_spec_content(
            Path("typo.policy.cue"),
            '''
type: "policy"
id: "typo"
summary: "Policy with a misspelled type."
scope: "project"
rules: [{ id: "POL-01", severity: "must", statement: "Require domain purity." }]
#constraints: domian: { pure: true, ... }
''',
            ancestor_policies_override=[],
        )
        self.assertTrue(any("domian" in error for error in errors), errors)

    def test_all_seven_spec_types_validate_cleanly(self) -> None:
        samples = {
            "sample.policy.cue": """
type:    "policy"
id:      "core-policy"
summary: "Core architecture policy for tests."
scope:   "project"
rules: [
    {
        id:        "POL-01"
        severity:  "must"
        statement: "Keep domain free of I/O."
    },
]
""",
            "sample.feature.cue": """
type:    "feature"
id:      "sample-feature"
summary: "Sample feature specification for tests."
owner:   "core"
offline: {
    mode:             "required"
    when_unavailable: "Show explicit offline banner."
}
scenarios: [
    {
        id:    "SC-01"
        title: "Works offline"
        given: "Local cache is present"
        when:  "User opens view"
        then: ["Cached data renders cleanly"]
    },
]
done_when: ["All scenarios pass."]
""",
            "sample.domain.cue": """
type:    "domain"
id:      "tides-harmonic"
summary: "Pure harmonic tide prediction domain rules."
owner:   "metocean/tides"
pure:    true
owns: ["./harmonic.rs", "./types.rs"]
forbids: ["I/O, filesystem, or implicit clock reads"]
invariants: [
    {
        id:          "INV-01"
        must:        "Every prediction carries an explicit provenance."
        verified_by: "harmonic_tests::explicit_provenance"
    },
    {
        id:          "INV-02"
        must_not:    "Fabricate tide heights when out of epoch."
        verified_by: "harmonic_tests::rejects_out_of_epoch"
    },
]
errors: [
    {
        code: "StationNotFound"
        when: "Station ID does not exist in dataset."
    },
]
done_when: ["All INV-* cases have passing tests."]
""",
            "sample.contract.cue": """
type:      "contract"
id:        "sample-contract"
summary:   "IPC boundary for sample capability."
producer:  "backend/sample"
consumers: ["frontend/sample"]
transport: "ipc"
operations: [
    {
        name:   "get_sample"
        kind:   "query"
        output: "SampleDto"
        errors: ["NotFound"]
    },
]
error_model: {
    format: "IpcError"
    codes: [
        {
            code:    "NotFound"
            meaning: "Requested item does not exist."
        },
    ]
}
compatibility: {
    policy: "coordinated"
}
done_when: ["Contract check passes."]
""",
            "sample.data.cue": """
type:        "data"
id:          "sample-sqlite"
summary:     "Local SQLite adapter for sample data."
owner:       "core"
owns:        ["./sqlite.rs"]
source_kind: "database"
integrity: {
    strategy:   "Foreign keys and schema version check on startup."
    on_failure: "Refuse corrupt database without overwriting backup."
}
done_when: ["Adapter tests pass with real temp database."]
""",
            "sample.ui.cue": """
type:    "ui"
id:      "sample-panel"
summary: "Panel displaying sample items."
owner:   "core"
owns:    ["./SamplePanel.svelte"]
states:  ["loading", "empty", "error", "offline", "ready"]
design_system_primitives: ["SidePanel", "EmptyState"]
i18n: true
accessibility: ["Semantic list markup with keyboard navigation."]
visual_verification: {
    required:        true
    catalog_stories: true
    viewports:       ["1024x768"]
}
done_when: ["Visual screenshot check passes."]
""",
            "sample.ops.cue": """
type:             "ops"
id:               "sample-ingest"
summary:          "Scheduled data ingestion job."
owner:            "ops"
owns:             ["./ingest.rs"]
trigger:          "schedule"
idempotency:      "Safe to re-run for any timestamp; atomic pointer swap."
failure_recovery: "Keep previous published artifact intact."
done_when:        ["Dry-run and integration tests pass."]
""",
        }
        for filename, content in samples.items():
            errors, data = validate_spec_content(Path(filename), content, ancestor_policies_override=[])
            self.assertEqual(errors, [], f"{filename}: {errors}")
            self.assertIsNotNone(data)

    def test_executable_project_policy_constraints_enforced_natively(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".agents").mkdir()
            (root / ".agents" / "bosco.policy.cue").write_text(
                """
import "list"

type:    "policy"
id:      "nav-policy"
summary: "Project policy with executable constraints."
scope:   "project"
rules: [
    {
        id:        "POL-01"
        severity:  "must"
        statement: "All features require offline mode and UI requires 1024x768."
    },
]
#constraints: {
    feature: {
        offline: {
            mode:             "required"
            when_unavailable: string & !=""
        }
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
""",
                encoding="utf-8",
            )
            feat_dir = root / "features" / "tides"
            feat_dir.mkdir(parents=True)

            # Violates inherited policy (offline.mode = "optional")
            bad_feature = """
type:    "feature"
id:      "tides"
summary: "Tides predictions feature."
owner:   "metocean"
offline: {
    mode:             "optional"
    when_unavailable: "Show missing banner."
}
scenarios: [
    {
        id:    "SC-01"
        title: "Offline view"
        given: "Installed dataset"
        when:  "User opens tides"
        then: ["Shows tides"]
    },
]
done_when: ["Tests pass."]
"""
            errs, _ = validate_spec_content(feat_dir / "tides.feature.cue", bad_feature, repo_root=root)
            self.assertTrue(len(errs) > 0, "Expected CUE policy constraint violation")
            self.assertTrue(any("required" in e and "optional" in e for e in errs), errs)

            # Violates inherited UI policy (missing 1024x768 viewport)
            bad_ui = """
type:    "ui"
id:      "tides-panel"
summary: "Tides panel UI contract."
owner:   "metocean"
owns:    ["./TidesPanel.svelte"]
states:  ["loading", "ready"]
i18n:    true
accessibility: ["Keyboard navigable list."]
visual_verification: {
    required:        true
    catalog_stories: true
    viewports:       ["1280x800"]
}
done_when: ["Visual check passes."]
"""
            ui_errs, _ = validate_spec_content(feat_dir / "tides.ui.cue", bad_ui, repo_root=root)
            self.assertTrue(len(ui_errs) > 0, "Expected 1024x768 viewport policy violation")

            # Valid UI passes inherited policy
            good_ui = bad_ui.replace('"1280x800"', '"1024x768"')
            ok_errs, _ = validate_spec_content(feat_dir / "tides.ui.cue", good_ui, repo_root=root)
            self.assertEqual(ok_errs, [])

    def test_domain_invariant_requires_must_or_must_not_and_forbids_ui_dep(self) -> None:
        bad_inv = """
type:    "domain"
id:      "broken-domain"
summary: "Broken domain fixture."
owner:   "core"
owns:    ["./core.rs"]
depends_on: ["../ui/panel.ui.cue"]
invariants: [
    {
        id:          "INV-01"
        verified_by: "core_tests::check"
    },
]
errors: []
done_when: ["Tests pass."]
"""
        errors, _ = validate_spec_content(Path("broken.domain.cue"), bad_inv, ancestor_policies_override=[])
        self.assertTrue(len(errors) > 0, errors)

    def test_placeholder_and_unknown_field_rejected_natively_by_cue(self) -> None:
        bad = """
type:    "feature"
id:      "my-feature"
summary: "My feature specification."
owner:   "nav"
extra_field: "nope"
scenarios: [
    {
        id:    "SC-01"
        title: "Basic check"
        given: "Ready state"
        when:  "User clicks"
        then: ["TODO finish later"]
    },
]
done_when: ["Tests pass."]
"""
        errors, _ = validate_spec_content(Path("my.feature.cue"), bad, ancestor_policies_override=[])
        self.assertTrue(any("extra_field" in e for e in errors), errors)
        self.assertTrue(any("TODO" in e for e in errors), errors)

    def test_strict_mode_checks_disk_and_ownership_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.rs").write_text("// ok\n", encoding="utf-8")
            spec1 = root / "first.domain.cue"
            spec2 = root / "second.domain.cue"
            tmpl = """
type:    "domain"
id:      "{id}"
summary: "Domain ownership collision fixture."
owner:   "core"
owns:    ["./a.rs"]
invariants: [
    {{
        id:          "INV-01"
        must:        "Rule holds cleanly."
        verified_by: "tests::rule"
    }},
]
errors: []
done_when: ["Tests pass."]
"""
            spec1.write_text(tmpl.format(id="first-mod"), encoding="utf-8")
            spec2.write_text(tmpl.format(id="second-mod"), encoding="utf-8")
            failures = validate_paths([root], repo_root=root, strict=True)
            self.assertEqual(len(failures), 1, failures)
            self.assertTrue(any("Ownership conflict" in e for e in next(iter(failures.values()))))

            spec2.unlink()
            (root / "a.rs").unlink()
            failures2 = validate_paths([root], repo_root=root, strict=True)
            self.assertTrue(any("owned path does not exist" in e for e in failures2[str(spec1.resolve())]))

    def test_hook_denies_invalid_cue_spec_and_allows_non_spec(self) -> None:
        hook_script = SCRIPTS_DIR / "spec_hook.py"

        p_allow = subprocess.run(
            [sys.executable, str(hook_script)],
            input=json.dumps({
                "toolCall": {
                    "name": "write_file",
                    "args": {"Path": "/tmp/foo.rs", "Content": "fn main() {}"},
                }
            }),
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertEqual(json.loads(p_allow.stdout)["decision"], "allow")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".agents").mkdir()
            (root / ".agents" / "bosco.policy.cue").write_text(
                'type: "policy"\nid: "proj"\nsummary: "Project policy."\nscope: "project"\n'
                'rules: [{ id: "POL-01", severity: "must", statement: "Keep specs valid." }]\n',
                encoding="utf-8",
            )
            p_deny = subprocess.run(
                [sys.executable, str(hook_script)],
                input=json.dumps({
                    "workspacePaths": [str(root)],
                    "toolCall": {
                        "name": "write_file",
                        "args": {
                            "Path": str(root / "bad.ui.cue"),
                            "Content": 'type: "ui"\nid: "bad-ui"\nsummary: "Missing required fields"\n',
                        },
                    }
                }),
                text=True,
                capture_output=True,
                check=True,
            )
            resp = json.loads(p_deny.stdout)
            self.assertEqual(resp["decision"], "deny")
            self.assertIn("CUE spec validation failed", resp["reason"])

    def test_dependency_cycle_between_specs_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.rs").write_text("// a\n", encoding="utf-8")
            (root / "b.rs").write_text("// b\n", encoding="utf-8")
            (root / "a.domain.cue").write_text(
                """
type:       "domain"
id:         "mod-a"
summary:    "Module A domain."
owner:      "core"
owns:       ["./a.rs"]
depends_on: ["b.domain.cue"]
invariants: [{ id: "INV-01", must: "A holds.", verified_by: "a_test" }]
errors:     []
done_when:  ["Tests pass."]
""",
                encoding="utf-8",
            )
            (root / "b.domain.cue").write_text(
                """
type:       "domain"
id:         "mod-b"
summary:    "Module B domain."
owner:      "core"
owns:       ["./b.rs"]
depends_on: ["./a.domain.cue"]
invariants: [{ id: "INV-01", must: "B holds.", verified_by: "b_test" }]
errors:     []
done_when:  ["Tests pass."]
""",
                encoding="utf-8",
            )
            failures = validate_paths([root], repo_root=root, strict=True)
            all_msgs = [m for errs in failures.values() for m in errs]
            self.assertTrue(any("Dependency cycle detected" in m for m in all_msgs), all_msgs)
            (root / "b.domain.cue").unlink()
            failures = validate_paths([root], repo_root=root, strict=True)
            all_msgs = [m for errs in failures.values() for m in errs]
            self.assertTrue(any("referenced path does not exist: b.domain.cue" in m for m in all_msgs), all_msgs)

    def test_check_unowned_rejects_orphan_source_files_and_ignores_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir()
            (src / "core.rs").write_text("fn ok() {}\n", encoding="utf-8")
            (src / "core_tests.rs").write_text("// ignored test\n", encoding="utf-8")
            (src / "orphan_utils.rs").write_text("fn sneaky() {}\n", encoding="utf-8")
            (root / "build").mkdir()
            (root / "build" / "generated.rs").touch()
            spec = root / "core.domain.cue"
            spec.write_text(
                """
type:       "domain"
id:         "mod-core"
summary:    "Core domain rules."
owner:      "core"
owns:       ["./src/core.rs"]
invariants: [{ id: "INV-01", must: "Core holds.", verified_by: "core_tests" }]
errors:     []
done_when:  ["Tests pass."]
""",
                encoding="utf-8",
            )
            failures = validate_paths([root], repo_root=root, strict=True, check_unowned=True)
            all_msgs = [m for errs in failures.values() for m in errs]
            self.assertTrue(any("src/orphan_utils.rs" in m for m in all_msgs), all_msgs)
            self.assertFalse(any("core_tests.rs" in m for m in all_msgs), all_msgs)
            self.assertFalse(any("generated.rs" in m for m in all_msgs), all_msgs)

            spec.write_text(spec.read_text().replace("./src/core.rs", "./src"))
            failures = validate_paths([root], repo_root=root, strict=True)
            self.assertTrue(any("not a file" in m for m in failures[str(spec.resolve())]), failures)

    def test_quality_budgets_enforce_lines_nesting_and_max_owns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".agents").mkdir()
            (root / ".agents" / "bosco.policy.cue").write_text(
                """
type:    "policy"
id:      "budget-policy"
summary: "Universal structural quality budgets."
scope:   "project"
rules: [{ id: "POL-01", severity: "must", statement: "Keep files small and flat." }]
binding: {
    quality_budgets: {
        max_file_lines:    10
        max_owns_per_spec: 1
        max_nesting_depth: 2
    }
}
""",
                encoding="utf-8",
            )
            mod = root / "mod"
            mod.mkdir()
            (mod / "fat.rs").write_text(
                "\n".join(
                    [
                        "fn f() {",
                        "    if a {",
                        "        if b {",
                        "            if c {",
                        "                do_thing();",
                        "            }",
                        "        }",
                        "    }",
                        "}",
                        "fn g() {}",
                        "fn h() {}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (mod / "extra.rs").write_text("fn extra() {}\n", encoding="utf-8")
            (mod / "mod.domain.cue").write_text(
                """
type:       "domain"
id:         "fat-mod"
summary:    "Oversized module fixture."
owner:      "core"
owns:       ["./fat.rs", "./extra.rs"]
invariants: [{ id: "INV-01", must: "Rule holds.", verified_by: "mod_tests" }]
errors:     []
done_when:  ["Tests pass."]
""",
                encoding="utf-8",
            )
            failures = validate_paths([root], repo_root=root, strict=True)
            all_msgs = [m for errs in failures.values() for m in errs]
            self.assertTrue(any("max_owns_per_spec=1" in m for m in all_msgs), all_msgs)
            self.assertTrue(any("max_file_lines=10" in m for m in all_msgs), all_msgs)
            self.assertTrue(any("max_nesting_depth=2" in m for m in all_msgs), all_msgs)

    def test_spec_hook_scopes_validation_to_bosco_repos(self) -> None:
        import json
        import subprocess
        import sys

        hook = Path(__file__).resolve().parent / "spec_hook.py"

        def run_hook(payload: dict) -> dict:
            res = subprocess.run(
                [sys.executable, str(hook)],
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                check=True,
            )
            return json.loads(res.stdout)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. Non-Bosco repo: unrelated *.ops.cue must pass through untouched
            unrelated = root / "infra" / "deploy.ops.cue"
            out = run_hook(
                {
                    "workspacePaths": [str(root)],
                    "toolCall": {
                        "name": "write_file",
                        "args": {"Path": str(unrelated), "Content": 'package deploy\nreplicas: 3\n'},
                    },
                }
            )
            self.assertEqual(out["decision"], "allow")

            # 2. Bootstrapping .agents/bosco.policy.cue itself IS validated
            policy_path = root / ".agents" / "bosco.policy.cue"
            out_boot = run_hook(
                {
                    "workspacePaths": [str(root)],
                    "toolCall": {
                        "name": "write_file",
                        "args": {"Path": str(policy_path), "Content": 'type: "policy"\nid: "BAD ID"\n'},
                    },
                }
            )
            self.assertEqual(out_boot["decision"], "deny")

            # 3. Once .agents/bosco.policy.cue exists, invalid *.feature.cue is denied
            policy_path.parent.mkdir(parents=True, exist_ok=True)
            policy_path.write_text(
                'type: "policy"\nid: "proj"\nsummary: "Project policy."\nscope: "project"\n'
                'rules: [{ id: "POL-01", severity: "must", statement: "Keep specs valid." }]\n',
                encoding="utf-8",
            )
            bad_feature = root / "feat" / "demo.feature.cue"
            out_feat = run_hook(
                {
                    "workspacePaths": [str(root)],
                    "toolCall": {
                        "name": "write_file",
                        "args": {"Path": str(bad_feature), "Content": 'type: "feature"\nid: "demo"\n'},
                    },
                }
            )
            self.assertEqual(out_feat["decision"], "deny")

            unrelated_root = root / "unrelated"
            unrelated_root.mkdir()
            out_multi = run_hook(
                {
                    "workspacePaths": [str(unrelated_root), str(root)],
                    "toolCall": {
                        "name": "write_file",
                        "args": {"Path": str(bad_feature), "Content": 'type: "feature"'},
                    },
                }
            )
            self.assertEqual(out_multi["decision"], "deny")

    def test_spec_hook_supports_claude_code_payloads(self) -> None:
        import json
        import subprocess
        import sys

        hook = Path(__file__).resolve().parent / "spec_hook.py"

        def run_hook(payload: dict) -> dict:
            res = subprocess.run(
                [sys.executable, str(hook)],
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                check=True,
            )
            return json.loads(res.stdout)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. Non-Bosco repo: Claude Write on unrelated *.ops.cue returns {}
            out_skip = run_hook(
                {
                    "cwd": str(root),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "tool_input": {
                        "file_path": str(root / "deploy.ops.cue"),
                        "content": "package deploy\nreplicas: 2\n",
                    },
                }
            )
            self.assertEqual(out_skip, {})

            # 2. Bosco-enabled repo: invalid Claude Write is denied with hookSpecificOutput
            policy_path = root / ".agents" / "bosco.policy.cue"
            policy_path.parent.mkdir(parents=True, exist_ok=True)
            policy_path.write_text(
                'type: "policy"\nid: "proj"\nsummary: "Project policy."\nscope: "project"\n'
                'rules: [{ id: "POL-01", severity: "must", statement: "Keep specs valid." }]\n',
                encoding="utf-8",
            )
            feat = root / "demo.feature.cue"
            out_deny = run_hook(
                {
                    "cwd": str(root),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "tool_input": {
                        "file_path": str(feat),
                        "content": 'type: "feature"\nid: "demo"\n',
                    },
                }
            )
            self.assertEqual(out_deny["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertIn("CUE spec validation failed", out_deny["hookSpecificOutput"]["permissionDecisionReason"])

            # 3. Claude Edit introducing TODO is denied; valid Edit is allowed
            valid_feat = (
                'type: "feature"\nid: "demo"\nsummary: "Valid demo feature."\nowner: "core"\n'
                'scenarios: [{ id: "SC-01", title: "Works", given: "Ready", when: "Run", then: ["Succeeds"] }]\n'
                'done_when: ["Tests pass."]\n'
            )
            feat.write_text(valid_feat, encoding="utf-8")
            out_edit_bad = run_hook(
                {
                    "cwd": str(root),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Edit",
                    "tool_input": {
                        "file_path": str(feat),
                        "old_string": "Valid demo feature.",
                        "new_string": "TODO fill this later.",
                    },
                }
            )
            self.assertEqual(out_edit_bad["hookSpecificOutput"]["permissionDecision"], "deny")

            out_edit_ok = run_hook(
                {
                    "cwd": str(root),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Edit",
                    "tool_input": {
                        "file_path": str(feat),
                        "old_string": "Valid demo feature.",
                        "new_string": "Updated demo feature.",
                    },
                }
            )
            self.assertEqual(out_edit_ok, {})


class ReadOnlyValidation(unittest.TestCase):
    def test_prepared_inputs_require_no_writes_and_fail_closed(self):
        import os
        from unittest.mock import patch
        import validate_specs as v
        import test_scope
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            policy = repo / "project.policy.cue"
            policy.write_text(test_scope.POLICY)
            with tempfile.TemporaryDirectory() as temp:
                v.prepare_review(repo, Path(temp))
                with patch.dict(os.environ, BOSCO_CUE_INPUTS=temp), patch.object(
                        tempfile, "TemporaryDirectory", side_effect=PermissionError):
                    self.assertFalse(v.validate_report([repo], repo)["failures"])
                    policy.write_text(test_scope.POLICY + "\nextra:true")
                    self.assertTrue(v.validate_report([repo], repo)["failures"])
                    policy.write_text(test_scope.POLICY)
                    next(Path(temp).rglob("check.cue")).write_text("")
                    self.assertTrue(v.validate_report([repo], repo)["failures"])


if __name__ == "__main__":
    unittest.main()
