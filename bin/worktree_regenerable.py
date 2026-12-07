#!/usr/bin/env python3
"""worktree_regenerable.py — the allowlist of files `worktree_remove` may delete.

`worktree_remove` (bin/worktree.sh) deletes a task worktree with
`git worktree remove --force`, which takes every untracked and ignored file
with it. Before this helper it refused on untracked files and deleted ignored
ones without looking, so close-out workers decided for themselves what was
regenerable before they cleaned a tree (shift-reliability incident 11). The
human ruled the answer instead (ruling R9, 2026-12-07: simulated datasets and
test-mode output are safe to delete). This file is that ruling, and the only
place it lives: a close-out cites it and never judges a file itself.

__The allowlist__

Every untracked or ignored file in the repo (`git ls-files --others`) falls
into exactly one category. Only the first three may be deleted:

``simulated-dataset``  a file inside an untracked `dataset/<type>/<name>/`
                       folder, in a repo whose datasets `clean_slate.sh`
                       already sweeps (its `DATASET_REPOS`), that
                       `dataset_provenance.py` rules REGENERABLE: a script in
                       the same repo demonstrably writes it, with no network
                       fetch. DOWNLOADED and ORPHAN folders stay, as do loose
                       files next to committed data and any folder holding a
                       tracked file.
``test-mode-output``   `output/test_mode/...` (where the model-fitting library puts every
                       search's output while `PYAUTO_TEST_MODE` is set), and
                       the smoke harness's reports at the repo root:
                       `test_report.md`, `test_results/...`, `test-results/...`.
``tool-cache``         Python and tool caches at any depth: `__pycache__/`,
                       `*.pyc`, `.pytest_cache/`, `.mypy_cache/`,
                       `.ruff_cache/`, `.ipynb_checkpoints/`. Not data; they
                       rebuild on the next run.
``keep``               everything else. One `keep` file makes `worktree_remove`
                       refuse and name it.

Extending the allowlist is the human's ruling, never a worker's.

Usage:
    worktree_regenerable.py --repo <worktree> [--name <repo name>] [--limit N]

Exit 0: every untracked/ignored file is on the allowlist; prints one
``deletes <n> <category>`` line per category with files. Exit 1: prints
``keep <path>`` for each file outside it (up to --limit, then a count).
Exit 2: the check itself failed; the caller must refuse.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROVENANCE = HERE / "dataset_provenance.py"
CLEAN_SLATE = HERE / "clean_slate.sh"

CATEGORIES = ("simulated-dataset", "test-mode-output", "tool-cache")

# Test-mode output, anchored at the repo root: a directory prefix or one file.
TEST_MODE_DIRS = ("output/test_mode/", "test_results/", "test-results/")
TEST_MODE_FILES = ("test_report.md",)

# Tool caches at any depth: a path component, or a file suffix.
CACHE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
              ".ipynb_checkpoints"}
CACHE_SUFFIXES = (".pyc",)

# Tests point this at synthetic repo names; unset, the list is clean_slate.sh's.
DATASET_REPOS_ENV = "PYAUTO_REGENERABLE_DATASET_REPOS"


def dataset_repos() -> set[str]:
    """The repos whose simulated datasets may go: `DATASET_REPOS` in
    clean_slate.sh, so the two sweeps never disagree about where they look."""
    override = os.environ.get(DATASET_REPOS_ENV)
    if override is not None:
        return set(override.split())
    match = re.search(r"^DATASET_REPOS=\(([^)]*)\)", CLEAN_SLATE.read_text(), re.M)
    if not match:
        raise RuntimeError(f"no DATASET_REPOS=(...) in {CLEAN_SLATE}")
    return set(match.group(1).replace("\\", " ").split())


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout


def others(repo: Path) -> list[str]:
    """Every file git does not track, ignored or not, one path per file."""
    out = _git(repo, "ls-files", "--others", "-z")
    return [p for p in out.split("\0") if p]


def static_category(path: str) -> str | None:
    """The category a path earns from its name alone, or None."""
    parts = path.split("/")
    if any(part in CACHE_DIRS for part in parts[:-1]) or path.endswith(CACHE_SUFFIXES):
        return "tool-cache"
    if path in TEST_MODE_FILES or path.startswith(TEST_MODE_DIRS):
        return "test-mode-output"
    return None


def regenerable_datasets(repo: Path, folders: set[str]) -> set[str]:
    """The `dataset/<type>/<name>` folders dataset_provenance.py rules
    REGENERABLE. A folder holding any tracked file is never a candidate."""
    candidates = sorted(f for f in folders if not _git(repo, "ls-files", "--", f).strip())
    if not candidates:
        return set()
    result = subprocess.run(
        [sys.executable, str(PROVENANCE), "--repo", str(repo), *candidates],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"dataset_provenance.py failed (exit {result.returncode}): "
                           f"{result.stderr.strip()}")
    regenerable = set()
    for line in result.stdout.splitlines():
        verdict, _, rel = line.partition(" ")
        if verdict == "REGENERABLE":
            regenerable.add(rel.strip())
    return regenerable


def classify(repo: Path, name: str) -> dict[str, list[str]]:
    """Map each category (and `keep`) to its files."""
    files = others(repo)
    found: dict[str, list[str]] = {c: [] for c in (*CATEGORIES, "keep")}
    pending = []
    for path in files:
        category = static_category(path)
        if category:
            found[category].append(path)
        else:
            pending.append(path)

    folders = {}
    if name in dataset_repos():
        for path in pending:
            parts = path.split("/")
            if parts[0] == "dataset" and len(parts) >= 4:
                folders[path] = "/".join(parts[:3])
    regenerable = regenerable_datasets(repo, set(folders.values())) if folders else set()

    for path in pending:
        if folders.get(path) in regenerable:
            found["simulated-dataset"].append(path)
        else:
            found["keep"].append(path)
    return found


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, type=Path, help="worktree root")
    parser.add_argument("--name", help="repo name (default: the folder name)")
    parser.add_argument("--limit", type=int, default=20,
                        help="most `keep` paths to print (default 20)")
    args = parser.parse_args(argv)
    try:
        found = classify(args.repo, args.name or args.repo.name)
    except (subprocess.CalledProcessError, RuntimeError, OSError) as error:
        print(f"error {error}", file=sys.stderr)
        return 2
    keep = found["keep"]
    if keep:
        for path in keep[: args.limit]:
            print(f"keep {path}")
        if len(keep) > args.limit:
            print(f"keep ... and {len(keep) - args.limit} more")
        return 1
    for category in CATEGORIES:
        if found[category]:
            print(f"deletes {len(found[category])} {category}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
