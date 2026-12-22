"""The record of every Adaptation experiment (adaptation-pulse-insight phase 1).

`agents/physiology/_experiments.py` gives each campaign step a shift ran one
row in the Mind's `batches/experiments/experiments.jsonl`, and a shift whose
Adaptation block ran nothing one row with the reason. Fake shifts go through
the real tick, close, late sweep and Mind writer over a tmp remote. The two
past shifts are replayed from trimmed copies of their slot directories
(`fixtures/adaptation_experiments/`).
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import _shift_fixtures as sf
from _shift_fixtures import NOW, git
import _brief  # noqa: E402
import _digest  # noqa: E402
import _mind_writer as mw  # noqa: E402
import _orchestrator as orch  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
sys.path.insert(0, str(BRAIN / "bin"))
import _experiments as ex  # noqa: E402
import adaptation as cli  # noqa: E402
import process_adaptation as pa  # noqa: E402
import test_adaptation_step_executor as tse  # noqa: E402 — the 15d shift fixtures
import test_adaptation_verdict as tav  # noqa: E402 — the 15e ruling fixtures

FIXTURES = BRAIN / "tests" / "fixtures" / "adaptation_experiments"
STEP = "insight-hard-phase1"
SLOT = "2026-11-04-am"
ROW = f"{SLOT}/{STEP}"
AFTER = NOW + _dt.timedelta(hours=3)             # past the brief's review-at
REPORT = {"area": "inference", "proposed_outcome": "yes", "finding": "A beats B.",
          "evidence": ["proj_hard/results/pilot.json"], "machine": "laptop",
          "depends_on": ["https://example.org/pulse/runtime"],
          "cpu_seconds": 12.5, "peak_memory_mb": 900, "estimated": ["peak_memory_mb"]}
RULING = {"ruling": "I accept it.", "source": "chat 2026-11-05", "day": "2026-11-05"}
GROWTH = ("    - growth:\n      - share: 70\n      - tasks:\n"
          "        - draft/feature/pyautobrain/t1.md\n      - backlog: none\n")


# --- a fake shift through the real close ---------------------------------------------------

class Shift:
    """One fake shift over a Mind with a remote; `end` finishes a worker."""

    def __init__(self, tmp_path, monkeypatch, brief=tse.BRIEF.format(half="am", issue=tse.ISSUE)):
        self.bare, self.canon = sf.ledger_mind(tmp_path, monkeypatch)
        (self.canon / "repos.yaml").write_text(tse.REPOS_YAML)
        (self.canon / "active.md").write_text("# Active\n")
        (self.canon / "queue.md").write_text("# Queue\n")
        sf.write_drafts(self.canon, ("t1",))
        (self.canon / "batches").mkdir()
        self.brief = self.canon / "batches" / f"{SLOT}.md"
        self.brief.write_text(brief)
        sf.push(self.canon)
        tse._boards(tmp_path)
        self.home = tmp_path / "home"
        self.slot = orch.slot_dir(self.brief, self.home)
        self.states: dict[str, str] = {}
        self.tokens = 1000

    # the spawner and the agents view
    def spawn(self, task, prompt_path, lease_dir, **_kw):
        agent = f"{len(self.states):08x}"
        self.states[agent] = "working"
        return {"pid": 0, "agent_id": agent, "session_id": agent, "worktree": None}

    def pr_state(self, url):
        return None

    def pr_files(self, url):
        return None

    def state(self, agent):
        return self.states.get(agent)

    def session_of(self, agent):
        return agent

    def tick(self, at=NOW):
        return orch.tick(self.brief, self.canon, home=self.home, now=at, grace_s=3600,
                         spawner=self, agents=self, health=lambda u: "HEALTHY",
                         poster=lambda issue, body: {"posted": True, "url": "https://example.org/c"},
                         tokens=lambda sid: {"total": self.tokens})

    def end(self, report=REPORT, step=STEP):
        proofs = self.slot / _digest.PROOFS_DIR
        proofs.mkdir(exist_ok=True)
        if report is not None:
            ex.report_path(self.slot, step).write_text(
                report if isinstance(report, str) else json.dumps(report))
        proof = self.slot / "leases" / f"{step}.proof.md"
        proof.write_text(f"#### {step}\n")
        at = (NOW + _dt.timedelta(minutes=30)).timestamp()
        os.utime(proof, (at, at))
        (self.slot / "leases" / f"{step}.done").write_text(tse.PR + "\n")

    def text(self):
        res = git(self.canon, "show", f"origin/main:{ex.EXPERIMENTS_JSONL}", check=False)
        return res.stdout if res.returncode == 0 else None

    def rows(self):
        rows, errs = ex.read(self.text())
        assert errs == []
        return {r["id"]: r for r in rows}


@sf.needs_ledger_merge
def test_a_normal_close_records_the_step(tmp_path, monkeypatch):
    s = Shift(tmp_path, monkeypatch)
    s.tick()
    s.end()
    r = s.tick(AFTER)
    assert r["action"] == "digest" and "experiments_error" not in r, r
    assert s.rows() == {ROW: {
        "id": ROW, "slot": SLOT, "kind": "experiment", "step": STEP, "programme": "insight",
        "campaign": "hard", "area": "inference", "question": tse.LOCAL_CARD["hypothesis"],
        "question_source": "card", "started": "2026-11-04T09:00:00Z",
        "finished": "2026-11-04T09:30:00Z", "machine": "laptop", "tokens": 1000,
        "cpu_seconds": 12.5, "gpu_seconds": None, "peak_memory_mb": 900,
        "measured": {"tokens": "measured", "cpu_seconds": "measured",
                     "gpu_seconds": "unknown", "peak_memory_mb": "estimated"},
        "state": "finished", "proposed_outcome": "yes", "finding": "A beats B.",
        "evidence": [tse.PR, "proj_hard/results/pilot.json"],
        "depends_on": ["https://example.org/pulse/runtime"], "also_used_by": None,
        "ruling": None, "changes": [], "notes": []}}


@sf.needs_ledger_merge
def test_a_late_arrival_amends_the_row_and_a_ruling_survives_it(tmp_path, monkeypatch):
    s = Shift(tmp_path, monkeypatch)
    s.tick()
    s.tick(AFTER)
    [row] = s.rows().values()
    assert row["state"] == "still-running" and row["tokens"] == 1000
    assert row["finished"] is None and row["finding"] is None
    # The human rules before the late sweep: it is on main, not in the slot.
    git(s.canon, "pull", "-q", "--ff-only", "origin", "main")
    op, _ = ex.ruling_op(s.canon, STEP, **RULING)
    path = s.canon / ex.EXPERIMENTS_JSONL
    path.write_text(mw.jsonl_upsert(path.read_text(), op["key"], op["row"]))
    sf.push(s.canon, "ruling")
    s.tokens = 2500
    s.end()
    r = s.tick(AFTER + _dt.timedelta(minutes=10))
    assert r["action"] == "late" and "experiments_error" not in r, r
    [row] = s.rows().values()
    assert row["state"] == "finished" and row["tokens"] == 2500
    assert row["finding"] == "A beats B." and row["notes"] == []
    assert row["ruling"] == RULING


@sf.needs_ledger_merge
def test_a_mixed_shift_records_only_the_adaptation_step(tmp_path, monkeypatch):
    s = Shift(tmp_path, monkeypatch, _mixed())
    s.tick()
    assert set(orch.read_counters(s.slot)["picks"]) == {"t1", STEP}
    s.end()
    s.tick(AFTER)
    assert set(s.rows()) == {ROW}


@sf.needs_ledger_merge
def test_a_shift_that_runs_no_step_records_why(tmp_path, monkeypatch):
    s = Shift(tmp_path, monkeypatch)
    board = tmp_path / "PyAutoInsight" / "campaigns.yaml"
    board.write_text(board.read_text().replace("status: ready", "status: draft"))
    s.tick()
    s.tick(AFTER)
    assert s.rows() == {f"{SLOT}/insight": {
        "id": f"{SLOT}/insight", "slot": SLOT, "kind": "nothing-ran", "programme": "insight",
        "campaigns": ["hard"], "reason": "hard: not eligible: no ready task"}}


def _mixed(campaigns="hard", minutes=45):
    """A Growth and Adaptation brief whose one Growth task costs 3 review
    minutes and whose campaign steps cost 30 each."""
    return (tse.BRIEF.format(half="am", issue=tse.ISSUE)
            .replace("    - adaptation:\n      - share: 100\n",
                     GROWTH + "    - adaptation:\n      - share: 30\n")
            .replace("        - hard\n", "".join(f"        - {c}\n" for c in campaigns.split()))
            .replace("review-minutes: 45", f"review-minutes: {minutes}")
            .replace("token-budget: 1000", "token-budget: 100000000"))


@sf.needs_ledger_merge
def test_an_eligible_step_passed_over_records_the_planners_reason(tmp_path, monkeypatch):
    """The 2026-12-21-pm case: the named work leaves too few review minutes."""
    s = Shift(tmp_path, monkeypatch, _mixed(minutes=32))
    assert [x["task"] for x in s.tick()["spawned"]] == ["t1"]
    at = NOW + _dt.timedelta(minutes=5)
    s.tick(at)
    want = {"why": "30 min would exceed the budget", "at": "2026-11-04T09:05:00Z"}
    assert orch.read_counters(s.slot)["passed_over"] == {STEP: want}
    s.tick(AFTER)
    assert "phase1 ready; runs" in (s.slot / "digest.md").read_text()
    [row] = s.rows().values()
    assert row["id"] == f"{SLOT}/insight"
    assert row["reason"] == f"{STEP}: 30 min would exceed the budget (last at {want['at']})"


@sf.needs_ledger_merge
def test_a_step_picked_later_is_no_longer_passed_over(tmp_path, monkeypatch):
    s = Shift(tmp_path, monkeypatch, _mixed().replace("max-workers: 3", "max-workers: 1"))
    r = s.tick()
    [first] = [x["task"] for x in r["spawned"]]
    assert first == "t1"
    assert orch.read_counters(s.slot)["passed_over"][STEP]["why"] == "max-workers 1 reached"
    s.end(report=None, step="t1")
    r = s.tick(NOW + _dt.timedelta(minutes=5))
    assert [x["task"] for x in r["spawned"]] == [STEP], r
    assert orch.read_counters(s.slot)["passed_over"] == {}


@sf.needs_ledger_merge
def test_the_programme_that_ran_nothing_gets_its_own_row(tmp_path, monkeypatch):
    """Both programmes named; the review budget holds one step."""
    s = Shift(tmp_path, monkeypatch, _mixed("hard tools"))
    s.tick()
    [step] = [t for t in orch.read_counters(s.slot)["picks"] if t != "t1"]
    ran, quiet = (("insight", "pulse-tools-measure") if step == STEP
                  else ("pulse", STEP))
    s.end(step=step, report=None)
    s.tick(AFTER)
    rows = s.rows()
    other = "pulse" if ran == "insight" else "insight"
    assert set(rows) == {f"{SLOT}/{step}", f"{SLOT}/{other}"}
    row = rows[f"{SLOT}/{other}"]
    assert row["programme"] == other
    assert row["reason"].startswith(f"{quiet}: 30 min would exceed the budget (last at ")
    assert step not in row["reason"]


@sf.needs_ledger_merge
def test_two_quiet_programmes_get_two_rows(tmp_path, monkeypatch):
    s = Shift(tmp_path, monkeypatch, _mixed("hard tools", minutes=10))
    s.tick()
    r = s.tick(AFTER)
    assert r["action"] == "digest" and "experiments_error" not in r, r
    rows = s.rows()
    assert {k: r["campaigns"] for k, r in rows.items()} == {
        f"{SLOT}/insight": ["hard"], f"{SLOT}/pulse": ["tools"]}
    assert STEP in rows[f"{SLOT}/insight"]["reason"]
    assert STEP not in rows[f"{SLOT}/pulse"]["reason"]


def test_the_programme_comes_from_the_prefix_then_the_board_then_the_digest(tmp_path):
    mind = tse._scratch_mind(tmp_path)
    slot = tmp_path / SLOT
    slot.mkdir()
    (slot / "digest.md").write_text("- Adaptation: gone (pulse) — not eligible: no tasks\n")
    names = ["insight:any", "tools", "gone", "nowhere"]
    assert ex._programmes(slot, mind, names) == {
        "insight:any": "insight", "tools": "pulse", "gone": "pulse", "nowhere": None}
    rows = ex.rows(slot, mind, tse._named(*names), {})
    assert [r["id"] for r in rows] == [
        f"{SLOT}/insight", f"{SLOT}/pulse", f"{SLOT}/adaptation"]
    assert [e for r in rows for e in ex.validate(r)] == []


@sf.needs_ledger_merge
def test_a_failed_launch_beside_a_step_that_ran_leaves_a_row(tmp_path, monkeypatch):
    s = Shift(tmp_path, monkeypatch, _mixed("hard tools", minutes=90))
    spawn = s.spawn

    def flaky(task, *a, **kw):
        if task == "pulse-tools-measure":
            raise RuntimeError("no session")
        return spawn(task, *a, **kw)
    s.spawn = flaky
    s.tick()
    s.end()
    s.tick(AFTER)
    rows = s.rows()
    assert set(rows) == {ROW, f"{SLOT}/pulse"}
    assert rows[f"{SLOT}/pulse"]["reason"].startswith(
        "pulse-tools-measure: spawn failed: no session")


@sf.needs_ledger_merge
def test_no_adaptation_block_queues_what_it_always_did(tmp_path, monkeypatch):
    s = Shift(tmp_path, monkeypatch, tse.BRIEF.format(half="am", issue=tse.ISSUE).split(
        "  - processes:")[0].replace("token-budget: 1000", "token-budget: 100000000")
        + "  - tasks:\n    - draft/feature/pyautobrain/t1.md\n  - backlog: none\n")
    monkeypatch.setattr(ex, "ops", lambda *a: pytest.fail("built rows without a block"))
    r = s.tick()
    assert [x["task"] for x in r["spawned"]] == ["t1"], r
    r = s.tick(AFTER)
    assert r["action"] == "digest" and "experiments_error" not in r
    assert s.text() is None
    assert "passed_over" not in orch.read_counters(s.slot)
    assert [o["path"] for o in mw.committed_ops(s.slot) if o["op"] == "jsonl-upsert"] \
        == [_digest.PILOT_JSONL]


@sf.needs_ledger_merge
def test_a_failure_to_build_the_rows_is_logged_and_the_shift_still_closes(tmp_path, monkeypatch):
    s = Shift(tmp_path, monkeypatch)

    def broken(*_a):
        raise RuntimeError("boom")
    monkeypatch.setattr(ex, "ops", broken)
    s.tick()
    r = s.tick(AFTER)
    assert r["action"] == "digest" and r["ledger"]["committed"] and r["post"]["posted"]
    assert r["experiments_error"] == "RuntimeError: boom"
    assert json.loads((s.slot / orch.LOG_FILE).read_text().splitlines()[-1])[
        "experiments_error"] == "RuntimeError: boom"
    assert s.text() is None


@sf.needs_ledger_merge
def test_a_replayed_close_queues_nothing_more(tmp_path, monkeypatch):
    s = Shift(tmp_path, monkeypatch)
    s.tick()
    s.end()
    s.tick(AFTER)
    brief = _brief.parse(s.brief.read_text())["brief"]
    assert ex.ops(s.slot, s.canon, brief, orch.read_counters(s.slot)) == []


def test_the_worker_is_told_where_its_report_goes(tmp_path):
    spec = {"slug": "s", "organ": "insight", "campaign_id": "hard", "task": "phase1",
            "task_file": "t.md", "producer": "p"}
    text = orch.campaign_worker_prompt(STEP, spec, tmp_path / "b.md", tmp_path / "leases")
    assert f"write {ex.report_path(tmp_path, STEP)}, one JSON" in text
    for field in ex.REPORT_FIELDS:
        assert f'"{field}"' in text, field


# --- the report is untrusted ----------------------------------------------------------------

def test_a_missing_report_leaves_its_fields_unknown(tmp_path):
    assert ex.read_report(tmp_path / "none.json", "insight") == ({}, ["no worker report"])


@pytest.mark.parametrize("raw, note", [
    (b"{not json", "not JSON"), (b"[1]", "not an object"), (b"\xff\xfe", "not JSON"),
    (b'"' + b"x" * ex.REPORT_BYTES + b'"', "too large")])
def test_a_malformed_report_is_refused_whole(tmp_path, raw, note):
    path = tmp_path / "r.json"
    path.write_bytes(raw)
    assert ex.read_report(path, "insight") == ({}, [f"worker report refused: {note}"])


@pytest.mark.parametrize("field, value", [
    ("area", "runtime"), ("area", ["inference"]), ("proposed_outcome", "maybe"),
    ("finding", "x" * 501), ("finding", "two\nlines"), ("finding", 3), ("evidence", "a/b"),
    ("evidence", ["javascript:alert(1)"]), ("evidence", ["a/b"] * 21), ("machine", {}),
    ("cpu_seconds", -1), ("cpu_seconds", True), ("cpu_seconds", float("nan")),
    ("cpu_seconds", "12"), ("estimated", ["tokens"])])
def test_a_bad_report_field_is_refused_alone(tmp_path, field, value):
    path = tmp_path / "r.json"
    path.write_text(json.dumps({"gpu_seconds": 5, field: value}))
    assert ex.read_report(path, "insight") == (
        {"gpu_seconds": 5}, [f"worker report: {field} refused"])


@sf.needs_ledger_merge
def test_a_malformed_report_is_noted_on_the_row(tmp_path, monkeypatch):
    s = Shift(tmp_path, monkeypatch)
    s.tick()
    s.end(report="{oops")
    s.tick(AFTER)
    [row] = s.rows().values()
    assert row["notes"] == ["worker report refused: not JSON"]
    assert row["finding"] is None and row["proposed_outcome"] is None
    assert row["cpu_seconds"] is None and row["measured"]["cpu_seconds"] == "unknown"


@pytest.mark.parametrize("make", ["fifo", "link", "linked folder", "folder"])
def test_a_report_that_is_not_a_regular_file_is_refused_at_once(tmp_path, make):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "r.json").write_text(json.dumps({"finding": "secret"}))
    path = tmp_path / "proofs" / "r.json"
    if make == "linked folder":
        path.parent.symlink_to(outside)
    else:
        path.parent.mkdir()
        {"fifo": lambda: os.mkfifo(path), "link": lambda: path.symlink_to(outside / "r.json"),
         "folder": path.mkdir}[make]()
    # In a child process: a blocking open would hang the whole suite.
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import _experiments as ex; "
            "print(ex.read_report(sys.argv[2], 'insight'))")
    res = subprocess.run([sys.executable, "-c", code, str(BRAIN / "agents" / "physiology"),
                          str(path)], capture_output=True, text=True, timeout=60)
    assert res.stdout.strip() == "({}, ['worker report refused: not a regular file'])", res.stderr


def test_a_huge_integer_is_refused_alone(tmp_path):
    path = tmp_path / "r.json"
    path.write_text('{"gpu_seconds": 5, "cpu_seconds": 1' + "0" * 400 + "}")
    assert ex.read_report(path, "insight") == (
        {"gpu_seconds": 5}, ["worker report: cpu_seconds refused"])


@pytest.mark.parametrize("link, ok", [
    ("a/../../../etc/passwd", False), ("../../.ssh/id_rsa", False), ("a/..#L1", False),
    ("https://x/../y", False), ('https://x/"><script>', False), ("https://x/'onload=", False),
    ("https://x/](javascript:alert(1))", False), ("https://x/`id`", False),
    ("https://x/a\\b", False), ("https://x/a..b?q=1#c", True), ("a/b..c/d.json#L1-L2", True)])
def test_a_link_that_could_leave_the_repo_or_break_a_page_is_refused(link, ok):
    assert ex._links([link]) is ok


def test_a_finding_may_hold_a_less_than_sign(tmp_path):
    path = tmp_path / "r.json"
    path.write_text(json.dumps({"finding": "A beats B, p < 0.05 and > 3 sigma."}))
    assert ex.read_report(path, "insight") == (
        {"finding": "A beats B, p < 0.05 and > 3 sigma."}, [])


# --- unknown never erases -------------------------------------------------------------------

def _real(tmp_path, name) -> Path:
    """A copy of a past shift's trimmed slot directory, its proof dated."""
    slot = tmp_path / name
    shutil.copytree(FIXTURES / name, slot)
    at = _dt.datetime(2026, 12, 21, 12, 7, 46, tzinfo=_dt.timezone.utc).timestamp()
    for proof in slot.glob("proofs/*.md"):
        os.utime(proof, (at, at))
    return slot


