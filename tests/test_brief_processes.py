"""Process blocks in the shift brief (epic physiology-life, phase 6a).

A brief may carry several process blocks under one `processes:` block —
`growth:` and `homeostasis:` — each with a `share:` of the shift's budgets and
its own task lists. A brief without the block is one process at share 100,
exactly as before. Records are admitted and released by their own block;
picks, events, totals and the digest are tagged per process. Since phase 6b
the watcher's tick runs a brief with several blocks in one loop
(`tests/test_physiology_allocate.py`); its 6a gate test is retired below.

Fixture repos are organ repos (the tenant firewall); fictional prompts only.
"""

from __future__ import annotations

import datetime as _dt
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

import _shift_fixtures as sf
import test_orchestrator_dispatch as d  # noqa: E402 — the fake-shift fixtures
from _shift_fixtures import _batch  # noqa: E402
import _brief  # noqa: E402
import _digest  # noqa: E402
import _events  # noqa: E402
import _orchestrator as orch  # noqa: E402
import _status  # noqa: E402

GROWTH = "Growth (dev orchestrator)"
HOMEOSTASIS = "Homeostasis (maintenance orchestrator)"

GENERATED = sf.PROMPT.replace("Body.", "Source-key: census:ws_a/scripts/s1.py\n\nBody.")

HEAD = """\
# Batch 2026-11-04 am
- dispatched: 2026-11-04T08:30Z
- review-at: 2026-11-04T11:30Z
- issue: https://github.com/example-org/ExampleMind/issues/7
- brief:
  - goals:
    - 1. sandbox shift
    - 2. maintenance: board findings
"""
TAIL = """\
  - review-minutes: 45
  - lanes: any local-dev
  - merge-cap: 0
  - token-budget: 100000
  - sandbox: yes
"""
GROWTH_BLOCK = """\
    - growth:
      - share: {share}
      - tasks:
        - draft/feature/pyautobrain/t1.md
      - backlog: none
"""
HOMEOSTASIS_BLOCK = """\
    - homeostasis:
      - share: {share}
      - tasks:
        - draft/feature/pyautobrain/g1.md
      - backlog: scoped
      - scoped:
        - sources: maintenance
      - maintenance:
        - sources: census, hygiene
        - cap: glance 2, judge 1
"""


def _two_block(growth=70, homeostasis=30, extra="") -> str:
    return (HEAD + "  - processes:\n" + GROWTH_BLOCK.format(share=growth)
            + HOMEOSTASIS_BLOCK.format(share=homeostasis) + TAIL + extra)


def _parse(text: str) -> dict:
    return _brief.parse(text)["brief"]


def _mind(tmp_path: Path) -> Path:
    mind = tmp_path / "mind"
    sf.write_drafts(mind, ("t1", "t2"))
    folder = mind / "draft" / "feature" / "pyautobrain"
    (folder / "g1.md").write_text(GENERATED.format(name="g1"))
    (folder / "g2.md").write_text(GENERATED.format(name="g2"))
    return mind


def _write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "shift.md"
    p.write_text(text)
    return p


def _rec(name: str, **extra) -> dict:
    return {"path": f"draft/feature/pyautobrain/{name}.md", "themes": [], "lane": "any",
            **extra}


MULTI = _parse(_two_block())
DEV = _parse(HEAD + "  - tasks:\n    - draft/feature/pyautobrain/t1.md\n"
             "  - backlog: none\n" + TAIL)


# --- the schema ------------------------------------------------------------------

def test_a_brief_without_processes_is_one_block_at_share_100():
    assert _brief.processes_of(DEV) == {"growth": {"share": 100, "block": None}}
    assert not _brief.has_blocks(DEV) and not _brief.is_multi(DEV)
    assert _brief.block_view(DEV, "growth") is DEV            # the brief itself
    assert _brief.record_block(DEV, "anything.md", "a-key") == "growth"


