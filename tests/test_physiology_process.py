"""The process key and the process contract (epic physiology-life, phase 3).

A shift runs as one process: Growth (dev orchestrator) or Homeostasis
(maintenance orchestrator). The brief may say so on a `process:` line; without
one the process is derived as phase 1 ruled. The watcher tags every event, the
counters and the digest with it. The contract modules in `agents/physiology/`
answer for each process by delegating to the code that decides today.

A tag only: these tests hold the tags and the contracts; every existing
`tests/test_orchestrator_*.py` suite still passes unchanged.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

import test_orchestrator_dispatch as d  # noqa: E402 — the fake-shift fixtures
from test_orchestrator_dispatch import orch  # noqa: E402
import _brief  # noqa: E402
import _digest  # noqa: E402
import _events  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import _physiology  # noqa: E402
import process_adaptation  # noqa: E402
import process_growth  # noqa: E402
import process_homeostasis  # noqa: E402

GROWTH = "Growth (dev orchestrator)"
HOMEOSTASIS = "Homeostasis (maintenance orchestrator)"

MAINTENANCE_BLOCK = """\
  - maintenance:
    - sources: census, hygiene
    - cap: glance 2, judge 1
    - tiers: glance, judge
"""


def _brief_of(body: str) -> dict:
    return _brief.parse("- dispatched: 2026-11-04T08:30Z\n- brief:\n" + body)["brief"]


DEV = _brief_of("  - goals:\n    - 1. ship the queue\n  - backlog: none\n")
MAINT = _brief_of("  - goals:\n    - 1. maintenance: board findings\n" + MAINTENANCE_BLOCK)


# --- the key ---------------------------------------------------------------------

def test_without_a_process_line_the_shape_decides():
    assert _brief.process_of(DEV) == "growth"
    assert _brief.process_of(MAINT) == "homeostasis"
    assert _brief.process_label(DEV) == GROWTH
    assert _brief.process_label(MAINT) == HOMEOSTASIS
    assert _brief.process_errors(DEV) == _brief.process_errors(MAINT) == []


def test_a_matching_process_line_is_read_and_accepted():
    dev = _brief_of("  - process: growth   # a tag\n  - goals:\n    - 1. x\n")
    maint = _brief_of("  - process: Homeostasis\n  - goals:\n    - 1. maintenance: x\n"
                      + MAINTENANCE_BLOCK)
    assert _brief.process_of(dev) == "growth" and _brief.process_errors(dev) == []
    assert _brief.process_of(maint) == "homeostasis" and _brief.process_errors(maint) == []


@pytest.mark.parametrize("body, fault", [
    ("  - process: homeostasis\n  - goals:\n    - 1. x\n",
     "homeostasis but the brief has no `maintenance:` block"),
    ("  - process: growth\n  - goals:\n    - 1. maintenance: x\n" + MAINTENANCE_BLOCK,
     "growth but the brief has a `maintenance:` block"),
    ("  - process: metabolism\n  - goals:\n    - 1. x\n", "metabolism — not live yet"),
    ("  - process: remodelling\n  - goals:\n    - 1. x\n", "remodelling — Remodelling (architecture orchestrator) runs only as a block"),
    ("  - process: digestion\n  - goals:\n    - 1. x\n", "digestion — the watcher cannot run it"),
    ("  - process: reflection\n  - goals:\n    - 1. x\n", "reflection — Reflection (knowledge review orchestrator) runs only as a block"),
    ("  - process: adaptation\n  - goals:\n    - 1. x\n",
     "adaptation — Adaptation (experiment orchestrator) runs only as a block under processes:"),
    ("  - process: life\n  - goals:\n    - 1. x\n", "life — not a process"),
    ("  - process: testing\n  - goals:\n    - 1. x\n", "testing — not a process"),
])
def test_a_wrong_process_line_is_a_brief_error(body, fault):
    errors = _brief.process_errors(_brief_of(body))
    assert len(errors) == 1 and fault in errors[0]
    assert errors[0].startswith("brief.process: ")


def test_an_unknown_process_line_still_tags_by_the_shape():
    """A watcher ticking a brief `check` would refuse still tags it sanely."""
    assert _brief.process_of(_brief_of("  - process: testing\n  - goals:\n    - 1. x\n")) \
        == "growth"
    # Adaptation runs only as a block: a bare line tags by the shape, as before.
    assert _brief.process_of(_brief_of("  - process: adaptation\n  - goals:\n    - 1. x\n")) \
        == "growth"


def test_the_live_processes_come_from_the_registry():
    assert _physiology.LIVE_PROCESSES == ("growth", "homeostasis", "adaptation", "remodelling",
                                          "digestion", "reflection")
    assert _brief.LIVE_PROCESSES is _physiology.LIVE_PROCESSES


def test_no_brief_may_name_a_process_the_watcher_cannot_run():
    """Digestion is live in a chat and a cloud shift. Accepting its block would launch a
    shift that silently does nothing with its share."""
    assert set(_brief.NO_RUNNER) <= set(_physiology.LIVE_PROCESSES)
    line = _brief_of("  - process: digestion\n  - goals:\n    - 1. x\n")
    assert _brief.process_of(line) == "growth"
    assert "the watcher cannot run it" in _brief.process_errors(line)[0]


def test_check_refuses_a_contradicting_process_line(tmp_path):
    mind, brief, _home = d._shift(tmp_path, extra="  - process: homeostasis\n")
    res = _brief.check(brief, mind)
    assert any(e.startswith("brief.process: homeostasis") for e in res["errors"])


# --- the tags --------------------------------------------------------------------

def test_a_tick_tags_every_event_and_the_counters(tmp_path):
    mind, brief, home = d._shift(tmp_path, names=("t1", "t2"))
    d._tick(brief, mind, home, d.NOW, d.FakeClaude())
    slot = orch.slot_dir(brief, home)
    events = _events.read_events(slot)
    assert events, "the fake shift wrote no events"
    assert {e.get("process") for e in events} == {"growth"}
    assert {e["v"] for e in events} == {1}          # an optional field of schema 1
    assert orch.read_counters(slot)["process"] == "growth"


def test_a_homeostasis_brief_tags_homeostasis(tmp_path):
    mind, brief, home = d._shift(tmp_path)
    text = brief.read_text().replace("    - 1. sandbox shift\n",
                                     "    - 1. maintenance: board findings\n")
    brief.write_text(text + MAINTENANCE_BLOCK)
    info = orch._event_info(brief, tmp_path)
    assert info["process"] == "homeostasis"


def test_events_without_a_process_in_info_carry_none(tmp_path):
    slot = tmp_path / "2026-11-04-am"
    slot.mkdir()
    new = _events.record_tick(slot, d.NOW, {"action": "ticked"}, {}, info={})
    assert new and all("process" not in e for e in new)


def test_the_digest_names_its_process_first():
    for brief, label in ((DEV, GROWTH), (MAINT, HOMEOSTASIS)):
        text = _digest.build(brief, Path("/nonexistent-slot"), {}, health=lambda *a, **k: {})
        lines = text.splitlines()
        assert lines[0] == _digest.DIGEST_HEADING
        assert lines[2] == f"Process: {label}."


# --- the contract ----------------------------------------------------------------

@pytest.mark.parametrize("mod", [process_growth, process_homeostasis, process_adaptation])
def test_each_contract_agrees_with_the_registry(mod):
    p = mod.PROCESS
    entry = _physiology.PROCESSES[p.NAME]
    assert p.label() == entry["label"]
    assert p.merge_tiers() == entry["merge_tiers"]
    assert set(p.merge_tiers()) <= {"notify", "glance"}   # judge never merges unattended
    assert p.executor() == entry["executor"] == (
        "campaign" if p.NAME == "adaptation" else "pr-worker")
    assert p.sources() == entry["sources"]
    assert entry["code"] == f"agents/physiology/{mod.__name__}.py"


def test_exactly_one_contract_owns_each_brief():
    for brief, owner in ((DEV, "growth"), (MAINT, "homeostasis")):
        owners = [m.PROCESS.NAME for m in (process_growth, process_homeostasis,
                                            process_adaptation)
                  if m.PROCESS.owns(brief)]
        assert owners == [owner]


def test_homeostasis_sources_are_the_maintenance_brief_sources():
    assert process_homeostasis.PROCESS.sources() == _brief.MAINTENANCE_SOURCES


def test_digest_lines_delegate_to_the_existing_code():
    assert process_growth.PROCESS.digest_line(DEV) == ""
    assert process_homeostasis.PROCESS.digest_line(MAINT) == _brief.maintenance_line(MAINT)


def test_candidates_and_admits_delegate(monkeypatch, tmp_path):
    import _batch
    calls = []
    monkeypatch.setattr(_batch, "survey", lambda mind: calls.append(("survey", mind)) or [
        {"path": "draft/feature/x/a.md"}])
    monkeypatch.setattr(_batch, "maintenance_tasks",
                        lambda brief, mind: calls.append(("maint", mind)) or [{"path": "m"}])
    assert process_growth.PROCESS.candidates(tmp_path, DEV) == [{"path": "draft/feature/x/a.md"}]
    assert process_homeostasis.PROCESS.candidates(tmp_path, MAINT) == [{"path": "m"}]
    assert [c[0] for c in calls] == ["survey", "maint"]
    records = [{"path": "draft/feature/x/a.md"}]
    assert process_growth.PROCESS.admits(records, DEV) == _brief.scope(records, DEV)


# --- the new briefs say it -------------------------------------------------------

def test_status_label_prefers_the_process_line():
    import _status
    rec = "# Batch\n- brief:\n  - process: homeostasis\n  - goals:\n    - 1. x\n"
    assert _status.process_label(rec) == HOMEOSTASIS
    rec = "# Batch\n- brief:\n  - process: metabolism\n  - goals:\n    - 1. x\n"
    assert _status.process_label(rec) == GROWTH


# --- the tag never costs a line its text ----------------------------------------

def _long_event(**extra) -> dict:
    return {"v": 1, "seq": 1, "at": "2026-11-04T08:30:00Z", "slot": "2026-11-04-am",
            "kind": "spawned", "key": "k", "needs_you": False, "line": "x" * 300, **extra}


def test_the_tag_is_outside_the_trim_budget():
    """An event near the cap encodes its line exactly as it did untagged; the
    record stays under RECORD_MAX, and the tag is dropped only when it alone
    would cross the cap."""
    import json
    for pad in range(560, 760, 7):
        bare = _events._encode(_long_event(url="u" * 120, pr="p" * 120, task="t" * pad))
        tagged_e = _long_event(url="u" * 120, pr="p" * 120, task="t" * pad,
                               process="homeostasis")
        tagged = _events._encode(tagged_e)
        # The tag never pushes a record past the cap (one the untrimmable
        # extras already push past it stays as it was, untagged).
        assert len(tagged) == len(bare) or len(tagged) <= _events.RECORD_MAX
        a, b = json.loads(bare), json.loads(tagged)
        assert a["line"] == b["line"]
        assert b.get("process") in (None, "homeostasis")
        assert {k: v for k, v in b.items() if k != "process"} == a
    small = json.loads(_events._encode(_long_event(process="growth")))
    assert small["process"] == "growth"
