"""First-pass diagnosis of Heart incidents: the pure half (heart-recovery phase 4).

`diagnose` takes the evidence `_diagnose_gather.gather` collected (or a saved copy)
and says, for each incident: what failed, what changed since the last pass, how sure
the cause is, who should look first, and whether a repair is already under way. It
reads no network, file or clock, writes nothing, and moves no incident.

`status` is `unknown` unless one of these holds:

- `established`: the evidence proves it, and `proof` says how. Three things only:
  a checkout Heart found behind, dirty or off its branch; a cited run that a newer
  pass replaced; one commit that failed, then passed with the same known packages.
  The last proves that the check can do both, not why.
- `probable`: only for a package. Its version changed, the error names a symbol of it
  that is missing, the check passed in the last passing run, and nothing that could
  name a rival is unread. It is still a heuristic: the incident stays at `diagnosing`.

A PR is only ever a suspect: that it changed the file where an error was raised does
not show that it caused it. Suspects are ranked by their best clue (`_clue`), never by
a sum, and equal clues tie.

The class and the owner are where to look first, not a finding: `class_status` is
`guess` unless one of the proofs gives the class.
"""

from __future__ import annotations

import collections
import json
import re
import sys

import _incidents as inc

ESTABLISHED, PROBABLE, UNKNOWN = "established", "probable", "unknown"
#: What was observed of a suspect, best first. `MISSING` is of a package alone.
ADDED, MISSING, CHANGED, ON_PATH, USED, UNLIKELY = 1, 2, 3, 4, 5, 6
MAX_POSSIBLE = 3
_HIDDEN = "its files could not all be read"
#: Words in script paths that name no subject.
_PLAIN = frozenset("the and for from with scripts script notebooks test tests init start here main "
                   "run config util utils base abstract".split())
_FRAME = re.compile(r'File "([^"]+)", line \d+,? in (\S+)')
_PYTEST_FRAME = re.compile(r"^([\w./-]+\.py):\d+: ")
_FILE = re.compile(r"(?<![\w./-])((?:[\w-]+/)+[\w-]+\.py)\b")
_GONE = re.compile(r"(?<!partially initialized )module '([\w.]+)' has no attribute|cannot import name '[^']+' from "
                      r"'([\w.]+)'|No module named '([\w.]+)'")


def _key(name) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _rows(value) -> list[dict]:
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def _map(value) -> dict:
    return value if isinstance(value, dict) else {}


def _is_code(path: str) -> bool:
    """Can this file change what another repository's run does? Its own tests,
    prose and notebooks cannot."""
    return not re.search(r"(^|/)(tests?|test_[\w-]+|docs?|paper|notebooks)/|\.(md|rst|ipynb|txt|"
                         r"csv|png|pdf)$|^\.git", path)


# --- the evidence -----------------------------------------------------------------

