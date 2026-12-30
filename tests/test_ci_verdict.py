"""`pyauto-brain ci-verdict` — the one CI judgement (PyAutoBrain#628).

Every case runs against a fake `gh` (the `run` seam), so the suite is offline.
The Witness cases: all green; one red leg; a skipped-only check; zero checks;
pending; an empty head sha refused; mergeable BEHIND or CONFLICTING.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

BRAIN_HOME = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN_HOME / "bin"))

import ci_verdict as cv  # noqa: E402

SHA = "0123456789abcdef0123456789abcdef01234567"
REF = "ExampleOrg/WidgetLib#7"


def wf(rid, jobs, *, name="Tests", event="pull_request", status="completed",
       conclusion=None, created=None):
    """A workflow run with its jobs: `jobs` are (name, status, conclusion)."""
    js = [{"id": rid * 100 + i, "name": n, "status": s, "conclusion": c,
           "html_url": f"https://x/runs/{rid}/job/{rid * 100 + i}"}
          for i, (n, s, c) in enumerate(jobs)]
    if conclusion is None and status == "completed":
        concl = [j["conclusion"] for j in js]
        conclusion = next((c for c in concl if c not in ("success", "skipped")), "success")
    return {"id": rid, "name": name, "event": event, "head_sha": SHA,
            "html_url": f"https://x/runs/{rid}", "created_at": created,
            "status": status, "conclusion": conclusion}, js


class FakeGh:
    """`gh api` by path. `prs` is one PR object or a list of successive reads."""

    def __init__(self, runs=(), *, pr=None, prs=None, extra_checks=(), statuses=(),
                 fail_on=None, committed="2026-11-14T09:00:00Z", suites=(),
                 activity=(), pr_events=()):
        base = {"sha": SHA, "ref": "feature/x", "head_repo": "ForkOrg/WidgetLib", "state": "open", "merged": False, "mergeable": True,
                "mergeable_state": "clean", "draft": False, "url": "https://x/pull/7"}
        self.prs = [dict(base, **p) for p in (prs or [pr or {}])]
        self.runs = [r for r, _ in runs]
        self.jobs = {r["id"]: js for r, js in runs}
        # Every job is also a check-run with the same id (as on GitHub).
        self.check_runs = [dict(j, app={"slug": "github-actions"})
                           for js in self.jobs.values() for j in js] + list(extra_checks)
        self.statuses = list(statuses)
        self.fail_on = fail_on
        self.committed = committed
        self.suites = [{"created_at": at} for at in suites]
        self.activity = [{"after": sha, "timestamp": at} for sha, at in activity]
        self.pr_events = [{"event": e, "created_at": at} for e, at in pr_events]
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kw):
        assert argv[:2] == ["gh", "api"]
        self.calls.append(argv)
        path = next(a for a in argv[2:] if a.startswith("repos/"))
        if self.fail_on and self.fail_on in path:
            return subprocess.CompletedProcess(argv, 1, "", "HTTP 502: Bad Gateway")
        if "/pulls/" in path:
            out = [self.prs.pop(0) if len(self.prs) > 1 else self.prs[0]]
        elif "/check-runs" in path:
            out = self.check_runs
        elif "/status?" in path:
            out = self.statuses
        elif "/check-suites" in path:
            out = self.suites
        elif "/activity?" in path:   # the head's own repository, a fork's too
            assert path.startswith("repos/ForkOrg/WidgetLib/activity?ref=refs/heads/feature/x&")
            out = self.activity
        elif "/issues/7/events" in path:
            out = self.pr_events
        elif path.endswith(f"/commits/{SHA}"):
            out = [{"date": self.committed}]
        elif "/jobs" in path:
            out = self.jobs[int(path.split("/runs/")[1].split("/")[0])]
        elif "/actions/runs?" in path:
            assert f"head_sha={SHA}" in path
            out = self.runs
        else:
            raise AssertionError(path)
        # `--paginate --jq '.x[]'` prints one compact JSON value per line.
        return subprocess.CompletedProcess(argv, 0, "\n".join(json.dumps(o) for o in out), "")


def verdict(gh):
    return cv.verdict_for(REF, run=gh, sleep=lambda s: None)


def codes(v):
    return [r["code"] for r in v["reasons"]]


GREEN_RUNS = [wf(1, [("pytest (3.12)", "completed", "success"),
                     ("pytest (3.13)", "completed", "success")]),
              wf(2, [("pytest (3.12)", "completed", "success"),
                     ("pytest (3.13)", "completed", "success")], event="push")]


# --- the Witness cases -------------------------------------------------------------

def test_all_green_every_run_and_leg():
    v = verdict(FakeGh(GREEN_RUNS))
    assert v["verdict"] == cv.GREEN and v["reasons"] == []
    assert v["counts"]["checks"] == 4          # jobs and check-runs deduplicated
    assert v["sha"] == SHA and v["mergeable_state"] == "clean"
    assert "Tests [push] / pytest (3.13)" in [c["name"] for c in v["checks"]]


def test_one_red_leg_is_red_and_named():
    runs = GREEN_RUNS[:1] + [wf(2, [("pytest (3.12)", "completed", "success"),
                                    ("pytest (3.13)", "completed", "failure")], event="push")]
    v = verdict(FakeGh(runs))
    assert v["verdict"] == cv.RED and codes(v) == ["check-failed"]
    assert "Tests [push] / pytest (3.13) (failure)" in v["reasons"][0]["detail"]


@pytest.mark.parametrize("conclusion,code", [("cancelled", "check-cancelled"),
                                             ("timed_out", "check-timed-out")])
def test_cancelled_or_timed_out_is_red(conclusion, code):
    v = verdict(FakeGh([wf(1, [("a", "completed", "success"),
                               ("b", "completed", conclusion)])]))
    assert v["verdict"] == cv.RED and code in codes(v)


def test_skipped_only_is_red():
    v = verdict(FakeGh([wf(1, [("smoke", "completed", "skipped")])]))
    assert v["verdict"] == cv.RED and codes(v) == ["skipped-only"]
    assert v["skipped"] == ["Tests [pull_request] / smoke"]


def test_a_skipped_leg_beside_a_green_one_is_green_and_named():
    v = verdict(FakeGh([wf(1, [("pytest", "completed", "success"),
                               ("docs", "completed", "skipped")])]))
    assert v["verdict"] == cv.GREEN
    assert v["skipped"] == ["Tests [pull_request] / docs"]
    assert "skipped: Tests [pull_request] / docs" in cv.summary(v)


def test_zero_checks_is_red():
    v = verdict(FakeGh([]))
    assert v["verdict"] == cv.RED and codes(v) == ["no-checks"]


def test_pending_leg_is_pending():
    runs = [wf(1, [("pytest (3.12)", "completed", "success"),
                   ("pytest (3.13)", "in_progress", None)], status="in_progress")]
    v = verdict(FakeGh(runs))
    assert v["verdict"] == cv.PENDING and codes(v) == ["checks-pending"]
    assert "1 of 2 not completed" in v["reasons"][0]["detail"]


@pytest.mark.parametrize("run,expected,detail", [
    pytest.param(dict(status="queued"), "PENDING", "Lint [pull_request] (queued)",
                 id="a-queued-run-with-no-jobs-yet-is-pending"),
    pytest.param(dict(conclusion="startup_failure"), "RED",
                 "Lint [pull_request] (startup_failure)",
                 id="a-run-that-failed-before-any-job-is-red"),
])
def test_a_run_with_no_jobs_is_judged_by_the_run_itself(run, expected, detail):
    runs = GREEN_RUNS[:1] + [wf(3, [], name="Lint", **run)]
    v = verdict(FakeGh(runs))
    assert v["verdict"] == getattr(cv, expected) and detail in v["reasons"][0]["detail"]


@pytest.mark.parametrize("sha", ["", None, "   "])
def test_an_empty_head_sha_is_refused_before_any_run_query(sha):
    gh = FakeGh(GREEN_RUNS, pr={"sha": sha})
    v = verdict(gh)
    assert v["verdict"] == cv.RED and codes(v) == ["empty-sha"]
    assert all("/pulls/" in " ".join(c) for c in gh.calls)   # never asked for runs


@pytest.mark.parametrize("pr,code", [
    ({"mergeable_state": "behind"}, "behind"),
    ({"mergeable_state": "dirty", "mergeable": False}, "conflicting"),
    ({"mergeable_state": "unknown", "mergeable": False}, "conflicting"),
    ({"mergeable_state": "blocked"}, "blocked"),
    ({"mergeable_state": "draft", "draft": True}, "draft"),
    ({"mergeable_state": "mystery"}, "not-clean"),
])
def test_mergeable_states_that_stop_a_merge_are_red(pr, code):
    v = verdict(FakeGh(GREEN_RUNS, pr=pr))
    assert v["verdict"] == cv.RED and code in codes(v)


def test_conflicting_is_red_even_while_checks_run():
    runs = [wf(1, [("pytest", "queued", None)], status="queued")]
    v = verdict(FakeGh(runs, pr={"mergeable_state": "dirty", "mergeable": False}))
    assert v["verdict"] == cv.RED and set(codes(v)) == {"conflicting", "checks-pending"}


def test_blocked_while_checks_run_is_pending_not_red():
    """GitHub reads `blocked` while required checks are still running."""
    runs = [wf(1, [("pytest", "in_progress", None)], status="in_progress")]
    v = verdict(FakeGh(runs, pr={"mergeable_state": "blocked"}))
    assert v["verdict"] == cv.PENDING and codes(v) == ["checks-pending"]


def test_mergeability_not_yet_computed_is_asked_once_more_then_pending():
    gh = FakeGh(GREEN_RUNS, prs=[{"mergeable": None, "mergeable_state": "unknown"}] * 2)
    v = verdict(gh)
    assert v["verdict"] == cv.PENDING and codes(v) == ["mergeable-unknown"]
    assert sum("/pulls/" in " ".join(c) for c in gh.calls) == 2


def test_mergeability_computed_on_the_second_read_is_used():
    gh = FakeGh(GREEN_RUNS, prs=[{"mergeable": None, "mergeable_state": "unknown"}, {}])
    assert verdict(gh)["verdict"] == cv.GREEN


MERGED_PR = {"state": "closed", "merged": True, "mergeable": None,
             "mergeable_state": "unknown", "merged_at": "2026-11-30T19:18:02Z",
             "merged_by": "other-login", "merge_sha": "fedcba9876543210" * 2 + "fedcba98"}


def test_a_merged_pr_is_merged_never_green():
    """PyAutoBrain#790: a merged PR (#789 on 2026-11-30, merged by another
    session) read GREEN, and `/prm` then tried to merge it again."""
    gh = FakeGh(GREEN_RUNS, pr=MERGED_PR)
    v = verdict(gh)
    assert v["verdict"] == cv.MERGED and v["reasons"] == []
    assert (v["merged_at"], v["merged_by"]) == ("2026-11-30T19:18:02Z", "other-login")
    assert cv.summary(v).splitlines()[0] == (
        f"{REF} @ {SHA[:10]} — MERGED (fedcba9876, 2026-11-30T19:18:02Z, by other-login)")
    # Nothing past the PR read: a merged PR's checks decide nothing.
    assert [c for c in gh.calls if "/pulls/" not in " ".join(c)] == []


def test_a_merged_pr_has_its_own_exit_code_and_until_returns_at_once(capsys):
    slept = []
    rc = cv.main([REF, "--until", "2999-01-01T00:00:00Z"], run=FakeGh(GREEN_RUNS, pr=MERGED_PR),
                 sleep=slept.append)
    assert rc == cv.EXIT[cv.MERGED] == 3 and slept == []
    assert "MERGED (fedcba9876, 2026-11-30T19:18:02Z, by other-login)" in capsys.readouterr().out


def test_a_closed_unmerged_pr_is_red():
    v = verdict(FakeGh(GREEN_RUNS, pr={"state": "closed", "mergeable": None}))
    assert v["verdict"] == cv.RED and "closed" in codes(v)


# --- other check sources ---------------------------------------------------------------

def test_a_third_party_check_run_and_a_commit_status_are_judged():
    extra = [{"id": 999, "name": "codecov/patch", "status": "completed",
              "conclusion": "failure", "app": {"slug": "codecov"}}]
    v = verdict(FakeGh(GREEN_RUNS, extra_checks=extra))
    assert v["verdict"] == cv.RED and "codecov/patch (codecov) (failure)" in v["reasons"][0]["detail"]
    v = verdict(FakeGh(GREEN_RUNS, statuses=[{"context": "docs/rtd", "state": "pending"}]))
    assert v["verdict"] == cv.PENDING
    v = verdict(FakeGh(GREEN_RUNS, statuses=[{"context": "docs/rtd", "state": "error"}]))
    assert v["verdict"] == cv.RED


def test_an_unknown_conclusion_fails_closed():
    v = verdict(FakeGh([wf(1, [("a", "completed", "success"), ("b", "completed", "mystery")],
                           conclusion="success")]))
    assert v["verdict"] == cv.RED and codes(v) == ["check-unrecognised"]


def test_an_unreadable_gh_reply_is_red_never_green():
    v = verdict(FakeGh(GREEN_RUNS, fail_on="/check-runs"))
    assert v["verdict"] == cv.RED and codes(v) == ["unreadable"]
    assert "502" in v["reasons"][0]["detail"]


def test_paginated_output_of_several_pages_is_read_whole():
    out = '{"a": 1}\n{"a": 2}\n{\n "a": 3\n}\n'
    got = cv._gh(lambda argv, **kw: subprocess.CompletedProcess(argv, 0, out, ""), "x")
    assert got == [{"a": 1}, {"a": 2}, {"a": 3}]


# --- the M4.6 review follow-ups ------------------------------------------------------

def _committed(seconds_ago):
    """Zero checks on a head committed `seconds_ago`, and the clock to read it by."""
    now = _dt.datetime(2026, 11, 14, 12, 0, tzinfo=_dt.timezone.utc)
    when = (now - _dt.timedelta(seconds=seconds_ago)).isoformat()
    return when, lambda: now


@pytest.mark.parametrize("age,expected,code", [
    (5, "PENDING", "no-checks-yet"),
    (-30, "PENDING", "no-checks-yet"),                    # clock skew
    (119, "PENDING", "no-checks-yet"),
    (120, "RED", "no-checks"),
    (86400, "RED", "no-checks"),
    (-86400, "RED", "no-checks"),                         # a commit dated tomorrow
])
def test_zero_checks_just_after_the_head_commit_is_pending(age, expected, code):
    when, now = _committed(age)
    v = cv.verdict_for(REF, run=FakeGh([], committed=when), sleep=lambda s: None, now=now)
    assert v["verdict"] == getattr(cv, expected) and codes(v) == [code]


def test_the_no_checks_grace_only_ever_gives_pending():
    """The grace replaces one RED reason with a PENDING one: no input makes it
    GREEN, and another RED reason still wins."""
    when, now = _committed(5)

    def fresh(**kw):
        return cv.verdict_for(REF, run=FakeGh(committed=when, **kw),
                              sleep=lambda s: None, now=now)
    for state in ("clean", "has_hooks", "unstable", "blocked", "unknown"):
        assert fresh(pr={"mergeable_state": state})["verdict"] == cv.PENDING, state
    assert fresh(pr={"mergeable_state": "dirty", "mergeable": False})["verdict"] == cv.RED
    assert fresh(fail_on=f"/commits/{SHA}")["verdict"] == cv.RED      # reads failed
    red = [wf(1, [("pytest", "completed", "failure")])]
    assert fresh(runs=red)["verdict"] == cv.RED
    skipped = [wf(1, [("smoke", "completed", "skipped")])]
    assert codes(fresh(runs=skipped)) == ["skipped-only"]
    # an age that cannot be read earns no grace
    bad = cv.verdict_for(REF, run=FakeGh(committed=None), sleep=lambda s: None, now=now)
    assert bad["verdict"] == cv.RED and codes(bad) == ["no-checks"]


def test_a_red_row_says_where_its_log_is():
    runs = [wf(1, [("ok", "completed", "success"), ("bad", "completed", "failure")])]
    statuses = [{"context": "docs/rtd", "state": "failure", "target_url": "https://rtd/1"}]
    v = verdict(FakeGh(runs, statuses=statuses))
    row = next(c for c in v["checks"] if c["name"].endswith("/ bad"))
    assert (row["job_id"], row["url"]) == (101, "https://x/runs/1/job/101")
    logs = [line for line in cv.summary(v).splitlines() if line.startswith("  log:")]
    assert logs == [
        "  log: Tests [pull_request] / bad: gh api "
        "repos/ExampleOrg/WidgetLib/actions/jobs/101/logs — https://x/runs/1/job/101",
        "  log: docs/rtd (status): https://rtd/1"]


def test_has_hooks_is_clean():
    """GitHub Enterprise's word for a mergeable PR with a pre-receive hook."""
    v = verdict(FakeGh(GREEN_RUNS, pr={"mergeable_state": "has_hooks"}))
    assert v["verdict"] == cv.GREEN and v["reasons"] == []


