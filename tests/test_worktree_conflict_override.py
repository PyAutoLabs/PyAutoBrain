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
