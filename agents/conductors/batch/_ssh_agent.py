"""The ssh-agent socket a shift worker should use (PyAutoBrain#798, ruling R7).

A watcher-started worker, and the daemon spare that hosts it, has no
`SSH_AUTH_SOCK`: the human's agent comes from `keychain` in the interactive
`.bashrc`, and the systemd user unit that runs the watcher never reads that.
Without the agent, ssh cannot use the passphrase-protected key and the RAL
jump host refuses the worker.

`keychain` writes the live socket to `~/.keychain/<hostname>-sh` as
`SSH_AUTH_SOCK=<path>; export SSH_AUTH_SOCK;`, and the path changes each boot.
So the socket is read on every call, never cached. It is a path, not a
secret: holding it lets a process ask the agent to sign, which the worker is
meant to do anyway, and it reveals no key material.

The boot limit: until an interactive terminal has run keychain (and the
passphrase was typed) since boot, the file names a dead socket or none, and
workers cannot reach RAL.
"""

from __future__ import annotations

import os
import re
import socket
import stat

#: One `SSH_AUTH_SOCK=<absolute path>;` line, as keychain writes it.
_SOCK_RE = re.compile(r"^SSH_AUTH_SOCK=(/[^;\s'\"`$]+);")
#: A keychain file is a few lines; anything bigger is not one.
_MAX_BYTES = 4096


def _is_socket(path: str) -> bool:
    try:
        return stat.S_ISSOCK(os.stat(path).st_mode)
    except (OSError, ValueError):
        return False


def keychain_file(home: str, hostname: str) -> str:
    return os.path.join(home, ".keychain", f"{hostname}-sh")


def keychain_sock(home: str | None, hostname: str | None = None) -> str | None:
    """The socket named in `<home>/.keychain/<hostname>-sh` when it is a live
    socket, else None. Never raises."""
    if not home:
        return None
    try:
        host = hostname or socket.gethostname()
        with open(keychain_file(home, host), encoding="utf-8", errors="replace") as fh:
            text = fh.read(_MAX_BYTES + 1)
    except (OSError, ValueError):
        return None
    if len(text) > _MAX_BYTES:
        return None
    for line in text.splitlines():
        m = _SOCK_RE.match(line.strip())
        if m:
            path = m.group(1)
            return path if _is_socket(path) else None
    return None


def agent_sock(base_env=None, home: str | None = None,
               hostname: str | None = None) -> str | None:
    """The `SSH_AUTH_SOCK` a worker should carry: keychain's socket when it is
    live, else `base_env`'s own `SSH_AUTH_SOCK` when that is a live socket,
    else None. `home` defaults to `base_env`'s `HOME` (no `HOME`, no keychain
    lookup); `hostname` to this machine's. Never raises."""
    base_env = os.environ if base_env is None else base_env
    try:
        if home is None:
            home = str(base_env.get("HOME") or "").strip() or None
        found = keychain_sock(home, hostname)
        if found:
            return found
        own = str(base_env.get("SSH_AUTH_SOCK") or "").strip()
        return own if own and _is_socket(own) else None
    except Exception:  # noqa: BLE001 — a helper for env assembly must never break a spawn
        return None
