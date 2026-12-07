"""Shift reliability 2 (PyAutoBrain#805): the tick reads the brief from
`origin/main`; `worktree.sh` refuses `PYAUTO_WT_FORCE` in a shift session.

Incident 1 of the epic: the watcher ignored a pushed brief because the shared
Mind checkout was behind, held back by a stale uncommitted `active.md` edit,
and the tick read the brief from the working tree. Incident 2: a close-out
worker set `PYAUTO_WT_FORCE=1` to get past `worktree_remove`'s stale-claim
guard.

The watcher's network surface is unchanged (AUTONOMY.md, "The watcher's
network surface"): the brief comes from a local `git show` of the local
`origin/main` ref, with no fetch and no write to the shared checkout.
Fictional fixtures only; nothing reaches GitHub.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

import test_orchestrator_preflight as pf  # noqa: E402 — origin + brief fixtures
from test_orchestrator_preflight import orch  # noqa: E402
import _mind_writer as mw  # noqa: E402 — on sys.path once orch is imported
from _helpers import git_in, hermetic_worktree_env, init_repo, source_worktree

NOW = pf.NOW                                    # 2026-11-04T09:00Z
MIN = pf.MIN
NAME = "2026-11-04-am"


def _git_state(mind: Path) -> tuple[str, str, str, str]:
    """HEAD, the index, the working tree status and the local origin/main."""
    def out(*args):
        return subprocess.run(["git", "-C", str(mind), *args], capture_output=True,
                              text=True, check=True).stdout
    return (out("rev-parse", "HEAD"), out("ls-files", "-s"),
            out("status", "--porcelain", "--untracked-files=all"),
            out("rev-parse", "origin/main"))


def _dirty_and_behind(tmp_path: Path) -> tuple[Path, Path]:
    """(seed, Mind): the brief is pushed and the Mind checkout's local
    origin/main ref has it (a linked worktree pushed it, or a fetch), but the
    working tree is behind that ref and dirty, as in incident 1."""
    seed, mind = pf._origin(tmp_path, {})
    (mind / "active.md").write_text("# Active\n\n## stale-edit\n- status: filed\n")
    pf._push(seed, {NAME: (NOW - 30 * MIN, NOW + 150 * MIN)})
    pf._git(mind, "fetch", "-q", "origin")       # the ref moves; the tree does not
    assert not (mind / "batches" / f"{NAME}.md").exists()
    return seed, mind


@pytest.fixture
def git_calls(monkeypatch):
    """Every git command the watcher runs, recorded on the way through."""
    calls: list[list[str]] = []
    real = subprocess.run

    def spy(argv, *a, **k):
        if isinstance(argv, (list, tuple)) and argv and argv[0] == "git":
            calls.append([str(x) for x in argv])
        return real(argv, *a, **k)

    monkeypatch.setattr(subprocess, "run", spy)
    return calls


# --- (a) the tick reads the brief from origin/main --------------------------------

def test_a_brief_on_origin_ticks_while_the_checkout_is_dirty_and_behind(
        tmp_path, monkeypatch, git_calls):
    monkeypatch.setenv(orch.FAKE_ENV, "1")
    _, mind = _dirty_and_behind(tmp_path)
    before = _git_state(mind)
    home = tmp_path / "home"
    # Reading the brief fetches nothing at all.
    git_calls.clear()                            # the fixture's own git is not the watcher's
    orch.find_briefs(mind, NOW, home=tmp_path / "probe")
    assert not [c for c in git_calls if "fetch" in c], git_calls
    # The one Mind writer's per-shift fetch predates this change and is the
    # doctrine's ("The watcher's network surface"); it is counted, not run,
    # so any other fetch the tick made would show in the spy below.
    writer_fetches: list[Path] = []
    monkeypatch.setattr(orch._mind_writer, "fetch", lambda repo, *a, **k:
                        writer_fetches.append(Path(repo)))
    git_calls.clear()
    r = orch.watch(mind, home=home, now=NOW)
    watcher = list(git_calls)
    assert len(writer_fetches) <= 1
    assert list(r["ticked"]) == [NAME], r
    assert r["ticked"][NAME]["action"] == "ticked"
    copy = home / NAME / f"{NAME}.md"
    shown = subprocess.run(["git", "-C", str(mind), "show", f"origin/main:batches/{NAME}.md"],
                           capture_output=True, text=True, check=True).stdout
    assert copy.read_text() == shown
    # No fetch, no fast-forward or other ref move, and no write to the
    # checkout's working tree or index.
    assert _git_state(mind) == before
    assert not (mind / "batches" / f"{NAME}.md").exists()
    assert any("show" in c for c in watcher), watcher
    verbs = {c[i + 2] for c in watcher for i in range(len(c) - 2) if c[i] == "-C"}
    verbs |= {c[1] for c in watcher if len(c) > 1 and c[1] != "-C"}
    for banned in ("fetch", "pull", "merge", "reset", "checkout", "clean", "stash",
                   "update-ref", "read-tree", "add", "commit", "push"):
        assert banned not in verbs, (banned, [c for c in watcher if banned in c])


def test_the_copy_keeps_one_path_and_follows_origin(tmp_path, monkeypatch):
    seed, mind = _dirty_and_behind(tmp_path)
    home = tmp_path / "home"
    first, _ = orch.find_briefs(mind, NOW, home=home)
    assert first == [home / NAME / f"{NAME}.md"]
    # The brief changes on origin/main (an edit pushed mid-shift): same path,
    # new text, still without a fetch by the watcher.
    (seed / "batches" / f"{NAME}.md").write_text(
        (seed / "batches" / f"{NAME}.md").read_text() + "\n<!-- amended -->\n")
    pf._git(seed, "commit", "-qam", "amend brief")
    pf._git(seed, "push", "-q", "origin", "HEAD:main")
    pf._git(mind, "fetch", "-q", "origin")
    again, _ = orch.find_briefs(mind, NOW + MIN, home=home)
    assert again == first
    assert "<!-- amended -->" in first[0].read_text()


def test_the_copy_names_its_mind_record_for_the_digest(tmp_path):
    _, mind = _dirty_and_behind(tmp_path)
    home = tmp_path / "home"
    (copy,), _ = orch.find_briefs(mind, NOW, home=home)
    assert orch._record_rel(copy, mind) == f"batches/{NAME}.md"
    # A brief inside the checkout still maps by its path; a stray file maps to none.
    assert orch._record_rel(mind / "batches" / "x.md", mind) == "batches/x.md"
    stray = tmp_path / "scratch" / "scratch.md"
    stray.parent.mkdir()
    stray.write_text("x")
    assert orch._record_rel(stray, mind) is None


def test_workers_see_the_copy_as_a_stable_shift_brief_path(tmp_path):
    _, mind = _dirty_and_behind(tmp_path)
    home = tmp_path / "home"
    (copy,), _ = orch.find_briefs(mind, NOW, home=home)
    env = orch.worker_env(home / NAME / "leases", base={}, brief_path=copy)
    assert env["PYAUTO_SHIFT_BRIEF"] == str(copy)
    # `_worktree_release_queued` reads the slot from PYAUTO_SHIFT_BRIEF's stem:
    # the copy's stem is the slot, so this shift's ledger still counts.
    ledger = Path(env["PYAUTO_SHIFT_LEDGER_DIR"])
    mw.queue_op(ledger, {"op": "drop-section", "path": "active.md", "section": "task-x"})
    res = source_worktree("_worktree_release_queued task-x",
                          {**hermetic_worktree_env(tmp_path),
                           "PYAUTO_SHIFT_LEDGER_DIR": str(ledger),
                           "PYAUTO_SHIFT_BRIEF": str(copy)})
    assert res.returncode == 0, res.stderr
    assert "stale" not in res.stderr


def test_the_calibration_gate_still_judges_the_copy_as_its_record(tmp_path, monkeypatch):
    """A copy outside Mind is still the record `batches/<slot>.md` to the
    review-minutes-actual gate: an unmeasured previous record refuses it."""
    monkeypatch.setenv(orch.FAKE_ENV, "1")
    seed, mind = pf._origin(tmp_path, {"2026-11-03-pm": (NOW - 20 * 60 * MIN,
                                                         NOW - 17 * 60 * MIN)})
    pf._push(seed, {NAME: (NOW - 30 * MIN, NOW + 150 * MIN)})
    pf._git(mind, "fetch", "-q", "origin")
    home = tmp_path / "home"
    (copy,), _ = orch.find_briefs(mind, NOW, home=home)
    ok, why, _ = orch.brief_open(copy, mind, NOW)
    assert not ok
    assert "review-minutes-actual: missing on the previous record 2026-11-03-pm.md" in why


# --- (b) worktree.sh refuses the force flag in a shift session -----------------------

def _dirty_worktree(tmp_path: Path) -> tuple[dict, Path]:
    """A task worktree `task-x` of a fictional repo `DemoRepo`, left dirty."""
    main = tmp_path / "main"
    mind = main / "PyAutoMind"
    mind.mkdir(parents=True)
    (mind / "repos.yaml").write_text(
        "repos:\n  DemoRepo:\n    path: DemoRepo\n    package: demo\n")
    repo = init_repo(main / "DemoRepo", remote=tmp_path / "remote.git")
    root = tmp_path / "wt" / "task-x"
    root.mkdir(parents=True)
    git_in(repo, "worktree", "add", "-q", "-b", "feature/task-x", str(root / "DemoRepo"))
    (root / "DemoRepo" / "scratch.txt").write_text("uncommitted\n")
    # The dirty-repo guard reads tracked changes; an untracked file alone is the
    # regenerable-allowlist check's (tests/test_worktree_regenerable.py).
    (root / "DemoRepo" / "README.md").write_text("uncommitted\n")
    env = {**hermetic_worktree_env(tmp_path, main), "PATH": "/usr/bin:/bin"}
    return env, root


def test_force_is_refused_in_a_shift_session(tmp_path):
    env, root = _dirty_worktree(tmp_path)
    res = source_worktree("worktree_remove task-x",
                          {**env, "PYAUTO_WT_FORCE": "1", "PYAUTO_SHIFT_WORKER": "1"})
    assert res.returncode == 1
    assert "refusing PYAUTO_WT_FORCE=1 in a shift session" in res.stderr
    assert "human-only" in res.stderr
    assert (root / "DemoRepo" / "scratch.txt").exists()


def test_force_alone_keeps_todays_behaviour(tmp_path):
    """The human's own shell carries no agent marker (the hermetic env drops the
    caller's CLAUDECODE / PYAUTO_AGENT_SESSION): the flag still works."""
    env, root = _dirty_worktree(tmp_path)
    res = source_worktree("worktree_remove task-x", {**env, "PYAUTO_WT_FORCE": "1"})
    assert res.returncode == 0, res.stderr
    assert not root.exists()


