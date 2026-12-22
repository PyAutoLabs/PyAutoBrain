"""Do maintenance shifts have the right limits? (PyAutoBrain#912): what stopped a
shift, what six slots would have added, and no way to change a live limit.
Placeholder names only."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from _helpers import load_module

K = load_module("_homeostasis_capacity", "board/_homeostasis_capacity.py")
A = load_module("_homeostasis_activity_cap", "board/_homeostasis_activity.py")
C = load_module("_homeostasis_charts_cap", "board/_homeostasis_charts.py")
BRAIN = Path(__file__).resolve().parents[1]


T0 = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
EARLY = "x\n\n## Digest\n\nClosed early; review-at was later — nothing was left to run, start or judge.\n"


def shift(**kw):
    out = {"slot": "2026-12-01-pm", "combined": False, "early": True, "state": "completed",
           "ended": T0 + timedelta(hours=1), "planned_end": T0 + timedelta(hours=2),
           "tasks": [{"task": f"t{i}", "outcome": "review", "note": ""} for i in range(3)],
           "tokens": 300, "token_limit": 5000, "review_actual": 5,
           "review_budget": 45, "review_forecast": 27, "judge_cap": 3}
    return {**out, **kw}


def rec(n=5):
    return {"slot": "s", "named": [], "put_off": [f"no_run:ws/{i}.py" for i in range(n)]}


def picks(n=3):
    return [{"task": f"t{i}", "tier": "judge", "key": f"no_run:ws/x{i}.py"} for i in range(n)]


def row(n=5, text=EARLY, **kw):
    return K.row(shift(**kw), rec(n), picks(), text)


def tasks(last):
    return shift()["tasks"][:2] + ([last] if last else [])


def test_a_shift_that_used_every_slot_and_finished_early_was_held_by_the_cap():
    r = row()
    assert (r["stopped"], r["at_most"], r["ran"], r["early_minutes"]) == ("cap", 3, 3, 60)
    assert row(n=1)["at_most"] == 1                      # never more than was waiting
    assert row(judge_cap=2)["at_most"] == 4
    assert (row(n=0)["stopped"], row(n=0)["at_most"]) == ("work", 0)


def test_a_forecast_above_the_budget_is_not_a_refusal():
    """The planner checks its budget afresh, so 101 of 90 minutes did run."""
    r = row(review_forecast=101, review_budget=90)
    assert (r["stopped"], r["at_most"]) == ("cap", 3)


@pytest.mark.parametrize("note,why,stopped", [
    ("9 min would exceed the budget", "review", "review"),
    ("repo ws_a claimed by other-task in active.md", "claimed", "unfilled"),
    ("dropped by /drop; repo ws_a claimed by other-task", "dropped", "unfilled"),
    ("odd", "other", "unfilled")])
def test_a_picked_task_that_never_ran_is_not_the_cap(note, why, stopped):
    r = row(tasks=tasks({"task": "t2", "outcome": "waiting", "note": note}))
    assert r["blocked"] == {why: 1} and r["stopped"] == stopped
    assert r["at_most"] == (None if why == "review" else 3)


def test_a_task_taken_out_of_the_brief_leaves_its_slot_unfilled():
    r = row(tasks=tasks(None))
    assert (r["stopped"], r["blocked"], r["ran"]) == ("unfilled", {"dropped": 1}, 2)


def test_an_unreported_task_does_not_fill_a_slot():
    r = row(tasks=tasks({"task": "t2", "outcome": "unreported", "note": ""}))
    assert (r["ran"], r["stopped"], r["blocked"]) == (2, "unfilled", {})


def test_a_shift_that_ran_to_its_end_or_was_closed_by_hand_cannot_say():
    late = row(early=False)
    assert (late["stopped"], late["at_most"], late["early_minutes"]) == ("time", None, None)
    by_hand = row(text="x\n\n## Digest\n\nClosed early.\n")
    assert (by_hand["stopped"], by_hand["at_most"]) == ("unknown", None)


def test_tokens_stop_a_shift_only_when_the_rest_would_not_pay_for_a_task():
    assert (row(token_limit=350)["stopped"], row(token_limit=350)["at_most"]) == ("tokens", 0)
    assert row(token_limit=500)["at_most"] == 2


@pytest.mark.parametrize("gone", ["tokens", "token_limit"])
def test_a_missing_number_is_never_room(gone):
    assert row(**{gone: None})["at_most"] is None


def test_same_warning_in_many_repos_waits_once():
    keys = [f"noise:ws_{c}:UserWarning:pkg.mod:text" for c in "abc"]
    r = K.row(shift(), {"slot": "s", "named": [], "put_off": keys}, picks(), EARLY)
    assert (r["waiting"], r["at_most"]) == (1, 1)


def ep(cause, status, credit="homeostasis"):
    return {"cause": cause, "status": status, "credit": credit}


def test_work_is_split_and_only_maintenance_fixes_count():
    p = [{"task": "a", "tier": "judge", "key": "ci:liba:Tests"},
         {"task": "b", "tier": "glance", "key": "refs:ws:a:b"}]
    eps = [ep("ci:liba:Tests", "confirmed", "growth"), ep("refs:ws:a:b", "confirmed")]
    new, old = K.work(p, ["deps:x:y:z", "ci:libb:T"], eps)
    assert (new["picked"], new["merged"], new["confirmed"], new["waiting"]) == (1, 0, 0, 1)
    assert (new["elsewhere"], old["elsewhere"]) == (1, 0)
    assert (old["picked"], old["merged"], old["confirmed"], old["waiting"]) == (1, 1, 1, 1)
    assert K.work(p, [], None)[0]["merged"] is None


def test_unread_fixes_never_make_a_trial_ready():
    rows = [row() for _ in range(6)]
    good = [ep(f"k{i}", "confirmed") for i in range(10)]
    assert all(t["met"] for t in K.tests(rows, good))
    assert not all(t["met"] for t in K.tests(rows, None))
    assert not all(t["met"] for t in K.tests(rows, good[:9]))
    bad = good[:4] + [ep(f"b{i}", "still") for i in range(6)] + [ep("u", "unknown")]
    assert [t["met"] for t in K.tests(rows, bad)] == [True, True, True, False]


# --- records ----------------------------------------------------------------------

RECORD = """# Batch 2026-12-01 pm