@pytest.mark.parametrize("gh,expected", [
    (dict(runs=GREEN_RUNS), "GREEN"),
    (dict(), "RED"),                       # no-checks: the RED a human may waive
    (dict(runs=GREEN_RUNS, pr={"mergeable_state": "unknown"}), "PENDING"),
    (dict(pr={"merged": True, "state": "closed"}), "MERGED"),
])
def test_every_summary_ends_with_the_full_sha_the_merge_is_pinned_to(gh, expected):
    v = verdict(FakeGh(**gh))
    assert v["verdict"] == getattr(cv, expected)
    assert SHA in cv.summary(v).splitlines()[-1]


OK_STATUS = [{"context": "docs/rtd", "state": "success", "target_url": "https://rtd/1"}]


def _app_check(conclusion="success", slug="pre-commit-ci", status="completed"):
    """A check run from an app; not one of the jobs the workflow runs list."""
    return [{"id": 9, "name": "lint", "status": status, "conclusion": conclusion,
             "app": {"slug": slug}}]


OUTSIDE = {"a status": dict(statuses=OK_STATUS),
           "an app's check run": dict(extra_checks=_app_check()),
           "a check run of an unnamed app": dict(extra_checks=_app_check(slug=None)),
           "both": dict(statuses=OK_STATUS, extra_checks=_app_check())}