def test_processes_of_reads_each_block_in_order_with_its_share():
    blocks = _brief.processes_of(MULTI)
    assert list(blocks) == ["growth", "homeostasis"]
    assert [b["share"] for b in blocks.values()] == [70, 30]
    assert _brief.is_multi(MULTI)
    assert _brief.process_label(MULTI) == f"{GROWTH} 70% · {HOMEOSTASIS} 30%"


def test_a_block_view_is_brief_shaped_and_holds_only_its_own_lists():
    g, h = _brief.block_view(MULTI, "growth"), _brief.block_view(MULTI, "homeostasis")
    for view in (g, h):
        assert "processes" not in view
        assert view["goals"] is MULTI["goals"] and view["token-budget"] is MULTI["token-budget"]
    assert _brief.tasks_of(g) == ["draft/feature/pyautobrain/t1.md"]
    assert _brief.tasks_of(h) == ["draft/feature/pyautobrain/g1.md"]
    assert g["backlog"]["value"] == "none" and h["backlog"]["value"] == "scoped"
    assert not _brief.is_maintenance(g) and _brief.is_maintenance(h)
    assert _brief.process_of(g) == "growth" and _brief.process_of(h) == "homeostasis"
    assert _brief.process_errors(g) == _brief.process_errors(h) == []
    # The whole brief names every block's tasks, in block order.
    assert _brief.tasks_of(MULTI) == ["draft/feature/pyautobrain/t1.md",
                                      "draft/feature/pyautobrain/g1.md"]


def test_a_shift_wide_exclude_and_an_add_reach_the_blocks():
    counters = {"excluded": ["draft/feature/pyautobrain/t2.md"],
                "added": {"t9": {"prompt": "draft/feature/pyautobrain/t9.md"}}}
    eff = _brief.effective(MULTI, counters)
    g, h = _brief.block_view(eff, "growth"), _brief.block_view(eff, "homeostasis")
    for view in (g, h):
        assert "draft/feature/pyautobrain/t2.md" in _brief.excluded_of(view)[0]
    assert "draft/feature/pyautobrain/t9.md" in _brief.tasks_of(g)
    assert "draft/feature/pyautobrain/t9.md" not in _brief.tasks_of(h)
    assert _brief.record_block(eff, "t9.md") == "growth"


def test_a_single_block_brief_runs_as_that_process():
    one = _parse(HEAD + "  - processes:\n" + HOMEOSTASIS_BLOCK.format(share=100) + TAIL)
    assert not _brief.is_multi(one)
    assert _brief.process_of(one) == "homeostasis"
    assert _brief.process_label(one) == HOMEOSTASIS
    assert _brief.homeostasis_only(one)
    assert _brief.record_block(one, "unnamed.md") == "homeostasis"


def test_maintenance_view_and_homeostasis_only():
    maint = _parse(HEAD + "  - backlog: none\n  - maintenance:\n    - sources: census\n" + TAIL)
    assert _brief.maintenance_view(maint) is maint and _brief.homeostasis_only(maint)
    assert _brief.maintenance_view(DEV) is None and not _brief.homeostasis_only(DEV)
    assert _brief.maintenance_view(MULTI) == _brief.block_view(MULTI, "homeostasis")
    # A Growth block's picks never launch under the Homeostasis exemption.
    assert not _brief.homeostasis_only(MULTI)
    assert _brief.maintenance_line(MULTI).startswith("Maintenance shift — goal: maintenance:")


# --- the validator ---------------------------------------------------------------

def _errors(tmp_path, text) -> list[str]:
    return _brief.check(_write(tmp_path, text), _mind(tmp_path))["errors"]


def test_a_two_block_brief_passes_check(tmp_path):
    res = _brief.check(_write(tmp_path, _two_block()), _mind(tmp_path))
    assert res["ok"], res["errors"]