class _Evidence:
    """What `diagnose` asks of the evidence, whoever wrote it."""

    def __init__(self, doc: dict):
        doc = inc._clean(_map(doc))
        self.at = inc._stamp(doc.get("gathered_at") or doc.get("observed_at") or doc.get("ts"))
        self.reading = inc.read(doc, doc.get("observed_at") or doc.get("ts"))
        self.vantage = self.reading["vantage"]
        self.runs = _rows(doc.get("runs"))
        self.windows = {str(w.get("failing_run")): w for w in _rows(doc.get("windows"))}
        self.prs = {(str(p.get("repo")), p.get("number")): p
                    for p in _rows(doc.get("pull_requests"))}
        #: Runs whose packages or window could not be read.
        self.unread_runs = {str(u.get("run")) for u in _rows(doc.get("unread"))} - {"None", ""}
        self.heart = str(doc.get("heart_repo") or "Heart")
        self.projects = {str(k): str(v) for k, v in _map(doc.get("projects")).items()}
        self.repos = sorted({*self.projects.values(), *(p for p, _ in self.prs),
                             *(r for x in self.runs for r in _map(x.get("commit_shas"))),
                             *(r for w in self.windows.values() for r in _map(w.get("repos")))})
        self.raw: dict[str, list[dict]] = {}
        for f in _rows(doc.get("failures")):
            self.raw.setdefault(inc._unit(f, self.reading)["key"], []).append(f)

    def run(self, number: str) -> dict:
        """The attempt of a run that failed, else its newest."""
        mine = [r for r in self.runs if str(r.get("run_id")) == number]
        return min(mine, key=lambda r: r.get("conclusion") == "success", default={})

    def last_pass(self, number: str) -> dict:
        """The passing run this one is compared with, or {}."""
        return self.run(str((self.windows.get(number) or {}).get("last_passing_run")))

    def repo_of(self, project: str) -> str:
        """The repository a project name stands for, or ""."""
        return self.projects.get(project) or next(
            (r for r in self.repos if _key(inc._project(r)) == _key(inc._project(project))), "")

    def is_workspace(self, repo: str) -> bool:
        """Does this repository hold scripts that only its own checks run?"""
        return inc._project(repo) != repo or repo in self.projects.values()

    def library(self, package: str) -> str:
        """The repository that builds this import package, or ""."""
        return next((r for r in self.repos if not self.is_workspace(r)
                     and _key(r) in (_key(package), "py" + _key(package))), "")

    def compared(self, number: str) -> tuple[dict, dict] | None:
        """The packages of the last passing run and of this one, if both are known."""
        old = _map(self.last_pass(number).get("environment"))
        new = _map(self.run(number).get("environment"))
        return (old, new) if old and new else None

    def packages(self, number: str) -> dict[str, tuple]:
        """Third-party packages whose version differs from the last passing run."""
        old, new = self.compared(number) or ({}, {})
        return {p: (old[p], new[p]) for p in sorted(old.keys() & new.keys())
                if old[p] != new[p] and not self.library(p)}


class _Failure:
    """One failure of an incident: its error and where it was raised."""

    def __init__(self, unit: dict, raw: list[dict], ev: _Evidence):
        first = raw[0] if raw else {}
        self.project, self.check, self.kind = unit["project"], unit["check"], unit["kind"]
        self.runs, self.reason = unit["runs"], unit["heart_check"]
        self.script = inc._script(first.get("script"))
        self.tail = inc._strings(first.get("traceback_tail"))
        self.error = unit["error"] or str(first.get("error") or "")
        self.install = bool(raw) and not self.script and unit["kind"] == "check"
        self.repo = ev.repo_of(self.project)
        self.workspace = ev.is_workspace(self.repo or self.project)
        self.named = _FILE.findall(self.error) if self.install and not any(
            map(_FRAME.search, self.tail)) else []
        self.frames = [(re.sub(r"^.*site-packages/", "", m.group(1)),
                        m.group(2) if m.re is _FRAME else "")
                       for x in self.tail
                       if (m := _FRAME.search(x) or _PYTEST_FRAME.match(x))]
        mine = [(f, func) for f, func in self.frames if self._own(f) or ev.library(f.split("/")[0])]
        #: Where the error was raised, in code of ours: (file, function), or None.
        self.raised = (self.named[-1], "") if self.named else mine[-1] if mine else None
        #: The files whose change is the best clue: the script or test, and that one.
        self.files = [x for x in (self.script.split("::")[0], self.raised and self.raised[0]) if x]
        self.library = ev.library(self.raised[0].split("/")[0]) if self.raised else ""
        #: What the failing line does, when the library itself refused: `raise ...`.
        after = [x.lstrip("> ") for x in self.tail if not re.fullmatch(r"[\s^~]*", x)]
        last = max((i for i, x in enumerate(after) if _FRAME.search(x)), default=len(after))
        self.refused = bool(self.library and self.frames[-1:] == [self.raised]
                            and after[last + 1:last + 2]
                            and after[last + 1].startswith("raise "))

    def _own(self, path: str) -> bool:
        name = self.script.split("::")[0]
        return bool(name) and (path == name or path.endswith("/" + name))

    @property
    def in_script(self) -> bool:
        return bool(self.raised) and self._own(self.raised[0])


# --- the suspects ------------------------------------------------------------------

def _touches(pr: dict, path: str, f: _Failure, ev: _Evidence) -> bool:
    """Did this PR change the file at `path` of the failing run? A script path says
    nothing about its repository, so scripts count only in the script's own."""
    repo = str(pr.get("repo"))
    if (ev.is_workspace(repo) or f._own(path)) and repo != f.repo:
        return False
    return any("/" in x and (path == x or path.endswith("/" + x))
               for x in inc._strings(pr.get("files")))


