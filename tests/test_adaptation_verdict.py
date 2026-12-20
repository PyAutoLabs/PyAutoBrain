"""Adaptation's verdict proposals and the human's ruling (autonomous-orchestrators,
phase 15e).

When merged results meet a campaign card's `stop:`, the campaign step worker
drafts a PROPOSAL (`process_adaptation.propose`): an unindexed
`proposals/<id>.md` in the board organ, a proposal PR that also sets the
campaign to `awaiting-ruling`, and a Mind step row parked at
`awaiting-ruling`. The human's /prm merge of that PR is reading, not ruling.
Only the human's ruling, recorded in their own words with its source
(`process_adaptation.rule`), becomes `decisions/<id>.md` with `Kind: verdict`,
indexed in `decisions.yaml` on the day the human ruled. /prm's close-out of the
verdict PR resumes the campaign.

The board trees are temporary copies built around each organ's OWN validator
package (`pulse/` or `insight/`, copied from the organ checkout beside this
Brain), so every proposal and verdict here passes the check the organ's CI
runs. Fake mode only: no git remote, no GitHub, no RAL.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

import _shift_fixtures as sf
from _shift_fixtures import NOW, git
import _mind_writer as mw  # noqa: E402
import _orchestrator as orch  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import process_adaptation as pa  # noqa: E402
import test_adaptation_step_executor as tse  # noqa: E402 — the 15d shift fixtures
import test_physiology_adaptation as tpa  # noqa: E402 — the 15c board fixtures

ORGANS = {"pulse": BRAIN.parent / "PyAutoPulse", "insight": BRAIN.parent / "PyAutoInsight"}
needs_organs = pytest.mark.skipif(
    not all((ORGANS[o] / pa.PACKAGES[o] / "decisions.py").is_file() for o in ORGANS),
    reason="needs the PyAutoPulse and PyAutoInsight checkouts beside this Brain")


def _owner() -> str:
    """The GitHub owner the organs' validators require in a decision URL,
    read from the validator's own source (no owner is written here)."""
    src = (ORGANS["pulse"] / "pulse" / "decisions.py").read_text()
    return re.search(r'r"/([\w.-]+)/\(PyAutoPulse\|PyAutoInsight\)/blob', src).group(1)


def _repos_yaml() -> str:
    owner = _owner()
    return (tse.REPOS_YAML.replace("example-org/PyAutoPulse", f"{owner}/PyAutoPulse")
            .replace("example-org/PyAutoInsight", f"{owner}/PyAutoInsight"))


def _equip(root: Path, organ: str) -> Path:
    """Give a fixture board its organ's validator package, an empty
    decision index and the proposals/ folder."""
    pkg = pa.PACKAGES[organ]
    shutil.copytree(ORGANS[organ] / pkg, root / pkg,
                    ignore=shutil.ignore_patterns("__pycache__"))
    (root / "decisions").mkdir(exist_ok=True)
    (root / "proposals").mkdir(exist_ok=True)
    shutil.copy(ORGANS[organ] / "proposals" / "README.md", root / "proposals" / "README.md")
    (root / "decisions.yaml").write_text("# Human decisions only.\ndecisions: []\n")
    return root


def _card(proposer="profiling-conductor", routes=("pulse",)) -> dict:
    return {**tse.LOCAL_CARD, "proposer": proposer, "routes": list(routes)}


def _body(card: dict, target: str) -> str:
    return ("```yaml\n" + yaml.safe_dump({"card": card}) + "```\n\n"
            f"Target: {target}\n\n# Task\n\nMeasure.\n")


# The replay: likelihood-lifecycle phase 6 follow-up, Delaunay roughness vs
# Hilbert image-mesh adaption, ruled by the human on 2026-11-02.
P6_CAMPAIGN, P6_TASK = "lifecycle-p6", "delaunay-hilbert"
P6_STEP = pa.step_id("pulse", P6_CAMPAIGN, P6_TASK)
P6_CARD = {**_card(), "hypothesis": "Better Hilbert image-mesh adaption removes the "
           "finite-difference roughness of the Delaunay likelihood.",
           "protocol": "A setting passes if the central difference plateaus against the "
           "autodiff gradient over the step sweep; frozen before the probe.",
           "stop": "Every Hilbert setting in the sweep is measured on both Delaunay cells."}
P6_EVIDENCE = ["proj_tools/results/p6/hilbert_probe.json",
               "proj_tools/results/p6/hilbert_summary.txt"]
