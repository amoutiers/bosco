#!/usr/bin/env python3
"""Generate multi-harness Bosco agents and install Bosco across Antigravity, Claude Code, Codex, and CLI.

Single source of truth:
  - roles/<role>.md -> generates:
      * agents/<role>.md (Claude Code flat agents, committed in repo)
      * codex/agents/<role>.toml (Codex TOML agents, committed in repo)
      * ~/.gemini/config/plugins/bosco/agents/<role>/agent.md (Antigravity format)

Usage:
  python3 scripts/install.py                # generate + install CLI, Antigravity, Claude Code, Codex
  python3 scripts/install.py --generate-only
  python3 scripts/install.py --antigravity --claude --codex --cli
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from doctor import MANIFESTS, VERSION

PLUGIN_LINKS = ("plugin.json", "hooks.json", "schemas", "references", "scripts", "skills")
REPO_ROOT = Path(__file__).resolve().parent.parent
ROLES_DIR = REPO_ROOT / "roles"
CLAUDE_AGENTS_DIR = REPO_ROOT / "agents"
CODEX_AGENTS_DIR = REPO_ROOT / "codex" / "agents"

ANTIGRAVITY_TOOLS = {
    "orchestrator": [
        "read_file",
        "write_file",
        "edit_file",
        "run_command",
        "manage_task",
        "search_web",
        "invoke_subagent",
        "manage_subagents",
        "send_message",
        "run_workflow",
        "ask_question",
        "update_steps",
    ],
    "worker": [
        "read_file",
        "write_file",
        "edit_file",
        "run_command",
        "manage_task",
        "send_message",
    ],
    "read_only_web": [
        "read_file",
        "run_command",
        "search_web",
        "send_message",
    ],
    "read_only": [
        "read_file",
        "run_command",
        "send_message",
    ],
}

CLAUDE_TOOLS = {
    "orchestrator": ["Read", "Write", "Edit", "Bash", "Glob", "Grep", "WebSearch", "Agent"],
    "worker": ["Read", "Write", "Edit", "Bash", "Glob", "Grep"],
    "read_only_web": ["Read", "Bash", "Glob", "Grep", "WebSearch"],
    "read_only": ["Read", "Bash", "Glob", "Grep"],
}


def parse_role(path: Path) -> tuple[str, str, str, str]:
    raw = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    if not match:
        raise ValueError(f"Role file missing YAML frontmatter: {path}")
    fm, body = match.group(1), match.group(2).lstrip("\n")

    def field(key: str) -> str:
        m = re.search(rf"^{key}:\s*(.+)$", fm, re.M)
        if not m:
            raise ValueError(f"Missing frontmatter field '{key}' in {path}")
        return m.group(1).strip()

    return field("name"), field("profile"), field("description"), f"<!-- Bosco {VERSION} -->\n{body}"


def render_claude_agent(name: str, profile: str, description: str, body: str) -> str:
    tools = ", ".join(CLAUDE_TOOLS[profile])
    return (
        "---\n"
        f"name: {name}\n"
        f"description: {description}\n"
        f"tools: {tools}\n"
        "model: inherit\n"
        "---\n\n"
        f"{body}"
    )


def render_antigravity_agent(name: str, profile: str, description: str, body: str) -> str:
    tools_yaml = "\n".join(f"  - {t}" for t in ANTIGRAVITY_TOOLS[profile])
    return (
        "---\n"
        f"name: {name}\n"
        f"description: {description}\n"
        "model: inherit\n"
        "commandExecutionPolicy: sandbox\n"
        "tools:\n"
        f"{tools_yaml}\n"
        "mainAgent: true\n"
        "subagent: true\n"
        "---\n\n"
        f"{body}"
    )


def _toml_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def render_codex_agent(name: str, description: str, body: str) -> str:
    sandbox = 'sandbox_mode = "read-only"\n' if name in ("challenger", "verifier") else ""
    safe_body = body.replace('"""', '\\"\\"\\"')
    return (
        f'name = "{_toml_escape(name)}"\n'
        f'description = "{_toml_escape(description)}"\n'
        f'{sandbox}developer_instructions = """\n{safe_body.rstrip()}\n"""\n'
    )