@pytest.mark.parametrize("outside", OUTSIDE)
@pytest.mark.parametrize("age,expected", [
    (5, "PENDING"), (119, "PENDING"), (-86400, "PENDING"),    # dated tomorrow: wait
    (120, "GREEN"), (86400, "GREEN"),      # a repository that only has outside checks
])
def test_outside_checks_alone_wait_for_the_first_run_inside_the_grace(age, expected, outside):
    """An outside check can pass before Actions registers its runs."""
    when, now = _committed(age)
    for state in ("clean", "blocked"):
        v = cv.verdict_for(REF, run=FakeGh(**OUTSIDE[outside], committed=when,
                                           pr={"mergeable_state": state}),
                           sleep=lambda s: None, now=now)
        if expected == "PENDING":
            assert v["verdict"] == cv.PENDING and codes(v) == ["no-runs-yet"], state
        else:
            assert v["verdict"] == (cv.GREEN if state == "clean" else cv.RED), state


@pytest.mark.parametrize("age,expected,code", [
    (5, "PENDING", "no-runs-yet"), (120, "RED", "skipped-only"),
    (-86400, "RED", "skipped-only"),       # dated tomorrow: earns no grace
])
def test_a_skipped_outside_check_waits_for_the_first_run(age, expected, code):
    when, now = _committed(age)
    v = cv.verdict_for(REF, run=FakeGh(extra_checks=_app_check("neutral"), committed=when),
                       sleep=lambda s: None, now=now)
    assert v["verdict"] == getattr(cv, expected) and code in codes(v)


