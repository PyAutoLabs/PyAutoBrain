"""Collect the evidence `_diagnose.diagnose` reads (heart-recovery phase 4).

The only half that starts a process: read-only `gh` calls, all through
`_sweep.run_gh` (the human's own login), plus a read of the Mind checkout's
prompts. It never dispatches, re-runs or posts, and writes nothing. What it
downloads is parsed in memory as JSON or text and never run.

BOUNDS. At most `MAX_CALLS` calls, `WORKERS` at once, none started after `DEADLINE_S`;
one call can last `CALL_S`. A part that fails, times out, is refused, is too large or
falls outside a bound is a row of `unread` with its reason. Nothing raises, and an
unread part is never filled in by a guess.
"""

from __future__ import annotations

import concurrent.futures
import datetime as _dt
import io
import json
import re
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import _incidents as inc
import _sweep
from _diagnose import _FRAME, _map, _rows

MAX_CALLS, DEADLINE_S, CALL_S, WORKERS = 240, 300, 90, 8
#: Runs Heart cites, attempts of one, newer runs listed, job logs read in one.
MAX_CITED, MAX_ATTEMPTS, MAX_NEWER, MAX_LOGS = 4, 3, 30, 3
#: Pages of 100 jobs or artifacts, PRs in one query, search results and their pages.
MAX_PAGES, PRS_A_CALL, SEARCHED, PAGES = 10, 25, 50, 6
#: The largest artifact, and the largest file in one or job log, that is read.
MAX_ZIP, MAX_TEXT = 20_000_000, 40_000_000
TAIL_LINES, TAIL_CHARS, ERROR_CHARS = 30, 300, 1000
CLONE_S = 900
#: What a reading needs of Heart's document; its board data is left out.
HEART_KEYS = ("ts", "verdict", "stale", "vantage", "profile", "reasons_detail", "unobserved",
              "pending")
