"""Remodelling (architecture orchestrator) behind the process contract.

A review reads one library's committed history between two commits that the
brief names, and reports what it finds. It changes no code, files no task and
merges nothing: its executor is `review`, which the registry never lets hold a
merge tier.

A brief names each review as `<library> <base>..<tip>`, under `reviews:` in its
`remodelling:` block. The commits are fixed there so that nothing has to scan a
repository while a shift runs. A third word limits what the review reads: `unread`
for the leads an earlier review of that range left, `recheck` for approved findings
whose files have changed since.

Reads committed Git objects and local files only. It starts nothing: the shift
does (`_reviews.py`). Run as a script, it prints the lines a brief can name.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import warnings
from pathlib import Path

from _contract import Process, brief_module
from _remodelling_discovery import discover, git

REVIEWS_KEY = "reviews"
NOT_LIVE = "Remodelling is not live yet"
#: Discovery's limits for a review, enough for about 90 days of one library.
LIMITS = {"commits": 1000, "files": 3000}
#: How a digest line says a review gave a result (`_reviews.digest_lines`).
COMPLETED = "completed"
_SCOPE = re.compile(
    r"(?P<library>[A-Za-z0-9][\w.-]*) (?P<base>[0-9a-f]{12,40})\.\.(?P<tip>[0-9a-f]{12,40})"
    r"(?: (?P<focus>unread|recheck))?"
)
#: What a focused review needs, when it has nothing to read.
_NOTHING = {
    "unread": "no unread leads are saved for that range",
    "recheck": "no approved finding has changed files at that tip",
}


def parse_scope(text: str) -> dict | None:
    """{library, base, tip, focus} of one named review, or None. `focus` is "" for a
    review of everything in its range."""
    match = _SCOPE.fullmatch(" ".join(text.split()))
    return match.groupdict("") if match else None


def named(brief: dict) -> list[str]:
    """The reviews the brief's Remodelling block names, in order, single-spaced."""
    block = brief_module().processes_of(brief).get("remodelling") or {}
    node = (block.get("block") or {}).get(REVIEWS_KEY)
    return [" ".join(child["text"].split()) for child in node["children"]] if node else []


def scope_errors(brief: dict) -> list[str]:
    """What is wrong with how the block names its reviews."""
    if "remodelling" not in brief_module().processes_of(brief):
        return []
    names, errors, seen = named(brief), [], set()
    if not names:
        errors.append("missing or empty: name each review as <library> <base>..<tip>")
    for text in names:
        scope = parse_scope(text)
        if scope is None:
            errors.append(f"{text!r} is not <library> <base>..<tip> with commit IDs")
        elif scope["library"] in seen:
            errors.append(f"{scope['library']} named twice: one review per library")
        else:
            seen.add(scope["library"])
    return [f"brief.processes.remodelling.{REVIEWS_KEY}: {error}" for error in errors]


def _resolve(repo: Path, commit: str) -> str | None:
    try:
        found = git(repo, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}")
    except (OSError, subprocess.SubprocessError):
        return None
    return found.decode().strip()


def _behind(repo: Path, old: str, new: str) -> bool:
    try:
        git(repo, "merge-base", "--is-ancestor", old, new)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def reviewed(mind: Path, library: str) -> list[str]:
    """The tips already reviewed for a library: from its findings, and from the
    batch records, which also hold the reviews that found nothing.

    A focused review is left out. It read a few pairs, not everything to its tip."""
    from _remodelling_findings import _exists, load

    tips = [
        review["tip"]
        for row in load(mind, "origin/main").values()
        if row["library"] == library
        for review in row["reviews"]
        if not review.get("focus")
    ]
    line = re.compile(
        rf"^- {re.escape(library)} [0-9a-f]+\.\.([0-9a-f]+) — {COMPLETED}:", re.M
    )
    if _exists(mind, "origin/main", "batches"):
        # A shift's Mind checkout is not pulled while it runs.
        found = ("grep", "-h", "--no-line-number", "--no-color", "-F", "-e", f" — {COMPLETED}:", "origin/main")
        try:
            tips += line.findall(git(mind, *found, "--", "batches/*.md").decode())
        except subprocess.CalledProcessError as error:
            if error.returncode != 1:  # 1 is no match
                raise
    else:
        for record in sorted((Path(mind) / "batches").glob("*.md")):
            tips += line.findall(record.read_text(encoding="utf-8", errors="replace"))
    return list(dict.fromkeys(tips))


