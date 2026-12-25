#!/usr/bin/env python3
"""Deny reads of secret-bearing files before they enter model context."""

from __future__ import annotations

from pathlib import Path

from hooklib import allow, deny, first_path, path_variants, read_payload

SENSITIVE_NAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    ".env.test",
    "credentials.json",
    "google-services.json",
    "googleservice-info.plist",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
}

SENSITIVE_SUFFIXES = {".pem", ".p12", ".pfx", ".key"}

ALLOWED_ENV_NAMES = {
    ".env.example",
    ".env.sample",
    ".env.template",
    ".env.example.local",
}


def is_sensitive(path: Path) -> bool:
    lower = path.name.lower()
    if lower in ALLOWED_ENV_NAMES:
        return False
    if lower in SENSITIVE_NAMES:
        return True
    if lower.startswith(".env.") or lower == ".env":
        return True
    if path.suffix.lower() in SENSITIVE_SUFFIXES:
        return True
    if "service-account" in lower and path.suffix.lower() == ".json":
        return True
    return False


def attachment_paths(payload: dict) -> list[Path]:
    found: list[Path] = []
    attachments = payload.get("attachments")
    if not isinstance(attachments, list):
        return found
    for item in attachments:
        if not isinstance(item, dict):
            continue
        value = item.get("file_path") or item.get("path")
        if isinstance(value, str) and value.strip():
            found.append(Path(value))
    return found


def main() -> int:
    payload = read_payload()
    paths = [p for p in [first_path(payload), *attachment_paths(payload)] if p]
    for path in paths:
        if any(is_sensitive(variant) for variant in path_variants(path, payload)):
            return deny(
                f"Blocked read of sensitive file: {path}",
                "Do not load secrets into context. Use env vars or a secrets manager.",
            )
    return allow()


if __name__ == "__main__":
    raise SystemExit(main())
