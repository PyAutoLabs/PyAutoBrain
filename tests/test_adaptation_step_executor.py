"""Adaptation's campaign step executor (autonomous-orchestrators, phase 15d).

A shift's Adaptation pick becomes a campaign step worker (executor `campaign`):
one local step, its results committed on a branch of the producer repo and
opened as a results PR, then a Mind `active.md` step row that parks the
campaign. The human's /prm merges the PR; its close-out runs
`pyauto-brain adaptation resume <step>`, which checks the MERGE state, fires
the board's refresh and prints the `lifecycle.py close` line. The watcher
never resumes a step and nothing is merged by an agent.

Fixtures are fictional: boards beside a tmp Mind, a tmp producer git repo,
`example-org` homes and fake `gh` calls. Nothing reaches GitHub or RAL.
"""

from __future__ import annotations

import datetime as _dt
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

import _shift_fixtures as sf
from _shift_fixtures import NOW, git
import _batch  # noqa: E402
import _brief  # noqa: E402
import _digest  # noqa: E402
import _mind_writer as mw  # noqa: E402
import _orchestrator as orch  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import process_adaptation as pa  # noqa: E402
import test_physiology_adaptation as tpa  # noqa: E402 — the 15c board fixtures

ISSUE = "https://github.com/example-org/example-mind/issues/9999"
PRODUCER = "proj_hard"
PR = f"https://github.com/example-org/{PRODUCER}/pull/7"
LOCAL_CARD = {**tpa.CARD, "compute": {"packets": 0, "partition": "gpu", "cpu-hours": 0,
                                       "gpu-hours": 0}}
REPOS_YAML = f"""\
repos:
  PyAutoMind:
    path: PyAutoMind
    github: example-org/PyAutoMind
  PyAutoPulse:
    path: PyAutoPulse
    github: example-org/PyAutoPulse
  PyAutoInsight:
    path: PyAutoInsight
    github: example-org/PyAutoInsight
  {PRODUCER}:
    path: {PRODUCER}
    github: example-org/{PRODUCER}
  proj_tools:
    path: proj_tools
    github: example-org/proj_tools
"""

BRIEF = """\
# Batch 2026-11-04 {half}
- dispatched: 2026-11-04T08:30Z
- review-at: 2026-11-04T11:30Z
- issue: {issue}
- brief:
  - goals:
    - 1. one campaign step
  - review-minutes: 45
  - lanes: any local-dev
  - merge-cap: 2
  - token-budget: 1000
  - max-workers: 3
  - processes:
    - adaptation:
      - share: 100
      - campaigns:
        - hard
"""


def _card_body(target: str = PRODUCER) -> str:
    return ("```yaml\n" + yaml.safe_dump({"card": LOCAL_CARD}) + "```\n\n"
            f"Target: {target}\n\n# Phase 1\n\nMeasure A against B.\n")


def _boards(tmp_path: Path, mind_name="PyAutoMind") -> None:
    """Pulse `tools` and Insight `hard`, each with a carded ready local task."""
    tpa._board(tmp_path / "PyAutoPulse", [tpa._camp("tools")], [tpa._task("measure", "tools")],
               {"measure": _card_body("proj_tools")})
    tpa._board(tmp_path / "PyAutoInsight", [tpa._camp("hard")], [tpa._task("phase1", "hard")],
               {"phase1": _card_body()})


def _scratch_mind(tmp_path: Path) -> Path:
    _boards(tmp_path)
    mind = tmp_path / "PyAutoMind"
    mind.mkdir(exist_ok=True)
    (mind / "repos.yaml").write_text(REPOS_YAML)
    return mind


def _named(*camps):
    return tpa._brief_naming(*camps)


# --- campaign records and the step id ---------------------------------------------------

def test_a_campaign_record_carries_producer_step_title_and_judge(tmp_path):
    mind = _scratch_mind(tmp_path)
    [rec] = pa.PROCESS.candidates(mind, _named("hard"))
    assert rec["repos"] == [PRODUCER] and rec["consequence"] == "judge"
    assert rec["step"] == "insight-hard-phase1" and rec["title"] == "phase1"
    plan = pa.plan_record(rec)
    assert orch.task_id(plan["path"]) == "insight-hard-phase1"
    assert plan["task_path"] == "PyAutoInsight/tasks/phase1.md"
    assert plan["lane"] == "local-dev" and plan["unattended"] == "ready"