def generate_repo_agents(check=False):
    roles = [parse_role(p) for p in sorted(ROLES_DIR.glob("*.md"))]
    outputs = {}
    for name, profile, description, body in roles:
        outputs[CLAUDE_AGENTS_DIR / f"{name}.md"] = render_claude_agent(name, profile, description, body)
        outputs[CODEX_AGENTS_DIR / f"{name}.toml"] = render_codex_agent(name, description, body)
    if check:
        actual = set(CLAUDE_AGENTS_DIR.glob("*.md")) | set(CODEX_AGENTS_DIR.glob("*.toml"))
        if len(roles) != 8 or actual != outputs.keys():
            raise SystemExit("Generated agent inventory differs from roles")
    for path, content in outputs.items():
        if check:
            if path.read_text() != content:
                raise SystemExit(f"Stale generated agent: {path}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    return roles


def check_release():
    if not re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}(?:-rc\.[1-9]\d*)?", VERSION):
        raise SystemExit("Expected SemVer release or release candidate")
    for path in MANIFESTS:
        manifest = json.loads((REPO_ROOT / path).read_text())
        if manifest.get("name") != "bosco" or manifest.get("version") != VERSION:
            raise SystemExit(f"Inconsistent plugin identity: {path}")
    for path in (".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json"):
        marketplace = json.loads((REPO_ROOT / path).read_text())
        plugin, = marketplace["plugins"]
        source = plugin["source"]
        if isinstance(source, dict):
            source = source["path"]
        if marketplace["name"] != "bosco" or plugin["name"] != "bosco" or source != "./":
            raise SystemExit(f"Inconsistent marketplace: {path}")
    for path in ("hooks.json", "hooks/hooks.json"):
        hooks = json.loads((REPO_ROOT / path).read_text())
        if "scripts/spec_hook.py" not in next(iter(hooks.values()))["PreToolUse"][0]["hooks"][0]["command"]:
            raise SystemExit(f"Missing spec hook: {path}")
    if f'#BoscoVersion: "{VERSION}"' not in (REPO_ROOT / "schemas/specs.cue").read_text():
        raise SystemExit("Stale schema identity")


def generated_antigravity(*role):
    return render_antigravity_agent(*role).replace("---\n", "---\n# Generated by Bosco.\n", 1)


