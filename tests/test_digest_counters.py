"""PyAutoBrain#610 (M1.5) Witness (3) and (4): the digest's counters come from
per-worker exits and GitHub, and every shift keeps one machine-readable row.

(3) a worker read as `killed` at its first tick is `spawned/crashed` and
counts in workers-crashed; a PR a human merged before `review-at:` counts in
merges; a `.done` written after the last live tick reaches the digest.
(4) `batches/pilot/pilot.jsonl` holds exactly one line per slot, written
through the one Mind writer; a late arrival amends that line (`amended`)
and never adds a second.
"""

from __future__ import annotations

import datetime as _dt
import json


import test_orchestrator_dispatch as d  # noqa: E402 — the 3b fixtures
import test_orchestrator_digest as t  # noqa: E402 — the 3d fixtures
from test_orchestrator_dispatch import _brief, _digest, orch  # noqa: E402
import _mind_writer as mw  # noqa: E402
from _shift_fixtures import at as _later  # noqa: E402

NOW = d.NOW
AFTER = NOW + _dt.timedelta(hours=3)          # past review-at 11:30Z
PR = "https://github.com/o/r/pull/41"
ISSUE = t.ISSUE


def _digest_of(brief, home):
    slot = orch.slot_dir(brief, home)
    return _digest.build(_brief.parse(brief.read_text())["brief"], slot,
                         orch.read_counters(slot), health=t._health)


def _finish(brief, mind, home, now, agents=None, pr_state=None, poster=None):
    return orch.tick(brief, mind, home=home, now=now, grace_s=0, health=t._health,
                     agents=agents or orch.AgentsView([]), tokens=lambda s: 0,
                     poster=poster or t.Poster(), pr_state=pr_state or (lambda u: None))


# --- (3) exits and GitHub -------------------------------------------------------

def test_a_worker_killed_at_its_first_tick_is_spawned_crashed(tmp_path):
    mind, brief, home = d._shift(tmp_path)
    slot = orch.slot_dir(brief, home)
    claude = d.FakeClaude()
    d._tick(brief, mind, home, NOW, claude, grace_s=3600)
    d._tick(brief, mind, home, _later(3), claude, agents=d._agents({"t1": "killed"}, slot),
            grace_s=3600)
    text = _digest_of(brief, home)
    assert "- workers-crashed: 1" in text
    workers = text.split(_digest.WORKERS_HEADING)[1]
    assert "(00000001): spawned/crashed" in workers
    assert "(00000002): spawned" in workers               # its one re-dispatch


def test_a_failed_launch_counts_once_however_often_it_is_retried(tmp_path):
    mind, brief, home = d._shift(tmp_path)
    claude = d.FakeClaude(rc=1)
    for m in (0, 1, 2):
        d._tick(brief, mind, home, _later(m), claude)
    c = orch.read_counters(orch.slot_dir(brief, home))
    assert [w["exits"] for w in c["workers"]] == [["launch-failed"]]
    assert c["workers"][0]["attempts"] == 3
    assert _digest.counter_values({}, c)["workers-crashed"] == 1


def _one_pr_shift(tmp_path):
    mind, brief, home = d._shift(tmp_path)
    slot = orch.slot_dir(brief, home)
    claude = d.FakeClaude()
    d._tick(brief, mind, home, NOW, claude)
    (slot / "leases" / "t1.done").write_text(PR + "\n")
    d._tick(brief, mind, home, _later(5), claude, agents=d._agents({"t1": "done"}, slot))
    return mind, brief, home, slot


def test_a_pr_a_human_merged_before_review_at_counts_in_merges(tmp_path):
    mind, brief, home, slot = _one_pr_shift(tmp_path)
    asked = []

    def github(url):
        asked.append(url)
        return {"state": "MERGED", "mergedAt": "2026-11-04T10:00:00Z", "mergedBy": "a-human"}
    _finish(brief, mind, home, AFTER, pr_state=github)
    assert asked == [PR]
    text = (slot / orch.DIGEST_FILE).read_text()
    assert "- merges: 1" in text
    rec = _digest.pilot_record(slot.name, _brief.parse(brief.read_text())["brief"],
                               orch.read_counters(slot))
    assert rec["merged"] == [{"url": PR, "task": "t1", "mergedBy": "a-human", "actor": "unknown"}]


