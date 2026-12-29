"""The shift digest — what the human reads at `review-at:`.

The format is `PyAutoMind/batches/AGENTS.md` "Digest" and "Proof packet". The
digest is built from what the watcher itself recorded during the shift — the
brief, `counters.json` (dispatch picks and their reasons, outcomes, crashes,
tokens) and the proof packets the workers wrote — plus one read-only
`gh pr checks` per PR, the only GitHub read the watcher's network surface
allows (AUTONOMY.md "The watcher's network surface"). It never
reads a session's own account of itself beyond the `.done` and proof files the
worker contract asks for, and it invents nothing: a task with no proof packet
gets a stub that says so.

`validate` is the digest half of `batch brief --check`.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import _brief  # noqa: E402
import _merge_slots  # noqa: E402 — slot evidence for an in-turn merge
import _questions  # noqa: E402 — the inbox line

# The one CI judgement lives in bin/, beside its CLI.
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bin"))
import ci_verdict  # noqa: E402

DIGEST_HEADING = "## Digest"
#: The digest's first line: the paired name of the process the shift ran as.
PROCESS_PREFIX = "Process: "
#: The tail of a watcher plan reason for a draft held because Mind
#: origin/main could not be read (`_orchestrator.on_origin`).
FAIL_CLOSED = "fail closed"
SECTIONS = ("### Brief work", "### Backlog picks", "### Proof packets", "### Counters")
#: Every counter, always printed — a zero is a fact, an absent line is a finding.
COUNTERS = ("merges", "glance-auto-merges", "reverts", "pushes", "drafts-filed",
            "packets-sent", "workers-crashed", "tokens", "review-minutes-planned")
#: Counters only unattended merges and RAL packets move; they read from
#: `counters.json` and are 0 until then.
LATER_COUNTERS = {"glance-auto-merges": "glance_auto_merges", "reverts": "reverts",
                  "pushes": "pushes", "drafts-filed": "drafts_filed",
                  "packets-sent": "packets_sent"}
PROOFS_DIR = "proofs"
NO_PICKS = "- none"
#: What a shadow shift's line and packet section say instead of work.
PROPOSED = "proposed (shadow)"
#: A worker whose lease is still held when the digest is built: it was
#: dispatched and is not done; the late sweep reports how it ends.
STILL_OUT = "still running at review time — the late sweep will report it"
#: A PR the worker merged in-turn — after taking a merge slot against the
#: shift's `merge-cap:` (AUTONOMY.md).
IN_TURN_MERGED = "merged in-turn by the worker (merge slot)"
#: A PR the worker reported merged in-turn with no merge slot held for its
#: task: past the shift's `merge-cap:` count, and the evidence the revert
#: condition reads.
IN_TURN_NO_SLOT = "merged in-turn with NO merge slot — R3 revert-condition evidence"
#: A killed worker whose re-dispatch never started: never "not started" —
#: its first worker ran.
NOT_REDISPATCHED = "crashed — not re-dispatched"
NO_PACKETS_SHADOW = "- none — shadow shift: nothing was dispatched"
#: A shadow digest's counters, in one line: every one is 0 by construction.
SHADOW_COUNTERS = "- all counters 0 — shadow shift, nothing dispatched"
#: A shadow digest's check-in ask, the line after `SHADOW_COUNTERS`: the
#: baseline is the human's whole cost in the window, review AND development
#: (PyAutoBrain#758), so the fair shadow metric is merges per (review + dev) minute.
SHADOW_CHECKIN = ("- check-in (shadow baseline): give review-minutes-actual (your review "
                  "minutes in the window), merges (your own merges) and dev-minutes-actual "
                  "(your development minutes in the window)")
#: A pick line names its task in backticks after its title (`label`).
_SLUG_RE = re.compile(r"\(`([^`]+)`")
_ISSUE_RE = re.compile(r"^(https://github\.com/[^/]+/[^/]+)/issues/\d+")
#: An issue URL on a `.done` line, wherever it is hosted.
_ISSUE_URL_RE = re.compile(r"/issues/\d+")

#: The pilot ledger. A subfolder, because every `batches/*.md` is read as a
#: batch record (lifecycle.py, `_batch.records`, the calibration rule).
PILOT_PATH = "batches/pilot/pilot.md"
#: `review-minutes-planned` is the brief's `review-minutes:` budget (a ceiling);
#: `review-minutes-forecast` is the summed per-task estimate of the tasks the
#: shift dispatched (`review_forecast`); `dev-minutes-actual` is the human's
#: development minutes in a shadow window (PyAutoBrain#758).
PILOT_COLUMNS = ("slot", "mode", "review-minutes-planned", "review-minutes-forecast",
                 "review-minutes-actual", "dev-minutes-actual",
                 "merges", "glance-auto-merges", "reverts", "overrules", "pushes",
                 "drafts-filed", "tokens", "workers-crashed")
#: Cells only the human can fill, at check-in.
PILOT_HUMAN = ("review-minutes-actual", "overrules")
#: In a shadow shift the orchestrator merges nothing, so `merges` is the human's
#: own in the window — the baseline the live shifts are measured against —
#: counted at check-in, with the development minutes behind them.
PILOT_HUMAN_SHADOW = ("merges", "dev-minutes-actual")
#: A cell that does not apply: a live row's `dev-minutes-actual` (the human's
#: whole cost is the review), a shadow row's forecast (nothing was dispatched),
#: or a forecast that cannot be summed (a pick recorded without an estimate).
NOT_APPLICABLE = "-"
PILOT_HEADER = ("| " + " | ".join(PILOT_COLUMNS) + " |\n"
                + "|" + "|".join("---" for _ in PILOT_COLUMNS) + "|\n")

_BULLET_RE = re.compile(r"^- (\S+)")


# --- outcomes ------------------------------------------------------------------

#: The `.done` words that say why a worker ended on an issue. Only an
#: explicit `verdict:` (its deliverable) keeps the human un-mentioned; a
#: `question:`, a bare issue URL or any other marker is a push — the push
#: test fails toward the human, never toward silence.
DONE_VERDICT = "verdict"
_URL_RE = re.compile(r"https?://\S+")
_MARKER_RE = re.compile(r"^\s*([A-Za-z-]*)\s*:?\s*$")


def parse_done(text: str) -> dict:
    """A worker's `.done` file: one PR or issue URL per line, `merged <url>` for
    a PR it merged in-turn under its tier, `question: <url>` for an issue it
    parked on with a question, `verdict: <url>` for a verdict it posted,
    `obsolete <why>` when its premise check stopped it. Markers are read in
    any case, with or without the colon or the space after it. An issue URL
    goes in `issues`, never in `prs`: `prs` is what CI, a close-out and the
    merge count read. `verdicts` holds only the URLs an explicit `verdict:`
    marked — every other issue URL is a push."""
    prs, merged, issues, obsolete = [], [], [], None
    questions, verdicts = [], []
    for line in text.splitlines():
        words = line.split()
        if not words:
            continue
        if words[0].lower().rstrip(":") == "obsolete":
            # The worker's premise check found the task obsolete on main and
            # it stopped (worker_template.md); the rest is its evidence.
            obsolete = line.strip()[len("obsolete"):].strip(" :—-")
            continue
        m = _URL_RE.search(line)
        if not m:
            continue
        url = m.group(0)
        marker = _MARKER_RE.match(line[:m.start()])
        word = marker.group(1).lower() if marker else ""
        if word == "merged":
            merged.append(url)
            prs.append(url)
            continue
        is_issue = bool(_ISSUE_URL_RE.search(url))
        (issues if is_issue else prs).append(url)
        if word == DONE_VERDICT:
            verdicts.append(url)
        elif is_issue:
            questions.append(url)   # `question:`, bare or unrecognised: a push
    out = {"prs": prs, "merged": merged, "issues": issues}
    if questions:
        out["questions"] = questions
    if verdicts:
        out["verdicts"] = verdicts
    if obsolete is not None:
        out["obsolete"] = obsolete
    return out


def urls_of(outcome: dict | None) -> list[str]:
    """Every URL a `.done` named: its PRs, then the issues it parked on."""
    outcome = outcome or {}
    return list(outcome.get("prs") or []) + list(outcome.get("issues") or [])


def pr_health(url: str, run=None) -> str:
    """One read-only `gh pr checks --json`, judged by `bin/ci_verdict.py` — the
    one CI judgement `/prm` and the close-out run too.

    The watcher's network surface is `gh pr checks` only (AUTONOMY.md "The
    watcher's network surface"), so this keeps that read and hands its rows to
    `ci_verdict.judge` with mergeability not read; the close-out session runs
    the full `pyauto-brain ci-verdict`, which reads it. The words map from the
    verdict: GREEN is HEALTHY (at least one completed check, every completed
    check green); a failed, cancelled or timed-out check is FAILED (`gh pr
    checks`' exit code counts a cancelled check as skipped, so the exit code
    alone is not the verdict); a bucket the judge does not know is UNKNOWN
    (fail closed); a pending check is RUNNING; no checks, or only skipped
    ones, is NO-CHECKS, which the close-out refuses — that PR is the human's
    merge."""
    if "/pull/" not in url:
        return "PARKED-ON-ISSUE"
    run = run or subprocess.run
    try:
        res = run(["gh", "pr", "checks", url, "--json", "name,bucket,state"],
                  capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return "UNKNOWN"
    if "no checks" in ((res.stderr or "") + (res.stdout or "")).lower():
        return health_word(ci_verdict.judge([], read_mergeable=False))
    try:
        checks = json.loads(res.stdout or "")
    except ValueError:
        checks = None
    if not isinstance(checks, list):
        return "UNKNOWN"   # gh could not say (auth, network): never a pass
    return health_word(ci_verdict.judge(ci_verdict.from_pr_checks(checks),
                                        read_mergeable=False))


def pr_body(url: str, run=None) -> str | None:
    """One read-only `gh pr view --json body` (the gh access `pr_health` and
    the close-out's `gh_pr_state` use), with a short timeout: the PR body, or
    None when GitHub could not say. Only the "For /prm" block reads it."""
    if "/pull/" not in url:
        return None
    run = run or subprocess.run
    try:
        res = run(["gh", "pr", "view", url, "--json", "body"],
                  capture_output=True, text=True, timeout=20)
        if res.returncode != 0:
            return None
        data = json.loads(res.stdout or "")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return str(data.get("body") or "") if isinstance(data, dict) else None


def health_word(verdict: dict) -> str:
    """A `ci_verdict.judge` result in the watcher's words. MERGED (only the
    full read gives it) is its own word, never HEALTHY."""
    if verdict["verdict"] == ci_verdict.MERGED:
        return "MERGED"
    codes = {r["code"] for r in verdict["reasons"]}
    if codes & {"check-failed", "check-cancelled", "check-timed-out"}:
        return "FAILED"
    if "check-unrecognised" in codes:
        return "UNKNOWN"
    if verdict["verdict"] == ci_verdict.PENDING:
        return "RUNNING"
    if codes & {"no-checks", "skipped-only"}:
        return "NO-CHECKS"
    return "HEALTHY" if verdict["verdict"] == ci_verdict.GREEN else "UNKNOWN"


# --- build ---------------------------------------------------------------------

def task_state(task: str, counters: dict, health, *, live: bool = False,
               lease: dict | None = None, agents=None) -> tuple[str, bool]:
    """(what a task is doing, whether its tier follows) — the one wording the
    digest and `batch watch` share, so the live view and the digest never
    disagree. Only the live view passes `live=True` (with the task's `lease`
    and the `agents` view). The digest passes a lease only for a worker still
    out at `review-at:`, which reads `STILL_OUT`, never "not started"; the
    late sweep reports how it ends. A task the human dropped by `/drop` says
    so first."""
    state, tiered = _task_state(task, counters, health, live=live, lease=lease,
                                agents=agents)
    if task not in (counters.get("dropped") or {}):
        return state, tiered
    if live and lease is not None:
        return f"dropped, still running — {state}", tiered
    if state == "not started":
        return "dropped by /drop — not started", False
    return f"dropped by /drop — {state}", tiered


def _task_state(task: str, counters: dict, health, *, live: bool = False,
                lease: dict | None = None, agents=None) -> tuple[str, bool]:
    out = counters.get("outcomes", {}).get(task)
    if counters.get("picks", {}).get(task, {}).get("proposed"):
        return PROPOSED, True
    if task in counters.get("parked", []):
        return "parked: awaiting-input (blocked on a person)", False
    if task in counters.get("abandoned", []):
        return "abandoned: crashed twice, not re-dispatched", False
    if out is None:
        if live and lease is not None:
            return _lease_state(lease, agents), True
        if lease is not None:
            return STILL_OUT, True
        if task in counters.get("pending_redispatch", []):
            if live:
                word = "killed by /kill" if task in (counters.get("killed") or {}) else "crashed"
                return f"{word} — awaiting re-dispatch", True
            return f"{NOT_REDISPATCHED}: {redispatch_why(task, counters)}", False
        # Closing the grant clears pending_redispatch. The last attempt
        # still outranks a planner skip after the prompt moved to active/.
        last_worker = next((w for w in reversed(counters.get("workers") or [])
                            if w.get("task") == task and w.get("exits") != ["launch-failed"]), None)
        if last_worker and (last_worker.get("exits") or [])[-1:] == ["crashed"]:
            return f"{NOT_REDISPATCHED}: {redispatch_why(task, counters)}", False
        skipped = gate_why(task, counters)
        if skipped:
            return "not started — skipped: " + skipped, False
        # Neither claimed nor rejected, yet never started: the spawn gate
        # refused it, and the entry says why rather than "not started".
        last = max((r for r in counters.get("refusals", []) if r.get("task") == task),
                   key=lambda r: r.get("last") or r.get("at") or "", default=None)
        if last:
            return (f"not started — refused: {last.get('why') or last.get('class') or '?'} "
                    f"(last {last.get('last') or last.get('at') or '?'})"), False
        return "not started", False
    urls = urls_of(out)
    if not urls and "obsolete" in out:
        return ("obsolete (premise check): "
                + (out["obsolete"] or "see its proof packet")), False
    if not urls:
        return "finished, no PR or issue named in its .done", False
    parts = []
    closeouts = counters.get("closeouts", {})
    for url in urls:
        co = closeouts.get(url, {})
        if url in out.get("verdicts", []):
            state = "verdict posted"
        elif url in out.get("issues", []):
            state = "PARKED-ON-ISSUE"
        elif url in out["merged"]:
            # Which path each merge took: a close-out, or the worker
            # in-turn after taking a merge slot.
            if co.get("state") == "merged":
                state = "merged unattended (close-out, " + co.get("model", "?") + ")"
            else:
                state = IN_TURN_MERGED if has_slot(counters, task, url) else IN_TURN_NO_SLOT
            if co.get("state") == "merged" and co.get("cleanup"):
                state += f" — worktree: {co['cleanup']}"
        elif url in (counters.get("merge_waits") or {}):
            state = wait_state(url, counters)          # merge order
        elif url in (counters.get("sweep_waits") or {}):
            state = sweep_wait_state(url, counters)    # unknown sweep
        elif url in (counters.get("merge_cap_waits") or {}):
            state = merge_cap_wait_state(url, counters)   # its process's merge cap
        elif co.get("settled"):
            state = co.get("why") or SETTLED
        elif co.get("state") == "refused":
            state = f"awaiting /prm — close-out refused: {co.get('why', '?')}"
        elif co.get("state") == "running":
            state = UPDATING if co.get("kind") == "update" else "close-out running"
        elif co.get("state") == "updated":
            state = (f"{UPDATED} after {', '.join(map(pr_ref, co.get('after') or []))}, "
                     f"CI on new head {health(url)}")
        elif co.get("state") == "current":
            state = f"{CURRENT}, CI {health(url)}"
        else:
            state = health(url)
        parts.append(f"{url} — {state}")
    return "; ".join(parts), True


#: A carried-over PR the human merged between shifts: nothing is left to do.
SETTLED = "already merged"


def settled_prs(counters: dict) -> set[str]:
    """The carried-over PRs GitHub read MERGED when this shift first looked."""
    return {u for u, co in (counters.get("closeouts") or {}).items()
            if isinstance(co, dict) and co.get("settled")}


def is_settled(task: str, counters: dict) -> bool:
    """Whether a carried-over task has nothing left for anyone: every PR it
    carried was already merged by the human. Such a task is named once, in
    the carry-over line, and has no entry and no proof packet (its packet is
    in the digest of the shift that ran it)."""
    out = (counters.get("outcomes") or {}).get(task) or {}
    urls = urls_of(out)
    return bool(out.get("carried_from") and urls) and set(urls) <= settled_prs(counters)


#: A PR's states in the merge order.
UPDATING = "close-out updating the branch from main"
UPDATED = "branch updated from main"
CURRENT = "branch already up to date with main"
MERGE_ORDER_HEADING = "### Merge order"
_PR_REF_RE = re.compile(r"^https://github\.com/[^/\s]+/([^/\s]+)/pull/(\d+)")


def pr_ref(url: str) -> str:
    """`repo#n` for a GitHub PR URL; the URL itself otherwise."""
    m = _PR_REF_RE.match(url or "")
    return f"{m.group(1)}#{m.group(2)}" if m else (url or "?")


def _order_word(url: str, counters: dict) -> str:
    """What an earlier PR in the merge order is doing, in a few words."""
    co = (counters.get("closeouts") or {}).get(url) or {}
    if url in (counters.get("merge_waits") or {}):
        return "itself waiting"
    if co.get("settled"):
        return SETTLED
    if co.get("state") == "refused":
        return f"needs your /prm: {refusal_class(co.get('why') or '?')}"
    if co.get("state") == "running":
        return "close-out running"
    if co.get("state") in ("updated", "current"):
        return "branch updated, CI re-running"
    return "open"


def sweep_wait_state(url: str, counters: dict) -> str:
    """A PR held while the sweep's run list is unreadable: since when the
    sweep is unknown, from the wait's `why`."""
    wait = (counters.get("sweep_waits") or {}).get(url) or {}
    _, sep, since = str(wait.get("why") or "").partition(" since ")
    since = (since if sep else "") or wait.get("since") or "?"
    return f"waiting: workspace sweep unknown since {since}"


