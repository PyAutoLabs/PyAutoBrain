#!/usr/bin/env python3
"""agents/conductors/batch/_batch.py — the batch conductor.

Composes what goes into one unattended shift. Thin by construction: every
judgement it uses — consequence tier, review-minutes, readiness, difficulty —
belongs to the sizing faculty, because `ORGANISM.md` makes faculties the
opinion sinks and forbids a conductor consulting a conductor. This module
decides *membership*, which is an act, not an opinion.

The composition rule:

    sum(Review-minutes) over `glance` and `judge` members <= the slot budget

not a task count: a plan by count over-promises the human's review capacity.
The budget is the human's to set per slot (default 45) — a slot is whenever
they come in, not a scheduled hour.

Everything above that budget is the FILL: work costing zero review-minutes
(`notify`-tier work, slicing, witness authoring, re-grading, deeper verification
of work that already passed). It is sized by the remaining token allowance
rather than by the human's hour, which is what lets the organism spend its whole
weekly budget without growing the review queue. Research is never fill — it
produces verdicts, and a verdict is the most expensive review there is.

Stdlib-only and offline, like every Brain entrypoint.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BRAIN = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(BRAIN / "agents" / "faculties" / "sizing"))
try:
    from _sizing import (  # noqa: E402
        BODY_MAP_PATH, LIBRARY_REPOS, effective_autonomy, effective_consequence,
        effective_difficulty, pyauto_root, effective_review_minutes, effective_unattended,
        LANE_VALUES, lane_is_local, normalise_repo, parse_prompt, priority_rank,
    )
except (OSError, ValueError) as exc:   # no Mind, or two under the root
    if __name__ != "__main__":
        raise
    print(f"batch: {exc}", file=sys.stderr)
    sys.exit(4)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _brief  # noqa: E402
import _green  # noqa: E402 — the keep-Heart-green lane
import _login  # noqa: E402 — the CLI login probe
# The one git probe for "may a lane write into this Mind?" (re-exported:
# `_batch.is_linked_worktree` is what callers and tests name).
from _mind_guard import is_linked_worktree  # noqa: E402,F401
import _ral  # noqa: E402 — the unattended-ssh probe for a granted `ral` lane
# The human's goals (goals.md): `brief --new` copies them.
from _steer import read_goals  # noqa: E402,F401 — re-exported beside read_queue
# The close-out guard's reader (intake `looks-shipped`): the live flags minus
# human dismissals. Loaded by path, so the batch planner shadows nothing else
# of that name.
_shipped_spec = importlib.util.spec_from_file_location(
    "_shipped_for_batch", BRAIN / "agents" / "conductors" / "intake" / "_shipped.py")
_shipped = importlib.util.module_from_spec(_shipped_spec)
_shipped_spec.loader.exec_module(_shipped)

# One slot's worth of the human's attention, and only the DEFAULT: the human
# sets it per slot with --budget, because they know whether the next one is a
# quick morning check or a long afternoon. Not a task count — see the module
# docstring. 45 rather than 60 because a slot also has to queue the next batch.
DEFAULT_REVIEW_BUDGET = 45
# Above half the cap the review-bearing half is halved; at the cap the batch is
# fill only. Counted in TASKS AWAITING REVIEW, never in PRs: one task often
# names two or more PRs, so a PR-count cap would trip on one healthy batch.
DEFAULT_BACKPRESSURE_CAP = 8
CHEAP_TIERS = ("notify",)


def detect_lane() -> str:
    """`local-dev` or `web-github` — where this session is running.

    Probed from the environment rather than declared, from the same signal the
    rest of the organism uses: a remote session has no `gh`
    (`skills/GITHUB_ACCESS.md`). No env var and no flag decides this; a
    session that could lie about where it is could plan `local-dev` work it
    cannot run.
    """
    return "local-dev" if shutil.which("gh") else "web-github"


def _lane_ok(record_lane: str, session_lane: str) -> bool:
    """A laptop-lane task (`local-dev`, `ral`, `gpu`, `wsl-data`) runs only in
    a `local-dev` session; `any` runs anywhere. An ABSENT lane passes here: it
    is the unattended gate in `plan` (`lane_absent_why`) that excludes it."""
    return not lane_is_local(record_lane) or session_lane == "local-dev"


def lane_absent_why(r: dict) -> str:
    """Why an unattended pick refuses this record for want of a lane, or "".

    Fail closed: a draft with no valid `Lane:` is excluded from every
    unattended or cloud pick, because a lane-less draft that needs the laptop,
    RAL or private data would otherwise reach a cloud worker and burn its run.
    An attended session still reads it as `any`.
    Worded without a colon: `emit` groups rejections on the text before one."""
    if r.get("lane"):
        return ""
    if r.get("lane_invalid"):
        return (f"lane invalid ({r['lane_invalid']!r}) — unattended picks fail "
                "closed; declare a valid Lane")
    return "lane absent — unattended picks fail closed; declare a Lane"


def declared_repos(p: dict) -> list[str]:
    """The repos a parsed prompt will touch, normalised: its `Repos:` header
    when that names any known repo; otherwise its `Target:` when that is a
    known repo; otherwise its survey `repos`.

    `Target:` is not unioned into a declared `Repos:` block: it is often only
    an epic label (a prompt with `Target: autofit` whose `Repos:` lists only
    PyAutoCortex), and adding it would make the claim gate report a false
    conflict on a repo the prompt never touches."""
    from _sizing import KNOWN_REPOS  # noqa: E402
    out = set()
    block = re.search(r"^Repos:\n((?:- .+\n)+)", p.get("text") or "", re.M)
    for ln in block.group(1).splitlines() if block else ():
        r = normalise_repo(ln[1:].strip())
        if r in KNOWN_REPOS:
            out.add(r)
    if out:
        return sorted(out)
    t = normalise_repo(p.get("target") or "")
    if t in KNOWN_REPOS:
        return [t]
    return list(p.get("repos") or [])


def grade(path: Path, mind: Path, text: str | None = None) -> dict:
    """Everything the planner needs about one prompt, from the faculty.
    `text`, when given, is the prompt's content (`grade_text`): nothing else
    is read by path."""
    p = parse_prompt(path, mind, text=text)
    level, score, factors, derived = effective_difficulty(p)
    tier, why, _ = effective_consequence(p, factors)
    ready, ready_why, _ = effective_unattended(p, level, factors, derived)
    minutes, _ = effective_review_minutes(p, tier, level)
    autonomy, cap, declared_autonomy = effective_autonomy(p, level)
    return {
        "autonomy": autonomy, "autonomy_cap": cap,
        "declared_autonomy": declared_autonomy,
        "path": p["path"], "repos": p["repos"], "work_type": p["work_type"],
        "difficulty": level, "score": score, "consequence": tier,
        "witness": p.get("witness"), "review_minutes": minutes,
        "unattended": ready, "why": (why or [""])[0],
        "ready_why": ready_why, "epic": None,
        # The DECLARED lane, or None when the header has no valid `Lane:`.
        # Absence is not read as `any` here (AUTONOMY.md "M2 rulings"):
        # `plan` excludes a lane-less draft from an unattended pick and
        # reads it as `any` only when `attended=True`.
        "lane": p.get("lane"), "lane_invalid": p.get("lane_invalid"),
        "target": p.get("target") or "",
        # What the prompt declares it will touch — its `Repos:` header and
        # its target — not every repo its body mentions: the repo-claim gate
        # reads these, so a passing `@repo` never skips a task.
        "declared_repos": declared_repos(p),
        "priority": p.get("priority") or "normal",
        "blocked": bool(p.get("blocked_by")),
        # What it waits for, so a rejection names it (a side task orders
        # itself after its epic's phase by `Blocked-by:`).
        "blocked_by": list(p.get("blocked_by") or []),
        "blocked_by_resolved": list(p.get("blocked_by_resolved") or []),
        # A human-held condition: no unattended pick takes the draft.
        "gate": p.get("gate") or "",
        # An `Unattended:` value outside the documented set (graded `never`).
        "unattended_unknown": p.get("unknown_unattended") or "",
    }


# A prompt whose own header says the work is finished. Mirrors intake's
# DONE_STATUSES: a session can ship the work and write the outcome into
# `Status:` but leave the file in `draft/`, where it keeps rendering as
# pickable backlog. Dispatching one wastes a whole shift re-doing finished work.
DONE_STATUSES = ("shipped", "superseded", "absorbed", "complete", "completed",
                 "done", "retired")


def _header_of(text: str, key: str) -> str:
    for line in text.splitlines()[:30]:
        if line.lower().startswith(f"{key}:"):
            return line.split(":", 1)[1].strip()
    return ""


def _themes_of(text: str) -> list[str]:
    """The header's `Themes:` bullets — what a brief's `scoped: tags` match."""
    out, inside = [], False
    for line in text.splitlines():
        if re.match(r"^Themes:\s*$", line):
            inside = True
        elif inside and line.startswith("- "):
            out.append(line[2:].strip())
        elif inside:
            break
    return out


def _epic_of(text: str) -> str:
    return _header_of(text, "epic")


def _is_done(text: str) -> bool:
    status = _header_of(text, "status").lower()
    return any(status.startswith(d) for d in DONE_STATUSES)


def _phase_of(text: str) -> float:
    """`Phase: <n>` as a sortable number; phase-less members sort last."""
    raw = _header_of(text, "phase")
    # The leading number: `5a`/`5A` → 5, `6b2` → 6. A label with no leading
    # number (`C2`) sorts last but is still a declared phase
    # (`_phase_declared`), so the per-epic limit counts it.
    m = re.match(r"\s*(\d+(?:\.\d+)?)", raw)
    return float(m.group(1)) if m else float("inf")


def _phase_declared(text: str) -> bool:
    return bool(_header_of(text, "phase"))


#: How long a `Verified:` stamp (`batch premise --write-verified`) counts as
#: recent when the planner orders its picks.
VERIFIED_RECENT_DAYS = 14


def recently_verified(text: str, today: _dt.date | None = None) -> bool:
    """Whether the draft's `Verified: <date> <sha>` stamp is recent. A day
    ahead is a clock in another time zone; further ahead is not believed."""
    try:
        day = _dt.date.fromisoformat(_header_of(text, "verified")[:10])
    except ValueError:
        return False
    return -1 <= ((today or _dt.date.today()) - day).days <= VERIFIED_RECENT_DAYS


def survey(mind: Path) -> list[dict]:
    """Grade every backlog prompt. Epic membership rides along for the
    one-slice-per-epic rule."""
    out = []
    # Backpressure from the close-out guard: a draft with strong evidence that
    # its work already shipped waits for a human to close or dismiss it.
    flagged = _shipped.flagged_paths(mind)
    for f in sorted(mind.glob("draft/**/*.md")):
        if f.name == "README.md":
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        g = grade(f, mind)
        g["looks_shipped"] = f.relative_to(mind).as_posix() in flagged
        g["epic"] = _epic_of(text)
        g["phase"] = _phase_of(text)
        g["phase_declared"] = _phase_declared(text)
        g["done"] = _is_done(text)
        g["ledger"] = is_ledger_text(text)
        g["themes"] = _themes_of(text)
        g["title"] = _title_of(text)
        g["source_key"] = _header_of(text, "source-key")
        g["recently_verified"] = recently_verified(text)
        out.append(g)
    mark_later_phase_waits(mind, out)
    return out


def grade_text(text: str, rel: str, mind: Path) -> dict:
    """One `survey` record from a prompt's text as Mind origin/main holds it
    (`/add`): the canonical working tree nobody pulls mid-shift may not have
    it yet. `rel` is its Mind-relative path."""
    g = grade(Path(mind) / rel, Path(mind), text=text)
    g["path"] = rel
    g["looks_shipped"] = rel in _shipped.flagged_paths(mind)
    g["epic"] = _epic_of(text)
    g["phase"] = _phase_of(text)
    g["phase_declared"] = _phase_declared(text)
    g["done"] = _is_done(text)
    g["ledger"] = is_ledger_text(text)
    g["themes"] = _themes_of(text)
    g["title"] = _title_of(text)
    g["source_key"] = _header_of(text, "source-key")
    g["recently_verified"] = recently_verified(text)
    mark_later_phase_waits(mind, [g])
    return g


# What a `Blocked-by:` value can name that has a place in an epic's order: a
# Mind prompt by path, or the issue of one.
_BLOCKER_PROMPT_RE = re.compile(r"\b(?:draft|active)/[\w./-]+\.md\b")
_BLOCKER_ISSUE_RE = re.compile(r"([\w.-]+)(?:#|/issues/)(\d+)\b")


def _open_prompts(mind: Path) -> tuple[dict[str, dict], dict[tuple, str]]:
    """({prompt file name: its epic, phase and Blocked-by values}, {(repo,
    issue number): prompt file name}) of every draft and issued prompt that is
    not done. An issue comes from the prompt's `Issue:` header or its
    `active.md` row."""
    from _sizing import declared_header  # noqa: E402
    prompts: dict[str, dict] = {}
    by_issue: dict[tuple, str] = {}
    mind = Path(mind)
    for f in [*sorted(mind.glob("active/*.md")), *sorted(mind.glob("draft/**/*.md"))]:
        text = f.read_text(encoding="utf-8", errors="replace")
        if f.name == "README.md" or f.name in prompts or _is_done(text):
            continue
        prompts[f.name] = {"epic": _epic_of(text), "phase": _phase_of(text),
                           "phase_declared": _phase_declared(text),
                           "blocked_by": declared_header(text)["blocked_by"]}
        for m in _BLOCKER_ISSUE_RE.finditer(_header_of(text, "issue")):
            by_issue[(m[1].lower(), m[2])] = f.name
    for row in read_active(mind).values():
        m = _BLOCKER_ISSUE_RE.search(row["issue"])
        if m and row["prompt"] in prompts:
            by_issue.setdefault((m[1].lower(), m[2]), row["prompt"])
    return prompts, by_issue


def mark_later_phase_waits(mind: Path, records: list[dict]) -> None:
    """Set `waits_for_later_phase` on each record: its `Blocked-by:` names,
    directly or through other open prompts, an open phase of its own epic with
    a higher number. Such a phase comes after the one it waits for, whatever
    its number (`next_phases`)."""
    prompts = by_issue = None
    for r in records:
        r["waits_for_later_phase"] = False
        if not (r.get("blocked") and r.get("epic") and has_phase(r)):
            continue
        if prompts is None:  # read only for a Mind that has a blocked phase
            prompts, by_issue = _open_prompts(mind)
        own = Path(r["path"]).name
        seen, todo = {own}, list(r["blocked_by"])
        while todo:
            value = re.sub(r"\([^()]*\)", " ", todo.pop())
            names = {Path(m[0]).name for m in _BLOCKER_PROMPT_RE.finditer(value)}
            names |= {by_issue.get((m[1].lower(), m[2]))
                      for m in _BLOCKER_ISSUE_RE.finditer(value)}
            for name in names - seen:
                seen.add(name)
                b = prompts.get(name)
                if b is None:
                    continue
                if b["epic"] == r["epic"] and b["phase_declared"] \
                        and b["phase"] > r["phase"]:
                    r["waits_for_later_phase"] = True
                todo += b["blocked_by"]


def _title_of(text: str) -> str:
    """The prompt's first `# ` heading — what a human reads the pick by."""
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


# `read_queue` (and its grammar) lives in `_steer.py`, so the Mind dashboard
# ranks its read-only stars with this same reader.
from _steer import read_queue  # noqa: E402


def queue_rank(r: dict, queue: list[str]) -> int:
    """Where this prompt sits in the human's queue; unqueued sorts last.

    Matched on the path, then the basename, because a queue entry is written
    against `draft/…` and the prompt it names moves to `active/` the moment it
    is issued — a path-only match would silently lose its priority."""
    path = r.get("path") or ""
    if path in queue:
        return queue.index(path)
    name = Path(path).name
    if name:
        for i, q in enumerate(queue):
            if Path(q).name == name:
                return i
    return len(queue)


def is_ledger_text(text: str) -> bool:
    """An epic ledger: `Status: campaign map` with `Epic:` and no `Phase:`
    (as intake's `_shipped` reads a map). A side task of an epic (`Epic:`, no
    `Phase:`, any other status) is an ordinary prompt."""
    return bool(_epic_of(text)) and not _phase_declared(text) \
        and _header_of(text, "status").lower().startswith("campaign map")


