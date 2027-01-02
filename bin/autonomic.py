#!/usr/bin/env python3
"""pyauto-brain autonomic open --minutes N --processes growth=50,homeostasis=20
    --repos growth=RepoA,RepoB --repos homeostasis=RepoC --words "<the human's words>"
    --heart GREEN|YELLOW|RED|STALE [--heart-reason "<one of Heart's reasons>"]...
    [--heart-ack "<their words>"] [--issue <url>]
    [--accept-pull <url>] [--workers N] [--slot S] [--write]
pyauto-brain autonomic show
pyauto-brain autonomic start <worker> --process P --task T --minutes N [--repo R]
    [--reviewer] [--path <worktree>]... [--key <finding>] [--borrow <idle process>]
pyauto-brain autonomic end <worker> --outcome done|partial|blocked|obsolete
    [--pr <url>] [--tokens N] [--note "..."]
pyauto-brain autonomic check [--wait N]
pyauto-brain autonomic act <problem> pause|resume|drop|cap|kill|stop [<target>]
    --why "..." [--minutes N] [--draft <path>]
pyauto-brain autonomic close [--write]
pyauto-brain autonomic rule <slot> --source "chat YYYY-MM-DD" <row or experiment>=<words> ...
pyauto-brain autonomic reviewed <slot> <minutes>

Autonomic (master orchestrator) in one cloud session, where no watcher runs. A person
starts the shift in their own words, and the session that supervises it uses these verbs
(skills/shift/cloud.md; AUTONOMY.md "A cloud session may supervise a whole shift").

`open` checks the plan and refuses with every reason at once: a process that is not live, a
repository that is missing, claimed, given twice or has an open pull request, another open
shift, or a Heart that is not GREEN without its reasons and the human's words (none are needed when Heart, which `open` then
reads itself, is not GREEN for the release alone). `start` refuses a second
writer in a repository, work past its process's share, and new work in the last quarter.
`end` refuses a second pull request for a repository, and takes what the worker's session
used (`--tokens`, left out when it is not known). `check` runs the health checks, and
with `--wait` it returns at the first new problem, at the end of new work, at the end of the
shift, or after N minutes. `act` takes one steering action about a problem `check`
reported. `close` writes the shift's one record. `rule` writes what the human said about its
interventions and experiments: an intervention takes right, wrong or asked.
`reviewed` writes how many minutes the human says their review took.

It merges, pushes and commits nothing. The state is `batches/autonomic/<slot>.json` in the
Mind: commit and push it with each change, because a lost container takes the rest. `open`
and `close` only print without `--write`.

Exit: 0 done, 1 refused (the reasons are printed), 2 usage, 3 `check` found a problem.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

BRAIN_HOME = Path(__file__).resolve().parents[1]
for _folder in (BRAIN_HOME / "agents" / "physiology", BRAIN_HOME / "agents", BRAIN_HOME / "bin"):
    sys.path.insert(0, str(_folder))
import _cloud_shift as cs  # noqa: E402

RC_PROBLEM = 3
WAIT_MAX = 60


def _root() -> Path:
    from _pyauto_root import pyauto_root
    return pyauto_root()


def _checkout(name: str) -> Path | None:
    from _repo_paths import repo_path
    root = _root()
    try:
        path = Path(repo_path(root, name))
    except ValueError:
        return _main_of_its_worktrees(root, name)
    return path if (path / ".git").exists() else None


def _main_of_its_worktrees(root: Path, name: str) -> Path | None:
    """The main checkout, when the only others under `root` are its own worktrees: a shift
    that keeps its workers in `<root>/wt/<repo>` has two of each repository, and `gather`
    reads the worktrees from the main one. None when they are separate clones."""
    from _repo_paths import _families, is_checkout
    if "/" in name:
        return None
    found = [p for p in (root / name, *(f / name for f in _families(root))) if is_checkout(p)]
    homes = {cs._git(p, "rev-parse", "--path-format=absolute", "--git-common-dir") for p in found}
    mains = {p.resolve(): p for p in found if (p / ".git").is_dir()}
    return next(iter(mains.values())) if len(homes) == len(mains) == 1 else None


def _mind(arg: Path | None) -> Path:
    if arg is not None:
        return arg
    if os.environ.get("PYAUTO_MIND"):
        return Path(os.environ["PYAUTO_MIND"])
    path = _checkout(cs.LEDGER_REPO)
    if path is None:
        raise cs.Refused("no PyAutoMind checkout: pass --mind")
    return path


def _slot(mind: Path, arg: str | None) -> str:
    if arg:
        return arg
    here = [p.stem for p in sorted((mind / cs.STATE_DIR).glob("*.json"))
            if not cs.load(mind, p.stem)["closed"]]
    if len(here) != 1:
        raise cs.Refused("no cloud shift is open here" if not here else
                         f"{len(here)} are open, so name one with --slot: {', '.join(here)}")
    return here[0]


def _pairs(text: str) -> dict[str, int]:
    out = {}
    for part in text.split(","):
        m = re.fullmatch(r"\s*([a-z]+)=(\d+)\s*", part)
        if not m or m[1] in out:
            raise cs.Refused(f"--processes {text!r}: growth=50,homeostasis=20")
        out[m[1]] = int(m[2])
    return out


def _repos(items: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for item in items:
        name, eq, names = item.partition("=")
        if not eq or not names:
            raise cs.Refused(f"--repos {item!r}: growth=RepoA,RepoB")
        out.setdefault(name.strip(), []).extend(n.strip() for n in names.split(",") if n.strip())
    return out


def open_pulls(path: Path) -> list[str] | None:
    """The checkout's open pull requests on GitHub (one read), or None when unread."""
    url = cs._git(path, "remote", "get-url", "origin") or ""
    m = re.search(r"([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url.strip())
    if not m:
        return None
    try:
        res = subprocess.run(
            ["gh", "api", f"repos/{m[1]}/{m[2]}/pulls?state=open&per_page=100",
             "--jq", ".[].html_url"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout.split() if res.returncode == 0 else None


def _claims_and_briefs(mind: Path, now) -> tuple[dict, list[str]]:
    import _orchestrator as orch
    fetched = cs._git(mind, "fetch", "--quiet", "origin", "main")
    held = orch.origin_claims(mind)
    briefs = orch.shift_briefs(mind)
    if fetched is None or not held or "error" in held or briefs is None:
        raise cs.Refused("the Mind's origin/main cannot be read, so its claims and open "
                         f"shifts are not known: {(held or {}).get('error', 'fetch failed')}")
    return held["repos"], [b["name"] for b in briefs if b["dispatched"] <= now < b["review_at"]]


def read_heart(now) -> dict:
    """Heart, read at the launch and not taken from what was typed."""
    import _contract
    return _contract.batch()._green.read_heart(now=now)


def do_open(a, mind: Path, now) -> int:
    import _rulings
    shares, repos = _pairs(a.processes), _repos(a.repos)
    claims, briefs = _claims_and_briefs(mind, now)
    found = {r: _checkout(r) for names in repos.values() for r in names}
    state = cs.plan(
        slot=a.slot or cs.free_slot(mind, now), now=now, minutes=a.minutes, shares=shares,
        repos=repos, words=a.words, heart=a.heart, heart_ack=a.heart_ack, issue=a.issue,
        heart_reasons=tuple(a.heart_reason),
        heart_read=None if a.heart_ack.strip() else read_heart(now),
        workers=a.workers, claims=claims,
        pulls={r: open_pulls(p) for r, p in found.items() if p}, accepted=tuple(a.accept_pull),
        missing=tuple(r for r, p in found.items() if p is None),
        unclosed=tuple(cs.open_states(mind)), briefs=tuple(briefs),
        revert=_rulings.revert_standing(_rulings.read_records(mind)))
    if a.write:
        path = cs.save(mind, state, now)
        print(f"opened {state['slot']}: commit and push {path}")
    _show(state, now)
    if not a.write:
        print("nothing is open yet (use --write)")
    return 0


def _show(state: dict, now) -> None:
    print(f"{state['slot']}: {state['started']} to {state['review-at']}, new work until "
          f"{state['last-start']}, {state['max-workers']} workers at once")
    if state.get("heart-reasons"):
        print(f"  Heart was {state['heart']} at the start:")
        for reason in state["heart-reasons"]:
            print(f"    - {reason}")
    if state["attention"] != "on":
        print(f"  Autonomic only reports: {state['attention-why']}")
    for name, proc in state["processes"].items():
        paused = ", paused" if proc["paused"] else ""
        print(f"  {cs.label(name)}: {proc['share']}%, {int(cs.spent(state, name, now))} of "
              f"{proc['minutes']} worker minutes{paused}; {', '.join(proc['repos']) or 'no repo'}")
    for w in state["workers"]:
        print(f"  - {w['name']} ({w['process']}): {w['task']} — {w['outcome'] or 'running'}"
              + "".join(f" {u}" for u in w["prs"]))


def _facts(state: dict, mind: Path) -> dict:
    names = {r for p in state["processes"].values() for r in p["repos"]}
    roots = {r: p for r in sorted(names) if (p := _checkout(r))}
    facts = cs.gather(state, roots, mind)
    for repo in sorted(names - set(roots)):
        facts["trees"][repo] = {"repo": repo, "error": f"{repo} is no longer one checkout here: it "
                                                          "is missing, or there are two"}
    return facts


def _look(state: dict, facts: dict) -> tuple[list[dict], object]:
    now = cs.utc_now()
    return cs.problems(state, facts, now), now


def do_check(a, mind: Path, slot: str) -> int:
    if not 0 <= a.wait <= WAIT_MAX:
        raise cs.Refused(f"--wait takes 0 to {WAIT_MAX} minutes")
    began = cs.utc_now()
    while True:
        facts = _facts(cs.load(mind, slot), mind)   # slow, so not under the lock
        with cs.locked(mind):
            state = cs.load(mind, slot)
            cs._open(state)
            found, now = _look(state, facts)
            fresh = cs.note_check(state, found, now)
            cs.save(mind, state, now)
        waited = cs._minutes(began, now)
        edges = [t for k in ("last-start", "review-at")
                 if began < (t := cs.when(state[k])) <= now]
        if fresh or edges or waited >= a.wait:
            break
        time.sleep(min(30, max(1, (a.wait - waited) * 60)))
    if a.as_json:
        print(json.dumps({"problems": found, "new": [p["key"] for p in fresh]}, indent=1))
    else:
        for p in found:
            print(f"{'NEW ' if p in fresh else ''}{p['key']}\n    {p['line']}")
        if not found:
            print("no problem")
        if now >= cs.when(state["last-start"]):
            print("no new work now: review, CI and close")
    return RC_PROBLEM if found else 0


def do_step(a, mind: Path, slot: str, now) -> int:
    state = cs.load(mind, slot)
    if a.verb == "show":
        _show(state, now)
        return 0
    if a.verb == "start":
        paths = tuple(str(Path(p).resolve()) for p in a.path)
        for path in paths:
            if not (Path(path) / ".git").exists():
                raise cs.Refused(f"{path} is not a checkout: make the worktree first")
        cs.start(state, now, name=a.name, process=a.process, task=a.task, minutes=a.minutes,
                 repos=a.repo, paths=paths, keys=tuple(a.key), borrow=a.borrow,
                 reviewer=a.reviewer)
        print(f"started {a.name}")
        if a.reviewer and not paths:
            print("  it has no --path: if it changes a file in a worktree, `check` reads that "
                  "as a second writer")
    elif a.verb == "end":
        cs.end(state, now, name=a.name, outcome=a.outcome, prs=a.pr, note=a.note,
               tokens=a.tokens)
        print(f"ended {a.name}")
    else:
        row = cs.act(state, now, problem=a.problem, action=a.action, target=a.target,
                     why=a.why, minutes=a.minutes, draft=a.draft)
        print(f"intervention {row['row']}: {row['action']}")
    cs.save(mind, state, now)
    return 0


def do_close(a, mind: Path, slot: str) -> int:
    state = cs.load(mind, slot)
    path = mind / "batches" / f"{slot}.md"
    if path.exists():
        raise cs.Refused(f"{path} exists already")
    facts = _facts(state, mind)
    found, now = _look(state, facts)
    cs.note_check(state, found, now)
    cs.close(state, now, facts)
    text = cs.record(state, cs.experiments_of(mind, slot))
    if not a.write:
        print(text)
        print("nothing is closed yet (use --write)")
        return 0
    path.write_text(text, encoding="utf-8")
    kept = cs.save(mind, state, now)
    print(f"closed {slot}: commit and push {path} and {kept}")
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="pyauto-brain autonomic", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mind", type=Path)
    ap.add_argument("--slot")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("open")
    p.add_argument("--minutes", type=int, required=True)
    p.add_argument("--processes", required=True)
    p.add_argument("--repos", action="append", default=[])
    p.add_argument("--words", required=True)
    p.add_argument("--heart", required=True, choices=("GREEN", "YELLOW", "RED", "STALE"))
    p.add_argument("--heart-reason", action="append", default=[],
                   help="one reason Heart gives, as the human was shown it; repeat for each")
    p.add_argument("--heart-ack", default="")
    p.add_argument("--issue", default="")
    p.add_argument("--accept-pull", action="append", default=[])
    p.add_argument("--workers", type=int, default=cs.MAX_WORKERS)
    p.add_argument("--write", action="store_true")
    sub.add_parser("show")
    p = sub.add_parser("start")
    p.add_argument("name")
    p.add_argument("--process", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--minutes", type=int, required=True)
    p.add_argument("--repo", action="append", default=[])
    p.add_argument("--reviewer", action="store_true",
                   help="it reads the work of another: no --repo, a quiet worktree is normal, "
                        "and what it changes there is its own")
    p.add_argument("--path", action="append", default=[])
    p.add_argument("--key", action="append", default=[])
    p.add_argument("--borrow", default="")
    p = sub.add_parser("end")
    p.add_argument("name")
    p.add_argument("--outcome", required=True, choices=cs.OUTCOMES[:-1])
    p.add_argument("--pr", action="append", default=[])
    p.add_argument("--tokens", type=int, help="what its session reported using")
    p.add_argument("--note", default="")
    p = sub.add_parser("check")
    p.add_argument("--wait", type=float, default=0)
    p.add_argument("--json", action="store_true", dest="as_json")
    p = sub.add_parser("act")
    p.add_argument("problem")
    p.add_argument("action", choices=cs.ACTIONS)
    p.add_argument("target", nargs="?", default="")
    p.add_argument("--why", required=True)
    p.add_argument("--minutes", type=int)
    p.add_argument("--draft", default="")
    p = sub.add_parser("close")
    p.add_argument("--write", action="store_true")
    p = sub.add_parser("rule")
    p.add_argument("record")
    p.add_argument("--source", required=True)
    p.add_argument("rulings", nargs="+")
    p = sub.add_parser("reviewed")
    p.add_argument("record")
    p.add_argument("minutes", type=int)
    return ap


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    now = cs.utc_now()
    try:
        if a.verb != "show" and (os.environ.get("PYAUTO_SHIFT_WORKER")
                                 or os.environ.get("PYAUTO_SHIFT_LEDGER_DIR")):
            raise cs.Refused("a shift's worker does not supervise a shift")
        mind = _mind(a.mind)
        if a.verb == "open":
            return do_open(a, mind, now)
        if a.verb == "rule":
            pairs = [tuple(r.split("=", 1)) for r in a.rulings]
            if any(len(p) != 2 or not p[1].strip() for p in pairs):
                raise cs.Refused("each ruling is <row or experiment>=<the human's words>")
            for line in cs.rule(mind, a.record, pairs, a.source):
                print(line)
            print("commit and push batches/")
            return 0
        if a.verb == "reviewed":
            print(cs.reviewed(mind, a.record, a.minutes))
            print("commit and push batches/")
            return 0
        slot = _slot(mind, a.slot)
        if a.verb == "check":
            return do_check(a, mind, slot)
        with cs.locked(mind):
            return do_close(a, mind, slot) if a.verb == "close" else do_step(a, mind, slot, now)
    except cs.Refused as error:
        print(f"refused:\n{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