def test_a_pr_merged_after_review_at_is_not_this_shifts_merge(tmp_path):
    mind, brief, home, slot = _one_pr_shift(tmp_path)
    _finish(brief, mind, home, AFTER, pr_state=lambda u: {
        "state": "MERGED", "mergedAt": "2026-11-04T12:00:00Z", "mergedBy": "a-human"})
    assert "- merges: 0" in (slot / orch.DIGEST_FILE).read_text()


def test_a_done_written_after_the_last_tick_appears_in_the_digest(tmp_path):
    mind, brief, home = d._shift(tmp_path)
    slot = orch.slot_dir(brief, home)
    claude = d.FakeClaude()
    d._tick(brief, mind, home, NOW, claude)
    d._tick(brief, mind, home, _later(5), claude, agents=d._agents({"t1": "working"}, slot))
    (slot / "leases" / "t1.done").write_text(PR + "\n")       # after the last live tick
    r = _finish(brief, mind, home, AFTER, agents=d._agents({"t1": "done"}, slot))
    assert r["action"] == "digest"
    text = (slot / orch.DIGEST_FILE).read_text()
    assert f"- **CI green — awaiting merge** — [t1]({PR})" in text \
        and "the worker wrote no proof packet" in text
    assert "(00000001): spawned/finished" in text
    assert orch.leases(slot) == {}


# --- (4) one machine-readable row per shift ----------------------------------------

def test_jsonl_and_table_upserts_keep_one_row_per_key():
    text = mw.jsonl_upsert("", "slot", {"slot": "a", "amended": False, "n": 1})
    text = mw.jsonl_upsert(text, "slot", {"slot": "b", "amended": False})
    text = mw.jsonl_upsert(text, "slot", {"slot": "a", "amended": True})
    rows = [json.loads(x) for x in text.splitlines()]
    assert rows == [{"slot": "a", "amended": True, "n": 1}, {"slot": "b", "amended": False}]
    table = mw.table_upsert("", "a", "| a | 1 | ? |", "| slot | x | human |\n|---|---|---|\n")
    table = table.replace("| a | 1 | ? |", "| a | 1 | 7 |")            # the human fills in
    table = mw.table_upsert(table, "a", "| a | 2 | ? |")
    assert table.count("| a |") == 1 and "| a | 2 | 7 |" in table


@t.sf.needs_ledger_merge
def test_one_pilot_jsonl_line_per_shift_and_a_late_arrival_amends_it(tmp_path, monkeypatch):
    bare, canon = t.sf.ledger_mind(tmp_path, monkeypatch)
    tasks = t.sf.write_drafts(canon, ("t1", "t2"))
    (canon / "batches").mkdir()
    brief = canon / "batches" / "2026-11-04-am.md"
    brief.write_text(d.BRIEF.format(tasks=tasks, budget=100000, extra="")
                     .replace("- review-at: 2026-11-04T11:30Z\n",
                              f"- review-at: 2026-11-04T11:30Z\n- issue: {ISSUE}\n"))
    t.sf.push(canon)

    home = tmp_path / "home"
    slot = orch.slot_dir(brief, home)
    claude = d.FakeClaude()
    usage = lambda s: {"total": 1000, "input": 900, "output": 100}  # noqa: E731
    d._tick(brief, canon, home, NOW, claude, tokens=usage)
    (slot / "leases" / "t1.done").write_text(PR + "\n")
    d._tick(brief, canon, home, _later(5), claude, tokens=usage,
            agents=d._agents({"t1": "done", "t2": "working"}, slot))
    poster = t.Poster()
    r = orch.tick(brief, canon, home=home, now=AFTER, grace_s=3600, poster=poster,
                  health=t._health, tokens=usage, pr_state=lambda u: None,
                  agents=d._agents({"t2": "working"}, slot))
    assert r["action"] == "digest" and r["ledger"]["committed"], r

    def pilot():
        lines = t.git(bare, "show", "main:batches/pilot/pilot.jsonl").stdout.splitlines()
        return [json.loads(x) for x in lines]
    rows = pilot()
    assert [x["slot"] for x in rows] == ["2026-11-04-am"] and rows[0]["amended"] is False
    assert rows[0]["mode"] == "live" and rows[0]["tokens"]["total"] == 2000   # never null
    assert rows[0]["tokens"]["input"] == 1800 and rows[0]["tokens"]["workers"] == 2000
    assert {w["exits"] for w in rows[0]["workers"]} == {"spawned/finished", "spawned"}

    # t2 finishes after review-at: the late sweep amends the one line.
    (slot / "leases" / "t2.done").write_text("https://github.com/o/r/pull/42\n")
    r = orch.tick(brief, canon, home=home, now=AFTER + _dt.timedelta(minutes=10), grace_s=0,
                  poster=poster, tokens=lambda s: {"total": 1500},
                  agents=d._agents({"t2": "done"}, slot))
    assert r["action"] == "late" and r["ledger"]["committed"], r
    rows = pilot()
    assert len(rows) == 1 and rows[0]["amended"] is True
    assert rows[0]["tokens"]["total"] == 2500
    assert "spawned/late/finished" in {w["exits"] for w in rows[0]["workers"]}
    md = t.git(bare, "show", "main:batches/pilot/pilot.md").stdout
    assert md.count("| 2026-11-04-am |") == 1 and md.count("| slot |") == 1
    # One digest comment, one correction comment — never a third.
    assert [body.split("\n")[0][:13] for _, body in poster.calls] == ["## Digest", "Late arrivals"]
    orch.tick(brief, canon, home=home, now=AFTER + _dt.timedelta(minutes=20), poster=poster)
    assert len(poster.calls) == 2