def test_the_producer_falls_back_to_the_campaign_project(tmp_path):
    mind = tpa.boards(tmp_path)                  # 15c fixture: no Target:, `project:` set
    [rec] = pa.PROCESS.candidates(mind, _named("hard"))
    assert rec["repos"] == ["proj_hard"]


def test_no_producer_repo_is_ineligible_with_its_reason(tmp_path):
    mind = tpa.boards(tmp_path)
    path = tmp_path / "PyAutoInsight" / "campaigns.yaml"
    data = yaml.safe_load(path.read_text())
    data["campaigns"][0].pop("project")
    path.write_text(yaml.safe_dump(data))
    [rec] = pa.PROCESS.report(mind, _named("hard"))
    assert not rec["eligible"] and rec["reason"] == pa.NO_PRODUCER


def test_a_producer_not_in_repos_yaml_is_ineligible(tmp_path):
    mind = _scratch_mind(tmp_path)
    (tmp_path / "PyAutoInsight" / "tasks" / "phase1.md").write_text(_card_body("nowhere"))
    [rec] = pa.PROCESS.report(mind, _named("hard"))
    assert rec["reason"] == "producer nowhere is not a repo in the Mind's repos.yaml"


def test_the_same_task_stem_on_both_boards_gives_distinct_steps_and_leases(tmp_path):
    mind = _scratch_mind(tmp_path)
    # Pulse's task is renamed to Insight's stem: `phase1` on both boards.
    root = tmp_path / "PyAutoPulse"
    data = yaml.safe_load((root / "campaigns.yaml").read_text())
    data["tasks"] = [tpa._task("phase1", "tools")]
    (root / "campaigns.yaml").write_text(yaml.safe_dump(data))
    (root / "tasks" / "phase1.md").write_text(_card_body("proj_tools"))
    recs = [pa.plan_record(r) for r in pa.PROCESS.candidates(mind, _named("tools", "hard"))]
    ids = [orch.task_id(r["path"]) for r in recs]
    assert ids == ["pulse-tools-phase1", "insight-hard-phase1"]
    assert len({Path(r["path"]).name for r in recs}) == 2        # two lease files


# --- parking on the step row -----------------------------------------------------------------

ROW = """\
## insight-hard-phase1-20261104-0900
- adaptation-step: insight/hard/phase1
- issued: 2026-11-04
- status: awaiting-merge
- workspace-pr: {pr}
- prompt: active/insight-hard-phase1-20261104-0900.md
- repos:
  - {producer}: adaptation/insight-hard-phase1-20261104-0900
"""


def test_an_open_step_row_parks_its_campaign(tmp_path):
    mind = _scratch_mind(tmp_path)
    (mind / "active.md").write_text("# Active\n\n" + ROW.format(pr=PR, producer=PRODUCER))
    assert pa.PROCESS.candidates(mind, _named("hard")) == []
    [rec] = pa.PROCESS.report(mind, _named("hard"))
    assert rec["reason"].startswith(
        "step row insight-hard-phase1-20261104-0900 open in active.md")
    assert "adaptation resume insight-hard-phase1" in rec["reason"]
    # The other campaign is not parked by it.
    assert [r["task"] for r in pa.PROCESS.candidates(mind, _named("tools"))] == ["measure"]
    line = pa.PROCESS.digest_line(_named("hard"), mind)
    assert "step insight-hard-phase1 awaiting-merge " + PR in line
    assert "resumes at the human's /prm" in line


def test_the_step_row_passes_the_ledger_pr_key_rule():
    row = ROW.format(pr=PR, producer=PRODUCER)
    assert mw.pr_key_errors(row) == []
    sec = orch.claim_sections(row)["insight-hard-phase1-20261104-0900"]
    assert sec["step"] == "insight/hard/phase1" and sec["repos"] == [PRODUCER]


def _origin_claims(text: str) -> dict:
    sections = orch.claim_sections(text)
    return {"drafts": set(), "active": set(sections), "repos": orch.claimed_repos(sections),
            "sections": sections}


