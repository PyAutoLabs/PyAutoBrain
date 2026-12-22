"""The Homeostasis history (board/_homeostasis_history.py, PyAutoBrain#900).

Unknown is never zero and never fixed, days compare only on equal coverage, the
published file never loses or alters a day, and every result can be rebuilt
from the observations it cites. Fixture names are fakes (tenant firewall).
"""

from __future__ import annotations

import copy
import io
import json
import subprocess
import sys
import urllib.error
from datetime import datetime, timezone

import pytest
import yaml

from _helpers import BRAIN_HOME, load_module

H = load_module("_homeostasis_history", "board/_homeostasis_history.py")
board = load_module("_board_for_history", "board/_board.py")
M = H._maintain()

URL = "https://pages.invalid/Board/homeostasis_history.jsonl?ts=1"
BASIS = {"rules": 1}


def obs(keys=(), state="read", basis=BASIS, at="T09", repos=None, unknown=(), carried=(), **kw):
    return {"state": state, "why": "", "keys": sorted(keys), "basis": basis,
            "scope": {"repos": repos, "unknown": [{"repo": r, "prefixes": ["noise:"]}
                                                  for r in unknown]},
            "carried": sorted(map(H.mark, carried)), "observed_at": at, "source_at": None,
            "sha": "abc", "origin": "render", **kw}


def day(date, **sources):
    return {"schema": 1, "date": date, "sources": sources}


def write(path, *lines):
    path.write_text("".join(json.dumps(e) + "\n" for e in lines))
    return path


D1, D2, D3, D4 = "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"


# ------------------------------------------------------------------- observe --

def _heart_board(**noise):
    row = {"repo": "demo_lib", "cls": "UserWarning", "module": "demo.mod",
           "msg": "old thing", "count": 3}
    return {"ts": "2026-12-21T09:00:00+00:00", "monitoring": {"findings": []},
            "performance": {
                "epoch": {"date": "2026-09-06", "label": "x"}, "over_budget": [],
                "budget": {"gate_s": 480.0, "absent_reads": 3,
                           "complete": {"demo_lib/3.12": False, "other_lib/3.12": True}},
                "noise": {"top_n": 10, "rows": [row],
                          "repos": {"demo_lib": {"distinct": 1, "shown": 1},
                                    "other_lib": {"distinct": 40, "shown": 10}},
                          "coverage": {"repos_read": ["demo_lib", "other_lib"],
                                       "repos_missing": [{"repo": "lost_lib", "reason": "x"}],
                                       "legs_missing": [], "errors": []}, **noise}}}


def _reads(tmp_path, heart=None):
    now = datetime(2026, 12, 21, 10, tzinfo=timezone.utc)
    f = tmp_path / "heart.json"
    f.write_text(json.dumps(heart or _heart_board()))
    reads, raw, _found = M.read_sources(("noise", "timing", "monitoring"),
                                        board_json=str(f), now=now)
    return reads, raw, now


def test_an_observation_records_what_the_read_could_not_see(tmp_path):
    reads, raw, now = _reads(tmp_path)
    line = H.observe(reads, raw, now, "sha1")
    noise, timing = line["sources"]["noise"], line["sources"]["timing"]
    assert (line["date"], noise["state"], noise["sha"]) == ("2026-12-21", "read", "sha1")
    assert noise["source_at"] == "2026-12-21T09:00:00Z"
    assert noise["scope"]["repos"] == ["demo_lib", "other_lib"]
    # Not covered, and covered but with more messages than are shown.
    assert {g["repo"] for g in noise["scope"]["unknown"]} == {"lost_lib", "other_lib"}
    assert H.knows(noise, "noise:demo_lib:x") and not H.knows(noise, "noise:other_lib:x")
    assert not H.knows(noise, "noise:never_seen_lib:x")
    assert not H.knows(timing, "slow:unit:demo_lib:t.py")
    assert H.knows(timing, "slow:unit:other_lib:t.py")
    assert H.knows(timing, "timing:unit:demo_lib:t.py")
    assert timing["basis"]["budgets"] == {"gate_s": 480.0}


