"""Isolated B15 experiment. Uses Bosco receipt and decision code, no installation."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

import decisions
import receipts as r


def profiles(document):
    return ["/".join((name, version, actor, direction, case))
            for name, versions in document.items()
            for version, directions in versions.items()
            for direction, actors in directions.items()
            for actor, cases in actors.items()
            for case in cases]


def stage_cases(cases, stage):
    return sorted(c for c in cases if stage == "delivery" or "/write/" in c)


def reference(case, stage, variant):
    if variant == "flat":
        return dict(kind="suite", target=f"{stage}/{case}")
    return dict(kind="contract", target=case.split("/")[0] + ".contract.cue")


def compare(variant, stage, approved, planned, observed, *, replay=None,
            unavailable=False, discrepancy=False, aggregate=False, swap=False):
    """Simulate a producer, then check its receipt against an independent plan."""
    if not approved or len(set(approved)) != len(approved) or sorted(planned) != sorted(approved):
        raise ValueError("invalid_plan")
    def ref(case):
        return reference(case, stage, variant)

    checks = decisions.select([ref(c) for c in planned], [])
    request = dict(version=2, checks=[c["ref"] for c in checks],
                   dependencies=INPUTS, stage=stage, cases=approved)
    rows, links = [], []
    with TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        for i, check in enumerate(checks):
            key = check["ref"]
            cases = [c for c in observed if ref(c) == key]
            if not cases and variant == "flat":
                continue
            path = f"{i}.json"
            (folder/path).write_bytes(r.encode([] if aggregate else cases))
            links.append([path])
            rows.append(dict(ref=key, resolved=not unavailable,
                             outcome="FAIL" if discrepancy else "PASS",
                             discrepancies=["wrong_shape"] if discrepancy and variant == "document" else [],
                             reason="measured"))
        if swap:
            links[0], links[-1] = links[-1], links[0]
        raw = r.publish(folder, request, rows, links, {})
        manifest = {}
        verified = r.verify(folder, request | (replay or {}), raw, manifest)
        decision = decisions.decide(checks, verified)[0]
        if decision != "PASS":
            return decision
        # The receipt protects bytes. The pilot must still reconcile their meaning.
        covered = []
        for row, paths in zip(verified, manifest["links"], strict=True):
            for path in paths:
                cases = r.decode(r.read(folder, path))
                if not cases or any(ref(c) != row["ref"] for c in cases):
                    raise ValueError("wrong_case")
                covered.extend(cases)
        if sorted(covered) != sorted(approved) or sorted(observed) != sorted(covered):
            raise ValueError("incomplete_coverage")
        return decision


class Comparison(unittest.TestCase):
    def test_controls(self):
        self.assertEqual(sorted(FLAT), sorted(DOCUMENT))
        self.assertEqual(sorted(FLAT), sorted(RESULTS))
        for stage in ("freeze", "delivery"):
            expected = stage_cases(FLAT, stage)
            observed = stage_cases(RESULTS, stage)
            for variant, plan in [("flat", FLAT), ("document", DOCUMENT)]:
                with self.subTest(stage=stage, variant=variant):
                    planned = stage_cases(plan, stage)
                    def run(p=planned, o=observed, **kw):
                        return compare(variant, stage, expected, p, o, **kw)
                    self.assertEqual(run(), "PASS")
                    self.assertEqual(run(unavailable=True), "BLOCKED")
                    self.assertEqual(run(discrepancy=True), "FAIL")
                    for mutation in ({"stage": "other"}, {"dependencies": {}},
                                     {"cases": expected[1:]}):
                        with self.assertRaises(ValueError):
                            run(replay=mutation)
                    with self.assertRaises(ValueError):
                        run(aggregate=True)
                    with self.assertRaises(ValueError):
                        run(swap=True)
                    v2 = next(c for c in expected if "/v2/" in c)
                    rest = [c for c in expected if c != v2]
                    other_actor = v2.replace("/creator/", "/reader/").replace("/validator/", "/reader/")
                    for changed in [rest, rest + [v2.replace("/v2/", "/v1/")],
                                    rest + [v2.replace("/v2/", "/v9/")],
                                    expected + [v2], rest + [other_actor]]:
                        with self.assertRaises(ValueError):
                            run(p=changed)
                        with self.assertRaises(ValueError):
                            run(o=changed)
                    print(stage, variant, len(expected), "cases OK")

    def test_shared_suite(self):
        suite = dict(kind="suite", target="shared")
        self.assertEqual(len(decisions.select([suite, suite], [])), 1)


if __name__ == "__main__":
    FLAT = Path(__file__).with_name("required.txt").read_text().splitlines()
    DOCUMENT = profiles(json.loads(Path("profiles.json").read_text()))
    RESULTS = Path("results").read_text().splitlines()
    fixtures = [Path(name) for name in ("four", "five", "six", "seven", "mixed")]
    files = [p for root in fixtures for p in root.rglob("*.yml")]
    files.extend(Path.cwd().glob("v*.sql"))
    files.extend([Path("Cargo.lock"), Path("src/main.rs"), Path("profiles.json"),
                  Path(__file__).with_name("required.txt")])
    INPUTS = {str(p): r.digest(p.read_bytes()) for p in files}
    unittest.main()
