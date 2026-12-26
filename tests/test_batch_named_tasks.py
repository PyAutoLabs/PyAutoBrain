"""M3.6b (PyAutoBrain#667): named tasks and the planner's skips.

Human rulings 2026-11-17 (PyAutoMind `active/shift_named_tasks_and_planner_skips.md`):

- R5 (option a): the per-epic limit is for `Phase:` tasks only; a side task
  orders itself by `Blocked-by:`; every named task that will not start is
  listed with its reason at `brief --check` and in the digest.
- R2: the planner never dispatches a task whose repo another active task
  claims; the digest counts those skipped. A `coordination:` /
  `conflict-override:` line frees a repo only for the task it names.

One test per Witness clause (1-7); each fails on main 8f36ae6. Fictional
fixtures only.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import _shift_fixtures as sf
import test_orchestrator_dispatch as d  # noqa: E402 — the real-spawner fixtures
from test_orchestrator_dispatch import _digest, orch  # noqa: E402
import _batch  # noqa: E402

NOW = d.NOW
ISSUE = "https://github.com/example-org/PyAutoMind/issues/42"

PROMPT = """\
# {name}

Type: feature
Target: {target}
Repos:
- {target}
Difficulty: small
Autonomy: safe
Priority: normal
Status: draft
{headers}Consequence: notify
{witness}Review-minutes: 3
Unattended: ready
Lane: any

{body}
"""

SHIFT = """\
# Batch 2026-11-04 am
- dispatched: 2026-11-04T08:30Z
- review-at: 2026-11-04T11:30Z
- issue: {issue}
- brief:
  - goals:
    - 1. a shift
  - tasks:
{tasks}
  - backlog: {backlog}
  - review-minutes: 45
  - lanes: any local-dev
  - merge-cap: 0
  - token-budget: 100000
  - max-workers: 4
  - max-sessions: 8
