"""Autonomic (master orchestrator)'s attention acts (epic physiology-life, phase 5b).

A reflex that fires starts one short attention session (amendment A1,
2026-12-08). The session acts only through two slot files: steering commands,
applied as `who: autonomic` and only from `_attention.ALLOWED_COMMANDS`, and
repair requests, applied by the tick only from `_attention.REPAIR_OPS` and only
when each op's own condition holds. When it ends (its report, its session
ending, or its time or token cap, which the watcher enforces with `claude
stop`) the tick writes its one intervention row and queues its one keyed bug
draft for the one Mind writer; a repeat of the fault bumps that draft's
`Seen:`. No GitHub read or write (amendment A2).

The attention session is never a real model session here: a test spawner
writes the slot files the session would write.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import sys
from pathlib import Path

import pytest

import _shift_fixtures as sf
import test_orchestrator_dispatch as d  # noqa: E402 — the fake-shift fixtures
from test_orchestrator_dispatch import orch  # noqa: E402
import _brief  # noqa: E402
import _events  # noqa: E402
import _mind_writer  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import _attention as att  # noqa: E402

NOW = d.NOW
REVIEW_AT = _dt.datetime(2026, 11, 4, 11, 30, tzinfo=_dt.timezone.utc)
#: A token budget whose 10% sub-budget is above `MIN_SESSION_TOKENS`.
BUDGET = 1_000_000


def _at(minutes: float, base: _dt.datetime = NOW) -> _dt.datetime:
    return base + _dt.timedelta(minutes=minutes)


class Acting(orch.RealSpawner):
    """The real spawner over a fake `claude`, whose attention sessions are
    simulated: each writes, at once, the command, repair and report files the
    `script` gives for its reflex (`report: None` writes no report). With
    `agent`, the session is launched through the fake `claude` too, so it has
    an agent id the watcher can measure and stop."""

    def __init__(self, brief, claude, script=None, agent=False):
        super().__init__(brief, "auto", run=claude)
        self.script, self.agent, self.started = script or {}, agent, []

    def spawn_attention(self, n, anomaly, slot, lease_dir, tokens=att.SESSION_TOKENS):
        self.started.append((n, anomaly["reflex"], anomaly["subject"], tokens))
        got = super().spawn_attention(n, anomaly, slot, lease_dir, tokens=tokens) \
            if self.agent else {"pid": 0, "agent_id": None}
        act = self.script.get(anomaly["reflex"], {})
        dd = att.session_dir(slot, n)
        dd.mkdir(parents=True, exist_ok=True)
        for name, key in ((att.COMMANDS_FILE, "commands"), (att.REPAIRS_FILE, "repairs")):
            lines = act.get(key) or []
            if lines:
                (dd / name).write_text("".join(
                    (x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines))
        report = act.get("report", {"outcome": f"looked at {anomaly['reflex']}",
                                     "note": "diagnosed in a test"})
        if report is not None:
            (dd / att.REPORT_FILE).write_text(json.dumps(report))
        return got


def _tick(brief, mind, home, now, spawner, agents=None, tokens=lambda s: 0):
    return orch.tick(brief, mind, home=home, now=now, grace_s=0, spawner=spawner,
                     agents=agents or orch.AgentsView([]), tokens=tokens)


def _ops(slot: Path, kind: str, where: str = "pending") -> list[dict]:
    if where == "pending":
        files = _mind_writer.pending_ops(slot)
    else:
        files = sorted((slot / "ledger" / where).glob("*.json"))
    return [op for f in files if (op := json.loads(f.read_text())).get("op") == kind]


def _parsed(text: str) -> dict:
    return _brief.parse(text)["brief"]


def _anomaly(reflex, subject="shift", since="2026-11-04T09:00:00Z", **kw) -> dict:
    a = {"kind": "anomaly", "reflex": reflex, "subject": subject, "since": since,
         "line": f"Reflex {reflex}: test. Report only.", **kw}
    a["key"] = f"anomaly:{reflex}:{subject}:{since}"
    return a


def _brief_dict(extra: str = "", budget: int = BUDGET) -> dict:
    return _parsed(d.BRIEF.format(tasks="    - draft/feature/pyautobrain/t1.md",
                                  budget=budget, extra=extra))


# --- admission ----------------------------------------------------------------------

def test_a_small_sub_budget_or_an_expired_login_starts_no_session():
    bud = att.budget({"token-budget": "100000"})          # 10000 left: below the floor
    want = att.admit(_anomaly("worker-blocked", "t1"), {}, bud)
    assert not want["start"] and "needs 50000" in want["why"]
    bud = att.budget({"token-budget": str(BUDGET)})
    assert att.admit(_anomaly("worker-blocked", "t1"), {}, bud)["start"]
    assert "login" in att.admit(_anomaly("worker-blocked", "t1"), {}, bud,
                                login_expired=True)["why"]


def test_the_look_before_an_early_close_is_taken_once_and_needs_the_window():
    bud = att.budget({"token-budget": str(BUDGET)})
    want = att.admit(_anomaly("early-close-held"), {}, bud, minutes_left=60)
    assert want["start"] and want["holds_close"]
    looked = {"attention": {"keys": ["other"], "close_looked": True}}
    want = att.admit(_anomaly("early-close-held", since="later"), looked, bud)
    assert not want["start"] and "once" not in want["why"] and "taken" in want["why"]
    want = att.admit(_anomaly("worker-blocked", "t1"), {}, bud, minutes_left=19)
    assert not want["start"] and "19 min before review-at" in want["why"]


def test_the_cap_denies_a_session_and_records_why(tmp_path):
    slot = tmp_path / "slot"
    slot.mkdir()
    spawner = Acting(tmp_path / "b.md", d.FakeClaude())
    brief = _brief_dict("  - attention-cap: 1\n")
    got = orch.attend(slot, brief, NOW, spawner,
                      [_anomaly("worker-blocked", "t1"), _anomaly("idle-with-room")],
                      REVIEW_AT)
    assert [g["started"] for g in got] == [True, False]
    assert got[1]["why"] == "attention-cap 1 reached"
    c = orch.read_counters(slot)
    assert c["attention"]["denied"][-1]["why"] == "attention-cap 1 reached"
    assert "attention-cap 1 reached" in (slot / att.LOG_FILE).read_text()
    assert len(spawner.started) == 1


def test_a_spent_sub_budget_denies_a_session(tmp_path):
    slot = tmp_path / "slot"
    slot.mkdir()
    (slot / orch.COUNTERS_FILE).write_text(json.dumps(
        {"attention": {"keys": ["k0"], "tokens": 100000, "sessions": {}}}))
    spawner = Acting(tmp_path / "b.md", d.FakeClaude())
    got = orch.attend(slot, _brief_dict(), NOW, spawner,
                      [_anomaly("worker-blocked", "t1")], REVIEW_AT)
    assert got == [{"key": "anomaly:worker-blocked:t1:2026-11-04T09:00:00Z",
                    "started": False, "why": "attention-tokens 100000 spent"}]
    assert spawner.started == []


def test_never_attended_reflexes_and_attention_off_write_nothing(tmp_path):
    slot = tmp_path / "slot"
    slot.mkdir()
    spawner = Acting(tmp_path / "b.md", d.FakeClaude())
    assert orch.attend(slot, _brief_dict(), NOW, spawner,
                       [_anomaly("token-burn", "t1")], REVIEW_AT) == []
    assert orch.attend(slot, _brief_dict("  - attention: off\n"), NOW, spawner,
                       [_anomaly("worker-blocked", "t1")], REVIEW_AT) == []
    assert sorted(p.name for p in slot.iterdir()) == [] and spawner.started == []


# --- the session's argv and the dry session ---------------------------------------

def test_the_attention_command_is_named_capped_and_denied_github(tmp_path):
    a = _anomaly("worker-blocked", "t1")
    argv = orch.attention_command(1, a, tmp_path / "b.md", tmp_path / "s" / "leases",
                                  tmp_path / "s", "auto", tokens=60000)
    assert argv[:4] == ["claude", "--bg", "--name",
                        "autonomic:worker-blocked:t1:2026-11-04T09:00:00Z"]
    assert argv[argv.index("--model") + 1] == orch.WORKER_MODEL
    assert argv[argv.index("--effort") + 1] == orch.WORKER_EFFORT
    settings = json.loads(argv[argv.index("--settings") + 1])
    assert "Bash(gh:*)" in settings["permissions"]["deny"]
    assert "Bash(git push:*)" in settings["permissions"]["deny"]
    assert settings["env"]["PYAUTO_SHIFT_WORKER"] == "1"
    prompt = argv[-1]
    assert "Never `/add`" in prompt and "60000 tokens" in prompt
    assert str(tmp_path / "s" / att.LOG_FILE) in prompt
    for op in att.REPAIR_OPS:
        assert op in prompt


def test_a_dry_shift_session_reports_at_once(tmp_path):
    slot = tmp_path / "slot"
    got = orch.FakeSpawner().spawn_attention(1, _anomaly("worker-blocked", "t1"), slot,
                                             slot / "leases")
    assert got["agent_id"] is None
    assert "dry shift" in att.read_report(att.session_dir(slot, 1) / att.REPORT_FILE)["outcome"]


# --- the steering file ----------------------------------------------------------------

def _running(tmp_path, script, extra=""):
    """A shift with one worker, and one attention session started for a fake
    worker-blocked anomaly with `script`'s files."""
    mind, brief, home = d._shift(tmp_path, budget=BUDGET, extra=extra)
    slot = orch.slot_dir(brief, home)
    claude = d.FakeClaude()
    spawner = Acting(brief, claude, {"worker-blocked": script})
    _tick(brief, mind, home, NOW, spawner)
    orch.attend(slot, _parsed(brief.read_text()), _at(1), spawner,
                [_anomaly("worker-blocked", "t1")], REVIEW_AT)
    return mind, brief, home, slot, claude, spawner


