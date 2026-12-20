"""agents/physiology/_ral_packet.py — the one RAL packet module (phase 5).

Every process that needs RAL (Adaptation now, Metabolism later; ruling 4)
goes through this module and its CLI, `bin/ral_packet.py`. A packet is one
`hpc/sync act submit` of one campaign stage, waiting for the human's go:

1. **park** — a worker writes the packet into the shift's slot
   (`<slot>/packets/<id>.json`, status `awaiting-compute-go`) and posts the
   text `park` returns on the shift issue. One packet is one `--stage` of
   the campaign YAML, so pilot and full run are always separate packets,
   each with its own go (ruling 1). Park reads that stage from the YAML in
   the producer checkout (whose HEAD must be the packet's `commit`) and
   refuses a packet whose partition or resources disagree with it. It
   stores a sha256 `digest` over the YAML bytes and the packet's submit
   fields, in the packet and in the ledger, and the post shows its first 8
   hex characters.
2. **go** — the human's `/go <id>` comment. The watcher's tick only records
   it (`record_go`: status `go-received`, with the digest released) and
   starts the submit session; it decides nothing.
3. **submit** — that session runs `submit`: it recomputes the digest and
   checks the producer HEAD (refusing a packet or YAML edited after park, or
   a moved checkout), charges the packet to the allowance the watcher
   snapshotted from the shift's own brief FIRST (`charge`, refusing
   over-allowance packets before anything runs), then runs
   `<producer>/hpc/sync act submit <campaign.yaml> --stage S [--indices I]`
   and records the job ids (status `submitted`; `failed`, with whatever job
   ids it printed, on a non-zero exit or no job id).
4. **finish** — the result comes back (`finish`), once the latest scheduler
   read shows every job COMPLETED (or with `--force`, recorded): status
   `finished`, the result becomes the originating task's `Witness:`, its
   Mind step row moves from `awaiting-ral-witness` to its ship step (through
   the shift's ledger ops, never a direct Mind commit), and an Adaptation
   packet resumes its campaign through `process_adaptation.resume_packet`.
   A finished Adaptation packet may be finished again: that only redoes the
   resume.

The allowance ledger (`<slot>/ral_ledger.json`) is shared by every process
of the shift and counted under one exclusive `fcntl` lock with an atomic
replace (the `_merge_slots._locked` pattern): two processes racing from
separate OS processes cannot together exceed the brief's `ral-allowance:`
(`packets`, `cpu-hours`, `gpu-hours`). The allowance is the watcher's
snapshot of the shift's own brief (`snapshot_allowance`), never a path a
packet names. An unreadable ledger refuses (fail closed). Refusals are kept
in the ledger for the digest.

Nothing here holds, cancels or resubmits a job, and nothing runs `sbatch`:
the only scheduler act is the producer's own `act submit`, which logs every
action to its campaign's `actions.log`. Under `PYAUTO_ORCHESTRATOR_FAKE` the
runner is `fake_runner`, which only appends that log line in the slot.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import fcntl
import hashlib
import json
import os
import re
import subprocess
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
#: A GPU request: `gpu:N` or `gpu:<type>:N`, N at least 1. `none`, `gpu:0`
#: and anything else is no GPU, so a gpu partition refuses it.
GRES_RE = re.compile(r"^gpu(:[A-Za-z0-9_]+)?:[1-9][0-9]*$")
#: The campaign YAML's per-stage resources (the producer's `act submit` schema).
RESOURCE_KEYS = ("cpus", "mem", "time", "array", "throttle", "gres")
#: The packet fields the digest covers, beside the YAML's bytes: what is
#: submitted, where, and what it is charged.
SUBMIT_FIELDS = ("id", "origin", "task", "kind", "producer", "commit", "campaign", "stage",
                 "indices", "partition", "script", "resources", "cpu_hours", "gpu_hours")
#: How many hex characters of the digest the post and the `/go` ack show.
SHORT = 8
#: The watcher's counters file (`_orchestrator.COUNTERS_FILE`).
COUNTERS_FILE = "counters.json"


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


def gpu_gres(resources: dict | None) -> bool:
    """Whether `resources` asks for at least one GPU (`GRES_RE`)."""
    return bool(GRES_RE.match(str((resources or {}).get("gres") or "").strip()))


def _parts(partition) -> list[str]:
    return [p.strip() for p in str(partition or "").split(",") if p.strip()]


def cpu_on_gpu(partition: str, resources: dict | None, script: str | None = None) -> bool:
    """CPU work on a partition list that names `gpu` (`gpu`, `ral,gpu`,
    `gpu,ral`): the 2026-09-30 rule refuses it. CPU work is anything without
    a valid GPU `gres` (`gres: none` and `gres: gpu:0` included) and, when
    the stage's `script` is known, a script outside `batch_gpu/`."""
    if not any("gpu" in p for p in _parts(partition)):
        return False
    if not gpu_gres(resources):
        return True
    return script is not None and not re.match(r"^(hpc/)?batch_gpu/", str(script))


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
        # A malformed file (no id, or not its own id) is not a packet.
        if rec and rec.get("id") == f.stem:
            out.append(rec)
    return sorted(out, key=lambda p: (str(p.get("parked_at") or ""), p["id"]))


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