"""


def _write(mind: Path, name: str, *, target="PyAutoHeart", epic="", phase="",
           blocked_by="", witness=True, body="Body.") -> str:
    headers = "".join(f"{k}: {v}\n" for k, v in (("Epic", epic), ("Phase", phase),
                                                   ("Blocked-by", blocked_by)) if v)
    rel = f"draft/feature/x/{name}.md"
    f = mind / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(PROMPT.format(name=name, target=target, headers=headers, body=body,
                               witness="Witness: a unit test\n" if witness else ""))
    return rel


def _shift(tmp_path: Path, named=(), *, backlog="none") -> tuple[Path, Path, Path]:
    mind = tmp_path / "mind"
    mind.mkdir(parents=True, exist_ok=True)
    (mind / "queue.md").write_text("# Queue\n\n## 1. q\n- kind: prompt\n"
                                   "- ref: draft/feature/x/elsewhere.md\n")
    tasks = "\n".join(f"    - {t}" for t in named) or "    - draft/feature/x/none.md"
    brief = tmp_path / "shift.md"
    brief.write_text(SHIFT.format(issue=ISSUE, tasks=tasks, backlog=backlog))
    return mind, brief, tmp_path / "home"


def _check(brief: Path, mind: Path, capsys) -> tuple[int, str]:
    capsys.readouterr()
    rc = _batch.main(["brief", "--check", str(brief), "--mind", str(mind), "--no-premise"])
    return rc, capsys.readouterr().out


def rec(path, *, epic="", phase=float("inf"), blocked_by=(), witness="a test"):
    return {"path": path, "repos": [], "work_type": "feature", "difficulty": "small",
            "score": 1, "consequence": "notify", "witness": witness,
            "review_minutes": 3, "unattended": "ready", "why": "", "ready_why": [],
            "epic": epic, "lane": "any", "priority": "normal",
            "blocked": bool(blocked_by), "blocked_by": list(blocked_by),
            "autonomy": "safe", "autonomy_cap": "safe", "declared_autonomy": "safe",
            "done": False, "phase": phase}


# --- 1. a side task shares the shift with its epic's phase ---------------------------

def test_1_a_named_phase_task_and_a_same_epic_side_task_both_dispatch(tmp_path):
    mind, brief, home = _shift(tmp_path)
    p5 = _write(mind, "p5a", epic="lifecycle", phase="5")
    side = _write(mind, "wall_bug", epic="lifecycle")
    brief.write_text(brief.read_text().replace("    - draft/feature/x/none.md",
                                               f"    - {p5}\n    - {side}"))
    r = d._tick(brief, mind, home, NOW, d.FakeClaude())
    assert sorted(s["task"] for s in r["spawned"]) == ["p5a", "wall_bug"], r


# --- 2. two Phase tasks of one epic: the second says why it did not start -------------

def test_2_the_second_phase_task_of_an_epic_is_not_started_with_its_reason(tmp_path, capsys):
    mind, brief, home = _shift(tmp_path)
    a = _write(mind, "p5a", epic="lifecycle", phase="5a")
    b = _write(mind, "p5b", epic="lifecycle", phase="5b")
    brief.write_text(brief.read_text().replace("    - draft/feature/x/none.md",
                                               f"    - {a}\n    - {b}"))
    # At launch: `brief --check` names it, one line, with the reason.
    rc, out = _check(brief, mind, capsys)
    assert rc == 0, out
    line = next(ln for ln in out.splitlines() if "p5b" in ln and "will not start" in ln)
    assert "epic lifecycle" in line, out
    assert not any("p5a" in ln and "will not start" in ln for ln in out.splitlines())
    # In the shift: the digest's "Not started" line gives the same reason.
    r = d._tick(brief, mind, home, NOW, d.FakeClaude())
    assert [s["task"] for s in r["spawned"]] == ["p5a"], r
    counters = orch.read_counters(orch.slot_dir(brief, home))
    state, _ = _digest.task_state("p5b", counters, lambda u: "?")
    assert state.startswith("not started — skipped: ") and "epic lifecycle" in state, state


# --- 3. a side task with Blocked-by: waits for the phase it names ----------------------

def test_3_a_side_task_blocked_by_the_phase_prompt_waits_for_it():
    phase = "draft/feature/x/p5a.md"
    dec = _batch.plan([rec(phase, epic="lifecycle", phase=5),
                       rec("draft/feature/x/side.md", epic="lifecycle", blocked_by=[phase])],
                      budget=100)
    assert [m["path"] for m in dec["members"]] == [phase]
    why = dict(dec["rejected"])["draft/feature/x/side.md"]
    assert "p5a.md" in why and "waits" in why, why


# --- 4. the backlog dip skips a draft with no Witness: and counts it ------------------

def test_4_a_backlog_draft_with_no_witness_is_skipped_and_counted(tmp_path):
    mind, brief, home = _shift(tmp_path, backlog="fill-idle")
    _write(mind, "witnessed")
    bare = _write(mind, "unwitnessed", witness=False)
    r = d._tick(brief, mind, home, NOW, d.FakeClaude())
    assert [s["task"] for s in r["spawned"]] == ["witnessed"], r
    counters = orch.read_counters(orch.slot_dir(brief, home))
    assert counters["backlog_gates"]["witness_absent"] == [bare]
    lines = _digest.backlog_gate_lines(counters)
    assert any(ln.startswith("No Witness: 1 draft(s) not dipped") for ln in lines), lines
    # A named task is the human's pick: no Witness: does not hold it back.
    mind2, brief2, home2 = _shift(tmp_path / "named")
    named = _write(mind2, "unwitnessed_named", witness=False)
    brief2.write_text(brief2.read_text().replace("draft/feature/x/none.md", named))
    r = d._tick(brief2, mind2, home2, NOW, d.FakeClaude())
    assert [s["task"] for s in r["spawned"]] == ["unwitnessed_named"], r


# --- 5. R2: a repo another active task claims is never dispatched, and counted --------

@sf.needs_git
def test_5_a_coordinated_claim_frees_its_repo_only_for_the_task_it_names(tmp_path):
    _, mind = sf.bare_mind(tmp_path)
    other = _write(mind, "grid_offset_roundtrip", target="PyAutoCortex")
    sharer = _write(mind, "three_autos_public_framing", target="PyAutoCortex")
    (mind / "active.md").write_text(
        "# Active\n\n## ep-projected-model-shared-prior\n- status: library-dev\n"
        "- repos:\n  - PyAutoCortex: feature/ep-projected-model-shared-prior\n"
        "- conflict-override: PyAutoCortex also claimed by three-autos-public-framing; "
        "human approved a separate worktree\n")
    sf.push(mind)
    records = [_batch.grade(mind / p, mind) for p in (other, sharer)]
    kept, out = orch.on_origin(records, mind, own=set())
    assert [r["path"] for r in kept] == [sharer]
    assert out == {other: "repo PyAutoCortex claimed by `ep-projected-model-shared-prior` "
                          "in active.md on Mind origin/main"}
    lines = _digest.backlog_gate_lines({"backlog_gates": {"origin": out}})
    assert any(ln.startswith("Repo claimed on Mind origin/main: 1 backlog draft(s) skipped")
               for ln in lines), lines


# --- 6. `brief --new` defaults to the backlog-reach scope ------------------------------

def test_6_brief_new_writes_the_scoped_reach_default_not_fill_idle(tmp_path, capsys):
    mind = tmp_path / "mind"
    mind.mkdir()
    (mind / "goals.md").write_text("# Goals\n\n## 1. Land the flywheel rework\n")
    text = _batch.new_brief(mind, "2026-11-17-pm", "2099-01-01T12:00Z", issue=ISSUE)
    assert "fill-idle" not in text
    assert "  - backlog: scoped" in text and "    - tiers: notify, glance" in text, text
    assert "2026-11-16" in text          # the ruling it applies is named on the line
    brief = tmp_path / "brief.md"
    brief.write_text(text)
    rc, out = _check(brief, mind, capsys)
    assert rc == 0, out


# --- 7. the organ rule at `--check`: a renderer passes, saying why ---------------------

def test_7_a_named_renderer_task_passes_the_organ_rule_with_a_line(tmp_path, capsys):
    mind, brief, _ = _shift(tmp_path)
    render = _write(mind, "dashboard_census", target="PyAutoBrain",
                    body="Fix the census in `agents/conductors/intake/_dashboard.py`.")
    brief.write_text(brief.read_text().replace("draft/feature/x/none.md", render))
    rc, out = _check(brief, mind, capsys)
    assert rc == 0, out
    line = next(ln for ln in out.splitlines() if "dashboard_census" in ln and "organ" in ln)
    assert "not the watcher, writer or release path" in line, out
    # One that names the shift's own code is refused.
    watcher = _write(mind, "tick_fix", target="PyAutoBrain",
                     body="Change `agents/conductors/batch/_orchestrator.py`.")
    brief.write_text(brief.read_text().replace(f"    - {render}",
                                               f"    - {render}\n    - {watcher}"))
    rc, out = _check(brief, mind, capsys)
    assert rc != 0
    assert any("tick_fix" in ln and "✗" in ln and "watcher, writer or release path" in ln
               for ln in out.splitlines()), out
    # One that names no path at all is the human's call: a warning, not a refusal.
    vague = _write(mind, "vague", target="PyAutoMind", body="Tidy it up.")
    brief.write_text(brief.read_text().replace(f"    - {watcher}\n", f"    - {vague}\n"))
    rc, out = _check(brief, mind, capsys)
    assert rc == 0, out
    assert any("vague" in ln and "!" in ln and "names no path" in ln
               for ln in out.splitlines()), out


# --- review fixes (Fable 5.2, FINDINGS 1, 2, 3, 7, 8) -----------------------------------

def _organ(tmp_path, body, *, target="PyAutoBrain", repos=None):
    """organ_findings for one prompt with `body`, declaring `repos` (default: the target)."""
    mind = tmp_path / "mind"
    (mind / "scripts").mkdir(parents=True, exist_ok=True)
    (mind / "scripts" / "lifecycle.py").write_text("")
    rel = _write(mind, "t", target=target, body=body)
    if repos is not None:
        f = mind / rel
        f.write_text(f.read_text().replace(f"Repos:\n- {target}\n",
                                           "Repos:\n" + "".join(f"- {r}\n" for r in repos)))
    return _batch._brief.organ_findings("t", mind / rel, mind)


@pytest.mark.parametrize("body", [
    "Change `example-org/PyAutoBrain/agents/conductors/batch/_orchestrator.py`.",
    "Change `./agents/conductors/batch/_orchestrator.py`.",
    "Change `/home/u/PyAutoBrain/agents/conductors/batch/_orchestrator.py`.",
    "Change `_orchestrator.py` and `agents/conductors/intake/_dashboard.py`.",
    "Change agents/conductors/batch/_orchestrator.py and `docs/x.md`.",
    "Change `PyAutoMind/scripts/lifecycle.py`.",
    "Change `lifecycle.py` in Mind.",
])
def test_review_the_shift_own_code_is_refused_however_it_is_written(tmp_path, body):
    target = "PyAutoMind" if "lifecycle.py` in" in body else "PyAutoBrain"
    errors, warnings, notes = _organ(tmp_path, body, target=target)
    assert errors and "watcher, writer or release path" in errors[0], (errors, warnings, notes)


@pytest.mark.parametrize("body", [
    "Then run `/prm` and see `/`.",
    "Touch `*/__init__.py` across `example-org/PyAutoEyes`.",
    "Edit `PyAutoHeart/scripts/x.py`.",
])
def test_review_non_paths_and_other_repos_paths_are_not_refused(tmp_path, body):
    errors, _, _ = _organ(tmp_path, body, target="PyAutoBrain",
                          repos=["PyAutoBrain", "PyAutoHands", "PyAutoHeart"])
    assert errors == []


def test_review_an_unprefixed_self_path_with_other_repos_declared_is_the_humans_call(tmp_path):
    errors, warnings, _ = _organ(tmp_path, "Run `scripts/fit.py` on the cluster.",
                                 target="PyAutoMind", repos=["PyAutoMind", "PyAutoHeart"])
    assert errors == [] and warnings and "the human decides" in warnings[0]


def test_review_a_phase_label_keeps_its_leading_number_and_counts_as_a_phase():
    assert _batch._phase_of("Phase: 5A\n") == 5 and _batch._phase_of("Phase: 6b2\n") == 6
    assert _batch._phase_of("Phase: C2\n") == float("inf") and _batch._phase_declared("Phase: C2\n")
    a, b = rec("a.md", epic="e", phase=5), rec("b.md", epic="e", phase=float("inf"))
    b["phase_declared"] = True        # `Phase: C2`: a phase, not a side task
    dec = _batch.plan([a, b], budget=100)
    assert [m["path"] for m in dec["members"]] == ["a.md"]
    assert dict(dec["rejected"])["b.md"] == "epic e phase (unnumbered) is not next"


@pytest.mark.parametrize("task", ["coordination", "conflict_override", "human"])
def test_review_the_coordination_key_and_common_words_free_nothing_by_themselves(task):
    sec = {"coordination": orch._COORDINATION_LINE_RE.search(
        "- conflict-override: human approved sharing with three-autos-public-framing").group(1)}
    assert not orch.coordinated_for(sec, task if task != "human" else "humans")
    assert orch.coordinated_for(sec, "three_autos_public_framing")


def test_review_a_named_task_already_in_active_says_why_it_will_not_start(tmp_path, capsys):
    mind, brief, _ = _shift(tmp_path)
    issued = mind / "active" / "already.md"
    issued.parent.mkdir(parents=True)
    issued.write_text(PROMPT.format(name="already", target="PyAutoHeart", headers="",
                                    witness="Witness: a unit test\n", body="Body."))
    brief.write_text(brief.read_text().replace("draft/feature/x/none.md",
                                               "draft/feature/x/already.md"))
    rc, out = _check(brief, mind, capsys)
    assert any("already" in ln and "will not start" in ln and "in active/" in ln
               for ln in out.splitlines()), out


def test_review_a_resumed_task_is_not_held_back_for_want_of_a_witness():
    r = rec("draft/feature/x/r.md", witness=None)
    r["resume"] = ["Q3"]
    brief = {"backlog": {"value": "fill-idle", "children": []},
             "lanes": {"value": "any", "children": []}}
    dec = _batch.plan([r], budget=100, brief=brief, queue=["x"])
    assert [m["path"] for m in dec["members"]] == ["draft/feature/x/r.md"], dec["rejected"]


# --- second review (Fable 5.2) ---------------------------------------------------------

@pytest.mark.parametrize("body,target", [
    ("Rework everything under `agents/conductors/batch/`.", "PyAutoBrain"),
    ("Rework `PyAutoBrain/agents/conductors/batch/` and `docs/x.md`.", "PyAutoBrain"),
    ("Edit `.github/workflows/` and `docs/x.md`.", "PyAutoMind"),
    ("Edit `scripts/` and `docs/x.md`.", "PyAutoMind"),
    ("Edit `agents/conductors/batch/_*.py` and `tests/test_x.py`.", "PyAutoBrain"),
    ("Reword `worker_template.md` and `docs/x.md`.", "PyAutoBrain"),
    ("Change _orchestrator.py and `docs/x.md`.", "PyAutoBrain"),
    ("See `/home/u/worktrees/PyAutoBrain-foo/agents/conductors/batch/_batch.py`.", "PyAutoBrain"),
    ("See `Agents/Conductors/Batch/_batch.py`.", "PyAutoBrain"),
    ("See `agents/conductors/batch/autolens.py` and `docs/x.md`.", "PyAutoBrain"),
])
def test_review2_self_code_is_refused_in_every_spelling(tmp_path, body, target):
    errors, warnings, notes = _organ(tmp_path, body, target=target)
    assert errors, (warnings, notes)


@pytest.mark.parametrize("body", [
    "Fires on `example-org/PyAutoPulse` and `example-org/PyAutoHands`.",
    "Moves the watcher, as `draft/feature/pyautobrain/other.md` and `batches/2026-11-13-am.md` say.",
    "From v1.2/v1.3.0 onwards.",
    # third review: repo directories and a relative Mind record
    "See `PyAutoBrain/`.", "See `example-org/PyAutoBrain/`.", "As `../../../active/foo.md` says.",
])
def test_review2_repo_names_dirs_mind_records_and_versions_show_nothing(tmp_path, body):
    errors, warnings, notes = _organ(tmp_path, body, target="PyAutoBrain")
    assert errors == [] and notes == [] and "names no path" in warnings[0], (
        errors, warnings, notes)


def test_review2_branch_names_are_not_hands_paths(tmp_path):
    """Any real path in a Hands-only task is Hands code (the approved rule);
    a branch name is not a path."""
    errors, warnings, _ = _organ(tmp_path, "Push `origin/main` from `feature/x`.",
                                 target="PyAutoHands")
    assert errors == [] and "names no path" in warnings[0]


def test_review2_a_target_header_naming_several_repos_is_read(tmp_path):
    mind = tmp_path / "mind"
    rel = _write(mind, "t", target="PyAutoHeart",
                 body="Change `agents/conductors/batch/_batch.py`.")
    f = mind / rel
    f.write_text(f.read_text().replace("Target: PyAutoHeart", "Target: PyAutoBrain, PyAutoMind"))
    errors, _, _ = _batch._brief.organ_findings("t", f, mind)
    assert errors


# --- third review (Fable 5.2) ----------------------------------------------------------

def test_review3_a_repos_own_ci_workflow_is_not_the_minds(tmp_path):
    errors, _, notes = _organ(tmp_path, "Edit `.github/workflows/tests.yml`.", target="PyAutoBrain")
    assert errors == [] and notes, notes
    errors, warnings, _ = _organ(tmp_path, "Edit `.github/workflows/heart-health.yml`.",
                                 target="PyAutoBrain", repos=["PyAutoBrain", "PyAutoHeart"])
    assert errors == []


@pytest.mark.parametrize("body", ["Add a workflow under `.github/workflows` and update `docs/x.md`.",
                                  "Add `scripts` and update `docs/x.md`."])
def test_review3_a_self_directory_without_its_slash_is_still_read(tmp_path, body):
    errors, _, _ = _organ(tmp_path, body, target="PyAutoMind")
    assert errors


def test_review4_the_batch_conductor_is_refused_whatever_the_task_declares(tmp_path):
    errors, _, _ = _organ(tmp_path, "Edit `agents/conductors/batch/_orchestrator.py`.",
                          target="PyAutoMind")
    assert errors
    errors, _, _ = _organ(tmp_path, "Edit `PyAutoMind/scripts` and `docs/x.md`.",
                          target="PyAutoMind")
    assert errors


# --- PyAutoBrain#679: a shift's library slot frees once its task's PR has merged ------
# --- M3.6j (#683): ... once its task's worker has ended; merges wait in PR order ------

PR1 = "https://github.com/example-org/autogalaxy/pull/7"
GALAXY = ("ag_bug_one", "ag_bug_two")


def _galaxy_shift(tmp_path: Path, names=GALAXY, *, first=True) -> tuple[Path, Path, Path]:
    """A brief naming glance tasks on one library, first tick already run."""
    mind, brief, home = _shift(tmp_path)
    rels = []
    for name in names:
        rel = _write(mind, name, target="autogalaxy")
        f = mind / rel
        f.write_text(f.read_text().replace("Consequence: notify", "Consequence: glance"))
        rels.append(rel)
    brief.write_text(brief.read_text().replace(
        "    - draft/feature/x/none.md", "\n".join(f"    - {r}" for r in rels)))
    if first:
        r = d._tick(brief, mind, home, NOW, d.FakeClaude())
        assert [s["task"] for s in r["spawned"]] == ["ag_bug_one"], r
    return mind, brief, home


def _end(brief: Path, home: Path, task: str, outcome: dict | None, *, how="done",
         **extra) -> None:
    """The first task's worker has ended: its lease gone, its outcome recorded."""
    slot = orch.slot_dir(brief, home)
    (slot / "leases" / f"{task}.json").unlink()
    c = orch.read_counters(slot)
    c[how].append(task)
    if outcome is not None:
        c["outcomes"][task] = outcome
    for k, v in extra.items():
        c[k] = v
    orch._write_counters(slot, c)


