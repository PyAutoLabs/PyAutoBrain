"""agents/physiology/_cloud_shift.py — Autonomic (master orchestrator) without the watcher.

On the laptop the watcher runs a shift: its tick holds the reflexes, the budget and the
record. A cloud session has no watcher, so a shift run there had none of them. This module
gives one supervising chat session the same things (AUTONOMY.md, "A cloud session may
supervise a whole shift — 2026-12-30"):

- **one plan** (`plan`): the processes and their shares, and each repository held by one
  process. It refuses what cannot work before any work starts;
- **one writer and one pull request per repository** (`start`, `end`);
- **reflexes** (`problems`): rules with a set point each and no LLM, over what git says;
- **one record** (`record`), with every intervention and experiment to rule on together.

The state is one JSON file in the Mind, `batches/autonomic/<slot>.json`. Pushed, it outlives
the container. The record carries `cloud-shift: yes` and **no `brief:` block**: a brief on
Mind `origin/main` is a launch, and the laptop's watcher would run it.

Nothing here merges, pushes, commits, acknowledges Heart or starts a session. The rules are
pure; `gather` reads git. Only `open_pulls` and `_remote_heads` reach the network, the second
for a clone that keeps no tracking ref of what it pushes.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import fcntl
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

import _contract  # noqa: F401 — puts the batch and sizing directories on sys.path
import _physiology
from _allocate import split

STATE_DIR = "batches/autonomic"
LEDGER_REPO = "PyAutoMind"
SLOT = re.compile(r"\d{4}-\d{2}-\d{2}-(?:am|pm)\d*")
#: A shift's length in minutes, and the part of it in which new work may start: the rest
#: is for review and CI.
MINUTES_MIN, MINUTES_MAX = 30, 480
START_PART = 0.75
MAX_WORKERS = 4
#: The most interventions of one shift, as on the laptop (amendment A1). Later ones are
#: the human's.
INTERVENTIONS_MAX = 3

#: The reflexes, each with its words and its set point in minutes.
REFLEXES = {
    "work-not-pushed": "commits on no remote branch, which a lost container takes with it",
    "worker-silent": "a live worker whose files have not changed",
    "worker-overrun": "a live worker past the time it was given",
    "two-writers": "one repository changed by two workers, or by none that holds it",
    "share-spent": "a process past its share of the worker time",
    "state-not-pushed": "this shift's state is not on the remote, so it could not be resumed",
    "supervisor-gap": "nobody checked the shift for a while",
    "shift-overrun": "the shift is past its end and not closed",
    "cannot-read": "a checkout git cannot read, so its work cannot be judged",
}
SET_POINTS = {"work-not-pushed": 10, "worker-silent": 20, "worker-overrun": 0,
              "two-writers": 0, "share-spent": 0, "state-not-pushed": 30,
              "supervisor-gap": 30, "shift-overrun": 0, "cannot-read": 0}

#: What an intervention may do: the steering commands of amendment A1 that mean something
#: here. Never `add`.
ACTIONS = ("pause", "resume", "drop", "cap", "kill", "stop")
REVIEW_MINUTES = "review-minutes-actual"
OUTCOMES = ("done", "partial", "blocked", "obsolete", "killed")


class Refused(ValueError):
    """Nothing was changed, and why."""


# --- small helpers ------------------------------------------------------------------------

def utc_now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0)


def iso(when: _dt.datetime) -> str:
    return when.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def when(text: str) -> _dt.datetime:
    return _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def _minutes(a, b) -> float:
    return (b - a).total_seconds() / 60


def _line(text) -> str:
    return " ".join(str(text or "").split())


def _key(repo: str) -> str:
    return repo.rsplit("/", 1)[-1].lower()


def label(process: str) -> str:
    return _physiology.label(process)


# --- the state file -----------------------------------------------------------------------

def state_path(mind: Path, slot: str) -> Path:
    if not SLOT.fullmatch(slot or ""):
        raise Refused(f"{slot!r} is not a slot such as 2026-12-30-pm")
    return Path(mind) / STATE_DIR / f"{slot}.json"


def load(mind: Path, slot: str) -> dict:
    path = state_path(mind, slot)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Refused(f"no cloud shift {slot} in {path.parent}") from None
    except ValueError as error:
        raise Refused(f"{path} cannot be read: {error}") from error


def save(mind: Path, state: dict, now: _dt.datetime) -> Path:
    path = state_path(mind, state["slot"])
    path.parent.mkdir(parents=True, exist_ok=True)
    state["saved"] = iso(now)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(state, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


@contextlib.contextmanager
def locked(mind: Path):
    """Hold this Mind's cloud shift state from a read to its write: a waiting `check` runs
    beside `start` and `end`, and must not write an older copy over theirs."""
    name = hashlib.sha256(str(Path(mind).resolve()).encode()).hexdigest()[:16]
    with open(Path(tempfile.gettempdir()) / f"autonomic-{name}.lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _git(where: Path, *args: str) -> str | None:
    try:
        res = subprocess.run(["git", "-C", str(where), *args], capture_output=True,
                             text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout if res.returncode == 0 else None


def open_states(mind: Path, ref: str = "origin/main") -> list[str]:
    """The slots of cloud shifts nobody closed, here or on the local `ref`. The newer copy
    of one slot decides."""
    copies: dict[str, dict] = {}

    def take(text):
        try:
            state = json.loads(text)
            slot, saved = state["slot"], state["saved"]
        except (ValueError, KeyError, TypeError):
            return
        if slot not in copies or saved > copies[slot]["saved"]:
            copies[slot] = state

    for path in sorted((Path(mind) / STATE_DIR).glob("*.json")):
        take(path.read_text(encoding="utf-8"))
    for rel in (_git(mind, "ls-tree", "--name-only", ref, f"{STATE_DIR}/") or "").splitlines():
        if rel.endswith(".json"):
            take(_git(mind, "show", f"{ref}:{rel}") or "")
    return sorted(slot for slot, state in copies.items() if not state.get("closed"))


def free_slot(mind: Path, now: _dt.datetime, ref: str = "origin/main") -> str:
    """This half day's slot, with the first number no record or state has."""
    base = f"{now:%Y-%m-%d}-{'am' if now.hour < 12 else 'pm'}"
    listed = _git(mind, "ls-tree", "-r", "--name-only", ref, "--", "batches/") or ""
    taken = {Path(rel).stem for rel in listed.splitlines()}
    for folder in ("batches", STATE_DIR):
        taken |= {p.stem for p in (Path(mind) / folder).glob("*.*")}
    n = 1
    while (slot := base if n == 1 else f"{base}{n}") in taken:
        n += 1
    return slot


