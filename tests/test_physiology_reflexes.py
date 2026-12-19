"""Autonomic (master orchestrator)'s reflexes, report only (epic physiology-life, phase 4).

Each reflex is a deterministic check with a set point. Reflexes 2 to 8 run in
the event deriver on every tick and write one `anomaly` event per episode;
reflex 1 (the watcher's silence) is read from outside, by `batch watch`. None
of them acts: no pick, cap, merge, park or close decision changes, and no
anomaly needs the human (no shift-issue comment).
"""

from __future__ import annotations

import datetime as _dt
import json
import subprocess
import sys
from pathlib import Path

import pytest

import test_orchestrator_dispatch as d  # noqa: E402 — the fake-shift fixtures
from test_orchestrator_dispatch import orch  # noqa: E402
import _digest  # noqa: E402
import _events  # noqa: E402
import _watch  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import _reflexes  # noqa: E402

NOW = _dt.datetime(2026, 11, 4, 9, 0, tzinfo=_dt.timezone.utc)
INFO = {"review_at": "2026-11-04T11:30Z", "token_budget": "1000000"}
CLASSIFY = {"refusal_class": _digest.refusal_class,
            "shift_wide": lambda cls: bool(_digest.SHIFT_WIDE_RE.match(cls))}


def _at(minutes: float) -> _dt.datetime:
    return NOW + _dt.timedelta(minutes=minutes)


def _fire(result, counters=None, *, state=None, minutes=0, slot=None, info=INFO):
    return _reflexes.tick_anomalies(result, counters or {}, info,
                                    state if state is not None else {}, _at(minutes),
                                    slot=slot, **CLASSIFY)


def _names(found) -> list[str]:
    return [a["reflex"] for a in found]


CLEAN = {"action": "ticked", "live": ["t1"], "spawned": [], "refused": [], "reaped": [],
         "tokens": 1000, "sessions": {"used": 1, "max": 4}}


def test_a_clean_tick_fires_nothing():
    assert _fire(CLEAN, {"tokens": 1000}) == []


def test_every_reflex_is_named_with_a_set_point():
    assert list(_reflexes.REFLEXES) == list(_reflexes.SET_POINTS)
    assert len(_reflexes.REFLEXES) == 8


# --- reflex 2: no live worker while budget and time remain ----------------------------

IDLE = {**CLEAN, "live": [], "refused": [{"task": "t2", "why": "spawn failed: boom"}]}


def test_idle_with_room_fires_with_its_evidence():
    (a,) = _fire(IDLE)
    assert a["reflex"] == "idle-with-room" and a["subject"] == "shift"
    assert "no worker live with 2h30m and 999000 of 1000000 tokens left" in a["line"]
    assert a["evidence"]["skipped"] == ["t2"] and a["line"].endswith("Report only.")


def test_idle_with_room_counts_what_this_shift_could_run():
    counters = {"backlog_gates": {"lane_absent": ["draft/x/a.md"],
                                  "witness_absent": ["draft/x/w.md"],
                                  "origin": {"draft/x/o.md": "claimed elsewhere"},
                                  "named": {"draft/x/b.md": "witness absent",
                                            "draft/x/c.md": orch.NAMED_NO_DRAFT}},
                "prm_waits": {"p": "green, awaits /prm"}}
    (a,) = _fire({**IDLE, "refused": [], "startable": ["s"]}, counters)
    # A done task has no draft, and backlog drafts the plan never admits are
    # not candidates: a healthy shift has them all the time.
    assert a["evidence"]["skipped"] == ["s", "p", "b"]


def test_a_healthy_shift_waiting_on_ci_is_not_idle():
    counters = {"backlog_gates": {"lane_absent": ["draft/x/a.md"],
                                  "witness_absent": ["draft/x/w.md"]}}
    assert _fire({**IDLE, "refused": []}, counters) == []