def test_the_digest_prints_each_spawn_refusal_with_its_reason(tmp_path):
    """#610 review item 2: a refusal is a digest fact, not only a tick-log line."""
    mind, brief, home = d._shift(tmp_path, names=("t1", "t2"), extra="  - max-workers: 1\n")
    claude = d.FakeClaude()
    d._tick(brief, mind, home, NOW, claude)
    d._tick(brief, mind, home, _later(1), claude,
            agents=d._agents({"t1": "working"}, orch.slot_dir(brief, home)))
    text = _digest_of(brief, home)
    refusals = text.split(_digest.REFUSALS_HEADING)[1]
    assert ("- max-workers 1 reached — 1 task(s) waited: t2 — 2× from "
            "2026-11-04T09:00:00Z to 2026-11-04T09:01:00Z") in refusals


def test_refusals_are_one_entry_per_task_and_reason_class(tmp_path):
    """PyAutoBrain#632 (F3): a refusal repeated every tick is one entry with a
    count and first/last time; a token reason is keyed by its class, not the
    running figure; every max-workers refusal is one digest line."""
    c = {"refusals": []}
    for i, spent in enumerate((410000, 420000, 432999)):
        at = f"2026-11-16T13:0{i}:00Z"
        _digest.note_refusals(c, [
            {"task": "a", "why": f"token-budget 400000 spent ({spent})"},
            {"task": "b", "why": "max-workers 2 reached"},
            {"task": "x", "why": "max-workers 2 reached"}], at)
    assert len(c["refusals"]) == 3
    a = next(r for r in c["refusals"] if r["task"] == "a")
    assert (a["count"], a["at"], a["last"]) == (3, "2026-11-16T13:00:00Z",
                                                "2026-11-16T13:02:00Z")
    lines = _digest.refusal_lines(c)
    assert lines == [
        "- token-budget 400000 spent — 1 task(s) waited: a — 3× from 2026-11-16T13:00:00Z "
        "to 2026-11-16T13:02:00Z (last: token-budget 400000 spent (432999))",
        "- max-workers 2 reached — 2 task(s) waited: b, x — 6× from "
        "2026-11-16T13:00:00Z to 2026-11-16T13:02:00Z"]
    # Identical token refusals across tasks are one line too (#632 review); a
    # task's own reason stays its own line.
    _digest.note_refusals(c, [{"task": "z", "why": "token-budget 400000 spent (440000)"},
                              {"task": "z", "why": "spawn failed: boom"}],
                          "2026-11-16T13:03:00Z")
    lines = _digest.refusal_lines(c)
    assert len(lines) == 3 and lines[0] == "- z — spawn failed — 1× from 2026-11-16T13:03:00Z " \
        "(last: spawn failed: boom)"
    assert lines[1].startswith("- token-budget 400000 spent — 2 task(s) waited: a, z — 4× ")
    # A slot recorded one entry per tick (before #632) folds into the same lines.
    old = {"refusals": [{"task": "a", "why": f"token-budget 400000 spent ({n})",
                         "at": f"2026-11-16T13:0{i}:00Z"} for i, n in enumerate((1, 2))]}
    assert len(_digest.refusal_lines(old)) == 1
    _digest.note_refusals(old, [{"task": "a", "why": "token-budget 400000 spent (3)"}],
                          "2026-11-16T13:05:00Z")
    assert len(old["refusals"]) == 2 and "3× from" in _digest.refusal_lines(old)[0]