# --- the plan -----------------------------------------------------------------------------

def _heart_said(read: dict | None) -> str:
    """What Heart said when it was read at the launch, for the human."""
    if read is None:
        return ""
    reasons = [r for r in read.get("reasons") or []
               if not _contract.batch().release_only([r])]
    said = "; ".join(f"[{r['severity']}] {r['text']}" for r in reasons[:5])
    more = f"; +{len(reasons) - 5} more" if len(reasons) > 5 else ""
    return (f". Read now from {read.get('source', 'Heart')}, it is "
            f"{str(read.get('status')).upper()}" + (f": {said}{more}" if said else "")
            + (f" ({read['why']})" if read.get("why") else ""))


def plan(*, slot: str, now: _dt.datetime, minutes: int, shares: dict[str, int],
         repos: dict[str, list[str]], words: str, heart: str, heart_ack: str = "",
         issue: str = "", workers: int = MAX_WORKERS, claims: dict | None = None,
         pulls: dict | None = None, accepted: tuple = (), missing: tuple = (),
         unclosed: tuple = (), briefs: tuple = (), revert: dict | None = None,
         heart_reasons: tuple = (), heart_read: dict | None = None) -> dict:
    """The state of a new shift, or `Refused` with every reason at once.

    `claims` is {repo key: (repo, task)} from `active.md`; `pulls` is {repo: [url]} of open
    pull requests, or {repo: None} where they could not be read; `accepted` are the ones the
    human said to work beside; `missing` the repositories that are not checked out.
    `heart_reasons` are Heart's own, as the human was shown them: an acknowledgement that
    does not say of what cannot be read back later. `heart_read` is Heart read at the launch:
    when it is not GREEN for the release alone it needs no words (AUTONOMY.md, ruling of
    2027-01-02), and its own reasons are recorded, never ones that were typed. A GREEN that it does not
    bear out is refused."""
    why = []
    excused = (not _line(heart_ack) and heart_read is not None
               and heart == str(heart_read.get("status")).upper()
               and _contract.batch().release_read(heart_read))
    if excused:
        heart_reasons = [f"[{r['severity']}] {r['text']}" for r in heart_read["reasons"]]
    heart_reasons = [r for r in map(_line, heart_reasons) if r]
    if not SLOT.fullmatch(slot or ""):
        why.append(f"{slot!r} is not a slot such as 2026-12-30-pm")
    if not MINUTES_MIN <= minutes <= MINUTES_MAX:
        why.append(f"{minutes} minutes: a shift takes {MINUTES_MIN} to {MINUTES_MAX}")
    if not 1 <= workers <= MAX_WORKERS:
        why.append(f"{workers} workers at once: 1 to {MAX_WORKERS}")
    if not _line(words):
        why.append("no launch words: a person starts a cloud shift, in their own words")
    unproven = heart_read is not None and str(heart_read.get("status")).upper() != heart
    if not _line(heart_ack) and not excused and (heart != "GREEN" or unproven):
        why.append(f"Heart is {heart or 'not read'}: the human acknowledges it in their own "
                   f"words, or the shift waits{_heart_said(heart_read)}")
    if heart != "GREEN" and not heart_reasons:
        why.append(f"Heart is {heart or 'not read'} and no reason is given: show the human "
                   "each one, and name it with --heart-reason")
    if not shares:
        why.append("no process has a share")
    for name, share in shares.items():
        if name not in _physiology.LIVE_PROCESSES:
            state = _physiology.PROCESSES.get(name, {}).get("status", "unknown")
            why.append(f"{name} cannot run in a shift: its status is {state}")
        if share <= 0:
            why.append(f"{name}: a share is above 0")
    if sum(shares.values()) > 100:
        why.append(f"the shares are {sum(shares.values())}%, above 100%")
    held: dict[str, str] = {}
    for name, names in repos.items():
        if name not in shares:
            why.append(f"{name} has repositories but no share")
        for repo in names:
            key = _key(repo)
            if key == LEDGER_REPO.lower():
                why.append(f"{repo} is the ledger: only the supervisor writes it")
            elif key in held:
                why.append(f"{repo} is given to {held[key]} and {name}: one writer each")
            held[key] = name
            if claims and key in claims:
                why.append(f"{repo} is claimed by `{claims[key][1]}` in active.md")
            if pulls is not None and pulls.get(repo, []) is None:
                why.append(f"{repo}: its open pull requests could not be read")
            for url in (pulls or {}).get(repo) or []:
                if url not in accepted:
                    why.append(f"{repo} has an open pull request: {url}")
    why += [f"{repo} is not checked out here" for repo in missing]
    why += [f"cloud shift {s} is not closed" for s in unclosed]
    why += [f"the watcher's shift {b} is open" for b in briefs]
    if why:
        raise Refused("\n".join(dict.fromkeys(why)))
    revert = revert or {"standing": False, "why": ""}
    spend = split(minutes * workers, shares)
    return {
        "slot": slot, "started": iso(now), "minutes": minutes,
        "last-start": iso(now + _dt.timedelta(minutes=minutes * START_PART)),
        "review-at": iso(now + _dt.timedelta(minutes=minutes)),
        "words": _line(words), "heart": heart, "heart-ack": _line(heart_ack),
        "heart-reasons": heart_reasons,
        "issue": issue, "max-workers": workers,
        "attention": "off" if revert["standing"] else "on",
        "attention-why": revert["why"] if revert["standing"] else "",
        "processes": {p: {"share": s, "minutes": spend[p], "repos": repos.get(p, []),
                          "paused": False} for p, s in shares.items()},
        "accepted-pulls": list(accepted), "workers": [], "moves": [], "dropped": [],
        "interventions": [], "seen": {}, "stopped": False, "last-check": iso(now),
        "closed": None}