@pytest.mark.parametrize("change", [
    {"live": ["t1"]},                                                   # a worker runs
    {"refused": []},                                                    # nothing waits
    {"sessions": {"used": 4, "max": 4}},                                # sessions spent
    {"refused": [{"task": "t2", "why": "max-sessions 4 reached"}]},     # sessions spent
    {"refused": [{"task": "t2", "why": "token-budget 9 spent (10)"}]},  # tokens spent
    {"tokens": 1000000},                                                # tokens spent
    {"paused": True},
    {"action": "shadow"},
])
def test_idle_with_room_is_silent_without_room_or_candidates(change):
    assert _fire({**IDLE, **change}) == []


def test_idle_with_room_is_silent_near_review_at_and_without_a_live_list():
    assert _fire(IDLE, minutes=130) == []             # 20 min left: under the set point
    assert _fire({k: v for k, v in IDLE.items() if k != "live"}) == []


def test_one_idle_episode_is_one_event(tmp_path):
    slot = tmp_path / "2026-11-04-am"
    slot.mkdir()
    for m in (0, 1, 2):
        _events.record_tick(slot, _at(m), IDLE, {}, info=INFO)
    _events.record_tick(slot, _at(3), CLEAN, {}, info=INFO)
    _events.record_tick(slot, _at(4), IDLE, {}, info=INFO)
    got = [e for e in _events.read_events(slot) if e["kind"] == "anomaly"]
    assert [e["since"] for e in got] == ["2026-11-04T09:00:00Z", "2026-11-04T09:04:00Z"]
    assert all(not e["needs_you"] and e["reflex"] == "idle-with-room" for e in got)
    assert all(e["key"].startswith("anomaly:idle-with-room:shift:") for e in got)
    assert json.loads(got[0]["evidence"])["skipped"] == ["t2"]


# --- reflex 3: the same refusal, tick after tick --------------------------------------

def test_a_refusal_repeating_past_the_set_point_fires_once():
    state = {}
    held = {**CLEAN, "refused": [{"task": "t2", "why": "its stopped session has not ended"}]}
    n = _reflexes.SET_POINTS["refusal-repeats"]["ticks"]
    fired = [_fire(held, state=state, minutes=m) for m in range(n)]
    assert all(f == [] for f in fired[:-1])
    (a,) = fired[-1]
    assert a["reflex"] == "refusal-repeats" and a["subject"] == "t2"
    assert a["since"] == "2026-11-04T09:00:00Z"
    _fire(CLEAN, state=state, minutes=n)              # the streak breaks
    assert _fire(held, state=state, minutes=n + 1) == []


@pytest.mark.parametrize("why", ["max-workers 1 reached", "max-sessions 4 reached",
                                 "token-budget 9 spent (10)",
                                 "example-lib held by t1 while its worker runs"])
def test_a_cap_or_a_live_workers_hold_is_never_a_repeat(why):
    state = {}
    busy = {**CLEAN, "refused": [{"task": "t2", "why": why}]}
    assert not any(_fire(busy, state=state, minutes=m) for m in range(60))


# --- reflex 4: a worker blocked on a prompt -----------------------------------------

def test_a_blocked_worker_fires_past_the_set_point_and_once():
    state = {}
    since = "2026-11-04T09:00:00Z"
    assert _fire({**CLEAN, "blocked": {"t1": since}}, state=state, minutes=4) == []
    (a,) = _fire({**CLEAN, "blocked": {"t1": since}}, state=state, minutes=5)
    assert (a["reflex"], a["subject"], a["since"]) == ("worker-blocked", "t1", since)
    assert _fire({**CLEAN, "blocked": {"t1": since}}, state=state, minutes=6) == []
    parked = {**CLEAN, "reaped": [{"task": "t1", "event": "parked",
                                    "why": f"blocked since {since}"}]}
    assert _fire(parked, state=state, minutes=15) == []          # already reported


def test_a_park_never_reported_before_fires_the_blocked_reflex():
    parked = {**CLEAN, "reaped": [{"task": "t1", "event": "parked",
                                    "why": "blocked since 2026-11-04T08:45:00Z"}]}
    (a,) = _fire(parked)
    assert a["reflex"] == "worker-blocked" and "15 min" in a["line"]


