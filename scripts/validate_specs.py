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
  6. Exhaustive ownership (--check-unowned): rejects unowned source files inside
     any spec-governed directory
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

SPEC_TYPES = ("policy", "feature", "domain", "contract", "data", "ui", "ops")
SPEC_SUFFIX_RE = re.compile(r"\.(" + "|".join(SPEC_TYPES) + r")\.cue$")
SCHEMA_DEF_BY_TYPE = {
    "policy": "#PolicySpec",
    "feature": "#FeatureSpec",
    "domain": "#DomainSpec",
    "contract": "#ContractSpec",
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


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    norm = pattern.replace("\\", "/").lstrip("./")
    parts: list[str] = ["^"]
    i = 0
    while i < len(norm):
        if norm[i : i + 3] == "**/":
            parts.append("(?:.*/)?")
            i += 3
        elif norm[i : i + 2] == "**":
            parts.append(".*")
            i += 2
        elif norm[i] == "*":
            parts.append("[^/]*")
            i += 1
        elif norm[i] == "?":
            parts.append("[^/]")
            i += 1
        else:
            parts.append(re.escape(norm[i]))
            i += 1
    parts.append("$")
    return re.compile("".join(parts))


def _matches_any_glob(rel_path: str, patterns: list[str]) -> bool:
    norm = rel_path.replace("\\", "/").lstrip("./")
    return any(_glob_to_regex(p).match(norm) for p in patterns)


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

    return policies


def export_cue_json(cue_text: str) -> tuple[dict[str, Any] | None, str | None]:
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "target.cue"
        target.write_text(cue_text, encoding="utf-8")
        res = subprocess.run(
            ["cue", "export", str(target), "--out", "json"],
            capture_output=True,
            text=True,
        )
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
    return binding if isinstance(binding, dict) else {}


def _run_cue_vet(
    spec_type: str,
    spec_content: str,
    ancestor_policies: list[Path],
) -> list[str]:
    schema_def = SCHEMA_DEF_BY_TYPE[spec_type]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "cue.mod").mkdir()
        (root / "cue.mod" / "module.cue").write_text(
            'module: "spec.local"\nlanguage: { version: "v0.18.0" }\n',
            encoding="utf-8",
        )
        (root / "schemas").mkdir()
        shutil.copy2(SPECS_SCHEMA_FILE, root / "schemas" / "specs.cue")

        imports = ['"spec.local/schemas"']
        constraint_lines: list[str] = []

        if spec_type != "policy":
            for idx, pol_path in enumerate(ancestor_policies):
                pkg = f"pol{idx}"
                pol_dir = root / pkg
                pol_dir.mkdir()
                raw_pol = _strip_package_line(pol_path.read_text(encoding="utf-8"))
                (pol_dir / "policy.cue").write_text(f"package {pkg}\n{raw_pol}", encoding="utf-8")
                imports.append(f'"spec.local/{pkg}"')
                constraint_lines.append(
                    f"if {pkg}.#constraints.{spec_type} != _|_ {{\n\t{pkg}.#constraints.{spec_type}\n}}"
                )

        import_block = "import (\n" + "\n".join(f"\t{imp}" for imp in imports) + "\n)\n"
        check_src = f"{import_block}\nschemas.{schema_def}\n" + "\n".join(constraint_lines) + "\n"
        (root / "check.cue").write_text(check_src, encoding="utf-8")
        (root / "target.cue").write_text(_strip_package_line(spec_content), encoding="utf-8")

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

    # Unique local IDs within lists
    for list_field, key_field in (
        ("rules", "id"),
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

    if require_verified_by and spec_type == "feature":
        for idx, sc in enumerate(data.get("scenarios") or []):
            if isinstance(sc, dict) and not sc.get("verified_by"):
                errors.append(f"scenarios[{idx}]: missing 'verified_by' test reference")

    binding = binding_override if binding_override is not None else load_project_binding(repo_root)
    budgets = binding.get("quality_budgets") if isinstance(binding, dict) else None
    budgets = budgets if isinstance(budgets, dict) else {}

    # Check max_owns_per_spec immediately (both hook and CLI)
    owns = data.get("owns") or []
    max_owns = budgets.get("max_owns_per_spec")
    if isinstance(max_owns, int) and isinstance(owns, list) and len(owns) > max_owns:
        errors.append(
            f"Budget violation: spec owns {len(owns)} entries, exceeding max_owns_per_spec={max_owns}. "
            "Split this module into smaller cohesive specs."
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
                if not (base_dir / ref).resolve().exists():
                    errors.append(f"{field}[{idx}]: referenced path does not exist: {ref}")

        if isinstance(owns, list) and owns:
            owned_files, own_errs = _resolve_owned_files(base_dir, owns)
            errors.extend(own_errs)

            max_lines = budgets.get("max_file_lines")
            max_depth = budgets.get("max_nesting_depth")
            indent_width = budgets.get("indent_width")
            ignore_globs = DEFAULT_BUDGET_IGNORE_GLOBS + list(budgets.get("budget_ignore_globs") or [])

            if isinstance(max_lines, int) or isinstance(max_depth, int):
                for fpath in owned_files:
                    rel_display = (
                        str(fpath.relative_to(repo_root.resolve())).replace("\\", "/")
                        if repo_root is not None and fpath.is_relative_to(repo_root.resolve())
                        else str(fpath)
                    )
                    if _matches_any_glob(rel_display, ignore_globs):
                        continue
                    lcount, mdepth, wline = _measure_file_metrics(
                        fpath, explicit_indent_width=indent_width if isinstance(indent_width, int) else None
                    )
                    if isinstance(max_lines, int) and lcount > max_lines:
                        errors.append(
                            f"Budget violation: '{rel_display}' has {lcount} lines "
                            f"(max_file_lines={max_lines}). Split responsibilities into focused files."
                        )
                    if isinstance(max_depth, int) and mdepth > max_depth:
                        errors.append(
                            f"Budget violation: '{rel_display}:{wline}' reaches nesting depth {mdepth} "
                            f"(max_nesting_depth={max_depth}). Flatten control flow or extract helpers."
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


def validate_paths(
    targets: list[Path],
    repo_root: Path | None = None,
    strict: bool = False,
    require_verified_by: bool = False,
    check_unowned: bool = False,
) -> dict[str, list[str]]:
    all_specs: list[Path] = []
    results: dict[str, list[str]] = {}
    for t in targets:
        if not t.exists():
            results[str(t)] = ["Validation target does not exist."]
        else:
            all_specs.extend(discover_specs(t))
    all_specs = sorted(set(p.resolve() for p in all_specs))

    if repo_root is None and all_specs:
        repo_root = find_repo_root(all_specs[0])

    binding = load_project_binding(repo_root)
    budgets = binding.get("quality_budgets") if isinstance(binding, dict) else {}
    budgets = budgets if isinstance(budgets, dict) else {}

    ownership_map: dict[Path, Path] = {}
    governed_dirs: set[Path] = set()
    dep_graph: dict[Path, list[Path]] = {}
    spec_set = set(all_specs)

    for spec_path in all_specs:
        content = spec_path.read_text(encoding="utf-8")
        errs, data = validate_spec_content(
            spec_path,
            content,
            repo_root=repo_root,
            strict=strict,
            require_verified_by=require_verified_by,
            binding_override=binding,
        )

        if isinstance(data, dict):
            base_dir = spec_path.parent
            # Track spec-to-spec edges for cycle detection
            edges: list[Path] = []
            for field in ("depends_on", "contracts"):
                for ref in data.get(field) or []:
                    target = (base_dir / ref).resolve()
                    if target in spec_set:
                        edges.append(target)
            dep_graph[spec_path] = edges

            # Track ownership map & governed directories
            owns = data.get("owns")
            if isinstance(owns, list) and owns:
                governed_dirs.add(base_dir)
                resolved_files, _ = _resolve_owned_files(base_dir, owns)
                for fpath in resolved_files:
                    prev = ownership_map.get(fpath)
                    if prev is not None and prev != spec_path:
                        rel_f = fpath.name
                        errs.append(f"Ownership conflict: '{rel_f}' is already owned by '{prev.name}'")
                    else:
                        ownership_map[fpath] = spec_path

        if errs:
            results[str(spec_path)] = errs

    # Detect cycles across the spec dependency graph
    for cycle in _detect_spec_cycles(dep_graph):
        names = " -> ".join(p.name for p in cycle)
        key = str(cycle[0])
        results.setdefault(key, []).append(f"Dependency cycle detected: {names}")

    # Exhaustive ownership check inside spec-governed directories
    if check_unowned and governed_dirs:
        unowned_ignores = DEFAULT_UNOWNED_IGNORE_GLOBS + list(budgets.get("unowned_ignore_globs") or [])
        root_dir = repo_root.resolve() if repo_root else None
        for gdir in sorted(governed_dirs):
            base = root_dir if root_dir and gdir.is_relative_to(root_dir) else gdir
            for root, dirs, files in os.walk(gdir):
                folder = Path(root)
                dirs[:] = sorted(
                    d for d in dirs
                    if d not in IGNORED_DIRS and not d.startswith(".") and folder / d not in governed_dirs
                )
                for name in sorted(files):
                    entry = folder / name
                    if name.startswith(".") or not entry.is_file() or entry.resolve() in ownership_map:
                        continue
                    rel_path = entry.relative_to(base).as_posix()
                    if not _matches_any_glob(rel_path, unowned_ignores):
                        results.setdefault(str(gdir), []).append(
                            f"Unowned source file in spec-governed directory: '{rel_path}' "
                            "is not listed in any spec 'owns:'"
                        )

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate colocated typed CUE specs (*.<type>.cue).")
    if "--version" in (sys.argv[1:] if argv is None else argv):
        from doctor import identity
        print(identity())
        return 0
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
        help="Fail if any source file in a spec-governed directory is not claimed by any spec 'owns:'.",
    )
    parser.add_argument(
        "--require-verified-by",
        action="store_true",
        help="Require verified_by on every feature scenario.",
    )
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON report.")
    args = parser.parse_args(argv)

    targets = [Path(p) for p in args.paths]
    all_specs: list[Path] = []
    for t in targets:
        all_specs.extend(discover_specs(t))
    failures = validate_paths(
        targets,
        repo_root=args.repo_root,
        strict=args.strict,
        require_verified_by=args.require_verified_by,
        check_unowned=args.check_unowned,
    )

    if args.json:
        print(json.dumps({"checked": len(set(all_specs)), "failures": failures}, indent=2))
    else:
        if not failures:
            print(f"OK: {len(set(all_specs))} CUE spec(s) validated.")
        else:
            for fpath, errs in failures.items():
                print(f"FAIL: {fpath}")
                for e in errs:
                    print(f"  - {e}")
            print(f"FAILED: {len(failures)} error group(s) across {len(set(all_specs))} spec(s).")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
