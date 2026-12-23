"""Conservative reverse reachability across a Git base and working tree."""
from collections import defaultdict, deque
from pathlib import Path
import subprocess

import verification
import documents


def _baseline(root, base, export, include):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root).decode()

    commit = git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").strip()
    previous = {}
    for path in git("ls-tree", "-rz", "--name-only", commit).split("\0")[:-1]:
        if include(Path(path)):
            previous[path] = export(git("show", commit + ":" + path))[0] or {}
    return commit, previous


def compare_documents(root, base, current, export):
    commit, previous = _baseline(root, base, export, lambda p: p.name.endswith(".schema.cue"))
    documents.compare(previous, {p.relative_to(root).as_posix(): data for p, data in current.items()})
    return commit


def select(root, base, current, export, spec_type):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root).decode()

    commit, previous = _baseline(root, base, export, spec_type)
    changed = set(git("diff", "--no-renames", "--name-only", "-z", commit, "--").split("\0")[:-1])
    changed.update(git("ls-files", "-z", "--others", "--exclude-standard").split("\0")[:-1])
    proposed = {p.relative_to(root).as_posix(): data for p, data in current.items()}
    documents.compare(previous, proposed)
    reverse = defaultdict(set)
    fallback = set()

    def link(source, target, artifact):
        if not isinstance(source, str) or any(c in source for c in "*?[]"):
            fallback.add(f"unresolved pattern in {target}")
            return
        path = (root / target).parent / source
        try:
            name = path.resolve().relative_to(root).as_posix()
        except ValueError:
            fallback.add(f"outside project: {source}")
            return
        reverse[name].add(target)
        if artifact:
            reverse[target].add(name)
        if graph is proposed and not path.is_file():
            fallback.add(f"broken reference: {target} -> {source}")

    for graph in (previous, proposed):
        for name, data in graph.items():
            if not data:
                fallback.add(f"unreadable spec: {name}")
                continue
            if graph is previous and name in changed:
                for field in ("owns", "generated_artifacts"):
                    removed = set(data.get(field, [])) - set(proposed.get(name, {}).get(field, []))
                    if removed:
                        fallback.add(f"retired ownership: {name}")
            for field in ("depends_on", "contracts", "inherits", "owns", "generated_artifacts"):
                for ref in data.get(field, []):
                    link(ref, name, field in ("owns", "generated_artifacts"))
            for item in data.get("scenarios", []) + data.get("invariants", []):
                for ref in verification.references(item):
                    if ref:
                        file = ref["target"] if ref["kind"] == "file" else ref.get("file")
                        if file:
                            reverse[file].add(name)
    reasons = {name: "changed" for name in sorted(changed)}
    pending = deque(reasons)
    while pending:
        path = pending.popleft()
        if path.endswith(".policy.cue") or (path in changed and path not in reverse
                                           and path not in previous and path not in proposed):
            fallback.add(f"uncertain scope: {path}")
        for other in sorted(reverse[path]):
            if other not in reasons:
                reasons[other] = f"linked from {path}"
                pending.append(other)
    if fallback:
        for name in proposed:
            reasons.setdefault(name, "full validation")
    impact = {}
    for name in sorted(reasons):
        data = proposed.get(name, previous.get(name))
        if data is None:
            continue
        items = data.get("scenarios", []) + data.get("invariants", [])
        impact[name] = dict(reason=reasons[name], owner=data.get("owner", data.get("producer")),
                            requirements=[item["id"] for item in data.get("requirements", [])],
                            checks=[r for item in items for r in verification.references(item) if r],
                            deleted=name not in proposed)
    return {root / name for name in impact if name in proposed}, impact, sorted(fallback)