def test_on_origin_holds_a_campaign_with_an_open_row_or_a_claimed_producer(tmp_path,
                                                                           monkeypatch):
    mind = _scratch_mind(tmp_path)
    recs = [pa.plan_record(r) for r in pa.PROCESS.candidates(mind, _named("tools", "hard"))]
    claims = _origin_claims("# Active\n\n" + ROW.format(pr=PR, producer=PRODUCER))
    monkeypatch.setattr(orch, "origin_claims", lambda mind, fetch=None: claims)
    kept, out = orch.on_origin(recs, mind, set())
    assert [r["step"] for r in kept] == ["pulse-tools-measure"]
    assert out["PyAutoInsight/steps/insight-hard-phase1.md"].startswith(
        "campaign step row `insight-hard-phase1-20261104-0900` open in active.md")
    # Another task's claim on the producer repo holds the step (not taken).
    other = "# Active\n\n## someone-else\n- status: library-dev\n- repos:\n" \
            f"  - {PRODUCER}: feature/x\n"
    monkeypatch.setattr(orch, "origin_claims",
                        lambda mind, fetch=None: _origin_claims(other))
    kept, out = orch.on_origin(recs, mind, set())
    assert [r["step"] for r in kept] == ["pulse-tools-measure"]
    assert out["PyAutoInsight/steps/insight-hard-phase1.md"] == (
        f"repo {PRODUCER} claimed by `someone-else` in active.md on Mind origin/main")
    # A Mind that cannot be read fails closed for a step too.
    monkeypatch.setattr(orch, "origin_claims", lambda mind, fetch=None: {"error": "x"})
    kept, out = orch.on_origin(recs, mind, set())
    assert kept == [] and len(out) == 2


# --- the planner: a mixed Growth + Adaptation brief (review finding 6) ---------------------

MIXED = """\
- brief:
  - goals:
    - 1. x
  - review-minutes: 60
  - lanes: any local-dev
  - processes:
    - growth:
      - share: 70
      - tasks:
        - draft/feature/proj/t1.md
      - backlog: none
    - adaptation:
      - share: 30
      - campaigns:
        - hard
"""


def _mind_task(name: str) -> dict:
    return {"path": f"draft/feature/proj/{name}.md", "repos": ["proj_lib"], "lane": "any",
            "consequence": "glance", "review_minutes": 3, "unattended": "ready",
            "autonomy": "supervised", "epic": None, "phase": float("inf"),
            "phase_declared": False, "themes": [], "witness": "w", "priority": "normal",
            "blocked": False, "target": "proj_lib", "difficulty": "small"}


def test_a_mixed_brief_plans_the_step_through_adaptation_and_the_task_through_growth(tmp_path):
    mind = _scratch_mind(tmp_path)
    brief = _brief.parse(MIXED)["brief"]
    steps = orch.campaign_steps(mind, brief)
    d = _batch.plan([_mind_task("t1"), _mind_task("t9")] + steps, session_lane="local-dev",
                    brief=brief, queue=[], contention={"growth": 0.0, "adaptation": 0.0})
    members = {orch.task_id(m["path"]): m for m in d["members"]}
    assert set(members) == {"t1", "insight-hard-phase1"}
    assert ("draft/feature/proj/t9.md", "outside the brief (backlog: none)") in d["rejected"]
    step = members["insight-hard-phase1"]
    # Named by its campaign: an empty queue.md does not stop it, and its
    # process block, executor and pick record say Adaptation.
    assert orch.executor_of(brief, step) == "campaign"
    assert orch.executor_of(brief, members["t1"]) == "pr-worker"
    pick = orch.pick_record(step, brief)
    assert pick["process"] == "adaptation" and pick["tier"] == "judge"
    assert pick["why"] == "named campaign" and pick["step"] == "insight-hard-phase1"
    assert orch.task_process(brief, {"picks": {"insight-hard-phase1": {
        "campaign": "hard"}}}, "insight-hard-phase1") == "adaptation"


def test_a_brief_without_an_adaptation_block_plans_no_steps(tmp_path):
    mind = _scratch_mind(tmp_path)
    plain = _brief.parse("- brief:\n  - goals:\n    - 1. x\n  - backlog: none\n")["brief"]
    assert orch.campaign_steps(mind, plain) == []


