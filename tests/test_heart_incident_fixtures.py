"""The Heart incident fixtures are complete, consistent and do not leak.

`tests/fixtures/heart_incidents/<id>/` replays real Heart REDs: `evidence.json`
is what was known at the time, `later.json` what followed, `expected.json` the
answer. A diagnosis is tested by giving it the evidence alone, so the evidence
must hold everything that was knowable and nothing that was not. The README
beside the fixtures explains the fields and the classes.
"""

import json
import re
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent / "fixtures" / "heart_incidents"
IDS = sorted(p.name for p in ROOT.iterdir() if p.is_dir())
REQUIRED = {"hi02", "hi09", "hi12", "hi13", "hi15", "hi16", "hi17", "hi18"}
README = (ROOT / "README.md").read_text(encoding="utf-8")
CLASSES = {"stale_evidence", "local_checkout", "transient", "software_defect",
           "obsolete_validation", "release_integration", "human_only"}
# The fields Heart publishes for each entry of `reasons_detail`.
REASON_FIELDS = {"id", "key", "severity", "text", "repo", "workflow", "run_url",
                 "wheel_version", "evidence_ts", "failure_signature"}
STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)")
SOURCE = re.compile(r"https://|(?:hi\d\d/)?(?:evidence|later)\.json\b|judgement: \S|git diff ")
PRIVATE = {
    "email": r"[\w.+-]+@[\w-]+\.[a-z]{2,}",
    "token": r"\b(?:gh[pousr]_|github_pat_|sk-|pypi-|AKIA)\w{8,}|\bBearer \S+",
    "machine path": r"/home/|/mnt/|/Users/|/root/|/tmp/|/opt/|[A-Z]:\\\\",
}

each = pytest.mark.parametrize("iid", IDS)


def load(iid, name):
    return json.loads((ROOT / iid / name).read_text(encoding="utf-8"))


