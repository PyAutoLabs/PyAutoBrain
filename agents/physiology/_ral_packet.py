"""agents/physiology/_ral_packet.py — the one RAL packet module (phase 5).

Every process that needs RAL (Adaptation now, Metabolism later; ruling 4)
goes through this module and its CLI, `bin/ral_packet.py`. A packet is one
`hpc/sync act submit` of one campaign stage, waiting for the human's go:

1. **park** — a worker writes the packet into the shift's slot
   (`<slot>/packets/<id>.json`, status `awaiting-compute-go`) and posts the
   text `park` returns on the shift issue. Pilot and full run are separate
   packets, each with its own go (ruling 1).
2. **go** — the human's `/go <id>` comment. The watcher's tick only records
   it (`record_go`: status `go-received`) and starts the submit session; it
   decides nothing.
3. **submit** — that session runs `submit`: it charges the packet to the
   shift's allowance FIRST (`charge`, refusing over-allowance packets before
   anything runs), then runs `<producer>/hpc/sync act submit <campaign.yaml>
   [--stage S] [--indices I]` and records the job ids (status `submitted`).
4. **finish** — the result comes back (`finish`): status `finished`, the
   result becomes the originating task's `Witness:`, its Mind step row moves
   from `awaiting-ral-witness` to its ship step (through the shift's ledger
   ops, never a direct Mind commit), and an Adaptation packet resumes its
   campaign through `process_adaptation.resume_packet`.

The allowance ledger (`<slot>/ral_ledger.json`) is shared by every process
of the shift and counted under one exclusive `fcntl` lock with an atomic
replace (the `_merge_slots._locked` pattern): two processes racing from
separate OS processes cannot together exceed the brief's `ral-allowance:`
(`packets`, `cpu-hours`, `gpu-hours`). An unreadable ledger refuses (fail
closed). Refusals are kept in the ledger for the digest.

Nothing here holds, cancels or resubmits a job, and nothing runs `sbatch`:
the only scheduler act is the producer's own `act submit`, which logs every
action to its campaign's `actions.log`. Under `PYAUTO_ORCHESTRATOR_FAKE` the
runner is `fake_runner`, which only appends that log line in the slot.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import fcntl
import json
import os
import re
import sys
import tempfile
from pathlib import Path

PACKETS_DIR = "packets"
LEDGER_FILE = "ral_ledger.json"
LOCK_FILE = "ral_ledger.lock"
#: The watcher's filtered scheduler read writes this; the RAL reflex reads it.
JOBS_FILE = "ral_jobs.json"
#: Where the fake runner keeps its `actions.log` lines (fake mode only).
FAKE_HPC_DIR = "fake_hpc"

AWAITING_GO = "awaiting-compute-go"
GO_RECEIVED = "go-received"
SUBMITTED = "submitted"
FINISHED = "finished"
REFUSED = "refused"
FAILED = "failed"
#: Claimed by a submit session, under the lock, before `act submit` runs.
SUBMITTING = "submitting"
STATUSES = (AWAITING_GO, GO_RECEIVED, SUBMITTING, SUBMITTED, FINISHED, REFUSED, FAILED)
#: The Mind step-row status a submitted packet's task waits in.
AWAITING_WITNESS = "awaiting-ral-witness"
#: The status a finished packet's task moves to unless the packet names one.
SHIP_STEP = "ready-to-ship"
KINDS = ("pilot", "full")
ORIGINS = ("adaptation", "metabolism", "conductor")
FAKE_ENV = "PYAUTO_ORCHESTRATOR_FAKE"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
_JOB_RE = re.compile(r"Submitted batch job (\d+)")
_SAFE_ARG = re.compile(r"^[A-Za-z0-9_./,:%\[\]-]+$")
#: The allowance keys, as the brief writes them.
ALLOWANCE_KEYS = ("packets", "cpu-hours", "gpu-hours")


class RalPacketError(RuntimeError):
    """A packet, or the ledger, cannot be read or written: the caller refuses."""


def _iso(t: _dt.datetime | None = None) -> str:
    t = t or _dt.datetime.now(_dt.timezone.utc)
    return t.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def kebab(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:80] or "packet"


def _num(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def cpu_on_gpu(partition: str, resources: dict | None) -> bool:
    """CPU work (no `gres`) on a partition list that names `gpu` (`gpu`,
    `ral,gpu`, `gpu,ral`): the 2026-09-30 rule refuses it."""
    parts = [p.strip() for p in str(partition or "").split(",") if p.strip()]
    gres = str((resources or {}).get("gres") or "").strip()
    return not gres and any("gpu" in p for p in parts)


# --- the slot's files ------------------------------------------------------------------

def _atomic_write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            if isinstance(data, str):
                fh.write(data)
            else:
                json.dump(data, fh, indent=1, sort_keys=True)
                fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _empty() -> dict:
    return {"charged": [], "refused": [], "sent": 0}


def _read_ledger(slot: Path) -> dict:
    path = Path(slot) / LEDGER_FILE
    if not path.exists():
        return _empty()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RalPacketError(f"unreadable {path}: {e}") from e
    if not isinstance(data, dict):
        raise RalPacketError(f"unreadable {path}: not a JSON object")
    out = _empty()
    out.update(data)
    return out


@contextlib.contextmanager
def _locked(slot: Path):
    """The ledger under the exclusive lock; a changed dict is written back
    atomically on exit. Every packet status change happens under it too, so
    a `/go`, a submit and a finish never interleave."""
    slot = Path(slot)
    if not slot.is_dir():
        raise RalPacketError(f"no shift slot directory at {slot}")
    with open(slot / LOCK_FILE, "a+", encoding="utf-8") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            data = _read_ledger(slot)
            before = json.dumps(data, sort_keys=True)
            yield data
            if json.dumps(data, sort_keys=True) != before:
                _atomic_write(slot / LEDGER_FILE, data)
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def packet_path(slot: Path, packet_id: str) -> Path:
    return Path(slot) / PACKETS_DIR / f"{packet_id}.json"


def read_packet(slot: Path, packet_id: str) -> dict | None:
    """The packet, or None when there is no such packet (or a bad id)."""
    if not _ID_RE.match(str(packet_id or "")):
        return None
    try:
        rec = json.loads(packet_path(slot, packet_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def packets(slot: Path) -> list[dict]:
    """Every packet of the slot, oldest first."""
    d = Path(slot) / PACKETS_DIR
    out = []
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        rec = read_packet(slot, f.stem)
        if rec:
            out.append(rec)
    return sorted(out, key=lambda p: (p.get("parked_at", ""), p.get("id", "")))


def _set_status(rec: dict, status: str, at: str, by: str = "", **extra) -> None:
    rec["status"] = status
    rec.setdefault("history", []).append({"status": status, "at": at, **({"by": by} if by else {})})
    rec.update(extra)


# --- the allowance -----------------------------------------------------------------------

def allowance_of(brief: dict | None) -> dict | None:
    """The brief's `ral-allowance:` as numbers ({packets, cpu-hours, gpu-hours,
    partitions}); None when the brief grants no `ral` lane or no allowance.
    `gpu-hours` absent is 0."""
    if not brief:
        return None
    _batch_on_path()
    import _brief  # noqa: E402
    if "ral" not in _brief.lanes_of(brief) or "ral-allowance" not in brief:
        return None
    allow = _brief._keyed(brief["ral-allowance"]["children"])
    out = {}
    for key in ALLOWANCE_KEYS:
        raw = allow.get(key, {}).get("value", "0" if key == "gpu-hours" else "")
        n = _brief._nonneg_int(raw)
        if n is None:
            return None
        out[key] = n
    out["partitions"] = [p.strip() for p in re.split(r"[,\s]+", allow.get(
        "partition", {}).get("value", "")) if p.strip()]
    return out


def allowance_from_file(brief_path: Path) -> dict | None:
    _batch_on_path()
    import _brief  # noqa: E402
    try:
        brief = _brief.parse(Path(brief_path).read_text(encoding="utf-8"))["brief"]
    except Exception:  # noqa: BLE001 — an unreadable brief grants nothing
        return None
    return allowance_of(brief)


def used(ledger: dict) -> dict:
    """What the ledger has charged: packets, cpu-hours, gpu-hours."""
    rows = ledger.get("charged") or []
    return {"packets": len(rows),
            "cpu-hours": sum(float(r.get("cpu_hours") or 0) for r in rows),
            "gpu-hours": sum(float(r.get("gpu_hours") or 0) for r in rows)}


def _over(rec: dict, allowance: dict | None, ledger: dict) -> str:
    """Why charging `rec` would break the allowance, or ""."""
    if allowance is None:
        return "the brief grants no `ral` lane with a `ral-allowance:`"
    if cpu_on_gpu(rec.get("partition", ""), rec.get("resources")):
        return f"CPU work on partition `{rec.get('partition')}` (never gpu, ral,gpu or gpu,ral)"
    gpu = bool(str((rec.get("resources") or {}).get("gres") or "").strip())
    parts = [p.strip() for p in str(rec.get("partition", "")).split(",") if p.strip()]
    if not gpu and allowance["partitions"] and not set(parts) <= set(allowance["partitions"]):
        return (f"partition `{rec.get('partition')}` is not the allowance's "
                f"`{','.join(allowance['partitions'])}`")
    u = used(ledger)
    if u["packets"] + 1 > allowance["packets"]:
        return f"packets {u['packets']} of {allowance['packets']} already charged"
    for key, field in (("cpu-hours", "cpu_hours"), ("gpu-hours", "gpu_hours")):
        want = float(rec.get(field) or 0)
        if want and u[key] + want > allowance[key]:
            return (f"{key} {u[key]:g} charged + {want:g} estimated > {allowance[key]} "
                    "allowed")
    return ""


def charge(slot: Path, rec: dict, allowance: dict | None, *, at: str = "",
           ledger: dict | None = None) -> dict:
    """Charge one packet to the shift's allowance, or refuse it, BEFORE any
    submit. {ok, why, already}. A packet already charged is not charged
    twice. Pass `ledger` when the caller already holds the lock."""
    at = at or _iso()

    def judge(data: dict) -> dict:
        if any(r.get("packet") == rec["id"] for r in data["charged"]):
            return {"ok": True, "why": "already charged", "already": True}
        if allowance is not None:   # the totals the RAL reflex compares burn with
            data["allowance"] = {k: allowance[k] for k in ALLOWANCE_KEYS}
        why = _over(rec, allowance, data)
        if why:
            data["refused"].append({"packet": rec["id"], "origin": rec.get("origin", ""),
                                    "why": why, "at": at})
            return {"ok": False, "why": why, "already": False}
        data["charged"].append({"packet": rec["id"], "origin": rec.get("origin", ""),
                                "kind": rec.get("kind", ""), "partition": rec.get("partition", ""),
                                "gres": str((rec.get("resources") or {}).get("gres") or ""),
                                "cpu_hours": float(rec.get("cpu_hours") or 0),
                                "gpu_hours": float(rec.get("gpu_hours") or 0), "at": at,
                                "jobs": []})
        return {"ok": True, "why": "", "already": False}

    if ledger is not None:
        return judge(ledger)
    with _locked(slot) as data:
        return judge(data)


def summary(slot: Path) -> dict:
    """The ledger and packets as the digest reads them (no lock: a read)."""
    try:
        ledger = _read_ledger(slot)
    except RalPacketError as e:
        return {"error": str(e), "parked": [], "refused": [], "sent": 0, "used": {}}
    return {"error": "", "used": used(ledger), "sent": int(ledger.get("sent") or 0),
            "refused": list(ledger.get("refused") or []),
            "parked": [p for p in packets(slot) if p.get("status") in (AWAITING_GO, GO_RECEIVED)],
            "submitted": [p for p in packets(slot) if p.get("status") == SUBMITTED]}


# --- park -------------------------------------------------------------------------------

def validate(rec: dict) -> list[str]:
    """Problems with a packet record; empty when it may be parked."""
    errs = []
    if not _ID_RE.match(str(rec.get("id") or "")):
        errs.append("id: lower-case letters, digits and dashes, at most 80")
    if rec.get("kind") not in KINDS:
        errs.append(f"kind: one of {', '.join(KINDS)} (pilot and full are separate packets)")
    if rec.get("origin") not in ORIGINS:
        errs.append(f"origin: one of {', '.join(ORIGINS)}")
    for key in ("task", "producer", "commit", "campaign", "partition", "rule"):
        if not str(rec.get(key) or "").strip():
            errs.append(f"{key}: missing")
    for key in ("stage", "indices", "producer", "campaign", "partition"):
        v = str(rec.get(key) or "")
        if v and not _SAFE_ARG.match(v):
            errs.append(f"{key}: `{v}` is not a plain argument")
    for key in ("cpu_hours", "gpu_hours"):
        if _num(rec.get(key, 0)) is None:
            errs.append(f"{key}: not a number >= 0")
    res = rec.get("resources")
    if not isinstance(res, dict):
        errs.append("resources: not a mapping")
    elif cpu_on_gpu(rec.get("partition", ""), res):
        errs.append(f"partition: CPU work (no gres) on `{rec.get('partition')}` — CPU arrays "
                    "never go on gpu, ral,gpu or gpu,ral; use ral")
    elif str(res.get("gres") or "").strip() and "gpu" not in str(rec.get("partition", "")):
        errs.append("partition: a gres (GPU) packet must name the gpu partition")
    return errs


def submit_argv(rec: dict, sync: str = "hpc/sync") -> list[str]:
    """The one scheduler act a packet makes: the producer's `act submit`."""
    argv = [sync, "act", "submit", rec["campaign"]]
    if rec.get("stage"):
        argv += ["--stage", str(rec["stage"])]
    if rec.get("indices"):
        argv += ["--indices", str(rec["indices"])]
    return argv


