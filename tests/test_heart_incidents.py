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


def later_runs(iid):
    """The later runs as a caller hands them over: checks under the names the
    incident uses, which are the evidence's own failure ids."""
    ids = {f["id"]: failure_keys(load(iid))[f["id"]].rsplit("|", 1)[0]
           for f in load(iid)["failures"]}
    return [{**r, "checks": {ids[i]: v for i, v in r["checks"].items()}}
            for r in load(iid, "later.json")["runs"]]


def failure_keys(ev):
    """Evidence failure id → its key."""
    reading = inc.read(ev, ev["observed_at"])
    return {f["id"]: inc._unit(f, reading)["key"] for f in ev["failures"]}


# --- a made-up organism ----------------------------------------

def t(hour, day=2, minute=0):
    return f"2026-03-{day:02d}T{hour:02d}:{minute:02d}:00Z"


def run(n, start, conclusion="failure", workflow="Integrate", repo="hub", **more):
    end = inc._stamp(inc._time(start) + dt.timedelta(minutes=30))
    return {"run_id": n, "url": f"https://ci.invalid/runs/{n}", "repo": repo,
            "workflow": workflow, "conclusion": conclusion, "created_at": start,
            "completed_at": end, "wheel_version": f"1.0.dev{n}", **more}


def ok(n, start, *scripts, workflow="Integrate", repo="hub", **more):
    """A passing run that lists these scripts of `alpha` as passed."""
    return run(n, start, "success", workflow, repo,
               checks={f"alpha:scripts/{s}.py": "passed" for s in scripts or "a"}, **more)


GOOD = ok(2, t(11))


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


def see(records, document, now=None):
    return inc.observe(records, inc.read(document, now or document["ts"]))


def failing(at, n, start, *failures, **more):
    """A reading of one failed run and its failures."""
    return doc(at, validation(n), failures=failures, runs=[run(n, start)], **more)


def awaiting(rec, at=t(12)):
    return inc.move(rec, "awaiting-validation", at, "waiting for a run")


ATTR = "AttributeError: 'Widget' object has no attribute 'grid'"
KEYERR = "KeyError: 'redshift'"
SCRIPT = "alpha:scripts/a.py"


def only(items):
    (item,) = items
    return item


def one_failure():
    """`alpha:scripts/a.py` failed in run 1, and its repair awaits validation."""
    return awaiting(only(see([], failing(t(9), 1, t(8), fail("scripts/a.py", ATTR, 1)))["records"]))


def events(rec, name):
    return [h for h in rec["history"] if h["event"] == name]


# --- the fixtures ----------------------------------------

@pytest.mark.parametrize("iid", IDS)
def test_a_fixture_groups_by_cause(iid):
    """Failures land in the same incident exactly when the full record gives them
    one cause. `hi09` and `hi17` are the exceptions, tested below."""
    ev, expected = load(iid), load(iid, "expected.json")
    keys = failure_keys(ev)
    found = {frozenset(r["failures"]) for r in replay(iid)}
    wanted = {frozenset(keys[f] for f in c["covers"]) for c in expected["causes"]}
    assert set().union(*found) == set(keys.values())
    if iid not in ("hi09", "hi17"):
        assert found == wanted
        assert len(found) == expected["incidents"]


def test_hi09_never_joins_two_causes_but_splits_two_of_the_five():
    """Eleven failures, five causes, eight incidents. No incident mixes causes.
    Two causes stay split because the evidence does not join them:

    - the two sparse-operator scripts fail their own assertions, about two
      different classes. That one new default is behind both is known only from
      reading the PR;
    - the three mixed-setup scripts are refused with three different messages.
      Two were raised in one library call, which is not enough to join them.

    Joining them needs a diagnosis (phase 4), not a looser signature."""
    ev, expected = load("hi09"), load("hi09", "expected.json")
    keys, records = failure_keys(ev), replay("hi09")
    parts = {c["id"]: sum(bool(set(r["failures"]) & {keys[f] for f in c["covers"]})
                          for r in records) for c in expected["causes"]}
    for r in records:
        assert sum(bool(set(r["failures"]) & {keys[f] for f in c["covers"]})
                   for c in expected["causes"]) == 1
    assert parts == {"pooled_emcee_hang": 1, "pooled_zeus": 1, "sparse_route_assertions": 2,
                     "mixed_factor_setups": 3, "weak_jax_visualization": 1}
    assert len(records) == 8
    basis = {r["history"][0].get("basis") for r in records if len(r["failures"]) > 1}
    assert basis == {None, "hung in one call, probable"}


def test_hi17_leaves_out_one_script_whose_message_compares_nothing():
    """Thirteen failures, two causes, three incidents. Eleven of the twelve moved
    pins say what they were compared with. `interferometer/.../rectangular_mge.py`
    says the likelihood did not respond to a changed mass, which by itself is a
    different complaint: only the PR that moved them all shows it is not."""
    keys, records = failure_keys(load("hi17")), replay("hi17")
    pins = next(c for c in load("hi17", "expected.json")["causes"] if len(c["covers"]) == 12)
    parts = sorted((r for r in records if set(r["failures"]) <= {keys[f] for f in pins["covers"]}),
                   key=lambda r: len(r["failures"]))
    assert [len(r["failures"]) for r in parts] == [1, 11] and len(records) == 3
    assert "interferometer/jax_likelihood/rectangular_mge.py" in only(parts[0]["failures"])
    assert parts[1]["history"][0]["basis"] == "moved numbers, probable"


def test_the_same_sentence_does_not_join_hi17_and_hi18():
    morning = replay("hi17")
    both = replay("hi18", morning)
    assert load("hi17")["reasons"][0] in load("hi18")["reasons"]
    assert len(morning) == 3 and len(both) == 4
    assert not set(both[3]["failures"]) & {k for r in morning for k in r["failures"]}
    assert both[3]["episode_of"] == ""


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
            for r in later_runs(iid) if r["created_at"] <= at]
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
    assert inc.move(rec, "verified", at, "re-run", runs=later_runs("hi13"))["stage"] == "verified"
    with pytest.raises(inc.IncidentError):
        inc.move(inc.record_fixes(rec, later["fixes"], at), "verified", at, "re-run",
                 runs=later_runs("hi13"))