def test_knows_agrees_with_the_writers_own_rule(tmp_path):
    reads, raw, now = _reads(tmp_path)
    line = H.observe(reads, raw, now, None)
    for source, key in (("noise", "noise:demo_lib:m"), ("noise", "noise:other_lib:m"),
                        ("noise", "noise:lost_lib:m"), ("timing", "slow:unit:demo_lib:t"),
                        ("timing", "slow:unit:other_lib:t"),
                        ("timing", "timing:import:demo_lib:demo"),
                        ("timing", "timing:gate:demo_lib:Tests")):
        assert H.knows(line["sources"][source], key) is not M.read_carries(key, reads), key


def test_an_unread_source_keeps_no_keys_and_no_path(tmp_path):
    line = H.observe({"release": {"ok": False, "stale": True, "partial": False, "data": None,
                                  "why": "/home/someone/deep/feed.json unreadable"}},
                     {}, datetime(2026, 12, 21, tzinfo=timezone.utc), None)
    release = line["sources"]["release"]
    assert (release["state"], release["keys"], release["basis"]) == ("unread", [], None)
    assert "someone" not in json.dumps(line)


def test_a_board_without_over_budget_rows_is_blind_to_slow_keys(tmp_path):
    heart = _heart_board()
    del heart["performance"]["over_budget"]
    timing = H.observe(*_reads(tmp_path, heart), None)["sources"]["timing"]
    assert timing["basis"]["over_budget"] is False
    assert not H.knows(timing, "slow:unit:other_lib:t.py")
    assert H.observe(*_reads(tmp_path), None)["sources"]["timing"]["basis"]["over_budget"] is True


def _hygiene(tmp_path, date):
    f = tmp_path / "ledger.jsonl"
    f.write_text(json.dumps({"date": date, "sha": "s", "rows": {"refs": 1}, "evidence": {},
                             "status": {"refs": "finding"}, "findings": {"refs": ["refs:r:f:x"]}}))
    now = datetime(2026, 12, 21, 10, tzinfo=timezone.utc)
    reads, raw, _found = M.read_sources(("hygiene",), hygiene_json=str(f), now=now)
    return H.observe(reads, raw, now, None)["sources"]["hygiene:refs"]


def test_yesterdays_hygiene_scan_is_never_todays_reading(tmp_path):
    assert _hygiene(tmp_path, "2026-12-21")["state"] == "read"
    late = _hygiene(tmp_path, "2026-12-20")
    assert (late["state"], late["keys"]) == ("stale", ["refs:r:f:x"])
    assert "2026-12-20" in late["why"]


def test_each_hygiene_mode_carries_its_own_rules_number(tmp_path, monkeypatch):
    monkeypatch.setitem(H.RULES, "hygiene:refs", 7)
    assert _hygiene(tmp_path, "2026-12-21")["basis"] == {"rules": 7}


def test_each_board_source_carries_only_the_key_families_it_lists():
    every = {"no_run:a/x.py", "timing:unit:a:t", "ci:a:T", "smoke_timings:a/x.py"}

    def kept(source, *own):
        marks = set(H._carried(M, source, set(own), every))
        return {k for k in every if H.mark(k) in marks}
    assert kept("census") == {"no_run:a/x.py"}
    assert kept("timing") == {"timing:unit:a:t", "ci:a:T"}
    assert kept("monitoring") == kept("release") == {"ci:a:T"}
    assert kept("monitoring", "ci:a:T") == kept("noise") == set()


def test_a_saved_input_is_named_without_its_path():
    read = {"ok": True, "stale": False, "partial": False, "source": "file /home/someone/c.json"}
    line = H.observe({"census": read}, {}, datetime(2026, 12, 21, tzinfo=timezone.utc), None)
    assert line["sources"]["census"]["basis"]["from"] == "file"
    assert "someone" not in json.dumps(line)


