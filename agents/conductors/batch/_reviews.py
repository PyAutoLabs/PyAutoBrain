"""A shift's read-only reviews: Remodelling (architecture orchestrator)'s, and
Reflection (knowledge review orchestrator)'s.

A brief opts in by naming reviews in a `remodelling:` block, or topics in a
`reflection:` one. What is Reflection's own is in `_reflection_reviews.py`. The
rest of this module says what is common, then Remodelling's. The watcher starts
one read-only session at a time, only when nothing else in the shift is waiting
for the room. It has no lease, no PR and no close-out, so nothing here can reach
the merge path. The session writes two files in its own slot folder; the watcher
checks them against Git and queues the findings for the one Mind writer.

Each named review is tried once a shift. `counters["reviews"]` records what ran,
`counters["review_holds"]` why the rest did not. A review that finds nothing is
recorded like any other.

The watcher's own helpers come in as `o`, its module.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import subprocess
from pathlib import Path

import _brief  # puts the physiology directory on the path
import _reflection_reviews as reflection
import process_remodelling as pr

MINUTES = 45
#: One review's token cap, and what its block's share must still hold for it to
#: start. The first shift-sized review used about 334,000.
TOKENS = 500_000
STOP_TRIES = 3
FILE_MAX = 8 * 1024 * 1024
LIVE = ("running", "stop_failed")
REPORT_FILE, ASSESSMENT_FILE = "report.json", "assessment.json"


#: Pairs or gaps a digest names before it only counts the rest.
NAMED = 5
#: An absolute path of two parts or more, a home path or a Windows one, and any
#: address that is not a web one. A part with a space in it goes too.
_LOCAL = re.compile(
    r"(?P<web>https?://\S+)"
    r"|(?:\b[a-z][\w+.-]*://|(?:(?<![\w./])|(?<=-[A-Za-z]))(?:~|/+[^\s/'\",;()]+)/"
    r"|\b[A-Za-z]:\\)[^\s'\",;()]*(?: [^\s/'\",;()]+/[^\s'\",;()]*)*", re.I)


def plain(text) -> str:
    """One line of text safe to publish: no Markdown, HTML, mentions or local paths."""
    text = re.sub(r"[`<>|*\[\]]|@(?=\w)", "", " ".join(str(text).split()))
    return _LOCAL.sub(lambda m: m["web"] or "(local path)", text)


def _some(items) -> str:
    items = [plain(i) for i in items]
    more = len(items) - NAMED
    return "; ".join(items[:NAMED]) + (f"; and {more} more" if more > 0 else "")


def session_dir(slot: Path, n: int) -> Path:
    return Path(slot) / "reviews" / str(int(n))


def process_name(rec: dict) -> str:
    """Whose review it is. A record from before Reflection has no name for it."""
    return rec.get("process", pr.PROCESS.NAME)


def named(brief: dict, done: dict | None = None) -> dict[str, list[str]]:
    """{process: the sessions its block asks for, in order}. `done` holds the shift's
    sessions so far: a Reflection review can lead to a lookup."""
    return {pr.PROCESS.NAME: pr.named(brief), reflection.NAME: reflection.names(brief, done)}


def search_guard(rec: dict, slot: Path) -> str:
    """The command that must pass each web search of this session, or "" when it may
    make none: all but a Reflection lookup."""
    return reflection.search_guard(rec, session_dir(slot, rec["n"])) \
        if process_name(rec) == reflection.NAME else ""


def launched(counters: dict, process: str) -> int:
    """The review sessions a process used this shift. A launch that failed used none."""
    return sum(not r.get("failed_launch") and process_name(r) == process
               for r in (counters.get("reviews") or {}).values())


def running(counters: dict) -> list[dict]:
    return [r for r in (counters.get("reviews") or {}).values() if r.get("state") in LIVE]


def _read(path: Path):
    """The JSON in one of the session's files, or None while there is none."""
    try:
        if path.stat().st_size > FILE_MAX:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None