def test_the_eight_in_order_never_match_one_another():
    """One record over all eight: two share a Heart reason id three times over
    and two share a failing install check, and still nothing is mistaken for a
    return or added to an older incident. This matches failures only: the PR
    windows, where one fixture answers another, are not read."""
    records = []
    for iid in IDS:
        records = replay(iid, records)
    assert len(records) == sum(len(replay(iid)) for iid in IDS) == 18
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
    ("ValueError: unknown names {'a1x', 'b2x', 'c3x'}",
     "ValueError: unknown names {'c3x', 'a1x', 'b2x'}"),
    (ATTR, ATTR + ". Did you mean: 'grids'?"),
    ("ImportError: python3.12 build lacks gear", "ImportError: python3.13 build lacks gear"),
    ("OSError: cannot open tmpab12cd9x", "OSError: cannot open tmpzz88qq1w"),
    ("pkg.exc.WidgetError: broken gear", "notebook cell rc=1: WidgetError: broken gear"),
]
DIFFERENT = [
    (ATTR, "AttributeError: 'Widget' object has no attribute 'mask'"),
    (ATTR, "TypeError: 'Widget' object has no attribute 'grid'"),
    ("ValueError: expected float32, got int32", "ValueError: expected float64, got int32"),
    ("RuntimeError: HTTP Error 404 from the index", "RuntimeError: HTTP Error 503 from the index"),
    ("FileNotFoundError: no such file /tmp/a/image.fits",
     "FileNotFoundError: no such file /tmp/a/psf.fits"),
    ("ValueError: unknown names {'a1x', 'b2x'}", "ValueError: unknown names {'a1x', 'c3x'}"),
    ("ValueError: loss became nan here", "ValueError: loss became 3.2 here"),
    ("ValueError: no template for it", "ValueError: no tmpl for it"),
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


def test_other_errors_never_join_on_where_they_were_raised():
    """Every script a runner starts fails in the same runner frames."""
    tail = [f'  File "lib/runner.py", line {n}, in {f}' for n, f in enumerate(("go", "do", "end"))]

    def opened(*errors):
        return len(see([], failing(t(9), 1, t(8), *(
            fail(f"scripts/{i}.py", e, 1, tail=tail) for i, e in enumerate(errors))))["records"])
    assert opened("ValueError: bad cog", "ValueError: other thing") == 2
    assert opened("exit status 1", "exit status 1", "") == 3


def test_a_group_says_when_it_is_only_probable():
    pins = [fail(f"scripts/{s}.py", f"AssertionError: {s} 9.25 != 7.5", 1)
            for s in ("east", "west")]
    same = [fail(f"scripts/{s}.py", ATTR, 1) for s in "cd"]
    a, b = see([], failing(t(9), 1, t(8), *pins, *same))["records"]
    assert {len(a["failures"]), len(b["failures"])} == {2}
    assert {r["history"][0].get("basis") for r in (a, b)} == {None, "moved numbers, probable"}
    # Also when the group fills an incident that was only a sentence.
    bare = see([], doc(t(9), validation(1)))["records"]
    filled = only(see(bare, failing(t(10), 1, t(8), *pins))["records"])
    assert only(events(filled, "refined"))["basis"] == "moved numbers, probable"


@pytest.mark.parametrize("message", [
    "compile took 41.2 s, cap 30.5", "needs jax 0.12 or newer, expected 0.12.1",
    "elapsed 41.2 vs 30.5", "memory 3.5 != 2.5", "the count 3 != 2",
    "loss 9.25 looked odd"])
def test_timings_versions_and_counts_are_not_moved_pins(message):
    pin = fail("scripts/a.py", "AssertionError: log likelihood 9.25 != 7.5", 1)
    other = fail("scripts/b.py", "AssertionError: " + message, 1)
    assert len(see([], failing(t(9), 1, t(8), pin, other))["records"]) == 2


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
                                  fail("scripts/new.py", ATTR, 2, 9)))["records"])
    assert len(rec["failures"]) == 13
    assert events(rec, "observed")[-1]["runs"] == ["2", "9"]
    assert "scripts/new.py" in only(only(events(rec, "joined"))["failures"])


def test_a_join_is_reported_as_an_action():
    first = see([], twelve())["records"]
    res = see(first, failing(t(21), 2, t(20), fail("scripts/a.py", ATTR, 2),
                             fail("scripts/new.py", ATTR, 2)))
    assert "scripts/new.py" in only(a for a in res["actions"] if a["action"] == "joined")["detail"]
    # So is the first detail behind a sentence.
    bare = see([], doc(t(9), validation(1)))["records"]
    for detail in (twelve(), doc(t(10), validation(2, "aaaa1111"))):
        assert "joined" in [a["action"] for a in see(bare, detail)["actions"]]


@pytest.mark.parametrize("repair", ["awaiting", "fix"])
def test_nothing_joins_an_incident_whose_repair_is_in_hand(repair):
    old = only(see([], twelve())["records"])
    old = awaiting(old) if repair == "awaiting" else inc.record_fixes(
        old, [{"repo": "alpha", "number": 4}], t(12))
    res = see([old], failing(t(21), 2, t(20), fail("scripts/a.py", ATTR, 2),
                             fail("scripts/new.py", ATTR, 2)))
    was, new = res["records"]
    assert set(was["failures"]) == set(old["failures"])
    assert "scripts/new.py" in only(new["failures"])
    assert only(new["links"])["incident"] == old["incident"]
    assert [a["action"] for a in res["actions"]][:2] == ["open", "linked"]
    # Nor does the detail of a newer run fill a sentence that has a repair.
    bare = only(see([], doc(t(9), validation(1)))["records"])
    bare = awaiting(bare) if repair == "awaiting" else inc.record_fixes(
        bare, [{"repo": "alpha", "number": 4}], t(12))
    for later in (failing(t(21), 2, t(20), fail("scripts/a.py", ATTR, 2)),
                  doc(t(21), validation(2, "aaaa1111"))):
        assert list(see([bare], later)["records"][0]["failures"]) == list(bare["failures"])


def test_another_error_of_a_held_check_opens_a_linked_incident():
    first = see([], failing(t(9), 1, t(8), fail("scripts/a.py", ATTR, 1)))["records"]
    res = see(first, failing(t(21), 2, t(20), fail("scripts/a.py", KEYERR, 2)))
    new = res["records"][1]
    assert new["links"] == [{"incident": first[0]["incident"],
                             "why": "same check, different error"}]
    assert new["history"][0]["links"] == new["links"]
    assert [a["action"] for a in res["actions"] if a["incident"] == new["incident"]] == [
        "open", "linked"]


def test_a_split_keeps_the_history_on_both_sides_and_stays_split():
    rec = only(see([], twelve())["records"])
    rec = inc.record_fixes(rec, [{"repo": "alpha", "number": 4}], t(10))
    keys = [k for k in rec["failures"] if "/a.py" in k or "/b.py" in k]
    left, new = inc.split(rec, keys, t(11), "another cause")
    assert inc.split(rec, keys[::-1], t(11), "another cause") == (left, new)
    assert sorted(new["failures"]) == sorted(keys) and len(left["failures"]) == 10
    assert new["incident"] != rec["incident"] == left["incident"]
    for part, other in ((left, new), (new, left)):
        assert part["history"][:-1] == rec["history"]
        assert (part["history"][-1]["event"], part["history"][-1]["other"]) == (
            "split", other["incident"])
        assert only(part["links"])["incident"] == other["incident"]
        assert part["reasons"] == rec["reasons"]
    assert (new["stage"], new["fixes"], left["fixes"]) == ("detected", [], rec["fixes"])
    text = "".join(json.dumps(r) + "\n" for r in (left, new))
    assert inc.parse(text) == ([left, new], [])
    again = see([left, new], twelve(t(21), 2, t(20)))["records"]
    assert [len(r["failures"]) for r in again] == [10, 2]