@pytest.mark.parametrize("text, fault", [
    (_two_block(extra="  - process: growth\n"), "brief.process: not beside `processes:`"),
    (_two_block(extra="  - maintenance:\n    - sources: census\n"),
     "brief.maintenance: not beside `processes:`"),
    (_two_block(extra="  - backlog: none\n"), "brief.backlog: not beside `processes:`"),
    (_two_block(extra="  - tasks:\n    - draft/feature/pyautobrain/t2.md\n"),
     "brief.tasks: not beside `processes:`"),
    (_two_block().replace("    - homeostasis:", "    - metabolism:"),
     "brief.processes.metabolism: not live yet"),
    (_two_block().replace("    - homeostasis:", "    - testing:"),
     "brief.processes.testing: not a process"),
    (_two_block(growth=0), "brief.processes.growth.share: '0' — a whole percent, 1-100"),
    (_two_block(growth=101), "brief.processes.growth.share: '101'"),
    (_two_block(growth="most"), "brief.processes.growth.share: 'most'"),
    (_two_block().replace("      - share: 70\n", ""), "brief.processes.growth.share: missing"),
    (_two_block(growth=80, homeostasis=30), "brief.processes: shares sum to 110"),
    (_two_block().replace("g1.md", "t1.md"),
     "brief.processes: draft/feature/pyautobrain/t1.md is named in both growth and "
     "homeostasis"),
    (_two_block().replace("      - maintenance:\n        - sources: census, hygiene\n"
                          "        - cap: glance 2, judge 1\n", ""),
     "brief.processes.homeostasis: no `maintenance:` block"),
    (_two_block().replace("      - backlog: none\n",
                          "      - backlog: none\n      - maintenance:\n"
                          "        - sources: census\n"),
     "brief.processes.growth.maintenance: a Growth block has none"),
    (_two_block().replace("    - homeostasis:", "    - growth:"),
     "brief.processes.growth: named twice"),
    (_two_block().replace("      - share: 70\n", "      - share: 70\n      - lanes: any\n"),
     "brief.processes.growth.lanes: unknown"),
    (_two_block().replace("      - backlog: none\n", ""),
     "brief.processes.growth.backlog: missing — one of none | fill-idle | scoped"),
    (_two_block().replace("        - sources: census, hygiene\n", "        - sources: nope\n"),
     "brief.processes.homeostasis.maintenance.sources: nope"),
    (_two_block().replace("    - growth:", "    - growth: 70"),
     "brief.processes.growth: '70' — a block takes no value"),
])
def test_check_refuses_a_bad_processes_block(tmp_path, text, fault):
    errors = _errors(tmp_path, text)
    assert any(e.startswith(fault) for e in errors), errors


def test_an_empty_processes_block_is_refused(tmp_path):
    text = HEAD + "  - processes:\n" + TAIL
    assert any(e.startswith("brief.processes: empty") for e in _errors(tmp_path, text))


def test_a_shares_total_under_100_is_accepted(tmp_path):
    assert _errors(tmp_path, _two_block(growth=50, homeostasis=20)) == []


# --- the per-record rule -----------------------------------------------------------

def test_each_record_is_scoped_by_its_own_block():
    records = [_rec("t1"), _rec("t2"), _rec("g1", source_key="k1"),
               _rec("g2", source_key="k2")]
    kept, rejected, named = _brief.scope(records, MULTI)
    assert [Path(r["path"]).stem for r in kept] == ["t1", "g1", "g2"]
    # Growth's `backlog: none` keeps an unnamed hand-written draft out ...
    assert rejected == [("draft/feature/pyautobrain/t2.md", "outside the brief (backlog: none)")]
    # ... and Homeostasis dips the unnamed generated one by `sources: maintenance`.
    assert _brief.pick_reason(_rec("g2", source_key="k2"), MULTI) == "scoped source maintenance"
    assert _brief.pick_reason(_rec("t1"), MULTI) == "named task"
    assert named == _brief.tasks_of(MULTI)