def used(ledger: dict) -> dict:
    """What the ledger has charged: packets, cpu-hours, gpu-hours."""
    rows = ledger.get("charged") or []
    return {"packets": len(rows),
            "cpu-hours": sum(float(r.get("cpu_hours") or 0) for r in rows),
            "gpu-hours": sum(float(r.get("gpu_hours") or 0) for r in rows)}


def snapshot_allowance(slot: Path, allowance: dict | None, source: str, *,
                       at: str = "") -> bool:
    """The watcher's snapshot of the shift's own brief's `ral-allowance:`
    into the ledger, once (the first snapshot stands for the whole shift).
    `submit` charges against it and nothing else. True when written now."""
    with _locked(slot) as data:
        if "allowance_from" in data:
            return False
        data["allowance"] = ({k: allowance[k] for k in (*ALLOWANCE_KEYS, "partitions")}
                             if allowance is not None else None)
        data["allowance_from"] = str(source or "the shift brief")
        data["allowance_at"] = at or _iso()
        return True


def _over(rec: dict, allowance: dict | None, ledger: dict) -> str:
    """Why charging `rec` would break the allowance, or ""."""
    if allowance is None:
        return "the brief grants no `ral` lane with a `ral-allowance:`"
    res = rec.get("resources")
    if cpu_on_gpu(rec.get("partition", ""), res, str(rec.get("script") or "")):
        return (f"CPU work on partition `{rec.get('partition')}` (never gpu, ral,gpu or "
                "gpu,ral; a GPU packet needs a gres gpu[:type]:N and a batch_gpu/ script)")
    gpu = gpu_gres(res)
    if gpu and not allowance.get("gpu-hours"):
        return "a GPU packet, and the allowance grants 0 gpu-hours"
    parts = _parts(rec.get("partition", ""))
    if not parts or (allowance["partitions"] and not set(parts) <= set(allowance["partitions"])):
        return (f"partition `{rec.get('partition')}` is not the allowance's "
                f"`{','.join(allowance['partitions'])}`")
    field = "gpu_hours" if gpu else "cpu_hours"
    if not (_num(rec.get(field)) or 0) > 0:
        return f"{field}: a {'GPU' if gpu else 'CPU'} packet needs an estimate above 0"
    u = used(ledger)
    if u["packets"] + 1 > allowance["packets"]:
        return f"packets {u['packets']} of {allowance['packets']} already charged"
    for key, fld in (("cpu-hours", "cpu_hours"), ("gpu-hours", "gpu_hours")):
        want = _num(rec.get(fld)) or 0
        if u[key] + want > allowance[key]:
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
        why = _over(rec, allowance, data)
        if why:
            _refusal(data, rec, why, at)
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


def _refusal(ledger: dict, rec: dict, why: str, at: str) -> None:
    ledger["refused"].append({"packet": rec.get("id"), "origin": rec.get("origin", ""),
                              "why": why, "at": at})


