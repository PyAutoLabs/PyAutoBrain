"""Autonomic (master orchestrator) in a cloud session (`_cloud_shift`, `bin/autonomic.py`).

The witness: the ways a cloud shift went wrong in December 2026 are refused or reported.
Those were two shifts in one repository, work lost with a container, a shift hours past its
end, and no record. Its record also never looks like a brief, which the watcher would run.
"""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
for folder in ("agents/physiology", "bin"):
    sys.path.insert(0, str(BRAIN / folder))
import _cloud_shift as cs  # noqa: E402
import _brief  # noqa: E402
import _digest  # noqa: E402
import _orchestrator as orch  # noqa: E402
import _rulings  # noqa: E402
import _turns  # noqa: E402
import autonomic  # noqa: E402

T0 = dt.datetime(2026, 12, 30, 14, 0, tzinfo=dt.timezone.utc)
SLOT = "2026-12-30-pm"
QUIET = {"trees": {}, "pushed": cs.iso(T0)}
PR = "https://github.com/acme/alpha/pull/7"


def at(minutes):
    return T0 + dt.timedelta(minutes=minutes)


def make(**kw):
    args = {"slot": SLOT, "now": T0, "minutes": 180, "workers": 4, "words": "Go.",
            "shares": {"growth": 50, "homeostasis": 20}, "heart": "GREEN",
            "repos": {"growth": ["alpha", "beta"], "homeostasis": ["gamma"]}}
    return cs.plan(**{**args, **kw})


def begin(state, name="w1", minute=0, **kw):
    args = {"process": "growth", "task": "t1", "minutes": 60, "repos": ["alpha"]}
    return cs.start(state, at(minute), name=name, **{**args, **kw})


def fired(state, minute, facts=QUIET):
    facts = {**facts, "pushed": cs.iso(at(minute))}
    state["last-check"] = cs.iso(at(minute))
    return [p["reflex"] for p in cs.problems(state, facts, at(minute))]


def tree(repo="alpha", unpushed=(), changed=None, head=0, dirty=None):
    return {"repo": repo, "head": head, "unpushed": [int(at(m).timestamp()) for m in unpushed],
            "changed": None if changed is None else at(changed).timestamp(),
            "dirty": int(changed is not None) if dirty is None else dirty}


# --- the plan ---------------------------------------------------------------------------

def test_a_plan_splits_the_worker_time_and_keeps_the_last_quarter():
    state = make()
    assert {p: v["minutes"] for p, v in state["processes"].items()} == \
        {"growth": 360, "homeostasis": 144}
    assert state["last-start"] == cs.iso(at(135)) and state["review-at"] == cs.iso(at(180))


@pytest.mark.parametrize("change, reason", [
    ({"words": " "}, "in their own words"),
    ({"heart": "YELLOW"}, "Heart is YELLOW"),
    ({"heart": "RED"}, "Heart is RED"),
    ({"heart": "RED", "heart_ack": "Go"}, "no reason is given"),
    ({"heart": "RED", "heart_ack": "Go", "heart_reasons": (" ",)}, "no reason is given"),
    ({"shares": {"growth": 80, "homeostasis": 30}}, "above 100%"),
    ({"shares": {"growth": 50, "homeostasis": 20, "metabolism": 10}}, "its status is planned"),
    ({"repos": {"growth": ["alpha"], "homeostasis": ["Alpha"]}}, "one writer each"),
    ({"repos": {"growth": ["PyAutoMind"]}}, "only the supervisor writes it"),
    ({"claims": {"beta": ("beta", "other-task")}}, "claimed by `other-task`"),
    ({"pulls": {"alpha": [PR]}}, f"open pull request: {PR}"),
    ({"pulls": {"alpha": None}}, "could not be read"),
    ({"missing": ("gamma",)}, "gamma is not checked out"),
    ({"unclosed": ("2026-12-29-pm",)}, "2026-12-29-pm is not closed"),
    ({"briefs": ("2026-12-30-am",)}, "watcher's shift 2026-12-30-am is open"),
    ({"minutes": 600}, "30 to 480"),
])
def test_a_plan_that_cannot_work_is_refused(change, reason):
    with pytest.raises(cs.Refused, match=reason.replace("(", r"\(")):
        make(**change)