def _install_symlink(dst: Path, src: Path, previous=None) -> None:
    if dst.is_symlink() and dst.resolve() == src.resolve():
        return
    if previous and dst.is_symlink() and dst.resolve() == previous / src.relative_to(REPO_ROOT):
        with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
            link = Path(tmp) / "new"
            link.symlink_to(src)
            link.replace(dst)
        return
    if dst.is_symlink() or dst.exists():
        raise FileExistsError(f"Refusing to overwrite {dst}; expected a symlink to {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.symlink_to(src)


def install_cli(previous=None):
    for name, script in (("bosco-validate", "validate_specs.py"), ("bosco-doctor", "doctor.py"),
                         ("bosco-commits", "commits.py")):
        target = Path.home() / ".local/bin" / name
        src = REPO_ROOT / "scripts" / script
        _install_symlink(target, src, previous)
        print(f"[cli] Installed {target} -> {src}")


def install_antigravity(roles: list[tuple[str, str, str, str]], previous=None) -> None:
    dst = Path.home() / ".gemini" / "config" / "plugins" / "bosco"
    if dst.is_symlink():
        raise FileExistsError(f"Refusing to install into symlink {dst}")
    dst.mkdir(parents=True, exist_ok=True)

    for item in PLUGIN_LINKS:
        _install_symlink(dst / item, REPO_ROOT / item, previous)

    agents_dst = dst / "agents"
    if agents_dst.is_symlink():
        raise FileExistsError(f"Refusing to install into symlink {agents_dst}")
    agents_dst.mkdir(parents=True, exist_ok=True)

    generated_header = "---\n# Generated by Bosco.\n"
    for name, profile, description, body in roles:
        role_dir = agents_dst / name
        if role_dir.is_symlink():
            raise FileExistsError(f"Refusing to install into symlink {role_dir}")
        role_dir.mkdir(parents=True, exist_ok=True)
        agent = role_dir / "agent.md"
        content = render_antigravity_agent(name, profile, description, body)
        mode = "x"
        if agent.is_symlink() or (agent.exists() and not agent.is_file()):
            raise FileExistsError(f"Refusing to overwrite {agent}")
        if agent.is_file():
            current = agent.read_text(encoding="utf-8")
            if not current.startswith(generated_header) and current != content:
                raise FileExistsError(f"Refusing to overwrite unrecognized agent {agent}")
            mode = "w"
        with agent.open(mode, encoding="utf-8") as file:
            file.write(content.replace("---\n", generated_header, 1))
    print(f"[antigravity] Synced {dst} (symlinks + {len(roles)} generated agents).")


def _run_optional(cmd: list[str], label: str) -> None:
    res = subprocess.run(cmd, capture_output=True, text=True)
    out = (res.stdout + "\n" + res.stderr).strip()
    if res.returncode != 0:
        print(f"[{label}] Command failed ({' '.join(cmd)}):\n{out}", file=sys.stderr)
        raise SystemExit(res.returncode)
    if out:
        for line in out.splitlines():
            print(f"[{label}] {line}")


def install_claude() -> None:
    if shutil.which("claude") is None:
        print("[claude] 'claude' CLI not found on PATH; skipping.")
        return
    _run_optional(["claude", "plugin", "validate", "--strict", str(REPO_ROOT)], "claude-validate")
    _run_optional(["claude", "plugin", "marketplace", "add", str(REPO_ROOT)], "claude-marketplace")
    _run_optional(["claude", "plugin", "install", "bosco@bosco"], "claude-install")


def install_codex(roles: list[tuple[str, str, str, str]], previous=None) -> None:
    codex_agents_dst = Path(os.getenv("CODEX_HOME", Path.home() / ".codex")) / "agents"
    if codex_agents_dst.is_symlink():
        raise FileExistsError(f"Refusing to install into symlink {codex_agents_dst}")
    codex_agents_dst.mkdir(parents=True, exist_ok=True)
    # Codex discovers symlinks but refuses to open them when spawning a role.
    # Check every destination before migrating any existing installation.
    updates = []
    for name, _, _, _ in roles:
        src = CODEX_AGENTS_DIR / f"{name}.toml"
        dst = codex_agents_dst / src.name
        old = previous / src.relative_to(REPO_ROOT) if previous else None
        content = src.read_bytes()
        try:
            original = dst.lstat()
        except FileNotFoundError:
            updates.append((dst, content, None))
            continue
        if dst.is_symlink():
            if (dst.parent / dst.readlink()) not in (src, old):
                raise FileExistsError(f"Refusing to replace unrelated link {dst}")
        elif dst.is_file():
            current = dst.read_bytes()
            if current == content:
                continue
            if not old or old.is_symlink() or not old.is_file() or current != old.read_bytes():
                raise FileExistsError(f"Refusing to overwrite modified or unknown agent {dst}")
        else:
            raise FileExistsError(f"Refusing to overwrite {dst}")
        updates.append((dst, content, original))

    for dst, content, original in updates:
        if original is not None:
            with tempfile.TemporaryDirectory(dir=codex_agents_dst) as tmp:
                agent = Path(tmp) / "new"
                agent.write_bytes(content)
                # Reading a role can itself update its access time.
                latest = dst.lstat()
                if not os.path.samestat(latest, original) or latest.st_mtime_ns != original.st_mtime_ns:
                    raise FileExistsError(f"Agent changed during installation: {dst}")
                agent.replace(dst)
        else:
            with dst.open("xb") as file:
                file.write(content)
    print(f"[codex] Installed {len(roles)} agent files in {codex_agents_dst}")

    if shutil.which("codex") is None:
        print("[codex] 'codex' CLI not found on PATH; skipped plugin marketplace registration.")
        return
    _run_optional(["codex", "plugin", "marketplace", "add", str(REPO_ROOT)], "codex-marketplace")
    _run_optional(["codex", "plugin", "add", "bosco@bosco"], "codex-plugin")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate and install Bosco across harnesses.")
    parser.add_argument("--generate-only", action="store_true", help="Only generate repo agent files from roles/.")
    parser.add_argument("--cli", action="store_true", help="Install ~/.local/bin/bosco-validate.")
    parser.add_argument("--antigravity", action="store_true", help="Install Antigravity plugin.")
    parser.add_argument("--claude", action="store_true", help="Validate and install Claude Code plugin.")
    parser.add_argument("--codex", action="store_true", help="Install Codex plugin and agents.")
    parser.add_argument("--check", action="store_true", help="Check manifests and generated files without writing.")
    parser.add_argument("--replace-from", type=Path, help="Replace matching links and unchanged Codex roles from this prior Bosco checkout.")
    args = parser.parse_args(argv)
    previous = args.replace_from.resolve() if args.replace_from else None
    if previous and not (previous / "scripts/validate_specs.py").is_file():
        parser.error("Expected a prior Bosco checkout")
    check_release()

    roles = generate_repo_agents(args.check)
    if args.generate_only or args.check:
        return 0

    explicit = any((args.cli, args.antigravity, args.claude, args.codex))
    try:
        if not explicit or args.cli:
            install_cli(previous)
        if not explicit or args.antigravity:
            install_antigravity(roles, previous)
        if not explicit or args.claude:
            install_claude()
        if not explicit or args.codex:
            install_codex(roles, previous)
    except FileExistsError as exc:
        parser.exit(1, f"Installation stopped: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
