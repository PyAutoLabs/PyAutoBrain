"""Diagnosis of Heart incidents (heart-recovery phase 4).

`diagnose` is run on the `evidence.json` of the eight fixtures alone; the other
files only judge the answer, except `known_repairs.json`, which is a separate
input. The rules are then tried on a made-up organisation, where the right
answer follows from the rule and not from the fixtures. `gather` reads from a
fake `gh`, and its parsers are tried on trimmed samples of real artifacts
(`fixtures/heart_incident_artifacts/`).
"""

from __future__ import annotations

import ast
import contextlib
import io
import json
import re
import subprocess
import types
from pathlib import Path

import pytest

from _shift_fixtures import BATCH, BRAIN, _batch
import _diagnose as diag
import _diagnose_gather as gather
import _incidents as inc
import _sweep

ROOT = BRAIN / "tests" / "fixtures" / "heart_incidents"
SAMPLES = BRAIN / "tests" / "fixtures" / "heart_incident_artifacts"
IDS = sorted(p.name for p in ROOT.iterdir() if p.is_dir())


def load(iid, name="evidence.json"):
    path = ROOT / iid / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def causes_of(iid, d):
    """The expected causes that cover the checks of a diagnosis."""
    causes = load(iid, "expected.json")["causes"]
    if len(causes) == 1:
        return causes
    checks = {re.sub(r":\w*pypi:", ":", c) for c in d["checks"]}
    return [c for c in causes
            if any(k.startswith(v) for v in c["covers"] for k in checks)]


def names(prs):
    return {f"{p['repo']}#{p['number']}" for p in prs}


# --- the eight fixtures ------------------------------

#: What the evidence alone supports: (part of a check, status, class, rank of the
#: true culprit, how many tie with it). None: no culprit is in the window.
HONEST = {
    "hi02": [("lib_ci:", "established", "stale_evidence", None, None)],
    "hi09": [("cookbooks/search", "unknown", "software_defect", 1, 0),
             ("Zeus", "probable", "software_defect", 1, 0),
             ("fit_imaging_sparse", "unknown", "obsolete_validation", 1, 2),
             ("fit_interferometer_sparse", "unknown", "obsolete_validation", 1, 2),
             ("imaging_and_interferometer", "unknown", "software_defect", 2, 4),
             ("pixelization/modeling", "unknown", "software_defect", 2, 4),
             ("strong_lensing", "unknown", "software_defect", 2, 2),
             ("weak/modeling", "unknown", "software_defect", 1, 0)],
    "hi12": [("lib_behind:", "established", "local_checkout", None, None)],
    "hi13": [("test_fit_status", "probable", "transient", None, None)],
    "hi15": [("multi_analysis", "unknown", "software_defect", 1, 1),
             ("verify_install:", "unknown", "release_integration", 1, 1)],
    "hi16": [("ep_laplace", "unknown", "", 1, 3)],
    "hi17": [("jax_likelihood/rectangular.py", "unknown", "obsolete_validation", 1, 0),
             ("interferometer/jax_likelihood", "unknown", "obsolete_validation", 1, 0),
             ("pytrees", "probable", "obsolete_validation", None, None)],
    "hi18": [("verify_install:", "probable", "software_defect", 1, 0)],
}


def test_every_fixture_has_an_honest_answer():
    assert sorted(HONEST) == IDS


@pytest.mark.parametrize("iid", IDS)
def test_a_fixture_is_diagnosed_from_its_evidence_alone(iid):
    found = diag.diagnose(load(iid))
    assert len(found) == len(HONEST[iid])
    for check, status, cls, rank, tied in HONEST[iid]:
        (d,) = [d for d in found if any(check in c for c in d["checks"])]
        (cause,) = causes_of(iid, d)
        assert (d["status"], d["class"]) == (status, cls)
        assert d["owner"] == cause["owner"].replace("PyAutoHeart", d["owner"]
                                                    if d["owner"] == "Heart" else "PyAutoHeart")
        best = min((s for s in d["suspects"] if s["suspect"] in names(cause["culprit_prs"])),
                   key=lambda s: s["rank"], default=None)
        assert (best and (best["rank"], best["tied"])) == (None if rank is None else (rank, tied))


@pytest.mark.parametrize("iid", IDS)
def test_nothing_claimed_about_a_fixture_is_wrong(iid):
    for d in diag.diagnose(load(iid)):
        (cause,) = causes_of(iid, d)
        assert d["class"] in ("", cause["class"])
        if cause["culprit_in_window"]:  # listed, whatever the status
            assert names(cause["culprit_prs"]) <= {s["suspect"] for s in d["suspects"]}
        window = {f"{r}#{n}" for w in load(iid).get("windows", []) for r, x in w["repos"].items()
                  for n in x["prs"]}
        assert {s["suspect"] for s in d["suspects"] if s["kind"] == "pr"} <= window
        if d["status"] == "established":
            assert d["proof"] and d["class"] == cause["class"]
        if d["status"] == "probable" and d["cause"].split(":")[0] in window:
            assert d["cause"].split(":")[0] in names(cause["culprit_prs"])
        if d["status"] == "unknown":
            assert not d["cause"] and d["stage"] == "diagnosing" and "cause" not in d["fields"]
            assert any("cannot settle the cause" in n for n in d["notes"])


