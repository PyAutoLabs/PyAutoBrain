"""Shift reliability 3a (PyAutoBrain#807): the workspace navigator catalogue
is regenerated before a PR and after a sibling merge.

Incident 7: shift PRs on one workspace failed CI `navigator / Catalogue
staleness` — workers added scripts without regenerating `llms-full.txt` +
`workspace_index.json`, and sibling PRs then collided on those files.

`bin/navigator_regen.py` is exercised against real git repos (a local bare
remote) with a fake generator; the watcher's sibling-update trigger and the
CI-on-the-regenerated-head rule run through the orchestrator's tick seams.
Repo names are synthetic (the tenant firewall).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "bin"))
import navigator_regen as nr  # noqa: E402

import test_orchestrator_closeout as tc  # noqa: E402
from test_orchestrator_closeout import orch  # noqa: E402

#: A deterministic stand-in for PyAutoHands' regenerate_navigator.py: the
#: catalogue lists the scripts, so adding a script makes it stale.
FAKE_REGEN = '''
import json, sys
from pathlib import Path
names = sorted(str(p) for p in Path("scripts").rglob("*.py"))
Path("llms-full.txt").write_text("".join(n + "\\n" for n in names))
Path("workspace_index.json").write_text(json.dumps({"project": sys.argv[1], "scripts": names}))
'''

WORKFLOW = "jobs:\n  navigator:\n    uses: example-org/example-hands/x.yml@main\n    with:\n      project: examplelens\n"


def _run(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def regen(tmp_path):
    p = tmp_path / "fake_regen.py"
    p.write_text(FAKE_REGEN)
    return p


def _workspace(path: Path, regen: Path, navigator=True) -> Path:
    path.mkdir(parents=True)
    _run(path, "init", "-q", "-b", "main")
    _run(path, "config", "user.name", "t")
    _run(path, "config", "user.email", "t@example.org")
    (path / "scripts").mkdir()
    (path / "scripts" / "a.py").write_text("print(1)\n")
    if navigator:
        (path / nr.NAV_WORKFLOW).parent.mkdir(parents=True)
        (path / nr.NAV_WORKFLOW).write_text(WORKFLOW)
        subprocess.run([sys.executable, str(regen), "examplelens"], cwd=path, check=True)
    _run(path, "add", "-A")
    _run(path, "commit", "-q", "-m", "init")
    return path


def _add_script(repo: Path, name: str, msg: str = "add script") -> None:
    (repo / "scripts" / name).write_text("print(2)\n")
    _run(repo, "add", "-A")
    _run(repo, "commit", "-q", "-m", msg)


# --- check / refresh: the local staleness check ---------------------------------

def test_a_new_script_is_stale_before_regeneration_and_clean_after_refresh(tmp_path, regen):
    ws = _workspace(tmp_path / "ws", regen)
    _add_script(ws, "b.py")
    assert nr.check(ws, regen)[0] == nr.STALE          # what CI would have failed
    _run(ws, "checkout", "--", *nr.NAV_FILES)
    code, msg = nr.refresh(ws, regen)
    assert code == nr.OK and msg.startswith("regenerated: committed")
    # The regeneration commit holds the two files alone.
    assert set(_run(ws, "show", "--name-only", "--format=", "HEAD").split()) == set(nr.NAV_FILES)
    assert _run(ws, "log", "-1", "--format=%s") == nr.REGEN_MESSAGE
    # The local staleness check, as CI runs it: regenerate, git diff --exit-code.
    subprocess.run([sys.executable, str(regen), "examplelens"], cwd=ws, check=True)
    assert subprocess.run(["git", "-C", str(ws), "diff", "--exit-code", "--", *nr.NAV_FILES]
                          ).returncode == 0
    assert nr.refresh(ws, regen) == (nr.OK, "current")


def test_uncommitted_or_untracked_work_is_refused_before_regenerating(tmp_path, regen):
    """The generator reads the tree but CI reads the pushed head: a script not
    committed would be catalogued without being in the head."""
    ws = _workspace(tmp_path / "ws", regen)
    (ws / "scripts" / "b.py").write_text("print(2)\n")            # untracked
    with pytest.raises(nr.Refused, match="scripts/b.py"):
        nr.refresh(ws, regen)
    _run(ws, "add", "scripts/b.py")                                # staged
    with pytest.raises(nr.Refused, match="scripts/b.py"):
        nr.check(ws, regen)
    assert nr.main(["refresh", str(ws), "--regen", str(regen)]) == nr.REFUSED
    assert _run(ws, "log", "-1", "--format=%s") == "init"          # nothing committed


def test_regenerated_but_uncommitted_files_still_read_stale(tmp_path, regen):
    ws = _workspace(tmp_path / "ws", regen)
    _add_script(ws, "b.py")
    subprocess.run([sys.executable, str(regen), "examplelens"], cwd=ws, check=True)
    _run(ws, "add", *nr.NAV_FILES)          # staged, not committed: the head is stale
    assert nr.check(ws, regen)[0] == nr.STALE


def test_a_workspace_without_the_navigator_workflow_is_skipped(tmp_path, regen):
    ws = _workspace(tmp_path / "ws", regen, navigator=False)
    _add_script(ws, "b.py")
    assert nr.refresh(ws, regen) == (nr.OK, "skipped: no navigator workflow")
    assert not (ws / "llms-full.txt").exists()


def test_cli_exit_codes(tmp_path, regen):
    ws = _workspace(tmp_path / "ws", regen)
    _add_script(ws, "b.py")
    assert nr.main(["check", str(ws), "--regen", str(regen)]) == nr.STALE
    assert nr.main(["refresh", str(ws), "--regen", str(regen)]) == nr.OK
    assert nr.main(["check", str(ws), "--regen", str(regen)]) == nr.OK
    assert nr.main(["check", str(tmp_path / "nope"), "--regen", str(regen)]) == nr.CANNOT
    assert nr.main(["check", str(ws), "--regen", str(tmp_path / "missing.py")]) == nr.CANNOT


# --- merge-main / pr-update: after a sibling merge -------------------------------

def _remote_with_siblings(tmp_path, regen):
    """A bare remote whose main gained sibling #7 (a script + catalogue) after
    branch `feature/eight` was cut with its own script + catalogue."""
    seed = _workspace(tmp_path / "seed", regen)
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(seed), str(remote)], check=True)
    _run(seed, "remote", "add", "origin", str(remote))
    _run(seed, "fetch", "-q", "origin")
    _run(seed, "checkout", "-q", "-b", "feature/eight")
    _add_script(seed, "eight.py")
    assert nr.refresh(seed, regen)[0] == nr.OK
    _run(seed, "push", "-q", "origin", "feature/eight")
    _run(seed, "checkout", "-q", "main")
    _add_script(seed, "seven.py", "sibling #7")
    assert nr.refresh(seed, regen)[0] == nr.OK
    _run(seed, "push", "-q", "origin", "main")
    return remote


def test_pr_update_resolves_a_conflict_on_the_two_files_by_regenerating(tmp_path, regen):
    remote = _remote_with_siblings(tmp_path, regen)
    before = _run(remote, "rev-parse", "feature/eight")
    out = nr.update_branch(str(remote), "feature/eight", "main", regen, tmp_path / "w1")
    assert out["result"] == "regenerated"
    head = _run(remote, "rev-parse", "feature/eight")
    assert out["head"] == head != before
    # Plain push: the old head is an ancestor (no force), and main is in it.
    _run(remote, "merge-base", "--is-ancestor", before, head)
    _run(remote, "merge-base", "--is-ancestor", "main", head)
    listing = _run(remote, "show", f"{head}:llms-full.txt").split()
    assert listing == ["scripts/a.py", "scripts/eight.py", "scripts/seven.py"]
    # Nothing left to do on a second run: current, same head.
    again = nr.update_branch(str(remote), "feature/eight", "main", regen, tmp_path / "w2")
    assert again == {"result": "current", "head": head, "why": again["why"]}


def test_a_conflict_outside_the_two_files_is_refused_and_nothing_is_pushed(tmp_path, regen):
    remote = _remote_with_siblings(tmp_path, regen)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", str(remote), str(work)], check=True)
    _run(work, "config", "user.name", "t")
    _run(work, "config", "user.email", "t@example.org")
    (work / "scripts" / "a.py").write_text("print('main')\n")
    _run(work, "commit", "-qam", "main edits a.py")
    _run(work, "push", "-q", "origin", "main")
    _run(work, "checkout", "-q", "feature/eight")
    (work / "scripts" / "a.py").write_text("print('branch')\n")
    _run(work, "commit", "-qam", "branch edits a.py")
    _run(work, "push", "-q", "origin", "feature/eight")
    before = _run(remote, "rev-parse", "feature/eight")
    with pytest.raises(nr.Refused, match="outside the navigator files: scripts/a.py"):
        nr.update_branch(str(remote), "feature/eight", "main", regen, tmp_path / "w")
    assert _run(remote, "rev-parse", "feature/eight") == before


def test_a_push_rejected_because_the_branch_moved_is_refused(tmp_path, regen, monkeypatch):
    remote = _remote_with_siblings(tmp_path, regen)
    real_refresh = nr.refresh

    def racing_refresh(repo, script):
        # Someone pushes to the PR branch while the tool works.
        other = tmp_path / "other"
        if not other.exists():
            subprocess.run(["git", "clone", "-q", "--branch", "feature/eight", str(remote),
                            str(other)], check=True)
            _run(other, "config", "user.name", "t")
            _run(other, "config", "user.email", "t@example.org")
            _add_script(other, "late.py")
            _run(other, "push", "-q", "origin", "feature/eight")
        return real_refresh(repo, script)

    monkeypatch.setattr(nr, "refresh", racing_refresh)
    with pytest.raises(nr.Refused, match="push failed"):
        nr.update_branch(str(remote), "feature/eight", "main", regen, tmp_path / "w")


# --- the watcher: a workspace PR is updated for a sibling that merged ------------

WS7 = "https://github.com/example-org/example-workspace/pull/7"
WS8 = "https://github.com/example-org/example-workspace/pull/8"


@pytest.fixture(autouse=True)
def example_workspace_is_a_workspace(monkeypatch):
    """The synthetic repo counts as a workspace, as the body map's are."""
    import _sizing
    monkeypatch.setattr(_sizing, "WORKSPACE_REPOS", _sizing.WORKSPACE_REPOS | {"example-workspace"})


