#!/usr/bin/env python3
"""tokens: the organism's token-load budgets, read as a hygiene finding.

Two measurements that already exist, composed into one row:

- PyAutoMind `scripts/token_load.py report --json` — per-file sizes of the
  organs' AGENTS.md and the start_dev / prm procedure files, plus totals;
- PyAutoBrain `bin/check_skill_line_counts.sh` — every skill's mandatory load
  (SKILL.md + body) against the 200-line budget.

Each broken budget is one finding `{repo, file, reference: <budget id>}`. The
budget ids are fixed slugs (`agents-total`, `start_dev-lines`, `prm-lines`,
`skill-200`), so a ledger key `tokens:<repo>:<file>:<budget id>` never holds a
measured number; the numbers go in the finding's `measured` / `budget` fields.
A total is filed against its first file (the AGENTS total against the first
organ AGENTS.md token_load lists).

Only files inside the body map's checked-out repositories are measured, so a
laptop and the cloud board read the same thing: the AGENTS total is the sum of
the organ AGENTS.md files token_load measured (a workspace-root AGENTS.md,
which exists on a laptop only, is never part of it), and the skill scan is
limited to the library, organ, workspace and howto repositories the board
checks out. A file token_load could not find inside a repository, or a
declared organ repository missing on disk (named in `not_scanned`), makes the
row `partial`. The workspace-root AGENTS.md is reported in the summary only
(laptop-only, no budget, no finding). Without a Mind checkout nothing is
measured and the row is `advisory`. Read-only and stdlib only; it never edits a skill. Route a breach
to /refactor (move detail verbatim into the skill's `reference.md`).

Usage: _hygiene_tokens.py --root ROOT [--mind MIND_CHECKOUT]
                          [--detail | --json-row]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
BRAIN = HERE.parents[2]
SKILL_LINES = BRAIN / "bin" / "check_skill_line_counts.sh"
sys.path.insert(0, str(HERE.parents[1]))
from _repo_paths import bootstrap_repo_path, iter_checkouts, repo_path  # noqa: E402
sys.path.insert(0, str(HERE))
from _hygiene_repos import load_categories, resolve_map  # noqa: E402
from _hygiene_scan import finding_row  # noqa: E402

#: The budgets, passed to token_load so both read the same numbers.
AGENTS_BUDGET = 7500      # approximate tokens, organ AGENTS.md files summed
START_DEV_BUDGET = 400    # lines, start_dev entry + body + shared guides
PRM_BUDGET = 450          # lines, prm entry + body + shared guides
SKILL_BUDGET = 200        # lines, a skill's SKILL.md + body
#: The body-map categories the board checks out with their source.
CHECKED_OUT_CATEGORIES = ("library", "organ", "workspace", "howto")
#: token_load's line totals: (totals key, budget id, budget, first file's entry).
LINE_TOTALS = (
    ("start_dev_lines", "start_dev-lines", START_DEV_BUDGET, "start_dev entry"),
    ("prm_lines", "prm-lines", PRM_BUDGET, "prm entry"),
)


@dataclass(frozen=True)
class TokensFinding:
    repo: str
    file: str
    reference: str
    measured: int | float
    budget: int
    unit: str


@dataclass(frozen=True)
class Unmeasured:
    item: str
    reason: str


def token_load(root: Path, mind: Path) -> dict | None:
    script = mind / "scripts" / "token_load.py"
    if not script.is_file():
        return None
    proc = subprocess.run(
        [sys.executable, str(script), "report", "--json", "--root", str(root),
         "--agents-budget", str(AGENTS_BUDGET),
         "--start-dev-budget", str(START_DEV_BUDGET), "--prm-budget", str(PRM_BUDGET)],
        capture_output=True, text=True, timeout=120,
    )
    if proc.returncode != 0:
        return None
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None


def declared(root: Path) -> dict[str, str]:
    """``{repo: category}`` for the body map's checked-out categories; empty
    without a body map."""
    path = resolve_map()
    if path is None:
        return {}
    grouped = load_categories(path)
    return {name: category for category in CHECKED_OUT_CATEGORIES
            for name in grouped.get(category, [])}


def repo_dirs(root: Path, names) -> dict[str, Path]:
    """``{repo: resolved checkout}`` for the declared names present under root."""
    out = {}
    try:
        checkouts = {p.name: p for p in iter_checkouts(root)}
    except ValueError:
        checkouts = {}
    for name in names:
        where = checkouts.get(name)
        if where is None:
            try:
                where = repo_path(root, name)
            except ValueError:
                continue
        if where.is_dir():
            out[name] = where.resolve()
    return out


def locate(path: str, dirs: dict[str, Path]) -> tuple[str, str] | None:
    """``(repo, repo-relative path)`` of a file inside one of ``dirs``."""
    target = Path(path).resolve()
    for name, base in dirs.items():
        try:
            return name, target.relative_to(base).as_posix()
        except ValueError:
            continue
    return None


def skills_over(root: Path, repos: list[str]) -> list[tuple[str, int]] | None:
    """``[(skill dir relative to root, lines)]`` over the budget, scanning only
    ``repos`` (those holding a ``skills/`` directory); None when the check did
    not run."""
    if not repos:
        return []
    env = {**os.environ, "PYAUTO_ROOT": str(root)}
    try:
        proc = subprocess.run(
            ["bash", str(SKILL_LINES), str(SKILL_BUDGET), *repos],
            capture_output=True, text=True, env=env, timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if "OK:" not in proc.stdout and "FAIL:" not in proc.stdout:
        return None
    out = []
    for line in proc.stdout.splitlines():
        if line.startswith("OVER"):
            parts = line.split()
            out.append((parts[2], int(parts[1])))
    return out


def measure(root: Path, load: dict) -> tuple[list[TokensFinding], list[Unmeasured], dict,
                                            list[str]]:
    """``(findings, unmeasured items, report numbers, declared organs missing)``
    from a token_load report plus the skill scan, counting only files inside
    declared repos."""
    names = declared(root)
    mind = bootstrap_repo_path(root, "PyAuto" + "Mind")
    if mind.is_dir():
        names.setdefault(mind.name, "organ")
    dirs = repo_dirs(root, names)
    files = load.get("files") or {}
    findings: list[TokensFinding] = []
    unmeasured: list[Unmeasured] = []
    where: dict[str, tuple[str, str]] = {}
    for entry, row in files.items():
        place = locate(str(row.get("path", "")), dirs)
        if place is None:
            continue  # outside every declared repo (a workspace-root file)
        if row.get("missing"):
            unmeasured.append(Unmeasured(f"{place[0]}/{place[1]}", "absent"))
            continue
        where[entry] = place

    agents = [(entry, files[entry]) for entry in where
              if entry.endswith(" AGENTS") and names.get(where[entry][0]) == "organ"]
    agents_total = sum(int(row.get("tokens_approx") or 0) for _, row in agents)
    if agents and agents_total > AGENTS_BUDGET:
        repo, rel = where[agents[0][0]]
        findings.append(TokensFinding(repo, rel, "agents-total", agents_total,
                                      AGENTS_BUDGET, "approximate tokens"))

    totals = load.get("totals") or {}
    for key, budget_id, budget, first in LINE_TOTALS:
        lines = totals.get(key)
        if isinstance(lines, (int, float)) and lines > budget:
            repo, rel = where.get(first) or ("", first)
            findings.append(TokensFinding(repo, rel, budget_id, lines, budget, "lines"))

    skill_repos = sorted(n for n in names if n in dirs and (dirs[n] / "skills").is_dir())
    over = skills_over(root, skill_repos)
    if over is None:
        unmeasured.append(Unmeasured("skills", "line budget unmeasured"))
    else:
        for rel_dir, lines in over:
            place = locate(str(root / rel_dir / "SKILL.md"), dirs)
            repo, rel = place or ("", f"{rel_dir.rstrip('/')}/SKILL.md")
            findings.append(TokensFinding(repo, rel, "skill-200", lines, SKILL_BUDGET,
                                          "lines"))
    missing = sorted(n for n, category in names.items()
                     if category == "organ" and n not in dirs)
    workspace_agents = root / "AGENTS.md"
    numbers = {"agents_total": agents_total if agents else None,
               "workspace_agents": (math.ceil(workspace_agents.stat().st_size / 4)
                                    if workspace_agents.is_file() else None),
               "start_dev": totals.get("start_dev_lines"), "prm": totals.get("prm_lines"),
               "records": totals.get("completion_records"),
               "all_organs": totals.get("organ_agents_tokens_approx"),
               "skills_over": None if over is None else len(over)}
    return findings, unmeasured, numbers, missing


def summary_text(findings, numbers) -> str:
    parts = [
        (f"start_dev {numbers['start_dev'] if numbers['start_dev'] is not None else '?'} / "
         f"prm {numbers['prm'] if numbers['prm'] is not None else '?'} procedure lines"),
        (f"organ AGENTS ~{numbers['agents_total'] if numbers['agents_total'] is not None else '?'}"
         f"/{AGENTS_BUDGET} tokens"),
    ]
    if numbers.get("workspace_agents") is not None:
        parts.append(f"workspace AGENTS.md ~{numbers['workspace_agents']} tokens "
                     "(laptop-only; not budgeted)")
    else:
        parts.append("workspace AGENTS.md absent (laptop-only; not budgeted)")
    if numbers.get("all_organs") is not None:
        parts.append(f"all-organ AGENTS ~{numbers['all_organs']} tokens (report only)")
    if numbers["records"]:
        parts.append(f"record median {numbers['records']['median_lines']} lines")
    if numbers["skills_over"] is None:
        parts.append("skill line budget unmeasured")
    else:
        parts.append(f"{numbers['skills_over']} skills over {SKILL_BUDGET} lines")
    return (f"{len(findings)} token-load budgets broken: " + "; ".join(parts)
            + " (route breaches to /refactor)")


ADVISORY = ("token_load.py unavailable (no PyAutoMind checkout under the scan root) "
            "— nothing measured")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--mind", type=Path,
                        help="the Mind checkout (default: found under --root)")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--detail", action="store_true")
    output.add_argument("--json-row", action="store_true")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    mind = args.mind or bootstrap_repo_path(root, "PyAuto" + "Mind")

    load = token_load(root, mind)
    if load is None:
        if args.json_row:
            print(json.dumps({"mode": "tokens", "kind": "finding", "status": "advisory",
                              "count": None, "summary": ADVISORY,
                              "delegate": "/refactor"}, sort_keys=True))
        else:
            print(f"-1|{ADVISORY}")
        return 0
    findings, unmeasured, numbers, missing = measure(root, load)
    summary = summary_text(findings, numbers)
    if args.json_row:
        print(json.dumps(finding_row("tokens", findings, summary, errors=unmeasured or None,
                                     not_scanned=missing or None), sort_keys=True))
        return 0
    print(f"{len(findings)}|{summary}")
    if args.detail:
        for f in findings:
            label = {"start_dev-lines": "start_dev_lines", "prm-lines": "prm_lines",
                     "agents-total": "organ AGENTS total"}.get(f.reference)
            if label:
                print(f"  budget  {label}: {f.measured} > {f.budget} {f.unit} "
                      f"({f.repo}/{f.file})")
            else:
                print(f"  skill   {f.repo}/{f.file} ({f.measured} lines of SKILL.md + body "
                      f"> {f.budget})")
        for item in unmeasured:
            print(f"  absent  {item.item} ({item.reason}, not counted)")
        for name in missing:
            print(f"  absent  {name} (declared organ repo not on disk, not measured)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