def read_epic_ledgers(mind: Path) -> dict[str, str]:
    """{ledger path: epic slug} from Mind `epics.md` (`## <slug>` sections,
    each with a `- ledger:` line). The fallback that maps a queued ledger to
    its epic when the ledger's own `Epic:` header is missing or sits below
    the lines `_header_of` reads."""
    try:
        text = (Path(mind) / "epics.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    out: dict[str, str] = {}
    slug = ""
    for line in text.splitlines():
        h = re.match(r"^##\s+(\S+)", line)
        if h:
            slug = h.group(1)
        elif slug and line.startswith("- ledger:"):
            ledger = line.split(":", 1)[1].strip().strip("`")
            if ledger and not ledger.startswith("http"):
                out.setdefault(ledger, slug)
            slug = ""
    return out


def queued_epics(queue: list[str], records: list[dict],
                 epic_ledgers: dict[str, str] | None = None) -> dict[str, int]:
    """{epic slug: queue index} for every queue entry that names an epic
    ledger. An entry is an epic when the prompt it names is a ledger (`ledger`
    in its survey record: `Epic:`, no `Phase:`, `Status: campaign map`), or
    when `epics.md` lists it as an epic's `- ledger:`. A queued phase or side
    task queues only itself. The first entry wins."""
    by_path = {r.get("path") or "": r for r in records}
    by_name: dict[str, dict] = {}
    for r in records:
        by_name.setdefault(Path(r.get("path") or "").name, r)
    ledgers = epic_ledgers or {}
    ledger_names = {Path(p).name: s for p, s in ledgers.items()}
    out: dict[str, int] = {}
    for i, q in enumerate(queue):
        r = by_path.get(q) or by_name.get(Path(q).name)
        slug = r["epic"] if r and r.get("ledger") and r.get("epic") else ""
        slug = slug or ledgers.get(q) or ledger_names.get(Path(q).name, "")
        if slug:
            out.setdefault(slug, i)
    return out


def queue_standing(r: dict, queue: list[str],
                   epic_ranks: dict[str, int] | None = None) -> tuple[int, str]:
    """(rank, epic it is queued through or "") — the ONE answer to "is this
    record queued?". Queued directly (`queue_rank`), or as a member of a
    queued epic ledger, at the ledger's rank, whichever is higher in the file.
    `rank == len(queue)` is unqueued. Only the queue standing changes: every
    gate of `pool_gate` (phase order, autonomy, Unattended, Blocked-by) still
    applies to the member."""
    direct = queue_rank(r, queue)
    epic = r.get("epic") or ""
    via = (epic_ranks or {}).get(epic) if epic and not r.get("ledger") else None
    if via is not None and via < direct:
        return via, epic
    return direct, ""


def next_phases(records: list[dict]) -> dict[str, float]:
    """Each epic's lowest un-shipped phase — the only one that is startable.

    A phase whose `Blocked-by:` waits for a later phase of the same epic is
    passed over (`mark_later_phase_waits`): it is built after that phase, so it
    must not hold it back. It is still refused itself, as blocked. A phase
    blocked by anything else (a release, an earlier phase) keeps its place."""
    next_phase: dict[str, float] = {}
    for r in records:
        if r.get("epic") and not r.get("done") and not r.get("waits_for_later_phase"):
            e = r["epic"]
            next_phase[e] = min(next_phase.get(e, float("inf")),
                                r.get("phase", float("inf")))
    return next_phase


def pool_gate(r: dict, next_phase: dict[str, float]) -> str:
    """Why a surveyed record is NOT in the planner pool, or "" if it is.

    Every gate but the lane, which depends on the session. Readiness says the
    work FITS one run; autonomy says the run may FINISH it. Under `--auto` a
    `supervised` run's ship checkpoint resolves to decide-and-flag
    (AUTONOMY.md, "Decide-and-flag"): it ships to an open PR rather than
    parking, so it FINISHES and belongs in the pool. Only `human-required`
    would still stop at the ship checkpoint and come back as a question."""
    if r.get("done"):
        return "Status: says the work is already done"
    if r.get("looks_shipped"):
        return ("looks shipped — confirm (close) or "
                f"dismiss it ({_shipped.DISMISS_FILE}) first")
    # Phase order binds only a task with a `Phase:` number: a side task of
    # the epic (no `Phase:`) is not a later phase, and orders itself by
    # `Blocked-by:` below.
    if r.get("epic") and has_phase(r) and r["phase"] == float("inf") \
            and next_phase.get(r["epic"], float("inf")) < float("inf"):
        return f"epic {r['epic']} phase (unnumbered) is not next"
    if r.get("epic") and has_phase(r) and r["phase"] > next_phase.get(
            r["epic"], float("inf")):
        return f"epic {r['epic']} phase {r['phase']:g} is not next"
    if r.get("gate"):
        return f"Gate: {r['gate']} — a human-held condition; no unattended pick"
    if r["autonomy"] == "human-required":
        return f"autonomy {r['autonomy']} — would park at ship"
    if r.get("unattended_unknown") and r["unattended"] != "ready":
        return (f"unattended: {r['unattended']} (unknown Unattended: "
                f"{r['unattended_unknown']!r} — not one of ready, needs-slicing, never)")
    if r["unattended"] != "ready":
        return f"unattended: {r['unattended']}"
    if r["blocked"]:
        waits = "; ".join(r.get("blocked_by") or [])
        return f"waits for {waits} (its Blocked-by)" if waits else "declares Blocked-by:"
    return ""


def has_phase(r: dict) -> bool:
    """Whether a record declares a `Phase:` (`phase_declared`, from the
    survey); else whether its phase is a number (`_phase_of` reads a missing
    one as infinity, so phase-less side tasks sort last)."""
    if "phase_declared" in r:
        return bool(r["phase_declared"])
    phase = r.get("phase", float("inf"))
    return isinstance(phase, (int, float)) and phase != float("inf")


def self_organ_why(r: dict) -> str:
    """Why a shift never dips this draft, or "": it targets an organ the shift
    runs on — its watcher, writer or release path (`_brief.SELF_ORGANS`). By
    rule, not by a brief's `exclude:` list, so a draft filed after the brief
    is written is kept out too. Read from the target and every repo the draft
    names: a draft that names one is out."""
    organs = {normalise_repo(o): o for o in _brief.SELF_ORGANS}
    hit = sorted({organs[n] for x in {r.get("target") or "", *(r.get("repos") or [])}
                  if x and (n := normalise_repo(x)) in organs})
    if not hit:
        return ""
    return (f"targets {', '.join(hit)} — a shift never changes its own watcher, "
            "writer or release path")


def scoped_reach_why(r: dict) -> str:
    """Why `backlog: scoped` may not dip this unqueued draft, or "".

    AUTONOMY.md "Shift briefs and unattended `glance`": queue.md first, then
    only small single-repo backlog tasks. Anything bigger is queued by the
    human."""
    repos = r.get("repos") or []
    small = r.get("difficulty") == _brief.SCOPED_REACH_DIFFICULTY
    if small and len(repos) == 1:
        return ""
    size = r.get("difficulty") or "unsized"
    return (f"not in queue.md and {size}, {len(repos)} repo(s) — beyond queue.md a "
            "scoped dip takes only small single-repo tasks; the human queues "
            "bigger work")


#: The idle line for a queued epic with no draft prompt at its next phase.
NO_NEXT_PHASE_DRAFT = ("no draft prompt for {phase} — run the epic's Continue prompt "
                       "in an attended chat to file it")
#: How many next-phase members an idle line names before `+n more`.
EPIC_LINE_MEMBERS = 4


#: The planner's reason for a record whose lane the brief does not grant
#: (`_brief` dip and `standalone_task_why`).
LANE_REFUSED_RE = re.compile(r"lane (\S+) not in the brief's lanes")


def queued_epic_summary(records: list[dict], epic_ranks: dict[str, int],
                        members: list[dict], rejected: list[tuple[str, str]],
                        queue: list[str]) -> list[dict]:
    """One entry per queued epic, in queue order: what it contributes to this
    plan, or why nothing — its next phase, and each next-phase member with
    the planner's reason for leaving it out; or no draft prompt at all for
    its next phase. Each entry carries its `line`, and `admit_lanes`: the
    lanes some next-phase member was refused for (phase 1c of epic
    shift-reliability), which `queue_fates` turns into a fix."""
    why_of: dict[str, str] = {}
    for p, w in rejected:
        why_of.setdefault(p, w)
    out = []
    for slug, rank in sorted(epic_ranks.items(), key=lambda kv: kv[1]):
        tag = f"{slug} (q{rank + 1})"
        taken = [m["path"] for m in members if m.get("epic") == slug]
        open_ = [r for r in records if r.get("epic") == slug and not r.get("ledger")
                 and not r.get("done")]
        phased = [r for r in open_ if has_phase(r)]
        nxt = next_phases(phased).get(
            slug, min((r["phase"] for r in phased), default=None))
        e = {"epic": slug, "rank": rank + 1, "ledger": queue[rank] if rank < len(queue) else "",
             "taken": taken, "next_phase": None, "members": []}
        if nxt is not None:
            e["next_phase"] = f"{nxt:g}" if nxt != float("inf") else "(unnumbered)"
            e["members"] = [{"path": r["path"],
                             "why": why_of.get(r["path"], "not planned this tick")}
                            for r in sorted(phased, key=lambda r: r["path"])
                            if r["phase"] == nxt]
        e["admit_lanes"] = [lane for lane in LANE_VALUES if any(
            (m := LANE_REFUSED_RE.match(x["why"])) and m.group(1) == lane
            for x in e["members"])]
        if taken:
            e["line"] = f"{tag}: takes " + ", ".join(Path(p).stem for p in taken)
        elif nxt is None:
            e["line"] = f"{tag}: nothing — " + NO_NEXT_PHASE_DRAFT.format(
                phase="its next phase")
        else:
            shown = e["members"][:EPIC_LINE_MEMBERS]
            more = len(e["members"]) - len(shown)
            e["line"] = (f"{tag}: nothing — next phase {e['next_phase']}: "
                         + "; ".join(f"{Path(m['path']).stem} ({_gate_word(m['why'])})"
                                     for m in shown)
                         + (f"; +{more} more" if more > 0 else ""))
        out.append(e)
    return out


def _gate_word(why: str) -> str:
    """A rejection reason cut to its gate words for a one-line epic summary:
    the clause before ` — `, prompt paths as their stems, asides dropped. The
    full reason stays in the entry's `members`."""
    w = why.split(" — ")[0]
    w = re.sub(r"(?:draft|active)/\S*?([\w-]+)\.md", r"\1", w)
    return re.sub(r"\s*\([^()]*\)", "", w).strip()


def queued_epic_lines(d: dict) -> list[str]:
    """The one-line-per-queued-epic text of a plan (`plan()["queued_epics"]`)."""
    return [e["line"] for e in d.get("queued_epics") or []]


def planner_pool(records: list[dict]) -> list[dict]:
    """The records every session's planner would consider, before its lane
    filters them — what a Lane backfill must cover."""
    next_phase = next_phases(records)
    return [r for r in records if not pool_gate(r, next_phase)]


def contention_order(pool: list[dict], brief: dict, named_names: set[str],
                     contention: dict[str, float]) -> list[dict]:
    """`pool` with library contention settled by ruling 3 (physiology-life
    p6b): walking the pool in order, a record that wants a library repo is
    replaced by the best of the records still to come that want one of the
    same libraries — a named task first, then the process furthest below its
    share (`contention`), then pool order. One worker per library is still
    the planner's and the spawn loop's own rule; this only says who is first."""
    def libs(r):
        return {x for x in r.get("repos") or [] if x in LIBRARY_REPOS}

    def key(r, i):
        name = Path(r["path"]).name
        p = _brief.record_block(brief, name, r.get("source_key"), r.get("campaign"))
        # A campaign step is named by the brief (its campaign is).
        return (name not in named_names and not r.get("campaign"),
                contention.get(p, float("inf")), i)

    rest, out = list(pool), []
    while rest:
        mine = libs(rest[0])
        rivals = [(r, i) for i, r in enumerate(rest) if mine and libs(r) & mine] \
            or [(rest[0], 0)]
        best = min(rivals, key=lambda ri: key(*ri))[0]
        out.append(best)
        rest.remove(best)
    return out


def plan(records: list[dict], *, budget: int = DEFAULT_REVIEW_BUDGET,
         session_lane: str = "web-github", awaiting_review: int = 0,
         cap: int = DEFAULT_BACKPRESSURE_CAP, queue: list[str] | None = None,
         awaiting_source: str = "given", brief: dict | None = None,
         attended: bool = False, released: set[str] | None = None,
         epic_ledgers: dict[str, str] | None = None,
         withheld: list[tuple[dict, str]] | None = None,
         held_why: dict[str, str] | None = None,
         contention: dict[str, float] | None = None) -> dict:
    """Compose the next batch — a BatchDecision.

    Every constraint states itself in `rejected`, because a planner that
    silently drops work teaches the human to distrust the number it reports.

    `queue` is `queue.md` in file order (`read_queue`) — the human's statement
    of importance, and the only input here that is a preference rather than a
    property of the work. `awaiting_review` is the review-queue depth, derived
    from `active.md` by the caller (`derive_awaiting_review`) unless the human
    passed the flag; `awaiting_source` says which.

    `attended` is False for every shift this planner composes (the batch it
    proposes runs unattended, and the watcher picks unattended). Two rules
    (AUTONOMY.md "M2 rulings") apply only then:

    - a backlog draft with no valid `Lane:` is excluded (`lane_absent_why`);
    - an EMPTY queue stops the backlog dip: the brief's named tasks still run,
      nothing else is picked. `queue=[]` is "queue.md was read and is empty or
      absent" (`read_queue` returns that); `queue=None` means the caller read
      no queue at all and is left ungated — every Mind-reading caller passes a
      list.

    With `attended=True` (`batch plan --attended`, a human at the keyboard
    picking for this session) an absent Lane reads as `any` and an empty queue
    falls back to the backlog order.

    A queue entry naming an epic ledger queues the epic's members at the
    ledger's rank (`queue_standing`); `epic_ledgers` is
    `read_epic_ledgers(mind)`, the `epics.md` fallback for a ledger whose
    `Epic:` header the survey did not read. `queued_epics` in the result says,
    per queued epic, what it contributes or why nothing; `withheld` is the
    (record, why) pairs the caller kept out before planning (claimed on Mind
    origin/main, parked), read only for that summary.

    `contention` ({process: how far into its share it is}, a multi-process
    shift's only, physiology-life p6b) decides which of the records that
    want one library goes first (ruling 3): a task the brief names, else the
    process furthest below its share, else the order above. Records that
    share no library keep their order. None (a single-process shift) leaves
    the order exactly as it was.
    """
    rejected: list[tuple[str, str]] = []
    queue_given = queue is not None
    queue = queue or []
    # Read BEFORE a brief folds its named tasks into the order: an empty
    # queue.md is the human saying nothing is wanted beyond the brief.
    queue_stop = not attended and queue_given and not queue
    all_records = records
    named_names: set[str] = set()
    # Under a shift brief the brief IS the human's composition (AUTONOMY.md,
    # "Shift briefs and unattended `glance`"): its named tasks outrank the
    # queue, then only the backlog its dip policy covers. The brief's
    # `review-minutes:` is the budget.
    if brief is not None:
        records, out_of_scope, named = _brief.scope(records, brief)
        rejected += out_of_scope
        named_names = {Path(t).name for t in named}
        queue = named + [q for q in queue if q not in named]
        minutes = _brief._nonneg_int(brief.get("review-minutes", {}).get("value", ""))
        if minutes is not None:
            budget = minutes

    # Backpressure RAMPS; it never deadlocks. It measures review-queue DEPTH,
    # never timing: timing is the human's, declared as `review-at:` at dispatch.
    # A deep queue must shrink the next batch rather than refuse to compose one.
    if awaiting_review >= cap:
        effective_budget, pressure = 0, "at cap — fill only"
    elif awaiting_review > cap / 2:
        effective_budget, pressure = budget // 2, "above half cap — halved"
    else:
        effective_budget, pressure = budget, "clear"

    # A queued epic ledger queues its members at its rank. Read from every
    # record, before the brief's scope drops any, so a ledger outside the
    # brief's scope still lends its rank.
    epic_ranks = queued_epics(queue, all_records, epic_ledgers)

    # An epic's members are worked IN ORDER, so only its lowest un-shipped
    # phase is startable — the one-slice-per-epic rule below caps how many
    # run, not which. Read over every record, the ones the brief's scope or
    # the caller kept out included: a phase held by a claim, parked, or
    # outside the brief is still open, so the phase after it is not next.
    held_out = [w for w, _ in withheld or []]
    next_phase = next_phases(all_records + held_out)

    shift_dip = brief is not None and not attended
    # `backlog: scoped` is each record's own process block's (phase 6a): a
    # brief without `processes:` is its own one block.
    def scoped_dip_of(r) -> bool:
        return shift_dip and _brief.record_view(brief, r).get(
            "backlog", {}).get("value") == "scoped"
    pool, lane_absent, reach, witness_absent = [], [], [], []
    for r in records:
        # A brief's named task is the human's own pick, not a backlog dip:
        # neither dip gate below applies to it (the brief's `lanes:` still does).
        # A task an answer released is the human's word too: no dip gate.
        # A campaign step is the human's pick too: its Adaptation block names
        # its campaign (`_brief.scope` admitted it only through that block).
        backlog = (Path(r["path"]).name not in named_names and not r.get("resume")
                   and not r.get("campaign"))
        why = pool_gate(r, next_phase)
        if why:
            rejected.append((r["path"], why))
        elif not _lane_ok(r["lane"], session_lane):
            rejected.append((r["path"], f"lane {r['lane']}, session {session_lane}"))
        elif not attended and backlog and lane_absent_why(r):
            rejected.append((r["path"], lane_absent_why(r)))
            lane_absent.append(r["path"])
        elif queue_stop and backlog:
            rejected.append((r["path"], "queue.md empty — no backlog dip "
                                        "(named tasks only)"))
        elif shift_dip and backlog and self_organ_why(r):
            rejected.append((r["path"], self_organ_why(r)))
        elif shift_dip and backlog and not r.get("witness") and not r.get("resume"):
            # A shift dips only witnessed drafts: one without a `Witness:`
            # is reviewed as `judge`, so it is never cheap fill. Counted
            # for the digest; a named task is the human's pick.
            rejected.append((r["path"], "no Witness — a shift dips only witnessed "
                                        "drafts (declare one to make it pickable)"))
            witness_absent.append(r["path"])
        elif scoped_dip_of(r) and backlog \
                and queue_standing(r, queue, epic_ranks)[0] >= len(queue) \
                and scoped_reach_why(r):
            rejected.append((r["path"], scoped_reach_why(r)))
            reach.append(r["path"])
        else:
            pool.append(r)

    # The queue first; below it priority, THEN review-minutes. `queue.md` is
    # the human's order and outranks everything: a queued prompt beats an
    # unqueued one, and among queued ones the file's order wins, because moving
    # an entry up IS the act of prioritising it. Below the queue a declared
    # `Priority:` outranks cost: cheapest-first alone would pick work the
    # human did not ask for. Cheapest first still decides within a priority;
    # at the same cost a draft whose premise was checked recently goes first,
    # because a worker sent on an obsolete one is paid for as a full run.
    for r in pool:
        r["queue_rank"], via = queue_standing(r, queue, epic_ranks)
        r["queued"] = r["queue_rank"] < len(queue)
        if via:
            r["queued_via"] = via
    pool.sort(key=lambda r: (r["queue_rank"], priority_rank(r),
                             r["review_minutes"], not r.get("recently_verified"),
                             r["path"]))
    if contention and brief is not None:
        pool = contention_order(pool, brief, named_names, contention)

    # `released`: the watcher's own picks whose worker has ended (PR open or
    # not) and that wait on no question, re-dispatch or restart. They stay
    # members (known, counted, never re-dispatched) but hold no library:
    # merges collide, starts do not, and the close-out merges a library's
    # shift PRs in PR order (the merge-order wait), so the next task on that
    # library may start.
    released = released or set()
    members, spent, seen_epics, libs = [], 0, set(), {}
    for r in pool:
        # One slice per epic counts only `Phase:` tasks: a side task of the
        # epic shares the shift with its phase.
        if r["epic"] and has_phase(r) and r["epic"] in seen_epics:
            rejected.append((r["path"], f"epic {r['epic']} already has a phase task in "
                                        "this batch (one Phase: task per epic)"))
            continue
        # Concurrent members do not collide at dispatch (separate worktrees) —
        # they collide at MERGE, because the first /prm moves main and
        # invalidates the others' test and smoke evidence. Only LIBRARY repos
        # claim a shift: they are what the library-first gate serialises and
        # what downstream suites are re-run against. Workspace, docs and organ
        # repos are exempt — two docs changes in one shift cost nothing. A
        # library is held while its worker runs, so two workers never share
        # one; its PRs then merge in PR order at the close-out.
        clash = next((x for x in r["repos"] if x in LIBRARY_REPOS and x in libs), None)
        if clash:
            holder = libs[clash]
            if holder in (held_why or {}):
                # A park's hold (ruling d, amended 2026-11-24 and 11-27), in
                # the spawn loop's words (`_orchestrator.park_hold_suffix`):
                # until when inside its grace, else why it still holds.
                rejected.append((r["path"], f"{clash} held by {holder}{held_why[holder]}"))
                continue
            rejected.append((r["path"], f"{clash} held by {holder} — will start once "
                                        f"{holder}'s worker ends"
                             if Path(r["path"]).name in named_names
                             else f"{clash} held by {holder} while its worker runs"))
            continue
        cost = 0 if r["consequence"] in CHEAP_TIERS else r["review_minutes"]
        if spent + cost > effective_budget:
            rejected.append((r["path"], f"{cost} min would exceed the budget"))
            continue
        members.append(r)
        spent += cost
        if r["epic"] and has_phase(r):
            seen_epics.add(r["epic"])
        if Path(r["path"]).stem not in released:
            libs.update((x, Path(r["path"]).stem) for x in r["repos"]
                        if x in LIBRARY_REPOS and x not in libs)

    other_lane = _lane_counts(
        r for r in records
        if r["unattended"] == "ready" and not _lane_ok(r["lane"], session_lane))
    return {
        "dispatch": [_dispatch_payload(r) for r in members],
        "session_lane": session_lane,
        "review_budget": budget,
        "effective_budget": effective_budget,
        "backpressure": {"awaiting_review": awaiting_review, "cap": cap,
                         "state": pressure, "source": awaiting_source},
        "queue": queue,
        "review_minutes_planned": spent,
        "members": members,
        "rejected": rejected,
        "other_lane_ready": sum(other_lane.values()),
        # Per resource, so the line names what the other machine has to offer
        # (`3 ral, 1 gpu`) rather than a bare count.
        "other_lane_by_lane": other_lane,
        # Where the ready backlog can run, before the session's lane filters it.
        "lane_counts": _lane_counts(r for r in all_records
                                    if r["unattended"] == "ready" and not r.get("done")),
        "brief": brief is not None,
        "attended": attended,
        # The two unattended gates, stated rather than buried in `rejected`.
        "lane_absent": lane_absent,
        "queue_stop": queue_stop,
        # The `backlog: scoped` reach rule, stated likewise.
        "scoped_reach": reach,
        # Backlog drafts with no `Witness:`, kept out of a shift's dip.
        "witness_absent": witness_absent,
        # Per queued epic ledger, what it gives this plan or why nothing.
        "queued_epics": queued_epic_summary(
            all_records + [w for w in held_out
                           if w.get("path") not in {r.get("path") for r in all_records}],
            epic_ranks, members, rejected + [(w.get("path"), why) for w, why in withheld or []],
            queue),
    }


def _lane_counts(records) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in records:
        lane = r.get("lane") or "absent"
        counts[lane] = counts.get(lane, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _dispatch_payload(r: dict) -> str:
    """The exact text a human pastes into one unattended session.

    Written out rather than composed at dispatch time: the launch is the
    human's act (AUTONOMY.md, "What a batch launch is"), so the thing they
    perform carries no decisions.
    """
    return f"Use the start-dev skill. {r['path']} --auto"


def emit(d: dict) -> None:
    lane = d["session_lane"]
    print("== BatchDecision ==")
    print(f"Session lane:      {lane}")
    if d.get("lane_counts"):
        print("Ready by lane:     " + " · ".join(
            f"{k} {n}" for k, n in d["lane_counts"].items()))
    if d.get("brief"):
        print("Brief:             named tasks first, then the brief's backlog "
              "policy; budget is its review-minutes")
    print(f"Review budget:     {d['effective_budget']} of {d['review_budget']} min "
          f"({d['backpressure']['state']}; "
          f"{d['backpressure']['awaiting_review']} awaiting review "
          f"[{d['backpressure'].get('source', 'given')}], "
          f"cap {d['backpressure']['cap']})")
    print(f"Queue:             {len(d.get('queue') or [])} prompt entr"
          f"{'y' if len(d.get('queue') or []) == 1 else 'ies'} from queue.md "
          f"(queued members marked q<n>)")
    print(f"Planned:           {d['review_minutes_planned']} review-minutes over "
          f"{len(d['members'])} member(s)")
    if d.get("attended"):
        print("Mode:              attended (--attended) — an absent Lane reads as "
              "any, an empty queue.md falls back to the backlog order")
    if d.get("queue_stop"):
        # An empty queue is the human saying nothing beyond the brief.
        print("Backlog dip:       STOPPED — queue.md is empty, so this unattended "
              "shift takes the brief's named tasks only")
    if d.get("lane_absent"):
        n = len(d["lane_absent"])
        print(f"Lane absent:       {n} draft(s) excluded — no valid `Lane:`, and an "
              "unattended pick fails closed (declare one; bin/lane_backfill.py)")
    lines = queued_epic_lines(d)
    if lines:
        # One line per queued epic ledger: what it gives this batch, or why
        # nothing — read before the long tally of rejections below.
        print("Queued epics:")
        for line in lines:
            print(f"  {line}")
    print()
    if d["members"]:
        queued = len(d.get("queue") or [])
        for r in d["members"]:
            cost = 0 if r["consequence"] in CHEAP_TIERS else r["review_minutes"]
            rank = r.get("queue_rank", queued)
            mark = f"q{rank + 1}" if rank < queued else "  "
            # A `supervised` member ships under decide-and-flag rather than
            # parking (AUTONOMY.md); say so on the line, so the human
            # approving the batch sees which members carry a flagged
            # decision at review.
            note = ("  (supervised — decide-and-flag at ship)"
                    if r.get("autonomy") == "supervised" else "")
            print(f"  {mark:<3}{cost:>3} min  {r['consequence']:<7} "
                  f"{r['path']}{note}")
            if not r["witness"]:
                print("           (no witness — reviewed as `judge`)")
    elif d["effective_budget"] == 0:
        # At the cap the batch is fill only — and the human still dispatches it.
        # An empty fill-only batch is a finding, not a deadlock: nothing in the
        # backlog costs zero review-minutes, which is what the `notify` tier and
        # the witness field exist to change.
        print("  (no members — at the backpressure cap, so this batch is FILL")
        print("   ONLY. Nothing in the backlog currently qualifies as fill,")
        print("   which is itself the finding — clear the review queue, or")
        print("   write witnesses so work can grade `notify`.)")
    else:
        print("  (no members — see the rejections below)")
    print()
    if d["other_lane_ready"]:
        # Reported, never silently dropped: a task the session cannot run is
        # still a task the human can, from the other machine.
        by = ", ".join(f"{n} {k}" for k, n in
                       (d.get("other_lane_by_lane") or {}).items())
        print(f"{d['other_lane_ready']} laptop-lane task(s) are ready ({by}) — "
              "run `batch plan` from the laptop to see them.")
        print()
    print(f"Not selected: {len(d['rejected'])}")
    counts: dict[str, int] = {}
    for _, why in d["rejected"]:
        counts[why.split(":")[0].split(" already")[0]] = counts.get(
            why.split(":")[0].split(" already")[0], 0) + 1
    for why, n in sorted(counts.items(), key=lambda kv: -kv[1])[:8]:
        print(f"  {n:>4}  {why}")
    print()
    if d["members"]:
        print("To dispatch: paste ONE of these into its own session —")
        for line in d["dispatch"]:
            print(f"  {line}")
        print()
    print("This is a PROPOSAL. Approving it in the slot is what launches the")
    print("batch — membership is fixed at approval and the grant expires with")
    print("the shift (AUTONOMY.md, \"What a batch launch is\").")
    print("State review-at (when you expect to be back) when you say go: the")
    print("shift is dispatch -> review-at, and it is where the grant expires.")


# ---------------------------------------------------------- Mind records ---
PR_URL_RE = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")
ISSUE_URL_RE = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/issues/\d+")


class BatchUsageError(Exception):
    """Bad input from the human — reported on stderr, exit 2, nothing written."""


def find_prompt(mind: Path, path: str) -> Path | None:
    """A member's prompt, wherever the lifecycle has moved it to.

    A prompt is written under `draft/`, issued into `active/` and retired into
    `complete/<YYYY>/<MM>/`; the record names where it was AT DISPATCH. All
    three are tried, by basename, because a member collected after its own
    close-out would otherwise lose its question and its witness.
    """
    if not path:
        return None
    direct = mind / path
    if direct.is_file():
        return direct
    name = Path(path).name
    issued = mind / "active" / name
    if issued.is_file():
        return issued
    return next(iter(sorted(mind.glob(f"complete/**/{name}"))), None)


ACTIVE_KEY_RE = re.compile(r"^- ([a-z][a-z0-9_-]*):(?:\s+(.*?))?\s*$")


def _active_entry(slug: str, body: str) -> dict:
    keys: dict[str, list[str]] = {}
    current = None
    for line in body.split("\n"):
        m = ACTIVE_KEY_RE.match(line)
        if m:
            current = m.group(1)
            keys.setdefault(current, [])
            value = (m.group(2) or "").strip()
            if value and value != "|":
                keys[current].append(value)
            continue
        if current and (line.startswith("  - ") or line.startswith("    ")):
            keys[current].append(line.strip().lstrip("- ").strip())
        elif line.strip():
            current = None
    prompt = keys.get("prompt") or [""]
    issue = ISSUE_URL_RE.search(body)
    return {"slug": slug, "keys": keys, "text": body,
            "prompt": Path(prompt[0]).name if prompt[0] else "",
            "prs": sorted({m.group(0) for m in PR_URL_RE.finditer(body)}),
            "issue": issue.group(0) if issue else "",
            "status": (keys.get("status") or [""])[0]}


def read_active(mind: Path) -> dict:
    """`active.md` as `{slug: entry}`. PR urls are harvested from the whole
    entry text — they are spelled `library-pr:`, `workspace-pr:` and `prs:` in
    different entries, and a reader keyed to one of those spellings sees a
    third of them."""
    try:
        text = (mind / "active.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    out: dict[str, dict] = {}
    slug, buf = None, []
    for line in text.split("\n"):
        if line.startswith("## "):
            if slug:
                out[slug] = _active_entry(slug, "\n".join(buf))
            slug, buf = line[3:].strip(), []
        elif slug is not None:
            buf.append(line)
    if slug:
        out[slug] = _active_entry(slug, "\n".join(buf))
    return out


#: An `active.md` status that says this task's PRs are open and unmerged. The
#: `library-pr:`/`workspace-pr:` keys are the PRIMARY signal — they are the PR
#: ledger (PyAutoMind REFERENCE.md, "The PR keys") — and these words are the
#: fallback for rows without them.
AWAITING_STATUS_WORDS = ("awaiting-merge", "pr open", "pr-open")


def derive_awaiting_review(mind: Path) -> int:
    """How deep the human's review queue already is, read from `active.md`.

    The backpressure input — the one that SHRINKS a batch — must not depend on
    a human supplying it by hand. A task counts when its row names an open PR
    (`library-pr:` / `workspace-pr:`) or its `status:` says so in words.

    Deliberately NOT a `gh` call. `active.md` is the ledger; GitHub is the
    truth about mergeability and nobody should have to be online to plan a
    shift.
    """
    n = 0
    for entry in read_active(mind).values():
        keyed = any(PR_URL_RE.search(v)
                    for key in ("library-pr", "workspace-pr")
                    for v in entry["keys"].get(key, []))
        spoken = any(w in entry["status"].lower() for w in AWAITING_STATUS_WORDS)
        if keyed or spoken:
            n += 1
    return n


# -------------------------------------------------------------------- cli ---
#: Flags other verbs own. Passing one to `plan` or `slice` is a usage error
#: rather than a silent no-op.
NOT_PLAN = ("fetch", "apply", "out", "maintenance", "live", "gate_open", "processes",
            "shadow")

RC_OK, RC_FINDINGS, RC_USAGE, RC_NO_MIND = 0, 1, 2, 4


#: What `batch collect` (retired 2026-11-22) says instead of scoring members.
COLLECT_RETIRED = ("batch collect is retired: a shift run from a brief has no `members:` "
                   "block to score — the digest is the review surface "
                   "(`batch digest --record <record>`; the watcher writes it into the "
                   "record and posts it on the shift issue)")


def _digest_of(text: str) -> str:
    """The record's `## Digest` section (to the next `## ` heading), or ""."""
    m = re.search(r"^## Digest[ \t]*$", text, re.M)
    if not m:
        return ""
    nxt = re.search(r"^## ", text[m.end():], re.M)
    return text[m.start():m.end() + nxt.start() if nxt else len(text)].rstrip() + "\n"


def _main_collect(argv: list[str]) -> int:
    """`batch collect [--slot S] [--record F] [--mind M]` — the retired verb
    (M3.6g, PyAutoBrain#728): never "0 members" on a brief-form shift. With a
    record that holds a digest it prints that digest; otherwise it says the
    digest is the review surface. Writes nothing."""
    ap = argparse.ArgumentParser(prog="batch collect")
    ap.add_argument("--slot", default="")
    ap.add_argument("--record", default="")
    ap.add_argument("--mind", type=Path, default=None)
    a, _rest = ap.parse_known_args(argv)
    mind = (a.mind or BODY_MAP_PATH.parent).resolve()
    record = Path(a.record) if a.record else \
        (mind / "batches" / f"{a.slot}.md" if a.slot else None)
    text = ""
    if record is not None:
        try:
            text = record.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
    digest = _digest_of(text)
    if digest:
        sys.stdout.write(digest)
        print(f"\n(batch collect is retired: the digest above, from {record}, is the "
              "review surface)")
        return RC_OK
    print(COLLECT_RETIRED.replace("<record>", str(record) if record else "<record>"),
          file=sys.stderr)
    return RC_USAGE


# --- batch calibrate: planned vs forecast vs actual review minutes (#758) ---------

_ACTUAL_RE = re.compile(r"^- review-minutes-actual:\s*(\d+(?:\.\d+)?)(?!\S)", re.M)
_BRIEF_BUDGET_RE = re.compile(r"^[ \t]+- review-minutes:\s*(\d+)(?!\S)", re.M)
_PLANNED_RE = re.compile(r"^- review-minutes-planned:\s*(\d+)(?!\S)", re.M)
_FORECAST_RE = re.compile(r"^- review-minutes-forecast:\s*(\d+)(?!\S)", re.M)
_SHADOW_BRIEF_RE = re.compile(r"^[ \t]+- shadow:\s*yes\b", re.M)
_PR_URL_RE = re.compile(r"https://github\.com/[^/\s)]+/[^/\s)]+/pull/\d+")
_TIER_WORD_RE = re.compile(r" — (notify|glance|judge)\b")
_ONE_LINE_SIZE_RE = re.compile(r"\(`[^`]+`; ([a-z-]+) · ")
CALIBRATE_TIERS = ("notify", "glance", "judge")


def _entry_tier_size(item: str) -> tuple[str, str]:
    """(tier, size) of one digest entry, in any of the three digest shapes:
    two-line (`<sub>`slug` · tier · size · …`), titled one-line
    (`(`slug`; size · repos) — … — tier`) and the untitled first shadow digest
    (`slug — state — tier — why`). "" where the entry does not say."""
    sub = re.search(r"(?m)^\s+<sub>`[^`]+` · (.*)$", item)
    if sub:
        parts = [p.strip() for p in sub.group(1).split(" · ")]
        tier = parts[0] if parts and parts[0] in CALIBRATE_TIERS else ""
        size = parts[1] if tier and len(parts) > 1 else ""
        return tier, size
    first = item.split("\n", 1)[0]
    t = _TIER_WORD_RE.search(first)
    s = _ONE_LINE_SIZE_RE.search(first)
    return (t.group(1) if t else ""), (s.group(1) if s else "")


def _ran(item: str) -> bool:
    """Whether a digest entry is a task the shift dispatched — not a shadow
    proposal and not one that never started."""
    low = item.lower()
    return "not started" not in low and "proposed (shadow)" not in low \
        and item.strip() != "- none"


def calibration_record(path: Path, text: str) -> dict | None:
    """One batch record's calibration row, or None without a numeric
    `review-minutes-actual:`. Read-only; every figure says where it came from.

    `forecast` is the digest's own `review-minutes-forecast:` counter when the
    record has one (PyAutoBrain#758 on); otherwise it is *recovered*: the
    sizing seed (`estimate_review_minutes`) of each dispatched entry's
    recorded tier and size. A recovered forecast cannot see a prompt's declared
    `Review-minutes:` header, and an entry without a recorded tier is counted
    as `judge` (the seed's default for an unknown tier) and reported.

    `forecast_by_tier` is that same seed sum split by tier (untiered under
    `judge`), recorded whatever the forecast's source — the cap report's
    shares come from it."""
    from _sizing import estimate_review_minutes  # noqa: E402
    m = _ACTUAL_RE.search(text)
    if not m:
        return None
    actual = float(m.group(1))
    actual = int(actual) if actual.is_integer() else actual
    b = _BRIEF_BUDGET_RE.search(text) or _PLANNED_RE.search(text)
    digest = _digest_of(text)
    shadow = bool(_SHADOW_BRIEF_RE.search(text)) or \
        "- all counters 0 — shadow shift" in digest
    row = {"slot": path.stem, "mode": "shadow" if shadow else "live",
           "budget": int(b.group(1)) if b else None, "forecast": None,
           "forecast_source": "-", "actual": actual, "dispatched": 0,
           "untiered": 0, "prs": 0, "pr_tiers": {}, "tiers": {}, "forecast_by_tier": {}}
    if digest and not shadow:
        import _digest  # noqa: E402 — the digest's own section reader
        secs = _digest._sections(digest)
        items = [i for s in ("### Brief work", "### Backlog picks")
                 for i in _digest._items(secs.get(s, [])) if _ran(i)]
        recovered, seen_prs = 0, set()
        for item in items:
            tier, size = _entry_tier_size(item)
            if not tier:
                row["untiered"] += 1
            seed = estimate_review_minutes(tier or "judge", size)
            recovered += seed
            fbt = row["forecast_by_tier"]
            fbt[tier or "judge"] = fbt.get(tier or "judge", 0) + seed
            key = tier or "?"
            row["tiers"][key] = row["tiers"].get(key, 0) + 1
            for url in _PR_URL_RE.findall(item):
                if url not in seen_prs:
                    seen_prs.add(url)
                    row["pr_tiers"][key] = row["pr_tiers"].get(key, 0) + 1
        row["dispatched"], row["prs"] = len(items), len(seen_prs)
        f = _FORECAST_RE.search(digest)
        if f:
            row["forecast"], row["forecast_source"] = int(f.group(1)), "digest"
        else:
            row["forecast"], row["forecast_source"] = recovered, "recovered"
    row["ratio_budget"] = round(actual / row["budget"], 2) if row["budget"] else None
    row["ratio_forecast"] = round(actual / row["forecast"], 2) if row["forecast"] else None
    return row


def _median(xs: list) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    n = len(xs)
    return round(xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2, 2)


def calibrate(mind: Path) -> dict:
    """Every `batches/*.md` record with a numeric `review-minutes-actual:`:
    per shift budget, forecast, actual and ratios; overall medians; and the
    minutes per PR of each tier, counted only from shifts whose PRs are all one
    tier — a mixed shift's minutes cannot be split between tiers. Cloud shifts are left
    out."""
    import _rulings  # noqa: E402 — agents/physiology, on the path via _brief
    rows, no_actual = [], []
    for path in sorted((Path(mind) / "batches").glob("*.md")):
        if path.name == "AGENTS.md":
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if _rulings.is_cloud_record(text):
            continue   # it has no brief, so no budget or forecast to hold its minutes to
        row = calibration_record(path, text)
        if row:
            rows.append(row)
        else:
            no_actual.append(path.stem)
    live = [r for r in rows if r["mode"] == "live"]
    worked = [r for r in live if r["dispatched"]]
    per_tier = {}
    for tier in CALIBRATE_TIERS:
        single = [r for r in live if r["prs"] and set(r["pr_tiers"]) == {tier}]
        minutes, prs = sum(r["actual"] for r in single), sum(r["prs"] for r in single)
        per_tier[tier] = {
            "shifts": [r["slot"] for r in single], "minutes": minutes, "prs": prs,
            "pooled_minutes_per_pr": round(minutes / prs, 2) if prs else None,
            "median_minutes_per_pr": _median([r["actual"] / r["prs"] for r in single])}
    mixed = [r["slot"] for r in live if r["prs"] and len(r["pr_tiers"]) > 1]
    no_prs = [r["slot"] for r in live if not r["prs"]]
    return {
        "records": rows, "n": len(rows), "n_live": len(live), "n_live_with_work": len(worked),
        "total": {"budget": sum(r["budget"] or 0 for r in rows),
                  "actual": sum(r["actual"] for r in rows),
                  "forecast_live": sum(r["forecast"] or 0 for r in live)},
        "median": {
            "actual_over_budget_all": _median([r["ratio_budget"] for r in rows]),
            "actual_over_budget_live_with_work": _median([r["ratio_budget"] for r in worked]),
            "actual_over_forecast_live_with_work": _median([r["ratio_forecast"] for r in worked]),
            "actual_live_with_work": _median([r["actual"] for r in worked]),
            "forecast_live_with_work": _median([r["forecast"] for r in worked]),
        },
        "per_tier": per_tier, "mixed_tier_shifts": mixed, "live_shifts_without_prs": no_prs,
        "cap_report": cap_report(rows, no_actual=no_actual),
    }


_NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}


def cap_report(rows: list[dict], n: int = 5, caps: dict | None = None,
               no_actual: list[str] = ()) -> dict:
    """The maintenance cap each tier's measured review time would support —
    report only; a cap changes only by the human's dated ruling.

    The window is the last `n` live rows with dispatched work, in slot order.
    `budget` is the median brief `review-minutes:` of the window. Each row's
    `actual` is split across tiers in proportion to its `forecast_by_tier`
    (the seed split, not the digest's forecast counter, which may differ):
    apportioned, not measured per tier. A row whose seed split sums to 0 is
    skipped and listed. Untiered tasks and PRs count as `judge`, as in the
    forecast. `supported_cap_measured = floor(budget / min_per_task)`;
    `supported_cap_seed = floor(budget / REVIEW_MINUTES_SEED[tier])`; either
    is None where the divisor is 0 (unbounded by review time) or missing.
    `no_actual` names `batches/` records without a numeric actual; those at or
    after the window's oldest slot are listed as skipped."""
    import math
    from _sizing import REVIEW_MINUTES_SEED  # noqa: E402
    caps = _brief.MAINTENANCE_DEFAULT_CAPS if caps is None else caps
    window = [r for r in rows if r["mode"] == "live" and r["dispatched"]][-n:] if n else []
    budget = _median([r["budget"] for r in window])
    used = [r for r in window if sum(r["forecast_by_tier"].values()) > 0]
    zero = [r["slot"] for r in window if r not in used]
    mismatch = [(r["slot"], r["forecast"], sum(r["forecast_by_tier"].values()))
                for r in used if r["forecast_source"] == "digest"
                and r["forecast"] != sum(r["forecast_by_tier"].values())]
    oldest = window[0]["slot"] if window else None
    tiers = {}
    for tier in CALIBRATE_TIERS:
        def count(key, r, tier=tier):
            return r[key].get(tier, 0) + (r[key].get("?", 0) if tier == "judge" else 0)
        tasks = sum(count("tiers", r) for r in used)
        prs = sum(count("pr_tiers", r) for r in used)
        forecast = sum(r["forecast_by_tier"].get(tier, 0) for r in used)
        appo = round(sum(r["actual"] * r["forecast_by_tier"].get(tier, 0)
                         / sum(r["forecast_by_tier"].values()) for r in used), 2)
        mpt = round(appo / tasks, 2) if tasks else None
        seed = REVIEW_MINUTES_SEED.get(tier, 0)
        tiers[tier] = {
            "tasks": tasks, "prs": prs, "forecast_minutes": forecast,
            "apportioned_minutes": appo if tasks else None, "minutes_per_task": mpt,
            "supported_cap_measured": math.floor(budget / mpt)
            if budget is not None and mpt else None,
            "supported_cap_seed": math.floor(budget / seed)
            if budget is not None and seed else None,
            "seed": seed, "current_cap": caps.get(tier)}
    return {"n": n, "window": [r["slot"] for r in window], "budget": budget,
            "tiers": tiers, "skipped_zero_forecast": zero,
            "skipped_no_actual": sorted(s for s in no_actual if oldest and s >= oldest),
            "forecast_counter_mismatch": mismatch}


def cap_report_lines(cr: dict) -> list[str]:
    """`batch calibrate`'s closing block: the caps the window supports."""
    out = [f"maintenance caps the last {_NUMBER_WORDS.get(cr['n'], cr['n'])} reviewed "
           "shifts support (report only; changing a cap is the human's dated ruling)",
           "measured minutes split across tiers in proportion to each shift's seed "
           "forecast — apportioned, not measured per tier; the single-tier minutes-per-PR "
           "lines above are the direct check"]
    if not cr["window"]:
        return out + ["  no live shift with dispatched work and a numeric "
                      "review-minutes-actual"]
    out.append(f"  window: {', '.join(cr['window'])}; budget = median brief "
               f"review-minutes: {'-' if cr['budget'] is None else cr['budget']}")
    for tier, d in cr["tiers"].items():
        if not d["tasks"]:
            out.append(f"  {tier:<7} no {tier} task in the window")
            continue
        if d["minutes_per_task"] == 0:
            measured = "unbounded by review time (0 min/task)"
        else:
            measured = f"{'-' if d['supported_cap_measured'] is None else d['supported_cap_measured']}"
        seed = ("unbounded by review time (seed 0)" if not d["seed"] else
                f"{'-' if d['supported_cap_seed'] is None else d['supported_cap_seed']}")
        out.append(f"  {tier:<7} {d['tasks']} task(s), {d['prs']} PR(s): forecast "
                   f"{d['forecast_minutes']} min, apportioned {d['apportioned_minutes']} min, "
                   f"{d['minutes_per_task']} min/task; supported cap measured {measured}, "
                   f"by seed {seed} (current cap {'-' if d['current_cap'] is None else d['current_cap']})")
    if cr["forecast_counter_mismatch"]:
        out.append("  digest forecast counter differs from the seed split (shares use the "
                   "seed split): " + ", ".join(f"{s} {f} vs {x}"
                                               for s, f, x in cr["forecast_counter_mismatch"]))
    if cr["skipped_zero_forecast"]:
        out.append("  skipped: seed forecast 0 — " + ", ".join(cr["skipped_zero_forecast"]))
    if cr["skipped_no_actual"]:
        out.append("  skipped: no review-minutes-actual — " + ", ".join(cr["skipped_no_actual"]))
    return out


def calibrate_lines(rep: dict) -> list[str]:
    """`batch calibrate`'s plain-text report."""
    def cell(v):
        return "-" if v is None else str(v)
    out = [f"batch calibrate: {rep['n']} record(s) with a numeric review-minutes-actual "
           f"({rep['n_live']} live, {rep['n_live_with_work']} live with dispatched work)",
           "budget = the brief's review-minutes: (a ceiling); forecast = summed per-task "
           "estimates of the dispatched tasks (digest counter, else recovered from the "
           "digest's tiers with today's REVIEW_MINUTES_SEED); shadow rows have no forecast",
           "",
           f"{'slot':<16} {'mode':<6} {'budget':>6} {'forecast':>8} {'src':<9} {'actual':>6} "
           f"{'act/bud':>7} {'act/fc':>6} {'tasks':>5} {'PRs':>3}  PR tiers"]
    for r in rep["records"]:
        tiers = ", ".join(f"{t} {n}" for t, n in sorted(r["pr_tiers"].items())) or "-"
        if r["untiered"]:
            tiers += f" ({r['untiered']} task(s) without a recorded tier, counted judge)"
        out.append(f"{r['slot']:<16} {r['mode']:<6} {cell(r['budget']):>6} "
                   f"{cell(r['forecast']):>8} {r['forecast_source']:<9} {cell(r['actual']):>6} "
                   f"{cell(r['ratio_budget']):>7} {cell(r['ratio_forecast']):>6} "
                   f"{r['dispatched'] if r['mode'] == 'live' else '-':>5} "
                   f"{r['prs'] if r['mode'] == 'live' else '-':>3}  {tiers}")
    t, med = rep["total"], rep["median"]
    out += ["",
            f"totals: budget {t['budget']}, actual {t['actual']}, forecast (live) "
            f"{t['forecast_live']}",
            f"median actual/budget: all {cell(med['actual_over_budget_all'])}, live with work "
            f"{cell(med['actual_over_budget_live_with_work'])}",
            f"median actual/forecast (live with work): "
            f"{cell(med['actual_over_forecast_live_with_work'])} (median actual "
            f"{cell(med['actual_live_with_work'])} vs median forecast "
            f"{cell(med['forecast_live_with_work'])} minutes)",
            "", "minutes per PR, by tier (only shifts whose PRs are all one tier; a shift's "
            "minutes also cover questions and verdicts, so these are upper bounds per PR):"]
    for tier, d in rep["per_tier"].items():
        if not d["prs"]:
            out.append(f"  {tier:<7} cannot be counted: no live shift whose PRs are all {tier}")
            continue
        out.append(f"  {tier:<7} {len(d['shifts'])} shift(s), {d['minutes']} min over "
                   f"{d['prs']} PR(s): pooled {d['pooled_minutes_per_pr']} min/PR, median "
                   f"{d['median_minutes_per_pr']} min/PR ({', '.join(d['shifts'])})")
    if rep["mixed_tier_shifts"]:
        out.append(f"  mixed-tier shifts, not split: {', '.join(rep['mixed_tier_shifts'])}")
    if rep["live_shifts_without_prs"]:
        out.append(f"  live shifts without a PR (minutes on questions/verdicts only): "
                   f"{', '.join(rep['live_shifts_without_prs'])}")
    if "cap_report" in rep:
        out += [""] + cap_report_lines(rep["cap_report"])
    return out


def _main_calibrate(argv: list[str]) -> int:
    """`batch calibrate [--mind M] [--json]` — read-only: what the recorded
    review minutes say about the budget and the per-task seeds."""
    ap = argparse.ArgumentParser(prog="batch calibrate")
    ap.add_argument("--mind", type=Path, default=None,
                    help="the PyAutoMind checkout (default: "
                         "$PYAUTO_MIND, else the workspace's)")
    ap.add_argument("--json", action="store_true", dest="as_json")
    a = ap.parse_args(argv)
    mind = (a.mind or BODY_MAP_PATH.parent).resolve()
    if not (mind / "batches").is_dir():
        print(f"batch calibrate: no batches/ in {mind}", file=sys.stderr)
        return RC_NO_MIND
    rep = calibrate(mind)
    if a.as_json:
        print(json.dumps(rep, indent=2))
    else:
        print("\n".join(calibrate_lines(rep)))
    return RC_OK


# --- batch interventions: the window of judged interventions (physiology-life p7a) -

#: The proposed phase 7b threshold (human, 2026-12-09). Reported only: the
#: human rules on it in a dated AUTONOMY.md amendment (7b).
THRESHOLD_JUDGED = 10        # at least this many judged intervention rows
THRESHOLD_SHIFTS = 3         # over at least this many real (not shadow) shifts
THRESHOLD_WRONG_MAX = 0      # rows ruled wrong
THRESHOLD_ASKED_MAX = 1      # rows ruled "should have asked"
THRESHOLD_GLANCE_DRAFTS = 2  # filed organ drafts whose fix is glance-sized
_CONSEQUENCE_RE = re.compile(r"^Consequence:\s*(\S+)", re.M)


def _draft_state(mind: Path, rel: str) -> tuple[str, Path | None]:
    """(draft | active | complete | missing, the file) for an intervention's
    draft path: the path itself, else a file of its name in `active/`,
    `complete/` or `draft/` (a draft moves when it is issued and completed)."""
    rel = rel.strip().strip("`")
    if not rel:
        return "missing", None
    f = mind / rel
    if f.is_file() and rel.split("/", 1)[0] in ("draft", "active", "complete"):
        return rel.split("/", 1)[0], f
    name = Path(rel).name
    if (mind / "active" / name).is_file():
        return "active", mind / "active" / name
    for state in ("complete", "draft"):
        hit = next(iter(sorted((mind / state).glob(f"**/{name}"))), None) \
            if (mind / state).is_dir() else None
        if hit is not None:
            return state, hit
    return "missing", None


def interventions_report(mind: Path) -> dict:
    """The window report over every batch record: what Autonomic's
    interventions were, how the human ruled them, the drafts they filed, the
    proposed 7b threshold and the revert state. Read-only."""
    import _rulings  # noqa: E402 — agents/physiology, on the path via _brief
    mind = Path(mind)
    records = _rulings.read_records(mind)
    cloud = [r["name"] for r in records if r["cloud"] and r["table"]["rows"]]
    cloud_judged = 0
    by_reflex: dict[str, int] = {}
    by_action: dict[str, int] = {}
    by_ruling = {k: 0 for k in _rulings.RULINGS + (_rulings.UNJUDGED,)}
    unjudged, incomplete, errors, shifts, rows_out = [], [], [], [], []
    drafts: dict[str, dict] = {}
    real_shifts: set[str] = set()
    for rec in records:
        table = rec["table"]
        errors += [f"{rec['name']}: {e}" for e in rec["errors"]]
        if table["more"] or table["too_large"]:
            incomplete.append({"record": rec["name"], "more": table["more"],
                               "too_large": table["too_large"]})
        if not table["rows"] and not table["too_large"]:
            continue
        shifts.append(rec["name"])
        f = mind / "batches" / f"{rec['name']}.md"
        try:
            brief = _brief.parse(f.read_text(encoding="utf-8", errors="replace"))["brief"]
            shadow = bool(brief) and _brief.is_shadow(brief)
        except (OSError, _brief.BriefError):
            shadow = False
        for row in table["rows"]:
            n = str(row.get("row", ""))
            ruling = _rulings.ruling_of(rec, row)
            by_ruling[ruling] += 1
            if ruling == _rulings.UNJUDGED:
                unjudged.append(f"{rec['name']} row {n}")
            elif not shadow:
                real_shifts.add(rec["name"])
                cloud_judged += rec["cloud"]
            reflex = row.get("reflex") or "?"
            by_reflex[reflex] = by_reflex.get(reflex, 0) + 1
            for act in _rulings.actions_of(row) or ["?"]:
                by_action[act] = by_action.get(act, 0) + 1
            draft = (row.get("draft") or "").strip()
            rows_out.append({"record": rec["name"], "row": n, "reflex": reflex,
                             "action": row.get("action", ""), "draft": draft,
                             "ruling": ruling, "shadow": shadow, "cloud": rec["cloud"]})
            if draft:
                d = drafts.setdefault(draft, {"path": draft, "shifts": []})
                if rec["name"] not in d["shifts"]:
                    d["shifts"].append(rec["name"])
    for d in drafts.values():
        state, f = _draft_state(mind, d["path"])
        text = ""
        if f is not None:
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                state = "missing"
        c = _CONSEQUENCE_RE.search(text)
        d.update({"state": state, "source_key": _brief.source_key(text) if text else "",
                  "consequence": c.group(1) if c else ""})
    keys: dict[str, list[str]] = {}
    for d in drafts.values():
        if d["source_key"]:
            seen = keys.setdefault(d["source_key"], [])
            seen += [s for s in d["shifts"] if s not in seen]
    repeated = [{"source_key": k, "shifts": sorted(v)} for k, v in sorted(keys.items())
                if len(v) >= 2]
    judged = sum(by_ruling[k] for k in _rulings.RULINGS)
    glance = sorted(d["path"] for d in drafts.values() if d["consequence"] == "glance")
    missing = []
    if judged < THRESHOLD_JUDGED:
        missing.append(f"judged rows: {judged} of {THRESHOLD_JUDGED}")
    if len(real_shifts) < THRESHOLD_SHIFTS:
        missing.append(f"real shifts with a judged row: {len(real_shifts)} of "
                       f"{THRESHOLD_SHIFTS}")
    if by_ruling["wrong"] > THRESHOLD_WRONG_MAX:
        missing.append(f"rows ruled wrong: {by_ruling['wrong']} (at most "
                       f"{THRESHOLD_WRONG_MAX})")
    if by_ruling["asked"] > THRESHOLD_ASKED_MAX:
        missing.append(f"rows ruled asked: {by_ruling['asked']} (at most "
                       f"{THRESHOLD_ASKED_MAX})")
    if by_ruling[_rulings.UNJUDGED]:
        missing.append(f"unjudged rows: {by_ruling[_rulings.UNJUDGED]} (all must be judged)")
    if incomplete:
        missing.append(f"evidence incomplete in {len(incomplete)} shift(s): rows not in "
                       "the record cannot be judged")
    if len(glance) < THRESHOLD_GLANCE_DRAFTS:
        missing.append(f"glance-sized organ drafts: {len(glance)} of "
                       f"{THRESHOLD_GLANCE_DRAFTS}")
    return {
        "records": len(records), "shifts": shifts, "rows": rows_out, "cloud": cloud,
        "by_reflex": dict(sorted(by_reflex.items())),
        "by_action": dict(sorted(by_action.items())), "by_ruling": by_ruling,
        "unjudged": unjudged, "incomplete": incomplete, "errors": errors,
        "drafts": sorted(drafts.values(), key=lambda d: d["path"]),
        "repeated_keys": repeated,
        "threshold": {"judged": THRESHOLD_JUDGED, "shifts": THRESHOLD_SHIFTS,
                      "wrong_max": THRESHOLD_WRONG_MAX, "asked_max": THRESHOLD_ASKED_MAX,
                      "glance_drafts": THRESHOLD_GLANCE_DRAFTS, "all_judged": True,
                      "real_shifts": sorted(real_shifts), "glance": glance,
                      "cloud_judged": cloud_judged,
                      "met": not missing, "missing": missing},
        "revert": _rulings.revert_standing(records),
    }


def interventions_lines(rep: dict) -> list[str]:
    """`batch interventions`' plain-text report."""
    def counts(d):
        return ", ".join(f"{k} {v}" for k, v in d.items()) or "none"
    out = [f"batch interventions: {len(rep['shifts'])} shift(s) with an intervention, "
           f"{len(rep['rows'])} row(s), over {rep['records']} record(s)"]
    if rep["shifts"]:
        out.append(f"shifts: {', '.join(rep['shifts'])}")
    if rep["cloud"]:
        out.append("of these, cloud shifts (one chat supervised, no watcher): "
                   + ", ".join(rep["cloud"]) + f"; {rep['threshold']['cloud_judged']} judged "
                   "row(s) from them")
    out += [f"by reflex: {counts(rep['by_reflex'])}",
            f"by action: {counts(rep['by_action'])}",
            f"by ruling: {counts(rep['by_ruling'])}"]
    if rep["unjudged"]:
        out.append(f"unjudged: {', '.join(rep['unjudged'])}")
    for inc in rep["incomplete"]:
        out.append(f"evidence incomplete: {inc['record']}: " +
                   ("the interventions file was too large; its rows are not in the record"
                    if inc["too_large"] else f"+{inc['more']} rows not in the record"))
    for e in rep["errors"]:
        out.append(f"error: {e}")
    if rep["repeated_keys"]:
        out.append("source keys intervened on in two or more shifts (the fix is overdue):")
        out += [f"  {r['source_key']}: {', '.join(r['shifts'])}" for r in rep["repeated_keys"]]
    if rep["drafts"]:
        out.append("drafts the interventions filed:")
        out += [f"  {d['path']} — {d['state']} — Consequence: {d['consequence'] or '?'} — "
                f"Source-key: {d['source_key'] or '?'} — shifts {', '.join(d['shifts'])}"
                for d in rep["drafts"]]
    t = rep["threshold"]
    out += ["", f"proposed 7b threshold (reported only; the human rules on it): at least "
                f"{t['judged']} judged rows over {t['shifts']} real shifts, at most "
                f"{t['wrong_max']} wrong and {t['asked_max']} asked, every row judged, and "
                f"{t['glance_drafts']} glance-sized organ drafts"]
    out.append("threshold: met" if t["met"] else "threshold: not met — " +
               "; ".join(t["missing"]))
    rev = rep["revert"]
    out.append(("revert: STANDS — " if rev["standing"] else "revert: none — ") + rev["why"])
    return out


def _main_interventions(argv: list[str]) -> int:
    """`batch interventions [--mind M] [--json]` — read-only: the window of
    judged interventions phase 7b rules on (physiology-life p7a)."""
    ap = argparse.ArgumentParser(prog="batch interventions")
    ap.add_argument("--mind", type=Path, default=None,
                    help="the PyAutoMind checkout (default: "
                         "$PYAUTO_MIND, else the workspace's)")
    ap.add_argument("--json", action="store_true", dest="as_json")
    a = ap.parse_args(argv)
    mind = (a.mind or BODY_MAP_PATH.parent).resolve()
    if not (mind / "batches").is_dir():
        print(f"batch interventions: no batches/ in {mind}", file=sys.stderr)
        return RC_NO_MIND
    rep = interventions_report(mind)
    if a.as_json:
        print(json.dumps(rep, indent=2))
    else:
        print("\n".join(interventions_lines(rep)))
    return RC_OK


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["collect"]:
        return _main_collect(argv[1:])
    if argv[:1] == ["calibrate"]:
        return _main_calibrate(argv[1:])
    if argv[:1] == ["interventions"]:
        return _main_interventions(argv[1:])
    if argv[:1] == ["deltas"]:
        return _main_deltas(argv[1:])
    if argv[:1] == ["maintain"]:
        import _maintain  # noqa: E402 — Phase 14.1/14.2; never from the tick
        return _maintain.main(argv[1:])
    if argv[:1] == ["incidents"]:
        import _incidents  # noqa: E402 — heart-recovery phase 3; read-only
        return _incidents.main(argv[1:], BODY_MAP_PATH.parent)
    if argv[:1] == ["recovery"]:
        import _recovery  # noqa: E402 — heart-recovery phase 5; never from the tick
        return _recovery.main(argv[1:], BODY_MAP_PATH.parent,
                              lambda mind, a: write_hold(mind, a, False))
    ap = argparse.ArgumentParser(
        prog="batch",
        epilog="batch maintain --dry-run | --file --mind DIR [--cap 'glance 5, judge 3'] "
               "| --regrade --mind DIR [--write] "
               "[--sources census,monitoring,release,hygiene,timing,noise] [--json]: list "
               "maintenance "
               "findings, or file them as draft prompts (Phases 14.1-14.2; "
               "`batch maintain -h`). batch deltas <record> [--refresh]: append a "
               "maintenance shift's `## Board deltas` (Phase 14.4; `batch deltas -h`)")
    ap.add_argument("verb", choices=["plan", "brief", "digest", "watch",
                                     "slice", "premise", "green", "ready", "maintain"],
                    nargs="?",
                    default="plan")
    ap.add_argument("prompt", nargs="?", default="",
                    help="slice: the needs-slicing prompt to decompose; "
                         "premise: the draft whose premise to check")
    ap.add_argument("--mind", type=Path, default=None,
                    help="the PyAutoMind checkout (default: "
                         "$PYAUTO_MIND, else the workspace's)")
    ap.add_argument("--budget", type=int, default=DEFAULT_REVIEW_BUDGET,
                    help="review-minutes available in the slot")
    ap.add_argument("--awaiting-review", type=int, default=None,
                    help="tasks already awaiting review (backpressure input); "
                         "default: derived from active.md")
    ap.add_argument("--cap", type=int, default=DEFAULT_BACKPRESSURE_CAP)
    ap.add_argument("--lane", default="", help="override the detected session lane")
    ap.add_argument("--attended", action="store_true",
                    help="plan: a human at the keyboard picks for THIS session — "
                         "an absent Lane reads as any and an empty queue.md "
                         "does not stop the backlog dip (default: unattended, "
                         "both fail closed; see AUTONOMY.md)")
    ap.add_argument("--json", action="store_true", dest="as_json")
    # brief / plan
    ap.add_argument("--check", default="", metavar="FILE", nargs="?", const=True,
                    help="brief: validate this shift brief against "
                         "PyAutoMind/batches/AGENTS.md; watch --stream: only say "
                         "whether the stream is attachable now (no FILE)")
    ap.add_argument("--new", default="", metavar="SLOT",
                    help="brief: print a skeleton shift brief for SLOT (e.g. "
                         "<YYYY-MM-DD>-am) whose goals: come from goals.md; "
                         "needs --review-at; --out FILE writes it instead")
    ap.add_argument("--leg4", default="", metavar="MEMBER",
                    help="brief: the leg-4 matcher — print MEMBER's confirmed "
                         "expected-effects lines in --record FILE and refuse the "
                         "ones still carrying the " + _brief.EXPECTED_EFFECTS_DRAFT_MARKER
                         + " marker; exit 0 with a confirmed line, 1 without "
                         "(ruling R8)")
    ap.add_argument("--lanes", default="", metavar="LANES",
                    help="brief --new: the lanes: to write, exactly (space- or "
                         "comma-separated, of: " + " ".join(LANE_VALUES) + "); "
                         "default: what this host has (any local-dev ral, plus "
                         "wsl-data on WSL with the data mount, gpu when a GPU "
                         "is visible)")
    # the keep-Heart-green lane: `brief --new` and `green`
    ap.add_argument("--green", default="", choices=("",) + _green.MODES,
                    help="brief --new / green: the keep-Heart-green lane — off | "
                         "report | file (bug drafts) | pick (file, then name them "
                         f"as tasks; opt-in). Default: ${_green.MODE_ENV}, else "
                         f"{_green.DEFAULT_MODE} for brief --new, report for green. "
                         "It writes only with --out and an explicit, non-canonical "
                         "--mind")
    ap.add_argument("--green-cap", type=int, default=_green.DEFAULT_CAP,
                    help="brief --new / green: at most this many new drafts")
    ap.add_argument("--issue", default="", metavar="URL",
                    help="brief --new: the shift issue to write as `issue:` instead "
                         "of creating one (with --out, `brief --new` makes one "
                         "`gh issue create` on PyAutoMind unless this is given or "
                         "$PYAUTO_BRIEF_ISSUE=off)")
    ap.add_argument("--heart-json", default="", metavar="FILE",
                    help="brief --new / --check / green: read this saved `readiness --json` "
                         "or state.json instead of Heart (a replay; --at sets now)")
    ap.add_argument("--brief", default="", metavar="FILE",
                    help="plan: compose inside this shift brief (named tasks "
                         "first, then its backlog policy)")
    # slice
    ap.add_argument("--slices", default="", metavar="FILE",
                    help="slice: an agent-authored slice plan (numbered items "
                         "with *Witness:* fields) instead of the parent's own "
                         "`## Slices`/`## Phases` section")
    # digest
    ap.add_argument("--record", default="", metavar="FILE",
                    help="digest / watch / brief --leg4: the shift brief record (read-only — "
                         "the watcher alone writes and posts the digest)")
    ap.add_argument("--home", type=Path, default=None,
                    help="digest / watch: the watcher's state directory "
                         "(default: $PYAUTO_ORCHESTRATOR_HOME, else .orchestrator)")
    # ready
    ap.add_argument("--queue", type=Path, default=None, metavar="SLOT_DIR", dest="queue_slot",
                    help="ready: queue each new ruling as a question-add op in this "
                         "shift slot's Mind-writer ledger (default: a dry run that "
                         "writes nothing); --apply instead writes them into --mind's "
                         "questions.md on a session branch (never main, no commit)")
    # watch
    ap.add_argument("--once", action="store_true",
                    help="watch: print one snapshot and exit")
    ap.add_argument("--interval", type=float, default=30.0,
                    help="watch: seconds between refreshes (at least 30)")
    ap.add_argument("--stream", action="store_true",
                    help="watch: print the shift's events, one plain line each, "
                         "until the shift ends (the cockpit's watch; local reads only)")
    ap.add_argument("--from", type=int, default=None, dest="from_seq", metavar="SEQ",
                    help="watch --stream: print every event after this seq first")
    ap.add_argument("--for", type=float, default=None, dest="for_min", metavar="MIN",
                    help="watch --stream: end this segment after MIN minutes "
                         "(prints `segment-end next=--from N`, exit 3)")
    # premise (and the premise leg of `brief --check`)
    ap.add_argument("--root", type=Path, default=None,
                    help="premise: the workspace root holding the repo checkouts "
                         "(default: $PYAUTO_ROOT, else derived)")
    ap.add_argument("--no-fetch", action="store_true",
                    help="premise: read the cached origin/main, do not fetch")
    ap.add_argument("--at", default="",
                    help="premise: judge main as it stood at this ISO time (a replay)")
    ap.add_argument("--offline", action="store_true",
                    help="premise: do not read issue/PR state with gh")
    ap.add_argument("--write-verified", action="store_true",
                    help="premise: on `ok`, stamp `Verified: <date> <sha>` into the "
                         "draft — as a ledger op inside a shift, else in place")
    ap.add_argument("--no-premise", action="store_true",
                    help="brief: skip the premise check of the named tasks")
    # shared by several verbs
    ap.add_argument("--fetch", action="store_true",
                    help="ready: fetch origin before reading main")
    ap.add_argument("--apply", action="store_true",
                    help="slice: write the children; ready: write the rulings "
                         "into --mind's questions.md")
    ap.add_argument("--out", default="",
                    help="brief --new: write the brief to this file")
    # the maintenance brief (Phase 14.3, PyAutoBrain#737)
    ap.add_argument("--maintenance", action="store_true",
                    help="brief --new: a maintenance brief — read the boards (14.1), "
                         "file through the writer (14.2) into --mind (a linked worktree "
                         "or non-git directory, with --out) and name the generated "
                         "prompts as its tasks; `shadow: yes` unless --live")
    ap.add_argument("--live", action="store_true",
                    help="brief --new --maintenance: a live brief (no `shadow:`); "
                         "the human's word for the shift is --live plus "
                         "`merge-cap:` above 0")
    # the two-process brief (physiology-life p6c, PyAutoBrain#843)
    ap.add_argument("--worker-backend", choices=("claude", "codex"))
    ap.add_argument("--support-backend", choices=("claude", "codex"),
                    help="Independent review, close-out, update and attention (default claude)")
    ap.add_argument("--codex-model")
    ap.add_argument("--codex-effort", choices=("low", "medium", "high", "xhigh"))
    ap.add_argument("--processes", default="", metavar="SHARES",
                    help="brief --new: one brief with a Growth and a Homeostasis "
                         "block, `growth=N,homeostasis=M` (whole percents, summing "
                         "to at most 100): the dev composer's goals, tasks and dip "
                         "in Growth's, the maintenance writer's prompts and "
                         "`maintenance:` in Homeostasis's (it files as --maintenance "
                         "does: --mind a linked worktree, --home). Live unless "
                         "--shadow; `merge-cap: 5`, split by share. An optional "
                         "`adaptation=K` adds an Adaptation block naming --campaigns "
                         "(homeostasis then optional; `adaptation=K` alone is an "
                         "Adaptation-only brief); it merges nothing")
    ap.add_argument("--campaigns", default="", metavar="IDS",
                    help="brief --new --processes …,adaptation=K: the Pulse or "
                         "Insight campaigns the Adaptation block names, "
                         "`<id>[,<id>]` (`pulse:<id>`/`insight:<id>` when both "
                         "boards hold it); required with adaptation=, refused "
                         "without it; each must be eligible on its board")
    ap.add_argument("--shadow", action="store_true",
                    help="brief --new --processes: the whole shift proposes only "
                         "(`shadow: yes`)")
    ap.add_argument("--gate-open", action="store_true", dest="gate_open",
                    help="retired 2026-11-29 (AUTONOMY \"Stage-2 unattended `glance` "
                         "granted — 2026-11-29\", PyAutoBrain#757): accepted, no "
                         "effect, writes nothing")
    ap.add_argument("--sources", default="",
                    help="brief --new --maintenance: board sources, a subset of "
                         + ",".join(_brief.MAINTENANCE_SOURCES) + " (default: all)")
    ap.add_argument("--maintenance-cap",
                    default=_brief.caps_text(_brief.MAINTENANCE_DEFAULT_CAPS),
                    help="brief --new --maintenance: file and name at most this many "
                         "per tier — `glance 5, judge 3` (the default), or a whole "
                         "number for every tier")
    ap.add_argument("--maintenance-tiers", default=",".join(_brief.MAINTENANCE_DEFAULT_TIERS),
                    help="brief --new --maintenance: Consequence tiers it may name")
    ap.add_argument("--board-json", default="", metavar="FILE",
                    help="brief --new --maintenance: a saved Heart board.json")
    ap.add_argument("--census-json", default="", metavar="FILE",
                    help="brief --new --maintenance: a saved no_run_census.json")
    ap.add_argument("--hygiene-json", default="", metavar="FILE",
                    help="brief --new --maintenance: a saved hygiene ledger (Phase 14.5)")
    ap.add_argument("--gates-json", default="", metavar="FILE",
                    help="brief --new --maintenance: a saved Heart timings/gates.jsonl "
                         "for the board snapshot (Phase 14.4)")
    ap.add_argument("--review-at", default="",
                    help="when you expect to be back — the shift is dispatch "
                         "-> review-at, and it is yours to declare")
    a = ap.parse_args(argv)

    lane = a.lane or detect_lane()
    a.mind_explicit = a.mind is not None
    mind = (a.mind or BODY_MAP_PATH.parent).resolve()
    if a.prompt and a.verb not in ("slice", "premise"):
        print(f"batch {a.verb}: unexpected argument {a.prompt!r}", file=sys.stderr)
        return RC_USAGE
    if a.slices and a.verb != "slice":
        print("batch: --slices belongs to `batch slice`", file=sys.stderr)
        return RC_USAGE
    try:
        if a.verb == "slice":
            return _main_slice(mind, a)
        if a.verb == "premise":
            return _main_premise(mind, a)
        if a.verb == "brief":
            return _main_brief(mind, a)
        if a.verb == "digest":
            return _main_digest(mind, a)
        if a.verb == "watch":
            return _main_watch(a)
        if a.verb == "green":
            return _main_green(mind, a)
        if a.verb == "ready":
            return _main_ready(mind, a)
        if a.verb == "maintain":  # normally intercepted above, before argparse
            import _maintain  # noqa: E402
            return _maintain.main(argv[1:])
        return _main_plan(mind, a, lane)
    except BatchUsageError as e:
        print(e, file=sys.stderr)
        return RC_USAGE


def _main_ready(mind: Path, a) -> int:
    """`batch ready [--queue SLOT_DIR | --apply] [--fetch] [--root DIR]` — the
    readiness pass (`_ready`): every queue.md entry's next unit(s), their
    gates, and the rulings it would file. A dry run by default; the premise
    check is offline unless `--fetch`."""
    import _ready
    if a.queue_slot is not None and a.apply:
        raise BatchUsageError("batch ready: --queue and --apply are exclusive")
    if not (mind / "queue.md").is_file() and not (mind / "draft").is_dir():
        print(f"batch: no PyAutoMind backlog at {mind}", file=sys.stderr)
        return RC_NO_MIND
    slot = a.queue_slot.resolve() if a.queue_slot is not None else None
    if slot is not None and _ready.slot_refusal(slot):
        print(_ready.slot_refusal(slot), file=sys.stderr)
        return RC_USAGE
    res = _ready.run(mind, root=a.root, fetch=a.fetch,
                     shift=slot.name if slot is not None else "")
    if a.apply:
        try:
            written = _ready.apply(res, mind)
        except _ready.ApplyRefused as e:
            print(e, file=sys.stderr)
            return RC_USAGE
        print(_ready.report(res, written=written))
        return RC_OK
    if slot is not None:
        try:
            queued = _ready.queue(res, slot)
        except _ready.QueueRefused as e:
            print(e, file=sys.stderr)
            return RC_USAGE
        print(_ready.report(res, queued=queued, slot=slot))
        return RC_OK
    if a.as_json:
        print(json.dumps({k: v for k, v in res.items()}, indent=2, default=str))
    else:
        print(_ready.report(res))
    return RC_OK


def _main_slice(mind: Path, a) -> int:
    """`batch slice <prompt> [--slices FILE] [--apply] [--json]` — propose the
    children of a needs-slicing prompt; only `--apply` writes (`_slice`)."""
    import _slice
    if not a.prompt:
        print("batch slice: name the needs-slicing prompt to slice",
              file=sys.stderr)
        return RC_USAGE
    used = [f"--{f}" for f in NOT_PLAN if f != "apply" and getattr(a, f)]
    if used:
        print(f"batch slice: {', '.join(used)} do(es) not belong to `batch slice`",
              file=sys.stderr)
        return RC_USAGE
    if not (mind / "draft").is_dir():
        print(f"batch: no PyAutoMind backlog at {mind}", file=sys.stderr)
        return RC_NO_MIND
    try:
        d = _slice.propose(mind, a.prompt, slices_file=a.slices)
        written = _slice.apply(mind, d) if a.apply and d["ok"] else []
    except _slice.SliceError as e:
        print(e, file=sys.stderr)
        return RC_USAGE
    if a.as_json:
        print(json.dumps({**d, "written": written}, indent=2))
    else:
        print(_slice.report(d, applied=written))
        if a.apply and not d["ok"]:
            print("(--apply refused: the proposal has refusals)")
    return RC_OK if d["ok"] else RC_FINDINGS


def _premise_root(a) -> Path:
    if a.root is not None:
        return a.root.resolve()
    return Path(os.environ.get("PYAUTO_ROOT") or pyauto_root()).resolve()


def _main_premise(mind: Path, a) -> int:
    """`batch premise <draft> [--write-verified] [--at ISO] [--no-fetch] [--json]` —
    does the draft's premise still hold on a fresh main? (`_premise`)

    Exit 0 on `ok` or `unknown`, 1 on `obsolete`: a dispatched worker stops on
    1 and reports the evidence instead of implementing."""
    import _premise
    if not a.prompt:
        print("batch premise: name the draft to check", file=sys.stderr)
        return RC_USAGE
    draft = Path(a.prompt)
    if not draft.is_file():
        draft = find_prompt(mind, a.prompt) or draft
    if not draft.is_file():
        print(f"batch premise: no such draft {a.prompt}", file=sys.stderr)
        return RC_USAGE
    try:
        root = _premise_root(a)
    except Exception as e:  # noqa: BLE001 — degrade to unknown, never exit 1
        root = Path(".")
        print(f"batch premise: no workspace root ({e})", file=sys.stderr)
    res = _premise.safe_check(draft.resolve(), root, fetch=not a.no_fetch,
                              at=a.at or None, offline=a.offline)
    if a.write_verified:
        import _mind_writer
        try:
            res["recorded"] = record_verified(mind, draft.resolve(), res)
        except _mind_writer.ShiftEnvMismatch as e:
            print(f"batch premise: {e}", file=sys.stderr)
            return RC_USAGE
    if a.as_json:
        print(json.dumps(res, indent=2))
    else:
        print(_premise.report(res))
        if a.write_verified:
            print(f"  Verified: {res['recorded']}")
    return RC_FINDINGS if res["status"] == "obsolete" else RC_OK


def record_verified(mind: Path, draft: Path, res: dict) -> str:
    """Stamp `Verified: <date> <sha>` on an `ok` draft.

    Inside a shift (`$PYAUTO_SHIFT_LEDGER_DIR` set) this is a `set-header`
    ledger op the orchestrator commits — a worker never writes PyAutoMind
    (AUTONOMY.md, "One Mind writer per shift"). Outside one it edits the file
    in place and commits nothing. Only `ok` is stamped: a header saying
    "verified" on an obsolete or unchecked premise would be a lie."""
    import _mind_writer
    if res["status"] != "ok":
        return f"not stamped ({res['status']})"
    import _premise
    value = _premise.verified_value(res)
    try:
        rel = draft.relative_to(mind.resolve()).as_posix()
    except ValueError:
        return "not stamped (the draft is not inside the Mind)"
    ledger = _mind_writer.shift_ledger_dir()   # raises on another shift's ledger
    if ledger:
        op = {"op": "set-header", "path": rel, "key": _premise.VERIFIED_KEY,
              "value": value}
        queued = _mind_writer.queue_op(ledger, op)
        return f"queued set-header {rel} → {queued.name}"
    draft.write_text(_mind_writer.set_header(draft.read_text(encoding="utf-8"),
                                             _premise.VERIFIED_KEY, value),
                     encoding="utf-8")
    return f"wrote {_premise.VERIFIED_KEY}: {value} into {rel} (not committed)"


def brief_premises(brief_path: Path, mind: Path, root: Path, *, fetch: bool = True,
                   offline: bool = False) -> list[dict]:
    """The premise verdict of every named task in a brief that resolves.

    Run by `batch brief --check` so a stale pick is flagged before the shift
    starts rather than discovered by the worker it would have cost."""
    import _premise
    try:
        rec = _brief.parse(brief_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, _brief.BriefError):
        return []
    if rec["brief"] is None:
        return []
    views: dict = {}
    out = []
    for task in _brief.tasks_of(rec["brief"]):
        f = _brief._resolve(mind, task)
        if f is not None:
            out.append({**_premise.safe_check(f, root, fetch=fetch, offline=offline,
                                              views=views), "task": task})
    return out


def _main_digest(mind: Path, a) -> int:
    """`batch digest --record <file>` — print the shift's digest; writes nothing.

    The record append and the one issue comment are the watcher's, at
    `review-at:` (`_orchestrator.finish_shift`); this verb is how a person or a
    session reads the digest before then."""
    if not a.record:
        print("batch digest: --record <file> is required", file=sys.stderr)
        return RC_USAGE
    import _digest
    import _orchestrator
    record = Path(a.record)
    record_text = record.read_text(encoding="utf-8")
    rec = _brief.parse(record_text)
    brief = rec["brief"]
    if brief is None:
        print(f"batch digest: {record} has no brief: block", file=sys.stderr)
        return RC_USAGE
    slot = _orchestrator.slot_dir(record, a.home)
    issue = (rec["top"].get("issue") or {}).get("value", "")
    counters = _orchestrator.read_counters(slot)
    print(_digest.build(_brief.effective(brief, counters), slot, counters,
                        issue=issue, record=record_text), end="")
    return RC_OK


def _main_watch(a) -> int:
    """`batch watch --record <file> [--once] [--interval N]` — a live view of a
    running shift; writes nothing anywhere (`_watch`). With `--stream`, the
    shift's event stream (`_watch.stream`)."""
    import _watch
    if isinstance(a.check, str) and a.check:
        print("batch watch: --check takes no file (the record is --record)", file=sys.stderr)
        return RC_USAGE
    if a.stream or a.check is True:
        env = _watch.env_file()
        record = Path(a.record or env.get("PYAUTO_SHIFT_BRIEF") or "")
        if not str(record) or not record.is_file():
            print(f"batch watch --stream: no brief record ({record or 'none'}; pass --record "
                  "or set PYAUTO_SHIFT_BRIEF in the orchestrator env file)", file=sys.stderr)
            return RC_USAGE
        home = a.home or (Path(env["PYAUTO_ORCHESTRATOR_HOME"])
                          if env.get("PYAUTO_ORCHESTRATOR_HOME") else None)
        import _orchestrator
        return _watch.stream(record, _orchestrator.slot_dir(record, home),
                             from_seq=a.from_seq, for_min=a.for_min, as_json=a.as_json,
                             check=a.check is True)
    if not a.record:
        print("batch watch: --record <file> is required", file=sys.stderr)
        return RC_USAGE
    import _orchestrator
    record = Path(a.record)
    if not record.is_file():
        print(f"batch watch: no such brief record {record}", file=sys.stderr)
        return RC_USAGE
    return _watch.watch(record, _orchestrator.slot_dir(record, a.home),
                        interval=a.interval, once=a.once)


#: A brief's slot names its record, `batches/<slot>.md`. A digit suffix
#: (`-pm2`) names a fresh same-day brief, e.g. after an early close.
SLOT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-(am|pm)([2-9])?$")
#: Defaults `brief --new` writes for the keys the human usually leaves alone.
#: `merge-cap: 0` is the safe one: nothing merges unattended until raised.
#: RAL is in `lanes:` by default: a shift that leaves it out rejects every
#: `Lane: ral` phase the human has queued.
NEW_BRIEF_DEFAULTS = {"review-minutes": str(DEFAULT_REVIEW_BUDGET),
                      "lanes": "any local-dev ral", "merge-cap": "0",
                      "token-budget": "5000000"}
#: The `ral-allowance:` `brief --new` writes beside `ral` in `lanes:` — the
#: block `brief --check` requires then. Edit it per shift. `gpu-hours` is 0
#: and `partition` is `ral`: a GPU packet (`gres`, on `gpu`) is refused until
#: the human grants gpu-hours AND adds `gpu` to `partition` (the allowance's
#: partition list binds GPU packets too), because the eight A100s are the
#: cluster's scarcest resource (phase 5).
NEW_BRIEF_RAL_ALLOWANCE = {"packets": "2", "partition": "ral", "cpu-hours": "64",
                           "gpu-hours": "0"}

#: `off` skips the host probes: `brief --new` then writes `NEW_BRIEF_DEFAULTS`
#: lanes as before. The test suite sets it (`tests/conftest.py`), like the
#: other launch probes, so a run on the laptop and a run in CI agree.
HOST_PROBE_ENV = "PYAUTO_HOST_PROBE"
#: Where a WSL host has the data `Lane: wsl-data` names (`PyAutoMind/
#: REFERENCE.md`: "data under `/mnt/c`").
WSL_DATA_MOUNT = Path("/mnt/c/Users")
#: Where WSL puts `nvidia-smi` when it is not on PATH.
WSL_NVIDIA_SMI = Path("/usr/lib/wsl/lib/nvidia-smi")


def _wsl_data_visible() -> bool:
    """True on a WSL host whose Windows data mount is there (`wsl-data`)."""
    try:
        kernel = Path("/proc/version").read_text(encoding="utf-8", errors="replace")
    except OSError:
        kernel = ""
    wsl = "microsoft" in kernel.lower() or bool(os.environ.get("WSL_DISTRO_NAME"))
    return wsl and WSL_DATA_MOUNT.is_dir()


def _gpu_visible() -> bool:
    """True when `nvidia-smi -L` lists a GPU (`gpu`). No driver, no GPU."""
    exe = shutil.which("nvidia-smi") or (str(WSL_NVIDIA_SMI) if WSL_NVIDIA_SMI.is_file()
                                         else "")
    if not exe:
        return False
    try:
        out = subprocess.run([exe, "-L"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0 and "GPU" in out.stdout


def host_lanes() -> list[str]:
    """The lanes this host has, for `brief --new` (epic shift-reliability,
    phase 1c): `NEW_BRIEF_DEFAULTS` lanes (`ral` stays: its launch probe is a
    warning only), plus `wsl-data` on WSL with the data mount and `gpu` only
    when a GPU is visible. In `LANE_VALUES`."""
    have = set(NEW_BRIEF_DEFAULTS["lanes"].split())
    if os.environ.get(HOST_PROBE_ENV, "").strip().lower() != "off":
        if _wsl_data_visible():
            have.add("wsl-data")
        if _gpu_visible():
            have.add("gpu")
    return [lane for lane in LANE_VALUES if lane in have]


def brief_lanes(a) -> tuple[list[str], str]:
    """(lanes, source) for `brief --new`: an explicit `--lanes` exactly, else
    `host_lanes()`. `--lanes` takes lanes separated by spaces or commas."""
    given = (getattr(a, "lanes", "") or "").replace(",", " ").split()
    if not given:
        return host_lanes(), "host"
    bad = [lane for lane in given if lane not in LANE_VALUES]
    if bad:
        raise BatchUsageError(f"batch: --lanes {' '.join(bad)!s} — each one of "
                              + " ".join(LANE_VALUES))
    return [lane for lane in LANE_VALUES if lane in given], "--lanes"


def _last_brief_goals(mind: Path) -> tuple[str, list[str]] | None:
    """(record name, goal texts) of the newest batch record with a brief."""
    records = sorted(f for f in (mind / "batches").glob("*.md") if f.name != "AGENTS.md")
    for f in reversed(records):
        try:
            brief = _brief.parse(f.read_text(encoding="utf-8", errors="replace"))["brief"]
        except (OSError, _brief.BriefError):
            continue
        if brief and brief.get("goals"):
            goals = [re.sub(r"^\d+\.\s*", "", c["text"])
                     for c in brief["goals"]["children"]]
            return f.name, [g for g in goals if not g.startswith(_green.GOAL_PREFIX)]
    return None


def goals_report(mind: Path) -> list[str]:
    """What `brief --new` tells the human on stderr: how the goals changed
    since the newest brief."""
    goals = [g["text"] for g in read_goals(mind)]
    L = []
    last = _last_brief_goals(mind)
    if last is None:
        L.append("goals: no earlier brief to compare with")
        return L
    name, before = last
    added = [g for g in goals if g not in before]
    dropped = [g for g in before if g not in goals]
    moved = [(g, before.index(g) + 1, goals.index(g) + 1) for g in goals
             if g in before and before.index(g) != goals.index(g)]
    if not (added or dropped or moved):
        L.append(f"goals: unchanged since {name}")
        return L
    L.append(f"goals since {name}:")
    L += [f"  + {g}" for g in added] + [f"  - {g}" for g in dropped]
    L += [f"  ~ {g} ({a} → {b})" for g, a, b in moved]
    return L


#: `brief --new`'s scope when no goal names an epic or tag: the tiers a shift
#: may merge, under the `backlog: scoped` reach rule.
NEW_BRIEF_SCOPED_TIERS = ("notify", "glance")


#: A queued standalone prompt `brief --new` writes into `tasks:`.
FATE_TAKEN = "taken — named in the brief's tasks:"


def _record_lookup(records: list[dict]) -> tuple[dict, dict]:
    by_path = {r.get("path") or "": r for r in records}
    by_name: dict[str, dict] = {}
    for r in records:
        by_name.setdefault(Path(r.get("path") or "").name, r)
    return by_path, by_name


def _unsurveyed_why(mind: Path, ref: str) -> str:
    """Why a queue entry has no draft record: issued (`active/`) or gone."""
    if (Path(mind) / "active" / Path(ref).name).is_file():
        return NAMED_IN_ACTIVE
    return "no prompt at this path in draft/ or active/"


def standalone_task_why(r: dict, next_phase: dict[str, float],
                        lanes: set[str]) -> str:
    """Why `brief --new` does not name this queued standalone prompt in
    `tasks:`, or "" when it does (ruling R1, epic shift-reliability).

    A named task skips the shift's dip gates (`plan`), so every gate a named
    task would skip is applied here instead: `pool_gate` (done, looks
    shipped, phase order, a `Gate:` line, `Autonomy: human-required`,
    `Unattended:` never / needs-slicing / an unknown value, an open
    `Blocked-by:`), then the self-organ rule, a missing `Witness:`, a missing
    `Lane:`, and a lane the brief does not grant."""
    why = pool_gate(r, next_phase) or self_organ_why(r)
    if why:
        return why
    if not r.get("witness"):
        return ("no Witness — a shift takes only witnessed drafts "
                "(declare one to make it pickable)")
    if lane_absent_why(r):
        return lane_absent_why(r)
    if r["lane"] not in lanes:
        return f"lane {r['lane']} not in the brief's lanes"
    return ""


def queued_task_fates(mind: Path, records: list[dict], queue: list[str],
                      lanes=None, epic_ledgers: dict[str, str] | None = None
                      ) -> list[dict]:
    """One entry per queue.md entry, in queue order: whether `brief --new`
    names it in `tasks:` (`taken`), or why not and a one-line `fix`.

    Every queued standalone prompt is named whatever its consequence tier;
    the tier dip (`scoped: tiers:`) and `_brief._scoped_match` are not
    widened. A queued epic ledger is not a task: its phases come in through
    `scoped: epics:` as before."""
    by_path, by_name = _record_lookup(records)
    next_phase = next_phases(records)
    lanes = set(lanes if lanes is not None else NEW_BRIEF_DEFAULTS["lanes"].split())
    ledgers = epic_ledgers or {}
    ledger_names = {Path(p).name: e for p, e in ledgers.items()}
    out = []
    for i, q in enumerate(queue):
        r = by_path.get(q) or by_name.get(Path(q).name)
        slug = (r.get("epic") if r and r.get("ledger") else "") \
            or ledgers.get(q) or ledger_names.get(Path(q).name, "")
        if slug:
            why = f"epic ledger — its phases come in through `scoped: epics: {slug}`"
        elif r is None:
            why = _unsurveyed_why(mind, q)
        else:
            why = standalone_task_why(r, next_phase, lanes)
        path = r["path"] if r else q
        out.append({"rank": i + 1, "ref": q, "path": path, "taken": not why,
                    "epic_ledger": bool(slug), "why": why or FATE_TAKEN,
                    "fix": "" if not why or slug else fix_for(why)})
    return out


def fate_line(f: dict) -> str:
    """One queue entry's fate as `brief --new` / `--check` print it."""
    head = f"queue.md #{f['rank']} {Path(f['ref']).stem}: "
    if f["taken"]:
        return head + f["why"]
    return head + f"not taken — {f['why']}" + (f" · fix: {f['fix']}" if f["fix"] else "")


#: (substring of a planner reason, the one-line fix the human can apply).
#: First match wins; the reasons are the planner's own words.
FIXES = (
    ("Status: says the work is already done",
     "close it into complete/ (lifecycle close)"),
    ("looks shipped", "close it, or dismiss the flag"),
    ("is not next", "ship the epic's earlier phase first"),
    ("Gate:", "remove the Gate: line once the human condition holds"),
    ("autonomy human-required", "run it attended (/start_dev), or lower Autonomy: "
                                "when its plan settles every judgement"),
    ("unknown Unattended", "spell Unattended: as ready, needs-slicing or never"),
    ("unattended: needs-slicing", "slice it (batch slice <prompt>)"),
    ("unattended: never", "run it attended, or set Unattended: ready if it fits one run"),
    ("waits for ", "clear Blocked-by {blocked} once it lands"),
    ("declares Blocked-by", "clear its Blocked-by line once it lands"),
    ("a shift never changes its own", "run it attended via /start_dev --auto"),
    ("no Witness", "declare a Witness:"),
    ("lane absent", "declare a Lane:"),
    ("lane invalid", "declare a valid Lane:"),
    ("not in the brief's lanes", "add lane {lane} to the brief's lanes:"),
    ("session ", "add lane {lane}, or run it where that lane is"),
    ("excluded by the brief", "drop it from the brief's exclude:"),
    ("outside the brief", "name it in the brief's tasks:"),
    ("held by ", "none — it starts once the holder's worker ends or its claim clears"),
    ("claimed", "none — it starts once that claim clears"),
    ("one Phase: task per epic", "none — it waits for its epic's phase in this shift"),
    ("would exceed the budget", "raise the brief's review-minutes:"),
    ("queue.md empty", "queue it in queue.md"),
    ("already issued", "none — it resumes in a shift only after an answered question"),
    ("no prompt at this path", "fix or drop the queue.md entry"),
)


def fix_for(why: str) -> str:
    """The one-line fix for a planner reason, or "" when none is known. For
    a reason with a `named, it would still not start — ` tail, the tail's."""
    why = why.split("named, it would still not start — ", 1)[-1]
    for key, fix in FIXES:
        if key in why:
            m = re.search(r"waits for (.+?) \(its Blocked-by\)", why)
            lane = re.search(r"lane (\S+?),? (?:not in|session)", why)
            blocked = re.sub(r"\s*\([^()]*\)", "", m.group(1)) if m else ""
            return fix.format(blocked=blocked,
                              lane=lane.group(1) if lane else "")
    return ""


def lanes_fix(lanes: list[str]) -> str:
    """The fix for a queued epic with next-phase members these lanes would
    admit, or "" when there are none."""
    if not lanes:
        return ""
    return (f"add lane {lanes[0]} to the brief's lanes:" if len(lanes) == 1
            else f"add lanes {' '.join(lanes)} to the brief's lanes:")


def new_brief(mind: Path, slot: str, review_at: str, now=None,
              heart: dict | None = None, issue: str = "",
              fates: list[dict] | None = None,
              records: list[dict] | None = None,
              lanes: list[str] | None = None) -> str:
    """A skeleton shift brief whose `goals:` are `goals.md`'s, in order.

    `goals.md` has one kind of writer, the human (by hand or in chat), so
    every goal is copied as their word. `backlog: scoped` covers the union of
    the goals' `epics:`/`tags:`; with none named, `scoped` by the tiers a shift
    may merge (`NEW_BRIEF_SCOPED_TIERS`). Every other required key
    gets a default the human edits. Writing the record (with its `review-at:`)
    is the dispatch, so this only composes the text (batches/AGENTS.md
    "Shift brief").

    `heart` is the keep-Heart-green lane's result (`_green.run`): its picks
    become a last `heart-green` goal plus named `tasks:`, and its report the
    record's `## Heart` section.

    `issue` is the shift issue (`create_shift_issue`), written as `issue:`:
    `brief --check` refuses a live brief without it.

    `fates` is `queued_task_fates` (computed when not given): every queued
    standalone prompt it takes is named in `tasks:`, in queue order, before
    the heart-green picks (ruling R1, epic shift-reliability). The `scoped:`
    dip is unchanged, so `_brief._scoped_match` reads an older brief as
    before. `records` is `survey(mind)` when the caller already has it.

    `lanes` is what `lanes:` grants (`brief_lanes`: `--lanes`, else the
    host's); none given, `NEW_BRIEF_DEFAULTS`. `ral-allowance:` is written
    only beside a granted `ral`."""
    goals = read_goals(mind)
    now = now or _dt.datetime.now(_dt.timezone.utc)
    epics: list[str] = []
    tags: list[str] = []
    for g in goals:
        epics += [e for e in g["epics"] if e not in epics]
        tags += [t for t in g["tags"] if t not in tags]
    # A queued epic ledger queues its phases, so its epic is in scope:
    # without it a `scoped` brief would keep out the work the queue asks for.
    goal_scoped = bool(epics or tags)
    records = survey(mind) if records is None else records
    queue, ledgers = read_queue(mind), read_epic_ledgers(mind)
    queued = [e for e in queued_epics(queue, records, ledgers) if e not in epics]
    lanes = list(lanes) if lanes else NEW_BRIEF_DEFAULTS["lanes"].split()
    if fates is None:
        fates = queued_task_fates(mind, records, queue, lanes=lanes,
                                  epic_ledgers=ledgers)
    shift = {"am": "morning", "pm": "afternoon"}.get(
        slot.rsplit("-", 1)[-1].rstrip("0123456789"), slot)
    L = [f"# Batch {slot.rsplit('-', 1)[0]} {slot.rsplit('-', 1)[-1]}",
         f"- dispatched: {now.strftime('%Y-%m-%dT%H:%MZ')}",
         f"- review-at: {review_at}",
         f"- shift: {shift}"]
    if issue:
        L.append(f"- issue: {issue}")
    L += ["- brief:",
          "  - process: growth                 # "
          f"{_brief.PROCESSES['growth']['label']}; a tag only",
          "  - goals:                          # from goals.md, in order"]
    # A goal is one line of plain text (goals.md's own check); ` # ` would
    # read as a trailing comment here, so it is spelled out.
    L += [f"    - {g['n']}. " + re.sub(r"\s#\s", " no. ", g["text"]) for g in goals]
    picks = (heart or {}).get("picks") or []
    if picks:
        L.append(f"    - {len(goals) + 1}. {_green.GOAL_PREFIX}: clear the "
                 "fixable Heart reasons the lane picked (see ## Heart)")
    queued_tasks = [f["path"] for f in fates if f["taken"]]
    names = {Path(t).name for t in queued_tasks}
    tasks = queued_tasks + [t for t in picks if Path(t).name not in names]
    if tasks:
        note = ("queue.md's standalone prompts, then the heart-green lane's picks"
                if queued_tasks and picks else
                "queue.md's standalone prompts" if queued_tasks
                else "the heart-green lane's picks")
        L.append(f"  - tasks:                          # {note}")
        L += [f"    - {t}" for t in tasks]
    effects = drafted_effects(tasks, records)
    if effects:
        # Ruling R8: drafted for the human to confirm; leg 4 refuses each line
        # until its marker is removed. A top-level key, so it sits beside
        # `heart-ack:` where members read it (inserted before `brief:`).
        at = L.index("- brief:")
        L[at:at] = ["- expected-effects:               # drafted: delete "
                    f"{_brief.EXPECTED_EFFECTS_DRAFT_MARKER} on each line you confirm"] \
            + [f"  - {e}" for e in effects]
    every = epics + queued
    epics_line = (f"    - epics: {', '.join(every)}"
                  + ("                 # queue.md's queued epics" if queued and not epics
                     else "   # goals' epics, then queue.md's" if queued else ""))
    if goal_scoped:
        L += ["  - backlog: scoped                 # the goals' epics and tags",
              "  - scoped:"]
        if every:
            L.append(epics_line)
        if tags:
            L.append(f"    - tags: {', '.join(tags)}")
    else:
        # No goal names an epic or tag: `scoped`, not `fill-idle`, is the
        # default — the planner dips queue.md first, then only small
        # single-repo tasks, and these tiers are the ones a shift may merge.
        L += ["  - backlog: scoped                 # tiers a shift may merge; beyond "
              "queue.md small single-repo only (ruling 2026-11-16)",
              "  - scoped:",
              f"    - tiers: {', '.join(NEW_BRIEF_SCOPED_TIERS)}"]
        if queued:
            L.append(epics_line)
    L += [f"  - review-minutes: {NEW_BRIEF_DEFAULTS['review-minutes']}",
          f"  - lanes: {' '.join(lanes)}",
          f"  - merge-cap: {NEW_BRIEF_DEFAULTS['merge-cap']}"
          "                     # unattended glance merges: raise deliberately",
          f"  - token-budget: {NEW_BRIEF_DEFAULTS['token-budget']}"]
    if "ral" in lanes:
        L += ["  - ral-allowance:                   # what the shift may spend on RAL; edit per shift"]
        L += [f"    - {k}: {v}" for k, v in NEW_BRIEF_RAL_ALLOWANCE.items()]
    text = "\n".join(L) + "\n"
    return text + "\n" + _green.section(heart) if heart else text


def drafted_effects(tasks: list[str], records: list[dict]) -> list[str]:
    """`brief --new`'s drafted `expected-effects:` lines (ruling R8, epic
    shift-reliability): one per named task whose declared repos include a
    library, none for a workspace-only or organ-only task, each carrying
    `_brief.EXPECTED_EFFECTS_DRAFT_MARKER` so leg 4 refuses it until the human
    removes the marker. A task with no surveyed record gets no line."""
    by_path, by_name = _record_lookup(records)
    out = []
    for t in tasks:
        r = by_path.get(t) or by_name.get(Path(t).name)
        if r is None:
            continue
        libs = [x for x in (r.get("declared_repos") or r.get("repos") or [])
                if normalise_repo(x) in LIBRARY_REPOS]
        if libs:
            out.append(_brief.draft_effect_line(t, libs, r.get("witness") or ""))
    return out


#: `brief --check`'s word for a named task whose prompt is in `active/`.
NAMED_IN_ACTIVE = ("its prompt is in active/ — already issued: a shift starts it only "
                   "as a resume after an answered question (or it has started)")


def check_plan(brief: dict, mind: Path) -> tuple[dict, dict[str, str], str]:
    """(plan, {path: why held}, note) — the watcher's plan under `brief`, as
    `brief --check` runs it: the claim gate against Mind's local
    `origin/main` (never a fetch), then `plan` unattended on the watcher's
    lane. `note` says when the claims could not be read.

    The plan also keeps what the check's reports read, so none of them
    grades the drafts again: `surveyed`, every surveyed record, and
    `holders`, {path: {slug, repo, prs}} for each draft another claim holds
    (`on_origin`'s, one holder per draft)."""
    import _orchestrator as orch  # noqa: E402 — deferred: it imports this module
    recs = survey(mind)
    surveyed = recs
    note = ""
    claims = orch.origin_claims(mind)
    held: dict[str, str] = {}
    holders: dict[str, dict] = {}
    withheld: list[tuple[dict, str]] = []
    if claims is not None and "error" in claims:
        note = (f"brief.tasks: claims on Mind origin/main not read ({claims['error']}) — "
                "the watcher fails closed on that; repo claims not checked here")
    elif claims is not None:
        kept, held = orch.on_origin(recs, mind, own=set(), holders=holders)
        withheld = [(r, held[r["path"]]) for r in recs if r["path"] in held]
        recs = kept
    d = plan(recs, session_lane="local-dev", brief=brief, queue=read_queue(mind),
             epic_ledgers=read_epic_ledgers(mind), withheld=withheld)
    d["surveyed"], d["holders"] = surveyed, holders
    return d, held, note


def queue_fates(brief: dict, mind: Path,
                planned: tuple[dict, dict[str, str], str]) -> list[dict]:
    """One entry per queue.md entry, in queue order: whether the watcher's
    plan under `brief` (`check_plan`) takes it this shift, or the planner's
    reason it does not and a one-line fix (`fix_for`)."""
    d, held, _note = planned
    members = {Path(m["path"]).name for m in d["members"]}
    rejected: dict[str, str] = {}
    for p, w in d["rejected"]:
        rejected.setdefault(Path(p).name, w)
    for p, w in held.items():
        rejected.setdefault(Path(p).name, w)
    epic_lines = {Path(e["ledger"]).name: e for e in d.get("queued_epics") or []
                  if e.get("ledger")}
    named = {Path(t).name for t in _brief.tasks_of(brief)}
    lanes = set(_brief.lanes_of(brief)) or {"any"}
    survey_cache: list = []

    def beyond_scope(name: str, why: str) -> str:
        """A queued prompt the brief's dip leaves out, and what else would
        stop it were it named in `tasks:` (`standalone_task_why`)."""
        if not survey_cache:
            survey_cache.append(survey(mind))
        records = survey_cache[0]
        r = _record_lookup(records)[1].get(name)
        more = standalone_task_why(r, next_phases(records), lanes) if r else ""
        return f"{why}; named, it would still not start — {more}" if more else why

    out = []
    for i, q in enumerate(read_queue(mind)):
        name = Path(q).name
        e = epic_lines.get(name)
        if name in members:
            why, taken = ("taken — a named task" if name in named
                          else "taken — the brief's backlog dip"), True
        elif e is not None:
            why, taken = (f"queued epic {e['line']}", bool(e["taken"]))
        elif name in rejected:
            why, taken = rejected[name], False
            if why.startswith("outside the brief"):
                why = beyond_scope(name, why)
        elif (mind / "draft").is_dir() and next((mind / "draft").rglob(name), None):
            why, taken = "not planned this tick", False
        else:
            why, taken = _unsurveyed_why(mind, q), False
        if taken:
            fix = ""
        elif e is not None:
            fix = lanes_fix(e.get("admit_lanes") or [])
        else:
            fix = fix_for(why)
        out.append({"rank": i + 1, "ref": q, "path": q, "taken": taken,
                    "epic_ledger": e is not None, "why": why, "fix": fix})
    return out


#: The forecast warns when startable work is below this share of the budget.
EARLY_CLOSE_SHARE = 0.5
#: A slot name that sorts after every dated slot, so `worker_token_estimate`
#: reads the newest earlier shifts in the watcher home.
FORECAST_SLOT = "~forecast"


def startable_forecast(brief: dict, d: dict, mind: Path,
                       home: Path | None = None) -> dict:
    """Forecast startable work against the brief's `token-budget:`.

    Startable = the plan's members plus each task held only by a member's
    library (it starts once that worker ends), times the watcher's measured
    median worker spend (`_orchestrator.worker_token_estimate`, the figure
    the spawn reservation already uses). `short` when that is under
    `EARLY_CLOSE_SHARE` of the budget: the shift is likely to close early
    with most of its budget unspent."""
    import _orchestrator as orch  # noqa: E402 — deferred: it imports this module
    budget = _brief._nonneg_int(brief.get("token-budget", {}).get("value", ""))
    stems = {Path(m["path"]).stem for m in d["members"]}
    later = [p for p, w in d["rejected"]
             if (m := re.match(r"\S+ held by (\S+) — will start once|\S+ held by (\S+) "
                               r"while its worker runs", w))
             and (m.group(1) or m.group(2)) in stems]
    n = len(d["members"]) + len(later)
    out = {"budget": budget, "startable_tasks": n, "estimate": None,
           "startable_tokens": None, "short": False, "line": ""}
    if not budget:
        out["line"] = "forecast: no token-budget — startable work not forecast"
        return out
    home = Path(home) if home else Path(orch.orchestrator_home())
    est = orch.worker_token_estimate(home / FORECAST_SLOT, {}, budget, mind)
    if not est:
        out["line"] = (f"forecast: {n} startable task(s); no measured worker spend "
                       f"in {home} yet — tokens not forecast")
        return out
    tokens = n * est
    out.update(estimate=est, startable_tokens=tokens,
               short=tokens < budget * EARLY_CLOSE_SHARE)
    out["line"] = (f"forecast: {n} startable task(s) x ~{est:,} tokens (median "
                   f"finished worker) = ~{tokens:,} of token-budget {budget:,}")
    if out["short"]:
        out["line"] += (" — likely to close early: queue or name more startable "
                        "work, or lower token-budget")
    return out


def filed_not_started_notes(mind: Path) -> list[str]:
    """One line per `active.md` row that is filed and not started (status
    `filed`, no worktree, no branch) and so holds none of the repos it names,
    read as the claim gate reads it: Mind's local `origin/main`, else the
    working-tree `active.md` when Mind is not a checkout of its own. Lets the
    human see at `brief --check` why such a repo is free."""
    import _orchestrator as orch  # noqa: E402 — deferred: it imports this module
    claims = orch.origin_claims(mind)
    if claims is None:
        sections = _active_claims(mind)
    elif "error" in claims:
        return []
    else:
        sections = claims["sections"]
    return [f"claims: `{slug}` is filed-not-started (status filed, no worktree or "
            f"branch) — holds nothing on {', '.join(sec['unclaimed'])}"
            for slug, sec in sections.items()
            if sec.get("filed_not_started") and sec.get("unclaimed")]


def named_skips(brief: dict, mind: Path,
                planned: tuple[dict, dict[str, str], str] | None = None
                ) -> tuple[dict[str, str], str]:
    """({named task: why it will not start}, a note when the claims on Mind
    origin/main could not be read) — the watcher's own gates, run at
    `brief --check`: the claim gate against Mind's local `origin/main` (never
    a fetch), then `plan` under this brief, unattended, on the watcher's
    lane. A task the planner keeps is not listed; one that resolves to no
    prompt is `_brief.check`'s warning already."""
    named = _brief.tasks_of(brief)
    if not named:
        return {}, ""
    d, held, note = planned or check_plan(brief, mind)
    rejected = {Path(p).name: w for p, w in d["rejected"]}
    rejected.update({Path(p).name: w for p, w in held.items()})
    members = {Path(m["path"]).name for m in d["members"]}
    out = {}
    for t in named:
        name = Path(t).name
        if name in rejected:
            out[t] = rejected[name]
        elif name not in members and _brief._resolve(mind, t) is not None:
            # In active/ (already issued): `_brief.check` resolves it, so no
            # warning came from there, and no survey of draft/ holds it. A
            # shift resumes it only once its question is answered, and on a
            # record re-checked after launch it is a task that started.
            out[t] = NAMED_IN_ACTIVE
    return out, note


#: `PYAUTO_BRIEF_ISSUE=off`: `brief --new --out` makes no shift issue.
BRIEF_ISSUE_ENV = "PYAUTO_BRIEF_ISSUE"
_GITHUB_REMOTE_RE = re.compile(r"github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")


def mind_repo(mind: Path) -> str:
    """`owner/repo` of the Mind checkout's `origin` on GitHub, or ""."""
    try:
        res = subprocess.run(["git", "-C", str(mind), "remote", "get-url", "origin"],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    m = _GITHUB_REMOTE_RE.search(res.stdout.strip()) if res.returncode == 0 else None
    return f"{m.group(1)}/{m.group(2)}" if m else ""


def create_shift_issue(mind: Path, slot: str, review_at: str, run=None) -> tuple[str, str]:
    """(issue URL, "") or ("", why not): the one `gh issue create` on the Mind
    repo that `brief --new --out` makes (AUTONOMY.md "The Brain reads no
    network" names the exception). It runs in the launch chat, never in the
    watcher."""
    repo = mind_repo(mind)
    if not repo:
        return "", f"no GitHub `origin` remote in {mind} to make the shift issue on"
    body = (f"The shift issue for `batches/{slot}.md` (review at {review_at}).\n\n"
            "The watcher keeps one live status comment here, reads the steering "
            "commands (`/pause`, `/resume`, `/drop`, `/stop`, `/add`, `/cap`, `/kill`) "
            "from comments here, and posts the digest here at `review-at:`.\n")
    run = run or subprocess.run
    try:
        res = run(["gh", "issue", "create", "--repo", repo,
                   "--title", f"Shift {slot} (review at {review_at})", "--body", body],
                  capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return "", f"gh issue create failed ({e})"
    m = _brief.ISSUE_RE.search(res.stdout or "") if res.returncode == 0 else None
    if not m:
        return "", (f"gh issue create on {repo} failed (exit {res.returncode}): "
                    + ((res.stderr or res.stdout or "").strip()[:200] or "no issue URL"))
    return m.group(0), ""


def _issue_in(path: Path) -> str:
    """The `issue:` an existing brief file already names, or ""."""
    try:
        top = _brief.parse(path.read_text(encoding="utf-8", errors="replace"))["top"]
    except (OSError, _brief.BriefError):
        return ""
    return (top.get("issue") or {}).get("value", "").strip()


def login_findings(top: dict, brief: dict | None) -> tuple[dict, list[str], list[str]]:
    """(probe result, errors, warnings) of the CLI login for a launch: an
    expired login, or one that lapses before `review-at:`, refuses it. A
    shadow brief starts no worker and is not probed."""
    if brief is None or _brief.is_shadow(brief):
        return {"state": "skipped", "detail": "shadow shift", "expires_at": ""}, [], []
    if _brief.backend_of(brief) == "codex":
        import _codex
        login = _codex.probe()
        # Even merge-cap: 0 requires the independent Opus pre-ship review.
        if login["state"] == "ok" and _brief.support_backend(brief) == "claude":
            review_login = _login.probe()
            if review_login["state"] not in {"ok", "skipped"}:
                return login, ["review login: independent Opus pre-ship review requires a verified Claude login"], []
            expiry = _login.expires(review_login)
            deadline = _brief._iso((top.get("review-at") or {}).get("value", ""))
            if expiry and deadline and expiry < deadline:
                return login, ["review login: Claude login expires before review-at"], []
    else:
        login = _login.probe()
    errors, warnings = [], []
    if login["state"] == "expired":
        errors.append(f"login: {login['detail']}" if _brief.backend_of(brief) == "codex"
                      else f"login: {_login.EXPIRED_LINE} ({login['detail']})")
    elif login["state"] == "unknown":
        warnings.append(f"login: could not tell whether the CLI login holds "
                        f"({login['detail']})")
    elif login["state"] == "ok":
        review_at = _brief._iso((top.get("review-at") or {}).get("value", ""))
        lapses = _login.expires(login)
        if review_at is not None and lapses is not None and lapses < review_at:
            errors.append(f"login: the CLI login expires at {login['expires_at']}, before "
                          f"review-at {top['review-at']['value']} — run `claude /login` "
                          "before the launch")
    return login, errors, warnings


#: `brief --check`'s Heart read: `off` skips it (a test-only switch); a saved
#: document is `--heart-json`. Anything else reads Heart as `brief --new` does.
HEART_PROBE_ENV = "PYAUTO_HEART_PROBE"
#: The launch read R1 writes into the record, between these marks.
R1_START, R1_END = "<!-- heart-launch-read:start -->", "<!-- heart-launch-read:end -->"
#: The severities a launch judges. A STALE reason is an evidence gap: it is
#: recorded in the launch read, marked "not judged", and never judged here.
LAUNCH_SEVERITIES = ("red", "yellow")
#: A touched set that could not be resolved: every repo counts as touched.
ALL_REPOS = "*"


def _known_repos() -> set[str]:
    """Every spelling of every repo the body map knows (`_sizing`)."""
    from _sizing import KNOWN_REPOS  # noqa: E402
    return set(KNOWN_REPOS)


def _workspace_repos() -> set[str]:
    """Every workspace repo the body map knows: `Target: workspaces`."""
    from _sizing import WORKSPACE_REPOS  # noqa: E402
    return set(WORKSPACE_REPOS)


def _repo_key(entry: str) -> str:
    """A `Repos:` line or `Target:` value as one normalised repo key: the last
    path segment, with any `(…)`, ` — …` or ` - …` tail and backticks or `@`
    stripped. "" when nothing is left."""
    s = re.split(r"\s+[—–-]\s+|\s*\(", entry.strip(), 1)[0]
    s = s.strip().strip("`").lstrip("@").rstrip("/")
    return normalise_repo(s.rsplit("/", 1)[-1]) if s else ""


def _prompt_repos(path: Path, mind: Path, ignored: list | None = None
                  ) -> tuple[set[str], str]:
    """(the repos one prompt touches, why it resolves to none or ""). Its
    `Repos:` entries and `parse_prompt`'s known repos count; `Target:` counts
    only when it resolves to a known repo (`workspaces` is every workspace),
    so a topic target (`priors`, `euclid`) is ignored. An entry that resolves
    to no known repo is ignored (a `Repos:` one is appended to `ignored`, for
    the launch warning); a prompt left with none fails closed."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return set(), f"{path.name} unreadable ({e})"
    known, out = _known_repos(), set()
    entries = []
    block = re.search(r"^Repos:\n((?:- .+\n?)+)", text, re.M)
    if block:
        entries += [(ln[1:], True) for ln in block.group(1).splitlines()
                    if ln.startswith("- ")]
    m = re.search(r"^Target:\s*(.+?)\s*$", text, re.M)
    if m:
        entries.append((m.group(1), False))
    for entry, listed in entries:
        key = _repo_key(entry)
        if key == "workspaces":
            out |= {normalise_repo(w) for w in _workspace_repos()}
        elif key and key in known:
            out.add(key)
        elif listed and ignored is not None:
            ignored.append(f"{path.name}: {entry.strip()}")
    out |= {normalise_repo(r) for r in parse_prompt(path, mind, text)["repos"]
            if normalise_repo(r) in known}
    return out, ("" if out else f"{path.name} names no known repo")


def touched_repos(brief: dict, mind: Path, planned: dict | None = None,
                  ignored: list | None = None) -> tuple[set[str], str]:
    """(every repo the brief touches at launch, normalised; why it is every
    repo or "").

    The human's ruling of 2026-11-27: the named tasks plus the members the
    watcher's plan takes at launch — not the whole backlog scope. Later
    picks, refills and `/add` are covered by each worker's own scoped Heart
    check at ship (the dev-ship gate). A named task that resolves to no
    prompt, or a named or planned prompt with no known repo, fails closed:
    the set is `{ALL_REPOS}` and R1 cannot pass."""
    paths, why = [], []
    for t in _brief.tasks_of(brief):
        p = _brief._resolve(mind, t)
        if p is None:
            why.append(f"{t} resolves to no prompt")
        else:
            paths.append(p)
    paths += [mind / m["path"] for m in (planned or {}).get("members") or []
              if m.get("path")]
    out: set[str] = set()
    for p in dict.fromkeys(paths):
        repos, bad = _prompt_repos(p, mind, ignored)
        out |= repos
        if bad:
            why.append(bad)
    if why:
        return {ALL_REPOS}, "; ".join(why[:3]) + (f"; +{len(why) - 3} more"
                                                   if len(why) > 3 else "")
    return {r for r in out if r}, ""


#: A reason's leading `<repo>:` token; a path form (`group/repo:`) names its
#: last segment, as `_repo_key` takes it.
_LEAD_REPO_RE = re.compile(r"^((?:[\w.-]+/)*[\w.-]+):")


def _names_repo(finding: dict, touched: set[str]) -> str:
    """The touched repo a Heart reason names, or "": its own `repo`, else the
    leading `<repo>:` token of its text, else (neither) any word of its text.
    Every reason names one when the set is `{ALL_REPOS}`."""
    if ALL_REPOS in touched:
        return "every repo (touched set unresolved)"
    text = finding.get("text", "")
    lead = _LEAD_REPO_RE.match(text)
    if finding.get("repo"):
        names = {normalise_repo(finding["repo"])}
    elif lead:
        names = {normalise_repo(lead.group(1).rsplit("/", 1)[-1])}
    else:
        names = {normalise_repo(w) for w in re.findall(r"[\w.-]+", text)}
    hit = sorted(names & touched)
    return hit[0] if hit else ""


def _launch_findings(heart: dict, severities) -> list[dict]:
    return [f for r in heart.get("reasons") or [] if r.get("severity") in severities
            for f in _green.classify(r)]


#: No shift releases anything, so a reason about the release alone needs no `heart-ack:` at a
#: launch (ruling of 2027-01-02, which widens ruling (a) of 2026-12-01). It is recorded.
RELEASE_NOTE = "about the release alone, not judged (ruling of 2027-01-02)"


def release_only(reasons: list[dict]) -> bool:
    """Whether every reason is Heart's `release-scope` class, and there is one. A reason no
    rule knows is not: it fails closed."""
    return bool(reasons) and all(
        found and all(f["cls"] == "release-scope" for f in found)
        for found in map(_green.classify, reasons))


def release_read(heart: dict) -> bool:
    """Whether a Heart read is fresh, whole, and not GREEN for the release alone. One reason
    at least has the severity of the verdict: a RED that lists none is not explained."""
    status, age = str(heart.get("status") or "").lower(), heart.get("age_hours")
    reasons = heart.get("reasons") or []
    return (status in ("red", "yellow", "stale") and not heart.get("unread")
            and age is not None and age <= _green.MAX_AGE_HOURS
            and any(r.get("severity") == status for r in reasons) and release_only(reasons))


def heart_launch(top: dict, brief: dict | None, mind: Path, a,
                 planned: dict | None = None) -> tuple[dict, list[str], list[str]]:
    """(result, errors, warnings) of Heart at a shift launch (AUTONOMY.md,
    "Leg 4 under a batch launch": ruling R1 2026-11-17 and the rulings of
    2026-11-27). The human's `heart-ack:` passes any read. Without it, a RED
    or YELLOW, or a read that is grey, unreadable, missing or over 6 h old,
    is refused — except a fresh RED or YELLOW whose every red and yellow
    reason is local-checkout `report only` and names no repo the brief
    touches, or is about the release alone: then `r1` is set and the reason set goes into the record
    (`write_launch_read`). A stale reason is recorded and not judged, but where a
    release reason is excused every stale one must be about the release too. A
    fresh STALE read for the release alone passes, with its reasons in
    `not_judged` (`release_read`, ruling of 2027-01-02). A shadow brief starts no worker and is
    not read."""
    res = {"state": "skipped", "r1": False, "findings": [], "stale": []}
    if brief is None or _brief.is_shadow(brief):
        return res, [], []
    ack = top.get("heart-ack")
    if ack and (ack["value"] or ack["children"]):
        return dict(res, state="acknowledged"), [], []
    if not a.heart_json and os.environ.get(HEART_PROBE_ENV, "").lower() == "off":
        # The switch exists for the test suite only; anywhere else a launch
        # without a Heart read is refused (ruling (a), 2026-11-27).
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return dict(res, state="not read"), [], []
        return dict(res, state="not read"), [
            f"heart-ack: missing — Heart not read (${HEART_PROBE_ENV}=off outside the "
            "test suite): a launch needs a fresh read or your acknowledgement"], []
    now = _brief._iso(a.at) if a.at else None
    if now is not None and now.tzinfo is None:
        now = now.replace(tzinfo=_dt.timezone.utc)
    heart = _green.read_heart(a.heart_json, now=now)
    status, age = str(heart.get("status") or "grey").lower(), heart.get("age_hours")
    res.update(state=status, heart=heart)
    if status == "green":
        return res, [], []
    reasons = heart.get("reasons") or []
    if status == "stale" and release_read(heart):
        return dict(res, r1=True, not_judged=[r["text"] for r in reasons],
                    stale=_launch_findings(heart, ("stale",))), [], []
    need = "heart-ack: missing — "
    tail = " (AUTONOMY.md, leg 4 under a batch launch, rulings of 2026-11-27)"
    if status not in ("red", "yellow"):
        return res, [need + f"Heart read {status.upper()} "
                     f"({heart.get('why') or 'no verdict'}): a launch needs a fresh "
                     "read or your acknowledgement" + tail], []
    if age is None or age > _green.MAX_AGE_HOURS:
        return res, [need + f"Heart {status.upper()} evidence "
                     + ("of unknown age" if age is None else f"{age:.1f} h old")
                     + f", over the {_green.MAX_AGE_HOURS:g} h rule: a launch needs a "
                     "fresh read or your acknowledgement" + tail], []
    ignored: list[str] = []
    touched, unresolved = touched_repos(brief, mind, planned, ignored)
    warns = ([f"heart: `Repos:` entries that are no known repo, left out of the "
              f"touched set: {'; '.join(ignored[:5])}"
              + (f"; +{len(ignored) - 5} more" if len(ignored) > 5 else "")]
             if ignored and ALL_REPOS not in touched else [])
    findings = _launch_findings(heart, LAUNCH_SEVERITIES)
    res.update(findings=findings, stale=_launch_findings(heart, ("stale",)),
               touched=sorted(touched), unresolved=unresolved)
    why = []
    if heart.get("unread"):
        why.append(f"{heart['unread']} reason(s) in a form that is not known")
    if not any(f["severity"] == status for f in findings):
        why.append(f"no {status} reason is listed")
    if any(f["cls"] == "release-scope" for f in findings):
        why += [f"[stale] {f['text']} ({f['cls']})" for f in res["stale"]
                if f["cls"] != "release-scope"]
    for f in findings:
        if f["cls"] == "release-scope":
            continue
        repo = _names_repo(f, touched)
        if f["cls"] != "local-checkout" or not f["action"].startswith("report only"):
            why.append(f"[{f['severity']}] {f['text']} ({f['cls']})")
        elif repo:
            why.append(f"[{f['severity']}] {f['text']} (names {repo}, which this brief "
                       "touches)")
    if why:
        if unresolved:
            why.append(f"touched repos unresolved: {unresolved}")
        return res, [need + f"Heart is {status.upper()} and needs your acknowledgement: "
                     + "; ".join(why[:5]) + (f"; +{len(why) - 5} more" if len(why) > 5
                                              else "") + tail], warns
    res["r1"] = True
    return res, [], warns


def launch_read(res: dict, heading: bool = False) -> str:
    """The reason set R1 writes into the record under `## Heart`; with
    `heading`, the `## Heart` heading goes inside the marks (the record had
    none), so removing the block leaves no empty heading."""
    h = res["heart"]
    touched = ", ".join(res.get("touched") or []) or "none named"
    L = [R1_START] + (["## Heart", ""] if heading else []) + [
         "### Launch read — no `heart-ack:` needed (R1, 2026-11-17; release reasons, "
         "2027-01-02)", "",
         f"Heart **{res['state'].upper()}**, read {h.get('updated') or 'never'} from "
         f"{h.get('source', 'none')}. Every red and yellow reason is about the release "
         "alone, or is local-checkout `report only` and names no repo this brief touches "
         f"({touched}), so the shift launches without your `heart-ack:` (AUTONOMY.md, leg 4 under a batch "
         "launch). The reason set:", ""]
    L += [f"- [{f['severity']}] {f['text']} — rule `{f['rule']}`"
          + (f" — {RELEASE_NOTE}" if f["cls"] == "release-scope" else "")
          for f in res["findings"]]
    L += [f"- [stale] {f['text']} — rule `{f['rule']}` — not judged (an evidence gap)"
          for f in res.get("stale") or []]
    return "\n".join(L + [R1_END]) + "\n"


def _with_launch_read(text: str, res: dict | None) -> str:
    """`text` with the launch read set from `res` (None removes it)."""
    if R1_START in text and R1_END in text:
        head, rest = text.split(R1_START, 1)
        old, rest = rest.split(R1_END, 1)
        if res is not None:
            own = old.lstrip("\n").startswith("## Heart")
            return head + launch_read(res, heading=own).rstrip("\n") + rest
        head, rest = head.rstrip("\n"), rest.lstrip("\n")
        if not rest:
            return head + "\n"
        return head + ("\n\n" if head else "") + rest
    if res is None:
        return text
    if "\n## Heart\n" in text:
        head, rest = text.split("\n## Heart\n", 1)
        nxt = re.search(r"^## ", rest, re.M)
        cut = nxt.start() if nxt else len(rest)
        body = rest[:cut].rstrip("\n") + "\n\n" + launch_read(res) + ("\n" if nxt else "")
        return head + "\n## Heart\n" + body + rest[cut:]
    return text.rstrip("\n") + "\n\n" + launch_read(res, heading=True)


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True,
                              text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None


def record_write_hold(path: Path) -> tuple[str, str]:
    """(kind, why) `--check` may not write into the record at `path`, or
    ("", ""). `write_hold`'s rule: only outside git or in a linked worktree —
    the main checkout of any clone may be the shared one ("shared"). A record
    already on its checkout's `origin/main` was launched ("pushed"): a
    best-effort read of the local ref, never a fetch."""
    path = Path(path).resolve()
    top = _git(path.parent, "rev-parse", "--show-toplevel")
    if top is None or top.returncode != 0 or not top.stdout.strip():
        return "", ""
    root = Path(top.stdout.strip()).resolve()
    rel = path.relative_to(root).as_posix()
    on_main = _git(root, "cat-file", "-e", f"origin/main:{rel}")
    if on_main is not None and on_main.returncode == 0:
        return "pushed", (f"{rel} is already on origin/main — the shift is launched; "
                          "the launch read goes in before the push")
    if not is_linked_worktree(root):
        return "shared", (f"{path} is in a main git checkout ({root}), which may be the "
                          "shared Mind — check the brief in a temp worktree on "
                          "origin/main, or at its --out path")
    return "", ""


def write_launch_read(path: Path, res: dict) -> tuple[bool, str, str]:
    """Set the record's launch read: R1's reason set when `res["r1"]`, else
    remove one an earlier check left. (changed?, hold kind, why) — nothing is
    written when the text would not change."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        return False, "unreadable", f"{path} unreadable ({e})"
    new = _with_launch_read(text, res if res["r1"] else None)
    if new == text:
        return False, "", ""
    kind, hold = record_write_hold(path)
    if hold:
        return False, kind, hold
    path.write_text(new, encoding="utf-8")
    return True, "", ""


def goal_one_warning(path: Path, mind: Path) -> str:
    """A warning when `goals.md`'s goal 1 is missing from the brief at `path`."""
    goals = read_goals(mind)
    if not goals:
        return ""
    try:
        brief = _brief.parse(path.read_text(encoding="utf-8", errors="replace"))["brief"]
    except (OSError, _brief.BriefError):
        return ""
    if brief and _brief.homeostasis_only(brief):
        return ""   # a maintenance shift's one goal is the boards (Phase 14.3)
    node = (brief or {}).get("goals")
    have = " ".join(c["text"] for c in node["children"]) if node else ""
    if goals[0]["text"].lower() in have.lower():
        return ""
    return (f"brief.goals: goal 1 of goals.md (\"{goals[0]['text']}\") is not "
            "in this brief — `batch brief --new` copies the current list")


def _now() -> _dt.datetime:
    """The clock `unblock_report` ages blockers by (a test fixes it)."""
    return _dt.datetime.now(_dt.timezone.utc)


def unblock_report(res: dict, brief: dict, mind: Path,
                   planned: tuple[dict, dict[str, str], str]) -> None:
    """Add goal reach and the Unblock before Go table to a `brief --check`
    result (`_unblock`, PyAutoBrain#852): `res["goal_reach"]` and
    `res["unblock"]`, a warning per goal nothing this shift can serve, a
    note per goal that has startable work. Reporting only: it never touches
    `res["errors"]` or `res["ok"]`, and if it fails the check keeps its own
    verdict and says so in a note. Offline: the inbox and the claims are
    read from Mind's local `origin/main` (the working tree when Mind is not
    a checkout of its own), as the claim gate reads them."""
    res["goal_reach"], res["unblock"] = None, None
    try:
        import _orchestrator as orch  # noqa: E402 — deferred: it imports this module
        import _questions  # noqa: E402
        import _unblock  # noqa: E402 — deferred: it imports this module
        d = planned[0]
        reach = _unblock.goal_reach(_unblock.brief_goals(brief, read_goals(mind)),
                                    d.get("surveyed") or survey(mind), planned)
        inbox = _questions.read_origin(mind, asked=True)
        if inbox is None:
            inbox = _questions.by_task(_questions.read(mind), asked=True)
        claims = orch.origin_claims(mind)
        sections = (_active_claims(mind) if claims is None
                    else claims.get("sections") or {})
        rows = _unblock.unblock_rows(planned, queue=read_queue(mind), inbox=inbox,
                                     sections=sections, now=_now())
    except Exception as e:  # noqa: BLE001 — a report must never change the verdict
        res["notes"].append(f"unblock: goal reach and the Unblock before Go table not "
                            f"computed ({type(e).__name__}: {e})")
        return
    warns, notes = _unblock.goal_lines(reach)
    res["goal_reach"], res["unblock"] = reach, rows
    res["warnings"] += warns
    res["notes"] += notes


def _main_leg4(a) -> int:
    """`batch brief --leg4 MEMBER --record FILE` — the leg-4 matcher a shift
    member runs at its ship step (`_brief.leg4_licence`): its confirmed
    `expected-effects:` lines, and the drafted ones refused (ruling R8).
    Exit 0 when it has a confirmed line to match a new YELLOW against, 1 when
    it has none (the run parks on a new YELLOW), 2 on a usage error."""
    if a.new or a.check:
        print("batch brief: --leg4 is its own run", file=sys.stderr)
        return RC_USAGE
    if not a.record:
        print("batch brief --leg4: name the shift record with --record FILE",
              file=sys.stderr)
        return RC_USAGE
    try:
        top = _brief.parse(Path(a.record).read_text(encoding="utf-8",
                                                    errors="replace"))["top"]
    except (OSError, _brief.BriefError) as e:
        print(f"batch brief --leg4: {a.record}: {e}", file=sys.stderr)
        return RC_USAGE
    res = _brief.leg4_licence(top, a.leg4)
    if a.as_json:
        print(json.dumps(res, indent=2))
    else:
        print(f"leg 4: {res['why']}")
        for t in res["lines"]:
            print(f"  licence: {t}")
        for t in res["refused"]:
            print(f"  refused (drafted): {t}")
    return 0 if res["ok"] else RC_FINDINGS


_TOKEN_BUDGET_LINE_RE = re.compile(r"^  - token-budget:", re.M)


def revert_attention(mind: Path, text: str) -> str:
    """A composed brief with `attention: off` added after its `token-budget:`
    while a revert stands (physiology-life p7a: a `wrong` intervention ruling
    with no later `attention-regrant:`), saying why on stderr. Otherwise the
    text unchanged, byte for byte. Records are read as `brief --check` reads
    them: working tree and local `origin/main`, no fetch."""
    import _rulings  # noqa: E402 — agents/physiology, on the path via _brief
    rev = _rulings.revert_standing(_rulings.read_records(mind))
    if not rev["standing"]:
        return text
    m = _TOKEN_BUDGET_LINE_RE.search(text)
    line = (f"  - attention: off                 # a revert stands: {rev['record']} row "
            f"{rev['row']} ruled wrong")
    if m:
        end = text.index("\n", m.end())
        text = text[:end + 1] + line + "\n" + text[end + 1:]
    else:
        at = text.index("- brief:\n") + len("- brief:\n")
        text = text[:at] + line + "\n" + text[at:]
    print(f"batch brief --new: attention: off — a revert stands ({rev['record']} row "
          f"{rev['row']} ruled wrong); only the human's attention-regrant: restores it",
          file=sys.stderr)
    return text


def _provider_fields(a):
    return {key: {"value": getattr(a, key.replace("-", "_"))}
            for key in ("worker-backend", "support-backend", "codex-model", "codex-effort")
            if getattr(a, key.replace("-", "_"), None) is not None}


def _with_providers(text, a):
    fields = "".join(f"  - {k}: {v['value']}\n" for k, v in _provider_fields(a).items())
    return text.replace("- brief:\n", "- brief:\n" + fields, 1)


def _main_brief(mind: Path, a) -> int:
    """`batch brief --check <file>` — exit 0 valid, 1 refused; read-only but
    for one write: a Heart RED or YELLOW that ruling R1 lets launch without a
    `heart-ack:` has its reason set written into the record (`heart_launch`).
    `batch brief --new <slot> --review-at <ISO>` — print (or `--out`) a
    skeleton brief whose goals come from goals.md."""
    fields = _provider_fields(a)
    errors = _brief.backend_errors(fields)
    if fields and not a.new:
        errors.append("provider options require --new, --check reads the saved brief")
    if errors:
        print("; ".join(errors), file=sys.stderr)
        return RC_USAGE
    if a.check is True:
        print("batch brief --check: name the brief FILE to check", file=sys.stderr)
        return RC_USAGE
    if a.leg4:
        return _main_leg4(a)
    if a.new:
        if a.check:
            print("batch brief: --new and --check are separate runs", file=sys.stderr)
            return RC_USAGE
        if not SLOT_RE.match(a.new):
            print(f"batch brief --new: slot {a.new!r} is not YYYY-MM-DD-am|pm "
                  "(or -am2/-pm2 … -pm9 for a fresh same-day brief)",
                  file=sys.stderr)
            return RC_USAGE
        if not a.review_at or _brief._iso(a.review_at) is None:
            print("batch brief --new: --review-at <ISO time> is required — the "
                  "grant expires there, and it is yours to declare", file=sys.stderr)
            return RC_USAGE
        if a.issue and not _brief.ISSUE_RE.fullmatch(a.issue.strip()):
            print(f"batch brief --new: --issue {a.issue!r} is not a GitHub issue URL",
                  file=sys.stderr)
            return RC_USAGE
        if getattr(a, "campaigns", "").strip() and not a.processes:
            print("batch brief --new: --campaigns belongs to `--processes "
                  "growth=N,…,adaptation=K`: only an Adaptation block names campaigns",
                  file=sys.stderr)
            return RC_USAGE
        if a.processes or a.shadow:
            return _main_process_brief(mind, a)
        if a.maintenance or a.live:   # --gate-open: retired, a no-op
            return _main_maintenance_brief(mind, a)
        lanes, lanes_from = brief_lanes(a)
        heart = green_lane(mind, a, os.environ.get(_green.MODE_ENV) or _green.DEFAULT_MODE,
                           preview=not a.out, lanes=lanes)
        if heart["filed"]:
            print(f"batch brief --new: heart-green filed {len(heart['filed'])} "
                  f"draft(s) in {mind} (uncommitted — commit them with the "
                  "record): " + ", ".join(heart["filed"]), file=sys.stderr)
        if heart.get("closed"):
            print(f"batch brief --new: heart-green closed "
                  f"{len({r['path'] for r in heart['closed']})} stale draft(s) in {mind} "
                  "(uncommitted — commit them with the record): "
                  + ", ".join(f"{r['path']} → {r['record']}" for r in heart["closed"]),
                  file=sys.stderr)
        recovery, said = recovery_pass(mind, a, heart)
        for line in goals_report(mind):
            print(line, file=sys.stderr)
        # The shift issue is made last, just before the write, so nothing that
        # can still fail stands between the two. A file that already names one
        # keeps it: a re-run never makes a second.
        issue = a.issue.strip() or (_issue_in(Path(a.out)) if a.out else "")
        made = False
        if a.out and not issue and \
                os.environ.get(BRIEF_ISSUE_ENV, "").strip().lower() != "off":
            issue, why = create_shift_issue(mind, a.new, a.review_at)
            if not issue:
                print(f"batch brief --new: no shift issue, so no brief written — {why}. "
                      "Pass --issue <url> to name one by hand.", file=sys.stderr)
                return RC_FINDINGS
            made = True
            print(f"batch brief --new: made the shift issue {issue}", file=sys.stderr)
        records = survey(mind)
        print(f"batch brief --new: lanes: {' '.join(lanes)} "
              f"({'from --lanes' if lanes_from == '--lanes' else 'what this host has'})",
              file=sys.stderr)
        fates = queued_task_fates(mind, records, read_queue(mind), lanes=lanes,
                                  epic_ledgers=read_epic_ledgers(mind))
        for f in fates:
            print(f"batch brief --new: {fate_line(f)}", file=sys.stderr)
        text = revert_attention(mind, new_brief(mind, a.new, a.review_at, heart=heart,
                                                issue=issue, fates=fates,
                                                records=records, lanes=lanes))
        text = _with_providers(text, a) + recovery
        if a.out:
            try:
                Path(a.out).write_text(text, encoding="utf-8")
            except OSError as e:
                hint = (f" The shift issue {issue} exists: re-run with `--issue {issue}` "
                        "so no second one is made." if made else "")
                print(f"batch brief --new: could not write {a.out} ({e}).{hint}",
                      file=sys.stderr)
                return RC_FINDINGS
            print(f"batch brief --new: wrote {a.out} "
                  f"({len(read_goals(mind))} goal(s) from goals.md){said}")
        else:
            sys.stdout.write(text)
        if not read_goals(mind):
            print("batch brief --new: goals.md has no goals — `brief --check` "
                  "refuses a brief without one", file=sys.stderr)
        return RC_OK
    if not a.check:
        print("batch brief: --check <file> or --new <slot> "
              "(the digest is `batch digest --record <file>`)", file=sys.stderr)
        return RC_USAGE
    res = _brief.check(Path(a.check), mind)
    # What only a launch needs: the shift issue, and a CLI login that holds
    # until review-at. `_brief.check` stays the watcher's.
    try:
        rec = _brief.parse(Path(a.check).read_text(encoding="utf-8", errors="replace"))
    except (OSError, _brief.BriefError):
        rec = None
    if rec is not None:
        res["errors"] += _brief.launch_errors(rec["top"], rec["brief"])
        login, errs, warns = login_findings(rec["top"], rec["brief"])
        res["login"] = login
        res["errors"] += errs
        res["warnings"] += warns
        # A granted `ral` lane a worker cannot reach: one BatchMode ssh, a
        # warning only. A shadow brief starts no worker.
        if rec["brief"] is not None and not _brief.is_shadow(rec["brief"]):
            res["ral"], warns = _ral.findings(_brief.lanes_of(rec["brief"]), mind)
            res["warnings"] += warns
        res["ok"] = not res["errors"]
    warn = goal_one_warning(Path(a.check), mind)
    if warn:
        res["warnings"].append(warn)
    # Every named task that will not start, with the planner's own reason,
    # and the organ rule for each one, before the shift opens.
    res["notes"] = []
    if rec is not None and rec["brief"] is not None:
        planned = check_plan(rec["brief"], mind)
        # The lanes the brief grants; a queued member refused for its lane
        # gets "add lane X" on its fate line below (phase 1c).
        res["lanes"] = _brief.lanes_of(rec["brief"])
        res["notes"].append("lanes: " + (" ".join(res["lanes"]) or "none"))
        b = rec["brief"]
        budget = b.get("token-budget", {}).get("value") or "unset"
        res["notes"].append(f"Workers {_brief.backend_of(b)}, independent review and support "
                            f"{_brief.support_backend(b)}, token budget {budget} "
                            "(dispatch limit, not remaining account quota)")
        # Several process blocks: each one's share of the budgets, and how
        # many glance tasks it may merge unattended (ruling 3, p6c).
        res["notes"] += process_split_lines(rec["brief"])
        why_not, claim_note = named_skips(rec["brief"], mind, planned)
        res["warnings"] += [f"brief.tasks: {Path(t).stem} will not start — {w}"
                            for t, w in why_not.items()]
        if claim_note:
            res["warnings"].append(claim_note)
        res["notes"] += filed_not_started_notes(mind)
        # Each queued epic ledger, and why it gives this shift nothing.
        res["queued_epics"] = planned[0]["queued_epics"]
        res["warnings"] += [f"queued epic {e['line']}" for e in res["queued_epics"]
                            if not e["taken"]]
        res["notes"] += [f"queued epic {e['line']}" for e in res["queued_epics"]
                         if e["taken"]]
        # Every queue.md entry's fate, and whether the startable work fills
        # the token budget (incident 12 of the shift-reliability epic).
        res["queue_fates"] = queue_fates(rec["brief"], mind, planned)
        res["notes"] += [fate_line(f) for f in res["queue_fates"]]
        res["forecast"] = startable_forecast(rec["brief"], planned[0], mind)
        if res["forecast"]["short"]:
            res["warnings"].append(res["forecast"]["line"])
        else:
            res["notes"].append(res["forecast"]["line"])
        # Goal reach and the Unblock before Go table (PyAutoBrain#852):
        # reporting only, never an error.
        unblock_report(res, rec["brief"], mind, planned)
        maint_view = _brief.maintenance_view(rec["brief"])   # Homeostasis's block (6a)
        if maint_view is not None:
            res["maintenance"] = maintenance_tasks(maint_view, mind)
            res["notes"] += [_brief.maintenance_line(maint_view)]
            res["notes"] += [f"maintenance task: {m['path']} [{m['tier']}] "
                             f"Witness: {m['witness'] or 'NONE'} · Source-key: "
                             f"{m['source_key'] or 'NONE'}" for m in res["maintenance"]]
            res["warnings"] += [f"brief.tasks: {Path(m['path']).stem} will not start — "
                                f"{m['claimed']}" for m in res["maintenance"]
                                if m["claimed"] and m["path"] not in why_not]
        for t in _brief.tasks_of(rec["brief"]):
            f = _brief._resolve(mind, t)
            if f is not None:
                errs, warns, notes = _brief.organ_findings(Path(t).stem, f, mind)
                no, said = _brief.mind_findings(Path(t).stem, f, mind,
                                                t in _brief.tasks_of(maint_view or {}))
                if (no or said) and not errs:   # it answers what the organ rule left open
                    errs, warns, notes = no, said, []
                res["errors"] += errs
                res["warnings"] += warns
                res["notes"] += notes
        # Heart at the launch (R1): a report-only RED or YELLOW on repos the
        # brief does not touch needs no `heart-ack:`; its reason set is
        # written into the record instead. The one write `--check` makes.
        heart, errs, warns = heart_launch(rec["top"], rec["brief"], mind, a, planned[0])
        res["heart"] = {k: v for k, v in heart.items()
                        if k in ("state", "r1", "touched", "unresolved")}
        res["heart"]["reasons"] = [f"[{f['severity']}] {f['text']}"
                                   for f in heart["findings"] + heart["stale"]]
        res["errors"] += errs
        res["warnings"] += warns
        if heart["state"] != "not read" and not _brief.is_shadow(rec["brief"]):
            changed, kind, hold = write_launch_read(Path(a.check), heart)
            res["heart"]["written"] = changed
            if hold and kind == "pushed":
                res["notes"].append(
                    f"heart: launch read not written: {hold}"
                    + (" — R1 holds on this read, but its reason set is NOT on file "
                       "for this shift" if heart["r1"] else ""))
            elif hold and heart["r1"]:
                res["errors"].append(f"heart: R1 holds, but its reason set cannot be "
                                     f"written into the record: {hold}")
            elif hold:
                res["warnings"].append(f"heart: an earlier launch read is left in the "
                                       f"record: {hold}")
            elif changed and not heart["r1"]:
                res["notes"].append("heart: removed the earlier R1 launch read — this "
                                    "read does not qualify")
        if heart.get("not_judged"):
            res["heart"]["not_judged"] = heart["not_judged"]
            res["notes"] += [f"heart: [stale] {r} — {RELEASE_NOTE}; no heart-ack needed"
                             for r in heart["not_judged"]]
        elif heart["r1"]:
            res["notes"].append(f"heart: {heart['state'].upper()}, every reason about the "
                                "release alone, or report only and not on a touched repo — no "
                                "heart-ack needed (R1); the reason set is under ## Heart")
        res["ok"] = not res["errors"]
    # The premise leg: a named task whose premise is gone on main is flagged
    # here, before the shift pays a worker to discover it. A warning, not a
    # refusal — the check is mechanical, and the human reads the evidence.
    res["premise"] = [] if a.no_premise else brief_premises(
        Path(a.check), mind, _premise_root(a), fetch=not a.no_fetch,
        offline=a.offline)
    for p in res["premise"]:
        if p["status"] == "obsolete":
            res["warnings"].append(f"brief.tasks: {p['task']} premise OBSOLETE on main — "
                                   + "; ".join(p["reasons"] + p["evidence"][:2]))
    if a.as_json:
        print(json.dumps(res, indent=2))
    else:
        print(f"== Shift brief: {a.check} — {'OK' if res['ok'] else 'REFUSED'} ==")
        for e in res["errors"]:
            print(f"  ✗ {e}")
        for w in res["warnings"]:
            print(f"  ! {w}")
        for n in res.get("notes") or []:
            print(f"  · {n}")
        if res.get("unblock") is not None:
            import _unblock  # noqa: E402 — deferred: it imports this module
            for line in _unblock.render(res["unblock"]):
                print(f"  {line}")
        for p in res["premise"]:
            print(f"  premise {p['status']}: {p['task']}")
    return RC_OK if res["ok"] else RC_FINDINGS


#: Where the lane may not write: the shared, canonical Mind checkout other
#: sessions work in (shared-Mind writes go through a temp worktree).
SHARED_MIND_HOLD = ("--mind is not a linked worktree ({}) — a main checkout is the "
                    "shared canonical Mind; the lane writes drafts only into a "
                    "Mind the caller names that is a temp "
                    "worktree on origin/main (`git -C <mind> worktree add <dir> "
                    "origin/main`), passed as --mind, committed and pushed from there")


def write_hold(mind: Path, a, preview: bool) -> str:
    """Why the lane may not write here, or "": never in a preview, never into
    an implicit Mind, and only into a linked worktree — the main checkout of
    any Mind clone is the shared one."""
    if preview:
        return "a preview (no --out) writes nothing"
    if not getattr(a, "mind_explicit", False) or not is_linked_worktree(mind):
        return SHARED_MIND_HOLD.format(mind)
    return ""


def recovery_pass(mind: Path, a, lane: dict | None = None) -> tuple[str, str]:
    """(the brief's `## Recovery` section, what to print) of the recovery pass
    (`_recovery.run`), which `brief --new` runs before it allocates tasks. It
    writes only where `write_hold` allows, on a shadow compose too, as the
    maintenance writer does. `lane` is what the keep-Heart-green lane did just
    before; a brief that starts nothing has none of its picks. A failure is text in
    the section."""
    if lane and (not a.out or a.shadow):
        lane = {**lane, "picks": []}
    try:
        import _recovery  # noqa: E402 — heart-recovery phase 5; never from the tick
        text = _recovery.section(_recovery.run(
            mind, heart_json=a.heart_json, now=_brief._iso(a.at) if a.at else None,
            hold=write_hold(mind, a, preview=not a.out), shift=a.new, lane=lane,
            writer=lane is None or "homeostasis" in (getattr(a, "processes", "") or ""),
            probe=os.environ.get(HEART_PROBE_ENV, "").lower() != "off"))
    except Exception as e:  # noqa: BLE001 — never stops a compose
        text = f"## Recovery\n\n**The recovery pass failed** ({type(e).__name__}).\n"
    return "\n" + text, "\n" + text if a.out else ""


def green_lane(mind: Path, a, default_mode: str, preview: bool = False,
               lanes: list[str] | None = None, hold: str = "") -> dict:
    """Run the keep-Heart-green lane for `brief --new` / `green` (`_green`).
    It reads Heart and may write NEW drafts and its state file — only when
    `write_hold` allows and no `hold` (why not to write) is given; nothing
    else."""
    mode = a.green or default_mode
    if mode not in _green.MODES:
        raise BatchUsageError(f"batch: --green {mode!r} — one of "
                              + " | ".join(_green.MODES))
    now = _brief._iso(a.at) if a.at else None
    if now is not None and now.tzinfo is None:
        now = now.replace(tzinfo=_dt.timezone.utc)
    if mode == "off":
        heart = {"status": "grey", "source": "not read", "reasons": []}
    else:
        heart = _green.read_heart(a.heart_json, now=now)
    import _orchestrator  # noqa: E402 — deferred: only the state path
    home = a.home or _orchestrator.orchestrator_home()
    lanes = lanes or brief_lanes(a)[0]
    return _green.run(mind, heart, mode=mode, cap=max(a.green_cap, 0), lanes=lanes,
                      state_path=Path(home) / _green.STATE_NAME, now=now,
                      hold=hold or write_hold(mind, a, preview))


def _main_green(mind: Path, a) -> int:
    """`batch green [--green report|file|pick] [--heart-json F] [--json]` —
    the lane on its own: classify Heart's reasons and (from `file`) file the
    fixable ones. Defaults to `report`, which writes nothing."""
    if not (mind / "draft").is_dir():
        print(f"batch: no PyAutoMind backlog at {mind}", file=sys.stderr)
        return RC_NO_MIND
    res = green_lane(mind, a, os.environ.get(_green.MODE_ENV) or "report")
    if a.as_json:
        print(json.dumps(res, indent=2, default=str))
    else:
        sys.stdout.write(_green.section(res))
    return RC_OK


def _main_plan(mind: Path, a, lane: str) -> int:
    used = [f"--{f}" for f in NOT_PLAN if getattr(a, f)]
    if used:
        print(f"batch: {', '.join(used)} do(es) not belong to `batch plan`",
              file=sys.stderr)
        return RC_USAGE
    if not (mind / "draft").is_dir():
        print(f"batch: no PyAutoMind backlog at {mind}", file=sys.stderr)
        return RC_NO_MIND
    # Derived unless the human said otherwise. `is None`, not falsiness:
    # `--awaiting-review 0` is a human asserting the queue is empty, and it
    # must beat the derivation rather than fall through to it.
    if a.awaiting_review is None:
        awaiting, source = derive_awaiting_review(mind), "derived from active.md"
    else:
        awaiting, source = a.awaiting_review, "--awaiting-review"
    brief = None
    if a.brief:
        res = _brief.check(Path(a.brief), mind)
        if not res["ok"]:
            print(f"batch plan: the brief {a.brief} is refused — run "
                  "`batch brief --check` for the reasons", file=sys.stderr)
            return RC_FINDINGS
        brief = _brief.parse(Path(a.brief).read_text(encoding="utf-8"))["brief"]
    d = plan(survey(mind), budget=a.budget, session_lane=lane,
             awaiting_review=awaiting, cap=a.cap, queue=read_queue(mind),
             awaiting_source=source, brief=brief, attended=a.attended, epic_ledgers=read_epic_ledgers(mind))
    if a.as_json:
        print(json.dumps(d, indent=2))
        return RC_OK
    emit(d)
    return RC_OK



# --- the maintenance brief (Phase 14.3, PyAutoBrain#737) -------------------------

#: A maintenance brief's lanes: its generated prompts are local-dev or any;
#: no RAL, so no `ral-allowance:` to edit.
MAINTENANCE_LANES = "any local-dev"


def maintenance_tasks(brief: dict, mind: Path) -> list[dict]:
    """Each named task of a brief with its tier, Witness, `Source-key:` and
    the repo claim in `active.md` that keeps it from starting ("" when none),
    as `brief --check` lists them for a maintenance brief."""
    out = []
    sections = _active_claims(mind)
    for t in _brief.tasks_of(brief):
        f = _brief._resolve(mind, t)
        if f is None:
            out.append({"path": t, "tier": "?", "witness": "", "source_key": "",
                        "claimed": ""})
            continue
        g = grade(f, mind)
        out.append({"path": t, "tier": g["consequence"], "witness": g.get("witness") or "",
                    "source_key": _brief.source_key(
                        f.read_text(encoding="utf-8", errors="replace")),
                    "claimed": repo_claim(sections, f.stem, g["declared_repos"])})
    return out


def _active_claims(mind: Path) -> dict[str, dict]:
    """The claim sections of `mind`'s `active.md` (`_claims.claim_sections`),
    or {} when it is unreadable."""
    import _orchestrator  # noqa: E402 — deferred: it imports this module
    try:
        text = (mind / "active.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    return _orchestrator.claim_sections(text)


def repo_claim(sections: dict[str, dict], task: str, repos) -> str:
    """Why `task` cannot start on `repos`: "repo <repo> claimed by `<slug>`
    in active.md", or "". The watcher's own rule (`_orchestrator._held_for`):
    a claim's `coordination:` / `conflict-override:` line frees its repos
    only for the task it names, and the task's own claim holds nothing."""
    import _orchestrator  # noqa: E402 — deferred: it imports this module
    own = _orchestrator.claim_of(sections, task)
    held = _orchestrator._held_for(sections, task, repos,
                                   ignore={own[0]} if own else frozenset())
    return f"repo {held[0]} claimed by `{held[1]}` in active.md" if held else ""


def _claimed_in_active(mind: Path) -> set[str]:
    """Prompt stems `active.md` claims: a `## <slug>` section, or its `prompt:`."""
    out = set()
    for slug, e in read_active(mind).items():
        out.add(slug)
        if e.get("prompt"):
            out.add(Path(e["prompt"]).stem)
    return out


def pick_generated(mind: Path, reads: dict, present: set, cap,
                   tiers: list[str], ral: dict | None = None,
                   settled: dict | None = None, turns: dict | None = None
                   ) -> tuple[list[dict], list[tuple[str, str]]]:
    """(named, passed over) — the generated prompts (a `Source-key:` header)
    in `mind`'s `draft/` a maintenance brief names, up to `cap[tier]` per
    tier (`cap` is {tier: n}, or an int for every tier): newly filed and
    already open alike. A prompt is passed over, with why, when its source
    is unread, stale or partial this run (`_maintain_write.unusable`), when the
    fresh read no longer lists its key, when `active.md` claims it, when it is
    blocked or done, when it edits PyAutoMind files a shift worker cannot
    (`_brief.mind_refusal`), when a claim in `active.md` holds one of its repos
    (`repo_claim`), when its tier is outside `tiers`, when its key needs RAL
    or a human (`ral`: key → `_maintain.needs_ral_reason`), or past its
    tier's cap. Order: cheapest tier first (glance before judge, so one shift
    takes both); inside a tier the sources round-robin in `SOURCES` order,
    each by priority, then path (M1, PyAutoBrain#770). With `turns`
    (`_turns.policy`, PyAutoBrain#915) the `judge` tier goes to the
    longest-waiting kinds instead.

    One task per cause (PyAutoBrain#908): a prompt whose every listed key
    another prompt's `Covers-keys:` names is a known cause and waits for it,
    and of two open prompts for one message only the first is named."""
    import _maintain  # noqa: E402
    import _maintain_write  # noqa: E402 — Phase 14.2; never from the tick
    caps = _maintain_write.caps_of(cap)
    ral = ral or {}
    claimed = _claimed_in_active(mind)
    sections = _active_claims(mind)
    cands, passed = [], []
    covers = _maintain_write.covering(_maintain_write.corpus(mind)[0])
    started_for = _maintain_write.held_checks(mind, _maintain_write.corpus(mind)[0])
    for f in sorted(mind.glob("draft/**/*.md")):
        text = f.read_text(encoding="utf-8", errors="replace")
        key = _brief.source_key(text)
        if not key:
            continue
        rel = f.relative_to(mind).as_posix()
        src = _maintain_write.source_of(text)
        if not src:
            passed.append((rel, "a Heart incident's task (## Recovery): named by a human only"
                           if key.startswith("incident:") else
                           "its source is not recorded in the prompt"))
            continue
        why = _maintain_write.unusable(reads.get(src))
        if why:
            passed.append((rel, f"{src}: {why} — nothing named from it"))
            continue
        # A task for one message in several repos carries every key: it is live
        # while any of them is still listed.
        # So is a draft a human made the home of a cause (`Covers-keys:`).
        home = _maintain_write.covers_keys(text)
        keys = [k for k in [*_maintain_write.source_keys_of(text), *home] if k in present]
        if not keys:
            passed.append((rel, f"the fresh {src} read no longer lists {key} — its "
                                "re-check would close it"))
            continue
        # Fixed since the reading that lists it: a shift would only find it
        # done (PyAutoBrain#909).
        done = [k for k in keys if k in (settled or {})]
        if len(done) == len(keys):
            passed.append((rel, settled[done[0]]))
            continue
        by = {started_for.get(_maintain_write.key_check(k), "") for k in keys}
        if "" not in by:
            passed.append((rel, "held by " + ", ".join(sorted(by)) + ", which is under way"))
            continue
        by = {_maintain_write.known_cause(k, covers) for k in keys}
        if not home and "" not in by:
            passed.append((rel, "known cause, waits for " + ", ".join(sorted(by))))
            continue
        if f.stem in claimed:
            passed.append((rel, "claimed in active.md"))
            continue
        # Filed for a chat: the worker's git hook refuses its commit.
        why = _brief.mind_task_why(text, mind, f)
        if why:
            passed.append((rel, why))
            continue
        g = grade(f, mind)
        held = repo_claim(sections, f.stem, g["declared_repos"])
        if held:
            passed.append((rel, held))
            continue
        if _is_done(text):
            passed.append((rel, "Status: says the work is already done"))
            continue
        if g["blocked"] or _header_of(text, "status").lower() == "blocked":
            passed.append((rel, "blocked (" + ("; ".join(g.get("blocked_by") or [])
                                               or "Status: blocked") + ")"))
            continue
        if g["consequence"] not in tiers:
            passed.append((rel, f"tier {g['consequence']} not in the brief's tiers "
                                f"({', '.join(tiers)})"))
            continue
        if home and g["consequence"] != "judge":
            # What it covers may need a review: never through the glance tier.
            passed.append((rel, "covers other findings, so it needs `Consequence: judge`"))
            continue
        if not g.get("witness"):
            passed.append((rel, "no Witness"))
            continue
        heavy = next((ral[k] for k in keys if ral.get(k)), "")
        if heavy:
            passed.append((rel, f"needs RAL or a human: {heavy}"))
            continue
        cands.append({"path": rel, "key": key, "source": src, "keys": keys,
                      "causes": {_maintain.cause_of(k) for k in keys}, "tier": g["consequence"],
                      "witness": g["witness"], "unattended": g["unattended"],
                      "difficulty": g["difficulty"], "priority": g["priority"]})
    order = {t: i for i, t in enumerate(_brief.CONSEQUENCE_TIERS)}
    srcs = list(_maintain.SOURCES)
    named = []
    for tier in sorted({r["tier"] for r in cands}, key=lambda t: order.get(t, 99)):
        by_src: dict = {}
        for r in cands:
            if r["tier"] == tier:
                by_src.setdefault(_maintain.base_source(r["source"]), []).append(r)
        ranked = _maintain_write.round_robin([
            sorted(by_src[s], key=lambda r: (priority_rank(r), r["path"]))
            for s in sorted(by_src, key=lambda s: (srcs.index(s) if s in srcs else 99, s))])
        n, taken, first, slots = caps.get(tier, 0), 0, {}, {}
        while ranked:
            i = 0
            if turns and tier == "judge" and taken < n:
                import _turns  # noqa: E402
                i = _turns.next_turn([[r["key"], *r["keys"]] for r in ranked],
                                     turns, slots)
            r = ranked.pop(i)
            twin = next((first[c] for c in sorted(r["causes"]) if c in first), "")
            if twin:
                passed.append((r["path"], f"same cause as {twin}"))
            elif taken >= n:
                passed.append((r["path"], f"over the {tier} cap ({n}): {r['key']}"))
            else:
                named.append(r)
                taken += 1
                if turns and tier == "judge":
                    slots[_turns.kind(r["key"])] = slots.get(_turns.kind(r["key"]), 0) + 1
                first.update({c: r["path"] for c in r["causes"]})
    return named, passed


def _orchestrator_home_path() -> Path:
    import _orchestrator  # noqa: E402 — deferred: only the state path
    return Path(_orchestrator.orchestrator_home())


def maintenance_home(mind: Path, a) -> Path:
    """Where the writer's `maintain.json` lives for this run: the real
    orchestrator home only when `--home` names it (the launch passes it
    explicitly); otherwise a folder beside the record (`<record>.maintain/`),
    so a throwaway or experimental run never writes — or, by recording keys
    as filed, blocks — the real state. A preview writes none."""
    if a.home:
        return Path(a.home)
    if not a.out:
        return _orchestrator_home_path()
    out = Path(a.out)
    return out.parent / f"{out.stem}.maintain"


def maintenance_lane(mind: Path, a, *, sources: list[str], cap, tiers: list[str],
                     preview: bool) -> dict:
    """Read the boards (14.1), file through the writer (14.2) into `mind` —
    never in a preview — and pick the generated prompts the brief names."""
    import _maintain  # noqa: E402
    import _maintain_write  # noqa: E402
    now = _brief._iso(a.at) if a.at else None
    if now is not None and now.tzinfo is None:
        now = now.replace(tzinfo=_dt.timezone.utc)
    reads, raw, found = _maintain.read_sources(sources, a.board_json, a.census_json,
                                               a.heart_json, now,
                                               getattr(a, "hygiene_json", ""))
    present = _maintain_write.present_keys(raw, reads)
    # Every key a fresh read carries in any status: a stale generated draft
    # closes only when its key is absent from it (M8, PyAutoBrain#772).
    carried = present | _maintain.carried_keys(raw, reads)
    # Only the tiers this brief may name are filed (every finding still
    # counts as listed, so nothing else is cleared).
    in_tiers = {f.key for f in found if f.tier_floor in tiers}
    # ...and every other finding is listed as out of tier, never dropped
    # silently (PyAutoBrain#767): a brief must account for all it read.
    out_of_tier, seen = [], set(in_tiers)
    for f in found:
        if f.key in seen:
            continue
        seen.add(f.key)
        out_of_tier.append({"key": f.key, "source": f.source, "tier": f.tier_floor,
                            "reason": f"tier {f.tier_floor} not in the brief's tiers "
                                      f"({', '.join(tiers)})"})
    import _closings  # noqa: E402
    try:
        settled = _closings.recently_closed(
            found, reads, mind, now or _dt.datetime.now(_dt.timezone.utc))
    except Exception as exc:  # noqa: BLE001 — hold nothing rather than lose the brief
        print(f"batch: closed since the reading: unread ({type(exc).__name__})", file=sys.stderr)
        settled = {}
    import _turns  # noqa: E402
    order = _turns.policy(mind, getattr(a, "new", "") or "",
                          [f for f in found if f.key not in settled])
    if preview:
        # A preview files nothing, but still accounts for each in-tier finding.
        held, done = [], set()
        for f in found:
            if f.key in in_tiers and f.key not in done:
                done.add(f.key)
                held.append({"key": f.key, "source": f.source,
                             "reason": "preview: would be offered to the writer"})
        # ...and the stale generated drafts the writer would close (M8),
        # judged against the saved state, which a preview never writes.
        state = _maintain_write.load_state(
            Path(a.maintain_home) / _maintain_write.STATE_NAME)
        shut = _maintain_write.close_stale(mind, reads, carried, state,
                                           now or _dt.datetime.now(_dt.timezone.utc),
                                           write=False)
        wres = {"filed": [], "skipped": held + shut["kept"], "cleared": [], "notes": [],
                "closed": shut["closed"], "preview": True,
                "cap": _brief.caps_text(_maintain_write.caps_of(cap)),
                "hold": "a preview (no --out) writes nothing"}
    else:
        wres = _maintain_write.file_findings(
            found, reads, mind, cap=cap,
            state_path=Path(a.maintain_home) / _maintain_write.STATE_NAME,
            now=now, present=present, carried=carried, only=in_tiers,
            shift=getattr(a, "new", "") or "", settled=settled, order=order,
            needles=_maintain.fold_needles(found))
    # A finding that needs RAL or a human is never named: it is listed under
    # its own heading, so it never just vanishes (M1, PyAutoBrain#770).
    ral, needs_ral = {}, []
    for f in found:
        why = _maintain.needs_ral_reason(f)
        if why and f.key not in ral:
            ral[f.key] = why
            if f.key in in_tiers:
                needs_ral.append({"key": f.key, "source": f.source, "tier": f.tier_floor,
                                  "reason": why})
    named, passed = pick_generated(mind, reads, present, cap, tiers, ral=ral,
                                   settled=settled, turns=order)
    turns = None if preview else shift_turns(mind, getattr(a, "new", "") or "", cap, tiers,
                                             named, passed, wres,
                                             [f for f in found if f.key not in settled],
                                             any(not r.get("ok") or r.get("partial")
                                                 for r in reads.values()), order)
    return {"turns": turns, "sources": sources, "cap": cap, "tiers": tiers, "reads": reads,
            "findings": len(found), "write": wres, "named": named, "passed": passed,
            "out_of_tier": out_of_tier, "needs_ral": needs_ral, "raw": raw, "now": now}


def shift_turns(mind: Path, slot: str, cap, tiers: list[str], named, passed, wres,
                found, unread: bool, order: dict | None = None) -> list[str]:
    """The record's turn-taking lines (`_turns`, PyAutoBrain#909): reporting
    only, so a fault costs the section and never the brief."""
    import _maintain  # noqa: E402
    import _maintain_write  # noqa: E402
    import _turns  # noqa: E402
    try:
        if "judge" not in tiers:
            return []
        mine = [r["key"] for r in named if r["tier"] == "judge"]
        waiting = [m[1] for _p, why in passed
                   if (m := re.match(r"over the judge cap \(\d+\): (.+)$", why))]
        waiting += [r["key"] for r in wres["skipped"]
                    if r["reason"].startswith("deferred — judge cap")]
        past = [r for r in _turns.read_records(mind) if not slot or r["slot"] < slot]
        now = [*past, {"slot": slot, "named": mine, "put_off": waiting}]
        limit = _maintain_write.caps_of(cap).get("judge", 0)
        pool = list(dict.fromkeys([*mine, *waiting]))
        if order:   # the order not used is the fixed one
            place = {f.key: i for i, f in enumerate(_maintain_write.rank(found))}
            pool.sort(key=lambda k: place.get(k, len(place)))
            firsts = {_maintain.cause_of(k): k for k in reversed(pool)}
            would = [k for k in pool if firsts[_maintain.cause_of(k)] == k][:limit]
        else:
            waited = {k: w["waited"] for k, w in _turns.waits(past).items()}
            would = _turns.fairer(pool, waited, limit)
        return _turns.section(_turns.table(now), len(now), mine,
                              would,
                              _turns.prevention([f.key for f in found],
                                                _maintain_write.complete_keys(mind)), unread,
                              bool(order))
    except Exception as exc:  # noqa: BLE001
        return ["", "### Waiting for a turn (unread)", "", f"- unread: {type(exc).__name__}"]


def maintenance_section(res: dict) -> str:
    """The record's `## Maintenance` section: each source's read, what the
    writer filed and skipped, what the brief names and what it passed over."""
    import _maintain  # noqa: E402
    import _maintain_write  # noqa: E402
    w = res["write"]
    L = ["## Maintenance", "",
         f"Generated by `batch brief --new --maintenance` (Phase 14.3): "
         f"{res['findings']} finding(s) read; tasks are the maintenance writer's "
         "prompts (`Source-key:`), none named by hand.", "", "### Source reads", ""]
    names = [n for s in res["sources"]
             for n in [s] + sorted(k for k in res["reads"] if k.startswith(s + ":"))]
    for name in names:
        r = res["reads"].get(name)
        why = _maintain_write.unusable(r)
        L.append(f"- {_maintain._read_line(name, r).strip()}" if r else f"- {name}: not read")
        if why:
            L.append(f"  - nothing filed or named from {name}: {why}")
    L += ["", f"### Filed ({len(w['filed'])}, cap {w.get('cap')})", ""]
    L += [f"- {r['path']} [{r['tier']}] {r['key']}"
          + (f" (+{len(r['also'])} with the same message)" if r.get("also") else "")
          + (f" (listed again after {r['refiled_from']})" if r.get("refiled_from") else "")
          + (" (for a chat, outside the cap)" if r.get("chat") else "")
          for r in w["filed"]] or ["- none"]
    if w.get("hold"):
        L.append(f"- write held: {w['hold']}")
    # Stale generated drafts closed with a complete/ record (M8, PyAutoBrain#772).
    closed = w.get("closed") or []
    L += ["", f"### Closed ({len(closed)})", ""]
    L += [f"- {'would close ' if w.get('preview') else ''}{r['path']} → {r['record']} "
          f"{r['key']}: {r['reason']}" for r in closed] or ["- none"]
    L += ["", f"### Skipped by the writer ({len(w['skipped'])})", ""]
    L += [f"- {r['key']} ({r['source']}): {r['reason']}" for r in w["skipped"]] or ["- none"]
    # Causes a human's draft already covers (PyAutoBrain#908): the digest counts
    # them, so a cause nobody fixes stays visible.
    if w.get("known"):
        L += ["", f"### Known causes ({len(w['known'])})", ""]
        L += ["- " + _maintain_write.known_line(r) for r in w["known"]]
    oot = res.get("out_of_tier") or []
    L += ["", f"### Out of tier ({len(oot)})", ""]
    L += [f"- {r['key']} ({r['source']}): {r['reason']}" for r in oot] or ["- none"]
    nr = res.get("needs_ral") or []
    L += ["", f"### Needs RAL or a human ({len(nr)})", ""]
    L += [f"- {r['key']} ({r['source']}, {r['tier']}): {r['reason']}" for r in nr] \
        or ["- none"]
    L += ["", f"### Named ({len(res['named'])}, cap {_cap_text(res)}, tiers "
          f"{', '.join(res['tiers'])})", ""]
    L += [f"- {r['path']} [{r['tier']}, Unattended {r['unattended']}] {r['key']} — "
          f"Witness: {r['witness']}" for r in res["named"]] or ["- none"]
    L += ["", f"### Passed over ({len(res['passed'])})", ""]
    L += [f"- {p}: {why}" for p, why in res["passed"]] or ["- none"]
    L += res.get("turns") or []
    # CLI noise (M7d, PyAutoBrain#784): third-party rows are filed too (human
    # choice 1), and counted on their own line so they never pass unseen.
    if "noise" in res["sources"]:
        nf = (res.get("raw") or {}).get("noise") or []
        third = [f for f in nf if (f.evidence or {}).get("origin") != "first_party"]
        nread = res["reads"].get("noise") or {}
        L += ["", "### CLI noise", ""]
        if not nread.get("ok") or not nread.get("has_noise"):
            L.append("- no CLI-noise block read")
        else:
            L.append(f"- third-party: {len(third)} of {len(nf)} noise finding(s) come from "
                     "a module outside PyAuto (no path; the call site is in the evidence's "
                     "`first_nodeid`)")
            missing = nread.get("uncovered") or []
            if missing:
                L.append(f"- not covered: {', '.join(m['repo'] for m in missing)} — "
                         "nothing filed or closed for them")
    # Non-keyed hygiene modes are never filed; they are listed with their count
    # so they do not vanish from the brief (M4, PyAutoBrain#776).
    if "hygiene" in res["sources"]:
        hread = res["reads"].get("hygiene") or {}
        line = hread.get("data") if hread.get("ok") else None
        rows = _maintain.unkeyed_hygiene(line) if isinstance(line, dict) else []
        L += ["", f"### Unkeyed hygiene modes ({len(rows)})", ""]
        if not isinstance(line, dict):
            L.append("- hygiene ledger not read")
        else:
            L += [f"- {m}: {'?' if n is None else n} ({st or 'no status'}) — {why}"
                  for m, n, st, why in rows] or ["- none"]
    return "\n".join(L) + "\n"


def _cap_text(res: dict) -> str:
    """The lane's cap as a brief writes it: a bare number as given (it sets
    every tier), else per tier for the brief's tiers (`glance 5, judge 3`)."""
    cap = res["cap"]
    if isinstance(cap, int) and not isinstance(cap, bool):
        return str(cap)
    return _brief.caps_text(cap, [t for t in _brief.MAINTENANCE_CAP_TIERS
                                  if t in res["tiers"]] or res["tiers"])


def new_maintenance_brief(slot: str, review_at: str, res: dict, *, live: bool,
                          issue: str = "", now=None) -> str:
    """A maintenance brief: one `maintenance:` goal, the `maintenance:` block,
    `shadow: yes` unless live, the generated prompts as `tasks:` and
    `backlog: none` — a prompt passed over (stale source, key no longer
    listed, claimed, past the cap) never comes back as a dip — then the
    `## Maintenance` section."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    shift = {"am": "morning", "pm": "afternoon"}.get(
        slot.rsplit("-", 1)[-1].rstrip("0123456789"), slot)
    srcs, tiers = ", ".join(res["sources"]), ", ".join(res["tiers"])
    L = [f"# Batch {slot.rsplit('-', 1)[0]} {slot.rsplit('-', 1)[-1]} (maintenance)",
         f"- dispatched: {now.strftime('%Y-%m-%dT%H:%MZ')}",
         f"- review-at: {review_at}",
         f"- shift: {shift}"]
    if issue:
        L.append(f"- issue: {issue}")
    L += ["- brief:",
          "  - process: homeostasis            # "
          f"{_brief.PROCESSES['homeostasis']['label']}; a tag only",
          "  - goals:",
          f"    - 1. {_brief.MAINTENANCE_GOAL_PREFIX} board findings ({srcs}) — the "
          "maintenance writer's generated prompts, none named by hand",
          "  - maintenance:",
          f"    - sources: {srcs}",
          f"    - cap: {_cap_text(res)}",
          f"    - tiers: {tiers}"]
    if not live:
        L.append("  - shadow: yes                     # proposes only; --live for a "
                 "live run")
    if res["named"]:
        L.append("  - tasks:                          # generated (Source-key), see ## Maintenance")
        L += [f"    - {r['path']}" for r in res["named"]]
    L += ["  - backlog: none                   # only the named tasks: nothing passed over "
          "comes back as a dip",
          f"  - review-minutes: {NEW_BRIEF_DEFAULTS['review-minutes']}",
          f"  - lanes: {MAINTENANCE_LANES}",
          f"  - merge-cap: {NEW_BRIEF_DEFAULTS['merge-cap']}"
          "                     # unattended glance merges: raise deliberately",
          f"  - token-budget: {NEW_BRIEF_DEFAULTS['token-budget']}"]
    return "\n".join(L) + "\n\n" + maintenance_section(res)


def _maintenance_args(a):
    """(sources, tiers, cap) from the maintenance flags of `brief --new`, or
    None with the usage printed. `cap` is a bare number (every tier) or
    {tier: n}."""
    sources = _brief._csv(a.sources) if a.sources else list(_brief.MAINTENANCE_SOURCES)
    tiers = _brief._csv(a.maintenance_tiers)
    bad = [x for x in sources if x not in _brief.MAINTENANCE_SOURCES]
    bad_t = [t for t in tiers if t not in _brief.CONSEQUENCE_TIERS]
    caps = _brief.parse_caps(a.maintenance_cap)
    if bad or not sources or bad_t or not tiers or caps is None:
        print("batch brief --new --maintenance: --sources a subset of "
              f"{','.join(_brief.MAINTENANCE_SOURCES)}, --maintenance-tiers a subset of "
              f"{','.join(_brief.CONSEQUENCE_TIERS)}, --maintenance-cap a whole number "
              "or per tier as `glance 5, judge 3`",
              file=sys.stderr)
        return None
    bare = _brief._nonneg_int(str(a.maintenance_cap))
    return sources, tiers, (caps if bare is None else bare)


def _maintenance_hold(mind: Path, a) -> int | None:
    """Refuse before any read (RC_USAGE / RC_NO_MIND), else None: with --out
    the maintenance writer files only into a `--mind` that is a linked
    worktree or a non-git directory. Sets `a.maintain_home`."""
    import _maintain_write  # noqa: E402
    preview = not a.out
    if not preview:
        hold = ("--mind is required — a linked worktree on origin/main or a non-git "
                "directory; the shared checkout is never written"
                if not a.mind_explicit else _maintain_write.write_hold(mind))
        if hold:   # refused before any read: nothing is written
            print(f"batch brief --new --maintenance: refused — {hold}", file=sys.stderr)
            return RC_USAGE
    if not (mind / "draft").is_dir():
        print(f"batch: no PyAutoMind backlog at {mind}", file=sys.stderr)
        return RC_NO_MIND
    a.maintain_home = maintenance_home(mind, a)
    if not preview and not a.home:
        print(f"batch brief --new: no --home, so maintain.json goes beside the record, "
              f"in {a.maintain_home}; the real orchestrator home is written only with "
              "--home", file=sys.stderr)
    return None


def _maintenance_run(mind: Path, a, sources: list[str], tiers: list[str], cap) -> dict:
    """The maintenance lane (`maintenance_lane`), with what it filed, closed
    and could not read said on stderr."""
    import _maintain_write  # noqa: E402
    res = maintenance_lane(mind, a, sources=sources, cap=cap, tiers=tiers,
                           preview=not a.out)
    w = res["write"]
    if w["filed"]:
        print(f"batch brief --new: the maintenance writer filed {len(w['filed'])} "
              f"draft(s) in {mind} (uncommitted): "
              + ", ".join(r["path"] for r in w["filed"]), file=sys.stderr)
    if w.get("closed") and not w.get("preview"):
        print(f"batch brief --new: the maintenance writer closed "
              f"{len({r['path'] for r in w['closed']})} stale draft(s) in {mind} "
              "(uncommitted): " + ", ".join(f"{r['path']} → {r['record']}"
                                            for r in w["closed"]), file=sys.stderr)
    for name in [n for s in sources
                 for n in [s] + sorted(k for k in res["reads"] if k.startswith(s + ":"))]:
        why = _maintain_write.unusable(res["reads"].get(name))
        if why:
            print(f"batch brief --new: nothing filed or named from {name} — {why}",
                  file=sys.stderr)
    return res


def _maintenance_save(a, res: dict, text: str) -> int:
    """Write a brief with a maintenance block to `--out`, after the board
    deltas backstop, then its board snapshot beside `maintain.json`."""
    import _board_delta  # noqa: E402 — Phase 14.4; never from the tick
    timings = _board_delta.read_gates_jsonl(
        Path(a.gates_json) if a.gates_json else _board_delta.heart_gates_path())
    deltas_backstop(Path(a.out), a.new, Path(a.maintain_home), res["reads"], res["raw"],
                    timings, res["now"])
    try:
        Path(a.out).write_text(text, encoding="utf-8")
    except OSError as e:
        print(f"batch brief --new: could not write {a.out} ({e})", file=sys.stderr)
        return RC_FINDINGS
    try:
        snap = _board_delta.snapshot(res["reads"], res["raw"], timings, now=res["now"],
                                     slot=a.new, record=Path(a.out).name)
        write_snapshot(Path(a.maintain_home), snap)
    except OSError as e:
        print(f"batch brief --new: no board snapshot written ({e}); "
              "`batch deltas` cannot run for this shift", file=sys.stderr)
    return RC_OK


def _main_maintenance_brief(mind: Path, a) -> int:
    """`batch brief --new <slot> --maintenance --review-at <ISO> [--out F --mind M]
    [--live]` — Phase 14.3. The caller has checked the slot and
    `--review-at`.

    `--live` makes a live brief (no `shadow:`); the human's word for the
    shift is `--live` plus `merge-cap:` above 0, and every merge guard holds
    as for a dev shift. `--gate-open` was retired 2026-11-29 (the M3 gate was
    granted, PyAutoBrain#757): accepted as a no-op on any `brief --new`."""
    if not a.maintenance:
        print("batch brief --new: --live belongs to --maintenance",
              file=sys.stderr)
        return RC_USAGE
    args = _maintenance_args(a)
    if args is None:
        return RC_USAGE
    rc = _maintenance_hold(mind, a)
    if rc is not None:
        return rc
    recovery, said = recovery_pass(mind, a)
    res = _maintenance_run(mind, a, *args)
    # A shadow brief needs no shift issue and makes none; a live one does.
    issue = a.issue.strip() or (_issue_in(Path(a.out)) if a.out else "")
    if a.live and a.out and not issue and \
            os.environ.get(BRIEF_ISSUE_ENV, "").strip().lower() != "off":
        issue, why = create_shift_issue(mind, a.new, a.review_at)
        if not issue:
            print(f"batch brief --new: no shift issue, so no brief written — {why}. "
                  "Pass --issue <url> to name one by hand.", file=sys.stderr)
            return RC_FINDINGS
        print(f"batch brief --new: made the shift issue {issue}", file=sys.stderr)
    text = revert_attention(mind, new_maintenance_brief(a.new, a.review_at, res,
                                                        live=a.live, issue=issue))
    text = _with_providers(text, a) + recovery
    if not a.out:
        sys.stdout.write(text)
        return RC_OK
    rc = _maintenance_save(a, res, text)
    if rc:
        return rc
    print(f"batch brief --new: wrote {a.out} — a "
          f"{'live' if a.live else 'shadow'} maintenance brief naming "
          f"{len(res['named'])} generated task(s){said}")
    return RC_OK


# --- the two-process brief (physiology-life p6c, PyAutoBrain#843) -----------------

#: The processes `--processes` composes, in the order their blocks are written.
#: Adaptation (PyAutoBrain#877) is optional; growth is always named (the
#: shared keys come from the dev composer).
PROCESS_BRIEF_ORDER = ("growth", "homeostasis", "adaptation")
#: The `merge-cap:` a two-process brief writes (ruling 3, 2026-12-09): one cap,
#: split by share like every budget; the human sets the shares or the cap
#: before Go, and `/shift` states the split in plain words.
PROCESS_BRIEF_MERGE_CAP = 5
#: The brief keys a process block takes from each composer's brief.
#: Adaptation's block takes no composer's keys: only `share:` and `campaigns:`.
_PROCESS_BLOCK_FROM = {"growth": ("tasks", "backlog", "scoped"),
                       "homeostasis": ("tasks", "backlog", "scoped", "maintenance"),
                       "adaptation": ()}
#: Growth composer keys that are neither a block's nor shared: dropped.
_PROCESS_DROPPED = ("process", "goals", "merge-cap")
_CHUNK_KEY_RE = re.compile(r"^  - ([A-Za-z0-9_-]+):")
#: Why an Adaptation-only brief's keep-Heart-green lane files nothing
#: (PyAutoBrain#882): what it files is Growth's work, and the shift runs none.
ADAPTATION_ONLY_HOLD = ("an Adaptation-only shift has no Growth block to run "
                        "the drafts this lane would file")


def parse_process_shares(text: str) -> tuple[dict | None, str]:
    """({growth: n, homeostasis: m[, adaptation: k]}, "") from
    `growth=N,homeostasis=M`, `growth=N,homeostasis=M,adaptation=K` or
    `growth=N,adaptation=K`; ({adaptation: k}, "") from `adaptation=K` alone
    (PyAutoBrain#882: an Adaptation-only shift); or (None, why). Otherwise
    growth always, and homeostasis unless adaptation is named; each a whole
    percent 1-100, summing to at most 100 (ruling 1: carved out of the
    totals, never added)."""
    out: dict[str, int] = {}
    for part in (text or "").replace(" ", "").split(","):
        if not part:
            continue
        name, eq, raw = part.partition("=")
        n = _brief._nonneg_int(raw)
        if not eq or name not in PROCESS_BRIEF_ORDER or name in out \
                or n is None or not 1 <= n <= 100:
            return None, (f"--processes {text!r}: `growth=N,homeostasis=M`, each named "
                          "once with a whole percent 1-100 (`adaptation=K` optional)")
        out[name] = n
    if set(out) == {"adaptation"}:
        return out, ""
    if "adaptation" not in out and set(out) != {"growth", "homeostasis"}:
        return None, (f"--processes {text!r}: name both growth and homeostasis — a "
                      "one-process brief is plain `brief --new` or `--maintenance`")
    if "adaptation" in out and "growth" not in out:
        return None, (f"--processes {text!r}: name growth beside adaptation — the "
                      "shared keys (goals, lanes, budgets) come from the dev composer")
    if sum(out.values()) > 100:
        return None, (f"--processes {text!r}: the shares sum to {sum(out.values())} — "
                      "at most 100, carved out of the totals")
    return {p: out[p] for p in PROCESS_BRIEF_ORDER if p in out}, ""


def parse_campaigns(text: str, shares: dict[str, int]) -> tuple[list[str] | None, str]:
    """(the campaign ids, "") from `--campaigns <id>[,<id>]`, or (None, why):
    required with an Adaptation share, refused without one, each id once.
    ([], "") when there is neither. Eligibility is `campaign_refusals`'."""
    names = _brief._csv(text or "")
    if "adaptation" not in shares:
        if names or (text or "").strip():
            return None, ("--campaigns belongs to `--processes …,adaptation=K`: only an "
                          "Adaptation block names campaigns")
        return [], ""
    if not names:
        return None, ("--processes names adaptation: --campaigns <id>[,<id>] is required "
                      "— the Pulse or Insight campaigns Adaptation may run")
    twice = sorted({c for c in names if names.count(c) > 1})
    if twice:
        return None, f"--campaigns {text!r}: {', '.join(twice)} named twice"
    return names, ""


def campaign_refusals(mind: Path, names: list[str],
                      roots: dict | None = None) -> list[str]:
    """Why each of `names` cannot go in an Adaptation block, read from the
    Pulse and Insight boards beside `mind` (or `roots`), as `brief --check`
    says it (`_brief.campaign_refusal`): [] when every one is eligible."""
    if not names:
        return []
    import process_adaptation  # noqa: E402 — agents/physiology, on the path via _brief
    camps = process_adaptation.named_board(mind, names, roots)
    whys = [_brief.campaign_refusal(camps, c) for c in names]
    return [why for why in whys + _brief.campaign_duplicates(camps, names) if why]


def _composed_parts(text: str) -> tuple[list[str], list[tuple[str, list[str]]], str]:
    """(header lines, [(brief key, its lines)], the sections after the brief)
    of a brief `new_brief` or `new_maintenance_brief` wrote: the header is
    everything before `- brief:` (title, times, `issue:`, `expected-effects:`),
    each brief key keeps its children and trailing comments, and the
    sections (`## Heart`, `## Maintenance`) follow the first blank line."""
    head, _, sections = text.partition("\n\n")
    lines = head.rstrip("\n").split("\n")
    at = lines.index("- brief:")
    chunks: list[tuple[str, list[str]]] = []
    for ln in lines[at + 1:]:
        m = _CHUNK_KEY_RE.match(ln)
        if m:
            chunks.append((m.group(1), [ln]))
        else:
            chunks[-1][1].append(ln)
    return lines[:at], chunks, sections


def merge_split(shares: dict[str, int], cap: int | None) -> dict[str, int | None]:
    """{process: its merge ceiling} — `cap` split by share as the watcher
    splits it (`_allocate.split`, largest remainder, ties by brief order)."""
    import _allocate  # noqa: E402 — agents/physiology, on the path via _brief
    split = _allocate.split(cap, shares)
    # As `_allocate.ceilings`: a process granted no merge tier (Adaptation)
    # merges nothing, whatever its share.
    return {p: (0 if _allocate.merges_nothing(p) else n) for p, n in split.items()}


def new_process_brief(growth: str, maintenance: str | None, shares: dict[str, int], *,
                      shadow: bool = False,
                      merge_cap: int = PROCESS_BRIEF_MERGE_CAP,
                      campaigns: list[str] | tuple = ()) -> str:
    """One brief with a Growth and a Homeostasis block (physiology-life p6c)
    from the two composers' output: `growth` is `new_brief`'s text, and
    `maintenance` `new_maintenance_brief`'s (live). Shared keys stay at the
    top: the header, `expected-effects:`, the goals (goals.md's, then the
    maintenance goal), `review-minutes:`, `lanes:`, `token-budget:` and
    `ral-allowance:` from the dev composer, and `merge-cap:` (default
    `PROCESS_BRIEF_MERGE_CAP`, split by share). Growth's block takes the dev
    composer's `tasks:`, `backlog:` and `scoped:`; Homeostasis's the
    maintenance composer's `tasks:`, `backlog:` and `maintenance:`. With
    `shadow`, `shadow: yes` holds the whole shift. The `## Heart` and
    `## Maintenance` sections follow, in that order.

    With an `adaptation` share (PyAutoBrain#877) an Adaptation block follows,
    holding only its `share:` and `campaigns:` (one child per id). Without a
    `homeostasis` share `maintenance` is None: no Homeostasis block, no
    maintenance goal and no `## Maintenance` section. With the `adaptation`
    share alone (PyAutoBrain#882) the Adaptation block is the only one:
    Growth's `tasks:`, `backlog:` and `scoped:` belong to no block and are
    dropped, and the `merge-cap:` comment says Adaptation merges nothing.
    The caller composes `growth` with no queued task and a held Heart lane,
    so its header and goals name no Growth work."""
    g_head, g_chunks, g_sections = _composed_parts(growth)
    if maintenance is not None:
        _m_head, m_chunks, m_sections = _composed_parts(maintenance)
    else:
        m_chunks, m_sections = [], ""
    g, m = dict(g_chunks), dict(m_chunks)
    goals = [ln for ln in (g.get("goals") or [])[1:]]
    m_goals = [re.sub(r"^(\s*- )\d+\.", rf"\g<1>{len(goals) + i + 1}.", ln)
               for i, ln in enumerate((m.get("goals") or [])[1:])]
    L = list(g_head) + ["- brief:",
                        "  - goals:                          # goals.md's, then the "
                        "maintenance goal" if maintenance is not None else
                        "  - goals:                          # goals.md's"] + goals + m_goals
    L.append("  - processes:                      # each block's share of every "
             "budget (ruling 1)")
    blocks = {"growth": g, "homeostasis": m}
    for name in PROCESS_BRIEF_ORDER:
        if name not in shares:
            continue
        L += [f"    - {name}:", f"      - share: {shares[name]}"]
        for key in _PROCESS_BLOCK_FROM[name]:
            L += ["    " + ln for ln in blocks[name].get(key) or []]
        if name == "adaptation":
            L.append("      - campaigns:                  # the Pulse/Insight campaigns "
                     "it may run; it merges nothing")
            L += [f"        - {c}" for c in campaigns]
    if shadow:
        L.append("  - shadow: yes                     # the whole shift proposes only")
    split = merge_split(shares, merge_cap)
    for key, lines in g_chunks:
        if key in _PROCESS_DROPPED or key in _PROCESS_BLOCK_FROM["growth"]:
            if key == "merge-cap" and set(shares) == {"adaptation"}:
                L.append(f"  - merge-cap: {merge_cap}                     # unattended "
                         "glance merges: adaptation 0 — Adaptation merges nothing")
            elif key == "merge-cap":
                L.append(f"  - merge-cap: {merge_cap}                     # unattended "
                         "glance merges, split by share: "
                         + ", ".join(f"{p} {n}" for p, n in split.items()))
            continue
        L += lines
    text = "\n".join(L) + "\n"
    for sec in (g_sections, m_sections):
        if sec:
            text += "\n" + sec
    return text


def process_split_lines(brief: dict, *, single: bool = False) -> list[str]:
    """For a brief with several process blocks: one plain line per process —
    its share and its ceilings of each budget (`_allocate.ceilings`), then
    how many glance tasks it may merge unattended — the split `/shift` shows
    the human before Go (ruling 3, 2026-12-09). [] for one process, unless
    `single` (the composer's line for an Adaptation-only brief, #882) and
    the brief has a `processes:` block."""
    if not _brief.is_multi(brief) and not (single and _brief.has_blocks(brief)):
        return []
    import _allocate  # noqa: E402
    blocks = _brief.processes_of(brief)
    totals = _allocate.totals_of(brief)
    ceil = _allocate.ceilings(brief, totals)

    def of(n, total):
        return "unbounded" if n is None else f"{n} of {total}"
    out = []
    for p, c in ceil.items():
        label = _brief.PROCESSES.get(p, {}).get("label", p)
        merges = c.get("merges")
        said = ("may merge no task unattended" if not merges else
                f"may merge {merges} glance task{'s' if merges != 1 else ''} unattended")
        out.append(f"process {label} {blocks[p]['share']}%: sessions "
                   f"{of(c['sessions'], totals['sessions'])}, tokens "
                   f"{of(c['tokens'], totals['tokens'])}, merges "
                   f"{of(merges, totals['merges'])} — {label.split(' ')[0]} {said}")
    return out


def _main_process_brief(mind: Path, a) -> int:
    """`batch brief --new <slot> --processes growth=N,homeostasis=M[,adaptation=K]
    [--campaigns <id>[,<id>]] --review-at <ISO> [--out F --mind M --home H]
    [--shadow]` — physiology-life p6c, rulings of 2026-12-09: one brief with a
    Growth and a Homeostasis block. Live unless `--shadow`; the dev composer's
    lanes, goals and keep-Heart-green lane; the maintenance writer files and
    closes drafts exactly as for `--maintenance` (with `--out`: `--mind` a
    linked worktree, `maintain.json` in `--home`); `merge-cap: 5`, split by
    share. A live brief with `--out` makes its shift issue, as `brief --new`
    does. The caller has checked the slot, `--review-at` and `--issue`.

    `adaptation=K` (PyAutoBrain#877) adds an Adaptation block naming
    `--campaigns`, each eligible on the Pulse or Insight board, or nothing is
    written; `homeostasis=M` may then be left out, and with it the
    maintenance writer and everything it files. `adaptation=K` alone
    (PyAutoBrain#882) composes an Adaptation-only brief: the dev composer
    still writes the shared keys, but takes no queue.md entry and its
    keep-Heart-green lane files nothing (`ADAPTATION_ONLY_HOLD`) — there is
    no Growth block to run either."""
    if not a.processes:
        print("batch brief --new: --shadow belongs to --processes (a maintenance "
              "brief is shadow unless --live)", file=sys.stderr)
        return RC_USAGE
    if a.maintenance or a.live:
        print("batch brief --new --processes: it composes the Homeostasis block itself "
              "and is live unless --shadow — drop --maintenance / --live",
              file=sys.stderr)
        return RC_USAGE
    shares, why = parse_process_shares(a.processes)
    if shares is None:
        print(f"batch brief --new: {why}", file=sys.stderr)
        return RC_USAGE
    campaigns, why = parse_campaigns(getattr(a, "campaigns", ""), shares)
    if campaigns is None:
        print(f"batch brief --new: {why}", file=sys.stderr)
        return RC_USAGE
    refusals = campaign_refusals(mind, campaigns)
    if refusals:   # before any read or write: nothing is filed or written
        for why in refusals:
            print(f"batch brief --new: --campaigns {why}", file=sys.stderr)
        return RC_USAGE
    homeostasis = "homeostasis" in shares
    adapt_only = set(shares) == {"adaptation"}
    if homeostasis:
        args = _maintenance_args(a)
        if args is None:
            return RC_USAGE
    lanes, lanes_from = brief_lanes(a)
    if homeostasis:
        rc = _maintenance_hold(mind, a)
        if rc is not None:
            return rc
    heart = green_lane(mind, a, os.environ.get(_green.MODE_ENV) or _green.DEFAULT_MODE,
                       preview=not a.out, lanes=lanes,
                       hold=ADAPTATION_ONLY_HOLD if adapt_only else "")
    if heart["filed"]:
        print(f"batch brief --new: heart-green filed {len(heart['filed'])} "
              f"draft(s) in {mind} (uncommitted — commit them with the "
              "record): " + ", ".join(heart["filed"]), file=sys.stderr)
    if heart.get("closed"):
        print(f"batch brief --new: heart-green closed "
              f"{len({r['path'] for r in heart['closed']})} stale draft(s) in {mind} "
              "(uncommitted — commit them with the record): "
              + ", ".join(f"{r['path']} → {r['record']}" for r in heart["closed"]),
              file=sys.stderr)
    recovery, said = recovery_pass(mind, a, heart)
    res = _maintenance_run(mind, a, *args) if homeostasis else None
    for line in goals_report(mind):
        print(line, file=sys.stderr)
    # As `brief --new`: the shift issue is made last, before the write; a
    # file that already names one keeps it. A shadow shift makes none.
    issue = a.issue.strip() or (_issue_in(Path(a.out)) if a.out else "")
    made = False
    if a.out and not issue and not a.shadow and \
            os.environ.get(BRIEF_ISSUE_ENV, "").strip().lower() != "off":
        issue, why = create_shift_issue(mind, a.new, a.review_at)
        if not issue:
            print(f"batch brief --new: no shift issue, so no brief written — {why}. "
                  "Pass --issue <url> to name one by hand.", file=sys.stderr)
            return RC_FINDINGS
        made = True
        print(f"batch brief --new: made the shift issue {issue}", file=sys.stderr)
    records = survey(mind)
    print(f"batch brief --new: lanes: {' '.join(lanes)} "
          f"({'from --lanes' if lanes_from == '--lanes' else 'what this host has'})",
          file=sys.stderr)
    if adapt_only:   # no Growth block: queue.md's entries are not taken
        fates = []
        print("batch brief --new: queue.md: nothing taken — an Adaptation-only "
              "brief has no Growth block", file=sys.stderr)
    else:
        fates = queued_task_fates(mind, records, read_queue(mind), lanes=lanes,
                                  epic_ledgers=read_epic_ledgers(mind))
    for f in fates:
        print(f"batch brief --new: {fate_line(f)}", file=sys.stderr)
    growth = new_brief(mind, a.new, a.review_at, heart=heart, issue=issue,
                       fates=fates, records=records, lanes=lanes)
    maint = (new_maintenance_brief(a.new, a.review_at, res, live=True, issue=issue)
             if homeostasis else None)
    text = revert_attention(mind, new_process_brief(growth, maint, shares,
                                                    shadow=a.shadow,
                                                    campaigns=campaigns))
    text = _with_providers(text, a) + recovery
    if not read_goals(mind):
        print("batch brief --new: goals.md has no goals — Growth's block has only "
              "the maintenance goal beside it" if homeostasis else
              "batch brief --new: goals.md has no goals — `brief --check` refuses "
              "a brief without one", file=sys.stderr)
    if not a.out:
        sys.stdout.write(text)
        return RC_OK
    if homeostasis:
        rc = _maintenance_save(a, res, text)
    else:
        try:
            Path(a.out).write_text(text, encoding="utf-8")
            rc = RC_OK
        except OSError as e:
            print(f"batch brief --new: could not write {a.out} ({e})", file=sys.stderr)
            rc = RC_FINDINGS
    if rc:
        if issue and not a.issue.strip() and (made or homeostasis):
            print(f"batch brief --new: the shift issue {issue} exists: re-run with "
                  f"`--issue {issue}` so no second one is made.", file=sys.stderr)
        return rc
    named = [f"{p} {n}%" for p, n in shares.items()]
    tail = (f"{len(read_goals(mind))} goal(s) from goals.md"
            + (f", {len(res['named'])} generated task(s)" if homeostasis else "")
            + (f", campaign(s) {', '.join(campaigns)}" if campaigns else ""))
    blocks = (f"process block {named[0]}" if len(named) == 1 else
              f"process blocks {', '.join(named[:-1])} and {named[-1]}")
    print(f"batch brief --new: wrote {a.out} — a {'shadow' if a.shadow else 'live'} "
          f"brief with {blocks} ({tail})")
    brief = _brief.parse(text)["brief"]
    for line in process_split_lines(brief, single=adapt_only):
        print(f"batch brief --new: {line}")
    if said:
        print(said)
    return RC_OK



# --- board deltas (Phase 14.4, PyAutoBrain#764) ------------------------------------

def write_snapshot(home: Path, snap: dict, *, after=False) -> Path:
    """Save one before or after observation per shift in its maintain home."""
    import _board_delta  # noqa: E402
    home.mkdir(parents=True, exist_ok=True)
    path = home / _board_delta.snapshot_name(snap.get("slot") or "", after=after)
    data = json.dumps(snap, indent=1, sort_keys=True) + "\n"
    with tempfile.NamedTemporaryFile(dir=home, delete=False, mode="w", encoding="utf-8") as tmp:
        tmp.write(data)
    os.replace(tmp.name, path)
    return path


def load_snapshot(path: Path):
    """(snapshot, why)."""
    import _board_delta  # noqa: E402
    if path.is_symlink():
        return None, f"refused linked snapshot {path}"
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, f"no snapshot at {path}"
    except (OSError, ValueError) as e:
        return None, f"{path} unreadable ({str(e)[:80]})"
    if not isinstance(obj, dict) or obj.get("version") != _board_delta.VERSION:
        return None, f"{path} is not a version-{_board_delta.VERSION} board snapshot"
    return obj, ""


def find_snapshot(home: Path, slot: str):
    """(snapshot, why) for `slot` in `home`: `board_before.<slot>.json`, else
    the legacy `board_before.json` when it is that slot's."""
    import _board_delta  # noqa: E402
    path = home / _board_delta.snapshot_name(slot)
    if path.is_file():
        return load_snapshot(path)
    legacy = home / _board_delta.SNAPSHOT_NAME
    snap, why = load_snapshot(legacy)
    if snap is None:
        return None, f"no {path.name} (nor {legacy.name}) in {home}"
    if snap.get("slot") and slot and snap["slot"] != slot:
        return None, (f"no {path.name} in {home}; its {legacy.name} is shift "
                      f"{snap['slot']}'s, not {slot}'s")
    return snap, ""


def apply_deltas(record: Path, snap: dict, reads: dict, raw: dict, timings: dict,
                 now=None, *, home: Path, refresh: bool = False, backstop: bool = False
                 ) -> tuple[int, str]:
    """Write `## Board deltas` into a maintenance record from its snapshot
    and an after-read. Once by default; `refresh` replaces the whole section
    from this read. A retry can fill pending CI without changing findings."""
    import _board_delta  # noqa: E402
    try:
        text = record.read_text(encoding="utf-8")
    except OSError as e:
        return RC_USAGE, f"cannot read {record} ({e})"
    try:
        parsed = _brief.parse(text)["brief"]
    except _brief.BriefError:
        parsed = None
    if not parsed or _brief.maintenance_view(parsed) is None:
        return RC_USAGE, f"{record} is not a maintenance record (no `maintenance:` block)"
    slot = _board_delta.record_slot(text)
    if not SLOT_RE.fullmatch(slot) or snap.get("slot") != slot:
        return RC_USAGE, (f"the snapshot is shift {snap.get('slot')}'s, not {slot}'s "
                          "(pass --home for this shift's maintain home)")
    has = bool(_board_delta.section_of(text))
    if has and not refresh and _board_delta.ci_pending_only(text):
        ci = _board_delta.ci_delta(snap, {"gates": _board_delta._gates(timings)})
        if ci["state"] != "present":
            # A failed or still-early timings read must not demote `pending`
            # to a final state that the backstop would never retry.
            return RC_OK, f"left the CI minutes in {record} pending ({ci['state']})"
        record.write_text(_board_delta.with_ci(text, _board_delta.ci_lines(ci)),
                          encoding="utf-8")
        return RC_OK, f"refreshed the CI minutes in {record} (now {ci['state']})"
    if has and not refresh:
        return RC_OK, f"{record} already has {_board_delta.SECTION}; --refresh replaces it"
    # A close may have saved evidence before the record was written or synced.
    # Replay it instead of silently substituting today's readings.
    saved = home / _board_delta.snapshot_name(slot, after=True)
    if saved.is_symlink():
        return RC_USAGE, f"refused linked after snapshot {saved}"
    if saved.exists() and not refresh:
        after, why = load_snapshot(saved)
        if not after or after.get("slot") != slot or after.get("before_ts") != snap.get("ts"):
            return RC_USAGE, why or f"{saved} does not match this shift's before snapshot"
    else:
        after = _board_delta.snapshot(reads, raw, timings, now=now, slot=slot,
                                      record=record.name)
        after["before_ts"] = snap.get("ts")
        after["observation"] = "later brief" if backstop else "batch deltas"
        try:
            write_snapshot(home, after, after=True)
        except OSError as exc:
            return RC_FINDINGS, f"could not save {saved} ({exc})"
    d = _board_delta.deltas(snap, after)
    record.write_text(_board_delta.with_section(text, _board_delta.section_lines(d)),
                      encoding="utf-8")
    return RC_OK, (f"wrote {_board_delta.SECTION} into {record} "
                   f"(CI minutes {d['ci']['state']})")


def _snapshot_home(record: Path, home) -> Path:
    """The record's maintain home: `--home`, else `<record>.maintain/` when it
    exists, else the orchestrator home (as `maintenance_home` chose it)."""
    if home:
        return Path(home)
    beside = record.parent / f"{record.stem}.maintain"
    return beside if beside.is_dir() else _orchestrator_home_path()


#: The backstop retries at most this many earlier records per brief.
BACKSTOP_MAX = 5


def deltas_backstop(out: Path, slot: str, home: Path, reads: dict, raw: dict,
                    timings: dict, now=None) -> None:
    """Before a maintenance `brief --new` writes its own snapshot: every
    earlier maintenance record that still needs board deltas (newest first,
    at most `BACKSTOP_MAX`). A record with no section gets one from the
    reads this brief already made; a record whose CI minutes are pending
    gets only its `### CI minutes` refreshed, its findings kept. A failure
    only warns."""
    import _board_delta  # noqa: E402
    root = out.parent.resolve()
    cands = {}
    homes = [home, *sorted(out.parent.glob("*.maintain"))]
    for directory in dict.fromkeys(homes):
        if directory.is_symlink():
            print(f"batch brief --new: skipping linked maintain home {directory}", file=sys.stderr)
            continue
        paths = sorted(directory.glob(_board_delta.SNAPSHOT_GLOB))
        legacy = directory / _board_delta.SNAPSHOT_NAME
        if legacy.is_file():
            paths.append(legacy)
        if not paths and directory != home and (directory / "maintain.json").is_file():
            print(f"batch brief --new: missing before snapshot in {directory}", file=sys.stderr)
        for path in paths:
            snap, why = load_snapshot(path)
            if not snap:
                print(f"batch brief --new: skipping {path} ({why})", file=sys.stderr)
                continue
            prior = snap.get("slot")
            if prior == slot:
                continue
            try:
                if not isinstance(prior, str) or not SLOT_RE.fullmatch(prior):
                    raise ValueError("invalid shift slot")
                if path != legacy and path.name != _board_delta.snapshot_name(prior):
                    raise ValueError("snapshot filename and slot disagree")
                # A legacy absolute path is only a filename hint. Never follow
                # it into another checkout, even if that checkout still exists.
                name = snap.get("record") or f"{prior}.md"
                if not isinstance(name, str) or ".." in Path(name).parts:
                    raise ValueError("invalid record name")
                hint = Path(name)
                if not hint.is_absolute() and hint.name != name:
                    raise ValueError("expected a local filename")
                rec = root / hint.name
                if rec == out.resolve() or rec.is_symlink() or rec.suffix != ".md":
                    raise ValueError("unsafe or conflicting record")
                text = rec.read_text(encoding="utf-8")
                if _board_delta.record_slot(text) != prior:
                    raise ValueError("record and snapshot slots disagree")
                if _board_delta.needs_deltas(text):
                    cands.setdefault(prior, (rec, directory, snap))
            except (OSError, ValueError) as exc:
                print(f"batch brief --new: skipping {path} ({exc})", file=sys.stderr)
    newest = sorted(cands.values(), key=lambda item: str(item[2].get("ts")), reverse=True)
    for rec, directory, prev in newest[:BACKSTOP_MAX]:
        try:
            rc, msg = apply_deltas(rec, prev, reads, raw, timings, now,
                                   home=directory, backstop=True)
        except Exception as e:  # noqa: BLE001 — the backstop never stops a brief
            rc, msg = RC_FINDINGS, f"{e.__class__.__name__}: {str(e)[:120]}"
        print(f"batch brief --new: board deltas for the earlier shift "
              f"{prev.get('slot')}: {msg}" if rc == RC_OK else
              f"batch brief --new: warning — no board deltas for the earlier shift "
              f"{prev.get('slot')} ({msg})", file=sys.stderr)


def _main_deltas(argv: list[str]) -> int:
    """`batch deltas <record> [--refresh] [--home DIR] [--board-json F]
    [--census-json F] [--heart-json F] [--hygiene-json F] [--gates-json F]
    [--at ISO]` — Phase 14.4. Reads the snapshot's sources again (the
    published boards unless a saved file is given) and appends `## Board
    deltas` to the maintenance record, once. Run after the late window,
    by the human or the cockpit; never by the tick."""
    import _board_delta  # noqa: E402
    import _maintain  # noqa: E402
    ap = argparse.ArgumentParser(
        prog="batch deltas",
        description="Append a maintenance shift's `## Board deltas` section to its "
                    "record (Phase 14.4).")
    ap.add_argument("record", type=Path, help="the maintenance shift's record")
    ap.add_argument("--refresh", action="store_true",
                    help="replace an existing section, re-reading every source "
                         "(the backstop instead refreshes only pending CI minutes)")
    ap.add_argument("--home", type=Path, default=None,
                    help="the maintain home holding board_before.<slot>.json (default: "
                         "<record>.maintain/ when it exists, else the orchestrator home)")
    for flag in ("--board-json", "--census-json", "--heart-json", "--hygiene-json",
                 "--gates-json"):
        ap.add_argument(flag, default="", metavar="FILE",
                        help="a saved file instead of the live read")
    ap.add_argument("--at", default="", help="judge ages as at this ISO time (a replay)")
    a = ap.parse_args(argv)
    if not a.record.is_file():
        print(f"batch deltas: no record at {a.record}", file=sys.stderr)
        return RC_USAGE
    try:
        slot = _board_delta.record_slot(a.record.read_text(encoding="utf-8"))
    except OSError as e:
        print(f"batch deltas: cannot read {a.record} ({e})", file=sys.stderr)
        return RC_USAGE
    home = _snapshot_home(a.record, a.home)
    if a.record.is_symlink() or home.is_symlink():
        print("batch deltas: refused linked record or maintain home", file=sys.stderr)
        return RC_USAGE
    snap, why = find_snapshot(home, slot)
    if snap is None:
        print(f"batch deltas: refused — {why}; a snapshot is written by "
              "`batch brief --new --maintenance --out <record>`", file=sys.stderr)
        return RC_USAGE
    now = _brief._iso(a.at) if a.at else None
    if now is not None and now.tzinfo is None:
        now = now.replace(tzinfo=_dt.timezone.utc)
    sources = [s for s in _maintain.SOURCES if s in (snap.get("sources") or {})] \
        or list(_maintain.SOURCES)
    reads, raw, _found = _maintain.read_sources(sources, a.board_json, a.census_json,
                                                a.heart_json, now, a.hygiene_json)
    timings = _board_delta.read_gates_jsonl(
        Path(a.gates_json) if a.gates_json else _board_delta.heart_gates_path())
    rc, msg = apply_deltas(a.record, snap, reads, raw, timings, now, home=home, refresh=a.refresh)
    print(f"batch deltas: {msg}", file=sys.stdout if rc == RC_OK else sys.stderr)
    return rc

if __name__ == "__main__":
    sys.exit(main())
