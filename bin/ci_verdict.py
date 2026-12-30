#!/usr/bin/env python3
"""bin/ci_verdict.py — one CI verdict for one pull request.

    pyauto-brain ci-verdict <owner/repo>#<n> [--json] [--until <iso8601>]

WHY. One executable CI judgement for every merge path (`/prm`, the shift
watcher's `pr_health` in `batch/_digest.py`, the close-out template), because
a PR's CI is easy to misread: one run of several read as the whole, skipped
legs read as green, a conflicting PR or an outage showing "no checks", an
empty head sha that matches every run in the repo.

WHAT IT READS (read-only `gh api`, REST only):
  * the PR — head sha (`.head.sha`; an empty sha is refused, never queried),
    state, `mergeable` / `mergeable_state` (re-read once while GitHub is still
    computing it);
  * every check-run on the head sha (paginated), every commit status, and
    every workflow run for the sha with every job of every run.

THE RULES (`judge`). Reasons accumulate; any RED reason makes the verdict RED,
else any PENDING reason makes it PENDING, else it is GREEN.
  * RED — a check failed, was cancelled or timed out (or has a conclusion this
    reader does not know: fail closed); the PR is conflicting, behind, a draft
    or closed unmerged; once every check has completed: there are zero checks,
    or only skipped ones, or the PR is blocked or in a mergeable state that is
    not `clean`. An unreadable reply or an empty head sha is RED too.
  * PENDING — a check or workflow run has not completed, or GitHub has not
    computed mergeability (`unknown`, or `unstable` while every check reads
    green), or the head commit was made, was pushed or got its PR under
    `NO_CHECKS_GRACE_S` ago and carries zero checks, or outside checks alone: commit statuses and check runs of
    other apps (GitHub Actions has not registered its runs yet; a repository
    that only has outside checks is judged on them after that). The same wait
    holds a GREEN whose runs are all older than the last push, opening,
    reopening or ready mark of the PR.
  * GREEN — at least one completed check, every completed check `success`
    (or skipped/neutral, which are listed by name), and `mergeable_state`
    `clean` (or `has_hooks`, GitHub Enterprise's clean with a pre-receive
    hook).
  * MERGED — the PR is already merged: `MERGED (<sha>, <when>, by <who>)`,
    from the PR read alone (its checks decide nothing now), never GREEN.
    `/prm` skips the merge and goes on to the close-out (PyAutoBrain#790).
Every summary ends with the full head sha: the merge is pinned to it.

The watcher's network surface is `gh pr checks` only (AUTONOMY.md "The
watcher's network surface"), so `pr_health` keeps that read and hands its rows
to `judge` with mergeability not read (`from_pr_checks`).

Exit status: 0 GREEN, 1 RED, 2 PENDING, 3 MERGED, 64 usage. `--json` prints
one object.

`--until <iso8601>` is the close-out's in-turn CI wait: while the verdict is
PENDING and the deadline has not
passed, sleep 30 s and judge again (MERGED returns at once). One call runs for at most about 540 s of
wall time from its start, gh reads included (it reads again only while
the next sleep plus its longest read so far still fits), so a single Bash
call run with a 600000 ms timeout never meets it; the caller repeats it
while it exits 2 and the deadline has not passed. Output and exit codes are
unchanged. A timestamp that does not parse is a usage error (64); one with no
zone is read as UTC.
`gh` is behind the `run` seam (a `subprocess.run`-shaped callable) so the
tests are offline.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import subprocess
import sys
import time
import urllib.parse

GREEN, PENDING, RED, MERGED = "GREEN", "PENDING", "RED", "MERGED"
EXIT = {GREEN: 0, RED: 1, PENDING: 2, MERGED: 3}
EXIT_USAGE = 64
#: `--until`: seconds between judgements, and the most one call polls for.
UNTIL_POLL_S = 30
UNTIL_MAX_S = 540
#: Zero checks this soon after the head commit was made, was pushed or got its
#: PR (the latest of the three, see `head_age`) is PENDING, not RED, and outside checks alone are
#: PENDING, not GREEN. A time this far ahead of our clock is skew; further is not
#: believed.
NO_CHECKS_GRACE_S = 120
CLOCK_SKEW_S = 60

#: The app whose check runs are GitHub Actions jobs, and the kinds of row that
#: say nothing about whether Actions has registered its runs.
ACTIONS_APP = "github-actions"
OUTSIDE = frozenset({"status", "outside-check"})

#: Completed conclusions that are green.
SUCCESS = frozenset({"success"})
#: Completed conclusions that never ran or say nothing: allowed, but named, and
#: never evidence on their own.
SKIPPED = frozenset({"skipped", "neutral"})
#: Completed conclusions that are red, by reason code.
FAILED = {"failure": "check-failed", "error": "check-failed",
          "startup_failure": "check-failed", "action_required": "check-failed",
          "stale": "check-failed", "cancelled": "check-cancelled",
          "timed_out": "check-timed-out"}
#: Mergeable states that are red whatever the checks say.
MERGE_RED_ALWAYS = {"dirty": "conflicting", "behind": "behind", "draft": "draft"}
#: Mergeable states that let a merge through.
MERGE_CLEAN = frozenset({"clean", "has_hooks"})

_REF_RE = re.compile(
    r"^(?:https?://github\.com/)?([\w.-]+/[\w.-]+)(?:#|/pull/|/pulls/)(\d+)/?$")


class UsageError(ValueError):
    pass


def parse_ref(ref: str) -> tuple[str, int]:
    """`owner/repo#n`, `owner/repo/pull/n` or the PR URL → (owner/repo, n)."""
    m = _REF_RE.match((ref or "").strip())
    if not m:
        raise UsageError(f"not a PR reference: {ref!r} (want owner/repo#N or a PR URL)")
    return m.group(1), int(m.group(2))


# --- the judgement ----------------------------------------------------------------

def _row(name, status, conclusion, kind="check", job_id=None, url=None,
         run_created=None) -> dict:
    """One judged row. `job_id` is the Actions job whose log
    `gh api repos/<r>/actions/jobs/<id>/logs` prints (None for anything that
    is not a job); `url` is the page to open; `run_created` is when its
    workflow run was made."""
    status = str(status or "").lower()
    return {"name": str(name or "?"), "kind": kind,
            "status": "completed" if status == "completed" else (status or "pending"),
            "conclusion": str(conclusion or "").lower() or None,
            "job_id": job_id, "url": url or None, "run_created": run_created}


def judge(checks: list, *, mergeable_state: str | None = None,
          mergeable: bool | None = None, pr_state: str = "open",
          merged: bool = False, read_mergeable: bool = True,
          head_age_s: float | None = None) -> dict:
    """The verdict for one PR head: GREEN, PENDING or RED, with reasons.

    `checks` are rows `{name, kind, status, conclusion}` (`status`
    `completed` or not). `read_mergeable=False` judges the checks alone (the
    watcher's `gh pr checks` read carries no mergeability). `head_age_s` is
    the head commit's age; without it zero checks is RED, whatever the time,
    and outside checks alone are PENDING."""
    reasons: list[dict] = []

    def add(level, code, detail):
        reasons.append({"level": level, "code": code, "detail": detail})

    done = [c for c in checks if c["status"] == "completed"]
    pending = [c for c in checks if c["status"] != "completed"]
    success = [c for c in done if c["conclusion"] in SUCCESS]
    skipped = [c for c in done if c["conclusion"] in SKIPPED]
    red = [c for c in done if c["conclusion"] in FAILED]
    odd = [c for c in done if c not in success + skipped + red]

    for code in sorted({FAILED[c["conclusion"]] for c in red}):
        names = [f"{c['name']} ({c['conclusion']})" for c in red
                 if FAILED[c["conclusion"]] == code]
        add(RED, code, ", ".join(names))
    just_committed = (head_age_s is not None
                      and -CLOCK_SKEW_S <= head_age_s < NO_CHECKS_GRACE_S)
    in_grace = not checks and just_committed
    # An outside check can land before Actions registers its runs. Here a passing
    # verdict is at stake, so an unreadable or future commit time waits too.
    runs_awaited = (bool(checks) and all(c.get("kind") in OUTSIDE for c in checks)
                    and (head_age_s is None or head_age_s < NO_CHECKS_GRACE_S))
    if odd:
        add(RED, "check-unrecognised", "conclusion this reader does not know: "
            + ", ".join(f"{c['name']} ({c['conclusion'] or 'none'})" for c in odd))
    if pending:
        add(PENDING, "checks-pending", f"{len(pending)} of {len(checks)} not completed: "
            + ", ".join(f"{c['name']} ({c['status']})" for c in pending))
    elif in_grace:
        add(PENDING, "no-checks-yet", f"no check on the head sha, {max(0, int(head_age_s))} s "
            f"after it was committed, pushed or its PR opened (RED no-checks from {NO_CHECKS_GRACE_S} s)")
    elif not checks:
        add(RED, "no-checks", "no check on the head sha — no CI ran (no workflow, a "
            "path filter, an outage, or a conflicting PR GitHub cannot build)")
    elif not success and not red and not odd and not (runs_awaited and just_committed):
        add(RED, "skipped-only", "every check was skipped — nothing ran: "
            + ", ".join(c["name"] for c in skipped))
    if runs_awaited:
        add(PENDING, "no-runs-yet", "only outside checks on the head sha: no GitHub "
            "Actions run yet (they decide alone "
            f"{NO_CHECKS_GRACE_S} s after the commit, its push and its PR; time since: "
            + ("unreadable" if head_age_s is None else f"{int(head_age_s)} s") + ")")

    state = str(mergeable_state or "").lower() or "unknown"
    note = None
    if pr_state == "closed" and not merged:
        add(RED, "closed", "the PR is closed without merging")
    elif merged:
        note = "PR already merged: mergeability not judged"
    elif read_mergeable:
        if mergeable is False and state != "dirty":
            add(RED, "conflicting", f"mergeable=false (mergeable_state {state})")
        if state in MERGE_RED_ALWAYS:
            add(RED, MERGE_RED_ALWAYS[state], f"mergeable_state {state}")
        elif state == "unknown" or (mergeable is None and state not in MERGE_CLEAN):
            add(PENDING, "mergeable-unknown",
                f"GitHub has not computed mergeability (mergeable_state {state})")
        elif state in MERGE_CLEAN:
            pass
        elif pending or in_grace or runs_awaited:
            pass  # blocked/unstable while checks run is GitHub waiting on them
        elif state == "unstable":
            add(PENDING, "mergeable-unstable", "mergeable_state unstable while every "
                "check read here has completed — re-read before merging")
        elif state == "blocked":
            add(RED, "blocked", "mergeable_state blocked (protection rule or review)")
        else:
            add(RED, "not-clean", f"mergeable_state {state} is not clean")
    else:
        note = "mergeability not read"

    levels = {r["level"] for r in reasons}
    verdict = RED if RED in levels else PENDING if PENDING in levels else GREEN
    return {
        "verdict": verdict,
        "reasons": reasons,
        "counts": {"checks": len(checks), "completed": len(done), "success": len(success),
                   "skipped": len(skipped), "red": len(red) + len(odd),
                   "pending": len(pending)},
        "skipped": [c["name"] for c in skipped],
        "mergeable_state": state if read_mergeable and not merged else None,
        "note": note,
    }


# --- the watcher's read: `gh pr checks --json name,bucket,state` -----------------

_BUCKET = {"pass": ("completed", "success"), "fail": ("completed", "failure"),
           "cancel": ("completed", "cancelled"), "skipping": ("completed", "skipped"),
           "pending": ("pending", None)}


def from_pr_checks(rows: list) -> list:
    """`gh pr checks --json` rows → judge rows. A bucket this reader does not
    know stays a completed row with that conclusion, so `judge` fails closed."""
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        bucket = str(r.get("bucket") or "").lower()
        status, conclusion = _BUCKET.get(bucket, ("completed", bucket or "unknown"))
        out.append(_row(r.get("name"), status, conclusion, kind="pr-checks"))
    return out


# --- the full read: REST, behind the `run` seam ------------------------------------

class GhError(RuntimeError):
    pass


def _gh(run, *args) -> list:
    """`gh api <args>` → every JSON value it printed (`--paginate --jq '.x[]'`
    prints one per line). A non-zero exit or unparseable output raises."""
    argv = ["gh", "api", *args]
    try:
        res = run(argv, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        raise GhError(f"`{' '.join(argv)}` could not run: {e}") from e
    if res.returncode != 0:
        tail = ((res.stderr or res.stdout or "").strip().splitlines() or ["no output"])[-1]
        raise GhError(f"`{' '.join(argv[:4])}` exited {res.returncode}: {tail[:200]}")
    text, values, dec, i = res.stdout or "", [], json.JSONDecoder(), 0
    while True:
        while i < len(text) and text[i].isspace():
            i += 1
        if i >= len(text):
            return values
        try:
            value, i = dec.raw_decode(text, i)
        except ValueError as e:
            raise GhError(f"`{' '.join(argv[:4])}` printed non-JSON output") from e
        values.append(value)


PR_JQ = ("{sha: .head.sha, state: .state, merged: .merged, mergeable: .mergeable, "
         "mergeable_state: .mergeable_state, draft: .draft, url: .html_url, "
         "merged_at: .merged_at, merged_by: .merged_by.login, "
         "merge_sha: .merge_commit_sha, opened: .created_at, "
         "ref: .head.ref, head_repo: .head.repo.full_name}")


def read_pr(repo: str, number: int, run, sleep=time.sleep) -> dict:
    got = _gh(run, f"repos/{repo}/pulls/{number}", "--jq", PR_JQ)
    pr = got[0] if got and isinstance(got[0], dict) else {}
    if pr.get("state") == "open" and pr.get("mergeable") is None:
        sleep(3)   # GitHub computes mergeability lazily: ask once more
        again = _gh(run, f"repos/{repo}/pulls/{number}", "--jq", PR_JQ)
        if again and isinstance(again[0], dict) and again[0].get("sha") == pr.get("sha"):
            pr = again[0]
    return pr


def collect(repo: str, sha: str, run) -> list:
    """Every check-run, commit status, workflow run and job for one sha, as
    judge rows. A job is the check-run with the same id, named with its
    workflow and event; a run is a row only where its jobs do not already say
    it (queued with no jobs yet, or failed before any job started)."""
    if not sha:
        raise GhError("empty head sha")
    base = f"repos/{repo}"
    checks = _gh(run, "--paginate", f"{base}/commits/{sha}/check-runs?per_page=100",
                 "--jq", ".check_runs[]")
    statuses = _gh(run, "--paginate", f"{base}/commits/{sha}/status?per_page=100",
                   "--jq", ".statuses[]")
    runs = _gh(run, "--paginate", f"{base}/actions/runs?head_sha={sha}&per_page=100",
               "--jq", ".workflow_runs[]")
    rows, seen = [], set()
    for wr in runs:
        if wr.get("head_sha") not in (None, sha):
            continue   # never judge another commit's run
        jobs = _gh(run, "--paginate", f"{base}/actions/runs/{wr['id']}/jobs?per_page=100",
                   "--jq", ".jobs[]")
        label = f"{wr.get('name') or 'workflow'} [{wr.get('event') or '?'}]"
        for j in jobs:
            seen.add(j.get("id"))
            rows.append(_row(f"{label} / {j.get('name')}", j.get("status"),
                             j.get("conclusion"), kind="job", job_id=j.get("id"),
                             url=j.get("html_url"), run_created=wr.get("created_at")))
        run_done = str(wr.get("status") or "").lower() == "completed"
        run_concl = str(wr.get("conclusion") or "").lower()
        jobs_open = any(str(j.get("status") or "").lower() != "completed" for j in jobs)
        jobs_red = any(str(j.get("conclusion") or "").lower() in FAILED for j in jobs)
        if (not run_done and not jobs_open) or \
           (run_done and run_concl in FAILED and not jobs_red):
            rows.append(_row(label, wr.get("status"), wr.get("conclusion"), kind="run",
                             url=wr.get("html_url"), run_created=wr.get("created_at")))
    for c in checks:
        if c.get("id") in seen:
            continue
        app = (c.get("app") or {}).get("slug") if isinstance(c.get("app"), dict) else None
        rows.append(_row(f"{c.get('name')}" + (f" ({app})" if app else ""),
                         c.get("status"), c.get("conclusion"),
                         kind="check-run" if app == ACTIONS_APP else "outside-check",
                         url=c.get("html_url") or c.get("details_url")))
    for s in statuses:
        st = str(s.get("state") or "").lower()
        rows.append(_row(f"{s.get('context')} (status)",
                         "pending" if st == "pending" else "completed",
                         None if st == "pending" else st, kind="status",
                         url=s.get("target_url")))
    return rows


def pushed_at(head_repo: str | None, ref: str | None, sha: str, run) -> list:
    """When the PR's branch last got `sha`, as a list of one time, from the
    repository's activity log; empty when that cannot be read or does not say
    (a deleted fork, a server without this API, an old push)."""
    if not (head_repo and ref):
        return []
    branch = urllib.parse.quote(ref, safe="/")
    try:
        times = [parse_until(a["timestamp"]) for a in _gh(
            run, f"repos/{head_repo}/activity?ref=refs/heads/{branch}&per_page=30",
            "--jq", ".[] | {after, timestamp}") if a["after"] == sha]
    except (GhError, UsageError, KeyError, TypeError):
        return []
    return [max(times)] if times else []


def head_age(repo: str, sha: str, run, now: _dt.datetime, opened: str | None = None,
             head_repo: str | None = None, ref: str | None = None) -> float | None:
    """Seconds since the head commit was made, was pushed, or got its PR
    (`opened`), whichever is latest, or None when the commit or its suites cannot
    be read: an unknown age never softens a RED or passes outside checks alone.

    A commit can be pushed long after it was made. `pushed_at` says when the PR's
    branch got it. Where it cannot, the oldest check suite dates the push, because
    GitHub opens one for every installed app then; a commit can have none (Actions
    opens its own only with its runs) or an old one (it was on another branch
    first). Workflows that run on `pull_request` start only when the PR opens."""
    base = f"repos/{repo}/commits/{sha}"
    try:
        got = _gh(run, base, "--jq", "{date: .commit.committer.date}")
        times = [parse_until(got[0]["date"])]
        suites = [parse_until(s["created_at"]) for s in _gh(
            run, "--paginate", f"{base}/check-suites?per_page=100", "--jq", ".check_suites[]")]
        if suites:
            times.append(min(suites))
        times += pushed_at(head_repo, ref, sha, run)
        if opened:
            times.append(parse_until(opened))
        return (now - max(times)).total_seconds()
    except (GhError, UsageError, IndexError, KeyError, TypeError):
        return None


#: PR events after which GitHub starts new workflow runs on the same commit.
RESTART_EVENTS = frozenset({"reopened", "ready_for_review"})


def _times(texts) -> list:
    """The texts that are a time; the others are left out."""
    out = []
    for text in texts:
        try:
            out.append(parse_until(text))
        except UsageError:
            pass
    return out


def awaited_since(repo: str, number: int, pr: dict, rows: list, run,
                  now=None) -> float | None:
    """Seconds since the last thing that starts new runs on this head — its push,
    the PR's opening, reopening or being marked ready — when that is under
    `NO_CHECKS_GRACE_S` ago and no workflow run was made after it; else None.

    An older run of the same commit can be green already (PyAutoMind#668). A time
    that cannot be read is left out, so the wait never depends on one."""
    times = pushed_at(pr.get("head_repo"), pr.get("ref"), pr["sha"], run)
    times += _times([pr.get("opened")])
    try:
        times += _times(e.get("created_at") for e in _gh(
            run, "--paginate", f"repos/{repo}/issues/{number}/events?per_page=100",
            "--jq", ".[] | {event, created_at}") if e.get("event") in RESTART_EVENTS)
    except (GhError, AttributeError):
        pass
    clock = (now or _utcnow)()
    recent = [t for t in times
              if -CLOCK_SKEW_S <= (clock - t).total_seconds() < NO_CHECKS_GRACE_S]
    if not recent or any(t >= max(recent) for t in _times(r["run_created"] for r in rows)):
        return None
    return (clock - max(recent)).total_seconds()


def verdict_for(ref: str, run=None, sleep=time.sleep, now=None) -> dict:
    """The whole read and judgement for one PR reference."""
    run = run or subprocess.run
    repo, number = parse_ref(ref)
    out = {"pr": f"{repo}#{number}", "sha": None}
    try:
        pr = read_pr(repo, number, run, sleep=sleep)
        sha = str(pr.get("sha") or "").strip()
        out.update(sha=sha or None, pr_state=pr.get("state"), merged=bool(pr.get("merged")),
                   url=pr.get("url"))
        if pr.get("merged"):
            return {**out, **_merged(pr)}
        if not sha:
            return {**out, **_refused("empty-sha", "the PR read gave an empty head sha — "
                                      "refused (an empty sha matches every run in the repo)")}
        rows = collect(repo, sha, run)
        age = head_age(repo, sha, run, (now or _utcnow)(), pr.get("opened"),
                       pr.get("head_repo"), pr.get("ref")) \
            if all(r["kind"] in OUTSIDE for r in rows) else None
    except GhError as e:
        return {**out, **_refused("unreadable", str(e))}
    state = "draft" if pr.get("draft") and pr.get("state") == "open" else pr.get("mergeable_state")
    out.update(judge(rows, mergeable_state=state, mergeable=pr.get("mergeable"),
                     pr_state=str(pr.get("state") or "open"), merged=bool(pr.get("merged")),
                     head_age_s=age))
    since = awaited_since(repo, number, pr, rows, run, now) \
        if out["verdict"] == GREEN else None
    if since is not None:
        out["verdict"] = PENDING
        out["reasons"].append({"level": PENDING, "code": "new-runs-awaited", "detail":
                               "the green checks are older than the last push, opening, "
                               f"reopening or ready mark of the PR, {max(0, int(since))} s ago: "
                               "no GitHub Actions run made since (they decide alone from "
                               f"{NO_CHECKS_GRACE_S} s)"})
    out["checks"] = rows
    return out


def _merged(pr: dict) -> dict:
    """A merged PR's verdict: when, by whom and the merge commit, no checks."""
    return {"verdict": MERGED, "reasons": [], "counts": {}, "skipped": [],
            "mergeable_state": None, "note": "PR already merged: nothing to judge",
            "checks": [], "merged_at": pr.get("merged_at"), "merged_by": pr.get("merged_by"),
            "merge_sha": pr.get("merge_sha")}


def _refused(code: str, detail: str) -> dict:
    return {"verdict": RED, "reasons": [{"level": RED, "code": code, "detail": detail}],
            "counts": {}, "skipped": [], "mergeable_state": None, "note": None,
            "checks": []}


def summary(v: dict) -> str:
    full = v.get("sha") or ""
    sha = full[:10] or "no sha"
    if v["verdict"] == MERGED:
        return (f"{v['pr']} @ {sha} — MERGED ({(v.get('merge_sha') or '?')[:10]}, "
                f"{v.get('merged_at') or '?'}, by {v.get('merged_by') or '?'})\n"
                "  merge: already merged — skip the merge, go to the close-out\n"
                f"  head: {full or 'none'}")
    lines = [f"{v['pr']} @ {sha} — {v['verdict']}"]
    c = v.get("counts") or {}
    if c:
        lines.append(f"  checks: {c['checks']} ({c['success']} success, {c['skipped']} "
                     f"skipped, {c['red']} red, {c['pending']} pending)")
    if v.get("skipped"):
        lines.append("  skipped: " + ", ".join(v["skipped"]))
    merge = v.get("note") or f"mergeable_state {v.get('mergeable_state')}"
    lines.append(f"  merge: {merge}")
    for r in v.get("reasons") or []:
        lines.append(f"  {r['level']} {r['code']}: {r['detail']}")
    repo = v["pr"].split("#")[0]
    for row in v.get("checks") or []:
        if row["status"] != "completed" or row["conclusion"] in SUCCESS | SKIPPED:
            continue
        log = f"gh api repos/{repo}/actions/jobs/{row['job_id']}/logs" if row["job_id"] else ""
        where = " — ".join(x for x in (log, row["url"]) if x)
        if where:
            lines.append(f"  log: {row['name']}: {where}")
    if full:   # every verdict: a human may waive a RED, and that merge is pinned too
        lines.append(f"  judged head: {full} (merge with --match-head-commit)")
    return "\n".join(lines)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"ci-verdict: {message}", file=sys.stderr)
        raise SystemExit(EXIT_USAGE)


def parse_until(text: str) -> _dt.datetime:
    """An ISO 8601 deadline (`Z` allowed; no zone means UTC)."""
    try:
        t = _dt.datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except ValueError as e:
        raise UsageError(f"--until is not an ISO 8601 time: {text!r}") from e
    return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)