def settle(folder: Path, mind: Path, rec: dict, reviewer: str) -> list[dict]:
    """Check one review's two files and write its result into `rec`. Returns the
    Mind writer's ops for it. Any fault is the review's own result."""
    import _remodelling_findings as findings
    import _remodelling_record

    report, assessment = (_read(folder / f) for f in (REPORT_FILE, ASSESSMENT_FILE))
    if not isinstance(report, dict) or not isinstance(assessment, dict):
        rec["error"] = "it left no assessment"
        return []
    try:
        if (report.get("base"), report.get("tip")) != (rec["base"], rec["tip"]):
            raise findings.Refused("its report is for other commits")
        assessment = {**assessment, "reviewer": reviewer}
        made = _remodelling_record.check(
            mind, Path(rec["repo"]), rec["library"], report, assessment,
            focus=rec.get("focus", ""), ref="origin/main")
        _remodelling_record.write(mind, made, save=False)
    except Exception as e:  # noqa: BLE001
        rec["error"] = f"its result was refused: {str(e)[:300] or type(e).__name__}"
        return []
    outcome, left_out = made["outcome"], made["left_out"]
    decisions = [f["decision"] for f in outcome["findings"]]
    rec.update(findings={d: decisions.count(d) for d in findings.DECISIONS},
               unassessed=len(outcome["unassessed"]), left_out=left_out,
               gaps=len(outcome["gaps"]), missing=outcome["gaps"][:NAMED + 1],
               pairs={d: [" and ".join(f["paths"]) for f in outcome["findings"]
                          if f["decision"] == d] for d in findings.DECISIONS},
               held={" and ".join(f["paths"]): f["held"] for f in outcome["findings"]
                     if f["held"]},
               lost_bugs=made["lost_bugs"],
               **{kind: [{k: b[k] for k in ("evidence", "file", "symptom")} for b in made[kind]]
                  for kind in ("bugs", "open_bugs")})
    return made["ops"]


def _record(o, slot: Path, mind: Path, rec: dict) -> None:
    """`settle` for a session of this shift, queued for the one Mind writer."""
    judge = reflection.settle if process_name(rec) == reflection.NAME else settle
    ops = judge(session_dir(slot, rec["n"]), mind, rec, f"shift {Path(slot).name}")
    try:
        for op in ops:
            o._mind_writer.queue_op(Path(slot) / o._mind_writer.LEDGER_DIR, op)
    except Exception as e:  # noqa: BLE001
        rec.pop("findings", None)
        rec["error"] = f"its result could not be queued: {str(e)[:300] or type(e).__name__}"


def poll(o, slot: Path, counters: dict, mind: Path, now: _dt.datetime, *, agents=None,
         tokens=None, run=None, why: str = "") -> list[dict]:
    """End each live review that has finished, gone or reached a cap; with
    `why`, end them all. A finished assessment is recorded however it ends."""
    ended = []
    for rec in running(counters):
        try:
            _poll_one(o, slot, counters, mind, now, rec, ended, agents, tokens, run, why)
            rec.pop("faults", None)
        except Exception as e:  # noqa: BLE001 — a review never breaks the tick
            rec["error"] = f"it could not be read: {type(e).__name__}: {e}"[:300]
            _give_up(o, slot, counters, now, rec, ended, run, why)
    if ended:
        o._sum_tokens(counters)
    o._write_counters(slot, counters)
    return ended


def _give_up(o, slot, counters, now, rec, ended, run, why) -> None:
    """End a review the watcher cannot read, at the shift's end, its time cap or
    after `STOP_TRIES` faults. Its session is still told to stop."""
    rec["faults"] = int(rec.get("faults") or 0) + 1
    try:
        capped = o._attention.over_cap(rec, now)
    except Exception:  # noqa: BLE001
        capped = ""
    if not (why or capped or rec["faults"] >= STOP_TRIES):
        return
    if rec.get("agent_id"):
        try:
            ok, error = o._stop_session(slot, rec["agent_id"], run=run)
        except Exception as e:  # noqa: BLE001
            ok, error = False, type(e).__name__
        if not ok:
            rec["stop_error"] = o._stop_failure(rec["agent_id"], error, 1)
    end = why or capped or "it could not be read"
    rec.pop("pending_end", None)
    rec.update(state="ended", end=end, ended=o._iso(now))
    usage = counters["usage"].get(f"review-{rec['n']}")
    if usage:
        usage["final"] = True
    ended.append({"name": rec["name"], "end": end, "error": rec["error"]})