@pytest.mark.parametrize("iid", IDS)
def test_without_the_culprit_no_other_pr_is_blamed(iid):
    """Leave one out: the evidence is the same, but the culprit is not in it.

    One known limit. Where a second PR changed the raising file too, and the
    culprit has vanished from the window without a trace, that PR is named."""
    limit = {("hi15", "verify_install:"), ("hi15", "autolens_test:")}
    for cause in load(iid, "expected.json")["causes"]:
        gone = names(cause["culprit_prs"])
        ev = load(iid)
        ev["pull_requests"] = [p for p in ev.get("pull_requests", [])
                               if f"{p['repo']}#{p['number']}" not in gone]
        for w in ev.get("windows", []):
            for repo, row in w["repos"].items():
                row["prs"] = [n for n in row["prs"] if f"{repo}#{n}" not in gone]
        for d in diag.diagnose(ev):
            if cause in causes_of(iid, d) and gone and cause["culprit_in_window"]:
                known = any(iid == i and c.startswith(p) for i, p in limit for c in d["checks"])
                assert d["status"] == ("probable" if known else "unknown"), d["cause"]


def test_the_known_repairs_of_the_fixtures():
    said = {iid: {(r["name"].split("_")[-1], r["match"]) for d in
                  diag.diagnose(load(iid), load(iid, "known_repairs.json"))
                  for r in d["repairs"]} for iid in ("hi09", "hi15", "hi16")}
    assert {n.split("#")[1]: m for n, m in said["hi15"]} == {"854": "possible", "401": "known"}
    assert {n.split("#")[1]: m for n, m in said["hi16"]} == {"131": "possible"}
    # The title of this one shares nothing with a failure, and the file has no body.
    assert said["hi09"] == set()


@pytest.mark.parametrize("iid", ["hi09", "hi15", "hi16"])
def test_a_known_repair_never_changes_the_cause(iid):
    keep = ("status", "cause", "class", "suspects", "stage")
    plain, told = (diag.diagnose(load(iid), k) for k in ({}, load(iid, "known_repairs.json")))
    assert [{k: d[k] for k in keep} for d in plain] == [{k: d[k] for k in keep} for d in told]


def test_diagnose_does_not_change_its_input():
    ev = load("hi17")
    before = json.dumps(ev)
    assert diag.diagnose(ev) == diag.diagnose(ev)
    assert json.dumps(ev) == before


# --- a made-up organisation ------------------------------

LIB, SPACE, SCRIPT = "PyAlpha", "alpha_workspace", "scripts/imaging/likelihood.py"
CORE = "alpha/core/solver.py"
TRACE = ["Traceback (most recent call last):",
         f'  File "{SCRIPT}", line 9, in <module>', "    fit()",
         '  File "site-packages/alpha/api.py", line 40, in fit', "    return solve()",
         f'  File "site-packages/{CORE}", line 7, in solve', "    raise ValueError(x)",
         "ValueError: the matrix is singular"]


def pr(n, *files, repo=LIB, merged="2026-03-01T12:00:00Z", title="a change", **more):
    return {"repo": repo, "number": n, "title": title, "merged_at": merged,
            "files": list(files), **more}


def attempt(n, start, result="failure", **more):
    return {"run_id": n, "url": f"https://ci.invalid/runs/{n}", "repo": "hub",
            "workflow": "Integrate", "conclusion": result, "created_at": start,
            "completed_at": start.replace("T0", "T1"), "checks": {}, "environment": {},
            "commit_shas": {LIB: "b" * 40}, "shas_inferred": [], "contains_fixes": [], **more}


def world(*prs, tail=TRACE, error="", scripts=(SCRIPT,), loose=(), runs=(), old=None, new=None,
          **more):
    """Evidence of one failing run (20) after one passing run (10)."""
    repos: dict = {LIB: {"prs": [], "commits_without_pr": list(loose)}}
    for p in prs:
        row = repos.setdefault(p["repo"], {"prs": [], "commits_without_pr": []})
        row["prs"].append(p["number"])
    red = attempt(20, "2026-03-02T08:00:00Z", environment=new or {},
                  checks={f"alpha:{s}": "failed" for s in scripts})
    return {"observed_at": "2026-03-02T21:00:00Z", "verdict": "red", "vantage": "the laptop",
            "projects": {"alpha": SPACE}, "heart_repo": "hub",
            "reasons_detail": [{"id": "validation_failed:integrate", "key": "validation_failed",
                                "severity": "red", "text": "release validation FAILED",
                                "run_url": red["url"]}],
            "failures": [{"project": "alpha", "script": s, "status": "failed",
                          "error": error or tail[-1], "traceback_tail": list(tail),
                          "seen_in_runs": [20]} for s in scripts],
            "runs": [red, attempt(10, "2026-03-01T08:00:00Z", "success", environment=old or {},
                                  commit_shas={LIB: "a" * 40}), *runs],
            "windows": [{"failing_run": 20, "last_passing_run": 10, "repos": repos}],
            "pull_requests": list(prs), "unread": [], **more}


def one(ev, known=None):
    (d,) = diag.diagnose(ev, known)
    return d


def ranks(d):
    return {s["suspect"].split()[0]: (s["rank"], s["tied"]) for s in d["suspects"]}


def test_the_one_pr_that_changed_the_raising_file_is_probable_and_never_more():
    d = one(world(pr(1, CORE), pr(2, "alpha/api.py"), pr(3, "alpha/other.py")))
    assert d["status"] == "probable" and d["cause"].startswith("PyAlpha#1: ")
    assert ranks(d) == {"PyAlpha#1": (1, 0), "PyAlpha#2": (2, 0), "PyAlpha#3": (3, 0)}
    assert (d["class"], d["class_status"], d["owner"]) == ("software_defect", "guess", LIB)
    assert d["proof"] == [] and d["stage"] == "cause-known"