@pytest.mark.usefixtures("shift_held_open")
def test_the_tick_hands_the_blocked_fact_over_and_the_event_follows(tmp_path):
    mind, brief, home = d._shift(tmp_path)
    slot = orch.slot_dir(brief, home)
    claude = d.FakeClaude()
    d._tick(brief, mind, home, d.NOW, claude)
    blocked = lambda: d._agents({"t1": "blocked"}, slot)  # noqa: E731
    r = d._tick(brief, mind, home, d.NOW + _dt.timedelta(minutes=1), claude, agents=blocked())
    since = orch.leases(slot)["t1"]["stalled_since"]
    assert r["blocked"] == {"t1": since}
    r = d._tick(brief, mind, home, d.NOW + _dt.timedelta(minutes=7), claude, agents=blocked())
    assert r["reaped"] == [] and r["spawned"] == []      # nothing acted on it
    got = [e for e in _events.read_events(slot) if e["kind"] == "anomaly"]
    assert [(e["reflex"], e["subject"]) for e in got] == [("worker-blocked", "t1")]
    assert r["tokens"] == 0 and r["sessions"]["used"] == 1


# --- reflex 5: the Mind checkout -----------------------------------------------------

def test_a_dirty_checkout_fires_on_the_second_bad_read():
    state = {}
    fact = {"at": "2026-11-04T09:00:00Z", "dirty": 2, "behind": 0}
    assert _fire({**CLEAN, "mind_checkout": fact}, state=state) == []
    assert _fire(CLEAN, state=state, minutes=1) == []          # no read this tick
    (a,) = _fire({**CLEAN, "mind_checkout": {**fact, "at": "x"}}, state=state, minutes=5)
    assert a["reflex"] == "mind-checkout" and "2 uncommitted changes" in a["line"]
    assert a["since"] == "2026-11-04T09:00:00Z"


def test_a_clean_checkout_behind_its_origin_is_a_healthy_shift():
    # The Mind writer pushes the shift's ledger commits; nobody pulls mid-shift.
    state = {}
    for m in (0, 5, 10):
        assert _fire({**CLEAN, "mind_checkout": {"dirty": 0, "behind": 60}},
                     state=state, minutes=m) == []


def test_an_unreadable_checkout_fires():
    state = {}
    bad = {**CLEAN, "mind_checkout": {"at": "2026-11-04T09:00:00Z", "error": "locked"}}
    _fire(bad, state=state)
    (a,) = _fire(bad, state=state, minutes=5)
    assert "cannot be read (locked)" in a["line"]


def test_a_failed_fetch_fires_once_per_failure_run():
    state = {}
    bad = {"origin_fetch": {"at": "2026-11-04T08:50:00Z", "ok": False, "error": "no net"}}
    (a,) = _fire(CLEAN, bad, state=state)
    assert (a["subject"], a["since"]) == ("fetch", "2026-11-04T08:50:00Z")
    (b,) = _fire(CLEAN, {"origin_fetch": {**bad["origin_fetch"], "at": "later"}},
                 state=state, minutes=10)
    assert _reflexes.key_of(a) == _reflexes.key_of(b)           # one episode, one key


def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_the_tick_reads_the_checkout_at_most_every_five_minutes(tmp_path):
    origin, mind = tmp_path / "origin", tmp_path / "mind"
    origin.mkdir()
    _git("init", "-q", "-b", "main", cwd=origin)
    _git("-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty",
         "-m", "one", cwd=origin)
    _git("clone", "-q", str(origin), str(mind), cwd=tmp_path)
    (mind / "f.md").write_text("x")
    _git("add", "f.md", cwd=mind)
    counters: dict = {}
    fact = orch.mind_checkout_read(mind, counters, NOW)
    assert fact == {"at": "2026-11-04T09:00:00Z", "dirty": 1, "behind": 0}
    assert orch.mind_checkout_read(mind, counters, _at(4)) is None
    assert orch.mind_checkout_read(mind, counters, _at(5))["dirty"] == 1
    assert orch.mind_checkout_read(tmp_path / "not-git", {}, NOW) is None
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")
    orch.mind_checkout_read(mind, {}, NOW, run=run)
    assert all(argv[:2] == ["git", "--no-optional-locks"] for argv in calls)


