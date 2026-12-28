#!/usr/bin/env python3
"""Gate destructive git, skip-hooks, and pipe-to-shell patterns."""

from __future__ import annotations

import posixpath
import re
import shlex

from hooklib import allow, ask, deny, read_payload

Decision = tuple[str, str, str]

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
DOWNLOADERS = {"curl", "wget", "fetch"}
MAX_DEPTH = 4
# Substitutions nested deeper than this are refused, not parsed.
MAX_SUBSTITUTION_DEPTH = 32

# Commands that run another command given as their arguments.
WRAPPERS = {
    "sudo",
    "doas",
    "env",
    "command",
    "exec",
    "nohup",
    "time",
    "nice",
    "ionice",
    "builtin",
    "xargs",
    "timeout",
    "stdbuf",
    "setsid",
    "watch",
    "chroot",
}
# Shell keywords that can stand in front of a command.
RESERVED = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}"}
GUARDED = {"git", "rm", "eval", "source", "."}
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")

# Stands in a stage for a substitution that ran a downloader, so that
# `echo $(curl url) | sh` still counts as a download piped to a shell.
DOWNLOAD_MARK = "\x00download"

STATEMENT_SEPARATORS = {";", "&", "&&", "||", ";;", "\n"}
PIPES = {"|", "|&"}
REDIRECT_CHARS = set("<>&|")

GIT_OPTIONS_WITH_VALUES = {
    "-C",
    "-c",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--config-env",
    "--attr-source",
    "--super-prefix",
}
# Global options that never take a separate value. Any other option is read
# both ways: with and without a value after it.
GIT_FLAG_OPTIONS = {
    "-p",
    "-P",
    "-h",
    "-v",
    "--paginate",
    "--no-pager",
    "--bare",
    "--no-replace-objects",
    "--no-lazy-fetch",
    "--no-optional-locks",
    "--no-advice",
    "--literal-pathspecs",
    "--glob-pathspecs",
    "--noglob-pathspecs",
    "--icase-pathspecs",
    "--version",
    "--help",
    "--html-path",
    "--man-path",
    "--info-path",
}

# Used only when the command cannot be tokenized (for example an unclosed quote).
RAW_GIT = re.compile(
    r"(?:^|[;&\n|(])\s*"
    r"(?:(?:\S*/)?(?:sudo|doas|env|command|exec|nohup|time|nice|ionice|xargs)\b[^;&\n|]*\s)?"
    r"(?:\S*/)?git\b",
    re.IGNORECASE,
)
RAW_RM = re.compile(r"\brm\b[^\n]*\s/\*?(?:\s|$)")
RAW_PIPE_SHELL = re.compile(
    r"\b(?:curl|wget|fetch)\b[^\n]*\|&?\s*(?:#[^\n]*\n\s*)*[^\n|]*\b(?:ba|z|da|k|fi)?sh\b",
    re.IGNORECASE,
)
# sh -c "$(curl ...)" and bash <(curl ...)
SUBSTITUTED_DOWNLOAD = re.compile(
    r"(?:\b(?:ba|z|da|k|fi)?sh\b|\beval\b|\bsource\b|(?:^|[\s;&|])\.\s)"
    r"[^\n|;]*(?:<\(|\$\(|`)[^)`]*?\b(?:curl|wget|fetch)\b",
    re.IGNORECASE,
)
DOWNLOAD_WORD = re.compile(r"(?:^|[\s/;&|(`])(?:curl|wget|fetch)\b", re.IGNORECASE)
# A download anywhere after a substitution opens: "$(curl ...)" or `curl ...`.
QUOTED_DOWNLOAD = re.compile(r"(?:\$\(|`)(?:[\s\S]*[\s/;&|(`])?(?:curl|wget|fetch)\b", re.IGNORECASE)
SUBSTITUTION = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
GIT_CONFIG_ENV = re.compile(r"^GIT_CONFIG[A-Z0-9_]*=")

