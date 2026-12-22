"""Heart incidents: identity, matching, lifecycle and the record (heart-recovery phase 3).

The eight fixtures in `fixtures/heart_incidents/` are replayed from their
evidence alone. The other files are read here only to judge the answer
(`expected.json`) and to supply what a caller would have found: a repair already
under way (`known_repairs.json`) or what happened next (`later.json`).
The rules the fixtures do not reach are tested on made-up projects.
"""

from __future__ import annotations

import ast
import copy
import datetime as dt
import json
import re
from pathlib import Path

import pytest

from _shift_fixtures import BATCH, BRAIN, _batch
import _incidents as inc
import _mind_writer as writer

ROOT = BRAIN / "tests" / "fixtures" / "heart_incidents"
IDS = sorted(p.name for p in ROOT.iterdir() if p.is_dir())
DAY = "2026-03-02"


def load(iid, name="evidence.json"):
    return json.loads((ROOT / iid / name).read_text(encoding="utf-8"))


def replay(iid, records=()):
    ev = load(iid)
    return inc.observe(list(records), inc.read(ev, ev["observed_at"]))["records"]


def failure_keys(ev):
    """Evidence failure id → its key."""
    reading = inc.read(ev, ev["observed_at"])
    return {f["id"]: inc._unit(f, reading, {})["key"] for f in ev["failures"]}


# --- a made-up organism ----------------------------------------

def t(hour, day=2, minute=0):
    return f"2026-03-{day:02d}T{hour:02d}:{minute:02d}:00Z"


def run(n, start, conclusion="failure", workflow="Integrate", repo="hub", **more):
    end = inc._stamp(inc._time(start) + dt.timedelta(minutes=30))
    return {"run_id": n, "url": f"https://ci.invalid/runs/{n}", "repo": repo,
            "workflow": workflow, "conclusion": conclusion, "created_at": start,
            "completed_at": end, "wheel_version": f"1.0.dev{n}", **more}


def fail(script, error, *runs, project="alpha", tail=(), **more):
    return {"project": project, "script": script, "status": "failed", "error": error,
            "traceback_tail": list(tail), "seen_in_runs": list(runs), **more}


def reason(rid, text, *, run_n=None, sig="", **more):
    return {"id": rid, "key": rid.split(":")[0], "severity": "red", "text": text, "repo": "",
            "workflow": "", "run_url": f"https://ci.invalid/runs/{run_n}" if run_n else "",
            "wheel_version": "", "evidence_ts": "", "failure_signature": sig, **more}


def validation(run_n=None, sig=""):
    return reason("validation_failed:integrate", "release validation FAILED (stage integrate)",
                  run_n=run_n, sig=sig)


def behind(lib="alpha", n=3):
    return reason(f"lib_behind:{lib}", f"{lib}: {n} commit(s) behind origin", repo=lib)


def doc(at, *reasons, failures=(), runs=(), vantage="published feed", unobserved=(), **more):
    return {"ts": at, "verdict": "red" if reasons else "green", "vantage": vantage,
            "reasons_detail": list(reasons), "unobserved": list(unobserved),
            "failures": list(failures), "runs": list(runs), **more}


def see(records, document, now=None, **kw):
    return inc.observe(records, inc.read(document, now or document["ts"], **kw))


def failing(at, n, start, *failures, **more):
    """A reading of one failed run and its failures."""
    return doc(at, validation(n), failures=failures, runs=[run(n, start)], **more)


def awaiting(rec, at=t(12)):
    return inc.move(rec, "awaiting-validation", at, "waiting for a run")


ATTR = "AttributeError: 'Widget' object has no attribute 'grid'"
KEYERR = "KeyError: 'redshift'"


def only(items):
    (item,) = items
    return item


# --- the fixtures ----------------------------------------

@pytest.mark.parametrize("iid", IDS)
def test_a_fixture_groups_by_cause(iid):
    """Failures land in the same incident exactly when the full record gives them
    one cause. `hi09` is the exception, tested below."""
    ev, expected = load(iid), load(iid, "expected.json")
    keys = failure_keys(ev)
    found = {frozenset(r["failures"]) for r in replay(iid)}
    wanted = {frozenset(keys[f] for f in c["covers"]) for c in expected["causes"]}
    assert set().union(*found) == set(keys.values())
    if iid != "hi09":
        assert found == wanted
        assert len(found) == expected["incidents"]


def test_hi09_never_joins_two_causes_but_splits_two_of_the_five():
    """Eleven failures, five causes, seven incidents. No incident mixes causes.
    Two causes stay split because the evidence does not join them:

    - the two sparse-operator scripts fail their own assertions, about two
      different classes. That one new default is behind both is known only from
      reading the PR;
    - of the three mixed-setup scripts, two are refused by one library check and
      the third by another, with another message.

    Joining them needs a diagnosis (phase 4), not a looser signature."""
    ev, expected = load("hi09"), load("hi09", "expected.json")
    keys, records = failure_keys(ev), replay("hi09")
    parts = {c["id"]: sum(bool(set(r["failures"]) & {keys[f] for f in c["covers"]})
                          for r in records) for c in expected["causes"]}
    for r in records:
        assert sum(bool(set(r["failures"]) & {keys[f] for f in c["covers"]})
                   for c in expected["causes"]) == 1
    assert parts == {"pooled_emcee_hang": 1, "pooled_zeus": 1, "sparse_route_assertions": 2,
                     "mixed_factor_setups": 2, "weak_jax_visualization": 1}
    assert len(records) == 7


def test_the_same_sentence_does_not_join_hi17_and_hi18():
    morning = replay("hi17")
    both = replay("hi18", morning)
    assert load("hi17")["reasons"][0] in load("hi18")["reasons"]
    assert len(morning) == 2 and len(both) == 3
    assert not set(both[2]["failures"]) & {k for r in morning for k in r["failures"]}
    assert both[2]["episode_of"] == ""


def test_hi17_and_hi18_stay_apart_on_heart_s_feed_alone():
    """Before anyone fetches the report, only its signature tells them apart."""
    def bare(iid):
        ev = load(iid)
        return inc.read({**ev, "failures": [], "runs": []}, ev["observed_at"])
    first = inc.observe([], bare("hi17"))["records"]
    second = inc.observe(first, bare("hi18"))["records"]
    assert len(first) == 1
    assert [r["incident"] for r in second[:1]] == [first[0]["incident"]]
    assert len([h for h in second[0]["history"] if h["event"] == "observed"]) == 1