def _rows_of(slot, mind, report=None):
    return ex.rows(slot, mind, _brief.parse((slot / f"{slot.name}.md").read_text())["brief"],
                   json.loads((slot / "counters.json").read_text()), report)


def test_null_never_erases_a_value(tmp_path):
    slot = _real(tmp_path, "2026-12-21-am")
    [new] = _rows_of(slot, tmp_path / "mind")
    old = {**new, "finding": "Known.", "cpu_seconds": 5, "ruling": RULING, "changes": ["a/b"],
           "measured": {**new["measured"], "cpu_seconds": "measured"}}
    assert ex.updates([new], {new["id"]: old}) == []
    unread = {**new, "tokens": None, "measured": {**new["measured"], "tokens": "unknown"},
              "evidence": ["c/d"]}
    [row] = ex.updates([unread], {new["id"]: old})
    assert row == {"id": new["id"], "evidence": [*new["evidence"], "c/d"]}


def test_one_bad_row_is_left_out_and_named(tmp_path):
    [good] = _rows_of(_real(tmp_path, "2026-12-21-am"), tmp_path / "mind")
    bad = {**good, "id": f"{good['slot']}/other", "step": "other", "state": "odd"}
    dropped = []
    assert ex.updates([bad, good], {}, dropped) == [good]
    assert dropped == [f"{bad['id']}: bad state: 'odd'"]
    with pytest.raises(ValueError, match="bad state"):
        ex.updates([bad, good], {})