class WorkspaceSpawner(tc.OrderSpawner):
    def __init__(self):
        super().__init__()
        self.done = {"named": WS7 + "\n", "picked": WS8 + "\n"}


def _ws_shift(tmp_path):
    mind = tc.t._mind(tmp_path / "mind")
    brief = tmp_path / "shift.md"
    brief.write_text(tc.t.BRIEF.format(issue=tc.t.ISSUE, packet="")
                     .replace("merge-cap: 1", "merge-cap: 2"))
    home = tmp_path / "home"
    sp = WorkspaceSpawner()
    orch.tick(brief, mind, home=home, now=tc.t.NOW, spawner=sp, agents=tc.Agents(),
              health=tc._health({}))
    # #8's CI has not registered yet, so only #7's close-out starts.
    tc._otick(brief, mind, home, sp, 1, health=tc._health({WS8: "NO-CHECKS"}))
    assert [pr for _, pr, _ in sp.closeouts] == [WS7]
    # #7's close-out merged it (its session has ended with a verdict).
    tc._verdict(home, brief, "named", result="merged", pr=WS7)
    return mind, brief, home, sp


def _sibling_merged(tmp_path, merged_at="2026-11-04T09:01:30Z"):
    """#7 merged at `merged_at`; the tick that reaps #7's close-out holds #8
    (its usage is read then), so #8 is looked at on the tick after."""
    mind, brief, home, sp = _ws_shift(tmp_path)
    states = {WS7: ("MERGED", merged_at)}
    tc._otick(brief, mind, home, sp, 2, states)
    tc._otick(brief, mind, home, sp, 3, states)
    return mind, brief, home, sp, states