P6_REASONING = (
    "Fourteen A100 configurations, all exit 0. No Hilbert setting (500 or 2500 pixels, "
    "weight_power 1 or 6, floor 0 or 1e-3, no edge pixels) gives a finite-difference "
    "plateau on imaging/delaunay or delaunay_nn. More pixels raise the triangle-flip rate, "
    "and the log-likelihood jumps coincide with flips above chance. Against the frozen "
    "protocol the hypothesis fails: the roughness is intrinsic to the Delaunay mesh.\n\n"
    "Proposed verdict: accept the measurements as they stand; no follow-up campaign.")
P6_RULING = "I accept them, no follow up."


def _p6(tmp_path: Path, routes=("pulse",)) -> Path:
    """A Mind with a Pulse board carrying the phase 6 campaign (and an
    Insight board), both equipped with their validators."""
    card = {**P6_CARD, "routes": list(routes)}
    tpa._board(tmp_path / "PyAutoPulse", [tpa._camp(P6_CAMPAIGN)],
               [tpa._task(P6_TASK, P6_CAMPAIGN)], {P6_TASK: _body(card, "proj_tools")})
    tpa._board(tmp_path / "PyAutoInsight", [tpa._camp("hard")], [tpa._task("phase1", "hard")],
               {"phase1": _body(_card("samplers-faculty", ["insight"]), tse.PRODUCER)})
    _equip(tmp_path / "PyAutoPulse", "pulse")
    _equip(tmp_path / "PyAutoInsight", "insight")
    mind = tmp_path / "PyAutoMind"
    mind.mkdir(exist_ok=True)
    (mind / "repos.yaml").write_text(_repos_yaml())
    (mind / "active.md").write_text("# Active\n")
    return mind


def _copy(src: Path, dst: Path) -> Path:
    """A board "worktree": a copy of the board as main has it."""
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
    return dst


