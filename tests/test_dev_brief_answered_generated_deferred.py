"""PyAutoBrain#762: a dev shift defers an answered generated prompt.

Since #761 a dev brief keeps out a generated prompt (`Source-key:`) it does
not name. When that prompt is an answered restart, the watcher moves it to
`deferred` like #741's maintenance-shift rule, answer kept, and records that
it waits for the next maintenance shift; the digest says so.

Fictional fixtures only.
"""

from __future__ import annotations

import datetime as _dt

import test_orchestrator_dispatch as d  # noqa: E402 — the real-spawner fixtures
import test_maintenance_brief_answered_restarts as m  # noqa: E402 — #741's fixtures
from test_orchestrator_digest import _brief, orch  # noqa: E402
import _digest  # noqa: E402

NOW = d.NOW
GENERATED = "Source-key: census:example/t1\n"


def _generated_answered_beside(tmp_path, monkeypatch):
    """A dev brief naming t0 only; t1 is a generated prompt the last shift
    parked on Q3, which the human has answered."""
    mind, brief, home = m._answered_beside(tmp_path, monkeypatch)
    t1 = mind / "draft" / "feature" / "pyautobrain" / "t1.md"
    t1.write_text(t1.read_text().replace("Target:", GENERATED + "Target:", 1))
    return mind, brief, home


def test_a_dev_brief_defers_an_answered_generated_prompt_to_maintenance(tmp_path,
                                                                        monkeypatch):
    mind, brief, home = _generated_answered_beside(tmp_path, monkeypatch)
    r = d._tick(brief, mind, home, NOW, d.FakeClaude())
    assert [s["task"] for s in r["spawned"]] == ["t0"], r
    c = orch.read_counters(orch.slot_dir(brief, home))
    assert c["backlog_gates"]["resumed"] == {}
    held = c["backlog_gates"]["answered_deferred"]["t1"]
    assert held["ids"] == ["Q3"] and held["waits_for"] == "maintenance"
    assert "t1" not in (c.get("inshift_released") or {})       # the answer is not used
    lines = _digest.backlog_gate_lines(c)
    assert any(ln.startswith("Answered, left for the next maintenance shift: 1 task(s)")
               and "`t1` (Q3 answered)" in ln for ln in lines), lines
    assert not any("next ordinary shift" in ln for ln in lines), lines

    # A following maintenance brief that names it resumes it on the same answer.
    nxt = tmp_path / "next.md"
    nxt.write_text(brief.read_text().replace("2026-11-04 am", "2026-11-04 pm")
                   .replace("2026-11-04T08:30Z", "2026-11-04T12:30Z")
                   .replace("2026-11-04T11:30Z", "2026-11-04T15:30Z")
                   .replace("1. sandbox shift", m.GOAL)
                   .replace("    - draft/feature/pyautobrain/t0.md",
                            "    - draft/feature/pyautobrain/t1.md")
                   + m.LIVE_BLOCK)
    claude = d.FakeClaude()
    r = d._tick(nxt, mind, home, NOW + _dt.timedelta(hours=4), claude)
    assert "t1" in [s["task"] for s in r["spawned"]], r
    prompt = next(c[0][-1] for c in claude.calls if "shift:t1" in c[0])
    assert "parked on a question" in prompt and "Q3" in prompt


def test_a_dev_brief_that_names_the_generated_prompt_resumes_it(tmp_path, monkeypatch):
    mind, brief, home = _generated_answered_beside(tmp_path, monkeypatch)
    brief.write_text(brief.read_text().replace(
        "    - draft/feature/pyautobrain/t0.md",
        "    - draft/feature/pyautobrain/t0.md\n    - draft/feature/pyautobrain/t1.md"))
    r = d._tick(brief, mind, home, NOW, d.FakeClaude())
    assert "t1" in [s["task"] for s in r["spawned"]], r
    c = orch.read_counters(orch.slot_dir(brief, home))
    assert c["backlog_gates"]["answered_deferred"] == {}


def test_the_in_shift_restart_defers_a_dev_briefs_unnamed_generated_park(tmp_path):
    """A dev shift's own answered park of a generated prompt it does not name
    is never made pending: deferred, waiting for a maintenance shift."""
    slot = tmp_path / "home" / "2026-11-04-am"
    slot.mkdir(parents=True)
    inbox = {"t1": [{"id": "Q7", "shift": slot.name, "issue": m.Q1, "state": "answered",
                     "answered": "x", "answer": "y", "comment": ""}]}
    review_at = NOW + _dt.timedelta(hours=2)
    dev = _brief.parse("- dispatched: 2026-11-28T00:00Z\n- review-at: 2026-11-28T12:00Z\n"
                       "- brief:\n  - goals:\n    - 1. sandbox\n"
                       "  - backlog: none\n  - lanes: any\n")["brief"]
    counters = m._inshift_counters("backlog: fill-idle")
    counters["picks"]["t1"]["source_key"] = "census:example/t1"
    deferred: dict = {}
    got = orch.released_here(slot, counters, inbox, NOW, review_at, brief=dev,
                             deferred=deferred)
    assert "t1" not in got and "t1" not in counters["inshift_pending"]
    assert deferred["t1"]["waits_for"] == "maintenance"
    assert counters["outcomes"]["t1"]["questions"]            # the park stays
    # Named by the dev brief, it restarts in-shift.
    named = _brief.parse("- dispatched: 2026-11-28T00:00Z\n- review-at: 2026-11-28T12:00Z\n"
                         "- brief:\n  - goals:\n    - 1. sandbox\n"
                         "  - tasks:\n    - draft/x/t1.md\n"
                         "  - backlog: none\n  - lanes: any\n")["brief"]
    counters = m._inshift_counters("backlog: fill-idle")
    counters["picks"]["t1"]["source_key"] = "census:example/t1"
    assert "t1" in orch.released_here(slot, counters, inbox, NOW, review_at, brief=named)


def test_a_maintenance_deferral_records_it_waits_for_an_ordinary_shift(tmp_path):
    slot = tmp_path / "home" / "2026-11-04-am"
    slot.mkdir(parents=True)
    inbox = {"t1": [{"id": "Q7", "shift": slot.name, "issue": m.Q1, "state": "answered",
                     "answered": "x", "answer": "y", "comment": ""}]}
    counters, deferred = m._inshift_counters("resumed after Q3 was answered · x"), {}
    orch.released_here(slot, counters, inbox, NOW, NOW + _dt.timedelta(hours=2),
                       brief=m._brief_of(m.LIVE_BLOCK), deferred=deferred)
    assert deferred["t1"]["waits_for"] == "ordinary"


def test_an_old_deferred_entry_without_waits_for_renders_as_ordinary():
    c = {"backlog_gates": {"answered_deferred": {"t1": {"ids": ["Q3"]}}}}
    lines = _digest.backlog_gate_lines(c)
    assert any(ln.startswith("Answered, left for the next ordinary shift: 1 task(s)")
               for ln in lines), lines
