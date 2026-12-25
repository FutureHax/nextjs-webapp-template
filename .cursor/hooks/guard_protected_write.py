#!/usr/bin/env python3
"""Deny writes to secrets, Foundry pack databases, and other protected paths."""

from __future__ import annotations

from pathlib import Path

from hooklib import allow, deny, first_path, read_payload

WRITE_TOOLS = {
    "write",
    "strreplace",
    "delete",
    "tabwrite",
    "editnotebook",
    "applypatch",
}

ALLOWED_ENV_NAMES = {
    ".env.example",
    ".env.sample",
    ".env.template",
    ".env.example.local",
}


def tool_name(payload: dict) -> str:
    raw = payload.get("tool_name") or payload.get("tool") or ""
    return str(raw).strip()


def is_write_tool(name: str) -> bool:
    compact = name.replace(" ", "").replace("_", "").lower()
    return compact in WRITE_TOOLS or compact.endswith("write")


def is_protected(path: Path) -> str | None:
    name = path.name
    lower = name.lower()
    parts = [p.lower() for p in path.parts]

    if lower in ALLOWED_ENV_NAMES:
        return None
    if name == ".env" or name.startswith(".env."):
        return "environment file"
    if path.suffix.lower() in {".pem", ".p12", ".pfx", ".key"}:
        return "key material"
    if lower in {"credentials.json", "google-services.json"}:
        return "credentials file"
    if "service-account" in lower and path.suffix.lower() == ".json":
        return "service account key"
    if path.suffix.lower() == ".db" and "packs" in parts and "_source" not in parts:
        return "Foundry LevelDB pack (.db). Edit packs/_source instead"
    return None


def main() -> int:
    payload = read_payload()
    name = tool_name(payload)
    if name and not is_write_tool(name):
        return allow()
    path = first_path(payload)
    if path is None:
        return allow()
    reason = is_protected(path)
    if reason:
        return deny(
            f"Blocked write to protected path ({reason}): {path}",
            f"A preToolUse hook blocked this write ({reason}). Use a non-secret path, or Foundry packs/_source.",
        )
    return allow()


if __name__ == "__main__":
    raise SystemExit(main())
