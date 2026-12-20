"""Adaptation (experiment orchestrator) review fixes folded into phase 15d.

An independent review of phases 15a-15c found that a process the registry
grants no merge tier could still be given unattended merges, that campaign
records and top-level `campaigns:` leaked into Growth and Homeostasis scoping,
and that a board's task paths, ids and cards were trusted unchecked. Each
group below pins one fix. Fixture names are fictional.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

import _shift_fixtures  # noqa: F401 — puts the batch conductor on sys.path
import _allocate  # noqa: E402
import _brief  # noqa: E402
import _merge_slots  # noqa: E402
import _orchestrator as orch  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import process_adaptation as pa  # noqa: E402


def _parse(text: str) -> dict:
    return _brief.parse(text)["brief"]


ADAPT_ONLY = ("- brief:\n  - merge-cap: 4\n  - processes:\n    - adaptation:\n"
              "      - share: 100\n      - campaigns:\n        - c1\n")
MIXED = ("- brief:\n  - merge-cap: 5\n  - processes:\n    - growth:\n      - share: 70\n"
         "    - adaptation:\n      - share: 30\n      - campaigns:\n        - c1\n")


# --- 1. no merge tier → no merges, single block or several ----------------------------

def test_an_adaptation_only_brief_gets_a_zero_merge_ceiling():
    brief = _parse(ADAPT_ONLY)
    ceil = _allocate.ceilings(brief, _allocate.totals_of(brief))
    assert list(ceil) == ["adaptation"] and ceil["adaptation"]["merges"] == 0
    # The other budgets are still the totals.
    assert ceil["adaptation"]["sessions"] == _allocate.totals_of(brief)["sessions"]


def test_a_multi_block_brief_keeps_adaptation_at_zero_merges():
    brief = _parse(MIXED)
    ceil = _allocate.ceilings(brief, _allocate.totals_of(brief))
    assert ceil["adaptation"]["merges"] == 0 and ceil["growth"]["merges"] > 0


def test_a_single_block_adaptation_shift_publishes_a_zero_merge_cap(tmp_path):
    slot = tmp_path / "slot"
    (slot / "leases").mkdir(parents=True)
    counters = orch.read_counters(slot)

    class NoSpawn:
        def pr_state(self, url):
            return None

    orch._closeouts(slot, _parse(ADAPT_ONLY), counters, NoSpawn(), _shift_fixtures.NOW,
                    None, lambda url: "HEALTHY", None)
    assert _merge_slots._read(slot)["cap"] == 0


def test_a_growth_only_brief_still_publishes_its_merge_cap(tmp_path):
    slot = tmp_path / "slot"
    (slot / "leases").mkdir(parents=True)
    counters = orch.read_counters(slot)
    text = ("- brief:\n  - merge-cap: 3\n  - processes:\n    - growth:\n      - share: 100\n"
            "      - backlog: none\n")

    class NoSpawn:
        def pr_state(self, url):
            return None

    orch._closeouts(slot, _parse(text), counters, NoSpawn(), _shift_fixtures.NOW,
                    None, lambda url: "HEALTHY", None)
    assert _merge_slots._read(slot)["cap"] == 3


# --- 2. the allocator never moves merges to a no-merge-tier process -------------------

def test_an_idle_growth_blocks_merges_never_move_to_adaptation():
    ceil = {"growth": {"tokens": None, "sessions": 6, "merges": 3},
            "adaptation": {"tokens": None, "sessions": 2, "merges": 0}}
    moves = _allocate.allocate(ceil, {}, ["growth"], {"adaptation": {"merges", "sessions"}})
    assert [m for m in moves if m["kind"] == "merges"] == []
    # Sessions still move: only merges are barred.
    assert any(m["kind"] == "sessions" and m["to"] == "adaptation" for m in moves)


def test_effective_holds_adaptation_merges_at_zero_whatever_a_move_says():
    base = {"growth": {"tokens": None, "sessions": 6, "merges": 3},
            "adaptation": {"tokens": None, "sessions": 2, "merges": 0}}
    forged = [{"from": "growth", "to": "adaptation", "kind": "merges", "amount": 3}]
    eff = _allocate.effective(base, forged)
    assert eff["adaptation"]["merges"] == 0


# --- 3. campaigns only through an Adaptation block --------------------------------------

GROWTH_ONLY = ("- brief:\n  - goals:\n    - 1. x\n  - backlog: fill-idle\n"
               "  - campaigns:\n    - c1\n")
HOMEOSTASIS_ONLY = ("- brief:\n  - goals:\n    - 1. maintenance: x\n  - process: homeostasis\n"
                    "  - maintenance:\n    - census\n  - backlog: fill-idle\n"
                    "  - campaigns:\n    - c1\n")
CAMPAIGN_REC = {"path": "PyAutoInsight/tasks/t.md", "campaign": "c1", "task": "t",
                "organ": "insight", "eligible": True, "reason": "", "themes": [],
                "lane": "any"}


@pytest.mark.parametrize("text", [GROWTH_ONLY, HOMEOSTASIS_ONLY])
def test_a_top_level_campaigns_key_names_no_campaign(text):
    brief = _parse(text)
    assert _brief.campaigns_of(brief) == []
    assert _brief.record_block(brief, "", None, "c1") != "adaptation"
    assert any(e.startswith("brief.campaigns: only an Adaptation block")
               for e in _brief.processes_errors(brief))


@pytest.mark.parametrize("text", [GROWTH_ONLY, HOMEOSTASIS_ONLY])
def test_fill_idle_never_admits_a_campaign_record_without_an_adaptation_block(text):
    brief = _parse(text)
    kept, rejected, _ = _brief.scope([dict(CAMPAIGN_REC)], brief)
    assert kept == []
    assert rejected == [("PyAutoInsight/tasks/t.md", _brief.CAMPAIGN_UNNAMED_REASON)]


def test_an_adaptation_block_view_still_names_its_campaigns():
    brief = _parse(MIXED)
    assert _brief.campaigns_of(brief) == ["c1"]
    assert _brief.campaigns_of(_brief.block_view(brief, "adaptation")) == ["c1"]
    assert _brief.campaigns_of(_brief.block_view(brief, "growth")) == []


def test_a_brief_without_campaigns_has_no_new_error():
    plain = _parse("- brief:\n  - goals:\n    - 1. x\n  - backlog: none\n")
    assert _brief.processes_errors(plain) == []


# --- 5. a task path must stay inside the board's tasks/ -------------------------------

import test_physiology_adaptation as tpa  # noqa: E402 — the 15c board fixtures


def _set_task(tmp_path, **row):
    path = tmp_path / "PyAutoInsight" / "campaigns.yaml"
    data = yaml.safe_load(path.read_text())
    task = data["tasks"][0]
    for k, v in row.items():
        if v is None:
            task.pop(k, None)
        else:
            task[k] = v
    path.write_text(yaml.safe_dump(data))


@pytest.mark.parametrize("row, why", [
    ({"path": None}, "task has no path"),
    ({"path": "/etc/passwd"}, "is not inside the board's tasks/"),
    ({"path": "tasks/../campaigns.yaml"}, "is not inside the board's tasks/"),
    ({"path": "elsewhere/phase1.md"}, "is not inside the board's tasks/"),
    ({"path": "tasks/nocard.md"}, "does not match its id phase1"),
])
def test_an_untrusted_task_path_is_ineligible_and_its_card_unread(tmp_path, row, why):
    mind = tpa.boards(tmp_path)
    _set_task(tmp_path, **row)
    [rec] = pa.PROCESS.report(mind, tpa._brief_naming("hard"))
    assert not rec["eligible"] and why in rec["reason"], rec


def test_a_symlink_escaping_tasks_is_refused(tmp_path):
    mind = tpa.boards(tmp_path)
    outside = tmp_path / "outside.md"
    outside.write_text(tpa._card_text())
    link = tmp_path / "PyAutoInsight" / "tasks" / "phase1.md"
    link.unlink()
    link.symlink_to(outside)
    [rec] = pa.PROCESS.report(mind, tpa._brief_naming("hard"))
    assert not rec["eligible"] and "not inside the board's tasks/" in rec["reason"]


# --- 7. one campaign id on both boards -------------------------------------------------

def _collide(tmp_path):
    mind = tpa.boards(tmp_path)
    path = tmp_path / "PyAutoInsight" / "campaigns.yaml"
    data = yaml.safe_load(path.read_text())
    data["campaigns"].append(tpa._camp("tools"))
    data["tasks"].append(tpa._task("measure", "tools"))
    path.write_text(yaml.safe_dump(data))
    (tmp_path / "PyAutoInsight" / "tasks" / "measure.md").write_text(tpa._card_text())
    return mind


def test_an_id_on_both_boards_is_ambiguous_and_never_silently_pulse(tmp_path):
    mind = _collide(tmp_path)
    camps = pa.board(mind)
    assert "tools" not in camps and {"pulse:tools", "insight:tools"} <= set(camps)
    assert pa.ambiguous(camps, "tools") == ["pulse", "insight"]
    assert pa.PROCESS.candidates(mind, tpa._brief_naming("tools")) == []
    line = pa.PROCESS.digest_line(tpa._brief_naming("tools"), mind)
    assert "on both the pulse and insight boards; name it pulse:tools or insight:tools" in line
    errors = _brief.campaign_errors(tpa._brief_naming("tools"), mind)
    assert errors and "on both the pulse and insight boards" in errors[0]


def test_an_organ_qualified_id_picks_one_board(tmp_path):
    mind = _collide(tmp_path)
    brief = tpa._brief_naming("insight:tools")
    [rec] = pa.PROCESS.candidates(mind, brief)
    assert rec["organ"] == "insight" and rec["campaign"] == "insight:tools"
    assert _brief.record_block(brief, "", None, rec["campaign"]) == "adaptation"
    assert _brief.campaign_errors(brief, mind) == []
    # A qualified name for a unique id works too.
    [rec] = pa.PROCESS.candidates(mind, tpa._brief_naming("insight:hard"))
    assert rec["task"] == "phase1"


# --- 8. a wrongly typed card is incomplete, never a TypeError --------------------------

@pytest.mark.parametrize("mutate", [
    lambda c: c["compute"].update(partition=["gpu"]),
    lambda c: c.update(proposer={}),
    lambda c: c.update(routes=[{"a": 1}]),
    lambda c: c.update(compute=["packets"]),
])
def test_a_wrongly_typed_card_is_incomplete(tmp_path, mutate):
    card = yaml.safe_load(yaml.safe_dump(tpa.CARD))
    mutate(card)
    p = tmp_path / "t.md"
    p.write_text(tpa._card_text(card))
    state, why = pa.card_state(p)
    assert state == "incomplete" and why


def test_one_bad_card_does_not_break_an_unrelated_campaign(tmp_path):
    card = yaml.safe_load(yaml.safe_dump(tpa.CARD))
    card["proposer"] = {}
    mind = tpa.boards(tmp_path, insight_body=tpa._card_text(card))
    assert [r["task"] for r in pa.PROCESS.candidates(mind, tpa._brief_naming("tools", "hard"))] \
        == ["measure"]


# --- 6. campaign identity through planning and accounting -------------------------------

MIXED_PLAN = """\
- brief:
  - goals:
    - 1. x
  - review-minutes: 60
  - lanes: any local-dev
  - processes:
    - growth:
      - share: 70
      - tasks:
        - draft/feature/proj/t1.md
      - backlog: none
    - adaptation:
      - share: 30
      - campaigns:
        - c1
