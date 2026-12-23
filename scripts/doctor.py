#!/usr/bin/env python3
"""Read-only distribution diagnostics. Never invoke a second Bosco from PATH."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

MIN_CUE = (0, 18, 0)
ROOT = Path(__file__).resolve().parents[1]
VERSION = json.loads((ROOT / "plugin.json").read_text())["version"]
MANIFESTS = ("plugin.json", ".antigravity-plugin/plugin.json", ".claude-plugin/plugin.json",
             ".codex-plugin/plugin.json")


def fingerprint(root):
    digest = hashlib.sha256()
    for pattern in (*MANIFESTS, "hooks*.json", "hooks/*.json", "roles/*.md", "agents/*.md",
                    "codex/agents/*.toml", "schemas/*.cue", "scripts/*.py", "skills/*/*.md",
                    "references/*.md"):
        for path in sorted(root.glob(pattern)):
            if not path.name.startswith("test_"):
                digest.update(path.relative_to(root).as_posix().encode() + b"\0")
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def identity():
    revision = "sha256:" + fingerprint(ROOT)
    if (ROOT / ".git").exists() and shutil.which("git"):
        git = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True)
        if not git.returncode:
            revision = git.stdout.strip() + " " + revision
    return f"Bosco {VERSION} schema {VERSION} revision {revision}"


def diagnose():
    print(identity(), ROOT)
    issues = []
    print("python", sys.executable, sys.version.split()[0])
    if sys.version_info < (3, 10):
        issues.append("incompatible Python (requires 3.10+)")
    cue = shutil.which("cue")
    minimum = ".".join(map(str, MIN_CUE))
    if cue:
        result = subprocess.run([cue, "version"], capture_output=True, text=True)
        version = result.stdout.partition("\n")[0].strip()
        print(cue, version)
        match = re.fullmatch(r"cue version v([0-9]+)\.([0-9]+)\.([0-9]+)(?:\+[a-zA-Z0-9.-]+)?", version)
        if result.returncode or not match or tuple(map(int, match.groups())) < MIN_CUE:
            issues.append(f"incompatible CUE (requires CUE >= {minimum}, stable releases only)")
    else:
        issues.append(f"missing CUE (requires CUE >= {minimum})")
    home = Path.home()
    codex = Path(os.getenv("CODEX_HOME", home / ".codex"))
    claude = Path(os.getenv("CLAUDE_CONFIG_DIR", home / ".claude"))
    for name, script in (("bosco-validate", "validate_specs.py"), ("bosco-doctor", "doctor.py"),
                         ("bosco-commits", "commits.py")):
        paths = {Path(p) / name for p in os.get_exec_path() if (Path(p) / name).is_file()}
        if not shutil.which(name):
            issues.append(f"missing executable {name}")
        for path in sorted(paths):
            print(path, "->", path.resolve())
            if path.resolve() != ROOT / "scripts" / script:
                issues.append(f"conflicting path {path}")
    codex_installed = False
    for parent in (codex, claude):
        for cache in sorted((parent / "plugins/cache/bosco/bosco").glob("*")):
            if cache.is_dir():
                if parent == codex:
                    codex_installed = True
                print("cache", cache)
                if fingerprint(cache) != fingerprint(ROOT):
                    issues.append(f"stale or mixed cache {cache}")
    agents = codex / "agents"
    expected = list((ROOT / "codex/agents").glob("*.toml"))
    if codex_installed or any((agents / p.name).is_symlink() or (agents / p.name).exists() for p in expected):
        if agents.is_symlink():
            issues.append(f"symlinked Codex agents directory {agents}")
        for p in expected:
            dst = agents / p.name
            if dst.is_symlink():
                issues.append(f"unsupported Codex agent symlink {dst} (rerun install.py --codex)")
            elif not dst.is_file() or dst.read_bytes() != p.read_bytes():
                issues.append(f"conflicting or missing agent {dst}")
    agy = home / ".gemini/config/plugins/bosco"
    if agy.exists():
        import install
        print("Antigravity", agy)
        for item in install.PLUGIN_LINKS:
            if (agy / item).resolve() != ROOT / item:
                issues.append(f"conflicting Antigravity path {agy / item}")
        for source in (ROOT / "roles").glob("*.md"):
            dest = agy / "agents" / source.stem / "agent.md"
            if not dest.is_file() or dest.read_text() != install.generated_antigravity(*install.parse_role(source)):
                issues.append(f"stale agent {dest}")
    for issue in issues:
        print(issue)
    return int(bool(issues))


if __name__ == "__main__":
    sys.exit(diagnose())
