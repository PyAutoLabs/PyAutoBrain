"""A shift that names Remodelling reviews: order, limits, results and safety."""

import datetime as _dt
import json
import subprocess
import sys

import pytest

import _shift_fixtures as sf
import test_physiology_allocate as pa
import test_remodelling_findings as history
from _shift_fixtures import NOW
import _brief
import _digest
import _mind_writer
import _orchestrator as orch
import _reviews

LIBRARY = "library_a"


class Agents:
    """The CLI's view of the review sessions a test starts."""

    def __init__(self):
        self.states = {}

    def known(self):
        return True

    def state(self, agent):
        return self.states.get(agent)

    def session_of(self, agent):
        return agent


class Spawner(orch.FakeSpawner):
    """Stub workers, and review sessions the test finishes by hand."""

    def __init__(self, agents, stop_rc=0, **kw):
        super().__init__(seconds=0.05, **kw)
        self.agents, self.stop_rc = agents, stop_rc
        self.workers, self.reviews, self.stopped = [], [], []

    def spawn(self, task, *args, **kw):
        self.workers.append(task)
        return super().spawn(task, *args, **kw)

    def spawn_review(self, rec, slot, lease_dir):
        _reviews.session_dir(slot, rec["n"]).mkdir(parents=True)
        self.reviews.append(rec["name"])
        agent = f"review{rec['n']}"
        self.agents.states[agent] = "working"
        return {"agent_id": agent}

    def run(self, argv, **kw):
        self.stopped.append(argv[-1])
        return subprocess.CompletedProcess(argv, self.stop_rc, "", "no such session")


class Shift:
    """Growth beside Remodelling, with one library that has a known finding."""

    def __init__(self, tmp_path, tasks=(), crash=(), reviews=1, stop_rc=0, share=50, **limits):
        repo = tmp_path / LIBRARY
        repo.mkdir()
        self.library = history.History(repo)
        for n in range(3, 3 + reviews - 1):
            self.library.edits.append(history.commit(repo, history.pair(n)))
        sf.git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        limits = {"budget": 2_000_000, "workers": 2, "sessions": 6, **limits}
        self.mind, self.brief, self.home = pa._shift(
            tmp_path, tasks or ["none"], [], shares=(100 - share, share), **limits)
        (self.mind / "repos.yaml").write_text(
            f"repos:\n  {LIBRARY}:\n    github: example-org/{LIBRARY}\n")
        text = self.brief.read_text()
        head, rest = text.split("    - homeostasis:\n")
        tail = rest[rest.index("  - review-minutes:"):]
        if not tasks:
            head = head.replace("      - tasks:\n" + pa._lines(["none"]) + "\n", "")
        tips = self.library.edits[-reviews:]
        self.names = [f"{LIBRARY} {self.library.base[:12]}..{tip[:12]}" for tip in tips]
        named = "".join(f"        - {name}\n" for name in self.names[:1])
        self.brief.write_text(
            f"{head}    - remodelling:\n      - share: {share}\n      - reviews:\n{named}{tail}")
        self.agents = Agents()
        self.spawner = Spawner(self.agents, stop_rc, crash=set(crash))
        self.used = 1000

    @property
    def slot(self):
        return orch.slot_dir(self.brief, self.home)

    @property
    def counters(self):
        return orch.read_counters(self.slot)

    def tick(self, minutes):
        return orch.tick(
            self.brief, self.mind, home=self.home, now=NOW + _dt.timedelta(minutes=minutes),
            grace_s=0, spawner=self.spawner, agents=self.agents, tokens=lambda _s: self.used)

    def finish(self, n=1, change=None, decision="propose"):
        """Write what a reviewer would, as its last act."""
        given = history.review(
            self.library.repo, self.library.base, self.library.edits[-1],
            self.library.edits[:2], decision=decision)
        if change:
            change(*given)
        folder = _reviews.session_dir(self.slot, n)
        for name, value in zip((_reviews.REPORT_FILE, _reviews.ASSESSMENT_FILE), given):
            (folder / name).write_text(json.dumps(value))

    def queued(self):
        ops = _mind_writer.pending_ops(self.slot)
        return [json.loads(p.read_text()) if hasattr(p, "read_text") else p for p in ops]

    def digest(self):
        return _digest.review_lines(_brief.parse(self.brief.read_text())["brief"], self.counters)

    def lines(self):
        """The digest's lines without the closing `- next:`."""
        *lines, last = self.digest()
        assert last.startswith("- next: ")
        return lines