def _merge(wt: Path, board: Path, paths: list[str]) -> None:
    """The human's test merge of a board PR: its files land on the board."""
    for rel in paths:
        (board / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(wt / rel, board / rel)


def _apply(mind: Path, ops: list[dict]) -> None:
    """What the one Mind writer does with the ops, on a plain Mind dir."""
    for op in ops:
        path = mind / op["path"]
        if op["op"] == "write":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(op["text"])
        elif op["op"] == "append":
            path.write_text(path.read_text() + op["text"])
        elif op["op"] == "edit":
            path.write_text(mw.edit_text(path.read_text(), op["path"], op["old"], op["new"]))
        else:
            raise AssertionError(op)


def _propose_p6(mind: Path, tmp_path: Path, **kw) -> tuple[dict, Path]:
    wt = _copy(tmp_path / "PyAutoPulse", tmp_path / "wt_proposal")
    res = pa.propose(P6_STEP, mind, worktree=wt, title="Delaunay roughness is intrinsic; "
                     "accept the Hilbert sweep", evidence=P6_EVIDENCE, reasoning=P6_REASONING,
                     slug="pulse-lifecycle-p6-delaunay-hilbert-20261102-0900", fake=True,
                     day="2026-11-02", **kw)
    return res, wt


def _indexed(tree: Path, organ: str) -> list[dict]:
    data, why = pa.organ_check(tree, organ)
    assert not why, why
    return data["decisions"]


def _proposed(tree: Path, organ: str) -> list[str]:
    data, why = pa.organ_check(tree, organ)
    assert not why, why
    return data["proposals"]


def _ruled_p6(tmp_path: Path, routes=("pulse",)):
    """The replay up to a merged proposal: (mind, proposal result)."""
    mind = _p6(tmp_path, routes)
    res, wt = _propose_p6(mind, tmp_path)
    assert res["ok"], res
    _apply(mind, res["ops"])
    _merge(wt, tmp_path / "PyAutoPulse", [f"proposals/{res['proposal']}.md", "campaigns.yaml"])
    return mind, res


# --- the witness: a replay goes proposal → ruling → indexed verdict ------------------

@needs_organs
def test_witness_the_phase6_replay_proposes_then_the_ruling_indexes_a_verdict(tmp_path):
    """Replaying likelihood-lifecycle phase 6: the proposal passes Pulse's
    `proposals()`, is absent from `decisions.yaml`, and parks the campaign;
    the human's ruling ("I accept them, no follow up.", chat 2026-11-02)
    becomes an indexed `kind: verdict` dated 2026-11-02 with the ruling
    verbatim, and the proposal stays unindexed."""
    mind = _p6(tmp_path)
    res, wt = _propose_p6(mind, tmp_path)
    assert res["ok"], res
    pid = res["proposal"]
    assert pid == "lifecycle-p6-delaunay-hilbert"
    # The organ's own validator lists it; the index does not hold it.
    assert pid in _proposed(wt, "pulse")
    assert pid not in {d["id"] for d in _indexed(wt, "pulse")}
    assert pid not in (wt / "decisions.yaml").read_text()
    text = (wt / "proposals" / f"{pid}.md").read_text()
    assert "Proposer: profiling-conductor\n" in text
    assert f"Evidence: {' '.join(P6_EVIDENCE)}\n" in text
    assert "no follow-up campaign" in text and "profiling conductor" in text
    assert pa.campaign_status_in((wt / "campaigns.yaml").read_text(),
                                 P6_CAMPAIGN) == "awaiting-ruling"
    # The PR is prepared, never run (fake); its branch is the row's.
    assert res["pr"].startswith(f"https://github.com/{_owner()}/PyAutoPulse/pull/")
    assert ["git", "push", "-q", "-u", "origin",
            "adaptation/pulse-lifecycle-p6-delaunay-hilbert-20261102-0900"] in res["commands"]
    assert not any("merge" in c for cmd in res["commands"] for c in cmd)
    # The Mind row parks at awaiting-ruling, naming the proposal and its PR.
    assert not res["queued"]
    row = res["ops"][1]["text"]
    assert "- status: awaiting-ruling\n" in row and f"- workspace-pr: {res['pr']}\n" in row
    assert f"- proposal: PyAutoPulse/proposals/{pid}.md\n" in row
    assert "- repos:" not in row
    assert mw.pr_key_errors(row) == []

    # The proposal PR merged (read), the row recorded; the human rules.
    _apply(mind, res["ops"])
    _merge(wt, tmp_path / "PyAutoPulse", [f"proposals/{pid}.md", "campaigns.yaml"])
    wt2 = _copy(tmp_path / "PyAutoPulse", tmp_path / "wt_verdict")
    gh = tse.FakeGh(tse.MERGED)
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", mind=mind, worktree=wt2, gh=gh,
                  status="complete", fake=True)
    assert out["ok"], out
    assert out["day"] == "2026-11-02"
    vid = "lifecycle-p6-delaunay-hilbert-verdict"
    [entry] = [d for d in _indexed(wt2, "pulse") if d["id"] == vid]
    assert entry == {"id": vid, "kind": "verdict", "date": "2026-11-02",
                     "campaign": P6_CAMPAIGN}
    record = (wt2 / "decisions" / f"{vid}.md").read_text()
    assert "\nKind: verdict\n" in record and "Decision source: chat 2026-11-02\n" in record
    assert f"## Ruling\n\n{P6_RULING}\n" in record
    # The proposal is kept, names its verdict, and is still never indexed.
    assert pid in _proposed(wt2, "pulse")
    assert pid not in {d["id"] for d in _indexed(wt2, "pulse")}
    assert f"Verdict: decisions/{vid}.md\n" in (wt2 / "proposals" / f"{pid}.md").read_text()
    assert pa.campaign_status_in((wt2 / "campaigns.yaml").read_text(),
                                 P6_CAMPAIGN) == "complete"
    # Only the proposal PR's merge state was read; the verdict PR is prepared.
    assert [a[:2] for a, _ in gh.calls] == [["pr", "view"]]
    assert len(out["prs"]) == 1 and out["prs"][0] != res["pr"]
    [op] = out["ops"]
    assert op["op"] == "edit" and op["old"] in (mind / "active.md").read_text()
    assert "- status: awaiting-merge\n" in op["new"]
    assert f"- verdict: PyAutoPulse/decisions/{vid}.md\n" in op["new"]

    # /prm merges the verdict PR; resume closes it with the verdict link.
    _apply(mind, out["ops"])
    gh2 = tse.FakeGh(tse.MERGED)
    done = pa.resume(P6_STEP, mind, gh=gh2, body_dir=tmp_path / "bodies")
    assert done["ok"], done
    assert done["pr"] == out["prs"][0]
    assert [c[0][2] for c in gh2.calls if c[0][:2] == ["pr", "view"]] == [out["prs"][0]]
    assert done["verdict"] == (f"https://github.com/{_owner()}/PyAutoPulse/blob/main/"
                               f"decisions/{vid}.md")
    body = Path(done["body"]).read_text()
    assert f"- verdict: {done['verdict']}\n" in body
    num = lambda u: u.rsplit("/", 1)[1]   # noqa: E731
    assert f"--pr PyAutoPulse#{num(res['pr'])} PyAutoPulse#{num(out['prs'][0])} " \
        in done["close"]


