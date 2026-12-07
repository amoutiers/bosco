#!/usr/bin/env python3
"""Universal PreToolUse hook for Bosco (CUE edition).

Supports both:
  - Antigravity: payload with `toolCall` (`write_file`, `edit_file`)
  - Claude Code: payload with `tool_name` (`Write`, `Edit`, `MultiEdit`) and `tool_input`

Intercepts writes/edits to *.<type>.cue specs ONLY when the target repository
uses Bosco (has `.agents/bosco.policy.cue`) or is bootstrapping `.agents/bosco.policy.cue`.
Passes all other files and non-Bosco repositories through immediately.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from validate_specs import detect_spec_type, find_repo_root, validate_spec_content


def allow(harness: str) -> int:
    if harness == "claude":
        print(json.dumps({}))
    else:
        print(json.dumps({"decision": "allow"}))
    return 0


def deny(harness: str, reason: str) -> int:
    if harness == "claude":
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": reason,
                    }
                }
            )
        )
    else:
        print(json.dumps({"decision": "deny", "reason": reason}))
    return 0


def _apply_edit(existing: str, old: str, new: str, replace_all: bool) -> str | None:
    if not old or old not in existing:
        return None
    if replace_all:
        return existing.replace(old, new)
    return existing.replace(old, new, 1)


def _extract_request(
    payload: dict[str, Any],
) -> tuple[str, Path | None, str | None, Path | None]:
    """Return (harness, spec_path, candidate_content, repo_root)."""
    # Antigravity payload
    if "toolCall" in payload:
        harness = "antigravity"
        tool_call = payload.get("toolCall") or {}
        tool_name = tool_call.get("name", "")
        args = tool_call.get("args") or {}
        path_str = args.get("Path") or args.get("path")
        if not path_str or tool_name not in ("write_file", "edit_file"):
            return harness, None, None, None

        spec_path = Path(path_str)
        repo_root = find_repo_root(spec_path)
        if repo_root is None:
            resolved_path = spec_path.resolve()
            workspaces = [Path(p).resolve() for p in (payload.get("workspacePaths") or [])]
            repo_root = max(
                (root for root in workspaces if resolved_path.is_relative_to(root)),
                key=lambda root: len(root.parts),
                default=None,
            )

        if tool_name == "write_file":
            content = args.get("Content", "")
            if args.get("Append") and spec_path.exists():
                content = spec_path.read_text(encoding="utf-8") + content
            return harness, spec_path, content, repo_root

        # edit_file replaces every occurrence of Target
        if not spec_path.exists():
            return harness, spec_path, None, repo_root
        existing = spec_path.read_text(encoding="utf-8")
        target = args.get("Target", "")
        replacement = args.get("Replacement", "")
        content = _apply_edit(existing, target, replacement, replace_all=True)
        return harness, spec_path, content, repo_root

    # Claude Code payload
    if "tool_name" in payload:
        harness = "claude"
        tool_name = payload.get("tool_name", "")
        tool_input = payload.get("tool_input") or {}
        path_str = tool_input.get("file_path") or tool_input.get("path")
        if not path_str or tool_name not in ("Write", "Edit", "MultiEdit"):
            return harness, None, None, None

        spec_path = Path(path_str)
        cwd = payload.get("cwd")
        repo_root = find_repo_root(spec_path) or (find_repo_root(Path(cwd)) if cwd else None)
        if repo_root is None and cwd:
            repo_root = Path(cwd)

        if tool_name == "Write":
            return harness, spec_path, tool_input.get("content", ""), repo_root

        if not spec_path.exists():
            return harness, spec_path, None, repo_root
        content = spec_path.read_text(encoding="utf-8")

        if tool_name == "Edit":
            updated = _apply_edit(
                content,
                tool_input.get("old_string", ""),
                tool_input.get("new_string", ""),
                replace_all=bool(tool_input.get("replace_all", False)),
            )
            return harness, spec_path, updated, repo_root

        # MultiEdit
        edits = tool_input.get("edits") or []
        if not isinstance(edits, list) or not edits:
            return harness, spec_path, None, repo_root
        for edit in edits:
            if not isinstance(edit, dict):
                return harness, spec_path, None, repo_root
            updated = _apply_edit(
                content,
                edit.get("old_string", ""),
                edit.get("new_string", ""),
                replace_all=bool(edit.get("replace_all", False)),
            )
            if updated is None:
                return harness, spec_path, None, repo_root
            content = updated
        return harness, spec_path, content, repo_root

    return "antigravity", None, None, None


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        return allow("antigravity")

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return allow("antigravity")

    harness, spec_path, content, repo_root = _extract_request(payload)
    if spec_path is None or detect_spec_type(spec_path) is None:
        return allow(harness)

    is_bosco_policy = spec_path.name == "bosco.policy.cue" and spec_path.parent.name == ".agents"
    has_bosco_policy = repo_root is not None and (repo_root / ".agents" / "bosco.policy.cue").exists()
    if not is_bosco_policy and not has_bosco_policy:
        return allow(harness)

    if content is None:
        return allow(harness)

    errors, _ = validate_spec_content(
        spec_path,
        content,
        repo_root=repo_root,
        strict=False,
    )
    if not errors:
        return allow(harness)

    bullet_list = "\n".join(f"- {e}" for e in errors)
    return deny(
        harness,
        f"CUE spec validation failed for {spec_path.name}. Fix these errors before writing:\n{bullet_list}",
    )


if __name__ == "__main__":
    sys.exit(main())