- dispatched: 2026-12-01T09:00Z
- review-at: 2026-12-01T12:00Z
- live: closed early at 2026-12-01T10:00Z
- review-minutes-actual: 5
- brief:
  - maintenance:
    - cap: glance 5, judge 3
  - review-minutes: 45

## Maintenance

### Skipped by the writer (1)

- deps:liba:p:x (hygiene:deps): deferred — judge cap 3 reached; next run

### Named (2, cap glance 5, judge 3, tiers glance, judge)

- draft/maintenance/ws/maint_a.md [glance, Unattended ready] refs:ws:b:c — Witness: gone
- draft/maintenance/ws/maint_b.md [judge, Unattended ready] no_run:ws/1.py — Witness: gone

## Digest

Closed early at 2026-12-01T10:00Z — nothing was left to run, start or judge.

### Review table

| # | Task | Tier | Work | Note |
|---|---|---|---|---|
| 1 | maint_b | judge | — | done |

### Counters

- tokens: 100 of 5000
- review-minutes-forecast: 11
"""


@pytest.fixture
def mind(tmp_path):
    (tmp_path / "batches").mkdir()
    (tmp_path / "batches/2026-12-01-pm.md").write_text(RECORD)
    return tmp_path


def activity(mind):
    got = A.read_shift(mind / "batches/2026-12-01-pm.md")
    return {"shifts": [dict(got, state="completed")], "fixes": {"episodes": []}}


def test_a_record_reads_through_to_one_row(mind):
    r = K.collect(mind, activity(mind))
    assert r["shifts"] == 1 and r["left_out"] == 0 and r["minutes"] == 9
    got = r["rows"][0]
    assert (got["cap"], got["picked"], got["ran"], got["waiting"]) == (3, 1, 1, 1)
    assert (got["stopped"], got["early_minutes"]) == ("unfilled", 120)
    assert (got["review_budget"], got["review_forecast"], got["review_actual"]) == (45, 11, 5)
    assert [w["picked"] for w in r["work"]] == [0, 2] and not r["ready"]


def test_a_shift_without_a_judge_cap_is_left_out_not_guessed(mind):
    p = mind / "batches/2026-12-01-pm.md"
    p.write_text(RECORD.replace("### Named (2, cap glance 5, judge 3, tiers", "### Named (2, cap 5, tiers"))
    r = K.collect(mind, activity(mind))
    assert (r["shifts"], r["left_out"]) == (0, 1)
    assert "No completed shift" in C._limits(r)


def test_a_fault_is_reported_never_raised(tmp_path):
    assert "error" in K.collect(tmp_path, {"shifts": [shift()]})
    assert "Not known" in C._limits({"error": "X"}) and "Not known" in C._limits(None)


# --- the page and the live limits ----------------------------------------------------

def test_the_page_says_it_plainly(mind):
    out = C._limits(K.collect(mind, activity(mind)))
    assert "picked tasks that never ran in 1" in out and "not enough yet to change" in out
    assert "does not mean fixing a problem" in out and "Not met:" in out
    unread = C._limits(K.collect(mind, dict(activity(mind), fixes=None)))
    assert "not known at this refresh" in unread


def test_no_conductor_can_read_the_evaluation():
    for path in (BRAIN / "agents").rglob("*.py"):
        assert "_homeostasis_capacity" not in path.read_text(encoding="utf-8"), path
    text = (BRAIN / "board/_homeostasis_capacity.py").read_text(encoding="utf-8")
    assert "write_text" not in text and "open(" not in text and "subprocess" not in text