GIT_CONFIG_READ_FLAGS = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l"}
GIT_CONFIG_WRITE_FLAGS = {
    "--add",
    "--unset",
    "--unset-all",
    "--replace-all",
    "--rename-section",
    "--remove-section",
    "--edit",
    "-e",
}
GIT_CONFIG_VALUE_OPTIONS = {"--file", "-f", "--blob", "--type", "--default", "--comment", "--value", "--url"}
# Every other option makes the call count as a write.
GIT_CONFIG_READ_MODIFIERS = {
    "--global",
    "--local",
    "--system",
    "--worktree",
    "--show-origin",
    "--show-scope",
    "--null",
    "-z",
    "--name-only",
    "--includes",
    "--no-includes",
    "--bool",
    "--int",
    "--bool-or-int",
    "--path",
    "--expiry-date",
    "--all",
    "--regexp",
    "--fixed-value",
}
GIT_CONFIG_READ_VERBS = {"get", "list"}
GIT_CONFIG_WRITE_VERBS = {"set", "unset", "edit", "rename-section", "remove-section"}

# Short options that take a value: the rest of the cluster is that value.
COMMIT_VALUE_SHORTS = set("mFCctuS")
# Commit options whose next argument is a value, not a flag.
COMMIT_VALUE_OPTIONS = {
    "-m",
    "-F",
    "-C",
    "-c",
    "-t",
    "--message",
    "--file",
    "--author",
    "--date",
    "--template",
    "--reuse-message",
    "--reedit-message",
    "--fixup",
    "--squash",
    "--cleanup",
    "--trailer",
}
REBASE_VALUE_SHORTS = set("sXxC")


ANSI_C_ESCAPES = {
    "a": "\a",
    "b": "\b",
    "e": "\x1b",
    "E": "\x1b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    "\\": "\\",
    "'": "'",
    '"': '"',
    "?": "?",
}
ANSI_C_NUMBER = re.compile(r"x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|U([0-9a-fA-F]{1,8})|([0-7]{1,3})")


def decode_ansi_c(body: str) -> str:
    """The text Bash makes of the inside of `$'...'`."""
    out: list[str] = []
    index = 0
    while index < len(body):
        char = body[index]
        following = body[index + 1 : index + 2]
        if char != "\\" or not following:
            out.append(char)
            index += 1
        elif following in ANSI_C_ESCAPES:
            out.append(ANSI_C_ESCAPES[following])
            index += 2
        elif following == "c" and index + 2 < len(body):
            out.append(chr(ord(body[index + 2]) & 0x1F))
            index += 3
        else:
            match = ANSI_C_NUMBER.match(body, index + 1)
            if not match:
                out.append(char + following)
                index += 2
                continue
            octal = match.group(4)
            code = int(octal, 8) & 0xFF if octal else int(match.group(1) or match.group(2) or match.group(3), 16)
            if code > 0x10FFFF:
                raise ValueError("escape outside the character range")
            out.append(chr(code))
            index = match.end()
    # Bash ends the string at a NUL.
    return "".join(out).split("\x00", 1)[0]


HEREDOC = re.compile(r"""<<(-?)[ \t]*((?:\\.|'[^']*'|"[^"]*"|[^\s;&|<>()'"\\])+)""")
# Quoting inside a comment means nothing to Bash and must not reach shlex.
COMMENT_QUOTES = str.maketrans(dict.fromkeys("'\"\\$`", " "))


def heredoc_end(command: str, start: int, word: str, strip_tabs: bool) -> tuple[int, int] | None:
    """Where the body that begins at `start` stops, and where the next line begins."""
    delimiter = re.sub(r"\\(.)|['\"]", lambda match: match.group(1) or "", word)
    index = start
    while index < len(command):
        newline = command.find("\n", index)
        end = len(command) if newline < 0 else newline
        line = command[index:end]
        if (line.lstrip("\t") if strip_tabs else line) == delimiter:
            return index, min(end + 1, len(command))
        index = end + 1
    return None