def post_text(rec: dict, allowance: dict | None = None, ledger: dict | None = None) -> str:
    """The shift-issue comment a parked packet is posted as. Its first line is
    never a steering command."""
    res = rec.get("resources") or {}
    res_txt = ", ".join(f"{k} {v}" for k, v in sorted(res.items()) if v not in (None, "")) or "—"
    left = ""
    if allowance is not None and ledger is not None:
        u = used(ledger)
        left = (f" (allowance left: {allowance['packets'] - u['packets']} packets, "
                f"{allowance['cpu-hours'] - u['cpu-hours']:g} cpu-hours, "
                f"{allowance['gpu-hours'] - u['gpu-hours']:g} gpu-hours)")
    return "\n".join([
        f"**RAL packet `{rec['id']}`** — {rec['kind']} for {rec['origin']} `{rec['task']}`, "
        f"{AWAITING_GO}",
        f"- submit: `{' '.join(submit_argv(rec))}` in `{rec['producer']}` at `{rec['commit']}`",
        f"- partition: `{rec['partition']}`; resources: {res_txt}",
        f"- estimate: {float(rec.get('cpu_hours') or 0):g} cpu-hours, "
        f"{float(rec.get('gpu_hours') or 0):g} gpu-hours{left}",
        f"- pass/fail: {rec['rule']}",
        "",
        f"Release it with a comment whose first line is `/go {rec['id']}`. Nothing is "
        "submitted without it, and the submit goes only through `hpc/sync act submit`.",
    ]) + "\n"