@pytest.mark.parametrize("pushed,suites,outside_only,nothing", [
    (5, 2, "PENDING", "PENDING"),          # made an hour ago, pushed just now
    (119, 1, "PENDING", "PENDING"),
    (120, 1, "GREEN", "RED"),
    (None, 0, "GREEN", "RED"),             # no suite: the commit time decides
])
def test_the_wait_counts_from_the_push_of_an_older_commit(pushed, suites, outside_only, nothing):
    when, now = _committed(3600)
    # The oldest suite dates the push; an app that re-ran later has a newer one.
    at = [(now() - _dt.timedelta(seconds=pushed - 3 * i)).isoformat() for i in range(suites)]

    def read(**kw):
        return cv.verdict_for(REF, run=FakeGh(committed=when, suites=at, **kw),
                              sleep=lambda s: None, now=now)["verdict"]
    assert read(statuses=OK_STATUS) == getattr(cv, outside_only)
    assert read() == getattr(cv, nothing)
    # An unreadable push time never passes outside checks, or softens a RED.
    assert read(statuses=OK_STATUS, fail_on="/check-suites") == cv.PENDING
    assert read(fail_on="/check-suites") == cv.RED


@pytest.mark.parametrize("suites", [(), (3500,)])
@pytest.mark.parametrize("pushed,outside_only,nothing", [
    (5, "PENDING", "PENDING"), (119, "PENDING", "PENDING"), (120, "GREEN", "RED")])