def test_679_1_the_second_task_on_a_library_waits_while_the_first_is_live(tmp_path):
    mind, brief, home = _galaxy_shift(tmp_path)
    r = d._tick(brief, mind, home, NOW, d.FakeClaude())
    assert r["spawned"] == [], r
    named = orch.read_counters(orch.slot_dir(brief, home))["backlog_gates"]["named"]
    assert named == {"draft/feature/x/ag_bug_two.md":
                     "autogalaxy held by ag_bug_one — will start once ag_bug_one's worker "
                     "ends"}, named


def _claimed_galaxy_mind(tmp_path):
    """(mind, second task's path, claim(session)): a Mind clone of a bare
    remote with two autogalaxy drafts; `claim` pushes an `active.md` in which
    the first task holds the library under the named session."""
    _, mind = sf.bare_mind(tmp_path)
    first = _write(mind, "ag_bug_one", target="autogalaxy")
    second = _write(mind, "ag_bug_two", target="autogalaxy")

    def claim(session):
        (mind / "active.md").write_text(
            f"# Active\n\n## ag-bug-one\n- prompt: {first}\n- session: {session}\n"
            "- repos:\n  - autogalaxy: feature/ag-bug-one\n")
        sf.push(mind, "claim")

    return mind, second, claim


@sf.needs_git
def test_679_5_a_released_picks_leftover_claim_does_not_hold_its_repo(tmp_path):
    """The close-out queues `drop-section active.md`, but a set-aside op or a
    failed push leaves the claim on origin: only this shift's own worker's
    claim on a released pick is passed over; any other claim still holds."""
    mind, second, claim = _claimed_galaxy_mind(tmp_path)
    claim("shift worker 2026-11-18-pm (abc123)")
    records = [_batch.grade(mind / second, mind)]
    held = {second: "repo autogalaxy claimed by `ag-bug-one` in active.md on "
                    "Mind origin/main"}
    assert orch.on_origin(records, mind, own={"ag_bug_one"}) == ([], held)
    kept, out = orch.on_origin(records, mind, own={"ag_bug_one"}, released={"ag_bug_one"},
                               slot_name="2026-11-18-pm")
    assert (kept, out) == (records, {})
    # Another shift's worker, or a human who took the claim over: it holds.
    assert orch.on_origin(records, mind, own={"ag_bug_one"}, released={"ag_bug_one"},
                          slot_name="2026-11-18-am") == ([], held)
    claim("desktop session, human")
    assert orch.on_origin(records, mind, own={"ag_bug_one"}, released={"ag_bug_one"},
                          slot_name="2026-11-18-pm") == ([], held)


