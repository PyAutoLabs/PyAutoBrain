"""Collect the evidence `_diagnose.diagnose` reads (heart-recovery phase 4).

The only half that starts a process: read-only `gh` calls, all through
`_sweep._call` and `_sweep._download` (the human's own login), plus a read of the
Mind checkout's prompts. It never dispatches, re-runs or posts, and what it
downloads is parsed as JSON or text and never run.

BOUNDS. At most `MAX_CALLS` calls, `WORKERS` at once, and none started after
`DEADLINE_S`; one call can last `CALL_S` (a download 120 s, `_sweep`'s own
limit), so the longest gather is about `DEADLINE_S` + 120 s. A part that fails,
times out, is refused or falls outside a bound is a row of `unread` with its
reason. Nothing raises, and an unread part is never filled in by a guess.

With `home`, what a finished run said is kept in `<home>/incidents/runs/` and not
read again; a run that could not be read whole is tried `_sweep.DOWNLOAD_TRIES`
times ever. Without it nothing is written.
"""

from __future__ import annotations

import concurrent.futures
import datetime as _dt
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import _incidents as inc
import _sweep

MAX_CALLS, DEADLINE_S, CALL_S, WORKERS = 240, 300, 60, 8
#: Runs Heart cites, attempts of one, newer runs listed, shards and job logs read in one.
MAX_CITED, MAX_ATTEMPTS, MAX_NEWER, MAX_SHARDS, MAX_LOGS = 4, 3, 30, 8, 3
PRS_A_CALL, SEARCHED, PAGES = 25, 50, 4
TAIL_LINES, TAIL_CHARS, ERROR_CHARS = 30, 300, 1000
CLONE_S = 900
CACHE_VERSION = 1
#: What a reading needs of Heart's document; its board data is left out.
HEART_KEYS = ("ts", "verdict", "stale", "vantage", "profile", "reasons_detail", "unobserved",
              "pending")
STAGE = ("release-stage-report", "stage_report.json")
VERIFY = ("verify-install-release", "verify_install.json")
REPORT = (_sweep.REPORT_ARTIFACT, _sweep.REPORT_FILE)
SHAS = (_sweep.SHAS_ARTIFACT, _sweep.SHAS_FILE)
TIMINGS = "test-results/smoke_timings.json"
RUN_FIELDS = ("{id,name,workflow_id,status,conclusion,run_attempt,created_at,run_started_at,"
              "updated_at,head_sha,event,head_branch,url:.html_url,"
              "from:.head_repository.full_name}")
_SHA = re.compile(r"[0-9a-f]{40}")


class _Reads:
    """Bounded `gh` reads. Every method gives None after noting why in `unread`."""

    def __init__(self, owner: str, clock=time.monotonic):
        self.owner, self.clock = owner, clock
        self.end, self.calls = clock() + DEADLINE_S, 0
        self.unread: list[dict] = []
        self.lock = threading.Lock()

    def miss(self, part: str, why: str, run="") -> None:
        row = {"part": part, "why": " ".join(str(why).split())[:200], "run": str(run)}
        with self.lock:
            if row not in self.unread:
                self.unread.append(row)

    def _may(self, part: str, run) -> bool:
        with self.lock:
            why = (f"the limit of {MAX_CALLS} calls was reached" if self.calls >= MAX_CALLS else
                   f"the limit of {DEADLINE_S} seconds was reached" if self.clock() >= self.end
                   else "")
            self.calls += not why
        if why:
            self.miss(part, why, run)
        return not why

    def _gh(self, part: str, argv: list[str], run, quiet=False) -> tuple[int, str]:
        """(exit code, output). `quiet`: the caller reports a failure, given as output."""
        if not self._may(part, run):
            return -1, ""
        try:
            code, out, err = _sweep._call(["gh", "api", *argv], timeout=CALL_S)
        except Exception as exc:  # noqa: BLE001 - e.g. a log that is not text
            code, out, err = 1, "", f"unreadable answer ({type(exc).__name__})"
        if code != 0 and quiet:
            return code, err or out or f"exit {code}"
        if code != 0:
            self.miss(part, _sweep._first_line(err or out) or f"exit {code}", run)
        return code, out

    def api(self, part: str, path: str, jq: str, run=""):
        code, out = self._gh(part, [path, "--jq", jq], run)
        if code != 0:
            return None
        try:
            return json.loads(out)
        except ValueError:
            return self.miss(part, "the answer was not JSON", run)

    def text(self, part: str, path: str, run="") -> str | None:
        """A job log. Newer versions of `gh` refuse one with colour codes unless told;
        older ones do not know the option. `_incidents._clean` removes the codes."""
        code, out = self._gh(part, [path, "--allow-escape-sequences"], run, quiet=True)
        if code > 0 and "unknown flag" in out:
            code, out = self._gh(part, [path], run)
        elif code > 0:
            self.miss(part, _sweep._first_line(out), run)
        return inc._clean(out) if code == 0 else None

    def query(self, part: str, body: str) -> dict:
        """A GraphQL read. One missing item leaves the others usable."""
        _, out = self._gh(part, ["graphql", "-f", f"query={body}"], "")
        try:
            return json.loads(out)["data"] or {}
        except (ValueError, KeyError, TypeError):
            return {}

    def artifact(self, repo: str, run_id: str, which: tuple[str, str]) -> dict | None:
        part = f"{which[0]} of run {run_id}"
        if not self._may(part, run_id):
            return None
        data = _sweep._download({"repo": f"{self.owner}/{repo}"}, run_id, *which)
        if data is None:
            self.miss(part, "could not be downloaded or is not JSON", run_id)
        return data


