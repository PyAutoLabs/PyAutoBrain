"""One loop, per-process budgets and the allocator (physiology-life phase 6b).

A brief with several process blocks runs them in one watcher loop. Each
process has its own token, session and merge ceiling from its one `share:`
(largest-remainder rounding, tokens net of the attention sub-budget), checked
beside the shift-wide caps; `max-workers` stays shift-wide. The allocator
(`agents/physiology/_allocate.py`) moves an idle process's whole unspent
remainder to a process its own ceiling refused this tick, never raising a
total. A single-process brief's ceilings are its totals and the allocator
never acts.

Fixture repos are organ repos, and the one library repo comes from the body
map (the tenant firewall); fictional prompts only.
"""

from __future__ import annotations

import datetime as _dt
import json
import time
from pathlib import Path

import pytest

import _shift_fixtures as sf
import test_orchestrator_dispatch as d  # noqa: E402 — the fake `claude`
from _shift_fixtures import _batch  # noqa: E402
import _allocate  # noqa: E402 — on sys.path once the batch conductor is
import _brief  # noqa: E402
import _digest  # noqa: E402
import _events  # noqa: E402
import _merge_slots  # noqa: E402
import _orchestrator as orch  # noqa: E402

#: A library repo from the body map (never typed: the tenant firewall).
LIB = max(r for r in _batch.LIBRARY_REPOS if not _batch.self_organ_why({"target": r}))

DRAFT = """\
# {name}

Type: feature
Target: {target}
Repos:
- {target}
Difficulty: small
Autonomy: supervised
Priority: normal
Status: formalised
Consequence: glance
Witness: a unit test
Review-minutes: 3
Unattended: ready
Lane: local-dev
{source}
Body.
"""

HEAD = """\
# Batch 2026-11-04 am
- dispatched: 2026-11-04T08:30Z
- review-at: 2026-11-04T11:30Z
- brief:
  - goals:
    - 1. sandbox shift
    - 2. maintenance: board findings
  - processes:
"""
GROWTH = """\
    - growth:
      - share: {share}
      - tasks:
{tasks}
      - backlog: none
"""
HOMEOSTASIS = """\
    - homeostasis:
      - share: {share}
      - tasks:
{tasks}
      - backlog: scoped
      - scoped:
        - sources: maintenance
      - maintenance:
        - sources: census, hygiene
        - cap: glance 2, judge 1
"""
TAIL = """\
  - review-minutes: 200
  - lanes: any local-dev
  - merge-cap: {merge_cap}
  - token-budget: {budget}
  - max-workers: {workers}
  - max-sessions: {sessions}
  - attention: off
  - sandbox: yes
"""


def _lines(names, indent=8):
    return "\n".join(" " * indent + f"- draft/feature/pyautobrain/{n}.md" for n in names)


def _shift(tmp_path, growth, homeostasis, *, shares=(70, 30), lib=(), budget=100000,
           workers=8, sessions=8, merge_cap=3, homeostasis_first=False):
    """(mind, brief path, home) for a two-process shift naming `growth` and
    `homeostasis` tasks; the tasks in `lib` target the one library repo,
    the rest PyAutoBrain (no library). Homeostasis's are generated prompts."""
    mind = tmp_path / "mind"
    folder = mind / "draft" / "feature" / "pyautobrain"
    folder.mkdir(parents=True)
    for n in [*growth, *homeostasis]:
        source = "Source-key: census:ws_a/scripts/s1.py\n" if n in homeostasis else ""
        (folder / f"{n}.md").write_text(DRAFT.format(
            name=n, target=LIB if n in lib else "PyAutoBrain", source=source))
    g = GROWTH.format(share=shares[0], tasks=_lines(growth))
    h = HOMEOSTASIS.format(share=shares[1], tasks=_lines(homeostasis))
    text = HEAD + (h + g if homeostasis_first else g + h) + TAIL.format(
        merge_cap=merge_cap, budget=budget, workers=workers, sessions=sessions)
    brief = tmp_path / "shift.md"
    brief.write_text(text)
    return mind, brief, tmp_path / "home"


def _at(minutes):
    return sf.NOW + _dt.timedelta(minutes=minutes)