def when(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def strings(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from strings(value)
    elif isinstance(node, str):
        yield node


def window_prs(evidence, run_id=None):
    """The PRs in one failing run's window, or in any window."""
    return {(repo, n) for w in evidence["windows"] if run_id in (None, w["failing_run"])
            for repo, span in w["repos"].items() for n in span["prs"]}


def refs(prs):
    return {(p["repo"], p["number"]) for p in prs}


def test_the_eight_incidents_are_present():
    assert REQUIRED <= set(IDS)


@each
def test_evidence_is_complete(iid):
    ev = load(iid, "evidence.json")
    assert ev["id"] == iid
    assert when(ev["observed_at"])
    assert ev["vantage"]["source"] in {"published feed", "laptop"}
    assert ev["vantage"]["read_from"].startswith("https://")
    assert ev["reasons"]
    assert [d["text"] for d in ev["reasons_detail"]] == ev["reasons"]
    assert len({d["id"] for d in ev["reasons_detail"]}) == len(ev["reasons"])
    for detail in ev["reasons_detail"]:
        assert set(detail) == REASON_FIELDS

    runs = {r["run_id"]: r for r in ev["runs"]}
    assert len(runs) == len(ev["runs"])
    for run in runs.values():
        assert run["url"].endswith(f"/{run['run_id']}")
        assert when(run["created_at"]) <= when(run["completed_at"])
        assert run["conclusion"] == ("success" if "passing" in run["role"] else "failure")

    assert ev["failures"]
    assert len({f["id"] for f in ev["failures"]}) == len(ev["failures"])
    for failure in ev["failures"]:
        assert failure["project"] and failure["status"] and failure["error"]
        assert not failure["script"].startswith("/")
        assert len(failure["traceback_tail"]) <= 25
        assert all(runs[n]["conclusion"] == "failure" for n in failure["seen_in_runs"])
        assert failure["seen_in_runs"] or not runs


@each
def test_a_run_based_red_names_its_runs(iid):
    ev = load(iid, "evidence.json")
    roles = {r["role"] for r in ev["runs"]}
    if ev["runs"]:
        assert {"failing", "last_passing"} <= roles
        cited = {d["run_url"].rsplit("/", 1)[-1] for d in ev["reasons_detail"] if d["run_url"]}
        failing = {str(r["run_id"]) for r in ev["runs"] if r["role"] == "failing"}
        assert cited and cited <= failing
    else:
        assert ev["no_window"]


@each
def test_every_failing_run_has_a_full_pr_window(iid):
    """Both ends of the window are the runs' own SHAs, for every repository,
    and each PR number in it is described once."""
    ev = load(iid, "evidence.json")
    if not ev["windows"]:
        assert ev["no_window"] and not ev["pull_requests"]
        return
    runs = {r["run_id"]: r for r in ev["runs"]}
    assert {w["failing_run"] for w in ev["windows"]} == {
        n for n, r in runs.items() if r["role"] == "failing"}
    for window in ev["windows"]:
        old, new = runs[window["last_passing_run"]], runs[window["failing_run"]]
        assert old["role"] == "last_passing"
        assert when(old["created_at"]) < when(new["created_at"])
        assert {r: s["from"] for r, s in window["repos"].items()} == old["commit_shas"]
        assert {r: s["to"] for r, s in window["repos"].items()} == new["commit_shas"]
        for span in window["repos"].values():
            moved = span["from"] != span["to"]
            assert moved == bool(span["prs"] or span["commits_without_pr"])
    described = [(p["repo"], p["number"]) for p in ev["pull_requests"]]
    assert len(described) == len(set(described))
    assert set(described) == window_prs(ev)
    for pull in ev["pull_requests"]:
        assert pull["title"] and pull["files"] and when(pull["merged_at"])


@each
def test_evidence_does_not_reveal_the_answer(iid):
    ev, exp = load(iid, "evidence.json"), load(iid, "expected.json")
    observed = when(ev["observed_at"])
    late = [s for text in strings(ev) for s in STAMP.findall(text) if when(s) > observed]
    assert late == []

    fixes = set().union(*(refs(c["fix_prs"]) for c in exp["causes"]))
    seen = {(r["run_id"], r["attempt"]) for r in ev["runs"]}
    if (ROOT / iid / "later.json").exists():
        later = load(iid, "later.json")
        fixes |= refs(later["fixes"])
        assert not seen & {(r["run_id"], r["attempt"]) for r in later["runs"]}
        assert all(when(v["at"]) > observed for v in later["verdicts"])
        failing = [when(r["created_at"]) for r in ev["runs"] if r["role"] == "failing"]
        assert all(when(f["merged_at"]) > max(failing) for f in later["fixes"])
    assert not fixes & refs(ev["pull_requests"])
    text = "\n".join(strings(ev))
    for repo, number in fixes:
        assert f"{repo}#{number}" not in text and f"{repo}/pull/{number}" not in text
    assert not {"class", "cause", "causes", "owner", "culprit_prs", "fix_prs"} & set(strings(ev))


@each
def test_the_answer_is_complete_and_covers_every_failure_once(iid):
    ev, exp = load(iid, "evidence.json"), load(iid, "expected.json")
    assert exp["id"] == iid
    causes = exp["causes"]
    assert len({c["id"] for c in causes}) == len(causes)
    assert exp["class"] in {c["class"] for c in causes}
    assert {c["class"] for c in causes} <= CLASSES
    assert {c["incident"] for c in causes} == set(range(1, exp["incidents"] + 1))
    for cause in causes:
        assert cause["cause"] and cause["owner"] and cause["first_action"] and cause["covers"]
        assert cause["status"] in {"established", "probable", "unknown"}
    covered = sorted(f for c in causes for f in c["covers"])
    assert covered == sorted(f["id"] for f in ev["failures"])


@each
def test_culprit_prs_are_in_the_window_when_they_should_be(iid):
    ev, exp = load(iid, "evidence.json"), load(iid, "expected.json")
    inside = window_prs(ev)
    windowed = {w["failing_run"] for w in ev["windows"]}
    seen_in = {f["id"]: windowed & set(f["seen_in_runs"]) for f in ev["failures"]}
    for cause in exp["causes"]:
        culprits = refs(cause["culprit_prs"])
        if cause["culprit_in_window"]:
            assert culprits
            for failure in cause["covers"]:
                assert seen_in[failure]
                for run_id in seen_in[failure]:
                    assert culprits <= window_prs(ev, run_id)
        else:
            assert not culprits & inside
            assert cause["why_not_in_window"]


@each
def test_every_claim_has_a_source(iid):
    exp = load(iid, "expected.json")
    needed = {"class", "cause", "status", "owner", "first_action"}
    for cause in exp["causes"]:
        claims = needed | {k for k in ("culprit_prs", "culprit_other", "fix_prs",
                                       "why_not_in_window") if cause.get(k)}
        assert set(cause["sources"]) == claims, cause["id"]
    claims = {"class", "summary", "incidents"} | {
        k for k in ("why_incidents", "not_the_same_as", "unknowns") if exp.get(k)}
    assert set(exp["sources"]) == claims
    for sources in [exp["sources"], *(c["sources"] for c in exp["causes"])]:
        for claim, entries in sources.items():
            assert entries, claim
            assert all(SOURCE.match(e) for e in entries), (claim, entries)
    cited = [s for block in [exp, *exp["causes"]] for v in block["sources"].values() for s in v]
    cited += [r["source"] for r in exp.get("recovery", [])]
    if any(s.startswith("later.json") for s in cited):
        assert (ROOT / iid / "later.json").exists()


@each
def test_fixes_and_recovery_agree_with_what_happened_later(iid):
    exp = load(iid, "expected.json")
    path = ROOT / iid / "later.json"
    fixes = set().union(*(refs(c["fix_prs"]) for c in exp["causes"]))
    if not path.exists():
        assert not fixes and not exp.get("recovery")
        return
    later = load(iid, "later.json")
    assert later["id"] == iid
    assert refs(later["fixes"]) == fixes
    for run in later["runs"]:
        assert run["shows"] and when(run["started_at"]) <= when(run["completed_at"])
    merged = max((when(f["merged_at"]) for f in later["fixes"]), default=None)
    done = [when(r["completed_at"]) for r in later["runs"]
            if r["contains_fixes"] and r["conclusion"] == "success"]
    for step in exp["recovery"]:
        assert SOURCE.match(step["source"])
        if step["state"].startswith("fixed"):
            assert when(step["at"]) >= merged
        if step["state"].startswith("verified"):
            assert min(done) <= when(step["at"])
        if step["state"] == "fixed, awaiting validation":
            assert not any(end <= when(step["at"]) for end in done)


def test_one_sentence_can_hide_two_incidents():
    """hi17 and hi18 share a Heart sentence and id; what failed tells them apart."""
    def validation(iid):
        return next(d for d in load(iid, "evidence.json")["reasons_detail"]
                    if d["key"] == "validation_failed")

    first, second = validation("hi17"), validation("hi18")
    assert (first["text"], first["id"]) == (second["text"], second["id"])
    assert first["failure_signature"] != second["failure_signature"]


@each
def test_nothing_private_is_committed(iid):
    for path in sorted((ROOT / iid).iterdir()):
        text = path.read_text(encoding="utf-8")
        for name, pattern in PRIVATE.items():
            assert not re.search(pattern, text), (path.name, name)


def test_the_readme_explains_every_class_and_incident():
    assert set(re.findall(r"^\| [^|]+ \| `(\w+)` \|", README, re.M)) == CLASSES
    assert set(re.findall(r"^\| `(hi\d\d)` \|", README, re.M)) == set(IDS)


def test_the_fixtures_stay_small():
    assert sum(p.stat().st_size for p in ROOT.rglob("*") if p.is_file()) < 400_000
