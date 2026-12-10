"""Goal reach and the Unblock before Go table (`_unblock.py`, PyAutoBrain#852).

`batch brief --check` reports, for each goal of the brief, whether anything
this shift can start serves it, and lists the blockers only the human can
clear, sorted by the drafts they hold, then age. Reporting only: the check's
verdict and return code are the same with and without either report.
Fictional fixtures only.
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path

import pytest

from _shift_fixtures import _batch, git, needs_git  # noqa: E402
import _claims  # noqa: E402
import _questions  # noqa: E402
import _unblock  # noqa: E402

NOW = _dt.datetime(2026, 12, 10, 17, 0, tzinfo=_dt.timezone.utc)
PR_A = "https://github.com/example-org/RepoA/pull/7"
PR_B = "https://github.com/example-org/RepoB/pull/9"


def rec(path, *, title="", repos=("pyautogut",), epic="", themes=(), ledger=False,
        done=False, autonomy="supervised", unattended="ready", phase=None):
    """A survey record with the fields goal reach and the pool gate read."""
    return {"path": path, "title": title, "declared_repos": list(repos),
            "repos": list(repos), "target": repos[0] if repos else "", "epic": epic,
            "themes": list(themes), "ledger": ledger, "done": done,
            "autonomy": autonomy, "unattended": unattended, "blocked": False,
            "blocked_by": [], "gate": "", "looks_shipped": False,
            "phase": float("inf") if phase is None else phase,
            "phase_declared": phase is not None}


def planned(records, *, held=None, holders=None, members=(), queued_epics=()):
    d = {"members": [{"path": p} for p in members], "rejected": [],
         "queued_epics": list(queued_epics), "surveyed": records,
         "holders": holders or {}}
    return d, held or {}, ""


def goal(n, text, epics=(), tags=()):
    return {"n": n, "text": text, "epics": list(epics), "tags": list(tags),
            "maintenance": text.startswith("maintenance:")}


# --- goal reach -----------------------------------------------------------------------

def test_a_goal_with_epics_counts_its_drafts():
    records = [rec("draft/a/one.md", epic="alpha"), rec("draft/a/two.md", epic="alpha"),
               rec("draft/a/led.md", epic="alpha", ledger=True),
               rec("draft/a/other.md", epic="beta")]
    [e] = _unblock.goal_reach([goal(1, "Ship alpha", epics=["alpha"])], records,
                              planned(records, members=["draft/a/one.md"]))
    assert e["how"] == "epics"
    assert e["matched"] == ["draft/a/one.md", "draft/a/two.md"]   # the ledger is not
    assert e["startable"] == ["draft/a/one.md", "draft/a/two.md"]
    assert e["taken"] == ["draft/a/one.md"] and e["reason"] == ""
    warns, notes = _unblock.goal_lines([e])
    assert warns == [] and notes == [
        "goal 1: 2 startable draft(s) (1 taken this shift), 0 held by claims, of 2 by "
        "its epics"]


def test_a_goal_with_tags_counts_drafts_of_those_themes():
    records = [rec("draft/a/one.md", themes=["sky"]), rec("draft/a/two.md")]
    [e] = _unblock.goal_reach([goal(1, "Anything", tags=["sky"])], records,
                              planned(records))
    assert e["how"] == "tags" and e["matched"] == ["draft/a/one.md"]


def test_a_goal_with_no_matching_draft_warns_no_draft():
    records = [rec("draft/a/viewer_fix.md", title="Fix the viewer", repos=("pyautogut",)),
               # names the goal's word but not its repo: no match
               rec("draft/a/dashboard_bug.md", title="Dashboard bug", repos=("pyautoeyes",))]
    reach = _unblock.goal_reach(
        [goal(1, "Fix 3 bugs in the PyAutoGut dashboard in every orchestrator run")],
        records, planned(records))
    [e] = reach
    assert e["repos"] == ["pyautogut"] and e["words"] == ["dashboard"]
    assert e["matched"] == [] and e["startable"] == []
    [w], _notes = _unblock.goal_lines(reach)
    assert w.startswith('brief.goals: goal 1 ("Fix 3 bugs in the PyAutoGut dashboard in '
                        'every orchestrator run"): nothing this shift can do for it — '
                        "no draft: none names pyautogut with another of its words "
                        "(dashboard)")
    assert "no epics: or tags:" in w


def test_strict_words_match_the_title_or_file_name_not_the_body():
    records = [rec("draft/a/gut_dashboards_render.md", repos=("pyautogut",)),
               rec("draft/a/other.md", title="The Dashboard row", repos=("pyautogut",))]
    [e] = _unblock.goal_reach([goal(1, "PyAutoGut dashboard")], records, planned(records))
    assert e["matched"] == ["draft/a/gut_dashboards_render.md", "draft/a/other.md"]


def test_a_goal_whose_drafts_are_all_held_says_so():
    records = [rec("draft/a/one.md", epic="alpha"), rec("draft/a/two.md", epic="alpha")]
    held = {p: "repo X claimed by `c`" for p in ("draft/a/one.md", "draft/a/two.md")}
    [e] = _unblock.goal_reach([goal(1, "Ship alpha", epics=["alpha"])], records,
                              planned(records, held=held))
    assert e["held"] == ["draft/a/one.md", "draft/a/two.md"] and e["startable"] == []
    assert e["reason"] == "all 2 of its drafts are held by claims (see Unblock before Go)"


def test_a_goal_whose_drafts_are_gated_says_none_can_start():
    records = [rec("draft/a/one.md", epic="alpha", autonomy="human-required")]
    [e] = _unblock.goal_reach([goal(1, "Ship alpha", epics=["alpha"])], records,
                              planned(records))
    assert e["reason"].startswith("none of its 1 draft(s) can start — 0 held by claims")


def test_the_maintenance_goal_is_skipped():
    brief = {"goals": {"children": [{"text": "1. Ship alpha"},
                                    {"text": "2. maintenance: board findings"}]}}
    goals = _unblock.brief_goals(brief, [{"text": "Ship alpha", "epics": ["alpha"],
                                          "tags": []}])
    assert [g["maintenance"] for g in goals] == [False, True]
    assert goals[0]["epics"] == ["alpha"]
    records = [rec("draft/a/one.md", epic="alpha")]
    reach = _unblock.goal_reach(goals, records, planned(records))
    assert [e["n"] for e in reach] == [1]


# --- the table ------------------------------------------------------------------------

def inbox(*entries):
    """`_questions.by_task` of a questions.md holding `entries`
    ((id, state, kind, task, asked, gate))."""
    sections = {"open": [], "deferred": [], "answered": [], "dropped": []}
    for qid, state, kind, task, asked, gate in entries:
        sections[state].append(f"### {qid}. {Path(task).stem} — ask\n- task: {task}\n"
                               f"- kind: {kind}\n- gate: {gate}\n- shift: s\n"
                               f"- asked: {asked}\n")
    text = "# Questions\n\n" + "".join(
        f"## {name.title()}\n\n" + "".join(sections[name]) + "\n" for name in sections)
    return _questions.by_task(_questions.parse(text), asked=True)


def test_rulings_one_row_per_id_with_their_age_in_days():
    records = [rec("draft/a/one.md")]
    box = inbox(("Q32", "open", "ruling", "draft/a/one.md", "2026-11-26T20:56Z", "unattended"),
                ("Q50", "deferred", "ruling", "draft/a/one.md", "2026-12-06T12:42Z",
                 "claimed"),
                ("Q51", "open", "question", "active/x.md", "2026-12-08T14:18Z", ""),
                ("Q20", "answered", "ruling", "draft/a/one.md", "2026-11-01T00:00Z", "no-lane"))
    rows = _unblock.unblock_rows(planned(records), queue=["draft/a/one.md"], inbox=box,
                                 sections={}, now=NOW)
    assert [(r["ref"], r["age_days"], r["drafts"], r["queue"], r["action"]) for r in rows] \
        == [("Q32", 14, 1, 1, "/questions Q32"), ("Q50", 4, 1, 1, "/questions Q50")]
    assert rows[1]["blocker"].endswith("(deferred)")
    assert _unblock.age_days("2026-11-26T20:56Z", NOW) == 14
    assert _unblock.age_days("", NOW) is None


def test_claims_group_by_slug_and_a_claim_with_prs_awaiting_review_is_a_prm_row():
    records = [rec(f"draft/a/t{i}.md") for i in range(5)]
    holders = {"draft/a/t0.md": {"slug": "big", "repo": "R", "prs": []},
               "draft/a/t1.md": {"slug": "big", "repo": "R", "prs": []},
               "draft/a/t2.md": {"slug": "big", "repo": "R", "prs": []},
               "draft/a/t3.md": {"slug": "review", "repo": "S", "prs": [PR_A, PR_B]},
               "draft/a/t4.md": {"slug": "nopr", "repo": "T", "prs": []}}
    sections = {"big": {"issued": "2026-12-04", "status": "library-dev", "prs": []},
                "review": {"issued": "2026-12-02", "status": "awaiting-review",
                           "prs": [PR_A, PR_B]},
                "nopr": {"issued": "2026-11-01", "status": "awaiting-review", "prs": []}}
    rows = _unblock.unblock_rows(planned(records, holders=holders),
                                 queue=["draft/a/t1.md"], inbox={}, sections=sections,
                                 now=NOW)
    assert [(r["ref"], r["kind"], r["drafts"], r["queue"], r["age_days"]) for r in rows] == [
        ("big", "claim", 3, 1, 6), ("nopr", "claim", 1, 0, 39), ("review", "prm", 1, 0, 8)]
    prm = rows[2]
    assert prm["prs"] == [PR_A, PR_B]
    assert prm["action"] == "/prm RepoA#7 RepoB#9"
    assert prm["blocker"] == "PR RepoA#7, RepoB#9 awaiting /prm (claim `review`)"


def _claim_row(active_text, slug="c"):
    """The one row a claim in `active_text` holding one draft gives."""
    records = [rec("draft/a/t0.md")]
    holders = {"draft/a/t0.md": {"slug": slug, "repo": "R", "prs": []}}
    [row] = _unblock.unblock_rows(planned(records, holders=holders), queue=[],
                                  inbox={}, sections=_claims.claim_sections(active_text),
                                  now=NOW)
    return row


@pytest.mark.parametrize("status", ["awaiting-merge", "library-shipped, awaiting-merge",
                                    "Awaiting-Review (human /prm)"])
def test_a_claim_awaiting_merge_or_review_with_open_prs_is_a_prm_row(status):
    row = _claim_row(f"## c\n- status: {status}\n- library-pr: {PR_A}\n"
                     f"- library-pr: {PR_B}\n- repos:\n  - RepoA: feature/c\n")
    assert row["kind"] == "prm" and row["prs"] == [PR_A, PR_B]
    assert row["action"] == "/prm RepoA#7 RepoB#9"


def test_the_older_comma_separated_pr_line_is_read_the_same_way():
    row = _claim_row(f"## c\n- status: awaiting-merge\n- library-pr: {PR_A}, {PR_B}\n")
    assert row["kind"] == "prm" and row["prs"] == [PR_A, PR_B]


def test_awaiting_merge_with_no_pr_is_a_plain_claim_row():
    row = _claim_row("## c\n- status: awaiting-merge\n- repos:\n  - RepoA: feature/c\n")
    assert row["kind"] == "claim" and row["blocker"] == "claim `c` (awaiting-merge)"


def test_a_claim_whose_prs_are_all_marked_merged_is_a_plain_claim_row():
    row = _claim_row(f"## c\n- status: awaiting-merge\n"
                     f"- workspace-pr: {PR_A} (MERGED 2026-12-07, 68e6546c)\n"
                     f"- library-pr: {PR_B} (merged)\n")
    assert row["kind"] == "claim" and "prs" not in row
    # one still open: only that one is offered
    row = _claim_row(f"## c\n- status: awaiting-merge\n"
                     f"- workspace-pr: {PR_A} (MERGED 2026-12-07, 68e6546c)\n"
                     f"- library-pr: {PR_B}\n")
    assert row["kind"] == "prm" and row["prs"] == [PR_B]


def test_cells_escape_pipes_and_newlines_and_a_long_status_is_clipped():
    long = "library-dev | phase 2 " + "running on the cluster " * 10
    row = _claim_row(f"## c|d\n- status: {long}\n", slug="c|d")
    assert len(row["blocker"]) < 90 and row["blocker"].endswith("…)")
    row["blocker"] += "\nsecond line"
    [line] = _unblock.render([row])[3:]
    assert "c\\|d" in line and "library-dev \\| phase 2" in line and "\n" not in line
    # five columns: the escaped pipes split no cell
    assert len(line.replace("\\|", "").split("|")) == 7


def test_sort_by_drafts_held_then_age_then_an_epic_with_no_next_phase():
    records = [rec(f"draft/a/t{i}.md") for i in range(3)] + [rec("draft/a/q.md")]
    holders = {"draft/a/t0.md": {"slug": "young", "repo": "R", "prs": []},
               "draft/a/t1.md": {"slug": "old", "repo": "R", "prs": []},
               "draft/a/t2.md": {"slug": "old", "repo": "R", "prs": []}}
    sections = {"young": {"issued": "2026-12-09"}, "old": {"issued": "2026-11-30"}}
    box = inbox(("Q9", "open", "ruling", "draft/a/q.md", "2026-12-01T00:00Z", "unattended"))
    epics = [{"epic": "gamma", "ledger": "draft/a/gamma.md", "taken": [],
              "next_phase": None, "members": []},
             {"epic": "delta", "ledger": "draft/a/delta.md", "taken": ["x"],
              "next_phase": None, "members": []}]
    rows = _unblock.unblock_rows(planned(records, holders=holders, queued_epics=epics),
                                 queue=["draft/a/gamma.md"], inbox=box,
                                 sections=sections, now=NOW)
    assert [r["ref"] for r in rows] == ["old", "Q9", "young", "gamma"]
    assert rows[-1]["kind"] == "epic" and rows[-1]["queue"] == 1
    assert rows[-1]["age_days"] is None
    lines = _unblock.render(rows)
    assert lines[0].startswith("Unblock before Go — 4 blocker(s)")
    assert lines[1] == "| Blocker | Age | Drafts held | Queue entries held | Clears it |"
    assert lines[-1].startswith("| epic `gamma`: no draft for its next phase | — | 0 | 1 |")
    assert _unblock.render([]) == [
        "Unblock before Go: nothing — no blocker only you can clear"]


def test_a_claim_holding_a_queued_epics_next_phase_holds_its_queue_entry():
    records = [rec("draft/a/led.md", ledger=True), rec("draft/a/p1.md", epic="e", phase=1)]
    holders = {"draft/a/led.md": {"slug": "c", "repo": "R", "prs": []},
               "draft/a/p1.md": {"slug": "c", "repo": "R", "prs": []}}
    epics = [{"epic": "e", "ledger": "draft/a/led.md", "taken": [], "next_phase": "1",
              "members": [{"path": "draft/a/p1.md", "why": "held"}]}]
    [row] = _unblock.unblock_rows(planned(records, holders=holders, queued_epics=epics),
                                  queue=["draft/a/led.md"], inbox={}, sections={}, now=NOW)
    assert (row["drafts"], row["queue"]) == (2, 1)


# --- the added fields -------------------------------------------------------------------

def test_claim_sections_read_issued_and_status():
    secs = _claims.claim_sections(
        "## a\n- issued: 2026-12-02\n- status: filed\n- status: awaiting-review\n"
        "- repos:\n  - RepoA: feature/a (PR " + PR_A + ")\n## b\n- repos:\n  - RepoB\n")
    assert (secs["a"]["issued"], secs["a"]["status"]) == ("2026-12-02", "awaiting-review")
    assert (secs["b"]["issued"], secs["b"]["status"]) == ("", "")


def test_inbox_entries_keep_asked():
    box = inbox(("Q1", "open", "ruling", "draft/a/x.md", "2026-11-26T20:56Z", "unattended"))
    assert box["x"][0]["asked"] == "2026-11-26T20:56Z"


# --- through brief --check ----------------------------------------------------------------

PROMPT = """\
# {title}