@pytest.mark.parametrize("iid", IDS)
def test_a_fixture_seen_on_three_shifts_is_one_set_of_incidents(iid):
    ev, records = load(iid), []
    for hours in (0, 10, 24):
        at = inc._stamp(inc._time(ev["observed_at"]) + dt.timedelta(hours=hours))
        records = inc.observe(records, inc.read({**ev, "observed_at": at}, at))["records"]
    assert {frozenset(r["failures"]) for r in records} == {
        frozenset(r["failures"]) for r in replay(iid)}
    for r in records:
        assert len([h for h in r["history"] if h["event"] == "observed"]) == 3
        assert r["stage"] == "detected"


@pytest.mark.parametrize("iid,at,done", [
    ("hi16", "2026-12-20T02:45:00Z", False),   # the run with the fix is in progress
    ("hi16", "2026-12-20T03:19:44Z", True),
    ("hi15", "2026-12-14T15:24:56Z", False),   # one of two workflows Heart cites passed
    ("hi15", "2026-12-14T15:41:20Z", True),
    ("hi17", "2026-12-21T22:00:00Z", False),   # smoke passed; the release run failed
    ("hi17", "2026-12-22T03:01:42Z", True),
    ("hi18", "2026-12-22T03:01:42Z", True),
    ("hi09", "2026-11-26T16:37:02Z", True),
])
def test_a_fixture_is_verified_when_the_record_says_so(iid, at, done):
    """The incident Heart was RED for, with every fix recorded, replayed to `at`."""
    later = load(iid, "later.json")
    fixes = later["fixes"]
    runs = [{**r, "completed_at": r["completed_at"] if r["completed_at"] <= at else ""}
            for r in later["runs"] if r["created_at"] <= at]
    results = []
    for rec in replay(iid):
        if not rec["reasons"]:
            continue
        rec = awaiting(inc.record_fixes(rec, fixes, at), at)
        try:
            results.append(inc.move(rec, "verified", at, "passed", runs=runs)["stage"])
        except inc.IncidentError:
            results.append("open")
    assert ("open" not in results) == done


def test_hi13_a_rerun_clears_it_only_until_a_fix_is_recorded():
    """The same commit passed on a second attempt. Once the fix PR is on the
    record, that older run no longer proves anything."""
    later, at = load("hi13", "later.json"), "2026-12-12T12:00:00Z"
    rec = awaiting(only(replay("hi13")), at)
    assert inc.move(rec, "verified", at, "re-run", runs=later["runs"])["stage"] == "verified"
    with pytest.raises(inc.IncidentError):
        inc.move(inc.record_fixes(rec, later["fixes"], at), "verified", at, "re-run",
                 runs=later["runs"])


def test_the_eight_in_order_never_match_one_another():
    """One record over all eight: two share a Heart reason id three times over
    and two share a failing install check, and still nothing is mistaken for a
    return or added to an older incident. This matches failures only: the PR
    windows, where one fixture answers another, are not read."""
    records = []
    for iid in IDS:
        records = replay(iid, records)
    assert len(records) == sum(len(replay(iid)) for iid in IDS) == 16
    assert not any(r["episode_of"] or r["merged_into"] for r in records)
    assert all(len([h for h in r["history"] if h["event"] == "observed"]) == 1 for r in records)


@pytest.mark.parametrize("iid,parts", [("hi15", 2), ("hi16", 1)])
def test_a_repair_already_open_gives_the_incident_its_pr_and_owner(iid, parts):
    """Which PR repairs which incident is a diagnosis; the full record gives it."""
    ev, keys = load(iid), failure_keys(load(iid))
    known = load(iid, "known_repairs.json")["pull_requests"]
    at, linked = ev["observed_at"], []
    for rec in replay(iid):
        cause = only(c for c in load(iid, "expected.json")["causes"]
                     if set(rec["failures"]) == {keys[f] for f in c["covers"]})
        pulls = [p for p in known if (p["repo"], p["number"]) in {
            (f["repo"], f["number"]) for f in cause["fix_prs"]}]
        rec = inc.move(inc.record_fixes(rec, pulls, at, owner=cause["owner"]), "pr-open", at,
                       "a repair was already open")
        assert only(rec["fixes"])["url"].startswith("https://")
        assert (rec["owner"], rec["cause"]) == (cause["owner"], {})
        with pytest.raises(inc.IncidentError, match="not merged"):
            inc.move(rec, "awaiting-validation", at, "too soon")
        linked.append(rec)
    assert len(linked) == parts
    # The next shift sees the same RED: no second incident, the repair kept.
    next_at = inc._stamp(inc._time(at) + dt.timedelta(hours=6))
    again = inc.observe(linked, inc.read({**ev, "observed_at": next_at}, next_at))["records"]
    assert [(r["incident"], r["stage"], r["owner"], r["fixes"]) for r in again] == [
        (r["incident"], "pr-open", r["owner"], r["fixes"]) for r in linked]


def test_hi09_a_repair_merged_after_the_failing_run_awaits_validation():
    """The PR had merged by the reading, but the failing run is older than it, so
    neither that run nor any other says yet whether it worked."""
    ev = load("hi09")
    at, fixes = ev["observed_at"], load("hi09", "known_repairs.json")["pull_requests"]
    rec = awaiting(inc.record_fixes(replay("hi09")[0], fixes, at), at)
    with pytest.raises(inc.IncidentError, match="not verified"):
        inc.move(rec, "verified", at, "merged", runs=ev["runs"])


def test_hi02_is_disproved_by_a_run_that_was_already_there():
    """Heart cited an April run; a newer one had passed. The passing run is
    evidence, and Heart citing the April run again does not reopen it."""
    ev = load("hi02")
    done = inc.move(awaiting(only(replay("hi02")), ev["observed_at"]), "verified",
                    ev["observed_at"], "a newer run passed", runs=ev["runs"])
    again = {**ev, "observed_at": "2026-10-01T14:00:00Z"}
    res = inc.observe([done], inc.read(again, again["observed_at"]))
    assert res["records"] == [done] and res["changed"] == []
    assert [a["action"] for a in res["actions"]] == ["already verified"]


# --- keys: what is one failure ----------------------------------------