def test_a_step_outside_the_briefs_lanes_is_not_taken(tmp_path):
    mind = _scratch_mind(tmp_path)
    brief = _brief.parse(MIXED.replace("lanes: any local-dev", "lanes: ral"))["brief"]
    kept, rejected, _ = _brief.scope(orch.campaign_steps(mind, brief), brief)
    assert kept == [] and rejected == [("PyAutoInsight/steps/insight-hard-phase1.md",
                                        "lane local-dev not in the brief's lanes")]


# --- the spawn branch and the template -----------------------------------------------------

def test_the_campaign_worker_prompt_is_the_campaign_template(tmp_path):
    spec = {"step": "insight-hard-phase1", "slug": "insight-hard-phase1-20261104-0900",
            "organ": "insight", "campaign": "hard", "campaign_id": "hard", "task": "phase1",
            "task_file": "/b/PyAutoInsight/tasks/phase1.md", "producer": PRODUCER,
            "lanes": "any local-dev"}
    text = orch.worker_prompt("insight-hard-phase1", "PyAutoInsight/steps/x.md",
                              tmp_path / "b.md", tmp_path / "leases", campaign=spec)
    assert "campaign step worker" in text and "start-dev" not in text
    assert ("A worker may commit results on a branch and open a PR; the human's merge of "
            "that PR at `/prm` counts as the human reading and committing them.") in text
    assert "parks a packet and stops" in text and "ral_packet.py park" in text
    assert "- status: awaiting-compute-go" in text and "packet deferred" not in text
    assert f"{orch.CAMPAIGN_PILOT_CAP_MINUTES} minutes" in text
    assert "- adaptation-step: insight/hard/phase1" in text
    assert "- workspace-pr: <the results PR url>" in text
    assert "## insight-hard-phase1-20261104-0900" in text
    assert "Never run `gh pr merge`" in text and "never submit compute" in text
    # A Mind task's prompt is unchanged.
    plain = orch.worker_prompt("t1", "draft/a/b/t1.md", tmp_path / "b.md", tmp_path / "l")
    assert "start-dev" in plain and "campaign step worker" not in plain
    argv = orch.session_command("insight-hard-phase1", "x", tmp_path / "b.md",
                                tmp_path / "leases", "auto", campaign=spec)
    assert "campaign step worker" in argv[-1]


# --- resume, at the human's /prm (review finding 11) ----------------------------------------

class FakeGh:
    """`gh` for `resume`: a PR view answer, and every call recorded."""

    def __init__(self, view=None, rc=0, dispatch_rc=0):
        self.view, self.rc, self.dispatch_rc = view, rc, dispatch_rc
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, argv, stdin=None):
        self.calls.append((list(argv), stdin))
        if argv[:2] == ["pr", "view"]:
            return subprocess.CompletedProcess(argv, self.rc, json.dumps(self.view or {}),
                                               "gh: HTTP 502" if self.rc else "")
        if argv[:1] == ["api"]:
            return subprocess.CompletedProcess(argv, self.dispatch_rc, "", "")
        raise AssertionError(f"unexpected gh call {argv}")


MERGED = {"state": "MERGED", "mergedAt": "2026-11-05T10:00:00Z",
          "mergedBy": {"login": "human"}, "mergeCommit": {"oid": "abc123def4567890"}}


def _parked(tmp_path, organ="insight", campaign="hard", task="phase1") -> Path:
    mind = _scratch_mind(tmp_path)
    row = ROW.format(pr=PR, producer=PRODUCER)
    if organ != "insight":
        row = row.replace("insight-hard-phase1", f"{organ}-{campaign}-{task}").replace(
            "insight/hard/phase1", f"{organ}/{campaign}/{task}")
    (mind / "active.md").write_text("# Active\n\n" + row)
    (mind / "active").mkdir(exist_ok=True)
    (mind / "active" / f"{organ}-{campaign}-{task}-20261104-0900.md").write_text(
        "# Adaptation step\n\n## Card\n\nx\n\n## Step result\n\n12 of 22 accepted.\n")
    return mind


@pytest.mark.parametrize("text", [
    None, "## Card\n\nx\n", "## Step result\n\n", "## Step result\n\n## Notes\n\nx\n"])