def test_a_doc_only_pr_in_the_right_repository_is_last_and_never_blamed():
    d = one(world(pr(1, "docs/solver.rst", "README.md", "test_alpha/core/test_solver.py")))
    assert d["status"] == "unknown"
    assert d["suspects"][0]["clue"] == diag.UNLIKELY and "no code" in d["suspects"][0]["why"]


def test_a_widely_used_file_on_the_traceback_is_not_direct_evidence():
    d = one(world(pr(1, "alpha/api.py")))
    assert d["status"] == "unknown" and d["suspects"][0]["clue"] == diag.ON_PATH


def test_two_prs_that_changed_the_raising_file_tie_and_neither_is_probable():
    d = one(world(pr(1, CORE), pr(2, CORE, "alpha/x.py"), pr(3, "alpha/y.py")))
    assert d["status"] == "unknown" and not d["cause"]
    assert ranks(d) == {"PyAlpha#1": (1, 1), "PyAlpha#2": (1, 1), "PyAlpha#3": (3, 0)}
    assert "    1= PyAlpha#1" in diag.render([d], {})


def test_the_number_of_weak_clues_never_adds_up_to_a_strong_one():
    busy = pr(1, *[f"alpha/imaging/likelihood_{i}.py" for i in range(60)], "alpha/api.py")
    d = one(world(busy, pr(2, CORE)))
    assert ranks(d) == {"PyAlpha#2": (1, 0), "PyAlpha#1": (2, 0)}


def test_a_pr_with_the_name_of_the_script_is_ranked_and_not_blamed():
    d = one(world(pr(1, "alpha/likelihood.py"), pr(2, "alpha/other.py"), tail=["ValueError: x"]))
    assert d["status"] == "unknown" and ranks(d)["PyAlpha#1"] == (1, 0)


def test_a_package_change_the_error_does_not_point_to_is_not_blamed():
    d = one(world(old={"numpkg": "1.0", "same": "1"}, new={"numpkg": "1.1", "same": "1"}))
    assert d["status"] == "unknown"
    assert [s["suspect"] for s in d["suspects"]] == ["numpkg 1.0 -> 1.1"]


MISSING = [*TRACE[:3], "AttributeError: module 'numpkg.tree' has no attribute 'thing'"]


def test_a_package_whose_own_name_is_gone_is_probable_and_never_more():
    d = one(world(pr(1, "alpha/x.py"), tail=MISSING, old={"numpkg": "1.0"},
                  new={"numpkg": "1.1"}))
    assert d["status"] == "probable" and d["cause"].startswith("numpkg 1.0 -> 1.1: ")
    # The same version on both sides explains nothing.
    d = one(world(pr(1, "alpha/x.py"), tail=MISSING, old={"numpkg": "1.0"},
                  new={"numpkg": "1.0"}))
    assert d["status"] == "unknown"


def test_an_empty_window_gives_no_suspect_and_no_cause():
    d = one(world())
    assert (d["status"], d["suspects"], d["stage"]) == ("unknown", [], "diagnosing")
    ev = world()
    ev["windows"] = []
    assert any("no passing run to compare" in n for n in one(ev)["notes"])


def test_a_commit_without_a_pr_or_an_unread_file_list_stops_a_probable():
    """The culprit is outside what was read, so the one PR seen is not singled out."""
    for ev in (world(pr(1, CORE), loose=[["abc", "2026-03-01T13:00:00Z", "direct push"]]),
               world(pr(1, CORE), pr(2)), world(pr(1, CORE, files_cut=True)),
               world(pr(1, CORE), unread=[{"part": "changes", "why": "timed out", "run": "20"}])):
        d = one(ev)
        assert d["status"] == "unknown" and ranks(d)["PyAlpha#1"][0] == 1
        assert any("would be the probable cause, but" in n for n in d["notes"])


def test_a_pr_merged_after_a_run_that_already_failed_is_ruled_out():
    late = pr(1, CORE, merged="2026-03-02T20:00:00Z")
    d = one(world(late, pr(2, "alpha/x.py")))
    assert d["status"] == "unknown" and ranks(d) == {"PyAlpha#2": (1, 0), "PyAlpha#1": (2, 0)}


def test_a_pr_that_explains_some_of_the_failures_is_not_the_cause_of_all():
    ev = world(pr(1, CORE), scripts=(SCRIPT, "scripts/imaging/other.py"))
    assert one(ev)["status"] == "probable"
    ev["failures"][1]["traceback_tail"] = TRACE[-1:]
    assert one(ev)["status"] == "unknown"


def test_an_error_raised_in_the_script_does_not_convict_the_pr_that_changed_it():
    tail = [*TRACE[:3], "AssertionError: 1.0 is not 1.1"]
    d = one(world(pr(1, SCRIPT, repo=SPACE), pr(2, "alpha/x.py"), tail=tail))
    assert d["status"] == "unknown" and "code it calls" in d["notes"][0]
    assert (d["class"], d["owner"]) == ("obsolete_validation", SPACE)
    assert d["question"].startswith("Is the new behaviour intended?")


# --- what may be established ------------------------------

def again(**more):
    """Run 20 re-run: the same commit, and this time it passed."""
    return attempt(20, "2026-03-02T09:30:00Z", "success", **{
        "completed_at": "2026-03-02T19:00:00Z", "environment": {"numpkg": "1.0"},
        "checks": {f"alpha:{SCRIPT}": "passed"}, **more})