def test_every_reason_is_given_at_once():
    with pytest.raises(cs.Refused) as error:
        make(words="", heart="RED", missing=("gamma",))
    assert len(str(error.value).splitlines()) == 4


def test_the_human_can_say_to_work_beside_a_pull_request_or_a_yellow_heart():
    state = make(pulls={"alpha": [PR]}, accepted=(PR,), heart="YELLOW", heart_ack="I know, go",
                 heart_reasons=("alpha: CI failure",))
    assert state["heart-ack"] == "I know, go"


# --- one writer, one pull request ---------------------------------------------------------

@pytest.mark.parametrize("change, reason", [
    ({"repos": ["alpha"]}, "alpha is held by w1"),
    ({"repos": ["gamma"]}, "not one of growth's"),
    ({"repos": ["beta"], "minute": 136}, "no new work after"),
    ({"repos": ["beta"], "minute": 100, "minutes": 90}, "would end after"),
    ({"repos": ["beta"], "process": "homeostasis", "minutes": 150}, "worker minutes left"),
])
def test_a_worker_the_plan_does_not_allow_is_refused(change, reason):
    state = make()
    begin(state)
    with pytest.raises(cs.Refused, match=reason):
        begin(state, "w2", **change)
    assert len(state["workers"]) == 1


def test_a_repository_is_free_again_once_its_worker_ends():
    state = make()
    begin(state)
    cs.end(state, at(20), name="w1", outcome="done", prs=[PR])
    begin(state, "w2", minute=21)
    with pytest.raises(cs.Refused, match="push to that one"):
        cs.end(state, at(40), name="w2", outcome="done",
               prs=["https://github.com/acme/alpha/pull/8"])
    cs.end(state, at(40), name="w2", outcome="done", prs=[PR])


def test_only_an_idle_process_lends_and_no_total_rises():
    state = make()
    total = sum(p["minutes"] for p in state["processes"].values())
    begin(state, "h1", process="homeostasis", repos=["gamma"], minutes=100)
    begin(state)
    with pytest.raises(cs.Refused, match="still has a worker"):
        begin(state, "h2", process="homeostasis", repos=[], minutes=60, borrow="growth")
    cs.end(state, at(10), name="w1", outcome="done")
    begin(state, "h2", minute=10, process="homeostasis", repos=[], minutes=60, borrow="growth")
    assert sum(p["minutes"] for p in state["processes"].values()) == total
    assert state["moves"][0]["from"] == "growth"


# --- the reflexes -------------------------------------------------------------------------

def test_a_healthy_shift_reports_nothing():
    state = make()
    begin(state, path="/w/a")
    facts = {"trees": {"/w/a": tree(changed=25, unpushed=[22])}}
    assert fired(state, 30, facts) == []


@pytest.mark.parametrize("minute, trees, reflex", [
    (30, {"/w/a": tree(unpushed=[5, 28], changed=29)}, "work-not-pushed"),
    (30, {"/w/a": tree(changed=5)}, "worker-silent"),
    (61, {"/w/a": tree(changed=60)}, "worker-overrun"),
    (30, {"/w/a": tree(changed=29), "/w/b": tree("beta", changed=28)}, "two-writers"),
    (30, {"/w/a": {"repo": "alpha", "error": "git cannot read /w/a"}}, "cannot-read"),
])
def test_each_fault_fires_its_reflex(minute, trees, reflex):
    state = make()
    begin(state, path="/w/a")
    assert fired(state, minute, {"trees": trees}) == [reflex]


def test_work_from_before_the_shift_is_not_the_shifts():
    assert fired(make(), 30, {"trees": {"/w/a": tree(unpushed=[-90], changed=-60)}}) == []