# --- a proposal is never indexed ---------------------------------------------------------

@needs_organs
def test_a_proposal_whose_id_is_indexed_is_refused_and_rolled_back(tmp_path):
    mind = _p6(tmp_path)
    board = tmp_path / "PyAutoPulse"
    pid = "lifecycle-p6-delaunay-hilbert"
    (board / "decisions" / f"{pid}.md").write_text(f"# Old\n\nDate: 2026-10-01\n")
    (board / "decisions.yaml").write_text(
        "decisions:\n" + pa._index_entry({
            "id": pid, "title": "Old", "date": "2026-10-01",
            "url": f"https://github.com/{_owner()}/PyAutoPulse/blob/main/decisions/{pid}.md"}))
    before = (board / "campaigns.yaml").read_text()
    res, wt = _propose_p6(mind, tmp_path)
    assert not res["ok"] and "a proposal is never a decision" in res["why"], res
    assert not (wt / "proposals" / f"{pid}.md").exists()
    assert (wt / "campaigns.yaml").read_text() == before
    assert res["ops"] == [] and res["commands"] == []


@needs_organs
def test_a_board_without_its_validator_fails_closed_and_rolls_back(tmp_path):
    mind = _p6(tmp_path)
    shutil.rmtree(tmp_path / "PyAutoPulse" / "pulse")
    before = (tmp_path / "PyAutoPulse" / "campaigns.yaml").read_text()
    res, wt = _propose_p6(mind, tmp_path)
    assert not res["ok"] and "fail closed" in res["why"], res
    assert list((wt / "proposals").glob("*.md")) == [wt / "proposals" / "README.md"]
    assert (wt / "campaigns.yaml").read_text() == before


@needs_organs
def test_a_second_proposal_of_a_ruled_campaign_names_its_verdict(tmp_path):
    """PyAutoBrain#880 finding 3: after a ruling the campaign may run again;
    a later proposal with the same id names the earlier verdict, not
    "already exists"."""
    mind = _p6(tmp_path)
    res, wt = _propose_p6(mind, tmp_path)
    assert res["ok"], res
    prop = wt / "proposals" / f"{res['proposal']}.md"
    prop.write_text(prop.read_text().replace(
        "Evidence:", "Verdict: decisions/lifecycle-p6-delaunay-hilbert-verdict.md\nEvidence:"))
    res2 = pa.propose(P6_STEP, mind, worktree=wt, title="again", evidence=P6_EVIDENCE,
                      reasoning="r", fake=True)
    assert not res2["ok"] and "was already ruled on: its verdict is PyAutoPulse/decisions/" \
        "lifecycle-p6-delaunay-hilbert-verdict.md" in res2["why"], res2
    assert "--proposal-id" in res2["why"]


@pytest.mark.parametrize("kw, why", [
    ({"evidence": []}, "needs evidence"),
    ({"evidence": ["not a link"]}, "https URLs or repo paths"),
    ({"reasoning": "  "}, "needs its reasoning"),
    ({"title": ""}, "needs a title"),
])
def test_propose_refuses_without_evidence_reasoning_or_title(tmp_path, kw, why):
    args = {"title": "t", "evidence": P6_EVIDENCE, "reasoning": "r", **kw}
    res = pa.propose(P6_STEP, tmp_path, worktree=tmp_path, fake=True, **args)
    assert not res["ok"] and why in res["why"], res


# --- the ruling's refusals ---------------------------------------------------------------

@needs_organs
@pytest.mark.parametrize("ruling, source, why", [
    ("", "chat 2026-11-02", "the ruling is empty"),
    ("   ", "chat 2026-11-02", "the ruling is empty"),
    (P6_RULING, "", "--source must be"),
    (P6_RULING, "chat yesterday", "--source must be"),
    (P6_RULING, "https://example.org/somewhere", "--source must be"),
])
def test_rule_refuses_an_empty_ruling_or_a_missing_source(tmp_path, ruling, source, why):
    mind, _ = _ruled_p6(tmp_path)
    wt = _copy(tmp_path / "PyAutoPulse", tmp_path / "wt_v")
    gh = tse.FakeGh(tse.MERGED)
    out = pa.rule(P6_STEP, ruling, source, mind=mind, worktree=wt, gh=gh, status="complete",
                  fake=True)
    assert not out["ok"] and why in out["why"], out
    assert not list((wt / "decisions").glob("*.md")) and gh.calls == []
    assert "verdict" not in (wt / "decisions.yaml").read_text()