def test_the_brief_is_one_the_check_accepts(tmp_path):
    shift = Shift(tmp_path, tasks=["t1"])
    result = _brief.check(shift.brief, shift.mind)
    assert result["ok"], result["errors"]
    text = shift.brief.read_text()
    shift.brief.write_text(text.replace(shift.names[0], f"{LIBRARY} {'0' * 12}..{'1' * 12}"))
    assert any("fetch full history" in e for e in _brief.check(shift.brief, shift.mind)["errors"])


def test_witness_a_mixed_shift_recovers_then_reviews_without_a_pr_worker(tmp_path):
    """Recovery first, then a shift with no room, then one permitted review."""
    shift = Shift(tmp_path, tasks=["t1", "t2"], crash=["t1"], workers=1)
    name = shift.names[0]
    shift.tick(0)
    assert shift.spawner.workers == ["t1"] and shift.spawner.reviews == []
    assert "waiting" in shift.counters["review_holds"][name]
    pa._wait_exit(shift.slot)

    # The crashed worker is sent again before the review gets a turn.
    shift.spawner.crash.clear()
    minute = 3
    while len(shift.spawner.workers) < 3 and minute < 30:
        shift.tick(minute)
        pa._wait_exit(shift.slot)
        assert shift.spawner.reviews == []
        minute += 3
    assert sorted(shift.spawner.workers) == ["t1", "t1", "t2"]

    out = shift.tick(minute)
    assert out["reviews"]["started"] == name and shift.spawner.reviews == [name]
    assert len(shift.spawner.workers) == 3
    record = shift.counters["reviews"][name]
    assert record["state"] == "running" and not list((shift.slot / "leases").glob("*review*"))
    assert shift.counters["sessions"] == 4

    shift.finish()
    shift.used = 1234
    out = shift.tick(minute + 3)
    assert out["reviews"]["ended"][0]["end"] == "finished"
    assert shift.spawner.stopped == ["review1"]
    counters = shift.counters
    assert counters["reviews"][name]["findings"] == {"preserve": 0, "defer": 0, "propose": 1}
    assert counters["closeouts"] == {} and _digest.merged_prs(counters) == []
    totals = _digest.process_totals(
        counters, _brief.parse(shift.brief.read_text())["brief"])["remodelling"]
    assert (totals["sessions"], totals["tokens"], totals["merges"]) == (1, 1234, 0)
    line, ruling = shift.lines()
    assert line.startswith(f"- {name} — completed: 1 proposed") and "1,234 tokens" in line
    assert "waiting for your ruling: chain_a.py and chain_b.py" in ruling
    # Tried once: later ticks never start it again.
    shift.tick(minute + 6)
    assert shift.spawner.reviews == [name]


def running(tmp_path, **options):
    shift = Shift(tmp_path, **options)
    assert shift.tick(0)["reviews"]["started"] == shift.names[0]
    return shift


def test_a_finished_review_queues_one_op_for_the_mind_writer(tmp_path, monkeypatch):
    shift = running(tmp_path)
    queued = []
    monkeypatch.setattr(orch._mind_writer, "queue_op", lambda _dir, op: queued.append(op))
    shift.finish()
    shift.tick(3)
    (op,) = [op for op in queued if op["op"] == "jsonl-upsert" and "remodelling" in op["path"]]
    assert op["path"] == "batches/remodelling/findings.jsonl"
    assert op["row"]["id"] == history.ID
    assert op["row"]["reviews"][0]["reviewer"] == f"shift {shift.slot.name}"
    assert op["row"]["rulings"] == []
    assert not [op for op in queued if str(op.get("path", "")).startswith("draft/")]


def test_a_review_that_finds_nothing_is_still_a_result(tmp_path):
    shift = running(tmp_path)
    shift.finish(change=lambda _report, assessment: assessment["findings"].clear())
    shift.tick(3)
    (line,) = shift.lines()
    assert "completed: 0 proposed, 0 deferred, 0 preserved, 1 leads not assessed" in line