SAME = [
    ("RuntimeError: wheel 2026.3.2.1.dev93701 refused by /tmp/pytest-of-x/a1/image.fits:12",
     "RuntimeError: wheel 2026.3.9.1.dev94001 refused by /home/runner/w/b77/image.fits:98"),
    ("ValueError: bad value 3.14159 at line 254 after 12.5s",
     "ValueError: bad value -2.7e-05 at line 7 after 340 seconds"),
    ("OSError: cannot open /tmp/tmpab12cd/out.txt at 2026-03-02T10:11:12Z",
     "OSError: cannot open /tmp/tmpzz99qq/out.txt at 2026-03-09T01:02:03.5+00:00"),
    ("TypeError: <Widget object at 0x7f00aa11> is not callable in 3fe9aa01bc22",
     "TypeError: <Widget object at 0x55d0ff22> is not callable in 9bc0017de4f1"),
    ("ValueError: shapes (3, 100, 100) do not align", "ValueError: shapes (3, 7) do not align"),
    ("pkg.exc.WidgetError: broken gear", "notebook cell rc=1: WidgetError: broken gear"),
]
DIFFERENT = [
    (ATTR, "AttributeError: 'Widget' object has no attribute 'mask'"),
    (ATTR, "TypeError: 'Widget' object has no attribute 'grid'"),
    ("ValueError: expected float32, got int32", "ValueError: expected float64, got int32"),
    ("RuntimeError: HTTP Error 404 from the index", "RuntimeError: HTTP Error 503 from the index"),
    ("FileNotFoundError: no such file /tmp/a/image.fits",
     "FileNotFoundError: no such file /tmp/a/psf.fits"),
    ("SetupError: is_jax=True, but these have is_jax=False",
     "SetupError: is_jax=False, but these have is_jax=True"),
]


def key_of(error, **more):
    return only(inc.read(failing(t(9), 1, t(8), fail("scripts/a.py", error, 1, **more)),
                         t(9))["failures"])["key"]


@pytest.mark.parametrize("a,b", SAME)
def test_one_failure_keeps_its_key_across_runs(a, b):
    assert key_of(a) == key_of(b)
    assert not key_of(a).endswith("?")


@pytest.mark.parametrize("a,b", DIFFERENT)
def test_two_failures_of_one_script_have_two_keys(a, b):
    assert key_of(a) != key_of(b)


def test_a_message_cut_at_another_length_keeps_its_key():
    long = "SetupError: " + " ".join(f"word{c}" for c in "abcdefghijklmnopqrstuvwxyzabcdefgh")
    assert key_of(long[:190]) == key_of(long[:205])


def test_the_script_s_place_on_the_runner_is_not_part_of_the_key():
    keys = {only(inc.read(failing(t(9), 1, t(8), fail(s, ATTR, 1)), t(9))["failures"])["key"]
            for s in ("scripts/a.py", "/home/runner/work/x/x/scripts/a.py", "./scripts/a.py")}
    assert len(keys) == 1


def test_a_named_test_is_the_check_even_when_the_failure_also_names_its_gate():
    red = reason("lib_ci:alpha", "alpha: CI failure", run_n=1, repo="alpha", workflow="Tests")
    d = doc(t(9), red, runs=[run(1, t(8), workflow="Tests", repo="alpha")],
            failures=[fail("test_a.py::test_x", ATTR, 1, check="lib_ci")])
    assert only(inc.read(d, t(9))["failures"])["check"] == "alpha:test_a.py::test_x"


@pytest.mark.parametrize("error", [
    "", "Command '['python3', 'scripts/deep/a.py']' returned non-zero exit status 1.",
    "AssertionError", "Process completed with exit code 1", "unittest (3.13) failed",
    "RuntimeError: ", "scripts/deep/a.py failed"])
def test_an_error_that_says_nothing_has_no_signature(error):
    assert inc.signature(error) == ""
    assert key_of(error) == "alpha:scripts/a.py|?"


def test_uninformative_errors_never_group():
    blank = "Command 'python x.py' returned non-zero exit status 1."
    three = [fail(f"scripts/{c}.py", e, 1) for c, e in (("a", blank), ("b", blank), ("c", ""))]
    records = see([], failing(t(9), 1, t(8), *three))["records"]
    assert [len(r["failures"]) for r in records] == [1, 1, 1]


def test_an_uninformative_error_is_read_from_its_traceback():
    tail = ['  File "x/y.py", line 3, in go', "E   " + ATTR]
    assert key_of("exit status 1", tail=tail) == key_of(ATTR)


def test_timeouts_join_on_the_stack_they_hung_in_and_not_without_one():
    hang = [f'  File "python3.12/pool/{f}.py", line {n}, in {f}'
            for n, f in enumerate(("poll", "wait", "join"), 1)]
    late = [line.replace("line ", "line 9") for line in hang]
    other = [line.replace("join", "recv") for line in hang]

    def timeout(script, tail):
        return fail(script, "Timed out after 60s", 1, tail=tail, status="timeout")
    records = see([], failing(t(9), 1, t(8), timeout("scripts/a.py", hang),
                              timeout("scripts/b.py", late), timeout("scripts/c.py", other),
                              timeout("scripts/d.py", []), timeout("scripts/e.py", [])))["records"]
    assert sorted(len(r["failures"]) for r in records) == [1, 1, 1, 2]


def test_grouping_needs_one_run_and_one_project_family():
    def groups(*failures):
        d = doc(t(9), validation(1), failures=failures, runs=[run(1, t(7)), run(2, t(8))])
        return sorted(len(r["failures"]) for r in see([], d)["records"])
    assert groups(fail("scripts/a.py", ATTR, 1), fail("scripts/b.py", ATTR, 1)) == [2]
    assert groups(fail("scripts/a.py", ATTR, 1),
                  fail("scripts/b.py", ATTR, 1, project="alpha_test")) == [2]
    assert groups(fail("scripts/a.py", ATTR, 1),
                  fail("scripts/b.py", ATTR, 1, project="beta")) == [1, 1]
    assert groups(fail("scripts/a.py", ATTR, 1), fail("scripts/b.py", ATTR, 2)) == [1, 1]


def test_moved_numbers_open_as_one_incident_and_plain_assertions_do_not():
    moved = [fail(f"scripts/{s}.py", f"AssertionError: {s} likelihood {v} against pinned 7.5", 1)
             for s, v in (("east", 9.25), ("west", 3.5))]
    plain = [fail(f"scripts/{s}.py", f"AssertionError: {s} route was sparse, 2 expected", 1)
             for s in ("north", "south")]
    records = see([], failing(t(9), 1, t(8), *moved, *plain))["records"]
    assert sorted(len(r["failures"]) for r in records) == [1, 1, 2]


