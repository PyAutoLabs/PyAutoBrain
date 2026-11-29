"""Phase 14.4 board deltas (PyAutoBrain#764).

Witness: `batch brief --new --maintenance --out <record>` saves
`board_before.json` beside `maintain.json`; `batch deltas <record>` reads the
same sources again and appends `## Board deltas` once (findings cleared or
new, census entries removed, hygiene count change, CI minutes from Heart's
`timings/gates.jsonl` or "pending"); `--refresh` replaces it; a dev record
and a record with no snapshot are refused; the next maintenance `brief --new`
fills the previous record. Fixture boards and timings only — no network,
no real Heart, no shared Mind.
"""

from __future__ import annotations

import datetime as dt
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from _shift_fixtures import _batch  # noqa: F401 — puts the batch package on sys.path
import _board_delta as D  # noqa: E402
import _maintain  # noqa: E402

NOW = dt.datetime(2026, 11, 27, 15, 0, tzinfo=dt.timezone.utc)
LATER = dt.datetime(2026, 11, 27, 20, 0, tzinfo=dt.timezone.utc)
TS = "2026-11-27T14:00:00+00:00"
TS_AFTER = "2026-11-27T19:00:00+00:00"
SLOT = "2026-11-28-am"
REVIEW_AT = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1)).strftime("%Y-%m-%dT%H:%MZ")
MODES = ("refs", "docstrings", "escapes", "optdeps", "extras")


@pytest.fixture(autouse=True)
def _no_published_ledger(monkeypatch):
    """Never the network: the published hygiene ledger reads as unread."""
    monkeypatch.setattr(_maintain, "ledger_url", lambda: (None, "tests: no ledger URL"))


def _census(repo, entry, ts=TS):
    row = {"repo": repo, "entry": entry, "marker": "NEEDS_FIX", "date": "2026-07-30",
           "reason": "slow"}
    return {"id": f"no_run_census:{repo}/{entry}", "family": "no_run_census",
            "subject": f"{repo}/{entry}", "status": "yellow", "summary": "parked",
            "observed_at": ts, "fresh": True, "source": "snapshot", "evidence": row}


def _ci(repo, wf, run, ts=TS):
    return {"id": f"ci_status:{repo}/workflows/{wf}:{run}", "family": "ci_status",
            "subject": f"{repo}/workflows/{wf}", "status": "red", "summary": "failing",
            "observed_at": ts, "fresh": True, "source": "snapshot",
            "evidence": {"run_id": run, "repo": repo}}


def _board(census, ci, ts=TS):
    return {"ts": ts, "monitoring": {"findings":
                                     [_census(r, e, ts) for r, e in census]
                                     + [_ci(r, w, n, ts) for r, w, n in ci]}}


BEFORE_BOARD = _board([("ws_a", "s1.py"), ("ws_b", "s2.py")],
                      [("RepoX", "ci.yml", 101), ("RepoY", "ci.yml", 102)])
AFTER_BOARD = _board([("ws_b", "s2.py"), ("ws_c", "s3.py")],
                     [("RepoY", "ci.yml", 202)], ts=TS_AFTER)


def _ledger(counts, date="2026-11-27"):
    return {"date": date, "sha": "x", "rows": dict(counts),
            "status": {m: "clean" if not counts.get(m) else "findings" for m in MODES},
            "not_scanned": {}, "absent_repos": {}, "unkeyed": [],
            "findings": {m: [] for m in MODES}, "evidence": {}}


BEFORE_COUNTS = {"refs": 4, "docstrings": 2, "escapes": 0, "optdeps": 0, "extras": 0}
AFTER_COUNTS = {"refs": 1, "docstrings": 2, "escapes": 0, "optdeps": 0, "extras": 0}


def _gates_line(date, p50s, runs=10):
    return {"date": date, "ts": f"{date}T05:00:00+00:00",
            "gates": {k: {"p50_s": v, "pr_median_s": v, "max_s": v, "queue_median_s": 0.0,
                          "runs": runs} for k, v in p50s.items()}}


GATES_BEFORE = {"RepoX/Tests": 600.0, "RepoY/Smoke": 300.0}
GATES_AFTER = {"RepoX/Tests": 480.0, "RepoY/Smoke": 300.0}


def _write_inputs(d: Path, board, counts, gate_lines):
    d.mkdir(parents=True, exist_ok=True)
    (d / "board.json").write_text(json.dumps(board))
    (d / "ledger.jsonl").write_text(json.dumps(_ledger(counts)) + "\n")
    (d / "heart.json").write_text(json.dumps({"verdict": "GREEN", "ts": board["ts"],
                                              "repository_reasons": [],
                                              "red_reasons": []}))
    (d / "gates.jsonl").write_text("".join(json.dumps(x) + "\n" for x in gate_lines))
    return d