def test_workspace_sibling_helper_is_same_repo_and_never_a_library():
    c = {"outcomes": {"a": {"prs": [WS7]}, "b": {"prs": [WS8]},
                      "c": {"prs": [tc.GA7, tc.GW9]}}}
    assert orch._workspace_siblings(c, WS8) == [WS7]
    assert orch._workspace_siblings(c, tc.GA7) == []     # a library: merge order instead
    assert orch._workspace_siblings(c, tc.GW9) == []     # not a workspace repo
    c["outcomes"]["d"] = {"prs": ["https://github.com/o/r/pull/1", "https://github.com/o/r/pull/2"]}
    assert orch._workspace_siblings(c, "https://github.com/o/r/pull/2") == []   # nor an organ


@pytest.mark.usefixtures("shift_held_open")
def test_a_workspace_pr_whose_sibling_merged_after_it_began_gets_a_branch_update(tmp_path):
    mind, brief, home, sp, states = _sibling_merged(tmp_path)
    assert sp.closeouts[-1] == ("picked", WS8, {"update_after": [WS7]})
    c = orch.read_counters(orch.slot_dir(brief, home))
    assert c["closeouts"][WS8]["kind"] == "update" and WS8 not in c["merge_waits"]
    argv = orch.closeout_command("picked", WS8, "p.md", brief, home, "auto",
                                 update_after=[WS7])
    assert f"navigator-regen pr-update {WS8}" in argv[-1]
    assert f"gh pr update-branch {WS8}" in argv[-1]