def test_generated_drafts_are_admissible_only_in_the_homeostasis_block():
    growth_only = _parse(HEAD + "  - processes:\n"
                         + GROWTH_BLOCK.format(share=100).replace("backlog: none",
                                                                  "backlog: fill-idle")
                         + TAIL)
    kept, rejected, _ = _brief.scope([_rec("g2", source_key="k2"), _rec("t2")], growth_only)
    assert [Path(r["path"]).stem for r in kept] == ["t2"]
    assert rejected == [("draft/feature/pyautobrain/g2.md", _brief.DEV_SHIFT_GENERATED_REASON)]
    # Named in the Growth block, it runs, as a dev brief names one today.
    text = _two_block().replace("g1.md", "g9.md").replace(
        "        - draft/feature/pyautobrain/t1.md\n",
        "        - draft/feature/pyautobrain/t1.md\n        - draft/feature/pyautobrain/g2.md\n")
    kept, _rej, _ = _brief.scope([_rec("g2", source_key="k2")], _parse(text))
    assert [Path(r["path"]).stem for r in kept] == ["g2"]
    assert _brief.record_block(_parse(text), "g2.md", "k2") == "growth"


def test_an_answered_restart_is_judged_by_its_own_block():
    """Under the whole-brief rule a maintenance brief would turn an
    unnamed hand-written restart away; in a two-block brief it is Growth's."""
    resume = {"ids": ["Q1"], "own": False}
    kept, rejected, _ = _brief.scope([_rec("t2", resume=resume)], MULTI)
    assert [Path(r["path"]).stem for r in kept] == ["t2"] and rejected == []
    maint_only = _parse(HEAD + "  - processes:\n" + HOMEOSTASIS_BLOCK.format(share=100) + TAIL)
    kept, rejected, _ = _brief.scope([_rec("t2", resume=resume)], maint_only)
    assert kept == [] and rejected == [("draft/feature/pyautobrain/t2.md",
                                        _brief.ANSWERED_RESTART_REASON)]


def test_a_brief_without_processes_scopes_exactly_as_before():
    records = [_rec("t1"), _rec("t2"), _rec("g2", source_key="k2"),
               _rec("t3", resume={"ids": ["Q1"]})]
    assert _brief.scope(records, DEV) == _brief._scope(records, DEV)


def test_released_here_decides_by_the_records_own_block(tmp_path, monkeypatch):
    now = sf.NOW
    review_at = now + _dt.timedelta(hours=2)
    counters = {"outcomes": {"t2": {"questions": ["Q1"]}, "g2": {"questions": ["Q2"]}},
                "picks": {"t2": {"why": "resumed after Q0 was answered · x", "process": "growth"},
                          "g2": {"why": "x", "source_key": "k2", "process": "homeostasis"}}}
    monkeypatch.setattr(orch, "_open_parks", lambda c: ["t2", "g2"])
    monkeypatch.setattr(orch._questions, "hold_for",
                        lambda task, slot, inbox: ("answered", {"ids": [f"Q-{task}"]}))
    deferred: dict = {}
    got = orch.released_here(tmp_path / "2026-11-04-am", counters, {}, now, review_at,
                             brief=MULTI, deferred=deferred)
    assert sorted(got) == ["g2", "t2"] and deferred == {}
    # The same parks under a whole maintenance brief: the hand-written one waits.
    maint = _parse(HEAD + "  - backlog: none\n  - maintenance:\n    - sources: census\n" + TAIL)
    counters = {**counters, "inshift_pending": {}}
    deferred = {}
    got = orch.released_here(tmp_path / "2026-11-04-am", counters, {}, now, review_at,
                             brief=maint, deferred=deferred)
    assert sorted(got) == ["g2"] and deferred["t2"]["waits_for"] == "ordinary"


# --- tagging and accounting -------------------------------------------------------

def test_a_pick_records_its_process_only_in_a_multi_process_shift():
    member = {**_rec("g2", source_key="k2"), "consequence": "glance"}
    assert orch.pick_record(member, MULTI)["process"] == "homeostasis"
    assert orch.pick_record({**_rec("t1"), "consequence": "glance"}, MULTI)["process"] \
        == "growth"
    assert "process" not in orch.pick_record({**_rec("t1"), "consequence": "glance"}, DEV)