# --- the work -----------------------------------------------------------------------------

def live(state: dict) -> list[dict]:
    return [w for w in state["workers"] if not w["ended"]]


def spent(state: dict, process: str, now: _dt.datetime) -> float:
    """The worker minutes a process has used so far."""
    return sum(_minutes(when(w["started"]), when(w["ended"]) if w["ended"] else now)
               for w in state["workers"] if w["process"] == process)


def committed(state: dict, process: str, now: _dt.datetime) -> float:
    """The same, with each live worker counted for all the time it was given."""
    return sum(_minutes(when(w["started"]), when(w["ended"])) if w["ended"]
               else max(w["minutes"], _minutes(when(w["started"]), now))
               for w in state["workers"] if w["process"] == process)


def _open(state: dict) -> None:
    if state.get("closed"):
        raise Refused(f"{state['slot']} closed at {state['closed']}")


def start(state: dict, now: _dt.datetime, *, name: str, process: str, task: str,
          minutes: int, repos: list[str], path: str = "", keys: tuple = (),
          borrow: str = "", paths: tuple = (), reviewer: bool = False) -> dict:
    """Add a worker, or `Refused`. `borrow` takes the missing minutes from a process that
    has no live worker, and no total is raised. `keys` are the maintenance findings a
    Homeostasis worker takes, so that their kinds count as a turn. `paths` are its worktrees,
    when it has more than one; `path` stays the last of them, for a reader that knows one.
    A `reviewer` reads the work of another: it holds no repository, its worktree may stay
    as it was, and what it changes there is its own."""
    _open(state)
    why = []
    proc = state["processes"].get(process)
    if proc is None:
        raise Refused(f"{process} is not in this shift")
    if state["stopped"]:
        why.append("the shift was stopped: no new work")
    if now >= when(state["last-start"]):
        why.append(f"no new work after {state['last-start']}: the rest is for review and CI")
    elif now + _dt.timedelta(minutes=minutes) > when(state["review-at"]):
        why.append(f"{minutes} minutes would end after {state['review-at']}")
    if reviewer and repos:
        why.append("a reviewer holds no repository: start a writer, or leave out --repo")
    if minutes <= 0:
        why.append("a worker needs a time above 0")
    if proc["paused"]:
        why.append(f"{process} is paused")
    if task in state["dropped"]:
        why.append(f"{task} was dropped from this shift")
    if any(w["name"] == name for w in state["workers"]):
        why.append(f"a worker is already called {name}")
    if len(live(state)) >= state["max-workers"]:
        why.append(f"{state['max-workers']} workers are already running")
    own = {_key(r) for r in proc["repos"]}
    for repo in repos:
        if _key(repo) not in own:
            why.append(f"{repo} is not one of {process}'s repositories in this shift")
        for w in live(state):
            if _key(repo) in {_key(r) for r in w["repos"]}:
                why.append(f"{repo} is held by {w['name']}: one writer at a time")
    short = committed(state, process, now) + minutes - proc["minutes"]
    if short > 0 and not borrow:
        why.append(f"{process} has {max(0, int(minutes - short))} worker minutes left of "
                   f"{proc['minutes']}")
    if short > 0 and borrow:
        lender = state["processes"].get(borrow)
        if lender is None or borrow == process:
            why.append(f"cannot borrow from {borrow}")
        elif any(w["process"] == borrow for w in live(state)):
            why.append(f"{borrow} still has a worker: only an idle process lends")
        elif lender["minutes"] - committed(state, borrow, now) < short:
            why.append(f"{borrow} does not have {int(short) + 1} minutes to lend")
    if why:
        raise Refused("\n".join(why))
    if short > 0:
        amount = int(short) + 1
        state["processes"][borrow]["minutes"] -= amount
        proc["minutes"] += amount
        state["moves"].append({"at": iso(now), "from": borrow, "to": process,
                               "minutes": amount})
    paths = tuple(dict.fromkeys(paths or ([path] if path else [])))
    worker = {"name": name, "process": process, "task": task, "repos": list(repos),
              "path": paths[-1] if paths else "", "paths": list(paths), "reviewer": reviewer,
              "minutes": minutes, "started": iso(now), "ended": None,
              "outcome": "", "prs": [], "note": "", "keys": list(keys)}
    state["workers"].append(worker)
    return worker