def test_resume_refuses_a_step_without_a_result(tmp_path, text):
    mind = _parked(tmp_path)
    prompt = mind / "active" / "insight-hard-phase1-20261104-0900.md"
    prompt.unlink() if text is None else prompt.write_text(text)
    gh = FakeGh(MERGED)
    res = pa.resume("insight-hard-phase1", mind, gh=gh, body_dir=tmp_path / "out")
    assert not res["ok"] and "has no `## Step result`" in res["why"] and PR in res["why"]
    assert [c for c, _ in gh.calls if c[:1] == ["api"]] == []        # nothing dispatched
    assert res["close"] == "" and not (tmp_path / "out").exists()


@pytest.mark.parametrize("view, rc, why", [
    ({"state": "OPEN", "mergedAt": None}, 0, "is not merged yet"),
    ({"state": "CLOSED", "mergedAt": None}, 0, "closed unmerged"),
    (None, 1, "cannot read"),
])
def test_resume_refuses_unless_merged(tmp_path, view, rc, why):
    mind = _parked(tmp_path)
    gh = FakeGh(view, rc)
    res = pa.resume("insight-hard-phase1", mind, gh=gh, body_dir=tmp_path / "out")
    assert not res["ok"] and why in res["why"], res
    assert [c for c, _ in gh.calls if c[:1] == ["api"]] == []        # nothing dispatched
    assert res["close"] == "" and not (tmp_path / "out").exists()


def test_resume_reads_merge_state_never_checks(tmp_path):
    """An OPEN PR whose checks are all green is still not merged."""
    mind = _parked(tmp_path)
    gh = FakeGh({"state": "OPEN", "statusCheckRollup": [{"conclusion": "SUCCESS"}]})
    res = pa.resume("insight-hard-phase1", mind, gh=gh)
    assert not res["ok"] and "not merged yet" in res["why"]
    [(argv, _)] = gh.calls
    assert argv == ["pr", "view", PR, "--json", "state,mergedAt,mergedBy,mergeCommit"]


@pytest.mark.parametrize("organ, campaign, event, home", [
    ("insight", "hard", "insight-refresh", "example-org/PyAutoInsight"),
    ("pulse", "tools", "pulse-refresh", "example-org/PyAutoPulse"),
])
def test_resume_dispatches_the_boards_refresh_and_prints_the_close(tmp_path, organ, campaign,
                                                                   event, home):
    task = "phase1" if organ == "insight" else "measure"
    mind = _parked(tmp_path, organ, campaign, task)
    step = f"{organ}-{campaign}-{task}"
    gh = FakeGh(MERGED)
    res = pa.resume(step, mind, gh=gh, body_dir=tmp_path / "out")
    assert res["ok"], res
    [(argv, stdin)] = [c for c in gh.calls if c[0][:1] == ["api"]]
    assert argv == ["api", "--method", "POST", f"repos/{home}/dispatches", "--input", "-"]
    assert json.loads(stdin) == {"event_type": event, "client_payload": {
        "project": PRODUCER, "source_commit": "abc123def4567890", "step": step, "pr": PR}}
    slug = f"{step}-20261104-0900"
    body = tmp_path / "out" / f"{slug}.md"
    assert res["close"] == (f"python3 scripts/lifecycle.py close {slug} --date 2026-11-05 "
                            f"--pr {PRODUCER}#7 --from-file {body}")
    assert f"- results-pr: {PR} (merged 2026-11-05T10:00:00Z by human" in body.read_text()
    # By row slug too, and a dry run sends and writes nothing.
    gh2 = FakeGh(MERGED)
    dry = pa.resume(slug, mind, gh=gh2, dry_run=True, body_dir=tmp_path / "dry")
    assert dry["ok"] and not dry["dispatch"]["sent"] and not (tmp_path / "dry").exists()
    assert [c for c, _ in gh2.calls if c[:1] == ["api"]] == []


def test_resume_refuses_an_unknown_step_and_a_failed_dispatch(tmp_path):
    mind = _parked(tmp_path)
    assert "no step row" in pa.resume("insight-hard-other", mind, gh=FakeGh(MERGED))["why"]
    res = pa.resume("insight-hard-phase1", mind, gh=FakeGh(MERGED, dispatch_rc=1),
                    body_dir=tmp_path / "out")
    assert not res["ok"] and "dispatch to example-org/PyAutoInsight failed" in res["why"]


