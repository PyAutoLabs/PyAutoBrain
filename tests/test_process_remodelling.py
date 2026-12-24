"""Remodelling (architecture orchestrator) behind the process contract."""

import subprocess
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import _allocate
import _physiology
import process_remodelling as pr

sys.path.pop(0)
import _brief  # noqa: E402 — the contract put the batch directory on the path

A, B = "a" * 40, "b" * 40
GROWTH = "    - growth:\n      - share: 80\n      - backlog: 1\n"


def brief_of(*reviews, extra=""):
    named = "".join(f"        - {review}\n" for review in reviews)
    block = f"    - remodelling:\n      - share: 20\n      - reviews:\n{named}{extra}"
    text = f"# Batch\n- brief:\n  - goals:\n    - 1. x\n  - processes:\n{GROWTH}{block}"
    return _brief.parse(text)["brief"]


def git(repo, *args):
    identity = ("-c", "user.name=Replay", "-c", "user.email=test@example.org")
    command = ["git", "-C", repo, *identity, *args]
    return subprocess.check_output(command, text=True).strip()


@pytest.fixture
def workspace(tmp_path):
    """A Mind beside one library: three commits on main and one off it."""
    mind, repo = tmp_path / "PyAutoMind", tmp_path / "library_a"
    mind.mkdir()
    (mind / "repos.yaml").write_text(
        "repos:\n  library_a:\n    github: example-org/library_a\n"
        "  library_b:\n    github: example-org/library_b\n"
    )
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    commits = []
    for n in range(3):
        git(repo, "commit", "-q", "--allow-empty", "-m", str(n))
        commits.append(git(repo, "rev-parse", "HEAD"))
    git(repo, "update-ref", "refs/remotes/origin/main", commits[-1])
    git(repo, "checkout", "-q", "-b", "side", commits[0])
    git(repo, "commit", "-q", "--allow-empty", "-m", "side")
    return mind, repo, [*commits, git(repo, "rev-parse", "HEAD")]


def test_the_contract_agrees_with_the_registry_and_cannot_merge():
    process, entry = pr.PROCESS, _physiology.PROCESSES["remodelling"]
    assert process.label() == "Remodelling (architecture orchestrator)"
    assert process.executor() == entry["executor"] == "review"
    assert process.sources() == entry["sources"] == (pr.REVIEWS_KEY,)
    assert process.merge_tiers() == ()
    assert _allocate.merges_nothing("remodelling")
    assert entry["code"] == "agents/physiology/process_remodelling.py"


def test_a_brief_opts_in_by_naming_reviews_in_the_block():
    good = brief_of(f"library_a {A}..{B}")
    assert _brief.processes_errors(good) == []
    for brief, message in (
        (brief_of(), "missing or empty"),
        (brief_of(f"library_a {A}..{B}", extra="      - tasks:\n        - x.md\n"),
         "takes reviews, not Mind tasks"),
        (_brief.parse(f"- brief:\n  - processes:\n{GROWTH}      - reviews:\n        - x\n")["brief"],
         "only a Remodelling block names reviews"),
        (_brief.parse("- brief:\n  - goals:\n    - 1. x\n  - processes:\n    - growth:\n"
                      "      - share: 10\n  - reviews:\n    - x\n")["brief"],
         "brief.reviews: not beside"),
    ):
        assert any(message in e for e in _brief.processes_errors(brief)), message
    assert not _brief.takes_mind_tasks("remodelling")


def test_named_reviews_are_read_in_order_and_checked():
    good = f"library_a {A}..{B}"
    assert pr.named(brief_of(good, f"library_b {A[:12]}..{B[:12]}"))[0] == good
    assert pr.scope_errors(brief_of(good)) == []
    for reviews, message in (
        ((), "missing or empty"),
        (("library_a main..HEAD",), "with commit IDs"),
        ((f"../library_a {A}..{B}",), "with commit IDs"),
        ((good, f"library_a {B}..{A}"), "named twice"),
    ):
        (error,) = pr.scope_errors(brief_of(*reviews))
        assert message in error


def test_other_briefs_are_untouched(tmp_path):
    text = f"# Batch\n- brief:\n  - goals:\n    - 1. x\n  - processes:\n{GROWTH}"
    brief = _brief.parse(text)["brief"]
    assert pr.named(brief) == pr.scope_errors(brief) == []
    assert pr.PROCESS.candidates(tmp_path, brief) == []
    assert pr.PROCESS.digest_line(brief, tmp_path) == ""
    assert not pr.PROCESS.owns(brief)