@sf.needs_ledger_merge
def test_a_row_that_cannot_be_built_costs_no_other_row(tmp_path, monkeypatch):
    s = Shift(tmp_path, monkeypatch, _mixed("hard tools", minutes=90))
    s.tick()
    s.end(report=None)
    build = ex._experiment

    def flaky(slot, mind, counters, step, *a):
        if step == STEP:
            raise OverflowError("boom")
        return build(slot, mind, counters, step, *a)
    monkeypatch.setattr(ex, "_experiment", flaky)
    r = s.tick(AFTER)
    assert r["action"] == "digest" and r["post"]["posted"]
    assert r["experiments_error"] == f"{STEP}: OverflowError: boom"
    assert set(s.rows()) == {f"{SLOT}/pulse-tools-measure"}     # and no quiet insight row


@sf.needs_ledger_merge
def test_a_late_sweep_keeps_the_links_only_mind_main_has(tmp_path, monkeypatch):
    """The links reach main after the close and the canonical checkout is never
    pulled, so only the writer sees them."""
    s = Shift(tmp_path, monkeypatch)
    s.tick()
    s.tick(AFTER)
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(s.bare), str(other))
    path = other / ex.EXPERIMENTS_JSONL
    path.write_text(mw.jsonl_upsert(path.read_text(), "id", {
        "id": ROW, "evidence": ["added/by-hand.md"], "changes": ["https://example.org/pr/1"]}))
    sf.push(other, "links")
    s.end()
    assert s.tick(AFTER + _dt.timedelta(minutes=10))["action"] == "late"
    [row] = s.rows().values()
    assert row["evidence"] == ["added/by-hand.md", tse.PR, "proj_hard/results/pilot.json"]
    assert row["changes"] == ["https://example.org/pr/1"]


