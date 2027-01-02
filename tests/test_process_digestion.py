"""Digestion (software waste orchestrator) behind the process contract. No brief runs it."""

import subprocess

import pytest

import digestion_workspace as ws
from digestion_workspace import git

import _allocate
import _brief
import _digestion_findings as findings
import _physiology
import process_digestion as pd
from _remodelling_findings import write

BRAIN = ws.BRAIN
GROWTH = "    - growth:\n      - share: 80\n      - backlog: 1\n"


def brief_of(*names):
    named = "".join(f"        - {name}\n" for name in names)
    return _brief.parse("# Batch\n- brief:\n  - goals:\n    - 1. x\n  - processes:\n" + GROWTH
                        + f"    - digestion:\n      - share: 20\n      - inspections:\n{named}")["brief"]


@pytest.fixture(scope="module")
def space(tmp_path_factory):
    return ws.build(tmp_path_factory.mktemp("process"))


def test_the_contract_agrees_with_the_registry_and_cannot_merge():
    process, entry = pd.PROCESS, _physiology.PROCESSES["digestion"]
    assert process.label() == "Digestion (software waste orchestrator)"
    assert process.executor() == "review" and process.merge_tiers() == ()
    assert process.sources() == entry["sources"] == (pd.INSPECTIONS_KEY,)
    assert _allocate.merges_nothing("digestion")
    assert entry["code"] == "agents/physiology/process_digestion.py"


def test_no_brief_can_run_it_yet(space, monkeypatch):
    tip = git(space["library"], "rev-parse", "HEAD")
    brief = brief_of(f"library library {tip}")
    assert any("brief.processes.digestion: the watcher cannot run it" in e for e in _brief.processes_errors(brief))
    records = [{"name": f"library library {tip}", "eligible": True, "reason": ""}]
    monkeypatch.setitem(_physiology.PROCESSES["digestion"], "status", "building")
    assert pd.PROCESS.admits(records, brief)[:2] == ([], [(records[0]["name"], pd.NOT_LIVE)])


def test_admission_once_live_is_only_what_the_brief_names(monkeypatch):
    monkeypatch.setitem(_physiology.PROCESSES["digestion"], "status", "live")
    good, held, other = ({"name": n, "eligible": not why, "reason": why}
                         for n, why in (("a", ""), ("b", "no checkout"), ("c", "")))
    monkeypatch.setattr(pd, "named", lambda brief: ["a", "b"])
    kept, rejected, _ = pd.PROCESS.admits([good, held, other], {})
    assert kept == [good]
    assert rejected == [("b", "no checkout"), ("c", "inspection not named by the brief")]


def test_an_inspection_needs_a_bounded_area_at_a_commit_on_main(space):
    repo = space["library"]
    tip = git(repo, "rev-parse", "HEAD")
    git(repo, "branch", "side", tip)
    side = git(repo, "commit-tree", "-p", tip, "-m", "side", f"{tip}^{{tree}}")
    cases = {
        f"library library {tip}": "",
        f"library library/config/ {tip[:12]}": "",
        f"library nowhere {tip}": "no files under nowhere",
        f"library library {side}": "the tip is not on origin/main",
        f"library library {'a' * 40}": "fetch full history",
        f"elsewhere library {tip}": "no checkout",
        f"unknown library {tip}": "not in the Mind's repos.yaml",
        "library library main": "not an inspection",
        f"library ../other {tip}": "not an inspection",
    }
    for name, reason in cases.items():
        (one,) = pd.PROCESS.report(space["mind"], brief_of(name))
        assert reason in one["reason"] and one["eligible"] is (not reason), name
    assert len(pd.PROCESS.candidates(space["mind"], brief_of(*cases))) == 2
    line = pd.PROCESS.digest_line(brief_of(f"library library {tip}"), space["mind"])
    assert line == f"Digestion: library library {tip} — can run"
    assert pd.PROCESS.digest_line(_brief.parse("- brief:\n  - goals:\n    - 1. x\n")["brief"]) == ""


def test_an_area_is_not_offered_twice_at_one_commit(tmp_path):
    space = ws.build(tmp_path)
    tip = git(space["library"], "rev-parse", "HEAD")
    row = dict.fromkeys(findings.CYCLE, 0) | {
        "id": "x", "version": 1, "repo": "library", "area": "library", "tip": tip,
        "day": "2026-06-01"}
    write(space["mind"], findings.CYCLES_JSONL, [row], findings.validate_cycle, ())
    (one,) = pd.PROCESS.report(space["mind"], brief_of(f"library library/config {tip}"))
    assert one["reason"] == "already inspected at that tip"
    first, last = pd.areas(space["mind"], "library")
    assert (first["area"], first["inspected"]) == ("test_library", None)
    assert (last["area"], last["inspected"], last["changed"]) == ("library", "2026-06-01", 0)


def test_a_large_area_is_offered_in_parts(tmp_path, monkeypatch):
    monkeypatch.setattr(pd, "AREA_FILES", 3)
    offered = {row["area"] for row in pd.areas(ws.build(tmp_path)["mind"], "library")}
    assert "library" not in offered and "library/config" in offered


def test_the_router_runs_it():
    done = subprocess.run(["bash", BRAIN / "bin" / "pyauto-brain", "digestion", "--help"],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and "It deletes nothing" in done.stdout
