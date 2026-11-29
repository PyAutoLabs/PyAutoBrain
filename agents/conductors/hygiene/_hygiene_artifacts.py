#!/usr/bin/env python3
"""artifacts: tracked files that look like leaked generated outputs, one
finding per file.

Two patterns over `git ls-files`: anything under a run-output directory
(`output/` or `outputs/`, but not a `.gitignore` there and not the `output_test`
fixture directory, which the pattern never matches), plus stray data files
(`.fits`, `.hdf5`, `.npy`, `.npz`, `.pkl`, `.pt`) outside `dataset/`, `files/`,
`output_test/` and `test_*` fixture directories. Such files belong in
`.gitignore`.

The repositories are `hygiene.sh`'s SCAN_REPOS (body-map library + organ +
workspace, `_hygiene_scan.code_scan_set`). Each finding is `{repo, file}` with
a repo-relative path, so its ledger key is `artifacts:<repo>:<path>`. A
repository git cannot read, or a declared one missing on disk (named in
`not_scanned`), makes the row `partial`. Stdlib plus `git`;
read-only.

Usage: _hygiene_artifacts.py --root ROOT [--json-row | --summary]
"""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hygiene_scan import code_scan_set, finding_row, main  # noqa: E402

DELEGATE = "/repo_cleanup"
OUTPUT_DIR = re.compile(r"(^|/)outputs?/")
GITIGNORE = re.compile(r"(^|/)\.gitignore$")
DATA_EXTS = ("*.fits", "*.hdf5", "*.npy", "*.npz", "*.pkl", "*.pt")
FIXTURE_DIR = re.compile(r"(^|/)(dataset|test_[A-Za-z0-9_]*|files|output_test)/")


@dataclass(frozen=True)
class ArtifactFinding:
    repo: str
    file: str


@dataclass(frozen=True)
class ScanError:
    repo: str
    error: str


def _ls_files(repo: Path, *pathspec: str) -> list[str]:
    proc = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", "--", *pathspec],
                          capture_output=True, check=False)
    if proc.returncode != 0:
        raise OSError(proc.stderr.decode(errors="replace").strip()[:200]
                      or f"git ls-files exited {proc.returncode}")
    return [p for p in proc.stdout.decode(errors="surrogateescape").split("\0") if p]


def leaked_files(repo: Path) -> list[str]:
    """The tracked files in one repo that look like leaked outputs or data."""
    outputs = {p for p in _ls_files(repo) if OUTPUT_DIR.search(p) and not GITIGNORE.search(p)}
    data = {p for p in _ls_files(repo, *DATA_EXTS) if not FIXTURE_DIR.search(p)}
    return sorted(outputs | data)


def row_for(root: Path) -> dict:
    try:
        present, missing = code_scan_set(root)
    except ValueError as error:
        present, missing = [], []
        errors = [ScanError("", str(error))]
    else:
        errors = []
    findings: list[ArtifactFinding] = []
    detail = []
    for name, path in present:
        try:
            leaked = leaked_files(path)
        except OSError as error:
            errors.append(ScanError(name, str(error)))
            continue
        findings += [ArtifactFinding(name, f) for f in leaked]
        if leaked:
            detail.append(f"{name}:{len(leaked)} ")
    summary = (f"{len(findings)} tracked files look like leaked outputs/data across "
               f"{len(present)}/{len(present) + len(missing)} scanned repos: {''.join(detail)}"
               "(fix: gitignore + git rm --cached)")
    row = finding_row("artifacts", findings, summary, errors=errors or None,
                      not_scanned=missing or None)
    row["kind"] = "debris"
    row["delegate"] = DELEGATE
    if row["status"] == "finding":
        row["status"] = "debris"
    return row


def render_human(row: dict) -> None:
    print(row["summary"])
    for finding in row["findings"]:
        print(f"  {finding['repo']}/{finding['file']}")
    for error in row.get("parse_errors", []):
        print(f"  unread  {error['repo']}: {error['error']}")


if __name__ == "__main__":
    raise SystemExit(main(row_for, render_human))