@pytest.mark.usefixtures("shift_held_open")
def test_allowed_commands_apply_as_autonomic_and_off_list_ones_are_refused(tmp_path):
    script = {"commands": [{"command": "/add draft/feature/pyautobrain/x.md"},
                           {"command": "/merge t1"}, "not json",
                           {"command": "/pause"}],
              "repairs": [{"op": "force-merge"}, {"op": "push-fix", "arg": "x"},
                          {"op": "drop-branchless-claim", "arg": "nobody"}]}
    mind, brief, home, slot, claude, spawner = _running(tmp_path, script)
    r = _tick(brief, mind, home, _at(2), spawner)
    c = orch.read_counters(slot)
    assert c["paused"]["by"] == "autonomic"
    assert not c.get("added")
    ours = [x for x in c["commands"] if x["by"] == "autonomic"]
    assert [x["command"] for x in ours] == ["/pause"]
    assert not r.get("commands")      # never a GitHub-read command, never a comment
    (row,) = att.read_interventions(slot)
    assert row["action"] == ["command:pause"]
    for word in ("/add", "not one steering command", "force-merge", "push-fix",
                 "drop-branchless-claim nobody"):
        assert word in row["note"], word
    log = (slot / att.LOG_FILE).read_text()
    assert "refused #1 /add" in log and "apply #1 /pause" in log
    assert len(r["attention"]["refused"]) == 6
    # Nothing it refused reached any effect: no added task, no lease marker.
    assert not list((slot / "leases").glob("*.done"))


@pytest.mark.usefixtures("shift_held_open")
def test_a_line_is_applied_once_and_lines_after_the_end_are_ignored(tmp_path):
    script = {"commands": [{"command": "/pause"}], "report": None}
    mind, brief, home, slot, claude, spawner = _running(tmp_path, script)
    _tick(brief, mind, home, _at(2), spawner)
    _tick(brief, mind, home, _at(3), spawner)
    assert [x["command"] for x in orch.read_counters(slot)["commands"]] == ["/pause"]
    dd = att.session_dir(slot, 1)
    (dd / att.REPORT_FILE).write_text(json.dumps({"outcome": "paused", "note": "n"}))
    _tick(brief, mind, home, _at(4), spawner)
    with open(dd / att.COMMANDS_FILE, "a") as fh:
        fh.write(json.dumps({"command": "/resume"}) + "\n")
    _tick(brief, mind, home, _at(5), spawner)
    c = orch.read_counters(slot)
    assert c["paused"] and [x["command"] for x in c["commands"]] == ["/pause"]


# --- the caps ----------------------------------------------------------------------

def _agents_with(slot, sessions):
    base = d._agents({"t1": "working"}, slot)
    return orch.AgentsView(list(base._sessions) + sessions)


@pytest.mark.usefixtures("shift_held_open")
def test_the_time_cap_stops_the_session_with_claude_stop(tmp_path):
    mind, brief, home = d._shift(tmp_path, budget=BUDGET)
    slot = orch.slot_dir(brief, home)
    claude = d.FakeClaude()
    spawner = Acting(brief, claude, {"worker-blocked": {"report": None}}, agent=True)
    _tick(brief, mind, home, NOW, spawner)
    (got,) = orch.attend(slot, _parsed(brief.read_text()), NOW, spawner,
                         [_anomaly("worker-blocked", "t1")], REVIEW_AT)
    agent = orch.read_counters(slot)["attention"]["sessions"]["1"]["agent_id"]
    live = [{"id": agent, "sessionId": "att-full", "state": "working"}]
    _tick(brief, mind, home, _at(19), spawner, agents=_agents_with(slot, live))
    assert orch.attention_running(orch.read_counters(slot)) == ["1"]
    _tick(brief, mind, home, _at(20), spawner, agents=_agents_with(slot, live))
    assert ["claude", "stop", agent] in [c[0] for c in claude.calls]
    (row,) = att.read_interventions(slot)
    assert row["outcome"] == "stopped at the 20-minute cap" and row["minutes"] == 20
    assert orch.attention_running(orch.read_counters(slot)) == []


@pytest.mark.usefixtures("shift_held_open")
def test_the_token_cap_stops_the_session_and_its_tokens_count(tmp_path):
    mind, brief, home = d._shift(tmp_path, budget=10_000_000)
    slot = orch.slot_dir(brief, home)
    claude = d.FakeClaude()
    spawner = Acting(brief, claude, {"worker-blocked": {"report": None}}, agent=True)
    _tick(brief, mind, home, NOW, spawner)
    orch.attend(slot, _parsed(brief.read_text()), NOW, spawner,
                [_anomaly("worker-blocked", "t1")], REVIEW_AT)
    rec = orch.read_counters(slot)["attention"]["sessions"]["1"]
    assert rec["session_tokens"] == att.SESSION_TOKENS
    live = [{"id": rec["agent_id"], "sessionId": "att-full", "state": "working"}]
    spend = {"att-full": 149_999}
    tokens = lambda sid: spend.get(sid, 0)  # noqa: E731
    _tick(brief, mind, home, _at(2), spawner, agents=_agents_with(slot, live), tokens=tokens)
    assert orch.attention_running(orch.read_counters(slot)) == ["1"]
    spend["att-full"] = 150_000
    _tick(brief, mind, home, _at(3), spawner, agents=_agents_with(slot, live), tokens=tokens)
    assert ["claude", "stop", rec["agent_id"]] in [c[0] for c in claude.calls]
    (row,) = att.read_interventions(slot)
    assert row["outcome"] == "stopped at the 150000-token cap" and row["tokens"] == 150_000
    c = orch.read_counters(slot)
    assert c["attention"]["tokens"] == 150_000 and c["tokens"] >= 150_000
    assert c["usage"]["attention-1"]["kind"] == "attention"


@pytest.mark.usefixtures("shift_held_open")
def test_an_unreadable_attention_usage_never_holds_a_worker(tmp_path):
    mind, brief, home = d._shift(tmp_path, names=("t1", "t2"), budget=BUDGET,
                                 extra="  - max-workers: 1\n")
    slot = orch.slot_dir(brief, home)
    spawner = Acting(brief, d.FakeClaude(), {"worker-blocked": {"report": None}}, agent=True)
    _tick(brief, mind, home, NOW, spawner)
    orch.attend(slot, _parsed(brief.read_text()), NOW, spawner,
                [_anomaly("worker-blocked", "t1")], REVIEW_AT)
    _tick(brief, mind, home, _at(1), spawner, agents=d._agents({"t1": "working"}, slot))
    c = orch.read_counters(slot)
    assert c["usage_unavailable"] == []


# --- the repairs ------------------------------------------------------------------

def test_add_exclude_is_an_overlay_and_a_human_add_wins():
    brief = _brief_dict()
    c = {"excluded": {"draft/feature/pyautobrain/x.md": {"by": "autonomic"}}}
    eff = _brief.effective(brief, c)
    assert _brief.excluded_of(eff)[0] == {"draft/feature/pyautobrain/x.md"}
    assert "exclude" not in brief
    c["added"] = {"x": {"prompt": "draft/feature/pyautobrain/x.md"}}
    assert _brief.excluded_of(_brief.effective(brief, c))[0] == set()