def test_the_shift_itself_is_watched():
    state = make()
    found = cs.problems(state, {"trees": {}, "pushed": None}, at(200))
    assert [p["reflex"] for p in found] == ["state-not-pushed", "supervisor-gap",
                                            "shift-overrun"]
    assert set(cs.SET_POINTS) == set(cs.REFLEXES)


def test_a_problem_is_new_once_until_it_clears():
    state = make()
    problem = [cs._problem("share-spent", "growth", "spent")]
    assert cs.note_check(state, problem, at(1)) == problem
    assert cs.note_check(state, problem, at(2)) == []
    cs.note_check(state, [], at(3))
    assert cs.note_check(state, problem, at(4)) == problem
    assert state["seen"]["share-spent:growth"]["times"] == 2


# --- interventions ------------------------------------------------------------------------

def troubled(**kw):
    state = make(**kw)
    begin(state)
    cs.note_check(state, [cs._problem("worker-silent", "w1", "quiet")], at(30))
    return state


def test_an_intervention_needs_a_reported_problem_and_is_recorded():
    state = troubled()
    with pytest.raises(cs.Refused, match="no reflex reports"):
        cs.act(state, at(31), problem="worker-silent:w9", action="kill", target="w9", why="x")
    row = cs.act(state, at(31), problem="worker-silent:w1", action="kill", target="w1", why="stuck")
    assert row["row"] == 1 and not cs.live(state)


def test_steering_never_adds_or_raises_and_stops_at_the_cap():
    state = troubled()
    key = {"problem": "worker-silent:w1", "why": "x"}
    for action in ("add", "merge"):
        with pytest.raises(cs.Refused, match="not permitted"):
            cs.act(state, at(31), action=action, **key)
    with pytest.raises(cs.Refused, match="only lowers"):
        cs.act(state, at(31), action="cap", target="growth", minutes=999, **key)
    cs.act(state, at(31), action="cap", target="growth", minutes=100, **key)
    cs.act(state, at(31), action="pause", target="growth", **key)
    with pytest.raises(cs.Refused, match="growth is paused"):
        begin(state, "w2", minute=31, repos=["beta"], minutes=10)
    cs.act(state, at(31), action="stop", **key)
    with pytest.raises(cs.Refused, match="the human's"):
        cs.act(state, at(31), action="resume", target="growth", **key)


def test_a_wrong_ruling_holds_the_next_cloud_shift_to_reports():
    state = troubled(revert={"standing": True, "why": "2026-12-20-pm: row 1 was ruled wrong"})
    with pytest.raises(cs.Refused, match="only reports"):
        cs.act(state, at(31), problem="worker-silent:w1", action="stop", why="x")


# --- the close and the record -------------------------------------------------------------

EXPERIMENT = {"id": f"{SLOT}/pulse-self-directed-x", "slot": SLOT, "proposed_outcome": "yes",
              "finding": "p < 0.05 | faster", "evidence": [PR], "ruling": None}


def finished():
    state = troubled()
    cs.act(state, at(31), problem="worker-silent:w1", action="kill", target="w1", why="stuck")
    begin(state, "w2", minute=32, task="t2", repos=["alpha"])
    cs.end(state, at(60), name="w2", outcome="done", prs=[PR], note="a | b")
    begin(state, "h1", minute=60, process="homeostasis", repos=["gamma"], task="m1",
          keys=("noise:gamma/x",))
    cs.end(state, at(70), name="h1", outcome="done")
    cs.close(state, at(170), {"trees": {}})
    return state


def test_it_does_not_close_over_work_that_could_be_lost():
    state = make()
    begin(state)
    lost = {"trees": {"/w/a": tree(unpushed=[169]), "/w/b": tree(changed=168)}}
    with pytest.raises(cs.Refused, match="(?s)still running.*push them.*commit or remove"):
        cs.close(state, at(170), lost)
    assert state["closed"] is None