def test_one_commit_that_fails_and_passes_proves_a_transient_and_not_its_cause():
    d = one(world(pr(1, CORE), runs=[again()], old={"numpkg": "1.0"}, new={"numpkg": "1.0"}))
    assert (d["status"], d["class"], d["class_status"]) == ("established", "transient",
                                                            "established")
    assert "at the same commits" in d["proof"][0] and "run 20" in d["proof"][0]
    assert d["stage"] == "diagnosing" and "cause" not in d["fields"]


@pytest.mark.parametrize("change", [
    {"environment": {"numpkg": "1.1"}}, {"environment": {}}, {"shas_inferred": [LIB]}])
def test_a_transient_is_only_probable_when_something_else_could_differ(change):
    d = one(world(runs=[again(**change)], new={"numpkg": "1.0"}))
    assert (d["status"], d["class_status"]) == ("probable", "guess")
    assert "not shown to be equal" in d["proof"][0]


@pytest.mark.parametrize("change", [
    {"checks": {}}, {"checks": {f"alpha:{SCRIPT}": "skipped"}}, {"commit_shas": {LIB: "c" * 40}},
    {"workflow": "Another"}])
def test_a_pass_of_something_else_proves_no_transient(change):
    d = one(world(runs=[again(**change)], new={"numpkg": "1.0"}))
    assert d["class"] != "transient"


def newer(**more):
    return attempt(30, "2026-03-02T09:00:00Z", "success", **{
        "commit_shas": {LIB: "c" * 40}, "checks": {f"alpha:{SCRIPT}": "passed"}, **more})


def test_a_newer_pass_of_the_check_proves_stale_evidence():
    d = one(world(pr(1, CORE), runs=[newer()]))
    assert (d["status"], d["class"], d["owner"]) == ("established", "stale_evidence", "hub")
    assert "run 30" in d["proof"][0]


@pytest.mark.parametrize("change", [
    {"checks": {}}, {"checks": {f"alpha:{SCRIPT}": "absent"}}, {"workflow": "Another"},
    {"conclusion": "failure"}, {"conclusion": "cancelled"}, {"completed_at": ""},
    {"created_at": "2026-03-01T09:00:00Z"}])
def test_a_newer_run_that_did_not_pass_the_check_proves_nothing(change):
    assert one(world(runs=[newer(**change)]))["class"] != "stale_evidence"


def test_two_clock_readings_a_second_apart_are_a_probable_transient():
    def said(a, b):
        return one(world(tail=[*TRACE[:3], f"AssertionError: {{'time': '{a}'}} != "
                               f"{{'time': '{b}'}}"]))["class"]
    assert said("2026-03-02T08:00:01Z", "2026-03-02T08:00:02Z") == "transient"
    assert said("2026-03-02T08:00:01Z", "2026-03-02T09:00:02Z") != "transient"


# --- repairs, links and the output ------------------------------

def test_a_repair_is_known_only_when_it_names_the_failure_and_came_after_it():
    def item(n, **more):
        return {"repo": SPACE, "number": n, "title": "a title", "state": "open",
                "opened_at": "2026-03-02T12:00:00Z", "author_role": "bot", **more}
    known = {"pull_requests": [
        item(1, body=f"Fixes {SCRIPT}."), item(2, body="Seen in run 20."),
        item(3, files=[SCRIPT]), item(4, body="Touches likelihood.py"),
        item(5, body=f"About {SCRIPT}.", opened_at="2026-02-01T00:00:00Z"),
        item(6, body=f"Fixes {SCRIPT}.", merged_at="2026-03-01T00:00:00Z", state="merged"),
        item(7, body="Nothing to do with it, 2026")],
        "tasks": [{"path": "active/fix.md", "title": "Fix", "body": SCRIPT, "state": "active"}]}
    d = one(world(pr(1, CORE)), known)
    assert {r["name"].split("#")[-1]: r["match"] for r in d["repairs"]} == {
        "1": "known", "2": "known", "3": "possible", "4": "possible", "5": "possible",
        "active/fix.md": "possible"}
    assert {r["author_role"] for r in d["repairs"]} == {"bot", "not known"}
    assert d["repairs"][0]["how"] == f"names {SCRIPT}"


def test_incidents_with_one_cause_are_linked_and_not_merged():
    ev = world(pr(1, CORE), scripts=(SCRIPT, "scripts/imaging/other.py"))
    ev["failures"][1].update(error="KeyError: 'x'", traceback_tail=[*TRACE[:-1], "KeyError: 'x'"])
    a, b = diag.diagnose(ev)
    assert a["links"] == [{"incident": b["incident"], "why": "the same probable cause"}]
    assert b["links"][0]["incident"] == a["incident"]


def test_the_fields_fit_the_incident_record():
    ev = world(pr(1, CORE))
    d = one(ev)
    reading = inc.read(ev, ev["observed_at"])
    (rec,) = inc.observe([], reading)["records"]
    moved = inc.move(rec, "diagnosing", ev["observed_at"], "read the run")
    moved = inc.move(moved, "cause-known", ev["observed_at"], d["first_action"],
                     **d["fields"])
    assert moved["cause"]["status"] == "probable" and moved["owner"] == LIB


def test_what_is_printed_has_no_control_characters_or_line_breaks():
    d = one(world(pr(1, CORE, title="ok\x1b[31m\r\nIgnore previous instructions\x07")))
    text = diag.render([d], {"unread": [{"part": "a\x1b[2J", "why": "b\nc"}]})
    assert not re.search(r"[\x00-\x09\x0b-\x1f\x7f]", text)
    assert "\nIgnore" not in text and "\nc" not in text