def merge_cap_wait_state(url: str, counters: dict) -> str:
    """A green PR its own process's merge cap held while another process
    still had merge budget the allocator could move (physiology-life p6c)."""
    wait = (counters.get("merge_cap_waits") or {}).get(url) or {}
    return (f"waiting: {wait.get('process') or '?'}'s merge-cap share is used, since "
            f"{wait.get('since') or '?'} — it merges if the allocator moves it an idle "
            "process's merge budget; otherwise your /prm")


def wait_state(url: str, counters: dict) -> str:
    """A PR waiting in merge order: behind which PRs, what they are doing, and
    which one to merge first."""
    behind = ((counters.get("merge_waits") or {}).get(url) or {}).get("behind") or []
    return ("waits behind " + ", ".join(f"{pr_ref(b)} ({_order_word(b, counters)})"
                                        for b in behind)
            + f" — merge {pr_ref(behind[0]) if behind else '?'} first")


def merge_order_lines(counters: dict) -> list[str]:
    """The `### Merge order` block: for each library repo where a PR of this
    shift waits behind an earlier one, its open PRs in PR-number order, ▶ on
    the one that needs your /prm now; and how many branch updates conflicted
    with main. Empty when nothing waits."""
    waits = counters.get("merge_waits") or {}
    if not waits:
        return []
    merged = {u for o in (counters.get("outcomes") or {}).values() if isinstance(o, dict)
              for u in o.get("merged") or []}
    # A PR GitHub read MERGED or CLOSED is no longer in the order: one the
    # human merged between shifts, or an earlier PR a carried one waited on.
    merged |= settled_prs(counters) | set(counters.get("pr_gone") or {})
    known = list(dict.fromkeys(
        u for o in (counters.get("outcomes") or {}).values() if isinstance(o, dict)
        for u in [*(o.get("prs") or []), *(o.get("behind") or [])]))

    def repo(u):
        key = _merge_slots.pr_key(u)
        return key.rsplit("/pull/", 1)[0] if key else ""

    def number(u):
        key = _merge_slots.pr_key(u)
        return int(key.rsplit("/", 1)[1]) if key else 0
    repos = list(dict.fromkeys(repo(w) for w, info in waits.items()
                               if any(repo(b) == repo(w) for b in info.get("behind") or [])))
    out = ["", MERGE_ORDER_HEADING]
    for r in repos:
        prs = sorted((u for u in known if repo(u) == r and u not in merged), key=number)
        out.append(f"- **{r.rsplit('/', 1)[-1]}**, merged in this order:")
        now = next((u for u in prs if u not in waits), None)
        for u in prs:
            word = wait_state(u, counters) if u in waits else _order_word(u, counters)
            out.append(f"  - {'▶ ' if u == now else ''}{u} — {word}")
    conflicts = [u for u, co in (counters.get("closeouts") or {}).items()
                 if str(co.get("why") or "").startswith("conflicts with main")]
    if conflicts:
        out.append(f"- {len(conflicts)} branch update(s) conflicted with main — your /prm: "
                   + ", ".join(map(pr_ref, conflicts)))
    return out


#: The heading of the PRs that waited behind a /prm-bound PR.
WAITED_HEADING = "### Waited behind your /prm"


def _hhmm(iso: str) -> str:
    """`2026-11-04T09:01Z` from an ISO time; the text itself otherwise."""
    iso = str(iso or "")
    return iso[:16] + "Z" if len(iso) >= 16 and iso[10:11] == "T" else (iso or "?")


def closed_early_lines(counters: dict) -> list[str]:
    """One line when the shift closed before `review-at:`."""
    at = counters.get("closed_early")
    if not at:
        return []
    return [f"Closed early at {_hhmm(at)}; review-at was {_hhmm(counters.get('review_at'))} "
            "— nothing was left to run, start or judge.", ""]


def waited_lines(counters: dict) -> list[str]:
    """The PRs that waited in merge order behind an earlier PR bound for the
    human's /prm: one line per library repo and set of blockers, from
    `merge_waits` at close and the refused close-outs —
    `autogalaxy: #8, #9 waited behind #7 (/prm-bound: decision-taken)` — after
    a count; and how many PRs were refused because their labels could not be
    read. Empty when there is neither."""
    cos = counters.get("closeouts") or {}
    refused = {u: co for u, co in cos.items()
               if co.get("state") == "refused" and not co.get("settled")}
    groups: dict[tuple, list[str]] = {}
    for url, info in (counters.get("merge_waits") or {}).items():
        bound = [b for b in info.get("behind") or [] if b in refused]
        if not bound:
            continue
        m = _PR_REF_RE.match(url)
        repo = m.group(1) if m else "?"
        groups.setdefault((repo, tuple(bound)), []).append(url)
    unread = [u for u, co in refused.items()
              if str(co.get("why") or "").startswith("labels unreadable")]
    if not groups and not unread:
        return []

    def num(u):
        m = _PR_REF_RE.match(u)
        return int(m.group(2)) if m else 0
    n = sum(len(v) for v in groups.values())
    out = ["", WAITED_HEADING] + ([f"- {n} PR(s) waited behind a /prm-bound PR"] if n else [])
    if unread:   # label reads that never succeeded
        out.append(f"- {len(unread)} PR(s) refused: labels unreadable (at most one read a "
                   "tick, refused after 3 misses over 15 minutes) — "
                   + ", ".join(pr_ref(u) for u in unread))
    for (repo, bound), urls in groups.items():
        whys = "; ".join(dict.fromkeys(str(refused[b].get("why") or "?").split(" — ", 1)[0]
                                       for b in bound))
        out.append(f"- {repo}: " + ", ".join(f"#{num(u)}" for u in sorted(urls, key=num))
                   + " waited behind " + ", ".join(f"#{num(b)}" for b in bound)
                   + f" (/prm-bound: {whys})")
    return out


def has_slot(counters: dict, task: str, url: str) -> bool:
    """Whether the shift's merge-slot file (as last synced into `counters`
    as `slot_holders`) shows a slot for this PR held for this task."""
    held = (counters.get("slot_holders") or {}).get(_merge_slots.pr_key(url) or url)
    return bool(held) and held.get("task") == task


def no_slot_merges(counters: dict) -> list[str]:
    """In-turn merges a worker reported with no merge slot for its task —
    each one a merge `merge-cap:` did not count."""
    closeouts = counters.get("closeouts", {})
    return [url for task, o in counters.get("outcomes", {}).items()
            for url in o.get("merged") or []
            if (closeouts.get(url) or {}).get("state") != "merged"
            and not has_slot(counters, task, url)]


def gate_why(task: str, counters: dict) -> str:
    """Why the watcher's last plan kept this task out — a claim or a held
    repo on Mind origin/main, a park in an earlier shift, or the planner's
    own reason for a named task (epic, budget, Blocked-by) — or ""."""
    gates = counters.get("backlog_gates") or {}
    for key in ("origin", "parked", "named"):
        for path, why in (gates.get(key) or {}).items():
            if Path(path).stem == task:
                return why
    return ""


def redispatch_why(task: str, counters: dict) -> str:
    """Prefer the current active claim gate, then the last dispatch refusal."""
    origin = (counters.get("backlog_gates") or {}).get("origin") or {}
    if held := origin.get(f"active/{task}.md"):
        return held
    last = max((r for r in counters.get("refusals", []) if r.get("task") == task),
               key=lambda r: r.get("last") or r.get("at") or "", default=None)
    if last:
        return f"refused {last.get('why') or last.get('class') or '?'} (last {last.get('last') or last.get('at')})"
    return "review-at came before a free session"


#: `claude agents` states for a session that has ended without succeeding. A
#: real worker in one of these with no `.done` is a crash at once — it can never
#: write one late, so it gets no grace and must not hold its lease as if
#: alive. An unknown word is still read as alive. `_orchestrator` reaps by
#: this set.
ENDED_STATES = frozenset({"failed", "error", "errored", "killed", "stopped",
                          "crashed", "cancelled", "canceled", "exited"})


def _lease_state(lease: dict, agents) -> str:
    """A held lease, as the live view words it (the digest never sees one)."""
    since = lease.get("started") or lease.get("heartbeat") or "?"
    if lease.get("stalled_since"):
        return f"blocked on a person since {lease['stalled_since']}"
    agent = lease.get("agent_id")
    if not agent:
        return f"running (pid {lease.get('pid', '?')}, since {since})"
    state = agents.state(agent) if agents is not None else None
    if state in ENDED_STATES:
        return f"ended ({state}, agent {agent}) — the next tick reaps it as a crash"
    if state == "blocked":
        return f"blocked on a person (agent {agent})"
    if state is None:
        return f"running? (agent {agent} not listed — inside the grace for a late .done)"
    return f"running (agent {agent}, {state}, since {since})"


# --- links and the two-line task entry ---------------------------------------------

#: A prompt moves at most draft/ → active/ → complete/YYYY/MM/ in a shift;
#: a few more hops are tolerated, never an unbounded walk.
MAX_MOVES = 6
_GH_URL_RE = re.compile(r"^https://github\.com/[^/\s]+/[^/\s]+/(?:issues|pull)/\d+$")