def test_the_record_can_be_ruled_on_and_is_never_a_brief(tmp_path):
    text = cs.record(finished(), [EXPERIMENT])
    assert _brief.parse(text)["brief"] is None
    assert cs.is_cloud(text) and cs.turns(text) == ["noise:gamma/x"]
    rec = _rulings.parse_record(SLOT, text)
    assert [r["action"] for r in rec["table"]["rows"]] == ["kill w1"] and not rec["errors"]
    assert "- intervention 1 (kill w1)" in text and f"- experiment {EXPERIMENT['id']}" in text
    assert r"p &lt; 0.05 \| faster" in text and r"a \| b" in text
    assert text.count(PR) >= 3 and "It merged nothing" in text


def _mind(tmp_path, files):
    mind = tmp_path / "PyAutoMind"
    for rel, text in files.items():
        (mind / rel).parent.mkdir(parents=True, exist_ok=True)
        (mind / rel).write_text(text)
    git = ["git", "-C", str(mind), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "x"],
                 ["update-ref", "refs/remotes/origin/main", "HEAD"]):
        subprocess.run([*git, *args], check=True, capture_output=True)
    return mind


def test_the_watcher_finds_no_brief_in_an_open_or_closed_cloud_shift(tmp_path):
    state = make()
    mind = _mind(tmp_path, {
        f"batches/{SLOT}.md": cs.record(finished(), []),
        "batches/autonomic/2026-12-30-pm2.json": json.dumps(
            {**state, "slot": "2026-12-30-pm2", "saved": cs.iso(T0)})})
    assert orch.shift_briefs(mind) == []
    assert cs.open_states(mind) == ["2026-12-30-pm2"]
    assert cs.free_slot(mind, T0) == "2026-12-30-pm3"


def test_its_turns_count_and_its_interventions_are_counted_as_a_cloud_shifts(tmp_path):
    import _batch
    mind = _mind(tmp_path, {f"batches/{SLOT}.md": cs.record(finished(), [])})
    assert _turns.waits(_turns.read_records(mind))["noise"]["turns"] == 1
    rep = _batch.interventions_report(mind)
    assert [r["cloud"] for r in rep["rows"]] == [True] and rep["cloud"] == [SLOT]
    assert rep["threshold"]["judged"] == _batch.THRESHOLD_JUDGED and not rep["threshold"]["met"]
    assert any(SLOT in line for line in _batch.interventions_lines(rep))


def test_the_human_rules_on_everything_at_once(tmp_path):
    import _experiments
    row = _experiments.solo_row("pulse", "x", "Is it faster?", outcome="yes", finding="Yes",
                                evidence=[PR], slot=SLOT, finished="2026-12-30T16:00:00Z")
    log = _experiments.EXPERIMENTS_JSONL
    mind = _mind(tmp_path, {log: json.dumps(row) + "\n",
                            f"batches/{SLOT}.md": cs.record(finished(), [row])})
    path = mind / "batches" / f"{SLOT}.md"
    before = path.read_text(), (mind / log).read_text()
    for bad in ([("1", "fine")], [("9", "right")], [(row["id"], "yes"), ("1", "maybe")]):
        with pytest.raises(cs.Refused):
            cs.rule(mind, SLOT, bad, "chat 2026-12-30")
        assert (path.read_text(), (mind / log).read_text()) == before
    cs.rule(mind, SLOT, [("1", "wrong — it was busy"), (row["id"], "Agreed")], "chat 2026-12-30")
    assert _rulings.revert_standing(_rulings.read_records(mind))["standing"]
    assert json.loads((mind / log).read_text())["ruling"]["ruling"] == "Agreed"
    with pytest.raises(cs.Refused, match="already has a ruling"):
        cs.rule(mind, SLOT, [(row["id"], "No")], "chat 2026-12-30")


# --- against real git, through the command --------------------------------------------------

def _repo(tmp_path, name):
    bare, work = tmp_path / f"{name}.git", tmp_path / name
    run = lambda *a: subprocess.run(a, check=True, capture_output=True)  # noqa: E731
    run("git", "init", "-q", "--bare", "-b", "main", str(bare))
    run("git", "clone", "-q", str(bare), str(work))
    run("git", "-C", str(work), "config", "user.name", "t")
    run("git", "-C", str(work), "config", "user.email", "t@example.com")
    run("git", "-C", str(work), "commit", "-q", "--allow-empty", "-m", "first")
    run("git", "-C", str(work), "push", "-q", "origin", "HEAD:main")
    return work