@needs_organs
@pytest.mark.parametrize("projects", [None, "dormant", "active-other"])
def test_rule_refuses_cortex_without_a_live_row(tmp_path, projects):
    mind, _ = _ruled_p6(tmp_path)
    cortex = tmp_path / "PyAutoCortex"
    cortex.mkdir()
    if projects == "dormant":
        (cortex / "projects.yaml").write_text("proj_tools:\n  status: dormant\n")
    elif projects == "active-other":
        (cortex / "projects.yaml").write_text("proj_other:\n  status: active\n")
    wt = _copy(tmp_path / "PyAutoPulse", tmp_path / "wt_v")
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", mind=mind, worktree=wt,
                  cortex="Delaunay roughness is intrinsic.", roots={"cortex": cortex},
                  gh=tse.FakeGh(tse.MERGED), status="complete", fake=True)
    assert not out["ok"] and "no live Cortex row" in out["why"], out
    assert not list((wt / "decisions").glob("*.md"))


@needs_organs
def test_rule_returns_the_cortex_line_only_with_a_live_row(tmp_path):
    mind, _ = _ruled_p6(tmp_path)
    cortex = tmp_path / "PyAutoCortex"
    cortex.mkdir()
    (cortex / "projects.yaml").write_text("proj_tools:\n  status: active\n")
    wt = _copy(tmp_path / "PyAutoPulse", tmp_path / "wt_v")
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", mind=mind, worktree=wt,
                  cortex="Delaunay roughness is intrinsic.", roots={"cortex": cortex},
                  gh=tse.FakeGh(tse.MERGED), status="complete", fake=True)
    assert out["ok"], out
    assert out["cortex"]["line"] == "Delaunay roughness is intrinsic."
    assert out["cortex"]["project"] == "proj_tools"


@needs_organs
@pytest.mark.parametrize("view, rc", [({"state": "OPEN"}, 0), (None, 1)])
def test_rule_refuses_until_the_proposal_pr_is_merged(tmp_path, view, rc):
    mind, _ = _ruled_p6(tmp_path)
    wt = _copy(tmp_path / "PyAutoPulse", tmp_path / "wt_v")
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", mind=mind, worktree=wt,
                  gh=tse.FakeGh(view, rc), status="complete", fake=True)
    assert not out["ok"] and "proposal PR must be merged" in out["why"], out
    assert not list((wt / "decisions").glob("*.md"))


@needs_organs
def test_resume_refuses_an_awaiting_ruling_row_without_reading_github(tmp_path):
    mind, res = _ruled_p6(tmp_path)
    gh = tse.FakeGh(tse.MERGED)
    out = pa.resume(P6_STEP, mind, gh=gh, body_dir=tmp_path / "b")
    assert not out["ok"] and "means the human read it, not ruled" in out["why"], out
    assert gh.calls == []
    assert pa.find_step(mind, P6_STEP)["status"] == "awaiting-ruling"


# --- the cross-link when the card routes to both boards ---------------------------------