# --- matching ----------------------------------------

LETTERS = "abcdefghijkl"


def twelve(at=t(9), n=1, start=t(8)):
    return failing(at, n, start, *(fail(f"scripts/{c}.py", ATTR, n) for c in LETTERS))


def test_partial_overlap_updates_and_opens_only_for_the_unexplained():
    first = only(see([], twelve())["records"])
    res = see([first], failing(t(21), 2, t(20), *(fail(f"scripts/{c}.py", ATTR, 2)
                                                  for c in LETTERS[:10]),
                               fail("scripts/new.py", KEYERR, 2)))
    old, new = res["records"]
    assert old["incident"] == first["incident"] and old["stage"] == "detected"
    states = [e["state"] for e in old["failures"].values()]
    assert (states.count("failing"), states.count("not listed")) == (10, 2)
    coverage = only([h for h in old["history"] if h["event"] == "coverage"])
    assert len(coverage["not_listed"]) == 2 and len(coverage["still_failing"]) == 10
    assert list(new["failures"]) == [k for k in new["failures"] if "scripts/new.py" in k]
    with pytest.raises(inc.IncidentError):
        inc.move(awaiting(old), "verified", t(23), "most pass",
                 runs=[run(2, t(20), "failure")])


def test_a_new_script_with_the_incident_s_own_error_joins_it():
    first = see([], twelve())["records"]
    rec = only(see(first, failing(t(21), 2, t(20), fail("scripts/a.py", ATTR, 2),
                                  fail("scripts/new.py", ATTR, 2)))["records"])
    assert len(rec["failures"]) == 13
    assert only([h for h in rec["history"] if h["event"] == "joined"])["failures"]


def test_a_new_moved_number_does_not_join_an_open_incident():
    """That clue is good enough to start with, not to add to a known failure."""
    def moved(name, n):
        return fail(f"scripts/{name}.py", f"AssertionError: {name} is 9.25 not 7.5", n)
    first = see([], failing(t(9), 1, t(8), moved("east", 1), moved("west", 1)))["records"]
    res = see(first, failing(t(21), 2, t(20), moved("east", 2), moved("north", 2)))["records"]
    assert [len(r["failures"]) for r in res] == [2, 1]


def test_two_overlapping_incidents_each_keep_their_own():
    a = fail("scripts/a.py", ATTR, 1)
    b = fail("scripts/b.py", KEYERR, 1)
    first = see([], failing(t(9), 1, t(8), a, b))["records"]
    assert len(first) == 2
    second = see(first, failing(t(21), 2, t(20), {**b, "seen_in_runs": [2]},
                                {**a, "seen_in_runs": [2]},
                                fail("scripts/c.py", "TypeError: wrong gear", 2)))["records"]
    assert len(second) == 3
    for was, now in zip(first, second):
        assert list(now["failures"]) == list(was["failures"])
        assert only(now["failures"].values())["last_failed"] == t(20)


def test_an_unknown_error_matches_its_own_check_only_and_is_refined():
    blank = fail("scripts/a.py", "exit status 1", 1)
    first = only(see([], failing(t(9), 1, t(8), blank))["records"])
    elsewhere = see([first], failing(t(10), 2, t(9), fail("scripts/b.py", "exit status 1", 2)))
    assert len(elsewhere["records"]) == 2
    known = only(see([first], failing(t(10), 2, t(9), fail("scripts/a.py", ATTR, 2)))["records"])
    assert known["incident"] == first["incident"]
    assert list(known["failures"]) == [key_of(ATTR)]
    # Known now, so another error of that script is another incident.
    assert len(see([known], failing(t(11), 3, t(10),
                                    fail("scripts/a.py", KEYERR, 3)))["records"]) == 2


def test_a_known_error_keeps_its_incident_when_an_unknown_one_joins_it():
    first = see([], failing(t(9), 1, t(8), fail("scripts/a.py", ATTR, 1)))["records"]
    res = see(first, failing(t(10), 2, t(9), fail("scripts/a.py", "exit status 1", 2),
                             fail("scripts/a.py", ATTR, 2)))["records"]
    assert [list(r["failures"])[0].endswith("?") for r in res] == [False, True]


def test_detail_fills_the_incident_opened_for_the_sentence():
    bare = only(see([], doc(t(9), validation(1, "aaaa1111")))["records"])
    detail = failing(t(9, minute=30), 1, t(8), fail("scripts/a.py", ATTR, 1),
                     fail("scripts/b.py", KEYERR, 1))
    res = see([bare], detail)["records"]
    assert len(res) == 2 and res[0]["incident"] == bare["incident"]
    assert all("validation_failed" not in k for r in res for k in r["failures"])
    # The sentence again, with the same report: both own it, nothing opens.
    again = see(res, doc(t(20), validation(1, "aaaa1111")))["records"]
    assert [r["last_observed"] for r in again] == [t(20), t(20)]


def test_a_sentence_that_cannot_say_which_failure_opens_nothing_and_confirms_nothing():
    first = see([], failing(t(9), 1, t(8), fail("scripts/a.py", ATTR, 1)))["records"]
    res = see(first, doc(t(21), validation(2)))
    rec = only(res["records"])
    assert rec["last_observed"] == t(9)
    assert only(rec["failures"].values())["last_failed"] == t(8)
    assert [a["action"] for a in res["actions"] if a["action"] != "observe"] == ["unconfirmed"]


def test_a_bare_incident_is_merged_when_its_failures_are_already_owned():
    owned = see([], failing(t(9), 1, t(8), fail("scripts/a.py", ATTR, 1),
                            fail("scripts/b.py", ATTR, 1)))["records"]
    owned[0]["reasons"]["validation_failed:integrate"]["signatures"] = ["aaaa1111"]
    both = see(owned, doc(t(21), validation(2, "bbbb2222")))["records"]
    assert len(both) == 2
    res = see(both, doc(t(22), validation(2, "bbbb2222"), runs=[run(2, t(20))],
                        failures=[fail("scripts/a.py", ATTR, 2)]))["records"]
    assert res[1]["merged_into"] == res[0]["incident"] and not inc.is_open(res[1])
    assert res[1]["stage"] == "detected" and res[1]["resolved_at"] == ""
    with pytest.raises(inc.IncidentError, match="merged"):
        inc.move(res[1], "diagnosing", t(23), "x")