def test_check_and_close_see_a_commit_left_in_an_ended_workers_worktree(
        tmp_path, monkeypatch, capsys):
    alpha, mind = _repo(tmp_path, "alpha"), _mind(tmp_path, {"active.md": "\n"})
    monkeypatch.setattr(autonomic, "_checkout", lambda name: {"alpha": alpha}.get(name))
    now = cs.utc_now()
    began = now - dt.timedelta(minutes=40)
    state = cs.plan(slot=SLOT, now=began, minutes=180, shares={"growth": 100}, words="Go.",
                    repos={"growth": ["alpha"]}, heart="GREEN")
    cs.save(mind, state, began)
    tree_path = tmp_path / "wt"
    git = ["git", "-C", str(alpha)]
    subprocess.run([*git, "worktree", "add", "-q", "-b", "w", str(tree_path)], check=True,
                   capture_output=True)
    stamp = cs.iso(now - dt.timedelta(minutes=30))
    subprocess.run(["git", "-C", str(tree_path), "commit", "-q", "--allow-empty", "-m", "work"],
                   check=True, env={"PATH": "/usr/bin:/bin", "GIT_COMMITTER_DATE": stamp,
                                    "GIT_AUTHOR_DATE": stamp, "HOME": str(tmp_path)})
    args = ["--mind", str(mind)]
    assert autonomic.main([*args, "check"]) == autonomic.RC_PROBLEM
    assert f"NEW work-not-pushed:{tree_path}" in capsys.readouterr().out
    assert autonomic.main([*args, "close", "--write"]) == 1
    assert "push them" in capsys.readouterr().err
    # The same commit, on a branch that no worktree holds any more.
    subprocess.run(["git", "-C", str(tree_path), "checkout", "-q", "--detach", "origin/main"],
                   check=True)
    assert autonomic.main([*args, "close", "--write"]) == 1
    assert f"1 commit(s) in {alpha} on no remote" in capsys.readouterr().err
    subprocess.run([*git, "push", "-q", "origin", "w"], check=True)
    assert autonomic.main([*args, "close", "--write"]) == 0
    assert cs.is_cloud((mind / "batches" / f"{SLOT}.md").read_text())
    assert autonomic.main([*args, "check"]) == 1   # nothing is open any more


def test_a_waiting_check_keeps_a_worker_started_beside_it(tmp_path, monkeypatch):
    mind = _mind(tmp_path, {"active.md": "\n"})
    now = cs.utc_now()
    cs.save(mind, make(now=now, repos={}), now)
    args = ["--mind", str(mind)]

    def slow(state, _mind_dir):
        assert autonomic.main([*args, "start", "w1", "--process", "growth", "--task", "t",
                               "--minutes", "30"]) == 0
        return {"trees": {}, "pushed": cs.iso(now)}

    monkeypatch.setattr(autonomic, "_facts", slow)
    assert autonomic.main([*args, "check"]) == 0
    assert [w["name"] for w in cs.load(mind, SLOT)["workers"]] == ["w1"]


