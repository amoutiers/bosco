"""A local JSON surface comparator, independent of application language."""
import json
import unittest

import test_scope
from test_verification import runner

COMPARE = '''
from pathlib import Path
for row in rows:
    if row["ref"]["kind"] != "contract":
        continue
    contract = request["scope"]["contracts"][row["ref"]["target"]]
    files = [contract["producer"], *contract["generated_artifacts"]]
    if request["scope"]["stage"] == "delivery":
        files.extend(contract["consumers"])
    row["discrepancies"] = []
    for name in files:
        actual = json.loads((Path("mod") / name).read_text())
        if actual != contract["operations"]:
            row["discrepancies"].append({"file":name,"operation":contract["operations"][0]["name"]})
    row["output"] = "Compared " + ", ".join(files)
'''


class Contract(unittest.TestCase):
    setUp = test_scope.Scope.setUp
    write = test_scope.Scope.write
    check_cli = test_scope.Scope.check_cli

    def test_surface(self):
        spec = test_scope.CONTRACT.replace('"core"', '"server.json"').replace('"view"', '"a.json","b.json"')
        spec = spec.replace('kind:"function"', 'kind:"function",input:"int",errors:["bad"]').replace("out.py","gen.json")
        contract = self.write("mod/a.contract.cue", spec)
        surface = json.dumps([dict(name="call", kind="function", input="int", errors=["bad"])])
        for file in ("server.json","a.json","b.json","gen.json"):
            self.write("mod/" + file, surface)
        args = ["mod","--qualify","--revision","snapshot","--runner",str(runner(self.root, COMPARE))]
        self.check_cli(*args, ok=True)
        for stage in ("freeze", "delivery"):
            for old, new in [('call','other'), ('int','str'), ('["bad"]','[]')]:
                contract.write_text(spec.replace(old,new))
                data = self.check_cli(*args,"--stage",stage)
                self.assertIn("server.json", str(data["failures"]))
            contract.write_text(spec)
            for name in ("gen.json","b.json"):
                path = self.write("mod/" + name, "[]")
                early = stage == "freeze" and name == "b.json"
                data = self.check_cli(*args,"--stage",stage,ok=early)
                if not early:
                    self.assertIn(name, str(data["failures"]))
                path.write_text(surface)
        runner(self.root)
        self.assertIn("discrepancies", str(self.check_cli(*args)["failures"]))