def summary(slot: Path) -> dict:
    """The ledger and packets as the digest reads them (no lock: a read)."""
    try:
        ledger = _read_ledger(slot)
    except RalPacketError as e:
        return {"error": str(e), "parked": [], "refused": [], "sent": 0, "used": {},
                "submitted": [], "failed": [], "submitting": []}
    every = packets(slot)
    return {"error": "", "used": used(ledger), "sent": int(ledger.get("sent") or 0),
            "refused": list(ledger.get("refused") or []),
            "parked": [p for p in every if p.get("status") in (AWAITING_GO, GO_RECEIVED)],
            "submitting": [p for p in every if p.get("status") == SUBMITTING],
            "submitted": [p for p in every if p.get("status") == SUBMITTED],
            "failed": [p for p in every if p.get("status") == FAILED]}


# --- park -------------------------------------------------------------------------------

def validate(rec: dict) -> list[str]:
    """Problems with a packet record; empty when it may be parked. A record
    with a `script` (read from the campaign YAML) is held to it too."""
    errs = []
    if not _ID_RE.match(str(rec.get("id") or "")):
        errs.append("id: lower-case letters, digits and dashes, at most 80")
    if rec.get("kind") not in KINDS:
        errs.append(f"kind: one of {', '.join(KINDS)} (pilot and full are separate packets)")
    if rec.get("origin") not in ORIGINS:
        errs.append(f"origin: one of {', '.join(ORIGINS)}")
    for key in ("task", "producer", "commit", "campaign", "stage", "partition", "rule"):
        if not str(rec.get(key) or "").strip():
            errs.append(f"{key}: missing" + (" (one --stage per packet: pilot and full run "
                                              "are separate packets)" if key == "stage" else ""))
    for key in ("stage", "indices", "producer", "campaign", "partition", "commit"):
        v = str(rec.get(key) or "")
        if v and not _SAFE_ARG.match(v):
            errs.append(f"{key}: `{v}` is not a plain argument")
    camp = str(rec.get("campaign") or "")
    if camp.startswith("/") or ".." in Path(camp).parts:
        errs.append(f"campaign: `{camp}` must be a path inside the producer checkout")
    for key in ("cpu_hours", "gpu_hours"):
        if _num(rec.get(key, 0)) is None:
            errs.append(f"{key}: not a number >= 0")
    res = rec.get("resources")
    if not isinstance(res, dict):
        errs.append("resources: not a mapping")
        return errs
    gres = str(res.get("gres") or "").strip()
    script = rec.get("script")
    if cpu_on_gpu(rec.get("partition", ""), res, script):
        errs.append(f"partition: CPU work on `{rec.get('partition')}` — CPU arrays never go "
                    "on gpu, ral,gpu or gpu,ral; use ral (a GPU packet needs a gres "
                    "gpu[:type]:N, N >= 1, and a batch_gpu/ script)")
    elif gres and not gpu_gres(res):
        errs.append(f"resources: gres `{gres}` is not gpu[:type]:N with N >= 1")
    elif gres and "gpu" not in _parts(rec.get("partition", "")):
        errs.append("partition: a gres (GPU) packet must name the gpu partition")
    field = "gpu_hours" if gpu_gres(res) else "cpu_hours"
    if not (_num(rec.get(field)) or 0) > 0:
        errs.append(f"{field}: a {'GPU' if field == 'gpu_hours' else 'CPU'} packet needs an "
                    "estimate above 0")
    return errs


def _norm(resources: dict | None) -> dict:
    """Resources as strings, unset ones dropped: how the YAML and the packet
    are compared."""
    return {k: str(v).strip() for k, v in (resources or {}).items()
            if v is not None and str(v).strip() != ""}


def read_stage(root: Path, campaign: str, stage: str) -> tuple[dict, bytes]:
    """The campaign YAML's `stage` ({script, partition, resources}) and the
    file's bytes, read from the producer checkout. Raises RalPacketError."""
    path = Path(root) / campaign
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise RalPacketError(f"no campaign YAML {campaign} in {root}: {e.strerror}") from e
    try:
        import yaml  # noqa: E402
        doc = yaml.safe_load(raw.decode("utf-8"))
    except Exception as e:  # noqa: BLE001 — an unreadable YAML refuses
        raise RalPacketError(f"campaign YAML {campaign} is not readable YAML: {e}") from e
    stages = doc.get("stages") if isinstance(doc, dict) else None
    spec = stages.get(stage) if isinstance(stages, dict) else None
    if not isinstance(spec, dict):
        raise RalPacketError(f"campaign YAML {campaign} has no stage `{stage}`")
    res = spec.get("resources") or {}
    return ({"script": str(spec.get("script") or ""),
             "partition": str(spec.get("partition") or ""),
             "resources": res if isinstance(res, dict) else {}}, raw)