def test_a_shift_session_without_force_meets_the_ordinary_guard(tmp_path):
    env, root = _dirty_worktree(tmp_path)
    res = source_worktree("worktree_remove task-x", {**env, "PYAUTO_SHIFT_WORKER": "1"})
    assert res.returncode == 1
    assert "dirty repos: DemoRepo" in res.stderr
    assert root.exists()



# --- (b2) ... and in an agent session launched from a chat (shift-reliability 2b) ---

@pytest.mark.parametrize("marker, value, named", [
    ("CLAUDECODE", "1", "CLAUDECODE is set"),
    ("PYAUTO_AGENT_SESSION", "1", "PYAUTO_AGENT_SESSION is set"),
    ("PYAUTO_AGENT_SESSION", "codex", "PYAUTO_AGENT_SESSION is set"),
])
def test_force_is_refused_in_an_agent_session(tmp_path, marker, value, named):
    """A /prm close-out sub-agent launched from chat carries no shift marker
    (incident 2): the harness's CLAUDECODE or the human-installed
    PYAUTO_AGENT_SESSION refuses the flag, naming the marker, never its value."""
    env, root = _dirty_worktree(tmp_path)
    res = source_worktree("worktree_remove task-x",
                          {**env, "PYAUTO_WT_FORCE": "1", marker: value})
    assert res.returncode == 1
    assert f"refusing PYAUTO_WT_FORCE=1 in an agent session ({named})" in res.stderr
    assert "human-only" in res.stderr
    assert "plain terminal" in res.stderr
    assert "codex" not in res.stderr
    assert (root / "DemoRepo" / "scratch.txt").exists()