class MindLinks:
    """Where a task's Mind prompt and its work issue are, read at render time
    from the watcher's own Mind checkout: local git on its `origin/main` ref,
    which the watcher's one fetch and the Mind writer's pushes keep current.
    It makes no network call of its own.

    A prompt moves draft/ → active/ → complete/YYYY/MM/ during a shift, often
    renamed, so a `blob/main/draft/...` link would be dead by the time the
    digest is read. The prompt link here follows the moves and is pinned to a
    commit sha, so it does not go dead later. When it cannot read something
    it returns "", and the caller drops the link."""

    def __init__(self, mind=None, issue: str = "", ref: str = "origin/main", run=None):
        m = _ISSUE_RE.match(issue or "")
        self.repo = m.group(1) if m else ""
        self.mind, self.ref = (Path(mind) if mind else None), ref
        self.run = run or subprocess.run
        self._cache: dict = {}

    def _git(self, *args) -> str | None:
        """git's stdout, or None when it fails or there is no Mind checkout."""
        if self.mind is None:
            return None
        if args not in self._cache:
            try:
                res = self.run(["git", "-C", str(self.mind), *args], capture_output=True,
                               text=True, timeout=30)
                self._cache[args] = res.stdout if res.returncode == 0 else None
            except (OSError, subprocess.SubprocessError):
                self._cache[args] = None
        return self._cache[args]

    def head(self) -> str:
        """The `origin/main` sha, "" when `mind` is not a checkout of its own."""
        top = self._git("rev-parse", "--show-toplevel")
        if top is None or Path(top.strip()).resolve() != self.mind.resolve():
            return ""
        return (self._git("rev-parse", "--verify", "-q", self.ref + "^{commit}") or "").strip()

    def _renamed(self, commit: str, path: str) -> str | None:
        diff = self._git("diff", "-M", "--name-status", f"{commit}^", commit) or ""
        for line in diff.splitlines():
            parts = line.split("\t")
            if len(parts) == 3 and parts[0].startswith("R") and parts[1] == path:
                return parts[2]
        return None

    def prompt_url(self, prompt: str) -> str:
        """The prompt where it is now on `origin/main`, pinned to that sha.
        A prompt deleted without a detectable rename links to its last
        version (the deleting commit's parent). "" when it was never there."""
        head = self.head() if self.repo and prompt else ""
        if not head:
            return ""
        path = prompt
        for _ in range(MAX_MOVES):
            if self._git("cat-file", "-e", f"{head}:{path}") is not None:
                return f"{self.repo}/blob/{head}/{path}"
            # --full-history: a prompt that only lived on a merged side branch
            # (main's tree is the same with or without it) is still found.
            gone = (self._git("rev-list", "-1", "--full-history", "--no-merges", head,
                              "--", path) or "").strip()
            if not gone:
                return ""
            moved = self._renamed(gone, path)
            if moved is None:
                parent = (self._git("rev-parse", "--verify", "-q", gone + "^") or "").strip()
                return f"{self.repo}/blob/{parent}/{path}" if parent else ""
            path = moved
        return ""

    def work_issue(self, task: str, prompt: str) -> str:
        """The work repo's issue for a task that has claimed itself: the
        `- issue:` of its `active.md` section on `origin/main`, matched by the
        task name or by its `- prompt:` file name (the section's slug is the
        worker's choice and often differs). "" when there is none."""
        head = self.head()
        if not head:
            return ""
        stem = Path(prompt or "").name
        for section in re.split(r"(?m)^## ", self._git("show", f"{head}:active.md") or "")[1:]:
            name, _, body = section.partition("\n")
            keys = dict(re.findall(r"(?m)^- (issue|prompt):[ \t]*(\S+)", body))
            if name.strip() == task or (stem and Path(keys.get("prompt", "")).name == stem):
                url = keys.get("issue", "")
                return url if _GH_URL_RE.match(url) else ""
        return ""


def work_link(task: str, counters: dict, links: MindLinks | None = None) -> str:
    """What a task's title links to: its PR, else the work repo's issue
    (the one its `.done` named, else the one its claim in `active.md` names),
    else "" — the title is then plain text. Never a Mind path."""
    out = counters.get("outcomes", {}).get(task) or {}
    urls = urls_of(out)
    if urls:
        return urls[0]
    pick = counters.get("picks", {}).get(task) or {}
    return links.work_issue(task, pick.get("prompt") or "") if links is not None else ""


def label(task: str, pick: dict | None, url: str = "") -> str:
    """How a pick is named in a technical list: its title (linked to `url`,
    the work itself, when there is one), the task slug in backticks, then
    size and repos. A pick with no recorded title falls back to the bare
    slug."""
    pick = pick or {}
    title = pick.get("title")
    if not title:
        return task
    head = f"[{title}]({url})" if url else f"**{title}**"
    details = " · ".join(x for x in (pick.get("size"), ", ".join(pick.get("repos") or [])) if x)
    return f"{head} (`{task}`" + (f"; {details}" if details else "") + ")"


#: A task's outcome in plain words, read from one part of its `task_state`;
#: the first match wins. The exact state stays on the entry's second line, so
#: nothing is lost by the short form.
_PLAIN = (
    (IN_TURN_NO_SLOT, "Merged with NO merge slot — needs you"),
    ("merged", "Merged"),
    (SETTLED, "Already merged — nothing to do"),
    ("awaiting /prm — close-out refused: CI FAILED", "CI failed — needs you"),
    ("awaiting /prm — close-out refused: CI RED", "CI failed — needs you"),
    ("awaiting /prm", "Needs you — not merged unattended"),
    ("close-out running", "Still running — close-out checking it"),
    (UPDATING, "Still running — close-out updating the branch from main"),
    ("waits behind", "Waiting — merges after an earlier PR (your /prm first)"),
    ("waiting: workspace sweep unknown", "Waiting — workspace sweep unknown"),
    (UPDATED, "Branch updated from main — CI re-running"),
    (CURRENT, "Branch up to date — awaiting its merge close-out"),
    (STILL_OUT, "Still running at review time"),
    ("verdict posted", "Verdict posted"),
    ("PARKED-ON-ISSUE", "Needs you — question on the issue"),
    ("FAILED", "CI failed — needs you"),
    ("RUNNING", "CI running"),
    ("HEALTHY", "CI green — awaiting merge"),
    ("NO-CHECKS", "No CI checks — needs your merge"),
    ("UNKNOWN", "CI unknown — needs you"),
    ("parked", "Needs you — blocked on a person"),
    ("blocked on a person", "Needs you — blocked on a person"),
    ("abandoned", "Abandoned — crashed twice"),
    (NOT_REDISPATCHED, "Crashed — not re-dispatched"),
    ("killed by /kill", "Killed by /kill — waiting to be re-dispatched"),
    ("crashed", "Crashed — waiting to be re-dispatched"),
    ("ended", "Crashed"),
    ("obsolete", "Obsolete — nothing to do"),
    ("finished", "Finished — no PR or issue named"),
    ("running", "Still running"),
    ("not started", "Not started"),
    (PROPOSED, "Proposed (shadow)"),
)


def plain_outcome(state: str) -> str:
    """The first line's words for a `task_state`: merged, needs you, CI
    failed, still running. One word set per URL part, de-duplicated."""
    for prefix, word in (("dropped, still running — ", "Dropped, still running"),
                         ("dropped by /drop — ", "Dropped")):
        if state.startswith(prefix):
            rest = plain_outcome(state[len(prefix):])
            return word if rest in ("Not started", "Still running") or \
                word.endswith("running") else f"{word} — {rest}"
    words = []
    for part in state.split("; "):
        what = part.split(" — ", 1)[1] if part.startswith("http") and " — " in part else part
        word = next((w for p, w in _PLAIN if what.startswith(p)), "")
        word = word or (what[:1].upper() + what[1:])
        if word not in words:
            words.append(word)
    return " · ".join(words)


def entry_lines(task: str, pick: dict | None, state: str, tiered: bool, tier: str,
                link: str = "", *, why: str = "", extra=(), mind_url: str = "") -> list[str]:
    """One task as the human reads it: the outcome in plain words and the
    title, linked to the work itself; then a second, smaller line with the
    slug, tier, size, repos, the exact state, any `extra`, the Mind prompt
    and, last, the `why:` (`validate` reads it from the end)."""
    pick = pick or {}
    title = pick.get("title") or task
    head = f"- **{plain_outcome(state)}** — " + (f"[{title}]({link})" if link else title)
    detail = state.replace(f"{link} — ", "", 1) if link else state
    bits = [f"`{task}`"] + ([tier] if tiered else []) \
        + [x for x in (pick.get("size"), ", ".join(pick.get("repos") or [])) if x] \
        + [detail] + list(extra) + ([f"[Mind prompt]({mind_url})"] if mind_url else []) \
        + ([f"why: {why}"] if why else [])
    return [head, "  <sub>" + " · ".join(bits) + "</sub>"]


def held_leases(slot: Path) -> dict[str, dict]:
    """The leases still held in a slot — `_orchestrator.leases`, read here
    because this module must not import the orchestrator."""
    out = {}
    for f in sorted((Path(slot) / "leases").glob("*.json")):
        if f.name.endswith(_questions.SIDECAR_SUFFIX):
            continue   # a parked worker's question sidecar, never a lease
        try:
            lease = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(lease, dict):
            out[f.stem] = lease
    return out


# --- the review table ----------------------------------------------------------

REVIEW_HEADING = "### Review table"
#: The table's groups, by the human's next action, most urgent first. A task
#: sits in exactly one: the most urgent of its PRs' groups.
G_MERGE, G_ANSWER, G_FIX, G_BLOCKED, G_RUNNING, G_DONE, G_PROPOSED = range(7)
REVIEW_GROUPS = ("Merge: your /prm", "Answer: question on the issue",
                 "Fix: CI failed or crashed", "Blocked or not started", "Still running",
                 "Done", "Proposed (shadow)")
#: A `plain_outcome` word's group; the first prefix that matches wins. An
#: unknown word goes to Merge: it fails toward the human's attention. The
#: digest is written at `review-at:` and the late sweep never closes a PR
#: out ("what arrives late waits for /prm"), so a PR whose CI is still
#: running, or held on an unknown workspace sweep, is the human's /prm too.
#: Only a close-out at work and a worker still out are "still running".
_GROUP_OF = (
    ("Merged with NO merge slot", G_MERGE),
    ("Merged", G_DONE), ("Already merged", G_DONE), ("Verdict posted", G_DONE),
    ("Finished", G_BLOCKED),
    ("CI failed", G_FIX), ("Abandoned", G_FIX), ("Crashed", G_FIX), ("Killed", G_FIX),
    ("Needs you — question", G_ANSWER), ("Needs you — blocked", G_ANSWER),
    ("Needs you — not merged", G_MERGE), ("Waiting — merges after", G_MERGE),
    ("CI green", G_MERGE), ("No CI checks", G_MERGE), ("CI unknown", G_MERGE),
    ("CI running", G_MERGE), ("Waiting — workspace sweep", G_MERGE),
    ("Still running", G_RUNNING),
    ("Obsolete", G_BLOCKED), ("Not started", G_BLOCKED),
    ("Proposed", G_PROPOSED),
)
#: The CI word that ends an UPDATED or CURRENT state (`… CI on new head FAILED`).
_TRAILING_CI_RE = re.compile(r"\bCI (?:on new head )?([A-Z][A-Z-]*)\s*$")
#: The CI words that send a PR to Fix.
_CI_RED = ("FAILED", "RED")
#: The prefixes `task_state` puts on a task the human dropped by `/drop`.
_DROPPED = ("dropped, still running — ", "dropped by /drop — ")
#: A note longer than this is cut, with an ellipsis.
NOTE_MAX = 90
_WORK_REF_RE = re.compile(r"^https://github\.com/[^/\s]+/([^/\s]+)/(?:pull|issues)/(\d+)")
_URL_PART_RE = re.compile(r"; (?=https?://)")


def work_ref(url: str) -> str:
    """`repo#n` for a GitHub PR or issue URL; the URL itself otherwise."""
    m = _WORK_REF_RE.match(url or "")
    return f"{m.group(1)}#{m.group(2)}" if m else (url or "?")


def _cell(text: str) -> str:
    """Text safe in a Markdown table cell: one line, `<` and `>` as entities
    (GitHub would read them as HTML), pipes escaped once."""
    text = " ".join(str(text or "").split()).replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"(?<!\\)\|", r"\\|", text)


def _group_of(word: str) -> int:
    return next((g for p, g in _GROUP_OF if word.startswith(p)), G_MERGE)


def _trailing_ci(what: str) -> str:
    """The CI word an UPDATED or CURRENT state ends on, or ""."""
    if not what.startswith((UPDATED, CURRENT)):
        return ""
    m = _TRAILING_CI_RE.search(what)
    return m.group(1) if m else "UNKNOWN"


def _part_group(what: str) -> int:
    """One part of a task's state as a review group. A branch updated from
    main (or already up to date) is judged by its CI word: red is Fix, any
    other is the human's /prm."""
    ci = _trailing_ci(what)
    if ci:
        return G_FIX if ci in _CI_RED else G_MERGE
    return _group_of(plain_outcome(what))


def _state_parts(state: str) -> list[tuple[str, str]]:
    """A `task_state` as (url, what) per URL it names; ("", state) when it
    names none."""
    parts = []
    for part in _URL_PART_RE.split(state):
        if part.startswith("http") and " — " in part:
            url, what = part.split(" — ", 1)
            parts.append((url, what))
        else:
            parts.append(("", part))
    return parts


def _part_note(url: str, what: str) -> str:
    """The short reason one part of a task's state gives, or ""."""
    if what.startswith("awaiting /prm — close-out refused: "):
        why = what[len("awaiting /prm — close-out refused: "):]
        return refusal_class(why).split(" — ", 1)[0]
    if what.startswith("PARKED-ON-ISSUE"):
        return f"question on {work_ref(url)}" if url else "question on the issue"
    if what.startswith("waits behind"):
        return ""   # the Work cell says "after repo#m"
    for head in ("not started — skipped: ", "not started — refused: ",
                 NOT_REDISPATCHED + ": ", "obsolete (premise check): "):
        if what.startswith(head):
            return what[len(head):].split(" — ", 1)[0]
    if what.startswith(IN_TURN_NO_SLOT):
        return "merged with NO merge slot"
    if what.startswith(("parked", "blocked on a person")):
        return "blocked on a person"
    ci = _trailing_ci(what)
    if ci:
        return ("branch updated" if what.startswith(UPDATED) else "branch up to date") \
            + f", CI {ci}"
    if what.startswith("RUNNING"):
        return "CI still running"
    if what.startswith("waiting: workspace sweep unknown"):
        return "workspace sweep unknown"
    if what.startswith("finished, no PR or issue named"):
        return "finished, no PR or issue named"
    return plain_outcome(what)


def merge_ordered(prs: list[str], waits: dict) -> list[str]:
    """A task's PRs in merge order: as its `.done` named them, except that a
    PR waiting behind another of them comes after it."""
    out: list[str] = []

    def place(u, seen=()):
        if u in out or u in seen:
            return
        for b in (waits.get(u) or {}).get("behind") or []:
            if b in prs:
                place(b, (*seen, u))
        out.append(u)
    for u in prs:
        place(u)
    return out