def test_the_wait_counts_from_the_time_the_branch_got_the_commit(
        pushed, outside_only, nothing, suites):
    """A head with a commit status alone has no check suite before Actions makes its
    own, and a commit which was on another branch first has an old one."""
    when, now = _committed(3600)

    def ago(s):
        return (now() - _dt.timedelta(seconds=s)).isoformat()
    # Newest first. The branch's push of an earlier commit says nothing.
    activity = [(SHA, ago(pushed)), ("f" * 40, ago(1)), (SHA, ago(3000))]

    def read(**kw):
        return cv.verdict_for(REF, run=FakeGh(committed=when, suites=[ago(s) for s in suites],
                                              pr={"opened": ago(3590)}, **kw),
                              sleep=lambda s: None, now=now)["verdict"]
    assert read(statuses=OK_STATUS, activity=activity) == getattr(cv, outside_only)
    assert read(activity=activity) == getattr(cv, nothing)
    # No push time to read (no such API, a deleted fork, nothing listed): the
    # other times decide, and a repository without Actions still gets to GREEN.
    for unread in (dict(fail_on="/activity"), dict(), dict(activity=[("f" * 40, ago(1))])):
        assert read(statuses=OK_STATUS, **unread) == cv.GREEN
        assert read(**unread) == cv.RED


