"""A `status: filed` row with no worktree and no branch holds nothing.

Shift-reliability epic, phase 1a (incident 3 of shift 2026-12-06-pm): two
hand-filed `active.md` rows, `status: filed` with an inline `- repos:` line and
no worktree or branch, held four library repos for a whole shift. Only that
shape stops holding; a branchless row with any other status (a legacy
canonical-checkout claim) still holds, and so does a filed row with a worktree
or a branch.

Claims are read twice, by `_claims.claim_sections` (Python: the batch
planner's `_held_for`, `brief --check`, `batch ready`) and by `worktree.sh`
`worktree_list_claimed` (awk: the start_dev conflict guard). The parity test
holds the two to the same claimed repos over every fixture here.

Repo names are synthetic (the tenant firewall reads this file).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from _helpers import hermetic_worktree_env, source_worktree
from _shift_fixtures import needs_git
import _batch  # noqa: E402
import _orchestrator as orch  # noqa: E402
import test_batch_ready as ready
from test_batch_maintenance_brief import (  # noqa: F401 — fixtures
    _check, _claimed_repo_mind, _new, demo_repos, plain_mind,
)

LIBS = ["RepoFit", "RepoArray", "RepoGalaxy", "RepoLens"]

# The two ghost rows of 2026-12-06-pm, renamed: an inline `- repos:` line with
# notes, and a `filed (…)` status with a note.
FILED = """# Active Tasks

## dirty-map-noise
- issue: https://github.com/example/RepoArray/issues/1
- issued: 2026-12-03
- user-facing: true
- status: filed
- prompt: active/dirty_map_noise_units.md
- repos: RepoArray (primary), RepoGalaxy, RepoLens; suggested branch feature/dirty-map-noise
- next: /start_dev to plan and claim

## scaling-community
- issue: https://github.com/example/RepoFit/issues/2
- issued: 2026-12-03
- status: filed (umbrella; each PR is its own /start_dev at pick-up)
- prompt: active/scaling_community.md
- repos: RepoFit
- next: PR 1b + PR 2 are ready
"""

FILED_BLOCK = """# Active Tasks

## filed-block
- status: filed
- repos:
  - RepoFit
  - RepoArray
"""

FILED_MARKER = """# Active Tasks

## filed-marker
- status: filed
- repos:
  - RepoFit: (no branch; filed, not started)
"""

# A legacy canonical-checkout claim: branchless, no worktree, not filed.
LEGACY = """# Active Tasks

## legacy-canonical
- issue: https://github.com/example/RepoFit/issues/3
- status: library-dev
- repos:
  - RepoFit
  - RepoArray
"""

LEGACY_INLINE = """# Active Tasks

## legacy-inline
- status: issued
- repos: RepoGalaxy, RepoLens
"""

FILED_WITH_WT = """# Active Tasks

## filed-wt
- status: filed
- worktree: ~/wt/filed-wt
- repos: RepoFit
"""

FILED_WITH_BRANCH = """# Active Tasks

## filed-branch
- status: filed
- repos:
  - RepoFit (feature/filed-branch)
"""

FILED_WITH_BRANCH_KEY = """# Active Tasks

## filed-branch-key
- status: filed
- branch: feature/filed-branch-key
- repos: RepoGalaxy
"""

# `(no branch …)` beside a worktree: dropped, the others claim (#742).
NO_BRANCH = """# Active Tasks

## mixed
- status: library-dev
- worktree: ~/wt/mixed
- repos:
  - RepoH: (no branch yet)
  - RepoI (feature/mixed)
  - RepoJ
"""

PARKED = """# Active Tasks

## parked-task
- status: awaiting-input
- question: q?
- repos:
  - RepoH: (no branch; parked before implementation)
  - RepoI
"""

# Bullets outside the `- repos:` block are not claims, in either reader.
OTHER_BULLETS = """# Active Tasks

## annotated
- status: library-dev
- worktree: ~/wt/annotated
- repos:
  - RepoK: feature/annotated (base 65e8fbd == origin/main)
- notes:
  - RepoNotAClaim mentioned in passing
"""

# Free text on an inline line names nothing past its first `;`.
INLINE_PROSE = """# Active Tasks

## inline-prose
- status: library-dev
- repos: 17 on feature/ci-dedupe (HowTo x3, ws x3), RepoM; see the issue
"""

# Review findings: an unclosed paren names no branch in either reader, and
# the last status line decides, in both.
UNCLOSED_PAREN = """# Active Tasks

## wrapped
- status: filed
- repos:
  - RepoFit (primary; suggested
    feature/x)
"""

STATUS_CHANGED = """# Active Tasks

