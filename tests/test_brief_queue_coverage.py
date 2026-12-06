"""Shift reliability 1b (PyAutoBrain#799): the brief names queued standalone
prompts as tasks, `brief --check` gives every queue entry's fate and forecasts
an early close.

Human ruling R1 (epic ledger `shift_reliability_epic.md`): `brief --new` writes
queued standalone prompts into `tasks:` by name; how `_brief._scoped_match`
reads an existing brief does not change. Excluded, each with its reason: a
`Gate:` line, `Autonomy: human-required`, `Unattended: never`, an unknown
`Unattended:` value. Also: a `Blocked-by:` naming only completed prompts stops
blocking. Fictional fixtures only.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from _shift_fixtures import _batch  # noqa: E402
_brief = _batch._brief

ISSUE = "https://github.com/example-org/PyAutoMind/issues/7"

PROMPT = """\
# {title}

Type: bug
Target: PyAutoFit
Repos:
- PyAutoFit
Difficulty: medium
Autonomy: {autonomy}
Priority: high
Status: draft
Consequence: {tier}
{witness}Review-minutes: 15
Unattended: {unattended}
{lane}{extra}
## Background

The flywheel search spins every thread on every core.
"""


def _write(mind: Path, name: str, *, tier="judge", autonomy="safe", unattended="ready",
           lane="local-dev", witness=True, extra="", folder="draft/bug/autofit") -> str:
    rel = f"{folder}/{name}.md"
    f = mind / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(PROMPT.format(
        title=name.replace("_", " "), tier=tier, autonomy=autonomy,
        unattended=unattended, lane=f"Lane: {lane}\n" if lane else "",
        witness="Witness: `pytest test_flywheel.py` passes with 1 thread\n" if witness else "",
        extra=extra))
    return rel


def _queue(mind: Path, *refs: str) -> None:
    body = "".join(f"\n## {i}. entry {i}\n- kind: prompt\n- ref: {r}\n"
                   for i, r in enumerate(refs, 1))
    (mind / "queue.md").write_text("# Queue\n" + body)


def _mind(tmp_path: Path) -> Path:
    mind = tmp_path / "mind"
    (mind / "batches").mkdir(parents=True)
    (mind / "goals.md").write_text("# Goals\n\n## 1. Clear the queue\n")
    return mind


def _new(mind: Path, tmp_path: Path, capsys) -> tuple[str, str]:
    out = tmp_path / "brief.md"
    capsys.readouterr()
    assert _batch.main(["brief", "--new", "2026-12-07-am", "--review-at",
                        "2099-01-01T12:00Z", "--mind", str(mind), "--out", str(out),
                        "--issue", ISSUE]) == 0
    return out.read_text(), capsys.readouterr().err


def _check(brief: Path, mind: Path, capsys, *extra) -> tuple[int, str]:
    capsys.readouterr()
    rc = _batch.main(["brief", "--check", str(brief), "--mind", str(mind),
                      "--no-premise", *extra])
    return rc, capsys.readouterr().out


@pytest.fixture(autouse=True)
def _empty_watcher_home(monkeypatch, tmp_path):
    """No real watcher home: the forecast reads only what a test writes."""
    monkeypatch.setenv("PYAUTO_ORCHESTRATOR_HOME", str(tmp_path / "home"))


# --- R1: a queued judge-tier standalone prompt is a named task ------------------------

def test_queue_one_judge_tier_standalone_prompt_is_written_into_tasks(tmp_path, capsys):
    mind = _mind(tmp_path)
    top = _write(mind, "blas_thread_oversubscription_multiprocess_searches")
    _queue(mind, top)
    text, err = _new(mind, tmp_path, capsys)
    brief = _brief.parse(text)["brief"]
    assert _brief.tasks_of(brief) == [top]
    # The tier dip is not widened: judge stays outside `scoped: tiers:`.
    assert _brief.scoped_of(brief) == {"tiers": ["notify", "glance"]}
    assert ("queue.md #1 blas_thread_oversubscription_multiprocess_searches: taken"
            in err)
    # The planner now takes it, as a named task.
    d, _, _ = _batch.check_plan(brief, mind)
    assert [m["path"] for m in d["members"]] == [top]
    rc, out = _check(tmp_path / "brief.md", mind, capsys)
    assert rc == 0, out
    assert "queue.md #1 blas_thread_oversubscription_multiprocess_searches: taken" in out


# --- one test per exclusion ----------------------------------------------------------

@pytest.mark.parametrize("kwargs, reason, fix", [
    ({"extra": "Gate: the project is revived (dormant since 2026-11-13)\n"},
     "Gate: the project is revived", "remove the Gate: line"),
    ({"autonomy": "human-required"}, "autonomy human-required", "run it attended"),
    ({"unattended": "never"}, "unattended: never", "run it attended"),
    # The `adopt_setup_flag_when_revived` shape: an author's "no".
    ({"unattended": "no"}, "unknown Unattended: 'no'", "spell Unattended:"),
    ({"unattended": "needs-decision"}, "unknown Unattended: 'needs-decision'",
     "spell Unattended:"),
    ({"witness": False}, "no Witness", "declare a Witness:"),
    ({"lane": ""}, "lane absent", "declare a Lane:"),
    ({"lane": "wsl-data"}, "lane wsl-data not in the brief's lanes",
     "add lane wsl-data to the brief's lanes:"),
])
def test_a_queued_draft_is_not_named_when_excluded(tmp_path, capsys, kwargs, reason, fix):
    mind = _mind(tmp_path)
    rel = _write(mind, "excluded_task", **kwargs)
    _queue(mind, rel)
    text, err = _new(mind, tmp_path, capsys)
    assert _brief.tasks_of(_brief.parse(text)["brief"]) == []
    line = next(ln for ln in err.splitlines() if "queue.md #1 excluded_task" in ln)
    assert "not taken" in line and reason in line and f"fix: {fix}" in line, line


def test_a_queued_self_organ_draft_is_not_named(tmp_path, capsys):
    mind = _mind(tmp_path)
    rel = _write(mind, "organ_task", folder="draft/feature/pyautobrain")
    f = mind / rel
    f.write_text(f.read_text().replace("PyAutoFit", "PyAutoBrain"))
    _queue(mind, rel)
    text, err = _new(mind, tmp_path, capsys)
    assert _brief.tasks_of(_brief.parse(text)["brief"]) == []
    assert "a shift never changes its own" in err


def test_a_gate_line_below_the_header_is_prose_not_a_gate(tmp_path):
    from _sizing import declared_header
    assert declared_header("Gate: a release\n")["gate"] == "a release"
    assert declared_header("Gate: none\n")["gate"] is None
    assert declared_header("# T\n\n## Context\n\nGate: another task's\n")["gate"] is None


def test_unknown_unattended_and_gate_are_refused_by_every_planner(tmp_path):
    """The `_sizing` fallback is closed everywhere, not only in `brief --new`:
    the plain and attended planners refuse both."""
    mind = _mind(tmp_path)
    no = _write(mind, "says_no", unattended="no")
    gated = _write(mind, "gated", extra="Gate: the library release\n")
    ok = _write(mind, "fine")
    recs = _batch.survey(mind)
    for attended in (False, True):
        d = _batch.plan(recs, session_lane="local-dev", attended=attended, queue=None)
        why = dict(d["rejected"])
        assert [m["path"] for m in d["members"]] == [ok]
        assert why[no].startswith("unattended: never (unknown Unattended: 'no'")
        assert why[gated].startswith("Gate: the library release")
    grade = next(r for r in recs if r["path"] == no)
    assert grade["unattended"] == "never" and grade["unattended_unknown"] == "no"


# --- R1: an existing brief keeps exactly its grant ----------------------------------

OLD_BRIEF = """\
# Batch 2026-12-05 am
- dispatched: 2026-12-05T08:30Z
- review-at: 2099-01-01T12:00Z
- issue: {issue}
- brief:
  - goals:
    - 1. Clear the queue
  - backlog: scoped
  - scoped:
    - tiers: notify, glance
  - review-minutes: 45
  - lanes: any local-dev ral
  - merge-cap: 0
  - token-budget: 5000000