def test_a_changed_limit_changes_the_basis(tmp_path):
    a = H.observe(*_reads(tmp_path), None)["sources"]
    b = H.observe(*_reads(tmp_path, _heart_board(top_n=20)), None)["sources"]
    assert a["noise"]["basis"] != b["noise"]["basis"]
    assert a["timing"]["basis"] == b["timing"]["basis"]


# -------------------------------------------------------------------- record --

def test_a_same_day_rerun_replaces_and_is_idempotent(tmp_path):
    p = write(tmp_path / "h", day(D1, noise=obs(["noise:a:x"])))
    H.record(p, day(D2, noise=obs(["noise:a:x"])))
    H.record(p, day(D2, noise=obs(["noise:a:y"], at="T11")))
    before = p.read_bytes()
    lines = H.record(p, day(D2, noise=obs(["noise:a:y"], at="T11")))
    assert p.read_bytes() == before
    assert [e["date"] for e in lines] == [D1, D2]
    assert lines[1]["sources"]["noise"]["keys"] == ["noise:a:y"]


@pytest.mark.parametrize("rerun", [
    obs([], state="unread", basis=None, at="T11"), obs([], state="partial", at="T11"),
    obs([], state="stale", at="T11"), obs(["noise:a:y"], at="T08", repos=["a", "b"]),
    obs([], at="T11", unknown=["a"], repos=["a", "b"]), obs([], at="T11", repos=["b"])],
    ids=["unread", "partial", "stale", "older", "blind", "repo-lost"])
def test_a_rerun_that_knows_less_never_replaces(tmp_path, rerun):
    first = obs(["noise:a:x"], repos=["a", "b"])
    p = write(tmp_path / "h", day(D1, noise=first))
    assert H.record(p, day(D1, noise=rerun))[0]["sources"]["noise"] == first


def test_an_unread_rerun_keeps_what_a_partial_read_listed():
    first = obs(["noise:a:x"], state="partial")
    assert H.merge_source(first, obs([], state="unread", basis=None, at="T11")) == first
    assert H.merge_source(first, obs([], at="T11")) == obs([], at="T11")


def test_recorded_coverage_always_beats_a_snapshot_without_it(tmp_path):
    snap = obs(["noise:a:x"], basis=None, at="T15", origin="shift-snapshot")
    full = obs(["noise:a:y"], at="T09", repos=["a", "b"], unknown=["b"])
    assert H.merge_source(snap, full) == full and H.merge_source(full, snap) == full
    assert not H.knows(snap, "noise:a:y")
    # A count with no recorded coverage is only a minimum.
    assert H.listed([day(D1, noise=snap)], source="noise", date=D1)["at_least"]


def test_a_rerun_without_a_source_keeps_it(tmp_path):
    p = write(tmp_path / "h", day(D1, noise=obs(["noise:a:x"])))
    assert set(H.record(p, day(D1, census=obs()))[0]["sources"]) == {"noise", "census"}


def test_an_older_day_is_refused_and_nothing_is_written(tmp_path):
    p = write(tmp_path / "h", day(D1, census=obs()), day(D3, census=obs()))
    before = p.read_bytes()
    for date in (D1, D2):
        with pytest.raises(H.HistoryError, match="refusing"):
            H.record(p, day(date, census=obs(["no_run:a"])))
    assert p.read_bytes() == before


@pytest.mark.parametrize("bad", [
    '{"schema":1,"date":"2026-12-02","sour', "<!doctype html>", '{"date":"2026-12-02"}',
    json.dumps(dict(day(D2), schema=2)), json.dumps(day(D1)),
    json.dumps(day(D2, noise={"state": "fine", "keys": [], "scope": {}}))],
    ids=["truncated", "html", "no-schema", "newer-schema", "repeated-day", "bad-state"])
def test_corrupt_input_is_refused_not_skipped(tmp_path, bad):
    p = tmp_path / "h"
    p.write_text(json.dumps(day(D1, census=obs())) + "\n" + bad + "\n")
    before = p.read_bytes()
    with pytest.raises(H.HistoryError):
        H.record(p, day(D3, census=obs()))
    assert p.read_bytes() == before


