# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Secrets guard for Claude Code (PreToolUse hook), shipped by the ai-layer plugin.

Blocks:
  - reading a .env file or a credential file (Read, Grep, or a shell command that names one)
  - writing a .env file, or writing a file so that it contains a secret
  - committing changes that add a secret
  - a recursive force-delete aimed at root, home, the parent directory or the whole working directory

Exit 2 blocks the tool call and shows the reason to the agent. Exit 0 allows it. The matched value is never
printed, only its kind. Standard library only.

This is a speed bump, not a sandbox: it catches the ordinary routes, and a determined agent can still write a
script that reads a secret and run it. Keep real secrets out of reach with permissions as well.

Switches (environment variables):
  AI_LAYER_GUARD=off      turn the guard off for this shell
  AI_LAYER_GUARD_STRICT=1 block the call when the guard itself crashes (default: allow, so a bug cannot brick
                          every session)
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import PurePath

TEMPLATE_SUFFIXES = (".example", ".sample", ".template", ".dist")
PLACEHOLDER = r"(?:test|fake|dummy|example|changeme|placeholder|your|xxx|<|\$\{|\{\{)"

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("an Anthropic API key", re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")),
    ("an OpenAI-style API key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}")),
    ("an AWS access key id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("a GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b|\bgithub_pat_[A-Za-z0-9_]{60,}")),
    ("a Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("a private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY")),
    (
        # name = "value": any identifier that contains a credential word, e.g. OPENAI_API_KEY, clientSecret
        "a hard-coded credential",
        re.compile(
            r"""(?ix)[A-Za-z0-9_\-]*(?:api[_-]?key|secret|token|password|passwd)[A-Za-z0-9_]*["']?\s*[:=]\s*["']"""
            + r"(?!" + PLACEHOLDER + r")"
            + r"""(?=[^"'\s]*[0-9])(?=[^"'\s]*[A-Za-z])[^"'\s]{16,}["']"""
        ),
    ),
    (
        # NAME=value with no quotes, dotenv style: upper-case names only, so ordinary code does not match
        "a hard-coded credential",
        re.compile(
            r"""(?mx)^\s*(?:export\s+)?[A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASSWORD|PASSWD)[A-Z0-9_]*\s*=\s*"""
            + r"(?!(?i:" + PLACEHOLDER + r"))"
            + r"""(?=[A-Za-z0-9_\-+/=.]*[0-9])(?=[A-Za-z0-9_\-+/=.]*[A-Za-z])[A-Za-z0-9_\-+/=.]{20,}\s*$"""
        ),
    ),
]

CREDENTIAL_FILE = re.compile(
    r"(?i)(?:^|/)(?:id_rsa|id_dsa|id_ecdsa|id_ed25519|\.netrc|\.pgpass|credentials\.json)$"
    r"|\.pem$|\.p12$|\.pfx$|(?:^|/)\.aws/credentials$|(?:^|/)\.ssh/(?!.*\.pub$|known_hosts|config)[^/]+$"
)

# Commands that name a .env file without printing its contents.
DOTENV_SAFE_COMMANDS = {"ls", "test", "[", "[[", "stat", "touch", "cp", "mv", "ln", "chmod", "rm", "git", "mkdir", "find"}
SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|\n]")


def is_dotenv(path: str) -> bool:
    name = PurePath(path.replace("\\", "/")).name.lower()
    if name == ".env":
        return True
    return name.startswith(".env.") and not name.endswith(TEMPLATE_SUFFIXES)


def is_secret_file(path: str) -> bool:
    norm = path.replace("\\", "/")
    return is_dotenv(norm) or bool(CREDENTIAL_FILE.search(norm))


def findings(text: str) -> list[str]:
    found: list[str] = []
    for kind, pattern in SECRET_PATTERNS:
        if kind not in found and pattern.search(text):
            found.append(kind)
    return found


def written_text(tool_input: dict) -> str:
    parts = [tool_input.get("content", ""), tool_input.get("new_string", ""), tool_input.get("new_source", "")]
    parts += [edit.get("new_string", "") for edit in tool_input.get("edits", []) or [] if isinstance(edit, dict)]
    return "\n".join(p for p in parts if isinstance(p, str))