@pytest.mark.parametrize("change, message", [
    (lambda report, _: report.update(tip="0" * 40), "other commits"),
    (lambda report, _: report["leads"][0]["events"].pop(), "refused"),
    (lambda _, assessment: assessment.pop("findings"), "refused"),
    (lambda report, _: report.update(leads=7), "refused"),
])
def test_a_result_that_does_not_check_out_records_nothing(tmp_path, change, message):
    shift = running(tmp_path)
    shift.finish(change=change)
    assert shift.tick(3)["action"] == "ticked"
    (line,) = shift.lines()
    assert "no result" in line and message in line
    assert shift.counters["reviews"][shift.names[0]]["state"] == "ended"


def test_each_limit_holds_a_review_and_says_why(tmp_path):
    cases = {
        "tokens were left in the shift": {"budget": 400_000},
        "its share held fewer": {"budget": 900_000},
        "its share of sessions": {"sessions": 1, "share": 40},
    }
    for n, (why, limits) in enumerate(cases.items()):
        folder = tmp_path / str(n)
        folder.mkdir()
        shift = Shift(folder, **limits)
        shift.tick(0)
        assert shift.spawner.reviews == [], why
        assert why in shift.lines()[0], shift.lines()


def test_no_review_starts_too_late_or_while_paused(tmp_path):
    shift = Shift(tmp_path)
    shift.tick(180 - _reviews.MINUTES)
    assert "minutes were left" in shift.lines()[0]
    counters = shift.counters
    counters["paused"] = {"by": "human"}
    orch._write_counters(shift.slot, counters)
    shift.tick(3)
    assert "paused" in shift.lines()[0] and shift.spawner.reviews == []


def test_a_claimed_library_is_left_alone(tmp_path, monkeypatch):
    shift = Shift(tmp_path)
    claims = {"drafts": set(), "active": set(), "sections": {},
              "repos": {orch._repo_key(LIBRARY): (LIBRARY, "someones-task")}}
    monkeypatch.setattr(orch, "origin_claims", lambda *a, **k: claims)
    shift.tick(0)
    assert "claimed by someones-task" in shift.lines()[0]
    monkeypatch.setattr(orch, "origin_claims", lambda *a, **k: {"error": "unreadable"})
    shift.tick(3)
    assert "could not be read" in shift.lines()[0] and shift.spawner.reviews == []


@pytest.mark.parametrize("state, minutes, used, end", [
    ("working", _reviews.MINUTES, 1000, "45-minute cap"),
    ("working", 3, _reviews.TOKENS, "token cap"),
    ("done", 3, 1000, "ended without a report"),
])
def test_a_review_ends_at_its_caps_or_with_its_session(tmp_path, state, minutes, used, end):
    shift = running(tmp_path)
    shift.agents.states["review1"], shift.used = state, used
    shift.tick(minutes)
    assert end in shift.lines()[0] and "left no assessment" in shift.lines()[0]
    assert shift.spawner.stopped == (["review1"] if state == "working" else [])


def test_a_stop_that_fails_is_retried_then_named(tmp_path):
    shift = running(tmp_path, stop_rc=1)
    shift.finish()
    shift.tick(3)
    assert shift.counters["reviews"][shift.names[0]]["state"] == "stop_failed"
    shift.tick(6)
    shift.tick(9)
    assert shift.counters["reviews"][shift.names[0]]["state"] == "ended"
    assert "claude stop review1" in "\n".join(shift.lines())


def test_a_task_that_needs_the_slot_takes_it_from_the_review(tmp_path):
    shift = running(tmp_path, workers=1)
    text = shift.brief.read_text()
    path = "draft/feature/pyautobrain/none.md"
    shift.brief.write_text(text.replace("      - share: 50\n",
                                        f"      - share: 50\n      - tasks:\n        - {path}\n", 1))
    out = shift.tick(3)
    assert "needed its worker slot" in out["reviews"]["ended"][0]["end"]
    assert out["startable"] == ["none"] and shift.spawner.workers == []
    shift.tick(6)
    assert shift.spawner.workers == ["none"]