@pytest.mark.parametrize("keys,why", [([], "x"), (["nobody"], "x"), ("all", "x"), ("one", " ")])
def test_a_split_that_makes_no_sense_is_refused(keys, why):
    rec = only(see([], twelve())["records"])
    keys = {"all": list(rec["failures"]), "one": list(rec["failures"])[:1]}.get(str(keys), keys)
    with pytest.raises(inc.IncidentError):
        inc.split(rec, keys, t(11), why)
    with pytest.raises(inc.IncidentError, match="only an open"):
        inc.split(verified(), ["x"], t(13), "x")


def test_a_new_moved_number_does_not_join_an_open_incident():
    """That clue is good enough to start with, not to add to a known failure."""
    def moved(name, n):
        return fail(f"scripts/{name}.py", f"AssertionError: {name} 9.25 != 7.5", n)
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
        for op in inc.ops(res["records"], res["changed"], [], text)[:1]:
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
    rec = only(see([rec], doc(t(21), validation(1), runs=[run(1, t(8))]))["records"])
    assert rec["last_observed"] == t(21)
    assert only(rec["failures"].values())["last_failed"] == t(9)
    passed = run(2, t(20), "success")
    assert inc.move(awaiting(rec), "verified", t(22), "p", runs=[passed])["stage"] == "verified"


def test_ids_do_not_depend_on_the_order_of_the_report():
    d = twelve()
    d2 = {**d, "failures": d["failures"][::-1]}
    assert see([], d)["records"] == see([], d2)["records"]


# --- episodes ----------------------------------------

def verified(day=2):
    rec = only(see([], failing(t(9, day), 1, t(8, day), fail("scripts/a.py", ATTR, 1)))["records"])
    return inc.move(awaiting(rec, t(10, day)), "verified", t(12, day), "it passed",
                    runs=[ok(2, t(11, day))])


@pytest.mark.parametrize("days,recurring", [(5, True), (29, True), (31, False)])
def test_a_verified_failure_that_returns_is_a_linked_episode(days, recurring):
    old = verified()
    start = inc._stamp(inc._time(t(11)) + dt.timedelta(days=days))
    at = inc._stamp(inc._time(start) + dt.timedelta(hours=1))
    res = see([old], failing(at, 7, start, fail("scripts/a.py", ATTR, 7)))["records"]
    assert res[0] == old
    new = res[1]
    assert new["incident"] != old["incident"]
    assert (new["episode_of"], new["episode"]) == (old["incident"], 2)
    assert new["marks"]["recurring"] == recurring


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
        "old feed": ({"verdict": "green", "ts": t(10)}, []),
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


def test_a_reading_that_does_not_say_where_it_was_made_clears_no_checkout():
    """It counts as the published feed, which may itself have shown a checkout."""
    rec = only(see([], doc(t(9), behind()))["records"])
    nowhere = {k: v for k, v in doc(t(13)).items() if k != "vantage"}
    blind = {k: v for k, v in doc(t(13)).items() if k != "unobserved"}
    for d, cleared in ((nowhere, False), (blind, False), (doc(t(13)), True)):
        assert (inc.missing_evidence(rec, [], t(13), inc.read(d, t(13))) == []) == cleared


def test_a_state_no_run_tests_is_answered_by_a_newer_reading():
    red = reason("floor:alpha", "alpha: floor 2.0 names a yanked release", repo="alpha")
    rec = awaiting(only(see([], doc(t(9), red))["records"]))
    assert only(rec["failures"].values())["kind"] == "state"
    for d in (doc(t(13), red), doc(t(8))):
        assert inc.missing_evidence(rec, [GOOD], t(13), inc.read(d, t(13)))
    assert inc.missing_evidence(rec, [], t(13), inc.read(doc(t(13)), t(13))) == []


def test_another_machine_s_checkout_is_another_failure():
    here = see([], doc(t(9), behind(), vantage="laptop"))["records"]
    both = see(here, doc(t(9), behind(), vantage="workstation"))["records"]
    assert len(both) == 2


def test_the_vantage_is_read_from_each_published_shape():
    assert inc.read({"vantage": "cloud snapshot"}, t(1))["vantage"] == inc.FEED
    assert inc.read({"vantage": "local snapshot"}, t(1))["vantage"] == inc.LAPTOP
    assert inc.read({"profile": "default"}, t(1))["vantage"] == inc.LAPTOP
    assert inc.read({"profile": "release-ci"}, t(1))["vantage"] == inc.FEED
    assert inc.read({"vantage": {"source": "laptop"}}, t(1))["vantage"] == inc.LAPTOP


@pytest.mark.parametrize("old", [
    {"status": "red", "updated": t(9), "items": [{"severity": "red", "text": "alpha: CI failure"}]},
    {"verdict": "red", "ts": t(9), "red_reasons": ["alpha: CI failure"]},
    {"verdict": "red", "ts": t(9), "reasons_detail": None,
     "runs": [run(1, t(8))], "failures": [fail("scripts/a.py", ATTR, 1)]},
])
def test_a_reading_without_reasons_detail_opens_and_clears_nothing(old):
    rec = one_failure()
    for records in ([], [rec]):
        res = see(records, old, now=t(9))
        said = str(old.get("verdict") or old.get("status") or "no verdict").upper()
        assert f"({said})" in only(res["actions"])["detail"]
        assert res["records"] == records and res["changed"] == []
    with pytest.raises(inc.IncidentError, match="could not be read whole"):
        inc.move(rec, "verified", t(12), "p", runs=[GOOD], reading=inc.read(old, t(9)))


@pytest.mark.parametrize("junk", [
    None, [], {}, {"reasons_detail": "x"}, {"reasons_detail": [None, 3, {}]},
    {"reasons_detail": [{"severity": "red", "id": None, "text": None}], "unobserved": None},
    {"failures": [{}], "runs": [{}, None]}, {"verdict": "red"}, {"ts": "yesterday"},
    {"verdict": "red", "red_reasons": ["never seen before"]}])
def test_a_damaged_reading_never_raises_and_never_closes(junk):
    rec = only(see([], twelve())["records"])
    out = inc.observe([rec], inc.read(junk, t(10)))["records"]
    assert out[0]["stage"] == "detected" and inc.is_open(out[0])


@pytest.mark.parametrize("field,value", [
    ("reasons_detail", [None]), ("reasons_detail", [{}]), ("reasons_detail", [3]),
    ("reasons_detail", [{"severity": "red"}]),
    ("reasons_detail", [{"severity": "red", "text": "x"}]),
    ("unobserved", [None]), ("pending", "x"), ("failures", [None]), ("runs", {}),
])
def test_a_part_that_cannot_be_read_is_reported_and_the_reading_clears_nothing(field, value):
    rec = only(see([], doc(t(9), validation(1, "aaaa1111")))["records"])
    res = see([rec], {**doc(t(10)), field: value})
    assert only(res["actions"])["action"] == "unreadable" and res["changed"] == []
    assert field.split("_")[0].rstrip("s") in res["actions"][0]["detail"]