def test_a_quiet_row_that_cannot_be_built_costs_no_other_row(tmp_path, monkeypatch):
    slot = _real(tmp_path, "2026-12-21-am")
    counters = json.loads((slot / "counters.json").read_text())
    [step] = [t for t, p in counters["picks"].items() if p.get("step")]
    brief = tse._named("insight:" + counters["picks"][step]["campaign"].split(":")[-1],
                       "pulse:tools")

    def broken(*_a):
        raise KeyError("why")
    monkeypatch.setattr(ex, "_nothing_ran", broken)
    dropped = []
    rows = ex.rows(slot, tmp_path / "mind", brief, counters, dropped=dropped)
    assert [r["step"] for r in rows] == [step] and dropped == ["pulse: KeyError: 'why'"]


def test_a_link_list_has_no_ceiling(tmp_path):
    [new] = _rows_of(_real(tmp_path, "2026-12-21-am"), tmp_path / "mind")
    old = {**new, "evidence": [f"a/{n}" for n in range(ex.MAX_LINKS)]}
    [row] = ex.updates([new], {new["id"]: old})
    assert row["evidence"] == old["evidence"] + new["evidence"]


def test_an_upsert_without_union_still_replaces_a_list():
    text = mw.jsonl_upsert("", "id", {"id": "a", "x": [1, 2]})
    assert json.loads(mw.jsonl_upsert(text, "id", {"id": "a", "x": [3]}))["x"] == [3]
    assert json.loads(mw.jsonl_upsert(text, "id", {"id": "a", "x": [3, 1]}, ["x"]))["x"] \
        == [1, 2, 3]