# --- M3.6j (PyAutoBrain#683): starts wait for a live worker only -----------------------

_OPEN = {"prs": [PR1], "merged": [], "issues": []}


def _refused(why):
    return {"closeouts": {PR1: {"task": "ag_bug_one", "state": "refused", "why": why}}}


@pytest.mark.parametrize("how, outcome, extra", [
    pytest.param("done", _OPEN, {}, id="pr-open"),
    pytest.param("done", _OPEN, _refused("decision-taken label → human /prm"),
                 id="decision-taken"),
    pytest.param("done", _OPEN, _refused("public name added/renamed: Thing → human /prm"),
                 id="public-name"),
    pytest.param("done", _OPEN, _refused("tier judge — never merged unattended → your /prm"),
                 id="judge"),
    pytest.param("done", {"prs": [PR1, PR1 + "0"], "merged": [PR1], "issues": []}, {},
                 id="one-of-two-merged"),
    # PyAutoBrain#679 clauses 2 and 4, which M3.6j widened into the rule above.
    pytest.param("done", {"prs": [PR1], "merged": [PR1], "issues": []}, {},
                 id="679_2-every-pr-merged"),
    pytest.param("abandoned", None, {}, id="679_4-abandoned-with-no-pr"),
])
def test_683_1_the_second_task_starts_once_the_first_worker_ended_pr_open(
        tmp_path, how, outcome, extra):
    mind, brief, home = _galaxy_shift(tmp_path)
    _end(brief, home, "ag_bug_one", outcome, how=how, **extra)
    r = d._tick(brief, mind, home, NOW, d.FakeClaude())
    assert [s["task"] for s in r["spawned"]] == ["ag_bug_two"], r