JUNK = (None, 3, "x", [], {}, [None], {"x": None}, True, "\ud800")


def _spoiled(node):
    """`node` with each value inside it replaced, one at a time, by junk."""
    items = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(
        node, list) else ()
    for k, v in list(items):
        for bad in (*JUNK, *_spoiled(v)):
            out = copy.copy(node)
            out[k] = bad
            yield out


def test_no_single_bad_value_in_a_reading_or_a_row_raises():
    first = failing(t(9), 1, t(8), fail("scripts/a.py", ATTR, 1, tail=["E  " + ATTR]))
    for d in _spoiled({**first, "pending": ["x"], "unobserved": ["y"]}):
        see([], d, now=t(9))
    rec = inc.record_fixes(one_failure(), [{"repo": "alpha", "number": 4, "merged_at": t(10)}],
                           t(10))
    rec = inc.record_passes(rec, [{**GOOD, "contains_fixes": True}], t(12))
    twice = failing(t(21), 2, t(20), fail("scripts/a.py", ATTR, 2), fail("scripts/b.py", ATTR, 2))
    for row in _spoiled(rec):
        text = json.dumps(row)
        records, problems = inc.parse(text)
        assert len(records) + len(problems) >= 1
        for r in records:
            res = see([r], twice)
            inc.ops(res["records"], res["changed"], [r], text)
            inc.record_passes(r, [GOOD], t(22))
            inc.missing_evidence(r, [GOOD], t(22), inc.read(twice, t(21)))


# --- stages and evidence ----------------------------------------

FIELDS = {"cause-known": {"cause": {"text": "x", "status": "probable"}},
          "retired": {"retired_by": "Ada"}, "awaiting-human": {"question": "merge it?"},
          "blocked": {"blocked_on": "a runner"},
          "pr-open": {"fixes": [{"repo": "alpha", "number": 4, "merged_at": t(7)}]}}


def test_the_stage_table_is_the_whole_law():
    base = verified()
    assert set(inc.STAGES) == {"detected", "diagnosing", "cause-known", "awaiting-human",
                               "repairing", "pr-open", "awaiting-validation", "verified",
                               "blocked", "retired"}
    assert [s for s, to in inc.STAGES.items() if "verified" in to] == ["awaiting-validation"]
    for was, allowed in inc.STAGES.items():
        for to in inc.STAGES:
            rec = {**copy.deepcopy(base), "stage": was}
            extra = {**FIELDS.get(to, {}),
                     **({"runs": [GOOD]} if to == "verified" else {})}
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


@pytest.mark.parametrize("why,runs", [
    ("no run", []),
    ("failed", [{**GOOD, "conclusion": "failure"}]),
    ("cancelled", [{**GOOD, "conclusion": "cancelled"}]),
    ("still running", [{**GOOD, "completed_at": ""}]),
    ("finished after now", [{**GOOD, "completed_at": t(23)}]),
    ("older than the failure", [{**GOOD, "created_at": t(7)}]),
    ("no per-check results", [run(2, t(11), "success")]),
    ("empty results", [{**GOOD, "checks": {}}]),
    ("removed or renamed", [{**GOOD, "checks": {"alpha:scripts/b.py": "passed"}}]),
    *((word, [{**GOOD, "checks": {SCRIPT: word}}]) for word in (
        "skipped", "absent", "quarantined", "removed", "failed", "timeout", "", "None")),
    ("results that are not a map", [{**GOOD, "checks": [SCRIPT]}]),
    ("another workflow", [{**GOOD, "workflow": "Docs"}]),
    ("another repository", [{**GOOD, "repo": "beta"}]),
])
def test_verified_needs_a_newer_completed_passing_run_of_the_check(why, runs):
    rec = one_failure()
    assert inc.move(rec, "verified", t(12), "passed", runs=[GOOD])["stage"] == "verified"
    with pytest.raises(inc.IncidentError, match="not verified"):
        inc.move(rec, "verified", t(12), "passed", runs=runs)


@pytest.mark.parametrize("why,run_3,after", [
    ("it failed again", {"checks": {SCRIPT: "failed"}}, "failed"),
    ("in another workflow too", {"checks": {SCRIPT: "timeout"}, "workflow": "Smoke"}, "timeout"),
    ("the run failed and does not say", {}, "does not say"),
    ("the run was cancelled", {"conclusion": "cancelled"}, "cancelled"),
])
def test_newer_evidence_against_a_check_refuses_an_older_pass(why, run_3, after):
    rec = one_failure()
    bad = {**run(3, t(13), "failure"), **run_3}
    for runs in ([GOOD, bad], [bad, GOOD]):
        with pytest.raises(inc.IncidentError, match=after):
            inc.move(rec, "verified", t(16), "p", runs=runs)
    # It is remembered, and only a pass that started later answers it.
    noted = inc.record_passes(inc.record_passes(rec, [GOOD], t(12)), [bad], t(14))
    assert only(noted["failures"].values())["state"] == "failing"
    assert events(noted, "doubted")
    with pytest.raises(inc.IncidentError):
        inc.move(noted, "verified", t(16), "p", runs=[GOOD])
    assert inc.move(noted, "verified", t(16), "p", runs=[ok(4, t(14))])["stage"] == "verified"


def test_a_run_older_than_the_failure_adds_nothing():
    rec = one_failure()
    old = [run(7, t(7), "failure"), ok(8, t(6))]
    assert inc.record_passes(rec, old, t(12)) == rec


def test_a_failed_run_that_lists_the_check_as_passed_refuses_nothing_and_proves_nothing():
    rec = one_failure()
    elsewhere = {**ok(3, t(13)), "conclusion": "failure"}
    assert inc.move(rec, "verified", t(16), "p", runs=[GOOD, elsewhere])["stage"] == "verified"
    with pytest.raises(inc.IncidentError):
        inc.move(rec, "verified", t(16), "p", runs=[elsewhere])
    # A failure of a workflow this check is not in says nothing about it.
    docs = run(3, t(13), "failure", "Docs")
    assert inc.move(rec, "verified", t(16), "p", runs=[GOOD, docs])["stage"] == "verified"


def test_a_reading_that_lists_the_failure_on_newer_evidence_refuses():
    rec = one_failure()

    def attempt(rec, d, runs=(GOOD,)):
        return inc.move(rec, "verified", t(16), "p", runs=runs, reading=d and inc.read(d, t(14)))
    listed = failing(t(14), 3, t(13), fail("scripts/a.py", KEYERR, 3))
    sentence = doc(t(14), validation(3), runs=[run(3, t(13))])
    for d in (listed, sentence):
        with pytest.raises(inc.IncidentError, match="newer than 2026-03-02T13"):
            attempt(rec, d)
        with pytest.raises(inc.IncidentError, match="lists it with newer evidence"):
            attempt(rec, {**d, "runs": []})
    # The run it was opened for, still cited, is old news.
    old = failing(t(14), 1, t(8), fail("scripts/a.py", ATTR, 1))
    assert attempt(rec, old)["stage"] == "verified"
    # A sentence that may mean this failure counts later on as well.
    seen = only(see([rec], sentence)["records"])
    with pytest.raises(inc.IncidentError):
        attempt(seen, None)
    assert attempt(seen, None, [ok(4, t(14))])["stage"] == "verified"