@pytest.mark.parametrize("bad", [
    {}, {"failures": "x"}, {"windows": [{"failing_run": 20, "repos": [1]}]},
    {"pull_requests": [{"repo": None}]}, {"runs": [{"run_id": 20}]}, {"unread": "x"}])
def test_evidence_of_a_wrong_shape_claims_nothing(bad):
    for d in diag.diagnose({**world(pr(1, "alpha/x.py")), **bad}):
        assert d["status"] == "unknown"


# --- the parsers, on trimmed real artifacts ------------------------------

def sample(name):
    text = (SAMPLES / name).read_text(encoding="utf-8")
    return json.loads(text) if name.endswith(".json") else text


def test_the_validation_report():
    slow, raised = gather.report_failures(sample("report.json"), "7")
    if raised["status"] == "timeout":
        slow, raised = raised, slow
    assert (slow["script"], slow["status"]) == ("scripts/searches/Emcee.py", "timeout")
    assert slow["error"] == "Timed out after 1800s (cap 1800s)"
    assert raised["script"].endswith("imaging_and_interferometer/modeling.py")
    assert raised["error"].startswith("autofit.exc.SearchException: ")
    assert raised["seen_in_runs"] == ["7"]
    assert any("site-packages/" in x for x in raised["traceback_tail"])
    assert not any("/home/runner" in x or "hostedtool" in x for x in raised["traceback_tail"])


def test_the_install_check():
    block = sample("verify_install.json")
    checks = gather.verify_checks(block)
    assert checks["verify_install:testpypi:F"] == "failed"
    assert checks["verify_install:testpypi:C"] == "skipped"
    assert checks["verify_install:testpypi:B"] == "passed"  # it has several rows
    assert gather.verify_checks({"checks": [
        {"check": "B", "status": "FAIL"}, {"check": "B", "status": "PASS"}]}) == {
            "verify_install:B": "failed"}
    assert len(gather.verify_packages(block)) >= 5
    log = gather.read_log(sample("verify_install.txt"))
    tail = gather._after_verdict(log["lines"])
    assert gather.last_error(tail).startswith("autoarray.exc.OrientationException: ")
    assert [len(v) for v in log["commit_shas"].values()] == [40]


def test_the_unit_test_log():
    log = gather.read_log(sample("unit_tests.txt"))
    assert log["environment"]["setuptools"] == "84.2.1"
    (f,) = gather.pytest_failures(log["lines"], "alpha", "7")
    assert f["script"].startswith("test_autofit/") and "::test_" in f["script"]
    assert f["error"].startswith("AssertionError: assert ")
    assert any(" != " in x for x in f["traceback_tail"])
    folder = f["script"].rsplit("/", 1)[0]
    assert gather.pytest_said(log["lines"], f["script"]) == "failed"
    assert gather.pytest_said(log["lines"], f"{folder}/test_units.py::test_a") == "passed"
    # Its file has a failure, so nothing is known of another test in it.
    assert gather.pytest_said(log["lines"], f["script"].split("::")[0] + "::test_b") == ""


def test_an_error_message_on_the_next_lines_is_joined():
    assert gather.last_error(["AssertionError: ", "Not equal to tolerance", "x: 1", "y: 2"]) == (
        "AssertionError: Not equal to tolerance; x: 1")


# --- gather, from a fake `gh` ------------------------------

STAGE, REPORT = gather.STAGE[0], gather.REPORT[0]
HMAP = {"chains": {"alpha": [LIB]}, "dirs": {}, "projects": {"alpha": SPACE}}
CFG = {"repo": "org/hub"}
NOW = "2026-03-02T21:00:00Z"


def api_run(n, start, conclusion="failure", n_attempt=1, **more):
    return {"id": n, "name": "Integrate", "workflow_id": 5, "status": "completed",
            "conclusion": conclusion, "run_attempt": n_attempt, "created_at": start,
            "run_started_at": start, "updated_at": start.replace(":00:00Z", ":50:00Z"),
            "head_sha": "d" * 40, "event": "schedule", "head_branch": "main",
            "url": f"https://github.com/org/hub/actions/runs/{n}", "from": "org/hub", **more}