def read_shell(command: str) -> tuple[str, list[str]]:
    """Rewrite a command line in plain quoting, which shlex reads.

    - `$'...'` and `$"..."` become the text they spell. shlex would keep the
      `$` and leave the escapes alone, and a flag in them would go unseen.
    - Line continuations are joined, but not in single quotes or comments.
    - A comment keeps its words and loses its quote characters, so that an
      apostrophe in it cannot swallow the next line.
    - Here-document bodies are taken out and returned beside the line. They may
      be fed to a shell, so the caller checks each as a command of its own.

    Raises ValueError when a `$'` is never closed.
    """
    out: list[str] = []
    bodies: list[str] = []
    pending: list[tuple[str, bool]] = []
    index = 0
    quote = ""
    word_start = True
    length = len(command)

    def past_continuations(position: int) -> int:
        while command.startswith("\\\n", position):
            position += 2
        return position

    while index < length:
        if quote != "'":
            index = past_continuations(index)
            if index >= length:
                break
        char = command[index]
        if quote:
            if char == "\\" and quote == '"':
                out.append(command[index : index + 2])
                index += 2
                continue
            if char == quote:
                quote = ""
            out.append(char)
            index += 1
            continue
        at_word_start = word_start
        word_start = char in " \t\r\n;&|<>()"
        if char == "\\":
            out.append(command[index : index + 2])
            index += 2
            continue
        after = past_continuations(index + 1)
        following = command[after : after + 1]
        if char == "#" and at_word_start:
            end = command.find("\n", index)
            end = length if end < 0 else end
            out.append(command[index:end].translate(COMMENT_QUOTES))
            index = end
        elif char == "$" and following == "$":
            # `$$` is the shell's process id: its second `$` opens no quote.
            out.append("$$")
            index = after + 1
        elif char == "$" and following == "'":
            end = after + 1
            while end < length and command[end] != "'":
                end += 2 if command[end] == "\\" else 1
            if end >= length:
                raise ValueError("No closing quotation")
            out.append(shlex.quote(decode_ansi_c(command[after + 1 : end])))
            index = end + 1
        elif char == "$" and following == '"':
            # A locale translation: the same text as plain double quotes.
            index = after
        elif command.startswith("<<<", index):
            out.append("<<<")
            index += 3
        elif command.startswith("<<", index):
            match = HEREDOC.match(command, index)
            if match:
                pending.append((match.group(2), bool(match.group(1))))
            out.append("<<")
            index += 2
        elif char == "\n":
            out.append(char)
            index += 1
            for word, strip_tabs in pending:
                found = heredoc_end(command, index, word, strip_tabs)
                if found is None:
                    # Not a here-document after all, such as `$((1<<2))`.
                    break
                bodies.append(command[index : found[0]])
                index = found[1]
            pending = []
        else:
            if char in "'\"":
                quote = char
            out.append(char)
            index += 1
    return "".join(out), bodies


PUNCTUATION = ";&|<>()\n"
OPERATOR = re.compile(r"&>>?|<<<|<<|>>|<&|>&|<>|>\||&&|\|\||\|&|;;|[;&|<>()\n]")
# Private-use characters that stand for quoted punctuation, or a quoted `#`,
# while a line is split.
MARK_BASE = 0xF0000
MARKS = {MARK_BASE + offset: char for offset, char in enumerate(PUNCTUATION + "#")}
MARKED = {char: chr(code) for code, char in MARKS.items()}


def mark_quoted_punctuation(command: str) -> str:
    """Replace quoted or escaped punctuation with marks.

    shlex drops the quotes, so `git push '(' --force ')'` would read like a
    subshell and the flag would leave its command. Expects plain quoting, as
    `read_shell` returns it.
    """
    # A mark that is already in the text is not one of ours.
    command = command.translate(dict.fromkeys(MARKS, "\ufffd"))
    out: list[str] = []
    index = 0
    quote = ""
    while index < len(command):
        char = command[index]
        if char == "\\" and quote != "'" and index + 1 < len(command):
            following = command[index + 1]
            out.append(char + MARKED.get(following, following))
            index += 2
            continue
        if quote:
            if char == quote:
                quote = ""
            out.append(MARKED.get(char, char))
        else:
            if char in "'\"":
                quote = char
            out.append(char)
        index += 1
    return "".join(out)


def unmark(token: str) -> str:
    return token.translate(MARKS)


