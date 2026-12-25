#!/usr/bin/env python3
"""Gate destructive git, skip-hooks, and pipe-to-shell patterns."""

from __future__ import annotations

import re
import shlex

from hooklib import allow, ask, deny, read_payload

FORCE_PUSH = re.compile(
    r"push\b.*(?:\s(-f|--force)(?:\s|$)|--force-with-lease)",
    re.IGNORECASE,
)
SKIP_HOOKS = re.compile(
    r"(--no-verify|--no-gpg-sign|\bcommit\b[^\n]*\s-n(?:\s|$))",
    re.IGNORECASE,
)
INTERACTIVE_GIT = re.compile(r"\b(rebase|add)\s+-i\b", re.IGNORECASE)
PIPE_SHELL = re.compile(
    r"(?:^|[;&\n]|&&|\|\|)\s*(curl|wget|fetch)\b[^\n]+\|\s*(ba)?sh\b",
    re.IGNORECASE,
)
RM_ROOT = re.compile(
    r"(?:^|[;&\n]|&&|\|\|)\s*rm\s+(-[a-zA-Z]*f[a-zA-Z]*|--force)[^\n]*\s/(?:\s|$)",
    re.IGNORECASE,
)


def normalize_line_continuations(command: str) -> str:
    return re.sub(
        r"(?<!\\)((?:\\\\)*)\\\n",
        lambda match: match.group(1),
        command,
    )


def git_statements(command: str) -> list[list[str]]:
    lexer = shlex.shlex(
        normalize_line_continuations(command),
        posix=True,
        punctuation_chars=";&|<>\n",
    )
    lexer.whitespace_split = True
    lexer.whitespace = " \t\r"
    tokens = list(lexer)
    statements: list[list[str]] = []
    current: list[str] = []

    def add_git_statement(tokens: list[str]) -> None:
        index = 0
        while index < len(tokens):
            if tokens[index].isdigit() and index + 1 < len(tokens) and set(tokens[index + 1]) <= set("<>&|"):
                index += 1
            if index < len(tokens) and tokens[index] and set(tokens[index]) <= set("<>&|"):
                index += 2
                continue
            break
        candidate = tokens[index:]
        if candidate and candidate[0].lower() == "git":
            statements.append(candidate)

    for token in tokens:
        if token and all(char in ";&|\n" for char in token):
            add_git_statement(current)
            current = []
        else:
            current.append(token)
    add_git_statement(current)
    return statements


def git_subcommand(tokens: list[str]) -> str | None:
    index = 1
    options_with_values = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
    flags = {
        "--bare",
        "--no-replace-objects",
        "--literal-pathspecs",
        "--glob-pathspecs",
        "--noglob-pathspecs",
        "--icase-pathspecs",
    }
    while index < len(tokens):
        token = tokens[index]
        if token in options_with_values:
            index += 2
        elif any(token.startswith(f"{option}=") for option in options_with_values):
            index += 1
        elif token in flags or token.startswith("-"):
            index += 1
        else:
            return token.lower()
    return None


def main() -> int:
    payload = read_payload()
    command = str(payload.get("command") or "")
    if not command.strip():
        return allow()

    if RM_ROOT.search(command):
        return deny(
            f"Blocked destructive rm: {command}",
            "A beforeShellExecution hook denied a recursive delete targeting /.",
        )
    if PIPE_SHELL.search(command):
        return deny(
            f"Blocked pipe-to-shell download: {command}",
            "A beforeShellExecution hook denied curl/wget piped to a shell.",
        )

    try:
        statements = git_statements(command)
    except ValueError:
        if re.search(r"(?:^|[;&\n|])\s*git\b", command, re.IGNORECASE):
            return deny(
                f"Blocked unparsable git command: {command}",
                "A beforeShellExecution hook could not safely parse this git command.",
            )
        return allow()

    for tokens in statements:
        stmt = shlex.join(tokens)
        if SKIP_HOOKS.search(stmt):
            return deny(
                f"Blocked skip-hooks flag: {stmt}",
                "Do not pass --no-verify or --no-gpg-sign. Fix the hook instead.",
            )
        if git_subcommand(tokens) == "config":
            return deny(
                f"Blocked git config mutation: {stmt}",
                "Do not change git config from the agent. Ask the user to do it locally.",
            )
        if INTERACTIVE_GIT.search(stmt):
            return deny(
                f"Blocked interactive git: {stmt}",
                "Interactive git (-i) is not supported here. Use non-interactive commands.",
            )
        if FORCE_PUSH.search(stmt) and re.search(r"\b(main|master)\b", stmt):
            return deny(
                f"Blocked force-push to main/master: {stmt}",
                "Force-push to main/master is denied. Use a feature branch.",
            )
        if FORCE_PUSH.search(stmt):
            return ask(
                f"Force-push requires approval: {stmt}",
                "A hook flagged this as a force-push. Wait for the user if asked.",
            )
    return allow()


if __name__ == "__main__":
    raise SystemExit(main())