STAGE = ("release-stage-report", "stage_report.json")
VERIFY = ("verify-install-release", "verify_install.json")
REPORT = (_sweep.REPORT_ARTIFACT, _sweep.REPORT_FILE)
SHAS = (_sweep.SHAS_ARTIFACT, _sweep.SHAS_FILE)
TIMINGS = "test-results/smoke_timings.json"
RUN_FIELDS = ("{id,name,workflow_id,status,conclusion,run_attempt,created_at,run_started_at,"
              "updated_at,head_sha,head_branch,url:.html_url,"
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

    def _gh(self, part: str, argv: list[str], run) -> tuple[int, str]:
        """(exit code, output) of one `gh api`."""
        if not self._may(part, run):
            return -1, ""
        try:
            code, out, err = _sweep._call(["gh", "api", *argv], timeout=CALL_S)
        except Exception as exc:  # noqa: BLE001 - e.g. a log that is not text
            code, out, err = 1, "", f"unreadable answer ({type(exc).__name__})"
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
        """A job log. `gh` refuses its colour codes unless told; `_clean` removes them."""
        code, out = self._gh(part, [path, "--allow-escape-sequences"], run)
        if code == 0 and len(out) > MAX_TEXT:
            return self.miss(part, f"over {MAX_TEXT} characters", run)
        return inc._clean(out) if code == 0 else None

    def pages(self, part: str, path: str, key: str, fields: str, run) -> list[dict]:
        """Every row of a paged list. Fewer than GitHub counts is noted."""
        rows, total = [], None
        for page in range(1, MAX_PAGES + 1):
            got = self.api(part, f"{path}?per_page=100&page={page}",
                           f"{{total:.total_count,rows:[.{key}[]|{fields}]}}", run)
            if got is None:
                return rows
            new = _rows(got.get("rows"))
            rows, total = rows + new, got.get("total")
            if not new or isinstance(total, int) and len(rows) >= total:
                break
        if total != len(rows):
            self.miss(part, f"{len(rows)} of {total or 'an unknown number'} listed", run)
        return rows

    def query(self, part: str, body: str) -> dict:
        """A GraphQL read. One missing item leaves the others usable."""
        _, out = self._gh(part, ["graphql", "-f", f"query={body}"], "")
        try:
            return json.loads(out)["data"] or {}
        except (ValueError, KeyError, TypeError):
            return {}

    def artifact(self, repo: str, run_id: str, row: dict, file: str) -> dict | None:
        """One JSON file of an artifact, read in memory: nothing is unpacked to disk."""
        part = f"{row['name']} of run {run_id}"
        if int(row.get("size_in_bytes") or 0) > MAX_ZIP:
            return self.miss(part, f"the archive is over {MAX_ZIP} bytes", run_id)
        if not self._may(part, run_id):
            return None
        try:
            res = _sweep.run_gh(["gh", "api", f"repos/{self.owner}/{repo}/actions/artifacts/"
                                 f"{int(row['id'])}/zip"], CALL_S, text=False)
            if res.returncode:
                raise ValueError(bytes(res.stderr or b"").decode("utf-8", "replace")
                                 or f"exit {res.returncode}")
            with zipfile.ZipFile(io.BytesIO(res.stdout)) as z:
                names = z.namelist()
                if len(set(names)) < len(names):
                    raise ValueError("two files in the archive have one name")
                if any(x.startswith(("/", "\\")) or ".." in re.split(r"[/\\]", x)
                       for x in names):
                    raise ValueError("a name in the archive leaves its folder")
                with z.open(file) as f:  # what the archive says of its size is not trusted
                    data = f.read(MAX_TEXT + 1)
            if len(data) > MAX_TEXT:
                raise ValueError(f"{file} is over {MAX_TEXT} bytes")
            data = json.loads(data)
            return data if isinstance(data, dict) else self.miss(part, "not an object", run_id)
        except Exception as exc:  # noqa: BLE001 - a broken or hostile archive
            return self.miss(part, f"could not be read ({exc or type(exc).__name__})", run_id)


# --- parsers: text from artifacts and logs, as data ------------------------------------

def _tidy(text: str, cut: int = TAIL_CHARS) -> str:
    """One output line without the runner's own directories."""
    text = re.sub(r"(?<![\w.])/[^\s\"']*/(?=site-packages/|python3\.\d+/)", "", text)
    text = re.sub(r"/home/runner/work/[^/\s]+/[^/\s]+/(?:workspace/)?", "", text)
    return text.rstrip()[:cut]


def _tail(text: str, cut: int = TAIL_CHARS) -> list[str]:
    return [_tidy(x, cut) for x in text.splitlines() if x.strip()][-TAIL_LINES:]


def _verdict_line(lines: list[str]) -> int | None:
    """Where a traceback names its exception: the first line after its last frame
    that is not indented, whatever the exception is called."""
    last = max((i for i, x in enumerate(lines) if _FRAME.search(x)), default=None)
    return None if last is None else next(
        (i for i in range(last + 1, len(lines))
         if re.match(r"(?:[a-z_]\w*\.)*[A-Z]\w*\s*(?::|$)", lines[i])), None)


def last_error(lines: list[str], otherwise: str = "") -> str:
    """The `Type: message` that ends a traceback. A message that starts on the next
    line, as numpy's do, is joined."""
    lines = [re.sub(r"^E\s+", "", x) for x in lines]
    at = _verdict_line(lines)
    if at is None:
        named = [i for i, x in enumerate(lines)
                 if (m := inc._EXCEPTION.match(x)) and not m.group(1).endswith("Warning")]
        at = named[-1] if named else None
    if at is None:
        return _tidy(_sweep._first_line(otherwise), ERROR_CHARS)
    name, _, said = lines[at].partition(":")
    return lines[at].strip() if said.strip() else (
        f"{name.strip()}: " + "; ".join(x.strip() for x in lines[at + 1:at + 3])).rstrip(": ")


def _failure(run_id: str, project, script: str, error: str, tail=(), **more) -> dict:
    return {"project": str(project), "script": script, "status": "failed", "error": error,
            "traceback_tail": list(tail), "seen_in_runs": [run_id], **more}


def report_failures(report: dict, run_id: str) -> list[dict]:
    """The failing scripts of a workspace-validation report."""
    out = []
    for f in _rows(report.get("failures")):
        trace, status = str(f.get("traceback") or ""), str(f.get("status") or "failed")
        out.append(_failure(
            run_id, f.get("project") or "", _sweep._script_name(
                str(f.get("file") or ""), str(f.get("directory") or "").strip("/")),
            last_error([] if status == "timeout" else _tail(trace, ERROR_CHARS),
                       str(f.get("error_message") or "")), _tail(trace), status=status))
    return out


def verify_checks(block: dict) -> dict[str, str]:
    """`verify_install:<index>:<letter>` to its result, in `_incidents`' names. A
    letter with several rows has its worst, and a word not known here says nothing."""
    out: dict[str, str] = {}
    words = {"PASS": "passed", "SKIP": "skipped", "FAIL": "failed"}
    for c in _rows(block.get("checks")):
        name = ":".join(x for x in ("verify_install", str(block.get("index") or ""),
                                    str(c.get("check") or "?")) if x)
        said = words.get(str(c.get("status")).upper())
        if said and not inc._failed(out.get(name, "")) and (name not in out or said != "skipped"):
            out[name] = said
    return out


def verify_packages(block: dict) -> dict[str, str]:
    """The packages check F installed."""
    for c in _rows(block.get("checks")):
        gate = _map(c.get("colab_gate"))
        rows = _map(_map(gate.get("verify")).get("packages")) or _map(
            _map(gate.get("seed")).get("closure"))
        if rows:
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
    heads = [i for i, x in enumerate(lines) if re.match(r"_{3,} .* _{3,}$|={3,} .* ={3,}$", x)]
    for line in lines:
        m = re.match(r"(?:FAILED|ERROR) ([\w./-]+\.py::\S+)(?: - (.*))?$", line)
        if not m:
            continue
        name = m.group(1).rsplit("::", 1)[-1]
        at = next((k for k, i in enumerate(heads) if name in lines[i]), None)
        tail = [] if at is None else _tail("\n".join(
            lines[heads[at] + 1:heads[at + 1] if at + 1 < len(heads) else None]))
        out.append(_failure(run_id, project, m.group(1), last_error(tail, m.group(2) or ""), tail))
    return out


# --- one run ----------------------------------------------------------------------------

def _run(repo: str, row: dict, role: str) -> dict:
    """One attempt from the API as evidence, before its artifacts are read."""
    done = row.get("status") == "completed"
    return {"run_id": int(row["id"]), "role": role, "repo": repo,
            "workflow": str(row.get("name") or ""), "url": str(row.get("url") or ""),
            "attempt": int(row.get("run_attempt") or 1),
            "conclusion": str(row.get("conclusion") or ""),
            # A re-run keeps the run's `created_at`; its own start is this.
            "created_at": str(row.get("run_started_at") or row.get("created_at") or ""),
            "completed_at": str(row.get("updated_at") or "") if done else "",
            "wheel_version": "", "shas_inferred": [], "environment": {}, "checks": {},
            "commit_shas": {repo: row["head_sha"]} if row.get("head_sha") else {},
            "contains_fixes": []}


def _describe(reads: _Reads, repo: str, row: dict, role: str, wanted: list[dict], ctx: dict
              ) -> tuple[dict, list[dict]]:
    """(the run as evidence, its failures). `row` is one attempt from the API.
    `wanted`: failures whose result in this run is asked for."""
    out, run_id = _run(repo, row, role), str(row["id"])
    if not out["completed_at"]:
        return out, []
    path = f"repos/{reads.owner}/{repo}/actions/runs/{run_id}"
    red, failures = out["conclusion"] != "success", []
    # Artifacts belong to the run, not to an attempt: only one made in this attempt,
    # under a name used once in it, is its own.
    listed: dict[str, list] = {}
    for a in reads.pages(f"artifacts of run {run_id}", f"{path}/artifacts", "artifacts",
                         "{id,name,expired,created_at,size_in_bytes}", run_id):
        listed.setdefault(str(a.get("name")), []).append(a)

    def fetch(which):
        """An artifact's file, {} if the run made none. One that is not used is noted."""
        rows = listed.get(which[0], [])
        mine = [a for a in rows if inc._stamp(out["created_at"]) <= inc._stamp(
            a.get("created_at")) <= inc._stamp(out["completed_at"])]
        if len(mine) == 1 and not mine[0].get("expired"):
            return reads.artifact(repo, run_id, mine[0], which[1]) or {}
        if rows:
            reads.miss(f"{which[0]} of run {run_id}", "it belongs to another attempt" if not mine
                       else "several have this name" if len(mine) > 1
                       else "GitHub has deleted it", run_id)
        return {}

    versions = sorted(n for n in listed if re.fullmatch(r"smoke-timings-[\d.]+", n))
    stage, shas = fetch(STAGE), fetch(SHAS)
    report = fetch(REPORT) if red else {}
    verify = fetch(VERIFY) or _map(stage.get("verify_install"))
    out["commit_shas"].update({str(k): str(v) for x in (stage, shas) for k, v in _map(
        x.get("commit_shas")).items() if _SHA.fullmatch(str(v))})
    out["wheel_version"] = str(stage.get("version") or verify.get("version") or "")
    out["checks"] = verify_checks(verify)
    failures += report_failures(report, run_id)
    bad = [c for c in _rows(verify.get("checks")) if str(c.get("status")).upper() == "FAIL"]
    ran = {f["project"] for f in failures + wanted if f["script"]}

    if "swept" in shas:  # a smoke run that found nothing to test names the one that did
        out["swept"] = "" if shas["swept"] else str(shas.get("full_sweep_run_id") or "unknown")
    jobs = reads.pages(f"jobs of run {run_id}", f"{path}/attempts/{out['attempt']}/jobs", "jobs",
                       "{id,name,conclusion,failed:[.steps[]?|"
                       "select(.conclusion==\"failure\").name]}", run_id)
    failed = [j for j in jobs if j.get("conclusion") not in ("success", "skipped", None)]
    shards = list(dict.fromkeys((f["project"], *f["script"].split("/")[:2])
                                for f in failures + wanted
                                if f["script"].count("/") > 1 and "::" not in f["script"]))
    # For a unit test only the packages are wanted: a pytest log names no test that
    # passed, and its line of dots does not say which tests they were.
    picked = {f.get("job") for f in wanted} - {None}

    def reads_log(j):
        """The jobs that ran a failing check, else those that failed."""
        parts = re.split(r"[^\w-]+", str(j.get("name")))
        return (any(p in parts and d in parts for p, _, d in shards) or j.get("name") in picked
                or ("verify_install" in str(j.get("name")) and (bad or any(
                    f["project"] == "verify_install" for f in wanted))))

    chosen = [j for j in jobs if reads_log(j)] or (failed if red else jobs[:1])
    logs = {}
    if red and not failures and len(chosen) > MAX_LOGS:
        reads.miss(f"logs of run {run_id}", f"{len(chosen)} failed jobs, {MAX_LOGS} read", run_id)
    for j in chosen[:MAX_LOGS]:
        text = reads.text(f"log of job {j.get('name')} in run {run_id}",
                          f"repos/{reads.owner}/{repo}/actions/jobs/{j.get('id')}/logs", run_id)
        if text is None:
            continue
        name = str(j.get("name"))
        log = logs[name] = read_log(text)
        out["commit_shas"] = {**log["commit_shas"], **out["commit_shas"]}
        if len(log["environment"]) > len(out["environment"]):
            out["environment"], out["environment_from"] = log["environment"], f"log of job {name}"
    if verify_packages(verify) and (bad or not out["environment"] or any(
            f["project"] == "verify_install" for f in wanted)):
        out["environment"] = verify_packages(verify)
        out["environment_from"] = "the package list of install check F"

    if red and not failures and not bad:
        for name, log in logs.items():
            failures += [{**f, "job": name} for f in pytest_failures(log["lines"], repo, run_id)]
    if red and not failures:  # a workspace's own smoke run: a report per Python version
        for name in versions:
            data = fetch((name, f"test-results/{repo}__scripts__script.json"))
            failures += report_failures({"failures": [
                {"project": data.get("project") or repo, "directory": "scripts", **r}
                for r in _rows(data.get("results"))
                if r.get("status") not in ("passed", "skipped")]}, run_id)
    for c in bad:
        tail = next((_after_verdict(log["lines"]) for n, log in logs.items()
                     if "verify_install" in n), [])
        detail = _tidy(str(c.get("detail") or ""))
        ran_it = "rc=" in detail  # it gives an exit code only, so the log has the error
        failures.append(_failure(
            run_id, "verify_install", "", last_error(tail, detail) if ran_it else detail,
            tail if ran_it else [detail], check=str(c.get("check"))))
    if red and not failures and failed:
        steps = [f"{j.get('name')} at step {(j.get('failed') or ['unknown'])[0]}" for j in failed]
        more = f" and {len(steps) - 3} more jobs" if len(steps) > 3 else ""
        failures.append(_failure(run_id, repo, "", _tidy("failed: " + "; ".join(steps[:3]) + more),
                                 check=ctx["keys"].get(run_id, "")))
    for f in failures:
        if f["script"]:
            out["checks"][inc._check(f"{f['project']}:{f['script']}")] = f["status"]

    if red and not failures:
        reads.miss(f"failures of run {run_id}", "nothing that was read says what failed", run_id)

    # What this run says of the failures of other runs. Of several Python versions the
    # worst counts, and one that could not be read leaves the result blank.
    for project, kind, folder in shards if not red else ():
        shard = f"smoke-timings-{kind}-{project}-{folder}"
        said = [{str(e.get("entry")): str(e.get("status")) for e in _rows(
            fetch((name, TIMINGS)).get("entries"))} for name in
            ([shard] if shard in listed else versions)]
        for f in wanted:
            if f["project"] == project and f["script"].startswith(f"{kind}/{folder}/"):
                each = [s.get(f["script"], "absent") if s else "" for s in said]
                worst = next((x for x in each if inc._failed(x)), None) or next(
                    (x for x in sorted(each) if x not in inc.PASSED), "passed" if each else "")
                if worst:
                    out["checks"][inc._check(f"{project}:{f['script']}")] = worst
    _infer_shas(reads, out, ran, ctx)
    return out, failures


def _after_verdict(lines: list[str]) -> list[str]:
    """The last traceback after the install check's own summary."""
    at = max((i for i, x in enumerate(lines) if x.startswith("Overall: FAIL")), default=None)
    rest = lines[at + 1:] if at is not None else []
    start = max((i for i, x in enumerate(rest) if x.lstrip().startswith("Traceback (most")),
                default=len(rest))
    end = _verdict_line(rest[start:])
    return _tail("\n".join(rest[start:None if end is None else start + end + 1]))


def _infer_shas(reads: _Reads, run: dict, projects: set, ctx: dict) -> None:
    """The commits of the repositories the run used and does not name, taken from main:
    for a pass as it was when the run started, for a failure `CLONE_S` later. The
    jobs clone somewhere between the two, so the window can hold a PR too many and
    not one too few. Marked as inferred: they never prove anything."""
    hmap, repo = ctx["map"], run["repo"]
    own = {v: k for k, v in {**hmap["dirs"], **hmap["projects"]}.items()}
    used = {hmap["projects"].get(p) or hmap["dirs"].get(p) for p in projects} - {None}
    used |= {x for p in projects for x in hmap["chains"].get(p, ())}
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
    # Every commit was read, and the map knows what the run used.
    run["commits_complete"] = bool(used) and used <= run["commit_shas"].keys() and not (
        run["shas_inferred"] or [u for u in reads.unread if u["run"] == str(run["run_id"])])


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
    commits = {c.get("sha"): c for c in _rows(got.get("commits"))}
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
            '{title mergedAt files(first:100){totalCount nodes{path changeType}}}}'
            for i, (repo, n) in enumerate(chunk))
        data = reads.query(f"details of {len(chunk)} PRs", "{%s}" % body)
        out = []
        for i, (repo, n) in enumerate(chunk):
            pr = (data.get(f"p{i}") or {}).get("pullRequest") or {}
            out.append({"repo": repo, "number": n, "title": str(pr.get("title") or ""),
                        "merged_at": str(pr.get("mergedAt") or ""), **_file_list(pr)})
        return out
    return [r for part in _each(
        reads, "details of PRs", ask,
        [wanted[i:i + PRS_A_CALL] for i in range(0, len(wanted), PRS_A_CALL)],
        lambda chunk: [])
        for r in part]