def disagreement(rec: dict, spec: dict) -> str:
    """How the packet disagrees with its YAML stage, or ""."""
    if str(rec.get("partition") or "") != spec["partition"]:
        return (f"partition `{rec.get('partition')}` is not the YAML stage's "
                f"`{spec['partition']}`")
    mine, theirs = _norm(rec.get("resources")), _norm(spec["resources"])
    diff = sorted(k for k in set(mine) | set(theirs) if mine.get(k) != theirs.get(k))
    if diff:
        return ("resources disagree with the YAML stage on " + ", ".join(
            f"{k} ({mine.get(k, 'unset')} here, {theirs.get(k, 'unset')} in the YAML)"
            for k in diff))
    return ""


def head_of(root: Path) -> str:
    """The producer checkout's HEAD sha, or ""."""
    try:
        res = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                             text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ""
    return res.stdout.strip() if res.returncode == 0 else ""


def digest(rec: dict, yaml_bytes: bytes) -> str:
    """sha256 over the campaign YAML's bytes and the packet's submit fields."""
    fields = {k: rec.get(k) for k in SUBMIT_FIELDS}
    fields["resources"] = _norm(fields.get("resources"))
    h = hashlib.sha256(yaml_bytes)
    h.update(b"\0" + json.dumps(fields, sort_keys=True, default=str).encode("utf-8"))
    return h.hexdigest()


def submit_argv(rec: dict, sync: str = "hpc/sync") -> list[str]:
    """The one scheduler act a packet makes: the producer's `act submit` of
    its one stage."""
    argv = [sync, "act", "submit", rec["campaign"], "--stage", str(rec["stage"])]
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
        f"- submit: `{' '.join(submit_argv(rec))}` in `{rec['producer']}` at "
        f"`{rec['commit'][:12]}` (script `{rec.get('script') or '?'}`)",
        f"- partition: `{rec['partition']}`; resources: {res_txt}",
        f"- estimate: {float(rec.get('cpu_hours') or 0):g} cpu-hours, "
        f"{float(rec.get('gpu_hours') or 0):g} gpu-hours{left}",
        f"- pass/fail: {rec['rule']}",
        f"- digest: `{str(rec.get('digest') or '')[:SHORT]}` (sha256 of the campaign YAML and "
        "these fields; the `/go` ack repeats it, and the submit refuses if either changed)",
        "",
        f"Release it with a comment whose first line is `/go {rec['id']}`. Nothing is "
        "submitted without it, and the submit goes only through `hpc/sync act submit`.",
    ]) + "\n"


def park(slot: Path, *, origin: str, task: str, producer: str, commit: str, campaign: str,
         partition: str, rule: str, stage: str, kind: str = "pilot", indices: str = "",
         resources: dict | None = None, cpu_hours: float = 0, gpu_hours: float = 0,
         row: str = "", prompt: str = "", ship_step: str = SHIP_STEP, packet_id: str = "",
         root: Path | None = None, at: str = "") -> tuple[dict, str]:
    """Write one packet `awaiting-compute-go` into the slot and return it with
    the text to post on the shift issue. Raises RalPacketError on a packet
    that fails `validate` (a CPU array on gpu among them), an id in use, a
    producer checkout whose HEAD is not `commit`, or a stage the campaign
    YAML lacks or disagrees with. `root` is the producer checkout (default:
    `producer_root(producer)`, the one the submit runs in)."""
    at = at or _iso()
    pid = packet_id or kebab(f"{task}-{kind}")
    rec = {"id": pid, "origin": origin, "task": task, "producer": producer, "commit": commit,
           "campaign": campaign, "stage": stage, "indices": indices, "partition": partition,
           "resources": dict(resources or {}), "cpu_hours": _num(cpu_hours),
           "gpu_hours": _num(gpu_hours), "rule": rule, "kind": kind, "row": row,
           "prompt": prompt, "ship_step": ship_step or SHIP_STEP,
           "status": AWAITING_GO, "parked_at": at, "jobs": [], "result": "",
           "history": [{"status": AWAITING_GO, "at": at}]}
    errs = validate(rec)
    if errs:
        raise RalPacketError("packet refused: " + "; ".join(errs))
    root = root if root is not None else producer_root(producer)
    if root is None or not Path(root).is_dir():
        raise RalPacketError(f"packet refused: no checkout of {producer} found")
    head = head_of(root)
    if not head or not head.startswith(str(commit)) or len(str(commit)) < 7:
        raise RalPacketError(f"packet refused: {producer} checkout HEAD is "
                             f"{head[:12] or 'unreadable'}, not the packet's commit {commit}")
    rec["commit"] = head
    spec, raw = read_stage(Path(root), campaign, stage)
    rec["script"] = spec["script"]
    why = disagreement(rec, spec)
    errs = validate(rec)
    if why or errs:
        raise RalPacketError("packet refused: " + "; ".join(([why] if why else []) + errs))
    rec["digest"] = digest(rec, raw)
    path = packet_path(slot, pid)
    with _locked(slot) as ledger:
        if path.exists():
            raise RalPacketError(f"packet {pid} already exists in {Path(slot).name}")
        _atomic_write(path, rec)
        ledger.setdefault("parked", {})[pid] = rec["digest"]
        text = post_text(rec, ledger.get("allowance"), ledger)
    _atomic_write(path.with_suffix(".md"), text)
    return rec, text


