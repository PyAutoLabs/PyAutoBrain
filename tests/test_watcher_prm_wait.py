"""PyAutoBrain#790 item 2: the watcher waits on a green PR's /prm.

Shift 2026-11-30-pm (PyAutoMind#617) closed early while one named task waited
only on a repo claim whose PR was CI-green and awaiting the human's `/prm`.
Now that task is `startable`: the shift stays open, the status comment names
the PR to `/prm`, and the task starts on the first tick after the claim is
released. A claim whose PR is red or pending, or that names no PR, is final.

Fictional fixtures only. The keep-open test and the PR harvest fail on main
6b96aac; the red, pending and no-PR cases hold there too (guards).
"""

from __future__ import annotations

import datetime as _dt

import pytest

import _shift_fixtures as sf
import test_batch_named_tasks as nt
import test_orchestrator_dispatch as d
from test_orchestrator_dispatch import orch
import _watch  # noqa: E402
from test_orchestrator_digest import Poster  # noqa: E402
from test_orchestrator_steering import FakeGitHub  # noqa: E402

NOW = d.NOW
MIN = _dt.timedelta(minutes=1)
PR = "https://github.com/example-org/autogalaxy/pull/9"
WAITING = "waiting on your /prm of autogalaxy#9 to start ag_bug_two"


def _claim(mind, pr_line: str) -> None:
    (mind / "active.md").write_text(
        "# Active\n\n## other-work\n- session: desktop session, human\n"
        f"{pr_line}- repos:\n  - autogalaxy: feature/other-work\n")
    sf.push(mind, "claim")


_GH: dict = {}   # one fake shift issue per shift home


def _tick(brief, mind, home, at, health, claude=None):
    gh = _GH.setdefault(str(home), FakeGitHub())
    gh.now = at
    return orch.tick(brief, mind, home=home, now=at, grace_s=0,
                     spawner=orch.RealSpawner(brief, "auto", run=claude or d.FakeClaude()),
                     agents=d._agents({}, orch.slot_dir(brief, home)),
                     tokens=lambda s: 0, health=health, poster=Poster(),
                     github=gh)


def _shift(tmp_path, pr_line=f"- workspace-pr: {PR}\n"):
    """heart_one starts and ends; ag_bug_two waits on `other-work`'s claim."""
    _, mind = sf.bare_mind(tmp_path)
    one = nt._write(mind, "heart_one", target="PyAutoHeart")
    two = nt._write(mind, "ag_bug_two", target="autogalaxy")
    _claim(mind, pr_line)
    _m, brief, home = nt._shift(tmp_path / "s")
    brief.write_text(brief.read_text().replace("    - draft/feature/x/none.md",
                                               f"    - {one}\n    - {two}"))
    r = _tick(brief, mind, home, NOW, lambda u: "HEALTHY")
    assert [s["task"] for s in r["spawned"]] == ["heart_one"], r
    nt._end(brief, home, "heart_one", {"prs": [], "merged": [], "issues": []})
    return mind, brief, home, orch.slot_dir(brief, home), two


@sf.needs_git
def test_a_task_waiting_on_a_green_prs_prm_keeps_the_shift_open_then_starts(tmp_path):
    mind, brief, home, slot, two = _shift(tmp_path)
    r = _tick(brief, mind, home, NOW + MIN, lambda u: "HEALTHY")
    assert "ag_bug_two" in r.get("startable", []), r
    assert "closed_early" not in r and "closed_early" not in orch.read_counters(slot)
    c = orch.read_counters(slot)
    assert c["prm_waits"] == {"ag_bug_two": WAITING}
    assert c["backlog_gates"]["origin"][two].endswith(" — " + WAITING)
    # The status comment names the PR to /prm.
    snap = _watch.snapshot(brief, slot, NOW + MIN, health=lambda u: "HEALTHY")
    row = next(t for t in snap["tasks"] if t["task"] == "ag_bug_two")
    assert WAITING in row["state"], row
    # The human's /prm releases the claim: the next tick starts the task.
    (mind / "active.md").write_text("# Active\n")
    sf.push(mind, "close-out")
    r = _tick(brief, mind, home, NOW + 2 * MIN, lambda u: "HEALTHY")
    assert [s["task"] for s in r["spawned"]] == ["ag_bug_two"], r


@sf.needs_git
@pytest.mark.parametrize("health,pr_line", [("FAILED", f"- workspace-pr: {PR}\n"),
                                            ("RUNNING", f"- workspace-pr: {PR}\n"),
                                            ("HEALTHY", "")],
                         ids=["red", "pending", "no-PR"])
def test_a_red_pending_or_no_pr_claim_still_closes_the_shift_early(tmp_path, health,
                                                                   pr_line):
    mind, brief, home, slot, _two = _shift(tmp_path, pr_line)
    r = _tick(brief, mind, home, NOW + MIN, lambda u: health)
    assert "ag_bug_two" not in r.get("startable", []), r
    assert r.get("closed_early"), r


def test_claim_sections_harvest_the_prs_a_claim_names():
    secs = orch.claim_sections(f"## a\n- workspace-pr: {PR}\n- repos:\n  - autogalaxy: b\n")
    assert secs["a"]["prs"] == [PR]