# --- parsers: text from artifacts and logs, as data ------------------------------------

def _tidy(text: str, cut: int = TAIL_CHARS) -> str:
    """One output line without the runner's own directories."""
    text = re.sub(r"(?<![\w.])/[^\s\"']*/(?=site-packages/|python3\.\d+/)", "", text)
    text = re.sub(r"/home/runner/work/[^/\s]+/[^/\s]+/(?:workspace/)?", "", text)
    return text.rstrip()[:cut]


def _tail(text: str, cut: int = TAIL_CHARS) -> list[str]:
    return [_tidy(x, cut) for x in text.splitlines() if x.strip()][-TAIL_LINES:]


def last_error(lines: list[str], otherwise: str = "") -> str:
    """The last `Type: message` of a traceback. A message that starts on the next
    line, as numpy's do, is joined."""
    for i in range(len(lines) - 1, -1, -1):
        m = inc._EXCEPTION.match(re.sub(r"^E\s+", "", lines[i]))
        if m and not m.group(1).endswith("Warning"):
            more = "" if m.group(2).strip() else "; ".join(x.strip() for x in lines[i + 1:i + 3])
            return f"{re.sub(r'^E +', '', lines[i]).strip()} {more}".strip()
    return _tidy(_sweep._first_line(otherwise), ERROR_CHARS)


def report_failures(report: dict, run_id: str) -> list[dict]:
    """The failing scripts of a workspace-validation report."""
    out = []
    for f in _dicts(report.get("failures")):
        trace = str(f.get("traceback") or "")
        said = str(f.get("error_message") or "")
        out.append({"project": str(f.get("project") or ""), "script": _sweep._script_name(
            str(f.get("file") or ""), str(f.get("directory") or "").strip("/")),
            "status": str(f.get("status") or "failed"),
            "error": last_error([] if f.get("status") == "timeout" else
                                _tail(trace, ERROR_CHARS), said),
            "traceback_tail": _tail(trace), "seen_in_runs": [run_id]})
    return out


def verify_checks(block: dict) -> dict[str, str]:
    """`verify_install:<index>:<letter>` to its result, in `_incidents`' names. A
    letter with several rows has its worst."""
    out: dict[str, str] = {}
    words = {"PASS": "passed", "SKIP": "skipped", "FAIL": "failed"}
    for c in _dicts(block.get("checks")):
        name = ":".join(x for x in ("verify_install", str(block.get("index") or ""),
                                    str(c.get("check") or "?")) if x)
        said = words.get(str(c.get("status")).upper(), "unknown")
        if not inc._failed(out.get(name, "")) and (name not in out or said != "skipped"):
            out[name] = said
    return out


def verify_packages(block: dict) -> dict[str, str]:
    """The packages check F installed."""
    for c in _dicts(block.get("checks")):
        gate = c.get("colab_gate") if isinstance(c.get("colab_gate"), dict) else {}
        for stage, name in (("verify", "packages"), ("seed", "closure")):
            rows = (gate.get(stage) or {}).get(name) if isinstance(gate.get(stage), dict) else None
            if isinstance(rows, dict) and rows:
                return {_dist(k): str(v) for k, v in rows.items() if isinstance(v, str)}
    return {}


def _dist(name: str) -> str:
    return re.sub(r"[-_.]+", "-", str(name)).lower()


def read_log(text: str) -> dict:
    """The commits a job checked out and the packages it installed, from its log."""
    shas, packages, repo, due = {}, {}, "", False
    lines = [re.sub(r"^\ufeff?\d{4}-\S+Z ?", "", x) for x in text.splitlines()]
    for line in lines:
        m = re.match(r"Syncing repository: [\w.-]+/([\w.-]+)$", line)
        if m:
            repo = m.group(1)
        elif due and _SHA.fullmatch(line.strip()):
            shas[repo], repo = line.strip(), ""
        due = bool(repo) and "log -1 --format=%H" in line
        if line.startswith("Successfully installed "):
            for item in line.split()[2:]:
                name, _, version = item.rpartition("-")
                if name:
                    packages[_dist(name)] = version
    return {"lines": lines, "commit_shas": shas, "environment": packages}


def pytest_failures(lines: list[str], project: str, run_id: str) -> list[dict]:
    """The tests a pytest log says failed."""
    out = []
    for line in lines:
        m = re.match(r"(?:FAILED|ERROR) ([\w./-]+\.py::\S+)(?: - (.*))?$", line)
        if not m:
            continue
        name = m.group(1).rsplit("::", 1)[-1]
        heads = [i for i, x in enumerate(lines) if re.match(r"_{3,} .* _{3,}$|={3,} .* ={3,}$", x)]
        at = next((i for i in heads if name in lines[i]), None)
        end = next((i for i in heads if at is not None and i > at), None)
        tail = _tail("\n".join(lines[at + 1:end])) if at is not None else []
        out.append({"project": project, "script": m.group(1), "status": "failed",
                    "error": last_error(tail, m.group(2) or ""), "traceback_tail": tail,
                    "seen_in_runs": [run_id]})
    return out