def _ruled_out(pr: dict, f: _Failure, ev: _Evidence) -> str:
    """Why this PR cannot be behind this failure, or ""."""
    name = (str(pr.get("repo")), pr.get("number"))
    for n in f.runs:
        ended, window = inc._stamp(ev.run(n).get("completed_at")), ev.windows.get(n)
        if ended and inc._stamp(pr.get("merged_at")) > ended:
            return f"merged after run {n}, where this already failed"
        repo = _map(_map(window).get("repos")).get(name[0])
        if repo is not None and name[1] not in _map(repo).get("prs", []):
            return f"not among the changes before run {n}, where this also failed"
    if ev.is_workspace(name[0]) and name[0] != f.repo:
        return "changes another workspace, which this check does not run"
    return ""


def _clue(pr: dict, f: _Failure, ev: _Evidence) -> tuple[int, str]:
    """The best clue that this PR is behind this failure."""
    out = _ruled_out(pr, f, ev)
    if out:
        return UNLIKELY, out
    script, files = f.script.split("::")[0], inc._strings(pr.get("files"))
    if script and _touches(pr, script, f, ev):
        return (ADDED, f"added {script}") if script in inc._strings(pr.get("added")) else (
            CHANGED, f"changed the failing script {script}")
    if f.raised and _touches(pr, f.raised[0], f, ev):
        return CHANGED, f"changed the file where the error was raised ({f.raised[0]})"
    code = [x for x in files if _is_code(x)]
    if files and not code and not pr.get("files_cut"):
        return UNLIKELY, "changed no code (tests, prose or data only)"
    passed = next((p for p, _ in reversed(f.frames) if _touches(pr, p, f, ev)), "")
    if passed:
        return ON_PATH, f"changed {passed}, which is on the traceback"
    if not files or pr.get("files_cut"):
        return USED, _HIDDEN
    return USED, "changed code the run uses; nothing in the error points to it"


def _package_clue(package: str, f: _Failure, ev: _Evidence) -> tuple[int, str]:
    for n in f.runs:
        if ev.compared(n) and package not in ev.packages(n):
            return UNLIKELY, f"the same version as before in run {n}, where this also failed"
    named = next((x for m in _GONE.finditer(f.error) for x in m.groups() if x), "")
    if named and _key(named.split(".")[0]) == _key(package):
        return MISSING, f"the error says something of {named} is missing"
    if f.frames and _key(f.frames[-1][0].split("/")[0]) == _key(package):
        return ON_PATH, "the error was raised inside it"
    return USED, "changed version; nothing in the error points to it"


def _suspects(fails: list[_Failure], ev: _Evidence) -> list[dict]:
    """Every PR and package in the windows of these failures, best clue first.
    `rank` is shared by equal clues; `explains` counts failures with that clue."""
    runs = {n for f in fails for n in f.runs}
    found = {}
    for n in sorted(runs & ev.windows.keys()):
        for repo, w in _map(ev.windows[n].get("repos")).items():
            for number in _map(w).get("prs") or []:
                pr = ev.prs.get((repo, number)) or {"repo": repo, "number": number}
                found[f"{repo}#{number}"] = (pr, [_clue(pr, f, ev) for f in fails])
        for p, (was, now) in ev.packages(n).items():
            found[f"{p} {was} -> {now}"] = (None, [_package_clue(p, f, ev) for f in fails])
    rows = []
    for name, (pr, clues) in found.items():
        best = min(c for c, _ in clues)
        rows.append({"suspect": name, "kind": "pr" if pr else "package", "clue": best,
                     "title": str((pr or {}).get("title") or "")[:160],
                     "why": next(w for c, w in clues if c == best),
                     "explains": sum(c == best for c, _ in clues)})
    # Among equal clues, one that covers more of the failures comes first.
    rows.sort(key=lambda r: (r["clue"], -r["explains"], r["suspect"]))
    order = [(r["clue"], r["explains"]) for r in rows]
    return [{"rank": order.index(o) + 1, "tied": order.count(o) - 1, **r}
            for r, o in zip(rows, order)]