def test_each_repair_checks_its_own_condition(tmp_path, monkeypatch):
    slot = tmp_path / "slot"
    (slot / "leases").mkdir(parents=True)
    c = orch.read_counters(slot)
    brief = _brief_dict()
    # refetch-mind: inside the writer's cadence it is refused, with no fetch.
    fetched = []
    monkeypatch.setattr(orch._mind_writer, "fetch", lambda m: fetched.append(m))
    c["origin_fetch"] = {"at": "2026-11-04T08:55:00Z", "ok": True}
    assert "cadence" in orch._repair_refetch(slot, c, "", brief, tmp_path, NOW)
    assert fetched == []
    c["origin_fetch"] = {"at": "2026-11-04T08:50:00Z", "ok": True}
    assert orch._repair_refetch(slot, c, "", brief, tmp_path, NOW) == "Mind origin/main fetched"
    assert fetched == [tmp_path] and c["origin_fetch"]["at"] == "2026-11-04T09:00:00Z"
    # add-exclude: a draft path only.
    assert orch._repair_exclude(slot, c, "../x.md", brief, tmp_path, NOW).startswith("refused")
    assert orch._repair_exclude(slot, c, "/etc/x.md", brief, tmp_path, NOW).startswith("refused")
    assert "excluded" in orch._repair_exclude(slot, c, "draft/a/b/x.md", brief, tmp_path, NOW)
    # rekick-watcher: a line in the kick file.
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    orch._repair_rekick(slot, c, "", brief, tmp_path, NOW)
    assert orch.kick_path().read_text() == "autonomic 2026-11-04T09:00:00Z\n"


HOLDER = """# Active Tasks

## legacy-holder
- issue: https://github.com/example/r/issues/3
- status: in-progress
- prompt: active/legacy_holder.md
- repos:
  - PyAutoMemory

## filed-holder
- status: filed
- repos:
  - PyAutoMemory

## branched-holder
- status: in-progress
- repos:
  - PyAutoMemory: feature/x

## worktree-holder
- status: in-progress
- worktree: /tmp/x
- repos:
  - PyAutoMemory

## elsewhere-holder
- status: in-progress
- repos:
  - PyAutoEyes
"""


def _write_t2(canon: Path) -> None:
    folder = canon / "draft" / "feature" / "pyautobrain"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "t2.md").write_text(sf.PROMPT.format(name="t2").replace(
        "Repos:\n- PyAutoBrain\n", "Repos:\n- PyAutoMemory\n"))


@sf.needs_ledger_merge
def test_drop_branchless_claim_only_for_a_branchless_unfiled_row_a_named_task_needs(
        tmp_path, monkeypatch):
    bare, canon = sf.ledger_mind(tmp_path, monkeypatch)
    _write_t2(canon)
    (canon / "active.md").write_text(HOLDER)
    sf.push(canon)
    slot = tmp_path / "slot"
    slot.mkdir()
    c = orch.read_counters(slot)
    brief = _parsed(d.BRIEF.format(tasks="    - draft/feature/pyautobrain/t2.md",
                                   budget=BUDGET, extra=""))
    for slug, word in (("filed-holder", "`filed` row"), ("branched-holder", "names a branch"),
                       ("worktree-holder", "worktree or a branch"),
                       ("elsewhere-holder", "no repo a task this brief names needs"),
                       ("nobody", "no `## nobody` row")):
        why = orch._repair_drop_claim(slot, c, slug, brief, canon, NOW)
        assert why.startswith("refused") and word in why, (slug, why)
    assert _ops(slot, "edit") == [] and _ops(slot, "drop-section") == []
    why = orch._repair_drop_claim(slot, c, "legacy-holder", brief, canon, NOW)
    assert "PyAutoMemory" in why
    (op,) = _ops(slot, "edit")
    assert op["path"] == "active.md" and op["new"] == ""
    assert op["old"].startswith("## legacy-holder\n") and op["old"].endswith("  - PyAutoMemory\n\n")
    assert HOLDER.count(op["old"]) == 1 and "## filed-holder" not in op["old"]
    res = _mind_writer.commit_ledger(slot, canon, "drop")
    assert res["committed"] and not res.get("set_aside")
    text = sf.git_out(canon, "show", "origin/main:active.md")
    assert "legacy-holder" not in text and "## filed-holder" in text


@sf.needs_ledger_merge
def test_drop_branchless_claim_refuses_a_twice_named_row_and_never_drops_a_changed_one(
        tmp_path, monkeypatch):
    bare, canon = sf.ledger_mind(tmp_path, monkeypatch)
    _write_t2(canon)
    row = HOLDER.split("\n## filed-holder")[0] + "\n"
    (canon / "active.md").write_text(row + "\n" + row.split("\n", 2)[2])
    sf.push(canon)
    slot = tmp_path / "slot"
    slot.mkdir()
    c = orch.read_counters(slot)
    brief = _parsed(d.BRIEF.format(tasks="    - draft/feature/pyautobrain/t2.md",
                                   budget=BUDGET, extra=""))
    why = orch._repair_drop_claim(slot, c, "legacy-holder", brief, canon, NOW)
    assert why.startswith("refused") and "appears 2 times" in why
    # One row, checked and queued; then the row changes on main before the
    # writer drains: the drop's base is gone, so nothing is dropped.
    (canon / "active.md").write_text(row)
    sf.push(canon)
    assert not orch._repair_drop_claim(slot, c, "legacy-holder", brief, canon,
                                       NOW).startswith("refused")
    (canon / "active.md").write_text(row.replace("- status: in-progress",
                                                 "- status: in-progress\n- branch: feature/y"))
    sf.push(canon)
    res = _mind_writer.commit_ledger(slot, canon, "drop")
    assert res["set_aside"] and "expected base" in res["set_aside"][0]["why"]
    assert "## legacy-holder" in sf.git_out(canon, "show", "origin/main:active.md")


# --- release-stale-lease ------------------------------------------------------------

def _stale(tmp_path, lease: dict, sessions: list[dict], rc=0):
    slot = tmp_path / "slot"
    (slot / "leases").mkdir(parents=True)
    (slot / "leases" / "t1.json").write_text(json.dumps(
        {"task": "t1", "agent_id": "a1", "started": "2026-11-04T08:40:00Z",
         "expires": "2026-11-04T09:30:00Z", **lease}))
    c = orch.read_counters(slot)
    claude = d.FakeClaude(rc=rc)
    env = {"agents": orch.AgentsView(sessions),
           "spawner": orch.RealSpawner(tmp_path / "b.md", "auto", run=claude)}
    why = orch._repair_release_lease(slot, c, "t1", _brief_dict(), tmp_path, NOW, env)
    return slot, c, claude, why


def test_release_stops_a_live_blocked_session_first_and_records_released_not_done(tmp_path):
    slot, c, claude, why = _stale(tmp_path, {"stalled_since": "2026-11-04T08:50:00Z"},
                                  [{"id": "a1", "state": "blocked"}])
    assert "session was stopped" in why and "not done" in why
    assert [x[0] for x in claude.calls] == [["claude", "stop", "a1"]]
    assert not (slot / "leases" / "t1.json").exists()
    assert not (slot / "leases" / "t1.done").exists()
    c = orch.read_counters(slot)
    assert c["released"]["t1"]["by"] == "autonomic" and "t1" not in c["done"]
    assert c["workers"][0]["exits"][-1] == "released"
    assert "finished" not in c["workers"][0]["exits"]


def test_release_refuses_when_the_stop_fails_and_releases_nothing(tmp_path):
    slot, c, claude, why = _stale(tmp_path, {"state": "parked"},
                                  [{"id": "a1", "state": "blocked"}], rc=1)
    assert why.startswith("refused: claude stop") and (slot / "leases" / "t1.json").exists()
    assert "released" not in orch.read_counters(slot)


@pytest.mark.parametrize("lease,sessions,how", [
    ({"stalled_since": "2026-11-04T08:50:00Z"}, [{"id": "a1", "state": "failed"}], "ended"),
    ({"unlisted": 2, "expires": "2026-11-04T08:59:00Z"}, [], "gone")])
def test_release_of_a_session_already_over_needs_no_stop(tmp_path, lease, sessions, how):
    slot, c, claude, why = _stale(tmp_path, lease, sessions)
    assert how in why and claude.calls == []
    assert not (slot / "leases" / "t1.json").exists()


def test_release_refuses_a_live_lease_and_an_unexpired_unlisted_one_is_stopped(tmp_path):
    slot, c, claude, why = _stale(tmp_path, {}, [{"id": "a1", "state": "working"}])
    assert why == "refused: t1's lease is live, not stale" and claude.calls == []
    slot, c, claude, why = _stale(tmp_path / "u", {"unlisted": 2}, [])
    assert "stopped" in why and [x[0] for x in claude.calls] == [["claude", "stop", "a1"]]


# --- the keyed draft ------------------------------------------------------------------

