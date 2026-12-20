"""The watcher's side of RAL packets (autonomous-orchestrators phase 5).

Three deterministic acts, each bounded; the decisions stay in sessions and
with the human (AUTONOMY.md "The tick rule"):

- `snapshot_allowance` — the shift brief's own `ral-allowance:`, written
  once into the packet ledger; every submit charges against it.
- `cmd_go` — the human's `/go <packet>` comment, read in the tick's one
  comments read, is recorded on the packet (`go-received`) with the digest
  it released, also kept in `counters["packet_go"]`. Nothing else. `/go` is
  human-only: it is never in `_attention.ALLOWED_COMMANDS`.
- `packet_sessions` — for each released packet, the tick starts ONE submit
  session (`ral_submit_template.md`), as it starts a close-out. The session
  runs `bin/ral_packet.py submit`, which checks the digest, charges the
  shared allowance first and submits only through the producer's `hpc/sync
  act submit`. A session that ends without submitting is reaped like a
  close-out: relaunched up to `SESSION_TRIES` in all, then the packet is
  `failed`; one that ends mid-submit fails the packet at once (jobs may have
  started, so it is never retried). A dry shift's `FakeSpawner` runs the
  same command with the fake runner.
- `ral_jobs_read` — at most once every 15 minutes, and only while a packet
  is `submitted` (or `failed` with job ids), ONE read-only `sacct` over the
  RAL ssh host, filtered to those packets' job ids, written to
  `<slot>/ral_jobs.json` for the RAL reflex. Never a hold, cancel or
  resubmit. Off under `PYAUTO_RAL_PROBE=off` (the test suite) and in a dry
  shift unless a reader is injected.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

_PHYS = str(Path(__file__).resolve().parents[2] / "physiology")
if _PHYS not in sys.path:
    sys.path.append(_PHYS)
import _ral  # noqa: E402 — the RAL host and the probe switch
import _ral_packet  # noqa: E402 — the one packet module
import _steer_commands  # noqa: E402 — the submit-session marker

SUBMIT_TEMPLATE = Path(__file__).with_name("ral_submit_template.md")
RAL_PACKET_CLI = Path(__file__).resolve().parents[3] / "bin" / "ral_packet.py"
#: The scheduler read's cadence, and the most tries a packet's session gets.
READ_EVERY_S = 900
SESSION_TRIES = 3
#: ReqTRES last: AllocTRES is empty while a job is PENDING, so the GPU
#: request is judged on ReqTRES (a row of the older six fields still parses).
SACCT_FORMAT = "JobID,State,Partition,AllocTRES,Elapsed,AllocCPUS,ReqTRES"
#: The env marker only a packet's submit session carries: its packet id.
SUBMIT_SESSION_ENV = _steer_commands.SUBMIT_SESSION_ENV
_JOB_ID = re.compile(r"^\d+$")


def _iso(t: _dt.datetime) -> str:
    return t.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- /go ---------------------------------------------------------------------------------

def cmd_go(slot: Path, counters: dict, arg: str, who: str, at: str, ctx: dict) -> str:
    """Record the human's `/go <packet>` and the digest it released; the tick
    starts its submit session."""
    ok, ack = _ral_packet.record_go(slot, arg, who, at)
    if ok:
        rec = _ral_packet.read_packet(slot, arg) or {}
        counters.setdefault("packet_go", {})[arg] = {
            "by": who, "at": at, "digest": str((rec.get("go") or {}).get("digest") or "")}
    return ack


def snapshot_allowance(slot: Path, brief: dict, now: _dt.datetime) -> bool:
    """The shift brief's `ral-allowance:` into the packet ledger, once."""
    return _ral_packet.snapshot_allowance(slot, _ral_packet.allowance_of(brief),
                                          "the shift brief", at=_iso(now))


def waiting(slot: Path) -> list[str]:
    """The packets that hold an early close: parked for the human's /go, or
    released and not yet submitted."""
    hold = (_ral_packet.AWAITING_GO, _ral_packet.GO_RECEIVED, _ral_packet.SUBMITTING)
    return [p["id"] for p in _ral_packet.packets(slot) if p.get("status") in hold]