def park(slot: Path, *, origin: str, task: str, producer: str, commit: str, campaign: str,
         partition: str, rule: str, kind: str = "pilot", stage: str = "", indices: str = "",
         resources: dict | None = None, cpu_hours: float = 0, gpu_hours: float = 0,
         row: str = "", prompt: str = "", ship_step: str = SHIP_STEP, brief: str = "",
         packet_id: str = "", at: str = "") -> tuple[dict, str]:
    """Write one packet `awaiting-compute-go` into the slot and return it with
    the text to post on the shift issue. Raises RalPacketError on a packet
    that fails `validate` (a CPU array on gpu among them) or an id in use."""
    at = at or _iso()
    pid = packet_id or kebab(f"{task}-{kind}")
    rec = {"id": pid, "origin": origin, "task": task, "producer": producer, "commit": commit,
           "campaign": campaign, "stage": stage, "indices": indices, "partition": partition,
           "resources": dict(resources or {}), "cpu_hours": _num(cpu_hours),
           "gpu_hours": _num(gpu_hours), "rule": rule, "kind": kind, "row": row,
           "prompt": prompt, "ship_step": ship_step or SHIP_STEP, "brief": str(brief or ""),
           "status": AWAITING_GO, "parked_at": at, "jobs": [], "result": "",
           "history": [{"status": AWAITING_GO, "at": at}]}
    errs = validate(rec)
    if errs:
        raise RalPacketError("packet refused: " + "; ".join(errs))
    path = packet_path(slot, pid)
    with _locked(slot) as ledger:
        if path.exists():
            raise RalPacketError(f"packet {pid} already exists in {Path(slot).name}")
        _atomic_write(path, rec)
        allowance = allowance_from_file(Path(brief)) if brief else None
        text = post_text(rec, allowance, ledger)
    _atomic_write(path.with_suffix(".md"), text)
    return rec, text


