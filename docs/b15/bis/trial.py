"""B15 bis. Derive cases without using the runner output as a specification."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import unittest

HERE = Path(__file__).resolve().parent
BOSCO = HERE.parents[2]
KINDS = ("ContractSpec", "Document", "Schema", "Project")


def encode(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode()


def vet(kind, spec):
    schema = BOSCO/"schemas/specs.cue" if kind in ("ContractSpec", "Project") else HERE/"forms.cue"
    definition = "ContractSpec" if kind == "Project" else kind
    subprocess.run(["cue", "vet", "-c", schema, "-d", "#" + definition, "json:", "-"],
                   input=encode(spec), check=True)


def representation(kind, key, claims):
    spec = dict(id=key, type="contract", summary=f"Load {key} declarations.",
                done_when=["Compatibility cases pass."], **deepcopy(claims))
    if kind == "Document":
        spec["variant"] = "document"
    elif kind == "Schema":
        spec["type"] = "schema"
    else:
        compat = spec["compatibility"]
        compat["notes"] = (f"Read {', '.join(compat.pop('readable'))}. "
                           f"Reject {', '.join(compat.pop('rejected'))}. "
                           f"Current {spec.pop('current')}. Production {spec.pop('production')}.")
        if kind == "Project":
            compat["notes"] = "Read the project profile in claims.cue."
        spec.update(transport="library",
                    operations=[dict(name="load", kind="function")],
                    error_model=dict(format="diagnostic", codes=[]))
    return spec


def derive(spec):
    """Project rules for these two formats, not universal schema semantics."""
    key, writer, current = spec["id"], spec["producer"], spec["current"]
    yes, no = (spec["compatibility"][k] for k in ("readable", "rejected"))
    if current not in yes or set(yes).intersection(no):
        raise ValueError("inconsistent profile")
    cases = {f"{key}/{p}/{reader}/read/validate": p in yes
             for reader in spec["consumers"] for p in yes + no}
    if spec["production"] == "declarations":
        cases[f"{key}/{current}/{writer}/write/declarations"] = None
    else:
        for p in yes:
            if p != current:
                cases[f"{key}/{p}/{writer}/write/refuse_upgrade"] = None
        for action in ("readback", "reject_malformed_on_readback"):
            cases[f"{key}/{current}/{writer}/write/{action}"] = None
    return cases


def manual():
    # Expectations fixed independently of observed Rust outcomes.
    negatives = {"yaml/five", "yaml/mixed", "sqlite/v4"}
    names = (HERE.parent/"required.txt").read_text().splitlines()
    if len(set(names)) != len(names):
        raise ValueError("duplicate manual case")
    return {name: (name.rsplit("/", 3)[0] not in negatives if "/read/" in name else None)
            for name in names}


def measured():
    names = Path("results").read_text().splitlines()
    rows = [line.split() for line in Path("readings").read_text().splitlines()]
    if (Counter(names) != Counter(set(names)) or
            Counter(k for k, _ in rows) != Counter(k for k in names if "/read/" in k)):
        raise ValueError("incomplete or duplicate measurement")
    values = {k: json.loads(v) for k, v in rows}
    return {name: values.get(name) for name in names}


class Trial(unittest.TestCase):
    def test_comparison(self):
        claims = json.loads(subprocess.check_output(["cue", "export", HERE/"claims.cue"]))
        actual = measured()
        self.assertEqual(len(actual), 14)
        for kind in KINDS:
            profiles = deepcopy(claims)
            specs = [representation(kind, k, profiles[k]) for k in ("yaml", "sqlite")]
            for spec in specs:
                vet(kind, spec)
            typed = kind != "ContractSpec"
            plan = manual()

            def expected(bindings):
                if not typed:
                    return bindings
                source = specs
                if kind == "Project":
                    source = [dict(id=k, **v) for k, v in profiles.items()]
                    for spec in specs:
                        for field in ("consumers", "producer"):
                            self.assertEqual(spec[field], profiles[spec["id"]][field])
                return {k: v for spec in source for k, v in derive(spec).items()}

            self.assertEqual(expected(plan), actual)
            missed = 0
            for key in actual:
                # A missing result after plan approval must always be detected.
                partial = {k: v for k, v in actual.items() if k != key}
                self.assertNotEqual(expected(plan), partial)
                # Omit the case before approval from both bindings and execution.
                reduced = {k: v for k, v in plan.items() if k != key}
                missed += expected(reduced) == partial
            self.assertEqual(missed, 0 if typed else 14)
            size = len(encode(specs)) + (0 if typed else len(encode(plan)))
            if kind == "Project":
                size += len(encode(profiles))
            print(kind, "authoring omissions caught", 14-missed, "of 14",
                  "canonical bytes", size, "spec only", len(encode(specs)))

            for change, count in (("reader", 4), ("version", 2), ("polarity", 2)):
                revised = deepcopy(claims["sqlite"])
                comp = revised["compatibility"]
                if change == "reader":
                    revised["consumers"].append("inspector")
                elif change == "version":
                    comp["readable"].append("legacy")
                else:
                    comp["rejected"].remove("v4")
                    comp["readable"].append("v4")
                profiles["sqlite"] = revised
                specs[1] = representation(kind, "sqlite", revised)
                vet(kind, specs[1])
                delta = {k: v for k, v in expected(plan).items()
                         if k not in actual or actual[k] != v}
                self.assertEqual(len(delta), count if typed else 0)
                if typed and change == "polarity":
                    self.assertIs(delta["sqlite/v4/validator/read/validate"], True)
                print(kind, change, "new or changed cases", len(delta))

    def test_limits(self):
        claims = json.loads(subprocess.check_output(["cue", "export", HERE/"claims.cue"]))
        for kind in ("Document", "Schema"):
            spec = representation(kind, "sqlite", claims["sqlite"])
            profile = spec["compatibility"]
            profile["rejected"].append("v2")
            with self.assertRaises(ValueError):
                derive(spec)
            profile["rejected"].remove("v2")
            profile["readable"].remove("v2")
            # An omitted declaration and omitted evidence agree without a historical baseline.
            self.assertEqual(derive(spec), {k: v for k, v in measured().items()
                                            if k.startswith("sqlite/") and "/v2/" not in k})


if __name__ == "__main__":
    unittest.main()