# ----------------------------------------------------------- fetch and publish --

def _opener(history=None, board=None):
    def opener(request, timeout):
        body = history if "homeostasis_history.jsonl" in request.full_url else board
        if isinstance(body, Exception):
            raise body
        if body is None:
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)
        return io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
    return opener


def _body(*lines):
    return "".join(json.dumps(e) + "\n" for e in lines).encode()


TWO = _body(day(D1, census=obs()), day(D2, census=obs()))


def test_a_fetched_history_publishes_with_todays_day_added(tmp_path):
    p = tmp_path / "h"
    assert H.fetch(URL, p, _opener(TWO, {"maintenance_history": {"days": 2}})) == "fetched"
    assert p.read_bytes() == TWO
    H.record(p, day(D2, census=obs(["no_run:a"], at="T11")))  # the latest day may move
    assert H.check_publish(p) == 2
    H.record(p, day(D3, census=obs()))
    with pytest.raises(H.HistoryError, match="altered"):
        H.check_publish(p)      # D2 moved and is now a past day


@pytest.mark.parametrize("history, board, match", [
    (None, {"maintenance_history": {"days": 2}}, "lost"),
    (TWO, {"maintenance_history": {"days": 3}}, "truncated"),
    (b"", {"maintenance_history": {"days": 1}}, "truncated"),
    (b"<html>oops</html>", None, "schema"),
    (None, b"<html>", "not JSON"),
    (None, {"maintenance_history": "?"}, "unreadable"),
    (urllib.error.HTTPError(URL, 503, "x", {}, None), None, "503"),
    (urllib.error.URLError("down"), None, "down"),
    (None, urllib.error.HTTPError(URL, 500, "x", {}, None), "500"),
], ids=["lost", "truncated", "empty", "html", "board-html", "board-odd", "503", "offline",
        "board-500"])
def test_a_failed_fetch_leaves_nothing_to_publish(tmp_path, history, board, match):
    p = write(tmp_path / "h", day(D1, census=obs()))   # a leftover must not survive
    H._marker(p).write_text('{"days": {}}')
    with pytest.raises((H.HistoryError, OSError), match=match):
        H.fetch(URL, p, _opener(history, board))
    assert not p.exists()
    with pytest.raises(H.HistoryError, match="missing"):
        H.check_publish(p)


def test_a_history_published_empty_can_be_fetched_again(tmp_path):
    p = tmp_path / "h"
    assert H.fetch(URL, p, _opener(b"", {"maintenance_history": {"days": 0}})) == "fetched"
    H.record(p, day(D1, census=obs()))
    assert H.check_publish(p) == 1


def test_a_first_publish_is_seeded_and_only_a_reset_starts_over(tmp_path):
    p = tmp_path / "h"
    assert H.fetch(URL, p, _opener(None, {"history": [1]})) == "seeded"
    assert H.check_publish(p) == 0
    lost = _opener(None, {"maintenance_history": {"days": 9}})
    assert H.fetch(URL, p, lost, reset=True) == "reset"


@pytest.mark.parametrize("edit, match", [
    (lambda e: e[1:], "missing"), (lambda e: [dict(e[0], sources={}), *e[1:]], "altered")])
def test_a_lost_or_altered_past_day_is_never_published(tmp_path, edit, match):
    p = tmp_path / "h"
    H.fetch(URL, p, _opener(TWO))
    write(p, *edit(H.read_history(p)))
    with pytest.raises(H.HistoryError, match=match):
        H.check_publish(p)


def test_the_cli_exits_nonzero_when_the_history_cannot_be_fetched(tmp_path):
    r = subprocess.run([sys.executable, str(BRAIN_HOME / "board" / "_homeostasis_history.py"),
                        "fetch", "--url", "http://127.0.0.1:9/h.jsonl",
                        "--out", str(tmp_path / "h")], capture_output=True, text=True)
    assert r.returncode == 1 and "::error::" in r.stderr and not (tmp_path / "h").exists()