@pytest.mark.parametrize("how, outcome, extra", [
    pytest.param("done", {"prs": [], "merged": [], "issues": [ISSUE], "questions": [ISSUE]},
                 {}, id="question"),                               # also #679 clause 3
    pytest.param("parked", None, {}, id="park-on-a-person"),       # ruling d; #679 clause 3
    pytest.param("done", _OPEN, {"pending_redispatch": ["ag_bug_one"]},
                 id="kill-redispatch"),
    pytest.param("done", _OPEN, {"inshift_pending": {"ag_bug_one": {"ids": ["Q1"]}}},
                 id="answered-to-restart"),
])
def test_683_2_a_question_park_redispatch_or_restart_still_holds(tmp_path, how, outcome,
                                                                 extra):
    mind, brief, home = _galaxy_shift(tmp_path)
    _end(brief, home, "ag_bug_one", outcome, how=how, **extra)
    r = d._tick(brief, mind, home, NOW, d.FakeClaude())
    assert "ag_bug_two" not in [s["task"] for s in r["spawned"]], r
    if not extra:           # nothing of the first task's to restart: nothing starts
        assert r["spawned"] == [], r


def test_683_3_never_two_workers_on_one_library_the_reason_names_the_live_one(tmp_path):
    names = ("ag_bug_one", "ag_bug_two", "ag_bug_three")
    mind, brief, home = _galaxy_shift(tmp_path, names)
    _end(brief, home, "ag_bug_one", {"prs": [PR1], "merged": [], "issues": []})
    r = d._tick(brief, mind, home, NOW, d.FakeClaude())
    assert [s["task"] for s in r["spawned"]] == ["ag_bug_two"], r
    r = d._tick(brief, mind, home, NOW, d.FakeClaude())
    assert r["spawned"] == [], r
    named = orch.read_counters(orch.slot_dir(brief, home))["backlog_gates"]["named"]
    assert named == {"draft/feature/x/ag_bug_three.md":
                     "autogalaxy held by ag_bug_two — will start once ag_bug_two's worker "
                     "ends"}, named


