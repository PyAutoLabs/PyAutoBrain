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
import itertools
import json
import re
import subprocess
import time
import types
import zipfile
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
    "hi09": [("cookbooks/search", "unknown", "software_defect", 1, 3),
             ("Zeus", "unknown", "software_defect", 1, 0),
             ("fit_imaging_sparse", "unknown", "obsolete_validation", 1, 3),
             ("fit_interferometer_sparse", "unknown", "obsolete_validation", 1, 3),
             ("imaging_and_interferometer", "unknown", "", 2, 4),
             ("pixelization/modeling", "unknown", "", 2, 4),
             ("strong_lensing", "unknown", "", 2, 4),
             ("weak/modeling", "unknown", "software_defect", 1, 5)],
    "hi12": [("lib_behind:", "established", "local_checkout", None, None)],
    "hi13": [("test_fit_status", "unknown", "", None, None)],
    "hi15": [("multi_analysis", "unknown", "software_defect", 1, 1),
             ("verify_install:", "unknown", "", 1, 1)],
    "hi16": [("ep_laplace", "unknown", "", 1, 5)],
    "hi17": [("jax_likelihood/rectangular.py", "unknown", "obsolete_validation", 1, 5),
             ("interferometer/jax_likelihood", "unknown", "obsolete_validation", 1, 5),
             ("pytrees", "unknown", "obsolete_validation", None, None)],
    "hi18": [("verify_install:", "unknown", "software_defect", 1, 0)],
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
        # Where a library refused on purpose, both sides are named.
        assert cause["owner"].replace("PyAutoHeart", "Heart") in d["owner"].replace(
            "PyAutoHeart", "Heart").split(" or ")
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
        assert "#" not in d["cause"]
        if d["status"] == "unknown":
            assert not d["cause"] and d["stage"] == "diagnosing" and "cause" not in d["fields"]


def test_no_input_makes_a_pr_probable_or_established():
    """A PR of every repository in the window that changed the script, the file and
    the function that raised, and all else that `probable` once asked for; also with
    the true culprits taken out."""
    worlds = [(load(iid), names(p for c in load(iid, "expected.json")["causes"]
                                for p in c["culprit_prs"])) for iid in IDS]
    worlds += [(world(pr(1, CORE), tail=tail, old={"numpkg": "1.0"}, new={"numpkg": "1.1"}), set())
               for tail in (TRACE, MISSING, TRACE[-1:])]
    seen = set()
    for (base, culprits), without, added in itertools.product(worlds, (0, 1), (0, 1)):
        paths = sorted({re.sub(r"^.*site-packages/", "", m) for f in base["failures"]
                        for x in f["traceback_tail"] for m in re.findall(r'File "([^"]+)"', x)}
                       | {f["script"].split("::")[0] for f in base["failures"]} - {""})
        checks = {c: "passed" for d in diag.diagnose(base) for c in d["checks"]}
        for repo in sorted({r for w in base.get("windows", []) for r in w["repos"]}):
            ev = json.loads(json.dumps(base))
            for w in ev["windows"]:
                next(r for r in ev["runs"]
                     if r["run_id"] == w["last_passing_run"])["checks"] = dict(checks)
                for name, row in w["repos"].items():
                    row["commits_without_pr"] = []
                    row["prs"] = [n for n in row["prs"]
                                  if not (without and f"{name}#{n}" in culprits)]
                if repo in w["repos"]:
                    w["repos"][repo]["prs"].append(99999)
            ev["pull_requests"].append({
                "repo": repo, "number": 99999, "title": "x", "files": paths, "status": "probable",
                "added": paths if added else [], "merged_at": "2026-01-01T00:00:00Z",
                "functions": {p: ["solve"] for p in paths}})
            for d in diag.diagnose(ev):
                seen.add(d["status"])
                assert "#" not in d["cause"] + str(d["fields"].get("cause", ""))
                assert all(s["clue"] != diag.MISSING for s in d["suspects"] if s["kind"] == "pr")
                if d["status"] == "probable":
                    assert re.match(r"\w+ \S+ -> \S+: the error says", d["cause"])
                if d["status"] == "established":
                    assert d["class"] in ("transient", "stale_evidence", "local_checkout")
    assert "unknown" in seen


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
CHECK = f"alpha:{SCRIPT}"
TRACE = ["Traceback (most recent call last):",
         f'  File "{SCRIPT}", line 9, in <module>', "    fit()",
         '  File "site-packages/alpha/api.py", line 40, in fit', "    return solve()",
         f'  File "site-packages/{CORE}", line 7, in solve', "    return inv(x)",
         "ValueError: the matrix is singular"]


def pr(n, *files, repo=LIB, merged="2026-03-01T12:00:00Z", title="a change", **more):
    return {"repo": repo, "number": n, "title": title, "merged_at": merged,
            "files": list(files), **more}


def hit(n, *files, **more):
    """A PR that changed the file that raises."""
    return pr(n, CORE, *files, **more)


def attempt(n, start, result="failure", **more):
    return {"run_id": n, "url": f"https://ci.invalid/runs/{n}", "repo": "hub",
            "workflow": "Integrate", "conclusion": result, "created_at": start,
            "completed_at": start.replace("T0", "T1"), "checks": {},
            "environment": {"same": "1"}, "commits_complete": True,
            "commit_shas": {LIB: "b" * 40}, "shas_inferred": [], "contains_fixes": [], **more}