def test_the_push_is_not_read_when_the_head_has_no_branch_to_read():
    when, now = _committed(3600)
    for pr in ({"head_repo": None}, {"ref": None}):      # a deleted fork
        gh = FakeGh(committed=when, statuses=OK_STATUS, pr=pr)
        assert cv.verdict_for(REF, run=gh, sleep=lambda s: None, now=now)["verdict"] == cv.GREEN
        assert not [a for a in gh.calls if any("/activity" in x for x in a)]


def _ago(now, seconds):
    return (now() - _dt.timedelta(seconds=seconds)).isoformat()


#: What makes GitHub start new runs on a commit which already has a green one.
RESTARTS = {
    "the PR opened": lambda at: dict(pr={"opened": at}),
    "the branch was pushed": lambda at: dict(activity=[(SHA, at)]),
    "the PR was reopened": lambda at: dict(pr_events=[("reopened", at)]),
    "the PR was marked ready": lambda at: dict(pr_events=[("ready_for_review", at)]),
}
LEG = [("pytest", "completed", "success")]


@pytest.mark.parametrize("what", RESTARTS)
def test_an_old_green_run_does_not_end_the_wait_for_the_new_ones(what):
    """PyAutoMind#668: its push run was green 78 minutes before the PR opened, and
    the PR's own run registered 3 s after."""
    when, now = _committed(5000)

    def read(age, *runs, **kw):
        gh = FakeGh([wf(1, LEG, event="push", created=_ago(now, 4900)), *runs],
                    committed=when, **{**RESTARTS[what](_ago(now, age)), **kw})
        return cv.verdict_for(REF, run=gh, sleep=lambda s: None, now=now)
    for age in (3, 119, -5):
        v = read(age)
        assert v["verdict"] == cv.PENDING and codes(v) == ["new-runs-awaited"], age
    # It ends by itself (a workflow for pushes only), or with the new runs.
    assert read(120)["verdict"] == cv.GREEN
    assert read(-86400)["verdict"] == cv.GREEN          # not a time to believe
    new = dict(created=_ago(now, 30))
    assert read(30, wf(2, LEG, **new))["verdict"] == cv.GREEN      # in the same second
    assert codes(read(33, wf(2, [("pytest", "queued", None)], status="queued", **new))) \
        == ["checks-pending"]
    # An old run which failed stays red, and nothing more is read for it.
    bad = wf(3, [("pytest", "completed", "failure")], created=_ago(now, 4900))
    assert read(3, bad)["verdict"] == cv.RED


