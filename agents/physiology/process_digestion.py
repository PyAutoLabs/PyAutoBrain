"""Digestion (software waste orchestrator) behind the process contract.

An inspection reads one area of one repository at one commit on `origin/main` and
reports what might be waste. It deletes nothing, files nothing and merges nothing: its
executor is `review`, which the registry never lets hold a merge tier.

A person runs it with `pyauto-brain digestion`, and a cloud shift can give it a share. The
watcher has no runner for it (`_brief.NO_RUNNER`), so `batch brief --check` refuses a
`digestion:` block. One would name each inspection as `<repo> <area> <tip>`, under
`inspections:`.

Reads committed Git objects and local files only, and starts nothing.
"""

import re
from collections import Counter
from pathlib import Path, PurePosixPath

from _contract import Process, brief_module
from process_remodelling import _behind, _resolve, checkout_reason

INSPECTIONS_KEY = "inspections"
NOT_LIVE = "Digestion is not live yet"
#: An area with more files than this is offered as its folders.
AREA_FILES = 60
_SCOPE = re.compile(r"(?P<repo>[A-Za-z0-9][\w.-]*) (?P<area>[\w./-]+) (?P<tip>[0-9a-f]{12,40})")


def parse_scope(text: str) -> dict | None:
    """{repo, area, tip} of one named inspection, or None."""
    match = _SCOPE.fullmatch(" ".join(text.split()))
    if not match or ".." in match["area"] or match["area"].startswith("/"):
        return None
    return {**match.groupdict(), "area": str(PurePosixPath(match["area"]))}


def named(brief: dict) -> list[str]:
    """The inspections the brief's Digestion block names, in order."""
    block = brief_module().processes_of(brief).get("digestion") or {}
    node = (block.get("block") or {}).get(INSPECTIONS_KEY)
    return [" ".join(child["text"].split()) for child in node["children"]] if node else []


def scope_reason(mind: Path, scope: dict) -> tuple[str, dict]:
    """(why the inspection cannot run, "" when it can; the scope with its checkout and
    full commit ID)."""
    from _digestion_evidence import LIMITS
    from _digestion_findings import cycles

    why, repo = checkout_reason(mind, scope["repo"])
    if why:
        return why, scope
    tip = _resolve(repo, scope["tip"])
    if tip is None:
        return f"{scope['tip']} not in the checkout: fetch full history", scope
    scope = {**scope, "tip": tip, "checkout": str(repo)}
    if not _behind(repo, tip, "origin/main"):
        return "the tip is not on origin/main", scope
    count = len(files(repo, tip, scope["area"]))
    if not count:
        return f"no files under {scope['area']}", scope
    if count > LIMITS["files"]:
        return f"{count} files, over the limit of {LIMITS['files']}: name a smaller area", scope
    try:
        done = cycles(mind, "origin/main").values()
    except ValueError:
        return "the recorded cycles cannot be read", scope
    if any(c["repo"] == scope["repo"] and c["tip"] == tip and _covers(c["area"], scope["area"])
           for c in done):
        return "already inspected at that tip", scope
    return "", scope


def files(repo: Path, tip: str, area: str = ".") -> list[str]:
    from _remodelling_discovery import git

    names = git(repo, "ls-tree", "-r", "-z", "--name-only", tip, "--", area)
    return [name for name in names.decode("utf-8", "replace").split("\0") if name]


def _covers(outer: str, inner: str) -> bool:
    return outer in (".", inner) or inner.startswith(outer + "/")


class Digestion(Process):
    NAME = "digestion"

    def report(self, mind: Path, brief: dict) -> list[dict]:
        """Every inspection the brief names, with why it cannot run."""
        out = []
        for text in named(brief):
            scope = parse_scope(text)
            why, scope = scope_reason(mind, scope) if scope else ("not an inspection", {})
            out.append({"name": text, **scope, "eligible": not why, "reason": why})
        return out

    def candidates(self, mind: Path, brief: dict) -> list[dict]:
        """The named inspections that could run."""
        return [one for one in self.report(mind, brief) if one["eligible"]]

    def admits(self, records: list[dict], brief: dict):
        """`_brief.scope`'s three answers. Only a live process admits any, and only those
        its block names."""
        names, live = named(brief), self.entry()["status"] == "live"
        kept, rejected = [], []
        for record in records:
            why = (NOT_LIVE if not live else
                   "inspection not named by the brief" if record["name"] not in names else
                   record["reason"])
            rejected.append((record["name"], why)) if why else kept.append(record)
        return kept, rejected, names

    def digest_line(self, brief: dict, mind: Path | None = None) -> str:
        """One line per named inspection, and nothing for a brief that names none."""
        return "\n".join(
            f"Digestion: {one['name']} — {one['reason'] or 'can run'}"
            for one in (self.report(mind, brief) if mind else ()))


PROCESS = Digestion()


# --- choosing where to look ------------------------------------------------------


def areas(mind: Path, name: str) -> list[dict]:
    """The areas of one repository small enough for one inspection: never inspected
    first, then the oldest inspection. [{area, files, inspected, changed}]"""
    from _digestion_findings import checkout, cycles
    from _remodelling_discovery import git

    repo = checkout(mind, name)
    tip = _resolve(repo, "origin/main")
    if tip is None:
        raise ValueError(f"no origin/main in {repo}")
    tracked = [p for p in files(repo, tip) if "/" in p and not p.startswith(".")]
    todo, found = {p.split("/")[0] for p in tracked}, []
    while todo:
        area = todo.pop()
        inside = [p for p in tracked if p.startswith(area + "/")]
        deeper = Counter("/".join(p.split("/")[:area.count("/") + 2]) for p in inside
                         if p.count("/") > area.count("/") + 1)
        if len(inside) > AREA_FILES and deeper:
            todo |= set(deeper)  # its own loose files are read with `<area>/<file>`
        elif any(p.endswith((".py", ".sh", ".yaml", ".yml", ".md", ".toml")) for p in inside):
            found.append((area, len(inside)))
    done = [c for c in cycles(mind).values() if c["repo"] == name]
    out = []
    for area, count in found:
        past = [c for c in done if _covers(c["area"], area) and _behind(repo, c["tip"], tip)]
        last = max(past, key=lambda c: c["day"], default=None)
        changed = len(git(repo, "diff", "--name-only", last["tip"], tip, "--", area)
                      .splitlines()) if last else None
        out.append({"area": area, "files": count, "inspected": last["day"] if last else None,
                    "changed": changed})
    return sorted(out, key=lambda a: (a["inspected"] or "", -(a["changed"] or 0), a["area"]))