# ---------------------------------------------------------------------- seed --

def test_seeding_keeps_gaps_and_the_ledgers_own_incomplete_modes(tmp_path):
    base = {"sha": "s", "rows": {}, "status": {"refs": "finding", "config": "partial"},
            "findings": {"refs": ["refs:r:f:x"], "config": []}, "evidence": {}}
    ledger = tmp_path / "l"
    ledger.write_text("".join(json.dumps(dict(base, date=d)) + "\n" for d in (D1, D3)))
    snap = tmp_path / "batches" / "2026-12-03-pm.maintain"
    snap.mkdir(parents=True)
    flags = {"ok": True, "stale": False, "partial": False, "why": ""}
    (snap / "board_before.2026-12-03-pm.json").write_text(json.dumps(
        {"ts": D3 + "T14:00:00Z", "sources": {
            "noise": dict(flags, keys=["noise:a:x"]), "hygiene:refs": dict(flags, keys=[]),
            "timing": dict(flags, ok=False, keys=["slow:unit:a:t"])}}))
    (snap / "board_after.broken.json").write_text("{")
    (snap / "board_after.null.json").write_text(json.dumps(
        {"ts": D2 + "T14:00:00Z", "sources": {"noise": None}}))
    (snap / "board_after.future.json").write_text(json.dumps(
        {"ts": "2099-01-01T14:00:00Z", "sources": {"noise": dict(flags, keys=[])}}))
    lines = H.seed(ledger, tmp_path)
    assert [e["date"] for e in lines] == [D1, D3]          # no invented 2 December
    refs, config = (lines[1]["sources"][f"hygiene:{m}"] for m in ("refs", "config"))
    assert (refs["origin"], refs["keys"]) == ("hygiene-ledger", ["refs:r:f:x"])
    assert config["state"] == "partial"
    assert lines[1]["sources"]["noise"]["basis"] is None
    assert lines[1]["sources"]["timing"]["keys"] == []
    H.read_history(write(tmp_path / "h", *lines))


def test_ledger_days_before_a_scanners_rule_change_do_not_compare(tmp_path):
    key = "artifacts:r:data/t.npz"
    lines = H.from_hygiene([
        {"date": d, "sha": "s", "rows": {}, "status": {"artifacts": "debris", "refs": "clean"},
         "findings": {"artifacts": k, "refs": []}}
        for d, k in (("2026-11-30", []), (D2, []), ("2026-12-18", [key]), ("2026-12-19", []),
                     ("2026-12-20", []))])

    def ok(mode, start, end):
        return H.compare(lines, source=f"hygiene:{mode}", start=start, end=end)["comparable"]
    assert not ok("artifacts", "2026-12-18", "2026-12-19")
    assert ok("artifacts", "2026-12-19", "2026-12-20")
    assert ok("refs", D2, "2026-12-19") and not ok("refs", "2026-11-30", D2)
    assert key in lines[2]["sources"]["hygiene:artifacts"]["keys"]   # seen, all the same


# ------------------------------------------------------------------- results --

def test_a_missing_or_partial_day_is_unknown_never_zero_or_fixed():
    lines = [day(D1, noise=obs(["noise:a:x"])),
             day(D2, noise=obs([], state="partial")), day(D4, noise=obs([]))]
    for date in (D2, D3):
        assert H.listed(lines, source="noise", date=date)["value"] is None
        got = H.compare(lines, source="noise", start=D1, end=date)
        assert not got["comparable"] and got["gone"] is None and got["net"] is None
        total = H.causes(lines, sources=["noise"], date=date)
        assert total["value"] is None and "noise" in total["not_read"]
    assert H.compare(lines, source="noise", start=D1, end=D4)["gone"] == ["noise:a:x"]


@pytest.mark.parametrize("other, why", [
    ({"rules": 2}, "coverage changed: rules"), (None, "not recorded")])
def test_a_coverage_break_does_not_compare(other, why):
    lines = [day(D1, noise=obs(["noise:a:x"])), day(D2, noise=obs([], basis=other))]
    got = H.compare(lines, source="noise", start=D1, end=D2)
    assert not got["comparable"] and why in got["why"] and got["appeared"] is None