def test_two_writers_of_one_reading_agree_and_the_writer_keeps_one_row():
    a, b = see([], twelve(), now=t(9)), see([], twelve(), now=t(11))
    assert a["records"] == b["records"]
    text = ""
    for res in (a, b):
        op = inc.ops(res["records"], res["changed"])[0]
        text = writer.jsonl_upsert(text, op["key"], op["row"])
    assert inc.parse(text) == (a["records"], [])


def test_one_reading_applied_twice_changes_nothing():
    first = see([], twelve())
    again = see(first["records"], twelve())
    assert again["changed"] == [] and again["records"] == first["records"]


def test_one_reading_is_one_observation_naming_all_its_runs():
    def both(at, m, n, start):
        return doc(at, validation(m), runs=[run(m, start), run(n, start)], failures=[
            fail("scripts/a.py", ATTR, n), fail("scripts/b.py", ATTR, m, n)])
    rec = only(see(see([], both(t(9), 1, 2, t(8)))["records"], both(t(21), 3, 4, t(20)))["records"])
    seen = [h["runs"] for h in rec["history"] if h["event"] == "observed"]
    assert seen == [["1", "2"], ["3", "4"]]
    # More detail about a reading already taken is not another observation.
    more = both(t(21), 3, 4, t(20))
    more["failures"].append(fail("scripts/c.py", ATTR, 4, 5))
    rec = only(see([rec], more)["records"])
    assert len(rec["failures"]) == 3
    assert len([h for h in rec["history"] if h["event"] == "observed"]) == 2


def test_the_same_run_read_again_is_not_newer_evidence():
    """Heart cites one failed run for hours. A pass that started in between counts."""
    rec = only(see([], doc(t(9), validation(1)))["records"])
    rec = only(see([rec], doc(t(21), validation(1)))["records"])
    assert rec["last_observed"] == t(21)
    assert only(rec["failures"].values())["last_failed"] == t(9)
    passed = {**run(2, t(20), "success"), "passed": ["validation_failed:integrate"]}
    assert inc.move(awaiting(rec), "verified", t(22), "p", runs=[passed])["stage"] == "verified"


def test_ids_do_not_depend_on_the_order_of_the_report():
    d = twelve()
    d2 = {**d, "failures": d["failures"][::-1]}
    assert see([], d)["records"] == see([], d2)["records"]


# --- episodes ----------------------------------------

def verified(day=2):
    rec = only(see([], failing(t(9, day), 1, t(8, day), fail("scripts/a.py", ATTR, 1)))["records"])
    return inc.move(awaiting(rec, t(10, day)), "verified", t(12, day), "it passed",
                    runs=[run(2, t(11, day), "success")])


@pytest.mark.parametrize("days,month,week", [(5, True, True), (20, True, False),
                                             (40, False, False)])
def test_a_verified_failure_that_returns_is_a_linked_episode(days, month, week):
    old = verified()
    start = inc._stamp(inc._time(t(11)) + dt.timedelta(days=days))
    at = inc._stamp(inc._time(start) + dt.timedelta(hours=1))
    res = see([old], failing(at, 7, start, fail("scripts/a.py", ATTR, 7)))["records"]
    assert res[0] == old
    new = res[1]
    assert new["incident"] != old["incident"]
    assert (new["episode_of"], new["episode"]) == (old["incident"], 2)
    assert (new["marks"]["recurring"], new["marks"]["recurring_7d"]) == (month, week)


def test_another_failure_of_a_verified_check_is_not_an_episode():
    res = see([verified()], failing(t(9, 5), 7, t(8, 5), fail("scripts/a.py", KEYERR, 7)))
    assert res["records"][1]["episode_of"] == ""


def test_an_old_run_listed_after_verification_is_not_a_return():
    old = verified()
    res = see([old], failing(t(13), 1, t(8), fail("scripts/a.py", ATTR, 1)))
    assert res["records"] == [old]
    assert [a["action"] for a in res["actions"]] == ["already verified"]


def test_a_repository_s_red_ci_is_not_called_recurring_without_detail():
    def ci(at, n, start):
        return doc(at, reason("lib_ci:alpha", "alpha: CI failure", run_n=n, repo="alpha",
                              workflow="Tests", evidence_ts=start))
    rec = only(see([], ci(t(9), 1, t(8)))["records"])
    done = inc.move(awaiting(rec), "verified", t(14), "it passed", runs=[
        run(2, t(12), "success", "Tests", "alpha")])
    new = see([done], ci(t(9, 5), 5, t(8, 5)))["records"][1]
    assert new["episode_of"] == "" and not new["marks"]["recurring"]
    # The same old run cited again is still not news.
    assert len(see([done], ci(t(15), 1, t(8)))["records"]) == 1


# --- absence, vantage, older feeds ----------------------------------------

def test_no_reading_closes_an_incident():
    rec = only(see([], doc(t(9), validation(1, "aaaa1111")))["records"])
    rid = "validation_failed"
    silent = {
        "missing": ({}, []),
        "old feed": ({"status": "green", "updated": t(10), "items": []}, []),
        "stale": (doc(t(10)), []),
        "unobserved": (doc(t(10), unobserved=[rid]), ["validation_failed:integrate"]),
        "pending": ({**doc(t(10)), "pending": [rid + ":integrate"]}, [rid + ":integrate"]),
        "clear": (doc(t(10)), []),
    }
    for name, (d, unjudged) in silent.items():
        now = t(20) if name == "stale" else t(10)
        out = only(see([rec], d, now=now)["records"])
        assert out["stage"] == "detected" and inc.is_open(out), name
        assert out["unjudged"] == unjudged, name
        assert bool(out["unlisted_since"]) == (name == "clear"), name


def test_a_cloud_reading_cannot_speak_for_the_laptop():
    laptop = doc(t(9), behind(), vantage="laptop")
    rec = only(see([], laptop)["records"])
    for cloud in (doc(t(10)), doc(t(10), unobserved=["lib_behind:alpha"])):
        assert see([rec], cloud)["changed"] == []
        with pytest.raises(inc.IncidentError):
            inc.move(awaiting(rec), "verified", t(13), "the feed is green",
                     reading=inc.read({**cloud, "ts": t(13)}, t(13)))
    # Nor can an old reading, even of the right machine.
    with pytest.raises(inc.IncidentError):
        inc.move(awaiting(rec), "verified", t(23), "pulled",
                 reading=inc.read(doc(t(13), vantage="laptop"), t(23)))
    # Nor does a passing CI run say the checkout was pulled.
    with pytest.raises(inc.IncidentError):
        inc.move(awaiting(rec), "verified", t(13), "ci", runs=[run(9, t(11), "success")])
    seen = inc.read(doc(t(13), vantage="laptop"), t(13))
    done = inc.move(awaiting(rec), "verified", t(13), "pulled", reading=seen)
    assert (done["stage"], done["resolved_at"]) == ("verified", t(13))