"""


def _survey(path: str, **kw) -> dict:
    return {"path": path, "repos": ["proj_lib"], "lane": "any", "consequence": "judge",
            "review_minutes": 3, "unattended": "ready", "autonomy": "supervised",
            "epic": None, "phase": float("inf"), "phase_declared": False, "themes": [],
            "witness": "", "priority": "normal", "blocked": False, "target": "proj_lib",
            "difficulty": "small", **kw}


def test_a_mixed_brief_plans_a_campaign_record_as_adaptations_named_pick():
    import _batch  # noqa: E402
    brief = _parse(MIXED_PLAN)
    camp = _survey("PyAutoInsight/steps/insight-c1-t.md", campaign="c1", eligible=True,
                   reason="", repos=["proj_out"])
    d = _batch.plan([_survey("draft/feature/proj/t1.md"), camp], session_lane="local-dev",
                    brief=brief, queue=[], contention={"growth": 0.0, "adaptation": 0.0})
    # An empty queue.md stops the backlog dip, never a named campaign; no
    # Witness is asked of it either.
    assert [m["path"] for m in d["members"]] == ["draft/feature/proj/t1.md",
                                                  "PyAutoInsight/steps/insight-c1-t.md"]
    pick = orch.pick_record(camp, brief)
    assert pick["process"] == "adaptation" and pick["campaign"] == "c1"
    assert orch.task_process(brief, {"picks": {"insight-c1-t": pick}}, "insight-c1-t") \
        == "adaptation"
    # Without the campaign the same file name would be Growth's.
    assert _brief.record_block(brief, "insight-c1-t.md") == "growth"
