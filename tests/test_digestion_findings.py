"""Digestion's memory: what is recorded, what is raised again, and what came of it."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import digestion_workspace as ws
from digestion_workspace import assessment, commit, finding, git, inspect, named

import _digestion_findings as findings
import _digestion_report as report
from _remodelling_findings import Refused, write

BRAIN = Path(__file__).resolve().parents[1]
PULL = "https://github.com/example-org/library/pull/7"
SOURCE = "chat 2026-06-03"


@pytest.fixture(autouse=True)
def own_session(monkeypatch):
    for name in findings.pa.SHIFT_ENVS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def space(tmp_path):
    return ws.build(tmp_path, absent=False)


def first_commit(space):
    return git(space["library"], "rev-list", "--max-parents=0", "HEAD")


def record(space, *made, save=True):
    """Record an assessment of [(lead name, outcome)] and return the rows."""
    found = json.loads(json.dumps(inspect(space)))
    origin = first_commit(space)
    said = assessment(*(finding(named(found, name), origin, outcome) for name, outcome in made))
    findings.record(space["mind"], space["library"], found, said, save)
    return findings.load(space["mind"])


def save_ruling(space, row, ruling, words="Yes, take it out.", outcome=None):
    update = findings.ruling_update(row, ruling, words, SOURCE, outcome=outcome)
    write(space["mind"], findings.FINDINGS_JSONL, [update], findings.validate, findings.LINKS)
    return findings.load(space["mind"])[row["id"]]


def github(merged=True, state="closed"):
    body = json.dumps({"state": state, "merged": merged, "closed_at": "2026-07-01T10:00:00Z"})
    return lambda argv, stdin=None: SimpleNamespace(returncode=0, stdout=body)


def test_nothing_is_saved_without_write_and_twice_changes_nothing(space):
    assert record(space, ("::nobody", "deprecate"), save=False) == {}
    assert not (space["mind"] / "batches").exists()
    rows = record(space, ("::nobody", "deprecate"))
    (row,) = rows.values()
    assert findings.state(row) == "awaiting-ruling"
    text = (space["mind"] / findings.FINDINGS_JSONL).read_text()
    record(space, ("::nobody", "deprecate"))
    assert (space["mind"] / findings.FINDINGS_JSONL).read_text() == text


def test_edited_evidence_cannot_be_recorded(space):
    found = json.loads(json.dumps(inspect(space)))
    lead = named(found, "::nobody")
    lead["cautions"] = []
    with pytest.raises(Refused, match="does not give this evidence"):
        findings.record(space["mind"], space["library"], found,
                        assessment(finding(lead, first_commit(space), "deprecate")), True)
    assert not (space["mind"] / "batches").exists()


def test_a_cycle_that_finds_nothing_is_remembered(space):
    record(space)
    (cycle,) = findings.cycles(space["mind"]).values()
    assert cycle["recommended"] == cycle["judged"] == 0 and cycle["leads"] > 0
    out = findings.measures({}, findings.cycles(space["mind"]))
    assert out["cycles_recommending_nothing"] == 1
    assert out["false_positive_rate"] is None and out["reversal_rate"] is None


def test_an_area_judged_in_parts_is_one_cycle_with_all_its_counts(space):
    record(space, ("::nobody", "deprecate"), ("::quiet", "retain"))
    record(space, ("::exported_only", "retain"))
    record(space, ("::quiet", "deprecate"))  # changed on a second look, so not counted twice
    (cycle,) = findings.cycles(space["mind"]).values()
    assert (cycle["judged"], cycle["recommended"]) == (3, 2)
    assert cycle["leads"] == len(inspect(space)["leads"])
    assert cycle["unassessed"] == cycle["leads"] - 3


def test_a_decided_subject_is_not_raised_until_its_evidence_changes(space):
    record(space, ("::nobody", "retain"), ("::quiet", "retain"))
    rows = findings.load(space["mind"])
    assert len(findings.known(rows, inspect(space))) == 2
    # A new line above moves both. Neither has changed.
    text = (space["library"] / "library/core.py").read_text()
    commit(space["library"], {"library/core.py": "# A comment.\n" + text}, day="2026-06-02")
    assert len(findings.known(rows, inspect(space))) == 2
    # One is edited: it is worth another look, and the other is not.
    commit(space["library"], {"library/core.py": text.replace("used_dep.go()", "used_dep.go(1)")},
           day="2026-06-03")
    assert [key.split("::")[1] for key in findings.known(rows, inspect(space))] == ["quiet"]


def test_a_newly_searched_repository_counts_only_when_it_mentions_the_subject():
    review = {"evidence": {"body": "b", "seen_in": ["config one:a.yaml"], "cautions": []}}
    lead = {"body": "b", "seen_in": ["config one:a.yaml"], "cautions": []}
    assert findings.moved(review, lead, ["one", "two"]) == []
    more = {**lead, "seen_in": [*lead["seen_in"], "strings two:x.py"]}
    assert "new mentions" in findings.moved(review, more, ["one", "two"])[0]
    gone = {**lead, "seen_in": []}
    assert findings.moved(review, gone, ["two"]) == []  # `one` was not searched this time
    assert "mentions gone" in findings.moved(review, gone, ["one"])[0]


def test_its_own_records_are_not_a_use(space):
    """Once the ledger is on main it names every subject, and nothing may move for that."""
    manifest = (space["mind"] / "repos.yaml").read_text()
    commit(space["mind"], {
        "repos.yaml": manifest + "  PyAutoMind:\n    github: example-org/PyAutoMind\n"})
    before = inspect(space)
    assert "PyAutoMind" in before["searched"]
    rows = record(space, *((one["id"].partition(":")[2], "retain") for one in before["leads"]))
    commit(space["mind"], {})
    after = inspect(space)
    assert after["searched"]["PyAutoMind"] != before["searched"]["PyAutoMind"]
    assert after["leads"] == before["leads"]
    assert set(findings.known(rows, after)) == set(rows)


def test_a_held_removal_comes_back_when_more_can_be_searched(tmp_path):
    space = ws.build(tmp_path)  # one repository has no checkout
    row = next(iter(record(space, ("dependencies.Spare-Dep", "remove")).values()))
    assert row["reviews"][-1]["held"] and findings.state(row) == "open-question"
    rows = findings.load(space["mind"])
    assert row["id"] in findings.known(rows, inspect(space))
    git(tmp_path, "clone", "-q", space["consumer"], tmp_path / "elsewhere")
    assert row["id"] not in findings.known(rows, inspect(space))


def test_only_the_human_rules_and_each_statement_rules_once(space, monkeypatch):
    rows = record(space, ("::nobody", "deprecate"), ("::by_name", "retain"))
    asked, kept = sorted(rows.values(), key=lambda row: row["reviews"][-1]["outcome"])
    with pytest.raises(Refused, match="recommends no change"):
        findings.ruling_update(kept, "approve", "Yes.", SOURCE)
    row = save_ruling(space, asked, "decline")
    assert findings.state(row) == "declined"
    with pytest.raises(Refused, match="already recorded"):
        findings.ruling_update(row, "approve", "Yes, take it out.", SOURCE)
    monkeypatch.setenv(findings.pa.SHIFT_ENVS[0], "1")
    with pytest.raises(Refused, match="human's own session"):
        findings.ruling_update(row, "approve", "Go on then.", SOURCE)


def test_a_declined_subject_reopens_on_new_evidence(space):
    row = next(iter(record(space, ("::nobody", "deprecate")).values()))
    save_ruling(space, row, "decline")
    text = (space["library"] / "library/core.py").read_text()
    commit(space["library"], {"library/core.py": text.replace("used_dep.go()", "None")},
           day="2026-06-03")
    row = record(space, ("::nobody", "deprecate"))[row["id"]]
    assert findings.state(row) == "reopened" and len(row["reviews"]) == 2


def test_results_come_from_the_pull_request_and_feed_the_measures(space):
    rows = record(space, ("dependencies.Spare-Dep", "remove"), ("::nobody", "deprecate"))
    dep, name = sorted(rows.values(), key=lambda row: row["kind"])
    with pytest.raises(Refused, match="nothing was approved"):
        findings.result_update(dep, "shipped", PULL, {}, github())
    dep = save_ruling(space, dep, "approve")
    save_ruling(space, name, "decline")
    for bad in (github(state="open", merged=False), github(merged=False)):
        with pytest.raises(Refused, match="GitHub does not say"):
            findings.result_update(dep, "shipped", PULL, {}, bad)
    with pytest.raises(Refused, match="only shipped work"):
        findings.result_update(dep, "reversed", PULL, {}, github())
    kind, value = findings.measurement("dependency: 2 -> 1 packages (pip install --dry-run)")
    update = findings.result_update(dep, "shipped", PULL, {kind: value}, github())
    assert update["results"][0]["day"] == "2026-07-01"
    write(space["mind"], findings.FINDINGS_JSONL, [update], findings.validate, findings.LINKS)
    out = findings.measures(findings.load(space["mind"]), findings.cycles(space["mind"]))
    assert out["false_positive_rate"] == 0.5 and out["shipped"] == 1
    assert out["measured"]["dependency"][0]["after"] == 1
    dep = findings.load(space["mind"])[dep["id"]]
    undo = findings.result_update(dep, "reversed", PULL.replace("7", "9"), {}, github())
    write(space["mind"], findings.FINDINGS_JSONL, [undo], findings.validate, findings.LINKS)
    out = findings.measures(findings.load(space["mind"]), {})
    assert out["reversal_rate"] == 1.0 and out["measured"] == {}


@pytest.mark.parametrize("text", ["lines: 9 -> 1 lines (wc)", "dependency: 2 -> 1 packages", "less"])
def test_a_measurement_says_how_and_never_counts_lines(text):
    with pytest.raises(Refused, match="write a measurement as"):
        findings.measurement(text)


# --- the handoff and the report ----------------------------------------------------


def test_only_a_standing_approval_becomes_a_prompt(space):
    row = next(iter(record(space, ("::nobody", "deprecate")).values()))
    git(space["mind"], "update-ref", "refs/remotes/origin/main", "HEAD")
    with pytest.raises(Refused, match="awaiting-ruling, not approved"):
        report.handoff(space["mind"], space["library"], row)
    row = save_ruling(space, row, "approve")
    text = report.handoff(space["mind"], space["library"], row)
    assert "Unattended: never" in text and '"Yes, take it out."' in text
    from _remodelling_handoff import _intake
    decision = _intake().analyse(text, "a Digestion finding")
    assert decision["work_type"] == "refactor" and decision["unattended"] == "never"
    commit(space["mind"], {"draft/refactor/one.md": text})
    with pytest.raises(Refused, match="already filed: draft/refactor/one.md"):
        report.handoff(space["mind"], space["library"], row)


def test_a_prompt_is_refused_once_something_uses_the_subject(space):
    row = next(iter(record(space, ("::nobody", "deprecate")).values()))
    git(space["mind"], "update-ref", "refs/remotes/origin/main", "HEAD")
    row = save_ruling(space, row, "approve")
    commit(space["consumer"], {"scripts/new.py": "import library\nlibrary.core.nobody()\n"})
    with pytest.raises(Refused, match="no longer a lead"):
        report.handoff(space["mind"], space["library"], row)


def test_a_removal_needs_every_repository_again_at_handoff(space):
    row = next(iter(record(space, ("dependencies.Spare-Dep", "remove")).values()))
    row = save_ruling(space, row, "approve")
    manifest = (space["mind"] / "repos.yaml").read_text()
    commit(space["mind"], {"repos.yaml": manifest + "  absent:\n    github: example-org/absent\n"})
    with pytest.raises(Refused, match="not every repository could be searched again: absent"):
        report.handoff(space["mind"], space["library"], row)


@pytest.mark.parametrize("name, said", [
    ("dependencies.Spare-Dep", "remove"),  # held, as a repository has no checkout
    ("::nobody", "investigate"),
])
def test_a_human_may_answer_an_open_question_with_a_change(tmp_path, name, said):
    space = ws.build(tmp_path)
    row = next(iter(record(space, (name, said)).values()))
    assert findings.state(row) == "open-question"
    with pytest.raises(Refused, match="give it as the outcome"):
        save_ruling(space, row, "approve")
    row = save_ruling(space, row, "approve", outcome="remove")
    assert findings.state(row) == "approved" and row["rulings"][-1]["outcome"] == "remove"
    text = report.handoff(space["mind"], space["library"], row)
    assert text.startswith("# Remove ") and "said `investigate` and the human chose `remove`" in text
    held = "1 repositories were not searched"
    assert (held in text) == ("## Not settled by the review" in text) == (said == "remove")
    assert ("The reviewer proposed none" in text) == (said == "investigate")
    counts = findings.measures(findings.load(space["mind"]), findings.cycles(space["mind"]))
    assert counts["human_chose_otherwise"] == 1
    assert counts["false_positive_rate"] is None  # no recommendation was ruled on


def test_a_chosen_outcome_must_be_a_change_and_needs_an_approval(space):
    row = next(iter(record(space, ("::nobody", "deprecate")).values()))
    for ruling, outcome in (("decline", "remove"), ("approve", "retain")):
        with pytest.raises(Refused, match="only an approval has an outcome"):
            findings.ruling_update(row, ruling, "Yes.", SOURCE, outcome=outcome)
    same = findings.ruling_update(row, "approve", "Yes.", SOURCE, outcome="deprecate")
    assert "outcome" not in same["rulings"][0]


def test_what_was_searched_for_the_human_is_searched_again(space):
    row = next(iter(record(space, ("dependencies.Spare-Dep", "remove")).values()))
    row = save_ruling(space, row, "approve", outcome="remove")
    space["consumer"].rename(space["consumer"].parent / "moved")
    with pytest.raises(Refused, match="could be searched again: consumer"):
        report.handoff(space["mind"], space["library"], row)


def test_a_ruled_subject_stays_ruled_when_more_can_be_searched(tmp_path):
    space = ws.build(tmp_path)
    row = next(iter(record(space, ("dependencies.Spare-Dep", "remove")).values()))
    save_ruling(space, row, "decline", "Keep it.")
    git(tmp_path, "clone", "-q", space["consumer"], tmp_path / "elsewhere")
    assert row["id"] in findings.known(findings.load(space["mind"]), inspect(space))


def test_the_report_says_what_was_held_and_escapes_free_text(space):
    found = inspect(space)
    lead = named(found, "::nobody")
    said = finding(lead, first_commit(space), reason="<b>Old</b>\n# Not a heading @someone")
    text = report.report(findings.judge(space["library"], found, assessment(said)))
    assert "Nothing was changed, filed or deleted" in text
    assert "**Changes recommended: 0. Open questions: 1. Keep: 0.**" in text
    assert "The reviewer said **remove**" in text
    assert "deprecated before it is removed" in text
    assert "<b>" not in text and "\n# Not" not in text and "@someone" not in text
    assert "## Not assessed" in text


# --- the command line ----------------------------------------------------------------


def snapshot(space):
    """Everything a run could disturb: refs, stashes, index and files."""
    out = {}
    for name, repo in space.items():
        out[name] = (git(repo, "for-each-ref"), git(repo, "status", "--porcelain"),
                     git(repo, "stash", "list"), git(repo, "rev-parse", "HEAD"),
                     {str(p): p.read_bytes() for p in repo.rglob("*")
                      if p.is_file() and ".git" not in p.parts})
    return out


def run(space, *args):
    done = subprocess.run([sys.executable, BRAIN / "bin" / "digestion.py", *args,
                           "--mind", space["mind"]], capture_output=True, text=True, timeout=120)
    return done.returncode, done.stdout, done.stderr


def test_a_whole_cycle_changes_nothing_until_write(space, tmp_path):
    before, held = snapshot(space), tmp_path / "evidence.json"
    code, text, _ = run(space, "areas", "library")
    assert code == 0 and "never inspected" in text
    code, text, _ = run(space, "inspect", "library", "library", "--out", str(held))
    assert code == 0 and "A lead is a question" in text
    found = json.loads(held.read_text())
    said = tmp_path / "assessment.json"
    said.write_text(json.dumps(assessment(
        finding(named(found, "::nobody"), first_commit(space), "deprecate"))))
    code, text, _ = run(space, "check", str(held), str(said))
    assert code == 0 and "**Deprecate.**" in text
    code, text, _ = run(space, "check", str(held), str(said), "--json")
    assert json.loads(text)["recommendations"] == 1
    assert "use --write" in run(space, "record", str(held), str(said))[1]
    for verb in ("list", "measures"):
        assert run(space, verb)[0] == 0
    assert snapshot(space) == before
    assert run(space, "record", str(held), str(said), "--write")[0] == 0
    after = snapshot(space)
    assert after["library"] == before["library"] and after["consumer"] == before["consumer"]
    assert set(after["mind"][-1]) - set(before["mind"][-1]) == {
        str(space["mind"] / name) for name in (findings.FINDINGS_JSONL, findings.CYCLES_JSONL)}
    assert "inspected 2026-06-01, 0 files changed" in run(space, "areas", "library")[1]
    code, text, _ = run(space, "inspect", "library", "library")
    assert "Reviewed before and unchanged since" in text


def test_a_refusal_exits_one_and_says_why(space):
    code, _, error = run(space, "inspect", "nowhere", ".")
    assert code == 1 and "refused — nowhere is not in the Mind's repos.yaml" in error
    assert run(space, "handoff", "library:none")[0] == 1
