"""Phase 14.3 maintenance brief (PyAutoBrain#737).

Witness: `batch brief --new <slot> --maintenance --out F --mind M` reads the
boards (14.1), files through the writer (14.2) into a Mind that is a linked
worktree or not a git checkout, and writes a `shadow: yes` brief whose
`tasks:` are only generated prompts (a `Source-key:`), each with a Witness and
a tier; read flags, cap and tiers hold; claimed and blocked prompts are passed
over; `backlog: scoped` gains `sources:`; `--live` makes a live brief with
no `gate-open:` (retired, PyAutoBrain#757); `brief --check` validates the `maintenance:` block; a main
git checkout is refused. Placeholder repos and fixture boards only — nothing
reads a real Heart, the network or the shared Mind.
"""

from __future__ import annotations

import copy
import datetime as dt
import io
import json
import re
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from _shift_fixtures import _batch, git_as_t as _git  # noqa: E402
import _brief  # noqa: E402
import _digest  # noqa: E402
import _maintain  # noqa: E402
import _maintain_write as W  # noqa: E402

NOW = dt.datetime(2026, 11, 27, 15, 0, tzinfo=dt.timezone.utc)
TS = "2026-11-27T14:00:00+00:00"
SLOT = "2026-11-28-am"
# `brief --new` stamps `dispatched:` with the wall clock, so review-at must be
# in the future whenever the suite runs (a fixed date failed every run after it).
REVIEW_AT = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1)).strftime("%Y-%m-%dT%H:%MZ")
ISSUE = "https://github.com/example-org/ExampleMind/issues/7"


def _row(i: int, repo: str, glance: bool) -> dict:
    row = {"repo": repo, "entry": f"scripts/s{i}.py", "date": "2026-07-30",
           "reason": "slow"}
    row.update({"marker": "SLOW", "passed": True, "status": "passed", "seconds": 10,
                "cap_s": 60, "measured_at": "2026-11-26T03:00:00Z"} if glance
               else {"marker": "NEEDS_FIX"})
    return row


#: Seven census rows: four glance (a proven SLOW removal), three judge.
ROWS = [_row(i, f"ws_{c}", glance=i % 2 == 0) for i, c in enumerate("abcdefg")]


def _board(rows=ROWS, ts=TS) -> dict:
    return {"ts": ts, "monitoring": {"findings": [
        {"id": f"no_run_census:{r['repo']}/{r['entry']}", "family": "no_run_census",
         "subject": f"{r['repo']}/{r['entry']}", "status": "yellow", "summary": "parked",
         "observed_at": ts, "fresh": True, "source": "snapshot", "evidence": r}
        for r in rows]}}


def _mk(m: Path) -> Path:
    for d in ("draft", "active"):
        (m / d).mkdir(parents=True, exist_ok=True)
    (m / "queue.md").write_text("# Queue\n\n## Live\n", encoding="utf-8")
    return m


@pytest.fixture
def plain_mind(tmp_path):
    return _mk(tmp_path / "mind")


@pytest.fixture
def main_mind(tmp_path):
    m = _mk(tmp_path / "main")
    _git(m, "init", "-q")
    _git(m, "add", "queue.md")
    _git(m, "commit", "-qm", "seed")
    return m


@pytest.fixture
def wt_mind(main_mind, tmp_path):
    wt = tmp_path / "wt"
    _git(main_mind, "worktree", "add", "-q", "--detach", str(wt))
    return _mk(wt)


@pytest.fixture(params=["plain", "wt"])
def mind(request):
    return request.getfixturevalue(f"{request.param}_mind")


def _cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = _batch.main(argv)
    return rc, out.getvalue(), err.getvalue()


@pytest.fixture(autouse=True)
def _no_published_ledger(monkeypatch):
    """Never the network: the published hygiene ledger reads as unread."""
    monkeypatch.setattr(_maintain, "ledger_url", lambda: (None, "tests: no ledger URL"))


#: A current hygiene ledger day with every keyed mode complete and clean.
CLEAN_LEDGER = {"date": "2026-11-27", "sha": "x",
                "rows": {m: 0 for m in ("refs", "docstrings", "escapes", "optdeps", "extras")},
                "status": {m: "clean" for m in ("refs", "docstrings", "escapes", "optdeps",
                                                "extras")},
                "not_scanned": {}, "absent_repos": {}, "unkeyed": [],
                "findings": {m: [] for m in ("refs", "docstrings", "escapes", "optdeps",
                                             "extras")}, "evidence": {}}


def _inputs(tmp_path, board=None, heart_verdict="GREEN", heart_ts=TS):
    (tmp_path / "ledger.jsonl").write_text(json.dumps(CLEAN_LEDGER) + "\n")
    b = tmp_path / "board.json"
    b.write_text(json.dumps(board if board is not None else _board()))
    h = tmp_path / "heart.json"
    h.write_text(json.dumps({"verdict": heart_verdict, "ts": heart_ts,
                             "repository_reasons": [], "red_reasons": []}))
    return b, h


def _new(tmp_path, mind, *extra, board=None, out="brief.md", mind_arg=True):
    b, h = _inputs(tmp_path, board)
    args = ["brief", "--new", SLOT, "--maintenance", "--review-at", REVIEW_AT,
            "--board-json", str(b), "--census-json", str(tmp_path / "absent.json"),
            "--heart-json", str(h), "--home", str(tmp_path / "home"),
            "--hygiene-json", str(tmp_path / "ledger.jsonl"),
            "--at", NOW.isoformat()]
    if out:
        args += ["--out", str(tmp_path / out)]
    if mind_arg:
        args += ["--mind", str(mind)]
    return _cli(args + list(extra))


def _parsed(path: Path) -> dict:
    return _brief.parse(path.read_text(encoding="utf-8"))["brief"]


def _check(tmp_path, brief: Path, mind: Path):
    _b, h = _inputs(tmp_path)
    return _cli(["brief", "--check", str(brief), "--mind", str(mind), "--heart-json", str(h),
                 "--no-premise", "--at", NOW.isoformat(), "--json"])


def _generated(mind: Path, rows=ROWS, cap=10) -> list[str]:
    """File generated prompts with the writer directly (an earlier run)."""
    raw = {"census": _maintain.census_findings({"rows": rows}, now=NOW)}
    reads = {"census": {"ok": True, "stale": False, "partial": False,
                        "source": "fixture", "age_hours": 1.0}}
    res = W.file_findings(raw["census"], reads, mind, cap=cap,
                          state_path=mind.parent / "earlier" / W.STATE_NAME, now=NOW)
    return [r["path"] for r in res["filed"]]


HAND = """\
# A hand-written task

Type: feature
Target: ws_a
Repos:
- ws_a
Difficulty: small
Consequence: glance
Witness: a unit test
Review-minutes: 3
Unattended: ready

Body.
"""


# --- the witness ------------------------------------------------------------------

def test_maintenance_brief_is_shadow_and_names_only_generated_prompts(mind, tmp_path):
    hand = mind / "draft" / "feature" / "ws_a" / "hand.md"
    hand.parent.mkdir(parents=True)
    hand.write_text(HAND, encoding="utf-8")
    rc, out, err = _new(tmp_path, mind)
    assert rc == 0, err
    brief = _parsed(tmp_path / "brief.md")
    assert _brief.is_shadow(brief)
    assert "maintenance" in brief and _brief.maintenance_goal(brief).startswith("maintenance:")
    tasks = _brief.tasks_of(brief)
    assert len(tasks) >= 5
    assert not any("hand.md" in t for t in tasks)          # none named by hand
    for t in tasks:
        text = (mind / t).read_text()
        assert _brief.source_key(text)
        g = _batch.grade(mind / t, mind)
        assert g["witness"] and g["consequence"] in ("glance", "judge")
    # Cheapest tier first.
    tiers = [_batch.grade(mind / t, mind)["consequence"] for t in tasks]
    assert tiers == sorted(tiers, key=("notify", "glance", "judge").index)
    # Only the named tasks run: no backlog dip at all.
    assert brief["backlog"]["value"] == "none" and "scoped" not in brief
    assert "## Maintenance" in (tmp_path / "brief.md").read_text()
    # brief --check accepts it and lists each named task with tier and Witness.
    rc, out, err = _check(tmp_path, tmp_path / "brief.md", mind)
    res = json.loads(out)
    assert rc == 0 and res["ok"], res["errors"]
    assert [m["path"] for m in res["maintenance"]] == tasks
    assert all(m["witness"] and m["tier"] in ("glance", "judge") and m["source_key"]
               for m in res["maintenance"])
    assert any(n.startswith("Maintenance shift") for n in res["notes"])
    assert not any("goal 1 of goals.md" in w for w in res["warnings"])


