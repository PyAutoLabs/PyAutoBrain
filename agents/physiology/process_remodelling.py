"""Remodelling (architecture orchestrator) behind the process contract.

A review reads one library's committed history between two commits that the
brief names, and reports what it finds. It changes no code, files no task and
merges nothing: its executor is `review`, which the registry never lets hold a
merge tier.

A brief names each review as `<library> <base>..<tip>`, under `reviews:` in its
`remodelling:` block. The commits are fixed there so that nothing has to scan a
repository while a shift runs.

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
)


def parse_scope(text: str) -> dict | None:
    """{library, base, tip} of one named review, or None."""
    match = _SCOPE.fullmatch(" ".join(text.split()))
    return match.groupdict() if match else None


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
    batch records, which also hold the reviews that found nothing."""
    from _remodelling_findings import _exists, load

    tips = [
        review["tip"]
        for row in load(mind, "origin/main").values()
        if row["library"] == library
        for review in row["reviews"]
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


def scope_reason(mind: Path, scope: dict) -> tuple[str, dict]:
    """(why the review cannot run, "" when it can; the scope with its checkout
    and full commit IDs)."""
    from process_adaptation import organ_beside
    from _repo_paths import manifest_field

    library = scope["library"]
    try:
        manifest = (Path(mind) / "repos.yaml").read_text(encoding="utf-8")
    except OSError:
        return "the Mind's repos.yaml cannot be read", scope
    if library not in manifest_field(manifest, "github"):
        return f"{library} is not in the Mind's repos.yaml", scope
    repo = organ_beside(Path(mind), library)
    if not (repo / ".git").exists():
        return f"no checkout of {library} at {repo}", scope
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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Print the reviews a brief can name.")
    parser.add_argument("library", nargs="+")
    parser.add_argument("--mind", type=Path, required=True)
    parser.add_argument("--days", type=int, default=90, help="for a first review")
    args = parser.parse_args(argv)
    warnings.simplefilter("ignore", SyntaxWarning)
    for library in args.library:
        name, said = plan(args.mind, library, args.days)
        print(f"- {name}\n  # {said}" if name else f"# {library}: nothing to review: {said}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
