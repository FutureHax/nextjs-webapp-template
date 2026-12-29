#!/usr/bin/env python3
"""Deny writes to secrets, Foundry pack databases, and other protected paths."""

from __future__ import annotations

from pathlib import Path

from hooklib import (
    allow,
    deny,
    first_path,
    patch_paths,
    patch_removes,
    path_variants,
    read_payload,
    workspace_parts,
)

WRITE_TOOLS = {
    "write",
    "strreplace",
    "delete",
    "tabwrite",
    "editnotebook",
    "applypatch",
}

LEVELDB_NAMES = {"current", "lock", "log", "log.old"}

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


def is_protected(path: Path, parts: list[str]) -> str | None:
    lower = path.name.lower()

    if lower in ALLOWED_ENV_NAMES:
        return None
    if lower == ".env" or lower.startswith(".env."):
        return "environment file"
    if path.suffix.lower() in {".pem", ".p12", ".pfx", ".key"}:
        return "key material"
    if lower in {"credentials.json", "google-services.json"}:
        return "credentials file"
    if "service-account" in lower and path.suffix.lower() == ".json":
        return "service account key"
    if "packs" in parts and "_source" not in parts and (is_leveldb_file(path) or is_pack_dir(path, parts)):
        return "Foundry LevelDB pack. Edit packs/_source instead"
    return None


def is_pack_dir(path: Path, parts: list[str]) -> bool:
    """`packs/<name>` itself: a compiled pack is a directory of a Foundry package's `packs`.

    A name with no extension is taken for a pack. A name with one, such as
    `items.v2`, is a pack when it is a directory on disk; `packs/README.md`
    stays an ordinary file. Only an absolute path is looked up on disk: a
    relative one would be read from the hook's own working directory, and
    `path_variants` also yields its absolute forms.
    """
    if path.parent.name.lower() != "packs" or path.name.lower() == "_source":
        return False
    if not is_foundry_packs(path.parent, parts):
        return False
    return path.suffix == "" or (path.is_absolute() and path.is_dir())


FOUNDRY_MANIFESTS = ("module.json", "system.json", "world.json")


def is_foundry_packs(packs_dir: Path, parts: list[str]) -> bool:
    """A `packs` directory that belongs to a Foundry package, not just any folder of that name."""
    if "foundry_vtt" in parts:
        return True
    # A relative path would be looked up from the hook's own working directory, not the
    # payload's. `path_variants` also yields its absolute forms, as written and with
    # symlinks followed, and those are checked.
    if not packs_dir.is_absolute():
        return False
    return any((packs_dir.parent / manifest).is_file() for manifest in FOUNDRY_MANIFESTS)


def is_pack_container(path: Path, parts: list[str]) -> bool:
    """Deleting a Foundry `packs` directory, or anything directly inside it, removes compiled packs."""
    if path.name.lower() == "packs":
        return is_foundry_packs(path, parts)
    if path.parent.name.lower() == "packs" and path.name.lower() != "_source":
        return is_foundry_packs(path.parent, parts)
    return False


def is_delete_tool(name: str) -> bool:
    return "delete" in name.lower() or "remove" in name.lower()


def is_leveldb_file(path: Path) -> bool:
    name = path.name.lower()
    suffix = path.suffix.lower()
    if suffix in {".db", ".ldb"}:
        return True
    if name in LEVELDB_NAMES or name.startswith("manifest-"):
        return True
    return suffix == ".log" and path.stem.isdigit()


def is_patch_tool(name: str) -> bool:
    return "patch" in name.replace(" ", "").replace("_", "").lower()


def main() -> int:
    payload = read_payload()
    name = tool_name(payload)
    if name and not is_write_tool(name):
        return allow()
    targets = [p for p in [first_path(payload)] if p]
    # A patch can delete, move or rename a file as well as write one.
    removes = is_delete_tool(name) or (is_patch_tool(name) and patch_removes(payload))
    if is_patch_tool(name):
        targets.extend(patch_paths(payload))
        if not targets:
            # `ask` is not reliably enforced for preToolUse, so refuse.
            return deny(
                "Blocked a patch whose target could not be determined",
                "A preToolUse hook could not find which files this patch writes. Use an edit tool that names the file.",
            )
    for target in targets:
        for path in path_variants(target, payload):
            parts = workspace_parts(path, payload)
            reason = is_protected(path, parts)
            if not reason and removes and is_pack_container(path, parts):
                reason = "Foundry packs directory. Edit packs/_source instead"
            if reason:
                return deny(
                    f"Blocked write to protected path ({reason}): {target}",
                    f"A preToolUse hook blocked this write ({reason}). Use a non-secret path, or Foundry packs/_source.",
                )
    return allow()


if __name__ == "__main__":
    raise SystemExit(main())