def test_the_digest_says_per_queued_epic_what_it_gave_or_why_not():
    """PyAutoBrain#696: one line per queued epic ledger under the backlog
    picks, never read as the continuation of the pick above it."""
    lines = _digest.backlog_gate_lines({"backlog_gates": {"queued_epics": [
        "lib (q1): takes p5c",
        "cti (q2): nothing — next phase 2: p2a (autonomy human-required — would park at ship)"]}})
    assert lines[1:] == ["Queued epics:", "· lib (q1): takes p5c",
                         "· cti (q2): nothing — next phase 2: p2a (autonomy "
                         "human-required — would park at ship)"]
    section = ["- `a-pick` — why: scoped epic lib · queue.md #1 via epic lib"] + lines
    (item,) = _digest._items(section)
    assert "Queued epics" not in item


# --- M1 (PyAutoBrain#770): the "For /prm" block ------------------------------------

GEN_REL = "draft/maintenance/ws_t/maint_timing_gate_ws_t_smoke_tests.md"
GEN = """\
# Maintenance: [warn] slowed CI gate ws_t: Smoke Tests

Type: maintenance
Consequence: judge
Unattended: ready
Source-key: timing:gate:ws_t:Smoke Tests

Evidence:
```json
{"kind": "gate", "rows": [{"median_s": 341.0, "state": "warn"}]}
```

<!-- maint-key: timing:gate:ws_t:Smoke Tests -->
"""
MAINT_BRIEF = f"""\
- brief:
  - goals:
    - 1. maintenance: board findings (timing)
  - maintenance:
    - sources: timing
  - tasks:
    - {GEN_REL}
  - backlog: none
"""
DEV_BRIEF = MAINT_BRIEF.replace("  - maintenance:\n    - sources: timing\n", "").replace(
    "maintenance: board findings (timing)", "g")
TPR = "https://github.com/o/ws_t/pull/9"


def _prm_digest(tmp_path, brief_text, body):
    mind = tmp_path / "mind"
    (mind / GEN_REL).parent.mkdir(parents=True)
    (mind / GEN_REL).write_text(GEN)
    slot = tmp_path / "slot"
    slot.mkdir()
    stem = "maint_timing_gate_ws_t_smoke_tests"
    counters = {"picks": {stem: {"tier": "judge", "prompt": GEN_REL}},
                "outcomes": {stem: {"prs": [TPR], "merged": [], "issues": []}}}
    return _digest.build(_brief.parse(brief_text)["brief"], slot, counters,
                         health=lambda url: "RUNNING", mind=mind, body=body)


def _prm_block(text):
    return text.split(_digest.FOR_PRM_HEADING)[1].split("###")[0]


def test_for_prm_lists_a_judge_maintenance_pr_with_before_and_after(tmp_path):
    body = "Fix.\n\nBefore → after: 341 s → 212 s (https://github.com/o/ws_t/actions/runs/1)\n"
    block = _prm_block(_prm_digest(tmp_path, MAINT_BRIEF, lambda url: body))
    assert f"[ws_t#9]({TPR}) · timing:gate:ws_t:Smoke Tests · before: 341 s" in block
    assert "after: 212 s (https://github.com/o/ws_t/actions/runs/1)" in block


def test_for_prm_says_when_the_pr_body_lacks_the_line_or_cannot_be_read(tmp_path):
    block = _prm_block(_prm_digest(tmp_path, MAINT_BRIEF, lambda url: "No figures."))
    assert "after: not in the PR body" in block

    def boom(url):
        raise RuntimeError("gh down")
    for reader in (lambda url: None, boom):
        (tmp_path / "x").mkdir()
        text = _prm_digest(tmp_path / "x", MAINT_BRIEF, reader)
        assert "after: unread" in _prm_block(text) and "### Counters" in text
        import shutil
        shutil.rmtree(tmp_path / "x")