def _known(path: str, f: _Failure, ev: _Evidence, suspect: str) -> bool:
    """Is this file ours, the script's, the suspect's or Python's own?"""
    top = path.split("/")[0]
    return bool(f._own(path) or top in ("scripts", *ev.repos) or ev.library(top)
                or _key(top) == _key(suspect) or path.startswith("<frozen ")
                or re.match(r"python3\.\d+/(?!dist-packages/)", path))


def _blind(fails: list[_Failure], ev: _Evidence, suspect: str) -> str:
    """Why a package whose symbol is missing is still not probable, or ""."""
    for f in fails:
        # Another package that changed may ask for what never existed. A module can be
        # named unlike its package, so every step of the traceback must be accounted for.
        others = [p for n in f.runs for old, new in [ev.compared(n) or ({}, {})]
                  for p in sorted(old.keys() | new.keys())
                  if old.get(p) != new.get(p) and _key(p) != _key(suspect) and not ev.library(p)]
        odd = next((p for p, _ in f.frames if not _known(p, f, ev, suspect)), "")
        first = next((x for x in f.tail if _FRAME.search(x) or "Traceback (most" in x), "")
        if others and (odd or not f.frames or "Traceback (most" not in first):
            return (f"{others[0]} changed too, and " + (f"the error came through {odd}" if odd
                    else "no whole traceback shows where the error came from"))
        for n in f.runs:
            said = _map(ev.last_pass(n).get("checks")).get(f.check)
            if n in ev.unread_runs:
                return f"the evidence of run {n} is incomplete"
            if said not in inc.PASSED:
                return "the last passing run " + (f"has {f.check} as {said}" if said else
                                                  f"is not known to have passed {f.check}")
            if not ev.compared(n):
                return f"the packages of run {n} or of the last pass are not known"
            for repo, row in _map((ev.windows.get(n) or {}).get("repos")).items():
                if ev.is_workspace(repo) and repo != f.repo:
                    continue
                if _map(row).get("commits_without_pr") and repo in (f.repo, f.library):
                    return f"{repo} also has commits without a PR, whose files are not known"
                for number in _map(row).get("prs") or []:
                    pr = ev.prs.get((repo, number)) or {}
                    if not inc._strings(pr.get("files")) or pr.get("files_cut"):
                        return f"the files of {repo}#{number} are not all known"
                    if any(_touches(pr, x, f, ev) for x in f.files):
                        return f"{repo}#{number} changed the script or the file that raised"
    return ""


# --- what the evidence proves ---------------------------------------------------------

def _superseded(fails: list[_Failure], ev: _Evidence) -> str:
    """The proof that a newer run of the same workflow passed these checks."""
    proof = ""
    for f in fails:
        cited = [ev.run(n) for n in f.runs]
        if not cited or not all(cited):
            return ""
        for run in cited:
            same = [a for a in ev.reading["attempts"] if inc._flow(a) and a["created_at"]
                    and a["completed_at"] and a["completed_at"] <= ev.at
                    and inc._flow(a) == f"{run.get('repo')}/{run.get('workflow')}"]
            last = max(same, key=lambda a: a["created_at"], default=None)
            start = inc._stamp(run.get("created_at"))
            if not last or last["conclusion"] != "success" or not last["created_at"] > start:
                return ""
            said = inc._said(last, f.check)
            if said not in inc.PASSED and (said or f.kind != "workflow"):
                return ""
            proof = (f"run {run.get('run_id')} started {start}; run {last['run']} of the same "
                     f"workflow started {last['created_at']} and passed")
    return proof


