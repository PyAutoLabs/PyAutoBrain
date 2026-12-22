"""The Heart incident fixtures are complete, consistent and do not leak.

`tests/fixtures/heart_incidents/<id>/` replays real Heart REDs: `evidence.json`
is what was known at the time, `later.json` what followed, `expected.json` the
answer. A diagnosis is tested by giving it the evidence alone, so the evidence
must not hold the answer. `known_repairs.json` lists repairs that were already
visible and `hints.json` holds notes chosen afterwards. The README beside the
fixtures explains the fields and the classes.

`pinned_answers.json` was written separately from the fix PRs, as a second
record: changing an answer means changing it in both places.
"""

import getpass
import hashlib
import json
import re
import socket
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent / "fixtures" / "heart_incidents"
IDS = sorted(p.name for p in ROOT.iterdir() if p.is_dir())
REQUIRED = {"hi02", "hi09", "hi12", "hi13", "hi15", "hi16", "hi17", "hi18"}
PINNED = json.loads((ROOT / "pinned_answers.json").read_text(encoding="utf-8"))
README = (ROOT / "README.md").read_text(encoding="utf-8")
CLASSES = {"stale_evidence", "local_checkout", "transient", "software_defect",
           "obsolete_validation", "release_integration", "human_only"}
# The fields Heart publishes for each entry of `reasons_detail`.
REASON_FIELDS = {"id", "key", "severity", "text", "repo", "workflow", "run_url",
                 "wheel_version", "evidence_ts", "failure_signature"}
STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)")
TIME_KEYS = re.compile(r"at|ts|\w+_at|\w+_ts|as_of")
SOURCE = re.compile(r"https://|(?:hi\d\d/)?(?:evidence|later|known_repairs)\.json\b"
                    r"|judgement: \S|git diff ")
BLAME = re.compile(r"\b(?:broken|broke|caused?|fixe[sd]|introduced|regress\w*|culprit|blame[ds]?"
                   r"|due to|because of|to blame)\b", re.I)
# The organisation, read from the data because code here may not name it.
ORG = json.loads((ROOT / "hi17" / "evidence.json").read_text(encoding="utf-8"))[
    "vantage"]["read_from"].split("/")[3]
PRIVATE = {
    "email": r"[\w.+-]+@[\w-]+\.[a-z]{2,}",
    "token": r"\b(?:gh[pousr]_|github_pat_|sk-|pypi-|AKIA)\w{8,}|\bBearer \S+",
    "machine path": r"/home/|/mnt/|/Users/|/root/|/tmp/|/opt/|[A-Z]:\\\\",
    "machine name": r"\b(?:DESKTOP|LAPTOP|WIN)-\w{5,}|\bfv-az\d+|\b[\w-]+\.(?:local|lan|internal)\b"
                    r"|\b\w+@[A-Za-z][\w-]*",
    # Only the organisation's own pages are cited, so any other owner is a person.
    "account": rf"github\.com/(?!repos/|{ORG}/)\w|api\.github\.com/repos/(?!{ORG}/)"
               r"|(?<![\w/.])@[A-Za-z][\w-]+",
}
SHARED_LOGINS = {"root", "runner", "user", "ubuntu", "build", "admin", "test"}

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


def names(prs):
    return sorted(f"{p['repo']}#{p['number']}" for p in prs)


def repairs(iid):
    """Fix PRs already open or merged when RED was read."""
    path = ROOT / iid / "known_repairs.json"
    return load(iid, "known_repairs.json")["pull_requests"] if path.exists() else []


def authored(evidence):
    """The evidence without its quoted PR titles, file lists and commit subjects."""
    kept = {k: v for k, v in evidence.items() if k != "pull_requests"}
    kept["windows"] = [{**w, "repos": {r: {**s, "commits_without_pr": []}
                                       for r, s in w["repos"].items()}}
                       for w in evidence["windows"]]
    return list(strings(kept))


def facts(evidence):
    """What failed, where it ran and what changed: a diagnosis rests on these."""
    runs = [{k: v for k, v in r.items() if k not in ("note", "environment_from")}
            for r in evidence["runs"]]
    return {"failures": sorted(evidence["failures"], key=lambda f: f["id"]),
            "runs": sorted(runs, key=lambda r: (r["run_id"], r["attempt"])),
            "windows": evidence["windows"]}


def sha256(node):
    return hashlib.sha256(json.dumps(node, sort_keys=True,
                                     ensure_ascii=False).encode()).hexdigest()


def phrases(text, size=6):
    words = re.findall(r"[\w#.]+", text.lower())
    return {" ".join(words[i:i + size]) for i in range(len(words) - size + 1)}