def test_683_4_a_dropped_task_that_never_started_frees_its_library(tmp_path):
    mind, brief, home = _galaxy_shift(tmp_path, first=False)
    slot = orch.slot_dir(brief, home)
    slot.mkdir(parents=True, exist_ok=True)
    c = orch.read_counters(slot)
    c["dropped"]["ag_bug_one"] = {"by": "example-human", "at": "2026-11-04T08:40:00Z"}
    orch._write_counters(slot, c)
    r = d._tick(brief, mind, home, NOW, d.FakeClaude())
    assert [s["task"] for s in r["spawned"]] == ["ag_bug_two"], r


def test_683_5_released_picks_counts_a_finished_pick_with_its_pr_open():
    c = {"done": ["a", "q"], "abandoned": [], "parked": [], "pending_redispatch": [],
         "inshift_pending": {}, "picks": {"a": {}, "q": {}, "live": {}, "gone": {}},
         "outcomes": {"a": {"prs": [PR1], "merged": [], "issues": []},
                      "q": {"prs": [], "merged": [], "questions": [ISSUE]}},
         "dropped": {"live": {}, "gone": {}}}
    assert orch.released_picks(c, live={"live"}) == {"a", "gone"}


def test_683_6_a_worker_on_a_library_with_an_open_sibling_pr_is_told_not_to_stack(tmp_path):
    mind, brief, home = _galaxy_shift(tmp_path)
    _end(brief, home, "ag_bug_one", {"prs": [PR1], "merged": [], "issues": []})
    claude = d.FakeClaude()
    r = d._tick(brief, mind, home, NOW, claude)
    assert [s["task"] for s in r["spawned"]] == ["ag_bug_two"], r
    prompt = claude.calls[-1][0][-1]
    assert prompt.startswith("Open sibling PRs:"), prompt[:200]
    assert f"- {PR1}\n" in prompt and "never from a sibling's branch" in prompt
    assert "obsolete" in prompt and "worktree_check_conflict" in prompt
    # No sibling, no note: the first worker's prompt starts as before.
    assert not orch.worker_prompt("t", "p.md", brief, tmp_path).startswith("Open sibling")