def _flaky(fails: list[_Failure], ev: _Evidence) -> str:
    """The proof that one commit, with the same packages, failed these checks and
    passed them later, and has not failed them since. A pass before the failure
    proves nothing: a date, a service or an unseen package may have changed."""
    proof = ""
    raw = {(str(r.get("run_id")), inc._stamp(r.get("created_at"))): r for r in ev.runs}
    for f in fails:
        rows = sorted((a for a in ev.reading["attempts"] if a["created_at"] and inc._flow(a) in {
            inc._flow(x) for x in ev.reading["attempts"] if x["run"] in f.runs}),
                      key=lambda a: a["created_at"])
        bad = [a for a in rows if a["conclusion"] != "success"
               and inc._said(a, f.check) not in inc.PASSED]
        good = [a for a in rows if inc._said(a, f.check) in inc.PASSED]
        if not bad or not good or not inc._failed(inc._said(bad[-1], f.check)):
            return ""
        a, b = bad[-1], good[-1]
        ra, rb = (raw.get((x["run"], x["created_at"]), {}) for x in (a, b))
        if not (inc._flow(a) == inc._flow(b) and a["completed_at"]
                and b["created_at"] > a["completed_at"]
                and ra.get("commits_complete") is rb.get("commits_complete") is True
                and _map(ra.get("commit_shas")) == _map(rb.get("commit_shas")) != {}
                and _map(ra.get("environment")) == _map(rb.get("environment")) != {}
                and ra.get("environment_from") == rb.get("environment_from")):
            return ""
        proof = (f"{f.check} failed in run {a['run']} ({a['created_at']}) and then passed in run "
                 f"{b['run']} ({b['created_at']}) at the same commits with the same packages")
    return proof


# --- the class and the owner ---------------------------------------------------------

def _where(f: _Failure, ev: _Evidence) -> tuple[str, str, str]:
    """(class, owner, why) of one failure, from where it was raised."""
    host = next((str(ev.run(n).get("repo")) for n in f.runs
                 if f.install and ev.run(n).get("repo")), "")
    if f.refused:  # it may be right to refuse, and nothing here says who is wrong
        return "", f"{f.library} or {f.repo or host or f.project}", (
            f"{f.raised[0]} raises this on purpose: the library, or what called it, is wrong")
    if f.install and not f.named and f.raised:
        # The library runs in the scripts; what differs here is how it was installed.
        return "release_integration", host, "an install check failed while running the library"
    if f.in_script and f.workspace:
        return ("obsolete_validation", f.repo or f.project,
                "the script's own check failed, or it uses something that is gone")
    if f.library and not f.in_script:
        return "software_defect", f.library, f"raised in {f.raised[0]}"
    return "", f.repo or host or f.project, "holds the failing check; the error does not say more"


def _place(fails: list[_Failure], ev: _Evidence) -> tuple[str, str, str]:
    rows = [_where(f, ev) for f in fails]
    said = [r for r in rows if r[0]] or rows  # a failure that says nothing has no vote
    if len({r[:2] for r in said}) == 1:
        return said[0]
    return "", said[0][1], "the failures point to different places"


# --- repairs already under way -------------------------------------------------------

def _repairs(known: dict, fails: list[_Failure], ev: _Evidence) -> list[dict]:
    """PRs, issues and tasks about this failure. `known`: it names the failing check
    or the failing run, and appeared after the failure did. `possible`: it only
    changes the failing file, or shares a name of several words with it."""
    out = []
    runs = [ev.run(n) for f in fails for n in f.runs]
    began = min((s for r in runs if (s := inc._stamp(r.get("created_at")))), default="")
    for kind in ("pull_requests", "issues", "tasks"):
        for item in _rows(inc._clean(_map(known)).get(kind)):
            opened, merged = (inc._stamp(item.get(k)) for k in ("opened_at", "merged_at"))
            if merged and merged <= began:
                continue  # the failing run had it
            how = min(filter(None, (_match(item, f, ev) for f in fails)), default=None)
            if not how:
                continue
            level, why = how
            if level == "known" and opened < began and "failing run" not in why:
                level, why = "possible", why + (", but it is older than the failure" if opened else
                                                ", but its date is not known")
            out.append({"match": level, "how": why, "kind": kind[:-1].replace("_", " "),
                        "name": str(item.get("path") or f"{item.get('repo')}#{item.get('number')}"),
                        "title": str(item.get("title") or "")[:160],
                        "state": str(item.get("state") or ""), "url": str(item.get("url") or ""),
                        "author_role": str(item.get("author_role") or "not known")})
    sure = sorted((r for r in out if r["match"] == "known"), key=lambda r: r["name"])
    return sure + sorted((r for r in out if r["match"] != "known"),
                         key=lambda r: r["name"])[:MAX_POSSIBLE]