def _poll_one(o, slot, counters, mind, now, rec, ended, agents, tokens, run, why) -> None:
    """`poll` for one live review."""
    key = f"review-{rec['n']}"
    alive, gone = o._attention_liveness(counters, rec, now, agents, tokens,
                                        ukey=key, kind="review")
    last = reflection.DONE if process_name(rec) == reflection.NAME else ASSESSMENT_FILE
    written = _read(session_dir(slot, rec["n"]) / last) is not None
    end = rec.get("pending_end") or why or ("finished" if written else "") or gone \
        or o._attention.over_cap(rec, now) \
        or ("" if rec.get("agent_id") else "no session ran")
    if not end:
        return
    if alive and rec.get("agent_id"):
        ok, error = o._stop_session(slot, rec["agent_id"], run=run)
        if not ok:
            rec["stop_tries"] = int(rec.get("stop_tries") or 0) + 1
            if not why and rec["stop_tries"] < STOP_TRIES:
                rec.update(state="stop_failed", pending_end=end)
                return
            rec["stop_error"] = o._stop_failure(rec["agent_id"], error, rec["stop_tries"])
    rec.pop("pending_end", None)
    rec.update(state="ended", end=end, ended=o._iso(now))
    if key in counters["usage"]:
        counters["usage"][key]["final"] = True
    _record(o, slot, mind, rec)
    ended.append({"name": rec["name"], "end": end, "error": rec.get("error", "")})


def _hold(o, counters: dict, brief: dict, now: _dt.datetime, *, review_at, live: dict,
          waiting, paused: bool, login_expired: bool, process: str = pr.PROCESS.NAME) -> str:
    """Why no review of this process may start on this tick, whichever one is next."""
    if paused:
        return "the shift was paused"
    if login_expired:
        return "the CLI login had expired"
    if waiting:
        return "other work was waiting: " + ", ".join(sorted(waiting)[:3])
    if running(counters):
        return "another review was running"
    if len(live) >= _brief.cap_of(brief, "max-workers"):
        return "every worker slot was in use"
    if review_at is None or (review_at - now).total_seconds() \
            < MINUTES * 60 + o.TICK_INTERVAL_S:
        return f"fewer than {MINUTES} minutes were left"
    if counters["sessions"] >= _brief.cap_of(brief, "max-sessions"):
        return "every session was used"
    if counters["usage_unavailable"]:
        return "the shift's token use could not be read"
    budget = _brief._nonneg_int((brief.get("token-budget") or {}).get("value", ""))
    if budget is not None and o._committed_tokens(counters) + TOKENS > budget:
        return f"fewer than {TOKENS:,} tokens were left in the shift"
    used = o.process_used(brief, counters)[process]
    cap = o.process_ceilings(brief, counters)[1][process]
    if used["sessions"] >= cap["sessions"]:
        return "its share of sessions was used"
    if cap["tokens"] is not None and used["tokens"] + TOKENS > cap["tokens"]:
        return f"its share held fewer than {TOKENS:,} tokens"
    return ""


def _no_pair(o, counters: dict, brief: dict, process: str) -> str:
    """Why a session that is worth nothing unless another follows it may not start."""
    left = min(_brief.cap_of(brief, "max-sessions") - counters["sessions"],
               o.process_ceilings(brief, counters)[1][process]["sessions"]
               - o.process_used(brief, counters)[process]["sessions"])
    return "" if left >= 2 else "its share had no room for the session that judges it"


def _claimed(o, claims, counters: dict, live: dict, library: str, now) -> str:
    """Who is working on the library, or why that cannot be told."""
    if claims and claims.get("error"):
        return "the Mind's claims could not be read"
    claim = ((claims or {}).get("repos") or {}).get(o._repo_key(library))
    holder = o._library_holder(counters, live, "", [library], now)
    by = claim[1] if claim else holder[1] if holder else ""
    return f"{library} is claimed by {by}" if by else ""


def _login_expired(o, spawner) -> bool:
    """Asked just before a launch: a shift with no task to start never asks."""
    if not getattr(spawner, "real", False):
        return False
    probe = getattr(spawner, "login_probe", None) or o._login.probe
    return probe().get("state") == "expired"


def start(o, slot: Path, counters: dict, brief: dict, mind: Path, now: _dt.datetime,
          spawner, **room) -> str:
    """Start the next named review that can run. Returns its name, or "".
    Every other review not yet tried gets its reason in `review_holds`."""
    try:
        return _start(o, slot, counters, brief, mind, now, spawner, **room)
    except Exception as e:  # noqa: BLE001 — a review never breaks the tick
        why = f"the watcher could not start it: {type(e).__name__}: {e}"[:300]
        done = counters.get("reviews") or {}
        counters["review_holds"] = {
            n: why for names in named(brief, done).values() for n in names if n not in done}
        o._write_counters(slot, counters)
        return ""