# --- go (the tick) ---------------------------------------------------------------------

def record_go(slot: Path, packet_id: str, who: str, at: str) -> tuple[bool, str]:
    """The tick's record of the human's `/go <packet>`: (released, ack). It
    only records — the submit session the tick then starts does the rest."""
    if not _ID_RE.match(str(packet_id or "")):
        return False, "ignored: /go needs a packet id"
    try:
        with _locked(slot):
            rec = read_packet(slot, packet_id)
            if rec is None:
                return False, f"ignored: no packet `{packet_id}` in this shift"
            if rec.get("status") != AWAITING_GO:
                return False, (f"ignored: packet `{packet_id}` is {rec.get('status')}, not "
                               f"{AWAITING_GO} — nothing to release")
            _set_status(rec, GO_RECEIVED, at, who, go={"by": who, "at": at})
            _atomic_write(packet_path(slot, packet_id), rec)
    except RalPacketError as e:
        return False, f"refused: /go could not be recorded ({str(e)[:200]})"
    return True, (f"go recorded for packet `{packet_id}`: its submit session starts now "
                  "(charged to the allowance first; `hpc/sync act submit` only)")


def released(slot: Path) -> list[str]:
    """The packets the human released that no session has submitted yet."""
    return [p["id"] for p in packets(slot) if p.get("status") == GO_RECEIVED]