def test_a_repo_one_day_cannot_speak_for_is_neither_new_nor_gone():
    a = obs(["noise:a:x", "noise:b:x", "noise:c:x", "noise:a:keep"], repos=["a", "b", "c"])
    b = obs(["noise:a:new", "noise:d:x", "noise:a:keep"], repos=["a", "b", "d"], unknown=["b"],
            carried=[])
    got = H.compare([day(D1, noise=a), day(D2, noise=b)], source="noise", start=D1, end=D2)
    assert got["appeared"] == ["noise:a:new"] and got["gone"] == ["noise:a:x"]
    # b is over its cut, c is no longer covered, d is newly covered.
    assert got["unknown"] == ["noise:b:x", "noise:c:x", "noise:d:x"]
    assert got["net"] == 0


def test_steps_add_up_when_a_row_is_unsettled_for_a_day():
    lines = [day(D1, monitoring=obs(["ci:a:T"])),
             day(D2, monitoring=obs([], carried=["ci:a:T"])), day(D3, monitoring=obs(["ci:a:T"]))]
    for start, end in ((D1, D2), (D2, D3)):
        got = H.compare(lines, source="monitoring", start=start, end=end)
        assert (got["appeared"], got["gone"], got["carried"], got["net"]) == \
            ([], [], ["ci:a:T"], 0)
    assert len(H.spans(lines, source="monitoring")["ci:a:T"]) == 1


def test_a_grey_row_is_carried_even_when_another_source_lists_its_key(tmp_path):
    """Through the real reader: red, then grey while the timing source files it."""
    def heart(status):
        doc = _heart_board()
        doc["monitoring"]["findings"] = [
            {"id": "ci_status:demo_lib/workflows/Tests:", "family": "ci_status",
             "subject": "demo_lib/workflows/Tests", "status": status, "fresh": True,
             "summary": "failure", "evidence": {"conclusion": "failure"}}]
        doc["performance"]["gates"] = [
            {"repo": "demo_lib", "id": "gate:demo_lib/Tests", "workflow": "Tests", "state": "red",
             "conclusion": "failure"}]
        return doc
    a = H.observe(*_reads(tmp_path, heart("red")), None)
    b = dict(H.observe(*_reads(tmp_path, heart("grey")), None), date="2026-12-22")
    key = "ci:demo_lib:Tests"
    assert key in a["sources"]["monitoring"]["keys"]
    assert key not in b["sources"]["monitoring"]["keys"]
    assert key in b["sources"]["timing"]["keys"]
    got = H.compare([a, b], source="monitoring", start="2026-12-21", end="2026-12-22")
    assert (got["gone"], got["carried"]) == ([], [key])


def test_a_key_the_board_still_has_a_row_for_is_carried_not_gone():
    lines = [day(D1, monitoring=obs(["ci:a:T"])),
             day(D2, monitoring=obs([], carried=["ci:a:T"]))]
    got = H.compare(lines, source="monitoring", start=D1, end=D2)
    assert (got["gone"], got["carried"], got["net"]) == ([], ["ci:a:T"], 0)


def test_one_message_in_two_repos_is_one_cause_and_the_raw_keys_stay():
    keys = ["noise:a:W:m:text: more", "noise:b:W:m:text: more", "noise:a:W:m:other"]
    lines = [day(D1, noise=obs(keys), census=obs(["no_run:a/x.py", "no_run:b/x.py"]))]
    assert H.listed(lines, source="noise", date=D1)["value"] == 3
    assert H.causes(lines, sources=["noise", "census"], date=D1)["value"] == 4
    assert lines[0]["sources"]["noise"]["keys"] == sorted(keys)


def _ages(*days):
    return H.ages(list(days), source="noise", date=days[-1]["date"])["value"]


