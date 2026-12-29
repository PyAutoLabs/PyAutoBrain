"""Suite-wide isolation for tests that drive bin/pyauto-brain.

In a remote session (CLAUDE_CODE_REMOTE=true) the dispatcher runs PyAutoMind's
session bootstrap before every verb. That bootstrap honours a declared
PYAUTO_ROOT and registers a `.claude/` hook there, so a test pointing
PYAUTO_ROOT at a tmp fixture would have the fixture rewritten under it (an
extra `.claude` sibling) and pay the bootstrap's cost on every subprocess.
Tests never want the real bootstrap; tests/test_session_bootstrap_dispatch.py
removes this variable explicitly to exercise it against a stub.
"""

from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def _no_session_bootstrap(monkeypatch):
    monkeypatch.setenv("PYAUTO_SKIP_BOOTSTRAP", "1")


@pytest.fixture(autouse=True)
def _no_real_heart_lane(monkeypatch):
    """`batch brief --new` runs the keep-Heart-green lane (PyAutoBrain#625),
    which reads the live Heart and writes a state file. Off in tests unless a
    test asks for it (`--green`, with a saved `--heart-json` and `--home`)."""
    monkeypatch.setenv("PYAUTO_HEART_GREEN", "off")


@pytest.fixture(autouse=True)
def _no_task_worktree_paths(monkeypatch):
    """A task worktree's `activate.sh` (written by `bin/worktree.sh`) exports
    the organ paths below, and resolvers honour them as hard overrides (e.g.
    `_hygiene_repos.candidate_map_paths` and `PYAUTO_MIND`). CI sets none of
    them, so start every test from CI's environment; a test that needs one
    sets it itself (PyAutoBrain#677)."""
    for name in ("PYAUTO_TASK", "PYAUTO_ROOT", "PYAUTO_BRAIN", "PYAUTO_MIND",
                 "PYAUTO_HEART", "PYAUTO_HANDS"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _no_real_memory(monkeypatch, tmp_path_factory):
    """Intake cites the workspace's PyAutoMemory in the prompts it files, so a
    test filing into a tmp Mind would read the developer's real one. Point it
    at nothing; a test that wants citations deletes the variable and sets
    `PYAUTO_ROOT` to its own fixture (PyAutoBrain#723)."""
    monkeypatch.setenv("PYAUTO_MEMORY",
                       str(tmp_path_factory.getbasetemp() / "no_memory"))


@pytest.fixture(autouse=True)
def _no_real_launch_probes(monkeypatch):
    """M3.6a (PyAutoBrain#659): `brief --check` and the watcher's first tick
    run `claude auth status --json`, and `brief --new --out` makes one `gh
    issue create`. Both off in tests; a test that wants them deletes the
    variable and puts a fake `claude` / `gh` on PATH."""
    monkeypatch.setenv("PYAUTO_LOGIN_PROBE", "off")
    monkeypatch.setenv("PYAUTO_BRIEF_ISSUE", "off")
    # `brief --check` on a brief that grants `ral` runs one BatchMode ssh.
    monkeypatch.setenv("PYAUTO_RAL_PROBE", "off")
    # `brief --new` derives `lanes:` from the host (WSL data mount, a visible
    # GPU); off, it writes the defaults on every machine. A test that wants
    # the probe deletes the variable and patches `_batch._wsl_data_visible` /
    # `_batch._gpu_visible`.
    monkeypatch.setenv("PYAUTO_HOST_PROBE", "off")
    # `brief --check` reads Heart at the launch (R1, PyAutoBrain#727); a test
    # that wants it passes a saved `--heart-json`.
    monkeypatch.setenv("PYAUTO_HEART_PROBE", "off")


@pytest.fixture(autouse=True)
def _no_real_board_dispatch(monkeypatch):
    """A closing shift starts the board workflow on GitHub (PyAutoBrain#914).
    Off in tests, subprocesses included; a test that wants it deletes the
    variable and fakes `_sweep.run_gh`."""
    monkeypatch.setenv("PYAUTO_BOARD_DISPATCH", "off")


@pytest.fixture(autouse=True)
def _no_real_github(monkeypatch):
    """The shift watcher's GitHub seams never reach GitHub from a test
    (PyAutoBrain#610 Witness 5: the suite passes offline). A test that passes
    its own `run=` still exercises the real function against that fake."""
    import sys

    orch = sys.modules.get("_orchestrator")
    digest = sys.modules.get("_digest")
    if orch is not None:
        real_state, real_comment = orch.gh_pr_state, orch.gh_comment
        monkeypatch.setattr(orch, "gh_pr_state", lambda url, run=None:
                            real_state(url, run=run) if run else None)
        monkeypatch.setattr(orch, "gh_comment", lambda issue, body, run=None:
                            real_comment(issue, body, run=run) if run else
                            {"posted": False, "retry": False, "error": "offline (tests)"})
        real_login = orch.gh_login
        monkeypatch.setattr(orch, "gh_login", lambda run=None:
                            real_login(run=run) if run else None)
        # PyAutoBrain#622: the status comment's edit and the steering read.
        real_edit, real_read = orch.gh_comment_edit, orch.gh_issue_comments
        monkeypatch.setattr(orch, "gh_comment_edit", lambda url, body, run=None:
                            real_edit(url, body, run=run) if run else
                            {"edited": False, "error": "offline (tests)"})
        monkeypatch.setattr(orch, "gh_issue_comments", lambda issue, since, run=None:
                            real_read(issue, since, run=run) if run else None)
        monkeypatch.delenv(orch.MENTION_ENV, raising=False)
        monkeypatch.delenv(orch.GH_TOKEN_ENV, raising=False)
        for key in ("PYAUTO_SHIFT_APP_ID", "PYAUTO_SHIFT_APP_INSTALLATION_ID",
                    "PYAUTO_SHIFT_APP_KEY"):     # PyAutoBrain#630
            monkeypatch.delenv(key, raising=False)
    sweep = sys.modules.get("_sweep")
    if sweep is not None:
        # M3.7e: the sweep's `gh workflow run`, `gh run list`, `gh run
        # download` and compare reads are offline; a test fakes `run_gh`.
        import subprocess

        monkeypatch.setattr(sweep, "run_gh", lambda argv, timeout=120:
                            subprocess.CompletedProcess(argv, 1, "", "offline (tests)"))
        # Off unless a test configures it: an unreadable run list fails
        # closed (it blocks every close-out), so offline it must not be on.
        if orch is not None:
            monkeypatch.setattr(orch, "_sweep_cfg", lambda: {})
    if digest is not None:
        real_health = digest.pr_health
        monkeypatch.setattr(digest, "pr_health", lambda url, run=None:
                            real_health(url, run=run) if run else "UNKNOWN")


@pytest.fixture
def shift_held_open(monkeypatch):
    """Keep a shift open to `review-at:` (M3.7c, PyAutoBrain#690): for a test of
    mechanics across ticks after the shift has nothing left that would start
    or run — a PR waiting behind a refused one, a parked worker, an answered
    question. Without it the watcher closes the shift early on that tick
    (tests/test_watcher_latency.py)."""
    import sys

    orch = sys.modules.get("_orchestrator")
    if orch is not None:
        monkeypatch.setattr(orch, "early_close_ready", lambda *a, **k: False)


@pytest.fixture(autouse=True)
def _no_shift_environment():
    """A shift worker running this suite carries its own `PYAUTO_SHIFT_*`
    (PyAutoBrain#724): its brief trips the ledger/brief slot guard of a test
    that points `PYAUTO_SHIFT_LEDGER_DIR` at a tmp slot, and its task name is
    taken for the test's. A test that wants one sets it itself. Not through
    the test's own `monkeypatch`, whose `undo()` would bring them back."""
    with pytest.MonkeyPatch.context() as mp:
        for name in [n for n in os.environ if n.startswith("PYAUTO_SHIFT_")]:
            mp.delenv(name)
        yield


@pytest.fixture(autouse=True)
def _no_real_dna_caps(monkeypatch, tmp_path_factory):
    """The hygiene `deps` mode fetches PyAutoDNA's published `caps.json`
    (M5b, PyAutoBrain#782). Every test reads a saved record instead — by
    default one that does not exist, which reads `partial`, never clean. A
    test that wants a record points `HYGIENE_DEPS_CAPS_JSON` at its own."""
    missing = tmp_path_factory.getbasetemp() / "no_caps.json"
    monkeypatch.setenv("HYGIENE_DEPS_CAPS_JSON", str(missing))