# --- which row stands ---------------------------------------------------------------------------

def _quiet(programme, *campaigns, slot="2026-12-21-am"):
    return {"id": f"{slot}/{programme or 'adaptation'}", "slot": slot, "kind": "nothing-ran",
            "programme": programme, "campaigns": list(campaigns), "reason": "r"}


def test_a_step_that_ran_after_all_overtakes_the_quiet_row(tmp_path, capsys):
    [ran] = _rows_of(_real(tmp_path, "2026-12-21-am"), tmp_path / "mind")
    stale, unnamed = _quiet("insight", "x"), _quiet(None, ran["campaign"])
    kept = [_quiet("pulse", "x"), _quiet("insight", "x", slot="2026-12-21-pm")]
    assert ex.current([stale, unnamed, *kept, ran]) == [*kept, ran]
    _seed(tmp_path, stale, *kept, ran)
    assert cli.main(["experiments", "--check", "--mind", str(tmp_path)]) == 0
    said = capsys.readouterr().out
    assert stale["id"] + "  " not in said and kept[0]["id"] in said and ran["id"] in said


def test_a_rerun_that_cannot_read_a_board_adds_no_second_quiet_row(tmp_path):
    first, again = _quiet("insight", "a", "insight:b"), _quiet(None, "a", "insight:b")
    assert ex.updates([again], {first["id"]: first}) == []
    assert ex.updates([first], {again["id"]: again}) == []
    more = _quiet(None, "a", "c")
    assert ex.updates([more], {first["id"]: first}) == [more]
    assert ex.updates([_quiet("pulse", "a")], {first["id"]: first}) == [_quiet("pulse", "a")]


