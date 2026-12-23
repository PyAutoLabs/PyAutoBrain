"""A shift's Remodelling (architecture orchestrator) reviews.

A brief opts in by naming reviews in a `remodelling:` block. The watcher starts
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
from pathlib import Path

import _brief  # puts the physiology directory on the path
import process_remodelling as pr

MINUTES = 45
#: One review's token cap, and what its block's share must still hold for it to
#: start. The first shift-sized review used about 334,000.
TOKENS = 500_000
STOP_TRIES = 3
FILE_MAX = 8 * 1024 * 1024
LIVE = ("running", "stop_failed")
REPORT_FILE, ASSESSMENT_FILE = "report.json", "assessment.json"


def session_dir(slot: Path, n: int) -> Path:
    return Path(slot) / "reviews" / str(int(n))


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


def _record(o, slot: Path, mind: Path, rec: dict) -> None:
    """Check the session's files and queue its findings. Any fault is the
    review's own result, never the tick's."""
    import _remodelling_findings as findings

    folder = session_dir(slot, rec["n"])
    report, assessment = (_read(folder / f) for f in (REPORT_FILE, ASSESSMENT_FILE))
    if not isinstance(report, dict) or not isinstance(assessment, dict):
        rec["error"] = "it left no assessment"
        return
    try:
        if (report.get("base"), report.get("tip")) != (rec["base"], rec["tip"]):
            raise findings.Refused("its report is for other commits")
        assessment = {**assessment, "reviewer": f"shift {Path(slot).name}"}
        rows = findings.load(mind, "origin/main")
        new, left_out = findings.updates(
            Path(rec["repo"]), rec["library"], report, assessment, rows)
        outcome = findings.judge(Path(rec["repo"]), report, assessment)
        findings.apply("".join(json.dumps(r) + "\n" for r in rows.values()), new)
        for row in new:
            o._mind_writer.queue_op(Path(slot) / o._mind_writer.LEDGER_DIR, findings.op(row))
    except Exception as e:  # noqa: BLE001
        rec["error"] = f"its result was refused: {str(e)[:300] or type(e).__name__}"
        return
    decisions = [f["decision"] for f in outcome["findings"]]
    rec.update(findings={d: decisions.count(d) for d in findings.DECISIONS},
               unassessed=len(outcome["unassessed"]), left_out=left_out,
               gaps=len(outcome["gaps"]),
               proposals=[" and ".join(f["paths"]) for f in outcome["findings"]
                          if f["decision"] == "propose"])


def poll(o, slot: Path, counters: dict, mind: Path, now: _dt.datetime, *, agents=None,
         tokens=None, run=None, why: str = "") -> list[dict]:
    """End each live review that has finished, gone or reached a cap; with
    `why`, end them all. A finished assessment is recorded however it ends."""
    ended = []
    for rec in running(counters):
        key = f"review-{rec['n']}"
        alive, gone = o._attention_liveness(counters, rec, now, agents, tokens,
                                            ukey=key, kind="review")
        written = _read(session_dir(slot, rec["n"]) / ASSESSMENT_FILE) is not None
        end = rec.get("pending_end") or why or ("finished" if written else "") or gone \
            or o._attention.over_cap(rec, now) \
            or ("" if rec.get("agent_id") else "no session ran")
        if not end:
            continue
        if alive and rec.get("agent_id"):
            ok, error = o._stop_session(slot, rec["agent_id"], run=run)
            if not ok:
                rec["stop_tries"] = int(rec.get("stop_tries") or 0) + 1
                if not why and rec["stop_tries"] < STOP_TRIES:
                    rec.update(state="stop_failed", pending_end=end)
                    continue
                rec["stop_error"] = o._stop_failure(rec["agent_id"], error, rec["stop_tries"])
        rec.pop("pending_end", None)
        rec.update(state="ended", end=end, ended=o._iso(now))
        if key in counters["usage"]:
            counters["usage"][key]["final"] = True
        _record(o, slot, mind, rec)
        ended.append({"name": rec["name"], "end": end, "error": rec.get("error", "")})
    if ended:
        o._sum_tokens(counters)
    o._write_counters(slot, counters)
    return ended


def _hold(o, counters: dict, brief: dict, now: _dt.datetime, *, review_at, live: int,
          waiting, paused: bool, login_expired: bool) -> str:
    """Why no review may start on this tick, whichever one is next."""
    if paused:
        return "the shift was paused"
    if login_expired:
        return "the CLI login had expired"
    if waiting:
        return "other work was waiting: " + ", ".join(sorted(waiting)[:3])
    if running(counters):
        return "another review was running"
    if live >= _brief.cap_of(brief, "max-workers"):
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
    used = o.process_used(brief, counters)[pr.PROCESS.NAME]
    cap = o.process_ceilings(brief, counters)[1][pr.PROCESS.NAME]
    if used["sessions"] >= cap["sessions"]:
        return "its share of sessions was used"
    if cap["tokens"] is not None and used["tokens"] + TOKENS > cap["tokens"]:
        return f"its share held fewer than {TOKENS:,} tokens"
    return ""


def _claimed(o, claims, counters: dict, library: str, now) -> str:
    """Who is working on the library, or why that cannot be told."""
    if claims and claims.get("error"):
        return "the Mind's claims could not be read"
    claim = ((claims or {}).get("repos") or {}).get(o._repo_key(library))
    holder = o._library_holder(counters, {}, "", [library], now)
    by = claim[1] if claim else holder[1] if holder else ""
    return f"{library} is claimed by {by}" if by else ""


def start(o, slot: Path, counters: dict, brief: dict, mind: Path, now: _dt.datetime,
          spawner, **room) -> str:
    """Start the next named review that can run. Returns its name, or "".
    Every other review not yet tried gets its reason in `review_holds`."""
    done = counters.setdefault("reviews", {})
    left = [name for name in pr.named(brief) if name not in done]
    if not left:
        return ""
    holds = counters["review_holds"] = {}
    why = _hold(o, counters, brief, now, **room)
    if not why and not hasattr(spawner, "spawn_review"):
        why = "this shift cannot start review sessions"
    if why:
        holds.update(dict.fromkeys(left, why))
        o._write_counters(slot, counters)
        return ""
    claims, started = o.origin_claims(mind), ""
    for review in pr.PROCESS.admits(pr.PROCESS.report(mind, brief), brief)[0]:
        name = review["name"]
        if name in done:
            continue
        if started:
            holds[name] = "another review was running"
            continue
        why = _claimed(o, claims, counters, review["library"], now)
        if why:
            holds[name] = why
            continue
        rec = {**{k: review[k] for k in ("name", "library", "base", "tip", "repo")},
               "n": len(done) + 1, "key": f"review:{name}", "started": o._iso(now),
               "state": "running", "session_minutes": MINUTES, "session_tokens": TOKENS}
        done[name] = rec
        counters["sessions"] += 1
        o._write_counters(slot, counters)      # spent before the launch: never twice
        try:
            rec["agent_id"] = spawner.spawn_review(rec, slot, slot / "leases").get("agent_id")
        except Exception as e:  # noqa: BLE001 — a failed launch is that review's result
            rec.update(state="ended", end="it could not start", ended=o._iso(now),
                       error=str(e)[:300])
            continue
        started = name
        if rec["agent_id"]:
            counters["usage"][f"review-{rec['n']}"] = {
                "kind": "review", "task": rec["key"], "process": pr.PROCESS.NAME,
                "total": None, "reserve": TOKENS}
    for review in pr.PROCESS.report(mind, brief) if len(done) + len(holds) < len(
            pr.named(brief)) else ():
        if review["name"] not in done and review["name"] not in holds:
            holds[review["name"]] = review["reason"]
    o._write_counters(slot, counters)
    return started


def digest_lines(brief: dict, counters: dict) -> list[str]:
    """One line per named review: what it found, or why there is no result.
    `process_remodelling.reviewed` reads the completed ones back from the batch
    record, so a review that found nothing is not repeated."""
    out = []
    for name in pr.named(brief):
        rec = (counters.get("reviews") or {}).get(name)
        if rec is None:
            why = (counters.get("review_holds") or {}).get(name) or "the shift never reached it"
            out.append(f"- {name} — not run: {why}")
            continue
        used = (counters.get("usage") or {}).get(f"review-{rec['n']}") or {}
        cost = f"{used['total']:,} tokens" if used.get("total") is not None \
            else "tokens unknown"
        if "findings" not in rec:
            why = rec.get("error") or "still running"
            out.append(f"- {name} — no result: {rec.get('end') or 'running'}; {why} ({cost})")
        else:
            n = rec["findings"]
            out.append(f"- {name} — {pr.COMPLETED}: {n['propose']} proposed, "
                       f"{n['defer']} deferred, {n['preserve']} preserved, "
                       f"{rec['unassessed']} leads not assessed, {rec['gaps']} gaps ({cost})")
            out += [f"  - waiting for your ruling: {p}" for p in rec["proposals"]]
            out += [f"  - not recorded: {p}: {why}" for p, why in rec["left_out"].items()]
        if rec.get("stop_error"):
            out.append(f"  - {rec['stop_error']}")
    return out