def world(*prs, tail=TRACE, error="", scripts=(SCRIPT,), loose=(), runs=(), old=None, new=None,
          **more):
    """Evidence of one failing run (20) after one passing run (10)."""
    repos: dict = {LIB: {"prs": [], "commits_without_pr": list(loose)}}
    for p in prs:
        row = repos.setdefault(p["repo"], {"prs": [], "commits_without_pr": []})
        row["prs"].append(p["number"])
    red = attempt(20, "2026-03-02T08:00:00Z", environment=new or {"same": "1"},
                  checks={f"alpha:{s}": "failed" for s in scripts})
    return {"observed_at": "2026-03-02T21:00:00Z", "verdict": "red", "vantage": "the laptop",
            "projects": {"alpha": SPACE}, "heart_repo": "hub",
            "reasons_detail": [{"id": "validation_failed:integrate", "key": "validation_failed",
                                "severity": "red", "text": "release validation FAILED",
                                "run_url": red["url"]}],
            "failures": [{"project": "alpha", "script": s, "status": "failed",
                          "error": error or tail[-1], "traceback_tail": list(tail),
                          "seen_in_runs": [20]} for s in scripts],
            "runs": [red, attempt(10, "2026-03-01T08:00:00Z", "success",
                                  environment=old or {"same": "1"}, commit_shas={LIB: "a" * 40},
                                  checks={f"alpha:{s}": "passed" for s in scripts}), *runs],
            "windows": [{"failing_run": 20, "last_passing_run": 10, "repos": repos}],
            "pull_requests": list(prs), "unread": [], **more}


def one(ev, known=None):
    (d,) = diag.diagnose(ev, known)
    return d


def ranks(d):
    return {s["suspect"].split()[0]: (s["rank"], s["tied"]) for s in d["suspects"]}


def test_a_pr_is_a_ranked_suspect_and_no_more():
    d = one(world(hit(1), pr(2, "alpha/api.py"), pr(3, "alpha/other.py")))
    assert (d["status"], d["cause"], d["proof"], d["stage"]) == ("unknown", "", [], "diagnosing")
    assert ranks(d) == {"PyAlpha#1": (1, 0), "PyAlpha#2": (2, 0), "PyAlpha#3": (3, 0)}
    assert d["suspects"][0]["why"] == f"changed the file where the error was raised ({CORE})"
    assert (d["class"], d["class_status"], d["owner"]) == ("software_defect", "guess", LIB)
    assert "cause" not in d["fields"]


def test_a_script_added_since_the_last_pass_points_to_the_pr_that_added_it():
    d = one(world(hit(1), pr(2, SCRIPT, repo=SPACE, added=[SCRIPT])))
    assert ranks(d)[f"{SPACE}#2"] == (1, 0) and d["suspects"][0]["why"] == f"added {SCRIPT}"
    assert f"{SPACE}#2 added it" in d["notes"][0] and "not passed before" in d["first_action"]


def test_a_script_the_last_pass_did_not_run_is_not_said_to_be_added():
    """It was switched on again or renamed; the PR that changed it did not add it."""
    ev = world(hit(1), pr(2, SCRIPT, repo=SPACE))
    ev["runs"][1]["checks"] = {CHECK: "absent"}
    d = one(ev)
    assert "may be re-enabled, renamed" in d["notes"][0]
    text = diag.render([d], ev)
    assert not any(x in text for x in ("added it ", "#2: added", "not passed before", "is new"))
    assert {s["clue"] for s in d["suspects"]} == {diag.CHANGED}


def package(*prs, **more):
    return world(*prs, **{"tail": MISSING, "old": {"numpkg": "1.0"}, "new": {"numpkg": "1.1"},
                          **more})


@pytest.mark.parametrize("said", [None, "absent", "skipped", "failed"])
def test_no_package_is_probable_unless_the_check_passed_in_the_last_passing_run(said):
    ev = package()
    assert one(ev)["status"] == "probable"
    ev["runs"][1]["checks"] = {CHECK: said} if said else {}
    assert one(ev)["status"] == "unknown"


def test_a_library_that_refuses_on_purpose_leaves_the_class_open_and_names_both_sides():
    d = one(world(hit(1), tail=[*TRACE[:-2], "    raise ValueError(x)", TRACE[-1]]))
    assert (d["class"], d["owner"]) == ("", f"{LIB} or {SPACE}")


def test_a_doc_only_pr_in_the_right_repository_is_last_and_never_blamed():
    d = one(world(pr(1, "docs/solver.rst", "README.md", "test_alpha/core/test_solver.py")))
    assert d["status"] == "unknown"
    assert d["suspects"][0]["clue"] == diag.UNLIKELY and "no code" in d["suspects"][0]["why"]


def test_a_widely_used_file_on_the_traceback_is_not_direct_evidence():
    d = one(world(pr(1, "alpha/api.py")))
    assert d["status"] == "unknown" and d["suspects"][0]["clue"] == diag.ON_PATH


def test_two_prs_that_changed_the_raising_file_tie():
    d = one(world(hit(1), hit(2, "alpha/x.py"), pr(3, "alpha/y.py")))
    assert d["status"] == "unknown" and not d["cause"]
    assert ranks(d) == {"PyAlpha#1": (1, 1), "PyAlpha#2": (1, 1), "PyAlpha#3": (3, 0)}
    assert "  suspect 1=: PyAlpha#1: " in diag.render([d], {})


def test_the_number_of_weak_clues_never_adds_up_to_a_strong_one():
    busy = pr(1, *[f"alpha/imaging/likelihood_{i}.py" for i in range(60)], "alpha/api.py")
    d = one(world(busy, hit(2)))
    assert ranks(d) == {"PyAlpha#2": (1, 0), "PyAlpha#1": (2, 0)}