def _match(item: dict, f: _Failure, ev: _Evidence) -> tuple[str, str] | None:
    title = str(item.get("title") or "")
    text = f"{title}\n{item.get('body') or ''}"
    script, _, test = f.script.partition("::")
    if any(re.search(rf"\b{re.escape(n)}\b", text) for n in f.runs):
        return "known", "names the failing run"
    if f.install and re.search(rf"(?i)\bcheck {re.escape(f.reason)}\b", text) \
            and _key(f.project) in _key(text):
        return "known", f"names check {f.reason} of {f.project}"
    if test and test in text:
        return "known", f"names the failing test {test}"
    if script and script in text and str(item.get("repo") or f.repo) == f.repo:
        return "known", f"names {script}"
    base = script.rsplit("/", 1)[-1]

    def parts(name):  # one plain word, such as `modeling`, is shared by chance
        return {w for w in name.lower().split("_") if len(w) > 1} - _PLAIN
    if any(_touches(item, x, f, ev) for x in f.files):
        return "possible", "changes the file that fails"
    if len(parts(base.rsplit(".", 1)[0])) > 1 and base in text:
        return "possible", f"shares the file name {base}"
    words = set(re.findall(r"[a-z0-9]+", title.lower()))
    for name, what in ((base.rsplit(".", 1)[0], "script"),
                       (f.raised[1] if f.raised else "", "failing function")):
        if len(parts(name)) > 1 and parts(name) <= words:
            return "possible", f"its title has the words of the {what} {name}"
    return None


# --- the diagnosis ---------------------------------------------------------------------

NO_RUN = "Heart cites no run"  # then this is no instruction: `_recovery` gives another


def _first_action(d: dict, fails: list[_Failure], check: str) -> str:
    fixed = {"local_checkout": "Report only. Pull each checkout, fast-forward, when no session "
                               "is using it.",
             "stale_evidence": "Refresh Heart's reading. Open no work on the failure it cites.",
             "transient": "File a task to make the check repeatable."}
    if d["class"] in fixed:
        return fixed[d["class"]]
    if fails[0].kind != "check" and not fails[0].script:  # only a workflow is named
        job = d["error"][8:] if d["error"].startswith("failed: ") else "the failed job"
        return f"Read the log of {job}: {d['run_url'] or NO_RUN}"
    top = [s for s in d["suspects"] if s["clue"] < USED and s["rank"] == 1]
    names = [s["suspect"].split(" ")[0] for s in top][:3]
    if top and top[0]["kind"] == "package":
        return f"Run {check} with the old and the new version of {names[0]}."
    if top and top[0]["clue"] == ADDED:
        return f"Read {names[0]}, which added {check}: it has not passed before."
    if top:
        return f"Run {check} with only {' or only '.join(names)} reverted."
    return f"Reproduce {check} at the failing commits, then at those of the last pass."


