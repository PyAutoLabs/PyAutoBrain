#!/usr/bin/env python3
"""bin/docs_scope.py — may this `docs:` hygiene task merge unattended?

    pyauto-brain docs-scope <owner/repo>#<n> --prompt <task prompt>
    pyauto-brain docs-scope <owner/repo>#<n> --source-key <key>

WHY. A `docs:` hygiene finding (a stale `docs/api/*.rst` entry, M6,
PyAutoBrain#780) is `glance` only while its fix's diff stays under `docs/`;
any source change makes it the human's `/prm`. One check, run twice: by the
shift watcher before it starts a close-out (`_orchestrator._start_closeouts`,
for a `glance` or `notify` task) and as a stop in the in-turn tiered merge
(`/prm` reference.md "Tiered merge").

WHAT. The task's `Source-key:` (read from `--prompt`, or given as
`--source-key`) decides whether the limit applies: a key that does not start
`docs:` passes at once. Otherwise every changed path of the PR, and the old
path of a rename, must start `docs/`. A PR whose file list cannot be read
whole (gh fails, or GitHub's file cap) cannot tell.

Exit status: 0 passes (docs/ only, or not a docs: task), 1 a path outside
docs/ (a human /prm), 2 cannot tell, 64 usage. `gh` is behind the `run` seam
(a `subprocess.run`-shaped callable), so the tests are offline.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ci_verdict import GhError, UsageError, _gh, parse_ref  # noqa: E402

DOCS_SCOPE_KEY = "docs:"
DOCS_PREFIX = "docs/"
#: GitHub lists at most this many files of a PR; at the cap the list may be cut.
GH_FILES_CAP = 3000
EXIT_PASS, EXIT_OUTSIDE, EXIT_CANNOT, EXIT_USAGE = 0, 1, 2, 64
_SOURCE_KEY_RE = re.compile(r"(?m)^Source-key:[ \t]*(\S.*?)\s*$")


def applies(source_key: str | None) -> bool:
    """Whether a task with this `Source-key:` is held to docs/ only."""
    return str(source_key or "").startswith(DOCS_SCOPE_KEY)


def verdict(source_key: str | None, files: list[str] | None) -> tuple[int, str]:
    """``(exit code, one line)`` for a task's key and its PR's changed paths
    (None: they could not be read)."""
    if not applies(source_key):
        return EXIT_PASS, "not a docs: task — no path limit"
    if files is None:
        return EXIT_CANNOT, "docs: task, but its changed files cannot be read → human /prm"
    outside = sorted({f for f in files if not str(f).startswith(DOCS_PREFIX)})
    if outside:
        shown = ", ".join(outside[:5]) + (f" (+{len(outside) - 5} more)" if len(outside) > 5 else "")
        return EXIT_OUTSIDE, f"docs: task touches files outside docs/: {shown} → human /prm"
    return EXIT_PASS, f"docs/ only ({len(files)} file(s))"


def source_key_of(prompt: Path) -> str:
    """The prompt's `Source-key:` header, or ''."""
    m = _SOURCE_KEY_RE.search(prompt.read_text(encoding="utf-8", errors="replace"))
    return m.group(1) if m else ""


def pr_files(ref: str, run=None) -> list[str] | None:
    """Every path one PR changes (both sides of a rename), read-only through
    `gh api`; None when gh fails or the list may be cut at GitHub's cap."""
    run = run or subprocess.run
    repo, number = parse_ref(ref)
    try:
        rows = _gh(run, "--paginate", f"repos/{repo}/pulls/{number}/files?per_page=100",
                   "--jq", ".[] | {filename, previous_filename}")
    except GhError:
        return None
    if len(rows) >= GH_FILES_CAP or not all(isinstance(r, dict) for r in rows):
        return None
    paths = []
    for r in rows:
        paths += [p for p in (r.get("filename"), r.get("previous_filename")) if p]
    return paths if all(isinstance(p, str) for p in paths) else None


def main(argv=None, run=None) -> int:
    p = argparse.ArgumentParser(prog="pyauto-brain docs-scope",
                                description="Is a docs: hygiene task's PR docs/ only? "
                                            "Exit 0 passes, 1 outside docs/, 2 cannot tell.")
    p.add_argument("pr", help="owner/repo#N, owner/repo/pull/N or the PR URL")
    who = p.add_mutually_exclusive_group(required=True)
    who.add_argument("--prompt", type=Path, help="the task's prompt (its Source-key: header)")
    who.add_argument("--source-key", help="the task's Source-key")
    try:
        a = p.parse_args(argv)
    except SystemExit as e:
        return EXIT_USAGE if e.code else EXIT_PASS
    try:
        key = a.source_key if a.source_key is not None else source_key_of(a.prompt)
        parse_ref(a.pr)
    except (OSError, UsageError) as e:
        print(f"docs-scope: {e}", file=sys.stderr)
        return EXIT_USAGE
    files = pr_files(a.pr, run=run) if applies(key) else []
    code, line = verdict(key, files)
    print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
