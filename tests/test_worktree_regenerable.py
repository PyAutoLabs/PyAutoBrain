"""tests/test_worktree_regenerable.py — worktree_remove's regenerable allowlist.

Shift-reliability 4b (ruling R9, "delete them they are safe"): close-out
workers judged for themselves that worktree data was regenerable before
deleting it. `worktree_remove` now asks `bin/worktree_regenerable.py`: untracked
and ignored files on the human-ruled allowlist (simulated datasets, test-mode
output, tool caches) go; anything else makes it refuse and name the paths.

Drives the real bash function against a fixture PYAUTO_MAIN with synthetic
repo names.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from _helpers import BRAIN_HOME, git_in, human_environ, init_repo, load_module, source_worktree

regen = load_module("worktree_regenerable", "bin/worktree_regenerable.py")

REPO = "demo_workspace"

GITIGNORE = "dataset/**\noutput/\n__pycache__/\n.pytest_cache/\ntest_report.md\n"

# A simulator that writes dataset/imaging/simple: dataset_provenance.py's
# write-site rule credits it, so the folder is REGENERABLE.
SIMULATOR = (
    "import json\n"
    "from pathlib import Path\n"
    'dataset_path = Path("dataset", "imaging", "simple")\n'
    'json.dump({}, open(dataset_path / "data.json", "w"))\n'
)


def _env(tmp_path: Path, dataset_repos: str = REPO) -> dict:
    # human_environ(): the tests run inside agent sessions too, and the
    # create step below uses the human's PYAUTO_WT_FORCE=1.
    return human_environ() | {
        "PYAUTO_MAIN": str(tmp_path / "main"),
        "PYAUTO_WT_ROOT": str(tmp_path / "wt"),
        "PYAUTO_REGENERABLE_DATASET_REPOS": dataset_repos,
    }


def _worktree(tmp_path: Path, dataset_repos: str = REPO) -> tuple[Path, dict]:
    """A task worktree `task` holding one checkout of the synthetic repo."""
    main = tmp_path / "main"
    (main / "PyAutoMind").mkdir(parents=True)
    (main / "PyAutoMind" / "repos.yaml").write_text(
        f"repos:\n  {REPO}:\n    path: ws/{REPO}\n    package: demo\n"
    )
    repo = init_repo(main / "ws" / REPO, remote=tmp_path / "remote.git")
    (repo / ".gitignore").write_text(GITIGNORE)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "simulator.py").write_text(SIMULATOR)
    git_in(repo, "add", ".gitignore", "scripts/simulator.py")
    git_in(repo, "commit", "-q", "-m", "workspace")
    git_in(repo, "push", "-q", "origin", "main")

    env = _env(tmp_path, dataset_repos)
    made = source_worktree(f"worktree_create task {REPO}", env | {"PYAUTO_WT_FORCE": "1"})
    assert made.returncode == 0, made.stderr
    return tmp_path / "wt" / "task" / REPO, env


def _write(root: Path, *paths: str) -> None:
    for rel in paths:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n")


REGENERABLE = (
    "dataset/imaging/simple/data.fits",
    "dataset/imaging/simple/data.json",
    "output/test_mode/imaging/fit/samples.csv",
    "test_report.md",
    "test-results/smoke.json",
    "scripts/__pycache__/simulator.cpython-313.pyc",
    ".pytest_cache/v/cache/nodeids",
)


def _remove(env: dict):
    return source_worktree("worktree_remove task", env)


def test_removes_files_on_the_allowlist(tmp_path):
    checkout, env = _worktree(tmp_path)
    _write(checkout, *REGENERABLE)
    result = _remove(env)
    assert result.returncode == 0, result.stderr
    assert not checkout.parent.exists()
    assert "2 simulated-dataset" in result.stdout
    assert "3 test-mode-output" in result.stdout
    assert "2 tool-cache" in result.stdout


@pytest.mark.parametrize("stray", [
    pytest.param("output/imaging/real_fit/samples.csv", id="non-test-mode-output"),
    pytest.param("dataset/imaging/observed_lens/data.fits", id="orphan-dataset-no-writer"),
    pytest.param("dataset/imaging/loose.fits", id="loose-dataset-file"),
    pytest.param("notes.txt", id="untracked-not-ignored"),
    pytest.param("results/run_01/summary.json", id="untracked-results-folder"),
])
def test_refuses_and_names_files_outside_the_allowlist(tmp_path, stray):
    checkout, env = _worktree(tmp_path)
    _write(checkout, *REGENERABLE, stray)
    result = _remove(env)
    assert result.returncode == 1
    assert "outside the regenerable allowlist" in result.stderr
    assert stray in result.stderr
    assert "bin/worktree_regenerable.py" in result.stderr
    # Nothing was deleted: the allowlisted files are still there too.
    assert (checkout / stray).exists()
    assert (checkout / REGENERABLE[0]).exists()


def test_downloaded_dataset_is_kept(tmp_path):
    checkout, env = _worktree(tmp_path)
    (checkout / "scripts" / "fetch.py").write_text(
        "import urllib.request\n"
        "from pathlib import Path\n"
        'dataset_path = Path("dataset", "imaging", "survey")\n'
        'urllib.request.urlretrieve("https://example.invalid/d", "d")\n'
        'open(dataset_path / "data.fits", "w").write("x")\n'
    )
    git_in(checkout, "add", "scripts/fetch.py")
    git_in(checkout, "commit", "-q", "-m", "fetch")
    _write(checkout, "dataset/imaging/survey/data.fits")
    result = _remove(env)
    assert result.returncode == 1
    assert "dataset/imaging/survey/data.fits" in result.stderr


def test_simulated_dataset_outside_the_dataset_repos_is_kept(tmp_path):
    checkout, env = _worktree(tmp_path, dataset_repos="other_workspace")
    _write(checkout, "dataset/imaging/simple/data.fits")
    result = _remove(env)
    assert result.returncode == 1
    assert "dataset/imaging/simple/data.fits" in result.stderr


def test_tracked_changes_still_refuse_as_dirty(tmp_path):
    checkout, env = _worktree(tmp_path)
    (checkout / "scripts" / "simulator.py").write_text("# edited\n")
    result = _remove(env)
    assert result.returncode == 1
    assert "dirty repos" in result.stderr
    assert checkout.exists()


def test_clean_worktree_removes_quietly(tmp_path):
    checkout, env = _worktree(tmp_path)
    result = _remove(env)
    assert result.returncode == 0, result.stderr
    assert "deleting regenerable" not in result.stdout
    assert not checkout.parent.exists()


def test_long_keep_list_is_capped(tmp_path):
    checkout, env = _worktree(tmp_path)
    _write(checkout, *(f"results/r{i:02d}.json" for i in range(25)))
    result = _remove(env)
    assert result.returncode == 1
    assert "and 5 more" in result.stderr


@pytest.mark.parametrize("path,category", [
    ("pkg/__pycache__/m.cpython-313.pyc", "tool-cache"),
    ("m.pyc", "tool-cache"),
    ("notebooks/.ipynb_checkpoints/a.ipynb", "tool-cache"),
    ("output/test_mode/a/b.json", "test-mode-output"),
    ("test_results/x.txt", "test-mode-output"),
    ("test_report.md", "test-mode-output"),
    # Anchored at the root: a nested output/test_mode is not the search's.
    ("sub/output/test_mode/a.json", None),
    ("sub/test_report.md", None),
    ("output/fit/samples.csv", None),
    ("output/test_mode_old/a.json", None),
])
def test_static_categories(path, category):
    assert regen.static_category(path) == category


def test_dataset_repos_follow_clean_slate(monkeypatch):
    monkeypatch.delenv(regen.DATASET_REPOS_ENV, raising=False)
    repos = regen.dataset_repos()
    assert repos
    text = (BRAIN_HOME / "bin" / "clean_slate.sh").read_text()
    assert all(name in text for name in repos)


def test_closeout_template_cites_the_allowlist():
    template = (BRAIN_HOME / "agents" / "conductors" / "batch" / "closeout_template.md").read_text()
    assert "bin/worktree_regenerable.py" in template