def _one(rec: dict, units: list[dict], ev: _Evidence, known: dict) -> dict:
    fails = [_Failure(u, ev.raw.get(u["key"], []), ev) for u in units]
    checks, suspects = sorted(f.check for f in fails), _suspects(fails, ev)
    cls, owner, basis = _place(fails, ev)
    runs = sorted({n for f in fails for n in f.runs})
    urls = [str(ev.run(n)["url"]) for n in runs if ev.run(n).get("url")]
    d = {"incident": rec[inc.KEY], "checks": checks,
         "names": [inc.shown(u) for u in sorted(units, key=lambda u: u["check"])],
         "status": UNKNOWN, "cause": "", "proof": [],
         "error": next((f.error for f in fails if f.error), ""), "run_url": (urls or [""])[-1],
         "class": cls, "class_status": "guess" if cls else UNKNOWN, "owner": owner,
         "owner_why": basis, "question": "", "suspects": suspects, "notes": []}

    def proven(cause, proof, cls, owner="", why=""):
        d.update(status=ESTABLISHED, cause=cause, proof=[proof], owner=owner or d["owner"],
                 owner_why=why or d["owner_why"], class_status=ESTABLISHED, **{"class": cls})

    gone = [s for s in suspects if s["clue"] == MISSING]
    added = [s["suspect"] for s in suspects if s["clue"] == ADDED]
    # A package whose symbol is missing explains a failure better than chance does.
    flaky, stale = "" if gone else _flaky(fails, ev), _superseded(fails, ev)
    if fails and all(f.kind == "checkout" for f in fails):
        proven(f"Main checkouts on the {ev.vantage} are not at origin's main.",
               "; ".join(f.error for f in fails), "local_checkout", f"the {ev.vantage}",
               "the condition is on that machine only")
    elif flaky:
        proven("The check can fail and pass on the same commit. Why is not known.", flaky,
               "transient")
    elif stale:
        proven("Heart cites a run that a newer pass has replaced.", stale,
               "stale_evidence", ev.heart, "the reading is out of date, not the code")
    elif added:
        d["notes"].append(f"the check is new since the last pass: {' and '.join(added)} added it")
    elif gone:
        name = gone[0]["suspect"].split()[0]
        blind = _blind(fails, ev, name) if len(gone) == 1 and gone[0]["explains"] == len(fails) else (
            "it does not explain every failure alone")
        if blind:
            d["notes"].append(f"{gone[0]['suspect']} is not called probable: {blind}")
        else:
            d.update(status=PROBABLE, cause=f"{gone[0]['suspect']}: {gone[0]['why']}.")
    if not added and any(_map(ev.last_pass(n).get("checks")).get(f.check) == "absent"
                         for f in fails for n in f.runs):
        d["notes"].append("the last passing run did not run this check, and no PR since added its "
                          "file: it may be re-enabled, renamed or newly listed")
    if d["class"] == "obsolete_validation" and suspects and suspects[0]["kind"] == "pr" \
            and suspects[0]["clue"] < UNLIKELY:
        d["question"] = (f"Is the new behaviour intended? If so {d['owner']} should follow it; "
                         "if not, the library is at fault.")
    for n in runs:
        loose = [f"{len(w['commits_without_pr'])} in {r}" for r, w in
                 _map((ev.windows.get(n) or {}).get("repos")).items()
                 if _map(w).get("commits_without_pr")]
        if loose:
            d["notes"].append(f"commits without a PR before run {n}: {', '.join(loose)}")
        if n not in ev.windows and d["class"] not in ("local_checkout", "stale_evidence"):
            d["notes"].append(f"run {n} has no passing run to compare with")
    check = checks[0] + (f" (and {len(checks) - 1} more)" if len(checks) > 1 else "")
    d["first_action"] = _first_action(d, fails, check)
    d["repairs"] = _repairs(known, fails, ev)
    #: Only a proof moves an incident on. A probable cause is recorded and stays open.
    d["stage"] = "cause-known" if d["status"] == ESTABLISHED and not flaky else "diagnosing"
    #: What `_incidents.move` may be given: a cause only when one is claimed.
    sure = [r for r in d["repairs"] if r["match"] == "known"]
    d["fields"] = {k: v for k, v in {
        "cause": {"text": d["cause"], "status": d["status"]} if d["cause"] and not flaky else {},
        "question": d["question"], "owner": d["owner"],
        "issues": [r["name"] for r in sure if r["kind"] == "issue"],
        "tasks": [r["name"] for r in sure if r["kind"] == "task"]}.items() if v}
    d["_alike"] = {("raised in the same function", *f.raised) for f in fails
                   if f.raised and f.raised[1] and not f.in_script}
    if d["status"] == PROBABLE:
        d["_alike"].add(("the same probable cause", gone[0]["suspect"]))
    return d


def diagnose(evidence: dict, known: dict | None = None, records=()) -> list[dict]:
    """One diagnosis for each open incident this evidence shows. `known` holds the
    PRs, issues and tasks that may already be a repair; it is never used to find
    the cause. `records` is the incident record so far. Pure."""
    ev = _Evidence(evidence)
    shown = {u["key"]: u for u in ev.reading["failures"]}
    out = []
    for rec in inc.observe(list(records), ev.reading)["records"]:
        units = [u for k, u in shown.items() if k in rec["failures"]]
        if units and inc.is_open(rec):
            out.append(_one(rec, units, ev, known or {}))
    for d in out:
        d["links"] = [{"incident": o["incident"], "why": max(both)[0]} for o in out
                      if o is not d and (both := d["_alike"] & o["_alike"])]
    return [{k: v for k, v in d.items() if k != "_alike"} for d in out]