def _file_list(pr: dict) -> dict:
    rows, total = _rows(_map(pr.get("files")).get("nodes")), _map(pr.get("files")).get("totalCount")
    return {"files": [str(x.get("path")) for x in rows], "files_cut": total != len(rows),
            "added": [str(x.get("path")) for x in rows if x.get("changeType") == "ADDED"]}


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
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(one, items))


# --- what may already be a repair -----------------------------------------------------------

def _known(reads: _Reads, since: str, now: str, failures: list[dict], mind: Path | None) -> dict:
    """Open PRs and issues of the organisation, PRs merged since, and Mind prompts
    that mention a failing check. `_diagnose` decides which of them match."""
    common = ("{__typename number title bodyText createdAt state authorAssociation url "
              "author{__typename} repository{name}")
    shape = (f"... on Issue{common}}} ... on PullRequest{common} mergedAt "
             "mergeCommit{oid} "
             "files(first:30){totalCount nodes{path}}}")

    def ask(name):
        what = {"open PRs and issues": "is:open", "merged PRs": f"is:pr merged:{since}..{now}"}
        rows, after, page = [], "", {}
        for _ in range(PAGES):
            page = reads.query(name, f'{{search(query:"org:{reads.owner} {what[name]} '
                                     f'sort:updated-desc",type:ISSUE,first:{SEARCHED}{after})'
                                     f'{{issueCount pageInfo{{hasNextPage endCursor}} '
                                     f'nodes{{{shape}}}}}}}').get("search") or {}
            rows += _rows(page.get("nodes"))
            more = _map(page.get("pageInfo"))
            if not more.get("hasNextPage"):
                break
            after = f',after:{json.dumps(str(more.get("endCursor")))}'
        else:
            reads.miss(name, f"{page.get('issueCount')} found, the newest {len(rows)} read")
        return rows
    found = {str(r.get("url")): r for part in _each(
        reads, "possible repairs", ask, ("open PRs and issues", "merged PRs"), lambda name: [])
        for r in part if inc._stamp(r.get("createdAt")) <= now}
    out = {"as_of": now, "pull_requests": [], "issues": [], "tasks": _tasks(mind, failures, reads)}
    for r in found.values():
        out["issues" if r.get("__typename") == "Issue" else "pull_requests"].append({
            "repo": str(_map(r.get("repository")).get("name")), "number": r.get("number"),
            "title": str(r.get("title") or ""), "body": str(r.get("bodyText") or "")[:6000],
            "opened_at": r.get("createdAt"), "url": str(r.get("url") or ""),
            "merged_at": r.get("mergedAt") if inc._stamp(r.get("mergedAt")) <= now else None,
            "merge_commit": str(_map(r.get("mergeCommit")).get("oid") or ""),
            "state": str(r.get("state") or "").lower(),
            "author_role": "bot" if _map(r.get("author")).get("__typename") == "Bot"
            else str(r.get("authorAssociation") or "").lower(), **_file_list(r)})
    return out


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
            # A prompt has a date and no time: any repair filed that day is after the failure.
            # `Filed:` counts in a person's prompt only. A generated one names the script for
            # its own reason, such as a slow test, and repairs nothing.
            dated = "Issued" if re.search(r"^Source-key:", text, re.M) else "Issued|Filed"
            day = re.search(rf"^(?:{dated}):\s*(\d{{4}}-\d\d-\d\d)\s*$", text, re.M)
            out.append({"path": path.relative_to(mind).as_posix(), "title": text.partition("\n")[0],
                        "opened_at": f"{day.group(1)}T23:59:59Z" if day else "",
                        "body": text[:20000], "state": path.relative_to(mind).parts[0]})
    return out