def unmark_word(token: str) -> str:
    """A word as Bash would pass it, unless it would then be taken for syntax.

    A word made only of quoted punctuation keeps its marks, and so does a
    quoted `#` that starts a word.
    """
    plain = unmark(token)
    if plain and set(plain) <= set(PUNCTUATION):
        return token
    if token[:1] == MARKED["#"]:
        return token[0] + plain[1:]
    return plain


def tokenize(command: str) -> list[str]:
    """Split a line that `read_shell` returned into words and punctuation."""
    lexer = shlex.shlex(
        mark_quoted_punctuation(command),
        posix=True,
        punctuation_chars=PUNCTUATION,
    )
    lexer.whitespace_split = True
    lexer.whitespace = " \t\r"
    # Bash starts a comment only at the start of a word; shlex would also cut
    # at a `#` inside one. Keep everything: text after a real comment is then
    # checked too, which can only make the guard stricter.
    lexer.commenters = ""
    return [unmark_word(token) for token in lexer]


def pipelines(tokens: list[str], level: int = 0) -> list[list[list[str]]]:
    """Split tokens into pipelines, each a list of stages.

    Raises RecursionError when substitutions nest too deeply to inspect.
    """
    if level > MAX_SUBSTITUTION_DEPTH:
        raise RecursionError("substitutions nested too deeply")
    result: list[list[list[str]]] = []
    stages: list[list[str]] = []
    current: list[str] = []
    after_pipe = False
    in_comment = False
    # shlex returns a run such as `);` or `)\n` as one token: split it into operators.
    flat: list[str] = []
    for token in tokens:
        flat.extend(OPERATOR.findall(token) if token and set(token) <= set(PUNCTUATION) else [token])
    skip_until = 0
    for position, token in enumerate(flat):
        if position < skip_until:
            continue
        # Bash continues a pipeline over newlines and comments that follow `|`.
        if in_comment:
            # Any punctuation token that holds a newline ends the comment.
            if "\n" in token and set(token) <= set(";&|()<>\n"):
                in_comment = False
            continue
        pipe = token.replace("\n", "")
        if pipe in PIPES:
            stages.append(current)
            current = []
            after_pipe = True
            continue
        if after_pipe and token and set(token) <= {"\n"}:
            continue
        if after_pipe and token.startswith("#"):
            in_comment = True
            continue
        after_pipe = False
        if token and set(token) <= set("()"):
            # `(cmd)` groups a command without ending the pipeline around it.
            # Mid-stage it opens a substitution such as `$(cmd)`: that is a
            # command of its own, checked separately, and the stage it sits in
            # carries on, so `curl $(x) url | sh` is still one pipeline.
            if token == "(" and (current or (position and flat[position - 1] == "$")):
                depth = 1
                end = position + 1
                while end < len(flat) and depth:
                    depth += {"(": 1, ")": -1}.get(flat[end], 0)
                    end += 1
                inner = flat[position + 1 : end - 1 if depth == 0 else end]
                skip_until = end
                if current and current[-1] in {"<", ">"}:
                    # `<(cmd)` is one argument, not a redirection of the next word.
                    current[-1] = "/dev/fd"
                if not inner and current[-1].endswith("$"):
                    # `$()` expands to nothing and the stage carries on. A
                    # bare `$` is dropped so it is not taken for the command.
                    if current[-1] == "$":
                        current.pop()
                    continue
                if not inner:
                    # `name() { ...; }` defines a function: its body is a
                    # command list of its own, not arguments of `name`.
                    stages.append(current)
                    result.append(stages)
                    stages = []
                    current = []
                    continue
                inner_pipelines = pipelines(inner, level + 1)
                result.extend(inner_pipelines)
                if any(
                    word == DOWNLOAD_MARK or DOWNLOAD_WORD.search(word)
                    for inner_stages in inner_pipelines
                    for stage in inner_stages
                    for word in stage
                ):
                    current.append(DOWNLOAD_MARK)
        elif token in PIPES:
            stages.append(current)
            current = []
        elif token in STATEMENT_SEPARATORS or (token and set(token) <= set(";&|\n")):
            stages.append(current)
            result.append(stages)
            stages = []
            current = []
        else:
            current.append(token)
    stages.append(current)
    result.append(stages)
    return result


