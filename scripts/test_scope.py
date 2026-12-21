import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

DOMAIN = '''type: "domain"
id: "core"
summary: "Core calculation."
owner: "domain"
owns: ["src/core.py"]
invariants: [{id:"INV-01",must:"Stable output.",verified_by:"core_test"}]
errors: []
done_when: ["Tests pass."]
'''
FEATURE = '''type:"feature"
id:"entry"
owner:"lead"
summary:"Entry point"
scenarios:[{id:"SC-01",title:"run",given:"input",when:"run",then:["output"],verified_by:"missing.py"}]
done_when:["Tests pass."]
'''
POLICY = '''type:"policy"
id:"project"
scope:"project"
summary:"Project rules."
rules:[{id:"POL-01",severity:"must",statement:"Stay offline."}]
'''
CONTRACT = '''type:"contract"
id:"api"
producer:"core"
consumers:["view"]
transport:"library"
summary:"Library API"
operations:[{name:"call",kind:"function"}]
compatibility:policy:"coordinated"
error_model:{format:"code",codes:[]}
generated_artifacts:["out.py"]
done_when:["Tests pass."]
'''


class Scope(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / ".git").mkdir()

    def write(self, name, content=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def check_cli(self, target, *flags, ok=False):
        result = subprocess.run([sys.executable, Path(__file__).with_name("validate_specs.py").resolve(),
                                 "--json", "--strict", "--check-unowned", target, *flags],
                                cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_nested_target(self):
        self.write("mod/a.domain.cue", DOMAIN)
        self.write("mod/src/core.py")
        self.write("mod/src/a.test.py")
        self.write("mod/src/orphan.py")
        for path in ("mod/src", "mod/src/orphan.py"):
            data = self.check_cli(path)
            self.assertEqual(data["unowned"], ["mod/src/orphan.py"])
            self.assertIn("UNOWNED", data["codes"])
        data = self.check_cli("mod/src/core.py", ok=True)
        self.assertIn("mod/src/core.py", data["covered"])
        self.assertIn("mod/src/a.test.py", self.check_cli("mod/src/a.test.py", ok=True)["excluded"])

    def test_cross_module(self):
        self.write("mod/a.domain.cue", DOMAIN)
        self.write("mod/src/core.py")
        self.write("else/b.domain.cue", DOMAIN.replace("src/", "../mod/src/").replace('"core"', '"other"'))
        self.assertIn("COLLISION", self.check_cli("mod/src/core.py")["codes"])

    def test_transitive(self):
        self.write("mod/a.feature.cue", FEATURE + 'contracts:["../api/api.contract.cue"]')
        self.write("api/api.contract.cue", CONTRACT + 'depends_on:["../core/a.domain.cue"]')
        core = self.write("core/a.domain.cue", DOMAIN + 'depends_on:["../mod/a.feature.cue"]')
        self.write("core/src/core.py")
        self.assertIn("CYCLE", self.check_cli("mod")["codes"])
        core.write_text(DOMAIN)
        self.check_cli("mod", "--stage", "brief", ok=True)
        self.assertIn("ARTIFACT", self.check_cli("mod")["codes"])
        self.write("api/out.py")
        self.check_cli("mod", ok=True)

    def test_generated_ownership_is_order_independent(self):
        self.write("z/api.contract.cue", CONTRACT.replace("out.py", "../src/core.py"))
        self.write("src/core.py")
        self.write("a/a.domain.cue", DOMAIN.replace("src/core", "../src/core"))
        self.assertIn("COLLISION", self.check_cli("src/core.py")["codes"])
        self.assertIn("COLLISION", self.check_cli(".")["codes"])

    def test_explicit_inherited_policy(self):
        self.write("common/a.policy.cue", POLICY + '#constraints: feature: {offline: {mode:"required", ...}, ...}')
        self.write("mod/b.policy.cue", POLICY.replace('"project"', '"local"', 1) + 'inherits:["../common/a.policy.cue"]')
        self.write("mod/a.feature.cue", FEATURE + 'offline:{mode:"optional",when_unavailable:"Degrade."}')
        self.assertIn("CUE", self.check_cli("mod/a.feature.cue")["codes"])

    def test_retirement_cannot_hide_a_consumer(self):
        ref = dict(kind="test", target="total", file="acceptance.py")
        self.write("total/a.feature.cue", FEATURE.replace('"missing.py"', json.dumps(ref)))
        self.write("acceptance.py")
        spec = self.write("report/a.domain.cue", DOMAIN.replace("src/core.py", "client.py"))
        client = self.write("report/client.py", "from report.api import fetch")
        self.check_cli(".", ok=True)
        spec.unlink()
        self.write("checks.json", json.dumps([dict(ref=ref, revision="rev", resolved=True, outcome="PASS")]))
        for target, flags in [(".", []), ("report", []), ("report/client.py", []),
                              (".", ["--qualify", "--revision", "rev", "--evidence", "checks.json"])]:
            with self.subTest(target=target, flags=flags):
                data = self.check_cli(target, *flags)
                self.assertEqual(data["unmanaged"], ["report/client.py"])
                self.assertIn("UNMANAGED", data["codes"])
        self.check_cli("total", ok=True)
        self.check_cli("acceptance.py", ok=True)
        client.unlink()
        self.assertIn("acceptance.py", self.check_cli(".", ok=True)["excluded"])

    def test_test_reference_does_not_replace_ownership(self):
        ref = dict(kind="suite", target="total", file="app/runner.py")
        self.write("app/a.feature.cue", FEATURE.replace('"missing.py"', json.dumps(ref)))
        self.write("app/runner.py")
        self.assertEqual(self.check_cli(".")["unowned"], ["app/runner.py"])

    def test_explicit_exemption_does_not_cover_siblings(self):
        self.write("app/a.feature.cue", FEATURE)
        self.write(".agents/bosco.policy.cue", POLICY + 'binding: unmanaged_globs:["legacy/**"]')
        self.write("legacy/client.py")
        self.assertIn("legacy/client.py", self.check_cli(".", ok=True)["excluded"])
        self.write("other/client.py")
        self.assertEqual(self.check_cli(".")["unmanaged"], ["other/client.py"])

    def test_empty_and_opt_out(self):
        self.write("legacy/src.py")
        self.assertIn("EMPTY", self.check_cli("legacy")["codes"])
        self.write(".agents/bosco.policy.cue", POLICY + 'binding: unmanaged_globs:["legacy/**"]')
        data = self.check_cli("legacy/src.py", ok=True)
        self.assertIn("legacy/src.py", data["excluded"])
        self.write("new/core.py")
        self.assertIn("EMPTY", self.check_cli("new")["codes"])

    def test_impact_graph(self):
        def git(*args):
            subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                            *args], cwd=self.root, check=True)
        git("init","-q")
        schema = self.write("schema/model.py")
        self.write("schema/a.domain.cue", DOMAIN.replace("src/core.py","model.py"))
        self.write("import/a.contract.cue", CONTRACT + 'depends_on:["../schema/a.domain.cue"]')
        self.write("import/out.py")
        self.write("reader/a.domain.cue", DOMAIN.replace('"core"', '"reader"') +
                   'depends_on:["../import/out.py"]')
        self.write("reader/src/core.py")
        self.write("view/a.feature.cue", FEATURE + '''depends_on:["../reader/a.domain.cue"]
requirements:[{id:"REQ-01",statement:"Read schema.",scenarios:["SC-01"]}]''')
        self.write("other/a.feature.cue", FEATURE.replace('"entry"', '"other"'))
        git("add",".")
        git("commit","-qm","graph")
        schema.write_text("changed")
        data = self.check_cli(".", "--base","HEAD",ok=True)
        self.assertEqual(len(data["specs"]), 4)
        self.assertEqual(data["impact"]["view/a.feature.cue"]["requirements"], ["REQ-01"])
        self.assertEqual(len(self.check_cli(".",ok=True)["specs"]),5)
        schema.rename(schema.with_name("new.py"))
        data = self.check_cli(".", "--base","HEAD")
        self.assertIn("view/a.feature.cue",data["impact"])
        self.assertIn("model.py",str(data["failures"]))

    def test_scoped_budgets(self):
        for name in ("table.py","near.py","api.generated.py"):
            self.write("mod/" + name, "data = 1\n" * 4)
        self.write("mod/a.domain.cue", DOMAIN.replace('"src/core.py"', '"table.py","near.py"'))
        self.write("mod/api.contract.cue", CONTRACT.replace("out.py","api.generated.py"))
        rules = [dict(scope="mod/table.py",owner="data",reason="Lookup table",max_file_lines=5),
                 dict(scope="mod/*.generated.py",owner="tools",reason="Generated API",max_file_lines=3)]
        def policy(overrides):
            self.write(".agents/bosco.policy.cue", POLICY + "binding:quality_budgets:" +
                       json.dumps(dict(max_file_lines=2, overrides=overrides)))
            return self.check_cli("mod")
        data = policy(rules)
        failures = str(data["failures"])
        self.assertIn("near.py", failures)
        self.assertNotIn("table.py", failures)
        self.assertIn("owner=tools", failures)
        self.assertIn("max_file_lines=3", failures)
        self.assertIn("conflict", str(policy(rules+[dict(rules[0],scope="mod/**")])["failures"]))
        self.assertIn("CUE", policy([dict(rules[0],reason="")])["codes"])