def paths_of(worker: dict) -> list[str]:
    """A worker's worktrees. A state written before `paths` existed has one `path`."""
    return worker.get("paths") or ([worker["path"]] if worker["path"] else [])


def _pull(url: str) -> tuple[str, str]:
    m = re.fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)", url)
    if not m:
        raise Refused(f"{url!r} is not a pull request's address")
    return m[1].lower(), url


def end(state: dict, now: _dt.datetime, *, name: str, outcome: str, prs: list[str] = (),
        note: str = "", tokens: int | None = None) -> dict:
    """Close a worker, or `Refused`. A repository gets one pull request in a shift.
    `tokens` is what its session reported, and None when that is not known: never 0."""
    _open(state)
    worker = next((w for w in live(state) if w["name"] == name), None)
    if worker is None:
        raise Refused(f"no live worker is called {name}")
    if outcome not in OUTCOMES:
        raise Refused(f"outcome {outcome!r}: one of {', '.join(OUTCOMES)}")
    if tokens is not None and tokens <= 0:
        raise Refused("tokens are above 0: leave them out when they are not known")
    known = dict(_pull(u) for w in state["workers"] for u in w["prs"])
    for url in prs:
        repo, _ = _pull(url)
        if known.setdefault(repo, url) != url:
            raise Refused(f"{repo} already has {known[repo]} in this shift: push to that one")
    worker.update(ended=iso(now), outcome=outcome, prs=list(dict.fromkeys(prs)),
                  note=_line(note), tokens=tokens)
    return worker


def cost(workers: list[dict]) -> str:
    """What these workers' sessions used, and how many of them that leaves out."""
    known = [w["tokens"] for w in workers if w.get("tokens")]
    if not known:
        return "tokens not known"
    left = len(workers) - len(known)
    return f"{sum(known):,} tokens" + (f" and {left} worker(s) not known" if left else "")


# --- the reflexes -------------------------------------------------------------------------

def gather(state: dict, roots: dict[str, Path], mind: Path) -> dict:
    """What git says: {"trees": {path: {repo, main, unpushed: [epoch], changed: epoch | None,
    dirty: n, head: epoch} or {repo, main, error}}, "pushed": the time of the state's remote copy
    or None}. Every worktree of every repository of the shift is read, so commits left in an
    ended worker's worktree are seen."""
    trees: dict[str, dict] = {}
    # Git and the state can spell one worktree two ways, through a symlink: the state's wins,
    # so a worker's tree is found by its path.
    spelled = {os.path.realpath(p): p for w in state["workers"] for p in paths_of(w)}
    for repo, root in roots.items():
        listed = _git(root, "worktree", "list", "--porcelain")
        paths = [ln[9:] for ln in (listed or "").splitlines() if ln.startswith("worktree ")]
        for path in paths or [str(root)]:
            main = path == (paths or [path])[0]
            path = spelled.get(os.path.realpath(path), path)
            if path not in trees and (not paths or Path(path).is_dir()):
                # The first is the main checkout: it answers for the branches in no worktree.
                trees[path] = {"repo": repo, "main": main,
                               **_tree(Path(path), main, when(state["started"]).timestamp())}
    rel = f"{STATE_DIR}/{state['slot']}.json"
    copies = []
    for ref in (_git(mind, "for-each-ref", "--format=%(refname)", "refs/remotes")
                or "").splitlines():
        try:
            copies.append(json.loads(_git(mind, "show", f"{ref}:{rel}") or "")["saved"])
        except (ValueError, KeyError, TypeError):
            continue
    return {"trees": trees, "pushed": max(copies, default=None)}