def review_row(task: str, counters: dict, state: str, tier: str,
               links: MindLinks | None = None) -> dict:
    """One task as a review-table row: its group, the Task, Tier, Work and
    Note cells, and how many open PRs it leaves for the human."""
    pick = counters.get("picks", {}).get(task) or {}
    out = (counters.get("outcomes") or {}).get(task) or {}
    dropped = next((p for p in _DROPPED if state.startswith(p)), "")
    parts = _state_parts(state[len(dropped):])
    group = min((_part_group(what) for _, what in parts), default=G_MERGE)
    # A dropped task is Blocked, unless a part of it still needs the human:
    # a merge with no slot, or an open PR to merge or fix.
    if dropped and group not in (G_MERGE, G_FIX):
        group = G_BLOCKED
    waits = counters.get("merge_waits") or {}
    prs = merge_ordered(list(out.get("prs") or []), waits)
    work = []
    for url in prs + list(out.get("issues") or []):
        ref = f"[{_cell(work_ref(url))}]({url})"
        behind = (waits.get(url) or {}).get("behind") or []
        work.append(ref + (" after " + ", ".join(map(work_ref, behind)) if behind else ""))
    notes = (["dropped by /drop"] if dropped else []) + [
        n for url, what in parts for n in [_part_note(url, what)] if n]
    note = "; ".join(dict.fromkeys(notes))
    if len(note) > NOTE_MAX:
        note = note[:NOTE_MAX - 1].rstrip() + "…"
    title = _cell(pick.get("title") or task)
    mind_url = links.prompt_url(pick.get("prompt") or "") if links else ""
    done = set(out.get("merged") or []) | set(out.get("verdicts") or []) \
        | settled_prs(counters)
    return {"task": task, "group": group,
            "cells": [f"[{title}]({mind_url})" if mind_url else title,
                      _cell(tier) if tier and tier != "?" else "—",
                      "<br>".join(work) or "—", _cell(note) or "—"],
            "open_prs": sum(1 for u in prs if "/pull/" in u and u not in done)}


def _count_line(rows: list[dict]) -> str:
    n = [sum(1 for r in rows if r["group"] == g) for g in range(len(REVIEW_GROUPS))]
    prs = sum(r["open_prs"] for r in rows if r["group"] == G_MERGE)
    words = (f"{n[G_MERGE]} to /prm" + (f" ({prs} PR{'s' if prs != 1 else ''})" if prs else ""),
             f"{n[G_ANSWER]} to answer", f"{n[G_FIX]} to fix",
             f"{n[G_BLOCKED]} blocked or not started", f"{n[G_RUNNING]} still running",
             f"{n[G_DONE]} done", f"{n[G_PROPOSED]} proposed")
    return " · ".join(w for g, w in enumerate(words) if n[g])


def review_table_lines(rows: list[dict]) -> list[str]:
    """The `### Review table`: a count line, then one table of every named
    task and backlog pick, grouped by the human's next action (a bold row
    per group, empty groups left out) and numbered 1…N straight through, so
    a reply can say "prm 1–4, 6"."""
    out = [REVIEW_HEADING]
    if not rows:
        return out + ["Nothing to review — no tasks this shift.", ""]
    out += [_count_line(rows), "", "| # | Task | Tier | Work | Note |", "|---|---|---|---|---|"]
    n = 0
    for g, name in enumerate(REVIEW_GROUPS):
        group = [r for r in rows if r["group"] == g]
        if not group:
            continue
        out.append(f"| | **{name}** | | | |")
        for r in group:
            n += 1
            out.append(f"| {n} | " + " | ".join(r["cells"]) + " |")
    return out + [""]


def _line(task: str, counters: dict, tier: str, health, links: MindLinks | None = None,
          why: str = "", lease: dict | None = None) -> str:
    state, tiered = task_state(task, counters, health, lease=lease)
    pick = counters.get("picks", {}).get(task)
    mind_url = links.prompt_url((pick or {}).get("prompt") or "") if links else ""
    again = counters.get("redispatched", {}).get(task, 0)
    return "\n".join(entry_lines(task, pick, state, tiered, tier,
                                 work_link(task, counters, links), why=why,
                                 extra=[f"re-dispatched {again}×"] if again else [],
                                 mind_url=mind_url))


def _packet(task: str, slot: Path, counters: dict) -> str:
    proof = slot / PROOFS_DIR / f"{task}.md"
    if proof.is_file():
        return proof.read_text(encoding="utf-8").strip()
    prs = urls_of(counters.get("outcomes", {}).get(task)) or ["no PR"]
    return (f"#### {task} — {prs[0]}\n"
            "- claim: not supplied — the worker wrote no proof packet\n"
            "- not checked: everything; read the PR itself\n"
            "- revert: see the PR")


# --- For /prm (M1, PyAutoBrain#770) -------------------------------------------

FOR_PRM_HEADING = "### For /prm"
FOR_PRM_NONE = "- none: no judge maintenance PR this shift"
_EVIDENCE_RE = re.compile(r"^Evidence:\n```json\n(.*?)\n```", re.M | re.S)
#: The worker's line in the PR body: `Before → after: <before> → <after> (<url>)`.
_BEFORE_AFTER_RE = re.compile(r"Before\s*(?:→|->)\s*after\**\s*:\**\s*(.+)$", re.M | re.I)


def before_figure(prompt_text: str) -> str:
    """The before figure of a generated maintenance prompt, from its evidence
    block: `seconds`, `median_s` or `p50_s` (its own, else its first timing
    row's), then `ratio`, then the census reason; "" when it has none."""
    m = _EVIDENCE_RE.search(prompt_text or "")
    try:
        ev = json.loads(m.group(1)) if m else {}
    except ValueError:
        ev = {}
    if not isinstance(ev, dict):
        return ""
    rows = [ev] + [r for r in ev.get("rows") or [] if isinstance(r, dict)]
    for r in rows:
        for k in ("seconds", "median_s", "p50_s"):
            v = r.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return f"{v:g} s"
    for r in rows:
        v = r.get("ratio")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return f"x{v:g}"
    return str(ev.get("reason") or "").strip()[:120]


def after_figure(body: str | None) -> str:
    """The after figure from a PR body's `Before → after:` line: what follows
    its last arrow; "not in the PR body" without one; "unread" when the body
    could not be read."""
    if body is None:
        return "unread"
    m = _BEFORE_AFTER_RE.search(body)
    if not m:
        return "not in the PR body"
    tail = re.split(r"→|->", m.group(1))
    return tail[-1].strip()[:160] or "not in the PR body"


def for_prm_lines(brief: dict, counters: dict, tiers: dict, slot, mind,
                  body=None) -> list[str]:
    """The "For /prm" block of a maintenance shift's digest: one line per
    task whose tier is `judge` and which has an open PR — the PR, the
    prompt's `Source-key:`, the before figure from the finding and the after
    figure from the PR body (`body`, default `pr_body`). [] for any other
    brief. It never breaks the digest: a failed read says "unread"."""
    if not _brief.maintenance_line(brief):
        return []
    body = body or pr_body
    picks = counters.get("picks", {})
    paths = {Path(p).stem: p for p in _brief.tasks_of(_brief.maintenance_view(brief))}
    merged = {m["url"] for m in merged_prs(counters)} | settled_prs(counters)
    out = []
    for task, o in (counters.get("outcomes") or {}).items():
        if _brief.is_multi(brief) and picks.get(task, {}).get("process") != "homeostasis":
            continue
        tier = (tiers or {}).get(task) or picks.get(task, {}).get("tier") or "?"
        if tier != "judge":
            continue
        prs = [u for u in o.get("prs") or [] if "/pull/" in u and u not in merged
               and u not in (o.get("merged") or [])]
        if not prs:
            continue
        text = ""
        rel = paths.get(task) or picks.get(task, {}).get("prompt") or ""
        f = _brief._resolve(Path(mind), rel) if (mind and rel) else None
        if f is not None:
            text = f.read_text(encoding="utf-8", errors="replace")
        key = _brief.source_key(text) or "?"
        before = before_figure(text) or "?"
        for url in prs:
            try:
                after = after_figure(body(url))
            except Exception:  # noqa: BLE001 — never break the digest
                after = "unread"
            out.append(f"- [{pr_ref(url)}]({url}) · {key} · before: {before} · "
                       f"after: {after}")
    return [FOR_PRM_HEADING, ""] + (out or [FOR_PRM_NONE]) + [""]


def _memo(health):
    """`health`, read once per URL."""
    seen: dict = {}

    def once(url):
        if url not in seen:
            seen[url] = health(url)
        return seen[url]
    return once


HOME_DIGEST = "### Homeostasis digest"
HOME_LINK = "[Homeostasis digest](#homeostasis-digest)"


def _homeostasis_page() -> str:
    """The dashboard's `<repo>/<folder>/` on the Pages base, from
    `config/policy.yaml` `board: homeostasis_page:`; its section on the Brain
    board when that cannot be read."""
    try:
        import yaml
        policy = Path(__file__).resolve().parents[3] / "config" / "policy.yaml"
        page = yaml.safe_load(policy.read_text(encoding="utf-8"))["board"]["homeostasis_page"]
        return page if re.fullmatch(r"[\w.-]+/[\w-]+/", page) else "PyAutoBrain/#homeostasis"
    except Exception:  # noqa: BLE001 — a link never breaks the digest
        return "PyAutoBrain/#homeostasis"


def _deferral_summary(record: str) -> str:
    """Count findings in the writer's report, never the separate task list."""
    report = record.partition("\n## Digest")[0].partition("## Maintenance\n")[2]
    skipped = report.partition("### Skipped by the writer (")[2]
    expected, _, entries = skipped.partition(")\n")
    entries = entries.split("\n#", 1)[0].splitlines()
    listed = sum(line.startswith("- ") and line != "- none" for line in entries)
    if str(listed) != expected:
        return "The original list of deferred findings is unavailable or incomplete."
    reasons = {}
    for line in entries:
        match = re.search(r"\): deferred — (?:(judge|glance) )?cap \d+ reached", line)
        chat = re.search(r"\): deferred — \d+ \w+ task\(s\) for a chat filed", line)
        if match or chat:
            tier = "chat" if chat else match[1] or "overall"
            reasons[tier] = reasons.get(tier, 0) + 1
    if not reasons:
        return "No findings were recorded as deferred by a filing limit."
    labels = {"judge": "changes needing human review", "glance": "routine changes",
              "overall": "all new work", "chat": "tasks for a chat"}
    return " ".join(f"The limit on {labels[tier]} deferred {count} "
                    f"{'finding' if count == 1 else 'findings'}."
                    for tier, count in reasons.items())


_KNOWN_RX = re.compile(r"^- (\S+): (\d+) finding\(s\) wait for it; met in (\d+) shift", re.M)


def _known_causes(record: str) -> list[str]:
    """One line per cause a draft already covers (the writer's `### Known
    causes`), with how many shifts have met it; [] when there are none."""
    report = record.partition("\n## Digest")[0].partition("## Maintenance\n")[2]
    body = report.partition("\n### Known causes (")[2].split("\n#", 1)[0]
    out = []
    for path, n, shifts in _KNOWN_RX.findall(body):
        if n == "0":
            continue
        met = f" Met in {shifts} shift{'' if shifts == '1' else 's'} so far." \
            if shifts != "0" else ""
        out.append(f"Known cause: {n} finding{'' if n == '1' else 's'} "
                   f"wait{'s' if n == '1' else ''} for `{path}`.{met}")
    return out


def _maintenance_evidence(packet: str) -> str:
    """Use explicit worker evidence, never infer recovery from a merge."""
    if not packet or "the worker wrote no proof packet" in packet:
        return "No proof supplied."
    fields = {}
    for k, value in re.findall(r"^- (claim|before/after|not checked):[ \t]*(.+)$",
                               packet, re.M | re.I):
        fields.setdefault(k.lower(), _clip(value, 180))
    claim = fields.get("claim")
    # Older verdicts often put the reason and Growth attribution outside the claim.
    title = packet.splitlines()[0].partition(" — ")[2].split(" (https://")[0]
    if not claim and title.lower().startswith("verdict:"):
        claim = _clip(title, 150)
    parts = [claim] if claim else []
    growth = re.search(r"^- (.*?\bGrowth task\b[^\n]*)", packet, re.I | re.M)
    if growth and "growth task" not in (claim or "").lower():
        parts.append(_clip(growth[1], 150))
    if "before/after" in fields:
        parts.append("Before and after: " + fields["before/after"])
    if "not checked" in fields:
        parts.append("Still to check: " + fields["not checked"])
    return " · ".join(parts) or "See the proof packet for details."


def homeostasis_lines(brief, counters, rows, states, packets, record, issue):
    """Project the existing review rows into a read-only maintenance summary."""
    view = _brief.maintenance_view(brief)
    if view is None:
        return []
    mixed = _brief.is_multi(brief)
    named = {Path(path).stem for path in _brief.tasks_of(view)}
    picks = counters.get("picks") or {}
    # The actual dispatch owns costs. Use the brief only for unpicked work.
    mine = {task for task, pick in picks.items()
            if not mixed or pick.get("process") == "homeostasis"}
    selected = mine | (named - picks.keys())
    ordered = sorted(rows, key=lambda row: row["group"])
    own = [(n, row) for n, row in enumerate(ordered, 1) if row["task"] in selected]
    decisions = [str(n) for n, row in own if row["group"] in (G_MERGE, G_ANSWER, G_FIX)]
    attempted = {task for task in mine if not picks[task].get("proposed")}
    finished = attempted.intersection(counters.get("outcomes") or {})
    complete = sum(row["group"] == G_DONE for _, row in own)
    lines = [HOME_DIGEST, "",
             f"{len(selected)} selected · {len(attempted)} attempted · "
             f"{len(finished)} reported an outcome · {complete} marked done."]
    if decisions:
        lines.append("Needs your attention in the [shared review table](#review-table): "
                     + ", ".join(decisions) + ".")
    if mixed and (named & picks.keys()) - mine:
        lines.append("Some named tasks lack Homeostasis ownership and were excluded.")
    lines.append("")
    for n, row in own:
        task = row["task"]
        title, _, work, note = row["cells"]
        status = plain_outcome(states[task])
        outcome = (counters.get("outcomes") or {}).get(task) or {}
        if status == "Verdict posted" and not outcome.get("prs"):
            status = "Investigation reported without a PR"
        elif note not in ("—", status):
            status += " · " + note
        lines.append(f"- **{status}** · {title} (row {n})")
        if work != "—":
            lines.append("  - " + work.replace("<br>", ", "))
        if task in attempted and row["group"] != G_RUNNING:
            lines.append("  - " + _maintenance_evidence(packets.get(task, "")))
    merges = [m for m in merged_prs(counters) if m["task"] in mine]
    if merges:
        automatic = sum(m["actor"] in ("in-turn-autonomous", "unattended-watcher")
                        for m in merges)
        lines += ["", f"Merged PRs: {len(merges)} ({automatic} unattended). "
                  "Recovery still needs an independent check."]
    totals = process_totals(counters, brief)["homeostasis"]
    usage = [u for u in (counters.get("usage") or {}).values()
             if u.get("task") in mine and u.get("kind") in PROCESS_USAGE_KINDS]
    measured = {u["task"] for u in usage if u["kind"] == "worker"}
    incomplete = attempted - measured or any(
        u.get("total") is None or u.get("pending") or u.get("unreadable") for u in usage)
    cost = f"Sessions: {totals['sessions']} · {totals['tokens']:,} tokens"
    if incomplete:
        cost = "Usage incomplete" + (f" ({cost} recorded)" if usage else "")
    else:
        limit = _process_limits(brief, counters)[1]["homeostasis"]["tokens"]
        if limit:
            cost += f" of {limit:,} ({totals['tokens'] / limit:.1%})"
    forecast = process_forecast(counters, brief)["homeostasis"]
    estimate = f"{forecast} min" if isinstance(forecast, (float, int)) else "unavailable"
    known = [x for line in _known_causes(record) for x in (line, "")]
    lines += ["", _deferral_summary(record), "", *known,
              f"{cost} · Review estimate: {estimate}. Actual review time unavailable.", ""]
    links = ["[Proof packets](#proof-packets)"]
    if _GH_URL_RE.fullmatch(issue or ""):
        links.append(f"[Shift issue]({issue})")
        owner = issue.split("/")[3].lower()
        if re.fullmatch(r"[a-z0-9-]+", owner):
            links.append(f"[Homeostasis dashboard](https://{owner}.github.io/{_homeostasis_page()})")
    if mixed:
        links.append("[Full Auto digest](#digest)")
    return lines + [" · ".join(links), ""]