def test_a_time_which_cannot_be_read_does_not_hold_a_green_run():
    when, now = _committed(5000)
    old = [wf(1, LEG, event="push", created=_ago(now, 4900))]

    def read(**kw):
        return cv.verdict_for(REF, run=FakeGh(old, committed=when, **kw),
                              sleep=lambda s: None, now=now)["verdict"]
    just = _ago(now, 3)
    assert read(activity=[(SHA, just)], fail_on="/activity") == cv.GREEN
    assert read(pr_events=[("reopened", just)], fail_on="/events") == cv.GREEN
    assert read(pr={"opened": "not a time"}) == cv.GREEN
    assert read(pr_events=[("labeled", just)]) == cv.GREEN     # starts nothing
    # One time that fails leaves the others.
    for broken in ("/activity", "/events"):
        assert read(pr={"opened": just}, fail_on=broken) == cv.PENDING


def test_a_reopened_pr_with_outside_checks_alone_waits_and_then_passes():
    when, now = _committed(5000)
    for age, expected in ((3, cv.PENDING), (120, cv.GREEN)):
        gh = FakeGh(statuses=OK_STATUS, committed=when,
                    pr_events=[("reopened", _ago(now, age))])
        assert cv.verdict_for(REF, run=gh, sleep=lambda s: None,
                              now=now)["verdict"] == expected


@pytest.mark.parametrize("opened,outside_only,nothing", [
    (4, "PENDING", "PENDING"), (119, "PENDING", "PENDING"), (120, "GREEN", "RED")])
def test_the_wait_counts_from_the_opening_of_the_pr(opened, outside_only, nothing):
    """PyAutoBrain#974: pushed 40 minutes before its PR; Actions began 4 s after the PR."""
    when, now = _committed(2500)
    pr = {"opened": (now() - _dt.timedelta(seconds=opened)).isoformat()}

    def read(**kw):
        return cv.verdict_for(REF, run=FakeGh(committed=when, suites=[when], pr=pr, **kw),
                              sleep=lambda s: None, now=now)["verdict"]
    assert read(statuses=OK_STATUS) == getattr(cv, outside_only)
    assert read() == getattr(cv, nothing)


def test_an_old_push_does_not_shorten_the_wait_of_a_new_commit():
    when, now = _committed(5)
    v = cv.verdict_for(REF, run=FakeGh(committed=when, statuses=OK_STATUS,
                                       suites=["2026-11-01T00:00:00Z"]),
                       sleep=lambda s: None, now=now)
    assert codes(v) == ["no-runs-yet"]


def test_the_wait_never_hides_a_red_or_delays_a_run():
    when, now = _committed(5)

    def fresh(**kw):
        return cv.verdict_for(REF, run=FakeGh(committed=when, **kw),
                              sleep=lambda s: None, now=now)
    failed = [dict(OK_STATUS[0], state="failure")]
    assert fresh(statuses=failed)["verdict"] == cv.RED
    assert fresh(extra_checks=_app_check("failure"))["verdict"] == cv.RED
    running = fresh(extra_checks=_app_check(None, status="in_progress"))
    assert running["verdict"] == cv.PENDING and "checks-pending" in codes(running)
    assert fresh(**OUTSIDE["both"], runs=GREEN_RUNS)["verdict"] == cv.GREEN
    # Actions' own check run is evidence of a run, even one the runs list lacks.
    actions = _app_check(slug="github-actions")
    assert fresh(statuses=OK_STATUS, extra_checks=actions)["verdict"] == cv.GREEN
    # A commit time that cannot be read is not proof that the window is over.
    unread = fresh(statuses=OK_STATUS, fail_on=f"/commits/{SHA}")
    assert unread["verdict"] != cv.GREEN
    undated = cv.verdict_for(REF, run=FakeGh(statuses=OK_STATUS, committed=None),
                             sleep=lambda s: None, now=now)
    assert undated["verdict"] == cv.PENDING and codes(undated) == ["no-runs-yet"]
    undated = cv.verdict_for(REF, run=FakeGh(extra_checks=_app_check(), committed=None),
                             sleep=lambda s: None, now=now)
    assert undated["verdict"] == cv.PENDING and codes(undated) == ["no-runs-yet"]