def test_a_held_step_belongs_to_the_longest_matching_campaign(tmp_path):
    slot = tmp_path / SLOT
    slot.mkdir()
    counters = {"passed_over": {"insight-a-b-t": {"why": "too dear", "at": "T"}}}
    [row] = ex.rows(slot, tmp_path, tse._named("insight:a", "insight:a-b"), counters)
    assert row["reason"] == ("insight:a: the reason was not saved; "
                             "insight-a-b-t: too dear (last at T)")


def test_an_unmeasured_session_leaves_the_tokens_unknown():
    usage = {"a": {"kind": "worker", "task": STEP, "total": 10},
             "b": {"kind": "worker", "task": STEP, "total": None}}
    assert ex._tokens({"usage": usage}, STEP) == (None, "tokens: 1 of 2 session(s) unmeasured")


@pytest.mark.parametrize("exits, outcome, state", [
    (["spawned"], None, "still-running"), (["spawned", "crashed"], None, "failed"),
    (["spawned", "killed"], None, "failed"), (["spawned", "parked"], None, "parked"),
    (["spawned", "finished"], {"questions": ["u"]}, "parked"),
    (["spawned", "late", "finished"], {}, "finished")])
def test_the_state_follows_the_exit_record(exits, outcome, state):
    counters = {"outcomes": {STEP: outcome} if outcome is not None else {}}
    assert ex._state(counters, STEP, {"exits": exits}) == state