def _utcnow() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def main(argv=None, run=None, sleep=time.sleep, now=_utcnow) -> int:
    p = _Parser(prog="pyauto-brain ci-verdict",
                description="Judge one PR's CI: GREEN, PENDING, RED or MERGED, with "
                            "reasons. Exit 0 GREEN, 1 RED, 2 PENDING, 3 MERGED.")
    p.add_argument("pr", help="owner/repo#N, owner/repo/pull/N or the PR URL")
    p.add_argument("--json", action="store_true", help="print one JSON object")
    p.add_argument("--until", metavar="ISO8601",
                   help="while PENDING and before this time, re-judge every 30 s "
                        f"(at most {UNTIL_MAX_S} s per call)")
    a = p.parse_args(argv)
    try:
        until = parse_until(a.until) if a.until else None
        start = now()
        v = verdict_for(a.pr, run=run, sleep=sleep)
        read_s = (now() - start).total_seconds()   # the longest gh read so far

        def spent() -> float:   # wall time of this call, gh reads included
            return (now() - start).total_seconds()
        # Sleep and read again only while both fit inside UNTIL_MAX_S of wall
        # time; the deadline is re-checked after each sleep.
        while until is not None and v["verdict"] == PENDING and now() < until \
                and spent() + UNTIL_POLL_S + read_s <= UNTIL_MAX_S:
            sleep(UNTIL_POLL_S)
            if now() >= until:
                break
            t0 = now()
            v = verdict_for(a.pr, run=run, sleep=sleep)
            read_s = max(read_s, (now() - t0).total_seconds())
    except UsageError as e:
        print(f"ci-verdict: {e}", file=sys.stderr)
        return EXIT_USAGE
    print(json.dumps(v, indent=2) if a.json else summary(v))
    return EXIT[v["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
