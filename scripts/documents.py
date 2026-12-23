"""Document contracts share the operation contract's ownership and qualification path."""


def validate(spec):
    compatibility = spec["compatibility"]
    readable = set(compatibility["readable"])
    if spec["current"] not in readable:
        raise ValueError("Current document profile must be readable")
    if readable.intersection(compatibility["rejected"]):
        raise ValueError("Conflicting document profile expectations")
    rules = spec["write_cases"]
    if not rules["current"] or ("previous" in rules and
                                (not rules["previous"] or len(readable) == 1)):
        raise ValueError("Empty or inapplicable document write cases")


def cases(spec, stage):
    """IDs are local to the contract path and stage in the qualification scope."""
    validate(spec)
    result = {}
    rules = spec["write_cases"]
    compatibility = spec["compatibility"]
    for profile in compatibility["readable"]:
        group = "current" if profile == spec["current"] else "previous"
        for name, expected in rules.get(group, {}).items():
            result[f"{profile}/{spec['producer']}/write/{name}"] = expected
    if stage != "freeze":
        for reader in spec["consumers"]:
            for group, expected in (("readable", "accept"), ("rejected", "reject")):
                for profile in compatibility[group]:
                    result[f"{profile}/{reader}/read/validate"] = expected
    return result


def matrix(surfaces, stage):
    return {path: cases(spec, stage) for path, spec in surfaces.items()
            if spec.get("type") == "schema"}


def check_row(row, scope):
    """An aggregate success cannot stand in for observed case outcomes."""
    ref = row["ref"]
    expected = scope.get("document_cases", {}).get(ref["target"]) if ref["kind"] == "contract" else None
    if expected is None:
        if "observations" in row:
            raise ValueError("Unexpected document observations")
        return
    if row["resolved"] and row["outcome"] == "PASS":
        if not expected or row.get("observations") != expected:
            raise ValueError(f"Missing or mismatched document observations: {ref['target']}")


def compare(previous, proposed):
    """A baseline is chosen by the caller, never inferred from the current checkout."""
    for path, old in previous.items():
        if not path.endswith(".schema.cue"):
            continue
        if old.get("type") != "schema":
            raise ValueError(f"Unreadable baseline schema: {path}")
        new = proposed.get(path) or {}
        if new.get("type") != "schema" or new.get("id") != old["id"]:
            raise ValueError(f"Removed or replaced document contract: {path}")
        if old["producer"] != new["producer"]:
            raise ValueError(f"Changed document producer: {path}")
        for field in ("readable", "rejected"):
            removed = set(old["compatibility"][field]) - set(new["compatibility"][field])
            if field == "rejected":
                removed.difference_update(new["compatibility"]["readable"])
            if removed:
                raise ValueError(f"Removed document {field} profiles: {path}: {sorted(removed)}")
        removed = set(old["consumers"]) - set(new["consumers"])
        if removed:
            raise ValueError(f"Removed document consumers: {path}: {sorted(removed)}")
        for group, rules in old["write_cases"].items():
            for case, outcome in rules.items():
                if new["write_cases"].get(group, {}).get(case) != outcome:
                    raise ValueError(f"Removed document write expectation: {path}: {group}/{case}")