def test_the_cli_resume_and_status(tmp_path):
    mind = _parked(tmp_path)
    cli = BRAIN / "bin" / "pyauto-brain"
    st = subprocess.run([str(cli), "adaptation", "status", "--json", "--mind", str(mind)],
                        capture_output=True, text=True)
    assert st.returncode == 0, st.stderr
    [row] = json.loads(st.stdout)
    assert row["step"] == "insight-hard-phase1" and row["prs"] == [PR]
    # Without a reachable gh the read fails: refused, exit 1, fail closed.
    res = subprocess.run([str(cli), "adaptation", "resume", "insight-hard-phase1", "--dry-run",
                          "--mind", str(mind)], capture_output=True, text=True,
                         env={"PATH": "/nonexistent", "HOME": str(tmp_path)})
    assert res.returncode != 0


def test_the_watcher_never_resumes_a_step():
    """The watcher's network reach does not widen (AUTONOMY.md 2026-11-03):
    no tick path calls `resume` or dispatches a refresh."""
    for name in ("_orchestrator.py", "_digest.py", "_watch.py"):
        src = (BRAIN / "agents" / "conductors" / "batch" / name).read_text()
        assert "process_adaptation.resume" not in src and ".resume(" not in src, name
        assert "/dispatches" not in src and "-refresh" not in src, name


# --- the digest's step lines (merge state, never checks) ---------------------------------

@pytest.mark.parametrize("github, words", [
    ({"state": "OPEN"}, "open — waits for your /prm merge"),
    ({"state": "CLOSED"}, "closed unmerged — the step row is yours to decide"),
    ({"state": "MERGED", "mergedAt": "2026-11-05T10:00:00Z", "mergedBy": "human"},
     "merged 2026-11-05T10:00:00Z by human — resume it at your /prm"),
    (None, "merge state unread — not counted merged"),
])
def test_the_digest_step_line_reads_merge_state(tmp_path, github, words):
    mind = _scratch_mind(tmp_path)
    brief = _named("hard")
    counters = {"picks": {"insight-hard-phase1": {"step": "insight-hard-phase1",
                                                  "campaign": "hard", "process": "adaptation"}},
                "outcomes": {"insight-hard-phase1": {"prs": [PR]}},
                "github": {PR: github} if github else {}}
    lines = _digest.adaptation_lines(brief, counters, mind)
    assert lines[0].startswith("- Adaptation: hard (insight) — phase1 ready")
    assert lines[-1] == f"- step insight-hard-phase1: {PR} — {words}"
    # A green PR is not a merged one.
    if github and github["state"] == "OPEN":
        assert "merged" not in lines[-1]


def test_the_digest_places_the_lines_by_brief_shape(tmp_path):
    mind = _scratch_mind(tmp_path)
    counters = {"picks": {}, "outcomes": {}}
    single = _brief.parse(BRIEF.format(half="am", issue=ISSUE))["brief"]
    lines = _digest.process_lines(single, counters, mind=mind)
    assert lines[:2] == ["", _digest.ADAPTATION_SECTION]
    mixed = _brief.parse(MIXED)["brief"]
    out = _digest.process_lines(mixed, {"picks": {}, "outcomes": {}}, mind=mind)
    i = next(i for i, x in enumerate(out) if x.startswith("### Process: Adaptation"))
    assert any(x.startswith("- Adaptation: hard (insight)") for x in out[i:])
    plain = _brief.parse("- brief:\n  - goals:\n    - 1. x\n  - backlog: none\n")["brief"]
    assert _digest.process_lines(plain, counters, mind=mind) == []


# --- the end-to-end witness: a fake shift ------------------------------------------------

