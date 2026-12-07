"""Shift workers get keychain's ssh-agent socket (PyAutoBrain#798, ruling R7).

A watcher-started worker had no `SSH_AUTH_SOCK`, so ssh to RAL failed at the
jump host, while the launch probe, run in the human's chat, said "ok". Now
`shift_env` and `worker_env` carry keychain's live socket, read per call, and
the probe runs with the env a worker gets. Fixtures use a fictional host name
and a real unix socket bound in tmp_path; no ssh is run.
"""

from __future__ import annotations

import shutil
import socket
import subprocess
from types import SimpleNamespace

import pytest

from _shift_fixtures import BATCH, BRAIN  # noqa: F401 — sets sys.path
import _orchestrator as orch  # noqa: E402
import _ral  # noqa: E402
import _ssh_agent  # noqa: E402

HOST = "example-host"


@pytest.fixture
def live_sock():
    """A real listening unix socket (short path: AF_UNIX has a ~100-byte limit)."""
    import tempfile
    d = tempfile.mkdtemp(prefix="sa-")
    path = f"{d}/agent.1"
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(path)
    s.listen(1)
    yield path
    s.close()
    shutil.rmtree(d, ignore_errors=True)


def _keychain(home, sock_path: str, host: str = HOST):
    d = home / ".keychain"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{host}-sh").write_text(f"SSH_AUTH_SOCK={sock_path}; export SSH_AUTH_SOCK;\n")


# --- the helper ---------------------------------------------------------------------

def test_keychain_socket_is_returned_when_live(tmp_path, live_sock):
    _keychain(tmp_path, live_sock)
    assert _ssh_agent.agent_sock({"HOME": str(tmp_path)}, hostname=HOST) == live_sock


def test_a_stale_or_non_socket_keychain_path_is_omitted(tmp_path):
    _keychain(tmp_path, str(tmp_path / "gone" / "agent.9"))       # no such path
    assert _ssh_agent.agent_sock({"HOME": str(tmp_path)}, hostname=HOST) is None
    plain = tmp_path / "plain_file"
    plain.write_text("x")
    _keychain(tmp_path, str(plain))                                 # exists, not a socket
    assert _ssh_agent.agent_sock({"HOME": str(tmp_path)}, hostname=HOST) is None


def test_garbage_or_missing_keychain_file_never_raises(tmp_path, live_sock):
    assert _ssh_agent.agent_sock({"HOME": str(tmp_path)}, hostname=HOST) is None
    d = tmp_path / ".keychain"
    d.mkdir()
    (d / f"{HOST}-sh").write_text(f"SSH_AUTH_SOCK=$(rm -rf ~){live_sock}; export\n")
    assert _ssh_agent.agent_sock({"HOME": str(tmp_path)}, hostname=HOST) is None
    (d / f"{HOST}-sh").write_bytes(b"\xff\xfe" * 5000)
    assert _ssh_agent.agent_sock({"HOME": str(tmp_path)}, hostname=HOST) is None
    assert _ssh_agent.agent_sock({}, hostname=HOST) is None        # no HOME, no lookup


def test_the_callers_live_socket_is_the_fallback(tmp_path, live_sock):
    base = {"HOME": str(tmp_path), "SSH_AUTH_SOCK": live_sock}
    assert _ssh_agent.agent_sock(base, hostname=HOST) == live_sock
    base["SSH_AUTH_SOCK"] = str(tmp_path / "dead.sock")
    assert _ssh_agent.agent_sock(base, hostname=HOST) is None


# --- shift_env / worker_env carry it ------------------------------------------------

def _paths(tmp_path):
    brief = tmp_path / "mind" / "batches" / "2026-12-07-am.md"
    return brief, orch.slot_dir(brief, tmp_path / "shifthome") / "leases"


def test_shift_env_and_worker_env_carry_keychains_socket(tmp_path, live_sock, monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: HOST)
    home = tmp_path / "home"
    _keychain(home, live_sock)
    brief, lease_dir = _paths(tmp_path)
    assert orch.shift_env(lease_dir, brief, base={"HOME": str(home)})["SSH_AUTH_SOCK"] \
        == live_sock
    # worker_env overrides a stale socket the watcher's env carried.
    env = orch.worker_env(lease_dir, base={"HOME": str(home), "SSH_AUTH_SOCK": "/old/x"})
    assert env["SSH_AUTH_SOCK"] == live_sock


def test_no_live_socket_means_no_ssh_auth_sock_in_shift_env(tmp_path, monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: HOST)
    home = tmp_path / "home"
    _keychain(home, str(tmp_path / "gone.sock"))
    brief, lease_dir = _paths(tmp_path)
    assert "SSH_AUTH_SOCK" not in orch.shift_env(lease_dir, brief, base={"HOME": str(home)})


# --- the probe tests the worker's env ---------------------------------------------

def _probe(tmp_path, monkeypatch, rc: int):
    monkeypatch.delenv("PYAUTO_RAL_PROBE", raising=False)
    monkeypatch.setenv("PYAUTO_RAL_SSH_HOST", "example_jump")
    calls = []

    def run(argv, **kw):
        calls.append(kw.get("env"))
        return SimpleNamespace(returncode=rc, stdout="",
                               stderr="" if rc == 0 else "Permission denied (publickey).\n")
    return _ral.probe(tmp_path, run=run), calls


def test_probe_drops_the_callers_socket_when_keychain_has_none(tmp_path, live_sock,
                                                                monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: HOST)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))              # no keychain file
    monkeypatch.setenv("SSH_AUTH_SOCK", live_sock)                  # the chat's own agent
    res, calls = _probe(tmp_path, monkeypatch, rc=255)
    assert calls and calls[0] is not None and "SSH_AUTH_SOCK" not in calls[0]
    assert res["state"] == "failed"
    assert "keychain has not been unlocked since boot" in res["detail"]


def test_probe_uses_keychains_socket(tmp_path, live_sock, monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: HOST)
    home = tmp_path / "home"
    _keychain(home, live_sock)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SSH_AUTH_SOCK", "/the/chats/own.sock")
    res, calls = _probe(tmp_path, monkeypatch, rc=0)
    assert calls[0]["SSH_AUTH_SOCK"] == live_sock and res["state"] == "ok"
    res, _ = _probe(tmp_path, monkeypatch, rc=255)
    assert "keychain" not in res["detail"]                          # an agent was there


def test_probe_stays_a_warning(tmp_path, monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: HOST)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("PYAUTO_RAL_PROBE", raising=False)
    monkeypatch.setenv("PYAUTO_RAL_SSH_HOST", "example_jump")
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: SimpleNamespace(
        returncode=255, stdout="", stderr="denied\n"))
    res, warns = _ral.findings(["any", "ral"], tmp_path)
    assert res["state"] == "failed" and len(warns) == 1
    assert "keychain has not been unlocked since boot" in warns[0]