# --- reflex 6: ledger ops ---------------------------------------------------------

def test_a_set_aside_op_and_an_old_pending_op_fire(tmp_path):
    slot = tmp_path / "slot"
    (slot / "ledger").mkdir(parents=True)
    op = slot / "ledger" / "0001-row.json"
    op.write_text("{}")
    import os
    old = (_at(-31)).timestamp()
    os.utime(op, (old, old))
    result = {**CLEAN, "ledger": {"set_aside": [{"file": "0002.json", "op": "row",
                                                 "path": "active.md", "why": "conflict"}]}}
    found = _fire(result, slot=slot)
    assert _names(found) == ["ledger-stuck", "ledger-stuck"]
    assert {a["subject"] for a in found} == {"0002.json", "0001-row.json"}
    os.utime(op, (_at(-5).timestamp(),) * 2)
    assert _names(_fire({**CLEAN}, slot=slot)) == []


# --- reflex 7: the early close with tasks still held ---------------------------------

def test_an_early_close_with_holds_fires():
    (a,) = _fire({"action": "ticked", "live": [], "early_close_holds": ["t2", "t3"]})
    assert a["reflex"] == "early-close-held" and "2 tasks still held (t2, t3)" in a["line"]


def test_early_close_holds_count_only_what_could_be_stuck():
    # t1: a lease park with no question; t2: a refusal on the closing tick;
    # t3: an answered park never restarted. t4 waits on its open question,
    # t5 on an answer deferred to its own shift, t6 was shelved by the human.
    counters = {"parked": ["t1"], "inshift_pending": {"t3": {}}, "done": ["t4"],
                "outcomes": {"t4": {"questions": ["q"]}},
                "backlog_gates": {"answered_deferred": {"draft/x/t5.md": "next shift"},
                                  "parked": {"draft/x/t6.md": "question Q2 dropped by the "
                                             "human: task shelved"}}}
    result = {"refused": [{"task": "t2", "why": "max-sessions 2 reached"}]}
    assert orch.early_close_holds(counters, result) == ["t1", "t2", "t3"]
    assert _reflexes.recorded_holds(counters, result) == ["t1", "t2", "t3"]


def test_a_park_whose_question_landed_is_the_humans():
    # t1: a stalled worker's lease park, for which the watcher filed a
    # `blocked` entry; t2: a lease park whose outcome names its question.
    counters = {"parked": ["t1", "t2"], "outcomes": {"t2": {"questions": ["q"]}},
                "inbox": [{"task": "t1", "issue": "https://x/1", "kind": "blocked"}],
                "pending_redispatch": []}
    assert orch.early_close_holds(counters, {}) == []
    assert _reflexes.recorded_holds(counters, {}) == []
    counters["pending_redispatch"] = ["t3"]
    counters["parked"].append("t3")            # a re-dispatch pending is not a hold
    assert orch.early_close_holds(counters, {}) == []


def test_a_park_whose_question_could_not_be_filed_could_be_stuck():
    # Filing failed (no shift issue on the lease): the human's inbox never got
    # it, for a lease park (t1) or a finished task's open question (t2); t3's
    # question was filed after all.
    unfiled = [{"task": t, "kind": "question", "why": "no shift issue on its lease"}
               for t in ("t1", "t2", "t3")]
    counters = {"parked": ["t1"], "done": ["t2", "t3"], "inbox_unfiled": unfiled,
                "outcomes": {"t2": {"questions": ["q"]}, "t3": {"questions": ["q"]}},
                "inbox": [{"task": "t3", "issue": "https://x/3", "kind": "question"}]}
    assert orch.early_close_holds(counters, {}) == ["t1", "t2"]
    assert _reflexes.recorded_holds(counters, {}) == ["t1", "t2"]


#: The hold shapes of the two shifts of 2026-12-18 that closed early, from
#: their slots' final counters: every held task was the human's (two parks on
#: open questions in the am, one in the pm, one task shelved in both).
SHELVED = {"draft/docs/autolens_workspace/markdown_regeneration_sigma_min.md":
           "question Q2 dropped by the human: task shelved (reopen it, name it in a "
           "brief, or /add it)"}
