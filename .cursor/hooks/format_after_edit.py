#!/usr/bin/env python3
"""Run Prettier on edited files when the project already has it."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from hooklib import first_path, read_payload

EXTENSIONS = {
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".mjs",
    ".cjs",
    ".json",
    ".css",
    ".md",
    ".yml",
    ".yaml",
    ".html",
}

SKIP_PARTS = {
    "node_modules",
    ".git",
    "dist",
    "build",
    ".next",
    "coverage",
    "foundry_vtt",
}


def prettier_cmd(file_path: Path) -> list[str] | None:
    for parent in [file_path.parent, *file_path.parents]:
        local = parent / "node_modules" / ".bin" / "prettier"
        if local.is_file():
            return [str(local), "--write", str(file_path)]
        if parent == parent.parent:
            break
    binary = shutil.which("prettier")
    if binary:
        return [binary, "--write", str(file_path)]
    return None


def project_parts(file_path: Path) -> tuple[str, ...]:
    """Path components below the project root (the nearest ancestor with .git)."""
    absolute = file_path if file_path.is_absolute() else Path.cwd() / file_path
    for parent in absolute.parents:
        if (parent / ".git").exists():
            return absolute.relative_to(parent).parts
    return absolute.parts


def main() -> int:
    try:
        payload = read_payload()
        path = first_path(payload)
        if path is None or not path.is_file():
            return 0
        if path.suffix.lower() not in EXTENSIONS:
            return 0
        if any(part in SKIP_PARTS for part in project_parts(path)):
            return 0
        cmd = prettier_cmd(path)
        if not cmd:
            return 0
        subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            timeout=15,
        )
        return 0
    except Exception:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