def times(node):
    """Every (key, value) whose key says it is a time."""
    if isinstance(node, dict):
        for key, value in node.items():
            if TIME_KEYS.fullmatch(key):
                yield key, value
            yield from times(value)
    elif isinstance(node, list):
        for value in node:
            yield from times(value)


def test_the_eight_incidents_are_present():
    assert REQUIRED <= set(IDS) == set(PINNED)


@each
def test_the_answer_matches_the_pinned_record(iid):
    ev, exp, pin = load(iid, "evidence.json"), load(iid, "expected.json"), PINNED[iid]
    assert (exp["class"], exp["incidents"]) == (pin["class"], pin["incidents"])
    assert [c["id"] for c in exp["causes"]] == [c["id"] for c in pin["causes"]]
    for cause, want in zip(exp["causes"], pin["causes"]):
        for key in ("class", "incident", "owner", "status", "first_action", "culprit_other"):
            assert cause.get(key) == want.get(key), (cause["id"], key)
        assert names(cause["culprit_prs"]) == sorted(want["culprits"])
        assert names(cause["fix_prs"]) == sorted(want["fixes"])
        if isinstance(want["covered"], int):
            assert len(cause["covers"]) == want["covered"]
        else:
            assert len(cause["covers"]) == len(want["covered"])
            for end in want["covered"]:
                assert sum(c.endswith(end) for c in cause["covers"]) == 1, end
    assert [f"{d['key']}:{d['repo']}" for d in ev["reasons_detail"]] == pin["reasons"]
    assert {n: p["state"] for p in repairs(iid) for n in names([p])} == pin["known_repairs"]


@each
def test_the_pr_window_matches_the_pinned_record(iid):
    ev, pin = load(iid, "evidence.json"), PINNED[iid]
    assert {str(w["failing_run"]): sum(len(s["prs"]) for s in w["repos"].values())
            for w in ev["windows"]} == {n: w["prs"] for n, w in pin["windows"].items()}
    rows = [[p[k] for k in ("repo", "number", "title", "merged_at", "files")]
            for p in ev["pull_requests"]]
    digest = hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()
    assert digest == pin["pull_requests_sha256"], "a PR's title, files or merge time changed"
    assert sha256(facts(ev)) == pin["facts_sha256"], "a failure, run or window changed"


@each
def test_installed_packages_are_compared_for_every_window(iid):
    """Every package that differs is listed, not only the one that mattered."""
    ev, pin = load(iid, "evidence.json"), PINNED[iid]
    if ev.get("no_environment"):
        assert not ev["windows"] and not any("environment" in r for r in ev["runs"])
        return
    runs = {r["run_id"]: r for r in ev["runs"]}
    packages = {frozenset(r["environment"]) for r in runs.values()}
    assert len(packages) == 1 and all(r["environment_from"] for r in runs.values())
    for window in ev["windows"]:
        old = runs[window["last_passing_run"]]["environment"]
        new = runs[window["failing_run"]]["environment"]
        changed = sorted(p for p in old if old[p] != new[p])
        assert changed == sorted(pin["windows"][str(window["failing_run"])]["packages_changed"])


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
        named = re.match(r"(\w+): ", detail["text"])
        assert detail["repo"] == (named[1] if named else "")
        if detail["repo"] and detail["run_url"]:
            assert f"/{detail['repo']}/actions/runs/" in detail["run_url"]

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
            assert span["prs"] == sorted(span["prs"])
    described = [(p["repo"], p["number"]) for p in ev["pull_requests"]]
    assert described == sorted(set(described)), "the order must not point at a PR"
    assert set(described) == window_prs(ev)
    for pull in ev["pull_requests"]:
        assert pull["title"] and pull["files"] and when(pull["merged_at"])


@each
def test_evidence_does_not_reveal_the_answer(iid):
    ev, exp = load(iid, "evidence.json"), load(iid, "expected.json")
    observed = when(ev["observed_at"])
    late = [s for text in strings(ev) for s in STAMP.findall(text) if when(s) > observed]
    assert late == []
    assert not {"class", "cause", "causes", "owner", "culprit_prs", "fix_prs",
                "source_notes"} & set(strings(ev))

    fixes = set().union(*(refs(c["fix_prs"]) for c in exp["causes"]))
    fix_prs = list(repairs(iid))
    if (ROOT / iid / "later.json").exists():
        later = load(iid, "later.json")
        fix_prs += later["fixes"]
        seen = {(r["run_id"], r["attempt"]) for r in ev["runs"]}
        assert not seen & {(r["run_id"], r["attempt"]) for r in later["runs"]}
        assert all(when(v["at"]) > observed for v in later["verdicts"])
    assert not fixes & refs(ev["pull_requests"])
    everything = "\n".join(strings(ev))
    for repo, number in fixes:
        assert f"{repo}#{number}" not in everything
        assert f"{repo}/pull/{number}" not in everything
    for fix in fix_prs:
        assert fix["title"] not in everything
        assert fix.get("merge_commit", "-" * 40)[:7] not in everything