def test_a_shadow_maintenance_brief_makes_no_shift_issue(plain_mind, tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(_batch, "create_shift_issue", lambda *a, **k: called.append(a))
    rc, _, err = _new(tmp_path, plain_mind)
    assert rc == 0, err
    assert called == []
    assert "issue" not in _brief.parse((tmp_path / "brief.md").read_text())["top"]


def test_existing_generated_prompts_are_named_too(plain_mind, tmp_path):
    earlier = _generated(plain_mind, ROWS[:2])
    rc, _, err = _new(tmp_path, plain_mind, "--maintenance-cap", "7")
    assert rc == 0, err
    tasks = _brief.tasks_of(_parsed(tmp_path / "brief.md"))
    # The two filed earlier (not re-filed) and the five filed now.
    assert len(tasks) == 7 and set(earlier) <= set(tasks)
    assert len(list(plain_mind.glob("draft/maintenance/**/*.md"))) == 7


# --- read flags ---------------------------------------------------------------------

def test_a_stale_source_files_and_names_nothing(plain_mind, tmp_path):
    earlier = _generated(plain_mind, ROWS[:2])
    old = (NOW - dt.timedelta(hours=10)).isoformat()
    rc, _, err = _new(tmp_path, plain_mind, board=_board(ts=old))
    assert rc == 0, err
    assert "nothing filed or named from census" in err
    brief = _parsed(tmp_path / "brief.md")
    assert _brief.tasks_of(brief) == []
    assert sorted(str(p.relative_to(plain_mind)) for p in
                  plain_mind.glob("draft/**/*.md")) == sorted(earlier)   # nothing new
    text = (tmp_path / "brief.md").read_text()
    assert "stale read" in text and all(e in text for e in earlier)  # passed over, said


def test_a_key_the_fresh_read_no_longer_lists_is_not_named(plain_mind, tmp_path):
    gone = _generated(plain_mind, [_row(9, "ws_z", glance=True)])
    rc, _, err = _new(tmp_path, plain_mind)
    assert rc == 0, err
    assert gone[0] not in _brief.tasks_of(_parsed(tmp_path / "brief.md"))
    assert "no longer lists" in (tmp_path / "brief.md").read_text()


# --- cap and tiers ------------------------------------------------------------------

def test_the_cap_holds(plain_mind, tmp_path):
    rc, _, err = _new(tmp_path, plain_mind, "--maintenance-cap", "glance 1, judge 1")
    assert rc == 0, err
    brief = _parsed(tmp_path / "brief.md")
    assert len(_brief.tasks_of(brief)) == 2
    assert _brief.maintenance_of(brief)["cap"] == 2
    assert len(list(plain_mind.glob("draft/maintenance/**/*.md"))) == 2


def test_tiers_filter_what_is_named(plain_mind, tmp_path):
    _generated(plain_mind, [ROWS[1]])                     # an open judge prompt
    rc, _, err = _new(tmp_path, plain_mind, "--maintenance-tiers", "glance",
                      "--maintenance-cap", "7")
    assert rc == 0, err
    tasks = _brief.tasks_of(_parsed(tmp_path / "brief.md"))
    assert len(tasks) == 4
    assert {_batch.grade(plain_mind / t, plain_mind)["consequence"] for t in tasks} == {"glance"}
    assert "not in the brief's tiers" in (tmp_path / "brief.md").read_text()


def _subsection(text: str, title: str) -> list[str]:
    """The `- ` lines under `### <title> (…)` of the `## Maintenance` section."""
    out, on = [], False
    for line in text.splitlines():
        if line.startswith("### "):
            on = line.startswith(f"### {title} (")
        elif on and line.startswith("- ") and line != "- none" \
                and not line.startswith("- write held:"):
            out.append(line)
    return out


@pytest.mark.parametrize("preview,cap", [(False, "7"), (True, "7"), (False, "2")])
def test_out_of_tier_findings_are_listed_never_dropped(plain_mind, tmp_path, preview, cap):
    """PyAutoBrain#767: every finding read is accounted for. Under tiers glance
    the three judge census rows appear under `### Out of tier`, and filed +
    skipped + out of tier covers all seven rows exactly once and sums to the
    header's "N finding(s) read" — in a preview and past the cap too."""
    out = None if preview else "brief.md"
    rc, stdout, err = _new(tmp_path, plain_mind, "--maintenance-tiers", "glance",
                           "--maintenance-cap", cap, out=out)
    assert rc == 0, err
    text = stdout if preview else (tmp_path / "brief.md").read_text()
    oot = _subsection(text, "Out of tier")
    assert len(oot) == 3 and "### Out of tier (3)" in text
    assert all("tier judge not in the brief's tiers (glance)" in ln for ln in oot)
    judge = {f"{r['repo']}/{r['entry']}" for r in ROWS if r["marker"] == "NEEDS_FIX"}
    assert {s for s in judge for ln in oot if s in ln} == judge
    accounted = (_subsection(text, "Filed") + _subsection(text, "Skipped by the writer")
                 + oot)
    subjects = {f"{r['repo']}/{r['entry']}" for r in ROWS}
    assert sorted(s for s in subjects for ln in accounted if s in ln) == sorted(subjects)
    read = int(re.search(r"\): (\d+) finding\(s\) read", text).group(1))
    assert len(accounted) == read == len(ROWS)
    if cap == "2":
        assert any("cap 2 reached" in ln for ln in _subsection(text, "Skipped by the writer"))


# --- claimed and blocked ------------------------------------------------------------

def test_claimed_and_blocked_prompts_are_passed_over(plain_mind, tmp_path):
    earlier = _generated(plain_mind, ROWS[:3])
    claimed, blocked = Path(earlier[0]), plain_mind / earlier[1]
    (plain_mind / "active.md").write_text(
        f"# Active\n\n## {claimed.stem}\n- issue: none\n- status: started\n",
        encoding="utf-8")
    blocked.write_text(blocked.read_text().replace(
        "Unattended:", "Blocked-by: ExampleOrg#1\nUnattended:", 1), encoding="utf-8")
    rc, _, err = _new(tmp_path, plain_mind)
    assert rc == 0, err
    tasks = _brief.tasks_of(_parsed(tmp_path / "brief.md"))
    assert earlier[0] not in tasks and earlier[1] not in tasks and earlier[2] in tasks
    text = (tmp_path / "brief.md").read_text()
    assert "claimed in active.md" in text and "blocked (ExampleOrg#1)" in text


#: The claim that held a workspace at the 2026-11-30-pm launch
#: (PyAutoMind#617), with the instance's repo and owner names swapped for
#: the tenant firewall's placeholders: its `coordination:` line names other tasks.
CLAIM_1130 = """\
# Active

## maint-escapes-interferometer-pixelization
- issue: https://github.com/ExampleOrg/demo_workspace/issues/721
- issued: 2026-11-29
- session: shift worker 2026-11-29-pm (9ae1d7fb-2eb7-450b-ae55-b0c5b43ff9c2)
- status: workspace-shipped, awaiting-merge (glance: close-out runs the Witness and merges on green)
- workspace-pr: https://github.com/ExampleOrg/demo_workspace/pull/726
- worktree: ~/Code/example-wt/maint-escapes-interferometer-pixelization
- repos:
  - demo_workspace: feature/maint-escapes-interferometer-pixelization
- prompt: active/maint_escapes_demo_workspace_scripts_interferometer_features_p.md
- coordination: shift 2026-11-29-pm runs maint_escapes_demo_workspace_scripts_interferometer_features_{a,l,m,p} in parallel on demo_workspace; each edits one disjoint likelihood_function.py on its own branch
"""


@pytest.fixture
def demo_repos(monkeypatch):
    """The placeholder workspaces count as known repos, as the real ones do,
    so a prompt's `Repos:` declares them (`grade()["declared_repos"]`)."""
    import _sizing  # noqa: E402
    monkeypatch.setattr(_sizing, "KNOWN_REPOS",
                        _sizing.KNOWN_REPOS | {"demo_workspace", "demo_workspace_test"})


def _claimed_repo_mind(mind: Path) -> tuple[list[str], dict, set]:
    """Two judge prompts, demo_workspace's first in order, and the
    2026-11-30-pm claim on demo_workspace."""
    found = _maintain.census_findings({"rows": [
        _row(1, "demo_workspace", glance=False),
        _row(3, "demo_workspace_test", glance=False)]}, now=NOW)
    reads = {"census": {"ok": True, "stale": False, "partial": False,
                        "source": "fixture", "age_hours": 1.0}}
    res = W.file_findings(found, reads, mind, cap=10,
                          state_path=mind.parent / "s" / W.STATE_NAME, now=NOW)
    (mind / "active.md").write_text(CLAIM_1130, encoding="utf-8")
    return sorted(r["path"] for r in res["filed"]), reads, {f.key for f in found}


def test_a_prompt_whose_repo_is_claimed_is_passed_over_and_the_next_named(plain_mind, demo_repos):
    """Replay of 2026-11-30-pm: the demo_workspace task is passed over
    for the claim, and the next eligible judge prompt takes the slot."""
    (al, af), reads, present = _claimed_repo_mind(plain_mind)
    assert "/demo_workspace/" in al and "demo_workspace_test" in af
    named, passed = _batch.pick_generated(plain_mind, reads, present, {"judge": 1},
                                          ["judge"])
    assert [r["path"] for r in named] == [af]
    assert (al, "repo demo_workspace claimed by "
                "`maint-escapes-interferometer-pixelization` in active.md") in passed


def test_a_coordination_line_naming_the_task_frees_its_repo(plain_mind, demo_repos):
    (al, _af), reads, present = _claimed_repo_mind(plain_mind)
    active = plain_mind / "active.md"
    active.write_text(active.read_text() + f"- conflict-override: {Path(al).stem}\n")
    named, _ = _batch.pick_generated(plain_mind, reads, present, {"judge": 1}, ["judge"])
    assert [r["path"] for r in named] == [al]


def test_check_warns_on_a_named_task_whose_repo_is_claimed(plain_mind, demo_repos):
    (al, af), _reads, _ = _claimed_repo_mind(plain_mind)
    brief = {"maintenance": {"value": "", "children": []},
             "tasks": {"value": "", "children": [{"text": al}, {"text": af}]}}
    rows = {m["path"]: m["claimed"] for m in _batch.maintenance_tasks(brief, plain_mind)}
    assert rows[al].startswith("repo demo_workspace claimed by "
                               "`maint-escapes-interferometer-pixelization`")
    assert rows[af] == ""


def test_brief_check_prints_the_claimed_repo_warning(plain_mind, demo_repos, tmp_path):
    (al, _af), _reads, _ = _claimed_repo_mind(plain_mind)
    _new(tmp_path, plain_mind)
    path = tmp_path / "brief.md"
    path.write_text(path.read_text().replace("  - tasks:", f"  - tasks:\n    - {al}", 1))
    rc, out, err = _check(tmp_path, path, plain_mind)
    warns = json.loads(out)["warnings"]
    assert any(w.startswith(f"brief.tasks: {Path(al).stem} will not start — repo "
                            "demo_workspace claimed by") for w in warns), warns


# --- tasks that edit PyAutoMind ------------------------------------------------------

#: A ledger rule of the test's own, so a copy of the real list would fail here.
LEDGER_RULE = """\
def is_ledger_path(path):
    return path.startswith("ledger/") or path == "open.md"
"""


def _with_ledger(mind: Path) -> Path:
    (mind / "scripts").mkdir(exist_ok=True)
    (mind / "scripts" / "ledger_merge.py").write_text(LEDGER_RULE)
    return mind


def _mind_rows(n: int, entry="skills/s{}/run.py") -> list[dict]:
    return [dict(_row(i, "PyAutoMind", glance=False), entry=entry.format(i)) for i in range(n)]


@pytest.mark.parametrize("cap", [1, 3])
def test_a_task_that_edits_mind_is_filed_but_never_named_nor_given_a_slot(mind, tmp_path, cap):
    """No worker can commit to PyAutoMind, so PyAutoMind#659 could not be done in a shift."""
    _with_ledger(mind)
    board = _board(_mind_rows(4) + [_row(i, f"ws_{i}", glance=False) for i in range(4)])
    for again in (False, True):   # filed by this brief, then already open
        rc, _, err = _new(tmp_path, mind, "--maintenance-cap", f"judge {cap}", board=board)
        assert rc == 0, err
        text = (tmp_path / "brief.md").read_text()
        tasks = _brief.tasks_of(_parsed(tmp_path / "brief.md"))
        assert len(tasks) == cap and not any("pyautomind" in t for t in tasks)
        ours = sorted(p.relative_to(mind).as_posix()
                      for p in mind.glob("draft/maintenance/pyautomind/*.md"))
        assert len(ours) == min(4, cap * (2 if again else 1))     # still filed
        passed = _subsection(text, "Passed over")
        for rel in ours:
            line, = [x for x in passed if x.startswith(f"- {rel}: ")]
            assert "it changes PyAutoMind/skills/s" in line and "do it in a chat" in line
        filed = _subsection(text, "Filed")
        assert sum("ws_" in x for x in filed) == (cap if not again else min(cap, 4 - cap))
        assert all(("outside the cap" in x) == ("pyautomind" in x) for x in filed)
    # What waits is not said to wait for a slot, which would give its kind a turn.
    assert not any("judge cap" in x and "PyAutoMind" in x
                   for x in _subsection(text, "Skipped by the writer"))


def _mind_prompt(paths, repos=("PyAutoMind",)) -> str:
    return ("# T\n\nTarget: pyautomind\nRepos:\n" + "".join(f"- {r}\n" for r in repos)
            + "Source-key: k\n\nBody.\n\n"
            + ("Paths: " + ", ".join(f"`{p}`" for p in paths) + "\n" if paths else ""))


@pytest.mark.parametrize("paths,repos,said", [
    (["skills/a/SKILL.md"], ["PyAutoMind"], "PyAutoMind/skills/a/SKILL.md"),
    (["PyAutoMind/skills/a.md"], ["ws_b", "PyAutoMind"], "PyAutoMind/skills/a.md"),
    (["ledger/a.md", "AGENTS.md"], ["PyAutoMind"], "PyAutoMind/AGENTS.md"),
    ([], ["PyAutoMind"], "names no file"),
    (["a.py"], ["ws_b", "PyAutoMind"], "names no file"),
    (["ledger/a.md", "open.md"], ["PyAutoMind"], ""),
    (["ws_b/a.py"], ["PyAutoMind", "ws_b"], ""),   # only seen in PyAutoMind
    (["skills/a/SKILL.md"], ["ws_b"], ""),
    (["skills/a/SKILL.md"], ["`PyAutoMind`"], "PyAutoMind/skills/a/SKILL.md"),
    (["skills/a/SKILL.md"], ["PyAutoLabs/PyAutoMind"], "PyAutoMind/skills/a/SKILL.md"),
    (["ledger/a.md:12", "open.md:3-9"], ["PyAutoMind"], ""),
])
def test_which_mind_tasks_a_shift_can_finish_is_the_ledgers_own_rule(plain_mind, paths, repos,
                                                                     said):
    text = _mind_prompt(paths, repos)
    why = _brief.mind_task_why(text, _with_ledger(plain_mind))
    assert said in why and bool(why) == bool(said)
    if any(p.startswith("ledger/") for p in paths):   # a rule that cannot be read accepts nothing
        (plain_mind / "scripts" / "ledger_merge.py").unlink()
        assert "could not be read" in _brief.mind_task_why(text, plain_mind)


@pytest.mark.parametrize("head", ["Target: ws_b, PyAutoMind\n", ""])
def test_a_mind_task_is_known_without_a_repos_block(plain_mind, head):
    """From every repo in `Target:`, or from the folder the prompt is filed in."""
    f = plain_mind / "draft" / "bug" / "pyautomind" / "t.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"# T\n\n{head}\nFix `PyAutoMind/skills/a.md`.\n")
    _, said = _brief.mind_findings("t", f, _with_ledger(plain_mind), True)
    assert "it changes PyAutoMind/skills/a.md" in said[0]


def test_check_says_a_mind_task_named_by_hand_cannot_be_finished(plain_mind, tmp_path):
    _with_ledger(plain_mind)
    rc, _, err = _new(tmp_path, plain_mind, "--maintenance-cap", "1",
                      board=_board([*_mind_rows(1), ROWS[1]]))
    assert rc == 0, err
    brief = tmp_path / "brief.md"
    rel = next(plain_mind.glob("draft/maintenance/pyautomind/*.md"))
    clean = brief.read_text()
    assert not [e for e in json.loads(_check(tmp_path, brief, plain_mind)[1])["errors"]]
    brief.write_text(clean.replace("  - tasks:", "  - tasks:\n    - "
                                   + rel.relative_to(plain_mind).as_posix(), 1))
    rc, out, _ = _check(tmp_path, brief, plain_mind)
    res = json.loads(out)
    line, = [e for e in res["errors"] if rel.stem in e]
    assert rc != 0 and "cannot be finished in a shift" in line and "do it in a chat" in line
    assert not [n for n in res["notes"] if n.startswith("organ rule") and rel.stem in n]
    # A hand-written one may only cite the path, and another shift is not a maintenance one.
    hand = plain_mind / "draft" / "hand.md"
    hand.write_text(HAND.replace("ws_a", "PyAutoMind") + "Trim `skills/a/SKILL.md`.\n")
    assert _brief.mind_findings("hand", hand, plain_mind, False) == ([], [])
    for got in (_brief.mind_findings("hand", hand, plain_mind, True),
                _brief.mind_findings(rel.stem, rel, plain_mind, False)):
        assert got[0] == [] and "cannot be finished in a shift" in got[1][0]


# --- backlog: scoped + sources ------------------------------------------------------

def _rec(name, *, key="", tier="glance", epic=""):
    return {"path": f"draft/x/{name}.md", "source_key": key, "consequence": tier,
            "epic": epic, "themes": [], "lane": "any"}


GATE = "  - maintenance:\n    - sources: census\n"


def _scoped_brief(scoped: str, exclude: str = "", gate: str = GATE) -> dict:
    text = ("- dispatched: 2026-11-28T00:00Z\n- review-at: 2026-11-28T12:00Z\n- brief:\n"
            "  - goals:\n    - 1. g\n" + gate + "  - backlog: scoped\n  - scoped:\n" + scoped
            + ("  - exclude:\n" + exclude if exclude else "") + "  - lanes: any\n")
    return _brief.parse(text)["brief"]


def test_scoped_sources_admit_only_generated_prompts():
    recs = [_rec("gen", key="no_run:r/a"), _rec("hand"), _rec("gen_judge", key="k2",
                                                              tier="judge")]
    kept, rejected, _ = _brief.scope(recs, _scoped_brief("    - sources: maintenance\n"))
    assert [Path(r["path"]).stem for r in kept] == ["gen", "gen_judge"]
    assert dict(rejected)["draft/x/hand.md"] == "outside the brief's scoped backlog"
    # sources narrows tiers: a generated judge prompt is out under tiers: glance.
    kept, _, _ = _brief.scope(recs, _scoped_brief("    - sources: maintenance\n"
                                                  "    - tiers: glance\n"))
    assert [Path(r["path"]).stem for r in kept] == ["gen"]
    assert _brief._scoped_match(recs[0], {"sources": ["maintenance"], "tiers": ["glance"]}) \
        == "scoped tier glance · source maintenance"
    # Without sources, tiers alone admit a hand-written prompt as before.
    kept, _, _ = _brief.scope(recs, _scoped_brief("    - tiers: glance\n"))
    assert {Path(r["path"]).stem for r in kept} == {"gen", "hand"}
    # exclude: sources keeps generated prompts out.
    kept, _, _ = _brief.scope(recs, _scoped_brief("    - tiers: glance\n",
                                                  "    - sources: maintenance\n"))
    assert [Path(r["path"]).stem for r in kept] == ["hand"]


def test_survey_records_carry_the_source_key(plain_mind):
    paths = _generated(plain_mind, ROWS[:1])
    rec = next(r for r in _batch.survey(plain_mind) if r["path"] == paths[0])
    assert rec["source_key"] == "no_run:ws_a/scripts/s0.py"


# --- --live --------------------------------------------------------------------------

def test_live_writes_no_gate_line_and_check_passes(plain_mind, tmp_path):
    """The M3 gate was granted 2026-11-29 (PyAutoBrain#757): `--live` alone
    makes a live maintenance brief, with no `gate-open:` line, and
    `brief --check` passes it."""
    rc, _, err = _new(tmp_path, plain_mind, "--live", "--issue", ISSUE)
    assert rc == 0, err
    path = tmp_path / "brief.md"
    assert "gate-open" not in path.read_text()
    brief = _parsed(path)
    assert not _brief.is_shadow(brief)
    assert _brief.tasks_of(brief)
    assert _brief.check(path, plain_mind)["ok"], _brief.check(path, plain_mind)["errors"]
    # A shadow brief hand-edited to live passes too.
    shadow = tmp_path / "shadow.md"
    _new(tmp_path, plain_mind, out="shadow.md")
    shadow.write_text(shadow.read_text().replace("shadow: yes", "shadow: no"))
    assert _brief.check(shadow, plain_mind)["ok"]


def test_gate_open_is_a_retired_no_op(plain_mind, tmp_path):
    rc, _, err = _new(tmp_path, plain_mind, "--live", "--gate-open", "--issue", ISSUE)
    assert rc == 0, err
    assert "gate-open" not in (tmp_path / "brief.md").read_text()
    rc, _, err = _new(tmp_path, plain_mind, "--gate-open", out="shadow.md")
    assert rc == 0, err
    assert _brief.is_shadow(_parsed(tmp_path / "shadow.md"))
    rc, _, err = _cli(["brief", "--new", SLOT, "--review-at", REVIEW_AT, "--live"])
    assert rc == 2 and "--maintenance" in err


def test_an_old_brief_with_the_gate_open_line_still_parses_and_passes(plain_mind,
                                                                        tmp_path):
    rc, _, err = _new(tmp_path, plain_mind, "--live", "--issue", ISSUE)
    assert rc == 0, err
    path = tmp_path / "brief.md"
    path.write_text(path.read_text().replace(
        "  - maintenance:\n", "  - maintenance:\n    - gate-open: PyAutoBrain#574\n"))
    assert "gate-open: PyAutoBrain#574" in path.read_text()
    res = _brief.check(path, plain_mind)
    assert res["ok"], res["errors"]
    assert _brief.maintenance_of(_parsed(path))["cap"] >= 0


# --- brief --check validates the block -----------------------------------------------

@pytest.mark.parametrize("line, needle", [
    ("    - sources: census, gossip\n", "brief.maintenance.sources"),
    ("    - tiers: glance, urgent\n", "brief.maintenance.tiers"),
    ("    - cap: many\n", "brief.maintenance.cap"),
    ("    - colour: blue\n", "brief.maintenance.colour: unknown"),
])
def test_check_validates_the_maintenance_block(plain_mind, tmp_path, line, needle):
    rc, _, err = _new(tmp_path, plain_mind)
    assert rc == 0, err
    path = tmp_path / "brief.md"
    path.write_text(path.read_text().replace("  - maintenance:\n",
                                             "  - maintenance:\n" + line, 1))
    res = _brief.check(path, plain_mind)
    assert not res["ok"] and any(needle in e for e in res["errors"]), res["errors"]


def test_check_wants_the_maintenance_goal_and_flags_a_hand_task(plain_mind, tmp_path):
    hand = plain_mind / "draft" / "feature" / "ws_a" / "hand.md"
    hand.parent.mkdir(parents=True)
    hand.write_text(HAND, encoding="utf-8")
    _new(tmp_path, plain_mind)
    path = tmp_path / "brief.md"
    text = path.read_text().replace("1. maintenance: board", "1. tidy the board")
    text = text.replace("  - tasks:", "  - tasks:\n    - draft/feature/ws_a/hand.md", 1)
    path.write_text(text)
    res = _brief.check(path, plain_mind)
    assert any("maintenance brief names its goal" in e for e in res["errors"])
    assert any("hand.md has no `Source-key:`" in w for w in res["warnings"])


def test_check_refuses_an_unknown_scoped_source(plain_mind, tmp_path):
    _new(tmp_path, plain_mind)
    path = tmp_path / "brief.md"
    path.write_text(path.read_text().replace(
        "  - backlog: none", "  - backlog: scoped\n  - scoped:\n    - sources: rumours"))
    res = _brief.check(path, plain_mind)
    assert any("brief.scoped.sources: rumours" in e for e in res["errors"])


# --- the write guard -----------------------------------------------------------------

def test_a_main_checkout_mind_is_refused(main_mind, tmp_path):
    rc, out, err = _new(tmp_path, main_mind)
    assert rc == 2 and "main git checkout" in err
    assert not (tmp_path / "brief.md").exists()
    assert not list(main_mind.glob("draft/**/*.md"))
    assert not (tmp_path / "home").exists()


def test_an_implicit_mind_is_refused_with_out(plain_mind, tmp_path):
    rc, _, err = _new(tmp_path, plain_mind, mind_arg=False)
    assert rc == 2 and "--mind is required" in err
    assert not (tmp_path / "brief.md").exists()


def test_a_preview_files_nothing(plain_mind, tmp_path):
    earlier = _generated(plain_mind, ROWS[:1])
    rc, out, err = _new(tmp_path, plain_mind, out="")
    assert rc == 0, err
    assert "a preview (no --out) writes nothing" in out
    assert [str(p.relative_to(plain_mind)) for p in
            plain_mind.glob("draft/**/*.md")] == earlier
    assert earlier[0] in _brief.tasks_of(_brief.parse(out)["brief"])


# --- the digest names it ---------------------------------------------------------------

def test_the_digest_names_a_maintenance_shift(plain_mind, tmp_path):
    _new(tmp_path, plain_mind)
    brief = _parsed(tmp_path / "brief.md")
    line = _brief.maintenance_line(brief)
    assert line.startswith("Maintenance shift — goal: maintenance: board findings")
    slot = tmp_path / "slot"
    slot.mkdir()
    digest = _digest.build(brief, slot, {}, health=lambda url: {}, mind=plain_mind)
    assert line in digest
    assert _brief.maintenance_line({"goals": brief["goals"]}) == ""


# --- review fixes (2026-11-27), revised for the retired gate (#757) ---------------

LIVE = """\
- dispatched: 2026-11-28T00:00Z
- review-at: 2026-11-28T12:00Z
- issue: https://github.com/example-org/ExampleMind/issues/7
- brief:
  - goals:
    - 1. g
{body}  - review-minutes: 45
  - lanes: any local-dev
  - merge-cap: 1
  - token-budget: 1000
"""


def test_a_live_brief_with_the_block_deleted_may_name_generated_tasks(plain_mind,
                                                                      tmp_path):
    rc, _, err = _new(tmp_path, plain_mind, "--live", "--issue", ISSUE)
    assert rc == 0, err
    path = tmp_path / "brief.md"
    text = path.read_text()
    start = text.index("  - maintenance:\n")
    end = text.index("  - tasks:")
    path.write_text(text[:start] + text[end:])          # the block deleted, tasks kept
    res = _brief.check(path, plain_mind)
    assert not any("Source-key" in e for e in res["errors"]), res["errors"]


# --- ruling (a) of 2026-12-01: the rehearsal gap is not judged at a maintenance launch --

REHEARSAL_GAP = "release validation incomplete: no rehearsal for current source"


def _stale_check(tmp_path, mind, stale, *, maintenance=True):
    """`brief --check` of a live maintenance brief (or, with
    `maintenance=False`, the same brief without its block) against a fresh
    STALE Heart read with these stale reasons, and no `heart-ack:`."""
    rc, _, err = _new(tmp_path, mind, "--live", "--issue", ISSUE)
    assert rc == 0, err
    path = tmp_path / "brief.md"
    if not maintenance:
        text = path.read_text()
        path.write_text(text[:text.index("  - maintenance:\n")]
                        + text[text.index("  - tasks:"):])
    h = tmp_path / "stale.json"
    h.write_text(json.dumps({"verdict": "STALE", "ts": TS, "red_reasons": [],
                             "yellow_reasons": [], "stale_reasons": list(stale),
                             "repository_reasons": []}))
    rc, out, _ = _cli(["brief", "--check", str(path), "--mind", str(mind),
                       "--heart-json", str(h), "--no-premise", "--at", NOW.isoformat(),
                       "--json"])
    return rc, json.loads(out)


def test_ruling_a_a_maintenance_brief_with_only_the_rehearsal_gap_needs_no_ack(
        plain_mind, tmp_path):
    rc, res = _stale_check(tmp_path, plain_mind, [REHEARSAL_GAP])
    assert rc == 0 and not any("heart-ack" in e for e in res["errors"]), res["errors"]
    assert res["heart"]["not_judged"] == [REHEARSAL_GAP]
    assert any("not judged (ruling a, 2026-12-01)" in n for n in res["notes"]), res["notes"]


@pytest.mark.parametrize("stale", [
    [REHEARSAL_GAP, "release validation stale: source moved since rehearsal"],
    ["release validation incomplete: no rehearsal for current source (partial)"],
], ids=["another-reason", "not-the-exact-text"])
def test_ruling_a_any_other_stale_reason_still_needs_the_ack(plain_mind, tmp_path, stale):
    rc, res = _stale_check(tmp_path, plain_mind, stale)
    assert rc == 1 and any(e.startswith("heart-ack: missing") for e in res["errors"])


def test_ruling_a_a_non_maintenance_brief_still_needs_the_ack(plain_mind, tmp_path):
    rc, res = _stale_check(tmp_path, plain_mind, [REHEARSAL_GAP],
                           maintenance=False)
    assert rc == 1 and any(e.startswith("heart-ack: missing") for e in res["errors"])


def test_a_live_brief_may_scope_or_exclude_by_sources(plain_mind, tmp_path):
    for body in ("  - backlog: scoped\n  - scoped:\n    - sources: maintenance\n",
                 "  - backlog: fill-idle\n  - exclude:\n    - sources: maintenance\n"):
        path = tmp_path / "live.md"
        path.write_text(LIVE.format(body=body))
        res = _brief.check(path, plain_mind)
        assert not any("sources" in e for e in res["errors"]), (body, res["errors"])


def _gen_and_hand(plain_mind):
    gen = _generated(plain_mind, [_row(0, "ws_a", glance=True)])[0]
    hand = plain_mind / "draft" / "feature" / "ws_a" / "hand.md"
    hand.parent.mkdir(parents=True)
    hand.write_text(HAND, encoding="utf-8")
    recs = _batch.survey(plain_mind)
    assert next(r for r in recs if r["path"] == gen)["unattended"] == "ready"
    return gen, recs


def test_an_ordinary_live_brief_never_dips_a_generated_draft(plain_mind, tmp_path):
    """The shift-type rule (human decision 2026-11-29): a dev shift never dips
    a generated prompt, whatever its dip policy."""
    gen, recs = _gen_and_hand(plain_mind)
    for body in ("  - backlog: fill-idle\n",
                 "  - backlog: scoped\n  - scoped:\n    - tiers: glance\n"):
        path = tmp_path / "live.md"
        path.write_text(LIVE.format(body=body))
        brief = _parsed(path)
        kept, rejected, _ = _brief.scope(recs, brief)
        assert gen not in [r["path"] for r in kept]
        assert dict(rejected)[gen] == _brief.DEV_SHIFT_GENERATED_REASON
        assert "draft/feature/ws_a/hand.md" in [r["path"] for r in kept]
        d = _batch.plan(recs, session_lane="local-dev", brief=brief, queue=["x"])
        assert gen not in [m["path"] for m in d["members"]]


def test_a_maintenance_brief_without_gate_open_dips_a_generated_draft(plain_mind,
                                                                      tmp_path):
    gen, recs = _gen_and_hand(plain_mind)
    for body in ("  - backlog: fill-idle\n",
                 "  - backlog: scoped\n  - scoped:\n    - sources: maintenance\n"):
        path = tmp_path / "live.md"
        path.write_text(LIVE.format(body=body + GATE))
        assert "gate-open" not in path.read_text()
        kept, _, _ = _brief.scope(recs, _parsed(path))
        assert gen in [r["path"] for r in kept], body


def test_an_ordinary_brief_naming_a_generated_prompt_runs_it(plain_mind, tmp_path):
    gen, recs = _gen_and_hand(plain_mind)
    path = tmp_path / "live.md"
    path.write_text(LIVE.format(body=f"  - tasks:\n    - {gen}\n  - backlog: none\n"))
    brief = _parsed(path)
    kept, _, _ = _brief.scope(recs, brief)
    assert [r["path"] for r in kept] == [gen]
    assert _brief.check(path, plain_mind)["ok"]


def test_a_passed_over_draft_is_never_dipped_by_a_maintenance_brief(plain_mind, tmp_path):
    earlier = _generated(plain_mind, ROWS[:3])
    (plain_mind / "active.md").write_text(
        f"# Active\n\n## {Path(earlier[0]).stem}\n- status: started\n", encoding="utf-8")
    rc, _, err = _new(tmp_path, plain_mind, "--maintenance-cap", "glance 1, judge 0")
    assert rc == 0, err
    brief = _parsed(tmp_path / "brief.md")
    named = _brief.tasks_of(brief)
    assert len(named) == 1
    recs = _batch.survey(plain_mind)
    kept, rejected, _ = _brief.scope(recs, brief)
    assert [r["path"] for r in kept] == named
    passed = [r["path"] for r in recs if r["path"] not in named]
    assert passed and all(p in dict(rejected) for p in passed)
    d = _batch.plan(recs, session_lane="local-dev", brief=brief, queue=["x"])
    assert {m["path"] for m in d["members"]} <= set(named)


def _organ_board() -> dict:
    """Census rows (judge) plus two organ CI reds on head (glance)."""
    b = _board([_row(i, f"ws_{c}", glance=False) for i, c in enumerate("abcdef")])
    for organ in ("OrganAlpha", "OrganBeta"):
        b["monitoring"]["findings"].append({
            "id": f"ci_status:{organ}/workflows/Dashboard", "family": "ci_status",
            "subject": f"{organ}/workflows/Dashboard", "status": "red", "summary": "red",
            "observed_at": TS, "fresh": True, "source": "snapshot",
            "evidence": {"repo": organ, "workflow": "Dashboard", "on_head": True}})
    return b


def test_rank_files_glance_then_red_then_source_order_then_input_order():
    fs = [_maintain.Finding(key=k, source=src, repo="r", paths=[], summary="s",
                            witness="w", tier_floor=tier, lane="any",
                            evidence={"status": st})
          for k, src, tier, st in [("b", "census", "judge", ""), ("a", "census", "judge", ""),
                                   ("z", "release", "judge", "red"),
                                   ("m", "monitoring", "glance", ""),
                                   ("c", "census", "glance", "")]]
    # Within a tier the sources round-robin in SOURCES order (census, then
    # release), each by priority, then the finding's own order (b before a).
    assert [f.key for f in W.rank(fs)] == ["c", "m", "b", "z", "a"]


def test_with_a_small_cap_glance_organ_ci_findings_are_filed_first(plain_mind, tmp_path,
                                                                    monkeypatch):
    monkeypatch.setattr(_maintain, "glance_organs", lambda: {"OrganAlpha", "OrganBeta"})
    rc, _, err = _new(tmp_path, plain_mind, "--maintenance-cap", "glance 2, judge 1",
                      board=_organ_board())
    assert rc == 0, err
    filed = [p.relative_to(plain_mind).as_posix() for p in
             plain_mind.glob("draft/**/*.md")]
    tiers = sorted(_batch.grade(plain_mind / f, plain_mind)["consequence"] for f in filed)
    assert len(filed) == 3 and tiers == ["glance", "glance", "judge"]
    assert sum("organ" in f.lower() for f in filed) == 2


def test_a_glance_only_brief_files_only_glance(plain_mind, tmp_path):
    rc, _, err = _new(tmp_path, plain_mind, "--maintenance-tiers", "glance",
                      "--maintenance-cap", "7")
    assert rc == 0, err
    filed = list(plain_mind.glob("draft/**/*.md"))
    assert len(filed) == 4
    assert {_batch.grade(f, plain_mind)["consequence"] for f in filed} == {"glance"}


def test_a_non_canonical_mind_keeps_maintain_json_beside_the_record(plain_mind, tmp_path,
                                                                   monkeypatch):
    real = tmp_path / "real_home"
    import _orchestrator
    monkeypatch.setattr(_orchestrator, "orchestrator_home", lambda: real)
    b, h = _inputs(tmp_path)
    (tmp_path / "rec").mkdir()
    rc, _, err = _cli(["brief", "--new", SLOT, "--maintenance", "--review-at", REVIEW_AT,
                       "--board-json", str(b), "--census-json", str(tmp_path / "absent"),
                       "--heart-json", str(h), "--at", NOW.isoformat(),
                       "--out", str(tmp_path / "rec" / "brief.md"), "--mind", str(plain_mind)])
    assert rc == 0, err
    assert "maintain.json goes beside the record" in err
    assert (tmp_path / "rec" / "brief.maintain" / W.STATE_NAME).is_file()
    assert not real.exists()


# --- re-review fixes: resume (gate retired, #757), the state home -------------------

def test_a_resumed_generated_prompt_waits_for_a_maintenance_shift(plain_mind, tmp_path):
    rec = dict(_rec("gen", key="no_run:r/a"), resume=True)
    hand = dict(_rec("hand"), resume=True)
    live = _parsed_text(LIVE.format(body="  - backlog: none\n"))
    kept, rejected, _ = _brief.scope([rec, hand], live)
    assert [r["path"] for r in kept] == [hand["path"]]
    assert dict(rejected)[rec["path"]] == _brief.DEV_SHIFT_GENERATED_REASON
    # A maintenance brief takes a generated answered restart unnamed (human
    # ruling 2026-11-29: generated drafts are its own work, PyAutoBrain#762);
    # a non-generated one it does not name still waits (#741); named, it runs.
    maint = _parsed_text(LIVE.format(body="  - backlog: none\n" + GATE))
    kept, rejected, _ = _brief.scope([rec, hand], maint)
    assert [r["path"] for r in kept] == [rec["path"]]
    assert dict(rejected)[hand["path"]] == _brief.ANSWERED_RESTART_REASON
    named = _parsed_text(LIVE.format(body=f"  - tasks:\n    - {rec['path']}\n"
                                          "  - backlog: none\n" + GATE))
    kept, _, _ = _brief.scope([rec], named)
    assert [r["path"] for r in kept] == [rec["path"]]


def _parsed_text(text: str) -> dict:
    return _brief.parse(text)["brief"]


def test_a_worktree_of_a_canonical_like_mind_without_home_writes_beside_the_record(
        main_mind, wt_mind, tmp_path, monkeypatch):
    import _orchestrator
    real = tmp_path / "real_home"
    monkeypatch.setattr(_orchestrator, "orchestrator_home", lambda: real)
    monkeypatch.setattr(_batch, "BODY_MAP_PATH", main_mind / "repos.yaml")
    b, h = _inputs(tmp_path)
    rc, _, err = _cli(["brief", "--new", SLOT, "--maintenance", "--review-at", REVIEW_AT,
                       "--board-json", str(b), "--census-json", str(tmp_path / "absent"),
                       "--heart-json", str(h), "--at", NOW.isoformat(),
                       "--out", str(tmp_path / "brief.md"), "--mind", str(wt_mind)])
    assert rc == 0, err
    assert "written only with --home" in err
    assert (tmp_path / "brief.maintain" / W.STATE_NAME).is_file()
    assert not real.exists()


# --- Phase 14.5: the hygiene and timing sources (PyAutoBrain#739) ----------------

def _gapped_ledger(tmp_path) -> Path:
    """refs complete with one finding; escapes partial (a repo not scanned)."""
    line = copy.deepcopy(CLEAN_LEDGER)
    line["findings"]["refs"] = ["refs:ws_a:README.md:old/"]
    line["status"]["refs"] = "finding"
    line["findings"]["escapes"] = ["escapes:ws_b:scripts/e.py:latex-escapes"]
    line["status"]["escapes"] = "finding"
    line["not_scanned"]["escapes"] = ["ws_c"]
    p = tmp_path / "gapped.jsonl"
    p.write_text(json.dumps(line) + "\n")
    return p


def _timing_board() -> dict:
    board = _board(rows=[])
    board["performance"] = {"gates": [], "scripts": {"rows": []}, "unit": {
        "slowed_tests": [{"repo": "lib_a", "nodeid": "tests/t.py::test_slow", "seconds": 5.0,
                          "prev_s": 1.0, "state": "warn"}], "tests": []}}
    return board


def test_a_brief_with_the_new_sources_names_hygiene_and_timing_prompts(plain_mind, tmp_path):
    rc, _, err = _new(tmp_path, plain_mind, "--sources", "hygiene,timing",
                      "--maintenance-cap", "9", "--hygiene-json", str(_gapped_ledger(tmp_path)),
                      board=_timing_board())
    assert rc == 0, err
    brief = _parsed(tmp_path / "brief.md")
    assert _brief.maintenance_of(brief)["sources"] == ["hygiene", "timing"]
    keys = {_brief.source_key((plain_mind / t).read_text()) for t in _brief.tasks_of(brief)}
    assert keys == {"refs:ws_a:README.md:old/", "timing:unit:lib_a:tests/t.py::test_slow"}
    record = (tmp_path / "brief.md").read_text()
    # the partial mode is read, listed and never filed or named
    assert "hygiene:escapes" in record and "escapes:ws_b:scripts/e.py:latex-escapes" in record
    assert "nothing filed or named from hygiene:escapes" in err
    assert not list(plain_mind.glob("draft/**/maint_escapes*"))
    rc, out, _ = _check(tmp_path, tmp_path / "brief.md", plain_mind)
    res = json.loads(out)
    assert rc == 0 and res["ok"], res["errors"]
    assert {m["tier"] for m in res["maintenance"]} == {"glance", "judge"}


def test_check_accepts_the_new_sources_and_still_refuses_unknown_ones(plain_mind, tmp_path):
    rc, _, err = _new(tmp_path, plain_mind)
    assert rc == 0, err
    brief = _parsed(tmp_path / "brief.md")
    assert _brief.maintenance_of(brief)["sources"] == list(_brief.MAINTENANCE_SOURCES)
    assert {"hygiene", "timing"} <= set(_brief.MAINTENANCE_SOURCES)
    rc, _, err = _new(tmp_path, plain_mind, "--sources", "hygiene,bogus")
    assert rc != 0 and "census,monitoring,release,hygiene,timing" in err


# --- M1 (PyAutoBrain#770): `judge` maintenance tasks may start -------------------------

#: Real reasons from the live no-run census (Heart board, 2026-11-29).
SMOKE_CAP_REASON = "re-measured: times out at the 300s cap; JIT + full visualization pipeline"
OOM_REASON = ("historically >300s cap; local re-measurement OOM-killed (SIGKILL) at 132s - "
              "memory-heavy interferometer JIT")


def _maint_brief(cap_line: str) -> dict:
    return _brief.parse("- brief:\n  - goals:\n    - 1. maintenance: board findings\n"
                        "  - maintenance:\n    - sources: census\n" + cap_line
                        + "  - lanes: any\n")["brief"]


def test_cap_reads_per_tier_and_a_bare_number_sets_every_tier():
    assert _brief.parse_caps("glance 5, judge 3") == {"notify": 5, "glance": 5, "judge": 3}
    assert _brief.parse_caps("8") == {"notify": 8, "glance": 8, "judge": 8}
    assert _brief.parse_caps("judge 1") == {"notify": 5, "glance": 5, "judge": 1}
    for bad in ("glance x", "urgent 3", "glance 5, glance 3", "-1", "5 judge", "glance 5;"):
        assert _brief.parse_caps(bad) is None, bad
    m = _brief.maintenance_of(_maint_brief("    - cap: glance 2, judge 1\n"))
    assert m["caps"]["glance"] == 2 and m["caps"]["judge"] == 1 and m["cap"] == 3
    assert _brief.maintenance_of(_maint_brief("    - cap: 8\n"))["caps"]["judge"] == 8
    assert _brief.maintenance_of(_maint_brief(""))["caps"] == _brief.MAINTENANCE_DEFAULT_CAPS
    ok = _brief.maintenance_errors(_maint_brief("    - cap: glance 5, judge 3\n"))
    assert not [e for e in ok if "cap" in e], ok
    bad = _brief.maintenance_errors(_maint_brief("    - cap: glance 5, urgent 3\n"))
    assert any(e.startswith("brief.maintenance.cap") for e in bad), bad


def _judge_timing(i: int) -> _maintain.Finding:
    return _maintain.Finding(
        key=f"timing:script:ws_t:scripts/t{i}.py", source="timing", repo="ws_t",
        paths=[f"scripts/t{i}.py"], summary=f"[warn] slowed smoke script ws_t: t{i}",
        witness=_maintain.TIMING_WITNESS, tier_floor="judge", lane="local-dev",
        evidence={"kind": "script", "action": _maintain.TIMING_ACTION, "rows": []})


def test_pick_generated_names_glance_then_judge_capped_per_tier_round_robin(plain_mind):
    census = _maintain.census_findings({"rows": [_row(i, f"ws_{c}", glance=i < 3)
                                                 for i, c in enumerate("abcdefg")]},
                                       now=NOW)
    found = census + [_judge_timing(0), _judge_timing(1)]
    ok = {"ok": True, "stale": False, "partial": False, "source": "fixture", "age_hours": 1.0}
    reads = {"census": ok, "timing": ok}
    W.file_findings(found, reads, plain_mind, cap=10,
                    state_path=plain_mind.parent / "s" / W.STATE_NAME, now=NOW)
    named, passed = _batch.pick_generated(plain_mind, reads, {f.key for f in found},
                                          {"glance": 2, "judge": 3}, ["glance", "judge"])
    assert [r["tier"] for r in named] == ["glance", "glance", "judge", "judge", "judge"]
    assert [r["source"] for r in named[2:]] == ["census", "timing", "census"]
    over = [why for _p, why in passed if why.startswith("over the")]
    assert sum(w.startswith("over the glance cap (2): ") for w in over) == 1
    assert sum(w.startswith("over the judge cap (3): ") for w in over) == 3


def test_a_generated_judge_prompt_that_fits_one_run_enters_the_pool(plain_mind, tmp_path):
    """End to end: the writer files a judge census row `ready`, so the
    planner's pool gate no longer turns it away as `unattended: never`."""
    (gen,) = _generated(plain_mind, [_row(1, "ws_b", glance=False)])
    recs = _batch.survey(plain_mind)
    rec = next(r for r in recs if r["path"] == gen)
    assert rec["consequence"] == "judge" and rec["unattended"] == "ready"
    path = tmp_path / "live.md"
    path.write_text(LIVE.format(body=GATE + f"  - tasks:\n    - {gen}\n  - backlog: none\n"))
    d = _batch.plan(recs, session_lane="local-dev", brief=_parsed(path), queue=["x"])
    assert gen in [m["path"] for m in d["members"]], d["rejected"]


def test_a_needs_ral_finding_is_listed_under_its_own_heading(plain_mind, tmp_path):
    rows = [{"repo": "ws_a", "entry": "imaging/fits", "marker": "SLOW", "date": "2026-07-30",
             "reason": SMOKE_CAP_REASON},
            {"repo": "ws_b", "entry": "interferometer/heavy", "marker": "SLOW",
             "date": "2026-07-30", "reason": OOM_REASON}]
    rc, _, err = _new(tmp_path, plain_mind, board=_board(rows))
    assert rc == 0, err
    text = (tmp_path / "brief.md").read_text()
    ral = _subsection(text, "Needs RAL or a human")
    assert len(ral) == 1 and "no_run:ws_b/interferometer/heavy" in ral[0] and "OOM" in ral[0]
    tasks = _brief.tasks_of(_parsed(tmp_path / "brief.md"))
    assert len(tasks) == 1 and "imaging_fits" in tasks[0]
    assert any("needs RAL or a human" in ln for ln in _subsection(text, "Passed over"))


# --- M8 (PyAutoBrain#772): stale generated drafts closed, listed under ### Closed ----

def _seed_absent(tmp_path, rel, key, since="2026-11-26T14:00Z"):
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    (home / W.STATE_NAME).write_text(json.dumps(
        {"version": 1, "keys": {}, "migrated": W.LEGACY_STATE_NAME,
         "absent": {key: {"since": since, "path": rel}}}))


def test_m8_the_brief_closes_a_stale_generated_draft_under_closed(plain_mind, tmp_path):
    gone = _generated(plain_mind, [_row(9, "ws_z", glance=True)])[0]
    key = "no_run:ws_z/scripts/s9.py"
    _seed_absent(tmp_path, gone, key)
    rc, _, err = _new(tmp_path, plain_mind)
    assert rc == 0, err
    text = (tmp_path / "brief.md").read_text()
    record = f"complete/2026/11/{Path(gone).stem}.md"
    closed = _subsection(text, "Closed")
    assert "### Closed (1)" in text and len(closed) == 1, text
    assert closed[0].startswith(f"- {gone} → {record} {key}: Closed by the maintenance "
                                "writer on 2026-11-27")
    assert text.index("### Filed (") < text.index("### Closed (1)") \
        < text.index("### Skipped by the writer")
    assert "closed 1 stale draft(s)" in err and "(uncommitted)" in err
    assert not (plain_mind / gone).exists() and (plain_mind / record).is_file()
    assert gone not in _brief.tasks_of(_parsed(tmp_path / "brief.md"))


def test_m8_a_preview_lists_what_it_would_close_and_writes_nothing(plain_mind, tmp_path):
    gone = _generated(plain_mind, [_row(9, "ws_z", glance=True)])[0]
    _seed_absent(tmp_path, gone, "no_run:ws_z/scripts/s9.py")
    before = (tmp_path / "home" / W.STATE_NAME).read_text()
    rc, out, err = _new(tmp_path, plain_mind, out=None)
    assert rc == 0, err
    closed = _subsection(out, "Closed")
    assert "### Closed (1)" in out and closed[0].startswith(f"- would close {gone} → ")
    assert (plain_mind / gone).is_file() and not (plain_mind / "complete").exists()
    assert (tmp_path / "home" / W.STATE_NAME).read_text() == before
    assert "closed" not in err


def test_m8_the_brief_keeps_a_draft_whose_key_a_grey_row_carries(plain_mind, tmp_path):
    """M8 review: a grey board row is unknown, not fixed — the brief's writer
    closes only a draft whose key no fresh read carries in any status."""
    key = "ci:OrganA:tests"
    f = _maintain.Finding(key=key, source="monitoring", repo="OrganA", paths=[],
                          summary="[red] ci_status: OrganA/workflows/tests — failure",
                          witness=_maintain.MONITORING_WITNESS, tier_floor="judge",
                          lane="any", evidence={})
    ok = {"ok": True, "stale": False, "partial": False, "source": "fixture",
          "age_hours": 1.0}
    rel = W.file_findings([f], {"monitoring": ok}, plain_mind, cap=3,
                          state_path=plain_mind.parent / "earlier" / W.STATE_NAME,
                          now=NOW)["filed"][0]["path"]
    _seed_absent(tmp_path, rel, key)
    board = _board()
    board["monitoring"]["findings"].append(
        {"id": "ci_status:OrganA/workflows/tests:999", "family": "ci_status",
         "subject": "OrganA/workflows/tests", "status": "grey", "summary": "no data",
         "observed_at": TS, "fresh": True, "source": "snapshot",
         "evidence": {"run_id": 999}})
    rc, _, err = _new(tmp_path, plain_mind, board=board)
    assert rc == 0, err
    assert (plain_mind / rel).is_file() and not (plain_mind / "complete").exists()
    assert "### Closed (0)" in (tmp_path / "brief.md").read_text()


# --- M3b review fix: the brief passes the fold needles to the writer --------------------

def test_m3b_r_the_maintenance_lane_passes_fold_needles(plain_mind, tmp_path, monkeypatch):
    test = "tests/test_slow.py::test_a"
    board = {"ts": TS, "monitoring": {"findings": []}, "performance": {
        "over_budget": [{"id": f"unit:libalpha:{test}:3.12", "kind": "unit",
                         "repo": "libalpha", "name": test, "python": "3.12",
                         "measured_s": 30.6, "budget_s": 5.0}],
        "budget": {"complete": {"libalpha/3.12": True}},
        "unit": {"slowed_tests": [{"repo": "libalpha", "nodeid": test, "seconds": 30.6,
                                   "prev_s": 5.0, "ratio": 6.1, "state": "warn"}]}}}
    seen = []
    real = W.file_findings

    def spy(*a, **kw):
        seen.append(kw.get("needles"))
        return real(*a, **kw)

    monkeypatch.setattr(W, "file_findings", spy)
    rc, _, err = _new(tmp_path, plain_mind, board=board)
    assert rc == 0, err
    assert seen and seen[0] == {"slow:unit:libalpha:tests/test_slow.py": [
        "slow:unit:libalpha:tests/test_slow.py", f"timing:unit:libalpha:{test}"]}


# --- M4: unkeyed hygiene modes are listed, never dropped ------------------------------

def test_m4_the_brief_lists_unkeyed_hygiene_modes_with_their_counts(plain_mind, tmp_path):
    line = json.loads(json.dumps(CLEAN_LEDGER))
    line["rows"].update({"packaging": 2, "perf": None, "tidy": 0, "noise": None})
    line["status"].update({"packaging": "debris", "perf": "deferred", "tidy": "clean",
                           "noise": "advisory"})
    line["unkeyed"] = ["noise", "packaging", "perf"]
    led = tmp_path / "m4_ledger.jsonl"
    led.write_text(json.dumps(line) + "\n")
    rc, out, err = _new(tmp_path, plain_mind, "--sources", "hygiene",
                        "--hygiene-json", str(led), out="")
    assert rc == 0, err
    section = out.split("### Unkeyed hygiene modes", 1)[1]
    assert section.startswith(" (3)")
    assert "- packaging: 2 (debris) — left unkeyed by design (decision 6)" in section
    assert "- noise: ? (advisory) — keyed by the maintenance `noise` source (M7d)" \
        in section
    assert "- perf: ? (deferred) — read by the timing source instead" in section
    assert "tidy" not in section                    # clean: nothing to list


def test_m4_the_unkeyed_section_says_when_the_ledger_was_not_read(plain_mind, tmp_path):
    rc, out, err = _new(tmp_path, plain_mind, "--sources", "hygiene",
                        "--hygiene-json", str(tmp_path / "absent.jsonl"), out="")
    assert rc == 0, err
    assert "### Unkeyed hygiene modes (0)\n\n- hygiene ledger not read" in out


# --- M6: docs is keyed, so the unkeyed list no longer carries it -----------------------

def test_m6_the_brief_files_docs_and_leaves_it_out_of_the_unkeyed_list(plain_mind, tmp_path):
    line = json.loads(json.dumps(CLEAN_LEDGER))
    key = "docs:demo_lib:docs/api/data.rst:demopkg.Gone"
    line["rows"].update({"docs": 1, "packaging": 2})
    line["status"].update({"docs": "finding", "packaging": "debris"})
    line["findings"]["docs"] = [key]
    line["evidence"][key] = {"line": 21}
    line["unkeyed"] = ["packaging"]
    led = tmp_path / "m6_ledger.jsonl"
    led.write_text(json.dumps(line) + "\n")
    rc, out, err = _new(tmp_path, plain_mind, "--sources", "hygiene",
                        "--hygiene-json", str(led), out="")
    assert rc == 0, err
    section = out.split("### Unkeyed hygiene modes", 1)[1]
    assert section.startswith(" (1)") and "- packaging: 2 (debris)" in section
    assert "docs" not in section
    assert key in out.split("### Unkeyed hygiene modes", 1)[0]


# --- M5b: deps is keyed, so the unkeyed list no longer carries it ----------------------

def test_m5b_the_brief_files_deps_and_leaves_it_out_of_the_unkeyed_list(plain_mind, tmp_path):
    line = json.loads(json.dumps(CLEAN_LEDGER))
    key = "deps:lib_a:pyproject.toml:alpha"
    line["rows"].update({"deps": 1, "noise": None})
    line["status"].update({"deps": "finding", "noise": "advisory"})
    line["findings"]["deps"] = [key]
    line["evidence"][key] = {"specifier": "==1.2.3", "latest": "1.4.0",
                             "compatible_stable": "1.4.0"}
    line["unkeyed"] = ["noise"]
    led = tmp_path / "m5b_ledger.jsonl"
    led.write_text(json.dumps(line) + "\n")
    rc, out, err = _new(tmp_path, plain_mind, "--sources", "hygiene",
                        "--hygiene-json", str(led), out="")
    assert rc == 0, err
    section = out.split("### Unkeyed hygiene modes", 1)[1]
    assert section.startswith(" (1)") and "- noise: ? (advisory)" in section
    assert "deps" not in section
    assert key in out.split("### Unkeyed hygiene modes", 1)[0]


def test_a_new_maintenance_brief_names_its_process(plain_mind, tmp_path):
    """Epic physiology-life phase 3: `batch brief --new --maintenance` writes
    `process: homeostasis`, which agrees with its `maintenance:` block."""
    rc, _out, err = _new(tmp_path, plain_mind)
    assert rc == 0, err
    brief = _parsed(tmp_path / "brief.md")
    assert brief["process"]["value"] == "homeostasis"
    assert _brief.process_of(brief) == "homeostasis" and _brief.process_errors(brief) == []


# --- the order in use (PyAutoBrain#915) -------------------------------------------

def _two_kinds() -> dict:
    board = _board()
    board["monitoring"]["findings"].append(
        {"id": "ci_status:liba/workflows/tests", "family": "ci_status", "subject": "liba/workflows/tests",
         "status": "yellow", "summary": "failure", "observed_at": TS, "fresh": True,
         "source": "snapshot", "evidence": {"repo": "liba", "workflow": "tests",
                                            "conclusion": "failure"}})
    return board


@pytest.mark.parametrize("setting,kind,text", [
    ("longest-waiting", "ci", "About what the fixed order would have named"),
    ("fixed", "no_run", "with the longest-waiting kind first")])
def test_the_brief_files_and_names_by_the_order_that_is_set(plain_mind, tmp_path, monkeypatch,
                                                            setting, kind, text):
    import _turns
    monkeypatch.setattr(_turns, "setting", lambda path=None: setting)
    monkeypatch.setattr(_turns, "read_records", lambda m: [
        {"slot": f"2026-11-2{i}-am", "named": ["no_run:x/y.py"], "put_off": ["ci:liba:tests"]}
        for i in range(3)])
    rc, _, err = _new(tmp_path, plain_mind, "--maintenance-cap", "glance 0, judge 1",
                      board=_two_kinds())
    assert rc == 0, err
    keys = [_brief.source_key((plain_mind / t).read_text())
            for t in _brief.tasks_of(_parsed(tmp_path / "brief.md"))]
    assert [_turns.kind(k) for k in keys] == [kind]
    assert len(list(plain_mind.glob("draft/**/*.md"))) == 1    # filed by the same order
    # With every draft already open, picking alone decides, by the same order.
    for cap, out in ((9, "all.md"), (1, "one.md")):
        rc, _, err = _new(tmp_path, plain_mind, "--maintenance-cap", f"glance 0, judge {cap}",
                          board=_two_kinds(), out=out)
        assert rc == 0, err
    named = _brief.tasks_of(_parsed(tmp_path / "one.md"))
    assert len(_brief.tasks_of(_parsed(tmp_path / "all.md"))) == 4
    assert [_turns.kind(_brief.source_key((plain_mind / t).read_text())) for t in named] == [kind]
    record = (tmp_path / "brief.md").read_text()
    other = record.partition("### Shadow order (1, not used)")[2].partition("###")[0]
    assert text in other and f"- {kind}:" not in other