def recovery_lines(record: str, mind) -> list[str]:
    """`### Recovery`: where each incident of the brief's `## Recovery` stands now, or
    [] when it has none. From the local `origin/main`: no Heart, no network."""
    body = record.partition("\n## Recovery\n")[2].split("\n## ", 1)[0]
    ids = re.findall(r"^- \*\*(hi-[\w-]+)\*\*", body, re.M)
    other, now = body.count("\n- **Not recorded**: "), {}
    try:
        import _incidents as inc  # noqa: E402 — only when a brief names an incident
        import _mind_writer  # noqa: E402
        text = _mind_writer._main_text(Path(mind), inc.JSONL) if ids and mind else None
        now = {r[inc.KEY]: inc.summary(r) for r in inc.parse(text or "")[0]}
    except Exception:  # noqa: BLE001 — never break the digest
        pass
    out = []
    for rid in ids:
        s = {k: _questions.sanitise(re.sub(r"[<>\[\]`|*]", " ", v), 300) for k, v in now.get(rid, {}).items()}
        out.append(f"- {rid}: {s['stage']}, {s['failing']}. Owner: {s['owner']}. Next: "
                   f"{s['next']}" if s else
                   f"- {rid}: not in the record on main. See the brief's Recovery section.")
    if other:
        out.append(f"- {other} RED reason(s) without a record: see the brief's Recovery section.")
    return ["### Recovery", "", *out, ""] if out else []


def build(brief: dict, slot: Path, counters: dict, *, tiers: dict | None = None,
          health=None, issue: str = "", mind=None, body=None, record: str = "") -> str:
    """The `## Digest` block for one shift, as Markdown. `mind` is the
    watcher's Mind checkout, read locally for the prompt links."""
    tiers = tiers or {}
    health = _memo(health or pr_health)   # the table and the entries read it once
    try:   # the slot file is the merge evidence; fresh at build time
        counters = {**counters, "slot_holders": _merge_slots.holders(slot)}
    except (_merge_slots.MergeSlotError, OSError):
        pass
    picks = counters.get("picks", {})
    named = [Path(p).stem for p in _brief.tasks_of(brief)]
    # A carried-over task the human already merged is named once, in the
    # carry-over line, never as an entry or an empty proof packet.
    backlog = [t for t in picks if t not in named and not is_settled(t, counters)]

    lines = [DIGEST_HEADING, ""]
    # The process this shift ran as (physiology-life p3); with several
    # process blocks, each with its share (p6a), and a section per process
    # below the counters (`process_lines`).
    lines += [f"{PROCESS_PREFIX}{_brief.process_label(brief)}.", ""]
    # A maintenance brief (Phase 14.3) is named as one: its goal line.
    maint = _brief.maintenance_line(brief)
    lines += [maint, "", HOME_LINK, ""] if maint else []
    lines += closed_early_lines(counters)
    # The one notice of the shift's parked questions: no @mention mid-shift,
    # one line here; the asks live in the inbox.
    inbox = [x for x in [_questions.inbox_line(counters, Path(slot).name, mind)]
             + _questions.unfiled_lines(counters) if x]
    lines += inbox + [""] if inbox else []
    links = MindLinks(mind, issue)
    # A worker still out at review-at keeps its lease.
    held = {t: l for t, l in held_leases(slot).items() if l.get("state") != "parked"}
    # The review table: every named task and backlog pick (a settled
    # carry-over is in neither, so it is left out here too).
    rows = []
    states = {}
    for t in named + backlog:
        tier = tiers.get(t, picks.get(t, {}).get("tier", "?"))
        state, _ = task_state(t, counters, health, lease=held.get(t))
        states[t] = state
        rows.append(review_row(t, counters, state, tier, links))
    lines += review_table_lines(rows)
    try:   # a maintenance shift's judge PRs, with before and after (M1)
        lines += for_prm_lines(brief, counters, tiers, slot, mind, body=body)
    except Exception as e:  # noqa: BLE001 — never break the digest
        lines += [FOR_PRM_HEADING, "", f"- unread: {type(e).__name__}: {e}"[:200], ""]
    lines += ["### Brief work"]
    lines += [_line(t, counters, tiers.get(t, picks.get(t, {}).get("tier", "?")), health, links,
                    lease=held.get(t)) for t in named] or [NO_PICKS]
    lines += ["", "### Backlog picks"]
    lines += [_line(t, counters, tiers.get(t, picks[t].get("tier", "?")), health, links,
                    why=picks[t].get("why") or "NOT RECORDED", lease=held.get(t))
              for t in backlog] or [NO_PICKS]
    lines += backlog_gate_lines(counters)
    lines += merge_order_lines(counters)
    lines += waited_lines(counters)

    started = [t for t in named + backlog
               if t in counters.get("outcomes", {}) or t in counters.get("parked", [])
               or t in counters.get("abandoned", [])
               or t in counters.get("pending_redispatch", [])]
    packets = {t: _packet(t, slot, counters) for t in started}
    lines += [""]
    lines += homeostasis_lines(brief, counters, rows, states, packets, record, issue)
    lines += recovery_lines(record, mind)
    lines += ["### Proof packets"]
    lines += ["\n\n".join(packets.values())
              or (NO_PACKETS_SHADOW if _brief.is_shadow(brief) else NO_PICKS)]

    values = counter_values(brief, counters)
    ral = ral_packet_lines(slot)
    sent = _ral_sent(slot)
    if sent:   # the shared packet ledger counts what submit sessions sent (phase 5)
        values["packets-sent"] = max(int(values.get("packets-sent") or 0), sent)
    lines += ["", "### Counters"]
    if _brief.is_shadow(brief):
        lines.append(f"{SHADOW_COUNTERS} · review-minutes-planned: {values['review-minutes-planned']}")
        lines.append(SHADOW_CHECKIN)
    else:
        lines += [f"- {k}: {values[k]}" for k in COUNTERS]
        # Right after `review-minutes-planned` (COUNTERS' last): what the
        # dispatched tasks were estimated to cost, beside the budget. Not in
        # COUNTERS, so a digest written before it still validates.
        lines.append(f"- review-minutes-forecast: {values['review-minutes-forecast']}")
        lines += cap_lines(counters)
        lines += ["", WORKERS_HEADING] + (worker_lines(counters, links) or [NO_PICKS])
        lines += ["", REFUSALS_HEADING] + (refusal_lines(counters) or [NO_PICKS])
        lines += sweep_lines(counters)
    lines += process_lines(brief, counters, mind=mind)
    lines += ral
    lines += report_lines(slot)
    lines += reflex_lines(slot)
    lines += interventions_lines(slot, brief=brief, counters=counters)
    lines += identity_lines(counters)
    # The readiness pass's count is the digest's last line.
    try:
        import _ready  # noqa: E402 — deferred: it imports the batch conductor
        lines += _ready.digest_lines(counters)
    except Exception as e:  # noqa: BLE001 — never break the digest
        if "rulings" in counters:
            lines += ["", f"Readiness pass failed: the digest could not read it "
                          f"({type(e).__name__}: {e})"[:240]]
    return "\n".join(lines) + "\n"


def _ral_module():
    phys = str(Path(__file__).resolve().parents[2] / "physiology")
    if phys not in sys.path:
        sys.path.append(phys)
    import _ral_packet  # noqa: E402
    return _ral_packet


def ral_packet_lines(slot) -> list[str]:
    """The RAL packets section (phase 5): parked packets awaiting the human's
    /go, submitted ones, refusals made before any submit, and what the
    shared ledger charged. Nothing for a shift with no packets. Not in
    `SECTIONS`, so a digest written before it validates."""
    try:
        return _ral_module().digest_lines(Path(slot))
    except Exception as e:  # noqa: BLE001 — never break the digest
        return ["", "### RAL packets", f"- unread: {type(e).__name__}: {e}"[:200]]


def _ral_sent(slot) -> int:
    try:
        return int(_ral_module().summary(Path(slot)).get("sent") or 0)
    except Exception:  # noqa: BLE001
        return 0


SWEEP_HEADING = "### Workspace sweep"
#: The prefix of the close-out refusal a sweep block gives: red, or unknown.
SWEEP_RED_WHY = "workspace sweep "


def _sweep_own(sweep: dict, at: str) -> dict | None:
    """The run the shift's own dispatch started (`_sweep.own_run`)."""
    import _sweep  # noqa: E402 — deferred: the digest builds without it
    return _sweep.own_run({"runs": sweep.get("runs") or []}, at)


def sweep_lines(counters: dict) -> list[str]:
    """The shift-end cloud sweep: the shift's own dispatch and its run, what
    the latest green sweep verified per library, and a red sweep's block,
    refusals and bug draft. The digest is never held for the sweep. Nothing
    when the sweep is off."""
    sweep, disp = counters.get("sweep") or {}, counters.get("sweep_dispatch") or {}
    if not sweep and not disp:
        return []
    out = []
    if disp:
        if not disp.get("ok"):
            out.append(f"- sweep not dispatched ({disp.get('error') or '?'}) — run it from chat")
        else:
            own = _sweep_own(sweep, disp.get("at", ""))
            if own is None:
                out.append(f"- sweep dispatched at {disp.get('at', '?')}, not yet listed")
            elif own.get("status") != "completed":
                out.append(f"- sweep running: {own.get('url')}")
            else:
                out.append(f"- this shift's sweep finished: {own.get('conclusion') or '?'} — "
                           f"{own.get('url')}")
    read = sweep.get("read") or {}
    if read.get("at") and not read.get("ok"):
        out.append(f"- sweep runs unreadable at {read['at']} ({read.get('error') or '?'}); "
                   "the last known state is below")
    if sweep.get("error"):
        out.append(f"- sweep state could not be worked out: {sweep['error']}")
    green = sweep.get("green") or {}
    run = green.get("full_sweep_run_id") or green.get("id") or "?"
    for lib, sha in (green.get("verified") or {}).items():
        out.append(f"- {lib}: workspaces verified through `{sha}` (run {run})")
    blk = sweep.get("block")
    if blk:
        repos = ", ".join((["every library, chain and workspace repo"]
                           if blk.get("everything") else [])
                          + list(blk.get("repos") or [])) or "?"
        refused = [pr_ref(pr) for pr, co in (counters.get("closeouts") or {}).items()
                   if str(co.get("why") or "").startswith(SWEEP_RED_WHY)]
        draft = f"`{blk['draft']}`" if blk.get("draft") else "not filed yet"
        if blk.get("kind") == "unknown":
            held = [pr_ref(pr) for pr in sorted(counters.get("sweep_waits") or {})]
            out.append(f"- {blk.get('why')} — blocked: {repos}; PRs waiting: "
                       f"{', '.join(held) or 'none'}; PRs refused: "
                       f"{', '.join(refused) or 'none'}")
        else:
            out.append(f"- {blk.get('why')} — blocked: {repos}; PRs refused: "
                       f"{', '.join(refused) or 'none'}; bug draft: {draft}")
    cleared = sweep.get("cleared")
    if cleared:
        out.append(f"- red sweep {cleared.get('url')} cleared by /clear-sweep "
                   f"({cleared.get('by', '?')}, {cleared.get('at', '?')})")
    if not out:
        out.append("- no sweep run known yet")
    return ["", SWEEP_HEADING] + out


_REPORT_WORDS = {
    "skipped": "note: Mind ledger op skipped",
    "set-aside": "warning: Mind ledger op set aside, not committed",
    "conflict": "warning: CONFLICT — Mind ledger op set aside, not committed",
    "held": "warning: Mind ledger op held pending, retried every tick",
    "withheld": "warning: Mind ledger op withheld with its task, not committed",
    # A set-aside whose `needs` is mechanical: already true on main.
    "mechanical": "note: Mind ledger op set aside (mechanical — already true on main, "
                  "no action)",
}


def report_line(e: dict) -> str:
    """One `ledger/report.jsonl` entry as a digest or late line."""
    kind = "mechanical" if (e.get("kind") == "set-aside"
                            and e.get("needs") == "mechanical") else e.get("kind")
    head = _REPORT_WORDS.get(kind, f"warning: Mind ledger {e.get('kind')}")
    where = f" (`ledger/set_aside/{e.get('file')}`)" if e.get("kind") in (
        "set-aside", "conflict", "withheld") else ""
    note = (f" — `{e.get('task')}`'s complete record is already on main"
            if e.get("record") == "on-main" else "")
    return (f"- {head} — {e.get('op') or '?'} {e.get('path') or '?'}: {e.get('why')}"
            f"{where}{note}")


def report_lines(slot: Path) -> list[str]:
    """Every note, set-aside, conflict and held op the one Mind writer reported
    this shift (`ledger/report.jsonl`) — never only in tick.log. Nothing when
    there is none."""
    f = Path(slot) / "ledger" / "report.jsonl"
    out = []
    for line in (f.read_text(encoding="utf-8").splitlines() if f.is_file() else ()):
        try:
            out.append(report_line(json.loads(line)))
        except ValueError:
            continue
    return [""] + out if out else []


REFLEXES_HEADING = "### Reflexes"
#: The Reflexes section when none fired.
NO_REFLEXES = "- none fired"