def _counters() -> dict:
    return {"picks": {"t1": {"process": "growth", "review_minutes": 3},
                      "g2": {"process": "homeostasis", "review_minutes": 4}},
            "usage": {"a": {"kind": "worker", "task": "t1", "total": 1000},
                      "b": {"kind": "closeout", "task": "t1", "total": 50},
                      "c": {"kind": "worker", "task": "g2", "total": 300},
                      "d": {"kind": "attention", "task": "anomaly:x", "total": 9999}},
            "outcomes": {"t1": {"merged": ["https://github.com/o/r/pull/1"]},
                         "g2": {"merged": []}}}


def test_process_totals_split_the_usage_rows_by_pick():
    totals = _digest.process_totals(_counters(), MULTI)
    assert totals == {
        "growth": {"share": 70, "picks": 1, "sessions": 1, "tokens": 1050, "merges": 1},
        "homeostasis": {"share": 30, "picks": 1, "sessions": 1, "tokens": 300, "merges": 0}}
    # One process: every pick is its own, with or without a `process` field.
    single = _digest.process_totals(_counters(), DEV)
    assert single == {"growth": {"share": 100, "picks": 2, "sessions": 2, "tokens": 1350,
                                 "merges": 1}}
    assert _digest.process_forecast(_counters(), MULTI) == {"growth": 3, "homeostasis": 4}


def test_an_event_about_a_pick_takes_the_picks_process(tmp_path):
    slot = tmp_path / "2026-11-04-am"
    slot.mkdir()
    b = _events._Batch(slot, sf.NOW, [])
    b.process, b.picks = "", _counters()["picks"]
    b.add("spawned", "spawned:g2", "Started g2.", task="g2")
    b.add("spawned", "spawned:t1", "Started t1.", task="t1")
    b.add("cap", "cap:x", "x: 1 task waits.")
    assert [e.get("process") for e in b.events] == ["homeostasis", "growth", None]
    # A single-process shift: the shift's own process, as before.
    b = _events._Batch(slot, sf.NOW, [])
    b.process, b.picks = "growth", {"t1": {}}
    b.add("spawned", "spawned:t1", "Started t1.", task="t1")
    assert b.events[0]["process"] == "growth"


def test_the_multi_process_digest_has_a_section_per_process():
    text = _digest.build(MULTI, Path("/nonexistent-slot"), _counters(),
                         health=lambda *a, **k: {})
    lines = text.splitlines()
    assert lines[2] == f"Process: {GROWTH} 70% · {HOMEOSTASIS} 30%."
    i = lines.index(f"### Process: {GROWTH} — share 70%")
    assert lines[i + 1:i + 6] == ["- picks: 1 (t1)", "- sessions: 1", "- tokens: 1050",
                                  "- merges: 1",
                                  "- review-minutes-forecast: 3 of the shift's 45"]
    assert f"### Process: {HOMEOSTASIS} — share 30%" in lines
    # A single-process digest has none.
    single = _digest.build(DEV, Path("/nonexistent-slot"), _counters(),
                           health=lambda *a, **k: {})
    assert "### Process: " not in single


def test_the_interventions_table_gains_a_process_column_when_multi(tmp_path):
    rows = [{"row": 1, "reflex": "worker-blocked",
             "anomaly": "anomaly:worker-blocked:g2:2026-11-04T09:00:00Z", "action": "a"},
            {"row": 2, "reflex": "ledger-stuck",
             "anomaly": "anomaly:ledger-stuck:mind:2026-11-04T09:00:00Z", "action": "b"}]
    (tmp_path / _digest.INTERVENTIONS_FILE).write_text(
        "".join(json.dumps(r) + "\n" for r in rows))
    lines = _digest.interventions_lines(tmp_path, brief=MULTI, counters=_counters())
    assert lines[2] == "| row | process | reflex | action | outcome | draft | ruling |"
    assert lines[4].startswith("| 1 | homeostasis | worker-blocked |")
    assert lines[5].startswith("| 2 | shift | ledger-stuck |")
    single = _digest.interventions_lines(tmp_path, brief=DEV, counters=_counters())
    assert single == _digest.interventions_lines(tmp_path)
    assert single[2] == "| row | reflex | action | outcome | draft | ruling |"


