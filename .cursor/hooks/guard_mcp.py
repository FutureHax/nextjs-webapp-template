#!/usr/bin/env python3
"""Ask before paid or live MCP writes (Lemon Squeezy, Meshy, Instagram)."""

from __future__ import annotations

import json
import re

from hooklib import allow, ask, read_payload

WRITE_PROXY = {"call_tool_write", "call_tool_destructive"}

# Matched anywhere in a server or tool name, so `instagram-api` and `meshy-mcp` count.
PAID_MARKERS = ("lemonsqueezy", "lemon-squeezy", "lemon_squeezy", "meshy", "instagram")
LEMON_MARKERS = ("lemonsqueezy", "lemon-squeezy", "lemon_squeezy")

# Words that carry no meaning about what a tool does.
SERVER_WORDS = {"ls", "lemonsqueezy", "lemon", "squeezy", "meshy", "instagram", "ig", "mcp", "api"}

# A tool is read-only when its name starts with one of these verbs...
READ_VERBS = {
    "get",
    "list",
    "search",
    "status",
    "describe",
    "read",
    "retrieve",
    "show",
    "find",
    "lookup",
    "view",
    "count",
    "balance",
}
# ...and names nothing that changes, spends or publishes.
WRITE_WORDS = {
    "create",
    "update",
    "delete",
    "remove",
    "set",
    "add",
    "edit",
    "patch",
    "put",
    "post",
    "publish",
    "send",
    "upload",
    "refund",
    "cancel",
    "pause",
    "resume",
    "promote",
    "generate",
    "refine",
    "remesh",
    "retexture",
    "rig",
    "animate",
    "retry",
    "reply",
    "comment",
    "archive",
    "activate",
    "deactivate",
}


def words(tool: str) -> list[str]:
    return [word for word in re.split(r"[^a-z0-9]+", tool.lower()) if word]


def is_read_only(tool: str) -> bool:
    """True for names such as ls_get_order, not for update_status or list_and_delete."""
    meaningful = [word for word in words(tool) if word not in SERVER_WORDS]
    if not meaningful or meaningful[0] not in READ_VERBS:
        return False
    return not any(word in WRITE_WORDS for word in meaningful)


def blob(payload: dict) -> str:
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        text = json.dumps(tool_input, default=str)
    else:
        text = str(tool_input or "")
    return text.lower()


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


def as_object(value: object) -> dict | None:
    """A JSON object given as a dict or as text. None when it is anything else."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    return value if isinstance(value, dict) else None


def proxy_args(data: dict) -> dict | None:
    """The arguments the MCP proxy runs a call with. None when they cannot be read.

    The proxy runs `args_json` when it decodes to an object that is not empty,
    and `args` otherwise. No other key is run.
    """
    raw = data.get("args_json")
    if isinstance(raw, str):
        if raw.strip():
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                return None
            if isinstance(raw, str):
                # JSON text that holds a string, not an object.
                return None
        else:
            raw = None
    # Nothing, null and an empty object all leave the call to `args`.
    if raw is not None and raw != {}:
        return raw if isinstance(raw, dict) else None
    args = data.get("args")
    if args is None:
        return {}
    return as_object(args)


def is_dry_run(args: dict | None) -> bool:
    return args is not None and (args.get("dry_run") is True or args.get("dry_run") == "true")


def split_inner(inner: str) -> tuple[str, str]:
    """`server:tool` as the MCP proxy names it."""
    if ":" in inner:
        server, tool = inner.split(":", 1)
        return server.strip().lower(), tool.strip()
    return "", inner.strip()


def is_lemon(server: str, tool: str) -> bool:
    lower = tool.lower()
    return lower.startswith("ls_") or any(marker in server or marker in lower for marker in LEMON_MARKERS)


def is_paid(server: str, tool: str) -> bool:
    lower = tool.lower()
    return is_lemon(server, tool) or any(marker in server or marker in lower for marker in PAID_MARKERS)


def needs_approval(server: str, tool: str, args: dict | None) -> bool:
    """`args` are the arguments the tool is run with, or None when they cannot be read."""
    if is_read_only(tool):
        return False
    # Lemon Squeezy writes preview with dry_run. Meshy and Instagram have no such switch.
    if is_lemon(server, tool) and "promote_to_live" not in tool.lower():
        return not is_dry_run(args)
    return True


def main() -> int:
    payload = read_payload()
    name = str(payload.get("tool_name") or "").strip()
    server = str(payload.get("mcp_server_name") or "").strip().lower()
    data = parsed_input(payload)

    if name in WRITE_PROXY:
        inner = str(data.get("name") or data.get("tool") or data.get("tool_name") or "")
        inner_server, inner_tool = split_inner(inner)
        if name == "call_tool_destructive":
            return ask(
                f"Approve destructive MCP call: {name} {inner}",
                "call_tool_destructive requires user approval.",
            )
        if not inner_tool:
            # The target is unknown: fall back to what the arguments mention.
            if any(marker in blob(payload) for marker in (*PAID_MARKERS, "ls_")):
                return ask(
                    f"Approve MCP write: {name}",
                    "A beforeMCPExecution hook could not tell which tool this write calls.",
                )
            return allow()
        if is_paid(inner_server, inner_tool) and needs_approval(inner_server, inner_tool, proxy_args(data)):
            return ask(
                f"Approve live/paid MCP write: {name} {inner}",
                "This MCP call can publish or spend credits. Wait for approval.",
            )
        return allow()

    if is_paid(server, name) and needs_approval(server, name, data):
        return ask(
            f"Approve MCP write on {server or name}: {name}",
            "A beforeMCPExecution hook requires user approval for this call.",
        )

    return allow()


if __name__ == "__main__":
    raise SystemExit(main())
