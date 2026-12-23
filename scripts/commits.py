#!/usr/bin/env python3
"""Project-owned Conventional Commits policy, validation and release preview."""
import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

FILE = ".agents/bosco.commits.json"
LEVELS = ("none", "patch", "minor", "major")
NAME = r"[a-z][a-z0-9-]*"
SCOPE = r"[A-Za-z0-9_][A-Za-z0-9_./-]*"
HEADER = re.compile(rf"({NAME})(?:\(({SCOPE})\))?(!)?: (\S.*)")
VERSION = re.compile(r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


def load(root):
    path = root / FILE
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Expected a local file: {FILE}")
    policy = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(policy, dict) or set(policy) - {"types", "scopes", "require_scope", "pre_major"}:
        raise ValueError(f"Invalid fields in {FILE}")
    types, scopes = policy.get("types"), policy.get("scopes", [])
    if (not isinstance(types, dict) or not types
            or any(not re.fullmatch(NAME, t) or v not in LEVELS for t, v in types.items())
            or not isinstance(scopes, list)
            or any(not isinstance(s, str) or not re.fullmatch(SCOPE, s) for s in scopes)
            or any(type(policy.get(k, False)) is not bool for k in ("require_scope", "pre_major"))):
        raise ValueError(f"Invalid commit policy in {FILE}")
    return policy


def parse(message, policy):
    title = message.partition("\n")[0]
    match = HEADER.fullmatch(title)
    if (not match or match[1] not in policy["types"]
            or (not match[2] and policy.get("require_scope"))
            or (match[2] and policy.get("scopes") and match[2] not in policy["scopes"])):
        raise ValueError(f"Expected type(scope): description under {FILE}, got {title!r}")
    breaking = re.search(r"^BREAKING[ -]CHANGE: (\S.*)$", message, re.M)
    return ("major" if match[3] or breaking else policy["types"][match[1]],
            title, breaking[1] if breaking else "")


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args], text=True, encoding="utf-8").rstrip("\n")


def revision(root, ref):
    return git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")


def check(root, policy, base, head):
    args = [revision(root, head)]
    if base:
        args.append("^" + revision(root, base))
    records = git(root, "log", "--reverse", "--format=%H%x00%B", "-z", *args, "--")
    fields = records.removesuffix("\0").split("\0") if records else []
    result = []
    for sha, message in zip(fields[::2], fields[1::2]):
        try:
            result.append(parse(message, policy))
        except ValueError as exc:
            raise ValueError(f"{sha[:10]}: {exc}") from exc
    return result


def latest(root):
    tags = [t for t in git(root, "tag", "--list", "v[0-9]*").splitlines() if VERSION.fullmatch(t)]
    if not tags:
        raise ValueError("No stable release tag found")
    # A message-only rewrite preserves the tree and the author timestamp.
    # Require a unique match and prefer an exact ancestor over its equivalent.
    history = {}
    for line in git(root, "log", "--format=%H %T %at", "HEAD").splitlines():
        sha, key = line.split(" ", 1)
        history.setdefault(key, []).append(sha)
    for tag in sorted(tags, key=lambda t: tuple(map(int, VERSION.fullmatch(t).groups())), reverse=True):
        sha, key = git(root, "show", "-s", "--format=%H %T %at", tag + "^{commit}").split(" ", 1)
        candidates = history.get(key, [])
        if sha in candidates:
            return tag, sha
        if len(candidates) == 1:
            return tag, candidates[0]
        if candidates:
            raise ValueError(f"Ambiguous rewritten release {tag}. Specify --tag and --base")
    raise ValueError("No stable release in this history")


def release(root, policy, base, tag):
    if not tag:
        tag, base = latest(root)
    match = VERSION.fullmatch(tag)
    if not match:
        raise ValueError("Expected a stable version tag vX.Y.Z")
    if base and git(root, "rev-parse", revision(root, base) + "^{tree}") != git(root, "rev-parse", tag + "^{tree}"):
        raise ValueError("Base tree differs from the release tag")
    base = revision(root, base or tag)
    git(root, "merge-base", "--is-ancestor", base, "HEAD")
    rows = check(root, policy, base, "HEAD")
    level = max((LEVELS.index(row[0]) for row in rows), default=0)
    if not level:
        return "No release"
    version = list(map(int, match.groups()))
    if level == 3 and not version[0] and policy.get("pre_major"):
        level = 2
    index = len(version) - level
    version[index] += 1
    version[index + 1:] = [0] * (level - 1)
    lines = ["## " + ".".join(map(str, version))]
    for kind in reversed(LEVELS):
        entries = [f"- {title}" + (f" ({note})" if note else "")
                   for bump, title, note in rows if bump == kind]
        if entries:
            lines.extend(["", "### " + ("Other" if kind == "none" else kind.title()), "", *entries])
    return "\n".join(lines)


def install(root):
    if git(root, "rev-parse", "--absolute-git-dir") != str((root / ".git").resolve()):
        raise ValueError("Install only from the primary checkout to avoid changing shared hooks")
    hook = Path(git(root, "rev-parse", "--path-format=absolute", "--git-path", "hooks/commit-msg"))
    if hook != root / ".git/hooks/commit-msg" or hook.parent.is_symlink():
        raise ValueError("Custom hooks path: integrate the message command into your existing hook")
    command = shlex.join([sys.executable, "-B", str(Path(__file__).resolve()), "message"])
    content = f'#!/bin/sh\nexec {command} "$1"\n'
    hook.parent.mkdir(exist_ok=True)
    if hook.is_symlink() or hook.exists():
        if hook.is_symlink() or hook.read_text() != content:
            raise ValueError(f"Refusing to overwrite {hook}")
    else:
        with hook.open("x") as stream:
            stream.write(content)
    hook.chmod(0o755)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("install-hook")
    commands.add_parser("message").add_argument("path", type=Path)
    history = commands.add_parser("check")
    history.add_argument("--base")
    history.add_argument("--head", default="HEAD")
    preview = commands.add_parser("release")
    preview.add_argument("--base")
    preview.add_argument("--tag")
    args = parser.parse_args()
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel"))
    policy = load(root)
    if not policy:
        raise ValueError(f"Missing {FILE}")
    if args.action == "message":
        parse(args.path.read_text(encoding="utf-8"), policy)
    elif args.action == "check":
        print(f"{len(check(root, policy, args.base, args.head))} valid commits")
    elif args.action == "install-hook":
        install(root)
    else:
        print(release(root, policy, args.base, args.tag or args.base))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