def _flags(d: Path, at=NOW):
    return ["--board-json", str(d / "board.json"), "--census-json", str(d / "absent.json"),
            "--heart-json", str(d / "heart.json"), "--hygiene-json", str(d / "ledger.jsonl"),
            "--gates-json", str(d / "gates.jsonl"), "--at", at.isoformat()]


def _read(d: Path, at=NOW):
    reads, raw, _ = _maintain.read_sources(_maintain.SOURCES, str(d / "board.json"),
                                           str(d / "absent.json"), str(d / "heart.json"),
                                           at, str(d / "ledger.jsonl"))
    return reads, raw, D.read_gates_jsonl(d / "gates.jsonl")


def _cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = _batch.main(argv)
    return rc, out.getvalue(), err.getvalue()


# --- pure: snapshot / deltas / section ----------------------------------------------

@pytest.fixture
def boards(tmp_path):
    b = _write_inputs(tmp_path / "before", BEFORE_BOARD, BEFORE_COUNTS,
                      [_gates_line("2026-11-26", GATES_BEFORE),
                       _gates_line("2026-11-27", GATES_BEFORE)])
    a = _write_inputs(tmp_path / "after", AFTER_BOARD, AFTER_COUNTS,
                      [_gates_line("2026-11-27", GATES_BEFORE),
                       _gates_line("2026-11-28", GATES_AFTER, runs=14)])
    before = D.snapshot(*_read(b), now=NOW, slot=SLOT, record="r.md")
    after = D.snapshot(*_read(a, LATER), now=LATER)
    return before, after, b, a


def test_snapshot_records_keys_census_hygiene_and_gates(boards):
    before, _after, _b, _a = boards
    assert json.loads(json.dumps(before)) == before          # JSON-able
    assert before["slot"] == SLOT and before["ts"] == "2026-11-27T15:00:00Z"
    assert before["sources"]["monitoring"]["keys"] == ["ci:RepoX:ci.yml", "ci:RepoY:ci.yml"]
    assert before["sources"]["monitoring"]["ok"] and not before["sources"]["monitoring"]["stale"]
    assert before["census"]["keys"] == ["no_run:ws_a/s1.py", "no_run:ws_b/s2.py"]
    assert before["hygiene"]["counts"]["refs"] == 4
    assert before["gates"]["date"] == "2026-11-27"
    assert before["gates"]["p50_s"]["RepoX/Tests"] == 600.0


def test_deltas_cleared_new_unchanged_and_ci_present(boards):
    before, after, _b, _a = boards
    d = D.deltas(before, after)
    mon = d["sources"]["monitoring"]
    # A new run id on the same red is the same key: not cleared, not new.
    assert mon["cleared"] == ["ci:RepoX:ci.yml"] and mon["new"] == []
    assert d["sources"]["census"]["cleared"] == ["no_run:ws_a/s1.py"]
    assert d["sources"]["census"]["new"] == ["no_run:ws_c/s3.py"]
    assert d["census"]["removed"] == ["no_run:ws_a/s1.py"]
    assert d["census"]["added"] == ["no_run:ws_c/s3.py"]
    assert d["hygiene"]["modes"]["refs"]["change"] == -3
    assert d["hygiene"]["modes"]["docstrings"]["change"] == 0
    assert d["ci"]["state"] == "present" and d["ci"]["minutes"] == -2.0
    assert d["ci"]["rows"][0]["gate"] == "RepoX/Tests"
    text = "\n".join(D.section_lines(d))
    assert text.startswith(D.SECTION)
    assert "- monitoring: 1 cleared, 0 new (2 before, 1 after)" in text
    assert "- release: unchanged (0 listed)" in text
    assert "- refs: 4 → 1 (-3)" in text
    assert "CI minutes: -2 min per pass over 2 gate(s), timings 2026-11-27 → 2026-11-28" in text
    assert "RepoX/Tests: 600 s → 480 s (-120 s; runs 10 → 14)" in text
    assert D.PENDING_MARK not in text


def test_ci_minutes_pending_until_a_line_dated_after_the_snapshot(boards, tmp_path):
    before, _after, _b, a = boards
    (a / "gates.jsonl").write_text(json.dumps(_gates_line("2026-11-27", GATES_AFTER)) + "\n")
    after = D.snapshot(*_read(a, LATER), now=LATER)
    d = D.deltas(before, after)
    assert d["ci"]["state"] == "pending"
    text = "\n".join(D.section_lines(d))
    assert D.PENDING_MARK in text and "no timings line dated after 2026-11-27" in text
    assert D.needs_deltas(text)


def test_a_stale_source_is_not_compared(boards):
    before, after, _b, a = boards
    after["sources"]["monitoring"]["stale"] = True
    d = D.deltas(before, after)
    assert d["sources"]["monitoring"] == {"compared": False, "why": "stale after"}
    assert "- monitoring: not compared (stale after)" in "\n".join(D.section_lines(d))