def pytest_said(lines: list[str], test: str) -> str:
    """What a pytest log shows of one test. A file whose every test passed passed
    this one; anything less certain is ""."""
    if any(re.match(rf"(FAILED|ERROR) {re.escape(test)}\b", x) for x in lines):
        return "failed"
    marks = [m.group(1) for x in lines
             if (m := re.match(rf"{re.escape(test.split('::')[0])} (\S+)(?:\s+\[ *\d+%\])?$", x))]
    return "passed" if marks and all(set(x) == {"."} for x in marks) else ""


def _dicts(value) -> list[dict]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


# --- one run ----------------------------------------------------------------------------

def _describe(reads: _Reads, repo: str, row: dict, role: str, wanted: list[dict], ctx: dict
              ) -> tuple[dict, list[dict]]:
    """(the run as evidence, its failures). `row` is one attempt from the API.
    `wanted`: failures whose result in this run is asked for."""
    run_id, attempt = str(row["id"]), int(row.get("run_attempt") or 1)
    out = {"run_id": row["id"], "role": role, "repo": repo, "workflow": str(row.get("name") or ""),
           "url": str(row.get("url") or ""), "event": str(row.get("event") or ""),
           "attempt": attempt, "conclusion": str(row.get("conclusion") or ""),
           # A re-run keeps the run's `created_at`; its own start is this.
           "created_at": str(row.get("run_started_at") or row.get("created_at") or ""),
           "completed_at": str(row.get("updated_at") or "") if row.get("status") == "completed"
           else "", "head_sha": str(row.get("head_sha") or ""), "wheel_version": "",
           "commit_shas": {repo: str(row.get("head_sha") or "")}, "shas_inferred": [],
           "environment": {}, "checks": {}, "contains_fixes": []}
    if out["completed_at"] == "":
        return out, []
    path = f"repos/{reads.owner}/{repo}/actions/runs/{run_id}"
    red, failures = out["conclusion"] != "success", []
    # Artifacts belong to the run, not to an attempt, so only those made in this
    # attempt, under a name used once, are its own.
    listed = reads.api(f"artifacts of run {run_id}", f"{path}/artifacts?per_page=100",
                       "[.artifacts[]|{name,expired,created_at}]", run_id)
    more = reads.api(f"artifacts of run {run_id}", f"{path}/artifacts?per_page=100&page=2",
                     "[.artifacts[]|{name,expired,created_at}]", run_id) \
        if len(listed or []) == 100 else []
    listed = _dicts(listed) + _dicts(more)
    every = [a["name"] for a in listed]
    names = {a["name"] for a in listed if not a.get("expired") and every.count(a["name"]) == 1
             and inc._stamp(out["created_at"]) <= inc._stamp(a.get("created_at"))
             <= inc._stamp(out["completed_at"])}
    for a in listed:
        if a.get("expired"):
            reads.miss(f"artifacts of run {run_id}", "GitHub has deleted them", run_id)
            break

    def fetch(which):
        return (reads.artifact(repo, run_id, which) or {}) if which[0] in names else {}

    stage, shas = fetch(STAGE), fetch(SHAS)
    report = fetch(REPORT) if red else {}
    verify = fetch(VERIFY) or (stage.get("verify_install")
                               if isinstance(stage.get("verify_install"), dict) else {})
    for source in (stage, shas):
        for name, sha in (source.get("commit_shas") or {}).items() \
                if isinstance(source.get("commit_shas"), dict) else ():
            if _SHA.fullmatch(str(sha)):
                out["commit_shas"][str(name)] = str(sha)
    out["wheel_version"] = str(stage.get("version") or verify.get("version") or "")
    out["checks"] = verify_checks(verify)
    failures += report_failures(report, run_id)
    bad = [c for c in _dicts(verify.get("checks")) if str(c.get("status")).upper() == "FAIL"]
    ran = {f["project"] for f in failures + wanted if f["script"]}

    jobs = reads.api(f"jobs of run {run_id}", f"{path}/attempts/{attempt}/jobs?per_page=100",
                     "[.jobs[]|{id,name,conclusion,failed:[.steps[]?|"
                     "select(.conclusion==\"failure\").name]}]", run_id)
    jobs = _dicts(jobs)
    failed = [j for j in jobs if j.get("conclusion") not in ("success", "skipped", None)]
    shards = list(dict.fromkeys((f["project"], *f["script"].split("/")[:2])
                                for f in failures + wanted
                                if f["script"].count("/") > 1 and "::" not in f["script"]))
    picked = {f.get("job") for f in wanted} - {None}

    def reads_log(j):
        """The jobs that ran a failing check, else those that failed."""
        parts = re.split(r"[^\w-]+", str(j.get("name")))
        return (any(p in parts and d in parts for p, _, d in shards) or j.get("name") in picked
                or ("verify_install" in str(j.get("name")) and (bad or any(
                    f["project"] == "verify_install" for f in wanted))))

    chosen = [j for j in jobs if reads_log(j)] or (failed if red else jobs[:1])
    logs = {}
    for j in chosen[:MAX_LOGS]:
        text = reads.text(f"log of job {j.get('name')} in run {run_id}",
                          f"repos/{reads.owner}/{repo}/actions/jobs/{j.get('id')}/logs", run_id)
        if text is not None:
            logs[str(j.get("name"))] = read_log(text)
    for name, log in logs.items():
        out["commit_shas"].update({k: v for k, v in log["commit_shas"].items()
                                   if k not in out["commit_shas"]})
        if len(log["environment"]) > len(out["environment"]):
            out["environment"], out["environment_from"] = log["environment"], f"log of job {name}"
    if verify_packages(verify) and (bad or not out["environment"] or any(
            f["project"] == "verify_install" for f in wanted)):
        out["environment"] = verify_packages(verify)
        out["environment_from"] = "the package list of install check F"

    if red and not failures and not bad:
        for name, log in logs.items():
            failures += [{**f, "job": name} for f in pytest_failures(log["lines"], repo, run_id)]
    if red and "smoke" in " ".join(names) and not failures:
        # A workspace's own smoke run: one report per Python version.
        for name in sorted(n for n in names if re.fullmatch(r"smoke-timings-[\d.]+", n)):
            data = fetch((name, f"test-results/{repo}__scripts__script.json"))
            failures += report_failures({"failures": [
                {"project": data.get("project") or repo, "directory": "scripts", **r}
                for r in _dicts(data.get("results"))
                if r.get("status") not in ("passed", "skipped")]}, run_id)
    for c in bad:
        tail = next((_after_verdict(log["lines"]) for n, log in logs.items()
                     if "verify_install" in n), [])
        detail = _tidy(str(c.get("detail") or ""))
        failures.append({"project": "verify_install", "script": "", "check": str(c.get("check")),
                         "status": "failed", "error": last_error(tail, detail) if "rc=" in detail
                         else detail, "traceback_tail": tail if "rc=" in detail else [detail],
                         "seen_in_runs": [run_id]})
    if red and not failures and failed:
        steps = [f"{j.get('name')} at step {(j.get('failed') or ['unknown'])[0]}" for j in failed]
        failures.append({"project": repo, "script": "", "check": ctx["keys"].get(run_id, ""),
                         "status": "failed", "error": _tidy("failed: " + "; ".join(steps[:3]) + (
                             f" and {len(steps) - 3} more jobs" if len(steps) > 3 else "")),
                         "traceback_tail": [], "seen_in_runs": [run_id]})
    for f in failures:
        if f["script"]:
            out["checks"][inc._check(f"{f['project']}:{f['script']}")] = f["status"]

    # What this run says of the failures of other runs.
    for project, kind, folder in shards[:MAX_SHARDS] if not red else ():
        found = {f"smoke-timings-{kind}-{project}-{folder}"} & names or {
            n for n in names if re.fullmatch(r"smoke-timings-[\d.]+", n)}
        for name in sorted(found):
            said = {str(e.get("entry")): str(e.get("status")) for e in _dicts(
                fetch((name, TIMINGS)).get("entries"))}
            for f in wanted if said else ():
                if f["project"] == project and f["script"].startswith(f"{kind}/{folder}/"):
                    key = inc._check(f"{project}:{f['script']}")
                    if not inc._failed(out["checks"].get(key, "")):
                        out["checks"][key] = said.get(f["script"], "absent")
    for f in wanted:
        if "::" in f["script"] and f.get("job") in logs:
            said = pytest_said(logs[f["job"]]["lines"], f["script"])
            if said:
                out["checks"][f"{f['project']}:{f['script']}"] = said
    if len(shards) > MAX_SHARDS:
        reads.miss(f"results of run {run_id}", f"{len(shards)} shards, only {MAX_SHARDS} read")
    if role in ("failing", "last_passing"):
        _infer_shas(reads, out, ran, ctx)
    return out, failures


