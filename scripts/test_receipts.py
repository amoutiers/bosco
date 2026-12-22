import json
from pathlib import Path
import tempfile
import unittest

import receipts as r


def ref(target):
    return dict(kind="suite", target=target)


def row(name, state="PASS"):
    return dict(ref=ref(name), resolved=True, outcome=state, reason="measured", discrepancies=[])


class Receipts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.checks = [ref("test"), ref("other")]
        self.req = dict(version=2, checks=self.checks, revision="a", dependencies={})
        self.rows = [row("test"), row("other", "FAIL")]
        self.file = self.folder/"test.log"
        self.file.write_bytes(b"test")
        self.raw = r.publish(self.folder, self.req, self.rows,
                             [["test.log"], ["test.log"]], {"test.log": (["test"], 0)})

    def verify(self, req=None, raw=None):
        return r.verify(self.folder, req or self.req, raw or self.raw)

    def test_shared_and_negative(self):
        self.assertEqual(self.verify(), self.rows)
        with self.assertRaises(ValueError):
            self.verify(self.req | dict(revision="b"))
        with self.assertRaises(ValueError):
            self.verify(raw=b'"a string"')
        self.file.write_bytes(b"fake")
        with self.assertRaises(ValueError):
            self.verify()
        self.file.unlink()
        with self.assertRaises(OSError):
            self.verify()

    def test_changed_rows_and_unknown_fields(self):
        wrapper = json.loads(self.raw)
        for change in [dict(outcome="PASS"), dict(spec="fake"), dict(coverage="COMPLETE")]:
            wrapper["rows"][1] = self.rows[1] | change
            with self.assertRaises(ValueError):
                self.verify(raw=r.encode(wrapper))

    def test_unsafe_paths(self):
        (self.folder/"link").symlink_to(self.file)
        (self.folder/"dir").mkdir()
        (self.folder/"sub").symlink_to(self.folder/"dir")
        for path in ["../test.log", "/absolute", "link", "dir", "sub/../test.log",
                     "sub/file.log", "./test.log", "x//file", "x\\file", ""]:
            with self.subTest(path=path), self.assertRaises((ValueError, OSError)):
                r.read(self.folder, path)

    def test_json(self):
        self.assertEqual(r.encode({"é":1, "a":True}), '{"a":true,"é":1}'.encode())
        for data in [b'{"x":1,"x":1}', b'[NaN]', b'1e999', b'{ }']:
            with self.assertRaises(ValueError):
                r.decode(data)

class Decisions(unittest.TestCase):
    def test_purpose_and_precedence(self):
        import decisions as d
        rules = [dict(ref=ref("time"), purpose="mandatory", capabilities=["a","b"]),
                 dict(ref=ref("diag"), purpose="diagnostic", capabilities=[]),
                 dict(ref=ref("replay"), purpose="regression", capabilities=["b"],
                      baseline="a"*64, comparator="e"*64)]
        selected = d.select([ref("time"),ref("legacy")], rules)
        rows = [row(r["ref"]["target"]) for r in selected]
        rows[2]["outcome"] = "FAIL"
        self.assertEqual(d.decide(selected, rows), ("PASS", {"a":"PASS","b":"PASS"}))
        rows[1]["outcome"] = "SKIPPED"
        self.assertEqual(d.decide(selected, rows)[0], "BLOCKED")
        rows[3]["outcome"] = "FAIL"
        self.assertEqual(d.decide(selected, rows), ("FAIL", {"a":"PASS","b":"FAIL"}))
        for bad in [rules*2, [rules[1] | dict(ref=ref("time"))],
                    [rules[2] | dict(baseline="")], [rules[0] | dict(capabilities=[])]]:
            with self.assertRaises(ValueError):
                d.select([ref("time")], bad)
        with self.assertRaises(ValueError):
            d.select([], rules[1:2])

    def test_caller_owns_status(self):
        import decisions as d
        with self.assertRaises(ValueError):
            d.select([ref("time")], [dict(ref=ref("time"),purpose="mandatory",
                                          capabilities=["a"],exclude=True)])
        with self.assertRaises(ValueError):
            d.decide(d.select([ref("time")], []), [])

    # A check may be named in several capabilities but never counted twice per request.
    def test_explicit_demotion_and_malformed_regression(self):
        import decisions
        for item in ({"purpose":"diagnostic","capabilities":[]},
                     {"purpose":"regression","capabilities":["p"],"baseline":"1"*64,"comparator":"2"*64}):
            with self.assertRaises(ValueError):
                decisions.select([ref("original")],[dict(ref=ref("original"),**item)])
        with self.assertRaises(ValueError):
            decisions.select([ref("original")],[dict(ref=ref("new"),purpose="mandatory",
                                                       capabilities=["shared","shared"])])