def _start(o, slot, counters, brief, mind, now, spawner, **room) -> str:
    done = counters.setdefault("reviews", {})
    left = {process: [n for n in names if n not in done]
            for process, names in named(brief, done).items()}
    if not any(left.values()):
        return ""
    holds = counters["review_holds"] = {}
    claims, started, tried = None, "", ""
    for process, names in left.items():
        if not names:
            continue
        why = _hold(o, counters, brief, now, process=process, **room)
        if not why and not hasattr(spawner, "spawn_review"):
            why = "this shift cannot start review sessions"
        if why:
            holds.update(dict.fromkeys(names, why))
            continue
        if claims is None:
            claims = (o.origin_claims(mind),)
        one, tried = _start_one(o, slot, counters, brief, mind, now, spawner, process,
                                claims[0], tried, room["live"])
        started = started or one
    o._write_counters(slot, counters)
    return started


def _start_one(o, slot, counters, brief, mind, now, spawner, process, claims, tried,
               live) -> tuple[str, str]:
    """`_start` for one process: (the review it started or "", why no other may start)."""
    done, holds, started = counters["reviews"], counters["review_holds"], ""
    ours = process == reflection.NAME
    asked = reflection.report(mind, brief, done, lambda n: session_dir(slot, n)) if ours \
        else pr.PROCESS.report(mind, brief)
    keep = ("name", "library", "repo", "topic", "stage", "cycle", "second", "looked", "day") \
        if ours \
        else ("name", "library", "base", "tip", "repo", "focus")
    for review in asked:
        name = review["name"]
        if name in done:
            continue
        # One launch a tick, whether or not it works.
        why = tried or review["reason"] \
            or _claimed(o, claims, counters, live, review["library"], now)
        if not why and review.get("stage") == reflection.LOOKER:
            why = _no_pair(o, counters, brief, process)
        if not why and _login_expired(o, spawner):
            why = tried = "the CLI login had expired"
        if why:
            holds[name] = why
            continue
        tried = "another review was running"
        rec = {**{k: review[k] for k in keep if k in review}, "process": process,
               "n": len(done) + 1, "mind": str(mind), "key": f"review:{name}", "started": o._iso(now),
               "state": "running", "session_minutes": MINUTES, "session_tokens": TOKENS}
        done[name] = rec
        counters["sessions"] += 1
        o._write_counters(slot, counters)      # spent before the launch: never twice
        try:
            if ours:
                reflection.prepare(rec, session_dir(slot, rec["n"]), mind)
            rec["agent_id"] = spawner.spawn_review(rec, slot, slot / "leases").get("agent_id")
        except Exception as e:  # noqa: BLE001 — a failed launch is that review's result
            rec.update(state="ended", end="it could not start", ended=o._iso(now),
                       error=str(e)[:300])
            if not isinstance(e, subprocess.TimeoutExpired):  # a slow one may have started
                rec["failed_launch"] = True
                counters["sessions"] -= 1
            tried = "another review could not start"
            o._write_counters(slot, counters)
            continue
        started = name
        if rec["agent_id"]:
            counters["usage"][f"review-{rec['n']}"] = {
                "kind": "review", "task": rec["key"], "process": process,
                "total": None, "reserve": TOKENS}
        # At once: a session the counters do not name is never stopped.
        o._write_counters(slot, counters)
    return started, tried


def _cost(counters: dict, rec: dict) -> str:
    used = (counters.get("usage") or {}).get(f"review-{rec['n']}") or {}
    cost = f"{used['total']:,} tokens" if used.get("total") is not None else "tokens unknown"
    try:
        began, ended = (_dt.datetime.fromisoformat(rec[k]) for k in ("started", "ended"))
    except (KeyError, TypeError, ValueError):
        return cost
    return f"{cost}, {round((ended - began).total_seconds() / 60)} min"


def _next(waiting: int, unfinished: int, bugs: int = 0) -> str:
    out = []
    if waiting:
        out.append(f"rule on {waiting} proposal{'s' if waiting > 1 else ''} "
                   "(`_remodelling_findings.py list` gives each id, `rule` records your words)")
    if bugs:
        out.append(f"file or drop {bugs} bug{'s' if bugs > 1 else ''} "
                   "(`_remodelling_bugs.py list` gives each id)")
    if unfinished:
        out.append(f"name {unfinished} review{'s' if unfinished > 1 else ''} again in a later "
                   "brief if still wanted")
    return "- next: " + ("; ".join(out) or "nothing for you to do")