class StepSpawner:
    """A campaign step worker stub: it commits a results file on a branch of
    the producer repo, records a "PR", and queues the Mind step row and step
    prompt through the shift's ledger, then writes its proof and `.done`.
    Close-outs are recorded (none must start); PR state is the test's."""

    def __init__(self, producer: Path, mind: Path):
        self.producer, self.mind = producer, mind
        self.calls: list[tuple[str, dict | None]] = []
        self.closeouts: list[tuple[str, str]] = []
        self.states: dict[str, dict] = {}
        self.commands: list[list[str]] = []      # every command a worker ran

    def _run(self, *argv):
        self.commands.append([str(a) for a in argv])
        git(self.producer, *argv)

    def spawn(self, task, prompt_path, lease_dir, campaign=None, **_kw):
        self.calls.append((task, campaign))
        assert campaign is not None, "a campaign step must get the campaign template"
        slug = campaign["slug"]
        self._run("checkout", "-q", "-b", f"adaptation/{slug}", "main")
        (self.producer / "results").mkdir(exist_ok=True)
        (self.producer / "results" / f"{task}.json").write_text('{"pilot": "ok"}\n')
        self._run("add", "-A")
        self._run("-c", "user.name=w", "-c", "user.email=w@example.invalid", "commit", "-q",
                  "-m", f"results: {task}")
        self._run("checkout", "-q", "main")
        self.states[PR] = {"state": "OPEN", "mergedAt": "", "mergedBy": "", "labels": []}
        ledger = Path(lease_dir).parent / mw.LEDGER_DIR
        lm = mw._ledger_merge(self.mind)
        row = ROW.format(pr=PR, producer=PRODUCER).replace(
            "insight-hard-phase1-20261104-0900", slug)
        for op in ({"op": "write", "path": f"active/{slug}.md", "task": task,
                    "text": f"# Adaptation step {task}\n\nType: experiment\n"
                            f"Target: {PRODUCER}\nConsequence: judge\n\n{PR}\n\n"
                            "## Step result\n\n12 of 22 accepted.\n"},
                   {"op": "append", "path": "active.md", "task": task, "text": "\n" + row}):
            assert mw.validate_op(op, lm) == [], op          # the ledger accepts it
            mw.queue_op(ledger, op)
        Path(lease_dir, f"{task}.proof.md").write_text(f"#### {task} — {PR}\n- pilot: ok\n")
        Path(lease_dir, f"{task}.done").write_text(PR + "\n")
        return {"pid": 0, "session_id": None, "worktree": None}

    def spawn_closeout(self, task, pr_url, prompt_path, lease_dir, **_kw):
        self.closeouts.append((task, pr_url))
        return {"pid": 0, "agent_id": "c0ffee00"}

    def pr_state(self, url):
        return self.states.get(url)

    def pr_files(self, url):
        return None


class _Agents:
    def state(self, agent_id):
        return "working"

    def session_of(self, agent_id):
        return None