def test_another_machine_s_checkout_is_another_failure():
    here = see([], doc(t(9), behind(), vantage="laptop"))["records"]
    both = see(here, doc(t(9), behind()), vantage="workstation")["records"]
    assert len(both) == 2


def test_the_vantage_is_read_from_each_published_shape():
    assert inc.read({"vantage": "cloud snapshot"}, t(1))["vantage"] == inc.FEED
    assert inc.read({"vantage": "local snapshot"}, t(1))["vantage"] == inc.LAPTOP
    assert inc.read({"profile": "default"}, t(1))["vantage"] == inc.LAPTOP
    assert inc.read({"profile": "release-ci"}, t(1))["vantage"] == inc.FEED


@pytest.mark.parametrize("old", [
    {"status": "red", "updated": t(9), "items": [
        {"severity": "red", "text": "alpha: CI failure"},
        {"severity": "red", "text": "alpha: red"}]},
    {"verdict": "red", "ts": t(9), "red_reasons": ["alpha: CI failure"]},
    {"status": "red", "updated": t(9), "source": "published feed", "reasons": [
        {"severity": "red", "text": "alpha: CI failure", "heart_key": "", "repo": ""}]},
])
def test_an_older_feed_falls_back_to_the_classification_key(old):
    rec = only(see([], old, now=t(9))["records"])
    assert list(rec["failures"]) == ["ci:alpha|?"]
    later = {k: ([] if isinstance(v, list) else v) for k, v in old.items()}
    out = only(see([rec], {**later, "status": "green", "verdict": "green"}, now=t(10))["records"])
    assert inc.is_open(out) and out["unlisted_since"] == ""


def test_one_red_read_with_and_without_ids_is_one_incident():
    """Heart's `board.json` has ids and its `state.json` only sentences."""
    ci = reason("lib_ci:alpha", "alpha: CI failure", run_n=1, repo="alpha", workflow="Tests",
                evidence_ts=t(8))

    def plain(at, *texts):
        return {"status": "red", "updated": at, "items": [
            {"severity": "red", "text": x} for x in texts]}
    for first, second in ((doc(t(9), ci), plain(t(21), ci["text"])),
                          (plain(t(9), ci["text"]), doc(t(21), ci))):
        rec = only(see(see([], first, now=t(9))["records"], second, now=t(21))["records"])
        assert rec["last_observed"] == t(21) and len(rec["failures"]) == 1
    # A release sentence fits any release failure: noted, and not confirmed.
    held = see([], doc(t(9), validation(1, "aaaa1111")))["records"]
    rec = only(see(held, plain(t(21), validation()["text"]), now=t(21))["records"])
    assert rec["last_observed"] == t(9) and rec["history"][-1]["event"] == "listed"


@pytest.mark.parametrize("junk", [
    None, [], {}, {"reasons_detail": "x"}, {"reasons_detail": [None, 3, {}]},
    {"reasons_detail": [{"severity": "red", "id": None, "text": None}], "unobserved": None},
    {"failures": [{}], "runs": [{}, None]}, {"verdict": "red"}, {"ts": "yesterday"},
    {"verdict": "red", "red_reasons": ["never seen before"]}])
def test_a_damaged_reading_never_raises_and_never_closes(junk):
    rec = only(see([], twelve())["records"])
    out = inc.observe([rec], inc.read(junk, t(10)))["records"]
    assert out[0]["stage"] == "detected" and inc.is_open(out[0])


def test_a_monitoring_red_under_a_verdict_that_is_not_red_opens_nothing():
    feed = {"status": "green", "updated": t(9), "items": [
        {"severity": "red", "text": "Worktree drift: 3 orphan / 0 missing / 2 dirty"}]}
    assert see([], feed, now=t(9))["records"] == []


# --- stages and evidence ----------------------------------------

FIELDS = {"cause-known": {"cause": {"text": "x", "status": "probable"}},
          "awaiting-human": {"question": "merge it?"}, "blocked": {"blocked_on": "a runner"},
          "pr-open": {"fixes": [{"repo": "alpha", "number": 4, "merged_at": t(7)}]}}


def test_the_stage_table_is_the_whole_law():
    base = verified()
    assert set(inc.STAGES) == {"detected", "diagnosing", "cause-known", "awaiting-human",
                               "repairing", "pr-open", "awaiting-validation", "verified",
                               "blocked"}
    assert [s for s, to in inc.STAGES.items() if "verified" in to] == ["awaiting-validation"]
    for was, allowed in inc.STAGES.items():
        for to in inc.STAGES:
            rec = {**copy.deepcopy(base), "stage": was}
            extra = {**FIELDS.get(to, {}),
                     **({"runs": [run(2, t(11), "success")]} if to == "verified" else {})}
            if to in allowed:
                assert inc.move(rec, to, t(13), "why", **extra)["stage"] == to
            else:
                with pytest.raises(inc.IncidentError, match="not allowed"):
                    inc.move(rec, to, t(13), "why", **extra)


@pytest.mark.parametrize("to", sorted(inc.NEEDS))
def test_a_stage_is_refused_without_what_it_needs(to):
    rec = {**verified(), "stage": "cause-known" if to != "cause-known" else "diagnosing"}
    with pytest.raises(inc.IncidentError, match="needs"):
        inc.move(rec, to, t(13), "why")
    with pytest.raises(inc.IncidentError, match="in words"):
        inc.move(rec, to, t(13), " ", **FIELDS[to])


def test_a_guess_is_not_a_known_cause():
    rec = {**verified(), "stage": "diagnosing"}
    with pytest.raises(inc.IncidentError, match="established or probable"):
        inc.move(rec, "cause-known", t(13), "w", cause={"text": "hm", "status": "unknown"})


GOOD = run(2, t(11), "success")