SHIFT_2026_12_18_AM = {
    "parked": [], "inshift_pending": {}, "pending_redispatch": [], "abandoned": [],
    "done": ["sparse_inversion_ignores_profile_subtracted_image",
             "ep_moments_uniform_scale_outer_window",
             "jax_enable_x64_env_ignored_and_fp32_leg_runs_fp64"],
    "outcomes": {
        "sparse_inversion_ignores_profile_subtracted_image":
            {"issues": [], "merged": ["https://github.com/PyAutoLabs/PyAutoArray/pull/1"],
             "prs": ["https://github.com/PyAutoLabs/PyAutoArray/pull/1"]},
        "ep_moments_uniform_scale_outer_window":
            {"issues": ["https://github.com/PyAutoLabs/PyAutoFit/issues/1878#issuecomment-7836719609"],
             "merged": [], "prs": [],
             "questions": ["https://github.com/PyAutoLabs/PyAutoFit/issues/1878#issuecomment-7836719609"]},
        "jax_enable_x64_env_ignored_and_fp32_leg_runs_fp64":
            {"issues": ["https://github.com/PyAutoLabs/PyAutoFit/issues/1879"], "merged": [],
             "prs": [], "questions": ["https://github.com/PyAutoLabs/PyAutoFit/issues/1879"]}},
    "backlog_gates": {"answered_deferred": {}, "parked": SHELVED}}
SHIFT_2026_12_18_PM = {
    "parked": [], "inshift_pending": {}, "pending_redispatch": [], "abandoned": [],
    "done": ["ep_moments_uniform_scale_outer_window",
             "adaptive_rectangular_meshes_repeat_the_adapt_ima_s3_rectangular_vs_delaunay_comparison_table"],
    "outcomes": {
        "ep_moments_uniform_scale_outer_window":
            {"issues": [], "merged": [], "prs": ["https://github.com/PyAutoLabs/PyAutoFit/pull/1882"]},
        "adaptive_rectangular_meshes_repeat_the_adapt_ima_s3_rectangular_vs_delaunay_comparison_table":
            {"issues": ["https://github.com/PyAutoLabs/PyAutoArray/issues/725#issuecomment-7843623690"],
             "merged": [], "prs": [],
             "questions": ["https://github.com/PyAutoLabs/PyAutoArray/issues/725#issuecomment-7843623690"]}},
    "inbox": [{"asked": "2026-12-18T14:39Z", "kind": "question",
               "issue": "https://github.com/PyAutoLabs/PyAutoArray/issues/725#issuecomment-7843623690",
               "task": "adaptive_rectangular_meshes_repeat_the_adapt_ima_s3_rectangular_vs_delaunay_comparison_table"}],
    "backlog_gates": {"answered_deferred": {}, "parked": SHELVED}}


@pytest.mark.parametrize("counters", [SHIFT_2026_12_18_AM, SHIFT_2026_12_18_PM],
                         ids=["2026-12-18-am", "2026-12-18-pm"])
def test_the_2026_12_18_early_closes_held_only_the_humans_tasks(counters):
    closing = {"action": "ticked", "live": [], "refused": []}
    held = orch.early_close_holds(counters, closing)
    assert held == [] and _reflexes.recorded_holds(counters, closing) == []
    assert _fire({**closing, "early_close_holds": held}, counters) == []


@pytest.mark.parametrize("counters", [SHIFT_2026_12_18_AM, SHIFT_2026_12_18_PM],
                         ids=["2026-12-18-am", "2026-12-18-pm"])