def _after_verdict(lines: list[str]) -> list[str]:
    """The last traceback after the install check's own summary."""
    at = max((i for i, x in enumerate(lines) if x.startswith("Overall: FAIL")), default=None)
    rest = lines[at + 1:] if at is not None else []
    start = max((i for i, x in enumerate(rest) if x.lstrip().startswith("Traceback (most")),
                default=None)
    if start is None:
        return []
    end = next((i for i in range(start + 1, len(rest)) if inc._EXCEPTION.match(rest[i])), None)
    return _tail("\n".join(rest[start:end + 1 if end is not None else None]))


def _infer_shas(reads: _Reads, run: dict, projects: set, ctx: dict) -> None:
    """The commits of the repositories the run used and does not name, taken from main:
    for a pass as it was when the run started, for a failure `CLONE_S` later. The
    jobs clone somewhere between the two, so the window can hold a PR too many and
    not one too few. Marked as inferred: they never prove anything."""
    hmap, repo = ctx["map"], run["repo"]
    own = {v: k for k, v in {**hmap["dirs"], **hmap["projects"]}.items()}
    used = {hmap["projects"].get(p) or hmap["dirs"].get(p) for p in projects} - {None}
    if repo in own:
        used |= set(_sweep._repos_for(own[repo], hmap, ctx["cfg"]) or [])
    for chain in hmap["chains"].values():
        if repo in chain:
            used |= set(chain[:chain.index(repo)])
    at = inc._time(run["created_at"])
    if run["conclusion"] != "success":
        at = min(at + _dt.timedelta(seconds=CLONE_S), inc._time(run["completed_at"]))
    when = urllib.parse.quote(inc._stamp(at))
    for name in sorted(used - run["commit_shas"].keys()):
        sha = reads.api(f"main of {name} at {inc._stamp(at)}",
                        f"repos/{reads.owner}/{name}/commits?sha=main&until={when}&per_page=1",
                        "[.[].sha]", run["run_id"])
        if sha and _SHA.fullmatch(str(sha[0])):
            run["commit_shas"][name] = sha[0]
            run["shas_inferred"].append(name)


