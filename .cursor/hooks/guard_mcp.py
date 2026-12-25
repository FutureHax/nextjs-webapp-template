#!/usr/bin/env python3
"""Ask before paid or live MCP writes (Lemon Squeezy, Meshy, Instagram)."""

from __future__ import annotations

import json

from hooklib import allow, ask, read_payload

WRITE_PROXY = {"call_tool_write", "call_tool_destructive"}

LIVE_NAME_MARKERS = (
    "ls_promote_to_live",
    "publish_image",
    "instagram",
    "meshy_",
    "meshy:",
)

READISH_MESHY = (
    "get_task",
    "meshy_get",
    "list_",
    "search",
    "status",
)


def blob(payload: dict) -> str:
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        text = json.dumps(tool_input, default=str)
    else:
        text = str(tool_input or "")
    parts = [
        str(payload.get("tool_name") or ""),
        str(payload.get("mcp_server_name") or ""),
        text,
    ]
    return " ".join(parts).lower()


def parsed_input(payload: dict) -> dict:
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        return tool_input
    if isinstance(tool_input, str) and tool_input.strip().startswith("{"):
        try:
            data = json.loads(tool_input)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}
    return {}


def is_dry_run_false(data: dict) -> bool:
    args = data.get("args")
    if not isinstance(args, dict):
        args = data
    value = args.get("dry_run")
    return value is False or value == "false" or value == 0


def main() -> int:
    payload = read_payload()
    name = str(payload.get("tool_name") or "").strip()
    server = str(payload.get("mcp_server_name") or "").lower()
    haystack = blob(payload)
    data = parsed_input(payload)
    inner_name = str(data.get("name") or "")

    if name in WRITE_PROXY and (
        "call_tool_destructive" in name or any(m in haystack for m in LIVE_NAME_MARKERS)
    ):
        if name == "call_tool_write" and any(m in inner_name.lower() for m in READISH_MESHY):
            return allow()
        if "ls_promote_to_live" in haystack or is_dry_run_false(data):
            return ask(
                f"Approve live/paid MCP write: {name} {inner_name}",
                "A beforeMCPExecution hook requires user approval for this write.",
            )
        if any(m in haystack for m in ("publish_image", "instagram", "meshy")):
            return ask(
                f"Approve Instagram/Meshy MCP call: {name} {inner_name}",
                "This MCP call can publish or spend credits. Wait for approval.",
            )
        if name == "call_tool_destructive":
            return ask(
                f"Approve destructive MCP call: {name} {inner_name}",
                "call_tool_destructive requires user approval.",
            )

    if server in {"lemonsqueezy", "meshy", "instagram"} or name.lower().startswith(
        ("ls_", "meshy_", "instagram")
    ):
        if any(m in name.lower() for m in READISH_MESHY) or name.lower().startswith(
            ("ls_get", "ls_list", "ls_search")
        ):
            return allow()
        if is_dry_run_false(data) or "promote_to_live" in name.lower() or "publish" in name.lower():
            return ask(
                f"Approve MCP write on {server or name}: {name}",
                "A beforeMCPExecution hook requires user approval for this call.",
            )

    return allow()


if __name__ == "__main__":
    raise SystemExit(main())