def test_a_shifts_worker_cannot_supervise(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("PYAUTO_SHIFT_WORKER", "1")
    assert autonomic.main(["--mind", str(tmp_path), "check"]) == 1
    assert "does not supervise" in capsys.readouterr().err


def test_the_doctrine_and_the_runbook_say_what_the_code_enforces():
    text = " ".join((BRAIN / "AUTONOMY.md").read_text().split())
    section = text[text.index("Amendment — 2026-12-30, a cloud session"):]
    for rule in ("A person, in the conversation that supervises", "Live processes only",
                 "never `add`", "merges nothing at any tier", "Revert condition"):
        assert rule in section[:3500], rule
    book = (BRAIN / "skills" / "shift" / "cloud.md").read_text()
    assert "Stop for the human's \"Go.\"" in book and "Never push a brief" in book
    assert "(cloud.md)" in (BRAIN / "skills" / "shift" / "shift.md").read_text()


# --- false alarms of the first cloud shifts, and what must still fire --------------------------

def test_a_worker_in_two_worktrees_is_silent_only_when_both_are():
    state = make()
    begin(state, repos=["alpha", "beta"], paths=("/w/a", "/w/b"), minutes=90)
    busy_in_the_first = {"trees": {"/w/a": tree(changed=29), "/w/b": tree("beta")}}
    assert fired(state, 30, busy_in_the_first) == []
    assert fired(state, 50, busy_in_the_first) == ["worker-silent"]
    # One of the two cannot be read: the other still speaks for the worker.
    assert fired(state, 30, {"trees": {"/w/b": tree("beta")}}) == ["worker-silent"]


def test_a_state_from_before_paths_still_reads():
    state = make()
    del begin(state, path="/w/a")["paths"]
    assert fired(state, 30, {"trees": {"/w/a": tree()}}) == ["worker-silent"]


def test_only_a_live_reviewers_own_worktree_may_change():
    state = make()
    begin(state, "writer", path="/w/a")
    cs.end(state, at(1), name="writer", outcome="done")
    begin(state, "reviewer", 2, repos=[], paths=("/w/r",), minutes=60, reviewer=True)
    changed = lambda path, **kw: {"trees": {path: {**tree(changed=29), **kw}}}  # noqa: E731
    assert fired(state, 30, changed("/w/r")) == []
    assert fired(state, 30, changed("/w/other")) == ["two-writers"]
    assert fired(state, 30, changed("/w/r", main=True)) == ["two-writers"]
    assert fired(state, 30, {"trees": {"/w/r": tree(unpushed=[5], changed=29)}}) == [
        "work-not-pushed"]
    # The worktree of the change under review is never the reviewer's to edit.
    state["workers"][-1].update(path="/w/a", paths=["/w/a"])
    assert fired(state, 30, changed("/w/a")) == ["two-writers"]
    state["workers"][-1].update(path="/w/r", paths=["/w/r"])
    cs.end(state, at(31), name="reviewer", outcome="done")
    assert fired(state, 32, changed("/w/r")) == ["two-writers"]


def test_only_a_declared_reviewer_may_leave_its_worktree_as_it_was():
    """A reviewer with a worktree which it only read was called silent. A writer whose
    repository was left out is no reviewer: it still reads as silent and as a second writer."""
    quiet, busy = {"trees": {"/w/r": tree()}}, {"trees": {"/w/r": tree(changed=29)}}
    for reviewer in (True, False):
        state = make()
        begin(state, "x", repos=[], paths=("/w/r",), minutes=60, reviewer=reviewer)
        assert fired(state, 30, quiet) == ([] if reviewer else ["worker-silent"])
        assert fired(state, 30, busy) == ([] if reviewer else ["two-writers"])
        assert "worker-overrun" in fired(state, 90, quiet)
    with pytest.raises(cs.Refused, match="a reviewer holds no repository"):
        begin(make(), "x", reviewer=True)


def test_a_push_from_a_clone_of_one_branch_is_seen(tmp_path):
    _repo(tmp_path, "alpha")
    clone = tmp_path / "one"
    run = lambda *a: subprocess.run(a, check=True, capture_output=True)  # noqa: E731
    run("git", "clone", "-q", "--depth", "1", f"file://{tmp_path}/alpha.git", str(clone))
    git = ["git", "-C", str(clone)]
    run(*git, "config", "user.name", "t")
    run(*git, "config", "user.email", "t@example.com")
    run(*git, "checkout", "-q", "-b", "work")
    run(*git, "commit", "-q", "--allow-empty", "-m", "pushed")
    state = make()

    def unpushed():
        cs._ASKED.clear()
        return len(cs.gather(state, {"alpha": clone}, tmp_path)["trees"][str(clone)]["unpushed"])

    assert unpushed() == 1
    run(*git, "push", "-q", "-u", "origin", "work")
    assert cs._git(clone, "for-each-ref", "refs/remotes/origin/work") == ""
    assert unpushed() == 0
    run(*git, "commit", "-q", "--allow-empty", "-m", "not pushed")
    assert unpushed() == 1
    # A remote that does not answer proves nothing: both commits count.
    run(*git, "remote", "set-url", "origin", str(tmp_path / "gone"))
    assert unpushed() == 2


def test_check_reads_a_repository_whose_worktrees_stand_beside_it(tmp_path, monkeypatch):
    """`<root>/wt/alpha` beside `<root>/alpha` made the lookup ambiguous, and the check read
    nothing of any repository of the shift."""
    alpha = _repo(tmp_path, "alpha")
    monkeypatch.setattr(autonomic, "_root", lambda: tmp_path)
    linked = tmp_path / "wt" / "alpha"
    subprocess.run(["git", "-C", str(alpha), "worktree", "add", "-q", "-b", "w", str(linked)],
                   check=True, capture_output=True)
    (linked / "new.py").write_text("x = 1\n")
    state = make(repos={"growth": ["alpha"]})
    trees = autonomic._facts(state, tmp_path)["trees"]
    assert {p: (t["main"], t["dirty"]) for p, t in trees.items()} == {
        str(alpha): (True, 0), str(linked): (False, 1)}
    # Two clones are still two: the check says that it cannot read the repository.
    subprocess.run(["git", "clone", "-q", str(tmp_path / "alpha.git"),
                    str(tmp_path / "other" / "alpha")], check=True, capture_output=True)
    assert "error" in autonomic._facts(state, tmp_path)["trees"]["alpha"]


def test_start_keeps_every_path_and_check_finds_it_through_a_symlink(tmp_path, monkeypatch):
    alpha, mind = _repo(tmp_path, "alpha"), _mind(tmp_path, {"active.md": "\n"})
    second = tmp_path / "real" / "second"
    subprocess.run(["git", "-C", str(alpha), "worktree", "add", "-q", "-b", "w", str(second)],
                   check=True, capture_output=True)
    monkeypatch.setattr(autonomic, "_checkout", lambda name: {"alpha": alpha}.get(name))
    now = cs.utc_now()
    cs.save(mind, make(now=now, repos={"growth": ["alpha"]}), now)
    assert autonomic.main(["--mind", str(mind), "start", "w1", "--process", "growth", "--task",
                           "t", "--minutes", "30", "--repo", "alpha", "--path", str(alpha),
                           "--path", str(second)]) == 0
    state = cs.load(mind, SLOT)
    assert state["workers"][0]["paths"] == [str(alpha), str(second)]
    assert state["workers"][0]["path"] == str(second)   # what an older reader knows
    (tmp_path / "link").symlink_to(tmp_path / "real")
    linked = str(tmp_path / "link" / "second")
    state["workers"][0]["paths"] = [linked]
    assert set(cs.gather(state, {"alpha": alpha}, mind)["trees"]) == {str(alpha), linked}


# --- what was acknowledged, what it cost, and the human's minutes -------------------------------

def closed(tmp_path, state):
    (tmp_path / "batches").mkdir(exist_ok=True)
    state["closed"] = cs.iso(at(60))
    path = tmp_path / "batches" / f"{SLOT}.md"
    path.write_text(cs.record(state, []), encoding="utf-8")
    return path


def test_heart_reasons_about_the_release_alone_need_no_words(tmp_path):
    """The human's ruling of 2027-01-02."""
    failed = {"severity": "red", "text": "release validation FAILED"}
    stale = {"severity": "stale", "text": "release validation stale: source moved"}

    def read(*reasons, **kw):
        return {"status": "red", "age_hours": 1.0, "reasons": list(reasons), "unread": 0, **kw}

    state = make(heart="RED", heart_reasons=("typed",), heart_read=read(failed, stale))
    assert state["heart-reasons"] == [f"[red] {failed['text']}", f"[stale] {stale['text']}"]
    other = {"severity": "stale", "text": "alpha: CI status unknown"}
    for bad in (None, read(), read(stale), read(failed, other), read(failed, age_hours=7.0),
                read(failed, age_hours=None), read(failed, unread=1),
                read(failed, status="yellow"), read(failed, status="grey"),
                read({"severity": "red", "text": "release push credential refused: x"}),
                read({"severity": "red", "text": "a reason no rule knows"})):
        with pytest.raises(cs.Refused, match="in their own words"):
            make(heart="RED", heart_reasons=(failed["text"],), heart_read=bad)


def test_a_green_that_heart_does_not_bear_out_is_refused_and_says_what_heart_said():
    read = {"status": "red", "age_hours": 1.0, "unread": 0, "source": "published feed",
            "reasons": [{"severity": "red", "text": "alpha: CI failure"}]}
    with pytest.raises(cs.Refused, match=r"published feed, it is RED: \[red\] alpha: CI fail"):
        make(heart="GREEN", heart_read=read)
    with pytest.raises(cs.Refused, match="GREY .*offline"):
        make(heart="GREEN", heart_read={"status": "grey", "why": "offline", "reasons": []})
    assert make(heart="GREEN", heart_read={**read, "status": "green", "reasons": []})


def test_the_record_says_which_heart_reasons_were_acknowledged(tmp_path):
    state = make(heart="RED", heart_ack="Go", heart_reasons=("alpha: CI  failure", "beta: red"))
    text = closed(tmp_path, state).read_text()
    assert "- heart: RED\n- heart-reasons:\n  - alpha: CI failure\n  - beta: red\n- heart-ack:" in text
    del state["heart-reasons"]   # a state from before they were kept
    assert "heart-reasons" not in cs.record(state, [])


def test_a_shift_says_what_it_cost_and_how_much_of_that_is_unknown(tmp_path):
    state = make()
    for name, repo, tokens in (("a", "alpha", 120_000), ("b", "beta", None)):
        begin(state, name, repos=[repo])
        cs.end(state, at(20), name=name, outcome="done", tokens=tokens)
    text = closed(tmp_path, state).read_text()
    assert "Cost: 120,000 tokens and 1 worker(s) not known." in text
    assert "0 of 144 worker minutes, tokens not known" in text
    for worker in state["workers"]:
        del worker["tokens"]   # a state from before they were kept
    assert "Cost: tokens not known." in cs.record(state, [])
    state = make()
    begin(state, "c")
    with pytest.raises(cs.Refused, match="above 0"):
        cs.end(state, at(30), name="c", outcome="done", tokens=0)


def test_the_humans_review_minutes_are_written_once_where_a_brief_looks_for_them(tmp_path):
    path = closed(tmp_path, make())
    assert not _brief._has_minutes(path.read_text())
    assert autonomic.main(["--mind", str(tmp_path), "reviewed", SLOT, "25"]) == 0
    text = path.read_text()
    assert _brief._has_minutes(text) and "\n- review-minutes-actual: 25\n\n## Digest" in text
    import _batch
    rep = _batch.calibrate(tmp_path)   # it has no budget or forecast to compare them with
    assert rep["n"] == 0 and rep["cap_report"]["skipped_no_actual"] == []
    assert autonomic.main(["--mind", str(tmp_path), "reviewed", SLOT, "30"]) == 1
    assert path.read_text() == text
    assert _rulings.parse_record(SLOT, text)["errors"] == []


def test_a_reviewer_without_a_worktree_is_told_what_check_will_say(tmp_path, capsys):
    mind = _mind(tmp_path, {"active.md": "\n"})
    now = cs.utc_now()
    cs.save(mind, make(now=now), now)
    run = ["--mind", str(mind), "start", "r", "--process", "growth", "--task", "t",
           "--minutes", "30", "--reviewer"]
    assert autonomic.main(run) == 0
    assert "second writer" in capsys.readouterr().out