def _wait_exit(slot: Path, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if all(not orch._alive(int(lease["pid"])) for lease in orch.leases(slot).values()):
            return
        time.sleep(0.05)
    raise AssertionError("fake workers did not exit")


def _fake_tick(brief, mind, home, minutes):
    return orch.tick(brief, mind, home=home, now=_at(minutes), grace_s=0,
                     spawner=orch.FakeSpawner(seconds=0.05))


def _parsed(brief: Path) -> dict:
    return _brief.parse(brief.read_text())["brief"]


# --- ceilings ----------------------------------------------------------------------

def test_largest_remainder_rounding_sums_exactly_to_the_shares_part():
    assert _allocate.split(8, {"growth": 70, "homeostasis": 30}) == {"growth": 6, "homeostasis": 2}
    # Ties go by brief order.
    assert _allocate.split(3, {"growth": 50, "homeostasis": 50}) == {"growth": 2, "homeostasis": 1}
    assert _allocate.split(3, {"homeostasis": 50, "growth": 50}) == {"homeostasis": 2, "growth": 1}
    # Shares under 100 are carved out: the ceilings sum to their part only.
    assert _allocate.split(10, {"growth": 40, "homeostasis": 25}) == {"growth": 4, "homeostasis": 2}
    assert _allocate.split(None, {"growth": 70, "homeostasis": 30}) == \
        {"growth": None, "homeostasis": None}
    for total in range(0, 40):
        got = _allocate.split(total, {"growth": 70, "homeostasis": 30})
        assert sum(got.values()) == total


def test_ceilings_take_tokens_net_of_the_attention_sub_budget(tmp_path):
    _mind, brief, _home = _shift(tmp_path, ["t1"], ["g1"])
    text = brief.read_text().replace("  - attention: off\n",
                                     "  - attention: on\n  - attention-tokens: 10000\n")
    b = _brief.parse(text)["brief"]
    totals = _allocate.totals_of(b)
    assert totals == {"tokens": 90000, "sessions": 8, "merges": 3}
    assert _allocate.ceilings(b, totals) == {
        "growth": {"tokens": 63000, "sessions": 6, "merges": 2},
        "homeostasis": {"tokens": 27000, "sessions": 2, "merges": 1}}


def test_a_single_process_briefs_ceilings_are_its_totals():
    dev = _brief.parse(d.BRIEF.format(tasks="    - draft/feature/pyautobrain/t1.md",
                                      budget=5000, extra=""))["brief"]
    totals = _allocate.totals_of(dev)
    assert totals["tokens"] == 5000          # gross: the shift-wide check's own figure
    assert _allocate.ceilings(dev, totals) == {"growth": totals}


def test_brief_check_warns_when_a_share_rounds_to_zero_sessions(tmp_path):
    mind, brief, _home = _shift(tmp_path, ["t1"], ["g1"], shares=(95, 5), sessions=4)
    res = _brief.check(brief, mind)
    assert res["ok"], res["errors"]
    assert any(w.startswith("brief.processes.homeostasis.share: rounds to 0 of max-sessions 4")
               for w in res["warnings"]), res["warnings"]
    mind2, brief2, _ = _shift(tmp_path / "b", ["t1"], ["g1"])
    assert not any("rounds to 0" in w for w in _brief.check(brief2, mind2)["warnings"])


# --- the allocator -----------------------------------------------------------------

CEIL = {"growth": {"tokens": 700, "sessions": 6, "merges": 2},
        "homeostasis": {"tokens": 300, "sessions": 2, "merges": 1}}


def test_an_idle_process_moves_its_whole_unspent_remainder():
    used = {"growth": {"sessions": 6}, "homeostasis": {"sessions": 1, "tokens": 120}}
    moves = _allocate.allocate(CEIL, used, ["homeostasis"], {"growth": {"sessions"}})
    assert moves == [{"from": "homeostasis", "to": "growth", "kind": "sessions", "amount": 1}]
    # Only the budget the receiver was refused on moves: tokens stay put.
    moves = _allocate.allocate(CEIL, used, ["homeostasis"], {"growth": {"sessions", "tokens"}})
    assert moves == [{"from": "homeostasis", "to": "growth", "kind": "tokens", "amount": 180},
                     {"from": "homeostasis", "to": "growth", "kind": "sessions", "amount": 1}]


@pytest.mark.parametrize("idle,refused,used", [
    ([], {"growth": {"sessions"}}, {}),                                  # nobody idle
    (["homeostasis"], {}, {}),                                           # nobody refused
    (["homeostasis"], {"growth": {"sessions"}}, {"homeostasis": {"sessions": 2}}),  # all spent
    (["growth", "homeostasis"], {"growth": {"sessions"}}, {}),           # the receiver is idle
])
def test_nothing_moves_without_an_idle_donor_a_refusal_or_a_remainder(idle, refused, used):
    assert _allocate.allocate(CEIL, used, idle, refused) == []


def test_the_same_rule_runs_both_ways_and_never_raises_a_total():
    moves = [{"from": "homeostasis", "to": "growth", "kind": "sessions", "amount": 1}]
    eff = _allocate.effective(CEIL, moves)
    assert eff["growth"]["sessions"] == 7 and eff["homeostasis"]["sessions"] == 1
    # Later Homeostasis gains work and its own (smaller) share refuses it,
    # while Growth is idle with one session unspent: it moves back.
    back = _allocate.allocate(eff, {"growth": {"sessions": 6}, "homeostasis": {"sessions": 1}},
                              ["growth"], {"homeostasis": {"sessions"}})
    assert back == [{"from": "growth", "to": "homeostasis", "kind": "sessions", "amount": 1}]
    after = _allocate.effective(CEIL, moves + back)
    for kind in _allocate.KINDS:
        assert sum(c[kind] for c in after.values()) == sum(c[kind] for c in CEIL.values())
    din, dout = _allocate.moved(moves + back, "growth")
    assert din["sessions"] == 1 and dout["sessions"] == 1


def test_could_receive_reads_any_other_process_remainder():
    used = {"growth": {"sessions": 6}, "homeostasis": {"sessions": 2}}
    assert not _allocate.could_receive(CEIL, used, "growth", "sessions")
    assert _allocate.could_receive(CEIL, {"growth": {"sessions": 6}}, "growth", "sessions")


# --- merge slots --------------------------------------------------------------------

PR1, PR2, PR3 = (f"https://github.com/example-org/PyAutoBrain/pull/{n}" for n in (1, 2, 3))


def test_merge_slots_refuse_a_task_whose_process_is_at_its_own_cap(tmp_path):
    _merge_slots.publish(tmp_path, 3, False, process_caps={"growth": 2, "homeostasis": 1},
                         task_process={"t1": "growth", "g1": "homeostasis",
                                       "g2": "homeostasis"})
    assert _merge_slots.take(tmp_path, PR1, _merge_slots.SESSION, "g1")[0]
    ok, why = _merge_slots.room(tmp_path, PR2, "g2")
    assert not ok and why.startswith("homeostasis merge-cap share 1 reached")
    ok, why = _merge_slots.take(tmp_path, PR2, _merge_slots.SESSION, "g2")
    assert not ok and "homeostasis merge-cap share 1" in why
    assert _merge_slots.room(tmp_path, PR3, "t1")[0]
    assert not _merge_slots.room(tmp_path, PR3, "t1", pending=1, pending_process=2)[0]


def test_merge_slots_without_process_fields_judge_as_before(tmp_path):
    _merge_slots.publish(tmp_path, 1, False)
    data = _merge_slots.state(tmp_path)
    assert "process_caps" not in data and "task_process" not in data
    assert _merge_slots.take(tmp_path, PR1, _merge_slots.SESSION, "g1")[0]
    assert _merge_slots.take(tmp_path, PR2, _merge_slots.SESSION, "g2")[1] == \
        "merge-cap 1 reached this shift — left for your /prm"


# --- contention order and early close ------------------------------------------------

def test_below_share_is_committed_tokens_over_the_ceiling_else_sessions():
    used = {"growth": {"tokens": 350, "sessions": 3}, "homeostasis": {"tokens": 60, "sessions": 2}}
    assert _allocate_order(used, True) == ["homeostasis", "growth"]       # 0.2 < 0.5
    assert _allocate_order(used, False) == ["growth", "homeostasis"]      # 0.5 < 1.0
    zero = {**CEIL, "homeostasis": {**CEIL["homeostasis"], "sessions": 0}}
    assert orch.below_share(zero, {}, False)["homeostasis"] == float("inf")


def _allocate_order(used, has_budget):
    m = orch.below_share(CEIL, used, has_budget)
    return sorted(m, key=lambda p: (m[p], list(CEIL).index(p)))


def test_a_named_task_wins_its_library_over_the_other_process(tmp_path):
    # Homeostasis's block comes first, so brief order alone would favour its
    # backlog dip on the library; Growth's named task wins it (ruling 3).
    mind, brief, home = _shift(tmp_path, ["t1"], [], lib={"t1", "g9"},
                               homeostasis_first=True)
    folder = mind / "draft" / "feature" / LIB         # a draft on a self organ is never dipped
    folder.mkdir(parents=True)
    (folder / "g9.md").write_text(DRAFT.format(
        name="g9", target=LIB, source="Source-key: census:ws_a/scripts/s9.py\n"))
    brief.write_text(brief.read_text().replace(
        "      - tasks:\n\n", "      - tasks:\n"))
    r = _fake_tick(brief, mind, home, 0)
    assert r["action"] == "ticked", r
    assert [s["task"] for s in r["spawned"]] == ["t1"]
    c = orch.read_counters(slot := orch.slot_dir(brief, home))
    assert "g9" not in c["picks"] and set(orch.leases(slot)) == {"t1"}


def _lib_rec(name, **extra):
    return {"path": f"draft/feature/{LIB}/{name}.md", "repos": [LIB], **extra}


def test_contention_order_named_first_then_furthest_below_share():
    brief = _parsed_text(["t1"], ["g1"])
    pool = [_lib_rec("g1", source_key="k"), _lib_rec("t1"), _lib_rec("t2"),
            {"path": "draft/feature/pyautobrain/x.md", "repos": ["PyAutoBrain"]},
            _lib_rec("g2", source_key="k")]
    named = {"t1.md", "g1.md"}
    # Both named want the library: Growth is further below its share.
    got = _batch.contention_order(pool, brief, named, {"growth": 0.1, "homeostasis": 0.5})
    assert [Path(r["path"]).stem for r in got] == ["t1", "g1", "t2", "x", "g2"]
    # Homeostasis further below: its named g1 first, then the unnamed by share.
    got = _batch.contention_order(pool, brief, named, {"growth": 0.5, "homeostasis": 0.1})
    assert [Path(r["path"]).stem for r in got] == ["g1", "t1", "g2", "t2", "x"]
    # No contention map (a single-process shift): the order is untouched.
    assert _batch.plan([], brief=brief)["members"] == []


def _parsed_text(growth, homeostasis):
    g = GROWTH.format(share=70, tasks=_lines(growth))
    h = HOMEOSTASIS.format(share=30, tasks=_lines(homeostasis))
    return _brief.parse(HEAD + g + h + TAIL.format(merge_cap=3, budget=1000, workers=8,
                                                   sessions=8))["brief"]


def test_early_close_waits_while_the_allocator_could_still_move(tmp_path):
    slot = tmp_path / "slot"
    (slot / "leases").mkdir(parents=True)
    counters = {"sessions": 1, "outcomes": {}}
    assert not orch.early_close_ready(slot, counters,
                                      {"action": "ticked", "reallocatable": True})
    assert orch.early_close_ready(slot, counters, {"action": "ticked"})


# --- witness (1): one loop, both processes, budgets held ------------------------------

def test_witness_1_two_processes_run_in_one_loop_within_their_shares(tmp_path):
    growth, homeo = ["t1", "t2", "t3", "t4"], ["g1", "g2"]
    mind, brief, home = _shift(tmp_path, growth, homeo, lib={"t1", "g1"}, workers=8,
                               sessions=5)
    slot = orch.slot_dir(brief, home)
    r = _fake_tick(brief, mind, home, 0)
    assert r["action"] == "ticked", r
    started = [s["task"] for s in r["spawned"]]
    # Both processes start in the one tick; the library goes to one task.
    assert {"t1", "g2"} <= set(started) and "g1" not in started
    seen_live = []
    for minute in range(1, 12):
        live = orch.leases(slot)
        libs = [t for t in live if t in ("t1", "g1")]
        assert len(libs) <= 1, live              # never two workers on the library
        seen_live.append(sorted(live))
        _wait_exit(slot)
        _fake_tick(brief, mind, home, minute)
    c = orch.read_counters(slot)
    base = _allocate.ceilings(_parsed(brief), _allocate.totals_of(_parsed(brief)))
    assert base == {"growth": {"tokens": 70000, "sessions": 4, "merges": 2},
                    "homeostasis": {"tokens": 30000, "sessions": 1, "merges": 1}}
    eff = _allocate.effective(base, c.get("reallocations") or [])
    used = orch.process_used(_parsed(brief), c)
    for p in base:
        for kind in ("tokens", "sessions", "merges"):
            assert used[p][kind] <= eff[p][kind], (p, kind, used, eff)
    # Homeostasis's share is one session, spent on g2; g1 lost the library
    # to Growth's t1 and never started.
    assert c["picks"]["g2"]["process"] == "homeostasis"
    assert "g1" not in c["picks"]
    assert sum(used[p]["sessions"] for p in used) == c["sessions"] <= 5
    # Merge slots: each process's own cap is published beside the shift's.
    data = _merge_slots.state(slot)
    assert data["cap"] == 3 and data["process_caps"] == {"growth": 2, "homeostasis": 1}
    assert data["task_process"]["g2"] == "homeostasis" and data["task_process"]["t1"] == "growth"
    assert c["processes"]["growth"]["ceiling"] == base["growth"]


def test_witness_1_a_process_token_share_refuses_a_spawn(tmp_path):
    # Real spawner over a fake `claude`: each worker reserves its process's
    # even share of its token ceiling, so a third Homeostasis worker would
    # pass its 30% while the shift's whole budget still has room.
    mind, brief, home = _shift(tmp_path, ["t1"], ["g1", "g2"], budget=1000, sessions=8,
                               merge_cap=0)
    slot = orch.slot_dir(brief, home)
    claude = d.FakeClaude()
    r = orch.tick(brief, mind, home=home, now=_at(0), grace_s=0,
                  spawner=orch.RealSpawner(brief, "auto", run=claude),
                  agents=orch.AgentsView([]), tokens=lambda s: 0, token_reserve=200)
    assert [s["task"] for s in r["spawned"]] == ["t1", "g1"]
    why = {x["task"]: x["why"] for x in r["refused"]}["g2"]
    assert why == "homeostasis token share 300: 200 committed + 200 reserved per worker"
    c = orch.read_counters(slot)
    used = orch.process_used(_parsed(brief), c)
    assert used["homeostasis"]["tokens"] == 200 <= 300 and used["growth"]["tokens"] == 200
    # Growth is not idle (a live worker): nothing moves, and g2 stays
    # startable while Growth holds budget that could move to it.
    assert "reallocated" not in r and r.get("reallocatable") and "g2" in r["startable"]


# --- witness (2): the allocator moves an idle share ------------------------------------

def test_witness_2_an_idle_homeostasis_share_moves_to_growth(tmp_path):
    growth = [f"t{i}" for i in range(1, 8)]          # seven Growth tasks
    mind, brief, home = _shift(tmp_path, growth, ["g1"], sessions=8, workers=8)
    slot = orch.slot_dir(brief, home)
    r = _fake_tick(brief, mind, home, 0)
    # Growth's share of 8 sessions is 6, Homeostasis's 2: t7 is refused by
    # Growth's own share while Homeostasis is busy with g1.
    assert sorted(s["task"] for s in r["spawned"]) == sorted(growth[:6] + ["g1"])
    assert {x["task"]: x["why"] for x in r["refused"]}["t7"] == \
        "growth max-sessions share 6 reached"
    assert "t7" in r["startable"] and r["reallocatable"] and "reallocated" not in r
    _wait_exit(slot)
    # Next tick: g1 is done, so Homeostasis has no live worker and nothing
    # startable. Its unspent session moves to Growth, which starts t7.
    r = _fake_tick(brief, mind, home, 1)
    assert r["reallocated"] == [{"from": "homeostasis", "to": "growth", "kind": "sessions",
                                 "amount": 1, "n": 1, "at": "2026-11-04T09:01:00Z"}]
    assert [s["task"] for s in r["spawned"]] == ["t7"]
    c = orch.read_counters(slot)
    assert c["sessions"] == 8                                   # no total raised
    assert c["processes"]["growth"]["moved_in"]["sessions"] == 1
    assert c["processes"]["homeostasis"]["moved_out"]["sessions"] == 1
    eff = _allocate.effective(_allocate.ceilings(
        _parsed(brief), _allocate.totals_of(_parsed(brief))), c["reallocations"])
    assert eff == {"growth": {"tokens": 70000, "sessions": 7, "merges": 2},
                   "homeostasis": {"tokens": 30000, "sessions": 1, "merges": 1}}
    _wait_exit(slot)
    for minute in (2, 3):
        r = _fake_tick(brief, mind, home, minute)
        assert "reallocated" not in r
        _wait_exit(slot)
    events = [e for e in _events.read_events(slot) if e["kind"] == "reallocated"]
    assert len(events) == 1
    e = events[0]
    assert (e["from"], e["to"], e["budget"], e["amount"]) == ("homeostasis", "growth",
                                                             "sessions", 1)
    assert "process" not in e                                   # a shift-wide event
    text = _digest.build(_parsed(brief), slot, orch.read_counters(slot),
                         health=lambda *a, **k: {})
    rows = [ln for ln in text.splitlines() if ln.startswith("- reallocated #")]
    assert rows == ["- reallocated #1: 1 sessions from homeostasis (idle) at "
                    "2026-11-04T09:01:00Z — no total raised"]
    assert "- ceilings: tokens 70000, sessions 7 (share 6), merges 2 — spent: sessions 7, " \
           "tokens 0, merges 0" in text.splitlines()