@pytest.mark.parametrize("why,runs", [
    ("no run", []),
    ("failed", [{**GOOD, "conclusion": "failure"}]),
    ("cancelled", [{**GOOD, "conclusion": "cancelled"}]),
    ("still running", [{**GOOD, "completed_at": ""}]),
    ("finished after now", [{**GOOD, "completed_at": t(23)}]),
    ("older than the failure", [{**GOOD, "created_at": t(7)}]),
    ("the check was not among what passed", [{**GOOD, "passed": ["alpha:scripts/b.py"]}]),
    ("another workflow", [{**GOOD, "workflow": "Docs"}]),
    ("another repository", [{**GOOD, "repo": "beta"}]),
])
def test_verified_needs_a_newer_completed_passing_run_of_the_check(why, runs):
    rec = awaiting(only(see([], failing(t(9), 1, t(8), fail("scripts/a.py", ATTR, 1)))["records"]))
    assert inc.move(rec, "verified", t(12), "passed", runs=[GOOD])["stage"] == "verified"
    with pytest.raises(inc.IncidentError, match="not verified"):
        inc.move(rec, "verified", t(12), "passed", runs=runs)


def test_a_failure_whose_workflow_is_unknown_needs_a_run_that_names_it():
    rec = awaiting(only(see([], doc(t(9), validation(1), failures=[
        fail("scripts/a.py", ATTR, 1)]))["records"]))
    for passed in ([], ["alpha:scripts/b.py"]):
        with pytest.raises(inc.IncidentError):
            inc.move(rec, "verified", t(12), "p", runs=[{**GOOD, "passed": passed}])
    inc.move(rec, "verified", t(12), "p", runs=[{**GOOD, "passed": ["alpha:scripts/a.py"]}])


def test_a_recorded_fix_must_be_merged_and_in_the_run():
    rec = awaiting(only(see([], failing(t(9), 1, t(8), fail("scripts/a.py", ATTR, 1)))["records"]))
    fix = {"repo": "alpha", "number": 4, "merged_at": t(10)}
    fixed = inc.record_fixes(rec, [fix], t(10))
    with_fix = {**GOOD, "contains_fixes": True}
    assert inc.move(fixed, "verified", t(12), "p", runs=[with_fix])["stage"] == "verified"
    for bad_fix, bad_run in ((fix, GOOD), ({**fix, "merged_at": t(11, minute=5)}, with_fix),
                             ({**fix, "merged_at": ""}, with_fix)):
        with pytest.raises(inc.IncidentError):
            inc.move(inc.record_fixes(rec, [bad_fix], t(10)), "verified", t(12), "p",
                     runs=[bad_run])


def test_a_pass_recorded_before_the_fix_is_not_evidence_for_it():
    rec = awaiting(only(see([], failing(t(9), 1, t(8), fail("scripts/a.py", ATTR, 1)))["records"]))
    rec = inc.record_passes(rec, [GOOD], t(12))
    rec = inc.record_fixes(rec, [{"repo": "alpha", "number": 4, "merged_at": t(13)}], t(13))
    with pytest.raises(inc.IncidentError):
        inc.move(rec, "verified", t(14), "it passed")


@pytest.mark.parametrize("field", ["unobserved", "pending"])
def test_verified_is_refused_while_heart_cannot_judge(field):
    rec = awaiting(only(see([], failing(t(9), 1, t(8), fail("scripts/a.py", ATTR, 1)))["records"]))
    blind = {**doc(t(12)), field: ["validation_failed:integrate"]}
    with pytest.raises(inc.IncidentError, match="could not judge"):
        inc.move(rec, "verified", t(12), "p", runs=[GOOD], reading=inc.read(blind, t(12)))
    held = only(see([rec], blind)["records"])
    with pytest.raises(inc.IncidentError, match="could not judge"):
        inc.move(held, "verified", t(12), "p", runs=[GOOD])
    # Nor is a clear reading from before Heart lost sight of it an answer.
    with pytest.raises(inc.IncidentError, match="could not judge"):
        inc.move(held, "verified", t(12), "p", runs=[GOOD], reading=inc.read(doc(t(10)), t(10)))
    freed = only(see([held], doc(t(13)))["records"])
    assert inc.move(freed, "verified", t(13), "p", runs=[GOOD])["stage"] == "verified"


def test_some_checks_passing_is_recorded_and_not_verified():
    """Heart cites two workflows; `b` failed in both and only one has passed."""
    smoke = reason("ws_ci:alpha:Smoke", "alpha: Smoke failure on main", run_n=2, repo="alpha",
                   workflow="Smoke", evidence_ts=t(8))
    runs = [run(1, t(8)), run(2, t(8), "failure", "Smoke", "alpha")]
    d = doc(t(9), validation(1), smoke, runs=runs,
            failures=[fail("scripts/a.py", ATTR, 1), fail("scripts/b.py", ATTR, 1, 2)])
    rec = awaiting(only(see([], d)["records"]))
    part = inc.record_passes(rec, [run(3, t(11), "success")], t(12))
    assert sorted(e["state"] for e in part["failures"].values()) == ["failing", "passed"]
    assert part["stage"] == "awaiting-validation" and inc.is_open(part)
    assert part["history"][-1]["event"] == "passed" and part["history"][-1]["still_failing"]
    with pytest.raises(inc.IncidentError, match="scripts/b.py"):
        inc.move(part, "verified", t(12), "p")
    # The first pass is kept, an older run cannot displace it, and a second run
    # completes the evidence; a newer failure of the first check takes it back.
    rest = [run(4, t(11), "success", "Smoke", "alpha"), run(5, t(7), "success")]
    assert inc.move(part, "verified", t(12), "p", runs=rest)["stage"] == "verified"
    back = only(see([part], failing(t(14), 6, t(13), fail("scripts/a.py", ATTR, 6)))["records"])
    with pytest.raises(inc.IncidentError, match="scripts/a.py"):
        inc.move(back, "verified", t(15), "p", runs=rest)


def test_a_second_failed_attempt_of_one_run_is_newer_evidence():
    f = fail("scripts/a.py", ATTR, 1)
    rec = see([], failing(t(9), 1, t(8), f))["records"]
    rec = only(see(rec, failing(t(14), 1, t(13), f))["records"])
    with pytest.raises(inc.IncidentError):
        inc.move(awaiting(rec), "verified", t(15), "p", runs=[GOOD])


def test_a_failure_a_run_must_test_is_never_verified_by_a_reading():
    """Heart no longer listing an install check is not the check passing."""
    red = reason("install_not_ready:testpypi:F", "install verification FAILED (testpypi; checks F)")
    failure = fail("", ATTR, project="verify_install", check="F")
    rec = awaiting(only(see([], doc(t(9), red, failures=[failure]))["records"]))
    clear = inc.read(doc(t(12)), t(12))
    assert inc._heart_says(rec, clear)[0] == "clear"
    with pytest.raises(inc.IncidentError):
        inc.move(rec, "verified", t(12), "green", reading=clear)