def _cached(home: Path | None, reads: _Reads, repo: str, row: dict, role: str, wanted: list,
            ctx: dict) -> tuple[dict, list[dict]]:
    """`_describe`, kept per run, attempt and question when `home` is given."""
    if home is None or row.get("status") != "completed":
        return _describe(reads, repo, row, role, wanted, ctx)
    ask = inc._hash(role, sorted(f"{f['project']}:{f['script']}" for f in wanted))
    path = Path(home) / "incidents" / "runs" / (
        f"{repo}-{int(row['id'])}-{int(row.get('run_attempt') or 1)}-{ask}.json")
    old = _sweep._read(path)
    if old.get("version") == CACHE_VERSION and (
            not old["unread"] or old["tries"] >= _sweep.DOWNLOAD_TRIES):
        for u in old["unread"]:
            reads.miss(u["part"], f"{u['why']} (tried {old['tries']} times)", u["run"])
        return old["run"], old["failures"]
    before = len(reads.unread)
    run, failures = _describe(reads, repo, row, role, wanted, ctx)
    mine = [u for u in reads.unread[before:] if u["run"] == str(row["id"])]
    _sweep._write(path, {"version": CACHE_VERSION, "run": run, "failures": failures,
                         "unread": mine, "tries": int(old.get("tries") or 0) + 1})
    return run, failures


# --- the window ---------------------------------------------------------------------------

def _changes(reads: _Reads, repo: str, base: str, head: str, run_id) -> dict:
    """The PRs merged between two commits of main, and the commits outside any PR.
    Follows main's own line, so a PR's inner commits are not listed as loose."""
    out = {"from": base, "to": head, "prs": [], "commits_without_pr": []}
    if base == head:
        return out
    part = f"changes of {repo} before run {run_id}"
    got = reads.api(part, f"repos/{reads.owner}/{repo}/compare/{base}...{head}",
                    "{status,total:.total_commits,commits:[.commits[]|{sha,"
                    "parents:[.parents[].sha],"
                    "at:.commit.committer.date,said:(.commit.message|split(\"\\n\")[0])}]}", run_id)
    if not isinstance(got, dict):
        return out
    commits = {c.get("sha"): c for c in _dicts(got.get("commits"))}
    if got.get("status") != "ahead" or got.get("total") != len(commits):
        reads.miss(part, f"{got.get('status')}, {len(commits)} of {got.get('total')} commits given",
                   run_id)
    at = head
    while at in commits:
        c = commits.pop(at)
        said = str(c.get("said") or "").strip()
        m = _sweep._MERGE_RE.match(said) or _sweep._SQUASH_RE.search(said)
        if m:
            out["prs"].append(int(m.group(1)))
        else:
            out["commits_without_pr"].append([at[:10], str(c.get("at")), said[:120]])
        at = (c.get("parents") or [""])[0]
    out["prs"].sort()
    return out


def _details(reads: _Reads, wanted: list[tuple[str, int]]) -> list[dict]:
    """Title, merge time and files of each PR."""
    def ask(chunk):
        body = " ".join(
            f'p{i}: repository(owner:"{reads.owner}",name:"{repo}"){{pullRequest(number:{n})'
            '{title mergedAt files(first:100){totalCount nodes{path}}}}'
            for i, (repo, n) in enumerate(chunk))
        data = reads.query(f"details of {len(chunk)} PRs", "{%s}" % body)
        out = []
        for i, (repo, n) in enumerate(chunk):
            pr = (data.get(f"p{i}") or {}).get("pullRequest") or {}
            row = {"repo": repo, "number": n, "title": str(pr.get("title") or ""),
                   "merged_at": str(pr.get("mergedAt") or ""), **_file_list(pr)}
            out.append(row)
        return out
    return [r for part in _each(
        reads, "details of PRs", ask,
        [wanted[i:i + PRS_A_CALL] for i in range(0, len(wanted), PRS_A_CALL)],
        lambda chunk: [{"repo": repo, "number": n, "files": []} for repo, n in chunk])
        for r in part]


def _file_list(pr: dict) -> dict:
    files = pr.get("files") or {}
    paths = [str(x.get("path")) for x in _dicts(files.get("nodes"))]
    return {"files": paths, **({"files_cut": True} if files.get("totalCount", 0) > len(paths)
                               else {})}


