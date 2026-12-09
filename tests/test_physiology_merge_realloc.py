"""Merge-cap reallocation (physiology-life p6c, PyAutoBrain#843).

Witness (3), in the 6b two-process harness: a green PR whose close-out is
refused only by its own process's merge cap waits (no session, no slot, no
refusal) while another process holds merge budget the allocator could move;
that wait counts as an own-ceiling `merges` refusal, so the allocator moves an
idle process's unspent merge budget, with one `reallocated` event, and the
close-out starts on the next tick under the larger cap. Every other close-out
refusal stays final. Fixture repos are fictional; nothing reaches GitHub.
"""

from __future__ import annotations

import test_orchestrator_digest as t  # noqa: E402 — FilesSpawner
import test_physiology_allocate as pa  # noqa: E402 — the 6b two-process harness
import _allocate  # noqa: E402
import _digest  # noqa: E402
import _events  # noqa: E402
import _merge_slots  # noqa: E402
import _orchestrator as orch  # noqa: E402

PR1 = "https://github.com/o/ra/pull/1"
PR2 = "https://github.com/o/rb/pull/2"


class Spawner(t.FilesSpawner):
    """Workers already finished: Homeostasis's g1 and g2 each opened a green
    glance PR; Growth's t1 opened none. Close-outs are recorded, never end."""

    def __init__(self, done=None):
        super().__init__(done=done or {"g1": PR1 + "\n", "g2": PR2 + "\n", "t1": ""},
                         proofs={})
        self.closeouts: list[tuple[str, str]] = []

    def spawn_closeout(self, task, pr_url, prompt_path, lease_dir, **_kw):
        self.closeouts.append((task, pr_url))
        return {"pid": 0, "agent_id": f"co{len(self.closeouts):06d}"}


class Agents:
    def state(self, agent_id):
        return "working"

    def session_of(self, agent_id):
        return agent_id


def _tick(brief, mind, home, sp, minutes):
    return orch.tick(brief, mind, home=home, now=pa._at(minutes), grace_s=0, spawner=sp,
                     agents=Agents(), health=lambda url: "HEALTHY", tokens=lambda sid: 0)


def test_witness_3_a_merge_capped_closeout_waits_and_takes_moved_budget(tmp_path):
    # merge-cap 3 at 70/30: Growth 2, Homeostasis 1.
    mind, brief, home = pa._shift(tmp_path, ["t1"], ["g1", "g2"], merge_cap=3)
    slot = orch.slot_dir(brief, home)
    sp = Spawner()
    r = _tick(brief, mind, home, sp, 0)
    assert sorted(s["task"] for s in r["spawned"]) == ["g1", "g2", "t1"], r
    # Tick 1 reaps the three workers. PR1's close-out takes Homeostasis's one
    # merge; PR2 is refused only by Homeostasis's own cap, so it waits.
    r = _tick(brief, mind, home, sp, 1)
    assert r["closeouts"]["started"] == [PR1]
    assert PR2 not in r["closeouts"]["refused"]
    c = orch.read_counters(slot)
    assert PR2 not in c["closeouts"]
    wait = c["merge_cap_waits"][PR2]
    assert (wait["task"], wait["process"]) == ("g2", "homeostasis")
    assert wait["why"].startswith("homeostasis merge-cap share 1 reached")
    # Growth is idle (no live worker, nothing startable): its two unspent
    # merges move to Homeostasis on the same tick, and no total is raised.
    assert r["reallocated"] == [{"from": "growth", "to": "homeostasis", "kind": "merges",
                                 "amount": 2, "n": 1, "at": "2026-11-04T09:01:00Z"}]
    eff = _allocate.effective(_allocate.ceilings(pa._parsed(brief),
                                                 _allocate.totals_of(pa._parsed(brief))),
                              c["reallocations"])
    assert eff["homeostasis"]["merges"] == 3 and eff["growth"]["merges"] == 0
    # Tick 2: the watcher publishes the moved cap and PR2's close-out starts.
    r = _tick(brief, mind, home, sp, 2)
    assert r["closeouts"]["started"] == [PR2]
    assert sp.closeouts == [("g1", PR1), ("g2", PR2)]
    c = orch.read_counters(slot)
    assert c["merge_cap_waits"] == {} and c["closeouts"][PR2]["state"] == "running"
    assert _merge_slots.state(slot)["process_caps"] == {"growth": 0, "homeostasis": 3}
    # The session takes its slot itself before the merge: there is room.
    assert _merge_slots.take(slot, PR1, _merge_slots.SESSION, "g1")[0]
    assert _merge_slots.take(slot, PR2, _merge_slots.SESSION, "g2")[0]
    r = _tick(brief, mind, home, sp, 3)
    assert "reallocated" not in r
    moves = [e for e in _events.read_events(slot) if e["kind"] == "reallocated"]
    assert len(moves) == 1
    assert (moves[0]["from"], moves[0]["to"], moves[0]["budget"], moves[0]["amount"]) == \
        ("growth", "homeostasis", "merges", 2)