def digest_lines(brief: dict, counters: dict) -> list[str]:
    """One line per named review, what it found under it, then what is left for
    the human. `process_remodelling.reviewed` reads the completed ones back from
    the batch record, so a review that found nothing is not repeated, and
    `board/_remodelling_activity.py` reads them all."""
    out, waiting, unfinished, open_bugs = [], 0, 0, 0
    names = pr.named(brief)
    for name in names:
        rec = (counters.get("reviews") or {}).get(name)
        if rec is None:
            why = (counters.get("review_holds") or {}).get(name) or "the shift never reached it"
            out.append(f"- {name} — not run: {plain(why)}")
            unfinished += 1
            continue
        cost = _cost(counters, rec)
        if "findings" not in rec:
            why = rec.get("error") or "still running"
            out.append(f"- {name} — no result: {rec.get('end') or 'running'}; "
                       f"{plain(why)} ({cost})")
            unfinished += 1
        else:
            n = rec["findings"]
            # A review that ended under earlier code has only its proposals.
            pairs = rec.get("pairs") or {"propose": rec.get("proposals") or [],
                                         "defer": [], "preserve": []}
            held = rec.get("held") or {}
            out.append(f"- {name} — {pr.COMPLETED}: {n['propose']} proposed, "
                       f"{n['defer']} deferred, {n['preserve']} preserved, "
                       f"{rec['unassessed']} leads not assessed, {rec['gaps']} gaps ({cost})")
            # A bug is listed until a person files or drops it, whoever saw it first.
            for kind, said in (("bugs", "bug"), ("open_bugs", "bug still open")):
                out += [f"  - {said} ({b['evidence']}): {plain(b['file'])}: {plain(b['symptom'])}"
                        for b in rec.get(kind) or []]
                open_bugs += len(rec.get(kind) or [])
            out += [f"  - bug not recorded: {plain(f)}: {plain(why)}"
                    for f, why in (rec.get("lost_bugs") or {}).items()]
            left_out = rec["left_out"]
            ruling = [p for p in pairs["propose"] if p not in left_out]
            waiting += len(ruling)
            out += [f"  - waiting for your ruling: {plain(p)}" for p in ruling]
            out += [f"  - deferred: {plain(p)}" + (
                f" — proposal held: {plain('; '.join(held[p]))}" if held.get(p)
                else "") for p in pairs["defer"]]
            if pairs["preserve"]:
                out.append(f"  - left alone: {_some(pairs['preserve'])}")
            if rec.get("missing"):
                out.append(f"  - missing evidence: {_some(rec['missing'])}")
            out += [f"  - not recorded: {plain(p)}: {plain(why)}" for p, why in left_out.items()]
        if rec.get("stop_error"):
            out.append(f"  - {plain(rec['stop_error'])}")
    return out + [_next(waiting, unfinished, open_bugs)] if names else []


_LINE = re.compile(r"^- (\S+ [0-9a-f]+\.\.[0-9a-f]+(?: (?:unread|recheck))?) — "
                   r"(completed|no result|not run): (.*)$", re.M)


def read_lines(text: str) -> list[dict]:
    """`digest_lines` read back: the reviews in a digest section, in order."""
    out = []
    ends = [m.start() for m in _LINE.finditer(text)][1:] + [len(text)]
    for m, end in zip(_LINE.finditer(text), ends):
        name, status, rest = m.groups()
        cost = re.search(r" \((?:([\d,]+) tokens|tokens unknown)(?:, (\d+) min)?\)$", rest)
        found = re.match(r"(\d+) proposed, (\d+) deferred, (\d+) preserved, "
                         r"(\d+) leads not assessed, (\d+) gaps", rest)
        n = [int(x) for x in found.groups()] if found and status == pr.COMPLETED else None
        out.append({
            "name": name, "status": status,
            "reason": "" if n else rest[:cost.start()] if cost else rest,
            "tokens": int(cost[1].replace(",", "")) if cost and cost[1] else None,
            "minutes": int(cost[2]) if cost and cost[2] else None,
            "findings": dict(zip(("propose", "defer", "preserve"), n)) if n else None,
            "unassessed": n[3] if n else None, "gaps": n[4] if n else None,
            "not_recorded": len(re.findall(r"^  - not recorded: ", text[m.end():end], re.M)),
        })
    return out