def test_an_age_is_exact_only_when_the_day_before_proved_the_finding_absent():
    new, old, end = "noise:a:new", "noise:a:old", noise_day(D3, "noise:a:old", "noise:a:new")
    got = _ages(noise_day(D1, old), noise_day(D2, old), end)
    assert got == {old: {"days": 2, "at_least": True, "at_most": None},
                   new: {"days": 0, "at_least": False, "at_most": 0}}
    # An unread, blind, carried or missing day in between hides the true start.
    for middle in (obs([], state="unread"), obs([old], unknown=["a"]),
                   obs([old], carried=[new]), None):
        days = [noise_day(D1, old), *([day(D2, noise=middle)] if middle else []), end]
        assert _ages(*days)[new] == {"days": 0, "at_least": True, "at_most": 1}


def noise_day(date, *keys, **kw):
    return day(date, noise=obs(keys, **kw))


def test_a_run_ends_under_its_old_basis_too():
    lines = [noise_day(D1, "noise:a:x"), noise_day(D2),
             noise_day(D3, "noise:a:x", basis={"rules": 2})]
    assert _ages(*lines)["noise:a:x"] == {"days": 0, "at_least": True, "at_most": None}
    # A listing without a basis does not hide the one before it.
    lines = [noise_day("2026-11-30", "noise:a:x"), noise_day(D1, "noise:a:x", basis=None),
             *lines[1:]]
    assert H.reappeared(lines, source="noise")["value"] == ["noise:a:x"]


def test_an_age_is_a_minimum_when_another_basis_did_not_list_the_finding():
    lines = [noise_day(D1), noise_day(D2, "noise:a:x"), noise_day(D3, basis={"rules": 2}),
             noise_day(D4, "noise:a:x")]
    assert _ages(*lines)["noise:a:x"] == {"days": 2, "at_least": True, "at_most": None}


def test_a_run_ends_under_the_basis_a_finding_comes_back_on():
    lines = [noise_day(D1, "noise:a:x"), noise_day(D2, basis={"rules": 2}),
             noise_day(D3, "noise:a:x", basis={"rules": 2})]
    assert _ages(*lines)["noise:a:x"] == {"days": 0, "at_least": False, "at_most": 0}
    assert H.reappeared(lines, source="noise")["value"] == ["noise:a:x"]


def test_ages_name_the_findings_over_thirty_days():
    lines = [noise_day("2026-11-01", "noise:a:x", "noise:a:y"),
             noise_day("2026-12-01", "noise:a:x", "noise:a:y"),
             noise_day("2026-12-02", "noise:a:x")]
    assert H.ages(lines, source="noise", date="2026-12-01")["over_30"] == []
    got = H.ages(lines, source="noise", date="2026-12-02")
    assert (got["over_30"], got["oldest"]) == (["noise:a:x"], 31)


CALLS = [("listed", {"source": "noise", "date": D3}),
         ("causes", {"sources": ["noise", "census"], "date": D3}),
         ("compare", {"source": "noise", "start": D1, "end": D3}),
         ("ages", {"source": "noise", "date": D3}), ("reappeared", {"source": "noise"})]


@pytest.mark.parametrize("name, params", CALLS, ids=[c[0] for c in CALLS])
def test_a_result_rebuilds_from_its_cited_observations_alone(name, params):
    lines = [day(D1, noise=obs(["noise:a:x"]), census=obs()), day(D2, noise=obs([])),
             day(D3, noise=obs(["noise:a:x", "noise:a:y"]), census=obs(["no_run:a"]))]
    made = json.loads(json.dumps(H.evaluate(lines, name, **params)))
    assert made["cites"] and H.rebuild(made, lines)["result"] == made["result"]
    changed = copy.deepcopy(lines)
    changed[2]["sources"]["noise"]["keys"].append("noise:a:z")
    with pytest.raises(H.HistoryError, match="cites"):
        H.rebuild(made, changed)
    with pytest.raises(H.HistoryError, match="do not give"):
        H.rebuild(dict(made, result={"value": 99}), lines)


# ---------------------------------------------------------------- dictionary --