# --- go (the tick) ---------------------------------------------------------------------

def record_go(slot: Path, packet_id: str, who: str, at: str) -> tuple[bool, str]:
    """The tick's record of the human's `/go <packet>`: (released, ack). It
    only records — the submit session the tick then starts does the rest.
    The go binds the digest parked in the ledger; a packet file whose digest
    no longer matches it is refused."""
    if not _ID_RE.match(str(packet_id or "")):
        return False, "ignored: /go needs a packet id"
    try:
        with _locked(slot) as ledger:
            rec = read_packet(slot, packet_id)
            if rec is None:
                return False, f"ignored: no packet `{packet_id}` in this shift"
            if rec.get("status") != AWAITING_GO:
                return False, (f"ignored: packet `{packet_id}` is {rec.get('status')}, not "
                               f"{AWAITING_GO} — nothing to release")
            dg = str(rec.get("digest") or "")
            parked = str((ledger.get("parked") or {}).get(packet_id) or "")
            if not dg or dg != parked:
                return False, (f"refused: packet `{packet_id}` changed after park (digest "
                               f"`{dg[:SHORT] or '?'}`, parked `{parked[:SHORT] or '?'}`) — "
                               "nothing released; park it again")
            _set_status(rec, GO_RECEIVED, at, who, go={"by": who, "at": at, "digest": dg})
            _atomic_write(packet_path(slot, packet_id), rec)
    except RalPacketError as e:
        return False, f"refused: /go could not be recorded ({str(e)[:200]})"
    return True, (f"go recorded for packet `{packet_id}` (digest `{dg[:SHORT]}`): its submit "
                  "session starts now (charged to the allowance first; `hpc/sync act submit` "
                  "only)")


def released(slot: Path) -> list[str]:
    """The packets the human released that no session has submitted yet."""
    return [p["id"] for p in packets(slot) if p.get("status") == GO_RECEIVED]


def fail_packet(slot: Path, packet_id: str, why: str, from_statuses: tuple) -> bool:
    """Move a packet stuck in one of `from_statuses` to `failed` (the
    watcher's reap of a dead submit session). True when moved."""
    with _locked(slot):
        rec = read_packet(slot, packet_id)
        if rec is None or rec.get("status") not in from_statuses:
            return False
        _set_status(rec, FAILED, _iso(), error=why[:300])
        _atomic_write(packet_path(slot, packet_id), rec)
    return True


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
    try:
        res = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=600,
                             stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        # sbatch may already have run: keep what it printed (its job ids).
        def txt(b):
            return b.decode("utf-8", "replace") if isinstance(b, bytes) else (b or "")
        return 124, txt(e.stdout) + txt(e.stderr) + "\ntimed out after 600 s"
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