# --- submit (a session) ------------------------------------------------------------------

def fake_runner(slot: Path):
    """A runner for `PYAUTO_ORCHESTRATOR_FAKE`: it appends one `actions.log`
    line (AUTONOMY.md "Scheduler actions" format) under
    `<slot>/fake_hpc/campaign/<name>/` and prints a made-up job id. It
    reaches nothing."""
    def run(argv: list[str], cwd: Path | None = None):
        name = Path(argv[3]).stem if len(argv) > 3 else "campaign"
        log = Path(slot) / FAKE_HPC_DIR / "campaign" / name / "actions.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        n = sum(1 for _ in log.open()) if log.exists() else 0
        with log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"utc": _iso(), "user": "fake", "campaign": name,
                                 "action": argv[2], "args": argv[3:], "exit": 0}) + "\n")
        return 0, f"Submitted batch job {9_000_000 + n}\n"
    return run


def real_runner(argv: list[str], cwd: Path | None = None):
    import subprocess
    res = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=600,
                         stdin=subprocess.DEVNULL)
    return res.returncode, (res.stdout or "") + (res.stderr or "")


def producer_root(producer: str) -> Path | None:
    """The producer repo's checkout (`agents/_repo_paths.py`), or None."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        from _pyauto_root import pyauto_root  # noqa: E402
        from _repo_paths import repo_path  # noqa: E402
        return repo_path(pyauto_root(), producer)
    except Exception:  # noqa: BLE001 — unresolvable: the submit refuses
        return None


def submit(slot: Path, packet_id: str, *, runner=None, root: Path | None = None,
           allowance: dict | None = None, at: str = "") -> dict:
    """Submit one released packet: charge first (refuse over-allowance before
    anything runs), then the producer's `act submit`, then record job ids and
    the `awaiting-ral-witness` step-row move. {ok, why, jobs, argv}."""
    at = at or _iso()
    slot = Path(slot)
    out = {"ok": False, "why": "", "jobs": [], "argv": [], "packet": packet_id}
    with _locked(slot) as ledger:
        rec = read_packet(slot, packet_id)
        if rec is None:
            out["why"] = f"no packet `{packet_id}` in {slot.name}"
            return out
        if rec.get("status") != GO_RECEIVED:
            out["why"] = (f"packet `{packet_id}` is {rec.get('status')} — only a packet the "
                          "human released with /go is submitted")
            return out
        if allowance is None:
            allowance = allowance_from_file(Path(rec["brief"])) if rec.get("brief") else None
        verdict = charge(slot, rec, allowance, at=at, ledger=ledger)
        if not verdict["ok"]:
            _set_status(rec, REFUSED, at, refusal=verdict["why"])
            _atomic_write(packet_path(slot, packet_id), rec)
            out["why"] = f"refused before any submit: {verdict['why']}"
            return out
        # Claimed under the lock: a second session finds it no longer released.
        _set_status(rec, SUBMITTING, at)
        _atomic_write(packet_path(slot, packet_id), rec)
    fake = bool(os.environ.get(FAKE_ENV))
    if runner is None:
        runner = fake_runner(slot) if fake else real_runner
    cwd = root if root is not None else (None if fake else producer_root(rec["producer"]))
    if runner is real_runner and cwd is None:
        code, text = 2, f"no checkout of {rec['producer']} found"
    else:
        sync = str(Path(cwd) / "hpc" / "sync") if cwd is not None and not fake else "hpc/sync"
        out["argv"] = submit_argv(rec, sync)
        try:
            code, text = runner(out["argv"], cwd)
        except Exception as e:  # noqa: BLE001 — a runner crash is a failed submit
            code, text = 1, f"{type(e).__name__}: {e}"
    jobs = _JOB_RE.findall(text or "")
    with _locked(slot) as ledger:
        rec = read_packet(slot, packet_id) or rec
        if code != 0:
            # Kept charged: what was attempted counts (fail closed).
            _set_status(rec, FAILED, _iso(), error=(text or "").strip()[-300:])
            _atomic_write(packet_path(slot, packet_id), rec)
            out["why"] = f"act submit exited {code}: {(text or '').strip()[-200:]}"
            return out
        _set_status(rec, SUBMITTED, _iso(), jobs=jobs)
        _atomic_write(packet_path(slot, packet_id), rec)
        for row in ledger["charged"]:
            if row.get("packet") == packet_id:
                row["jobs"] = jobs
        ledger["sent"] = int(ledger.get("sent") or 0) + 1
    _queue_row_move(slot, rec, AWAITING_GO, AWAITING_WITNESS)
    out.update(ok=True, jobs=jobs)
    return out


# --- finish ------------------------------------------------------------------------------

def _queue_row_move(slot: Path, rec: dict, old: str, new: str, extra: str = "") -> None:
    """Queue the step row's status move as one ledger `edit` op (the shift's
    one Mind writer commits it). The status line is followed by the packet
    line, so the text is unique per packet."""
    if not rec.get("row"):
        return
    _batch_on_path()
    import _mind_writer as mw  # noqa: E402
    mw.queue_op(Path(slot) / mw.LEDGER_DIR, {
        "op": "edit", "path": "active.md", "task": rec["task"],
        "old": f"- status: {old}\n- packet: {rec['id']}\n",
        "new": f"- status: {new}\n- packet: {rec['id']}\n{extra}"})


def finish(slot: Path, packet_id: str, result: str, *, mind: Path | None = None, gh=None,
           body_dir: Path | None = None, dry_run: bool = False) -> dict:
    """A submitted packet's result comes back: status `finished`, the result
    queued as the task's `Witness:` and its step row moved from
    `awaiting-ral-witness` to its ship step (ledger ops). An Adaptation packet
    then resumes its campaign (`process_adaptation.resume_packet`, the no-PR
    path). {ok, why, resume}."""
    out = {"ok": False, "why": "", "packet": packet_id, "resume": None}
    result = " ".join(str(result or "").split())
    if not result:
        out["why"] = "finish needs the result (one line: what the run showed against its rule)"
        return out
    with _locked(slot):
        rec = read_packet(slot, packet_id)
        if rec is None:
            out["why"] = f"no packet `{packet_id}` in {Path(slot).name}"
            return out
        if rec.get("status") != SUBMITTED:
            out["why"] = f"packet `{packet_id}` is {rec.get('status')}, not {SUBMITTED}"
            return out
        _set_status(rec, FINISHED, _iso(), result=result)
        _atomic_write(packet_path(slot, packet_id), rec)
    _batch_on_path()
    import _mind_writer as mw  # noqa: E402
    if rec.get("prompt"):
        mw.queue_op(Path(slot) / mw.LEDGER_DIR, {
            "op": "set-header", "path": rec["prompt"], "task": rec["task"],
            "key": "Witness", "value": f"{result} (RAL packet {packet_id})"})
    _queue_row_move(slot, rec, AWAITING_WITNESS, rec.get("ship_step") or SHIP_STEP)
    out["ok"] = True
    if rec.get("origin") == "adaptation" and mind is not None:
        import process_adaptation as pa  # noqa: E402 — this directory is on sys.path
        out["resume"] = pa.resume_packet(rec["task"], Path(mind), rec, gh=gh,
                                         body_dir=body_dir, dry_run=dry_run)
    return out


def _batch_on_path() -> None:
    """The batch conductor (`_brief`, `_mind_writer`) and the sizing faculty
    `_brief` imports, appended so a caller's own path keeps precedence."""
    agents = Path(__file__).resolve().parents[1]
    for d in (agents / "conductors" / "batch", agents / "faculties" / "sizing", agents):
        if str(d) not in sys.path:
            sys.path.append(str(d))
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.append(here)


