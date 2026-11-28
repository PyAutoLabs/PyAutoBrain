"""tests/test_worktree_conflict_override.py — the worker guard honours ruling R2.

A claim in `active.md` may carry a human-approved `coordination:` or
`conflict-override:` line naming one other task that may share its repos. The
batch planner honoured it (`coordinated_for`) and started that task, but the
worker's own `worktree_check_conflict` ignored it, refused, and the worker
parked (PyAutoBrain#751). Both now run the one `coordinated_for` in
`agents/conductors/batch/_claims.py`; these tests drive the real bash guard
and the Python rule on the same fixture and require them to agree.

Repo and task names are synthetic placeholders (tenant firewall).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from _helpers import BRAIN_HOME, WORKTREE_SH, hermetic_worktree_env, load_module, source_worktree

claims = load_module("_claims", "agents/conductors/batch/_claims.py")

ACTIVE = """# Active Tasks

## holder-task
- issue: http://x
- worktree: ~/wt/holder-task
- repos:
  - RepoA (feature/holder-task)
  - RepoB (feature/holder-task)
- conflict-override: human approved 2026-11-27 — RepoA shared with alpha_beta_gamma_delta, nothing else

## coord-holder
- issue: http://y
- worktree: ~/wt/coord-holder
- repos:
  - RepoC (feature/coord-holder)
- coordination: shares RepoC with omega-task by agreement

## plain-holder
- issue: http://z
- worktree: ~/wt/plain-holder
- repos:
  - RepoD (feature/plain-holder)
"""

# (task asking, repo, freed?) — the guard and `coordinated_for` must agree.
CASES = [
    pytest.param("alpha_beta_gamma_delta", "RepoA", True, id="named-by-prompt-stem"),
    pytest.param("alpha-beta-gamma-delta", "RepoA", True, id="dash-underscore-alike"),
    pytest.param("Alpha-Beta_gamma-delta", "RepoA", True, id="case-and-mixed-separators"),
    pytest.param("other-task", "RepoA", False, id="unnamed-task-conflicts"),
    pytest.param("alpha-beta-gamma", "RepoA", False, id="prefix-near-miss-conflicts"),
    pytest.param("beta-gamma-delta", "RepoA", False, id="suffix-near-miss-conflicts"),
    pytest.param("alpha-beta-gamma-delta-epsilon", "RepoA", False, id="longer-name-conflicts"),
    pytest.param("omega_task", "RepoC", True, id="coordination-line-works-too"),
    pytest.param("omega", "RepoC", False, id="coordination-prefix-near-miss"),
    pytest.param("alpha_beta_gamma_delta", "RepoD", False, id="no-line-still-conflicts"),
]


def _run(tmp_path: Path, snippet: str, body: str = ACTIVE):
    (tmp_path / "main" / "PyAutoMind").mkdir(parents=True, exist_ok=True)
    (tmp_path / "main" / "PyAutoMind" / "active.md").write_text(body)
    return source_worktree(snippet, hermetic_worktree_env(tmp_path))


def _holder(repo: str) -> str:
    return next(slug for slug, sec in claims.claim_sections(ACTIVE).items()
                if repo in sec["repos"])


@pytest.mark.parametrize("task,repo,freed", CASES)
def test_guard_and_planner_agree(tmp_path, task, repo, freed):
    holder = _holder(repo)
    sec = claims.claim_sections(ACTIVE)[holder]
    assert claims.coordinated_for(sec, task) is freed

    proc = _run(tmp_path, f"worktree_check_conflict {task} {repo}")
    assert proc.returncode == (0 if freed else 1), proc.stderr
    if freed:
        assert (f"OVERRIDE: {repo} claimed by '{holder}' — shared with {task} "
                "(conflict-override)") in proc.stderr
        assert "CONFLICT" not in proc.stderr
    else:
        assert f"CONFLICT: {repo} is claimed by task '{holder}'" in proc.stderr
        assert "OVERRIDE" not in proc.stderr


def test_override_frees_only_the_named_task_on_a_mixed_request(tmp_path):
    # The named task asking for RepoA and an unrelated claim's RepoD: the
    # override frees RepoA, RepoD still conflicts, so the guard still refuses.
    proc = _run(tmp_path, "worktree_check_conflict alpha_beta_gamma_delta RepoA RepoD")
    assert proc.returncode == 1
    assert "OVERRIDE: RepoA" in proc.stderr
    assert "CONFLICT: RepoD is claimed by task 'plain-holder'" in proc.stderr


def test_guard_fails_safe_when_the_helper_cannot_run(tmp_path):
    # No helper → behave exactly as before #751: the claim conflicts.
    proc = _run(tmp_path, '_WORKTREE_CLAIMS_PY=/nonexistent/_claims.py; '
                          'worktree_check_conflict alpha_beta_gamma_delta RepoA')
    assert proc.returncode == 1
    assert "CONFLICT: RepoA" in proc.stderr and "OVERRIDE" not in proc.stderr


def test_guard_fails_safe_when_python_fails(tmp_path):
    # A python3 that cannot run the helper (broken, wrong env) frees nothing.
    env = hermetic_worktree_env(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    # Only the helper's run breaks; the guard's other python3 uses still work.
    (bindir / "python3").write_text(
        '#!/bin/sh\ncase "$*" in *_claims.py*) exit 127;; esac\n'
        f'exec {sys.executable} "$@"\n')
    (bindir / "python3").chmod(0o755)
    env["PATH"] = f"{bindir}:{env['PATH']}"
    (tmp_path / "main" / "PyAutoMind").mkdir(parents=True)
    (tmp_path / "main" / "PyAutoMind" / "active.md").write_text(ACTIVE)
    proc = source_worktree("worktree_check_conflict alpha_beta_gamma_delta RepoA", env)
    assert proc.returncode == 1, proc.stderr
    assert "CONFLICT: RepoA" in proc.stderr and "OVERRIDE" not in proc.stderr


def test_cli_exit_codes(tmp_path):
    active = tmp_path / "active.md"
    active.write_text(ACTIVE)
    assert claims.main(["coordinated", str(active), "holder-task", "alpha-beta-gamma-delta"]) == 0
    assert claims.main(["coordinated", str(active), "holder-task", "other-task"]) == 1
    assert claims.main(["coordinated", str(active), "no-such-holder", "x"]) == 2
    assert claims.main(["coordinated", str(tmp_path / "missing.md"), "holder-task", "x"]) == 2
    assert claims.main(["bogus"]) == 2


def test_orchestrator_reexports_the_one_rule():
    # The planner must not keep a second copy of the rule.
    text = (BRAIN_HOME / "agents/conductors/batch/_orchestrator.py").read_text()
    assert "def coordinated_for" not in text and "def claim_sections" not in text
    assert "from _claims import" in text
    assert "_claims.py" in WORKTREE_SH.read_text()


# The real pair (#751 review): the planner and the override name the prompt
# stem; the worker calls the guard with its shorter kebab slug.
STEM = "maint_alpha_workspace_scripts_point_features"
SLUG = "maint-alpha-point-feats"
PAIR = f"""# Active Tasks

