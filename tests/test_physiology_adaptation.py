"""Adaptation (experiment orchestrator) goes live (autonomous-orchestrators, phase 15c).

`agents/physiology/process_adaptation.py` reads the Pulse and Insight campaign
boards (`campaigns.yaml`) and each task's card. A campaign task is eligible
when its campaign is `active`, the task is `ready` and its card is complete.
`report` lists every task of the campaigns a brief's `adaptation:` block
names, `candidates` the eligible ones, and `digest_line` says who resumes each.

Fixture boards are minimal PyAutoPulse / PyAutoInsight checkouts beside a
fixture Mind (the tenant firewall: organ names only, fictional campaigns).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

import _shift_fixtures  # noqa: F401 — puts the batch conductor on sys.path
import _brief  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import _physiology  # noqa: E402
import process_adaptation as pa  # noqa: E402

ADAPT = pa.PROCESS

CARD = {"hypothesis": "Setting A reaches the truth faster than setting B.",
        "protocol": "Compare wall time at equal accuracy; thresholds frozen here.",
        "stop": "Setting A or B is named, or the human parks it.",
        "compute": {"packets": 1, "partition": "gpu", "cpu-hours": 0, "gpu-hours": 4},
        "proposer": "samplers-faculty", "routes": ["insight", "cortex"]}


def _card_text(card=CARD) -> str:
    return "```yaml\n" + yaml.safe_dump({"card": card}) + "```\n\n# Task\n\nBody.\n"


def _board(root: Path, campaigns: list[dict], tasks: list[dict], bodies: dict) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / ".git").mkdir(exist_ok=True)
    (root / "tasks").mkdir(exist_ok=True)
    for name, body in bodies.items():
        (root / "tasks" / f"{name}.md").write_text(body)
    (root / "campaigns.yaml").write_text(yaml.safe_dump(
        {"version": 1, "campaigns": campaigns, "tasks": tasks}))
    return root


def _camp(cid, status="active"):
    return {"id": cid, "title": cid, "status": status, "updated": "2026-12-20", "next": "n",
            "project": f"proj_{cid}"}   # the producer repo (phase 15d)


def _task(tid, campaign, status="ready"):
    return {"id": tid, "campaign": campaign, "title": tid, "status": status,
            "updated": "2026-12-20", "next": "n", "path": f"tasks/{tid}.md"}


def boards(tmp_path: Path, insight_status="active", insight_task="ready",
           insight_body=None) -> Path:
    """A Mind with Pulse and Insight boards beside it. Pulse: `tools` (active,
    a carded ready task) and `old` (superseded). Insight: `hard` (status and
    task as given) and `plain` (active, a ready task with no card)."""
    _board(tmp_path / "PyAutoPulse", [_camp("tools"), _camp("old", "superseded")],
           [_task("measure", "tools"), _task("stale", "old")],
           {"measure": _card_text(), "stale": _card_text()})
    _board(tmp_path / "PyAutoInsight", [_camp("hard", insight_status), _camp("plain")],
           [_task("phase1", "hard", insight_task), _task("nocard", "plain")],
           {"phase1": insight_body if insight_body is not None else _card_text(),
            "nocard": "# No card\n\nBody.\n"})
    mind = tmp_path / "PyAutoMind"
    mind.mkdir(exist_ok=True)
    return mind


def _brief_naming(*campaigns: str, growth: bool = False) -> dict:
    text = "- brief:\n  - goals:\n    - 1. x\n  - processes:\n"
    if growth:
        text += ("    - growth:\n      - share: 70\n      - tasks:\n"
                 "        - draft/feature/pyautobrain/t1.md\n      - backlog: none\n")
    text += "    - adaptation:\n      - share: 30\n      - campaigns:\n"
    text += "".join(f"        - {c}\n" for c in campaigns)
    return _brief.parse(text)["brief"]


# --- the registry ---------------------------------------------------------------

def test_the_registry_says_adaptation_is_live():
    entry = _physiology.PROCESSES["adaptation"]
    assert entry["status"] == "live"
    assert entry["sources"] == ("pulse", "insight")
    assert entry["code"] == "agents/physiology/process_adaptation.py"
    assert entry["executor"] == "campaign" and entry["merge_tiers"] == ()
    assert "adaptation" in _brief.LIVE_PROCESSES
    assert ADAPT.label() == "Adaptation (experiment orchestrator)"
    assert ADAPT.sources() == ("pulse", "insight") and ADAPT.merge_tiers() == ()


def test_the_module_is_self_code():
    rel = "agents/physiology/process_adaptation.py"
    assert any(rel.startswith(p) for p in _brief.SELF_PATHS["PyAutoBrain"])
    assert (BRAIN / rel).is_file()


# --- the card ---------------------------------------------------------------------

def test_a_complete_card_is_complete(tmp_path):
    p = tmp_path / "t.md"
    p.write_text(_card_text())
    assert pa.card_state(p) == ("complete", "")


@pytest.mark.parametrize("body, state", [
    ("# Task\n\nBody.\n", "missing"),
    ("# Task\n\n```yaml\ncard: {}\n```\n", "missing"),        # after the heading
    ("```yaml\nother: 1\n```\n# Task\n", "missing"),
    ("```yaml\ncard:\n  hypothesis: x\n```\n# Task\n", "incomplete"),
    ("```yaml\ncard: [1\n```\n# Task\n", "incomplete"),
    ("```yaml\ncard:\n  hypothesis: x\n", "incomplete"),       # unclosed
])
def test_a_card_missing_or_incomplete(tmp_path, body, state):
    p = tmp_path / "t.md"
    p.write_text(body)
    assert pa.card_state(p)[0] == state


@pytest.mark.parametrize("mutate, why", [
    (lambda c: c.update(stop="  "), "card stop is not nonempty text"),
    (lambda c: c["compute"].pop("gpu-hours"), "card compute lacks exactly"),
    (lambda c: c.pop("proposer"), "card lacks proposer"),
    (lambda c: c.update(routes=[]), "card routes"),
    (lambda c: c.update(colour="red"), "card has unknown field(s) colour"),
])
def test_each_card_shape_rule_names_its_fault(tmp_path, mutate, why):
    card = yaml.safe_load(yaml.safe_dump(CARD))
    mutate(card)
    p = tmp_path / "t.md"
    p.write_text(_card_text(card))
    state, got = pa.card_state(p)
    assert state == "incomplete" and got.startswith(why), got


# --- eligibility ----------------------------------------------------------------------

def test_an_eligible_campaign_is_a_candidate(tmp_path):
    mind = boards(tmp_path)
    got = ADAPT.candidates(mind, _brief_naming("tools", "hard"))
    assert [(r["organ"], r["campaign"], r["task"]) for r in got] == [
        ("pulse", "tools", "measure"), ("insight", "hard", "phase1")]
    rec = got[1]
    assert rec["path"] == "PyAutoInsight/tasks/phase1.md"
    assert rec["campaign_status"] == "active" and rec["task_status"] == "ready"
    assert rec["card"] == "complete" and rec["eligible"] and rec["reason"] == ""


def test_a_campaign_without_a_card_is_reported_never_picked(tmp_path):
    mind = boards(tmp_path)
    brief = _brief_naming("plain")
    assert ADAPT.candidates(mind, brief) == []
    [rec] = ADAPT.report(mind, brief)
    assert rec["card"] == "missing" and not rec["eligible"] and rec["reason"] == "card missing"


def test_an_incomplete_card_is_not_eligible(tmp_path):
    body = _card_text().replace("  proposer: samplers-faculty\n", "")
    mind = boards(tmp_path, insight_body=body)
    [rec] = ADAPT.report(mind, _brief_naming("hard"))
    assert rec["card"] == "incomplete" and not rec["eligible"]
    assert rec["reason"] == "card incomplete (card lacks proposer)"


@pytest.mark.parametrize("status", ["running", "complete", "parked", "blocked"])
def test_a_task_not_ready_is_not_eligible(tmp_path, status):
    mind = boards(tmp_path, insight_task=status)
    [rec] = ADAPT.report(mind, _brief_naming("hard"))
    assert not rec["eligible"] and rec["reason"] == f"task status {status}, not ready"
    assert ADAPT.candidates(mind, _brief_naming("hard")) == []


@pytest.mark.parametrize("status", sorted(pa.EXCLUDED))
def test_each_excluded_campaign_status_carries_its_reason(tmp_path, status):
    mind = boards(tmp_path, insight_status=status)
    [rec] = ADAPT.report(mind, _brief_naming("hard"))
    assert not rec["eligible"] and rec["reason"] == pa.EXCLUDED[status]
    assert ADAPT.candidates(mind, _brief_naming("hard")) == []


def test_the_parked_statuses_are_excluded():
    assert {"awaiting-compute-go", "awaiting-ruling", "parked", "blocked", "complete",
            "superseded", "needs-decision"} <= set(pa.EXCLUDED)


def test_an_unnamed_campaign_is_not_a_candidate(tmp_path):
    mind = boards(tmp_path)
    got = ADAPT.candidates(mind, _brief_naming("hard"))
    assert [r["campaign"] for r in got] == ["hard"]          # `tools` is eligible, unnamed
    assert all(r["campaign"] == "hard" for r in ADAPT.report(mind, _brief_naming("hard")))
    # A brief without an adaptation block names none.
    plain = _brief.parse("- brief:\n  - goals:\n    - 1. x\n  - backlog: none\n")["brief"]
    assert ADAPT.candidates(mind, plain) == [] and ADAPT.digest_line(plain, mind) == ""


def test_a_named_campaign_on_no_board_adds_nothing(tmp_path):
    mind = boards(tmp_path)
    assert ADAPT.report(mind, _brief_naming("nowhere")) == []


def test_roots_override_the_boards_beside_the_mind(tmp_path):
    boards(tmp_path / "a")
    mind = tmp_path / "elsewhere" / "PyAutoMind"
    mind.mkdir(parents=True)
    brief = _brief_naming("tools")
    assert ADAPT.candidates(mind, brief) == []
    roots = {"pulse": tmp_path / "a" / "PyAutoPulse"}
    assert [r["task"] for r in ADAPT.candidates(mind, brief, roots=roots)] == ["measure"]


def test_campaign_reason_names_why_a_campaign_has_nothing_to_run(tmp_path):
    camps = pa.board(boards(tmp_path))
    assert pa.campaign_reason(camps["tools"]) == ""
    assert pa.campaign_reason(camps["old"]) == "campaign superseded"
    assert pa.campaign_reason(camps["plain"]) == "nocard: card missing"


# --- the digest line ------------------------------------------------------------------

@pytest.mark.parametrize("status, task, state", [
    ("active", "ready", ("phase1 ready; runs; the human's /prm merge of the results PR "
                         "resumes the next step")),
    ("awaiting-compute-go", "ready", "awaiting-compute-go; resumes on the human's /go <packet>"),
    ("awaiting-ruling", "ready", "awaiting-ruling; resumes on the human's ruling"),
    ("superseded", "ready", "not eligible: campaign superseded"),
    ("active", "complete", "not eligible: no ready task"),
])
def test_the_digest_line_names_who_resumes(tmp_path, status, task, state):
    mind = boards(tmp_path, insight_status=status, insight_task=task)
    assert ADAPT.digest_line(_brief_naming("hard"), mind) == \
        f"Adaptation: hard (insight) — {state}"


def test_the_digest_line_is_one_line_per_named_campaign(tmp_path):
    mind = boards(tmp_path)
    lines = ADAPT.digest_line(_brief_naming("tools", "plain", "nowhere"), mind).splitlines()
    assert lines == [
        ("Adaptation: tools (pulse) — measure ready; runs; the human's /prm merge of the "
         "results PR resumes the next step"),
        "Adaptation: plain (insight) — not eligible: nocard: card missing",
        "Adaptation: nowhere — not on the Pulse or Insight board"]


def test_a_packet_on_the_campaign_row_is_named(tmp_path):
    mind = boards(tmp_path, insight_status="awaiting-compute-go")
    path = tmp_path / "PyAutoInsight" / "campaigns.yaml"
    data = yaml.safe_load(path.read_text())
    data["campaigns"][0]["packet"] = "pk-7"
    path.write_text(yaml.safe_dump(data))
    assert ADAPT.digest_line(_brief_naming("hard"), mind).endswith("/go pk-7")


# --- a mixed brief: the planner's view ----------------------------------------------

def test_a_mixed_brief_routes_candidates_to_adaptation_and_mind_tasks_to_growth(tmp_path):
    mind = boards(tmp_path)
    brief = _brief_naming("hard", growth=True)
    cands = ADAPT.candidates(mind, brief)
    unnamed = [r for r in pa.board(mind)["tools"]["tasks"]]
    mind_task = {"path": "draft/feature/pyautobrain/t9.md", "themes": [], "lane": "any"}
    kept, rejected, _ = _brief.scope(cands + unnamed + [mind_task], brief)
    assert [r["task"] for r in kept if r.get("campaign")] == ["phase1"]
    assert ("PyAutoPulse/tasks/measure.md", _brief.CAMPAIGN_UNNAMED_REASON) in rejected
    # The unnamed Mind task is Growth's, whose `backlog: none` keeps it out.
    assert ("draft/feature/pyautobrain/t9.md", "outside the brief (backlog: none)") in rejected
    assert _brief.record_block(brief, "t9.md") == "growth"
    assert _brief.pick_reason(cands[0], brief) == "named campaign"


def test_adaptation_block_gets_no_unattended_merges_and_growth_keeps_its_split():
    """Adaptation's registry grants no merge tier: its share of `merge-cap:`
    is 0, and Growth's split is what it would be beside any other block."""
    import _allocate
    text = ("- brief:\n  - merge-cap: 5\n  - processes:\n    - growth:\n      - share: 70\n"
            "    - adaptation:\n      - share: 30\n      - campaigns:\n        - c1\n")
    brief = _brief.parse(text)["brief"]
    ceil = _allocate.ceilings(brief, _allocate.totals_of(brief))
    assert ceil["adaptation"]["merges"] == 0
    assert ceil["growth"]["merges"] == _allocate.split(5, {"growth": 70, "adaptation": 30})["growth"]