@pytest.mark.usefixtures("shift_held_open")
def test_a_workspace_sibling_merged_before_it_began_needs_no_update(tmp_path):
    mind, brief, home, sp, _ = _sibling_merged(tmp_path, "2026-11-04T08:00:00Z")
    assert sp.closeouts[-1][:2] == ("picked", WS8)
    assert "update_after" not in sp.closeouts[-1][2]


@pytest.mark.usefixtures("shift_held_open")
def test_green_ci_on_another_head_than_the_regenerated_one_never_counts(tmp_path):
    mind, brief, home, sp, states = _sibling_merged(tmp_path)
    tc._verdict(home, brief, "picked", result="updated", pr=WS8, head="def456",
                regenerated=True)
    n = len(sp.closeouts)
    # GitHub shows a head other than the one the session reported: a green
    # there is not the regenerated head's, so no merge close-out starts.
    tc._otick(brief, mind, home, sp, 4, states, heads={WS8: "abc123"},
              health=tc._health({WS8: "HEALTHY"}))
    co = orch.read_counters(orch.slot_dir(brief, home))["closeouts"][WS8]
    assert co["state"] == "refused" and co["why"].startswith("head moved after the branch update")
    assert len(sp.closeouts) == n


@pytest.mark.usefixtures("shift_held_open")
def test_red_ci_on_the_regenerated_head_is_refused(tmp_path):
    mind, brief, home, sp, states = _sibling_merged(tmp_path)
    tc._verdict(home, brief, "picked", result="updated", pr=WS8, head="def456",
                regenerated=True)
    tc._otick(brief, mind, home, sp, 4, states, heads={WS8: "def456"},
              health=tc._health({WS8: "NO-CHECKS"}))
    co = orch.read_counters(orch.slot_dir(brief, home))["closeouts"][WS8]
    assert (co["state"], co["head"], co["regenerated"]) == ("updated", "def456", True)
    n = len(sp.closeouts)
    tc._otick(brief, mind, home, sp, 5, states, heads={WS8: "def456"},
              health=tc._health({WS8: "FAILED"}))
    co = orch.read_counters(orch.slot_dir(brief, home))["closeouts"][WS8]
    assert co["state"] == "refused" and co["why"] == "CI FAILED on the updated head → your /prm"
    assert len(sp.closeouts) == n                         # no merge close-out started


@pytest.mark.usefixtures("shift_held_open")
def test_green_ci_on_the_regenerated_head_starts_the_merge_close_out(tmp_path):
    mind, brief, home, sp, states = _sibling_merged(tmp_path)
    tc._verdict(home, brief, "picked", result="updated", pr=WS8, head="def456",
                regenerated=True)
    for minute in (4, 5):   # the verdict is reaped, then the close-out starts
        tc._otick(brief, mind, home, sp, minute, states, heads={WS8: "def456"},
                  health=tc._health({WS8: "HEALTHY"}))
    task, pr, kw = sp.closeouts[-1]
    assert (task, pr) == ("picked", WS8)
    assert "update_after" not in kw and "ci_until" in kw    # the merge close-out, CI-gated


@pytest.mark.usefixtures("shift_held_open")
def test_sibling_workspace_close_outs_never_run_at_once(tmp_path):
    """Both green on one tick: only #7's close-out starts; #8 waits behind it
    (no session, no refusal), then is updated for it once #7 merged."""
    mind = tc.t._mind(tmp_path / "mind")
    brief = tmp_path / "shift.md"
    brief.write_text(tc.t.BRIEF.format(issue=tc.t.ISSUE, packet="")
                     .replace("merge-cap: 1", "merge-cap: 2"))
    home = tmp_path / "home"
    sp = WorkspaceSpawner()
    orch.tick(brief, mind, home=home, now=tc.t.NOW, spawner=sp, agents=tc.Agents(),
              health=tc._health({}))
    tc._otick(brief, mind, home, sp, 1)
    assert [pr for _, pr, _ in sp.closeouts] == [WS7]
    c = orch.read_counters(orch.slot_dir(brief, home))
    assert c["merge_waits"][WS8]["behind"] == [WS7] and WS8 not in c["closeouts"]
    tc._verdict(home, brief, "named", result="merged", pr=WS7)
    states = {WS7: ("MERGED", "2026-11-04T09:01:30Z")}
    for minute in (2, 3):
        tc._otick(brief, mind, home, sp, minute, states)
    assert sp.closeouts[-1] == ("picked", WS8, {"update_after": [WS7]})