## restarted
- status: filed
- note: picked up
- status: library-dev
- repos:
  - RepoFit
"""

ALL = {"unclosed-paren": UNCLOSED_PAREN, "status-changed": STATUS_CHANGED,
       "filed": FILED, "filed-block": FILED_BLOCK, "filed-marker": FILED_MARKER,
       "legacy": LEGACY, "legacy-inline": LEGACY_INLINE, "filed-wt": FILED_WITH_WT,
       "filed-branch": FILED_WITH_BRANCH, "filed-branch-key": FILED_WITH_BRANCH_KEY,
       "no-branch": NO_BRANCH, "parked": PARKED, "other-bullets": OTHER_BULLETS,
       "inline-prose": INLINE_PROSE}


def _awk(tmp_path: Path, active: str) -> list[list[str]]:
    main = tmp_path / "main"
    (main / "PyAutoMind").mkdir(parents=True, exist_ok=True)
    (main / "PyAutoMind" / "active.md").write_text(active)
    proc = source_worktree("worktree_list_claimed", hermetic_worktree_env(tmp_path))
    assert proc.returncode == 0, proc.stderr
    return [ln.split("\t") for ln in proc.stdout.splitlines() if ln]


def _py(active: str) -> set[tuple[str, str]]:
    return {(slug.split()[0], repo) for slug, sec in orch.claim_sections(active).items()
            for repo in sec["repos"]}


# --- the Python reader --------------------------------------------------------------

@pytest.mark.parametrize("active", [FILED, FILED_BLOCK, FILED_MARKER], ids=[
    "inline-ghost-rows", "block-form", "with-no-branch-marker"])
def test_filed_branchless_rows_claim_nothing(active):
    sections = orch.claim_sections(active)
    assert all(sec["repos"] == [] for sec in sections.values())
    assert all(sec["filed_not_started"] for sec in sections.values())
    assert orch.claimed_repos(sections) == {}
    assert orch._held_for(sections, "new-task", LIBS) is None


def test_the_ghost_rows_record_what_they_would_have_held():
    sections = orch.claim_sections(FILED)
    assert sections["dirty-map-noise"]["unclaimed"] == ["RepoArray", "RepoGalaxy", "RepoLens"]
    assert sections["scaling-community"]["unclaimed"] == ["RepoFit"]


@pytest.mark.parametrize("active, slug, repo", [
    pytest.param(LEGACY, "legacy-canonical", "RepoFit", id="legacy-canonical-checkout"),
    pytest.param(LEGACY_INLINE, "legacy-inline", "RepoGalaxy", id="legacy-inline"),
    pytest.param(FILED_WITH_WT, "filed-wt", "RepoFit", id="filed-with-worktree"),
    pytest.param(FILED_WITH_BRANCH, "filed-branch", "RepoFit", id="filed-with-branch"),
    pytest.param(FILED_WITH_BRANCH_KEY, "filed-branch-key", "RepoGalaxy",
                 id="filed-with-branch-key"),
])
def test_every_other_row_still_holds(active, slug, repo):
    sections = orch.claim_sections(active)
    assert not sections[slug]["filed_not_started"]
    assert orch._held_for(sections, "new-task", LIBS) == (repo, slug)


def test_no_branch_and_parked_readings_are_unchanged():
    assert orch.claim_sections(NO_BRANCH)["mixed"]["repos"] == ["RepoI", "RepoJ"]
    assert orch.claim_sections(PARKED)["parked-task"]["repos"] == []


def test_inline_free_text_names_no_repo():
    assert orch.claim_sections(INLINE_PROSE)["inline-prose"]["repos"] == ["RepoM"]
    assert orch.claim_sections(FILED_WITH_WT)["filed-wt"]["repos"] == ["RepoFit"]


# --- the awk reader -----------------------------------------------------------------

def test_worktree_list_claimed_skips_the_ghost_rows(tmp_path):
    assert _awk(tmp_path, FILED) == []
    assert _awk(tmp_path, FILED + LEGACY.split("\n", 1)[1]) == [
        ["legacy-canonical", "RepoFit", "", "-"], ["legacy-canonical", "RepoArray", "", "-"]]


@needs_git
def test_the_conflict_guard_lets_a_task_start_past_a_ghost_row(tmp_path):
    main = tmp_path / "main"
    (main / "PyAutoMind").mkdir(parents=True)
    (main / "PyAutoMind" / "active.md").write_text(FILED)
    env = hermetic_worktree_env(tmp_path)
    proc = source_worktree("worktree_check_conflict new-task " + " ".join(LIBS), env)
    assert proc.returncode == 0, proc.stderr
    (main / "PyAutoMind" / "active.md").write_text(LEGACY)
    proc = source_worktree("worktree_check_conflict new-task RepoFit", env)
    assert proc.returncode == 1 and "legacy-canonical" in proc.stderr


@pytest.mark.parametrize("name", sorted(ALL))
def test_both_readers_claim_the_same_repos(tmp_path, name):
    awk = {(t, r) for t, r, _b, _w in _awk(tmp_path, ALL[name])}
    assert awk == _py(ALL[name])


def test_both_readers_agree_on_the_whole_ledger(tmp_path):
    ledger = "# Active Tasks\n" + "".join(a.split("\n", 1)[1] + "\n" for a in ALL.values())
    awk = {(t, r) for t, r, _b, _w in _awk(tmp_path, ledger)}
    assert awk == _py(ledger)
    assert ("legacy-canonical", "RepoFit") in awk and ("dirty-map-noise", "RepoArray") not in awk


# --- the batch gates ----------------------------------------------------------------

def _target_of_ready_fixture() -> str:
    return re.search(r"(?m)^Target: (\S+)$", ready.PROMPT).group(1)


def _row(slug: str, status: str, repo: str) -> str:
    return (f"# Active tasks\n\n## {slug}\n- status: {status}\n"
            f"- prompt: active/{slug}.md\n- repos: {repo}\n")


@needs_git
def test_batch_ready_files_no_claimed_ruling_for_a_ghost_row(tmp_path):
    repo = _target_of_ready_fixture()
    res = ready._run(ready._mind(tmp_path, active=_row("ghost", "filed", repo)), tmp_path)
    assert ("example_task.md", "claimed") not in ready._gates(res)


@needs_git
def test_batch_ready_still_rules_on_a_legacy_claim(tmp_path):
    repo = _target_of_ready_fixture()
    res = ready._run(ready._mind(tmp_path, active=_row("legacy", "library-dev", repo)),
                     tmp_path)
    assert ("example_task.md", "claimed") in ready._gates(res)


@needs_git
def test_the_watcher_claim_gate_holds_nothing_on_a_ghost_row(tmp_path):
    repo = _target_of_ready_fixture()
    mind = ready._mind(tmp_path, active=_row("ghost", "filed", repo))
    recs = [{"path": ready.TASK, "declared_repos": [repo]}]
    kept, held = orch.on_origin(recs, mind, own=set())
    assert held == {} and [r["path"] for r in kept] == [ready.TASK]
    assert _batch.filed_not_started_notes(mind) == [
        f"claims: `ghost` is filed-not-started (status filed, no worktree or branch) — "
        f"holds nothing on {repo}"]
    mind2 = ready._mind(tmp_path / "b", active=_row("legacy", "library-dev", repo))
    _kept, held = orch.on_origin(recs, mind2, own=set())
    assert "claimed by `legacy`" in held[ready.TASK]


def test_brief_check_names_the_ghost_row_and_holds_nothing(plain_mind, demo_repos, tmp_path):
    (al, _af), _reads, _ = _claimed_repo_mind(plain_mind)
    (plain_mind / "active.md").write_text(_row("ghost", "filed", "demo_workspace"))
    _new(tmp_path, plain_mind)
    path = tmp_path / "brief.md"
    path.write_text(path.read_text().replace("  - tasks:", f"  - tasks:\n    - {al}", 1))
    _rc, out, _err = _check(tmp_path, path, plain_mind)
    res = json.loads(out)
    assert not any("claimed by" in w for w in res["warnings"]), res["warnings"]
    assert any(n.startswith("claims: `ghost` is filed-not-started") and
               n.endswith("holds nothing on demo_workspace") for n in res["notes"]), res["notes"]


def test_brief_check_still_warns_on_a_legacy_claim(plain_mind, demo_repos, tmp_path):
    (al, _af), _reads, _ = _claimed_repo_mind(plain_mind)
    (plain_mind / "active.md").write_text(_row("legacy", "library-dev", "demo_workspace"))
    _new(tmp_path, plain_mind)
    path = tmp_path / "brief.md"
    path.write_text(path.read_text().replace("  - tasks:", f"  - tasks:\n    - {al}", 1))
    _rc, out, _err = _check(tmp_path, path, plain_mind)
    warns = json.loads(out)["warnings"]
    assert any(w.startswith(f"brief.tasks: {Path(al).stem} will not start — repo "
                            "demo_workspace claimed by `legacy`") for w in warns), warns


def test_the_last_status_line_decides():
    assert orch.claim_sections(STATUS_CHANGED)["restarted"]["repos"] == ["RepoFit"]
    assert orch.claim_sections(UNCLOSED_PAREN)["wrapped"]["repos"] == []