def test_a_stuck_hold_beside_the_humans_still_fires(counters):
    # A lease park whose question could not be filed, and a refusal on the
    # closing tick: either could be stuck, so the look before the close runs.
    counters = {**counters, "parked": ["lease_park_no_question"],
                "inbox_unfiled": [{"task": "lease_park_no_question", "kind": "blocked",
                                   "why": "no shift issue on its lease"}]}
    closing = {"action": "ticked", "live": [],
               "refused": [{"task": "refused_on_close", "why": "max-sessions 2 reached"}]}
    held = orch.early_close_holds(counters, closing)
    assert held == ["lease_park_no_question", "refused_on_close"]
    assert _reflexes.recorded_holds(counters, closing) == held
    (a,) = _fire({**closing, "early_close_holds": held}, counters)
    assert a["reflex"] == "early-close-held"
    assert "2 tasks still held (lease_park_no_question, refused_on_close)" in a["line"]


# --- reflex 8: token burn --------------------------------------------------------

def test_a_worker_far_past_its_reservation_fires_once_per_session():
    counters = {"usage": {"w1": {"kind": "worker", "task": "t1", "total": 900000,
                                 "reserve": 300000},
                          "w2": {"kind": "worker", "task": "t2", "total": 500000,
                                 "reserve": 300000},
                          "c1": {"kind": "closeout", "total": 9000000, "reserve": 1}}}
    (a,) = _fire(CLEAN, counters)
    assert a["reflex"] == "token-burn" and "3.0× its 300000 reservation" in a["line"]


# --- reflex 1: the watcher's silence, from outside -----------------------------------

def _slot_with_tick(tmp_path, at: str) -> Path:
    slot = tmp_path / "slot"
    slot.mkdir(exist_ok=True)
    (slot / "tick.log").write_text(json.dumps({"at": at, "action": "ticked"}) + "\n")
    return slot


def test_watcher_silence_fires_only_while_the_window_is_open(tmp_path):
    slot = _slot_with_tick(tmp_path, "2026-11-04T09:00:00Z")
    review = _at(150)
    assert _reflexes.watcher_silence(slot, _at(4), review) is None
    a = _reflexes.watcher_silence(slot, _at(12), review)
    assert a["reflex"] == "watcher-silent" and "no watcher tick for 12 min" in a["line"]
    assert _reflexes.watcher_silence(slot, _at(151), review) is None    # window over
    assert _reflexes.watcher_silence(slot, _at(12), review, start=_at(20)) is None
    (slot / "tick.lock").write_text(json.dumps({"pid": 1, "at": "2026-11-04T09:08:00Z"}))
    assert _reflexes.watcher_silence(slot, _at(12), review) is None     # a tick runs
    (slot / "tick.lock").write_text(json.dumps({"pid": 1, "at": "2026-11-04T08:00:00Z"}))
    assert _reflexes.watcher_silence(slot, _at(12), review) is not None  # a stale lock
    (slot / "STOP").write_text("")
    assert _reflexes.watcher_silence(slot, _at(12), review) is None     # /stop
    (slot / "STOP").unlink()
    (slot / "digest.posted").write_text("x")
    assert _reflexes.watcher_silence(slot, _at(12), review) is None
    assert _reflexes.watcher_silence(tmp_path / "none", _at(12), review) is None


def test_a_recent_event_counts_as_a_sign_of_life(tmp_path):
    slot = _slot_with_tick(tmp_path, "2026-11-04T09:00:00Z")
    (slot / "events.jsonl").write_text(json.dumps({"seq": 1, "at": "2026-11-04T09:10:00Z"})
                                       + "\n")
    assert _reflexes.watcher_silence(slot, _at(12), _at(150)) is None


RECORD = """\
# Batch 2026-11-04 am
- dispatched: 2026-11-04T08:30Z
- review-at: 2026-11-04T11:30Z
- brief:
  - goals:
    - 1. sandbox shift
  - tasks:
    - draft/feature/pyautobrain/t1.md
  - backlog: none
  - merge-cap: 0
"""


def test_batch_watch_shows_the_silence_and_the_tick_never_does(tmp_path):
    slot = _slot_with_tick(tmp_path, "2026-11-04T09:00:00Z")
    record = tmp_path / "rec.md"
    record.write_text(RECORD)
    outside = _watch.snapshot(record, slot, _at(20), outside=True)
    assert "no watcher tick for 20 min" in outside["watcher_silent"]
    assert "no watcher tick for 20 min" in _watch.render(outside).splitlines()[0]
    assert _watch.snapshot(record, slot, _at(20))["watcher_silent"] == ""