#: The branches of a remote are asked for again after this many seconds. It is below the
#: set point of `work-not-pushed`, so a push is seen before its commits would be reported.
ASK_AGAIN = 300
_ASKED: dict[str, tuple[float, list[str]]] = {}


def _remote_heads(path: Path) -> list[str]:
    """The commits at the tips of the branches of each remote of which `path` tracks only
    some branches. `git clone --depth 1` and `--single-branch` make such a clone: a push of
    another branch leaves no ref there, so only the remote knows it. A remote that does not
    answer gives nothing, and its commits keep reading as not pushed."""
    heads: list[str] = []
    for remote in (_git(path, "remote") or "").split():
        tracked = _git(path, "config", "--get-all", f"remote.{remote}.fetch") or ""
        if re.search(r"^\+?refs/(heads/)?\*:", tracked, re.M):
            continue
        url = (_git(path, "remote", "get-url", remote) or "").strip()
        if url not in _ASKED or time.monotonic() - _ASKED[url][0] >= ASK_AGAIN:
            listed = _git(path, "ls-remote", "--heads", remote) or ""
            _ASKED[url] = (time.monotonic(), [ln.split()[0] for ln in listed.splitlines()])
        heads += _ASKED[url][1]
    return heads


def _tree(path: Path, main: bool, began: float = 0) -> dict:
    refs = ["HEAD"]
    if main:
        heads = _git(path, "for-each-ref", "--format=%(refname) %(worktreepath)", "refs/heads")
        refs += [ln.strip() for ln in (heads or "").splitlines() if ln.endswith(" ")]
    unpushed = _git(path, "log", *refs, "--not", "--remotes", "--format=%ct")
    if any(int(t) >= began for t in (unpushed or "").split()) and (heads := _remote_heads(path)):
        # --ignore-missing: a tip that is not in this clone excludes nothing.
        unpushed = _git(path, "log", "--ignore-missing", "--format=%ct", *refs,
                        "--not", "--remotes", *heads)
    status = _git(path, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
    head = _git(path, "log", "-1", "--format=%ct", "HEAD")
    if unpushed is None or status is None or head is None:
        return {"error": f"git cannot read {path}"}
    times = []
    for entry in filter(None, status.split("\0")):
        try:
            times.append((path / entry[3:]).lstat().st_mtime)
        except OSError:
            continue   # deleted: no time to read
    return {"unpushed": [int(t) for t in unpushed.split()], "head": int(head),
            "dirty": len(times), "changed": max(times, default=None)}


def _problem(reflex: str, subject: str, line: str) -> dict:
    return {"key": f"{reflex}:{subject}", "reflex": reflex, "subject": subject, "line": line}


def _scratch_of_a_reviewer(state: dict, path: str, tree: dict) -> bool:
    """Whether changed files at `path` are a live reviewer's own, which it makes on purpose
    (it breaks the code to see a test fail). Only a worker started as a reviewer is one: a
    writer whose repository was left out still reads as a second writer. Never true of the main checkout, nor of a worktree where a worker that holds a repository
    works or worked: a change there can reach the work under review."""
    return (not tree.get("main")
            and any(path in paths_of(w) for w in live(state) if w.get("reviewer"))
            and not any(path in paths_of(w) for w in state["workers"] if w["repos"]))


def problems(state: dict, facts: dict, now: _dt.datetime) -> list[dict]:
    """Every reflex that fires now, in `REFLEXES` order. Pure. Work from before the shift
    is not the shift's, and says nothing."""
    out, began, stamp = [], when(state["started"]).timestamp(), now.timestamp()
    point = {k: v * 60 for k, v in SET_POINTS.items()}
    running = live(state)
    for path, tree in facts["trees"].items():
        if "error" in tree:
            out.append(_problem("cannot-read", path, tree["error"]))
            continue
        ours = [t for t in tree["unpushed"] if t >= began]
        if ours and stamp - min(ours) >= point["work-not-pushed"]:
            out.append(_problem("work-not-pushed", path,
                                f"{len(ours)} commit(s) in {path} on no remote branch, the "
                                f"oldest {int((stamp - min(ours)) / 60)} min old: push them"))
        holders = [w for w in running if _key(tree["repo"]) in {_key(r) for r in w["repos"]}]
        if (tree["changed"] and tree["changed"] >= began and not holders
                and not _scratch_of_a_reviewer(state, path, tree)):
            out.append(_problem("two-writers", path,
                                f"{tree['dirty']} changed file(s) in {path} and no live "
                                f"worker holds {tree['repo']}"))
    holds: dict[str, list[str]] = {}
    for w in running:
        for repo in w["repos"]:
            holds.setdefault(repo, []).append(w["name"])
        age = _minutes(when(w["started"]), now)
        if age > w["minutes"] + SET_POINTS["worker-overrun"]:
            out.append(_problem("worker-overrun", w["name"],
                                f"{w['name']} has run {int(age)} min of {w['minutes']}"))
        read = {p: tree for p in paths_of(w)
                if "head" in (tree := facts["trees"].get(p) or {})}
        if read and not w.get("reviewer"):   # reading leaves no trace: its minutes bound it
            last = max(when(w["started"]).timestamp(),
                       *(t for tree in read.values() for t in (tree["head"], tree["changed"] or 0)))
            if stamp - last >= point["worker-silent"]:
                out.append(_problem("worker-silent", w["name"],
                                    f"{w['name']} has changed nothing in {' or '.join(read)} for "
                                    f"{int((stamp - last) / 60)} min"))
    out += [_problem("two-writers", repo, f"{repo} is held by {' and '.join(names)}")
            for repo, names in holds.items() if len(names) > 1]
    for name, proc in state["processes"].items():
        used = spent(state, name, now)
        if used > proc["minutes"]:
            out.append(_problem("share-spent", name, f"{label(name)} has used {int(used)} of "
                                f"its {proc['minutes']} worker minutes"))
    pushed = when(facts["pushed"]) if facts["pushed"] else when(state["started"])
    if _minutes(pushed, now) >= SET_POINTS["state-not-pushed"]:
        out.append(_problem("state-not-pushed", state["slot"],
                            f"the shift's state was last pushed {int(_minutes(pushed, now))} "
                            "min ago: commit and push it" if facts["pushed"] else
                            "the shift's state was never pushed: commit and push it"))
    gap = _minutes(when(state["last-check"]), now)
    if gap >= SET_POINTS["supervisor-gap"]:
        out.append(_problem("supervisor-gap", state["last-check"],
                            f"nobody checked the shift for {int(gap)} min. If the container "
                            "was replaced, its unpushed work is gone: look at each worker"))
    if now > when(state["review-at"]):
        out.append(_problem("shift-overrun", state["slot"],
                            f"{int(_minutes(when(state['review-at']), now))} min past the end: "
                            "finish what is open and close"))
    order = list(REFLEXES)
    return sorted(out, key=lambda p: order.index(p["reflex"]))


def note_check(state: dict, found: list[dict], now: _dt.datetime) -> list[dict]:
    """Remember a check, and return the problems that are new since the last one."""
    fresh = [p for p in found if not (state["seen"].get(p["key"]) or {}).get("open")]
    keys = {p["key"] for p in found}
    for seen_key, seen in state["seen"].items():
        seen["open"] = seen_key in keys
    for p in found:
        seen = state["seen"].setdefault(p["key"], {"first": iso(now), "times": 0})
        seen.update(open=True, line=p["line"], reflex=p["reflex"])
    for p in fresh:
        state["seen"][p["key"]]["times"] += 1
    state["last-check"] = iso(now)
    return fresh


# --- interventions ------------------------------------------------------------------------

def act(state: dict, now: _dt.datetime, *, problem: str, action: str, target: str = "",
        why: str, minutes: int | None = None, draft: str = "") -> dict:
    """Take one steering action about a problem a reflex reported, and record it for the
    human to rule on. `Refused` when attention is off, at the cap, or when no reflex
    reported the problem."""
    _open(state)
    if state["attention"] != "on":
        raise Refused("Autonomic only reports: " + state["attention-why"])
    if len(state["interventions"]) >= INTERVENTIONS_MAX:
        raise Refused(f"{INTERVENTIONS_MAX} interventions were made: the next one is the "
                      "human's")
    if action not in ACTIONS:
        raise Refused(f"{action!r} is not permitted: one of {', '.join(ACTIONS)}")
    seen = state["seen"].get(problem)
    if not seen or not seen["open"]:
        raise Refused(f"no reflex reports {problem!r} now: run check, and copy its key")
    if not _line(why):
        raise Refused("say why")
    if action in ("pause", "resume", "cap"):
        proc = state["processes"].get(target)
        if proc is None:
            raise Refused(f"{action} needs a process of this shift")
        if action == "resume" and not proc["paused"]:
            raise Refused(f"{target} is not paused")
        if action == "cap":
            if minutes is None or not 0 <= minutes < proc["minutes"]:
                raise Refused(f"a cap only lowers: below {proc['minutes']} minutes")
            proc["minutes"] = minutes
        else:
            proc["paused"] = action == "pause"
    elif action == "drop":
        if not target:
            raise Refused("drop needs a task")
        state["dropped"].append(target)
    elif action == "kill":
        end(state, now, name=target, outcome="killed", note=why)
    else:
        state["stopped"] = True
    row = {"row": len(state["interventions"]) + 1, "at": iso(now), "reflex": seen["reflex"],
           "anomaly": problem, "source_key": f"cloud:{seen['reflex']}",
           "action": f"{action} {target}".strip() + (f" to {minutes}" if action == "cap" else ""),
           "outcome": _line(why), "draft": draft}
    state["interventions"].append(row)
    return row


# --- the record ---------------------------------------------------------------------------

def experiments_of(mind: Path, slot: str) -> list[dict]:
    """This shift's rows of the experiment record."""
    import _experiments
    try:
        text = (Path(mind) / _experiments_rel()).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    return [r for r in _experiments.current(_experiments.read(text)[0])
            if r.get("slot") == slot and r.get("kind") == _experiments.EXPERIMENT]


def _experiments_rel() -> str:
    import _experiments
    return _experiments.EXPERIMENTS_JSONL


def close(state: dict, now: _dt.datetime, facts: dict) -> None:
    """Mark it closed, or `Refused` while something could still be lost. A commit made a
    minute ago counts here: the set points are for a shift that goes on."""
    _open(state)
    began = when(state["started"]).timestamp()
    why = [f"{w['name']} is still running: end it" for w in live(state)]
    for path, tree in facts["trees"].items():
        if "error" in tree:
            why.append(tree["error"])
            continue
        if n := sum(t >= began for t in tree["unpushed"]):
            why.append(f"{n} commit(s) in {path} on no remote branch: push them")
        if tree["changed"] and tree["changed"] >= began:
            why.append(f"{tree['dirty']} changed file(s) in {path}: commit or remove them")
    if why:
        raise Refused("\n".join(why))
    state["closed"] = iso(now)


def record(state: dict, experiments: list[dict]) -> str:
    """The shift's batch record. It has no `brief:` block, on purpose (module docstring)."""
    import _digest

    day, half = state["slot"][:10], state["slot"][11:]
    head = [f"# Batch {day} {half} (cloud shift)", "- cloud-shift: yes",
            f"- started: {state['started']}", f"- ended: {state['closed']}"]
    if state["issue"]:
        head.append(f"- issue: {state['issue']}")
    head.append(f"- launch-words: \"{state['words']}\"")
    head.append(f"- heart: {state['heart']}")
    if state.get("heart-reasons"):   # a state from before they were kept has none
        head += ["- heart-reasons:", *(f"  - {r}" for r in state["heart-reasons"])]
    if state["heart-ack"]:
        head += ["- heart-ack:", f"  - \"{state['heart-ack']}\""]
    head += ["- processes:", *(f"  - {p}: {v['share']}" for p, v in state["processes"].items())]
    turns = [k for w in state["workers"] if w["process"] == "homeostasis" for k in w["keys"]]
    if turns:
        head += ["- homeostasis-turns:", *(f"  - {k}" for k in dict.fromkeys(turns))]
    ended = when(state["closed"])
    lines = ["", "## Digest", "", "Autonomic (master orchestrator) ran this shift from one cloud "
             "session, with no watcher. It merged nothing.", "",
             f"Cost: {cost(state['workers'])}. The supervising session's own use is not "
             "counted.", "",
             "### Review table", "", "| # | Task | Process | Work | Outcome | Note |",
             "|---|---|---|---|---|---|"]
    for n, w in enumerate(state["workers"], 1):
        cells = (n, w["task"], _physiology.PROCESSES[w["process"]]["display"],
                 "<br>".join(w["prs"]) or "—", w["outcome"], w["note"] or "—")
        lines.append("| " + " | ".join(_digest._cell(str(c)) for c in cells) + " |")
    if not state["workers"]:
        lines.append("| — | nothing ran | — | — | — | — |")
    pulls = list(dict.fromkeys(u for w in state["workers"] for u in w["prs"]))
    lines += ["", "### For /prm", "", *([f"- {u}" for u in pulls] or ["- none"])]
    for name, proc in state["processes"].items():
        mine = [w for w in state["workers"] if w["process"] == name]
        lines += ["", f"### Process: {label(name)} — share {proc['share']}%", "",
                  f"- {len(mine)} worker(s), {int(spent(state, name, ended))} of "
                  f"{proc['minutes']} worker minutes, {cost(mine)}"]
        lines += [f"- {m['minutes']} minutes from {label(m['from'])}, which was idle"
                  for m in state["moves"] if m["to"] == name]
    lines += ["", "### Reflexes", ""]
    lines += [f"- {s['first'][11:16]}Z {_line(s['line'])}"
              + (f" ({s['times']} times)" if s["times"] > 1 else "")
              for s in state["seen"].values()] or ["- none fired"]
    if state["attention"] != "on":
        lines.append(f"- Autonomic only reported: {state['attention-why']}")
    with tempfile.TemporaryDirectory() as home:
        slot = Path(home) / state["slot"]
        slot.mkdir()
        (slot / _digest.INTERVENTIONS_FILE).write_text(
            "".join(json.dumps(r) + "\n" for r in state["interventions"]), encoding="utf-8")
        lines += _digest.interventions_lines(slot)
    if experiments:
        lines += ["", "### Experiments", "", "| Experiment | Proposed | Finding | Evidence |",
                  "|---|---|---|---|"]
        lines += ["| " + " | ".join(_digest._cell(str(c)) for c in (
            r["id"], r["proposed_outcome"], r["finding"], "<br>".join(r["evidence"]))) + " |"
            for r in experiments]
    waiting = [f"intervention {r['row']} ({r['action']})" for r in state["interventions"]]
    waiting += [f"experiment {r['id']}" for r in experiments if not r.get("ruling")]
    lines += ["", "### Yours to rule on", "",
              *([f"- {w}" for w in waiting] or ["- nothing"]), "",
              "How many minutes your review took: `pyauto-brain autonomic reviewed "
              f"{state['slot']} <minutes>`."]
    return "\n".join([*head, *lines]) + "\n"


# --- the human's rulings ------------------------------------------------------------------

def _closed(mind: Path, slot: str) -> tuple[Path, str]:
    """(the record of a closed cloud shift, its text), or `Refused`."""
    path = Path(mind) / "batches" / f"{slot}.md"
    if not SLOT.fullmatch(slot) or not path.is_file():
        raise Refused(f"no record batches/{slot}.md")
    text = path.read_text(encoding="utf-8")
    if not is_cloud(text):
        raise Refused(f"{slot} is not a cloud shift: rule on it at its own review")
    return path, text


def _header_end(text: str) -> tuple[list[str], int]:
    """(the record's lines, where a new line of its header goes)."""
    lines = text.splitlines()
    at = next(i for i, ln in enumerate(lines) if ln == "## Digest")
    while not lines[at - 1].strip():
        at -= 1
    return lines, at


def reviewed(mind: Path, slot: str, minutes: int) -> str:
    """Write how long the human's own review of a closed cloud shift took: the line a laptop
    record has too. `Refused` when it is there already: a second figure is a correction, and
    a person makes it by hand."""
    path, text = _closed(mind, slot)
    lines, at = _header_end(text)
    if any(ln.startswith(f"- {REVIEW_MINUTES}:") for ln in lines[:at]):
        raise Refused(f"{slot} has its {REVIEW_MINUTES} already")
    if minutes < 0:
        raise Refused("minutes are 0 or more")
    line = f"- {REVIEW_MINUTES}: {minutes}"
    path.write_text("\n".join([*lines[:at], line, *lines[at:]]) + "\n", encoding="utf-8")
    return line


def rule(mind: Path, slot: str, rulings: list[tuple[str, str]], source: str) -> list[str]:
    """Write the human's rulings on one closed cloud shift: `rulings` are (row number or
    experiment id, their words). All of them, or `Refused` and none."""
    import _experiments
    import _mind_writer
    import _rulings

    path, text = _closed(mind, slot)
    if not re.fullmatch(r"chat \d{4}-\d{2}-\d{2}", source):
        raise Refused("the source is `chat YYYY-MM-DD`, the day the human said it")
    rows = {r["id"]: r for r in experiments_of(mind, slot)}
    log = Path(mind) / _experiments_rel()
    ledger = log.read_text(encoding="utf-8") if rows else ""
    added, done = [], []
    for target, words in rulings:
        words = _line(words)
        if target in rows:
            row = {**rows[target], "ruling": {"ruling": words, "source": source,
                                              "day": source[5:]}}
            faults = _experiments.validate(row)
            if rows[target].get("ruling"):
                faults.append("it already has a ruling")
            if faults:
                raise Refused(f"{target}: {'; '.join(faults)}")
            ledger = _mind_writer.jsonl_upsert(ledger, _experiments.KEY,
                                               {_experiments.KEY: target, "ruling": row["ruling"]})
        else:
            added.append(f"  - {target}: {words}")
        done.append(f"{target}: {words}")
    if added:
        lines, at = _header_end(text)
        block = f"- {_rulings.RULINGS_KEY}:"
        have = next((i for i, ln in enumerate(lines[:at]) if ln.startswith(block)), None)
        new = added if have is not None else [block, *added]
        at = have + 1 if have is not None else at
        text = "\n".join([*lines[:at], *new, *lines[at:]]) + "\n"
        if faults := _rulings.parse_record(slot, text)["errors"]:
            raise Refused("\n".join(faults))
        path.write_text(text, encoding="utf-8")
    if any(t in rows for t, _ in rulings):
        log.write_text(ledger, encoding="utf-8")
    return done


def is_cloud(text: str) -> bool:
    """Whether a batch record is a cloud shift's."""
    return "- cloud-shift: yes" in text.partition("\n## ")[0].splitlines()


def turns(text: str) -> list[str]:
    """The maintenance findings a cloud shift's Homeostasis workers took."""
    body = text.partition("\n## ")[0].partition("\n- homeostasis-turns:\n")[2]
    out = []
    for line in body.splitlines():
        if not line.startswith("  - "):
            break
        out.append(line[4:].strip())
    return out