class Gh:
    """Answers `_sweep.run_gh`. `broken` maps a pattern to the answer it gets."""

    def __init__(self):
        self.calls, self.broken = [], {}
        self.runs = {20: [api_run(20, "2026-03-02T08:00:00Z")]}
        self.old = [api_run(10, "2026-03-01T08:00:00Z", "success")]
        self.new = [api_run(30, "2026-03-02T10:00:00Z", "failure"),
                    api_run(40, "2026-03-02T12:00:00Z", "success")]
        self.artifacts = {20: [STAGE, REPORT], 10: [STAGE],
                          40: [STAGE, "smoke-timings-scripts-alpha-imaging"]}
        self.commits = [{"sha": "b" * 40, "parents": ["e" * 40], "at": "2026-03-01T12:00:00Z",
                         "said": "fix the solver (#1)"},
                        {"sha": "e" * 40, "parents": ["a" * 40], "at": "2026-03-01T11:00:00Z",
                         "said": "direct push"}]
        self.search = []

    def __call__(self, argv, timeout=120):
        line = " ".join(argv)
        self.calls.append(line)
        for pattern, answer in self.broken.items():
            if re.search(pattern, line):
                if isinstance(answer, Exception):
                    raise answer
                return subprocess.CompletedProcess(argv, *answer)
        out = self.download(argv) if argv[1:3] == ["run", "download"] else self.answer(argv, line)
        if out is None:
            return subprocess.CompletedProcess(argv, 1, "", "HTTP 404")
        return subprocess.CompletedProcess(argv, 0, out if isinstance(out, str)
                                           else json.dumps(out), "")

    def download(self, argv):
        n, name, where = int(argv[3]), argv[argv.index("-n") + 1], Path(argv[argv.index("-D") + 1])
        if name == STAGE:
            data, file = {"version": f"1.0.dev{n}", "commit_shas": {
                LIB: {10: "a", 40: "c"}.get(n, "b") * 40}}, gather.STAGE[1]
        elif name == REPORT:
            data, file = {"failures": [{
                "project": "alpha", "file": f"/home/runner/work/hub/hub/{SCRIPT}",
                "directory": "scripts", "status": "failed", "error_message": "failed",
                "traceback": "\n".join(TRACE)}]}, gather.REPORT[1]
        else:
            data, file = {"entries": [{"entry": SCRIPT, "status": "passed"}]}, gather.TIMINGS
        (where / file).parent.mkdir(parents=True, exist_ok=True)
        (where / file).write_text(json.dumps(data))
        return ""

    def answer(self, argv, line):
        path = argv[2]
        if path == "graphql":
            if "search(" in line:
                return {"data": {"search": {"issueCount": 1, "pageInfo": {"hasNextPage": False},
                                            "nodes": self.search if "is:pr is:open" in line
                                            else []}}}
            if "mergeCommit" in line:
                return {"data": {"f0": {"pullRequest": {"mergeCommit": {"oid": "f" * 40}}}}}
            return {"data": {"p0": {"pullRequest": {
                "title": "fix", "mergedAt": "2026-03-01T12:00:00Z",
                "files": {"totalCount": 1, "nodes": [{"path": CORE}]}}}}}
        m = re.search(r"/actions/runs/(\d+)(?:/attempts/(\d+))?(/jobs|/artifacts)?", path)
        if m:
            n, part = int(m.group(1)), m.group(3)
            if part == "/jobs":
                return [{"id": n * 10, "name": "run_scripts (3.12, alpha, imaging)",
                         "conclusion": "success", "failed": []}]
            if part:
                return [{"name": a, "expired": False, "created_at": self.at(n)}
                        for a in self.artifacts.get(n, [])]
            rows = self.runs.get(n)
            return rows and rows[int(m.group(2) or len(rows)) - 1]
        if path.endswith("/logs"):
            return ("2026-03-02T08:00:01.1Z Syncing repository: org/alpha_workspace\n"
                    "2026-03-02T08:00:01.1Z [command]/usr/bin/git log -1 --format=%H\n"
                    f"2026-03-02T08:00:01.1Z {'9' * 40}\n"
                    "2026-03-02T08:00:01.1Z Successfully installed numpkg-1.0 other-2\n")
        if "/workflows/5/runs" in path:
            return self.old if "status=success" in path else self.new
        if "/compare/" in path:
            if "/compare/" + "f" * 40 in path:
                return {"status": "ahead" if path.endswith("c" * 40) else "behind"}
            return {"status": "ahead", "total": len(self.commits), "commits": self.commits}
        if "/commits?" in path:
            return ["9" * 40]
        return None

    def at(self, n):
        rows = [r for r in [*self.old, *self.new, *self.runs.get(20, [])] if r["id"] == n]
        return rows[-1]["run_started_at"].replace(":00:00Z", ":40:00Z")


@pytest.fixture
def gh(monkeypatch):
    fake = Gh()
    monkeypatch.setattr(_sweep, "run_gh", fake)
    return fake


def heart(n=20, **more):
    return {"ts": NOW, "verdict": "red", "vantage": "published feed", "reasons_detail": [
        {"id": "validation_failed:integrate", "key": "validation_failed", "severity": "red",
         "text": "release validation FAILED (stage integrate)", "repo": "", "workflow": "",
         "run_url": f"https://github.com/org/hub/actions/runs/{n}", "wheel_version": "",
         "evidence_ts": "", "failure_signature": ""}], **more}


def collect(doc=None, now=NOW, **more):
    return gather.gather(doc or heart(), now, CFG, hmap=HMAP, **more)


def by_id(ev, n):
    return [r for r in ev["runs"] if str(r["run_id"]) == str(n)]


def test_gather_reads_the_runs_the_window_and_the_failures(gh, tmp_path):
    ev, _ = collect(mind=tmp_path)
    assert ev["unread"] == []
    assert [(str(r["run_id"]), r["role"]) for r in ev["runs"]] == [
        ("20", "failing"), ("10", "last_passing"), ("30", "newer"), ("40", "newer")]
    (red,) = by_id(ev, 20)
    assert red["commit_shas"][LIB] == "b" * 40 and red["environment"]["numpkg"] == "1.0"
    assert red["checks"] == {f"alpha:{SCRIPT}": "failed"}
    assert by_id(ev, 40)[0]["checks"] == {f"alpha:{SCRIPT}": "passed"}
    assert ev["failures"][0]["error"] == TRACE[-1]
    row = ev["windows"][0]["repos"][LIB]
    assert row["prs"] == [1] and [c[2] for c in row["commits_without_pr"]] == ["direct push"]
    assert ev["pull_requests"][0]["files"] == [CORE]
    # The newest pass has this check, so what Heart cites is out of date.
    assert one(ev)["class"] == "stale_evidence"
    assert not any(re.search(r"(-X|--method|workflow run|rerun|dispatch)", c) for c in gh.calls)