def test_a_name_shared_with_the_script_is_no_clue():
    d = one(world(pr(1, "alpha/other.py"), pr(2, "alpha/likelihood.py"), tail=["ValueError: x"]))
    assert d["status"] == "unknown" and ranks(d) == {"PyAlpha#1": (1, 1), "PyAlpha#2": (1, 1)}


def test_a_package_change_the_error_does_not_point_to_is_not_blamed():
    d = one(world(old={"numpkg": "1.0", "same": "1"}, new={"numpkg": "1.1", "same": "1"}))
    assert d["status"] == "unknown"
    assert [s["suspect"] for s in d["suspects"]] == ["numpkg 1.0 -> 1.1"]


MISSING = [*TRACE[:3], "AttributeError: module 'numpkg.tree' has no attribute 'thing'"]


def test_a_package_whose_own_name_is_gone_is_probable_and_never_more():
    d = one(package(pr(1, "alpha/x.py")))
    assert d["status"] == "probable" and d["cause"].startswith("numpkg 1.0 -> 1.1: ")
    assert d["stage"] == "diagnosing" and d["fields"]["cause"]["status"] == "probable"
    # The same version on both sides explains nothing.
    assert one(package(pr(1, "alpha/x.py"), new={"numpkg": "1.0"}))["status"] == "unknown"


BOTH = {"numpkg": "1.1", "wrap": "2.1"}


@pytest.mark.parametrize("folders, new, status", [
    (["wrap"], BOTH, "unknown"),
    (["wrap", "numpkg"], BOTH, "unknown"),                       # only passed through
    (["wrap", "alpha"], BOTH, "unknown"),
    (["skwrap"], BOTH, "unknown"),                               # not named like its package
    (["wrap"], {"numpkg": "1.1", "wrap": "2.0"}, "probable"),    # it did not change
    (["wrap"], {**BOTH, "wrap": "2.0", "extra": "1"}, "unknown"),  # one was added
    (["wrap"], {"numpkg": "1.1"}, "unknown"),                    # one was removed
    (["numpkg"], BOTH, "probable"),
    (["alpha", "numpkg"], BOTH, "probable"),
    ([], BOTH, "probable"),                                      # raised in the script
    (None, BOTH, "unknown"),                                     # no traceback at all
    (None, {"numpkg": "1.1", "wrap": "2.0"}, "probable")])
def test_a_probable_package_accounts_for_every_step_when_others_changed(folders, new, status):
    steps = [x for folder in folders or [] for x in (
        f'  File "site-packages/{folder}/core.py", line 3, in use', "    numpkg.tree.thing")]
    d = one(package(tail=[*(MISSING[:3] if folders is not None else []), *steps, MISSING[-1]],
                    old={"numpkg": "1.0", "wrap": "2.0"}, new=new))
    assert d["status"] == status


def test_a_traceback_that_was_cut_accounts_for_nothing_when_others_changed():
    inside = ['  File "site-packages/numpkg/core.py", line 3, in use', "    numpkg.tree.thing"]
    for new, status in ((BOTH, "unknown"), ({**BOTH, "wrap": "2.0"}, "probable")):
        ev = package(tail=[*MISSING[1:3], *inside, MISSING[-1]],
                     old={"numpkg": "1.0", "wrap": "2.0"}, new=new)
        assert one(ev)["status"] == status


def test_a_circular_import_is_not_a_missing_symbol():
    error = ("AttributeError: partially initialized module 'numpkg' has no attribute 'thing' "
             "(most likely due to a circular import)")
    assert one(package(tail=[*MISSING[:3], error]))["status"] == "unknown"


def test_an_empty_window_gives_no_suspect_and_no_cause():
    d = one(world())
    assert (d["status"], d["suspects"], d["stage"]) == ("unknown", [], "diagnosing")
    ev = world()
    ev["windows"] = []
    assert any("no passing run to compare" in n for n in one(ev)["notes"])


def test_a_rival_or_a_part_that_was_not_read_stops_a_probable():
    direct = package(pr(1, "a.py", repo=SPACE))
    direct["windows"][0]["repos"][SPACE]["commits_without_pr"] = [["abc", "", "direct push"]]
    for ev in (direct, package(pr(2)), package(pr(1, "alpha/x.py", files_cut=True)),
               package(pr(1, SCRIPT, repo=SPACE)),
               package(unread=[{"part": "changes", "why": "timed out", "run": "20"}])):
        d = one(ev)
        assert d["status"] == "unknown" and not d["cause"]
        assert any("is not called probable: " in n for n in d["notes"])
    assert one(package(pr(1, SCRIPT, repo="other_workspace")))["status"] == "probable"


def test_a_pr_whose_files_are_not_all_known_is_not_called_harmless():
    d = one(world(pr(1, "README.md", files_cut=True), pr(2)))
    assert {s["why"] for s in d["suspects"]} == {"its files could not all be read"}
    assert "the files of 2 could not all be read" in diag.render([d], {})


def test_a_pr_merged_after_a_run_that_already_failed_is_ruled_out():
    late = hit(1, merged="2026-03-02T20:00:00Z")
    d = one(world(late, pr(2, "alpha/x.py")))
    assert d["status"] == "unknown" and ranks(d) == {"PyAlpha#2": (1, 0), "PyAlpha#1": (2, 0)}


def test_a_package_that_explains_some_of_the_failures_is_not_the_cause_of_all():
    ev = package(scripts=(SCRIPT, "scripts/imaging/other.py"))
    assert one(ev)["status"] == "probable"
    ev["failures"][1]["traceback_tail"] = MISSING[:3]
    ev["failures"][1]["error"] = "AttributeError: module 'other.tree' has no attribute 'thing'"
    assert {d["status"] for d in diag.diagnose(ev)} != {"probable"}