def test_an_unread_source_is_not_compared_and_missing_timings_is_unavailable(boards, tmp_path):
    before, _after, _b, a = boards
    (a / "board.json").unlink()
    (a / "gates.jsonl").write_text("not json\n")
    after = D.snapshot(*_read(a, LATER), now=LATER)
    d = D.deltas(before, after)
    assert not d["sources"]["monitoring"]["compared"]
    assert d["sources"]["monitoring"]["why"].startswith("unread after")
    assert d["ci"]["state"] == "unavailable" and "malformed" in d["ci"]["why"]
    assert not D.needs_deltas("\n".join(D.section_lines(d)))


def test_read_gates_jsonl_takes_the_latest_date_and_reports_unreadable(tmp_path):
    p = tmp_path / "g.jsonl"
    p.write_text(json.dumps(_gates_line("2026-11-28", GATES_AFTER)) + "\n"
                 + json.dumps(_gates_line("2026-11-26", GATES_BEFORE)) + "\n")
    g = D.read_gates_jsonl(p)
    assert g["date"] == "2026-11-28" and g["gates"]["RepoX/Tests"]["p50_s"] == 480.0
    assert D.read_gates_jsonl(tmp_path / "absent")["gates"] is None
    assert D.read_gates_jsonl(None)["why"]


def test_with_section_appends_then_replaces_in_place():
    text = "# Batch 2026-11-28 am (maintenance)\n- a: b\n\n## Digest\n\nx\n"
    once = D.with_section(text, [D.SECTION, "", "one"])
    assert once.endswith("## Board deltas\n\none\n") and "## Digest" in once
    mid = once + "\n## Later\n\ny\n"
    twice = D.with_section(mid, [D.SECTION, "", "two"])
    assert "one" not in twice and "two" in twice and twice.endswith("## Later\n\ny\n")
    assert D.record_slot(text) == SLOT


# --- the CLI and the brief ------------------------------------------------------------

def _mind(tmp_path) -> Path:
    m = tmp_path / "mind"
    for d in ("draft", "active"):
        (m / d).mkdir(parents=True, exist_ok=True)
    (m / "queue.md").write_text("# Queue\n\n## Live\n", encoding="utf-8")
    return m


def _brief_new(tmp_path, inputs: Path, slot=SLOT, out="rec/brief.md", at=NOW):
    (tmp_path / "rec").mkdir(exist_ok=True)
    return _cli(["brief", "--new", slot, "--maintenance", "--review-at", REVIEW_AT,
                 "--out", str(tmp_path / out), "--mind", str(_mind(tmp_path))]
                + _flags(inputs, at))


@pytest.fixture
def shift(tmp_path):
    """A maintenance record whose brief wrote its snapshot from the before boards."""
    b = _write_inputs(tmp_path / "before", BEFORE_BOARD, BEFORE_COUNTS,
                      [_gates_line("2026-11-27", GATES_BEFORE)])
    a = _write_inputs(tmp_path / "after", AFTER_BOARD, AFTER_COUNTS,
                      [_gates_line("2026-11-27", GATES_BEFORE),
                       _gates_line("2026-11-28", GATES_AFTER)])
    rc, _out, err = _brief_new(tmp_path, b)
    assert rc == 0, err
    return tmp_path / "rec" / "brief.md", b, a


def test_brief_new_writes_the_snapshot_beside_maintain_json(shift):
    rec, _b, _a = shift
    home = rec.parent / "brief.maintain"
    snap = json.loads((home / D.SNAPSHOT_NAME).read_text())
    assert (home / "maintain.json").is_file()
    assert snap["slot"] == SLOT and snap["record"] == str(rec.resolve())
    assert snap["census"]["keys"] == ["no_run:ws_a/s1.py", "no_run:ws_b/s2.py"]
    assert snap["gates"]["date"] == "2026-11-27"
    assert D.SECTION not in rec.read_text()


def test_a_preview_writes_no_snapshot(tmp_path):
    b = _write_inputs(tmp_path / "before", BEFORE_BOARD, BEFORE_COUNTS, [])
    rc, out, err = _cli(["brief", "--new", SLOT, "--maintenance", "--review-at", REVIEW_AT,
                         "--mind", str(_mind(tmp_path))] + _flags(b))
    assert rc == 0, err
    assert not list(tmp_path.rglob(D.SNAPSHOT_NAME))