def strip_redirections(tokens: list[str]) -> list[str]:
    """Drop redirections such as `> file`, `2>&1` and `>| file`."""
    cleaned: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        is_operator = bool(token) and set(token) <= REDIRECT_CHARS
        if token.isdigit() and index + 1 < len(tokens) and set(tokens[index + 1]) <= REDIRECT_CHARS:
            index += 1
            continue
        if is_operator:
            index += 2
            continue
        cleaned.append(token)
        index += 1
    return cleaned


def base_name(token: str) -> str:
    return token.rsplit("/", 1)[-1].lower()


def unwrap(tokens: list[str]) -> list[list[str]]:
    """Skip keywords, env assignments and wrappers such as sudo, env and nohup.

    Returns every command the words may run. Wrapper options are not parsed,
    so after a wrapper each word that names something this guard inspects is
    taken as a possible command. That holds for options the guard has never
    heard of, such as `sudo --user root git ...`, and for an option value that
    only looks like a command, such as `env -u git rm -rf /`: both `git rm ...`
    and `rm -rf /` are checked.
    """
    index = 0
    wrapped = False
    env_seen = False
    while index < len(tokens):
        token = tokens[index]
        name = base_name(token)
        if ASSIGNMENT.match(token) or token in RESERVED:
            index += 1
        elif name in WRAPPERS:
            wrapped = True
            env_seen = name == "env"
            if name == "env" and index + 1 < len(tokens):
                split_string = env_split_string(tokens[index + 1 :])
                if split_string is not None:
                    return unwrap(split_string)
            index += 1
        else:
            break
    rest = tokens[index:]
    if not wrapped:
        return [rest]
    found: list[list[str]] = []
    for offset, token in enumerate(rest):
        name = base_name(token)
        if name in GUARDED or name in SHELLS or name in DOWNLOADERS:
            found.append(rest[offset:])
        if name == "env":
            env_seen = True
        # `-S` is the split-string option of env only; sudo has its own `-S`.
        elif env_seen and is_env_split(token):
            split_string = env_split_string(rest[offset:])
            if split_string is not None:
                found.extend(unwrap(split_string))
                break
    return found or [rest]


def quoted_commands(tokens: list[str]) -> list[str]:
    """Command strings that `watch` hands to `sh -c`."""
    leading = [token for token in tokens if not ASSIGNMENT.match(token) and token not in RESERVED]
    if not leading or base_name(leading[0]) not in WRAPPERS:
        return []
    # Wrapper options are not parsed, so `watch` may sit behind `sudo -u root`.
    for index, token in enumerate(tokens):
        if base_name(token) == "watch":
            return [arg for arg in tokens[index + 1 :] if " " in arg.strip()]
    return []


# `-S` may follow other flags, as in `env -iS '...'`. -u, -C, -P and -a take a
# value of their own, so an `S` after one of those is not the option.
ENV_SPLIT_SHORT = re.compile(r"-[^-uCPaS]*S(.*)", re.DOTALL)


def is_env_split(arg: str) -> bool:
    return bool(ENV_SPLIT_SHORT.fullmatch(arg)) or long_option(arg, "--split-string", "--s")


def env_split_string(args: list[str]) -> list[str] | None:
    """The command line that `env -S '...'` runs."""
    for index, arg in enumerate(args):
        if is_env_split(arg):
            short = ENV_SPLIT_SHORT.fullmatch(arg)
            value = short.group(1) if short else arg.partition("=")[2]
            used = 1
            if not value and index + 1 < len(args):
                value = args[index + 1]
                used = 2
            return tokenize(value) + args[index + used :]
        if not arg.startswith("-") and not ASSIGNMENT.match(arg):
            return None
    return None


def long_option(arg: str, full: str, shortest: str) -> bool:
    """True when arg is `full` or an abbreviation of it at least `shortest` long."""
    name = arg.split("=", 1)[0]
    return name.startswith(shortest) and full.startswith(name)