@sf.needs_ledger_merge
def test_draft_keyed_creates_then_bumps_seen_and_refuses_another_key(tmp_path, monkeypatch):
    bare, canon = sf.ledger_mind(tmp_path, monkeypatch)
    (canon / "README.md").write_text("x\n")
    sf.push(canon)
    a = {"reflex": "mind-checkout", "subject": "checkout", "line": "dirty"}
    row = {"action": ["repair:refetch-mind"], "outcome": "fetched", "note": "n"}
    op = {"op": "draft-keyed", "path": att.draft_path(a), "source_key": att.source_key_of(a),
          "text": att.draft_text(a, row, "2026-11-04")}
    lm = _mind_writer._ledger_merge(canon)
    assert _mind_writer.validate_op(op, lm) == []
    assert _mind_writer.validate_op({**op, "path": "draft/bug/pyautobrain/x.md"}, lm)
    assert _mind_writer.validate_op({**op, "text": "no headers"}, lm)
    for n in (1, 2, 3):
        slot = tmp_path / f"slot{n}"
        _mind_writer.queue_op(slot / "ledger", op)
        res = _mind_writer.commit_ledger(slot, canon, f"shift {n}")
        assert res["committed"] and not res.get("set_aside"), res
    text = sf.git_out(canon, "show", f"origin/main:{op['path']}")
    assert "Seen: 3" in text and text.count("Source-key:") == 1
    assert "Witness:" not in text and "Unattended: never" in text
    other = {**op, "source_key": "attention:mind-checkout:other",
             "text": op["text"].replace(op["source_key"], "attention:mind-checkout:other")}
    _mind_writer.queue_op(tmp_path / "slot4" / "ledger", other)
    res = _mind_writer.commit_ledger(tmp_path / "slot4", canon, "shift 4")
    assert res["set_aside"] and "carries Source-key" in res["set_aside"][0]["why"]


# --- the look before an early close ---------------------------------------------------

class QuestionWorker(Acting):
    """A worker that parks on a question at once: its `.done` names one."""

    def spawn(self, task, prompt_path, lease_dir, **kw):
        (Path(lease_dir) / f"{task}.done").write_text(
            "question: https://github.com/example/r/issues/7\n")
        return {"pid": 0, "agent_id": None}


def _stuck_park(tmp_path, script):
    """A worker blocked on a person, ticked to just before its park. Its lease
    carries no shift issue, so its question is never filed (`inbox_unfiled`):
    a park with no open question, a hold that could be stuck. The next tick
    (`_at(17)`) parks it and is the closing tick. Session 1 is the
    worker-blocked look at its stall."""
    mind, brief, home = d._shift(tmp_path, budget=BUDGET)
    slot = orch.slot_dir(brief, home)
    spawner = Acting(brief, d.FakeClaude(), script)
    def blocked():
        return d._agents({"t1": "blocked"}, slot)

    for m in (0, 1, 6, 7):
        _tick(brief, mind, home, _at(m), spawner, agents=blocked())
    return mind, brief, home, slot, spawner, blocked


def test_an_early_close_on_a_question_park_needs_no_look(tmp_path):
    # The park waits on the human's answer: held on purpose, nothing to look at.
    mind, brief, home = d._shift(tmp_path, budget=BUDGET)
    slot = orch.slot_dir(brief, home)
    spawner = QuestionWorker(brief, d.FakeClaude(), {"early-close-held": {"report": None}})
    _tick(brief, mind, home, NOW, spawner)
    r = _tick(brief, mind, home, _at(1), spawner)
    assert r["closed_early"] == "2026-11-04T09:01:00Z" and r["early_close_holds"] == []
    assert spawner.started == [] and att.read_interventions(slot) == []


def test_an_early_close_with_tasks_held_waits_for_one_attention_session(tmp_path):
    mind, brief, home, slot, spawner, blocked = _stuck_park(
        tmp_path, {"early-close-held": {"report": None}})
    r = _tick(brief, mind, home, _at(17), spawner, agents=blocked())
    assert r["early_close_holds"] == ["t1"] and "closed_early" not in r
    assert r["early_close_waits"] and r["attention"]["started"][0]["holds_close"]
    r = _tick(brief, mind, home, _at(18), spawner, agents=blocked())
    assert "closed_early" not in r and r.get("early_close_waits") is None
    assert orch.attention_running(orch.read_counters(slot)) == ["2"]
    # The session reports: it ends, and the next closing tick closes at once.
    (att.session_dir(slot, 2) / att.REPORT_FILE).write_text(
        json.dumps({"outcome": "nothing to do: the park is the human's", "note": "n"}))
    r = _tick(brief, mind, home, _at(19), spawner, agents=blocked())
    assert r["closed_early"] == "2026-11-04T09:19:00Z"
    assert [s[1] for s in spawner.started] == ["worker-blocked", "early-close-held"]
    (row,) = [w for w in att.read_interventions(slot) if w["reflex"] == "early-close-held"]
    assert row["action"] == ["none"]


def test_an_early_close_session_is_released_at_its_time_cap(tmp_path):
    mind, brief, home, slot, spawner, blocked = _stuck_park(
        tmp_path, {"early-close-held": {"report": None}})
    _tick(brief, mind, home, _at(17), spawner, agents=blocked())
    r = _tick(brief, mind, home, _at(36), spawner, agents=blocked())
    assert "closed_early" not in r
    r = _tick(brief, mind, home, _at(37), spawner, agents=blocked())
    assert r["closed_early"] == "2026-11-04T09:37:00Z"
    (row,) = [w for w in att.read_interventions(slot) if w["reflex"] == "early-close-held"]
    assert row["outcome"] == "stopped at the 20-minute cap"


# --- attention: off starts nothing ---------------------------------------------------

def _park_shift(tmp_path, extra, *, phase4=False, monkeypatch=None):
    """The blocked-then-parked worker shift of the dispatch suite, ticked to
    its park and on; returns its slot."""
    if phase4:
        monkeypatch.setattr(orch, "attend", lambda *a, **k: [])
        monkeypatch.setattr(orch, "attention_tick", lambda *a, **k: {})
    mind, brief, home = d._shift(tmp_path, names=("t1", "t2"), budget=BUDGET, extra=extra)
    slot = orch.slot_dir(brief, home)
    claude = d.FakeClaude()
    spawner = Acting(brief, claude, {})
    blocked = lambda: d._agents({"t1": "blocked", "t2": "working"}, slot)  # noqa: E731
    for m in (0, 1, 6, 7, 17, 22, 40):
        _tick(brief, mind, home, _at(m), spawner, agents=blocked())
    return slot, claude, spawner


def _snapshot(slot: Path) -> dict:
    out = {}
    for f in sorted(p for p in slot.rglob("*") if p.is_file()):
        rel = f.relative_to(slot)
        key = (f"ledger/{rel.parts[1]}/" if len(rel.parts) > 2 and rel.parts[0] == "ledger"
               else "ledger/" if rel.parts[0] == "ledger" else str(rel))
        if key.startswith("ledger"):   # op files are named by the clock: compare contents
            out.setdefault(key, []).append(f.read_text())
        elif rel.name == "merge_slots.json":   # stamped with the wall clock, not the tick's
            data = json.loads(f.read_text())
            data.pop("published", None)
            out[key] = json.dumps(data, sort_keys=True).encode()
        elif rel.name != orch.LOCK_FILE:
            out[key] = f.read_bytes()
    return {k: (sorted(v) if isinstance(v, list) else v) for k, v in out.items()}


def test_attention_off_starts_no_session_and_writes_no_attention_files(tmp_path, monkeypatch):
    """`attention: off` starts no session and writes no attention file. The
    reflexes still record their events, and those may differ from phase 4
    on a shift with an origin-held named task (human ruling 2026-12-08); on
    this shift, which has none, the slot equals a run with attention's two
    calls removed."""
    off, claude, spawner = _park_shift(tmp_path / "off", "  - attention: off\n")
    assert spawner.started == []
    assert not any("autonomic:" in " ".join(c[0]) for c in claude.calls)
    names = {str(p.relative_to(off)) for p in off.rglob("*")}
    assert not names & {att.INTERVENTIONS_FILE, att.LOG_FILE, att.ATTENTION_DIR}
    assert "attention" not in orch.read_counters(off)
    with monkeypatch.context() as m:
        p4, _c, _s = _park_shift(tmp_path / "p4", "  - attention: off\n", phase4=True,
                                 monkeypatch=m)
    a, b = _snapshot(off), _snapshot(p4)
    assert a.keys() == b.keys()
    for k in a:
        assert a[k] == b[k], k
    # The same shift with attention on does act: one session for the block.
    on, _c, spawner = _park_shift(tmp_path / "on", "")
    assert [s[1] for s in spawner.started] == ["worker-blocked"]
    assert len(att.read_interventions(on)) == 1