def _prove_fixes(reads: _Reads, runs: list[dict], records) -> None:
    """Set `contains_fixes` of each run that passed or failed to the recorded fixes
    whose merge commit is an ancestor of the commit it tested. An inferred commit proves nothing.

    Contained is not in effect: a fix that was reverted is still an ancestor. A merged
    PR that says `Reverts <repo>#<number>`, as GitHub's button writes, is looked for
    and stops the claim; a revert in other words, or by a plain commit, is not seen."""
    fixes = {inc._name(f): (str(f["repo"]).rsplit("/", 1)[-1], int(f["number"]))
             for r in records if inc.is_open(r) for f in r["fixes"] if f.get("merged_at")}
    if not fixes:
        return
    body = " ".join(f'f{i}: repository(owner:"{reads.owner}",name:"{repo}"){{pullRequest(number:'
                    f'{n}){{mergeCommit{{oid}}}}}} r{i}: search(type:ISSUE,first:10,query:"repo:'
                    f'{reads.owner}/{repo} is:pr is:merged in:body Reverts {n}")'
                    '{issueCount nodes{... on PullRequest{bodyText}}}'
                    for i, (repo, n) in enumerate(fixes.values())
                    if re.fullmatch(r"[\w.-]+", repo))
    data = reads.query("merge commits of the recorded fixes", "{%s}" % body)
    sound = {}
    for i, (name, (repo, n)) in enumerate(fixes.items()):
        undone = rf"(?i)\breverts (?:{re.escape(reads.owner)}/{re.escape(repo)})?#{n}\b"
        found = _map(data.get(f"r{i}"))
        rows = _rows(found.get("nodes"))
        oid = _map(_map(_map(data.get(f"f{i}")).get("pullRequest")).get("mergeCommit")).get("oid")
        if not oid or found.get("nodes") is None or found.get("issueCount") != len(rows):
            reads.miss(f"whether any run has {name}",
                       "its merge commit, or the search for a revert, was not answered in full")
        elif any(re.search(undone, str(x.get("bodyText"))) for x in rows):
            reads.miss(f"whether any run has {name}", "a later PR says it reverts it")
        else:
            sound[name] = (repo, oid)

    def prove(run):
        for name, (repo, oid) in sound.items():
            sha = run["commit_shas"].get(repo) if repo not in run["shas_inferred"] else None
            said = sha and reads.api(
                f"whether run {run['run_id']} has {name}",
                f"repos/{reads.owner}/{repo}/compare/{oid}...{sha}", "{status}")
            if said and said.get("status") in ("ahead", "identical"):
                run["contains_fixes"].append(name)
    # A failed run closes nothing, so what is not known of one is no gap in the evidence,
    # and it is compared last: the calls left go to the passing runs first.
    for outcome in ("success", "failure"):
        before = list(reads.unread)
        _each(reads, "recorded fixes", prove, [r for r in runs if r["conclusion"] == outcome],
              lambda run: None)
        if outcome == "failure":
            reads.unread[:] = before