def render(found: list[dict], evidence: dict, top: int = 5) -> str:
    """The diagnoses as text. Everything quoted is on one line, and cut."""
    def line(text, n=240):
        text = " ".join(str(inc._clean(text)).split())
        return text if len(text) <= n else text[:n - 3] + "..."

    out = ["Heart is GREEN: there is nothing to diagnose." if str(evidence.get("verdict")).lower()
           == "green" else f"{len(found)} incident(s) in the reading"]
    for d in found:
        out += ["", f"{d['incident']}  {d['stage']}",
                f"  failing: {line(', '.join(d['names'][:3]))}"
                + (f" and {len(d['names']) - 3} more" if len(d["names"]) > 3 else ""),
                f"  error: {line(d['error']) or 'not known'}",
                f"  run: {line(d['run_url']) or 'none cited'}",
                f"  cause ({d['status']}): {line(d['cause']) or 'not known'}"]
        out += [f"  proof: {line(p)}" for p in d["proof"]]
        out += [f"  class: {d['class'] or 'not known'} ({d['class_status']})",
                f"  look first: {line(d['owner'])} ({line(d['owner_why'])})",
                f"  first action: {line(d['first_action'])}"]
        out += [f"  question: {line(q)}" for q in [d["question"]] if q]
        clear = [s for s in d["suspects"] if s["clue"] < USED]
        rest = [s for s in d["suspects"] if s["clue"] >= USED]
        out += [f"  suspect {s['rank']}{'=' if s['tied'] else ''}: {line(s['suspect'])}: "
                f"{line(s['why'], 160)}" + (f" | {line(s['title'], 90)}" if s["title"] else "")
                for s in clear[:top]]
        out += [f"  and {len(clear) - top} more suspects (see --json)"] * (len(clear) > top)
        if rest:
            where = collections.defaultdict(list)  # named, so that none is out of sight
            for s in rest:
                name, _, n = s["suspect"].partition("#")
                where["packages" if s["kind"] == "package" else name].append(
                    "#" + n if n else name)
            hidden = sum(s["why"] == _HIDDEN for s in rest)
            out.append(f"  {len(rest)} {'other ' if clear else ''}change(s) since the last pass; "
                       f"nothing in the error points to one ("
                       + line("; ".join(f"{k} {', '.join(v)}" for k, v in sorted(
                           where.items(), key=lambda w: (-len(w[1]), w[0]))), 600) + ")"
                       + (f"; the files of {hidden} could not all be read" if hidden else ""))
        out += [f"  {r['match']} {r['kind']}: {line(r['name'])} ({line(r['state'])}, author "
                f"{line(r['author_role'])}): {line(r['how'])}" for r in d["repairs"][:top]]
        out += [f"  linked: {k['incident']}: {k['why']}" for k in d["links"]]
        out += [f"  note: {line(n)}" for n in d["notes"]]
    out += ["", *(f"unread: {line(u.get('part'))}: {line(u.get('why'))}"
                  for u in _rows(evidence.get("unread")))]
    return "\n".join([*out, "Read-only: nothing was written."])


def command(a, records: list[dict]) -> int:
    """`batch incidents --diagnose`: 0 diagnosed (or not RED), 1 something could not
    be read, 2 the file cannot be used, 3 Heart's feed cannot be read."""
    if a.reading:
        try:
            doc = json.loads(a.reading.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError) as exc:
            print(f"batch incidents: cannot read {a.reading} ({exc})", file=sys.stderr)
            return 2
        evidence, known = _map(_map(doc).get("evidence")) or _map(doc), _map(doc).get("known")
    else:
        import _diagnose_gather as gather  # the half that uses the network
        evidence, known, why = gather.live(a.mind, records)
        if why:
            print(f"batch incidents: Heart's feed could not be read ({why})", file=sys.stderr)
            return 3
    if not inc._stamp(evidence.get("observed_at") or evidence.get("ts")):
        print("batch incidents: the reading has no time (`ts`)", file=sys.stderr)
        return 2
    found = diagnose(evidence, known, records)
    problems = inc.read(evidence, evidence.get("observed_at") or evidence.get("ts"))["problems"]
    if a.as_json:
        print(json.dumps({"diagnoses": found, "evidence": evidence, "known": known}, indent=2))
    else:
        print(render(found, evidence), *(f"not read: {p}" for p in problems), sep="\n")
    return 1 if problems or _rows(evidence.get("unread")) else 0