def test_a_running_review_holds_the_close_and_ends_with_the_shift(tmp_path, monkeypatch):
    stopped = []

    def stop(agent, run=None):
        stopped.append(agent)
        return True, ""

    monkeypatch.setattr(orch, "claude_stop", stop)
    shift = running(tmp_path)
    counters = shift.counters
    ready = {"action": "ticked"}
    assert not orch.early_close_ready(shift.slot, counters, ready)
    counters["reviews"][shift.names[0]]["state"] = "ended"
    assert orch.early_close_ready(shift.slot, counters, ready)
    shift.finish()
    assert shift.tick(181)["action"] == "digest"
    assert stopped == ["review1"]
    text = (shift.slot / orch.DIGEST_FILE).read_text()
    assert "Remodelling (architecture orchestrator)" in text and "completed: 1 proposed" in text


def test_the_kill_switch_ends_a_review(tmp_path):
    shift = running(tmp_path)
    (shift.slot / orch.STOP_FILE).write_text("")
    assert shift.tick(3)["reviews"]["ended"][0]["end"] == "STOP set"
    assert shift.spawner.stopped == ["review1"]


def test_shifts_without_the_block_and_shadow_shifts_run_no_review(tmp_path, monkeypatch):
    shift = Shift(tmp_path)
    text = shift.brief.read_text()
    shift.brief.write_text(text + "  - shadow: yes\n")
    assert shift.tick(0)["action"] == "shadow"
    assert shift.spawner.reviews == [] and "reviews" not in shift.counters
    plain = tmp_path / "plain"
    mind, brief, home = pa._shift(plain, ["t1"], ["g1"])
    monkeypatch.setattr(_reviews, "start", lambda *a, **k: pytest.fail("started"))
    assert "reviews" not in orch.tick(brief, mind, home=home, now=NOW, grace_s=0,
                                      spawner=orch.FakeSpawner(seconds=0.05))


def test_a_failed_launch_and_a_dry_shift_are_results_too(tmp_path):
    shift = Shift(tmp_path)

    def broken(*_args):
        raise RuntimeError("no login")

    shift.spawner.spawn_review = broken
    shift.tick(0)
    shift.tick(3)
    assert "it could not start; no login" in shift.lines()[0]
    # It used no session.
    assert shift.counters["sessions"] == 0
    brief = _brief.parse(shift.brief.read_text())["brief"]
    assert orch.process_used(brief, shift.counters)["remodelling"]["sessions"] == 0
    (tmp_path / "dry").mkdir()
    dry = Shift(tmp_path / "dry")
    dry.spawner = orch.FakeSpawner(seconds=0.05)
    dry.tick(0)
    dry.tick(3)
    assert "no session ran" in dry.lines()[0]


def test_the_session_is_told_its_range_and_denied_every_write(tmp_path):
    shift = running(tmp_path)
    rec = shift.counters["reviews"][shift.names[0]]
    argv = orch.review_command(rec, shift.brief, shift.slot / "leases", shift.slot, "auto")
    settings = json.loads(argv[argv.index("--settings") + 1])
    deny = settings["permissions"]["deny"]
    assert set(orch.ATTENTION_DENY) < set(deny)
    assert {"Edit", "Agent", "Bash(git commit:*)", "Bash(git push:*)", "Bash(gh:*)"} <= set(deny)
    assert settings["env"]["PYAUTO_SHIFT_LEDGER_DIR"] == settings["env"]["GH_TOKEN"] == ""
    prompt = argv[-1]
    assert f"{rec['base']} {rec['tip']} --commits 1000 --files 3000" in prompt
    assert str(_reviews.session_dir(shift.slot, 1)) in prompt
    discovery = prompt.split("`python3 ")[1].split(" ")[0]
    helped = subprocess.run([sys.executable, discovery, "--help"], capture_output=True)
    assert helped.returncode == 0


def two_libraries(tmp_path):
    shift = Shift(tmp_path, budget=4_000_000)
    (first,) = shift.names
    subprocess.run(["cp", "-r", tmp_path / LIBRARY, tmp_path / "library_b"], check=True)
    second = first.replace(LIBRARY, "library_b")
    repos = shift.mind / "repos.yaml"
    repos.write_text(repos.read_text() + "  library_b:\n    github: example-org/library_b\n")
    text = shift.brief.read_text()
    shift.brief.write_text(text.replace(first, f"{first}\n        - {second}"))
    return shift, first, second


