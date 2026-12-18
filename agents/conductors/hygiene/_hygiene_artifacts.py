#!/usr/bin/env python3
"""artifacts: tracked files that look like leaked generated outputs, one
finding per file.

Two patterns over `git ls-files`: anything under a run-output directory
(`output/` or `outputs/`, but not a `.gitignore` there and not the `output_test`
fixture directory, which the pattern never matches), plus stray data files
(`.fits`, `.hdf5`, `.npy`, `.npz`, `.pkl`, `.pt`) outside `dataset/`, `files/`,
`output_test/` and `test_*` fixture directories. Such files belong in
`.gitignore`, unless the repo ships them: a data file matched by its
`pyproject.toml` `[tool.setuptools.package-data]` globs (resolved through
`[tool.setuptools.package-dir]`) is declared package data and never flagged.
Wildcard package keys (`*`, `""`) name no directory and are not read.

The repositories are `hygiene.sh`'s SCAN_REPOS (body-map library + organ +
workspace, `_hygiene_scan.code_scan_set`). Each finding is `{repo, file}` with
a repo-relative path, so its ledger key is `artifacts:<repo>:<path>`. A
repository git cannot read, or a declared one missing on disk (named in
`not_scanned`), makes the row `partial`. Stdlib plus `git`;
read-only.

Usage: _hygiene_artifacts.py --root ROOT [--json-row | --summary]
"""

from __future__ import annotations

import ast
import fnmatch
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

try:  # Python >= 3.11
    import tomllib
except ModuleNotFoundError:  # older interpreter: tomli if installed, else _toml_table
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ModuleNotFoundError:
        tomllib = None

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


_TABLE_HEADER = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*(#.*)?$")


def _literal(value: str):
    """A TOML string or string-array value as Python, trailing comment allowed; else None."""
    for candidate in (value, value.rsplit("#", 1)[0]):
        try:
            return ast.literal_eval(candidate.strip())
        except (SyntaxError, ValueError):
            pass
    return None


def _toml_table(text: str, name: str) -> dict:
    """Read one flat TOML table of string or string-list values without a TOML parser.

    The fallback for interpreters with neither tomllib nor tomli: setuptools'
    package-data and package-dir tables hold only quoted keys and string
    (or string-array) values, which Python's literal syntax reads as they are.
    Inline tables, quoted header segments and non-string values are not read:
    each only leaves a file flagged, never wrongly exempts one.
    """
    table: dict = {}
    inside, pending = False, ""
    for line in text.splitlines():
        header = _TABLE_HEADER.match(line) if not pending else None
        if header:
            inside = header.group(1).replace(" ", "") == name
            continue
        if not inside or not (pending or line.strip()) or line.lstrip().startswith("#"):
            continue
        pending += line + "\n"
        key, sep, value = pending.partition("=")
        if not sep:
            pending = ""
            continue
        parsed = _literal(value)
        if parsed is None:
            continue          # a multi-line array not yet closed: read on
        table[key.strip().strip("\"'")] = parsed
        pending = ""
    return table


def _setuptools_tables(repo: Path) -> tuple[dict, dict]:
    """The repo's ([package-data], [package-dir]) tables; empty when unreadable."""
    try:
        text = (repo / "pyproject.toml").read_text()
    except (OSError, UnicodeDecodeError):
        return {}, {}
    if tomllib is not None:
        try:
            setuptools = tomllib.loads(text).get("tool", {}).get("setuptools", {})
        except tomllib.TOMLDecodeError:
            return {}, {}
        return setuptools.get("package-data", {}) or {}, setuptools.get("package-dir", {}) or {}
    return (_toml_table(text, "tool.setuptools.package-data"),
            _toml_table(text, "tool.setuptools.package-dir"))


def _package_path(package: str, package_dir: dict) -> str:
    """A dotted package name as a repo-relative directory, through [package-dir]."""
    parts = package.split(".")
    for cut in range(len(parts), -1, -1):
        prefix = ".".join(parts[:cut])
        if prefix in package_dir:
            base = str(package_dir[prefix]).strip("/").removeprefix("./")
            return "/".join(p for p in (base, *parts[cut:]) if p)
    return "/".join(parts)


def _segments_match(parts: list[str], pattern: list[str]) -> bool:
    if not pattern:
        return not parts
    head, rest = pattern[0], pattern[1:]
    if head == "**":          # zero or more folders, never hidden ones
        return _segments_match(parts, rest) or bool(
            parts and not parts[0].startswith(".") and _segments_match(parts[1:], pattern))
    if not parts or (parts[0].startswith(".") and not head.startswith(".")):
        return False
    return fnmatch.fnmatchcase(parts[0], head) and _segments_match(parts[1:], rest)


def _glob_match(rel: str, pattern: str) -> bool:
    """setuptools package-data glob (`glob.glob`, recursive): `*` stays within one
    folder name, `**` is zero or more folders, and neither matches a dot-name."""
    return _segments_match(rel.split("/"), pattern.split("/"))


def package_data_globs(repo: Path) -> list[str]:
    """The repo-relative globs of the files its pyproject.toml ships as package data."""
    package_data, package_dir = _setuptools_tables(repo)
    globs = []
    for package, patterns in package_data.items():
        if package in ("", "*") or not isinstance(package, str):
            continue
        if isinstance(patterns, str):
            patterns = [patterns]
        base = _package_path(package, package_dir)
        globs += [f"{base}/{p.lstrip('/')}" if base else p.lstrip("/")
                  for p in patterns if isinstance(p, str) and p]
    return globs


def _is_package_data(path: str, globs: list[str]) -> bool:
    return any(_glob_match(path, glob) for glob in globs)


def leaked_files(repo: Path) -> list[str]:
    """The tracked files in one repo that look like leaked outputs or data."""
    outputs = {p for p in _ls_files(repo) if OUTPUT_DIR.search(p) and not GITIGNORE.search(p)}
    shipped = package_data_globs(repo)
    data = {p for p in _ls_files(repo, *DATA_EXTS)
            if not FIXTURE_DIR.search(p) and not _is_package_data(p, shipped)}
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