def test_a_failed_launch_or_a_refusal_is_the_reason_nothing_ran(tmp_path):
    slot = _real(tmp_path, "2026-12-21-pm")
    counters = json.loads((slot / "counters.json").read_text())
    brief = _brief.parse((slot / f"{slot.name}.md").read_text())["brief"]
    step = "insight-gaussian-x3-release-drift-nss_blend_release_check"
    counters["workers"].append({"task": step, "exits": ["launch-failed"]})
    [row] = ex.rows(slot, tmp_path, brief, counters)
    assert row["kind"] == "nothing-ran" and row["reason"] == f"{step}: launch failed"
    counters["refusals"].append({"task": step, "why": "adaptation token share 5 spent"})
    [row] = ex.rows(slot, tmp_path, brief, counters)
    assert row["reason"] == f"{step}: adaptation token share 5 spent"


# --- the ruling ------------------------------------------------------------------------------

def _seed(mind: Path, *rows: dict) -> Path:
    path = mind / ex.EXPERIMENTS_JSONL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


@tav.needs_organs
@pytest.mark.parametrize("recorded", [True, False])
def test_rule_adds_the_ruling_to_the_latest_row_of_its_step(tmp_path, recorded):
    mind, _ = tav._ruled_p6(tmp_path)
    [base] = _rows_of(_real(tmp_path, "2026-12-21-am"), mind)

    def row(slot):
        return {**base, "id": f"{slot}/{tav.P6_STEP}", "slot": slot, "step": tav.P6_STEP,
                "programme": "pulse", "area": None, "started": None}
    if recorded:
        path = _seed(mind, row("2026-11-02-pm"), row("2026-11-01-am"), base)
    wt = tav._copy(tmp_path / "PyAutoPulse", tmp_path / "wt")
    out = pa.rule(tav.P6_STEP, "I accept them.", "chat 2026-11-02", mind=mind, worktree=wt,
                  status="complete", gh=tse.FakeGh(tse.MERGED), fake=True)
    assert out["ok"], out
    if not recorded:
        assert len(out["ops"]) == 1 and out["experiment"].startswith("no experiment row for")
        return
    op = out["ops"][1]
    assert mw.validate_op(op, mw._ledger_merge(BRAIN.parent / "PyAutoMind")) == []
    text = mw.jsonl_upsert(path.read_text(), op["key"], op["row"])
    rows, errs = ex.read(text)
    assert errs == []
    assert [r["ruling"] for r in rows] == [
        {"ruling": "I accept them.", "source": "chat 2026-11-02", "day": "2026-11-02"},
        None, None]