def test_a_review_runs_only_on_a_known_range_of_main(workspace):
    mind, repo, (first, second, third, side) = workspace
    cases = {
        f"library_a {first}..{third}": "",
        f"library_a {first[:12]}..{second[:12]}": "",
        f"library_a {third}..{first}": "the base is not behind the tip",
        f"library_a {first}..{first}": "the range is empty",
        f"library_a {first}..{side}": "the tip is not on origin/main",
        f"library_a {A}..{third}": "fetch full history",
        f"library_b {first}..{third}": "no checkout",
        f"Elsewhere {first}..{third}": "not in the Mind's repos.yaml",
    }
    for name, reason in cases.items():
        (review,) = pr.PROCESS.report(mind, brief_of(name))
        assert reason in review["reason"] and review["eligible"] is (not reason), name
    (review,) = pr.PROCESS.candidates(mind, brief_of(f"library_a {first[:12]}..{third[:12]}"))
    assert (review["base"], review["tip"], review["repo"]) == (first, third, str(repo))


def test_only_named_reviews_that_can_run_are_admitted(workspace, monkeypatch):
    mind, _, (first, _, third, _) = workspace
    brief = brief_of(f"library_a {first}..{third}")
    records = pr.PROCESS.report(mind, brief)
    other = {**records[0], "name": "library_b x"}
    unable = {**records[0], "eligible": False, "reason": "no checkout"}
    kept, rejected, _ = pr.PROCESS.admits([records[0], other, unable], brief)
    assert kept == [records[0]]
    assert [why for _, why in rejected] == ["review not named by the brief", "no checkout"]
    entry = {**_physiology.PROCESSES["remodelling"], "status": "building"}
    monkeypatch.setattr(pr.Remodelling, "entry", lambda self: entry)
    assert pr.PROCESS.admits(records, brief)[:2] == ([], [(records[0]["name"], pr.NOT_LIVE)])


def test_a_completed_review_is_not_repeated_and_the_next_starts_there(workspace):
    mind, repo, (first, second, third, _) = workspace
    name = f"library_a {first[:12]}..{second[:12]}"
    (mind / "batches").mkdir()
    record = mind / "batches" / "2026-12-23-am.md"
    record.write_text(f"- {name} — not run: other work was waiting\n")
    assert pr.reviewed(mind, "library_a") == []
    assert pr.PROCESS.report(mind, brief_of(name))[0]["eligible"]
    record.write_text(f"- {name} — completed: 0 proposed, 0 deferred, 0 preserved\n")
    assert pr.PROCESS.report(mind, brief_of(name))[0]["reason"] == "already reviewed to that tip"
    planned, covers = pr.plan(mind, "library_a")
    assert planned == f"library_a {second[:12]}..{third[:12]}"
    assert covers == "1 commits, 0 leads"
    assert pr.PROCESS.report(mind, brief_of(planned))[0]["eligible"]


def test_planning_says_why_there_is_nothing(workspace, capsys):
    mind, _, (_, _, third, _) = workspace
    (mind / "batches").mkdir()
    (mind / "batches" / "a.md").write_text(
        f"- library_a {'0' * 12}..{third[:12]} — completed: none\n")
    assert pr.main(["--mind", str(mind), "library_a", "library_b"]) == 0
    fit, lens = capsys.readouterr().out.splitlines()
    assert "nothing to review: the range is empty" in fit and "no checkout" in lens


def test_the_digest_says_what_each_named_review_waits_for(workspace):
    mind, _, (first, _, third, _) = workspace
    brief = brief_of(f"library_a {first}..{third}", f"library_b {first}..{third}")
    lines = pr.PROCESS.digest_line(brief, mind).splitlines()
    assert lines[0].endswith("can run") and "no checkout" in lines[1]


def test_completed_reviews_are_read_from_the_minds_main(workspace):
    mind, _, (first, second, _, _) = workspace
    git(mind, "init", "-q", "-b", "main")
    (mind / "batches").mkdir()
    record = mind / "batches" / "2026-12-23-am.md"
    record.write_text("nothing yet\n")
    git(mind, "add", "-A")
    git(mind, "commit", "-qm", "before")
    git(mind, "update-ref", "refs/remotes/origin/main", "HEAD")
    assert pr.reviewed(mind, "library_a") == []
    record.write_text(f"- library_a {first[:12]}..{second[:12]} — completed: none\n")
    git(mind, "commit", "-qam", "digest")
    git(mind, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(mind, "reset", "-q", "--hard", "HEAD~1")
    git(mind, "config", "grep.lineNumber", "true")
    git(mind, "config", "color.ui", "always")
    assert pr.reviewed(mind, "library_a") == [second[:12]]