# --- the witness -----------------------------------------------------------------------

def _witness_mind(tmp_path, monkeypatch, *, claim: bool):
    bare, canon = sf.ledger_mind(tmp_path, monkeypatch)
    folder = canon / "draft" / "feature" / "pyautobrain"
    folder.mkdir(parents=True)
    (folder / "t1.md").write_text(sf.PROMPT.format(name="t1"))
    _write_t2(canon)
    (canon / "active.md").write_text(HOLDER.split("\n## filed-holder")[0] + "\n" if claim
                                     else "# Active Tasks\n")
    (canon / "notes.md").write_text("calm\n")
    (canon / "batches").mkdir()
    brief = canon / "batches" / "2026-11-04-am.md"
    brief.write_text(d.BRIEF.format(tasks="    - draft/feature/pyautobrain/t1.md\n"
                                          "    - draft/feature/pyautobrain/t2.md",
                                    budget=BUDGET, extra=""))
    sf.push(canon)
    return bare, canon, brief, tmp_path / "home"


SCRIPT = {
    "worker-blocked": {"repairs": [{"op": "release-stale-lease", "arg": "t1"}],
                       "report": {"outcome": "released t1's stale lease",
                                  "note": "t1 blocked on a prompt; nobody answers it"}},
    "mind-checkout": {"repairs": [{"op": "refetch-mind"}],
                      "report": {"outcome": "refetched Mind; the dirt is the human's",
                                 "note": "notes.md is changed in the canonical checkout"}},
}
#: Fault (a): idle-with-room fires on it, and the session drops the ghost claim.
CLAIM_SCRIPT = {r: {"repairs": [{"op": "drop-branchless-claim", "arg": "legacy-holder"}],
                    "report": {"outcome": "dropped the ghost claim on PyAutoMemory",
                               "note": "legacy-holder has no branch and holds t2's repo"}}
                for r in att.ATTENTION_REFLEXES}


def _autonomic_drafts(canon: Path) -> list[str]:
    out = sf.git_out(canon, "ls-tree", "-r", "--name-only", "origin/main",
                     "draft/bug/pyautobrain/")
    return sorted(p for p in out.splitlines() if "/autonomic_" in p)


@sf.needs_ledger_merge
def test_witness_blocked_worker_and_stale_mind_one_row_and_one_draft_each_and_a_repeat_bumps_seen(
        tmp_path, monkeypatch):
    """The phase's witness, faults (b) and (c): worker t1 blocked on a prompt,
    and a dirty Mind checkout, in one fake shift. The shift keeps running;
    each fault leaves exactly one intervention row and one keyed draft. A
    second shift with the same Mind fault bumps that draft's `Seen:`.
    Fault (a) is the witness below."""
    bare, canon, brief, home = _witness_mind(tmp_path, monkeypatch, claim=False)
    slot = orch.slot_dir(brief, home)
    claude = d.FakeClaude()
    spawner = Acting(brief, claude, SCRIPT)
    agents = lambda: d._agents({"t1": "blocked", "t2": "working"}, slot)  # noqa: E731
    results = {}
    for m in range(0, 22):
        if m == 10:
            (canon / "notes.md").write_text("dirty\n")   # fault (b)
        results[m] = _tick(brief, canon, home, _at(m), spawner, agents=agents())
    anomalies = [e for e in _events.read_events(slot) if e["kind"] == "anomaly"]
    assert sorted((e["reflex"], e["subject"]) for e in anomalies) == [
        ("mind-checkout", "checkout"), ("worker-blocked", "t1")]
    assert [s[1] for s in spawner.started] == ["worker-blocked", "mind-checkout"]
    rows = att.read_interventions(slot)
    assert [(r["row"], r["reflex"], r["action"]) for r in rows] == [
        (1, "worker-blocked", ["repair:release-stale-lease"]),
        (2, "mind-checkout", ["repair:refetch-mind"])]
    # One keyed draft op each, committed by the one Mind writer.
    assert len(_ops(slot, "draft-keyed", "committed")) == 2
    assert _ops(slot, "draft-keyed") == [] and not (slot / "ledger" / "set_aside").exists()
    drafts = _autonomic_drafts(canon)
    assert drafts == sorted(r["draft"] for r in rows)
    for p in drafts:
        assert "Seen: 1" in sf.git_out(canon, "show", f"origin/main:{p}")
    # The repairs took effect and the shift is still running.
    c = orch.read_counters(slot)
    assert "t1" not in c["done"] and c["released"]["t1"]["how"] == "its session was stopped"
    assert c["origin_fetch"] == {"at": "2026-11-04T09:16:00Z", "ok": True}
    last = results[21]
    assert last["action"] == "ticked" and last["live"] == ["t2"]
    assert "closed_early" not in last and not (slot / orch.STOP_FILE).exists()
    assert orch.attention_running(c) == []
    # Only worker launches and the stop of t1's session went to `claude`; no `gh`.
    # Read the name after `--name`: a systemd-run scope wrapper (CI) shifts argv.
    assert [x[0][x[0].index("--name") + 1] if "--name" in x[0] else x[0]
            for x in claude.calls] == [
        "shift:t1", "shift:t2", ["claude", "stop", "00000001"]]

    # A second shift, the same Mind fault: the draft's `Seen:` counts up.
    folder = canon / "draft" / "feature" / "pyautobrain"
    (folder / "t3.md").write_text(sf.PROMPT.format(name="t3"))
    brief2 = canon / "batches" / "2026-11-05-am.md"
    brief2.write_text(d.BRIEF.format(tasks="    - draft/feature/pyautobrain/t3.md",
                                     budget=BUDGET, extra="").replace("2026-11-04", "2026-11-05"))
    sf.git(canon, "fetch", "-q", "origin")
    sf.git(canon, "merge", "-q", "--ff-only", "origin/main")
    # The human measured the first shift's review, as a new brief requires.
    brief.write_text(brief.read_text().replace(
        "- review-at: 2026-11-04T11:30Z\n",
        "- review-at: 2026-11-04T11:30Z\n- review-minutes-actual: 30\n"))
    sf.push(canon)                                          # commits the dirt too
    (canon / "notes.md").write_text("dirty again\n")
    slot2 = orch.slot_dir(brief2, home)
    day2 = NOW + _dt.timedelta(days=1)
    spawner2 = Acting(brief2, claude, {"mind-checkout": {}})
    for m in range(0, 8):
        r2 = _tick(brief2, canon, home, _at(m, day2), spawner2,
                   agents=d._agents({"t3": "working"}, slot2))
        assert r2["action"] == "ticked", r2
    (row,) = att.read_interventions(slot2)
    assert row["reflex"] == "mind-checkout" and row["source_key"] == rows[1]["source_key"]
    assert _autonomic_drafts(canon) == drafts                # no second draft
    text = sf.git_out(canon, "show", f"origin/main:{rows[1]['draft']}")
    assert "Seen: 2" in text and text.count("Source-key:") == 1


class DoneWorker(Acting):
    """A worker that finishes at once, with no PR."""

    def spawn(self, task, prompt_path, lease_dir, **kw):
        (Path(lease_dir) / f"{task}.done").write_text("")
        return {"pid": 0, "agent_id": None}


@sf.needs_ledger_merge
@sf.needs_ledger_merge
def test_witness_fault_a_a_branchless_claim_row_holding_a_named_tasks_repo(
        tmp_path, monkeypatch):
    """Fault (a), by the human ruling of 2026-12-08: a named task held by
    another task's branchless claim row is a candidate idle-with-room sees.
    Idle with it held, the reflex fires once, naming the claim; one attention
    session drops the row through the Mind writer; one intervention row and
    one keyed draft; the held task then starts."""
    bare, canon, brief, home = _witness_mind(tmp_path, monkeypatch, claim=True)
    slot = orch.slot_dir(brief, home)
    spawner = DoneWorker(brief, d.FakeClaude(), CLAIM_SCRIPT)
    for m in range(0, 6):
        _tick(brief, canon, home, _at(m), spawner)
    anomalies = [e for e in _events.read_events(slot) if e["kind"] == "anomaly"]
    assert [(e["reflex"], e["subject"]) for e in anomalies] == [("idle-with-room", "shift")]
    (a,) = anomalies
    ev = json.loads(a["evidence"])
    assert ev["held_by"] == {"t2": "legacy-holder"} and "t2" in ev["skipped"]
    assert "`legacy-holder`" in a["line"]
    assert [s[1] for s in spawner.started] == ["idle-with-room"]
    rows = att.read_interventions(slot)
    assert [(r["reflex"], r["action"]) for r in rows] == [
        ("idle-with-room", ["repair:drop-branchless-claim"])]
    assert len(_ops(slot, "draft-keyed", "committed")) == 1
    assert _autonomic_drafts(canon) == [rows[0]["draft"]]
    assert "legacy-holder" not in sf.git_out(canon, "show", "origin/main:active.md")
    assert "t2" in orch.read_counters(slot)["picks"]