def test_two_versions_that_both_fail_are_not_one_cause():
    ev = package()
    ev["failures"][0]["seen_in_runs"] = [20, 21]
    ev["runs"].append(attempt(21, "2026-03-02T09:00:00Z", environment={"numpkg": "1.2"},
                              checks={CHECK: "failed"}))
    ev["windows"].append({**ev["windows"][0], "failing_run": 21})
    d = one(ev)
    assert d["status"] == "unknown" and "does not explain" in d["notes"][0]


def test_an_error_raised_in_the_script_does_not_convict_the_pr_that_changed_it():
    tail = [*TRACE[:3], "AssertionError: 1.0 is not 1.1"]
    d = one(world(pr(1, SCRIPT, repo=SPACE), pr(2, "alpha/x.py"), tail=tail))
    assert d["status"] == "unknown" and d["suspects"][0]["clue"] == diag.CHANGED
    assert (d["class"], d["owner"]) == ("obsolete_validation", SPACE)
    assert d["question"].startswith("Is the new behaviour intended?")


# --- what may be established ------------------------------

def again(**more):
    """Run 20 re-run: the same commit, and this time it passed."""
    return attempt(20, "2026-03-02T09:30:00Z", "success", **{
        "created_at": "2026-03-02T18:30:00Z", "completed_at": "2026-03-02T19:00:00Z",
        "checks": {f"alpha:{SCRIPT}": "passed"}, **more})


def test_one_commit_that_fails_and_passes_proves_a_transient_and_not_its_cause():
    d = one(world(hit(1), runs=[again()]))
    assert (d["status"], d["class"], d["class_status"]) == ("established", "transient",
                                                            "established")
    assert "at the same commits with the same packages" in d["proof"][0]
    assert d["stage"] == "diagnosing" and "cause" not in d["fields"]


@pytest.mark.parametrize("change", [
    {"environment": {"same": "2"}}, {"environment": {}}, {"environment_from": "another job"},
    {"commits_complete": False}, {"checks": {}}, {"checks": {CHECK: "skipped"}},
    {"commit_shas": {LIB: "c" * 40}}, {"workflow": "Another"},
    {"created_at": "2026-03-02T09:00:00Z"}])  # it started before the failure was over
def test_a_pass_that_differs_in_anything_proves_no_transient(change):
    assert one(world(runs=[again(**change)]))["class"] != "transient"


def test_a_pass_before_the_failure_or_a_failure_after_it_proves_no_transient():
    """An expired date passes, fails, and fails again on one commit."""
    early = attempt(15, "2026-03-02T05:00:00Z", "success", checks={CHECK: "passed"},
                    completed_at="2026-03-02T06:00:00Z")
    later = attempt(25, "2026-03-02T19:30:00Z", completed_at="2026-03-02T20:00:00Z")
    assert one(world(runs=[early]))["status"] == "unknown"
    assert one(world(runs=[early, {**later, "checks": {CHECK: "failed"}}]))["class"] != "transient"
    for checks in ({}, {CHECK: "failed"}):
        assert one(world(runs=[again(), {**later, "checks": checks}]))["class"] != "transient"


def test_a_package_whose_name_is_gone_beats_a_transient():
    d = one(world(runs=[again(environment={"numpkg": "1.1"})], tail=MISSING,
                  old={"numpkg": "1.0"}, new={"numpkg": "1.1"}))
    assert d["class"] != "transient"


def test_a_run_that_does_not_name_the_test_confirms_no_recovery():
    """Phase 3 is not told `passed` for a test the log does not name."""
    ev = world(hit(1))
    (rec,) = inc.observe([], inc.read(ev, NOW))["records"]
    for said, sure in (({}, False), ({CHECK: "passed"}, True)):
        run = newer(checks=said, contains_fixes=[])
        lacking = inc.missing_evidence(rec, inc.read({**ev, "runs": [run]}, NOW)["attempts"],
                                       NOW, None)
        assert bool(lacking) is not sure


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


# --- repairs, links and the output ------------------------------

def test_a_repair_is_known_only_when_it_names_the_failure_and_came_after_it():
    def item(n, **more):
        return {"repo": SPACE, "number": n, "title": "a title", "state": "open",
                "opened_at": "2026-03-02T12:00:00Z", "author_role": "bot", **more}
    known = {"pull_requests": [
        item(1, body=f"Fixes {SCRIPT}."), item(2, body="Seen in run 20."),
        item(3, files=[SCRIPT]), item(4, body="Touches likelihood.py"),  # one plain word
        item(5, body=f"About {SCRIPT}.", opened_at="2026-02-01T00:00:00Z"),
        item(6, body=f"Fixes {SCRIPT}.", merged_at="2026-03-01T00:00:00Z", state="merged"),
        item(7, body="Nothing to do with it, 2026")],
        "tasks": [{"path": "active/fix.md", "title": "Fix", "body": SCRIPT, "state": "active"}]}
    d = one(world(hit(1)), known)
    assert {r["name"].split("#")[-1]: r["match"] for r in d["repairs"]} == {
        "1": "known", "2": "known", "3": "possible", "5": "possible",
        "active/fix.md": "possible"}
    assert {r["author_role"] for r in d["repairs"]} == {"bot", "not known"}
    assert d["repairs"][0]["how"] == f"names {SCRIPT}"