@sf.needs_git
def test_683_7_a_finished_picks_leftover_claim_does_not_hold_with_its_pr_open(tmp_path):
    """test_679_5 with the first task's PR still open: `released_picks` now
    counts it, so its own shift worker's leftover claim holds nothing."""
    mind, second, claim = _claimed_galaxy_mind(tmp_path)
    claim("shift worker 2026-11-18-pm (abc123)")
    records = [_batch.grade(mind / second, mind)]
    c = {"done": ["ag_bug_one"], "picks": {"ag_bug_one": {}},
         "outcomes": {"ag_bug_one": {"prs": [PR1], "merged": [], "issues": []}}}
    kept, out = orch.on_origin(records, mind, own={"ag_bug_one"},
                               released=orch.released_picks(c), slot_name="2026-11-18-pm")
    assert (kept, out) == (records, {})


def test_683_f2_a_live_task_holds_its_library_even_when_it_leaves_the_plan(tmp_path):
    """Review F2: the plan gives a library to the first member that asks, in
    its own order; a live task that is no longer a member this tick (here its
    draft left the survey, as when the canonical checkout is pulled and the
    claimed draft has moved to `active/`; a queue.md reorder does the same
    for backlog picks) held nothing there. The spawn loop never starts a
    second worker on that library, and its refusal names the live one."""
    mind, brief, home = _galaxy_shift(tmp_path)
    (mind / "draft/feature/x/ag_bug_one.md").unlink()
    slot = orch.slot_dir(brief, home)
    working = d._agents({"ag_bug_one": "working"}, slot)    # its usage reads
    r = d._tick(brief, mind, home, NOW, d.FakeClaude(), agents=working)
    assert r["spawned"] == [], r
    assert {"task": "ag_bug_two",
            "why": "autogalaxy held by ag_bug_one while its worker runs"} in r["refused"], r