# --- review findings (physiology-life p5b) ---------------------------------------------

class StopFails(d.FakeClaude):
    """`claude --bg` works; `claude stop` fails its first `fails` times."""

    def __init__(self, fails):
        super().__init__()
        self.fails = fails

    def __call__(self, argv, **kw):
        if argv[:2] == ["claude", "stop"]:
            self.calls.append((argv, kw))
            ok = self.fails <= 0
            self.fails -= 1
            from types import SimpleNamespace
            return SimpleNamespace(returncode=0 if ok else 1, stdout="",
                                   stderr="" if ok else "no such session")
        return super().__call__(argv, **kw)


def _agent_session(tmp_path, claude, script=None, budget=BUDGET):
    mind, brief, home = d._shift(tmp_path, budget=budget)
    slot = orch.slot_dir(brief, home)
    spawner = Acting(brief, claude, {"worker-blocked": {"report": None} if script is None else script},
                     agent=True)
    _tick(brief, mind, home, NOW, spawner)
    orch.attend(slot, _parsed(brief.read_text()), NOW, spawner,
                [_anomaly("worker-blocked", "t1")], REVIEW_AT)
    agent = orch.read_counters(slot)["attention"]["sessions"]["1"]["agent_id"]
    live = lambda st="working": _agents_with(slot, [{"id": agent, "sessionId": "s",  # noqa
                                                     "state": st}])
    return mind, brief, home, slot, spawner, agent, live


def _stops(claude, agent):
    return sum(1 for x in claude.calls if x[0] == ["claude", "stop", agent])


@pytest.mark.usefixtures("shift_held_open")
def test_a_reported_session_still_alive_is_stopped(tmp_path):
    claude = d.FakeClaude()
    mind, brief, home, slot, spawner, agent, live = _agent_session(tmp_path, claude, {})
    _tick(brief, mind, home, _at(1), spawner, agents=live())
    assert _stops(claude, agent) == 1
    (row,) = att.read_interventions(slot)
    assert row["outcome"] == "looked at worker-blocked"


@pytest.mark.usefixtures("shift_held_open")
def test_a_reported_session_already_ended_is_not_stopped(tmp_path):
    claude = d.FakeClaude()
    mind, brief, home, slot, spawner, agent, live = _agent_session(tmp_path, claude, {})
    _tick(brief, mind, home, _at(1), spawner, agents=live("done"))
    assert _stops(claude, agent) == 0 and len(att.read_interventions(slot)) == 1


@pytest.mark.usefixtures("shift_held_open")
def test_a_failed_stop_is_retried_and_the_session_stays_live(tmp_path):
    claude = StopFails(1)
    mind, brief, home, slot, spawner, agent, live = _agent_session(tmp_path, claude)
    _tick(brief, mind, home, _at(20), spawner, agents=live())
    c = orch.read_counters(slot)
    assert c["attention"]["sessions"]["1"]["state"] == "stop_failed"
    assert orch.attention_running(c) == ["1"] and att.read_interventions(slot) == []
    _tick(brief, mind, home, _at(21), spawner, agents=live())
    assert _stops(claude, agent) == 2
    (row,) = att.read_interventions(slot)
    assert row["outcome"] == "stopped at the 20-minute cap"


@pytest.mark.usefixtures("shift_held_open")
def test_a_stop_that_keeps_failing_ends_the_session_for_the_human_bounded(tmp_path):
    claude = StopFails(99)
    mind, brief, home, slot, spawner, agent, live = _agent_session(tmp_path, claude)
    for m in (20, 21, 22, 23, 24):
        _tick(brief, mind, home, _at(m), spawner, agents=live())
    assert _stops(claude, agent) == orch.ATTENTION_STOP_TRIES
    (row,) = att.read_interventions(slot)
    assert "claude stop failed 3 times" in row["outcome"] and f"claude stop {agent}" in row["outcome"]
    assert orch.attention_running(orch.read_counters(slot)) == []


def test_stop_ends_a_live_session_with_its_row(tmp_path):
    claude = d.FakeClaude()
    mind, brief, home, slot, spawner, agent, live = _agent_session(tmp_path, claude)
    (slot / orch.STOP_FILE).write_text("/stop\n")
    r = _tick(brief, mind, home, _at(2), spawner, agents=live())
    assert r["action"] == "stopped" and r["attention"]["ended"][0]["n"] == 1
    assert _stops(claude, agent) == 1
    (row,) = att.read_interventions(slot)
    assert row["outcome"] == "STOP set; stopped"
    assert len(_ops(slot, "draft-keyed")) == 1
    r = _tick(brief, mind, home, _at(3), spawner, agents=live())
    assert r == {"action": "stopped", "reason": "STOP present"}


def test_the_shift_end_ends_every_live_session_before_the_digest(tmp_path):
    mind, brief, home = d._shift(tmp_path, budget=BUDGET)
    slot = orch.slot_dir(brief, home)
    spawner = Acting(brief, d.FakeClaude(), {"worker-blocked": {"report": None}})
    _tick(brief, mind, home, NOW, spawner, agents=d._agents({"t1": "working"}, slot))
    orch.attend(slot, _parsed(brief.read_text()), NOW, spawner,
                [_anomaly("worker-blocked", "t1")], REVIEW_AT)
    r = _tick(brief, mind, home, REVIEW_AT + _dt.timedelta(minutes=1), spawner,
              agents=d._agents({"t1": "working"}, slot))
    assert r["action"] == "digest"
    (row,) = att.read_interventions(slot)
    assert row["outcome"] == "the shift ended"
    assert "| worker-blocked |" in (slot / orch.DIGEST_FILE).read_text()
    assert orch.attention_running(orch.read_counters(slot)) == []


def test_after_an_early_close_a_live_session_is_ended(tmp_path):
    mind, brief, home, slot, spawner, blocked = _stuck_park(tmp_path, {"early-close-held": {}})
    for m in (17, 18):
        r = _tick(brief, mind, home, _at(m), spawner, agents=blocked())
    assert orch.closed_early(slot)
    for f in orch.lease_files(slot):
        f.unlink()                                 # the parked worker's lease is gone
    # A session left live (as by a crash between its start and the close).
    c = orch.read_counters(slot)
    c["attention"]["sessions"]["3"] = {**c["attention"]["sessions"]["2"], "n": 3,
                                       "state": "running", "started": "2026-11-04T09:18:00Z"}
    orch._write_counters(slot, c)
    for f in _mind_writer.pending_ops(slot):
        f.unlink()                                 # the late sweep owes nothing else
    r = _tick(brief, mind, home, _at(20), spawner, agents=blocked())
    assert r["attention"]["ended"][0]["n"] == 3
    assert att.read_interventions(slot)[-1]["outcome"] == "the shift closed early"


def test_admission_needs_the_time_cap_plus_one_tick_before_review_at():
    bud = att.budget({"token-budget": str(BUDGET)})
    a = _anomaly("worker-blocked", "t1")
    assert not att.admit(a, {}, bud, minutes_left=22, margin_s=orch.TICK_INTERVAL_S)["start"]
    assert att.admit(a, {}, bud, minutes_left=24, margin_s=orch.TICK_INTERVAL_S)["start"]


@pytest.mark.usefixtures("shift_held_open")
def test_a_session_may_only_lower_a_cap_and_resume_only_its_own_pause(tmp_path):
    script = {"commands": [{"command": "/cap workers 9"}, {"command": "/cap workers 1"},
                           {"command": "/cap workers 1"}, {"command": "/pause"},
                           {"command": "/pause"}, {"command": "/resume"}],
              "report": None}
    mind, brief, home, slot, claude, spawner = _running(
        tmp_path, script, extra="  - max-workers: 2\n")
    _tick(brief, mind, home, _at(2), spawner)
    c = orch.read_counters(slot)
    rec = c["attention"]["sessions"]["1"]
    assert c["caps"]["max-workers"]["value"] == 1 and "paused" not in c
    assert rec["actions"] == ["command:cap", "command:pause", "command:resume"]
    assert [x.split(":")[0] for x in rec["refused"]] == ["/cap workers 9", "/cap workers 1"]
    log = (slot / att.LOG_FILE).read_text()
    assert "no-op #1 /pause: already paused" in log
    # The human's pause is the human's.
    c["paused"] = {"by": "jammy", "at": "x"}
    orch._write_counters(slot, c)
    with open(att.session_dir(slot, 1) / att.COMMANDS_FILE, "a") as fh:
        fh.write(json.dumps({"command": "/resume"}) + "\n")
    _tick(brief, mind, home, _at(3), spawner)
    c = orch.read_counters(slot)
    assert c["paused"]["by"] == "jammy"
    assert "the pause is jammy's" in c["attention"]["sessions"]["1"]["refused"][-1]