def short_flags(token: str, value_options: set[str] | None = None) -> str:
    """Flags in a short cluster such as -an, without any attached value."""
    if not token.startswith("-") or token.startswith("--") or len(token) < 2:
        return ""
    flags = ""
    for char in token[1:]:
        if not char.isalpha():
            break
        flags += char
        if value_options and char in value_options:
            break
    return flags


def git_parts(tokens: list[str]) -> list[tuple[list[str], str | None, list[str]]]:
    """Every way to split a git command into global options, subcommand and arguments.

    An option this guard does not know may or may not take the next word as
    its value, so both readings are returned. `git --attr-source x push -f`
    is then a push whichever way a new option like that one works.
    """
    pending = [1]
    seen: set[int] = set()
    subcommands: list[int] = []
    while pending:
        index = pending.pop()
        if index in seen or index >= len(tokens):
            continue
        seen.add(index)
        token = tokens[index]
        if token in GIT_OPTIONS_WITH_VALUES:
            pending.append(index + 2)
        elif token.startswith("-"):
            pending.append(index + 1)
            attached = "=" in token or (token[:2] in {"-c", "-C"} and len(token) > 2)
            if token not in GIT_FLAG_OPTIONS and not attached:
                pending.append(index + 2)
        else:
            subcommands.append(index)
    if not subcommands:
        return [(tokens[1:], None, [])]
    return [(tokens[1:index], tokens[index].lower(), tokens[index + 1 :]) for index in sorted(subcommands)]


def overrides_hooks_path(global_options: list[str]) -> bool:
    for index, option in enumerate(global_options):
        value = ""
        if option in {"-c", "--config-env"} and index + 1 < len(global_options):
            value = global_options[index + 1]
        elif option.startswith("--config-env="):
            value = option.split("=", 1)[1]
        elif option.startswith("-c") and not option.startswith("--") and len(option) > 2:
            value = option[2:]
        # An alias can carry any of the flags this guard denies.
        # An included file can set either.
        if value.lower().startswith(("core.hookspath", "alias.", "include.", "includeif.")):
            return True
    return False


def skips_hooks(subcommand: str | None, args: list[str]) -> bool:
    skip_value = False
    for arg in args:
        if skip_value:
            skip_value = False
            continue
        if arg == "--":
            break
        if subcommand == "commit" and arg in COMMIT_VALUE_OPTIONS:
            skip_value = True
            continue
        if long_option(arg, "--no-verify", "--no-v") or long_option(arg, "--no-gpg-sign", "--no-g"):
            return True
        if subcommand == "commit" and "n" in short_flags(arg, COMMIT_VALUE_SHORTS):
            return True
    return False


def is_interactive(subcommand: str | None, args: list[str]) -> bool:
    if subcommand not in {"rebase", "add"}:
        return False
    value_options = REBASE_VALUE_SHORTS if subcommand == "rebase" else None
    for arg in args:
        if arg == "--":
            break
        if long_option(arg, "--interactive", "--in") or "i" in short_flags(arg, value_options):
            return True
    return False


def is_force_push(args: list[str]) -> bool:
    for arg in args:
        name = arg.split("=", 1)[0]
        if name in {"--f", "--fo"} or name.startswith("--for"):
            return True
        if "f" in short_flags(arg, set("o")):
            return True
        if arg.startswith("+") and len(arg) > 1:
            return True
    return False


def is_config_read(args: list[str]) -> bool:
    positionals: list[str] = []
    has_read_flag = False
    index = 0
    while index < len(args):
        arg = args[index]
        name = arg.split("=", 1)[0]
        if arg in GIT_CONFIG_READ_FLAGS:
            has_read_flag = True
        elif name in GIT_CONFIG_VALUE_OPTIONS:
            if "=" not in arg:
                index += 1
        elif arg.startswith("-"):
            if arg not in GIT_CONFIG_READ_MODIFIERS:
                return False
        else:
            positionals.append(arg)
        index += 1
    if positionals and positionals[0] in GIT_CONFIG_WRITE_VERBS:
        return False
    if positionals and positionals[0] in GIT_CONFIG_READ_VERBS:
        return True
    if has_read_flag:
        return True
    # `git config <key>` prints the value; a second positional sets it.
    return len(positionals) == 1