def test_reviews_run_one_at_a_time_and_hold_their_tokens(tmp_path):
    shift, first, second = two_libraries(tmp_path)
    shift.tick(0)
    shift.tick(3)
    assert shift.spawner.reviews == [first]
    assert shift.counters["review_holds"] == {second: "another review was running"}
    # The cap is held until the session's own figure passes it, then given back.
    assert orch._committed_tokens(shift.counters) == _reviews.TOKENS
    shift.finish()
    out = shift.tick(6)
    assert out["reviews"]["ended"][0]["name"] == first
    assert shift.spawner.reviews == [first, second]
    assert orch._committed_tokens(shift.counters) == _reviews.TOKENS + shift.used
    brief = _brief.parse(shift.brief.read_text())["brief"]
    assert orch.process_used(brief, shift.counters)["remodelling"]["sessions"] == 2


def test_the_shifts_end_does_not_wait_for_a_stop_that_fails(tmp_path, monkeypatch):
    shift = running(tmp_path)
    monkeypatch.setattr(orch, "claude_stop", lambda agent, run=None: (False, "no answer"))
    assert shift.tick(181)["action"] == "digest"
    assert shift.counters["reviews"][shift.names[0]]["state"] == "ended"
    assert "claude stop review1" in "\n".join(shift.lines())


def test_a_task_waiting_on_the_human_does_not_hold_a_review(tmp_path, monkeypatch):
    shift = Shift(tmp_path)
    monkeypatch.setattr(orch, "prm_waits", lambda *a, **k: {"draft/a/b/mine.md": "green PR"})
    out = shift.tick(0)
    assert out["startable"] == ["mine"] and shift.spawner.reviews == shift.names


def test_one_launch_is_tried_a_tick(tmp_path):
    shift, first, second = two_libraries(tmp_path)
    tried = []

    def broken(rec, *_args):
        tried.append(rec["name"])
        raise RuntimeError("no login")

    shift.spawner.spawn_review = broken
    shift.tick(0)
    assert tried == [first]
    assert shift.counters["review_holds"] == {second: "another review could not start"}
    shift.tick(3)
    assert tried == [first, second] and shift.counters["sessions"] == 0


def test_an_expired_login_holds_the_launch(tmp_path):
    shift = Shift(tmp_path)
    shift.spawner.real = True
    shift.spawner.login_probe = lambda: {"state": "expired"}
    shift.tick(0)
    assert "login had expired" in shift.lines()[0] and shift.spawner.reviews == []
    shift.spawner.login_probe = lambda: {"state": "ok"}
    shift.tick(3)
    assert shift.spawner.reviews == shift.names


def test_a_task_another_limit_refuses_leaves_the_review_alone(tmp_path):
    shift = running(tmp_path, workers=1)
    text = shift.brief.read_text()
    shift.brief.write_text(text.replace(
        "      - share: 50\n",
        "      - share: 50\n      - tasks:\n        - draft/feature/pyautobrain/none.md\n", 1))
    shift.spawner.real = True
    shift.spawner.login_probe = lambda: {"state": "ok"}
    out = orch.tick(shift.brief, shift.mind, home=shift.home, now=NOW + _dt.timedelta(minutes=3),
                    grace_s=0, spawner=shift.spawner, agents=shift.agents,
                    tokens=lambda _s: 1000, token_reserve=5_000_000)
    assert "token" in out["refused"][0]["why"] and shift.spawner.stopped == []
    assert shift.counters["reviews"][shift.names[0]]["state"] == "running"


def test_a_launched_session_is_on_record_at_once(tmp_path, monkeypatch):
    shift, first, _ = two_libraries(tmp_path)
    write = orch._write_counters
    seen = []

    def spy(slot, counters):
        write(slot, counters)
        rec = (counters.get("reviews") or {}).get(first) or {}
        seen.append((rec.get("agent_id"), "review-1" in counters["usage"]))
        if rec.get("agent_id"):
            raise KeyboardInterrupt

    monkeypatch.setattr(orch, "_write_counters", spy)
    with pytest.raises(KeyboardInterrupt):
        shift.tick(0)
    assert seen[-1] == ("review1", True)
    assert shift.counters["reviews"][first]["agent_id"] == "review1"