def test_every_metric_is_defined_and_every_calculation_exists():
    doc = yaml.safe_load(H.METRICS.read_text())
    assert doc["version"] == 5 and doc["shared_limits"]
    known = {"census", "monitoring", "release", "timing", "noise"} \
        | {f"hygiene:{m}" for m in H.ledger.KEYED_MODES}
    used, measures = set(), set()
    for family in ("software_health", "maintenance_effectiveness", "operational_efficiency"):
        for name, m in doc[family].items():
            assert m["meaning"], name
            if m["status"] == "not-measured":
                assert m["needs"] and not {"calculation", "measure"} & set(m), name
                continue
            assert m["status"] == "measured" and m["limits"] and m["missing"], name
            assert len({"calculation", "measure", "trend", "capacity"} & set(m)) == 1, name
            if "capacity" in m:
                assert callable(getattr(load_module(
                    "_capacity_for_metrics", "board/_homeostasis_capacity.py"), m["capacity"])), name
                continue
            if "trend" in m:
                assert callable(getattr(load_module(
                    "_trends_for_metrics", "board/_homeostasis_trends.py"), m["trend"])), name
                continue
            if "measure" in m:
                measures.add(m["measure"])
            else:
                used.add(m["calculation"])
            assert m["sources"] == "any" or set(m["sources"]) <= known, name
    assert used == set(H.CALCULATIONS)
    assert measures == set(load_module(
        "_recovery_for_metrics", "board/_homeostasis_recovery.py").MEASURES)
    # A new hygiene mode or source must join the total, or it would undercount.
    assert set(doc["maintenance_effectiveness"]["outstanding_causes"]["sources"]) == known
    assert set(H.RULES) == set(M.SOURCES) | {k for k in known if ":" in k}


# --------------------------------------------------------------------- board --

def test_the_board_records_the_day_and_never_renders_it(tmp_path, monkeypatch):
    p = write(tmp_path / "h", day(D1, census=obs()))
    monkeypatch.setenv(H.ENV, str(p))
    section, degraded = {"title": "t", "observation": day(D2, census=obs())}, []
    assert board.record_maintenance(section, degraded) == {"days": 2}
    assert section == {"title": "t"} and degraded == []


@pytest.mark.parametrize("section", [
    None, {"error": "timed out"}, {"observation_error": "KeyError: x"},
    {"observation": day("2026-11-01", census=obs())}],
    ids=["off", "unread", "observer", "older-day"])
def test_a_day_that_cannot_be_recorded_is_a_reported_gap(tmp_path, monkeypatch, section):
    p = write(tmp_path / "h", day(D1, census=obs()))
    before = p.read_bytes()
    monkeypatch.setenv(H.ENV, str(p))
    degraded = []
    assert board.record_maintenance(section, degraded) == {"days": 1}
    assert p.read_bytes() == before and len(degraded) == 1


def test_a_failing_observer_costs_the_line_not_the_section():
    import _homeostasis

    def boom(reads, raw):
        raise KeyError("x")
    got = _homeostasis.collect(None, reader=lambda: ({}, {}, []), observer=boom)
    assert got["count"] == 0 and "KeyError" in got["observation_error"]


def test_the_workflow_fetches_before_rendering_and_fails_closed():
    wf = yaml.safe_load((BRAIN_HOME / ".github/workflows/brain_board.yml").read_text())
    steps = wf["jobs"]["publish"]["steps"]
    at = {n: next(i for i, s in enumerate(steps) if n in s.get("run", ""))
          for n in ("_hygiene_ledger.py fetch", "_homeostasis_history.py fetch", "--apply --out")}
    assert list(at.values()) == sorted(at.values())
    step = steps[at["_homeostasis_history.py fetch"]]
    assert "continue-on-error" not in step and "${{" not in step["run"]
    assert "--reset" not in step["run"] and f"/{H.HISTORY_NAME}?ts=${{RUN_ID}}" in step["run"]
    assert steps[at["--apply --out"]]["env"][H.ENV].endswith("/" + H.HISTORY_NAME)