# --- gather -----------------------------------------------------------------------------------

def gather(doc: dict, now, cfg: dict, *, mind: Path | None = None, records=(),
           hmap: dict | None = None, clock=time.monotonic) -> tuple[dict, dict]:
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
    for r in [x for x in _rows(doc.get("reasons_detail")) if x.get("severity") == "red"]:
        m = re.fullmatch(r"https://(?:api\.github\.com/repos|github\.com)/([\w.-]+)/([\w.-]+)"
                         r"/actions/runs/(\d{1,20})(?:/.*)?", str(r.get("run_url") or ""))
        if m and m.group(1).lower() == owner.lower():
            cited.setdefault(m.group(3), m.group(2))
            keys.setdefault(m.group(3), str(r.get("key") or ""))
        elif r.get("run_url"):
            reads.miss(f"the run of {r.get('id')}", "its address is not in this organisation")
    ctx = {"map": hmap, "cfg": cfg, "keys": keys}

    def unread_run(n):
        return [_run(cited[n], {"id": n, "url": f"https://github.com/{owner}/{cited[n]}/actions/"
                                f"runs/{n}"}, "failing")], [], None

    def cite(n):
        """Every attempt of a run Heart cites: described even when it cannot be read."""
        if list(cited).index(n) >= MAX_CITED:
            reads.miss(f"run {n}", f"Heart cites {len(cited)} runs, only {MAX_CITED} are read", n)
            return unread_run(n)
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
            run, found = _describe(reads, repo, r, "failing", failures, ctx)
            runs.append(run)
            failures += found
        return runs, failures, newest

    first = _each(reads, "a run Heart cites", cite, cited, unread_run)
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
        # Newest first, so what a limit leaves out is the oldest.
        old = reads.api(f"the last pass before run {n}", base.format(
            10, urllib.parse.quote(f"<{start}"), "&status=success"), jq, n)
        new = reads.api(f"runs newer than {n}", base.format(
            MAX_NEWER, urllib.parse.quote(f"{start}..{now}"), ""), jq, n)
        if len(_rows(new)) >= MAX_NEWER:
            reads.miss(f"runs newer than {n}", f"only the newest {MAX_NEWER} were asked for")

        def passing(r, role):
            """The pass `r`, or the full one it relied on if it tested nothing itself."""
            for _ in range(2):
                run = _describe(reads, repo, r, role, failures, ctx)[0]
                if not (full := run.get("swept")):
                    return run
                r = full.isdigit() and reads.api(
                    f"run {full}", f"repos/{owner}/{repo}/actions/runs/{full}", RUN_FIELDS, n)
                if not r or r.get("conclusion") != "success" or r.get("head_branch") != "main" \
                        or role == "newer" and inc._stamp(r.get("run_started_at")) <= start:
                    break
            reads.miss(f"a pass {'after' if role == 'newer' else 'before'} run {n}",
                       "the one found tested nothing, and no full run it relied on was found", n)
            return None

        good = [r for r in _rows(old) if inc._stamp(r.get("run_started_at")) < start
                and r.get("status") == "completed"]
        if old is not None and not good:
            reads.miss(f"the last pass before run {n}", "GitHub lists none", n)
        last = good and passing(max(good, key=lambda r: r["run_started_at"]), "last_passing")
        since = sorted((r for r in _rows(new) if str(r.get("id")) != n and r.get("status")
                        == "completed" and inc._stamp(r.get("updated_at")) <= now),
                       key=lambda r: r["run_started_at"])
        green = [r for r in since if r.get("conclusion") == "success"]
        latest = green and passing(green[-1], "newer")
        if latest:  # a pass after the last full one tested nothing: it is no evidence
            green = [r for r in green if r["run_started_at"] < latest["created_at"]]
        out = [x for x in (last, latest) if x and str(x["run_id"]) != n]
        return sorted(out + [{**_run(repo, r, "newer"), "commit_shas": {}} for r in since
                             if r["id"] not in [x["run_id"] for x in out] and (
                                 r.get("conclusion") != "success" or latest and r in green)],
                      key=lambda r: r["created_at"])

    pairs = []
    for (runs, _, _), others in zip(
            first, _each(reads, "the runs around a cited run", around, first, lambda item: [])):
        evidence["runs"] += [r for r in runs + others if r not in evidence["runs"]]
        good = [r for r in others if r["role"] == "last_passing"]  # so one attempt failed
        pairs += [(next(r for r in runs if r["conclusion"] != "success"), r) for r in good]
    spans = []
    for red, good in pairs:
        a, b = red["commit_shas"], good["commit_shas"]
        spans += [(red, good, x) for x in sorted(a.keys() & b.keys())
                  if re.fullmatch(r"[\w.-]+", x)]
        for repo in sorted(a.keys() ^ b.keys()):
            reads.miss(f"changes of {repo} before run {red['run_id']}",
                       "its commit is known for one of the two runs only", red["run_id"])
    changed = _each(reads, "changes of a repository", lambda s: _changes(
        reads, s[2], s[1]["commit_shas"][s[2]], s[0]["commit_shas"][s[2]], s[0]["run_id"]), spans,
        # Kept as a commit without a PR, so that no PR of this repository is singled out.
        lambda s: {"prs": [], "commits_without_pr": [["", "", "not read"]]})
    evidence["windows"] = [{
        "failing_run": red["run_id"], "last_passing_run": good["run_id"],
        "repos": {s[2]: c for s, c in zip(spans, changed) if s[0] is red}} for red, good in pairs]
    evidence["pull_requests"] = _details(
        reads, sorted({(s[2], n) for s, c in zip(spans, changed) for n in c["prs"]}))
    _prove_fixes(reads, evidence["runs"], records)
    since = min((x for r in evidence["runs"] if r["role"] == "failing"
                 and (x := inc._stamp(r["created_at"]))), default=now)
    known = _known(reads, since, now, evidence["failures"], mind)
    evidence["calls"] = reads.calls
    return inc._clean(evidence), inc._clean(known)


def published() -> tuple[dict, str]:
    """(Heart's published verdict, why it could not be read). It is `board.json`,
    beside the `state.json` that `_green` reads, which does not say which failure
    it means."""
    import _green
    url, why = _green._hf().feed_url()
    if not url:
        return {}, why
    try:
        with urllib.request.urlopen(url.rsplit("/", 1)[0] + "/board.json", timeout=CALL_S) as r:
            doc = json.loads(r.read().decode("utf-8"))
        if not isinstance(doc["reasons_detail"], list):
            raise TypeError
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {}, f"board.json cannot be used: {type(exc).__name__}"
    return doc, ""


def live(mind: Path, records) -> tuple[dict, dict, str]:
    """`gather` for Heart's published verdict, or why that could not be read."""
    doc, why = published()
    if why:
        return {}, {}, why
    policy = Path(__file__).resolve().parents[3] / "config" / "policy.yaml"
    return *gather(doc, _dt.datetime.now(_dt.timezone.utc), _sweep.config(policy), mind=mind,
                   records=records), ""