# --- a phase built after a higher-numbered one does not hold it back --------------------

def _epic_mind(tmp_path: Path, *, issued=False) -> tuple[Path, dict[str, str]]:
    """Phase 5 is built after 15d, and 15e after phase 5. `issued`: 15d is in
    `active/` and named by its issue, as an `active.md` row records it."""
    mind = tmp_path / "mind"
    p = {"p15d": _write(mind, "p15d", epic="orchestra", phase="15d")}
    p["p5"] = _write(mind, "p5", epic="orchestra", phase="5",
                     blocked_by="example-org/PyAutoHeart#871 (phase 15d)" if issued
                     else f"{p['p15d']} (ship 15d first)")
    p["p15e"] = _write(mind, "p15e", epic="orchestra", phase="15e", blocked_by=p["p5"])
    if issued:
        (mind / "active").mkdir()
        (mind / p["p15d"]).rename(mind / "active" / "p15d.md")
        (mind / "active.md").write_text(
            "## phase-15d\n- issue: https://github.com/example-org/PyAutoHeart/issues/871\n"
            "- prompt: active/p15d.md\n")
        p["p15f"] = _write(mind, "p15f", epic="orchestra", phase="15f")
    return mind, p


def test_a_phase_waiting_for_a_later_phase_does_not_hold_it_back(tmp_path):
    mind, p = _epic_mind(tmp_path)
    dec = _batch.plan(_batch.survey(mind), budget=100)
    assert [m["path"] for m in dec["members"]] == [p["p15d"]]
    why = dict(dec["rejected"])
    assert "waits for" in why[p["p5"]] and "p15d.md" in why[p["p5"]], why
    assert "waits for" in why[p["p15e"]] and "p5.md" in why[p["p15e"]], why


def test_the_later_phase_may_be_named_by_its_issue(tmp_path):
    """15d is issued, so only 15f can start: phase 5 waits for 15d's issue."""
    mind, p = _epic_mind(tmp_path, issued=True)
    dec = _batch.plan(_batch.survey(mind), budget=100)
    assert [m["path"] for m in dec["members"]] == [p["p15f"]]


def test_a_wait_through_another_phase_does_not_deadlock(tmp_path):
    """5 waits for 3 and 3 waits for 15: phase 15 is first, not phase 5."""
    mind = tmp_path / "mind"
    p15 = _write(mind, "p15", epic="orchestra", phase="15")
    p3 = _write(mind, "p3", epic="orchestra", phase="3", blocked_by=p15)
    _write(mind, "p5", epic="orchestra", phase="5", blocked_by=p3)
    dec = _batch.plan(_batch.survey(mind), budget=100)
    assert [m["path"] for m in dec["members"]] == [p15]


def test_the_queued_epic_line_names_the_phase_that_is_really_next(tmp_path):
    mind, p = _epic_mind(tmp_path)
    f = mind / p["p15d"]
    f.write_text(f.read_text().replace("Unattended: ready", "Unattended: never"))
    ledger = _write(mind, "orchestra_epic", epic="orchestra")
    (mind / ledger).write_text((mind / ledger).read_text().replace(
        "Status: draft", "Status: campaign map"))
    dec = _batch.plan(_batch.survey(mind), budget=100, queue=[ledger])
    e, = dec["queued_epics"]
    assert e["next_phase"] == "15" and p["p5"] not in [m["path"] for m in e["members"]], e


@pytest.mark.parametrize("blocked_by", ["", "a PyAutoHeart release", "PyAutoHeart#12",
                                        "draft/feature/x/elsewhere.md",
                                        "draft/feature/x/side.md"])
def test_other_epics_keep_the_number_order(tmp_path, blocked_by):
    """No `Blocked-by:`, or one that names no later phase of the same epic."""
    mind = tmp_path / "mind"
    p5 = _write(mind, "p5", epic="orchestra", phase="5", blocked_by=blocked_by)
    p15 = _write(mind, "p15", epic="orchestra", phase="15")
    side = _write(mind, "side", epic="orchestra")
    _write(mind, "elsewhere", epic="another", phase="20")
    dec = _batch.plan(_batch.survey(mind), budget=100)
    started = [m["path"] for m in dec["members"]]
    assert p15 not in started and side in started
    assert (p5 in started) is (not blocked_by)
    assert "phase 15 is not next" in dict(dec["rejected"])[p15]