def test_the_status_label_reads_the_processes_block():
    assert _status.process_label(_two_block()) == f"{GROWTH} 70% · {HOMEOSTASIS} 30%"
    one = HEAD + "  - processes:\n" + HOMEOSTASIS_BLOCK.format(share=100) + TAIL
    assert _status.process_label(one) == HOMEOSTASIS


# --- the gate (witness 2) ---------------------------------------------------------

def _cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = _batch.main(argv)
    return rc, out.getvalue(), err.getvalue()


def test_brief_check_accepts_a_two_block_brief_and_the_tick_runs_it(tmp_path):
    # Retired in phase 6b (PyAutoBrain#841): the 6a gate that refused a
    # multi-block brief at the tick is lifted; both blocks start in one loop.
    mind = _mind(tmp_path)
    brief = _write(tmp_path, _two_block(growth=70, homeostasis=30))
    heart = tmp_path / "heart.json"
    heart.write_text(json.dumps({"verdict": "GREEN", "ts": "2026-11-04T08:00:00+00:00",
                                 "repository_reasons": [], "red_reasons": []}))
    rc, out, err = _cli(["brief", "--check", str(brief), "--mind", str(mind),
                         "--heart-json", str(heart), "--no-premise",
                         "--at", sf.NOW.isoformat(), "--json"])
    res = json.loads(out)
    assert rc == 0 and res["ok"], (res["errors"], err)
    claude = d.FakeClaude()
    r = d._tick(brief, mind, tmp_path / "home", sf.NOW, claude)
    assert r["action"] == "ticked", r
    assert {s["task"] for s in r["spawned"]} == {"t1", "g1"}
    assert not hasattr(_brief, "MULTI_PROCESS_REASON")


def test_process_merges_use_same_github_window_as_shift():
    counters = _counters()
    counters["outcomes"]["g2"]["prs"] = ["p2"]
    counters["github"] = {"https://github.com/o/r/pull/1": {"in_window": False},
                          "p2": {"in_window": True}}
    totals = _digest.process_totals(counters, MULTI)
    assert totals["growth"]["merges"] == 0
    assert totals["homeostasis"]["merges"] == len(_digest.merged_prs(counters)) == 1


# --- Adaptation (experiment orchestrator), autonomous-orchestrators phase 15c ------

ADAPTATION_BLOCK = """\
    - adaptation:
      - share: {share}
      - campaigns:
        - tools
        - hard
"""


def _mixed(growth=70, adaptation=30, block=ADAPTATION_BLOCK, extra="") -> str:
    return (HEAD + "  - processes:\n" + GROWTH_BLOCK.format(share=growth)
            + block.format(share=adaptation) + TAIL + extra)


MIXED = _parse(_mixed())
ADAPT_ONLY = _parse(HEAD + "  - processes:\n" + ADAPTATION_BLOCK.format(share=100) + TAIL)


def _boards(tmp_path: Path) -> Path:
    """`_mind` with the fixture Pulse and Insight boards beside it
    (`test_physiology_adaptation.boards`): `tools` and `hard` eligible,
    `old` superseded, `plain` carded nowhere. The eligible cards need no RAL
    packets: the briefs here offer no `ral` lane, so `check` would hold them."""
    import test_physiology_adaptation as ta
    body = ta._card_text({**ta.CARD, "compute": {**ta.CARD["compute"], "packets": 0}})
    ta.boards(tmp_path, insight_body=body)
    (tmp_path / "PyAutoPulse" / "tasks" / "measure.md").write_text(body)
    return _mind(tmp_path)


def _camp_rec(campaign: str, task: str, eligible=True, reason="") -> dict:
    return {"path": f"PyAutoInsight/tasks/{task}.md", "organ": "insight",
            "campaign": campaign, "task": task, "eligible": eligible, "reason": reason}