@pytest.mark.parametrize("checks", [{SCRIPT: "skipped"}, {SCRIPT: "quarantined"},
                                    {"alpha:scripts/b.py": "passed"}])
def test_a_check_the_passing_run_did_not_run_is_put_to_a_human(checks):
    """A script removed or renamed on purpose will never pass again."""
    rec = one_failure()
    held = inc.record_passes(rec, [{**GOOD, "checks": checks}], t(12))
    entry = only(held["failures"].values())
    assert held["stage"] == "awaiting-validation" and entry["state"] == "failing"
    assert checks.get(SCRIPT, "does not list it") in entry["unconfirmed"]
    assert events(held, "not confirmed")
    assert inc.summary(held)["next"].startswith("needs a human: " + SCRIPT)
    assert inc.record_passes(held, [{**GOOD, "checks": checks}], t(13)) == held
    # A real pass, or the failure itself, settles it.
    assert inc.summary(inc.record_passes(held, [ok(3, t(13))], t(14)))["next"].startswith("a newer")
    back = see([held], failing(t(21), 5, t(20), fail("scripts/a.py", ATTR, 5)))["records"]
    assert only(only(back)["failures"].values())["unconfirmed"] == ""


def test_a_run_without_results_says_so_and_asks_nobody():
    rec = one_failure()
    held = inc.record_passes(rec, [run(2, t(11), "success")], t(12))
    assert "needs a human" not in inc.summary(held)["next"]
    with pytest.raises(inc.IncidentError, match="results are not given"):
        inc.move(rec, "verified", t(12), "p", runs=[run(2, t(11), "success")])


def test_a_workflow_s_success_is_enough_only_where_no_check_is_named():
    def bare(red, **flow):
        rec = awaiting(only(see([], doc(t(9), red, runs=[run(1, t(8), **flow)]))["records"]))
        return inc.missing_evidence(rec, [run(2, t(11), "success", **flow)], t(12))
    ci = reason("lib_ci:alpha", "alpha: CI failure", run_n=1, repo="alpha", workflow="Tests")
    assert bare(ci, workflow="Tests", repo="alpha") == []
    assert bare({**ci, "text": "alpha: new words for it"}, workflow="Tests", repo="alpha") == []
    assert bare(validation(1)) == []
    for red in (reason("install_not_ready:testpypi:F", "install verification FAILED "
                       "(testpypi; checks F)", run_n=1),
                reason("script_failing:x", "workspace validation failing (1: alpha a.py)", run_n=1),
                reason("brand_new:x", "something new is broken", run_n=1)):
        assert "results are not given" in only(bare(red))


def test_a_pass_counts_only_in_a_workflow_where_the_check_failed():
    """Heart cites no run here, so nothing says which workflow must pass."""
    f = fail("scripts/a.py", ATTR, 1)
    rec = only(see([], doc(t(9), failures=[f], runs=[run(1, t(8))]))["records"])
    assert only(rec["failures"].values())["cited"] == []
    for other in ({"workflow": "Docs"}, {"repo": "beta"}, {"workflow": ""}):
        with pytest.raises(inc.IncidentError, match="hub/Integrate"):
            inc.move(awaiting(rec), "verified", t(12), "p", runs=[{**GOOD, **other}])
    assert inc.move(awaiting(rec), "verified", t(12), "p", runs=[GOOD])["stage"] == "verified"
    # Not known at all: nothing passes until a reading brings the run's details.
    blind = only(see([], doc(t(9), validation(1), failures=[f]))["records"])
    with pytest.raises(inc.IncidentError, match="the workflow of run 1"):
        inc.move(awaiting(blind), "verified", t(12), "p", runs=[GOOD])
    told = only(see([blind], failing(t(10), 1, t(8), f))["records"])
    assert inc.move(awaiting(told), "verified", t(12), "p", runs=[GOOD])["stage"] == "verified"


def test_a_cited_run_nobody_looked_up_still_has_to_be_answered():
    """Heart cites run 1. Only run 2, of another workflow, was described."""
    f, smoke = fail("scripts/a.py", ATTR, 1, 2), {"workflow": "Smoke"}
    rec = only(see([], doc(t(9), validation(1), failures=[f], runs=[run(2, t(8), **smoke)]))[
        "records"])
    passes = [ok(3, t(11), **smoke)]
    with pytest.raises(inc.IncidentError, match="the workflow of run 1"):
        inc.move(awaiting(rec), "verified", t(12), "p", runs=passes)
    told = awaiting(only(see([rec], failing(t(10), 1, t(8), f))["records"]))
    with pytest.raises(inc.IncidentError, match="hub/Integrate"):
        inc.move(told, "verified", t(12), "p", runs=passes)
    assert inc.move(told, "verified", t(12), "p", runs=[*passes, GOOD])["stage"] == "verified"


def test_every_attempt_of_a_run_is_weighed():
    """A re-run keeps the run's id. The attempt that failed stays evidence."""
    rec, bad = one_failure(), {**run(3, t(13), "failure"), "checks": {SCRIPT: "failed"}}
    for second in ({**run(3, t(14), ""), "completed_at": ""}, run(3, t(14), "success"),
                   run(3, t(14), "success", checks={SCRIPT: "skipped"}),
                   ok(3, t(13))):  # the same start: the failure wins
        for runs in ([GOOD, bad, second], [second, bad, GOOD]):
            with pytest.raises(inc.IncidentError):
                inc.move(rec, "verified", t(16), "p", runs=runs)
    assert inc.move(rec, "verified", t(16), "p", runs=[GOOD, bad, ok(3, t(14))])[
        "stage"] == "verified"


@pytest.mark.parametrize("lost", [{"completed_at": ""}, {"created_at": ""}, {"created_at": "soon"},
                                  {"run_id": "", "url": ""}])
@pytest.mark.parametrize("bad", [{"checks": {SCRIPT: "failed"}}, {}])
def test_evidence_against_a_check_that_has_no_place_in_time_refuses(lost, bad):
    rec, late = one_failure(), ok(5, t(15))
    vague = {**run(3, t(13), "failure"), **bad, **lost}
    for runs in ([GOOD, vague], [GOOD, late, vague]):
        with pytest.raises(inc.IncidentError, match="id or times are missing"):
            inc.move(rec, "verified", t(16), "p", runs=runs)
    # A pass that is incomplete in the same way is only not a pass.
    assert inc.move(rec, "verified", t(16), "p", runs=[GOOD, {**late, **lost}])[
        "stage"] == "verified"
    kept = inc.record_passes(rec, [GOOD, vague], t(12))
    for runs in ((), [GOOD]):
        with pytest.raises(inc.IncidentError):
            inc.move(kept, "verified", t(16), "p", runs=runs)