def _released_digest(slot: Path, packet_id: str) -> str:
    """The digest the watcher recorded for the human's /go in counters, or ""."""
    try:
        c = json.loads((Path(slot) / COUNTERS_FILE).read_text(encoding="utf-8"))
        return str(((c.get("packet_go") or {}).get(packet_id) or {}).get("digest") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def binding(slot: Path, rec: dict, ledger: dict, root: Path | None) -> str:
    """Why the packet is not what the human released, or "": the producer
    HEAD must be its commit, and the digest recomputed now over the campaign
    YAML and the packet's fields must equal the one parked, the one in the
    packet's go and the one the watcher recorded."""
    if root is None or not Path(root).is_dir():
        return f"no checkout of {rec.get('producer')} found"
    head = head_of(Path(root))
    if not head or head != rec.get("commit"):
        return (f"{rec.get('producer')} checkout HEAD is {head[:12] or 'unreadable'}, not the "
                f"packet's commit {str(rec.get('commit'))[:12]}")
    try:
        spec, raw = read_stage(Path(root), rec["campaign"], rec["stage"])
    except (RalPacketError, KeyError) as e:
        return str(e)[:200]
    why = disagreement(rec, spec) or ("" if spec["script"] == rec.get("script") else
                                      "the YAML stage's script changed")
    if why:
        return why
    now = digest(rec, raw)
    parked = str((ledger.get("parked") or {}).get(rec["id"]) or "")
    go = str((rec.get("go") or {}).get("digest") or "")
    counted = _released_digest(slot, rec["id"])
    for name, dg in (("parked", parked), ("released by /go", go)) + (
            (("recorded by the watcher", counted),) if counted else ()):
        if dg != now:
            return (f"the packet or its campaign YAML changed after park: digest now "
                    f"`{now[:SHORT]}`, {name} `{dg[:SHORT] or '?'}`")
    return ""


def submit(slot: Path, packet_id: str, *, runner=None, root: Path | None = None,
           at: str = "") -> dict:
    """Submit one released packet: check it is what the human released
    (`binding`), charge first against the ledger's snapshot of the shift
    brief's allowance (refuse over-allowance before anything runs), then the
    producer's `act submit`, then record job ids and the
    `awaiting-ral-witness` step-row move. {ok, why, jobs, argv}."""
    at = at or _iso()
    slot = Path(slot)
    out = {"ok": False, "why": "", "jobs": [], "argv": [], "packet": packet_id}
    fake = bool(os.environ.get(FAKE_ENV))
    with _locked(slot) as ledger:
        rec = read_packet(slot, packet_id)
        if rec is None:
            out["why"] = f"no packet `{packet_id}` in {slot.name}"
            return out
        if rec.get("status") != GO_RECEIVED:
            out["why"] = (f"packet `{packet_id}` is {rec.get('status')} — only a packet the "
                          "human released with /go is submitted")
            return out
        root = root if root is not None else producer_root(str(rec.get("producer") or ""))
        why = binding(slot, rec, ledger, root)
        if not why and "allowance_from" not in ledger:
            why = "no allowance snapshot from the shift's brief (the watcher writes it)"
        if why:
            _refusal(ledger, rec, why, at)
        else:
            verdict = charge(slot, rec, ledger.get("allowance"), at=at, ledger=ledger)
            why = "" if verdict["ok"] else verdict["why"]
        if why:
            _set_status(rec, REFUSED, at, refusal=why)
            _atomic_write(packet_path(slot, packet_id), rec)
            out["why"] = f"refused before any submit: {why}"
            return out
        # Claimed under the lock: a second session finds it no longer released.
        _set_status(rec, SUBMITTING, at)
        _atomic_write(packet_path(slot, packet_id), rec)
    if runner is None:
        runner = fake_runner(slot) if fake else real_runner
    sync = "hpc/sync" if fake else str(Path(root) / "hpc" / "sync")
    out["argv"] = submit_argv(rec, sync)
    try:
        code, text = runner(out["argv"], None if fake else root)
    except Exception as e:  # noqa: BLE001 — a runner crash is a failed submit
        code, text = 1, f"{type(e).__name__}: {e}"
    jobs = _JOB_RE.findall(text or "")
    with _locked(slot) as ledger:
        rec = read_packet(slot, packet_id) or rec
        # Whatever job ids were printed are kept, even on a failure (a partial
        # multi-stage submit, a log-append failure, a timeout after sbatch).
        for row in ledger["charged"]:
            if row.get("packet") == packet_id:
                row["jobs"] = jobs
        if jobs:
            ledger["sent"] = int(ledger.get("sent") or 0) + 1
        if code != 0 or not jobs:
            # Kept charged: what was attempted counts (fail closed).
            why = (f"act submit exited {code}" if code else
                   "act submit exited 0 but printed no job id")
            _set_status(rec, FAILED, _iso(), jobs=jobs, error=(text or "").strip()[-300:])
            _atomic_write(packet_path(slot, packet_id), rec)
            out.update(jobs=jobs, why=f"{why}: {(text or '').strip()[-200:]}")
            return out
        _set_status(rec, SUBMITTED, _iso(), jobs=jobs)
        _atomic_write(packet_path(slot, packet_id), rec)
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


def jobs_completed(slot: Path, rec: dict) -> str:
    """"" when the latest scheduler read (`ral_jobs.json`) shows every job of
    the packet COMPLETED (each array task too); else why not."""
    jobs = [str(j) for j in rec.get("jobs") or []]
    if not jobs:
        return "the packet recorded no job ids"
    try:
        data = json.loads((Path(slot) / JOBS_FILE).read_text(encoding="utf-8"))
        rows = [r for r in data.get("jobs") or [] if isinstance(r, dict)]
    except (OSError, ValueError, AttributeError):
        return f"no scheduler read ({JOBS_FILE}) in the slot yet"
    for j in jobs:
        mine = [r for r in rows if str(r.get("job") or "").split("_")[0] == j]
        if not mine:
            return f"job {j} is not in the latest scheduler read ({data.get('read_at') or '?'})"
        bad = next((r for r in mine if str(r.get("state") or "").upper() != "COMPLETED"), None)
        if bad:
            return (f"job {bad.get('job')} is {bad.get('state') or '?'} in the latest "
                    f"scheduler read ({data.get('read_at') or '?'})")
    return ""


def finish(slot: Path, packet_id: str, result: str, *, mind: Path | None = None, gh=None,
           body_dir: Path | None = None, dry_run: bool = False, force: bool = False,
           by: str = "") -> dict:
    """A submitted packet's result comes back: status `finished`, the result
    queued as the task's `Witness:` and its step row moved from
    `awaiting-ral-witness` to its ship step (ledger ops). An Adaptation packet
    then resumes its campaign (`process_adaptation.resume_packet`, the no-PR
    path), which needs `mind`. Refused unless the latest scheduler read shows
    every job COMPLETED, or `force` (recorded on the packet). A finished
    Adaptation packet may be finished again: that only redoes the resume.
    `dry_run` writes nothing. {ok, why, resume}."""
    out = {"ok": False, "why": "", "packet": packet_id, "resume": None}
    result = " ".join(str(result or "").split())
    rec = read_packet(slot, packet_id)
    if rec is None:
        out["why"] = f"no packet `{packet_id}` in {Path(slot).name}"
        return out
    adaptation = rec.get("origin") == "adaptation"
    if adaptation and mind is None:
        out["why"] = ("an Adaptation packet resumes its campaign: no Mind checkout found "
                      "(pass --mind)")
        return out
    if rec.get("status") == FINISHED:
        if not adaptation:
            out["why"] = f"packet `{packet_id}` is already {FINISHED}; nothing to redo"
            return out
        out["rerun"] = True     # only the resume is redone
        return _resume(out, rec, mind, gh, body_dir, dry_run)
    if not result:
        out["why"] = "finish needs the result (one line: what the run showed against its rule)"
        return out
    if rec.get("status") != SUBMITTED:
        out["why"] = f"packet `{packet_id}` is {rec.get('status')}, not {SUBMITTED}"
        return out
    evidence = jobs_completed(slot, rec)
    if evidence and not force:
        out["why"] = f"not finished: {evidence} (or --force, which is recorded on the packet)"
        return out
    forced = {"at": _iso(), "by": by or "unknown", "why": evidence} if evidence else None
    if dry_run:
        out["why"] = "dry run — nothing written"
        out["ok"] = True
        if adaptation:
            return _resume(out, {**rec, "status": FINISHED, "result": result}, mind, gh,
                           body_dir, True)
        return out
    with _locked(slot):
        rec = read_packet(slot, packet_id)
        if rec is None or rec.get("status") != SUBMITTED:
            out["why"] = f"packet `{packet_id}` is no longer {SUBMITTED}"
            return out
        _set_status(rec, FINISHED, _iso(), result=result,
                    **({"forced": forced} if forced else {}))
        _atomic_write(packet_path(slot, packet_id), rec)
    _batch_on_path()
    import _mind_writer as mw  # noqa: E402
    if rec.get("prompt"):
        mw.queue_op(Path(slot) / mw.LEDGER_DIR, {
            "op": "set-header", "path": rec["prompt"], "task": rec["task"],
            "key": "Witness", "value": f"{result} (RAL packet {packet_id})"})
    _queue_row_move(slot, rec, AWAITING_WITNESS, rec.get("ship_step") or SHIP_STEP)
    out["ok"] = True
    if adaptation:
        return _resume(out, rec, mind, gh, body_dir, False)
    return out


def _resume(out: dict, rec: dict, mind: Path, gh, body_dir, dry_run: bool) -> dict:
    """An Adaptation packet's campaign resume; `out` is ok only when it is."""
    _batch_on_path()
    import process_adaptation as pa  # noqa: E402 — this directory is on sys.path
    res = pa.resume_packet(rec["task"], Path(mind), rec, gh=gh, body_dir=body_dir,
                           dry_run=dry_run)
    out["resume"] = res
    if not res.get("ok"):
        out["ok"] = False
        out["why"] = (f"the resume refused: {res.get('why')} — re-run `finish` to redo only "
                      "the resume")
    else:
        out["ok"] = True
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

def _submit_report(slot: Path, packet_id: str) -> str:
    """The submit session's `.submit.json`, as one short line, or ""."""
    try:
        r = json.loads((Path(slot) / PACKETS_DIR / f"{packet_id}.submit.json").read_text(
            encoding="utf-8"))
        return f"submit session exit {r.get('exit')}: {str(r.get('output') or '')[-160:]}"
    except (OSError, ValueError, AttributeError):
        return ""


def digest_lines(slot: Path) -> list[str]:
    """The digest's RAL packet lines: parked packets (awaiting /go),
    packets being submitted, failed ones with their error tail, refusals,
    packets sent and submitted packets. Nothing for a slot with no packets
    and no ledger."""
    slot = Path(slot)
    if not (slot / PACKETS_DIR).is_dir() and not (slot / LEDGER_FILE).exists():
        return []
    s = summary(slot)
    out = ["", "### RAL packets"]
    if s["error"]:
        return out + [f"- ledger unreadable: {s['error'][:200]} — every submit refuses"]

    def report(p):
        r = _submit_report(slot, p["id"])
        return f" ({r})" if r else ""

    for p in s["parked"]:
        word = (f"awaiting your `/go {p['id']}` (digest `{str(p.get('digest') or '')[:SHORT]}`)"
                if p["status"] == AWAITING_GO else "go received, submit session started")
        out.append(f"- `{p['id']}` ({p.get('kind')}, {p.get('origin')} `{p.get('task')}`): "
                   + word + (report(p) if p["status"] != AWAITING_GO else ""))
    for p in s.get("submitting") or []:
        out.append(f"- `{p['id']}`: submitting{report(p)}")
    for p in s.get("submitted") or []:
        out.append(f"- `{p['id']}`: submitted, jobs {', '.join(p.get('jobs') or []) or '?'} — "
                   f"{AWAITING_WITNESS}")
    for p in s.get("failed") or []:
        out.append(f"- `{p['id']}`: FAILED, jobs {', '.join(p.get('jobs') or []) or 'none'} — "
                   f"{' '.join(str(p.get('error') or '?').split())[-200:]}{report(p)}")
    for r in s["refused"]:
        out.append(f"- `{r.get('packet')}` refused before any submit: {r.get('why')}")
    u = s["used"]
    out.append(f"- packets-sent: {s['sent']}; charged {u.get('packets', 0)} packets, "
               f"{u.get('cpu-hours', 0):g} cpu-hours, {u.get('gpu-hours', 0):g} gpu-hours")
    return out