def test_campaigns_is_a_block_key_and_survives_block_view():
    assert "campaigns" in _brief.BLOCK_KEYS and "campaigns" in _brief._BLOCK_VIEW_KEYS
    view = _brief.block_view(MIXED, "adaptation")
    assert _brief.campaigns_of(view) == ["tools", "hard"]
    assert _brief.campaigns_of(MIXED) == ["tools", "hard"]
    assert _brief.campaigns_of(_brief.block_view(MIXED, "growth")) == []
    assert _brief.campaigns_of(MULTI) == [] and _brief.campaigns_of(DEV) == []
    csv = _parse(_mixed(block="    - adaptation:\n      - share: {share}\n"
                              "      - campaigns: tools, hard\n"))
    assert _brief.campaigns_of(csv) == ["tools", "hard"]


def test_mixed_brief_routes_mind_tasks_to_growth_and_named_campaigns_to_adaptation():
    assert _brief.record_block(MIXED, "t1.md") == "growth"
    assert _brief.record_block(MIXED, "t9.md") == "growth"
    assert _brief.record_block(MIXED, "g9.md", "a-key") == "growth"   # no homeostasis block
    assert _brief.record_block(MIXED, "x.md", None, "hard") == "adaptation"
    assert _brief.record_block(MIXED, "x.md", None, "unnamed") == ""
    records = [_rec("t1"), _rec("t2"), _camp_rec("hard", "phase1"),
               _camp_rec("unnamed", "u1"), _camp_rec("tools", "late", False, "card missing")]
    kept, rejected, named = _brief.scope(records, MIXED)
    assert [Path(r["path"]).stem for r in kept] == ["t1", "phase1"]
    assert rejected == [
        ("draft/feature/pyautobrain/t2.md", "outside the brief (backlog: none)"),
        ("PyAutoInsight/tasks/u1.md", _brief.CAMPAIGN_UNNAMED_REASON),
        ("PyAutoInsight/tasks/late.md", "card missing")]
    assert named == ["draft/feature/pyautobrain/t1.md"]
    assert _brief.pick_reason(_camp_rec("hard", "phase1"), MIXED) == "named campaign"
    assert _brief.pick_reason(_camp_rec("unnamed", "u1"), MIXED) == "NOT RECORDED"
    assert _brief.pick_reason(_rec("t1"), MIXED) == "named task"


def test_an_excluded_campaign_is_rejected():
    text = _mixed().replace("        - hard\n", "        - hard\n      - exclude:\n"
                            "        - hard\n")
    kept, rejected, _ = _brief.scope([_camp_rec("hard", "phase1")], _parse(text))
    assert kept == [] and rejected == [("PyAutoInsight/tasks/phase1.md",
                                        "excluded by the brief")]


def test_an_adaptation_only_brief_takes_no_mind_task():
    assert _brief.record_block(ADAPT_ONLY, "t1.md") == ""
    assert _brief.record_block(ADAPT_ONLY, "g1.md", "a-key") == ""
    assert _brief._added_block(ADAPT_ONLY, "t1") == ""
    kept, rejected, _ = _brief.scope([_rec("t1"), _rec("g1", source_key="k"),
                                      _camp_rec("hard", "phase1")], ADAPT_ONLY)
    assert [Path(r["path"]).stem for r in kept] == ["phase1"]
    assert rejected == [("draft/feature/pyautobrain/t1.md", _brief.NO_BLOCK_REASON),
                        ("draft/feature/pyautobrain/g1.md", _brief.NO_BLOCK_REASON)]
    assert _brief.process_of(ADAPT_ONLY) == "adaptation"


def test_an_added_task_never_joins_adaptation():
    counters = {"added": {"t9": {"prompt": "draft/feature/pyautobrain/t9.md",
                                 "process": "adaptation"}}}
    eff = _brief.effective(MIXED, counters)
    assert _brief._added_block(eff, "t9.md") == "growth"
    assert "draft/feature/pyautobrain/t9.md" in _brief.tasks_of(
        _brief.block_view(eff, "growth"))
    assert _brief.campaigns_of(_brief.block_view(eff, "adaptation")) == ["tools", "hard"]
    assert not _brief.takes_mind_tasks("adaptation") and _brief.takes_mind_tasks("growth")


def test_add_to_adaptation_is_refused():
    process, why = orch._add_process(MIXED, "adaptation")
    assert process == ""
    assert why == ("refused: /add: Adaptation (experiment orchestrator) takes campaigns, "
                   "not Mind tasks")
    assert orch._add_process(MIXED, "growth") == ("growth", "")