# --- the digest --------------------------------------------------------------------------

def digest_lines(slot: Path) -> list[str]:
    """The digest's RAL packet lines: parked packets (awaiting /go),
    refusals, packets sent and submitted packets. Nothing for a slot with
    no packets and no ledger."""
    slot = Path(slot)
    if not (slot / PACKETS_DIR).is_dir() and not (slot / LEDGER_FILE).exists():
        return []
    s = summary(slot)
    out = ["", "### RAL packets"]
    if s["error"]:
        return out + [f"- ledger unreadable: {s['error'][:200]} — every submit refuses"]
    for p in s["parked"]:
        word = (f"awaiting your `/go {p['id']}`" if p["status"] == AWAITING_GO
                else "go received, submit session started")
        out.append(f"- `{p['id']}` ({p.get('kind')}, {p.get('origin')} `{p.get('task')}`): "
                   + word)
    for p in s.get("submitted") or []:
        out.append(f"- `{p['id']}`: submitted, jobs {', '.join(p.get('jobs') or []) or '?'} — "
                   f"{AWAITING_WITNESS}")
    for r in s["refused"]:
        out.append(f"- `{r.get('packet')}` refused before any submit: {r.get('why')}")
    u = s["used"]
    out.append(f"- packets-sent: {s['sent']}; charged {u.get('packets', 0)} packets, "
               f"{u.get('cpu-hours', 0):g} cpu-hours, {u.get('gpu-hours', 0):g} gpu-hours")
    return out