@sf.needs_ledger_merge
def test_witness_a_campaign_step_goes_card_to_results_pr_and_back(tmp_path, monkeypatch):
    """The 15d Witness, end to end as a fake shift: a carded local step is
    picked as Adaptation's, its worker commits results on a producer branch
    and opens a "PR", queues its step row; the close-out refuses the judge
    PR; a test merge, then `resume` (fake gh) records the refresh dispatch
    and prints the close line; the close removes the row and the next shift
    picks the campaign again. No RAL submit and no agent merge anywhere."""
    bare, canon = sf.ledger_mind(tmp_path, monkeypatch)
    (canon / "repos.yaml").write_text(REPOS_YAML)
    (canon / "active.md").write_text("# Active\n")
    (canon / "queue.md").write_text("# Queue\n")
    sf.push(canon)
    _boards(tmp_path)                            # boards beside the Mind (tmp_path/canon)
    producer = tmp_path / PRODUCER
    producer.mkdir()
    git(producer, "init", "-q", "-b", "main")
    (producer / "README.md").write_text("producer\n")
    git(producer, "add", "-A")
    git(producer, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q",
        "-m", "seed")

    brief = tmp_path / "shift.md"
    brief.write_text(BRIEF.format(half="am", issue=ISSUE))
    home = tmp_path / "home"
    sp = StepSpawner(producer, canon)

    def tick(minutes, b=brief):
        return orch.tick(b, canon, home=home, now=NOW + _dt.timedelta(minutes=minutes),
                         spawner=sp, agents=_Agents(), health=lambda u: "HEALTHY",
                         tokens=lambda sid: 0)

    # 1. The tick picks the step, tagged Adaptation, through the campaign template.
    r = tick(0)
    assert [s["task"] for s in r["spawned"]] == ["insight-hard-phase1"], r
    [(task, spec)] = sp.calls
    assert spec["slug"] == "insight-hard-phase1-20261104-0900" and spec["producer"] == PRODUCER
    assert spec["task_file"] == str(tmp_path / "PyAutoInsight" / "tasks" / "phase1.md")
    slot = orch.slot_dir(brief, home)
    pick = orch.read_counters(slot)["picks"]["insight-hard-phase1"]
    assert pick["tier"] == "judge" and pick["why"] == "named campaign"
    assert pick["step"] == "insight-hard-phase1" and pick["campaign"] == "hard"
    # The worker's results are on a branch, not on main.
    assert git(producer, "log", "--format=%s", "adaptation/insight-hard-phase1-20261104-0900"
               ).stdout.split("\n")[0] == "results: insight-hard-phase1"
    assert not (producer / "results").exists()

    # 2. Reaped; the step row lands on Mind origin/main; the judge PR is
    #    refused a close-out: only the human merges it.
    tick(1)
    c = orch.read_counters(slot)
    assert c["outcomes"]["insight-hard-phase1"]["prs"] == [PR]
    assert sp.closeouts == []
    assert "never merged unattended" in c["closeouts"][PR]["why"]
    active = git(canon, "show", "origin/main:active.md").stdout
    assert "## insight-hard-phase1-20261104-0900" in active
    assert "- adaptation-step: insight/hard/phase1" in active
    assert git(canon, "show",
               "origin/main:active/insight-hard-phase1-20261104-0900.md").returncode == 0

    # 3. Parked: a second shift does not pick the campaign while the row is open.
    brief_b = tmp_path / "shift_b.md"
    brief_b.write_text(BRIEF.format(half="pm", issue=ISSUE))
    r = tick(2, brief_b)
    assert r["spawned"] == []
    gates = orch.read_counters(orch.slot_dir(brief_b, home))["backlog_gates"]["origin"]
    assert gates["PyAutoInsight/steps/insight-hard-phase1.md"].startswith(
        "campaign step row `insight-hard-phase1-20261104-0900` open")

    # 4. The human's test merge; /prm pulls Mind and runs `resume` (fake gh).
    sp.states[PR] = {"state": "MERGED", "mergedAt": "2026-11-04T12:00:00Z",
                     "mergedBy": "human", "labels": []}
    git(canon, "pull", "-q", "--ff-only", "origin", "main")
    gh = FakeGh({**MERGED, "mergedAt": "2026-11-04T12:00:00Z"})
    res = pa.resume("insight-hard-phase1", canon, gh=gh, body_dir=tmp_path / "bodies")
    assert res["ok"], res
    [(argv, stdin)] = [c for c in gh.calls if c[0][:1] == ["api"]]
    assert argv[3] == "repos/example-org/PyAutoInsight/dispatches"
    assert json.loads(stdin)["event_type"] == "insight-refresh"
    assert res["close"].startswith(
        "python3 scripts/lifecycle.py close insight-hard-phase1-20261104-0900 --date 2026-11-04 "
        f"--pr {PRODUCER}#7 --from-file ")

    # 5. The close (what `lifecycle.py close --apply` does to the row and the
    #    prompt), pushed; the next shift picks the campaign again.
    text = (canon / "active.md").read_text()
    head, _, rest = text.partition("## insight-hard-phase1-20261104-0900")
    (canon / "active.md").write_text(head.rstrip() + "\n")
    (canon / "active" / "insight-hard-phase1-20261104-0900.md").unlink()
    sf.push(canon, "close insight-hard-phase1-20261104-0900")
    git(producer, "checkout", "-q", "main")
    brief_c = tmp_path / "shift_c.md"
    brief_c.write_text(BRIEF.format(half="eve", issue=ISSUE))
    sp.calls.clear()
    r = tick(3, brief_c)
    assert [s["task"] for s in r["spawned"]] == ["insight-hard-phase1"], r
    assert sp.calls[0][1]["slug"] == "insight-hard-phase1-20261104-0903"   # a new record

    # 6. Nothing submitted compute and no agent merged: no worker command,
    #    resume call or close-out session did either.
    words = [w for c in sp.commands + [a for a, _ in gh.calls] for w in c]
    assert not {"sbatch", "submit", "merge"} & set(words)
    assert sp.closeouts == []
    assert [a[:2] for a, _ in gh.calls] == [["pr", "view"], ["api", "--method"]]