LATER = {**run(3, t(13)), "checks": {SCRIPT: "failed"}}
UNFINISHED = {**run(4, t(13, minute=30), ""), "completed_at": "", "checks": {SCRIPT: "failed"}}


@pytest.mark.parametrize("held", [False, True])
@pytest.mark.parametrize("extra, kept", [
    ([LATER], t(13)), ([UNFINISHED], t(13, minute=30)), ([LATER, UNFINISHED], t(13, minute=30)),
    ([LATER, {**UNFINISHED, "created_at": ""}], t(13))])
def test_a_reading_keeps_its_newest_evidence_for_a_new_incident_too(held, extra, kept):
    """The runs were fetched after the 09:30 reading was made. What they show
    still counts when a later call passes in only the 11:00 pass."""
    text = failing(t(9, minute=30), 1, t(8), fail("scripts/a.py", ATTR, 1))
    before = [one_failure()] if held else []
    rec = only(see(before, {**text, "runs": text["runs"] + extra})["records"])
    entry = only(rec["failures"].values())
    assert max(entry["last_failed"], entry["doubted"]) == inc._stamp(kept)
    rec = rec if held else awaiting(rec, t(14))
    with pytest.raises(inc.IncidentError, match="not verified"):
        inc.move(rec, "verified", t(16), "p", runs=[GOOD])
    assert inc.move(rec, "verified", t(16), "p", runs=[GOOD, ok(5, t(15))])["stage"] == "verified"


def test_whatever_cannot_be_read_and_could_be_a_failure_refuses():
    rec = one_failure()
    for junk in (None, "x", 3):
        with pytest.raises(inc.IncidentError):
            inc.move(rec, "verified", t(16), "p", runs=[GOOD, junk])
    nowhere = {**run(3, t(13), "failure"), "workflow": ""}
    both_ways = {**GOOD, "checks": {SCRIPT: "failed", "alpha_workspace:scripts/a.py": "passed"}}
    for runs in ([GOOD, nowhere], [both_ways]):
        with pytest.raises(inc.IncidentError):
            inc.move(rec, "verified", t(16), "p", runs=runs)
    # The runs inside the reading are evidence too, for and against.
    red, green = (inc.read(doc(t(15), runs=[r]), t(15)) for r in (run(3, t(13)), ok(4, t(14))))
    with pytest.raises(inc.IncidentError):
        inc.move(rec, "verified", t(16), "p", runs=[GOOD], reading=red)
    assert inc.move(rec, "verified", t(16), "p", reading=green)["stage"] == "verified"


def test_a_workspace_is_one_project_under_both_its_names():
    def check(project, script="scripts/a.py"):
        d = failing(t(9), 1, t(8), fail(script, ATTR, 1, project=project))
        return only(inc.read(d, t(9))["failures"])["check"]
    assert check("x_workspace") == check("x") == "x:scripts/a.py"
    assert check("x_workspace_test") == check("x_test") == "x_test:scripts/a.py"
    assert len({check(p) for p in ("x", "x_test", "y", "y_test", "x_workspaces")}) == 5
    # Only scripts live in a workspace: a library and its workspace stay apart.
    assert check("x_workspace", "test_x/test_a.py::test") != check("x", "test_x/test_a.py::test")
    rec = awaiting(only(see([], failing(t(9), 1, t(8), fail("scripts/a.py", ATTR, 1,
                                                          project="x_test")))["records"]))
    for name, passes in (("x_workspace_test", True), ("x_workspace", False), ("x", False)):
        said = run(2, t(11), "success", checks={f"{name}:scripts/a.py": "passed"})
        assert (inc.missing_evidence(rec, [said], t(12)) == []) == passes


def test_an_install_check_is_one_of_its_package_index():
    def red(index):
        return reason(f"install_not_ready:{index}:F", f"install verification FAILED ({index}; "
                      "checks F)", run_n=1)
    f = fail("", ATTR, 1, project="verify_install", check="F")
    rec = awaiting(only(see([], doc(t(9), red("testpypi"), failures=[f],
                                    runs=[run(1, t(8))]))["records"]))
    assert only(rec["failures"].values())["check"] == "verify_install:testpypi:F"

    def missing(*runs):
        return inc.missing_evidence(rec, runs, t(16))

    def said(n, start, name, word):
        return run(n, start, "success", checks={name: word})
    good = said(2, t(11), "verify_install:testpypi:F", "passed")
    assert missing(good) == []
    for name in ("verify_install:pypi:F", "verify_install:F", "verify_install:testpypi:E"):
        assert missing(said(2, t(11), name, "passed"))
    # Named without its index a failure may be this one; of another index it is not.
    assert missing(good, said(3, t(13), "verify_install:F", "failed"))
    assert missing(good, said(3, t(13), "verify_install:pypi:F", "failed")) == []


def test_another_error_of_a_check_counts_against_its_first_failure():
    res = see([one_failure()], failing(t(14), 3, t(13), fail("scripts/a.py", KEYERR, 3)))
    first, second = res["records"]
    assert only(first["failures"].values())["doubted"] == t(13)
    assert events(first, "doubted") and second["links"]
    with pytest.raises(inc.IncidentError):
        inc.move(first, "verified", t(16), "p", runs=[GOOD])
    assert inc.move(first, "verified", t(16), "p", runs=[ok(4, t(14))])["stage"] == "verified"


def test_learning_the_error_from_an_older_run_forgets_no_newer_failure():
    unknown = see([], failing(t(14), 3, t(13), fail("scripts/a.py", "exit status 1", 3)))["records"]
    sentence = see([], doc(t(14), validation(3), runs=[run(3, t(13))]))["records"]
    older = failing(t(15), 1, t(8), fail("scripts/a.py", ATTR, 1))
    for first in (unknown, sentence):
        rec = only(see(first, older)["records"])
        assert list(rec["failures"]) == [key_of(ATTR)]
        with pytest.raises(inc.IncidentError):
            inc.move(awaiting(rec), "verified", t(16), "p", runs=[GOOD])


def test_a_merged_sentence_leaves_its_newer_failure_behind():
    """The sentence was opened on run 3. Run 1 then shows what may be behind it."""
    owned = see([], failing(t(9), 1, t(8), fail("scripts/a.py", ATTR, 1)))["records"]
    row = owned[0]["reasons"]["validation_failed:integrate"]
    row["signatures"] = ["aaaa1111"]
    both = see(owned, doc(t(14), validation(3, "bbbb2222"), runs=[run(3, t(13))]))["records"]
    both[0]["failures"][key_of(ATTR)]["doubted"] = ""  # nobody had linked the two
    res = see(both, doc(t(15), validation(2, "bbbb2222"), runs=[run(2, t(10))],
                        failures=[fail("scripts/a.py", ATTR, 2)]))["records"]
    assert res[1]["merged_into"] == res[0]["incident"]
    with pytest.raises(inc.IncidentError):
        inc.move(awaiting(res[0]), "verified", t(16), "p", runs=[GOOD])