## holder-task
- issue: http://x
- worktree: ~/wt/holder-task
- repos:
  - RepoA (feature/holder-task)
  - RepoB (feature/holder-task)
- conflict-override: human approved — shared with {STEM}, nothing else
"""
OWN_ROW = f"""
## {SLUG}
- issue: http://w
- prompt: active/{STEM}.md
- status: awaiting-input
- repos:
  - RepoE
"""


@pytest.mark.parametrize("repo", ["RepoA", "RepoB"])
def test_short_slug_matches_through_its_own_row_prompt(tmp_path, repo):
    # A parked or resumed worker: its row is registered with `prompt:`. The
    # override frees every repo in the holder's block, as the planner does.
    proc = _run(tmp_path, f"worktree_check_conflict {SLUG} {repo}", PAIR + OWN_ROW)
    assert proc.returncode == 0, proc.stderr
    assert f"OVERRIDE: {repo} claimed by 'holder-task' — shared with {SLUG}" in proc.stderr


@pytest.mark.parametrize("prompt", [f"active/{STEM}.md", f"/abs/draft/x/{STEM}.md",
                                    f"{STEM.replace('_', '-')}.md"])
def test_short_slug_matches_through_prompt_flag(tmp_path, prompt):
    # A fresh worker: no row of its own yet, so `--prompt` carries the stem.
    proc = _run(tmp_path, f"worktree_check_conflict --prompt {prompt} {SLUG} RepoA", PAIR)
    assert proc.returncode == 0, proc.stderr
    assert "OVERRIDE: RepoA" in proc.stderr


def test_prompt_flag_combines_with_allow_missing_registry(tmp_path):
    proc = _run(tmp_path, f"worktree_check_conflict --allow-missing-registry "
                          f"--prompt active/{STEM}.md {SLUG} RepoA", PAIR)
    assert proc.returncode == 0, proc.stderr


def test_short_slug_alone_still_conflicts(tmp_path):
    proc = _run(tmp_path, f"worktree_check_conflict {SLUG} RepoA", PAIR)
    assert proc.returncode == 1
    assert "CONFLICT: RepoA is claimed by task 'holder-task'" in proc.stderr


@pytest.mark.parametrize("snippet,body", [
    pytest.param(f"worktree_check_conflict --prompt active/{STEM[:-9]}.md {SLUG} RepoA",
                 PAIR, id="prompt-stem-prefix-near-miss"),
    pytest.param(f"worktree_check_conflict --prompt active/{STEM}_v2.md {SLUG} RepoA",
                 PAIR, id="prompt-stem-longer-near-miss"),
    pytest.param(f"worktree_check_conflict {SLUG} RepoA",
                 PAIR + OWN_ROW.replace(f"{STEM}.md", f"{STEM}_v2.md"),
                 id="own-row-prompt-near-miss"),
])
def test_near_miss_of_either_name_conflicts(tmp_path, snippet, body):
    proc = _run(tmp_path, snippet, body)
    assert proc.returncode == 1, proc.stderr
    assert "OVERRIDE" not in proc.stderr


@pytest.mark.parametrize("task,prompts,body,freed", [
    pytest.param(SLUG, (), PAIR, False, id="slug-only"),
    pytest.param(STEM, (), PAIR, True, id="stem-as-task"),
    pytest.param(SLUG, (f"active/{STEM}.md",), PAIR, True, id="slug-with-prompt"),
    pytest.param(SLUG, (), PAIR + OWN_ROW, True, id="slug-with-own-row"),
])
def test_cli_names_agree_with_planner(tmp_path, task, prompts, body, freed):
    # The planner tests `coordinated_for` on the prompt stem (`task_id`); the
    # CLI's requester names must reach the same answer for the same worker.
    sections = claims.claim_sections(body)
    names = claims.requester_names(sections, task, prompts)
    assert any(claims.coordinated_for(sections["holder-task"], n) for n in names) is freed
    assert claims.coordinated_for(sections["holder-task"], STEM)  # the planner's view
    active = tmp_path / "active.md"
    active.write_text(body)
    assert claims.main(["coordinated", str(active), "holder-task", task, *prompts]) == (
        0 if freed else 1)


@pytest.mark.parametrize("args,why", [
    pytest.param(f"--prompt {SLUG} RepoA", "--prompt", id="prompt-value-forgotten"),
    pytest.param(f"--prompt {STEM}.md RepoA", "no repo", id="prompt-given-task-forgotten"),
    pytest.param(f"{SLUG}", "no repo", id="no-repo-after-task"),
    pytest.param("", "no repo", id="no-arguments"),
    pytest.param("--prompt", "--prompt", id="prompt-flag-last"),
    pytest.param(f"--prompt --allow-missing-registry {SLUG} RepoA", "--prompt",
                 id="prompt-value-is-a-flag"),
    pytest.param(f"--prompt active/{STEM} {SLUG} RepoA", "--prompt", id="prompt-not-md"),
    pytest.param(f"--prompt= {SLUG} RepoA", "--prompt", id="prompt-equals-empty"),
    pytest.param(f"--prompt=-x.md {SLUG} RepoA", "--prompt", id="prompt-equals-dash"),
])
def test_malformed_call_is_refused_not_cleared(tmp_path, args, why):
    # A forgotten --prompt value used to shift the repo into the task slot and
    # check zero repos: rc 0, a green light never earned.
    proc = _run(tmp_path, f"worktree_check_conflict {args}", PAIR)
    assert proc.returncode == 2, proc.stderr
    assert why in proc.stderr and "OVERRIDE" not in proc.stderr


def test_prompt_equals_form_is_accepted(tmp_path):
    proc = _run(tmp_path, f"worktree_check_conflict --prompt=active/{STEM}.md {SLUG} RepoA", PAIR)
    assert proc.returncode == 0, proc.stderr
    assert "OVERRIDE: RepoA" in proc.stderr


def test_prompt_equals_form_near_miss_still_conflicts(tmp_path):
    proc = _run(tmp_path, f"worktree_check_conflict --prompt=active/{STEM}_v2.md {SLUG} RepoA",
                PAIR)
    assert proc.returncode == 1, proc.stderr