Type: feature
Target: PyAutoGut
Repos:
- PyAutoGut
Lane: any
Difficulty: small
Autonomy: supervised
Priority: normal
Status: formalised
Consequence: glance
Witness: a unit test
Review-minutes: 3
Unattended: ready

Body.
"""

ACTIVE = """\
# Active tasks

## first-claim
- issued: 2026-12-01
- status: library-dev
- worktree: (a worktree)
- repos:
  - PyAutoGut: feature/first

## second-claim
- issued: 2026-12-05
- status: awaiting-review
- worktree: none
- repos:
  - PyAutoGut: feature/second (PR {pr})
"""

BRIEF = """\
# Batch 2026-12-10 pm
- dispatched: 2026-12-10T16:55Z
- review-at: 2099-01-01T12:00Z
- issue: https://github.com/example-org/PyAutoMind/issues/7
- brief:
  - goals:
    - 1. Polish the PyAutoGut dashboard
  - tasks:
    - draft/feature/pyautogut/gut_task.md
  - backlog: none
  - review-minutes: 45
  - lanes: any
  - merge-cap: 0
  - token-budget: 1000000
"""


@pytest.fixture
def mind(tmp_path, monkeypatch):
    monkeypatch.setenv("PYAUTO_ORCHESTRATOR_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(_batch, "_now", lambda: NOW)
    m = tmp_path / "m"
    files = {"goals.md": "# Goals\n\n## 1. Polish the PyAutoGut dashboard\n",
             "queue.md": "# Queue\n\n## 1. gut\n- kind: prompt\n"
                         "- ref: draft/feature/pyautogut/gut_task.md\n",
             "active.md": ACTIVE.format(pr=PR_A),
             "questions.md": "# Questions\n\n## Open\n\n### Q3. gut_task — ask\n"
                             "- task: draft/feature/pyautogut/gut_task.md\n- kind: ruling\n"
                             "- gate: claimed\n- shift: s\n- asked: 2026-12-03T10:00Z\n"
                             "\n## Deferred\n\n## Answered\n\n## Dropped\n",
             "draft/feature/pyautogut/gut_task.md": PROMPT.format(title="Gut task"),
             "batches/2026-12-10-pm.md": BRIEF}
    for rel, text in files.items():
        (m / rel).parent.mkdir(parents=True, exist_ok=True)
        (m / rel).write_text(text)
    git(tmp_path, "init", "-q", "-b", "main", str(m))
    git(m, "config", "user.name", "Test")
    git(m, "config", "user.email", "test@example.invalid")
    git(m, "add", "-A")
    git(m, "commit", "-q", "-m", "seed")
    git(m, "update-ref", "refs/remotes/origin/main", "HEAD")
    return m


def _check(m, capsys):
    capsys.readouterr()
    rc = _batch.main(["brief", "--check", str(m / "batches" / "2026-12-10-pm.md"),
                      "--mind", str(m), "--no-premise", "--json"])
    return rc, json.loads(capsys.readouterr().out)


@needs_git
def test_a_draft_two_claims_hold_counts_once_under_the_first(mind, capsys):
    rc, res = _check(mind, capsys)
    claims = [r for r in res["unblock"] if r["kind"] in ("claim", "prm")]
    assert [(r["ref"], r["drafts"], r["queue"], r["age_days"]) for r in claims] == [
        ("first-claim", 1, 1, 9)]
    assert [r["ref"] for r in res["unblock"]] == ["first-claim", "Q3"]
    # goal 1 names PyAutoGut and "dashboard"; the one draft is "Gut task".
    assert any(w.startswith("brief.goals: goal 1") for w in res["warnings"])


@needs_git
def test_brief_check_verdict_and_return_code_are_unchanged_by_the_reports(
        mind, capsys, monkeypatch):
    rc, res = _check(mind, capsys)
    assert res["unblock"] and res["goal_reach"]
    real = _batch.unblock_report
    monkeypatch.setattr(_batch, "unblock_report", lambda *a, **k: None)
    rc_off, off = _check(mind, capsys)
    assert (rc_off, off["ok"], off["errors"]) == (rc, res["ok"], res["errors"])
    assert rc == 0 and "unblock" not in off
    monkeypatch.setattr(_batch, "unblock_report", real)

    def boom(*a, **k):
        raise ValueError("bad table")
    monkeypatch.setattr(_unblock, "goal_reach", boom)
    rc_err, err = _check(mind, capsys)
    assert (rc_err, err["ok"], err["errors"]) == (rc, res["ok"], res["errors"])
    assert err["unblock"] is None and err["goal_reach"] is None
    assert any("not computed (ValueError: bad table)" in n for n in err["notes"])