def check_git(tokens: list[str]) -> Decision | None:
    stmt = shlex.join(tokens)
    found = [check_git_reading(stmt, *reading) for reading in git_parts(tokens)]
    return worst([decision for decision in found if decision])


def check_git_reading(stmt: str, global_options: list[str], subcommand: str | None, args: list[str]) -> Decision | None:
    if overrides_hooks_path(global_options) or skips_hooks(subcommand, args):
        return (
            "deny",
            f"Blocked skip-hooks flag: {stmt}",
            "Do not pass --no-verify, --no-gpg-sign or a core.hooksPath override. Fix the hook instead.",
        )
    if subcommand == "config" and not is_config_read(args):
        return (
            "deny",
            f"Blocked git config mutation: {stmt}",
            "Do not change git config from the agent. Ask the user to do it locally.",
        )
    if is_interactive(subcommand, args):
        return (
            "deny",
            f"Blocked interactive git: {stmt}",
            "Interactive git (-i) is not supported here. Use non-interactive commands.",
        )
    if subcommand == "push" and is_force_push(args):
        if re.search(r"\b(main|master)\b", " ".join(args)):
            return (
                "deny",
                f"Blocked force-push to main/master: {stmt}",
                "Force-push to main/master is denied. Use a feature branch.",
            )
        return (
            "ask",
            f"Force-push requires approval: {stmt}",
            "A hook flagged this as a force-push. Wait for the user if asked.",
        )
    return None


GLOB_GROUP = re.compile(r"\[[^\]/]+\]|\{[^{}/]*\}")


def is_root_target(target: str) -> bool:
    """True for `/` and for a path from it that names nothing, such as `/?*` or `/[a-z]*`."""
    if not target.startswith("/"):
        return False
    rest = posixpath.normpath(target)
    count = 1
    while count:
        rest, count = GLOB_GROUP.subn("", rest)
    return set(rest) <= set("/*?.")


def check_rm(tokens: list[str]) -> Decision | None:
    recursive = False
    no_preserve_root = False
    targets: list[str] = []
    options_done = False
    for arg in tokens[1:]:
        if options_done or not arg.startswith("-") or arg == "-":
            targets.append(arg)
        elif arg == "--":
            options_done = True
        elif long_option(arg, "--recursive", "--r") or "r" in short_flags(arg).lower():
            recursive = True
        elif long_option(arg, "--no-preserve-root", "--no-p"):
            no_preserve_root = True
    if no_preserve_root or (recursive and any(is_root_target(target) for target in targets)):
        return (
            "deny",
            f"Blocked destructive rm: {shlex.join(tokens)}",
            "A beforeShellExecution hook denied a recursive delete targeting /.",
        )
    return None


def nested_command(name: str, tokens: list[str]) -> str | None:
    """The command string of `sh -c '...'` or `eval ...`."""
    if name == "eval":
        # eval reads its joined arguments again, so `eval a ';' b` runs both.
        return unmark(" ".join(tokens[1:])) or None
    if name not in SHELLS:
        return None
    for index, arg in enumerate(tokens[1:], start=1):
        if arg == "-c" or "c" in short_flags(arg):
            rest = [value for value in tokens[index + 1 :] if value != "--"]
            return rest[0] if rest else None
    return None


TOO_DEEP: Decision = (
    "deny",
    "Blocked deeply nested shell command",
    "A beforeShellExecution hook will not follow this many nested shells. Run the command directly.",
)


def worst(decisions: list[Decision]) -> Decision | None:
    for kind in ("deny", "ask"):
        for decision in decisions:
            if decision[0] == kind:
                return decision
    return None