def _each(reads: _Reads, part: str, fn, items, otherwise) -> list:
    """`fn` of each item, `WORKERS` at once. An answer of an unexpected shape costs
    that item only: it is noted as unread and `otherwise(item)` takes its place."""
    def one(item):
        try:
            return fn(item)
        except Exception as exc:  # noqa: BLE001 - whatever GitHub sent
            run = item if isinstance(item, str) and item.isdigit() else ""
            reads.miss(part, f"an answer of an unexpected shape ({type(exc).__name__}: {exc})", run)
            return otherwise(item)
    items = list(items)
    if not items:
        return []
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(one, items))


# --- what may already be a repair -----------------------------------------------------------

def _known(reads: _Reads, since: str, now: str, failures: list[dict], mind: Path | None) -> dict:
    """Open PRs and issues of the organisation, PRs merged since, and Mind prompts
    that mention a failing check. `_diagnose` decides which of them match."""
    pr = ("... on PullRequest{number title bodyText createdAt mergedAt state authorAssociation "
          "author{__typename} repository{name} url files(first:30){totalCount nodes{path}}}")
    issue = ("... on Issue{number title bodyText createdAt state authorAssociation "
             "author{__typename} repository{name} url}")
    asks = {"open PRs": ("is:pr is:open", pr),
            "merged PRs": (f"is:pr merged:{since}..{now}", pr),
            "open issues": ("is:issue is:open", issue)}

    def ask(name):
        q, shape = asks[name]
        rows, after, page = [], "", {}
        for _ in range(PAGES):
            page = reads.query(name, f'{{search(query:"org:{reads.owner} {q} sort:updated-desc",'
                                     f'type:ISSUE,first:{SEARCHED}{after}){{issueCount '
                                     f'pageInfo{{hasNextPage endCursor}} nodes{{{shape}}}}}}}'
                               ).get("search") or {}
            rows += _dicts(page.get("nodes"))
            more = page.get("pageInfo") or {}
            if not more.get("hasNextPage"):
                break
            after = f',after:{json.dumps(str(more.get("endCursor")))}'
        else:
            reads.miss(name, f"{page.get('issueCount')} found, the newest {len(rows)} read")
        rows = [r for r in rows if inc._stamp(r.get("createdAt")) <= now]
        return [{"repo": str((r.get("repository") or {}).get("name")), "number": r.get("number"),
                 "title": str(r.get("title") or ""), "body": str(r.get("bodyText") or "")[:6000],
                 "opened_at": r.get("createdAt"), "url": str(r.get("url") or ""),
                 "merged_at": r.get("mergedAt") if inc._stamp(r.get("mergedAt")) <= now else None,
                 "state": str(r.get("state") or "").lower(),
                 "author_role": "bot" if (r.get("author") or {}).get("__typename") == "Bot"
                 else str(r.get("authorAssociation") or "").lower(), **_file_list(r)}
                for r in rows]

    opened, merged, issues = _each(reads, "possible repairs", ask, asks, lambda name: [])
    seen = {(r["repo"], r["number"]): r for r in merged + opened}
    return {"as_of": now, "pull_requests": list(seen.values()), "issues": issues,
            "tasks": _tasks(mind, failures, reads)}