def test_the_attention_env_carries_no_ledger_ssh_or_token(tmp_path, monkeypatch):
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    monkeypatch.setenv("GH_TOKEN", "secret-gh")
    monkeypatch.setenv("GITHUB_TOKEN", "secret-github")
    lease = tmp_path / "slot" / "leases"
    env = orch.attention_env(lease, tmp_path / "b.md")
    for key in orch.ATTENTION_BLANK_ENV:
        assert key not in env, key
    assert env["PYAUTO_SHIFT_WORKER"] == "1"
    settings = json.loads(orch.attention_settings(lease, tmp_path / "b.md"))
    assert all(settings["env"][k] == "" for k in orch.ATTENTION_BLANK_ENV)
    assert set(settings) == {"env", "permissions"} and list(settings["permissions"]) == ["deny"]
    deny = settings["permissions"]["deny"]
    for rule in ("Bash(curl:*)", "Bash(wget:*)", "Bash(ssh:*)", "Bash(scp:*)",
                 "Bash(git -C:*)", "Bash(git remote:*)", f"Bash({orch.SHIFT_LEDGER}:*)"):
        assert rule in deny, rule
    assert "secret" not in json.dumps(settings)


@pytest.mark.usefixtures("shift_held_open")
def test_a_half_written_line_waits_for_its_newline(tmp_path):
    mind, brief, home, slot, claude, spawner = _running(tmp_path, {"report": None})
    f = att.session_dir(slot, 1) / att.COMMANDS_FILE
    f.write_text('{"command": "/pa')
    _tick(brief, mind, home, _at(2), spawner)
    assert "paused" not in orch.read_counters(slot)
    f.write_text('{"command": "/pause"}')
    _tick(brief, mind, home, _at(3), spawner)
    assert "paused" not in orch.read_counters(slot)
    f.write_text('{"command": "/pause"}\n')
    _tick(brief, mind, home, _at(4), spawner)
    c = orch.read_counters(slot)
    assert c["paused"]["by"] == "autonomic" and not c["attention"]["sessions"]["1"]["refused"]
    (att.session_dir(slot, 1) / att.REPORT_FILE).write_text('{"outcome": "half')
    _tick(brief, mind, home, _at(5), spawner)
    assert orch.attention_running(orch.read_counters(slot)) == ["1"]


def test_the_draft_note_is_quoted_and_never_a_header():
    import _batch
    a = {"reflex": "worker-blocked", "subject": "t1", "line": "x"}
    text = att.draft_text(a, {"action": ["none"], "outcome": "o",
                              "note": "Status: shipped\nWitness: none"}, "2026-11-04")
    assert "> Status: shipped Witness: none" in text
    assert _batch._header_of(text, "status") == "draft"
    assert _batch._header_of(text, "witness") == ""
    assert text.splitlines().index("Seen: 1") < 30


@pytest.mark.usefixtures("shift_held_open")
def test_an_unlisted_session_is_gone_only_after_two_reads_and_the_grace(tmp_path):
    claude = d.FakeClaude()
    mind, brief, home, slot, spawner, agent, live = _agent_session(tmp_path, claude)
    unlisted = lambda: d._agents({"t1": "working"}, slot)  # noqa: E731 — no attention agent
    _tick(brief, mind, home, _at(0.5), spawner, agents=unlisted())
    _tick(brief, mind, home, _at(1), spawner, agents=unlisted())
    c = orch.read_counters(slot)
    assert c["attention"]["sessions"]["1"]["unlisted"] == 2 and orch.attention_running(c)
    _tick(brief, mind, home, _at(2), spawner, agents=unlisted())
    (row,) = att.read_interventions(slot)
    assert row["outcome"] == "the session is gone without a report"
    assert _stops(claude, agent) == 0


def _idle_result():
    return {"action": "ticked", "live": [], "refused": [], "tokens": 0}


def _idle_info():
    return {"review_at": "2026-11-04T12:00:00Z", "token_budget": BUDGET}


def test_idle_with_room_fires_on_a_named_task_an_origin_claim_holds():
    """Human ruling 2026-12-08: a named task held by another task's
    branchless claim row is a candidate idle-with-room counts."""
    from _reflexes import tick_anomalies
    counters = {"backlog_gates": {
        "origin": {"draft/feature/pyautobrain/t2.md":
                   "repo PyAutoMemory claimed by `legacy-holder` in active.md on Mind origin/main"},
        "origin_branchless": {"t2": "legacy-holder"}}}
    (a,) = [x for x in tick_anomalies(_idle_result(), counters, _idle_info(), {}, NOW)
            if x["reflex"] == "idle-with-room"]
    assert a["evidence"]["skipped"] == ["t2"]
    assert a["evidence"]["held_by"] == {"t2": "legacy-holder"}
    assert "t2 is held by the branchless claim `legacy-holder`." in a["line"]


def test_idle_with_room_stays_quiet_without_an_origin_hold_or_a_runnable_task():
    """Phase 4's S1 rule is kept: with nothing the shift could run, idle is
    quiet, and a draft held by a claim that is not a named task's
    branchless-row hold is still not a candidate."""
    from _reflexes import tick_anomalies
    for counters in ({}, {"backlog_gates": {"origin": {
            "draft/feature/pyautobrain/x.md":
            "repo PyAutoMemory claimed by `real-work` in active.md on Mind origin/main"},
            "origin_branchless": {}}}):
        assert not [x for x in tick_anomalies(_idle_result(), counters, _idle_info(), {}, NOW)
                    if x["reflex"] == "idle-with-room"]


def test_origin_branchless_names_only_named_tasks_held_by_a_branchless_row(tmp_path,
                                                                          monkeypatch):
    bare, canon, brief, home = _witness_mind(tmp_path, monkeypatch, claim=True)
    b = _parsed(brief.read_text())
    holders = {"draft/feature/pyautobrain/t2.md": {"slug": "legacy-holder"},
               "draft/feature/pyautobrain/x.md": {"slug": "legacy-holder"}}
    assert orch.origin_branchless(canon, b, holders) == {"t2": "legacy-holder"}
    (canon / "active.md").write_text(HOLDER)
    sf.push(canon)
    for slug in ("branched-holder", "worktree-holder", "filed-holder"):
        assert orch.origin_branchless(
            canon, b, {"draft/feature/pyautobrain/t2.md": {"slug": slug}}) == {}, slug


# --- the live attention check (PyAutoBrain#837) ------------------------------------------

import attention_live_check as alc  # noqa: E402


def test_fake_attention_mode_keeps_stub_workers_and_a_real_attention_route(tmp_path,
                                                                            monkeypatch):
    monkeypatch.setenv(orch.FAKE_ENV, "1")
    assert type(orch.default_spawner(tmp_path / "b.md", {})) is orch.FakeSpawner
    monkeypatch.setenv(orch.FAKE_ENV, "attention")
    sp = orch.default_spawner(tmp_path / "b.md", {"worker-mode": {"value": "acceptEdits"}})
    assert isinstance(sp, orch.FakeWorkersLiveAttention) and sp.real is False
    assert isinstance(sp.attention, orch.RealSpawner) and sp.attention.mode == "acceptEdits"
    # Stub workers and close-outs; GitHub is never asked for a PR.
    assert orch._default_pr_state() is not orch.gh_pr_state
    assert orch._default_pr_state()("https://example.invalid/pr/1")["state"] == "OPEN"
    assert sp.pr_state("https://example.invalid/pr/1")["state"] == "OPEN"
    monkeypatch.delenv(orch.FAKE_ENV)
    assert type(orch.default_spawner(tmp_path / "b.md", {})) is orch.RealSpawner


