#!/usr/bin/env python3
"""bin/pr_body_check.py — does a PR body close exactly the task's issue?

    python3 bin/pr_body_check.py --body-file <F|-> --issue <owner/repo#N | issue URL> [--allow-none]

Exit 0 only when the set of issues the body's closing keywords would close is
exactly {the task's issue} (or empty, with `--allow-none`: a second PR of a
multi-repo task, in a repo other than the issue's, may close nothing);
otherwise exit 1, printing what was found and what
was expected. Exit 2 on a bad `--issue` or an unreadable body file.

WHY. On 2026-12-07 parallel ship_library sub-agents wrote PR descriptions to
one fixed file in a shared scratchpad, so two PRs went out carrying another
task's body, and a merge closed the wrong issue (PyAutoBrain#819). The ship
skills run this before `gh pr create` and on the live body after it; /prm runs
it on the live body before `gh pr merge`.

Parsed forms (case-insensitive keyword close/closes/closed/fix/fixes/fixed/
resolve/resolves/resolved, optional colon): `#N` (resolved to the repo given in
`--issue`), `owner/repo#N` and `https://github.com/owner/repo/issues/N`. The
match is deliberately stricter than GitHub's (it also counts keywords inside
code spans): a false refusal costs a reworded body, a miss closes the wrong
issue.
"""

from __future__ import annotations

import argparse
import re
import sys

KEYWORD = r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)"
REPO = r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+"
REF = re.compile(
    rf"(?<![\w/-]){KEYWORD}:?\s+"
    rf"(?:https?://github\.com/(?P<url_repo>{REPO})/issues/(?P<url_n>\d+)"
    rf"|(?P<repo>{REPO})?#(?P<n>\d+))\b",
    re.IGNORECASE,
)
ISSUE_URL = re.compile(rf"^https?://github\.com/(?P<repo>{REPO})/issues/(?P<n>\d+)/?$")
ISSUE_REF = re.compile(rf"^(?P<repo>{REPO})#(?P<n>\d+)$")


def parse_issue(text: str) -> tuple[str, int]:
    """`owner/repo#N` or an issue URL -> (lower-cased owner/repo, N)."""
    text = text.strip()
    m = ISSUE_URL.match(text) or ISSUE_REF.match(text)
    if not m:
        raise ValueError(f"--issue must be owner/repo#N or an issue URL, got {text!r}")
    return m.group("repo").lower(), int(m.group("n"))


def closed_issues(body: str, repo: str) -> set[tuple[str, int]]:
    """Every (owner/repo, N) a closing keyword in `body` names; bare #N -> `repo`."""
    found: set[tuple[str, int]] = set()
    for m in REF.finditer(body):
        if m.group("url_n"):
            found.add((m.group("url_repo").lower(), int(m.group("url_n"))))
        else:
            found.add(((m.group("repo") or repo).lower(), int(m.group("n"))))
    return found


def check(body: str, issue: str, allow_none: bool = False) -> tuple[bool, str]:
    repo, n = parse_issue(issue)
    expected = {(repo, n)}
    found = closed_issues(body, repo)
    fmt = lambda s: ", ".join(f"{r}#{i}" for r, i in sorted(s)) or "none"  # noqa: E731
    if found == expected:
        return True, f"OK: body closes exactly {fmt(expected)}"
    if allow_none and not found:
        return True, f"OK: body closes nothing (--allow-none; task issue {fmt(expected)})"
    return False, (
        f"MISMATCH: body closes [{fmt(found)}]; expected exactly [{fmt(expected)}]. "
        "Is this another task's body? Rewrite it before creating or merging the PR."
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--body-file", required=True, help="PR body file, or - for stdin")
    ap.add_argument("--issue", required=True, help="owner/repo#N or issue URL")
    ap.add_argument(
        "--allow-none",
        action="store_true",
        help="also pass a body that closes no issue (a PR outside the issue's repo)",
    )
    args = ap.parse_args(argv)
    try:
        if args.body_file == "-":
            body = sys.stdin.read()
        else:
            with open(args.body_file, encoding="utf-8") as fh:
                body = fh.read()
        ok, msg = check(body, args.issue, args.allow_none)
    except (OSError, ValueError) as exc:
        print(f"pr_body_check: {exc}", file=sys.stderr)
        return 2
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
