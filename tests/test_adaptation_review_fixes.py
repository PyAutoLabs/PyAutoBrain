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