def test_without_budget_to_move_the_merge_cap_refusal_is_final(tmp_path):
    # merge-cap 5 at 70/20: Growth 3, Homeostasis 1 (10% is no process's);
    # 10 sessions, so Homeostasis's share (2) starts both g1 and g2.
    # Growth's t1 has taken all three of its merges in-turn, so nothing can
    # move to Homeostasis: PR2, refused by Homeostasis's own cap while the
    # shift's cap has room, is final at once.
    mind, brief, home = pa._shift(tmp_path, ["t1"], ["g1", "g2"], shares=(70, 20),
                                  merge_cap=5, sessions=10)
    slot = orch.slot_dir(brief, home)
    sp = Spawner()
    _tick(brief, mind, home, sp, 0)
    _merge_slots.publish(slot, 5, False, process_caps={"growth": 3, "homeostasis": 1},
                         task_process={"t1": "growth", "g1": "homeostasis",
                                       "g2": "homeostasis"})
    for n in (7, 8, 9):
        assert _merge_slots.take(slot, f"https://github.com/o/rc/pull/{n}",
                                 _merge_slots.SESSION, "t1")[0]
    r = _tick(brief, mind, home, sp, 1)
    assert r["closeouts"]["started"] == [PR1]
    c = orch.read_counters(slot)
    assert c["closeouts"][PR2]["state"] == "refused"
    assert c["closeouts"][PR2]["why"].startswith("homeostasis merge-cap share 1 reached")
    assert c["merge_cap_waits"] == {}
    assert "reallocated" not in r


def test_only_the_process_cap_waits_a_shift_cap_refusal_stays_final(tmp_path):
    # merge-cap 1 at 70/30: Growth 1, Homeostasis 0. PR1 waits on
    # Homeostasis's own cap of 0 while Growth holds 1; once Growth's one merge
    # moves, PR1 takes it and PR2 meets the shift's own cap: final.
    mind, brief, home = pa._shift(tmp_path, ["t1"], ["g1", "g2"], merge_cap=1)
    slot = orch.slot_dir(brief, home)
    sp = Spawner()
    _tick(brief, mind, home, sp, 0)
    r = _tick(brief, mind, home, sp, 1)
    c = orch.read_counters(slot)
    assert sorted(c["merge_cap_waits"]) == [PR1, PR2]
    assert r["reallocated"][0]["kind"] == "merges" and r["reallocated"][0]["amount"] == 1
    r = _tick(brief, mind, home, sp, 2)
    assert r["closeouts"]["started"] == [PR1]
    c = orch.read_counters(slot)
    assert c["closeouts"][PR2]["state"] == "refused"
    assert c["closeouts"][PR2]["why"].startswith("merge-cap 1 reached")
    assert c["merge_cap_waits"] == {}


def test_the_digest_says_a_merge_capped_pr_is_waiting():
    counters = {"merge_cap_waits": {PR2: {"task": "g2", "process": "homeostasis",
                                          "why": "x", "since": "2026-11-04T09:01:00Z"}}}
    line = _digest.merge_cap_wait_state(PR2, counters)
    assert line.startswith("waiting: homeostasis's merge-cap share is used")
    assert "your /prm" in line


def test_a_single_process_shift_never_waits_on_a_merge_cap(tmp_path):
    # The 4b close-out fixtures: merge-cap 1, one process. The second PR is
    # refused for the cap, final, exactly as before.
    import test_orchestrator_closeout as tc
    mind, brief, home, sp = tc._shift(tmp_path, cap=1)
    tc._tick(brief, mind, home, sp, 1)
    c = orch.read_counters(orch.slot_dir(brief, home))
    assert c.get("merge_cap_waits") == {}
    assert "reallocations" not in c
    assert _merge_slots.process_capped("homeostasis merge-cap share 1 reached")
    assert not _merge_slots.process_capped("merge-cap 1 reached this shift")