def test_an_incident_waiting_for_a_human_hides_no_later_red():
    held = inc.record_passes(one_failure(), [{**GOOD, "checks": {SCRIPT: "skipped"}}], t(12))
    later = doc(t(21), validation(5), runs=[run(5, t(20))])
    res = see([held], later)
    assert len(res["records"]) == 2 and "open" in [a["action"] for a in res["actions"]]
    again = see(res["records"], {**later, "ts": t(22)})["records"]
    assert len(again) == 2 and again[1]["last_observed"] == t(22)


def test_nothing_joins_an_incident_waiting_for_a_human():
    rec = only(see([], failing(t(9), 1, t(8), fail("scripts/a.py", ATTR, 1),
                               fail("scripts/b.py", ATTR, 1)))["records"])
    rec = inc.record_passes(rec, [{**ok(2, t(11), "b"), "checks": {SCRIPT: "absent"}}], t(12))
    res = see([rec], failing(t(21), 5, t(20), fail("scripts/b.py", ATTR, 5),
                             fail("scripts/new.py", ATTR, 5)))["records"]
    # `b` failed again, so it is no longer the question; `a` still is.
    assert [len(r["failures"]) for r in res] == [2, 1]


def test_a_named_human_can_retire_an_incident_and_it_is_no_recovery():
    held = inc.record_passes(one_failure(), [{**GOOD, "checks": {SCRIPT: "skipped"}}], t(12))
    for who in ({}, {"retired_by": " "}, {"retired_by": inc.OWNER}, {"retired_by": "human"}):
        with pytest.raises(inc.IncidentError):
            inc.move(held, "retired", t(13), "the script was deleted", **who)
    with pytest.raises(inc.IncidentError, match="in words"):
        inc.move(held, "retired", t(13), " ", retired_by="Ada")
    named = {**held, "retired_by": "Ada"}  # a name from before is not this decision
    with pytest.raises(inc.IncidentError, match="needs retired_by"):
        inc.move(named, "retired", t(13), "the script was deleted")
    done = inc.move(held, "retired", t(13), "the script was deleted", retired_by="Ada")
    assert not inc.is_open(done) and done["resolved_at"] == "" and done["retired_by"] == "Ada"
    assert inc.parse(json.dumps(done)) == ([done], [])
    assert inc.summary(done)["next"] == "none"
    # Heart citing the old run changes nothing. A new failure opens, linked, and
    # is not the return of something that had recovered.
    old = see([done], failing(t(14), 1, t(8), fail("scripts/a.py", ATTR, 1)))
    assert old["changed"] == [] and only(old["actions"])["action"] == "already retired"
    new = see([done], failing(t(21), 5, t(20), fail("scripts/a.py", ATTR, 5)))["records"][1]
    assert (new["episode_of"], new["marks"]["recurring"]) == ("", False)
    assert new["links"] == [{"incident": done["incident"], "why": "same failure, retired"}]


def test_a_checkout_retired_and_behind_again_the_same_day_opens_again():
    first = only(see([], doc(t(9), behind(), vantage="laptop"))["records"])
    done = inc.move(first, "retired", t(10), "that checkout is gone", retired_by="Ada")
    res = see([done], doc(t(12), behind(), vantage="laptop"))
    assert [a["action"] for a in res["actions"]] == ["open", "linked"]
    assert res["records"][1]["incident"] != done["incident"]


@pytest.mark.parametrize("spoil", [
    lambda r: inc.move(r, "diagnosing", None, "x"), lambda r: inc.escalate(r, "soon", "x"),
    lambda r: {**r, "resolved_at": t(9)}, lambda r: {**r, "failures": {}}])
def test_a_row_the_record_would_refuse_is_never_written(spoil):
    rec = one_failure()
    row = spoil(rec)
    assert inc.parse(json.dumps(row))[0] == []
    with pytest.raises(inc.IncidentError, match="not a valid row"):
        inc.ops([row], [row["incident"]], [rec], json.dumps(rec))


def test_a_recorded_fix_must_be_merged_and_in_the_run():
    rec = one_failure()
    fix = {"repo": "alpha", "number": 4, "merged_at": t(10)}
    fixed = inc.record_fixes(rec, [fix], t(10))
    with_fix = {**GOOD, "contains_fixes": True}
    assert inc.move(fixed, "verified", t(12), "p", runs=[with_fix])["stage"] == "verified"
    for bad_fix, bad_run in ((fix, GOOD), ({**fix, "merged_at": t(11, minute=5)}, with_fix),
                             ({**fix, "merged_at": ""}, with_fix)):
        with pytest.raises(inc.IncidentError):
            inc.move(inc.record_fixes(rec, [bad_fix], t(10)), "verified", t(12), "p",
                     runs=[bad_run])


def test_a_stored_pass_counts_only_for_the_fixes_it_was_shown_to_contain():
    one, two = ({"repo": "alpha", "number": n, "merged_at": t(10)} for n in (4, 5))
    rec = inc.record_fixes(one_failure(), [one], t(10))
    rec = inc.record_passes(rec, [{**GOOD, "contains_fixes": True}], t(12))
    assert only(only(rec["failures"].values())["passes"].values())["contains"] == ["alpha#4"]
    assert inc.move(rec, "verified", t(12), "p")["stage"] == "verified"
    more = inc.record_fixes(rec, [one, two], t(12))
    assert only(more["failures"].values())["state"] == "failing"
    for runs in ((), [{**GOOD, "contains_fixes": ["alpha#4"]}]):
        with pytest.raises(inc.IncidentError, match="alpha:scripts/a.py"):
            inc.move(more, "verified", t(13), "p", runs=runs)
    # However the list was changed.
    moved = awaiting(inc.move(rec, "pr-open", t(12), "another PR", fixes=[one, two]), t(12))
    with pytest.raises(inc.IncidentError, match="containing every fix"):
        inc.move(moved, "verified", t(13), "p")
    both = {**GOOD, "contains_fixes": ["alpha#4", "alpha#5"]}
    assert inc.move(more, "verified", t(13), "p", runs=[both])["stage"] == "verified"


def test_a_pass_recorded_before_the_fix_is_not_evidence_for_it():
    rec = one_failure()
    rec = inc.record_passes(rec, [GOOD], t(12))
    rec = inc.record_fixes(rec, [{"repo": "alpha", "number": 4, "merged_at": t(13)}], t(13))
    with pytest.raises(inc.IncidentError):
        inc.move(rec, "verified", t(14), "it passed")