# --- the submit session ------------------------------------------------------------------

def report_path(slot: Path, packet_id: str) -> Path:
    return Path(slot) / _ral_packet.PACKETS_DIR / f"{packet_id}.submit.json"


def submit_prompt(packet_id: str, slot: Path, brief_path: Path) -> str:
    return SUBMIT_TEMPLATE.read_text(encoding="utf-8").format(
        packet=packet_id, slot=slot, brief_path=brief_path, cli=RAL_PACKET_CLI,
        report=report_path(slot, packet_id))


def fake_submit(packet_id: str, slot: Path, env: dict | None = None) -> dict:
    """A dry shift's submit session: the same CLI, with the fake runner
    (`PYAUTO_ORCHESTRATOR_FAKE` set), run to completion here."""
    env = dict(os.environ if env is None else env)
    env.setdefault(_ral_packet.FAKE_ENV, "1")
    env[SUBMIT_SESSION_ENV] = packet_id
    res = subprocess.run([sys.executable, str(RAL_PACKET_CLI), "--slot", str(slot), "submit",
                          packet_id], capture_output=True, text=True, timeout=120, env=env,
                         stdin=subprocess.DEVNULL)
    report = {"packet": packet_id, "exit": res.returncode,
              "output": ((res.stdout or "") + (res.stderr or "")).strip()[-600:]}
    report_path(slot, packet_id).write_text(json.dumps(report), encoding="utf-8")
    return {"pid": 0, "agent_id": None, "exit": res.returncode}


def packet_sessions(slot: Path, counters: dict, spawner, now: _dt.datetime, *,
                    paused: bool = False, ended=None) -> list[dict]:
    """Start one submit session per released packet, once (a failed launch
    is retried on later ticks, `SESSION_TRIES` in all). Held while paused,
    like every new session. A started session that has ended (`ended(rec)`
    True, or its `.submit.json` written) with its packet still released is
    relaunched within the same tries; past them, or when it ended mid-submit,
    the packet is `failed`. Returns what started this tick."""
    started = []
    sessions = counters.setdefault("packet_sessions", {})
    for p in _ral_packet.packets(slot):
        pid, status = p["id"], p.get("status")
        if status not in (_ral_packet.GO_RECEIVED, _ral_packet.SUBMITTING):
            continue
        rec = sessions.get(pid) or {}
        tries = int(rec.get("tries") or 0)
        if rec.get("state") == "started":
            gone = True if report_path(slot, pid).exists() else (
                ended(rec) if ended is not None else None)
            if gone is not True:
                continue   # running, or liveness unknown this tick: no decision
            if status == _ral_packet.SUBMITTING:
                why = ("its submit session ended mid-submit; jobs may have started — read "
                       "the campaign's actions.log (never retried)")
                _ral_packet.fail_packet(slot, pid, why, (_ral_packet.SUBMITTING,))
                sessions[pid] = {**rec, "state": "ended", "why": why, "at": _iso(now)}
                continue
            rec = {**rec, "state": "ended", "why": "ended without submitting"}
            sessions[pid] = rec
        if status != _ral_packet.GO_RECEIVED:
            continue   # mid-submit by a session this watcher did not start
        if tries >= SESSION_TRIES:
            why = f"no submit session submitted it in {tries} tries"
            _ral_packet.fail_packet(slot, pid, why, (_ral_packet.GO_RECEIVED,))
            sessions[pid] = {**rec, "state": "gave-up", "why": why, "at": _iso(now)}
            continue
        if paused:
            sessions[pid] = {**rec, "state": "held", "why": "paused"}
            continue
        spawn = getattr(spawner, "spawn_packet", None)
        if spawn is None:
            sessions[pid] = {**rec, "state": "no-route",
                             "why": "this spawner starts no submit session"}
            continue
        report_path(slot, pid).unlink(missing_ok=True)   # this try's report only
        try:
            got = spawn(pid, Path(slot))
        except Exception as e:  # noqa: BLE001 — a failed launch is retried
            sessions[pid] = {**rec, "state": "failed", "tries": tries + 1,
                             "why": str(e)[:300], "at": _iso(now)}
            continue
        sessions[pid] = {"state": "started", "at": _iso(now), "tries": tries + 1,
                         "agent_id": got.get("agent_id"), "pid": got.get("pid")}
        started.append({"packet": pid, **sessions[pid]})
    return started