@pytest.mark.parametrize("stage", ["blocked", "awaiting-human", "awaiting-validation"])
def test_a_waiting_incident_is_still_observed(stage):
    rec = only(see([], twelve())["records"])
    rec = inc.move(inc.move(rec, "diagnosing", t(10), "look"), stage, t(10), "w",
                   **FIELDS.get(stage, {}))
    out = only(see([rec], twelve(t(21), 2, t(20)))["records"])
    assert (out["stage"], out["last_observed"]) == (stage, t(21))
    assert out["question"] == rec["question"] and out["blocked_on"] == rec["blocked_on"]


def test_history_is_only_ever_added_to():
    steps = [only(see([], twelve())["records"])]
    steps.append(only(see(steps[-1:], twelve(t(15), 2, t(14)))["records"]))
    steps.append(inc.move(steps[-1], "diagnosing", t(16), "reading the log"))
    steps.append(inc.escalate(steps[-1], t(17), "third shift"))
    steps.append(inc.move(steps[-1], "cause-known", t(18), "found", **FIELDS["cause-known"]))
    for was, now in zip(steps, steps[1:]):
        assert now["history"][:len(was["history"])] == was["history"]
        assert len(now["history"]) > len(was["history"])
    last = steps[-1]["history"][-1]
    assert (last["was"], last["now"], last["why"], last["at"]) == (
        "diagnosing", "cause-known", "found", t(18))
    assert steps[-1]["marks"]["escalated"]


# --- the record ----------------------------------------

def test_rows_this_version_cannot_read_are_kept_and_reported():
    good = only(see([], twelve())["records"])
    future = {**good, "schema": 99, "incident": "hi-future", "secret": 1}
    broken = {**good, "incident": "hi-broken", "failures": {"k": {}}}
    lines = ["{cut short", json.dumps(future), json.dumps([1]), json.dumps(broken),
             json.dumps(good, sort_keys=True)]
    text = "\n".join(lines) + "\n"
    records, problems = inc.parse(text)
    assert records == [good]
    assert [p["raw"] for p in problems] == lines[:4]
    res = see(records, twelve(t(21), 2, t(20)))
    op = inc.ops(res["records"], res["changed"])[0]
    assert writer.jsonl_upsert(text, op["key"], op["row"]).splitlines()[:4] == lines[:4]


def test_an_incident_is_never_written_over_a_row_that_cannot_be_read():
    rec = only(see([], twelve())["records"])
    records, problems = inc.parse(json.dumps({**rec, "schema": 99}))
    res = inc.observe(records, inc.read(twelve(), t(9)), inc.unreadable_ids(records, problems))
    assert res["records"] == [] and res["changed"] == []
    assert [a["action"] for a in res["actions"]] == ["refused"]


def test_the_ops_are_valid_for_the_mind_writer():
    class Ledger:
        @staticmethod
        def is_ledger_path(path):
            return path.startswith("batches/")
    records = replay("hi17")
    out = inc.ops(records, [r["incident"] for r in records])
    assert [o["op"] for o in out] == ["jsonl-upsert", "table-upsert"] * 2
    assert [e for o in out for e in writer.validate_op(o, Ledger)] == []
    page = ""
    for o in out[1::2] + out[1::2]:
        page = writer.table_upsert(page, o["key"], o["row"], o["header"])
    assert page.count("| hi-") == 2 and page.startswith("# Heart incidents")
    assert "?" not in [c for line in page.splitlines() if line.startswith("| hi-")
                       for c in writer._cells(line)]


def test_nothing_in_an_incident_reads_as_an_acknowledgement():
    ack = "heart-ack: yes, launch"
    d = failing(t(9), 1, t(8), fail("scripts/heart-ack: ok.py", f"KeyError: {ack}", 1,
                                    project="heart_ack"))
    d["reasons_detail"][0]["text"] = ack
    rec = only(see([], d)["records"])
    rec = inc.move(rec, "blocked", t(10), ack, blocked_on=ack, owner=ack)
    text = json.dumps(inc.ops([rec], [rec["incident"]]))
    assert not re.search(r"(?i)heart[-_]ack", text)


def test_the_module_is_pure_and_knows_no_fixture():
    source = (BATCH / "_incidents.py").read_text(encoding="utf-8")
    names = {a.name.split(".")[0] for n in ast.walk(ast.parse(source))
             if isinstance(n, ast.Import) for a in n.names}
    assert not names & {"subprocess", "socket", "urllib", "os", "time", "random"}
    assert not re.search(r"\.now\(|utcnow|\.today\(|write_text|open\(['\"]", source)
    assert not re.search(r"\bhi\d\d\b|expected\.json|later\.json|hints|pinned_answers|"
                         r"known_repairs", source)


# --- the command ----------------------------------------

@pytest.fixture
def mind(tmp_path):
    (tmp_path / inc.DIR).mkdir(parents=True)
    return tmp_path


def _tree(root: Path):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_the_command_lists_and_replays_and_writes_nothing(mind, capsys, monkeypatch):
    assert _batch.main(["incidents", "--mind", str(mind)]) == 0
    assert "0 open" in capsys.readouterr().out
    records = replay("hi17")
    (mind / inc.JSONL).write_text("".join(json.dumps(r) + "\n" for r in records))
    before = _tree(mind)
    assert _batch.main(["incidents", "--mind", str(mind), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["incidents"] == records
    args = ["incidents", "--mind", str(mind), "--replay", str(ROOT / "hi18" / "evidence.json")]
    assert _batch.main(args) == 0
    text = capsys.readouterr().out
    assert "- open hi-2026-12-21-" in text and "none written" in text
    assert _batch.main([*args, "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)["ops"]) >= 2
    assert _tree(mind) == before


def test_the_command_reports_what_it_cannot_read(mind, tmp_path, capsys):
    (mind / inc.JSONL).write_text("{oops\n")
    assert _batch.main(["incidents", "--mind", str(mind)]) == 1
    assert "line 1 not read" in capsys.readouterr().out
    assert _batch.main(["incidents", "--mind", str(tmp_path / "none")]) == 4
    (mind / "r.json").write_text("{}")
    assert _batch.main(["incidents", "--mind", str(mind), "--replay", str(mind / "r.json")]) == 2
    assert _batch.main(["incidents", "--mind", str(mind), "--replay", str(mind / "no.json")]) == 2