def checkout_reason(mind: Path, name: str) -> tuple[str, Path | None]:
    """(why this repository cannot be read, "" when it can; its checkout)."""
    from process_adaptation import organ_beside
    from _repo_paths import manifest_field

    try:
        manifest = (Path(mind) / "repos.yaml").read_text(encoding="utf-8")
    except OSError:
        return "the Mind's repos.yaml cannot be read", None
    if name not in manifest_field(manifest, "github"):
        return f"{name} is not in the Mind's repos.yaml", None
    repo = organ_beside(Path(mind), name)
    if not (repo / ".git").exists():
        return f"no checkout of {name} at {repo}", None
    return "", repo


def scope_reason(mind: Path, scope: dict) -> tuple[str, dict]:
    """(why the review cannot run, "" when it can; the scope with its checkout
    and full commit IDs)."""
    library = scope["library"]
    why, repo = checkout_reason(mind, library)
    if why:
        return why, scope
    commits = {end: _resolve(repo, scope[end]) for end in ("base", "tip")}
    missing = [scope[end] for end, sha in commits.items() if sha is None]
    if missing:
        return f"{' and '.join(missing)} not in the checkout: fetch full history", scope
    scope = {**scope, **commits, "repo": str(repo)}
    if commits["base"] == commits["tip"]:
        return "the range is empty", scope
    if not _behind(repo, commits["base"], commits["tip"]):
        return "the base is not behind the tip", scope
    if not _behind(repo, commits["tip"], "origin/main"):
        return "the tip is not on origin/main", scope
    if scope["focus"]:
        from _remodelling_leads import chosen

        try:
            pairs = chosen(
                mind, library, repo, commits["base"], commits["tip"], scope["focus"]
            )
        except (OSError, ValueError, subprocess.SubprocessError):
            return "the recorded findings cannot be read", scope
        return "" if pairs else _NOTHING[scope["focus"]], scope
    try:
        done = reviewed(mind, library)
    except (OSError, ValueError, subprocess.SubprocessError):
        return "the recorded findings cannot be read", scope
    if any(commits["tip"].startswith(tip) for tip in done):
        return "already reviewed to that tip", scope
    return "", scope


class Remodelling(Process):
    NAME = "remodelling"

    def report(self, mind: Path, brief: dict) -> list[dict]:
        """Every review the brief names, with why it cannot run."""
        out = []
        for text in named(brief):
            scope = parse_scope(text)
            if scope is None:
                out.append({"name": text, "eligible": False, "reason": "not a review"})
                continue
            reason, scope = scope_reason(mind, scope)
            out.append({"name": text, **scope, "eligible": not reason, "reason": reason})
        return out

    def candidates(self, mind: Path, brief: dict) -> list[dict]:
        """The named reviews that can run."""
        return [review for review in self.report(mind, brief) if review["eligible"]]

    def admits(self, records: list[dict], brief: dict):
        """`_brief.scope`'s three answers, for reviews. Only a live process
        admits any, and only those its block names."""
        names = named(brief)
        live = self.entry()["status"] == "live"
        kept, rejected = [], []
        for record in records:
            if not live:
                rejected.append((record["name"], NOT_LIVE))
            elif record["name"] not in names:
                rejected.append((record["name"], "review not named by the brief"))
            elif not record["eligible"]:
                rejected.append((record["name"], record["reason"]))
            else:
                kept.append(record)
        return kept, rejected, names

    def digest_line(self, brief: dict, mind: Path | None = None) -> str:
        """One line per named review, and nothing for a brief that names none."""
        if mind is None:
            return ""
        return "\n".join(
            f"Remodelling: {review['name']} — {review['reason'] or 'can run'}"
            for review in self.report(mind, brief)
        )


PROCESS = Remodelling()


# --- planning, outside any shift -----------------------------------------------