def test_a_brief_without_an_adaptation_block_routes_exactly_as_before():
    for brief in (MULTI, DEV):
        for name, sk in (("t1.md", None), ("t9.md", None), ("g9.md", "k"), ("g1.md", "k")):
            assert _brief.record_block(brief, name, sk) == _brief.record_block(
                brief, name, sk, None)
    assert _brief.record_block(MULTI, "t9.md") == "growth"
    assert _brief.record_block(MULTI, "g9.md", "k") == "homeostasis"


def test_a_mixed_brief_passes_check_with_eligible_campaigns(tmp_path):
    res = _brief.check(_write(tmp_path, _mixed()), _boards(tmp_path))
    assert res["ok"], res["errors"]


@pytest.mark.parametrize("text, fault", [
    (_mixed(block="    - adaptation:\n      - share: {share}\n"),
     "brief.processes.adaptation.campaigns: missing or empty"),
    (_mixed().replace("        - hard\n", "        - hard\n      - tasks:\n"
                      "        - draft/feature/pyautobrain/t2.md\n"),
     "brief.processes.adaptation.tasks: Adaptation takes campaigns, not Mind tasks"),
    (_mixed().replace("        - hard\n", "        - hard\n      - backlog: fill-idle\n"),
     "brief.processes.adaptation.backlog: Adaptation takes campaigns, not Mind tasks"),
    (_mixed().replace("        - hard\n", "        - hard\n      - scoped:\n"
                      "        - tags: x\n"),
     "brief.processes.adaptation.scoped: Adaptation takes campaigns, not Mind tasks"),
    (_mixed().replace("        - hard\n", "        - hard\n      - maintenance:\n"
                      "        - sources: census\n"),
     "brief.processes.adaptation.maintenance: Adaptation takes campaigns, not Mind tasks"),
    (_mixed().replace("      - backlog: none\n", "      - backlog: none\n      - campaigns:\n"
                      "        - tools\n", 1),
     "brief.processes.growth.campaigns: only an Adaptation block names campaigns"),
    (_mixed().replace("        - hard\n", "        - hard\n        - tools\n"),
     "brief.processes.adaptation.campaigns: tools named twice"),
    (_mixed(extra="  - campaigns:\n    - tools\n"), "brief.campaigns: not beside `processes:`"),
    (_mixed().replace("        - hard\n", "        - nowhere\n"),
     "brief.processes.adaptation.campaigns: nowhere — on neither the Pulse nor the Insight"),
    (_mixed().replace("        - hard\n", "        - old\n"),
     "brief.processes.adaptation.campaigns: old (pulse) — not eligible: campaign superseded"),
    (_mixed().replace("        - hard\n", "        - plain\n"),
     "brief.processes.adaptation.campaigns: plain (insight) — not eligible: nocard: "
     "card missing"),
])
def test_check_refuses_a_bad_adaptation_block(tmp_path, text, fault):
    errors = _brief.check(_write(tmp_path, text), _boards(tmp_path))["errors"]
    assert any(e.startswith(fault) for e in errors), errors


def test_brief_check_cli_accepts_the_mixed_brief(tmp_path):
    mind = _boards(tmp_path)
    brief = _write(tmp_path, _mixed())
    heart = tmp_path / "heart.json"
    heart.write_text(json.dumps({"verdict": "GREEN", "ts": "2026-11-04T08:00:00+00:00",
                                 "repository_reasons": [], "red_reasons": []}))
    argv = ["brief", "--check", str(brief), "--mind", str(mind), "--heart-json", str(heart),
            "--no-premise", "--at", sf.NOW.isoformat(), "--json"]
    rc, out, err = _cli(argv)
    assert rc == 0 and json.loads(out)["ok"], (out, err)
    _write(tmp_path, _mixed().replace("        - hard\n", "        - old\n"))
    rc, out, _err = _cli(argv)
    assert rc != 0 and not json.loads(out)["ok"]
