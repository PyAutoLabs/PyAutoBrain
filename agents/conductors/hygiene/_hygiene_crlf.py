#!/usr/bin/env python3
"""crlf: executable scripts with CRLF line endings, one finding per file.

A CRLF shebang (`#!/bin/bash\\r`) breaks execution on Linux and HPC ("bad
interpreter"), so the files that count are every tracked `.sh` and every tracked
`.py` with mode 755 that holds a line ending in CR. Library `.py` CRLF is
cosmetic (Python reads it fine): it is counted in the summary only, never a
finding, since normalising it is a big diff for no functional gain.

The repositories are `hygiene.sh`'s SCAN_REPOS (body-map library + organ +
workspace, `_hygiene_scan.code_scan_set`). Each finding is `{repo, file}` with
a repo-relative path, so its ledger key is `crlf:<repo>:<path>`. A repository
git cannot read, or a declared one missing on disk (named in `not_scanned`),
makes the row `partial`. Stdlib plus `git`; read-only.

Usage: _hygiene_crlf.py --root ROOT [--json-row | --summary]
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hygiene_scan import code_scan_set, finding_row, main  # noqa: E402

DELEGATE = "/refactor"


@dataclass(frozen=True)
class CrlfFinding:
    repo: str
    file: str


@dataclass(frozen=True)
class ScanError:
    repo: str
    error: str


def _git_z(repo: Path, *args: str) -> list[str]:
    """NUL-separated output of a git command; `git grep` finding nothing
    (exit 1) is an empty list, any other failure raises."""
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False)
    if proc.returncode not in (0, 1) or (proc.returncode == 1 and args[0] != "grep"):
        raise OSError(proc.stderr.decode(errors="replace").strip()[:200]
                      or f"git {args[0]} exited {proc.returncode}")
    return [p for p in proc.stdout.decode(errors="surrogateescape").split("\0") if p]


def crlf_files(repo: Path) -> tuple[list[str], int]:
    """``(executable scripts with CRLF, count of .py with CRLF)`` in one repo."""
    shell = _git_z(repo, "grep", "-z", "-Il", "\r$", "--", "*.sh")
    python = _git_z(repo, "grep", "-z", "-Il", "\r$", "--", "*.py")
    executable = set()
    for entry in _git_z(repo, "ls-files", "-z", "--stage", "--", "*.py"):
        meta, _, path = entry.partition("\t")
        if meta.split(" ", 1)[0].endswith("755"):
            executable.add(path)
    scripts = sorted(set(shell) | (set(python) & executable))
    return scripts, len(python)


def row_for(root: Path) -> dict:
    try:
        present, missing = code_scan_set(root)
    except ValueError as error:
        present, missing = [], []
        errors = [ScanError("", str(error))]
    else:
        errors = []
    findings: list[CrlfFinding] = []
    cosmetic = 0
    detail = []
    for name, path in present:
        try:
            scripts, py_n = crlf_files(path)
        except OSError as error:
            errors.append(ScanError(name, str(error)))
            continue
        findings += [CrlfFinding(name, f) for f in scripts]
        cosmetic += py_n
        if scripts:
            detail.append(f"{name}:{len(scripts)}")
    summary = (f"{len(findings)} executable scripts w/ CRLF (BREAK on HPC — normalise + "
               f"add .gitattributes eol=lf): {' '.join(detail)}; {cosmetic} .py w/ CRLF "
               f"(cosmetic — leave, or '* text=auto' going forward) across "
               f"{len(present)}/{len(present) + len(missing)} scanned repos")
    row = finding_row("crlf", findings, summary, errors=errors or None,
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