def plan(mind: Path, library: str, days: int = 90) -> tuple[str, str]:
    """(the line a brief can name, what it covers) for a library's history since
    its last review, or since `days` ago; ("", why not) when there is none."""
    from process_adaptation import organ_beside

    repo = organ_beside(Path(mind), library)
    tip = _resolve(repo, "origin/main")
    if tip is None:
        return "", f"no checkout of {library} with an origin/main at {repo}"
    behind = [
        sha
        for sha in (_resolve(repo, old) for old in reviewed(mind, library))
        if sha and _behind(repo, sha, tip)
    ]
    if behind:
        # The newest is the one every other is behind.
        base = max(behind, key=lambda sha: sum(_behind(repo, old, sha) for old in behind))
    else:
        old = git(repo, "rev-list", "-1", f"--before={days} days ago", tip).decode().strip()
        base = old or git(repo, "rev-list", "--max-parents=0", tip).decode().split()[-1]
    name = f"{library} {base[:12]}..{tip[:12]}"
    why, scope = scope_reason(mind, parse_scope(name))
    if why:
        return "", why
    report = discover(scope["repo"], scope["base"], scope["tip"], **LIMITS)
    covers = f"{report['commits_seen']} commits, {len(report['leads'])} leads"
    return name, covers + "".join(f"; {gap}" for gap in report["gaps"])


def recheck(mind: Path, library: str) -> tuple[str, str, list[str]]:
    """(the line that reviews this library's changed approvals again, what it covers,
    what else its approvals need). The line is "" when none has changed."""
    from _remodelling_handoff import approvals
    from process_adaptation import organ_beside

    repo = organ_beside(Path(mind), library)
    tip = _resolve(repo, "origin/main")
    if tip is None:
        return "", "", []
    found = approvals(mind, library, repo, tip)
    notes = [f"reviewed again since you approved it, so rule on it again: {i}"
             for i in found["rule"]]
    notes += [f"approved, but {why}: {i}" for i, why in found["stuck"].items()]
    bases = list(dict.fromkeys(one["base"] for one in found["stale"]))
    if not bases:
        return "", "", notes
    # The oldest, so that every pair keeps the joint edits it was approved on.
    base = min(bases, key=lambda sha: sum(_behind(repo, old, sha) for old in bases))
    pairs = "; ".join(" and ".join(one["paths"]) for one in found["stale"])
    return (f"{library} {base[:12]}..{tip[:12]} recheck",
            f"approved, but the files changed since: {pairs}", notes)


def unread(mind: Path, library: str) -> list[tuple[str, str]]:
    """[(the line that reads an earlier review's unread leads, what it covers)]."""
    from _remodelling_leads import saved
    from process_adaptation import organ_beside

    repo = organ_beside(Path(mind), library)
    if not (repo / ".git").exists():
        return []
    return [
        (f"{library} {row['base'][:12]}..{row['tip'][:12]} unread",
         f"{len(pairs)} leads an earlier review did not read, best first")
        for row, pairs in saved(mind, library, repo)
    ]


def offers(mind: Path, library: str, days: int = 90) -> tuple[list[tuple[str, str]], list[str]]:
    """([(a line a brief can name, what it covers)], notes for the human), most
    useful first: approvals to check again, leads left unread, then new commits."""
    again, covers, notes = recheck(mind, library)
    lines = [(again, covers)] if again else []
    lines += unread(mind, library)
    name, said = plan(mind, library, days)
    if name:
        lines.append((name, said))
    else:
        notes.append(f"nothing {'new ' if lines else ''}to review: {said}")
    return lines, notes


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Print the reviews a brief can name.")
    parser.add_argument("library", nargs="+", help="its name in the Mind's repos.yaml")
    parser.add_argument("--mind", type=Path, required=True)
    parser.add_argument("--days", type=int, default=90, help="for a first review")
    args = parser.parse_args(argv)
    warnings.simplefilter("ignore", SyntaxWarning)
    for library in args.library:
        if "/" in library:
            parser.error(f"{library} is a path: give the library's name, as in repos.yaml")
    for library in args.library:
        lines, notes = offers(args.mind, library, args.days)
        for n, (name, said) in enumerate(lines):
            # A brief takes one review per library, so only the first is ready to paste.
            print(f"{'# or: ' if n else '- '}{name}\n  # {said}")
        for note in notes:
            print(f"# {library}: {note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