def test_a_fault_in_a_review_never_breaks_the_tick(tmp_path, monkeypatch):
    shift = Shift(tmp_path, tasks=["t1"])

    def broken(*_args, **_kw):
        raise OSError("disk")

    monkeypatch.setattr(_reviews.pr.PROCESS, "report", broken, raising=False)
    monkeypatch.setattr(_reviews, "_hold", lambda *a, **k: "")
    out = shift.tick(0)
    assert [w["task"] for w in out["spawned"]] == ["t1"]
    assert "could not start it: OSError: disk" in shift.lines()[0]
    monkeypatch.undo()
    (tmp_path / "poll").mkdir()
    shift = running(tmp_path / "poll")
    monkeypatch.setattr(orch, "_attention_liveness", broken)
    assert shift.tick(3)["action"] == "ticked"
    assert "could not be read" in shift.counters["reviews"][shift.names[0]]["error"]


def test_a_library_a_worker_holds_is_left_alone(tmp_path, monkeypatch):
    shift = Shift(tmp_path)
    monkeypatch.setattr(orch, "_library_holder",
                        lambda _c, live, *_a: (LIBRARY, "t1") if live else None)
    live = {"t1": {"task": "t1"}}
    assert "claimed by t1" in _reviews._claimed(orch, None, {}, live, LIBRARY, NOW)
    assert _reviews._claimed(orch, None, {}, {}, LIBRARY, NOW) == ""
    monkeypatch.setattr(_reviews, "_claimed",
                        lambda _o, _c, _n, live, *_a: "held" if live == {} else "no leases")
    shift.tick(0)
    assert shift.counters["review_holds"] == {shift.names[0]: "held"}


def test_an_unread_review_never_holds_a_task(tmp_path):
    counters = {"usage": {}, "usage_unavailable": [], "tokens": 0}
    orch._measure(counters, "review-1", "x", lambda _s: None, kind="review", task="r")
    assert counters["usage_unavailable"] == []


@pytest.mark.parametrize("minutes, end", [
    ((3, 6, 9), "it could not be read"), ((3, 46), "cap"), ((3, 181), "shift")])
def test_a_review_that_cannot_be_read_is_still_stopped(tmp_path, monkeypatch, minutes, end):
    shift = running(tmp_path)

    def broken(*_args, **_kw):
        raise OSError("disk")

    monkeypatch.setattr(orch, "_attention_liveness", broken)
    stopped = []
    monkeypatch.setattr(orch, "_stop_session",
                        lambda _slot, agent, run=None: (stopped.append(agent) or False, "gone"))
    for minute in minutes[:-1]:
        shift.tick(minute)
        assert stopped == []
    shift.tick(minutes[-1])
    rec = shift.counters["reviews"][shift.names[0]]
    assert stopped == ["review1"] and rec["state"] == "ended"
    assert "stop it by hand: claude stop review1" in rec["stop_error"]
    assert shift.counters["usage"]["review-1"]["final"] is True
    if end == "it could not be read":
        assert rec["end"] == end


def test_one_bad_read_is_forgiven(tmp_path, monkeypatch):
    shift = running(tmp_path)
    real = orch._attention_liveness
    for minute in (3, 6, 9, 12, 15, 18):
        bad = minute % 6 == 3

        def read(*args, bad=bad, **kw):
            if bad:
                raise OSError("disk")
            return real(*args, **kw)

        monkeypatch.setattr(orch, "_attention_liveness", read)
        shift.tick(minute)
    assert shift.counters["reviews"][shift.names[0]]["state"] == "running"


def test_a_launch_that_timed_out_keeps_its_session_spent(tmp_path):
    shift = Shift(tmp_path)

    def slow(*_args):
        raise subprocess.TimeoutExpired("claude", 120)

    shift.spawner.spawn_review = slow
    shift.tick(0)
    assert shift.counters["sessions"] == 1 and "it could not start" in shift.lines()[0]


def test_a_loosely_spaced_name_reads_back(tmp_path):
    shift = Shift(tmp_path)
    text = shift.brief.read_text()
    shift.brief.write_text(text.replace(shift.names[0], shift.names[0].replace(" ", "   ")))
    assert _brief.check(shift.brief, shift.mind)["ok"]
    shift.tick(0)
    assert shift.spawner.reviews == shift.names
    assert shift.lines()[0].startswith(f"- {shift.names[0]} — ")