def test_a_dev_shift_digest_has_no_for_prm_block(tmp_path):
    text = _prm_digest(tmp_path, DEV_BRIEF, lambda url: "Before → after: 1 → 2")
    assert _digest.FOR_PRM_HEADING not in text


def test_before_figure_reads_the_evidence_block():
    assert _digest.before_figure(GEN) == "341 s"
    census = GEN.replace('{"kind": "gate", "rows": [{"median_s": 341.0, "state": "warn"}]}',
                         '{"marker": "SLOW", "reason": "times out at the 300s cap"}')
    assert _digest.before_figure(census) == "times out at the 300s cap"
    assert _digest.before_figure("no evidence") == ""


# --- M8 (PyAutoBrain#772): repo-claimed backlog and maintenance drafts apart ----------

HELD = "repo PyAutoCortex claimed by `other-task` in active.md on Mind origin/main"


def test_m8d_the_repo_claim_line_counts_backlog_and_maintenance_drafts_apart():
    gen = "draft/maintenance/PyAutoCortex/maint_ci_pyautocortex_tests.md"
    origin = {"draft/feature/x/one.md": HELD, "draft/feature/x/two.md": HELD, gen: HELD}
    lines = _digest.backlog_gate_lines({"backlog_gates": {
        "origin": origin, "origin_generated": [gen]}})
    held = [ln for ln in lines if ln.startswith("Repo claimed on Mind origin/main")]
    assert len(held) == 2, lines
    assert held[0].startswith("Repo claimed on Mind origin/main: 2 backlog draft(s) skipped")
    assert "`one`" in held[0] and "maint_ci" not in held[0]
    assert held[1].startswith("Repo claimed on Mind origin/main: 1 maintenance draft(s) "
                              "skipped — `maint_ci_pyautocortex_tests`")
    # A zero count is omitted.
    only_gen = _digest.backlog_gate_lines({"backlog_gates": {
        "origin": {gen: HELD}, "origin_generated": [gen]}})
    assert [ln for ln in only_gen if ln.startswith("Repo claimed")] == [
        f"Repo claimed on Mind origin/main: 1 maintenance draft(s) skipped — "
        f"`maint_ci_pyautocortex_tests` (repo PyAutoCortex claimed by `other-task`)"]


def test_m8d_legacy_counters_count_every_repo_claim_as_backlog():
    gen = "draft/maintenance/PyAutoCortex/maint_ci_pyautocortex_tests.md"
    lines = _digest.backlog_gate_lines({"backlog_gates": {
        "origin": {"draft/feature/x/one.md": HELD, gen: HELD}}})
    held = [ln for ln in lines if ln.startswith("Repo claimed")]
    assert len(held) == 1 and held[0].startswith(
        "Repo claimed on Mind origin/main: 2 backlog draft(s) skipped"), lines


def test_m8d_the_tick_records_which_repo_claimed_drafts_are_generated(tmp_path, monkeypatch):
    sf, _bare, canon, brief, home = d._git_shift(tmp_path, monkeypatch, names=("t1", "t2"))
    one, two = "draft/feature/pyautobrain/t1.md", "draft/feature/pyautobrain/t2.md"
    gen = canon / two
    gen.write_text(gen.read_text().replace(
        "Unattended: ready\n", "Unattended: ready\nSource-key: ci:OrganA:tests\n"))
    (canon / "active.md").write_text(
        "# Active\n\n## someone-else\n- prompt: x\n"
        "- repos:\n  - PyAutoBrain: feature/someone-else\n")
    sf.push(canon, "a claim on the repo")
    d._tick(brief, canon, home, NOW, d.FakeClaude())
    gates = orch.read_counters(orch.slot_dir(brief, home))["backlog_gates"]
    assert set(gates["origin"]) == {one, two}, gates["origin"]
    assert gates["origin_generated"] == [two]
    held = [ln for ln in _digest.backlog_gate_lines({"backlog_gates": gates})
            if ln.startswith("Repo claimed")]
    assert [ln.split(" skipped")[0] for ln in held] == [
        "Repo claimed on Mind origin/main: 1 backlog draft(s)",
        "Repo claimed on Mind origin/main: 1 maintenance draft(s)"]