@each
def test_our_own_words_in_the_evidence_do_not_name_a_cause(iid):
    ev, exp = load(iid, "evidence.json"), load(iid, "expected.json")
    said = authored(ev)
    text = "\n".join(said)
    for word in CLASSES | {c["id"] for c in exp["causes"]}:
        assert not re.search(rf"\b{word.replace('_', '[_ -]')}\b", text, re.I), word
    for pull in ev["pull_requests"]:
        assert f"{pull['repo']}#{pull['number']}" not in text
        assert f"{pull['repo']}/pull/{pull['number']}" not in text
        assert pull["title"] not in text
    answer = [exp["summary"], *(c[k] for c in exp["causes"] for k in ("cause", "first_action"))]
    if (ROOT / iid / "hints.json").exists():
        answer += strings(load(iid, "hints.json"))
    # An answer may quote an error message, so quoted words do not count.
    told = set().union(*(phrases(re.sub(r'"[^"]*"', " | ", a)) for a in answer))
    for sentence in said:
        assert not told & phrases(sentence), sentence
    notes = [r.get("note", "") for r in ev["runs"]] + [
        ev.get("no_window", ""), ev.get("no_environment", ""), *ev["other_checks"]]
    for note in notes:
        assert not BLAME.search(note), note


@each
def test_known_repairs_hold_only_what_was_visible(iid):
    """A fix is a known repair if it was open by `observed_at`, and one that had
    not merged by then is also in later.json."""
    observed = when(load(iid, "evidence.json")["observed_at"])
    known = repairs(iid)
    for pull in known:
        assert when(pull["opened_at"]) <= observed
        assert pull["state"] == ("merged" if "merged_at" in pull else "open")
        assert ("merged_at" in pull) == ("merge_commit" in pull)
        assert when(pull.get("merged_at", pull["opened_at"])) <= observed
    if (ROOT / iid / "later.json").exists():
        fixes = load(iid, "later.json")["fixes"]
        assert all(when(f["merged_at"]) > observed for f in fixes)
        assert {k for f in fixes if when(f["opened_at"]) <= observed for k in refs([f])} == refs(
            p for p in known if p["state"] == "open")


@each
def test_every_time_has_a_clock_and_a_zone(iid):
    for path in sorted((ROOT / iid).glob("*.json")):
        for key, value in times(json.loads(path.read_text(encoding="utf-8"))):
            if key == "evidence_ts" and not value:
                continue  # Heart publishes none for a checkout that is behind
            assert STAMP.fullmatch(value), (path.name, key, value)
    for window in load(iid, "evidence.json")["windows"]:
        for span in window["repos"].values():
            assert all(STAMP.fullmatch(c[1]) for c in span["commits_without_pr"])
    for text in authored(load(iid, "evidence.json")):
        assert text.startswith("https://") or not re.search(
            r"\b\d{4}-\d\d-\d\d\b(?!T\d)", text), text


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
    for name in ("later.json", "known_repairs.json"):
        if any(s.startswith(name) for s in cited):
            assert (ROOT / iid / name).exists()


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
    assert refs(later["fixes"]) | refs(repairs(iid)) == fixes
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
        for own in {getpass.getuser(), socket.gethostname()} - SHARED_LOGINS:
            # A short login such as "fit" is also an ordinary word here.
            if len(own) >= 5:
                assert not re.search(rf"\b{re.escape(own)}\b", text, re.I), path.name


def test_the_readme_agrees_with_the_pinned_record():
    label = {name.lower(): value for name, value in
             re.findall(r"^\| ([^|]+) \| `(\w+)` \|", README, re.M)}
    assert set(label.values()) == CLASSES
    rows = re.findall(r"^\| `(hi\d\d)` \| ([^|]+) \| ([^|]+) \| (\d+) \|", README, re.M)
    assert [r[0] for r in rows] == sorted(PINNED)
    for iid, seen, name, causes in rows:
        long_name = next(n for n in label if n.startswith(name.lower()))
        assert label[long_name] == PINNED[iid]["class"]
        assert int(causes) == len(PINNED[iid]["causes"])
        assert load(iid, "evidence.json")["observed_at"].startswith(seen.replace(" ", "T"))


def test_the_fixtures_stay_small():
    assert sum(p.stat().st_size for p in ROOT.rglob("*") if p.is_file()) < 400_000