def test_every_documented_merge_call_is_pinned_to_the_judged_head():
    """A push between the verdict and the merge must not merge unjudged."""
    pages = {p.relative_to(BRAIN_HOME).as_posix(): p.read_text(encoding="utf-8")
             for p in (BRAIN_HOME / "skills").rglob("*.md")}
    calls = [(name, m.group(0), " ".join(text[m.start():m.start() + 200].split()))
             for name, text in pages.items()
             for m in re.finditer(r"gh pr merge <\w+>|merge_method=merge", text)]
    assert {n for n, _, _ in calls} >= {f"skills/{p}" for p in (
        "prm/prm.md", "prm/reference.md", "GITHUB_ACCESS.md",
        "ship_library/reference.md", "ship_workspace/reference.md")}
    assert [(n, near) for n, call, near in calls
            if not re.match(r"[^`|]*--match-head-commit <judged sha>" if "gh pr" in call
                            else r"[^`|]*-f sha=<judged sha>", near)] == []


# --- the CLI ---------------------------------------------------------------------------

@pytest.mark.parametrize("ref", ["ExampleOrg/WidgetLib#7", "ExampleOrg/WidgetLib/pull/7",
                                 "https://github.com/ExampleOrg/WidgetLib/pull/7"])
def test_parse_ref_forms(ref):
    assert cv.parse_ref(ref) == ("ExampleOrg/WidgetLib", 7)


@pytest.mark.parametrize("gh,code,word", [
    (FakeGh(GREEN_RUNS), 0, "GREEN"),
    (FakeGh([]), 1, "RED"),
    (FakeGh([wf(1, [("a", "queued", None)], status="queued")]), 2, "PENDING"),
])
def test_cli_exit_codes_summary_and_json(gh, code, word, capsys):
    assert cv.main([REF], run=gh, sleep=lambda s: None) == code
    assert capsys.readouterr().out.splitlines()[0].endswith(f"— {word}")
    assert cv.main([REF, "--json"], run=gh, sleep=lambda s: None) == code
    assert json.loads(capsys.readouterr().out)["verdict"] == word


def test_the_brain_cli_dispatches_the_verb():
    r = subprocess.run([str(BRAIN_HOME / "bin" / "pyauto-brain"), "ci-verdict", "not-a-ref"],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == cv.EXIT_USAGE and "not a PR reference" in r.stderr


# --- the three call sites ------------------------------------------------------------

def test_the_merge_paths_name_the_script():
    prm = (BRAIN_HOME / "skills" / "prm" / "prm.md").read_text(encoding="utf-8")
    step2 = prm.split("## 2.", 1)[1].split("## 3.", 1)[0]
    assert "pyauto-brain ci-verdict" in step2
    tmpl = (BRAIN_HOME / "agents" / "conductors" / "batch" / "closeout_template.md")
    assert "{ci_verdict_cmd}" in tmpl.read_text(encoding="utf-8")
    digest = (BRAIN_HOME / "agents" / "conductors" / "batch" / "_digest.py")
    assert "ci_verdict.judge(" in digest.read_text(encoding="utf-8")


def test_every_close_out_path_knows_merged():
    """The close-out template and /prm step 2 say what MERGED means; the
    watcher's word for it is never HEALTHY."""
    tmpl = (BRAIN_HOME / "agents" / "conductors" / "batch" / "closeout_template.md")
    text = tmpl.read_text(encoding="utf-8")
    assert "MERGED (<sha>, <when>, by <who>)" in text and "(exit 3)" in text
    prm = (BRAIN_HOME / "skills" / "prm" / "prm.md").read_text(encoding="utf-8")
    step2 = prm.split("## 2.", 1)[1].split("## 3.", 1)[0]
    assert "**MERGED** (exit 3" in step2 and "skip the merge" in step2
    for home in ("faculties/sizing", "conductors/batch"):
        sys.path.insert(0, str(BRAIN_HOME / "agents" / home))
    import _digest  # noqa: E402
    assert _digest.health_word({"verdict": cv.MERGED, "reasons": []}) == "MERGED"
