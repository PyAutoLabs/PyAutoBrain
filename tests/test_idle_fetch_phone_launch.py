"""Launching a shift from the phone (physiology-life p6c, PyAutoBrain#843).

AUTONOMY.md "The watcher's network surface", amendment 2026-12-09: while no
brief is open, the watcher may run one read-only `git fetch` of PyAutoMind
`main` at most every 5 minutes; it never pulls or writes the shared checkout,
and does nothing while `STOP` exists. A brief so found is ticked from
`origin/main` content, never the working tree.

Witness (4): a brief pushed only from a second clone (a bare remote and two
clones) is found and ticked by an idle watcher within one fetch interval, and
the watcher's checkout stays clean. Fictional fixtures; nothing reaches GitHub.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import test_orchestrator_preflight as pf  # noqa: E402 — origin + brief fixtures
from test_orchestrator_preflight import orch  # noqa: E402

NOW = pf.NOW
MIN = pf.MIN
NAME = "2026-11-04-am"


def _state(mind: Path) -> tuple[str, str, str]:
    """HEAD, the index and the working tree status of the watcher's checkout."""
    def out(*args):
        return subprocess.run(["git", "-C", str(mind), *args], capture_output=True,
                              text=True, check=True).stdout
    return out("rev-parse", "HEAD"), out("ls-files", "-s"), \
        out("status", "--porcelain", "--untracked-files=all")


def _origin_main(mind: Path) -> str:
    return subprocess.run(["git", "-C", str(mind), "rev-parse", "origin/main"],
                          capture_output=True, text=True, check=True).stdout.strip()


def test_witness_4_a_brief_pushed_elsewhere_opens_within_one_fetch_interval(
        tmp_path, monkeypatch):
    monkeypatch.setenv(orch.FAKE_ENV, "1")
    phone, mind = pf._origin(tmp_path, {})        # `phone`: the second clone
    home = tmp_path / "home"
    before = _state(mind)
    t0 = NOW - 10 * MIN
    # The idle watcher: nothing open; its first firing fetches (nothing new).
    r = orch.watch(mind, home=home, now=t0)
    assert r["action"] == "idle" and r["idle_fetch"]["ok"] is True, r
    # The brief is pushed from the other clone only.
    pf._push(phone, {NAME: (t0 + MIN, NOW + 150 * MIN)})
    # Inside the interval: no fetch, so not seen yet.
    r = orch.watch(mind, home=home, now=t0 + 2 * MIN)
    assert r["action"] == "idle" and "idle_fetch" not in r, r
    # One interval after the last fetch: fetched, found and ticked.
    r = orch.watch(mind, home=home, now=t0 + 5 * MIN)
    assert r["idle_fetch"]["ok"] is True
    assert list(r["ticked"]) == [NAME], r
    assert r["ticked"][NAME]["action"] == "ticked"
    # Ticked from origin/main's content, copied into its slot.
    shown = subprocess.run(["git", "-C", str(mind), "show", f"origin/main:batches/{NAME}.md"],
                           capture_output=True, text=True, check=True).stdout
    assert (home / NAME / f"{NAME}.md").read_text() == shown
    # The watcher's checkout is untouched: same HEAD and index, a clean tree,
    # and the brief is not in the working tree.
    assert _state(mind) == before
    assert _state(mind)[2] == ""
    assert not (mind / "batches" / f"{NAME}.md").exists()
    # The brief is open now: no further idle fetch while it runs.
    r = orch.watch(mind, home=home, now=NOW)
    assert "idle_fetch" not in r and list(r["ticked"]) == [NAME]
    stamp = json.loads((home / orch.IDLE_FETCH_FILE).read_text())
    assert stamp == {"at": "2026-11-04T08:55:00Z", "ok": True}


def test_the_idle_fetch_does_nothing_while_stop_exists(tmp_path, monkeypatch):
    phone, mind = pf._origin(tmp_path, {})
    home = tmp_path / "home"
    home.mkdir()
    (home / orch.STOP_FILE).write_text("stopped by hand\n")
    pf._push(phone, {NAME: (NOW - 30 * MIN, NOW + 150 * MIN)})
    ref = _origin_main(mind)
    r = orch.watch(mind, home=home, now=NOW)
    assert r["action"] == "idle" and "idle_fetch" not in r
    assert _origin_main(mind) == ref                  # no fetch: the ref did not move
    assert not (home / orch.IDLE_FETCH_FILE).exists()


def test_the_idle_fetch_can_be_turned_off(tmp_path, monkeypatch):
    monkeypatch.setenv(orch.IDLE_FETCH_ENV, "off")
    phone, mind = pf._origin(tmp_path, {})
    pf._push(phone, {NAME: (NOW - 30 * MIN, NOW + 150 * MIN)})
    r = orch.watch(mind, home=tmp_path / "home", now=NOW)
    assert r["action"] == "idle" and "idle_fetch" not in r


def test_no_idle_fetch_while_a_brief_is_open(tmp_path, monkeypatch):
    monkeypatch.setenv(orch.FAKE_ENV, "1")
    _, mind = pf._origin(tmp_path, {NAME: (NOW - 30 * MIN, NOW + 150 * MIN)})
    calls = []
    monkeypatch.setattr(orch._mind_writer, "fetch", lambda repo, *a, **k: calls.append(repo))
    home = tmp_path / "home"
    assert orch.brief_open_on_ref(mind, NOW, home) is True
    assert orch.idle_fetch(mind, NOW, home) is None
    assert calls == []
    # A late brief is not open: the idle fetch may run beside its late sweep.
    late = NOW + 160 * MIN
    assert orch.brief_open_on_ref(mind, late, home) is False
    assert orch.idle_fetch(mind, late, home)["ok"] is True and len(calls) == 1


def test_a_failed_fetch_is_recorded_and_not_retried_inside_the_interval(tmp_path,
                                                                         monkeypatch):
    _, mind = pf._origin(tmp_path, {})
    calls = []

    def fail(repo, *a, **k):
        calls.append(repo)
        raise orch._mind_writer.MindWriteError("network unreachable")
    monkeypatch.setattr(orch._mind_writer, "fetch", fail)
    home = tmp_path / "home"
    rec = orch.idle_fetch(mind, NOW, home)
    assert rec == {"at": "2026-11-04T09:00:00Z", "ok": False, "error": "network unreachable"}
    assert orch.idle_fetch(mind, NOW + 4 * MIN, home) is None
    assert orch.idle_fetch(mind, NOW + 5 * MIN, home)["ok"] is False
    assert len(calls) == 2


def test_a_mind_that_is_not_a_git_checkout_is_never_fetched(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(orch._mind_writer, "fetch", lambda repo, *a, **k: calls.append(repo))
    plain = tmp_path / "mind"
    plain.mkdir()
    assert orch.idle_fetch(plain, NOW, tmp_path / "home") is None and calls == []