def check_command(command: str, depth: int = 0) -> Decision | None:
    """Inspect a command line. Raises ValueError when it cannot be tokenized."""
    if depth > MAX_DEPTH:
        return TOO_DEEP
    command, bodies = read_shell(unmark(command))
    pipe_to_shell: Decision = (
        "deny",
        f"Blocked pipe-to-shell download: {command}",
        "A beforeShellExecution hook denied curl/wget piped to a shell.",
    )
    if SUBSTITUTED_DOWNLOAD.search(command):
        return pipe_to_shell
    decisions: list[Decision] = []
    for body in bodies:
        found = check_inner(body, depth + 1)
        if found:
            decisions.append(found)
    tokens = tokenize(command)
    if any(GIT_CONFIG_ENV.match(token) for token in tokens):
        decisions.append(
            (
                "deny",
                f"Blocked git config override: {command}",
                "Do not override git config through GIT_CONFIG_* variables.",
            )
        )
    # Command substitutions inside a word run too: "$(git push -f origin main)".
    # Unquoted backticks span several tokens, so the whole line is scanned as well.
    inner_commands = {
        match.group(1) or match.group(2) or ""
        for text in (*tokens, command)
        for match in SUBSTITUTION.finditer(text)
    }
    for inner in sorted(inner_commands):
        found = check_inner(inner, depth + 1) if inner.strip() else None
        if found:
            decisions.append(found)
    for stages in pipelines(tokens):
        downloading = False
        for stage in stages:
            plain = strip_redirections(stage)
            if DOWNLOAD_MARK in plain:
                downloading = True
                plain = [word for word in plain if word != DOWNLOAD_MARK]
            for quoted in quoted_commands(plain):
                if DOWNLOAD_WORD.search(quoted):
                    downloading = True
                found_quoted = check_inner(quoted, depth + 1)
                if found_quoted:
                    decisions.append(found_quoted)
            # What ran before this stage decides whether it is fed a download:
            # `sudo curl -o sh url` names a shell but pipes nothing into one.
            fed_download = downloading
            for stage_tokens in unwrap(plain):
                if not stage_tokens:
                    continue
                name = base_name(stage_tokens[0])
                if fed_download and (name in SHELLS or name in {"eval", "source", "."}):
                    decisions.append(pipe_to_shell)
                nested = nested_command(name, stage_tokens)
                if name in DOWNLOADERS or (nested and DOWNLOAD_WORD.search(nested)):
                    downloading = True
                found: Decision | None = None
                if name == "git":
                    found = check_git(stage_tokens)
                elif name == "rm":
                    found = check_rm(stage_tokens)
                elif nested:
                    found = check_inner(nested, depth + 1)
                if found:
                    decisions.append(found)
            # `echo "$(curl url)"` prints the download for the next stage.
            if QUOTED_DOWNLOAD.search(" ".join(plain)):
                downloading = True
    return worst(decisions)


def check_inner(command: str, depth: int) -> Decision | None:
    """Check a nested command without letting a parse failure end the outer check."""
    try:
        return check_command(command, depth)
    except RecursionError:
        return TOO_DEEP
    except ValueError:
        return check_unparsable(command)


def check_unparsable(command: str) -> Decision | None:
    if RAW_RM.search(command):
        return (
            "deny",
            f"Blocked unparsable rm command: {command}",
            "A beforeShellExecution hook could not safely parse this rm command.",
        )
    if RAW_PIPE_SHELL.search(command):
        return (
            "deny",
            f"Blocked pipe-to-shell download: {command}",
            "A beforeShellExecution hook denied curl/wget piped to a shell.",
        )
    if RAW_GIT.search(command):
        return (
            "deny",
            f"Blocked unparsable git command: {command}",
            "A beforeShellExecution hook could not safely parse this git command.",
        )
    return None


def main() -> int:
    payload = read_payload()
    command = str(payload.get("command") or "")
    if not command.strip():
        return allow()

    try:
        decision = check_command(command)
    except RecursionError:
        # Too deeply nested to inspect: refuse it, never let it through unread.
        decision = TOO_DEEP
    except ValueError:
        decision = check_unparsable(command)

    if decision is None:
        return allow()
    kind, user_message, agent_message = decision
    if kind == "deny":
        return deny(user_message, agent_message)
    return ask(user_message, agent_message)


if __name__ == "__main__":
    raise SystemExit(main())