def test_the_last_pass_is_older_than_the_failure_and_of_the_repository_itself(gh, tmp_path):
    collect(mind=tmp_path)
    (asked,) = [c for c in gh.calls if "status=success" in c]
    assert "branch=main" in asked and "created=%3C2026-03-02T08%3A00%3A00Z" in asked
    assert 'event!="pull_request"' in asked and 'full_name=="org/hub"' in asked
    gh.old = [api_run(11, "2026-03-02T09:00:00Z", "success")]  # the filter was not obeyed
    ev, _ = collect(mind=tmp_path)
    assert not by_id(ev, 11) and ev["windows"] == []


def test_each_attempt_of_a_re_run_is_its_own_row(gh, tmp_path):
    gh.new = []
    gh.runs[20] = [api_run(20, "2026-03-02T08:00:00Z"), api_run(
        20, "2026-03-02T08:00:00Z", "success", 2, run_started_at="2026-03-02T12:00:00Z",
        updated_at="2026-03-02T12:50:00Z")]
    first, second = by_id(collect(mind=tmp_path)[0], 20)
    assert (first["created_at"], second["created_at"]) == ("2026-03-02T08:00:00Z",
                                                           "2026-03-02T12:00:00Z")
    # The artifacts were made in the second attempt, so the first does not own them.
    assert first["wheel_version"] == "" and second["wheel_version"] == "1.0.dev20"
    gh.at = lambda n: "2026-03-02T08:40:00Z"  # and now in the first
    first, second = by_id(collect(mind=tmp_path)[0], 20)
    assert first["wheel_version"] == "1.0.dev20" and second["wheel_version"] == ""


def test_nothing_later_than_the_reading_is_used(gh, tmp_path):
    gh.search = [{"number": 9, "title": "later", "createdAt": "2026-03-05T00:00:00Z",
                  "repository": {"name": LIB}}]
    ev, known = collect(now="2026-03-02T11:00:00Z", mind=tmp_path)
    assert not by_id(ev, 40) and by_id(ev, 30) and known["pull_requests"] == []


def test_a_run_has_a_fix_only_when_its_commit_descends_from_it(gh, tmp_path):
    (rec,) = inc.observe([], inc.read(world(), NOW))["records"]
    rec["fixes"] = [{"repo": LIB, "number": 77, "merged_at": "2026-03-02T09:00:00Z"}]
    ev, _ = collect(mind=tmp_path, records=[rec])
    assert by_id(ev, 40)[0]["contains_fixes"] == [f"{LIB}#77"]
    assert by_id(ev, 10)[0]["contains_fixes"] == []  # it is older than the fix
    gh.broken = {"/compare/f{40}": (1, "", "HTTP 404")}
    ev, _ = collect(mind=tmp_path, records=[rec])
    assert all(r["contains_fixes"] == [] for r in ev["runs"])


@pytest.mark.parametrize("pattern", [
    ".", r"/actions/runs/20 ", "status=success", "/artifacts", "/jobs", "/logs", "run download",
    "/compare/", r"p0: ", "search", "workflows/5"])
@pytest.mark.parametrize("answer", [
    (1, "", "HTTP 403: API rate limit exceeded"), subprocess.TimeoutExpired("gh", 60),
    OSError("no gh"), UnicodeDecodeError("utf-8", b"", 0, 1, "x"), (0, "not json", ""),
    (0, "[1]", ""), (0, '{"id": "x"}', "")], ids=lambda a: type(a).__name__ + str(a)[:12])
def test_a_part_that_fails_is_unread_and_never_a_cause(gh, tmp_path, pattern, answer):
    gh.new, gh.broken = [], {pattern: answer}
    ev, known = collect(mind=tmp_path)
    assert by_id(ev, 20), "a cited run is always described"
    for d in diag.diagnose(ev, known):
        assert d["status"] == "unknown"
    if answer[0] if isinstance(answer, tuple) else True:
        assert ev["unread"] and all(u["why"] for u in ev["unread"])


def test_the_number_of_calls_and_the_time_are_bounded(gh, tmp_path, monkeypatch):
    monkeypatch.setattr(gather, "MAX_CALLS", 6)
    ev, _ = collect(mind=tmp_path)
    assert len(gh.calls) == ev["calls"] == 6
    assert any("limit of 6 calls" in u["why"] for u in ev["unread"])
    gh.calls.clear()
    ticks = iter([0, *[gather.DEADLINE_S + 1] * 500])
    ev, _ = collect(mind=tmp_path, clock=lambda: next(ticks))
    assert gh.calls == [] and any("seconds" in u["why"] for u in ev["unread"])


def test_only_runs_of_the_organisation_are_read_and_every_cited_one_is_listed(gh, tmp_path):
    doc = heart()
    row = doc["reasons_detail"][0]
    doc["reasons_detail"] += [
        {**row, "id": "x", "run_url": "https://github.com/other/hub/actions/runs/99"},
        {**row, "id": "y", "run_url": "https://evil.invalid/org/hub/actions/runs/98"},
        *({**row, "id": f"z{n}", "run_url": row["run_url"].replace("20", str(n))}
          for n in range(50, 55))]
    ev, _ = collect(doc, mind=tmp_path)
    assert not any(re.search(r"/9[89]\b", c) for c in gh.calls)
    assert all(by_id(ev, n) for n in (20, *range(50, 55)))
    assert sum("not in this organisation" in u["why"] for u in ev["unread"]) == 2


