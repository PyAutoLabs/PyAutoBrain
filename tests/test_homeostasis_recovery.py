"""Did a merged fix work? (board/_homeostasis_recovery.py, PyAutoBrain#903)

A merge is never a recovery, evidence must include the fix, and one problem is
counted and credited once. Names are fakes; nothing reads GitHub.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import pytest

from _helpers import load_module

R = load_module("_homeostasis_recovery", "board/_homeostasis_recovery.py")
H = R.history

HOMES = {"demo_lib": "o/demo_lib", "demo_ws": "o/demo_ws", "tool": "o/tool"}
REFS = "refs:demo_ws:scripts/a.py:config/x.yaml"
CI = "ci:demo_lib:Docs Board"
SLOW = "slow:unit:demo_lib:test_demo/test_a.py"
SKIP = "no_run:demo_ws/graphical/ep.py"
MERGED = "2026-12-05T12:00:00Z"
TODAY = "2026-12-09T12:00:00Z"
NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


def obs(*keys, at="", basis=1, state="read", unknown=(), carried=()):
    return {"state": state, "why": "", "keys": sorted(keys),
            "basis": None if basis is None else {"rules": basis},
            "scope": {"repos": None, "unknown": [{"repo": r, "prefixes": [p]} for r, p in unknown]},
            "carried": sorted(map(H.mark, carried)), "observed_at": at, "source_at": at or None,
            "sha": None, "origin": "render"}


def days(source, **by_day):
    """d04=obs(...) is 4 December, read at 18:00 unless it says otherwise."""
    out = []
    for name, o in by_day.items():
        date = f"2026-12-{name[1:]}"
        out.append({"schema": 1, "date": date, "sources": {
            source: dict(o, source_at=o["source_at"] or f"{date}T18:00:00Z")}})
    return out


def record(key, source, prs="- library-pr: https://github.com/o/demo_lib/pull/1", own="", filed="2026-12-02"):
    return (f"Summary of the work.\n\n{own}\n{prs}\n\n## Original prompt\n\n# Maintenance: x\n\n"
            f"Filed: {filed}\nSource-key: {key}\n\n**Re-check first.** Filed from the `{source}` source.\n"
            f"<!-- maint-key: {key} -->\nSee https://github.com/o/demo_lib/pull/99\n")


def mind(tmp_path, records, batches=None):
    base = tmp_path / "Mind"
    for folder, files in (("complete/2026/12", records), ("batches", batches or {})):
        (base / folder).mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (base / folder / f"{name}.md").write_text(text)
    return base


def github(prs=None, runs=(), behind=(), asked=None):
    """`prs` {"repo#n": merged_at}; a merge's sha is `m<n>`. `behind` are heads
    that do not include a fix."""
    prs = {"demo_lib#1": MERGED} if prs is None else prs

    def read(endpoint):
        if asked is not None:
            asked.append(endpoint)
        m = re.fullmatch(r"repos/o/(\w+)/pulls/(\d+)", endpoint)
        if m:
            at = prs.get(f"{m[1]}#{m[2]}", False)
            return None if at is False else {
                "merged_at": at, "merge_commit_sha": f"m{m[2]}",
                "base": {"ref": "main", "repo": {"default_branch": "main"}}}
        m = re.fullmatch(r"repos/o/\w+/compare/(\w+)\.\.\.(\w+)", endpoint)
        if m:
            return {"status": "behind" if m[2] in behind else "ahead"}
        if "/actions/runs?" in endpoint:
            return {"workflow_runs": list(runs)}
        return None
    return read


def run(at="2026-12-06T09:00:00Z", result="success", name="Docs Board", sha="h1", **kw):
    return {"name": name, "conclusion": result, "head_sha": sha, "created_at": at, "updated_at": at,
            "event": "push", "head_repository": {"full_name": "o/demo_lib"},
            "html_url": f"https://github.com/o/demo_lib/actions/runs/{sha}", **kw}


def heart(sha="h1", at="2026-12-06T09:00:00Z", scripts=()):
    row = {"repo": "demo_lib", "head_sha": sha, "at": at, "run_url": "https://x/runs/1", "run_id": 1}
    return {"performance": {"unit": {"repos": [row]}, "scripts": {
        "repos": [dict(row, repo="demo_ws")],
        "rows": [dict(row, repo="demo_ws", entry=e, status=s) for e, s in scripts]}}}


def build(tmp_path, lines, records, read=None, batches=None, **kw):
    return R.build(mind(tmp_path, records, batches), lines, homes=HOMES,
                   read=read or github(), now=NOW, **kw)


def only(result):
    assert len(result["episodes"]) == 1, result["episodes"]
    return result["episodes"][0]


WS_PR = "- workspace-pr: https://github.com/o/demo_ws/pull/1"


def file_fix(tmp_path, **by_day):
    return only(build(tmp_path, days("hygiene:refs", **by_day),
                      {"a": record(REFS, "hygiene:refs", WS_PR)}, github({"demo_ws#1": MERGED})))


# ---------------------------------------------------------------- file sources --

def test_a_fresh_reading_without_the_finding_confirms_the_fix(tmp_path):
    e = file_fix(tmp_path, d04=obs(REFS), d06=obs())
    assert (e["status"], e["confirmed_on"], e["first_seen"]) == ("confirmed", "2026-12-06", "2026-12-02")
    assert e["evidence"]["date"] == "2026-12-06" and e["evidence"]["digest"]


@pytest.mark.parametrize("later", [
    {},                                         # nothing read since
    {"d05": obs()},                             # the merge day: scanned at an unknown hour
    {"d06": obs(state="unread")},
    {"d06": obs(state="partial")},
    {"d06": obs(state="stale")},
    {"d06": obs(carried=[REFS])},               # the board still holds an unsettled row
    {"d06": obs(basis=None)},                   # coverage not recorded
], ids=["none", "same-day", "unread", "partial", "stale", "carried", "no-coverage"])
def test_missing_or_incomplete_evidence_leaves_the_fix_waiting(tmp_path, later):
    assert file_fix(tmp_path, d04=obs(REFS), **later)["status"] == "waiting"


def test_an_old_scan_kept_under_a_later_date_says_nothing(tmp_path):
    held = dict(d04=obs(REFS), d06=obs(REFS, state="stale"))
    assert file_fix(tmp_path / "a", **held)["status"] == "waiting"
    assert file_fix(tmp_path / "b", **held, d07=obs())["status"] == "confirmed"


def test_a_finding_still_listed_after_the_merge_is_not_fixed(tmp_path):
    assert file_fix(tmp_path, d04=obs(REFS), d06=obs(REFS))["status"] == "still"


def test_a_finding_that_goes_later_with_no_other_fix_is_not_credited(tmp_path):
    e = file_fix(tmp_path, d04=obs(REFS), d06=obs(REFS), d07=obs())
    assert e["status"] == "unknown" and "no other fix" in e["why"]


def test_a_confirmed_finding_listed_again_came_back(tmp_path):
    e = file_fix(tmp_path, d04=obs(REFS), d06=obs(), d07=obs(), d08=obs(REFS))
    assert e["status"] == "came-back" and e["evidence"]["date"] == "2026-12-08"


@pytest.mark.parametrize("before, why", [(obs(REFS, basis=0), "the check itself changed"),
                                         (obs(REFS, basis=None), "no earlier reading"),
                                         (obs(), "no earlier reading")])
def test_a_changed_or_incomparable_check_proves_nothing(tmp_path, before, why):
    e = file_fix(tmp_path, d04=before, d06=obs())
    assert e["status"] == "unknown" and why in e["why"]


# ------------------------------------------------------------- sources that run --

def ci_fix(tmp_path, read, **by_day):
    by_day = by_day or {"d04": obs(CI), "d06": obs()}
    return only(build(tmp_path, days("monitoring", **by_day), {"a": record(CI, "monitoring")}, read))


def test_a_passing_run_with_the_fix_and_a_clear_board_confirm_it(tmp_path):
    e = ci_fix(tmp_path, github(runs=[run()]))
    assert e["status"] == "confirmed" and e["evidence"]["runs"] == [run()["html_url"]]


@pytest.mark.parametrize("read", [
    github(runs=[]),
    github(runs=[run(name="Other Workflow")]),                       # an unrelated pass
    github(runs=[run()], behind=["h1"]),                             # the pass lacks the fix
    github(runs=[run(result="failure")]),
    github(runs=[run(result="cancelled")]),
    github(runs=[run(event="pull_request")]),
    github(runs=[run(head_repository={"full_name": "fork/demo_lib"})]),
    github(runs=[run(at="2026-12-04T09:00:00Z")]),                   # before the merge
    github(runs=[run(at="2026-12-06T19:00:00Z")]),                   # after the board was read
], ids=["none", "unrelated", "without-fix", "failed", "cancelled", "pr", "fork", "old", "too-new"])
def test_no_other_run_confirms_a_ci_fix(tmp_path, read):
    assert ci_fix(tmp_path, read)["status"] == "waiting"


def test_a_red_board_counts_only_from_a_run_with_the_fix(tmp_path):
    red = {"d04": obs(CI), "d06": obs(CI)}
    assert ci_fix(tmp_path, github(runs=[]), **red)["status"] == "waiting"
    assert ci_fix(tmp_path, github(runs=[run(result="failure")]), **red)["status"] == "still"


def test_slow_tests_need_a_measured_run_with_the_fix(tmp_path):
    rec = {"a": record(SLOW, "timing")}
    gone, listed = (days("timing", d04=obs(SLOW), d09=o) for o in (obs(at=TODAY), obs(SLOW, at=TODAY)))
    assert only(build(tmp_path, gone, rec, heart=heart()))["status"] == "confirmed"
    assert only(build(tmp_path, listed, rec, heart=heart()))["status"] == "still"
    stale = github(behind=["h1"])
    assert only(build(tmp_path, listed, rec, stale, heart=heart()))["status"] == "waiting"
    assert only(build(tmp_path, gone, rec, heart=None))["status"] == "waiting"


def test_a_slow_row_kept_from_before_the_fix_is_not_a_failure(tmp_path):
    board = heart()
    row = {"kind": "unit", "repo": "demo_lib", "name": "test_demo/test_a.py::t:3.12",
           "carried": True, "last_measured_at": "2026-12-04T09:00:00Z"}
    board["performance"]["over_budget"] = [row]
    rec, listed = {"a": record(SLOW, "timing")}, days("timing", d04=obs(SLOW), d09=obs(SLOW, at=TODAY))
    assert only(build(tmp_path, listed, rec, heart=board))["status"] == "waiting"
    row["last_measured_at"] = "2026-12-06T09:00:00Z"
    assert only(build(tmp_path, listed, rec, heart=board))["status"] == "still"


def test_a_kept_slow_row_never_becomes_a_failure_when_it_drops(tmp_path):
    lines = days("timing", d04=obs(SLOW), d06=obs(SLOW), d07=obs(SLOW), d09=obs(at=TODAY))
    result = build(tmp_path, lines, {"a": record(SLOW, "timing")}, heart=heart())
    assert only(result)["status"] == "confirmed"
    lines[-1]["evidence"] = result["evidence"]
    assert only(build(tmp_path, lines, {"a": record(SLOW, "timing")}))["status"] == "confirmed"


@pytest.mark.parametrize("scripts, status", [
    ([("scripts/graphical/ep.py", "passed")], "confirmed"),
    ([("scripts/graphical/ep.py", "failed")], "waiting"),
    ([("scripts/graphical/ep_other.py", "passed")], "unknown"),
])
def test_a_skipped_script_must_also_pass(tmp_path, scripts, status):
    e = only(build(tmp_path, days("census", d04=obs(SKIP), d06=obs()),
                   {"a": record(SKIP, "census", WS_PR)}, github({"demo_ws#1": MERGED}),
                   heart=heart(scripts=scripts)))
    assert e["status"] == status, e["why"]


def test_a_fix_in_another_repo_or_for_a_release_check_cannot_be_judged(tmp_path):
    other = only(build(tmp_path, days("monitoring", d04=obs(CI), d06=obs()),
                       {"a": record(CI, "monitoring", "- library-pr: https://github.com/o/tool/pull/1")},
                       github({"tool#1": MERGED}, runs=[run()])))
    assert other["status"] == "unknown" and "another repository" in other["why"]
    release = only(build(tmp_path / "r", days("release", d04=obs("script:x"), d06=obs()),
                         {"a": record("script:x", "release")}))
    assert release["status"] == "unknown"


# --------------------------------------------------------------- one problem once --

def test_two_tasks_on_one_fix_are_one_result(tmp_path):
    result = build(tmp_path, days("hygiene:refs", d04=obs(REFS), d06=obs()), {
        "a": record(REFS, "hygiene:refs", WS_PR),
        "b": record(REFS, "hygiene:refs", "", "Already fixed: merged in demo_ws#1.")},
        github({"demo_ws#1": MERGED}))
    e = only(result)
    assert [t["task"] for t in e["tasks"]] == ["a", "b"] and e["status"] == "confirmed"
    assert R.summary(result)["measures"]["duplicates"] == 1 and R.confirmed(result["episodes"]) == 1


def two_fixes(tmp_path, **by_day):
    read = github({"demo_ws#1": MERGED, "demo_ws#2": "2026-12-07T12:00:00Z"})
    result = build(tmp_path, days("hygiene:refs", **by_day), {
        "a": record(REFS, "hygiene:refs", WS_PR),
        "b": record(REFS, "hygiene:refs", WS_PR.replace("/1", "/2"))}, read)
    return result, {e["prs"][0][-1]: e["status"] for e in result["episodes"]}


def test_a_second_fix_is_credited_only_when_the_first_did_not_hold(tmp_path):
    seen = obs(REFS)
    result, got = two_fixes(tmp_path / "a", d04=seen, d06=obs(), d08=obs())
    assert got == {"1": "confirmed", "2": "replaced"} and R.confirmed(result["episodes"]) == 1
    result, got = two_fixes(tmp_path / "b", d04=seen, d06=seen, d08=obs())
    assert got == {"1": "still", "2": "confirmed"} and R.confirmed(result["episodes"]) == 1
    result, got = two_fixes(tmp_path / "c", d04=seen, d08=obs())
    assert got == {"1": "replaced", "2": "confirmed"}


def test_a_problem_that_returns_after_a_second_fix_leaves_no_fix_confirmed(tmp_path):
    seen = obs(REFS)
    result, got = two_fixes(tmp_path / "a", d04=seen, d06=obs(), d08=seen)
    assert got == {"1": "came-back", "2": "still"} and not R.confirmed(result["episodes"])
    result, got = two_fixes(tmp_path / "b", d04=seen, d06=obs(), d08=obs(), d09=seen)
    assert got == {"1": "came-back", "2": "replaced"} and not R.confirmed(result["episodes"])
    result, got = two_fixes(tmp_path / "c", d04=seen, d06=obs(), d08=seen, d09=obs())
    assert got == {"1": "came-back", "2": "unknown"} and not R.confirmed(result["episodes"])


def test_an_unread_second_fix_never_hands_its_credit_to_the_first(tmp_path):
    lines = days("hygiene:refs", d04=obs(REFS), d08=obs())
    records = {"a": record(REFS, "hygiene:refs", WS_PR),
               "b": record(REFS, "hygiene:refs", WS_PR.replace("/1", "/2"))}
    result = build(tmp_path, lines, records, github({"demo_ws#1": MERGED}))
    assert {e["status"] for e in result["episodes"]} == {"waiting"}


def test_repairing_the_check_never_hides_or_confirms_an_earlier_fix(tmp_path):
    result = build(tmp_path, days("hygiene:refs", d04=obs(REFS), d08=obs()), {
        "a": record(REFS, "hygiene:refs", WS_PR),
        "b-false-positive": record(REFS, "hygiene:refs", WS_PR.replace("/1", "/2"))},
        github({"demo_ws#1": MERGED, "demo_ws#2": "2026-12-07T12:00:00Z"}))
    s = R.summary(result)
    assert (s["fixes"], s["unknown"], s["aside"]) == (1, 1, {"false-alarm": 1})


def test_a_finding_listed_by_the_repaired_check_came_back(tmp_path):
    result = build(tmp_path, days("hygiene:refs", d04=obs(REFS), d06=obs(), d08=obs(REFS)), {
        "a": record(REFS, "hygiene:refs", WS_PR),
        "b-false-positive": record(REFS, "hygiene:refs", WS_PR.replace("/1", "/2"))},
        github({"demo_ws#1": MERGED, "demo_ws#2": "2026-12-07T12:00:00Z"}))
    s = R.summary(result)
    assert (s["came-back"], s["confirmed"]) == (1, 0)


def test_not_a_false_alarm_is_a_fix(tmp_path):
    rec = record(REFS, "hygiene:refs", WS_PR).replace("Summary", "This was not a false alarm. Summary")
    assert not only(build(tmp_path, [], {"a": rec}, github({"demo_ws#1": MERGED})))["false_alarm"]


def test_one_message_in_two_repos_is_one_problem_fixed_only_in_both(tmp_path):
    a, b = "noise:demo_lib:W:m:text", "noise:demo_ws:W:m:text"
    runs = [{"key": a, "fix": "m1", "result": "read", "url": "u", "at": "2026-12-06T09:00:00Z"}]

    def judge(after):
        return R.judge(days("noise", d04=obs(a, b), d06=after), keys=[a], source="noise",
                       merged_at=MERGED, shas=["m1"], runs=runs)["status"]
    # judge() scopes a noise reading by repo, which these observations leave open.
    assert judge(obs(b)) == "unknown" and judge(obs()) == "confirmed"


def test_false_alarms_and_tasks_without_a_fix_are_not_counted(tmp_path):
    result = build(tmp_path, days("hygiene:refs", d04=obs(REFS), d06=obs()), {
        "a": record(REFS, "hygiene:refs", WS_PR, "It was a false positive.").replace(
            "Summary of the work.\n\n", ""),
        "b": record(CI, "monitoring", "", "Closed by the maintenance writer on 2026-12-06 (no fix recorded)."),
        "c": record(SLOW, "timing", "", "Nothing links a pull request.")},
        github({"demo_ws#1": MERGED}))
    s = R.summary(result)
    assert s["fixes"] == 0 and s["aside"] == {"no-fix": 1, "unlinked": 1, "false-alarm": 1}


def test_a_pull_request_only_the_prompt_or_old_prose_names_is_not_the_fix(tmp_path):
    rec = record(REFS, "hygiene:refs", "", "- demo_ws#1 merged long before this was filed.")
    result = build(tmp_path, [], {"a": rec}, github({"demo_ws#1": "2026-11-01T00:00:00Z"}))
    assert not result["episodes"] and result["aside"][0]["outcome"] == "unlinked"


# ------------------------------------------------------------------------ credit --

def shift(tasks, process="homeostasis", pr=""):
    maint = "      - maintenance:\n        - sources: census\n        - cap: judge 3\n        - tiers: judge\n"
    listed = "".join(f"        - draft/x/y/{t}.md\n" for t in tasks)
    row = f"| 1 | [t](https://github.com/o/m/blob/x/active/{tasks[0]}.md) | judge | [p]({pr}) | — |\n" if pr else ""
    return ("# Batch\n- dispatched: 2026-12-04T10:00Z\n- review-at: 2026-12-04T12:00Z\n- brief:\n"
            f"  - processes:\n    - growth:\n      - share: 70\n      - tasks:\n"
            f"{listed if process == 'growth' else '        - draft/x/y/zz.md' + chr(10)}"
            f"    - homeostasis:\n      - share: 30\n      - tasks:\n"
            f"{listed if process == 'homeostasis' else '        - draft/x/y/yy.md' + chr(10)}{maint}"
            f"  - review-minutes: 45\n\n## Digest\n\n### Review table\n\n| # | Task | Tier | Work | Note |\n"
            f"|---|---|---|---|---|\n{row}\n")


@pytest.mark.parametrize("process", ["homeostasis", "growth"])
def test_a_shared_shift_credits_the_process_that_ran_the_task(tmp_path, process):
    got = build(tmp_path, [], {"a-fix": record(REFS, "hygiene:refs", WS_PR)},
                github({"demo_ws#1": MERGED}), {"2026-12-04-pm": shift(
                    ["a_fix"], process, "https://github.com/o/demo_ws/issues/5")})
    assert only(got)["credit"] == process


def test_late_work_is_credited_and_a_name_or_a_mention_alone_is_not(tmp_path):
    late = (shift(["old_name"]) + "### Late arrivals\n- late: old_name — "
            "https://github.com/o/demo_ws/pull/1 (after review-at)\n")
    read = github({"demo_ws#1": MERGED})
    rec = {"new-name": record(REFS, "hygiene:refs", WS_PR)}
    assert only(build(tmp_path / "1", [], rec, read, {"2026-12-04-pm": late}))["credit"] == "homeostasis"
    briefed = {"2026-12-04-pm": shift(["new_name"])}
    assert only(build(tmp_path / "2", [], rec, read, briefed))["credit"] == "outside"
    said = {"x": record(REFS, "hygiene:refs", WS_PR, "Filed after 2026-12-04-pm ran; fixed by hand.")}
    assert only(build(tmp_path / "3", [], said, read, {"2026-12-04-pm": shift(["y"])}))["credit"] == "outside"


def test_the_pull_request_outranks_the_task_name_and_covered_work_earns_nothing(tmp_path):
    batches = {"2026-12-04-pm": shift(["a"]),
               "2026-12-05-pm": shift(["other"], "growth", "https://github.com/o/demo_ws/pull/1")}
    read = github({"demo_ws#1": MERGED, "demo_ws#2": MERGED})
    assert only(build(tmp_path / "1", [], {"a": record(REFS, "hygiene:refs", WS_PR)}, read,
                      batches))["credit"] == "growth"
    covered = record(REFS, "hygiene:refs", WS_PR.replace("/1", "/2"), "- covered-by: complete/x.md")
    assert only(build(tmp_path / "2", [], {"a": covered}, read, batches))["credit"] == "outside"
    alone = record(REFS, "hygiene:refs", WS_PR.replace("/1", "/2"))
    assert only(build(tmp_path / "3", [], {"b": alone}, read, batches))["credit"] == "outside"


# ----------------------------------------------------------------- GitHub and keeping --

def test_unread_github_and_the_cap_leave_a_fix_waiting_and_keep_nothing(tmp_path):
    lines = days("hygiene:refs", d04=obs(REFS), d06=obs())
    rec = {"a": record(REFS, "hygiene:refs", WS_PR)}
    dark = build(tmp_path, lines, rec, lambda e: None)
    capped = build(tmp_path, lines, rec, github({"demo_ws#1": MERGED}), limit=0)
    assert only(dark)["status"] == only(capped)["status"] == "waiting"
    assert dark["evidence"] == capped["evidence"] == {"merges": {}, "runs": []}
    assert capped["short"] and not dark["short"]


def test_kept_evidence_still_proves_a_fix_after_github_forgets_the_run(tmp_path):
    lines = days("monitoring", d04=obs(CI), d09=obs())
    path = tmp_path / "h.jsonl"
    H.ledger.write_ledger(path, lines)
    base = mind(tmp_path, {"a": record(CI, "monitoring")})
    first = R.collect(base, path, homes=HOMES, read=github(runs=[run()]), now=NOW)
    assert first["kept"] and only(first)["status"] == "confirmed"
    asked = []
    again = R.collect(base, path, homes=HOMES, read=github({}, asked=asked), now=NOW)
    assert only(again) == only(first) and not asked and not again["kept"]
    # A later render the same day replaces the reading and keeps the evidence.
    H.record(path, days("monitoring", d09=obs(at="2026-12-09T20:00:00Z"))[0])
    assert H.read_history(path)[-1]["evidence"]["runs"][0]["key"] == CI


def test_unreadable_evidence_is_refused_before_it_is_written(tmp_path):
    path = tmp_path / "h.jsonl"
    H.ledger.write_ledger(path, days("monitoring", d09=obs(CI)))
    before = path.read_text()
    with pytest.raises(H.HistoryError):
        H.add_evidence(path, {"merges": {"o/x#1": None}, "runs": []}, NOW)
    assert path.read_text() == before


def test_a_run_with_no_readable_time_proves_nothing(tmp_path):
    result = build(tmp_path, days("timing", d04=obs(SLOW), d06=obs()), {"a": record(SLOW, "timing")},
                   heart=heart(at="garbage"))
    assert only(result)["status"] == "waiting" and not result["evidence"]["runs"]


def test_evidence_is_never_added_to_a_past_day(tmp_path):
    path = tmp_path / "h.jsonl"
    H.ledger.write_ledger(path, days("monitoring", d08=obs(CI)))
    before = path.read_text()
    new = {"merges": {"o/demo_lib#1": {"at": MERGED, "sha": "m1"}}, "runs": []}
    assert not H.add_evidence(path, new, NOW) and path.read_text() == before


@pytest.mark.parametrize("bad", [[], {"merges": []}, {"runs": {}}, {"runs": [{"key": 1}]},
                                 {"merges": {"a": 1}}])
def test_malformed_evidence_is_refused(tmp_path, bad):
    path = tmp_path / "h.jsonl"
    path.write_text(json.dumps(dict(days("monitoring", d08=obs())[0], evidence=bad)) + "\n")
    with pytest.raises(H.HistoryError):
        H.read_history(path)


def test_a_fault_is_a_result_that_could_not_be_read(tmp_path):
    got = R.collect(tmp_path, tmp_path / "missing.jsonl", homes={}, read=lambda e: None, now=NOW)
    assert set(got) == {"error"}


# ---------------------------------------------------------------------- measures --

def episode(status="confirmed", days_taken=2, **kw):
    return {"status": status, "false_alarm": False, "first_seen": "2026-12-01", "cause": "c",
            "confirmed_on": f"2026-12-{1 + days_taken:02d}" if status == "confirmed" else "",
            "tasks": [{}], "credit": "homeostasis", **kw}


def test_measures_say_unknown_rather_than_guess():
    few = [episode()] * 4
    assert R.days_to_resolution(few) is None and R.days_to_resolution(few + [episode()]) == 2
    assert R.recurrence([episode("waiting")]) is None
    assert R.recurrence([episode("came-back"), episode(), episode(), episode()]) == 0.25


# -------------------------------------------------------------------------- page --

def page(tmp_path, fixes):
    import _homeostasis_activity as A
    import _theme
    data = dict(A.collect(mind(tmp_path, {}, {"2026-12-04-pm": shift(["a"])}), lambda e: None, NOW), fixes=fixes)
    A.write(data, tmp_path / "out", _theme, org="o", repo="B", boards={}, address="B/homeostasis/")
    folder = tmp_path / "out" / "homeostasis"
    return {p.name: p.read_text() for p in folder.iterdir() if p.is_file()}


def test_the_page_gives_the_counts_and_links_every_result(tmp_path):
    result = build(tmp_path / "m", days("hygiene:refs", d04=obs(REFS), d06=obs()),
                   {"a": record(REFS, "hygiene:refs", WS_PR)}, github({"demo_ws#1": MERGED}))
    files = page(tmp_path, result)
    assert "1 of 1 merged fix is confirmed" in files["index.html"] and "fixes.html" in files["index.html"]
    assert "Confirmed fixed (1)" in files["fixes.html"]
    assert "https://github.com/o/demo_ws/pull/1" in files["fixes.html"]
    assert json.loads(files["fixes.json"])["summary"]["confirmed"] == 1


@pytest.mark.parametrize("fixes, says", [(None, "Not known yet"), ({"error": "X"}, "could not be read")])
def test_the_page_never_turns_a_missing_result_into_a_zero(tmp_path, fixes, says):
    files = page(tmp_path, fixes)
    assert says in files["index.html"] and "fixes.html" not in files


def test_the_page_never_says_a_solved_problem_is_still_reported(tmp_path):
    seen = obs(REFS)
    result, got = two_fixes(tmp_path / "m", d04=seen, d06=seen, d08=obs())
    assert got == {"1": "still", "2": "confirmed"}
    files = page(tmp_path, result)
    assert "One was not enough: its problem was still reported afterwards." in files["index.html"]
    assert "is still reported" not in files["index.html"] + files["fixes.html"]


def test_the_board_checks_fixes_after_recording_the_day():
    text = (H.BRAIN_HOME / "board" / "_board.py").read_text()
    assert text.index("kept = record_maintenance(") < text.index("recovery.collect(")