"""


def test_an_existing_brief_without_the_new_tasks_keeps_its_grant(tmp_path):
    mind = _mind(tmp_path)
    judge = _write(mind, "judge_task")
    glance = _write(mind, "glance_task", tier="glance")
    _queue(mind, judge, glance)
    brief = _brief.parse(OLD_BRIEF.format(issue=ISSUE))["brief"]
    recs = {r["path"]: r for r in _batch.survey(mind)}
    scoped = _brief.scoped_of(brief)
    assert _brief._scoped_match(recs[judge], scoped) == ""
    assert _brief._scoped_match(recs[glance], scoped) == "scoped tier glance"
    kept, rejected, named = _brief.scope(list(recs.values()), brief)
    assert [r["path"] for r in kept] == [glance] and named == []
    assert dict(rejected)[judge] == "outside the brief's scoped backlog"
    d, _, _ = _batch.check_plan(brief, mind)
    assert [m["path"] for m in d["members"]] == [glance]


# --- `brief --check`: one fate line per queue entry, and the forecast ---------------

def test_check_prints_one_fate_line_per_queue_entry_with_a_fix(tmp_path, capsys):
    mind = _mind(tmp_path)
    taken = _write(mind, "taken_task")
    wsl = _write(mind, "wsl_task", lane="wsl-data")
    blocked = _write(mind, "blocked_task",
                     extra="Blocked-by: PyAutoFit#1234 (the thread pool)\n")
    (mind / "active").mkdir()
    (mind / "active" / "issued_task.md").write_text("# issued\n")
    _queue(mind, taken, wsl, blocked, "draft/bug/autofit/issued_task.md",
           "draft/bug/autofit/gone_task.md")
    _new(mind, tmp_path, capsys)
    rc, out = _check(tmp_path / "brief.md", mind, capsys)
    assert rc == 0, out
    fates = [ln for ln in out.splitlines() if "queue.md #" in ln]
    assert len(fates) == 5, out
    assert "queue.md #1 taken_task: taken" in fates[0]
    assert "lane wsl-data not in the brief's lanes" in fates[1]
    assert "fix: add lane wsl-data to the brief's lanes:" in fates[1]
    assert "waits for PyAutoFit#1234" in fates[2]
    assert "fix: clear Blocked-by PyAutoFit#1234 once it lands" in fates[2]
    assert "already issued" in fates[3]
    assert "fix: fix or drop the queue.md entry" in fates[4]
    capsys.readouterr()
    _batch.main(["brief", "--check", str(tmp_path / "brief.md"), "--mind", str(mind),
                 "--no-premise", "--json"])
    res = json.loads(capsys.readouterr().out)
    assert [f["taken"] for f in res["queue_fates"]] == [True, False, False, False, False]
    assert res["forecast"]["startable_tasks"] == 1


def _home_with_spend(tmp_path: Path, total: int, budget: int) -> None:
    slot = tmp_path / "home" / "2026-12-01-am"
    slot.mkdir(parents=True)
    (slot / "counters.json").write_text(json.dumps({
        "token_budget": budget,
        "workers": [{"key": "w1", "exits": ["finished"]}],
        "usage": {"w1": {"kind": "worker", "final": True, "total": total}}}))


def test_check_warns_likely_to_close_early_when_startable_work_is_short(tmp_path, capsys):
    mind = _mind(tmp_path)
    _queue(mind, _write(mind, "only_task"))
    text, _ = _new(mind, tmp_path, capsys)
    brief = tmp_path / "brief.md"
    brief.write_text(text.replace("token-budget: 5000000", "token-budget: 10000000"))
    _home_with_spend(tmp_path, 400_000, 10_000_000)
    rc, out = _check(brief, mind, capsys)
    assert rc == 0, out
    line = next(ln for ln in out.splitlines() if "forecast:" in ln)
    assert line.lstrip().startswith("!") and "likely to close early" in line, line
    assert "1 startable task(s) x ~400,000" in line


def test_check_forecast_stays_a_note_when_startable_work_fills_the_budget(tmp_path, capsys):
    mind = _mind(tmp_path)
    _queue(mind, _write(mind, "only_task"))
    text, _ = _new(mind, tmp_path, capsys)
    brief = tmp_path / "brief.md"
    brief.write_text(text.replace("token-budget: 5000000", "token-budget: 600000"))
    _home_with_spend(tmp_path, 400_000, 600_000)
    rc, out = _check(brief, mind, capsys)
    line = next(ln for ln in out.splitlines() if "forecast:" in ln)
    assert line.lstrip().startswith("·") and "likely to close early" not in line, line


def test_check_forecast_without_measured_spend_says_so(tmp_path, capsys):
    mind = _mind(tmp_path)
    _queue(mind, _write(mind, "only_task"))
    _new(mind, tmp_path, capsys)
    rc, out = _check(tmp_path / "brief.md", mind, capsys)
    assert "no measured worker spend" in out


# --- a Blocked-by pointing at a completed prompt stops blocking --------------------

def _git(mind: Path, *args: str) -> None:
    import os
    import subprocess
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    subprocess.run(["git", "-C", str(mind), *args], check=True, env=env,
                   capture_output=True)


def test_blocked_by_a_completed_prompt_stops_blocking(tmp_path):
    """Completion is the lifecycle's act: the commit that removes the issued
    prompt from active/ adds its complete/ record. Mentioning the file name
    in some record is not completion (a never-filed next phase, a name that
    is a suffix of another)."""
    from _sizing import parse_prompt
    mind = _mind(tmp_path)
    first = _write(mind, "first_phase", folder="draft/feature/pyautobrain")
    later = _write(mind, "later_phase", extra=f"Blocked-by: {first} (ship it first)\n")
    mixed = _write(mind, "mixed_phase", extra=f"Blocked-by: {first}, PyAutoFit#9\n")
    unfiled = _write(mind, "waits_unfiled",
                     extra="Blocked-by: draft/feature/pyautobrain/next_phase.md\n")
    suffix = _write(mind, "waits_suffix", extra="Blocked-by: draft/feature/x/phase.md\n")
    _git(mind, "init", "-q")
    _git(mind, "add", "-A")
    _git(mind, "commit", "-qm", "filed")

    def blocked(rel):
        return parse_prompt(mind / rel, mind)["blocked_by"]

    assert blocked(later) == [f"{first} (ship it first)"], "still in draft/: blocks"
    (mind / "active").mkdir()
    _git(mind, "mv", first, "active/first_phase.md")
    _git(mind, "commit", "-qm", "issued")
    assert blocked(later), "in active/: still blocks"
    # A record that names the never-filed next phase and a suffix-alike.
    rec = mind / "complete" / "2026" / "12" / "first.md"
    rec.parent.mkdir(parents=True)
    rec.write_text("Shipped. Next (not filed yet): draft/feature/pyautobrain/"
                   "next_phase.md; see also draft/feature/x/first_phase.md\n")
    _git(mind, "rm", "-q", "active/first_phase.md")
    _git(mind, "add", "-A")
    _git(mind, "commit", "-qm", "record first-phase")
    p = parse_prompt(mind / later, mind)
    assert p["blocked_by"] == [] and p["blocked_by_resolved"] == [f"{first} (ship it first)"]
    assert blocked(mixed), "a value naming anything but prompts still blocks"
    assert blocked(unfiled), "a never-filed prompt named in a record still blocks"
    assert blocked(suffix), "a file name that is a suffix of a completed one still blocks"
    rec = next(r for r in _batch.survey(mind) if r["path"] == later)
    assert not rec["blocked"] and rec["blocked_by_resolved"]


def test_a_prompt_dropped_from_active_without_a_record_still_blocks(tmp_path):
    from _sizing import parse_prompt
    mind = _mind(tmp_path)
    (mind / "active").mkdir()
    (mind / "active" / "dropped.md").write_text("# dropped\n")
    later = _write(mind, "after_dropped", extra="Blocked-by: active/dropped.md\n")
    _git(mind, "init", "-q")
    _git(mind, "add", "-A")
    _git(mind, "commit", "-qm", "issued")
    _git(mind, "rm", "-q", "active/dropped.md")
    _git(mind, "commit", "-qm", "dropped, no record")
    assert parse_prompt(mind / later, mind)["blocked_by"] == ["active/dropped.md"]