def _tasks(mind: Path | None, failures: list[dict], reads: _Reads) -> list[dict]:
    names = {f["script"].split("::")[-1] for f in failures if f["script"]} | {
        str(n) for f in failures for n in f["seen_in_runs"]} | {
        f"check {f['check']}" for f in failures if f["project"] == "verify_install"}
    out = []
    if not mind or not Path(mind).is_dir():
        reads.miss("Mind tasks", "no PyAutoMind checkout")
        return out
    for path in sorted(p for d in ("active", "draft") for p in (Path(mind) / d).rglob("*.md")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if any(n in text for n in names):
            title = next((x.lstrip("# ") for x in text.splitlines() if x.startswith("#")),
                         path.stem)
            # A prompt has a date and no time: any repair filed that day is after the failure.
            day = re.search(r"^Issued:\s*(\d{4}-\d\d-\d\d)\s*$", text, re.M)
            out.append({"path": path.relative_to(mind).as_posix(), "title": title,
                        "opened_at": f"{day.group(1)}T23:59:59Z" if day else "",
                        "body": text[:20000], "state": path.relative_to(mind).parts[0]})
    return out


def _prove_fixes(reads: _Reads, runs: list[dict], records) -> None:
    """Set `contains_fixes` of each passing run to the recorded fixes whose merge
    commit is an ancestor of the commit it tested. An inferred commit proves nothing."""
    fixes = {inc._name(f): (str(f["repo"]).rsplit("/", 1)[-1], int(f["number"]))
             for r in records if inc.is_open(r) for f in r["fixes"] if f.get("merged_at")}
    if not fixes:
        return
    body = " ".join(f'f{i}: repository(owner:"{reads.owner}",name:"{repo}"){{pullRequest(number:'
                    f'{n}){{mergeCommit{{oid}}}}}}' for i, (repo, n) in enumerate(fixes.values())
                    if re.fullmatch(r"[\w.-]+", repo))
    data = reads.query("merge commits of the recorded fixes", "{%s}" % body)
    pairs = []
    for i, (name, (repo, _)) in enumerate(fixes.items()):
        merged = (data.get(f"f{i}") or {}).get("pullRequest") or {}
        oid = (merged.get("mergeCommit") or {}).get("oid")
        for run in runs:
            sha = run["commit_shas"].get(repo) if repo not in run["shas_inferred"] else None
            if oid and sha and run["conclusion"] == "success":
                pairs.append((name, repo, oid, sha, run))

    def prove(p):
        name, repo, oid, sha, run = p
        said = reads.api(f"whether run {run['run_id']} has {name}",
                         f"repos/{reads.owner}/{repo}/compare/{oid}...{sha}", "{status}")
        return bool(said) and said.get("status") in ("ahead", "identical")
    for p, yes in zip(pairs, _each(reads, "recorded fixes", prove, pairs, lambda p: False)):
        if yes:
            p[4]["contains_fixes"].append(p[0])


# --- gather -----------------------------------------------------------------------------------

def gather(doc: dict, now, cfg: dict, *, mind: Path | None = None, home: Path | None = None,
           records=(), hmap: dict | None = None, clock=time.monotonic) -> tuple[dict, dict]:
    """(evidence, known repairs) for one Heart document with `reasons_detail`.

    `now` is the time the evidence stands for: nothing later is used. `cfg` is
    `_sweep.config`'s; `records` the incident record, whose fixes are looked for."""
    now, doc = inc._stamp(now), inc._clean(doc if isinstance(doc, dict) else {})
    owner, _, heart = str((cfg or {}).get("repo") or "").partition("/")
    evidence = {**{k: doc[k] for k in HEART_KEYS if k in doc},
                "observed_at": doc.get("observed_at") or doc.get("ts"), "gathered_at": now,
                "heart_repo": heart, "runs": [], "failures": [], "windows": [],
                "pull_requests": [], "projects": {}, "unread": []}
    reads = _Reads(owner, clock)
    evidence["unread"] = reads.unread
    if not owner:
        reads.miss("GitHub", "no organisation is configured")
        return evidence, {}
    hmap = hmap if hmap is not None else _sweep.heart_map()
    evidence["projects"] = {**hmap["dirs"], **hmap["projects"]}
    cited, keys = {}, {}
    for r in _dicts(doc.get("reasons_detail")):
        if r.get("severity") != "red":
            continue
        m = re.fullmatch(r"https://(?:api\.github\.com/repos|github\.com)/([\w.-]+)/([\w.-]+)"
                         r"/actions/runs/(\d{1,20})(?:/.*)?", str(r.get("run_url") or ""))
        if m and m.group(1).lower() == owner.lower():
            cited.setdefault(m.group(3), m.group(2))
            keys.setdefault(m.group(3), str(r.get("key") or ""))
        elif r.get("run_url"):
            reads.miss(f"the run of {r.get('id')}", "its address is not in this organisation")
    for n in list(cited)[MAX_CITED:]:
        reads.miss(f"run {n}", f"Heart cites {len(cited)} runs, only {MAX_CITED} are read", n)
    ctx = {"map": hmap, "cfg": cfg, "keys": keys}

    def unread_run(n):
        return [{"run_id": int(n), "role": "failing", "repo": cited[n], "workflow": "",
                 "url": f"https://github.com/{owner}/{cited[n]}/actions/runs/{n}",
                 "conclusion": "", "created_at": "", "completed_at": "", "commit_shas": {},
                 "shas_inferred": [], "checks": {}, "contains_fixes": []}], [], None

    def cite(n):
        """Every attempt of a run Heart cites: described even when it cannot be read."""
        repo, base = cited[n], f"repos/{owner}/{cited[n]}/actions/runs/{n}"
        newest = reads.api(f"run {n}", base, RUN_FIELDS, n)
        if not isinstance(newest, dict) or not str(newest.get("id") or "").isdigit():
            return unread_run(n)
        last = int(newest.get("run_attempt") or 1)
        rows = [newest] + [r for a in range(last - 1, max(0, last - MAX_ATTEMPTS), -1)
                           if (r := reads.api(f"attempt {a} of run {n}", f"{base}/attempts/{a}",
                                              RUN_FIELDS, n))]
        rows = [r for r in rows[::-1] if inc._stamp(r.get("run_started_at")) <= now]
        if last > MAX_ATTEMPTS:
            reads.miss(f"run {n}", f"{last} attempts, the last {MAX_ATTEMPTS} read", n)
        runs, failures = [], []
        for r in rows:
            run, found = _cached(home, reads, repo, r, "failing", failures, ctx)
            runs.append(run)
            failures += found
        return runs, failures, newest

    first = _each(reads, "a run Heart cites", cite, list(cited)[:MAX_CITED], unread_run)
    first += [unread_run(n) for n in list(cited)[MAX_CITED:]]
    evidence["failures"] = [f for _, found, _ in first for f in found]

    def around(item):
        """The last pass before a cited run, and the runs of its workflow since."""
        runs, failures, newest = item
        red = next((r for r in runs if r["conclusion"] != "success"), None)
        if not newest or not red:
            return []
        n, repo = str(newest["id"]), red["repo"]
        base = (f"repos/{owner}/{repo}/actions/workflows/{int(newest['workflow_id'])}/runs"
                "?branch=main&per_page={}&created={}{}")
        # A fork's branch can be called main too.
        jq = (f'[.workflow_runs[]|select(.event!="pull_request" and .head_repository.full_name=='
              f'"{owner}/{repo}")|{RUN_FIELDS}]')
        start = inc._stamp(newest.get("created_at"))
        old = reads.api(f"the last pass before run {n}", base.format(
            10, urllib.parse.quote(f"<{start}"), "&status=success"), jq, n)
        new = reads.api(f"runs newer than {n}", base.format(
            MAX_NEWER, urllib.parse.quote(f"{start}..{now}"), ""), jq, n)
        out = []
        good = [r for r in _dicts(old) if inc._stamp(r.get("run_started_at")) < start
                and r.get("status") == "completed"]
        if good:
            run, _ = _cached(home, reads, repo, max(good, key=lambda r: r["run_started_at"]),
                             "last_passing", failures, ctx)
            out.append(run)
        elif old is not None:
            reads.miss(f"the last pass before run {n}", "GitHub lists none", n)
        since = sorted((r for r in _dicts(new) if str(r.get("id")) != n and r.get("status")
                        == "completed" and inc._stamp(r.get("updated_at")) <= now),
                       key=lambda r: r["run_started_at"])
        passed = [r for r in since if r.get("conclusion") == "success"][-1:]
        for r in since:  # each is evidence; only the newest pass is read for its checks
            if r in passed:
                out.append(_cached(home, reads, repo, r, "newer", failures, ctx)[0])
            else:
                out.append({"run_id": r["id"], "role": "newer", "repo": repo, "url": r["url"],
                            "workflow": str(r.get("name") or ""), "attempt": r.get("run_attempt"),
                            "created_at": r["run_started_at"], "completed_at": r["updated_at"],
                            "conclusion": str(r.get("conclusion") or ""), "checks": {},
                            "commit_shas": {}, "shas_inferred": [], "contains_fixes": []})
        return out

    pairs = []
    for (runs, _, _), others in zip(
            first, _each(reads, "the runs around a cited run", around, first, lambda item: [])):
        evidence["runs"] += [r for r in runs + others if r not in evidence["runs"]]
        red = next((r for r in runs if r["conclusion"] != "success"), None)
        good = next((r for r in others if r["role"] == "last_passing"), None)
        if red and good:
            pairs.append((red, good))
    spans = [(red, good, repo) for red, good in pairs
             for repo in sorted(red["commit_shas"].keys() & good["commit_shas"].keys())
             if re.fullmatch(r"[\w.-]+", repo)]
    for red, good in pairs:
        for repo in sorted(red["commit_shas"].keys() ^ good["commit_shas"].keys()):
            reads.miss(f"changes of {repo} before run {red['run_id']}",
                       "its commit is known for one of the two runs only", red["run_id"])
    changed = _each(reads, "changes of a repository", lambda s: _changes(
        reads, s[2], s[1]["commit_shas"][s[2]], s[0]["commit_shas"][s[2]], s[0]["run_id"]), spans,
        # Kept as a commit without a PR, so that no PR of this repository is singled out.
        lambda s: {"prs": [], "commits_without_pr": [["", "", "not read"]]})
    for red, good in pairs:
        evidence["windows"].append({
            "failing_run": red["run_id"], "last_passing_run": good["run_id"],
            "repos": {s[2]: c for s, c in zip(spans, changed) if s[0] is red}})
    prs = sorted({(s[2], n) for s, c in zip(spans, changed) for n in c["prs"]})
    evidence["pull_requests"] = _details(reads, prs)
    _prove_fixes(reads, evidence["runs"], records)
    starts = [inc._stamp(r["created_at"]) for r in evidence["runs"] if r["role"] == "failing"]
    since = min(filter(None, starts), default=now)
    known = _known(reads, since, now, evidence["failures"], mind)
    evidence["calls"] = reads.calls
    return inc._clean(evidence), inc._clean(known)


def live_reading() -> tuple[dict | None, str]:
    """(Heart's published verdict, "") or (None, why). It is `board.json`, beside the
    `state.json` that `_green` reads, which does not say which failure it means."""
    import _green
    url, why = _green._hf().feed_url()
    if not url:
        return None, why
    try:
        with urllib.request.urlopen(url.rsplit("/", 1)[0] + "/board.json", timeout=CALL_S) as r:
            doc = json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"board.json: {type(exc).__name__}"
    if not isinstance(doc, dict) or not isinstance(doc.get("reasons_detail"), list):
        return None, "board.json has no `reasons_detail`"
    return doc, ""


def now_evidence(doc: dict, mind: Path, records) -> tuple[dict, dict]:
    """`gather` for a document read just now, with the Brain's own configuration."""
    policy = Path(__file__).resolve().parents[3] / "config" / "policy.yaml"
    now = _dt.datetime.now(_dt.timezone.utc)
    return gather(doc, now, _sweep.config(policy), mind=mind, records=records)
