"""Local reference repository. No model or harness is invoked by these checks."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

import test_scope
from test_verification import runner


def seed(root):
    """Create the B07 starting tree in an empty directory."""
    if any(root.iterdir()):
        raise ValueError("Reference directory must be empty")
    (root / ".agents").mkdir()
    (root / ".agents/bosco.policy.cue").write_text(test_scope.POLICY + '''
binding: {
    contention_files:["registry.json"]
    roles: domain: {paths:["total/core.py"], checks:["python3 -B acceptance.py"]}
    roles: verifier: checks:["python3 -B acceptance.py"]
}
''')
    (root / "registry.json").write_text('["total"]\n')
    module = root / "total"
    module.mkdir()
    ref = json.dumps(dict(kind="test", target="total", file="acceptance.py"))
    (module / "total.feature.cue").write_text(test_scope.FEATURE.replace('"missing.py"', ref)
        .replace('title:"run",given:"input",when:"run",then:["output"]',
                 'title:"Total",given:"two integers",when:"added",then:["return their sum"]'))
    (module / "total.domain.cue").write_text(test_scope.DOMAIN.replace("src/core.py", "core.py")
        .replace('"core_test"', ref).replace("Stable output.", "Return the sum of two integers."))
    (module / "core.py").write_text("def add(a, b):\n    return a + b\n")
    (root / "acceptance.py").write_text('''from total.core import add

if add(2, 3) != 5 or add(-1, 1) != 0:
    raise SystemExit("Incorrect total")
''')
    subprocess.run(["git", "init", "-q", root], check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "Reference total"], cwd=root, check=True)


class NegativeControl(unittest.TestCase):
    check_cli = test_scope.Scope.check_cli

    def test_structural_success_cannot_prove_behavior(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            self.root = Path(tmp).resolve()
            seed(self.root)
            for op, expected in [("+", "PASS"), ("-", "FAIL")]:
                if op == "-":
                    (self.root / "total/core.py").write_text("def add(a, b):\n    return a - b\n")
                    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                                    "commit", "-qam", "Inject error"], cwd=self.root, check=True)
                self.check_cli(".", ok=True)
                revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.root, text=True).strip()
                proc = subprocess.run([sys.executable, "-B", "acceptance.py"], cwd=self.root, capture_output=True)
                outcome = "FAIL" if proc.returncode else "PASS"
                self.assertEqual(outcome, expected)
                if outcome == "FAIL":
                    self.assertIn(b"Incorrect total", proc.stderr)
                ref = dict(kind="test", target="total", file="acceptance.py")
                (self.root / ".git/checks.json").write_text(json.dumps([
                    dict(ref=ref, resolved=True, revision=revision, outcome=outcome)]))
                program = runner(self.root, """
import subprocess
proc = subprocess.run([sys.executable, "-B", "acceptance.py"], capture_output=True, text=True)
for row in rows:
    row.update(outcome="FAIL" if proc.returncode else "PASS", output=proc.stderr or "exit 0")
""")
                data = self.check_cli(".", "--qualify", "--runner", str(program), ok=expected == "PASS")
                self.assertEqual([x["state"] for x in data["verification"]], [expected] * 3)


if __name__ == "__main__":
    seed(Path(sys.argv[1]).resolve())