# --- the filtered scheduler read ---------------------------------------------------------

def _hours(elapsed: str) -> float:
    """sacct `Elapsed` ([D-]HH:MM:SS, or MM:SS) in hours; 0 when unreadable."""
    m = re.fullmatch(r"(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)", (elapsed or "").strip())
    if not m:
        return 0.0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 24 + h + mi / 60 + s / 3600


def parse_sacct(text: str) -> list[dict]:
    """`sacct -n -P -X --format=SACCT_FORMAT` rows as records."""
    out = []
    for line in (text or "").splitlines():
        cells = line.strip().split("|")
        if len(cells) < 6 or not cells[0]:
            continue
        job, state, partition, tres, elapsed, cpus = cells[:6]
        req = cells[6] if len(cells) > 6 else ""
        gpus = re.search(r"gres/gpu(?::[\w-]+)?=(\d+)", tres or "")
        out.append({"job": job, "state": state.split()[0] if state else "",
                    "partition": partition, "tres": tres, "req_tres": req,
                    "elapsed": elapsed,
                    "hours": round(_hours(elapsed), 4),
                    "cpus": int(cpus) if cpus.isdigit() else 0,
                    "gpus": int(gpus.group(1)) if gpus else 0})
    return out


def ral_jobs_read(slot: Path, counters: dict, now: _dt.datetime, mind, run=None,
                  persist=None) -> dict | None:
    """The one filtered, read-only scheduler read, at most every 15 minutes
    while a packet is `submitted` (or `failed` with job ids). Writes
    `<slot>/ral_jobs.json`; None when it did not run. `persist` saves the
    counters once the window is claimed, before the ssh, so a tick that dies
    mid-read still spends its window."""
    if os.environ.get(_ral.PROBE_ENV, "").strip().lower() in ("off", "0", "no"):
        return None
    if run is None and os.environ.get(_ral_packet.FAKE_ENV):
        return None
    jobs = sorted({str(j) for p in _ral_packet.packets(slot)
                   if p.get("status") in (_ral_packet.SUBMITTED, _ral_packet.FAILED)
                   for j in p.get("jobs") or []
                   if _JOB_ID.match(str(j))})
    if not jobs:
        return None
    last = counters.get("ral_jobs_read_at")
    if last:
        try:
            t = _dt.datetime.fromisoformat(last.replace("Z", "+00:00"))
            if (now - t).total_seconds() < READ_EVERY_S:
                return None
        except ValueError:
            pass
    counters["ral_jobs_read_at"] = _iso(now)   # claimed before the call: one per window
    if persist is not None:
        persist()
    host = _ral.host_of(mind)
    out = {"read_at": _iso(now), "host": host, "job_ids": jobs, "jobs": [], "error": ""}
    if not host:
        out["error"] = "no RAL ssh host named"
    else:
        argv = ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={_ral.CONNECT_TIMEOUT_S}",
                host, "sacct", "-n", "-P", "-X", "-j", ",".join(jobs),
                f"--format={SACCT_FORMAT}"]
        env, _sock = _ral.worker_env()
        try:
            res = (run or subprocess.run)(argv, capture_output=True, text=True,
                                          timeout=_ral.TIMEOUT_S, stdin=subprocess.DEVNULL,
                                          env=env)
            if res.returncode != 0:
                out["error"] = ((res.stderr or res.stdout or "").strip()
                                or f"exit {res.returncode}")[-200:]
            else:
                out["jobs"] = parse_sacct(res.stdout)
        except (OSError, subprocess.SubprocessError) as e:
            out["error"] = f"sacct did not run: {e}"[:200]
    _ral_packet._atomic_write(Path(slot) / _ral_packet.JOBS_FILE, out)
    return out