@pytest.mark.parametrize("marker", ["CLAUDECODE", "PYAUTO_AGENT_SESSION"])
def test_an_empty_agent_marker_is_no_marker(tmp_path, marker):
    env, root = _dirty_worktree(tmp_path)
    res = source_worktree("worktree_remove task-x",
                          {**env, "PYAUTO_WT_FORCE": "1", marker: ""})
    assert res.returncode == 0, res.stderr
    assert not root.exists()


def test_the_shift_marker_wins_the_message(tmp_path):
    env, _ = _dirty_worktree(tmp_path)
    res = source_worktree("worktree_remove task-x",
                          {**env, "PYAUTO_WT_FORCE": "1", "PYAUTO_SHIFT_WORKER": "1",
                           "CLAUDECODE": "1"})
    assert res.returncode == 1
    assert "refusing PYAUTO_WT_FORCE=1 in a shift session" in res.stderr


def test_an_agent_session_without_force_meets_the_ordinary_guard(tmp_path):
    env, root = _dirty_worktree(tmp_path)
    res = source_worktree("worktree_remove task-x", {**env, "CLAUDECODE": "1"})
    assert res.returncode == 1
    assert "dirty repos: DemoRepo" in res.stderr
    assert root.exists()

# --- (c) the refusals no longer tell an agent to set the flag ------------------------

def test_the_dirty_refusal_does_not_offer_the_flag(tmp_path):
    env, _ = _dirty_worktree(tmp_path)
    res = source_worktree("worktree_remove task-x", env)
    assert res.returncode == 1
    assert "dirty repos" in res.stderr
    assert "PYAUTO_WT_FORCE" not in res.stderr
    assert "human's decision" in res.stderr


def test_no_refusal_message_in_worktree_sh_offers_the_flag():
    from _helpers import WORKTREE_SH
    echoes = [ln for ln in Path(WORKTREE_SH).read_text().splitlines()
              if ln.lstrip().startswith("echo")]
    offers = [ln for ln in echoes if "set PYAUTO_WT_FORCE" in ln
              or "PYAUTO_WT_FORCE=1 to override" in ln]
    assert offers == []


def test_the_stale_claim_refusal_in_a_shift_never_says_pull_mind(tmp_path):
    """A shift close-out hitting the stale-claim guard is told to queue its
    release, not to change the shared Mind checkout (review finding)."""
    from _helpers import WORKTREE_SH
    text = Path(WORKTREE_SH).read_text()
    block = text[text.index('if [[ "${PYAUTO_SHIFT_WORKER:-}" == "1" ]]; then\n      echo "  In a shift'):]
    shift_branch = block[:block.index("else")]
    assert "drop-section active.md" in shift_branch
    assert "fast-forward" not in shift_branch
