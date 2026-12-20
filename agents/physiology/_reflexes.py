"""agents/physiology/_reflexes.py — Autonomic (master orchestrator)'s reflexes.

Autonomic (master orchestrator) has two halves (ORGANISM.md "Physiology:
processes and Life"): its *reflexes*, health checks that run on every watcher
tick with no LLM in them, and its *attention*, a session started only when a
reflex fires (epic physiology-life phase 5). This module holds the reflexes. In phase 4 they
**report only**: each one that fires becomes one `anomaly` event in the
slot's `events.jsonl` and one line in the digest's Reflexes section. No reflex
pauses, stops, parks, spawns, comments or changes a cap, pick, merge or close
decision.

Every reflex has its set point in `SET_POINTS`, one table. A reflex fires once
per episode: the anomaly's `since` is when the episode began, and the event
key (`anomaly:<reflex>:<subject>:<since>`) dedups the rest of it.

Two entry points:

- `tick_anomalies` — reflexes 2 to 9, called by the event deriver
  (`_events.record_tick`) inside the tick lock. It reads the tick's result,
  `counters.json`, what the record says about the shift and its own streak
  state, and only reads files in the slot: no subprocess, no network (the
  deriver is held to that by a test).
- `watcher_silence` — reflex 1. A dead watcher cannot report itself, so this
  one runs from outside: `batch watch --once` and `batch watch --stream` call
  it and show its line; nothing writes it as an event.

`replay` feeds a recorded slot's `tick.log` through `tick_anomalies`, so a
past shift can be read for what the reflexes would have said
(`pyauto-brain physiology reflexes --replay <slot>`).
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path

#: The reflexes in the order the digest lists them, each with its words.
REFLEXES = {
    "watcher-silent": "no watcher tick while the window is open",
    "idle-with-room": "no live worker while budget and time remain and candidates wait",
    "refusal-repeats": "the same refusal tick after tick",
    "worker-blocked": "a worker blocked on a prompt",
    "mind-checkout": "the Mind checkout is dirty, unreadable or cannot fetch",
    "ledger-stuck": "a Mind ledger op set aside or left pending",
    "early-close-held": "an early close with tasks still held",
    "token-burn": "a worker's token spend far past its forecast",
    "ral-breach": "a RAL job failed or stuck, a CPU array on gpu, or burn past its packet",
}

#: Each reflex's set point: the threshold it fires at.
SET_POINTS = {
    # Minutes since the last logged tick (the timer ticks every minute).
    "watcher-silent": {"minutes": 5},
    # Ticks in a row with nothing live, and the window must have at least
    # `minutes_left` to run. One tick: a worker started this tick is already live.
    "idle-with-room": {"ticks": 1, "minutes_left": 30},
    # Ticks in a row refusing the same task for the same class of reason.
    # `max-workers` is the cap doing its job while workers run: never counted.
    "refusal-repeats": {"ticks": 30},
    # Minutes a worker has been blocked; the watcher parks it at 15.
    "worker-blocked": {"minutes": 5},
    # Bad reads in a row (tracked files changed, or the read failing). How far
    # HEAD is behind origin/main is evidence only: the Mind writer pushes
    # the shift's own ledger commits to origin/main and nobody pulls
    # mid-shift, so a busy healthy shift is always behind.
    "mind-checkout": {"reads": 2},
    # Minutes a queued ledger op may wait before it is reported.
    "ledger-stuck": {"minutes": 30},
    # Fires on the closing tick whenever any task is still held.
    "early-close-held": {},
    # A worker's measured spend at `ratio` times its reservation, and at
    # least `min_tokens` (a small reservation is no forecast).
    "token-burn": {"ratio": 2.0, "min_tokens": 200_000},
    # RAL packets (phase 5): a job pending this many hours since its charge
    # is stuck; burn at `ratio` times a packet's estimate (cpu-hours, or
    # gpu-hours for a gres job) is past it. Reads only the slot's
    # `ral_jobs.json` (the watcher's filtered scheduler read) and ledger.
    "ral-breach": {"pending_hours": 12, "ratio": 1.5},
}

#: Refusal classes the repeat reflex never counts: a cap doing its job (a
#: worker slot full, the session or token budget spent) or a library held by
#: a live worker for as long as that worker runs.
_NOT_A_REPEAT = re.compile(r"^(?:max-workers \d+ reached|max-sessions \d+ reached"
                           r"|token-budget \d+"
                           # A process's own share (physiology-life p6b): a cap too.
                           r"|[a-z]+ max-sessions share \d+ reached|[a-z]+ token share \d+)"
                           r"|\bheld by \S+ while its worker runs$")
_BLOCKED_SINCE = re.compile(r"blocked since (\S+)")
LEDGER_DIR = "ledger"
TICK_LOG = "tick.log"
EVENTS_FILE = "events.jsonl"
STOP_FILE = "STOP"
LOCK_FILE = "tick.lock"
#: The watcher's own lock TTL (`_orchestrator.LOCK_TTL_S`): a lock this young
#: is a tick still running.
LOCK_TTL_S = 600
#: A subject's length in an event key.
SUBJECT_MAX = 80
DIGEST_MARKER = "digest.posted"
SUMMARY_NAMES = 6


# --- small helpers -----------------------------------------------------------------

def _iso(t: _dt.datetime) -> str:
    return t.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(value) -> _dt.datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        t = _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)


def _int(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _hhmm(iso: str) -> str:
    return iso[11:16] + "Z" if iso and len(iso) >= 16 else (iso or "?")


def _span(seconds: float) -> str:
    m = max(int(seconds // 60), 0)
    h, m = divmod(m, 60)
    return f"{h}h{m:02d}m" if h else f"{m} min"


def _names(items) -> str:
    items = list(items)
    more = len(items) - SUMMARY_NAMES
    return ", ".join(items[:SUMMARY_NAMES]) + (f" +{more} more" if more > 0 else "")


def anomaly(reflex: str, subject: str, since: str, line: str, **evidence) -> dict:
    """One fired reflex: which, about what, since when, in words, and its
    evidence bundle (the facts it read)."""
    return {"reflex": reflex, "subject": str(subject)[:SUBJECT_MAX], "since": since,
            "line": f"Reflex {reflex}: {line} Report only.",
            "evidence": {k: v for k, v in evidence.items() if v not in (None, "", [], {})}}


def key_of(a: dict) -> str:
    """The event key: one episode, one event."""
    return f"anomaly:{a['reflex']}:{a['subject']}:{a['since']}"


# --- reflexes 2 to 8: inside the tick ------------------------------------------------

def tick_anomalies(result: dict, counters: dict, info: dict, state: dict,
                   now: _dt.datetime, *, slot: Path | None = None,
                   refusal_class=lambda why: why, shift_wide=lambda cls: False) -> list[dict]:
    """The reflexes that fire on this tick. `state` is the reflexes' own
    streak memory (kept in `events.state.json` by the caller) and is updated
    in place. `slot` lets the ledger reflex read the queued op files; a
    replay passes none. `refusal_class` and `shift_wide` are the digest's
    reading of a refusal (passed in, so this module imports nothing of the
    batch conductor's)."""
    out: list[dict] = []
    action = result.get("action")
    ticked = action == "ticked"
    if ticked:
        out += _idle_with_room(result, counters, info, state, now, refusal_class)
        out += _refusal_repeats(result, state, now, refusal_class, shift_wide)
    out += _worker_blocked(result, state, now)
    out += _mind_checkout(result, counters, state, now)
    out += _ledger_stuck(result, now, slot)
    out += _early_close_held(result, now)
    out += _token_burn(counters)
    out += _ral_breach(slot)
    return out


#: Refusal classes that mean the shift's budget is spent, not that room remains.
_SPENT = re.compile(r"^(max-sessions \d+ reached|token-budget \d+"
                    # A process's own share, spent with nothing left to move to it (p6b).
                    r"|[a-z]+ max-sessions share \d+ reached|[a-z]+ token share \d+)")
#: A named task's reason that is not a candidate: it has no draft to start.
_NO_DRAFT = "no draft prompt"


def _skipped(result: dict, counters: dict) -> list[str]:
    """The candidates this tick did not start that this shift could run:
    refused this tick, still startable (a failed launch, an unread spend),
    waiting on the human's /prm of a green claim, or named in the brief and
    not started for a reason other than having no draft (a task already done
    has none), or named in the brief and kept out only by another task's
    branchless claim row (`backlog_gates["origin_branchless"]`, human ruling
    2026-12-08: it can run once that claim clears). Backlog drafts the plan
    never admits (no lane, no witness, a claim held elsewhere, an answer
    that waits for its own shift) are not candidates: counting them would
    fire on every healthy shift."""
    gates = counters.get("backlog_gates") or {}
    names = [r.get("task") or "?" for r in result.get("refused") or []]
    names += [str(t) for t in result.get("startable") or []]
    names += [Path(str(t)).stem for t in counters.get("prm_waits") or {}]
    names += [Path(str(t)).stem for t, why in (gates.get("named") or {}).items()
              if not str(why).startswith(_NO_DRAFT)]
    names += [Path(str(t)).stem for t in _origin_held(counters)]
    return list(dict.fromkeys(names))


def _origin_held(counters: dict) -> dict[str, str]:
    """{named task: the slug of the branchless claim row holding it}."""
    held = (counters.get("backlog_gates") or {}).get("origin_branchless") or {}
    return {str(t): str(s) for t, s in held.items()} if isinstance(held, dict) else {}


def _spent(result: dict, refusal_class) -> bool:
    """The shift's session or token budget is used up on this tick."""
    sessions = result.get("sessions") or {}
    used, most = _int(sessions.get("used")), _int(sessions.get("max"))
    if used is not None and most is not None and used >= most:
        return True
    return any(_SPENT.match(refusal_class(r.get("why") or ""))
               for r in result.get("refused") or [])


def _idle_with_room(result, counters, info, state, now, refusal_class) -> list[dict]:
    sp = SET_POINTS["idle-with-room"]
    run = state.setdefault("idle", {})
    review_at = _parse(info.get("review_at"))
    left = (review_at - now).total_seconds() if review_at else None
    budget = _int(info.get("token_budget")) or _int(counters.get("token_budget"))
    tokens = _int(result.get("tokens"))
    if tokens is None:
        tokens = _int(counters.get("tokens")) or 0
    skipped = _skipped(result, counters)
    paused = bool(result.get("paused") or counters.get("paused"))
    room = (budget is None or tokens < budget) and not _spent(result, refusal_class)
    # A tick result with no `live` list says nothing about the workers.
    if (paused or not isinstance(result.get("live"), list) or result["live"]
            or not skipped or left is None
            or left < sp["minutes_left"] * 60 or not room):
        state["idle"] = {}
        return []
    run["n"] = int(run.get("n") or 0) + 1
    run.setdefault("since", _iso(now))
    if run["n"] < sp["ticks"]:
        return []
    room_words = (f"{_span(left)} and {budget - tokens} of {budget} tokens left" if budget
                  else f"{_span(left)} left and no token budget set")
    held = {Path(t).stem: slug for t, slug in _origin_held(counters).items()}
    held_words = "".join(f" {t} is held by the branchless claim `{slug}`."
                         for t, slug in sorted(held.items())[:3])
    return [anomaly("idle-with-room", "shift", run["since"],
                    f"no worker live with {room_words}; "
                    f"{len(skipped)} candidate{'s' if len(skipped) != 1 else ''} not started "
                    f"({_names(skipped)}).{held_words}",
                    skipped=skipped[:20], tokens=tokens, token_budget=budget,
                    held_by=held,
                    minutes_left=int(left // 60), set_point=sp)]


def _refusal_repeats(result, state, now, refusal_class, shift_wide) -> list[dict]:
    sp = SET_POINTS["refusal-repeats"]
    old = state.get("refusals") or {}
    new: dict[str, dict] = {}
    out = []
    for r in result.get("refused") or []:
        cls = refusal_class(r.get("why") or "")
        if _NOT_A_REPEAT.search(cls):
            continue
        subject = cls if shift_wide(cls) else (r.get("task") or "?")
        k = f"{subject} | {cls}"
        if k in new:
            continue
        prev = old.get(k) or {}
        rec = {"n": int(prev.get("n") or 0) + 1, "since": prev.get("since") or _iso(now)}
        new[k] = rec
        if rec["n"] >= sp["ticks"]:
            out.append(anomaly("refusal-repeats", subject, rec["since"],
                               f"{subject} refused {rec['n']} ticks in a row since "
                               f"{_hhmm(rec['since'])}: {cls}.",
                               cls=cls, ticks=rec["n"], set_point=sp))
    state["refusals"] = new
    return out


def _worker_blocked(result, state, now) -> list[dict]:
    """A worker blocked past the set point (`result["blocked"]`, the tick's
    fact: task → the lease's `stalled_since`), or parked by the watcher for
    being blocked (a `parked` reap) when it was never reported earlier."""
    sp = SET_POINTS["worker-blocked"]
    fired = state.setdefault("blocked", {})
    out = []
    blocked = dict(result.get("blocked") or {})
    for e in result.get("reaped") or []:
        if e.get("event") == "parked" and e.get("task"):
            m = _BLOCKED_SINCE.search(str(e.get("why") or ""))
            blocked.setdefault(e["task"], m.group(1) if m else _iso(now))
    for task, since in sorted(blocked.items()):
        t = _parse(since)
        if t is None or (now - t).total_seconds() < sp["minutes"] * 60:
            continue
        if fired.get(task) == since:
            continue
        fired[task] = since
        out.append(anomaly("worker-blocked", task, since,
                           f"{task}'s worker has been blocked on a prompt for "
                           f"{_span((now - t).total_seconds())} (since {_hhmm(since)}).",
                           set_point=sp))
    return out


def _mind_checkout(result, counters, state, now) -> list[dict]:
    """The Mind checkout the watcher surveys: tracked files changed, or the
    read failing, on `reads` reads in a row (`result["mind_checkout"]`, read
    by the tick every few minutes), or its `origin/main` fetch failing."""
    sp = SET_POINTS["mind-checkout"]
    out = []
    fact = result.get("mind_checkout")
    if isinstance(fact, dict):
        dirty, behind = int(fact.get("dirty") or 0), int(fact.get("behind") or 0)
        bad = bool(fact.get("error")) or dirty > 0
        run = state.setdefault("mind", {})
        if not bad:
            state["mind"] = {}
        else:
            run["n"] = int(run.get("n") or 0) + 1
            run.setdefault("since", fact.get("at") or _iso(now))
            if run["n"] >= sp["reads"]:
                words = (f"cannot be read ({fact['error']})" if fact.get("error") else
                         f"carrying {dirty} uncommitted change{'s' if dirty != 1 else ''}"
                         f" ({behind} commits behind its origin/main)")
                out.append(anomaly("mind-checkout", "checkout", run["since"],
                                   f"the Mind checkout is {words}, {run['n']} reads in a row "
                                   f"since {_hhmm(run['since'])}.",
                                   dirty=dirty, behind=behind, error=fact.get("error"),
                                   set_point=sp))
    fetch = counters.get("origin_fetch") or {}
    if fetch.get("ok") is False:
        since = state.setdefault("fetch_since", fetch.get("at") or _iso(now))
        out.append(anomaly("mind-checkout", "fetch", since,
                           f"fetching Mind origin/main has failed since {_hhmm(since)} "
                           f"({str(fetch.get('error') or 'no reason given')[:120]}).",
                           error=fetch.get("error")))
    elif fetch.get("ok"):
        state.pop("fetch_since", None)
    return out


def _ledger_stuck(result, now, slot) -> list[dict]:
    sp = SET_POINTS["ledger-stuck"]
    out = []
    ledger = result.get("ledger") or {}
    for s in ledger.get("set_aside") or []:
        name = s.get("file") or "?"
        out.append(anomaly("ledger-stuck", name, "set-aside",
                           f"Mind ledger op {name} ({s.get('op') or '?'} "
                           f"{s.get('path') or ''}) was set aside: {s.get('why') or '?'}.",
                           op=s.get("op"), path=s.get("path"), why=s.get("why"),
                           task=s.get("task")))
    if slot is None:
        return out
    d = Path(slot) / LEDGER_DIR
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            born = _dt.datetime.fromtimestamp(f.stat().st_mtime, _dt.timezone.utc)
        except OSError:
            continue
        age = (now - born).total_seconds()
        if age < sp["minutes"] * 60:
            continue
        since = _iso(born)
        out.append(anomaly("ledger-stuck", f.name, since,
                           f"Mind ledger op {f.name} has waited {_span(age)} to be "
                           f"committed (queued {_hhmm(since)}).", set_point=sp))
    return out


def _early_close_held(result, now) -> list[dict]:
    held = result.get("early_close_holds") or []
    if not held:
        return []
    return [anomaly("early-close-held", "shift", _iso(now),
                    f"the shift is closing early with {len(held)} task"
                    f"{'s' if len(held) != 1 else ''} still held ({_names(held)}).",
                    held=list(held)[:20])]


def _token_burn(counters) -> list[dict]:
    sp = SET_POINTS["token-burn"]
    out = []
    for k, u in sorted((counters.get("usage") or {}).items()):
        if not isinstance(u, dict) or u.get("kind") != "worker":
            continue
        total, reserve = _int(u.get("total")), _int(u.get("reserve"))
        if not total or not reserve or total < sp["min_tokens"]:
            continue
        if total < sp["ratio"] * reserve:
            continue
        task = u.get("task") or k
        out.append(anomaly("token-burn", str(k), "over",
                           f"{task}'s worker has spent {total} tokens, "
                           f"{total / reserve:.1f}× its {reserve} reservation.",
                           task=task, total=total, reserve=reserve, set_point=sp))
    return out


#: sacct states that end a job badly.
_RAL_FAILED = {"FAILED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "CANCELLED", "PREEMPTED",
               "BOOT_FAIL", "DEADLINE"}
RAL_JOBS_FILE = "ral_jobs.json"
RAL_LEDGER_FILE = "ral_ledger.json"


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


#: A GPU request as a packet's ledger row records it (`_ral_packet.GRES_RE`).
_GPU_GRES = re.compile(r"^gpu(:[A-Za-z0-9_]+)?:[1-9][0-9]*$")
_TRES_GPU = re.compile(r"gres/gpu(?::[\w-]+)?=[1-9]")


def _cpu_work(row: dict, state: str, alloc: str, packet: dict) -> bool | None:
    """Whether a job on a gpu partition is CPU work. Judged on ReqTRES (what
    was asked for, set while PENDING); AllocTRES is empty until a job starts,
    so a PENDING row without ReqTRES falls back to its packet's gres, and is
    skipped when it has no packet."""
    req = str(row.get("req_tres") or "")
    if req:
        return not _TRES_GPU.search(req)
    if state == "PENDING":
        if not packet:
            return False
        return not _GPU_GRES.match(str(packet.get("gres") or "").strip())
    return not _TRES_GPU.search(alloc)


def _ral_breach(slot) -> list[dict]:
    """The RAL reflex, report only and never attended: the detector behind
    the "RAL breach" push class. Reads `ral_jobs.json` and `ral_ledger.json`
    in the slot, nothing else. Fires for a job that failed, one pending past
    the set point since its packet was charged, a CPU array (no gres) on a
    partition naming gpu, and burn past a packet's estimate or the
    allowance."""
    if slot is None:
        return []
    jobs = _read_json(Path(slot) / RAL_JOBS_FILE)
    rows = [j for j in jobs.get("jobs") or [] if isinstance(j, dict)]
    if not rows:
        return []
    sp = SET_POINTS["ral-breach"]
    ledger = _read_json(Path(slot) / RAL_LEDGER_FILE)
    charged = [c for c in ledger.get("charged") or [] if isinstance(c, dict)]
    by_job = {str(j).split("_")[0]: c for c in charged for j in c.get("jobs") or []}
    read_at = _parse(jobs.get("read_at"))
    out = []
    burn: dict[str, dict] = {}
    for j in rows:
        job = str(j.get("job") or "?")
        base = job.split("_")[0]
        packet = by_job.get(base) or {}
        state = str(j.get("state") or "").upper()
        part = str(j.get("partition") or "")
        tres = str(j.get("tres") or "")
        if state in _RAL_FAILED:
            out.append(anomaly("ral-breach", f"failed:{job}", state,
                               f"RAL job {job} ({packet.get('packet') or 'no packet'}) "
                               f"ended {state}.", job=job, packet=packet.get("packet"),
                               partition=part))
        charged_at = _parse(packet.get("at"))
        if state == "PENDING" and charged_at and read_at \
                and (read_at - charged_at).total_seconds() >= sp["pending_hours"] * 3600:
            out.append(anomaly("ral-breach", f"stuck:{job}", "pending",
                               f"RAL job {job} has been pending since {_hhmm(packet['at'])} "
                               f"({_span((read_at - charged_at).total_seconds())}).",
                               job=job, packet=packet.get("packet"), set_point=sp))
        if "gpu" in part and _cpu_work(j, state, tres, packet):
            out.append(anomaly("ral-breach", f"cpu-on-gpu:{job}", "cpu-on-gpu",
                               f"RAL job {job} is CPU work (no gres) on partition `{part}`: "
                               "CPU arrays never go on gpu, ral,gpu or gpu,ral.",
                               job=job, packet=packet.get("packet"), partition=part,
                               tres=tres))
        if packet:
            b = burn.setdefault(packet["packet"], {"cpu": 0.0, "gpu": 0.0, "row": packet})
            hours = float(j.get("hours") or 0)
            b["cpu"] += hours * float(j.get("cpus") or 0)
            b["gpu"] += hours * float(j.get("gpus") or 0)
    total = {"cpu": 0.0, "gpu": 0.0}
    for pid, b in sorted(burn.items()):
        total["cpu"] += b["cpu"]
        total["gpu"] += b["gpu"]
        # A gres packet is judged on gpu-hours, a CPU packet on cpu-hours.
        kind, field = ("gpu", "gpu_hours") if b["row"].get("gres") else ("cpu", "cpu_hours")
        est = float(b["row"].get(field) or 0)
        if b[kind] > est and b[kind] >= sp["ratio"] * est:
            out.append(anomaly("ral-breach", f"burn:{pid}:{kind}", "over",
                               f"RAL packet {pid} has burned {b[kind]:.1f} {kind}-hours "
                               f"against an estimate of {est:g}.", packet=pid,
                               used=round(b[kind], 2), estimate=est, set_point=sp))
    allow = ledger.get("allowance") if isinstance(ledger.get("allowance"), dict) else {}
    for kind in ("cpu", "gpu"):
        cap = allow.get(f"{kind}-hours")
        if isinstance(cap, (int, float)) and total[kind] > cap:
            out.append(anomaly("ral-breach", f"allowance:{kind}", "over",
                               f"RAL burn of {total[kind]:.1f} {kind}-hours is past the "
                               f"shift's allowance of {cap:g}.", used=round(total[kind], 2),
                               allowance=cap))
    return out


# --- reflex 1: from outside the watcher ----------------------------------------------

def _last_at(path: Path) -> _dt.datetime | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    for raw in reversed(data.splitlines()[-20:]):
        try:
            t = _parse(json.loads(raw).get("at"))
        except (ValueError, AttributeError):
            continue
        if t is not None:
            return t
    return None


def _lock_fresh(slot: Path, now: _dt.datetime) -> bool:
    """A `tick.lock` younger than the watcher's lock TTL: a tick is running."""
    try:
        at = _parse(json.loads((Path(slot) / LOCK_FILE).read_text(encoding="utf-8")).get("at"))
    except (OSError, ValueError, AttributeError):
        return False
    return at is not None and (now - at).total_seconds() < LOCK_TTL_S


def last_tick(slot: Path) -> _dt.datetime | None:
    """When the watcher last showed it was alive: the later of `tick.log`'s
    last line and `events.jsonl`'s last event (only a tick writes either)."""
    times = [t for t in (_last_at(Path(slot) / TICK_LOG), _last_at(Path(slot) / EVENTS_FILE))
             if t is not None]
    return max(times) if times else None


def watcher_silence(slot: Path, now: _dt.datetime, review_at: _dt.datetime | None,
                    start: _dt.datetime | None = None) -> dict | None:
    """Reflex 1: no tick logged for the set point while the window is open.
    None when the window is not open (before `start`, after `review_at`), the
    digest is posted, or a tick came recently. Reads only."""
    sp = SET_POINTS["watcher-silent"]
    if review_at is None or now >= review_at or (start is not None and now < start):
        return None
    if (Path(slot) / DIGEST_MARKER).exists() or (Path(slot) / STOP_FILE).exists():
        return None   # the digest is out, or /stop: no tick is due
    if _lock_fresh(slot, now):
        return None   # a tick is running now (its `at` is its start)
    # The first open tick writes `tick.log`; a slot without one has never
    # been ticked by a watcher this check can judge.
    if not (Path(slot) / TICK_LOG).exists():
        return None
    ref = last_tick(slot)
    if ref is None:
        return None
    gap = (now - ref).total_seconds()
    if gap < sp["minutes"] * 60:
        return None
    since = _iso(ref)
    return anomaly("watcher-silent", "watcher", since,
                   f"no watcher tick for {_span(gap)} (last at {_hhmm(since)}; "
                   f"set point {sp['minutes']} min) while the window is open.",
                   set_point=sp)


# --- replay ------------------------------------------------------------------------

def recorded_holds(counters: dict, tick: dict) -> list[str]:
    """The holds a recorded closing tick had that could be stuck, from the
    shift's final counters (the watcher's `early_close_holds`, for slots
    recorded before it; it mirrors the watcher's `_stuck_holds`: change
    both): a park whose question never reached the human's inbox, an answered
    park waiting to restart, and the tick's refusals. A park waiting on a
    question in the inbox, a task the human shelved and an answer deferred to
    its own shift are the human's and do not count. An approximation: the
    counters are the shift's last."""
    outcomes = counters.get("outcomes") or {}
    asked = {q.get("task") for q in counters.get("inbox") or [] if isinstance(q, dict)}
    unfiled = {u.get("task") for u in counters.get("inbox_unfiled") or [] if isinstance(u, dict)}

    def open_question(o) -> bool:   # the watcher's `_open_question`
        return isinstance(o, dict) and bool(o.get("questions")) and "obsolete" not in o \
            and not o.get("merged")

    parks = {t for t in counters.get("parked") or []
             if not open_question(outcomes.get(t)) and t not in asked}
    parks |= {t for t in unfiled if open_question(outcomes.get(t)) and t not in asked}
    parks |= set(counters.get("inshift_pending") or {})
    parks -= set(counters.get("pending_redispatch") or [])
    parks |= {r.get("task") for r in tick.get("refused") or []
              if isinstance(r, dict) and r.get("task")}
    return sorted(parks)


def replay(slot: Path, *, review_at: str = "", token_budget=None,
           refusal_class=lambda why: why, shift_wide=lambda cls: False) -> list[tuple[str, dict]]:
    """What the tick reflexes would have said on a recorded slot: its
    `tick.log` lines in order through `tick_anomalies`, against its final
    `counters.json`, deduplicated by key as the event file would. The
    counters are the shift's last, not each tick's: a figure that grew
    (tokens) reads at its final value. Ends with what the final counters
    alone show (a worker's blocked time, its token spend). Reads only."""
    slot = Path(slot)
    try:
        counters = json.loads((slot / "counters.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        counters = {}
    info = {"review_at": review_at or counters.get("review_at") or "",
            "token_budget": token_budget if token_budget is not None
            else counters.get("token_budget")}
    try:
        lines = (slot / TICK_LOG).read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    state: dict = {}
    seen: set[str] = set()
    out: list[tuple[str, dict]] = []
    for raw in lines:
        try:
            tick = json.loads(raw)
        except ValueError:
            continue
        now = _parse(tick.get("at"))
        if now is None or not isinstance(tick, dict):
            continue
        if tick.get("closed_early") and "early_close_holds" not in tick:
            # A slot recorded before the tick named its holds: read them from
            # the final counters, as the closing tick would have.
            tick = {**tick, "early_close_holds": recorded_holds(counters, tick)}
        for a in tick_anomalies(tick, counters, info, state, now,
                                refusal_class=refusal_class, shift_wide=shift_wide):
            if key_of(a) not in seen:
                seen.add(key_of(a))
                out.append((_iso(now), a))
    sp = SET_POINTS["worker-blocked"]
    workers = counters.get("workers") or []
    for rec in workers.values() if isinstance(workers, dict) else workers:
        if not isinstance(rec, dict):
            continue
        stalled = float(rec.get("stalled_s") or 0)
        task = rec.get("task") or rec.get("key") or "?"
        if stalled >= sp["minutes"] * 60 and not any(
                a["reflex"] == "worker-blocked" and a["subject"] == task for _, a in out):
            at = rec.get("blocked_seen") or "final counters"
            out.append((at, anomaly("worker-blocked", task, "final",
                                    f"{task}'s worker was blocked on a prompt for "
                                    f"{_span(stalled)} in all (final counters).",
                                    set_point=sp)))
    return out
