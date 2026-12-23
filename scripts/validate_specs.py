#!/usr/bin/env python3
"""Universal CUE-backed validator for colocated typed specs (*.<type>.cue).

Validates every spec using `cue vet -c` against:
  1. Universal closed CUE schemas (schemas/specs.cue) for all 7 types
  2. Executable `#constraints.<type>` inherited from `.agents/*.policy.cue`
     and every ancestor `*.policy.cue` up to the repository root
  3. Local ID uniqueness, project placement globs, and `max_owns_per_spec`
  4. Acyclic spec dependency graph across all discovered specs (depends_on / contracts)
  5. Strict mode (--strict): filesystem existence of owns/depends_on/contracts/inherits,
     ownership collision detection, and universal quality budgets (`max_file_lines`,
     `max_nesting_depth`)
  6. Exhaustive ownership (--check-unowned): rejects unclaimed, non-exempt source
     files throughout the requested scope
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import verification
import protocol
import impact
import documents

SPEC_TYPES = ("policy", "feature", "domain", "contract", "schema", "data", "ui", "ops")
SPEC_SUFFIX_RE = re.compile(r"\.(" + "|".join(SPEC_TYPES) + r")\.cue$")
SCHEMA_DEF_BY_TYPE = {
    "policy": "#PolicySpec",
    "feature": "#FeatureSpec",
    "domain": "#DomainSpec",
    "contract": "#ContractSpec",
    "schema": "#SchemaSpec",
    "data": "#DataSpec",
    "ui": "#UiSpec",
    "ops": "#OpsSpec",
}

DEFAULT_UNOWNED_IGNORE_GLOBS = [
    "**/*.cue",
    "**/*.md",
    "**/*.json",
    "**/*.toml",
    "**/*.yaml",
    "**/*.yml",
    "**/*.lock",
    "**/*.txt",
    "**/*.png",
    "**/*.jpg",
    "**/*.jpeg",
    "**/*.svg",
    "**/*.ico",
    "**/*_tests.*",
    "**/*.test.*",
    "**/*.spec.*",
    "**/*.stories.*",
    "**/*.generated.*",
    "**/.DS_Store",
]

DEFAULT_BUDGET_IGNORE_GLOBS = [
    "**/*_tests.*",
    "**/*.test.*",
    "**/*.spec.*",
    "**/*.stories.*",
    "**/*.generated.*",
]

COMMENT_PREFIXES = ("//", "#", "/*", "*", "*/", "--", "<!--")
IGNORED_DIRS = {".git", "node_modules", "target", ".worktrees", ".artifacts", "dist", "build", "__pycache__"}

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SPECS_SCHEMA_FILE = PLUGIN_ROOT / "schemas" / "specs.cue"


def detect_spec_type(path: Path) -> str | None:
    match = SPEC_SUFFIX_RE.search(path.name)
    return match.group(1) if match else None


def find_repo_root(start: Path) -> Path | None:
    cur = start.resolve()
    if cur.is_file():
        cur = cur.parent
    while True:
        if (cur / ".git").exists() or (cur / ".agents" / "bosco.policy.cue").exists():
            return cur
        if cur.parent == cur:
            return None
        cur = cur.parent


def segments(name):
    path = Path(name.replace(chr(92), "/"))
    if path.is_absolute() or ".." in path.parts or re.match(r"^[A-Za-z]:", str(path)):
        raise ValueError(f"Expected repository-relative path: {name}")
    return path.parts


def intersects(left, right, wildcard):
    """Intersect two glob automata. A wildcard loops or advances without input."""
    pending = [(0, 0)]
    visited = set()
    while pending:
        i, j = pending.pop()
        if (i, j) in visited:
            continue
        visited.add((i, j))
        if i == len(left) and j == len(right):
            return True
        a = left[i] if i < len(left) else None
        b = right[j] if j < len(right) else None
        if a == wildcard:
            pending.append((i + 1, j))
        if b == wildcard:
            pending.append((i, j + 1))
        if a is None or b is None:
            continue
        if (wildcard in (a, b) or a == b or
                (wildcard == "*" and "?" in (a, b)) or
                (wildcard == "**" and intersects(a, b, "*"))):
            pending.append((i + (a != wildcard), j + (b != wildcard)))
    return False


def _matches_any_glob(rel_path: str, patterns: list[str]) -> bool:
    parts = segments(rel_path)
    for pattern in patterns:
        pending = [(0, 0)]
        seen = set()
        rule = segments(pattern)
        while pending:
            i, j = pending.pop()
            if (i, j) in seen:
                continue
            seen.add((i, j))
            if j == len(rule):
                if i == len(parts):
                    return True
            elif rule[j] == "**":
                pending.append((i, j + 1))
                if i < len(parts):
                    pending.append((i + 1, j))
            elif i < len(parts) and re.fullmatch(
                    re.escape(rule[j]).replace(r"\*", ".*").replace(r"\?", "."), parts[i], re.S):
                pending.append((i + 1, j + 1))
    return False


def _strip_package_line(cue_text: str) -> str:
    return re.sub(r"^\s*package\s+[A-Za-z0-9_]+\s*\n", "", cue_text, count=1)


def _ensure_cue_available() -> str | None:
    if shutil.which("cue") is None:
        return "CUE CLI (`cue`) not found on PATH. Install with `brew install cue`."
    return None


def collect_ancestor_policies(spec_path: Path, repo_root: Path | None) -> list[Path]:
    resolved_spec = spec_path.resolve()
    policies: list[Path] = []
    seen: set[Path] = set()

    def add(p: Path) -> None:
        rp = p.resolve()
        if rp != resolved_spec and rp.exists() and rp not in seen:
            seen.add(rp)
            policies.append(rp)

    if repo_root is not None:
        agents_dir = repo_root.resolve() / ".agents"
        if agents_dir.is_dir():
            for p in sorted(agents_dir.glob("*.policy.cue")):
                add(p)

    chain: list[Path] = []
    cur = resolved_spec.parent
    root_resolved = repo_root.resolve() if repo_root is not None else None
    while True:
        chain.append(cur)
        if root_resolved is not None and cur == root_resolved:
            break
        if cur.parent == cur:
            break
        cur = cur.parent

    for folder in reversed(chain):
        if folder.is_dir():
            for p in sorted(folder.glob("*.policy.cue")):
                add(p)

    for policy in policies:
        data, _ = export_cue_json(policy.read_text(encoding="utf-8"))
        refs = (data or {}).get("inherits", [])
        if isinstance(refs, list):
            for ref in refs:
                if isinstance(ref, str):
                    inherited = (policy.parent / ref).resolve()
                    if inherited.is_file() and detect_spec_type(inherited) == "policy" and (
                        not repo_root or inherited.is_relative_to(repo_root.resolve())
                    ):
                        add(inherited)
    return policies


def export_cue_json(cue_text: str) -> tuple[dict[str, Any] | None, str | None]:
    if error := _ensure_cue_available():
        return None, error
    res = subprocess.run(["cue", "export", "-", "--out", "json"], input=cue_text,
                         capture_output=True, text=True, cwd=SPECS_SCHEMA_FILE.parent)
    if res.returncode != 0:
        return None, res.stderr.strip() or "cue export failed"
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        return None, f"Failed to decode cue export JSON: {exc}"
    if not isinstance(data, dict):
        return None, "Top-level CUE spec must evaluate to a struct/object"
    return data, None


def load_project_binding(repo_root: Path | None) -> dict[str, Any]:
    if repo_root is None:
        return {}
    binding_path = repo_root / ".agents" / "bosco.policy.cue"
    if not binding_path.exists():
        return {}
    data, err = export_cue_json(binding_path.read_text(encoding="utf-8"))
    if err or not isinstance(data, dict):
        return {}
    binding = data.get("binding")
    if not isinstance(binding, dict):
        return {}
    budgets = binding.get("quality_budgets")
    for obj, keys in ((binding, ["unmanaged_globs"]), (budgets, ["unowned_ignore_globs", "budget_ignore_globs"])):
        if isinstance(obj, dict):
            for key in keys:
                if not isinstance(obj.get(key), list) or not all(isinstance(v, str) for v in obj[key]):
                    obj.pop(key, None)
    return binding


def _cue_files(spec_type, spec_content, ancestor_policies):
    schema_def = SCHEMA_DEF_BY_TYPE[spec_type]
    files = {
        "cue.mod/module.cue": 'module: "spec.local"\nlanguage: { version: "v0.18.0" }\n',
        "schemas/specs.cue": SPECS_SCHEMA_FILE.read_text(encoding="utf-8"),
        "target.cue": _strip_package_line(spec_content),
    }
    imports = ['"spec.local/schemas"']
    constraint_lines: list[str] = []

    if spec_type != "policy":
        for idx, pol_path in enumerate(ancestor_policies):
            pkg = f"pol{idx}"
            raw_pol = _strip_package_line(pol_path.read_text(encoding="utf-8"))
            files[f"{pkg}/policy.cue"] = f"package {pkg}\n{raw_pol}"
            imports.append(f'"spec.local/{pkg}"')
            constraint_lines.append(
                f"if {pkg}.#constraints.{spec_type} != _|_ {{\n\t{pkg}.#constraints.{spec_type}\n}}"
            )

    import_block = "import (\n" + "\n".join(f"\t{imp}" for imp in imports) + "\n)\n"
    check_src = f"{import_block}\nschemas.{schema_def}\n" + "\n".join(constraint_lines) + "\n"
    files["check.cue"] = check_src
    return files


def _module_path(parent, files):
    return parent / hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def _write_module(root, files):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def prepare_review(repo, parent):
    """Stage only CUE sources. Reviewers run vet themselves against current inputs."""
    for spec in discover_specs(repo):
        files = _cue_files(detect_spec_type(spec), spec.read_text(encoding="utf-8"),
                           collect_ancestor_policies(spec, repo))
        _write_module(_module_path(parent, files), files)


def _run_cue_vet(spec_type, spec_content, ancestor_policies):
    files = _cue_files(spec_type, spec_content, ancestor_policies)
    if prepared := os.environ.get("BOSCO_CUE_INPUTS"):
        root = _module_path(Path(prepared), files)
        actual = {p.relative_to(root).as_posix(): p.read_bytes()
                  for p in root.rglob("*") if p.is_file()}
        if actual != {k: v.encode() for k, v in files.items()}:
            return ["Missing or changed read-only CUE inputs"]
        return _vet_module(root)
    with tempfile.TemporaryDirectory() as tmp:
        _write_module(Path(tmp), files)
        return _vet_module(Path(tmp))


def _vet_module(root):
    res = subprocess.run(
        ["cue", "vet", "-c", "./check.cue", "./target.cue"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if res.returncode == 0:
        return []

    raw_err = res.stderr.strip() or res.stdout.strip() or "cue vet failed"
    lines = [line.strip() for line in raw_err.splitlines() if line.strip()]
    return [f"CUE validation failed: {' | '.join(lines)}"]


def _resolve_owned_files(base_dir: Path, owns: list[Any]) -> tuple[list[Path], list[str]]:
    files: list[Path] = []
    errors: list[str] = []
    for idx, own in enumerate(owns):
        if not isinstance(own, str):
            continue
        if any(ch in own for ch in "*?[]"):
            matches = sorted(Path(m).resolve() for m in glob.glob(str(base_dir / own), recursive=True))
            file_matches = [m for m in matches if m.is_file()]
            if not file_matches:
                errors.append(f"owns[{idx}]: glob matches no files on disk: {own}")
            else:
                files.extend(file_matches)
        else:
            target = (base_dir / own).resolve()
            if not target.exists():
                errors.append(f"owns[{idx}]: owned path does not exist: {own}")
            elif not target.is_file():
                errors.append(f"owns[{idx}]: owned path is not a file: {own}; use a glob to own multiple files")
            else:
                files.append(target)
    return files, errors


def _measure_file_metrics(file_path: Path, explicit_indent_width: int | None = None) -> tuple[int, int, int]:
    """Return (line_count, max_nesting_depth, worst_lineno) for a text source file."""
    try:
        text = file_path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return 0, 0, 0

    lines = text.splitlines()
    line_count = len(lines)

    space_indents: list[int] = []
    parsed_lines: list[tuple[int, int, int]] = []  # (lineno, tabs, spaces)
    for lineno, line in enumerate(lines, start=1):
        stripped = line.lstrip(" \t")
        if not stripped or stripped.startswith(COMMENT_PREFIXES):
            continue
        prefix = line[: len(line) - len(stripped)]
        tabs = prefix.count("\t")
        spaces = prefix.count(" ")
        if tabs == 0 and spaces >= 2:
            space_indents.append(spaces)
        parsed_lines.append((lineno, tabs, spaces))

    if explicit_indent_width is not None:
        indent_width = max(2, explicit_indent_width)
    elif space_indents:
        smallest = min(space_indents)
        indent_width = 2 if smallest <= 2 else 4
    else:
        indent_width = 4

    max_depth = 0
    worst_line = 0
    for lineno, tabs, spaces in parsed_lines:
        depth = tabs + (spaces // indent_width)
        if depth > max_depth:
            max_depth = depth
            worst_line = lineno

    return line_count, max_depth, worst_line


def _detect_spec_cycles(graph: dict[Path, list[Path]]) -> list[list[Path]]:
    state: dict[Path, int] = {}  # 0=unvisited, 1=visiting, 2=done
    stack: list[Path] = []
    cycles: list[list[Path]] = []
    seen_canonical: set[tuple[Path, ...]] = set()

    def dfs(node: Path) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in graph.get(node, []):
            st = state.get(nxt, 0)
            if st == 0:
                dfs(nxt)
            elif st == 1 and nxt in stack:
                idx = stack.index(nxt)
                cyc = stack[idx:]
                min_i = min(range(len(cyc)), key=lambda i: str(cyc[i]))
                canon = tuple(cyc[min_i:] + cyc[:min_i])
                if canon not in seen_canonical:
                    seen_canonical.add(canon)
                    cycles.append(list(canon) + [canon[0]])
        stack.pop()
        state[node] = 2

    for node in sorted(graph.keys()):
        if state.get(node, 0) == 0:
            dfs(node)
    return cycles


def budget_rules(budgets, errors):
    rules = []
    raw = budgets.get("overrides", [])
    for rule in raw if isinstance(raw, list) else []:
        if not isinstance(rule, dict) or not isinstance(rule.get("scope"), str):
            continue
        try:
            path = segments(rule["scope"])
        except ValueError as exc:
            errors.append(f"Budget rule: {exc}")
            continue
        for other in rules:
            if intersects(path, segments(other["scope"]), "**"):
                errors.append(f"Budget conflict: {rule['scope']} and {other['scope']}")
        rules.append(rule)
    return rules


def budget_for(path, rules):
    return next((r for r in rules if _matches_any_glob(path, [r["scope"]])), {})


def budget_label(rule, metric):
    if metric not in rule:
        return "scope=global owner=project"
    return f"scope={rule['scope']} owner={rule.get('owner')} reason={rule.get('reason')}"


def validate_spec_content(
    spec_path: Path,
    content: str,
    repo_root: Path | None = None,
    strict: bool = False,
    require_verified_by: bool = False,
    binding_override: dict[str, Any] | None = None,
    ancestor_policies_override: list[Path] | None = None,
) -> tuple[list[str], dict[str, Any] | None]:
    cue_err = _ensure_cue_available()
    if cue_err:
        return [cue_err], None

    spec_type = detect_spec_type(spec_path)
    if spec_type is None:
        return [f"Not a recognized typed spec filename: {spec_path.name}"], None

    if ancestor_policies_override is not None:
        ancestor_policies = ancestor_policies_override
    else:
        ancestor_policies = collect_ancestor_policies(spec_path, repo_root)

    errors = _run_cue_vet(spec_type, content, ancestor_policies)
    if errors:
        return errors, None

    data, exp_err = export_cue_json(_strip_package_line(content))
    if exp_err or data is None:
        return [f"CUE export failed: {exp_err}"], None

    if spec_type == "schema":
        if data.get("type") != "schema":
            return ["Expected explicit type: schema"], None
        if data.get("compatibility", {}).get("policy") != "versioned":
            return ["Document schema requires explicit versioned compatibility"], None
        try:
            documents.validate(data)
        except (ValueError, KeyError) as exc:
            return [str(exc)], None

    # Unique local IDs within lists
    for list_field, key_field in (
        ("rules", "id"),
        ("requirements", "id"),
        ("decisions", "id"),
        ("scenarios", "id"),
        ("invariants", "id"),
        ("errors", "code"),
        ("operations", "name"),
    ):
        items = data.get(list_field)
        if isinstance(items, list):
            seen: set[str] = set()
            for idx, item in enumerate(items):
                if isinstance(item, dict) and isinstance(item.get(key_field), str):
                    val = item[key_field]
                    if val in seen:
                        errors.append(f"{list_field}[{idx}].{key_field}: duplicate identifier {val!r}")
                    seen.add(val)

    scenario_ids = {sc["id"] for sc in data.get("scenarios", [])}
    for req in data.get("requirements", []):
        for sc in req["scenarios"]:
            if sc not in scenario_ids:
                errors.append(f"Requirement {req['id']} references missing scenario {sc}")

    if require_verified_by and spec_type == "feature":
        for idx, sc in enumerate(data.get("scenarios") or []):
            if isinstance(sc, dict) and not sc.get("verified_by"):
                errors.append(f"scenarios[{idx}]: missing 'verified_by' test reference")

    binding = binding_override if binding_override is not None else load_project_binding(repo_root)
    budgets = binding.get("quality_budgets") if isinstance(binding, dict) else None
    budgets = budgets if isinstance(budgets, dict) else {}

    # Check max_owns_per_spec immediately (both hook and CLI)
    owns = data.get("owns") or []
    rules = budget_rules(budgets, errors)
    relative = spec_path.resolve().relative_to(repo_root.resolve()).as_posix() if repo_root else spec_path.name
    rule = budget_for(relative, rules)
    max_owns = rule.get("max_owns_per_spec", budgets.get("max_owns_per_spec"))
    if isinstance(max_owns, int) and isinstance(owns, list) and len(owns) > max_owns:
        errors.append(
            f"Budget violation: spec owns {len(owns)} entries, exceeding max_owns_per_spec={max_owns}. "
            f"{budget_label(rule, 'max_owns_per_spec')}"
        )

    # Placement rule check against project binding
    placement = binding.get("placement") if isinstance(binding, dict) else None
    if isinstance(placement, dict) and repo_root is not None and spec_type in placement:
        try:
            rel_spec = str(spec_path.resolve().relative_to(repo_root.resolve())).replace("\\", "/")
            patterns = placement[spec_type]
            if isinstance(patterns, list) and patterns and not _matches_any_glob(rel_spec, patterns):
                errors.append(
                    f"Placement violation: '{rel_spec}' is not in an allowed location for '{spec_type}' "
                    f"(allowed: {patterns})"
                )
        except ValueError:
            pass

    # Strict filesystem & physical quality budget checks
    if strict:
        base_dir = spec_path.resolve().parent
        for field in ("contracts", "depends_on", "inherits"):
            for idx, ref in enumerate(data.get(field) or []):
                path = (base_dir / ref).resolve()
                if repo_root and not path.is_relative_to(repo_root.resolve()):
                    errors.append(f"{field}[{idx}]: reference outside project: {ref}")
                elif field in ("inherits", "contracts") and detect_spec_type(path) != {"inherits":"policy", "contracts":"contract"}[field]:
                    errors.append(f"{field}[{idx}]: wrong specification type: {ref}")
                elif not path.is_file():
                    errors.append(f"{field}[{idx}]: referenced path does not exist: {ref}")

        measured = list(owns)
        if rules:
            measured.extend(ref for ref in data.get("generated_artifacts", []) if (base_dir / ref).is_file())
        if measured:
            owned_files, own_errs = _resolve_owned_files(base_dir, measured)
            errors.extend(own_errs)
            if repo_root:
                for file in owned_files:
                    if not file.is_relative_to(repo_root.resolve()):
                        errors.append(f"owns[...]: file outside project: {file}")
                owned_files = [f for f in owned_files if f.is_relative_to(repo_root.resolve())]

            ordinary = set(_resolve_owned_files(base_dir, owns)[0]) if rules else set(owned_files)
            max_lines = budgets.get("max_file_lines")
            max_depth = budgets.get("max_nesting_depth")
            indent_width = budgets.get("indent_width")
            ignore_globs = DEFAULT_BUDGET_IGNORE_GLOBS + list(budgets.get("budget_ignore_globs") or [])

            if rules or isinstance(max_lines, int) or isinstance(max_depth, int):
                for fpath in owned_files:
                    rel_display = (
                        str(fpath.relative_to(repo_root.resolve())).replace("\\", "/")
                        if repo_root is not None and fpath.is_relative_to(repo_root.resolve())
                        else fpath.name
                    )
                    rule = budget_for(rel_display, rules)
                    ignored = _matches_any_glob(rel_display, ignore_globs) or fpath not in ordinary
                    max_lines = rule.get("max_file_lines", None if ignored else budgets.get("max_file_lines"))
                    max_depth = rule.get("max_nesting_depth", None if ignored else budgets.get("max_nesting_depth"))
                    if max_lines is None and max_depth is None:
                        continue
                    lcount, mdepth, wline = _measure_file_metrics(
                        fpath, explicit_indent_width=indent_width if isinstance(indent_width, int) else None
                    )
                    if isinstance(max_lines, int) and lcount > max_lines:
                        errors.append(
                            f"Budget violation: '{rel_display}' has {lcount} lines "
                            f"(max_file_lines={max_lines}). {budget_label(rule, 'max_file_lines')}"
                        )
                    if isinstance(max_depth, int) and mdepth > max_depth:
                        errors.append(
                            f"Budget violation: '{rel_display}:{wline}' reaches nesting depth {mdepth} "
                            f"(max_nesting_depth={max_depth}). {budget_label(rule, 'max_nesting_depth')}"
                        )

    return errors, data


def discover_specs(target: Path) -> list[Path]:
    if target.is_file():
        return [target] if detect_spec_type(target) else []
    specs: list[Path] = []
    for root, dirs, files in os.walk(target):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS)
        for fname in sorted(files):
            p = Path(root) / fname
            if detect_spec_type(p):
                specs.append(p)
    return specs


def _scope(root, targets, report=None):
    """Index the project once. Select ancestors, dependencies and competing owners."""
    index = {}
    owners = {}
    claims_by_spec = {}
    identities = {}
    for spec in discover_specs(root):
        data, _ = export_cue_json(_strip_package_line(spec.read_text(encoding="utf-8")))
        data = data or {}
        index[spec] = data
        if isinstance(data.get("id"), str):
            identities.setdefault((detect_spec_type(spec), data["id"]), set()).add(spec)
        for key in ("owns", "generated_artifacts"):
            claims = data.get(key)
            if not isinstance(claims, list):
                continue
            for file in _resolve_owned_files(spec.parent, claims)[0]:
                owners.setdefault(file, set()).add(spec)
                claims_by_spec.setdefault(spec, set()).add(file)

    selected = set()
    for spec, data in index.items():
        if any(spec.is_relative_to(t) or t.is_relative_to(spec.parent) for t in targets):
            selected.add(spec)
            continue
        # A targeted check of an external test needs its declaring spec.
        for key in ("scenarios", "invariants"):
            items = data.get(key)
            if not isinstance(items, list):
                continue
            for item in items:
                ref = item.get("verified_by") if isinstance(item, dict) else None
                files = [verification.test_file(root, r) for r in (ref if isinstance(ref, list) else [ref])]
                if any(file and file.is_relative_to(t) for file in files for t in targets):
                    selected.add(spec)
    for file, claims in owners.items():
        if any(file.is_relative_to(t) for t in targets):
            selected.update(claims)
    if report and "approved_base" in report:
        try:
            report["approved_base"] = impact.compare_documents(
                root, report["approved_base"], index, export_cue_json)
        except (ValueError, KeyError, TypeError, AttributeError, OSError, subprocess.CalledProcessError) as exc:
            report["failures"][str(root)] = [f"Cannot verify approved document contracts: {exc}"]
    if report and report.get("base"):
        try:
            selected, report["impact"], report["fallback"] = impact.select(
                root, report["base"], index, export_cue_json, detect_spec_type)
        except (ValueError, KeyError, TypeError, AttributeError, OSError, subprocess.CalledProcessError) as exc:
            report["fallback"] = [f"Cannot compute impact: {exc}"]
            report["failures"][str(root)] = report["fallback"]
            selected = set(index)
    if (root / ".agents/bosco.policy.cue").is_file():
        selected.add(root / ".agents/bosco.policy.cue")

    edges = {}
    for spec, data in index.items():
        edges[spec] = []
        for field in ("depends_on", "contracts", "inherits"):
            refs = data.get(field)
            if isinstance(refs, list):
                edges[spec].extend((spec.parent / ref).resolve() for ref in refs if isinstance(ref, str))

    pending = list(selected)
    while pending:
        spec = pending.pop()
        related = set(edges.get(spec, [])) | set(collect_ancestor_policies(spec, root))
        if isinstance(index[spec].get("id"), str):
            related.update(identities[(detect_spec_type(spec), index[spec]["id"])])
        for file in claims_by_spec.get(spec, ()):
            related.update(owners[file])
        for other in (related & index.keys()) - selected:
            selected.add(other)
            pending.append(other)
    return sorted(selected), edges


def _error_code(message):
    for prefix, code in (
        ("CUE", "CUE"), ("Dependency cycle", "CYCLE"), ("Ownership conflict", "COLLISION"),
        ("Unowned", "UNOWNED"), ("Unmanaged", "UNMANAGED"),
        ("No governing", "EMPTY"), ("Validation target", "TARGET"),
        ("generated_artifacts", "ARTIFACT"), ("Budget", "BUDGET"), ("Placement", "PLACEMENT"),
        ("owns[", "OWNERSHIP"), ("Verification", "VERIFICATION"), ("Duplicate", "DUPLICATE"),
        ("Requirement ", "REFERENCE"), ("depends_on[", "REFERENCE"), ("inherits[", "REFERENCE"), ("contracts[", "REFERENCE"),
    ):
        if message.startswith(prefix):
            return code
    return "INVALID"


def validate_report(targets, repo_root=None, strict=False, require_verified_by=False,
                    check_unowned=False, stage="delivery", evidence=None, revision=None, qualify=False, runner=None, roles=(), base=None, v2=None, attempt=None, approved_base=None):
    failures = {}
    report = dict(base=base, surfaces={}, verification=[], revision=None, checked=0, specs=[], covered=[], excluded=[], unowned=[], failures=failures)
    if approved_base is not None:
        report["approved_base"] = approved_base
    valid = []
    for path in targets:
        if not path.exists():
            failures[str(path)] = ["Validation target does not exist."]
        else:
            valid.append(path.resolve())
    if valid:
        root = (repo_root or find_repo_root(valid[0]) or _local_root(valid[0])).resolve()
        for path in valid:
            if not path.is_relative_to(root):
                failures[str(path)] = ["Validation target outside project root."]
        valid = [p for p in valid if p.is_relative_to(root)]
        if valid:
            checks = {}
            try:
                checks = verification.read_evidence(evidence)
                if qualify or evidence:
                    report["revision"] = verification.current_revision(root, revision)
            except (OSError, ValueError, TypeError) as exc:
                failures.setdefault(str(root), []).append(f"Verification evidence: {exc}")
            final = qualify and stage == "delivery"
            _validate_project(report, root, valid, strict or final or bool(base), require_verified_by or final,
                              check_unowned or final, stage, checks, final)
            if not failures and (matrix := documents.matrix(report["surfaces"], stage)):
                report["document_cases"] = matrix
            if qualify and report["revision"] and not failures:
                try:
                    if evidence:
                        raise ValueError("Legacy --evidence is discovery only")
                    binding = load_project_binding(root)
                    paths = [p.relative_to(root).as_posix() for p in valid]
                    report["scope"] = dict(paths=paths, specs=report["specs"], roles=sorted(set(roles)), stage=stage)
                    if "approved_base" in report:
                        report["scope"]["approved_base"] = report["approved_base"]
                    report["acceptance"] = binding.get("acceptance", {})
                    report["scope"]["contracts"] = report["surfaces"]
                    if "document_cases" in report:
                        report["scope"]["document_cases"] = report["document_cases"]
                    if stage == "freeze":
                        report["verification"] = []
                    for path in report["surfaces"]:
                        report["verification"].append(dict(spec=path, id="contract",
                            ref=dict(kind="contract", target=path), state="DECLARED"))
                    for ref in ([] if stage == "freeze" else verification.project_checks(binding, roles, paths[0])):
                        report["verification"].append(dict(spec=".agents/bosco.policy.cue",
                            id=ref["target"], ref=ref, state="DECLARED"))
                    if not failures:
                        if v2 is None:
                            verification.execute(root, report, runner)
                        else:
                            verification.verified_execution(root, report, runner, v2, binding, attempt)
                except (ValueError, TypeError, OSError, KeyError) as exc:
                    if v2 is None:
                        failures.setdefault(str(root), []).append(f"Verification evidence: {exc}")
                    else:
                        protocol.invalid(report, root, stage, exc)
            if qualify and not report["verification"]:
                failures.setdefault(str(root), []).append("Verification requires at least one check.")
    if v2 is not None and failures and "decision" not in report:
        protocol.invalid(report, root if valid else Path("."), stage, ValueError("unavailable_inputs"))
    report["diagnostics"] = [
        dict(path=path, code=_error_code(msg), message=msg)
        for path, messages in failures.items() for msg in messages
    ]
    report["codes"] = sorted({d["code"] for d in report["diagnostics"]})
    return report


def _local_root(target):
    # A standalone module may have no VCS metadata.
    folder = target if target.is_dir() else target.parent
    for parent in (folder, *folder.parents):
        if any(detect_spec_type(p) for p in parent.glob("*.cue")):
            return parent
    return folder


def _validate_project(report, root, targets, strict, require_verified_by, check_unowned, stage, checks, qualify):
    failures = report["failures"]
    specs, edges = _scope(root, targets, report)
    if report.get("base") and not report.get("fallback"):
        targets = [p for p in specs if detect_spec_type(p) != "policy"]
    report["specs"] = [s.relative_to(root).as_posix() for s in specs]
    report["checked"] = len(specs)
    binding = load_project_binding(root)
    budgets = binding.get("quality_budgets", {})
    if not isinstance(budgets, dict):
        budgets = {}
    ignore = DEFAULT_UNOWNED_IGNORE_GLOBS + list(budgets.get("unowned_ignore_globs") or [])
    unmanaged = binding.get("unmanaged_globs", [])
    ownership = {}
    ids = {}
    report["contracts"] = []
    governed = {p.parent for p in specs if detect_spec_type(p) != "policy"}
    for spec in specs:
        errors, data = validate_spec_content(
            spec, spec.read_text(encoding="utf-8"), repo_root=root, strict=strict,
            require_verified_by=require_verified_by, binding_override=binding,
        )
        if data:
            if "impact" in report:
                report["impact"].setdefault(spec.relative_to(root).as_posix(), dict(
                    reason="validation dependency", owner=data.get("owner", data.get("producer")),
                    requirements=[r["id"] for r in data.get("requirements", [])],
                    checks=[ref for item in data.get("scenarios", []) + data.get("invariants", [])
                            for ref in verification.references(item) if ref], deleted=False))
            identity = (data["type"], data["id"])
            if identity in ids:
                errors.append(f"Duplicate spec identity {identity}, first declared in {ids[identity]}")
            ids.setdefault(identity, spec)
            if data["type"] in ("contract", "schema"):
                report["surfaces"][spec.relative_to(root).as_posix()] = data
                report["contracts"].append(dict(
                    id=data["id"], consumers=data["consumers"], compatibility=data["compatibility"],
                    referenced_by=sorted(p.relative_to(root).as_posix() for p, refs in edges.items() if spec in refs),
                ))
            errors.extend(verification.inspect_checks(root, spec, data, checks, report["revision"],
                                                      require_verified_by, qualify, report["verification"]))
            if data.get("visual_verification", {}).get("required"):
                report["verification"].append(dict(spec=spec.relative_to(root).as_posix(), id="visual",
                    ref=dict(kind="visual", target=data["id"]), state="DECLARED"))
            files, _ = _resolve_owned_files(spec.parent, data.get("owns", []))
            if (strict and stage != "brief") or stage == "freeze":
                for ref in data.get("generated_artifacts", []):
                    file = (spec.parent / ref).resolve()
                    if not file.is_relative_to(root) or not file.is_file():
                        errors.append(f"generated_artifacts: missing generated file: {ref}")
                    else:
                        files.append(file)
            for file in files:
                prev = ownership.setdefault(file, spec)
                if prev != spec:
                    errors.append(f"Ownership conflict: '{file}' is already owned by '{prev}'")
        if errors:
            failures[str(spec)] = errors

    for cycle in _detect_spec_cycles({s: edges[s] for s in specs}):
        names = " -> ".join(p.name for p in cycle)
        failures.setdefault(str(cycle[0]), []).append(f"Dependency cycle detected: {names}")

    # External test harnesses can serve several modules. A verification
    # reference never replaces ownership inside a governed directory.
    test_files = {
        file for check in report["verification"]
        if (file := verification.test_file(root, check["ref"]))
    }

    # Coverage is scoped to the requested files. External specs are vetted above.
    for target in targets:
        files = [target] if target.is_file() else []
        if target.is_dir():
            for folder, dirs, names in os.walk(target):
                dirs[:] = [d for d in dirs if d not in IGNORED_DIRS and not d.startswith(".")]
                files.extend(Path(folder) / name for name in names if not name.startswith("."))
        relevant = any(target.is_relative_to(g) or g.is_relative_to(target) for g in governed)
        target_name = target.relative_to(root).as_posix() + ("/" if target.is_dir() else "")
        exempt = _matches_any_glob(target_name, unmanaged)
        for file in files:
            rel = file.relative_to(root).as_posix()
            if file.resolve() in ownership:
                relevant = True
                report["covered"].append(rel)
            elif _matches_any_glob(rel, unmanaged) or _matches_any_glob(rel, ignore):
                report["excluded"].append(rel)
            elif any(file.is_relative_to(g) for g in governed):
                report["unowned"].append(rel)
            elif file in test_files:
                relevant = True
                report["excluded"].append(rel)
            else:
                report.setdefault("unmanaged", []).append(rel)
        if check_unowned and not relevant and not exempt and detect_spec_type(target) != "policy":
            failures.setdefault(str(target), []).append("No governing specification covers this target.")
    for key in ("covered", "unowned", "excluded", "unmanaged"):
        report[key] = sorted(set(report.get(key, [])))
    if check_unowned:
        for rel in report["unmanaged"]:
            failures.setdefault(str(root / rel), []).append(
                f"Unmanaged source file: '{rel}' has no governing spec. Claim it or explicitly exempt it."
            )
        for rel in report["unowned"]:
            failures.setdefault(str(root / rel), []).append(
                f"Unowned source file in spec-governed directory: '{rel}' is not listed in any spec 'owns:'"
            )


def validate_paths(targets, repo_root=None, strict=False, require_verified_by=False, check_unowned=False):
    return validate_report(targets, repo_root, strict, require_verified_by, check_unowned)["failures"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate colocated typed CUE specs (*.<type>.cue).")
    parser.add_argument("--version", action="store_true", help="Print release, schema and revision.")
    parser.add_argument("paths", nargs="*", default=["."], help="Files or directories to scan.")
    parser.add_argument("--repo-root", type=Path, default=None, help="Explicit repository root.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Verify owns/depends_on paths on disk and enforce physical quality budgets.",
    )
    parser.add_argument(
        "--check-unowned",
        action="store_true",
        help="Fail on unclaimed source files throughout the requested scope, including areas without specs.",
    )
    parser.add_argument(
        "--require-verified-by",
        action="store_true",
        help="Require verified_by on every feature scenario.",
    )
    parser.add_argument("--evidence", type=Path, help="Project JSON inventory and execution results.")
    parser.add_argument("--approved-base", help="Check project document compatibility against this approved Git commit.")
    parser.add_argument("--base", help="Compute affected specs from this Git revision to the working tree.")
    parser.add_argument("--qualification-v2", type=Path, help="Explicit canonical caller approval file.")
    parser.add_argument("--runner", help="Absolute path of a trusted local check producer.")
    parser.add_argument("--role", action="append", default=[], help="Applicable implementation role.")
    parser.add_argument("--revision", help="Expected HEAD or immutable source snapshot ID.")
    parser.add_argument("--qualify", action="store_true", help="Require strict coverage and current PASS results.")
    parser.add_argument("--stage", choices=["brief", "freeze", "delivery"], default="delivery")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON report.")
    args = parser.parse_args(argv)

    if args.version:
        from doctor import identity
        print(identity())
        return 0
    targets = [Path(p) for p in args.paths]
    if args.base and (args.qualify or args.paths != ["."]):
        parser.error("--base requires a whole-project comparison without --qualify")
    if args.qualify and args.stage == "brief":
        parser.error("--qualify requires --stage delivery or freeze")
    if args.qualification_v2 and not args.qualify:
        parser.error("--qualification-v2 requires --qualify")
    try:
        v2 = protocol.config(args.qualification_v2)
    except (ValueError, TypeError, OSError):
        parser.error("invalid v2 approval")
    report = validate_report(targets, args.repo_root, args.strict, args.require_verified_by,
                             args.check_unowned, args.stage, args.evidence, args.revision, args.qualify, args.runner, args.role, args.base, v2, approved_base=args.approved_base)
    failures = report["failures"]
    checked = report["checked"]
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for reason in report.get("reasons", []):
            print(reason["stage"], reason["code"], reason.get("ref", {}).get("target",""))
        if not failures:
            print(f"OK: {checked} CUE spec(s) validated.")
        else:
            for fpath, errs in failures.items():
                print(f"FAIL: {fpath}")
                for e in errs:
                    print(f"  - {e}")
            print(f"FAILED: {len(failures)} error group(s) across {checked} spec(s).")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