@needs_organs
def test_a_card_routed_to_both_boards_cross_links_the_verdict(tmp_path):
    mind, res = _ruled_p6(tmp_path, routes=("pulse", "insight"))
    wt = _copy(tmp_path / "PyAutoPulse", tmp_path / "wt_v")
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", mind=mind, worktree=wt,
                  gh=tse.FakeGh(tse.MERGED), status="complete", fake=True)
    assert not out["ok"] and "--other-worktree" in out["why"]
    other = _copy(tmp_path / "PyAutoInsight", tmp_path / "wt_x")
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", mind=mind, worktree=wt,
                  other_worktree=other, gh=tse.FakeGh(tse.MERGED), status="complete",
                  fake=True)
    assert out["ok"], out
    [xlink] = _indexed(other, "insight")
    assert xlink["id"] == "lifecycle-p6-delaunay-hilbert-verdict"
    assert xlink["kind"] is None                  # a plain entry, never kind: verdict
    assert "/PyAutoPulse/blob/main/decisions/" in (other / "decisions.yaml").read_text()
    assert len(out["prs"]) == 2 and "PyAutoInsight" in out["prs"][1]
    # /prm: resume waits on BOTH the verdict PR and the cross-link PR.
    _apply(mind, out["ops"])

    class Half(tse.FakeGh):
        def __call__(self, argv, stdin=None):
            if argv[:2] == ["pr", "view"] and argv[2] == out["prs"][1]:
                self.calls.append((list(argv), stdin))
                return subprocess.CompletedProcess(argv, 0, json.dumps({"state": "OPEN"}), "")
            return super().__call__(argv, stdin)

    half = pa.resume(P6_STEP, mind, gh=Half(tse.MERGED), body_dir=tmp_path / "b")
    assert not half["ok"] and out["prs"][1] in half["why"], half
    full = pa.resume(P6_STEP, mind, gh=tse.FakeGh(tse.MERGED), body_dir=tmp_path / "b")
    assert full["ok"], full
    assert f"- cross-link-pr: {out['prs'][1]}\n" in Path(full["body"]).read_text()


def test_the_ruling_digest_line_names_the_proposal_pr(tmp_path):
    mind = tpa.boards(tmp_path)
    pr = "https://github.com/example-org/PyAutoInsight/pull/5"
    (mind / "active.md").write_text(
        "# Active\n\n## insight-hard-phase1-20261104-0900\n"
        "- adaptation-step: insight/hard/phase1\n- status: awaiting-ruling\n"
        "- proposal: PyAutoInsight/proposals/hard-phase1.md\n"
        f"- workspace-pr: {pr}\n- prompt: active/insight-hard-phase1-20261104-0900.md\n")
    line = pa.PROCESS.digest_line(tpa._brief_naming("hard"), mind)
    assert f"your ruling on {pr}" in line
    assert "pyauto-brain adaptation rule insight-hard-phase1" in line
    [rec] = [r for r in pa.PROCESS.report(mind, tpa._brief_naming("hard"))
             if r["task"] == "phase1"]
    assert not rec["eligible"] and "awaiting-ruling" in rec["reason"]


def test_the_cli_rule_refuses_without_a_source(tmp_path, capsys):
    sys.path.insert(0, str(BRAIN / "bin"))
    import adaptation as cli  # noqa: E402
    rc = cli.main(["rule", "x", "--ruling", "yes", "--worktree", str(tmp_path),
                   "--status", "active", "--mind", str(tmp_path)])
    assert rc == 1 and "--source must be" in capsys.readouterr().out


# The watcher's tick never proposes, rules, withdraws or resumes: behavioural,
# in test_adaptation_verdict_review_fixes.py (PyAutoBrain#880 finding 10).


# --- the fake-shift witness ------------------------------------------------------------

class VerdictSpawner(tse.StepSpawner):
    """The 15d step worker stub, plus the "stop met → draft a proposal"
    branch: in `propose` mode it runs `adaptation propose` against a board
    worktree (fake mode) and ends at the proposal PR and its queued row."""

    def __init__(self, producer: Path, mind: Path, wt: Path):
        super().__init__(producer, mind)
        self.wt, self.mode, self.proposals = wt, "results", []

    def spawn(self, task, prompt_path, lease_dir, campaign=None, **kw):
        if self.mode != "propose":
            return super().spawn(task, prompt_path, lease_dir, campaign=campaign, **kw)
        self.calls.append((task, campaign))
        ledger = Path(lease_dir).parent / mw.LEDGER_DIR
        res = pa.propose(task, self.mind, worktree=self.wt, title="Setting A is named",
                         evidence=[tse.PR], reasoning="The merged rows name setting A, "
                         "judged by the samplers faculty criteria.", slug=campaign["slug"],
                         ledger_dir=ledger, fake=True)
        assert res["ok"] and res["queued"], res
        self.proposals.append(res)
        self.commands += res["commands"]
        self.states[res["pr"]] = {"state": "OPEN", "mergedAt": "", "mergedBy": "",
                                  "labels": []}
        Path(lease_dir, f"{task}.proof.md").write_text(f"#### {task} — {res['pr']}\n")
        Path(lease_dir, f"{task}.done").write_text(res["pr"] + "\n")
        return {"pid": 0, "session_id": None, "worktree": None}


