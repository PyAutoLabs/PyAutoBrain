#!/usr/bin/env python3
"""PreToolUse gate for shift workers: no steering comments, RAL submits or rulings.

Motivation (phase 5 review, finding 5): a shift's workers post GitHub
comments under the human's own login, so the watcher's login check cannot
tell a worker's `/go <packet>` from the human's. The human ruled (2026-12-20)
that the worker side is closed by this hook instead. It is active only in a
shift session (`PYAUTO_SHIFT_WORKER=1`, set by the watcher for every worker,
close-out and submit session); a human's own session is never judged.

In a shift session it refuses:

(a) a comment posted or edited whose body's first non-empty line opens with
    a steering verb (`/pause`, `/go`, … — `agents/conductors/batch/
    _steer_commands.py`, the list the watcher parses with). Judged on Bash
    `gh issue comment`, `gh pr comment`, `gh pr review` (`--body`/`-b`,
    `--body=`, `--body-file`/`-F` files, a heredoc fed as `-`), `gh api`
    writing to a `.../comments` endpoint (`-f body=`, `-F body=@file`,
    `--raw-field`, `--input` JSON), and any `mcp__…comment…`/`…review…` tool
    (every string field of its input);
(b) any `hpc/sync act …`, and `ral_packet.py submit <packet>` /
    `pyauto-brain ral-packet submit <packet>`, unless the session is that
    packet's submit session: `PYAUTO_RAL_SUBMIT_SESSION` (set by the
    watcher's `spawn_packet` for that session alone) must equal the packet
    id in the command (`hpc/sync act` only needs the marker set; the packet
    CLI runs it itself, out of this hook's sight);
(c) `pyauto-brain adaptation rule|withdraw` and `bin/adaptation.py
    rule|withdraw` (direct or through a Python interpreter): a verdict is
    the human's ruling in their own words, and only the human withdraws a
    proposal or verdict (PyAutoBrain#880; `process_adaptation.rule` and
    `withdraw` refuse in a shift session too).

Unlike the scheduler guard this one fails CLOSED in a shift session: an
unreadable payload, shell it cannot parse, a body it cannot see (`-` from a
pipe, an unreadable file, a `$(…)` first line) is refused. Outside a shift
session everything is allowed. There is no escape hatch: the human posts
`/go` from their own session, which this hook never judges.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE.parent / "agents" / "conductors" / "batch"))
import _steer_commands as sc  # noqa: E402 — the one list of steering verbs
import scheduler_action_guard as sag  # noqa: E402 — its shell clause walker

WORKER_ENV = "PYAUTO_SHIFT_WORKER"
MCP_COMMENT = re.compile(r"^mcp__.*(comment|review)", re.IGNORECASE)
_GH_COMMENT = {("issue", "comment"), ("pr", "comment"), ("pr", "review")}
#: `gh api` options that send a field, so the call writes (POST by default).
_API_FIELDS = ("-f", "-F", "--field", "--raw-field")

STEER_REASON = (
    "A shift worker may not post or edit a comment whose first line is the "
    "steering command `/{verb}`: workers post under the human's login, so the "
    "watcher would enact it as the human's (AUTONOMY.md, \"RAL packets, `/go` "
    "and the shared allowance\"). Steering is the human's alone; put the "
    "command anywhere but the first line if you are only quoting it."
)
SUBMIT_REASON = (
    "`{what}` runs only in the RAL packet submit session the watcher starts "
    "after the human's `/go {packet}` ({env} must name that packet; it is {have}). "
    "A worker parks a packet (`ral-packet park`) and stops; it never submits."
)
ADAPTATION_REASON = (
    "A shift worker may not run `adaptation {verb}`: a verdict is the human's "
    "ruling in their own words, recorded from the human's own session, and only "
    "the human withdraws a proposal or verdict. A worker ends at `adaptation "
    "propose` and its proposal PR."
)
#: The `adaptation` verbs only the human's session runs.
HUMAN_ADAPTATION_VERBS = ("rule", "withdraw")
BLIND_REASON = (
    "A shift worker's comment must carry its body where this guard can read it "
    "(--body, or --body-file with a readable file or a heredoc): {why}."
)


class Blind(Exception):
    """A body or command this guard cannot see: refused in a shift session."""


def _read(path: str, heredocs: list[str]) -> str:
    if path == "-":
        if not heredocs:
            raise Blind("the body comes from stdin, not a heredoc")
        return "\n".join(heredocs)
    try:
        return Path(os.path.expanduser(path)).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise Blind(f"cannot read the body file {path}: {e}") from e


def _steer(body: str) -> str:
    first = sc.first_line(body)
    if "$(" in first or first.startswith("$"):
        raise Blind("the body's first line is built by the shell")
    return sc.starts_with_command(body)


def _opt(args: list[str], names: tuple[str, ...]) -> list[str]:
    """Every value of the options `names` (`--x v`, `--x=v`, `-x v`)."""
    out = []
    for k, a in enumerate(args):
        for n in names:
            if a == n and k + 1 < len(args):
                out.append(args[k + 1])
            elif n.startswith("--") and a.startswith(n + "="):
                out.append(a[len(n) + 1:])
    return out


def _gh(args: list[str], heredocs: list[str]) -> str | None:
    """A steering verb a `gh` call would post, or None."""
    words = [a for a in args if not a.startswith("-")]
    if tuple(words[:2]) in _GH_COMMENT:
        bodies = _opt(args, ("--body", "-b"))
        bodies += [_read(f, heredocs) for f in _opt(args, ("--body-file", "-F"))]
        if not bodies:
            raise Blind(f"`gh {' '.join(words[:2])}` with no --body or --body-file")
        for b in bodies:
            verb = _steer(b)
            if verb:
                return verb
        return None
    if words[:1] == ["api"] and any("comments" in a for a in args):
        method = (_opt(args, ("-X", "--method")) or ["GET"])[-1].upper()
        fields = _opt(args, _API_FIELDS)
        inputs = _opt(args, ("--input",))
        if method == "GET" and not fields and not inputs:
            return None
        bodies = []
        for f in fields:
            key, _, val = f.partition("=")
            if key == "body":
                bodies.append(_read(val[1:], heredocs) if val.startswith("@") else val)
        for f in inputs:
            try:
                data = json.loads(_read(f, heredocs))
            except ValueError as e:
                raise Blind(f"--input {f} is not JSON") from e
            if isinstance(data, dict) and isinstance(data.get("body"), str):
                bodies.append(data["body"])
        if method in ("POST", "PATCH", "PUT") or fields or inputs:
            if not bodies and method != "DELETE":
                raise Blind("a `gh api` comment write with no body field")
        for b in bodies:
            verb = _steer(b)
            if verb:
                return verb
    return None


def _packet_after_submit(args: list[str]) -> str | None:
    """`[--slot S] submit <packet>`: the packet, or None when not a submit."""
    k = 0
    while k < len(args):
        if args[k] == "--slot":
            k += 2
        elif args[k].startswith("--slot="):
            k += 1
        elif args[k] == "submit":
            rest = [a for a in args[k + 1:] if not a.startswith("-")]
            return rest[0] if rest else ""
        else:
            return None
    return None


def _submit(tokens: list[str], i: int) -> tuple[str, str | None] | None:
    """(what, packet or None) when `tokens[i:]` is a RAL submit, else None."""
    word, base = tokens[i], os.path.basename(tokens[i])
    rest = tokens[i + 1:]
    if word.endswith("hpc/sync") or (base == "sync" and "hpc" in word):
        if rest[:1] == ["act"]:
            return "hpc/sync act", None
        return None
    if sag._PYTHON.match(base) and rest and os.path.basename(rest[0]) == "ral_packet.py":
        base, rest = "ral_packet.py", rest[1:]
    if base == "ral_packet.py":
        pk = _packet_after_submit(rest)
        return ("ral_packet.py submit", pk) if pk is not None else None
    if base == "pyauto-brain" and rest[:1] == ["ral-packet"]:
        pk = _packet_after_submit(rest[1:])
        return ("pyauto-brain ral-packet submit", pk) if pk is not None else None
    return None


def _adaptation(tokens: list[str], i: int) -> str | None:
    """The human-only `adaptation` verb `tokens[i:]` runs, or None."""
    base, rest = os.path.basename(tokens[i]), tokens[i + 1:]
    if sag._PYTHON.match(base) and rest and os.path.basename(rest[0]) == "adaptation.py":
        base, rest = "adaptation.py", rest[1:]
    if base == "pyauto-brain" and rest[:1] == ["adaptation"]:
        rest = rest[1:]
    elif base != "adaptation.py":
        return None
    verb = next((a for a in rest if not a.startswith("-")), "")
    return verb if verb in HUMAN_ADAPTATION_VERBS else None


def _clause(tokens: list[str], heredocs: list[str], depth: int) -> str | None:
    i = 0
    while i < len(tokens):
        word, base = tokens[i], os.path.basename(tokens[i])
        if sag._ASSIGNMENT.match(word) or word in sag._PREFIXES or word == "$":
            i += 1
        elif base in sag._OPTION_WRAPPERS:
            i = sag._skip_options(tokens, i + 1, *sag._OPTION_WRAPPERS[base])
            while i < len(tokens) and sag._ASSIGNMENT.match(tokens[i]):
                i += 1
        elif base == "ssh":
            return _judge(sag._ssh_remote(tokens, i + 1), depth + 1)
        elif base in sag._SHELLS:
            j = sag._skip_options(tokens, i + 1, "")
            if any("c" in t for t in tokens[i + 1:j] if not t.startswith("--")):
                return _judge(tokens[j] if j < len(tokens) else "", depth + 1)
            return None
        elif base == "eval":
            return _judge(" ".join(tokens[i + 1:]), depth + 1)
        else:
            break
    if i >= len(tokens):
        return None
    if os.path.basename(tokens[i]) == "gh":
        verb = _gh(tokens[i + 1:], heredocs)
        return STEER_REASON.format(verb=verb) if verb else None
    verb = _adaptation(tokens, i)
    if verb:
        return ADAPTATION_REASON.format(verb=verb)
    sub = _submit(tokens, i)
    if sub:
        what, packet = sub
        have = os.environ.get(sc.SUBMIT_SESSION_ENV, "")
        if not have or (packet is not None and packet != have):
            return SUBMIT_REASON.format(what=what, packet=packet or "<packet>",
                                        env=sc.SUBMIT_SESSION_ENV, have=repr(have) or "unset")
    return None


def _heredoc_bodies(command: str) -> list[str]:
    out, lines, i = [], command.split("\n"), 0
    while i < len(lines):
        m = sag._HEREDOC.search(lines[i])
        i += 1
        if not m:
            continue
        body = []
        while i < len(lines) and lines[i].strip() != m.group(2):
            body.append(lines[i])
            i += 1
        i += 1
        out.append("\n".join(body))
    return out


def _judge(command: str, depth: int = 0) -> str | None:
    if depth > 8:
        raise Blind("nested too deep")
    heredocs = _heredoc_bodies(command)
    stripped, executed = sag._strip_heredocs(command)
    for clause in sag._clauses(stripped):
        found = _clause(clause, heredocs, depth)
        if found:
            return found
    for body in executed:
        found = _judge(body, depth + 1)
        if found:
            return found
    return None


def check_command(command: str) -> str | None:
    """A denial reason for a shift worker's Bash command, or None."""
    try:
        return _judge(command)
    except Blind as e:
        return BLIND_REASON.format(why=e)
    except ValueError:
        return "Shell this guard cannot parse is refused in a shift session (fail closed)."