@tav.needs_organs
@pytest.mark.parametrize("kind", ["verdict", "proposal"])
def test_only_withdrawing_a_verdict_clears_the_ruling(tmp_path, kind):
    mind, _ = tav._ruled_p6(tmp_path)
    [base] = _rows_of(_real(tmp_path, "2026-12-21-am"), mind)
    row = {**base, "id": f"2026-11-02-pm/{tav.P6_STEP}", "slot": "2026-11-02-pm",
           "step": tav.P6_STEP, "programme": "pulse", "area": None, "ruling": RULING}
    path = _seed(mind, row)
    closed = tse.FakeGh({"state": "CLOSED", "mergedAt": None})
    if kind == "proposal":
        board = tmp_path / "PyAutoPulse" / "campaigns.yaml"      # it never reached main
        board.write_text(board.read_text().replace("awaiting-ruling", "active"))
        out = pa.withdraw(tav.P6_STEP, mind, gh=closed, body_dir=tmp_path / "b")
        assert out["ok"] and out["ops"] == [] and out["experiment"] == "", out
        return
    wt = tav._copy(tmp_path / "PyAutoPulse", tmp_path / "wt")
    ruled = pa.rule(tav.P6_STEP, "I accept them.", "chat 2026-11-02", mind=mind, worktree=wt,
                    status="complete", gh=tse.FakeGh(tse.MERGED), fake=True)
    tav._apply(mind, ruled["ops"][:1])
    out = pa.withdraw(tav.P6_STEP, mind, gh=closed)
    assert out["ok"] and len(out["ops"]) == 2, out
    op = out["ops"][1]
    rows, errs = ex.read(mw.jsonl_upsert(path.read_text(), op["key"], op["row"]))
    assert errs == [] and rows == [{**row, "ruling": None}]
    path.write_text(json.dumps(rows[0]) + "\n")
    again = pa.withdraw(tav.P6_STEP, mind, gh=closed)
    assert len(again["ops"]) == 1 and again["experiment"].endswith("holds no ruling")


# --- the two past shifts, and the CLI -----------------------------------------------------------

def test_the_am_shift_is_reproduced(tmp_path):
    slot = _real(tmp_path, "2026-12-21-am")
    [row] = _rows_of(slot, tmp_path / "mind")
    assert ex.validate(row) == []
    assert row["id"] == ("2026-12-21-am/insight-gaussian-x3-release-drift-"
                         "nss_blend_release_check")
    assert row["tokens"] == 85291 and row["state"] == "finished"      # not the digest's 65,292
    assert row["started"] == "2026-12-21T11:33:53Z"
    assert row["finished"] == "2026-12-21T12:07:46Z"
    assert row["programme"] == "insight" and row["area"] == "inference"
    assert row["question_source"] == "title"                          # no board beside this Mind
    assert row["cpu_seconds"] is None and row["proposed_outcome"] is None
    outcome = json.loads((slot / "counters.json").read_text())["outcomes"][row["step"]]
    assert row["ruling"] is None and row["evidence"][0] == outcome["prs"][0]


def test_the_pm_shift_says_its_reason_was_not_saved(tmp_path):
    [row] = _rows_of(_real(tmp_path, "2026-12-21-pm"), tmp_path / "mind")
    assert ex.validate(row) == []
    assert row == {"id": "2026-12-21-pm/insight", "slot": "2026-12-21-pm",
                   "kind": "nothing-ran", "programme": "insight",
                   "campaigns": ["insight:gaussian-x3-release-drift"],
                   "reason": "insight:gaussian-x3-release-drift: nss_blend_release_check was "
                             "eligible when the shift closed but was never picked; the reason "
                             "was not saved"}


def test_backfill_prints_writes_only_to_out_and_is_idempotent(tmp_path, capsys):
    slot, mind = _real(tmp_path, "2026-12-21-am"), tmp_path / "mind"
    report, out = tmp_path / "r.json", mind / ex.EXPERIMENTS_JSONL
    report.write_text(json.dumps({"finding": "12 of 22 accepted."}))
    before = {p: p.read_bytes() for p in slot.rglob("*") if p.is_file()}
    argv = ["experiments", "--backfill", str(slot), "--mind", str(mind), "--report", str(report)]
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out)["finding"] == "12 of 22 accepted."
    assert not mind.exists()
    assert cli.main([*argv, "--out", str(out)]) == 0
    text = out.read_text()
    capsys.readouterr()
    assert cli.main([*argv, "--out", str(out)]) == 0
    assert "nothing to write" in capsys.readouterr().out and out.read_text() == text
    assert {p: p.read_bytes() for p in slot.rglob("*") if p.is_file()} == before
    assert cli.main(["experiments", "--check", "--mind", str(mind)]) == 0
    assert "finished; proposed nothing; no ruling" in capsys.readouterr().out
    out.write_text(text + text + "{}\n")
    assert cli.main(["experiments", "--check", "--mind", str(mind)]) == 1
    err = capsys.readouterr().err
    assert "line 2: a second row for" in err and "line 3: kind None" in err