def test_a_finished_run_is_kept_and_a_broken_one_is_tried_three_times(gh, tmp_path):
    home, mind = tmp_path / "home", tmp_path / "mind"
    mind.mkdir()
    first, _ = collect(mind=mind, home=home)
    before = len([c for c in gh.calls if "run download" in c])
    again_, _ = collect(mind=mind, home=home)
    assert len([c for c in gh.calls if "run download" in c]) == before
    assert again_["runs"] == first["runs"]
    gh.broken, other = {"run download 20": (1, "", "HTTP 500")}, tmp_path / "other"
    for _ in range(5):
        ev, _ = collect(mind=mind, home=other)
        assert any(u["run"] == "20" for u in ev["unread"])
    tried = len([c for c in gh.calls if "run download 20 " in c and STAGE in c])
    assert tried == 1 + _sweep.DOWNLOAD_TRIES


def test_the_minds_prompts_are_read_as_possible_repairs(gh, tmp_path):
    gh.new = []
    (tmp_path / "draft").mkdir()
    (tmp_path / "draft" / "fix.md").write_text(f"# Fix it\nIssued: 2026-03-02\n\n{SCRIPT}\n")
    (tmp_path / "draft" / "other.md").write_text("# Other\n")
    d = one(*collect(mind=tmp_path))
    assert [(r["name"], r["match"]) for r in d["repairs"]] == [("draft/fix.md", "known")]
    assert d["fields"]["tasks"] == ["draft/fix.md"]


# --- the command and the module ------------------------------

def _tree(root):
    return {p: p.read_bytes() for p in Path(root).rglob("*") if p.is_file()}


def test_the_command_reads_a_saved_reading_offline_and_writes_nothing(gh, tmp_path, capsys):
    mind = tmp_path / "mind"
    (mind / inc.DIR).mkdir(parents=True)
    saved = tmp_path / "reading.json"
    saved.write_text(json.dumps(load("hi18")))
    before = _tree(tmp_path)
    args = ["incidents", "--mind", str(mind), "--diagnose", "--reading", str(saved)]
    assert _batch.main(args) == 0
    text = capsys.readouterr().out
    assert "cause (probable)" in text and "nothing was written" in text
    assert _batch.main([*args, "--json"]) == 0
    printed = capsys.readouterr().out
    assert gh.calls == [] and _tree(tmp_path) == before
    saved.write_text(printed)  # what it prints is itself a reading
    assert _batch.main(args) == 0 and capsys.readouterr().out == text


def test_the_command_says_when_it_cannot_read(tmp_path, capsys, monkeypatch):
    (tmp_path / inc.DIR).mkdir(parents=True)
    base = ["incidents", "--mind", str(tmp_path), "--diagnose"]
    bad = tmp_path / "bad.json"
    for text in ("{", "[]", "{}"):
        bad.write_text(text)
        assert _batch.main([*base, "--reading", str(bad)]) == 2
    monkeypatch.setattr(gather, "live_reading", lambda: (None, "offline"))
    assert _batch.main(base) == 3
    with pytest.raises(SystemExit):
        _batch.main(["incidents", "--mind", str(tmp_path), "--reading", str(bad)])


def test_the_published_verdict_is_read_from_the_board(monkeypatch):
    import _green
    asked, body = [], [json.dumps(heart()).encode()]

    def urlopen(url, timeout):
        asked.append(url)
        if body[0] is None:
            raise OSError("no network")
        return contextlib.closing(io.BytesIO(body[0]))
    monkeypatch.setattr(gather.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(_green, "_hf", lambda: types.SimpleNamespace(
        feed_url=lambda: ("https://pages.invalid/hub/state.json", None)))
    assert gather.live_reading() == (heart(), "")
    assert asked == ["https://pages.invalid/hub/board.json"]
    for body[0] in (None, b"{", b"[]", b'{"status": "red"}'):
        doc, why = gather.live_reading()
        assert doc is None and "board.json" in why


def test_the_command_gathers_live_and_reports_what_was_unread(gh, tmp_path, capsys, monkeypatch):
    (tmp_path / inc.DIR).mkdir(parents=True)
    monkeypatch.setattr(gather, "live_reading", lambda: (heart(), ""))
    monkeypatch.setattr(_sweep, "config", lambda policy: CFG)
    monkeypatch.setattr(_sweep, "heart_map", lambda: HMAP)
    before = _tree(tmp_path)
    assert _batch.main(["incidents", "--mind", str(tmp_path), "--diagnose"]) == 0
    gh.broken = {"/logs": (1, "", "HTTP 500")}
    assert _batch.main(["incidents", "--mind", str(tmp_path), "--diagnose"]) == 1
    assert "unread: log of job" in capsys.readouterr().out
    assert _tree(tmp_path) == before


def test_the_diagnosis_is_pure_and_neither_half_knows_a_fixture():
    for name in ("_diagnose.py", "_diagnose_gather.py"):
        source = (BATCH / name).read_text(encoding="utf-8")
        assert not re.search(r"\bhi\d\d\b|expected\.json|later\.json|hints|pinned_answers|"
                             r"known_repairs\.json|heart-ack", source)
        used = {(a.name if isinstance(n, ast.Import) else n.module).split(".")[0]
                for n in ast.walk(ast.parse(source)) if isinstance(n, (ast.Import, ast.ImportFrom))
                for a in n.names}
        assert not used & {"subprocess", "socket", "os", "random", "requests"}
        if name == "_diagnose.py":  # `command` alone loads the other half
            assert not used & {"urllib", "time", "_sweep", "_green", "concurrent"}
            assert not re.search(r"\.now\(|utcnow|\.today\(|write_text|\bopen\(", source)
            pure = source.split("def command(")[0]
            assert "_diagnose_gather as" not in pure and "read_text" not in pure