def test_deltas_appends_once_then_refresh_replaces(shift):
    rec, _b, a = shift
    rc, out, err = _cli(["deltas", str(rec)] + _flags(a, LATER))
    assert rc == 0, err
    text = rec.read_text()
    assert text.count(D.SECTION) == 1
    assert "- census: 1 cleared, 1 new" in text
    assert "- monitoring: 1 cleared, 0 new" in text
    assert "- refs: 4 → 1 (-3)" in text
    assert "CI minutes: -2 min per pass" in text
    # Idempotent by default: a second run writes nothing.
    rc, out, _ = _cli(["deltas", str(rec)] + _flags(a, LATER))
    assert rc == 0 and "already has" in out and rec.read_text() == text
    # --refresh replaces the section, still once.
    (a / "gates.jsonl").write_text(json.dumps(_gates_line("2026-11-28", GATES_BEFORE)) + "\n")
    rc, _, err = _cli(["deltas", str(rec), "--refresh"] + _flags(a, LATER))
    new = rec.read_text()
    assert rc == 0, err
    assert new.count(D.SECTION) == 1 and "CI minutes: 0 min per pass" in new


def test_deltas_says_pending_without_a_later_timings_line(shift):
    rec, b, a = shift
    (a / "gates.jsonl").write_text(json.dumps(_gates_line("2026-11-27", GATES_AFTER)) + "\n")
    rc, _, err = _cli(["deltas", str(rec)] + _flags(a, LATER))
    assert rc == 0, err
    assert D.PENDING_MARK in rec.read_text()


def test_deltas_refuses_a_dev_record(tmp_path):
    rec = tmp_path / "dev.md"
    rec.write_text("# Batch 2026-11-28 am\n- review-at: x\n- brief:\n  - goals:\n"
                   "    - 1. a goal\n")
    (tmp_path / "dev.maintain").mkdir()
    (tmp_path / "dev.maintain" / D.SNAPSHOT_NAME).write_text(json.dumps(
        {"version": D.VERSION, "slot": SLOT, "ts": "2026-11-27T15:00:00Z", "sources": {}}))
    rc, _, err = _cli(["deltas", str(rec), "--gates-json", str(tmp_path / "none")])
    assert rc == 2 and "not a maintenance record" in err
    assert D.SECTION not in rec.read_text()


def test_deltas_refuses_a_record_with_no_snapshot(shift, tmp_path):
    rec, _b, a = shift
    (rec.parent / "brief.maintain" / D.SNAPSHOT_NAME).unlink()
    rc, _, err = _cli(["deltas", str(rec)] + _flags(a, LATER))
    assert rc == 2 and "refused" in err and D.SNAPSHOT_NAME in err
    assert D.SECTION not in rec.read_text()


def test_deltas_refuses_another_shifts_snapshot(shift, tmp_path):
    rec, _b, a = shift
    other = tmp_path / "other_home"
    other.mkdir()
    snap = json.loads((rec.parent / "brief.maintain" / D.SNAPSHOT_NAME).read_text())
    snap["slot"] = "2026-11-20-am"
    (other / D.SNAPSHOT_NAME).write_text(json.dumps(snap))
    rc, _, err = _cli(["deltas", str(rec), "--home", str(other)] + _flags(a, LATER))
    assert rc == 2 and "2026-11-20-am" in err


def test_the_next_maintenance_brief_fills_the_previous_record(shift, tmp_path):
    rec, _b, a = shift
    rc, _, err = _brief_new(tmp_path, a, slot="2026-11-28-pm", out="rec/next.md", at=LATER)
    assert rc == 0, err
    text = rec.read_text()
    assert text.count(D.SECTION) == 1 and "- census: 1 cleared, 1 new" in text
    assert "CI minutes: -2 min per pass" in text
    assert "board deltas for the previous shift 2026-11-28-am" in err
    # The new record has no section; its own snapshot is written.
    assert D.SECTION not in (tmp_path / "rec" / "next.md").read_text()
    assert (tmp_path / "rec" / "next.maintain" / D.SNAPSHOT_NAME).is_file()


def test_the_backstop_refreshes_pending_ci_and_leaves_a_complete_section(shift, tmp_path):
    rec, _b, a = shift
    full = (a / "gates.jsonl").read_text()
    (a / "gates.jsonl").write_text(json.dumps(_gates_line("2026-11-27", GATES_AFTER)) + "\n")
    assert _cli(["deltas", str(rec)] + _flags(a, LATER))[0] == 0
    assert D.PENDING_MARK in rec.read_text()
    (a / "gates.jsonl").write_text(full)
    rc, _, err = _brief_new(tmp_path, a, slot="2026-11-28-pm", out="rec/next.md", at=LATER)
    assert rc == 0, err
    done = rec.read_text()
    assert D.PENDING_MARK not in done and "CI minutes: -2 min per pass" in done
    # Complete now: a third brief leaves it alone.
    rc, _, err = _brief_new(tmp_path, a, slot="2026-11-29-am", out="rec/third.md", at=LATER)
    assert rc == 0, err
    assert rec.read_text() == done