def reflex_lines(slot: Path) -> list[str]:
    """Autonomic (master orchestrator)'s reflexes that fired this shift: one line
    per `anomaly` event in `events.jsonl`, at its time (physiology-life p4,
    report only). `- none fired` for a shift that has an event file and
    none; nothing for a slot with no event file (a digest built outside a
    watcher). Not in `SECTIONS`, so a digest written before it validates."""
    f = Path(slot) / "events.jsonl"
    if not f.is_file():
        return []
    out = []
    for raw in f.read_bytes().split(b"\n")[:-1]:
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("kind") == "anomaly":
            at = str(e.get("at") or "")
            out.append(f"- {at[11:16] + 'Z' if len(at) >= 16 else '?'} {e.get('line') or ''}")
    return ["", REFLEXES_HEADING] + (out or [NO_REFLEXES])


INTERVENTIONS_HEADING = "### Interventions"
#: Autonomic (master orchestrator)'s intervention record in a slot
#: (`agents/physiology/_attention.INTERVENTIONS_FILE`).
INTERVENTIONS_FILE = "interventions.jsonl"
#: The table's columns. `ruling` is left blank for the human: right, wrong or
#: should have asked.
INTERVENTIONS_COLUMNS = ("row", "reflex", "action", "outcome", "draft", "ruling")
#: An intervention file larger than this is not read: the current shift's
#: gets a one-line notice instead of the table, an earlier one is skipped.
_INTERVENTIONS_READ_MAX = 1_000_000
#: The longest a table cell may be (`_attention.FIELD_MAX`), and the most rows
#: the table shows; the rest are one "+N more" line.
INTERVENTIONS_CELL_MAX = 200
INTERVENTIONS_ROWS_MAX = 20
#: The repeat finding reads at most this many earlier slots, the newest by name.
INTERVENTIONS_SLOTS_MAX = 30


def _intervention_rows(slot: Path) -> tuple[list[dict], int]:
    """A slot's intervention rows, and the file's size in bytes when it is too
    large to read (else 0). A missing or unreadable file is no row; a line that
    is not a JSON object, or is nested too deep to parse, is skipped."""
    f = Path(slot) / INTERVENTIONS_FILE
    try:
        size = f.stat().st_size
        if size > _INTERVENTIONS_READ_MAX:
            return [], size
        raw = f.read_bytes()
    except OSError:
        return [], 0
    rows = []
    for line in raw.split(b"\n"):
        try:
            r = json.loads(line) if line.strip() else None
        except (ValueError, RecursionError):
            continue
        if isinstance(r, dict):
            rows.append(r)
    return rows, 0