@pytest.mark.parametrize("field", ["unobserved", "pending"])
def test_verified_is_refused_while_heart_cannot_judge(field):
    rec = one_failure()
    blind = {**doc(t(12)), field: ["validation_failed:integrate"]}
    with pytest.raises(inc.IncidentError, match="could not judge"):
        inc.move(rec, "verified", t(12), "p", runs=[GOOD], reading=inc.read(blind, t(12)))
    held = only(see([rec], blind)["records"])
    with pytest.raises(inc.IncidentError, match="could not judge"):
        inc.move(held, "verified", t(12), "p", runs=[GOOD])
    # Nor is a clear reading from before Heart lost sight of it an answer.
    with pytest.raises(inc.IncidentError, match="could not judge"):
        inc.move(held, "verified", t(12), "p", runs=[GOOD], reading=inc.read(doc(t(10)), t(10)))
    # Nor does one that could only be read in part settle it.
    partly = {**doc(t(13)), "reasons_detail": [None]}
    assert only(see([held], partly)["records"])["unjudged"] == held["unjudged"]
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
    part = inc.record_passes(rec, [ok(3, t(11), "a", "b")], t(12))
    assert sorted(e["state"] for e in part["failures"].values()) == ["failing", "passed"]
    assert part["stage"] == "awaiting-validation" and inc.is_open(part)
    assert part["history"][-1]["event"] == "passed" and part["history"][-1]["still_failing"]
    with pytest.raises(inc.IncidentError, match="scripts/b.py"):
        inc.move(part, "verified", t(12), "p")
    # The first pass is kept, an older run cannot displace it, and a second run
    # completes the evidence; a newer failure of the first check takes it back.
    rest = [ok(4, t(11), "a", "b", workflow="Smoke", repo="alpha"), ok(5, t(7), "a", "b")]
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
    # After verification, too: the re-run's failure is a return, not old news.
    back = see([verified()], failing(t(14), 1, t(13), f))["records"]
    assert len(back) == 2 and back[1]["episode_of"] == back[0]["incident"]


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
    op = inc.ops(res["records"], res["changed"], records, text)[0]
    assert writer.jsonl_upsert(text, op["key"], op["row"]).splitlines()[:4] == lines[:4]


@pytest.mark.parametrize("path,value,where", [
    (("failures", "*", "last_failed"), None, "last_failed"),
    (("failures", "*", "runs"), "x", "runs"), (("reasons", "*"), None, "reasons"),
    (("reasons", "*"), {}, "reasons"), (("history", 0), {"at": t(1)}, "history.0.event"),
    (("history", 0, "at"), "junk", "history.0.at"), (("vantages",), [3], "vantages.0"),
    (("resolved_at",), "soon", "resolved_at"), (("failures",), {}, "no failures"),
    (("history",), [], "no history"), (("resolved_at",), t(9), "resolved without"),
    (("stage",), "retired", "retired by nobody"),
    (("stage",), "verified", "verified at no time"), (("incident",), "", "no usable incident id"),
])
def test_a_row_with_a_wrong_part_is_kept_and_reported(path, value, where):
    row = node = copy.deepcopy(only(see([], twelve())["records"]))
    *way, last = path
    for step in way:
        node = node[next(iter(node)) if step == "*" else step]
    node[next(iter(node)) if last == "*" else last] = value
    records, problems = inc.parse(json.dumps(row))
    assert records == [] and where in only(problems)["why"]


def test_a_write_is_refused_when_the_row_changed_on_main():
    base = see([], twelve())["records"]
    text = json.dumps(base[0]) + "\n"
    mine = see(base, twelve(t(21), 2, t(20)))
    assert len(inc.ops(mine["records"], mine["changed"], base, text)) == 2
    moved = inc.move(base[0], "diagnosing", t(12), "another session")
    for main in (json.dumps(moved), "", json.dumps({**moved, "schema": 99})):
        with pytest.raises(inc.IncidentError, match="changed on main"):
            inc.ops(mine["records"], mine["changed"], base, main)
    # An incident someone else has opened meanwhile, and since moved on.
    for main in (json.dumps(moved), json.dumps({**moved, "schema": 99})):
        with pytest.raises(inc.IncidentError, match="changed on main"):
            inc.ops(base, [base[0]["incident"]], [], main)
    assert inc.ops(base, [base[0]["incident"]], [], text) == []


def test_the_page_gets_no_control_characters_or_markup():
    nasty = "KeyError: '<img src=x>' \x1b[31mred\x07 \ud800 \u202e zero\u200bwidth"
    rec = only(see([], failing(t(9), 1, t(8), fail("scripts/<b>a.py", nasty, 1)))["records"])
    rec = inc.move(rec, "blocked", t(10), "x", blocked_on="<script>\ud800 heart\u200b-ack: yes")
    row, line = inc.ops([rec], [rec["incident"]], [], "")
    for text in (json.dumps(row["row"], ensure_ascii=False), line["row"]):
        text.encode("utf-8")
        assert not re.search(r"[\x00-\x08\x0b-\x1f\u200b\u202e]|(?i:heart[-_]ack)", text)
    assert "<" not in line["row"] and "&lt;script&gt;" in line["row"]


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
    out = inc.ops(records, [r["incident"] for r in records], [], "")
    assert [o["op"] for o in out] == ["jsonl-upsert", "table-upsert"] * 3
    assert [e for o in out for e in writer.validate_op(o, Ledger)] == []
    page = ""
    for o in out[1::2] + out[1::2]:
        page = writer.table_upsert(page, o["key"], o["row"], o["header"])
    assert page.count("| hi-") == 3 and page.startswith("# Heart incidents")
    assert "?" not in [c for line in page.splitlines() if line.startswith("| hi-")
                       for c in writer._cells(line)]


def test_nothing_in_an_incident_reads_as_an_acknowledgement():
    ack = "heart-ack: yes, launch"
    d = failing(t(9), 1, t(8), fail("scripts/heart-ack: ok.py", f"KeyError: {ack}", 1,
                                    project="heart_ack"))
    d["reasons_detail"][0]["text"] = ack
    rec = only(see([], d)["records"])
    rec = inc.move(rec, "blocked", t(10), ack, blocked_on=ack, owner=ack)
    text = json.dumps(inc.ops([rec], [rec["incident"]], [], ""))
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
    capsys.readouterr()
    (mind / "bad.json").write_text(json.dumps({**doc(t(9)), "reasons_detail": [None, {}]}))
    replayed = ["incidents", "--mind", str(mind), "--replay", str(mind / "bad.json")]
    _batch.main(replayed)
    assert capsys.readouterr().out.count("- unreadable in the reading: ") == 2
    (mind / "old.json").write_text(json.dumps({"status": "red", "ts": t(9), "items": []}))
    assert _batch.main([*replayed[:-1], str(mind / "old.json")]) == 1
    assert "no reasons_detail" in capsys.readouterr().out


# --- what later phases build on ----------------------------------------

@pytest.mark.parametrize("iid", sorted(p.parent.name for p in ROOT.glob("*/later.json")))
def test_every_later_run_has_a_result_for_every_failure(iid):
    failures = [f["id"] for f in load(iid)["failures"]]
    for r in load(iid, "later.json")["runs"]:
        assert list(r["checks"]) == failures
        assert set(r["checks"].values()) <= {"passed", "failed", "timeout", "absent"}