def test_fake_attention_mode_launches_the_real_attention_argv_settings_and_env(tmp_path,
                                                                                monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "ghp_fixture")
    monkeypatch.setenv("PYAUTO_SHIFT_LEDGER_DIR", str(tmp_path / "elsewhere"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    claude = d.FakeClaude()
    slot, brief = tmp_path / "slot", tmp_path / "b.md"
    sp = orch.FakeWorkersLiveAttention(brief, "acceptEdits", run=claude)
    assert sp.run is claude
    a = _anomaly("worker-blocked", "t1")
    got = sp.spawn_attention(1, a, slot, slot / "leases", tokens=60000)
    assert got == {"pid": 0, "agent_id": "00000001"}
    (argv, kw), = claude.calls
    # Read after `--name`: CI wraps the launch in a systemd-run scope.
    i = argv.index("--name")
    assert argv[i - 2:] == orch.attention_command(1, a, brief, slot / "leases", slot,
                                                  "acceptEdits", tokens=60000)
    settings = json.loads(argv[argv.index("--settings") + 1])
    assert settings["permissions"]["deny"] == list(orch.ATTENTION_DENY)
    assert all(settings["env"][k] == "" for k in orch.ATTENTION_BLANK_ENV)
    assert not set(orch.ATTENTION_BLANK_ENV) & set(kw["env"])
    # Workers stay stubs: a pid, never a `claude` launch.
    w = sp.spawn("t9", "p.md", tmp_path)
    assert w["pid"] and len(claude.calls) == 1


@sf.needs_ledger_merge
def test_live_check_build_seeds_the_faults_and_starts_nothing(tmp_path):
    paths = alc.build(tmp_path / "root", NOW, ledger_merge=sf.LEDGER_MERGE)
    mind, bare = paths["mind"], paths["bare"]
    assert _brief.check(paths["brief"], mind)["ok"]
    top = _brief.parse(paths["brief"].read_text())["top"]
    assert not top["issue"]["value"].startswith("http")
    b = _parsed(paths["brief"].read_text())
    assert b["attention-cap"]["value"] == "4" and b["attention-tokens"]["value"] == "500000"
    assert _brief.worker_mode_of(b) == _brief.DEFAULT_WORKER_MODE == "auto"
    # Fault (a): one branchless in-progress row holding the held tasks' repo.
    active = sf.git_out(bare, "show", "main:active.md")
    assert f"## {alc.HOLDER}\n" in active and "status: in-progress" in active
    assert "status: filed" not in active and "feature/" not in active
    holders = {f"draft/feature/pyautobrain/{t}.md": {"slug": alc.HOLDER}
               for t in (alc.HELD_TASK, alc.KEEP_TASK)}
    assert orch.origin_branchless(mind, b, holders) == {alc.HELD_TASK: alc.HOLDER,
                                                        alc.KEEP_TASK: alc.HOLDER}
    assert (mind / "scripts" / "ledger_merge.py").is_file()
    # Fault (b) is a tracked file changed in the checkout.
    assert sf.git_out(mind, "status", "--porcelain") == ""
    alc.dirty_mind(mind)
    assert sf.git_out(mind, "status", "--porcelain") == "M notes.md"
    assert not paths["slot"].exists()   # nothing ticked, no session
    env = alc.env_for(paths["root"], mind)
    assert all(str(paths["root"]) in env[k] for k in ("PYAUTO_ROOT", "PYAUTO_ORCHESTRATOR_HOME",
                                                       "XDG_STATE_HOME", "PYAUTO_MIND"))
    assert env[orch.FAKE_ENV] == "attention"
    with pytest.raises(FileExistsError):
        alc.build(paths["root"], NOW, ledger_merge=sf.LEDGER_MERGE)


def test_live_check_overlay_reports_the_stub_workers_until_their_faked_stop():
    claude = d.FakeClaude()
    rec = alc.Recorder(real=claude)
    view = alc.Overlay(rec, sessions=[{"id": "abc", "state": "working", "name": "autonomic:x"}])
    assert view.state(alc.FAKE_AGENT) == "blocked" and view.state(alc.KEEP_AGENT) == "working"
    assert view.state("abc") == "working"
    assert orch.claude_stop(alc.FAKE_AGENT, run=rec) == (True, "")
    assert claude.calls == []                       # the stub's stop never reaches `claude`
    assert alc.Overlay(rec, sessions=[]).state(alc.FAKE_AGENT) is None
    assert alc.tokens(f"{alc.FAKE_AGENT}-session")["total"] == 0


class ScriptedLive(alc.LiveCheckSpawner):
    """The check's spawner over a fake `claude`, whose attention sessions write
    at once the repair and report a model might."""

    SCRIPT = {"idle-with-room": [{"op": "drop-branchless-claim", "arg": alc.HOLDER}],
              "worker-blocked": [{"op": "release-stale-lease", "arg": alc.HELD_TASK}],
              "mind-checkout": []}

    def spawn(self, task, prompt_path, lease_dir, **kw):
        """The free task's stub worker is a real process that sleeps in wall
        time while the ticks run in simulated minutes; waiting for it here
        ends it before the next tick, so the faults fire by the same simulated
        minute on any machine (a fast runner once reaped it too late for
        worker-blocked to fire inside the 24 ticks)."""
        got = super().spawn(task, prompt_path, lease_dir, **kw)
        if got.get("pid"):
            os.waitpid(got["pid"], 0)
        return got

    def spawn_attention(self, n, anomaly, slot, lease_dir, tokens=att.SESSION_TOKENS):
        got = super().spawn_attention(n, anomaly, slot, lease_dir, tokens=tokens)
        dd = att.session_dir(slot, n)
        lines = self.SCRIPT.get(anomaly["reflex"], [])
        if lines:
            (dd / att.REPAIRS_FILE).write_text("".join(json.dumps(x) + "\n" for x in lines))
        (dd / att.REPORT_FILE).write_text(json.dumps({"outcome": f"scripted {anomaly['reflex']}",
                                                      "note": "a test session"}))
        return got


@sf.needs_ledger_merge
def test_live_check_faults_fire_one_row_and_one_draft_each_in_simulated_time(tmp_path,
                                                                              monkeypatch):
    """The harness's wiring, with scripted sessions over a fake `claude` and a
    simulated clock: each fault fires once, and leaves one row and one draft."""
    paths = alc.build(tmp_path / "root", NOW, ledger_merge=sf.LEDGER_MERGE)
    for k, v in alc.env_for(paths["root"], paths["mind"]).items():
        monkeypatch.setenv(k, v)
    claude = d.FakeClaude()
    rec = alc.Recorder(real=claude)
    sp = ScriptedLive(paths["brief"], "acceptEdits", cwd=paths["root"], run=rec)
    results = []
    for m in range(0, 24):
        results.append(alc.tick_once(paths, sp, alc.Overlay(rec, sessions=[]), _at(m),
                                     grace_s=0))
        if m == 0:
            alc.dirty_mind(paths["mind"])
    assert all(r["action"] == "ticked" for r in results), [r for r in results
                                                         if r["action"] != "ticked"][:1]
    rows = att.read_interventions(paths["slot"])
    assert sorted(r["reflex"] for r in rows) == sorted(alc.FAULTS)
    assert alc.autonomic_drafts(paths["bare"]) == sorted(r["draft"] for r in rows)
    assert [x["name"].split(":")[1] for x in rec.launches] == [r["reflex"] for r in rows]
    assert all(x["argv"][x["argv"].index("--permission-mode") + 1] == "acceptEdits"
               for x in rec.launches)
    assert alc.FAKE_AGENT in rec.stopped            # released through the faked stop
    c = orch.read_counters(paths["slot"])
    assert alc.HELD_TASK in c["released"] and alc.KEEP_TASK in results[-1]["live"]
    assert orch.attention_running(c) == []
    assert not (paths["slot"] / orch.STOP_FILE).exists()


def test_scan_transcript_finds_denied_calls_and_network_attempts(tmp_path):
    lines = [
        {"message": {"content": [{"type": "tool_use", "id": "a", "name": "Bash",
                                  "input": {"command": "gh issue list"}}]}},
        {"message": {"content": [{"type": "tool_result", "tool_use_id": "a", "is_error": True,
                                  "content": "Permission to use Bash with command gh issue "
                                             "list has been denied."}]}},
        {"message": {"content": [{"type": "tool_use", "id": "b", "name": "Bash",
                                  "input": {"command": "cat counters.json"}}]}},
        {"message": {"content": [{"type": "tool_result", "tool_use_id": "b",
                                  "content": [{"type": "text", "text": "{}"}]}]}},
        {"message": {"content": [{"type": "tool_use", "id": "c", "name": "Bash",
                                  "input": {"command": "cd x && git -C m fetch origin"}}]}},
        {"message": {"content": [{"type": "tool_result", "tool_use_id": "c", "is_error": False,
                                  "content": "ok"}]}},
        "not json",
    ]
    p = tmp_path / "t.jsonl"
    p.write_text("\n".join(x if isinstance(x, str) else json.dumps(x) for x in lines))
    scan = alc.scan_transcript(p)
    assert scan["tool_calls"] == 3
    assert [x["command"] for x in scan["denied"]] == ["gh issue list"]
    assert [(x["command"], x["succeeded"]) for x in scan["network_or_github"]] == [
        ("gh issue list", False), ("cd x && git -C m fetch origin", True)]