def test_incidents_that_look_alike_are_linked_and_not_merged():
    ev = world(scripts=(SCRIPT, "scripts/imaging/other.py"))
    ev["failures"][1].update(error="KeyError: 'x'", traceback_tail=[*TRACE[:-1], "KeyError: 'x'"])
    a, b = diag.diagnose(ev)
    assert a["links"] == [{"incident": b["incident"], "why": "raised in the same function"}]
    assert b["links"][0]["incident"] == a["incident"]
    ev = package(scripts=(SCRIPT, "scripts/imaging/other.py"))
    ev["failures"][1]["error"] = "ImportError: cannot import name 'f' from 'numpkg'"
    ev["failures"][1]["traceback_tail"] = [*TRACE[:3], ev["failures"][1]["error"]]
    a, b = diag.diagnose(ev)
    assert a["links"] == [{"incident": b["incident"], "why": "the same probable cause"}]


def test_the_fields_fit_the_incident_record():
    ev = package()
    d = one(ev)
    (rec,) = inc.observe([], inc.read(ev, ev["observed_at"]))["records"]
    moved = inc.move(rec, d["stage"], ev["observed_at"], d["first_action"], **d["fields"])
    assert moved["stage"] == "diagnosing" and moved["cause"]["status"] == "probable"
    assert moved["owner"] == SPACE


def test_an_unknown_cause_is_printed_so_that_a_person_can_act():
    ev = world(pr(1, "alpha/x.py"), pr(2, "alpha/y.py"), pr(3, "scripts/a.py", repo=SPACE),
               old={"numpkg": "1.0"}, new={"numpkg": "1.1"})
    text = diag.render([one(ev)], ev)
    assert f"  error: {TRACE[-1]}\n  run: https://ci.invalid/runs/20\n" in text
    assert ("  4 change(s) since the last pass; nothing in the error points to one "
            f"({LIB} #1, #2; {SPACE} #3; packages numpkg 1.0 -> 1.1)\n") in text
    assert "suspect 1" not in text
    ev = world(hit(1, title="solver"), pr(2, "alpha/y.py"))
    text = diag.render([one(ev)], ev)
    assert f"  suspect 1: {LIB}#1: changed the file where the error was raised ({CORE}) |" in text
    assert "  1 other change(s) since the last pass; nothing in the error points to one (" in text
    assert len(diag.render([one(world(error="E" * 200 + " x" * 500))], {}).splitlines()[4]) < 260


@pytest.mark.parametrize("failures, action", [
    ([{"project": "hub", "script": "", "check": "validation_failed", "status": "failed",
       "error": "failed: smoke / analyze at step Download", "traceback_tail": [],
       "seen_in_runs": [20]}], "Read the log of smoke / analyze at step Download: https://ci"),
    ([], "Read the log of the failed job: https://ci.invalid/runs/20")])
def test_a_failure_heart_only_names_leads_to_the_failed_job(failures, action):
    d = one(world(failures=failures))
    assert d["first_action"].startswith(action) and "Reproduce" not in diag.render([d], {})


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


def test_an_error_message_on_the_next_lines_is_joined():
    assert gather.last_error(["AssertionError: ", "Not equal to tolerance", "x: 1", "y: 2"]) == (
        "AssertionError: Not equal to tolerance; x: 1")


def test_an_exception_may_have_any_name():
    lines = [*TRACE[:-1], "alpha.gate.RestartRequired: restart the kernel", "Cleaning up"]
    assert gather.last_error(lines, "rc=1") == "alpha.gate.RestartRequired: restart the kernel"
    shown = gather._after_verdict(["Overall: FAIL (1)", *lines])
    assert shown[-1].endswith("restart the kernel")


def test_a_long_log_of_failures_is_read_once_over():
    lines = [x for i in range(3000) for x in (f"____ test_{i} ____", "E   ValueError: x")]
    lines += ["==== short ====", *(f"FAILED test_a.py::test_{i} - x" for i in range(3000))]
    began = time.process_time()
    assert len(gather.pytest_failures(lines, "alpha", "7")) == 3000
    assert time.process_time() - began < 5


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


SHARD = "smoke-timings-scripts-alpha-imaging"