def words(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def git_additions(args: list[str], cwd: str | None) -> str:
    try:
        diff = subprocess.run(
            ["git", *args, "--unified=0", "--no-color"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd, timeout=15,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    return "\n".join(line[1:] for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++"))


def commit_text(command: str, segment_words: list[str], cwd: str | None) -> str:
    """What this commit would add: the index, plus the working tree when the command stages as it commits."""
    if "-C" in segment_words:
        target = segment_words[segment_words.index("-C") + 1 : segment_words.index("-C") + 2]
        if target:
            cwd = os.path.join(cwd or ".", os.path.expanduser(target[0]))
    text = git_additions(["diff", "--cached"], cwd)
    stages_now = any(re.fullmatch(r"-[a-zA-Z]*a[a-zA-Z]*|--all", w) for w in segment_words)
    if stages_now or re.search(r"\bgit\b[^|;&\n]*\badd\b", command):
        text += "\n" + git_additions(["diff", "HEAD"], cwd)
    message = [segment_words[i + 1] for i, w in enumerate(segment_words[:-1]) if w in ("-m", "--message")]
    return text + "\n" + "\n".join(message)


def catastrophic_rm(segment_words: list[str]) -> bool:
    if not segment_words or segment_words[0] not in ("rm", "sudo"):
        return False
    if segment_words[0] == "sudo":
        segment_words = segment_words[1:]
        if not segment_words or segment_words[0] != "rm":
            return False
    flags = [w for w in segment_words[1:] if w.startswith("-")]
    short = "".join(w[1:] for w in flags if not w.startswith("--")).lower()
    recursive = "r" in short or "--recursive" in flags
    force = "f" in short or "--force" in flags
    if not (recursive and force):
        return False
    home = os.path.expanduser("~").rstrip("/")
    for target in (w for w in segment_words[1:] if not w.startswith("-")):
        t = target.rstrip("/") if target != "/" else "/"
        if t in ("/", "~", ".", "..", "*", "/*", "~/*", "./*", "$HOME", "${HOME}", "$HOME/*", home, home + "/*", ""):
            return True
        if t.startswith("/") and len([p for p in t.split("/") if p]) <= 1:  # /etc, /usr, /Users ...
            return True
    return False


def block(reason: str) -> None:
    print(f"Blocked by the ai-layer secrets guard: {reason}", file=sys.stderr)
    sys.exit(2)


def check_bash(command: str, cwd: str | None) -> None:
    for segment in SEGMENT_SPLIT.split(command):
        ws = words(segment.strip())
        if not ws:
            continue
        head = PurePath(ws[0]).name
        # A redirect is not a word boundary for shlex, so look at raw tokens too.
        tokens = [t for w in ws for t in re.split(r"[<>=]", w) if t]
        named = [t for t in tokens if is_secret_file(t)]
        if named and (head not in DOTENV_SAFE_COMMANDS or re.search(r">\s*\S*\.env", segment)):
            block("this command reads or writes a .env or credential file, which puts live secrets in the "
                  "conversation. Use the committed template (.env.example), or ask a person.")
        if catastrophic_rm(ws):
            block("this is a recursive force-delete aimed at root, home, the parent directory or the whole "
                  "working directory. Name the specific path to delete.")
        if head == "git" and "commit" in ws:
            found = findings(commit_text(command, ws, cwd))
            if found:
                block(f"this commit would add {', '.join(found)}. Remove it or unstage the file before committing.")


def main() -> None:
    if os.environ.get("AI_LAYER_GUARD", "").lower() in ("off", "0", "false"):
        sys.exit(0)
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        sys.exit(0)
    tool_input = event.get("tool_input") or {}
    cwd = event.get("cwd")

    if mode == "read":
        path = str(tool_input.get("file_path") or tool_input.get("path") or "")
        if path and is_secret_file(path):
            block(f"{path} is a .env or credential file. Reading it puts live secrets in the conversation. "
                  "Use the committed template (.env.example), or ask a person.")
    elif mode == "write":
        path = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
        if is_dotenv(path):
            block(f"{path} is a .env file. Secrets are set by a person, never written by the agent.")
        found = findings(written_text(tool_input))
        if found:
            block(f"the change to {path} contains {', '.join(found)}. Use an environment variable or a placeholder.")
    elif mode == "bash":
        check_bash(str(tool_input.get("command", "")), cwd)
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as error:  # a bug in the guard
        if os.environ.get("AI_LAYER_GUARD_STRICT") == "1":
            print(f"Blocked by the ai-layer secrets guard: the guard itself failed ({type(error).__name__}).", file=sys.stderr)
            sys.exit(2)
        print(f"ai-layer secrets guard error, call allowed: {type(error).__name__}: {error}", file=sys.stderr)
        sys.exit(0)
