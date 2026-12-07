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
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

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

    return field("name"), field("profile"), field("description"), body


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
    safe_body = body.replace('"""', '\\"\\"\\"')
    return (
        f'name = "{_toml_escape(name)}"\n'
        f'description = "{_toml_escape(description)}"\n'
        f'developer_instructions = """\n{safe_body.rstrip()}\n"""\n'
    )


def generate_repo_agents() -> list[tuple[str, str, str, str]]:
    roles = [parse_role(p) for p in sorted(ROLES_DIR.glob("*.md"))]
    CLAUDE_AGENTS_DIR.mkdir(parents=True, exist_ok=True)
    CODEX_AGENTS_DIR.mkdir(parents=True, exist_ok=True)

    for name, profile, description, body in roles:
        (CLAUDE_AGENTS_DIR / f"{name}.md").write_text(
            render_claude_agent(name, profile, description, body),
            encoding="utf-8",
        )
        (CODEX_AGENTS_DIR / f"{name}.toml").write_text(
            render_codex_agent(name, description, body),
            encoding="utf-8",
        )
    print(f"[generate] Generated {len(roles)} Claude agents (agents/*.md) and Codex agents (codex/agents/*.toml).")
    return roles


def _install_symlink(dst: Path, src: Path) -> None:
    if dst.is_symlink() and dst.resolve() == src.resolve():
        return
    if dst.is_symlink() or dst.exists():
        raise FileExistsError(f"Refusing to overwrite {dst}; expected a symlink to {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.symlink_to(src)


def install_cli() -> None:
    target = Path.home() / ".local" / "bin" / "bosco-validate"
    src = REPO_ROOT / "scripts" / "validate_specs.py"
    _install_symlink(target, src)
    os.chmod(src, 0o755)
    print(f"[cli] Installed {target} -> {src}")


def install_antigravity(roles: list[tuple[str, str, str, str]]) -> None:
    dst = Path.home() / ".gemini" / "config" / "plugins" / "bosco"
    if dst.is_symlink():
        raise FileExistsError(f"Refusing to install into symlink {dst}")
    dst.mkdir(parents=True, exist_ok=True)

    for item in ("plugin.json", "hooks.json", "schemas", "references", "scripts", "skills"):
        _install_symlink(dst / item, REPO_ROOT / item)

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


def install_codex(roles: list[tuple[str, str, str, str]]) -> None:
    codex_agents_dst = Path.home() / ".codex" / "agents"
    codex_agents_dst.mkdir(parents=True, exist_ok=True)
    for name, _, _, _ in roles:
        _install_symlink(codex_agents_dst / f"{name}.toml", CODEX_AGENTS_DIR / f"{name}.toml")
    print(f"[codex] Linked {len(roles)} agents into {codex_agents_dst}")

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
    args = parser.parse_args(argv)

    roles = generate_repo_agents()
    if args.generate_only:
        return 0

    explicit = any((args.cli, args.antigravity, args.claude, args.codex))
    try:
        if not explicit or args.cli:
            install_cli()
        if not explicit or args.antigravity:
            install_antigravity(roles)
        if not explicit or args.claude:
            install_claude()
        if not explicit or args.codex:
            install_codex(roles)
    except FileExistsError as exc:
        parser.exit(1, f"Installation stopped: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