@needs_organs
@sf.needs_ledger_merge
def test_witness_a_fake_shift_parks_at_awaiting_ruling_and_the_ruling_resumes(
        tmp_path, monkeypatch):
    """The 15e Witness as a fake shift (`PYAUTO_ORCHESTRATOR_FAKE`): card →
    results PR → test merge → resume → the next pick drafts a proposal PR →
    the campaign parks at `awaiting-ruling` and is not picked again (even
    after the proposal PR merges) → a ruling → verdict PR → test merge →
    resume → the campaign is picked again. No agent merges anything."""
    monkeypatch.setenv("PYAUTO_ORCHESTRATOR_FAKE", "1")
    bare, canon = sf.ledger_mind(tmp_path, monkeypatch)
    (canon / "repos.yaml").write_text(_repos_yaml())
    (canon / "active.md").write_text("# Active\n")
    (canon / "queue.md").write_text("# Queue\n")
    sf.push(canon)
    tse._boards(tmp_path)
    board = _equip(tmp_path / "PyAutoInsight", "insight")
    _equip(tmp_path / "PyAutoPulse", "pulse")
    producer = tmp_path / tse.PRODUCER
    producer.mkdir()
    git(producer, "init", "-q", "-b", "main")
    (producer / "README.md").write_text("producer\n")
    git(producer, "add", "-A")
    git(producer, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q",
        "-m", "seed")
    home = tmp_path / "home"
    sp = VerdictSpawner(producer, canon, tmp_path / "wt_insight")
    step = "insight-hard-phase1"

    def brief(name):
        b = tmp_path / f"{name}.md"
        b.write_text(tse.BRIEF.format(half=name, issue=tse.ISSUE))
        return b

    def tick(minutes, b):
        return orch.tick(b, canon, home=home, now=NOW + _dt.timedelta(minutes=minutes),
                         spawner=sp, agents=tse._Agents(), health=lambda u: "HEALTHY",
                         tokens=lambda sid: 0)

    def close(slug):
        """What `lifecycle.py close --apply` does to the row and prompt."""
        git(canon, "pull", "-q", "--ff-only", "origin", "main")
        head, _, rest = (canon / "active.md").read_text().partition(f"## {slug}")
        tail = rest.split("\n## ", 1)
        (canon / "active.md").write_text(head.rstrip() + "\n"
                                         + ("\n## " + tail[1] if len(tail) > 1 else ""))
        (canon / "active" / f"{slug}.md").unlink()
        sf.push(canon, f"close {slug}")

    # 1. Results step (15d): picked, reaped, merged, resumed, closed.
    am = brief("am")
    assert [s["task"] for s in tick(0, am)["spawned"]] == [step]
    tick(1, am)
    sp.states[tse.PR] = {"state": "MERGED", "mergedAt": "2026-11-04T12:00:00Z",
                         "mergedBy": "human", "labels": []}
    git(canon, "pull", "-q", "--ff-only", "origin", "main")
    assert pa.resume(step, canon, gh=tse.FakeGh(tse.MERGED), body_dir=tmp_path / "b")["ok"]
    close("insight-hard-phase1-20261104-0900")
    git(producer, "checkout", "-q", "main")

    # 2. The next pick finds the stop met and drafts the proposal PR.
    _copy(board, sp.wt)
    sp.mode = "propose"
    pm = brief("pm")
    r = tick(2, pm)
    assert [s["task"] for s in r["spawned"]] == [step], r
    [prop] = sp.proposals
    assert prop["slug"] == "insight-hard-phase1-20261104-0902"
    tick(3, pm)
    c = orch.read_counters(orch.slot_dir(pm, home))
    assert c["outcomes"][step]["prs"] == [prop["pr"]]
    assert "never merged unattended" in c["closeouts"][prop["pr"]]["why"]
    active = git(canon, "show", "origin/main:active.md").stdout
    assert "## insight-hard-phase1-20261104-0902\n" in active
    assert "- status: awaiting-ruling\n" in active
    assert f"- workspace-pr: {prop['pr']}\n" in active
    # The proposal is not a decision, in the worktree the PR carries.
    assert prop["proposal"] in _proposed(sp.wt, "insight")
    assert _indexed(sp.wt, "insight") == []

    # 3. Parked at awaiting-ruling: a later shift does not pick it, before or
    #    after the human's /prm merge of the proposal PR (read, not ruled).
    eve = brief("eve")
    assert tick(4, eve)["spawned"] == []
    gate = orch.read_counters(orch.slot_dir(eve, home))["backlog_gates"]["origin"]
    assert "insight-hard-phase1-20261104-0902" in gate["PyAutoInsight/steps/" + step + ".md"]
    git(canon, "pull", "-q", "--ff-only", "origin", "main")
    gh = tse.FakeGh(tse.MERGED)
    assert not pa.resume(step, canon, gh=gh, body_dir=tmp_path / "b")["ok"]
    assert gh.calls == []
    _merge(sp.wt, board, [f"proposals/{prop['proposal']}.md", "campaigns.yaml"])
    assert f"your ruling on {prop['pr']}" in pa.PROCESS.digest_line(
        tpa._brief_naming("hard"), canon)
    night = brief("night")
    # Mid-shift a parked campaign only removes Adaptation's picks; the brief
    # itself still ticks (PyAutoBrain#880 finding 5; `brief --check` before
    # Go still refuses it).
    r = tick(5, night)
    assert r["action"] == "ticked" and r["spawned"] == [], r
    gate = orch.read_counters(orch.slot_dir(night, home))["backlog_gates"]["origin"]
    assert "insight-hard-phase1-20261104-0902" in gate["PyAutoInsight/steps/" + step + ".md"]

    # 4. The human rules; the verdict PR is prepared and the row moves.
    wt2 = _copy(board, tmp_path / "wt_verdict")
    out = pa.rule(step, "Setting A it is; carry on with the next phase.", "chat 2026-11-05",
                  mind=canon, worktree=wt2, gh=tse.FakeGh(tse.MERGED), status="active")
    assert out["ok"], out
    assert [d["date"] for d in _indexed(wt2, "insight") if d["kind"] == "verdict"] \
        == ["2026-11-05"]
    [op] = out["ops"]
    (canon / "active.md").write_text(mw.edit_text((canon / "active.md").read_text(),
                                                  "active.md", op["old"], op["new"]))
    sf.push(canon, "rule")
    late = brief("late")
    r = tick(6, late)                              # the verdict PR is not merged yet
    assert r["action"] == "ticked" and r["spawned"] == [], r
    gate = orch.read_counters(orch.slot_dir(late, home))["backlog_gates"]["origin"]
    assert "insight-hard-phase1-20261104-0902" in gate["PyAutoInsight/steps/" + step + ".md"]
    assert "ruled (PyAutoInsight/decisions/" in pa.PROCESS.digest_line(
        tpa._brief_naming("hard"), canon)

    # 5. /prm merges the verdict PR; resume; close; the campaign is picked again.
    _merge(wt2, board, ["decisions.yaml", "campaigns.yaml",
                        f"decisions/{prop['proposal']}-verdict.md",
                        f"proposals/{prop['proposal']}.md"])
    gh = tse.FakeGh(tse.MERGED)
    done = pa.resume(step, canon, gh=gh, body_dir=tmp_path / "b")
    assert done["ok"], done
    assert done["pr"] == out["prs"][0] and "/decisions/" in done["verdict"]
    close("insight-hard-phase1-20261104-0902")
    sp.mode, sp.calls = "results", []
    again = brief("again")
    assert [s["task"] for s in tick(7, again)["spawned"]] == [step]

    # 6. Nothing merged by an agent, nothing submitted.
    words = [w for c in sp.commands + [a for a, _ in gh.calls] for w in c]
    assert not {"sbatch", "submit", "merge"} & set(words)
    assert sp.closeouts == []


def test_the_campaign_template_drafts_a_proposal_when_the_stop_is_met(tmp_path):
    """The worker's "stop met → draft a proposal" branch: the proposer's
    criteria, `adaptation propose` with the row slug, and never a decision,
    a ruling or a merge."""
    text = orch.campaign_worker_prompt(
        "insight-hard-phase1", {"slug": "insight-hard-phase1-20261104-0900",
                                "organ": "insight", "campaign_id": "hard", "task": "phase1",
                                "task_file": "/x/tasks/phase1.md", "producer": "proj_hard"},
        tmp_path / "shift.md", tmp_path / "leases")
    branch = text.split("1b. **Stop met", 1)[1].split("\n2. ", 1)[0]
    assert f"{orch.BRAIN_CLI} adaptation propose insight-hard-phase1 --worktree" in branch
    assert "--slug insight-hard-phase1-20261104-0900" in branch
    assert "agents/faculties/samplers/AGENTS.md" in branch
    assert "never run `adaptation rule`" in branch and "never merge" in branch
    assert "Never write a\n   decision" in branch
