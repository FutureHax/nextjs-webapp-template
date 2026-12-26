"""Shared stdin/stdout helpers for Cursor command hooks."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any


def read_payload() -> dict[str, Any]:
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=True))
    sys.stdout.write("\n")


def allow(**extra: Any) -> int:
    emit({"permission": "allow", **extra})
    return 0


def deny(user_message: str, agent_message: str | None = None) -> int:
    payload: dict[str, Any] = {
        "permission": "deny",
        "user_message": user_message,
    }
    if agent_message:
        payload["agent_message"] = agent_message
    emit(payload)
    return 0


def ask(user_message: str, agent_message: str | None = None) -> int:
    payload: dict[str, Any] = {
        "permission": "ask",
        "user_message": user_message,
    }
    if agent_message:
        payload["agent_message"] = agent_message
    emit(payload)
    return 0


def first_path(payload: dict[str, Any]) -> Path | None:
    tool_input = payload.get("tool_input")
    candidates: list[Any] = [
        payload.get("file_path"),
        payload.get("filePath"),
        payload.get("path"),
    ]
    if isinstance(tool_input, dict):
        candidates.extend(
            [
                tool_input.get("path"),
                tool_input.get("file_path"),
                tool_input.get("filePath"),
                tool_input.get("target_notebook"),
            ]
        )
    elif isinstance(tool_input, str) and tool_input.strip().startswith("{"):
        try:
            parsed = json.loads(tool_input)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            candidates.extend(
                [
                    parsed.get("path"),
                    parsed.get("file_path"),
                    parsed.get("filePath"),
                    parsed.get("target_notebook"),
                ]
            )
    for value in candidates:
        if isinstance(value, str) and value.strip():
            return Path(value)
    return None


def base_dir(payload: dict[str, Any]) -> Path:
    for key in ("cwd", "workspace_root"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return Path(value)
    roots = payload.get("workspace_roots")
    if isinstance(roots, list) and roots and isinstance(roots[0], str) and roots[0].strip():
        return Path(roots[0])
    return Path.cwd()


def path_variants(path: Path, payload: dict[str, Any]) -> list[Path]:
    """The path as given, its absolute form as written, and that form with symlinks followed.

    A relative path is placed under the payload's working directory, so checks
    that look at parent directories or at files on disk see where the path sits
    in the project (the logical location) and where it really lands. A relative
    path and the same path written absolute are then judged alike.
    """
    variants = [path]
    try:
        absolute = path if path.is_absolute() else base_dir(payload) / path
        logical = Path(os.path.normpath(absolute))
        resolved = Path(os.path.realpath(absolute))
    except (OSError, ValueError):
        return variants
    for variant in (logical, resolved):
        if variant not in variants:
            variants.append(variant)
    return variants


def workspace_parts(path: Path, payload: dict[str, Any]) -> list[str]:
    """Lower-cased components of the path below the project root.

    The project root is the nearest ancestor that holds `.git`, so folders
    above the checkout are left out (a checkout under a directory named
    `packs` is not a pack) while folders inside it always count, even when the
    working directory is deep inside the project. With no `.git` above the
    path, the payload's working directory is the boundary.
    """
    if path.is_absolute():
        try:
            git_root = next((parent for parent in path.parents if (parent / ".git").exists()), None)
            if git_root is not None:
                roots = [git_root]
            else:
                # The path may spell the working directory as written or with symlinks
                # followed (`path_variants` yields both), so either spelling is the boundary.
                base = base_dir(payload)
                roots = [Path(os.path.realpath(base)), Path(os.path.abspath(base))]
        except (OSError, ValueError):
            roots = []
        for root in roots:
            try:
                return [part.lower() for part in path.relative_to(root).parts]
            except ValueError:
                continue
    return [part.lower() for part in path.parts]


PATCH_TARGET = re.compile(
    r"^(?:\*\*\* (?:Add|Update|Delete) File: |\*\*\* Move to: |\+\+\+ |--- "
    r"|rename from |rename to |copy from |copy to )(.+?)\s*$",
    re.MULTILINE,
)
PATCH_PAIR = re.compile(r"^(?:diff --git (.+)|Binary files (.+) differ)\s*$", re.MULTILINE)
PATCH_KEYS = ("command", "patch", "input", "content", "diff")


def patch_bodies(payload: dict[str, Any]) -> list[str]:
    tool_input = payload.get("tool_input")
    bodies: list[str] = []
    if isinstance(tool_input, str):
        bodies.append(tool_input)
        if tool_input.strip().startswith("{"):
            try:
                tool_input = json.loads(tool_input)
            except json.JSONDecodeError:
                tool_input = None
    if isinstance(tool_input, dict):
        for key in PATCH_KEYS:
            value = tool_input.get(key)
            if isinstance(value, str):
                bodies.append(value)
            elif isinstance(value, list):
                bodies.extend(item for item in value if isinstance(item, str))
    return bodies


PATCH_REMOVAL = re.compile(
    r"^(?:\*\*\* Delete File: |\*\*\* Move to: |deleted file mode |rename from |\+\+\+ /dev/null)",
    re.MULTILINE,
)


def patch_removes(payload: dict[str, Any]) -> bool:
    """True when a patch body deletes, moves or renames a file.

    The patch is not split by file: every path it names is then treated as one
    that may go away.
    """
    return any(PATCH_REMOVAL.search(body) for body in patch_bodies(payload))


def patch_paths(payload: dict[str, Any]) -> list[Path]:
    """Files named by a patch body: `*** Update File:` and unified diff headers."""
    found: list[Path] = []

    def add(raw: str, strip_prefix: bool) -> None:
        target = raw.split("\t", 1)[0].strip()
        if len(target) >= 2 and target[0] == target[-1] == '"':
            # git quotes paths with unusual characters
            target = target[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        if target in {"", "/dev/null"}:
            return
        if strip_prefix and target[:2] in {"a/", "b/"}:
            target = target[2:]
        found.append(Path(target))

    for body in patch_bodies(payload):
        for match in PATCH_TARGET.finditer(body):
            add(match.group(1), match.group(0).startswith(("+++ ", "--- ")))
        for match in PATCH_PAIR.finditer(body):
            for candidate in pair_candidates(match.group(1), " ") + pair_candidates(match.group(2), " and "):
                add(candidate, True)
    return found


def pair_candidates(pair: str | None, joiner: str) -> list[str]:
    """Both paths of `a/x b/y`. Unquoted paths may contain spaces, so every split is tried."""
    if not pair:
        return []
    candidates: list[str] = []
    start = 0
    while True:
        index = pair.find(joiner, start)
        if index < 0:
            break
        candidates.extend([pair[:index], pair[index + len(joiner) :]])
        start = index + 1
    return candidates