def test_the_stream_says_the_silence_once(tmp_path):
    slot = _slot_with_tick(tmp_path, "2026-11-04T09:00:00Z")
    record = tmp_path / "rec.md"
    record.write_text(RECORD)
    times = iter([_at(1), _at(2), _at(8), _at(9), _at(10)])
    out, err = __import__("io").StringIO(), __import__("io").StringIO()
    rc = _watch.stream(record, slot, out=out, err=err, clock=lambda: next(times),
                       sleep=lambda s: None, for_min=8)
    said = [x for x in out.getvalue().splitlines() if "watcher-silent" in x]
    assert rc == _watch.RC_SEGMENT and len(said) == 1


# --- the digest and the replay ----------------------------------------------------

def test_the_digest_lists_what_fired_or_says_none(tmp_path):
    slot = tmp_path / "s"
    slot.mkdir()
    assert _digest.reflex_lines(slot) == []                 # no event file: no section
    _events.record_tick(slot, _at(0), CLEAN, {}, info=INFO)
    assert _digest.reflex_lines(slot) == ["", "### Reflexes", "- none fired"]
    _events.record_tick(slot, _at(1), IDLE, {}, info=INFO)
    lines = _digest.reflex_lines(slot)
    assert lines[2].startswith("- 09:01Z Reflex idle-with-room: no worker live")


def _recorded_slot(tmp_path) -> Path:
    slot = tmp_path / "2026-11-04-am"
    slot.mkdir()
    ticks = [{"at": "2026-11-04T09:00:00Z", **CLEAN},
             {"at": "2026-11-04T09:20:00Z", "action": "ticked", "live": [], "refused": [],
              "closed_early": "2026-11-04T09:20:00Z"}]
    (slot / "tick.log").write_text("".join(json.dumps(t) + "\n" for t in ticks))
    (slot / "counters.json").write_text(json.dumps({
        "review_at": "2026-11-04T11:30Z", "token_budget": 1000000, "tokens": 50000,
        "parked": ["t3"], "prm_waits": {"t4": "green, awaits /prm"},
        # `workers` is a list of records, as `_orchestrator.worker_record` keeps it.
        "workers": [{"key": "w9", "task": "t9", "stalled_s": 4200,
                     "blocked_seen": "2026-11-04T09:10:00Z"}]}))
    return slot


def test_the_replay_reads_a_recorded_slot(tmp_path):
    slot = _recorded_slot(tmp_path)
    found = _reflexes.replay(slot, **CLASSIFY)
    assert [(at[11:16], a["reflex"]) for at, a in found] == [
        ("09:20", "idle-with-room"), ("09:20", "early-close-held"),
        ("09:10", "worker-blocked")]
    assert "1h10m" in found[2][1]["line"]


def test_the_replay_command(tmp_path, capsys):
    sys.path.insert(0, str(BRAIN / "bin"))
    import physiology
    slot = _recorded_slot(tmp_path)
    assert physiology.main(["reflexes", "--replay", str(slot)]) == 0
    out = capsys.readouterr().out
    assert "3 reflexes fired" in out and "Reflex early-close-held" in out
    assert physiology.main(["reflexes", "--replay", str(tmp_path)]) == 1
    assert physiology.main(["reflexes", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 8


def test_evidence_stays_valid_json_and_short(tmp_path):
    slot = tmp_path / "s"
    slot.mkdir()
    many = [{"task": f"task_with_a_long_name_{i:03d}", "why": "spawn failed: x"}
            for i in range(40)]
    _events.record_tick(slot, _at(0), {**IDLE, "refused": many}, {}, info=INFO)
    (e,) = [e for e in _events.read_events(slot) if e["kind"] == "anomaly"]
    ev = json.loads(e["evidence"])
    assert len(e["evidence"]) <= 300 and ev["skipped"][-1] == "…"
    assert len(json.dumps(e).encode()) < _events.RECORD_MAX