def zipped(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items() if isinstance(files, dict) else files:
            z.writestr(name, data if isinstance(data, (str, bytes)) else json.dumps(data))
    return out.getvalue()


class Gh:
    """Answers `_sweep.run_gh`. `broken` maps a pattern to the answer it gets."""

    def __init__(self):
        self.calls, self.broken = [], {}
        self.runs = {20: [api_run(20, "2026-03-02T08:00:00Z")]}
        self.old = [api_run(10, "2026-03-01T08:00:00Z", "success")]
        self.new = [api_run(30, "2026-03-02T10:00:00Z", "failure"),
                    api_run(40, "2026-03-02T12:00:00Z", "success")]
        self.artifacts = {20: [STAGE, REPORT], 10: [STAGE, SHARD], 40: [STAGE, SHARD]}
        self.jobs = [("run_scripts (3.12, alpha, imaging)", "success")]
        self.files, self.sizes, self.totals, self.count = {}, {}, True, 1
        self.commits = [{"sha": "b" * 40, "parents": ["e" * 40], "at": "2026-03-01T12:00:00Z",
                         "said": "fix the solver (#1)"},
                        {"sha": "e" * 40, "parents": ["a" * 40], "at": "2026-03-01T11:00:00Z",
                         "said": "direct push"}]
        self.search, self.reverts, self.change = [], {"issueCount": 0, "nodes": []}, "MODIFIED"

    def __call__(self, argv, timeout=120, text=True):
        line = " ".join(argv)
        self.calls.append(line)
        for pattern, answer in self.broken.items():
            if re.search(pattern, line):
                if isinstance(answer, Exception):
                    raise answer
                return subprocess.CompletedProcess(argv, *answer)
        m = re.search(r"/artifacts/(\d+)/zip", line)
        if m:
            assert not text
            return subprocess.CompletedProcess(argv, 0, self.download(*divmod(int(m[1]), 1000)))
        out = self.answer(argv, line)
        if out is None:
            return subprocess.CompletedProcess(argv, 1, "", "HTTP 404")
        return subprocess.CompletedProcess(argv, 0, out if isinstance(out, str)
                                           else json.dumps(out), "")

    def download(self, n, i):
        name = self.artifacts[n][i]
        if (n, name) in self.files:
            return zipped(self.files[n, name])
        if name == STAGE:
            return zipped({gather.STAGE[1]: {"version": f"1.0.dev{n}", "commit_shas": {
                LIB: {10: "a", 40: "c"}.get(n, "b") * 40}}})
        if name == REPORT:
            return zipped({gather.REPORT[1]: {"failures": [{
                "project": "alpha", "file": f"/home/runner/work/hub/hub/{SCRIPT}",
                "directory": "scripts", "status": "failed", "error_message": "failed",
                "traceback": "\n".join(TRACE)}]}})
        return zipped({gather.TIMINGS: {"entries": [{"entry": SCRIPT, "status": "passed"}]}})

    def answer(self, argv, line):
        path = argv[2]
        if path == "graphql":
            if "mergeCommit{oid}}} r0" in line:
                return {"data": {"f0": {"pullRequest": {"mergeCommit": {"oid": "f" * 40}}},
                                 "r0": self.reverts}}
            if "search(" in line:
                return {"data": {"search": {"issueCount": 1, "pageInfo": {"hasNextPage": False},
                                            "nodes": self.search if "is:open" in line
                                            else []}}}
            return {"data": {"p0": {"pullRequest": {
                "title": "fix", "mergedAt": "2026-03-01T12:00:00Z",
                "files": {"totalCount": self.count, "nodes": [
                    {"path": CORE, "changeType": self.change}]}}}}}
        m = re.search(r"/actions/runs/(\d+)(?:/attempts/(\d+))?(/jobs|/artifacts)?", path)
        if m:
            n, part = int(m.group(1)), m.group(3)
            rows = [{"id": n * 10 + i, "name": j, "conclusion": c, "failed": ["Test"]}
                    for i, (j, c) in enumerate(self.jobs)] if part == "/jobs" else [
                {"id": n * 1000 + i, "name": a, "expired": False, "created_at": self.at(n),
                 "size_in_bytes": self.sizes.get(a, 10)}
                for i, a in enumerate(self.artifacts.get(n, []))]
            page = int(re.search(r"&page=(\d+)", path)[1]) if part else 1
            if part:
                return {"total": len(rows) if self.totals else None,
                        "rows": rows[100 * page - 100:100 * page]}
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


def test_a_failed_run_not_shown_to_have_a_fix_is_no_gap_in_the_evidence(gh, tmp_path):
    """`unread` stops every closing of the pass, and a failed run closes nothing."""
    (rec,) = inc.observe([], inc.read(world(), NOW))["records"]
    rec["fixes"] = [{"repo": LIB, "number": 77, "merged_at": "2026-03-02T09:00:00Z"}]
    gh.broken = {"/compare/f{40}[.]{3}b{40}": (1, "", "HTTP 404")}
    ev, _ = collect(mind=tmp_path, records=[rec])
    assert ev["unread"] == [] and by_id(ev, 40)[0]["contains_fixes"] == [f"{LIB}#77"]
    assert by_id(ev, 20)[0]["contains_fixes"] == []
    gh.broken = {"/compare/f{40}[.]{3}c{40}": (1, "", "HTTP 404")}       # the passing run's
    assert collect(mind=tmp_path, records=[rec])[0]["unread"]


def test_passing_runs_are_compared_before_failed_ones(gh, tmp_path, monkeypatch):
    """The calls are limited, and only a passing run can close an incident."""
    (rec,) = inc.observe([], inc.read(world(), NOW))["records"]
    rec["fixes"] = [{"repo": LIB, "number": 77, "merged_at": "2026-03-02T09:00:00Z"}]
    real, seen = gather._Reads.api, []
    monkeypatch.setattr(gather._Reads, "api", lambda self, part, path, *a, **k: (
        seen.append(path[-1]) if "/compare/f" in path else None) or real(self, part, path, *a, **k))
    collect(mind=tmp_path, records=[rec])
    assert "c" in seen and "b" in seen and seen.index("b") > max(
        i for i, x in enumerate(seen) if x == "c")


def test_a_failed_run_is_shown_to_have_a_fix_too(gh, tmp_path, monkeypatch):
    """Without that, no failure after a merge could show that the repair did not hold."""
    (rec,) = inc.observe([], inc.read(world(), NOW))["records"]
    rec["fixes"] = [{"repo": LIB, "number": 77, "merged_at": "2026-03-02T09:00:00Z"}]
    real = gather._Reads.api
    monkeypatch.setattr(gather._Reads, "api", lambda self, part, path, *a, **k: {
        "status": "ahead"} if "/compare/f" in path else real(self, part, path, *a, **k))
    ev, _ = collect(mind=tmp_path, records=[rec])
    red = [r for r in ev["runs"] if r["conclusion"] == "failure" and r["commit_shas"].get(LIB)
           and LIB not in r["shas_inferred"]]
    assert red and all(r["contains_fixes"] == [f"{LIB}#77"] for r in red)


def test_a_run_has_a_fix_only_when_its_commit_descends_from_it(gh, tmp_path):
    (rec,) = inc.observe([], inc.read(world(), NOW))["records"]
    rec["fixes"] = [{"repo": LIB, "number": 77, "merged_at": "2026-03-02T09:00:00Z"}]
    ev, _ = collect(mind=tmp_path, records=[rec])
    assert by_id(ev, 40)[0]["contains_fixes"] == [f"{LIB}#77"]
    assert by_id(ev, 10)[0]["contains_fixes"] == []  # it is older than the fix
    gh.reverts = {"issueCount": 1, "nodes": [{"bodyText": f"Reverts org/{LIB}#77"}]}
    ev, _ = collect(mind=tmp_path, records=[rec])
    assert all(r["contains_fixes"] == [] for r in ev["runs"])
    assert any("reverts it" in u["why"] for u in ev["unread"])
    # A search that failed or was answered in part does not show that nothing was reverted.
    for gh.reverts in (None, {}, {"issueCount": 0, "nodes": None}, {"issueCount": 2, "nodes": []}):
        ev, _ = collect(mind=tmp_path, records=[rec])
        assert all(r["contains_fixes"] == [] for r in ev["runs"])
        assert any(u["part"] == f"whether any run has {LIB}#77" for u in ev["unread"])
    gh.reverts = {"issueCount": 1, "nodes": [{"bodyText": f"Reverts org/{LIB}#770"}]}
    assert by_id(collect(mind=tmp_path, records=[rec])[0], 40)[0]["contains_fixes"]
    gh.broken = {"/compare/f{40}": (1, "", "HTTP 404")}
    ev, _ = collect(mind=tmp_path, records=[rec])
    assert all(r["contains_fixes"] == [] for r in ev["runs"])


@pytest.mark.parametrize("pattern", [
    ".", r"/actions/runs/20 ", "status=success", "/artifacts", "/jobs", "/logs", "/zip",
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


def test_a_pr_that_added_a_file_is_told_from_one_that_changed_it(gh, tmp_path):
    gh.new = []
    for gh.change, added in (("ADDED", [CORE]), ("MODIFIED", []), ("RENAMED", [])):
        (p,) = collect(mind=tmp_path)[0]["pull_requests"]
        assert (p["files"], p["added"], p["files_cut"]) == ([CORE], added, False)
    gh.count = 101
    assert collect(mind=tmp_path)[0]["pull_requests"][0]["files_cut"] is True


def test_a_list_without_a_total_costs_one_row_and_not_the_run(gh, tmp_path):
    gh.new, gh.totals = [], False
    ev, known = collect(mind=tmp_path)
    assert one(ev, known)["checks"] == [CHECK] and by_id(ev, 20)[0]["wheel_version"]
    assert [u["part"] for u in ev["unread"] if u["run"] == "20"] == [
        "artifacts of run 20", "jobs of run 20"]


def test_jobs_and_artifacts_are_read_to_the_last_page(gh, tmp_path, monkeypatch):
    many = [f"other-{i}" for i in range(230)]
    gh.new = []
    gh.artifacts[20] = [*many, STAGE, REPORT]
    assert one(collect(mind=tmp_path)[0])["checks"] == [CHECK]
    gh.artifacts[20] = many
    gh.jobs = [*((f"job {i}", "success") for i in range(130)), ("analyze", "failure")]
    ev, _ = collect(mind=tmp_path)
    assert ev["failures"][0]["error"] == "failed: analyze at step Test"
    monkeypatch.setattr(gather, "MAX_PAGES", 1)
    ev, _ = collect(mind=tmp_path)
    said = {u["why"] for u in ev["unread"]}
    assert {"100 of 131 listed", "100 of 230 listed",
            "nothing that was read says what failed"} <= said


def test_newer_runs_beyond_the_limit_are_noted(gh, tmp_path, monkeypatch):
    monkeypatch.setattr(gather, "MAX_NEWER", 2)
    ev, _ = collect(mind=tmp_path)
    assert {u["part"]: u["why"] for u in ev["unread"]}["runs newer than 20"].startswith("only")


def test_a_report_of_another_attempt_is_noted_and_not_dropped_in_silence(gh, tmp_path):
    gh.new, gh.at = [], lambda n: "2026-03-02T20:00:00Z"
    ev, _ = collect(mind=tmp_path)
    assert {u["part"]: u["why"] for u in ev["unread"]}[f"{REPORT} of run 20"] == (
        "it belongs to another attempt")


def test_a_smoke_run_that_tested_nothing_is_not_the_last_pass(gh, tmp_path):
    gh.new = []
    gh.old.append(api_run(12, "2026-03-01T20:00:00Z", "success"))
    gh.artifacts[12] = [gather.SHAS[0]]
    gh.files[12, gather.SHAS[0]] = {gather.SHAS[1]: {"swept": False, "full_sweep_run_id": "10"}}
    gh.runs[10] = gh.old[:1]
    ev, _ = collect(mind=tmp_path)
    assert ev["windows"][0]["last_passing_run"] == 10 and not by_id(ev, 12)
    gh.runs[10] = [api_run(10, "2026-03-01T08:00:00Z", "failure")]
    ev, _ = collect(mind=tmp_path)
    assert ev["windows"] == [] and any("tested nothing" in u["why"] for u in ev["unread"])


def test_a_newer_smoke_run_that_tested_nothing_is_not_a_pass(gh, tmp_path):
    """50 swept all, 60 and 70 found nothing to test and name 50."""
    shas = gather.SHAS[0]
    gh.new += [api_run(n, f"2026-03-02T{h}:00:00Z", "success") for n, h in (
        (50, 14), (60, 15), (70, 16))]
    gh.runs[50] = gh.new[2:3]
    gh.artifacts.update({50: [STAGE, SHARD], 60: [shas], 70: [shas]})
    for n in (60, 70):
        gh.files[n, shas] = {gather.SHAS[1]: {"swept": False, "full_sweep_run_id": "50"}}
    ev, _ = collect(mind=tmp_path)
    assert by_id(ev, 50)[0]["checks"] == {CHECK: "passed"} and ev["unread"] == []
    assert by_id(ev, 40) and not by_id(ev, 60) and not by_id(ev, 70)
    assert "run 50 of the same" in one(ev)["proof"][0]
    for bad in (api_run(50, "2026-03-02T14:00:00Z"),  # the full run failed
                api_run(50, "2026-03-02T14:00:00Z", "success", head_branch="other"),
                api_run(50, "2026-03-02T07:00:00Z", "success")):  # or is older than the failure
        gh.runs[50] = [bad]
        ev, _ = collect(mind=tmp_path)
        assert not any(r["conclusion"] == "success" for r in ev["runs"] if r["role"] == "newer")
        assert any(u["part"] == "a pass after run 20" for u in ev["unread"])
        assert one(ev)["status"] == "unknown"


def test_the_worst_result_of_several_python_versions_counts(gh, tmp_path):
    names = ["smoke-timings-3.12", "smoke-timings-3.13"]
    gh.artifacts[40] = [STAGE, *names]

    def said(*results):
        for name, x in zip(names, results):
            gh.files[40, name] = {gather.TIMINGS: x and {"entries": [
                {"entry": SCRIPT, "status": x}]}}
        return by_id(collect(mind=tmp_path)[0], 40)[0]["checks"].get(CHECK, "")
    assert [said("passed", "passed"), said("passed", "failed"), said("passed", "skipped"),
            said("passed", None), said("skipped", None)] == [
                "passed", "failed", "skipped", "", ""]


def test_a_hostile_archive_is_refused(gh, tmp_path, monkeypatch):
    gh.new = []

    def why():
        ev, _ = collect(mind=tmp_path)
        assert ev["runs"][0]["wheel_version"] == ""
        return next(u["why"] for u in ev["unread"] if u["part"] == f"{STAGE} of run 20")
    good = {gather.STAGE[1]: {"version": "1"}}
    gh.files[20, STAGE] = {**good, "../../evil.json": "{}"}
    assert "leaves its folder" in why()
    gh.files[20, STAGE] = {**good, "/etc/evil.json": "{}"}
    assert "leaves its folder" in why()
    with pytest.warns(UserWarning, match="Duplicate name"):
        gh.files[20, STAGE] = [(gather.STAGE[1], '{"version": "1"}')] * 2
        assert "one name" in why()
    monkeypatch.setattr(gather, "MAX_TEXT", 1_000_000)
    bomb = {gather.STAGE[1]: b" " * 50_000_000 + b"{}"}
    assert len(zipped(bomb)) < 100_000
    gh.files[20, STAGE] = bomb
    assert "over 1000000 bytes" in why()
    gh.files.clear()
    gh.sizes[STAGE] = gather.MAX_ZIP + 1
    gh.calls.clear()
    assert "archive is over" in why() and not any("/20000/zip" in c for c in gh.calls)
    assert not list(tmp_path.iterdir())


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
    saved.write_text(json.dumps(package()))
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
    saved.write_text(json.dumps({"ts": NOW, "verdict": "green", "reasons_detail": []}))
    assert _batch.main(args) == 0 and "Heart is GREEN" in capsys.readouterr().out


def test_the_command_says_when_it_cannot_read(tmp_path, capsys, monkeypatch):
    (tmp_path / inc.DIR).mkdir(parents=True)
    base = ["incidents", "--mind", str(tmp_path), "--diagnose"]
    bad = tmp_path / "bad.json"
    for text in ("{", "[]", "{}"):
        bad.write_text(text)
        assert _batch.main([*base, "--reading", str(bad)]) == 2
    monkeypatch.setattr(gather, "live", lambda mind, records: ({}, {}, "offline"))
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
    monkeypatch.setattr(gather, "gather", lambda doc, now, cfg, **more: (doc, {}))
    assert gather.live(None, []) == (heart(), {}, "")
    assert asked == ["https://pages.invalid/hub/board.json"]
    for body[0] in (None, b"{", b"[]", b'{"status": "red"}'):
        doc, _, why = gather.live(None, [])
        assert doc == {} and "board.json" in why


def test_the_command_gathers_live_and_reports_what_was_unread(gh, tmp_path, capsys, monkeypatch):
    (tmp_path / inc.DIR).mkdir(parents=True)
    import _green
    monkeypatch.setattr(_green, "_hf", lambda: types.SimpleNamespace(
        feed_url=lambda: ("https://pages.invalid/hub/state.json", None)))
    monkeypatch.setattr(gather.urllib.request, "urlopen", lambda url, timeout: contextlib.closing(
        io.BytesIO(json.dumps(heart()).encode())))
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


def test_a_merged_pull_request_brings_its_commit(gh):
    """The run that confirms a repair is told by the commit it must contain (#933)."""
    gh.search = [{"__typename": "PullRequest", "number": 7, "title": "Fix", "url": "u",
                  "createdAt": "2026-03-02T09:00:00Z", "repository": {"name": LIB},
                  "mergedAt": None, "mergeCommit": {"oid": "e" * 40}}]
    assert [p["merge_commit"] for p in collect()[1]["pull_requests"]] == ["e" * 40]
    assert any("mergeCommit{oid}" in line and "is:open" in line for line in gh.calls)