def check_mcp(tool_name: str, tool_input: dict) -> str | None:
    """A denial reason for an MCP comment/review tool, or None."""
    if not MCP_COMMENT.search(tool_name):
        return None
    for value in tool_input.values():
        if isinstance(value, str):
            try:
                verb = _steer(value)
            except Blind as e:
                return BLIND_REASON.format(why=e)
            if verb:
                return STEER_REASON.format(verb=verb)
    return None


def check_payload(raw: str) -> str | None:
    """The whole hook: a denial reason, or None to allow."""
    if os.environ.get(WORKER_ENV) != "1":
        return None
    try:
        payload = json.loads(raw)
    except ValueError:
        return "Unreadable hook input is refused in a shift session (fail closed)."
    if not isinstance(payload, dict) or not isinstance(payload.get("tool_input") or {}, dict):
        return "Unreadable hook input is refused in a shift session (fail closed)."
    name = str(payload.get("tool_name") or "")
    tool_input = payload.get("tool_input") or {}
    if name == "Bash":
        return check_command(str(tool_input.get("command") or ""))
    return check_mcp(name, tool_input)


def main() -> None:
    raw = sys.stdin.read()
    try:
        reason = check_payload(raw)
    except Exception as e:  # noqa: BLE001
        reason = (None if os.environ.get(WORKER_ENV) != "1" else
                  f"The shift worker guard failed ({type(e).__name__}); refused (fail closed).")
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": reason}}))
    sys.exit(0)


if __name__ == "__main__":
    main()
