"""Shared stdin/stdout helpers for Cursor command hooks."""

from __future__ import annotations

import json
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