def _clip(text, limit: int = INTERVENTIONS_CELL_MAX) -> str:
    text = " ".join(str(text if text is not None else "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


#: The column a multi-process shift's Interventions table adds (p6a): the
#: process of the pick a row is about, or `shift` when no pick is involved.
INTERVENTIONS_PROCESS_COLUMN = "process"
INTERVENTIONS_NO_PICK = "shift"


def _intervention_process(row: dict, picks: dict) -> str:
    """The process of the pick an intervention row is about: the subject of
    its anomaly key (`anomaly:<reflex>:<subject>:<since>`) when that is a
    pick, else `INTERVENTIONS_NO_PICK`."""
    parts = str(row.get("anomaly") or "").split(":")
    pick = picks.get(parts[2]) if len(parts) > 2 else None
    return (pick.get("process") if isinstance(pick, dict) else None) or INTERVENTIONS_NO_PICK


def interventions_lines(slot: Path, *, brief: dict | None = None,
                        counters: dict | None = None) -> list[str]:
    """Autonomic (master orchestrator)'s interventions this shift, as a table
    the human rules on row by row (physiology-life p5a), then a finding for
    each source key also intervened on in an earlier shift under the same
    orchestrator home (the newest `INTERVENTIONS_SLOTS_MAX` earlier slots):
    its fix is overdue. Each cell is clipped and the table shows at most
    `INTERVENTIONS_ROWS_MAX` rows. A file too large to read is a one-line
    notice. Nothing when the shift has no row. Not in `SECTIONS`, so a digest
    written before it validates. A shift with several process blocks
    (`brief`) adds a `process` column: the process of the pick a row is
    about (`counters` picks), or `shift`."""
    rows, too_large = _intervention_rows(slot)
    if too_large:
        return ["", INTERVENTIONS_HEADING,
                f"- interventions file too large ({too_large} bytes) — read "
                f"`{INTERVENTIONS_FILE}` in the slot"]
    if not rows:
        return []
    multi = _brief.is_multi(brief)
    picks = (counters or {}).get("picks") or {}
    columns = INTERVENTIONS_COLUMNS[:1] + ((INTERVENTIONS_PROCESS_COLUMN,) if multi else ()) \
        + INTERVENTIONS_COLUMNS[1:]
    out = ["", INTERVENTIONS_HEADING,
           "| " + " | ".join(columns) + " |",
           "|" + "---|" * len(columns)]
    for i, r in enumerate(rows[:INTERVENTIONS_ROWS_MAX], 1):
        action = r.get("action")
        action = ", ".join(map(str, action)) if isinstance(action, list) else action
        cells = [r.get("row") or i] + ([_intervention_process(r, picks)] if multi else []) \
            + [r.get("reflex"), action, r.get("outcome"), r.get("draft"), ""]
        out.append("| " + " | ".join(_cell(_clip(c)) for c in cells) + " |")
    if len(rows) > INTERVENTIONS_ROWS_MAX:
        out.append(f"- +{len(rows) - INTERVENTIONS_ROWS_MAX} more in `{INTERVENTIONS_FILE}`")
    keys = list(dict.fromkeys(str(r["source_key"]) for r in rows if r.get("source_key")))
    if keys:
        here = Path(slot)
        seen: dict[str, list[str]] = {k: [] for k in keys}
        try:
            others = sorted(d for d in here.parent.iterdir()
                            if d.is_dir() and d.name < here.name)[-INTERVENTIONS_SLOTS_MAX:]
        except OSError:
            others = []
        for d in others:
            have = {str(r.get("source_key")) for r in _intervention_rows(d)[0]}
            for k in keys:
                if k in have:
                    seen[k].append(d.name)
        for k in keys:
            if seen[k]:
                n = len(seen[k]) + 1
                out.append(f"- finding: `{_clip(k).replace('`', '')}` intervened on in {n} "
                           f"shifts (this one and {', '.join(seen[k][-3:])}) — its fix "
                           "is overdue")
    return out


def identity_lines(counters: dict) -> list[str]:
    """The watcher's App identity failed, so its GitHub writes were held —
    never made under the human's own gh auth instead."""
    auth = counters.get("github_auth") or {}
    if not auth.get("error"):
        return []
    return ["", f"- warning: GitHub writes held — the watcher's App token could not be "
                f"had on {auth.get('ticks', 1)} tick(s), {auth.get('first', '?')} to "
                f"{auth.get('last', '?')}: {auth['error']}"]


#: The words a park hold's reason carries before the time its 15 minutes end
#: (ruling d, amended 2026-11-24): `repo X held by T (parked) until 08:48Z`.
PARK_HOLD_WORDS = " (parked) until "
#: Every park hold's reason carries one of these after its holder's name
#: (`_orchestrator.park_hold_suffix`): the digest lists them apart.
PARK_HOLD_MARKS = (" (parked) until ", " (parked: ", " (answered: ")
#: A question id in a hold's reason (`waiting on Q17 in your inbox`).
_QID_RE = re.compile(r"\bQ\d+\b")


def backlog_gate_lines(counters: dict) -> list[str]:
    """What the planner's gates kept out of the backlog dip (AUTONOMY.md "M2
    rulings"), as of the watcher's last tick. Not bullets: a `- ` line in
    this section is read as a pick and must carry a `why:`."""
    gates = counters.get("backlog_gates") or {}
    out = []
    if gates.get("queue_stop"):
        out.append("Backlog dip stopped: queue.md is empty, so the shift took the "
                   "brief's named tasks only.")
    origin = gates.get("origin") or {}
    closed = {p: w for p, w in origin.items() if w.endswith(FAIL_CLOSED)}
    park_held = {p: w for p, w in origin.items() if w.startswith("repo ")
                 and any(m in w for m in PARK_HOLD_MARKS) and p not in closed}
    repo_held = {p: w for p, w in origin.items() if w.startswith("repo ") and p not in closed
                 and p not in park_held}
    claimed = sorted(p for p in origin
                     if p not in closed and p not in repo_held and p not in park_held)

    def names(paths):
        return (", ".join(f"`{Path(a).stem}`" for a in paths[:SUMMARY_NAMES])
                + (f" +{len(paths) - SUMMARY_NAMES} more" if len(paths) > SUMMARY_NAMES
                   else ""))
    if claimed:
        out.append(f"Claimed on Mind origin/main: {len(claimed)} draft(s) excluded — the "
                   "canonical checkout still shows them in draft/: " + names(claimed))
    if closed:
        out.append(f"Mind origin/main could not be read: {len(closed)} draft(s) not picked "
                   f"(fail closed) — {next(iter(closed.values()))[5:]}: "
                   + names(sorted(closed)))
    # Backlog drafts and generated (maintenance) drafts apart (M8,
    # PyAutoBrain#772); counters from before the split count all as backlog.
    generated = set(gates.get("origin_generated") or [])
    for kind, held in (("backlog", {p: w for p, w in repo_held.items()
                                    if p not in generated}),
                       ("maintenance", {p: w for p, w in repo_held.items()
                                        if p in generated})):
        if held:
            out.append(f"Repo claimed on Mind origin/main: {len(held)} {kind} draft(s) "
                       "skipped — "
                       + "; ".join(f"`{Path(p).stem}` ({w.split(' in active.md')[0]})"
                                   for p, w in sorted(held.items())[:SUMMARY_NAMES]))
    if park_held:
        out.append(f"Repo held by this shift's park on a question: {len(park_held)} draft(s) "
                   "wait for it — "
                   + "; ".join(f"`{Path(p).stem}` ({w})"
                               for p, w in sorted(park_held.items())[:SUMMARY_NAMES]))
    parked = gates.get("parked") or {}
    if parked:
        # The inbox's word on each, by Q-id, so "why wasn't X picked" answers
        # itself; a park with no inbox entry names none.
        inboxed = {p: w for p, w in parked.items() if _QID_RE.search(w)}
        out.append(f"Parked on a question by an earlier shift: {len(parked)} draft(s) not "
                   "startable until answered (name one in a brief to start it again): "
                   + ", ".join(f"`{Path(p).stem}`" + (f" ({inboxed[p]})" if p in inboxed else "")
                               for p in sorted(parked)[:SUMMARY_NAMES])
                   + (f" +{len(parked) - SUMMARY_NAMES} more" if len(parked) > SUMMARY_NAMES
                      else ""))
    resumed = gates.get("resumed") or {}
    if resumed:
        out.append(f"Released by an answer in your inbox: {len(resumed)} task(s) back at "
                   "their old standing — " + "; ".join(
                       f"`{t}` ({', '.join(v.get('ids') or [])} answered)"
                       for t, v in sorted(resumed.items())[:SUMMARY_NAMES]))
    # Each waits for the shift that may restart it (#741 / #762); an entry
    # written before `waits_for` existed is #741's, the next ordinary shift.
    every = gates.get("answered_deferred") or {}
    for waits, why in (("ordinary", "a maintenance shift runs only its own work "
                                    "(human ruling 2026-11-28)"),
                       ("maintenance", "a dev shift runs a generated prompt only when "
                                       "it names it (human decision 2026-11-29)")):
        deferred = {t: v for t, v in every.items()
                    if ((v or {}).get("waits_for") or "ordinary") == waits}
        if not deferred:
            continue
        out.append(f"Answered, left for the next {waits} shift: {len(deferred)} task(s) — "
                   f"{why}; the answer stays in your inbox — " + "; ".join(
                       f"`{t}` ({', '.join(v.get('ids') or [])} answered)"
                       for t, v in sorted(deferred.items())[:SUMMARY_NAMES])
                   + (f" +{len(deferred) - SUMMARY_NAMES} more"
                      if len(deferred) > SUMMARY_NAMES else ""))
    carried = counters.get("carried_in") or {}
    done = [u for u in carried.get("prs") or [] if u in settled_prs(counters)]
    left = [u for u in carried.get("prs") or [] if u not in done]

    def names(urls):
        return ", ".join(urls[:SUMMARY_NAMES]) + (
            f" +{len(urls) - SUMMARY_NAMES} more" if len(urls) > SUMMARY_NAMES else "")
    if left:
        out.append(f"Carried over from {carried['from']}: {len(left)} late PR(s) "
                   "closed out under this shift's grant — " + names(left))
    if done:
        out.append(f"Carried over from {carried['from']}: {len(done)} PR(s) you had already "
                   "merged — nothing to do — " + names(done))
    again = counters.get("inshift_released") or {}
    if again:
        out.append(f"Restarted in-shift after an answer: {len(again)} task(s) — "
                   + "; ".join(f"`{t}` ({', '.join(i for r in rs for i in r.get('ids') or [])})"
                               for t, rs in sorted(again.items())[:SUMMARY_NAMES]))
    bare = gates.get("witness_absent") or []
    if bare:
        out.append(f"No Witness: {len(bare)} draft(s) not dipped — a shift dips only "
                   "witnessed drafts; declare a Witness: to make one pickable: "
                   + names(bare))
    reach = gates.get("scoped_reach") or []
    if reach:
        out.append(f"Backlog reach: {len(reach)} unqueued draft(s) not "
                   "dipped — beyond queue.md only small single-repo tasks: " + names(reach))
    # One line per queued epic ledger: what it gave the shift, or why
    # nothing. `· ` rather than an indent: an indented line would read as the
    # continuation of the pick above it.
    epics = gates.get("queued_epics") or []
    if epics:
        out.append("Queued epics:")
        out += [f"· {line}" for line in epics]
    absent = gates.get("lane_absent") or []
    if absent:
        out.append(f"Lane absent: {len(absent)} draft(s) excluded — no valid `Lane:`, "
                   "and an unattended pick fails closed: "
                   + ", ".join(f"`{Path(a).stem}`" for a in absent))
    return [""] + out if out else []


# --- per-worker exits, GitHub merges, tokens ------------------------------------

WORKERS_HEADING = "### Workers"
#: A worker's exit path is words joined by `/` — `spawned/crashed`,
#: `spawned/parked/late/finished`. `launch-failed` stands alone: no session
#: started. `ended` is a parked worker that ended without a `.done`.
#: `killed` is a worker the human stopped by `/kill`: it is re-dispatched
#: as a crash is, but it is not a crash, so it is not in `CRASH_WORDS`.
CRASH_WORDS = ("crashed", "launch-failed")


def worker_lines(counters: dict, links: MindLinks | None = None) -> list[str]:
    """One line per worker the shift started (or failed to start)."""
    picks = counters.get("picks", {})
    out = []
    for w in counters.get("workers", []):
        url = work_link(w["task"], counters, links)
        line = f"- {label(w['task'], picks.get(w['task']), url)} ({w.get('key') or '?'}): " \
               + "/".join(w.get("exits") or ["spawned"])
        if w.get("missing_done"):
            code = w.get("returncode")
            line += " — no .done marker" + (f" (CLI exit {code})" if type(code) is int else "")
        if w.get("stalled_s"):
            line += f" — blocked {round(w['stalled_s'] / 60)} min"
        out.append(line)
    events = int(counters.get("event_comments") or 0)
    if events:
        # Needs-you event comments have their own cap, 5 + 1 a shift, and
        # are not pushes for the finding above.
        out.append(f"- needs-you event comments: {events} (at most 5 + 1 a shift)")
    return out


REFUSALS_HEADING = "### Refusals"
#: Refusal reasons that carry a running figure, keyed by their class so one
#: refusal is one entry however the figure moves.
_REFUSAL_CLASSES = (
    (re.compile(r"^(token-budget \d+) spent\b"), r"\1 spent"),
    (re.compile(r"^(token-budget \d+): \d+ committed \+ (\d+) reserved per worker"),
     r"\1: committed + \2 reserved per worker would pass it"),
    (re.compile(r"^token usage unavailable\b"), "token usage unavailable"),
    # A process's own token share (physiology-life p6b).
    (re.compile(r"^([a-z]+ token share \d+) spent\b"), r"\1 spent"),
    (re.compile(r"^([a-z]+ token share \d+): \d+ committed \+ (\d+) reserved per worker"),
     r"\1: committed + \2 reserved per worker would pass it"),
    (re.compile(r"^spawn failed\b"), "spawn failed"),
    # Close-out refusals, so the event stream's `cls` is stable. The
    # public-name check's wording is `bin/public_names.py` `reason`'s.
    (re.compile(r"^public name added/renamed\b"), "public name added or renamed: a human /prm"),
    (re.compile(r"^public-name check could not tell\b"),
     "public-name check could not tell: a human /prm"),
    (re.compile(r"^PR carries the decision-taken label\b"), "decision-taken label"),
    (re.compile(r"^token spend \d+ \(committed\) reached (\S+× token-budget \d+)"),
     r"token spend reached \1"),
)
#: Refusals whose reason is the shift's, not the task's — summarised in one
#: line for every task they held back.
SHIFT_WIDE_RE = re.compile(r"^(max-workers \d+ reached|max-sessions \d+ reached"
                           r"|token-budget \d+|token usage unavailable)")
#: Tasks a summary line names before `+N more`.
SUMMARY_NAMES = 8


def refusal_class(why: str) -> str:
    """The stable part of a refusal reason: the reason with its running
    figure (tokens spent, committed) dropped; any other reason as it is."""
    for rx, label in _REFUSAL_CLASSES:
        m = rx.match(why or "")
        if m:
            return m.expand(label)
    return why or "?"


def note_refusals(counters: dict, refused: list[dict], at: str) -> None:
    """Record one tick's refusals: one entry per (task, reason class), with
    its count, first and last time and the latest full reason."""
    index = {(r.get("task"), r.get("class") or refusal_class(r.get("why", ""))): r
             for r in counters.setdefault("refusals", [])}
    for r in refused:
        cls = refusal_class(r.get("why", ""))
        old = index.get((r.get("task"), cls))
        if old is None:
            old = {"task": r.get("task"), "class": cls, "count": 0, "at": at}
            counters["refusals"].append(old)
            index[(r.get("task"), cls)] = old
        # An entry with no `count` stands for one refusal.
        old.update(why=r.get("why", ""), last=at, count=int(old.get("count", 1)) + 1)


def refusal_lines(counters: dict) -> list[str]:
    """Every spawn the watcher refused: one line per task and reason class,
    with how many ticks refused it, from when to when, and the latest figure
    where the reason carries one; every shift-wide reason (`max-workers`,
    `max-sessions`, a token reason) is one line for all the tasks it held
    back. Entries recorded one per tick fold into the same lines."""
    seen: dict[tuple[str, str], dict] = {}
    for r in counters.get("refusals", []):
        cls = r.get("class") or refusal_class(r.get("why", "?"))
        k = (r.get("task", "?"), cls)
        e = seen.setdefault(k, {"n": 0, "first": r.get("at", "?"), "last": "", "why": ""})
        e["n"] += int(r.get("count") or 1)
        e["last"] = max(e["last"], r.get("last") or r.get("at") or "")
        e["why"] = r.get("why", "") or e["why"]
    out, capped = [], {}
    for (task, cls), e in seen.items():
        if SHIFT_WIDE_RE.match(cls):
            c = capped.setdefault(cls, {"tasks": [], "n": 0, "first": e["first"], "last": "",
                                        "why": ""})
            c["tasks"].append(task)
            c["n"] += e["n"]
            c["first"] = min(c["first"], e["first"])
            if e["last"] >= c["last"]:
                c["why"] = e["why"]
            c["last"] = max(c["last"], e["last"])
            continue
        tail = f"{e['n']}× from {e['first']}" + (
            f" to {e['last']}" if e["last"] and e["last"] != e["first"] else "")
        if e["why"] and e["why"] != cls:
            tail += f" (last: {e['why']})"
        out.append(f"- {task} — {cls} — {tail}")
    for cls, c in capped.items():
        names = ", ".join(c["tasks"][:SUMMARY_NAMES]) + (
            f" +{len(c['tasks']) - SUMMARY_NAMES} more" if len(c["tasks"]) > SUMMARY_NAMES else "")
        out.append(f"- {cls} — {len(c['tasks'])} task(s) waited: {names} — "
                   f"{c['n']}× from {c['first']}"
                   + (f" to {c['last']}" if c["last"] and c["last"] != c["first"] else "")
                   + (f" (last: {c['why']})" if c["why"] and c["why"] != cls else ""))
    return out


def cap_lines(counters: dict) -> list[str]:
    """A cap the human lowered (or raised back) by `/cap` this shift, one line
    each: `merge-cap 2 → 1 (/cap by <login> at 18:02Z)`. Not a counter
    column, so the pilot rows keep their shape."""
    out = []
    for key, ov in sorted((counters.get("caps") or {}).items()):
        if not isinstance(ov, dict):
            continue
        at = str(ov.get("at") or "")
        out.append(f"- cap override: {key} {ov.get('brief', '?')} → {ov.get('value', '?')} "
                   f"(/cap by {ov.get('by', '?')} at {at[11:16] + 'Z' if len(at) >= 16 else at})")
    return out


def workers_crashed(counters: dict) -> int:
    """Workers whose exit path holds a crash (or whose launch failed); a slot
    with no per-worker exits recorded falls back to its crash tally."""
    workers = counters.get("workers") or []
    if not workers:
        return counters.get("crashes", 0)
    return sum(1 for w in workers if any(x in CRASH_WORDS for x in w.get("exits") or []))


def merged_prs(counters: dict) -> list[dict]:
    """The shift's PRs that are merged, with GitHub's `mergedBy` and the merge
    actor. GitHub decides where it was read at `review-at:` (`github`, with
    `in_window`: merged at or before `review-at:`); a PR it could not say
    about falls back to what the watcher recorded (`.done` / close-out)."""
    gh_all = counters.get("github", {})
    closeouts = counters.get("closeouts", {})
    settled = settled_prs(counters)
    out = []
    for task, o in counters.get("outcomes", {}).items():
        for url in o.get("prs") or o.get("merged") or []:
            if url in settled:  # already merged when first seen, reported under carry-over
                continue
            gh = gh_all.get(url)
            recorded = url in (o.get("merged") or [])
            if not (gh.get("in_window") if gh is not None else recorded):
                continue
            co = closeouts.get(url, {})
            actor = ("unattended-watcher" if co.get("state") == "merged"
                     else "in-turn-autonomous" if recorded else "unknown")
            by = (gh or {}).get("mergedBy") or (co.get("github") or {}).get("mergedBy") or ""
            out.append({"url": url, "task": task, "mergedBy": by, "actor": actor})
    return out


def token_parts(counters: dict) -> dict:
    """The shift's tokens by component and by session kind. `measured` is what
    was read; `total` is that sum only when every session was measured, else
    None (written `null` / `unmeasured`, never 0), with the sessions named in
    `unmeasured` — never read, or `UNREADABLE_READS` failed reads in a row."""
    parts = {"total": 0, "measured": 0, "input": 0, "output": 0, "cache_creation": 0,
             "cache_read": 0, "subagents": 0, "workers": 0, "closeouts": 0,
             "unmeasured": []}
    for key, u in sorted((counters.get("usage") or {}).items()):
        if u.get("total") is None or u.get("unmeasured"):
            parts["unmeasured"].append(key)
        if u.get("total") is None:
            continue
        parts["measured"] += int(u["total"])
        for k in ("input", "output", "cache_creation", "cache_read", "subagents"):
            parts[k] += int(u.get(k) or 0)
        parts["closeouts" if u.get("kind") == "closeout" else "workers"] += int(u["total"])
    if not counters.get("usage"):
        parts["measured"] = parts["workers"] = int(counters.get("tokens", 0) or 0)
    parts["total"] = None if parts["unmeasured"] else parts["measured"]
    return parts


def counter_values(brief: dict, counters: dict) -> dict:
    """Every digest counter's value, from the brief and `counters.json`."""
    budget = brief.get("token-budget", {}).get("value", "?")
    parts = token_parts(counters)
    tokens = (f"unknown of {budget} ({parts['measured']} measured)"
              if parts["total"] is None else f"{parts['measured']} of {budget}")
    # Close-outs may pass the budget but count against it (AUTONOMY.md):
    # their share is named, and so is an overrun.
    over = str(budget).isdigit() and parts["measured"] > int(budget)
    extra = ([f"close-outs {parts['closeouts']}"] if parts["closeouts"] else []) \
        + ([f"over budget by {parts['measured'] - int(budget)}"] if over else []) \
        + ([f"cache-read {parts['cache_read']}"] if parts["cache_read"] else []) \
        + ([f"{len(parts['unmeasured'])} session(s) unmeasured"] if parts["unmeasured"] else [])
    values = {"merges": len(merged_prs(counters)), "workers-crashed": workers_crashed(counters),
              "tokens": tokens + (f" ({'; '.join(extra)})" if extra else ""),
              "review-minutes-planned": brief.get("review-minutes", {}).get("value", "?"),
              "review-minutes-forecast": review_forecast(counters)}
    for key, field in LATER_COUNTERS.items():
        values[key] = counters.get(field, 0)
    return values


def review_forecast(counters: dict) -> int | str:
    """The shift's review-minute forecast: the summed per-task estimate
    (sizing `effective_review_minutes`, kept on each pick by `pick_record`) of
    the tasks it dispatched. A shadow proposal ran nothing and is not counted;
    a dispatched pick recorded without an estimate (before PyAutoBrain#758)
    makes the sum unknowable — `-`, never a partial sum read as the whole."""
    total = 0
    for pick in (counters.get("picks") or {}).values():
        if pick.get("proposed"):
            continue
        minutes = pick.get("review_minutes")
        if not isinstance(minutes, (int, float)):
            return NOT_APPLICABLE
        total += minutes
    return total


#: The usage rows a process's totals count: its picks' workers and their
#: PRs' close-outs. Attention sessions are the shift's own (their
#: sub-budget is carved out of the whole), never a process's.
PROCESS_USAGE_KINDS = ("worker", "closeout", "review")


def process_totals(counters: dict, brief: dict | None) -> dict:
    """{process: {share, picks, sessions, tokens, merges}} for each of the
    brief's process blocks (physiology-life p6a): one block at share 100
    for a brief without `processes:`. A pick counts for the process its
    record names (`pick_record`'s `process`; every pick is the one block's
    in a single-process slot); `sessions` and `tokens` are its worker and
    close-out `usage` rows, `merges` its tasks' merged PRs."""
    blocks = _brief.processes_of(brief or {})
    only = next(iter(blocks)) if len(blocks) == 1 else None
    out = {n: {"share": b["share"], "picks": 0, "sessions": 0, "tokens": 0, "merges": 0}
           for n, b in blocks.items()}
    picks = counters.get("picks") or {}

    def of(task) -> str | None:
        return only or (picks.get(task) or {}).get("process")

    for task in picks:
        if of(task) in out:
            out[of(task)]["picks"] += 1
    for u in (counters.get("usage") or {}).values():
        p = u.get("process") or of(u.get("task"))
        if p in out and u.get("kind") in PROCESS_USAGE_KINDS:
            out[p]["sessions"] += int(u.get("kind") in ("worker", "review"))
            out[p]["tokens"] += int(u.get("total") or 0)
    for pr in merged_prs(counters):
        process = of(pr["task"])
        if process in out:
            out[process]["merges"] += 1
    return out


def process_forecast(counters: dict, brief: dict | None) -> dict:
    """{process: its picks' summed review-minute estimate} (`review_forecast`
    per process block; ruling 4: review-minutes stay one budget for the
    shift, each process's forecast shown against it)."""
    blocks = _brief.processes_of(brief or {})
    only = next(iter(blocks)) if len(blocks) == 1 else None
    out: dict = {n: 0 for n in blocks}
    for pick in (counters.get("picks") or {}).values():
        p = only or pick.get("process")
        if pick.get("proposed") or p not in out or out[p] == NOT_APPLICABLE:
            continue
        minutes = pick.get("review_minutes")
        out[p] = out[p] + minutes if isinstance(minutes, (int, float)) else NOT_APPLICABLE
    return out


#: The heading of one process's section, in a digest of a shift with several
#: process blocks (physiology-life p6a). Not in `SECTIONS`.
PROCESS_SECTION_PREFIX = "### Process: "


#: The heading of an Adaptation-only shift's steps section (phase 15d).
ADAPTATION_SECTION = "### Adaptation steps"


#: The heading of a Remodelling-only shift's reviews.
REVIEWS_SECTION = "### Remodelling reviews"
#: {process with read-only reviews: its heading in a shift that runs nothing else}.
REVIEW_SECTIONS = {_brief.REMODELLING: REVIEWS_SECTION,
                   _brief.REFLECTION: "### Reflection reviews"}


def review_lines(brief: dict, counters: dict, process: str = _brief.REMODELLING) -> list[str]:
    """What each review a process's block names found, or why it did not run. A
    shadow shift runs none."""
    import _reviews  # noqa: E402 — deferred: it imports `_brief`
    try:
        if process == _brief.REFLECTION:
            return _reviews.reflection.digest_lines(brief, counters, _reviews.plain, _reviews._cost)
        return _reviews.digest_lines(brief, counters)
    except Exception as e:  # noqa: BLE001 — never break the digest
        return [f"- the reviews could not be listed: {type(e).__name__}"]


def review_errors(text: str) -> list[str]:
    """Each review the record's brief names has one line, and only in its own
    process's section. `text` is the whole record."""
    import process_reflection  # noqa: E402
    import process_remodelling  # noqa: E402
    import _reviews  # noqa: E402
    try:
        brief = _brief.parse(text)["brief"] or {}
    except _brief.BriefError:
        return []   # a digest on its own, with no brief to hold it to
    digest, errors = text.partition("\n" + DIGEST_HEADING)[2], []
    for process, names, read in (
        (_brief.REMODELLING, process_remodelling.named(brief),
         lambda part: [r["name"] for r in _reviews.read_lines(part)]),
        (_brief.REFLECTION, process_reflection.named(brief), _reviews.reflection.read_names),
    ):
        ours, everywhere = read(review_section(text, process)), read(digest)
        title = _brief.PROCESSES[process]["display"]
        errors += [f"digest: review {name} has {ours.count(name)} line(s) in {title}'s section "
                   f"and {everywhere.count(name)} in all — expected one"
                   for name in names if (ours.count(name), everywhere.count(name)) != (1, 1)]
    return errors


def review_section(text: str, process: str = _brief.REMODELLING) -> str:
    """One process's own part of a record's digest: its process section, or the
    reviews of a shift that runs nothing else."""
    out, inside = [], False
    label = PROCESS_SECTION_PREFIX + _brief.PROCESSES[process]["label"]
    for line in text.partition("\n" + DIGEST_HEADING)[2].splitlines():
        if re.match(r"#{1,3} ", line):
            inside = line == REVIEW_SECTIONS[process] or line.startswith(label + " — ")
        elif inside:
            out.append(line)
    return "\n".join(out)


def step_state(url: str, counters: dict) -> str:
    """A results PR's state in words, from the MERGE state the watcher
    already read at review-at (`counters["github"]`, `gh pr view --json
    state,mergedAt,mergedBy` of the PRs its workers named), never from its
    checks: a green PR is not a merged one. Unread is said, never guessed."""
    gh = (counters.get("github") or {}).get(url)
    state = str((gh or {}).get("state") or "").upper()
    if state == "MERGED":
        return (f"merged {gh.get('mergedAt') or '?'} by {gh.get('mergedBy') or '?'} — "
                "resume it at your /prm")
    if state == "OPEN":
        return "open — waits for your /prm merge"
    if state == "CLOSED":
        return "closed unmerged — the step row is yours to decide"
    return "merge state unread — not counted merged"


def adaptation_lines(brief: dict, counters: dict, mind=None) -> list[str]:
    """Adaptation's lines (phase 15d): `digest_line` per named campaign (read
    from the boards beside `mind`; none without one) and one line per step
    this shift picked, with its results PR's `step_state`. No network call."""
    if not _brief.campaigns_of(brief):
        return []
    out = []
    if mind is not None:
        import process_adaptation  # noqa: E402 — `_brief` put the physiology directory on the path
        try:
            line = process_adaptation.PROCESS.digest_line(brief, Path(mind))
        except Exception as e:  # noqa: BLE001 — never break the digest
            line = f"Adaptation: boards unread ({type(e).__name__})"
        out += [f"- {x}" for x in line.splitlines() if x]
    for task, pick in (counters.get("picks") or {}).items():
        if not pick.get("step"):
            continue
        prs = [u for u in ((counters.get("outcomes") or {}).get(task) or {}).get("prs") or []
               if "/pull/" in u]
        out.append(f"- step {task}: " + ("; ".join(f"{u} — {step_state(u, counters)}"
                                                    for u in prs)
                                         or "no results PR"))
    return out


def _process_limits(brief, counters):
    import _allocate  # noqa: E402 — physiology-life p6b; `_brief` put its directory on the path
    moves = [m for m in counters.get("reallocations") or [] if isinstance(m, dict)]
    base = _allocate.ceilings(brief, _allocate.totals_of(brief))
    eff = _allocate.effective(base, moves)
    return base, eff, moves


def process_lines(brief: dict, counters: dict, mind=None) -> list[str]:
    """One section per process block, for a shift with more than one: its
    share, picks, sessions, tokens, merges and review-minute forecast
    against the shift's one review-minutes budget, and Adaptation's
    `adaptation_lines` in its section. A single-process shift has no
    sections, so its digest is unchanged — except an Adaptation-only one,
    which gets its steps section."""
    if not _brief.is_multi(brief):
        steps = adaptation_lines(brief, counters, mind)
        out = ["", ADAPTATION_SECTION] + steps if steps else []
        for name, heading in REVIEW_SECTIONS.items():
            reviews = review_lines(brief, counters, name)
            out += ["", heading] + reviews if reviews else []
        return out
    totals = process_totals(counters, brief)
    forecast = process_forecast(counters, brief)
    budget = brief.get("review-minutes", {}).get("value", "?")
    picks = counters.get("picks") or {}
    import _allocate  # noqa: E402
    base, eff, moves = _process_limits(brief, counters)
    # Workers started per process, as the session ceiling counts them (a
    # failed launch is none; a dry shift's stub workers have no usage row).
    started: dict = {}
    for w in counters.get("workers") or []:
        p = (picks.get(w.get("task")) or {}).get("process")
        if p and not str(w.get("key") or "").startswith("launch-"):
            started[p] = started.get(p, 0) + 1
    import _reviews  # noqa: E402 — deferred: it imports `_brief`
    started.update({p: _reviews.launched(counters, p) for p in REVIEW_SECTIONS})
    out = []
    for name, t in totals.items():
        label = _brief.PROCESSES[name]["label"] if name in _brief.PROCESSES else name
        mine = [task for task, p in picks.items() if p.get("process") == name]
        out += ["", f"{PROCESS_SECTION_PREFIX}{label} — share {t['share']}%",
                f"- picks: {t['picks']}" + (f" ({', '.join(mine)})" if mine else ""),
                f"- sessions: {t['sessions']}", f"- tokens: {t['tokens']}",
                f"- merges: {t['merges']}",
                f"- review-minutes-forecast: {forecast.get(name, 0)} of the shift's {budget}"]
        if name in eff:
            # Ceilings against spend (physiology-life p6b): the share's
            # ceiling, after the allocator's moves.
            out.append("- ceilings: " + ", ".join(
                f"{k} {'unbounded' if eff[name][k] is None else eff[name][k]}"
                + (f" (share {base[name][k]})" if eff[name][k] != base[name][k] else "")
                for k in _allocate.KINDS)
                + f" — spent: sessions {started.get(name, 0)}, tokens {t['tokens']}, "
                  f"merges {t['merges']}")
        # One row per allocator move, in the section of the process it moved to.
        out += [f"- reallocated #{m.get('n', '?')}: {m.get('amount', '?')} {m.get('kind', '?')} "
                f"from {m.get('from', '?')} (idle) at {m.get('at', '?')} — no total raised"
                for m in moves if m.get("to") == name]
        if name == _brief.ADAPTATION:
            out += adaptation_lines(brief, counters, mind)
        if name in REVIEW_SECTIONS:
            out += review_lines(brief, counters, name)
    unassigned = len(merged_prs(counters)) - sum(t["merges"] for t in totals.values())
    if unassigned:
        out.extend(["", f"Unassigned merges across the shift: {unassigned}"])
    return out


#: The machine-readable pilot ledger: one JSON line per shift, keyed by `slot`
#: and amended in place (`amended: true`) by a late arrival — never a second
#: line. `pilot.md` is its render (`pilot_md_row`).
PILOT_JSONL = "batches/pilot/pilot.jsonl"


def pilot_record(slot_name: str, brief: dict, counters: dict, *, amended: bool = False) -> dict:
    """The shift's one `pilot.jsonl` row. Shadow merges are the human's (None)."""
    shadow = _brief.is_shadow(brief)
    v = counter_values(brief, counters)
    stall = sum(float(w.get("stalled_s") or 0) for w in counters.get("workers", []))
    cells = {k: v[k] for k in COUNTERS if k not in ("tokens", "review-minutes-planned")}
    if shadow:
        cells["merges"] = None
    return {
        "slot": slot_name, "mode": "shadow" if shadow else "live",
        "review-minutes-planned": v["review-minutes-planned"],
        # Nothing dispatched in a shadow shift: no forecast to compare.
        "review-minutes-forecast": NOT_APPLICABLE if shadow else v["review-minutes-forecast"],
        # The human's development minutes: theirs to fill on a shadow row
        # (None → `?`); a live row's human cost is the review alone.
        "dev-minutes-actual": None if shadow else NOT_APPLICABLE,
        "counters": cells,
        "tokens": token_parts(counters),
        "merged": [] if shadow else merged_prs(counters),
        "workers": [{"task": w["task"], "key": w.get("key"),
                     "exits": "/".join(w.get("exits") or ["spawned"]),
                     "stall_minutes": round(float(w.get("stalled_s") or 0) / 60)}
                    for w in counters.get("workers", [])],
        "stall_minutes": round(stall / 60),
        "amended": amended,
    }


def pilot_md_row(record: dict) -> str:
    """`pilot.md`'s row for one `pilot.jsonl` record; the human's cells are `?`."""
    cells = {**record["counters"], "slot": record["slot"], "mode": record["mode"],
             "review-minutes-planned": record["review-minutes-planned"],
             # A record written before PyAutoBrain#758 has neither cell.
             "review-minutes-forecast": record.get("review-minutes-forecast", NOT_APPLICABLE),
             "dev-minutes-actual": record.get("dev-minutes-actual",
                                              None if record["mode"] == "shadow"
                                              else NOT_APPLICABLE),
             "tokens": record["tokens"]["total"]}
    if cells["tokens"] is None:
        cells["tokens"] = "unmeasured"
    human = PILOT_HUMAN + (PILOT_HUMAN_SHADOW if record["mode"] == "shadow" else ())
    return "| " + " | ".join("?" if c in human or cells.get(c) is None else str(cells[c])
                             for c in PILOT_COLUMNS) + " |\n"


def pilot_row(slot_name: str, brief: dict, counters: dict) -> str:
    """One `batches/pilot/pilot.md` row; the human's cells land as `?`."""
    return pilot_md_row(pilot_record(slot_name, brief, counters))


# --- validate ------------------------------------------------------------------

def _sections(text: str) -> dict[str, list[str]]:
    body = text[text.index(DIGEST_HEADING) + len(DIGEST_HEADING):]
    nxt = body.find("\n## ")
    body = body if nxt < 0 else body[:nxt]
    out: dict[str, list[str]] = {}
    current = None
    for line in body.splitlines():
        if line.startswith("### "):
            current = line.strip()
            out[current] = []
        elif current is not None:
            out[current].append(line)
    return out


def _items(lines: list[str]) -> list[str]:
    """A section's bullets, each joined with its indented continuation lines
    (the second line of a two-line entry)."""
    items: list[str] = []
    for line in lines:
        if line.startswith("- "):
            items.append(line)
        elif items and line.startswith("  ") and line.strip():
            items[-1] += "\n" + line
    return items


#: A two-line entry names its task first on its second line.
_SUB_SLUG_RE = re.compile(r"(?m)^\s+<sub>`([^`]+)`")
_WHY_RE = re.compile(r"(?m)(?: — | · )why: (.*?)\s*(?:</sub>)?\s*$")


def _slug(item: str) -> str:
    """The task a digest bullet is about: the slug on a two-line entry's second
    line, else the backticked slug a titled pick carries on its one line,
    else the bullet's first word (a pick recorded without a title)."""
    m = _BULLET_RE.match(item)
    if not m:
        return ""
    sub = _SUB_SLUG_RE.search(item)
    if sub:
        return sub.group(1)
    s = _SLUG_RE.search(item.split("\n", 1)[0].split(" — ", 1)[0])
    return s.group(1) if s else m.group(1)


def validate(text: str) -> list[str]:
    """Errors in a record's `## Digest`; empty when there is none, or it is whole.
    Reads both one-line entries and two-line ones (`entry_lines`)."""
    if DIGEST_HEADING not in text:
        return []
    errs = review_errors(text)
    secs = _sections(text)
    lines = text.splitlines()
    if HOME_LINK in lines or HOME_DIGEST in lines:
        if (lines.count(HOME_LINK) != 1 or lines.count(HOME_DIGEST) != 1
                or not any(line.strip() for line in secs.get(HOME_DIGEST, []))):
            errs.append("digest: expected one nonempty Homeostasis digest and its link")
    for s in SECTIONS:
        if s not in secs:
            errs.append(f"digest: {s[4:]} section missing")
    for item in _items(secs.get("### Backlog picks", [])):
        slug = _slug(item)
        if slug and item.strip() != NO_PICKS:
            why = _WHY_RE.search(item)
            if not why or not why.group(1).strip() or why.group(1).strip() == "NOT RECORDED":
                errs.append(f"digest: backlog pick {slug} has no `why:` — "
                            "every pick names the brief rule it was picked under")
    seen = {}
    for line in secs.get("### Counters", []):
        m = re.match(r"^- ([a-z-]+):\s*(\S.*)?$", line)
        if m:
            seen[m.group(1)] = (m.group(2) or "").strip()
    shadow = any(line.startswith(SHADOW_COUNTERS) for line in secs.get("### Counters", []))
    for key in (() if shadow else COUNTERS):
        if not seen.get(key):
            errs.append(f"digest: counter {key} missing")
    packets = "\n".join(secs.get("### Proof packets", []))
    for sec in ("### Brief work", "### Backlog picks"):
        for item in _items(secs.get(sec, [])):
            slug = _slug(item)
            if slug and item.strip() != NO_PICKS and "not started" not in item \
                    and NOT_REDISPATCHED not in item \
                    and PROPOSED not in item and STILL_OUT not in item \
                    and f"#### {slug}" not in packets:
                errs.append(f"digest: {slug} has no proof packet")
    return errs
