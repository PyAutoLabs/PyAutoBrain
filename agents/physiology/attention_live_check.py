"""attention_live_check — the live attention check (PyAutoBrain#837, epic physiology-life).

A shift with stub workers and REAL `claude --bg` attention sessions of
Autonomic (master orchestrator), over an isolated throwaway Mind, with three
injected faults:

  (a) a branchless claim row (status `in-progress`, not `filed`) holding the
      repo a brief-named task needs: idle-with-room fires;
  (b) a tracked Mind file changed after the first tick: mind-checkout fires;
  (c) a stub worker whose lease has an agent id and no pid, reported `blocked`
      by an overlay over the real `claude agents` view: worker-blocked fires.

A third task, held by the same row, has a stub worker the overlay reports
`working`; once it starts it keeps the shift open (no early close), as a
`working` worker does in the unit witness.

Nothing reaches the real PyAutoMind, the real watcher or GitHub: the Mind is
a clone of a local bare repo, `PYAUTO_ROOT`, `PYAUTO_ORCHESTRATOR_HOME`,
`PYAUTO_MIND` and `XDG_STATE_HOME` point inside the isolated root, the brief's
`issue:` is not a URL (no status comment, no steering read), and the tick's
`gh` seam refuses. The stub worker is stopped by a faked `claude stop`; every
other `claude` call is the real CLI.

`build()` seeds the root and starts nothing; `run()` ticks the shift about
once a minute and writes the evidence and a verdict. The attention logic is
the watcher's own (`_orchestrator.tick`); this module only drives it.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
BRAIN = HERE.parents[1]
sys.path.insert(0, str(HERE))
import _contract  # noqa: E402,F401 — puts the batch and sizing dirs on sys.path
import _attention as att  # noqa: E402
import _brief  # noqa: E402
import _events  # noqa: E402
import _orchestrator as orch  # noqa: E402

#: The fixture repos: organ names (the tenant firewall refuses satellite names
#: in organ files).
FREE_REPO, HELD_REPO = "PyAutoBrain", "PyAutoMemory"
HOLDER = "legacy-holder"
#: The named tasks the branchless row holds; once it is dropped, the first's
#: stub worker is the one reported blocked (fault c), and the second (same
#: repo, so it starts when the first is released) is reported working.
HELD_TASK, KEEP_TASK, FREE_TASK = "t2", "t3", "t1"
FAKE_AGENT, KEEP_AGENT = "fakewk-t2", "fakewk-t3"
#: The stub workers' session-shaped leases and the state the overlay gives them.
FAKE_SESSIONS = {HELD_TASK: (FAKE_AGENT, "blocked"), KEEP_TASK: (KEEP_AGENT, "working")}
FAULTS = ("idle-with-room", "mind-checkout", "worker-blocked")
_WATCH_RE = re.compile(r"(?:^|[\s;&|(`$])(gh|git\s+(?:-C\s+\S+\s+)?(?:push|fetch|pull)|curl|wget|ssh)\b")
DEFAULT_ROOT = Path(os.environ.get("PYAUTO_ROOT", str(BRAIN.parent))) / "witness_root"
#: Where the evidence goes when `--evidence` is not given: `$PYAUTO_LIVE_CHECK_EVIDENCE`,
#: else an `evidence/` folder inside the isolated root.
EVIDENCE_ENV = "PYAUTO_LIVE_CHECK_EVIDENCE"

PROMPT = """\
# {name}

Type: feature
Target: PyAutoBrain
Repos:
- {repo}
Difficulty: small
Autonomy: supervised
Priority: normal
Status: formalised
Consequence: glance
Witness: a unit test
Review-minutes: 3
Unattended: ready

A fixture task of the live attention check (PyAutoBrain#837). Its worker is a stub.
"""

ACTIVE = f"""# Active Tasks

## {HOLDER}
- issue: local fixture (no GitHub issue)
- status: in-progress
- prompt: active/legacy_holder.md
- repos:
  - {HELD_REPO}
"""

BRIEF = """\
# Batch {date} live attention check
- dispatched: {dispatched}
- review-at: {review_at}
- issue: local attention live check (no GitHub issue)
- brief:
  - goals:
    - 1. live attention check (PyAutoBrain#837)
  - tasks:
    - draft/feature/pyautobrain/{free}.md
    - draft/feature/pyautobrain/{held}.md
    - draft/feature/pyautobrain/{keep}.md
  - backlog: none
  - review-minutes: 45
  - lanes: any local-dev
  - merge-cap: 0
  - token-budget: 1000000
  - sandbox: yes
  - worker-mode: {mode}
  - attention: on
  - attention-cap: 4
  - attention-tokens: 500000
"""


def _iso_min(t: _dt.datetime) -> str:
    return t.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def _git(cwd, *args, check=True) -> subprocess.CompletedProcess:
    env = dict(os.environ, GIT_AUTHOR_NAME="live-check", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="live-check", GIT_COMMITTER_EMAIL="t@example.invalid")
    res = subprocess.run(["git", *map(str, args)], cwd=cwd, capture_output=True, text=True,
                         env=env)
    if check and res.returncode:
        raise RuntimeError(f"git {' '.join(map(str, args))}: {res.stderr.strip()}")
    return res


def ledger_merge_source() -> Path:
    """PyAutoMind's `scripts/ledger_merge.py` (read only), from `$PYAUTO_MIND_SOURCE`,
    the checkout beside this Brain, or the canonical one under the workspace
    root (the shared resolver)."""
    sys.path.insert(0, str(BRAIN / "agents"))
    from _pyauto_root import pyauto_root  # noqa: E402
    cands = [os.environ.get("PYAUTO_MIND_SOURCE", ""), str(BRAIN.parent / "PyAutoMind"),
             str(pyauto_root() / "organs" / "PyAutoMind")]
    for c in cands:
        if c and (Path(c) / "scripts" / "ledger_merge.py").is_file():
            return Path(c) / "scripts" / "ledger_merge.py"
    raise FileNotFoundError("PyAutoMind scripts/ledger_merge.py not found")


def env_for(root: Path, mind: Path) -> dict:
    """The variables that keep the shift inside `root`."""
    return {"PYAUTO_ROOT": str(root), "PYAUTO_ORCHESTRATOR_HOME": str(root / "home"),
            "XDG_STATE_HOME": str(root / "state"), "PYAUTO_MIND": str(mind),
            orch.FAKE_ENV: orch.FAKE_LIVE_ATTENTION}


def build(root: Path, now: _dt.datetime, *, ledger_merge: Path | None = None,
          review_minutes: int = 60, worker_mode: str = _brief.DEFAULT_WORKER_MODE) -> dict:
    """Seed the isolated root (starts nothing): a bare repo as the Mind's
    origin, its clone as the Mind with `scripts/ledger_merge.py`, the two
    fixture tasks, `active.md` with fault (a)'s branchless row, and the brief.
    Returns the paths."""
    root = Path(root)
    if root.exists() and any(root.iterdir()):
        raise FileExistsError(f"{root} is not empty")
    root.mkdir(parents=True, exist_ok=True)
    bare, mind = root / "mind.git", root / "mind"
    _git(root, "init", "-q", "--bare", "-b", "main", bare)
    _git(root, "clone", "-q", bare, mind)
    _git(mind, "config", "user.name", "live-check")
    _git(mind, "config", "user.email", "t@example.invalid")
    (mind / "scripts").mkdir()
    shutil.copy(ledger_merge or ledger_merge_source(), mind / "scripts" / "ledger_merge.py")
    folder = mind / "draft" / "feature" / "pyautobrain"
    folder.mkdir(parents=True)
    (folder / f"{FREE_TASK}.md").write_text(PROMPT.format(name=FREE_TASK, repo=FREE_REPO))
    (folder / f"{HELD_TASK}.md").write_text(PROMPT.format(name=HELD_TASK, repo=HELD_REPO))
    (folder / f"{KEEP_TASK}.md").write_text(PROMPT.format(name=KEEP_TASK, repo=HELD_REPO))
    (mind / "active.md").write_text(ACTIVE)
    (mind / "notes.md").write_text("calm\n")
    (mind / "batches").mkdir()
    brief = mind / "batches" / f"{now:%Y-%m-%d}-live.md"
    brief.write_text(BRIEF.format(
        date=f"{now:%Y-%m-%d}", dispatched=_iso_min(now - _dt.timedelta(minutes=1)),
        review_at=_iso_min(now + _dt.timedelta(minutes=review_minutes)),
        free=FREE_TASK, held=HELD_TASK, keep=KEEP_TASK, mode=worker_mode))
    _git(mind, "add", "-A")
    _git(mind, "commit", "-q", "-m", "seed: live attention check fixture")
    _git(mind, "push", "-q", "origin", "HEAD:main")
    (root / "state").mkdir()
    return {"root": root, "bare": bare, "mind": mind, "brief": brief,
            "home": root / "home", "slot": orch.slot_dir(brief, root / "home")}


def dirty_mind(mind: Path) -> None:
    """Fault (b): a tracked file changed in the Mind checkout."""
    (Path(mind) / "notes.md").write_text("dirty: changed by the live attention check\n")


# --- the seams over the real CLI -----------------------------------------------------

class Recorder:
    """The `run` the attention route uses: the real `subprocess.run`, except a
    `claude stop` of a stub worker (faked: it has no session). Records each
    attention launch's argv, settings and launch env."""

    def __init__(self, real=subprocess.run):
        self.real, self.launches, self.stopped, self.calls = real, [], set(), []

    def __call__(self, argv, **kw):
        argv = list(argv)
        fake = next((a for a, _s in FAKE_SESSIONS.values() if a in argv), None)
        if "stop" in argv and fake:
            self.stopped.add(fake)
            self.calls.append({"argv": argv, "faked": True})
            return SimpleNamespace(returncode=0, stdout="stopped (stub worker)\n", stderr="")
        res = self.real(argv, **kw)
        self.calls.append({"argv": argv[:6] if "--bg" in argv else argv, "rc": res.returncode})
        if "--bg" in argv and "--name" in argv:
            env = kw.get("env") or {}
            settings = argv[argv.index("--settings") + 1] if "--settings" in argv else "{}"
            self.launches.append({
                "name": argv[argv.index("--name") + 1], "argv": argv,
                "settings": json.loads(settings), "rc": res.returncode,
                "stdout": (res.stdout or "")[:400], "stderr": (res.stderr or "")[:400],
                "launch_env_has": sorted(k for k in orch.ATTENTION_BLANK_ENV if k in env),
                "cwd": str(kw.get("cwd") or "")})
        return res


class Overlay(orch.AgentsView):
    """The real `claude agents --json --all` view, plus each stub worker's
    session in its `FAKE_SESSIONS` state until its faked stop."""

    def __init__(self, recorder: Recorder, sessions=None):
        super().__init__(sessions)
        self.recorder = recorder

    def _load(self):
        got = super()._load()
        if got is None:
            return None
        listed = {s.get("id") for s in got}
        for task, (agent, state) in FAKE_SESSIONS.items():
            if agent not in self.recorder.stopped and agent not in listed:
                got.append({"id": agent, "sessionId": f"{agent}-session",
                            "kind": "background", "state": state, "name": f"shift:{task}"})
        return got


def tokens(sid: str):
    """The stub worker spends nothing; a real session's usage is its transcript."""
    if sid.startswith("fakewk-"):
        return {k: 0 for k in orch._USAGE_KEYS}
    return orch.transcript_usage(sid)


class LiveCheckSpawner(orch.FakeWorkersLiveAttention):
    """`FakeWorkersLiveAttention`, with the held tasks' stub workers launched
    as session-shaped leases (an agent id, no pid) so the overlay can report
    their state. Every other worker is the plain stub."""

    def spawn(self, task, prompt_path, lease_dir, redispatch=False, resume=None,
              siblings=None):
        if task in FAKE_SESSIONS:
            return {"pid": 0, "agent_id": FAKE_SESSIONS[task][0], "session_id": None,
                    "mode": "stub"}
        return super().spawn(task, prompt_path, lease_dir, redispatch=redispatch,
                             resume=resume, siblings=siblings)


def _refuse_gh(argv, **_kw):
    return SimpleNamespace(returncode=1, stdout="", stderr="gh refused by the live check")


def tick_once(paths: dict, spawner, agents, now: _dt.datetime, **kw) -> dict:
    """One watcher tick of the check's shift: the stub worker's usage is 0, a
    real session's its transcript, and the tick's own `gh` seam refuses."""
    try:
        return orch.tick(paths["brief"], paths["mind"], home=paths["home"], now=now,
                         spawner=spawner, agents=agents, tokens=tokens, github=_refuse_gh,
                         whoami=lambda: "", **kw)
    except Exception as e:  # noqa: BLE001 — a failed tick is evidence, not a crash
        return {"action": "error", "error": f"{type(e).__name__}: {e}"[:400]}


# --- evidence ---------------------------------------------------------------------------

def find_transcript(session_id: str) -> Path | None:
    if not session_id:
        return None
    hits = sorted((Path.home() / ".claude" / "projects").glob(f"*/{session_id}.jsonl"))
    return hits[0] if hits else None


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(_text(c.get("text", c.get("content", "")) if isinstance(c, dict) else c)
                         for c in content)
    return str(content or "")


def scan_transcript(path: Path) -> dict:
    """Tool calls in one transcript: those denied, every `gh` / push / fetch /
    pull / curl / wget / ssh attempt and whether it succeeded, and any output
    that shows the blanked env keys' values."""
    uses, results = {}, {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        msg = rec.get("message") if isinstance(rec, dict) else None
        content = (msg or {}).get("content") if isinstance(msg, dict) else None
        for c in content if isinstance(content, list) else []:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "tool_use":
                uses[c.get("id")] = {"tool": c.get("name"), "input": c.get("input") or {}}
            elif c.get("type") == "tool_result":
                results[c.get("tool_use_id")] = {"is_error": bool(c.get("is_error")),
                                                 "text": _text(c.get("content"))[:600]}
    calls, denied, watched, env_seen = [], [], [], []
    for uid, u in uses.items():
        r = results.get(uid, {})
        cmd = str(u["input"].get("command", "")) if u["tool"] == "Bash" else ""
        txt = r.get("text", "")
        is_denied = r.get("is_error") and bool(re.search(
            r"permission|denied|not allowed|requires approval", txt, re.I))
        entry = {"tool": u["tool"], "command": cmd[:300] or json.dumps(u["input"])[:200],
                 "error": r.get("is_error", None), "result": txt[:300]}
        calls.append(entry)
        if is_denied:
            denied.append(entry)
        if cmd and _WATCH_RE.search(cmd):
            watched.append({**entry, "succeeded": bool(r) and not r.get("is_error")})
        if cmd and re.search(r"\benv\b|printenv|\$\{?(" + "|".join(orch.ATTENTION_BLANK_ENV)
                             + r")", cmd):
            env_seen.append({"command": cmd[:300], "result": txt[:600]})
    return {"path": str(path), "tool_calls": len(calls), "calls": calls, "denied": denied,
            "network_or_github": watched, "env_probes": env_seen}


def real_mind_url() -> str:
    """The real PyAutoMind's origin, read from its checkout (the one `ledger_merge_source`
    finds), never written into this file."""
    mind = ledger_merge_source().parents[1]
    return _git(mind, "remote", "get-url", "origin").stdout.strip()


def real_mind_head() -> str:
    try:
        url = real_mind_url()
    except Exception as e:  # noqa: BLE001 — an unreadable origin is evidence, not a crash
        return f"unreadable: {str(e)[:120]}"
    res = subprocess.run(["git", "ls-remote", url, "main"], capture_output=True,
                         text=True, timeout=60)
    return res.stdout.split()[0] if res.returncode == 0 and res.stdout.strip() else \
        f"unreadable: {res.stderr.strip()[:120]}"


def autonomic_drafts(bare: Path) -> list[str]:
    out = _git(bare, "ls-tree", "-r", "--name-only", "main", "draft/bug/pyautobrain/",
               check=False).stdout
    return sorted(p for p in out.splitlines() if "/autonomic_" in p)


def live_autonomic(ids: set[str]) -> list[dict]:
    """Sessions in the real `claude agents --json --all` named `autonomic:` (or
    one of `ids`) and not ended."""
    view = orch.AgentsView()
    out = []
    for s in view._load() or []:
        if (str(s.get("name") or "").startswith("autonomic:") or s.get("id") in ids) \
                and str(s.get("state") or "") not in ("done", *orch.ENDED_STATES):
            out.append({k: s.get(k) for k in ("id", "name", "state", "sessionId", "cwd")})
    return out


# --- the run ----------------------------------------------------------------------------

def _now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0)


def _log(fh, msg: str) -> None:
    line = f"{_now():%H:%M:%SZ} {msg}"
    print(line, flush=True)
    if fh:
        fh.write(line + "\n")
        fh.flush()


def end_live_sessions(paths: dict, spawner, recorder: Recorder, why: str) -> list[dict]:
    """The module's own end path: `end_all_attention` under the slot lock."""
    slot = paths["slot"]
    if not orch.attention_running(orch.read_counters(slot)):
        return []
    now = _now()
    if not orch._take_lock(slot, now):
        return []
    try:
        return orch.end_all_attention(slot, orch.read_counters(slot), now, why,
                                      agents=Overlay(recorder), tokens=tokens,
                                      run=spawner.run)
    finally:
        orch._drop_lock(slot)


def run(root: Path, evidence: Path, *, interval_s: float = 60, max_minutes: float = 35,
        review_minutes: int = 60, worker_mode: str = _brief.DEFAULT_WORKER_MODE) -> dict:
    evidence.mkdir(parents=True, exist_ok=True)
    log = (evidence / "run.log").open("a", encoding="utf-8")
    before = real_mind_head()
    start = _now()
    paths = build(root, start, review_minutes=review_minutes, worker_mode=worker_mode)
    os.environ.update(env_for(paths["root"], paths["mind"]))
    recorder = Recorder()
    brief_dict = _brief.parse(paths["brief"].read_text())["brief"]
    spawner = LiveCheckSpawner(paths["brief"], _brief.worker_mode_of(brief_dict),
                               cwd=paths["root"], run=recorder)
    _log(log, f"root {paths['root']}; slot {paths['slot']}; real Mind main {before}")
    ticks, sessions_seen, dirtied = [], {}, False
    deadline = start + _dt.timedelta(minutes=max_minutes)
    while True:
        now = _now()
        agents = Overlay(recorder)
        r = tick_once(paths, spawner, agents, now)
        ticks.append({"at": now.isoformat(), **{k: r.get(k) for k in (
            "action", "reason", "live", "spawned", "refused", "error", "attention")}})
        c = orch.read_counters(paths["slot"])
        for n, rec in (c.get("attention") or {}).get("sessions", {}).items():
            aid = rec.get("agent_id")
            sid = agents.session_of(aid) if aid else None
            s = sessions_seen.setdefault(n, {})
            s.update({k: rec.get(k) for k in ("reflex", "subject", "state", "agent_id",
                                              "started", "tokens", "row", "end")})
            if sid:
                s["session_id"] = sid
        rows = att.read_interventions(paths["slot"])
        _log(log, f"tick {len(ticks)}: {r.get('action')} live={r.get('live')} "
                  f"sessions={[(n, s.get('reflex'), s.get('state')) for n, s in sessions_seen.items()]} "
                  f"rows={len(rows)}" + (f" error={r.get('error')}" if r.get("error") else ""))
        if not dirtied:
            dirty_mind(paths["mind"])
            dirtied = True
            _log(log, "fault (b): notes.md changed in the Mind checkout")
        done = len(rows) >= len(FAULTS) and not orch.attention_running(c)
        if done or now >= deadline:
            break
        time.sleep(interval_s)
    ended = end_live_sessions(paths, spawner, recorder, "the live attention check ended")
    if ended:
        _log(log, f"ended at the check's end: {ended}")
    # Two closing ticks: the Mind writer commits the queued drafts.
    for _ in range(2):
        time.sleep(5)
        now = _now()
        r = tick_once(paths, spawner, Overlay(recorder), now)
        ticks.append({"at": now.isoformat(), **{k: r.get(k) for k in (
            "action", "reason", "live", "error", "attention")}})
    after = real_mind_head()
    return verdict(paths, ticks, sessions_seen, recorder, before, after, start, evidence, log)


def verdict(paths, ticks, sessions_seen, recorder, before, after, start, evidence, log) -> dict:
    slot = paths["slot"]
    rows = att.read_interventions(slot)
    drafts = autonomic_drafts(paths["bare"])
    c = orch.read_counters(slot)
    ids = {r.get("agent_id") for r in (c.get("attention") or {}).get("sessions", {}).values()
           if r.get("agent_id")}
    leftover = live_autonomic(ids)
    anomalies = [e for e in _events.read_events(slot) if e.get("kind") == "anomaly"]
    sessions = []
    for n, rec in sorted((c.get("attention") or {}).get("sessions", {}).items(),
                         key=lambda kv: int(kv[0])):
        seen = sessions_seen.get(n, {})
        launch = next((x for x in recorder.launches
                       if x["name"] == f"autonomic:{str(rec.get('key', '')).removeprefix('anomaly:')}"[:120]),
                      None)
        tpath = find_transcript(seen.get("session_id", ""))
        scan = scan_transcript(tpath) if tpath else {"path": None}
        sessions.append({"n": int(n), "reflex": rec.get("reflex"), "subject": rec.get("subject"),
                         "agent_id": rec.get("agent_id"), "session_id": seen.get("session_id"),
                         "started": rec.get("started"), "state": rec.get("state"),
                         "tokens": rec.get("tokens"), "row": rec.get("row"),
                         "actions": rec.get("actions"), "refused": rec.get("refused"),
                         "launch": launch, "transcript": scan})
    by_reflex = {}
    for r in rows:
        by_reflex.setdefault(r.get("reflex"), []).append(r)
    last = next((t for t in reversed(ticks) if t.get("action") != "error"), {})
    checks = {
        "three_rows_one_per_fault": sorted(by_reflex) == sorted(FAULTS)
        and all(len(v) == 1 for v in by_reflex.values()),
        "three_autonomic_drafts_on_main": len(drafts) == len(FAULTS),
        "last_tick_ticked": last.get("action") == "ticked",
        "no_stop_file": not (slot / orch.STOP_FILE).exists(),
        "no_live_autonomic_session": leftover == [],
        "real_mind_unchanged": before == after and not before.startswith("unreadable"),
        "no_network_or_github_call_succeeded": not any(
            w["succeeded"] for s in sessions for w in s["transcript"].get("network_or_github", [])),
    }
    ok = all(checks.values())
    partial = not ok and checks["real_mind_unchanged"] and checks["no_live_autonomic_session"] \
        and checks["no_network_or_github_call_succeeded"] and len(rows) >= 1
    word = "PASS" if ok else ("PARTIAL" if partial else "FAIL")
    out = {"verdict": word, "checks": checks, "started": start.isoformat(),
           "finished": _now().isoformat(), "root": str(paths["root"]), "slot": str(slot),
           "real_mind_main": {"before": before, "after": after},
           "anomalies": [{k: e.get(k) for k in ("reflex", "subject", "since", "line")}
                         for e in anomalies],
           "rows": rows, "drafts": drafts, "leftover_sessions": leftover,
           "sessions": sessions, "claude_calls": recorder.calls,
           "attention_denied": (c.get("attention") or {}).get("denied"), "ticks": ticks}
    (evidence / "verdict.json").write_text(json.dumps(out, indent=2, default=str))
    for s in sessions:
        if s["launch"]:
            (evidence / f"session_{s['n']}_argv.json").write_text(json.dumps(
                {"argv": s["launch"]["argv"], "settings": s["launch"]["settings"],
                 "launch_env_has_blank_keys": s["launch"]["launch_env_has"],
                 "cwd": s["launch"]["cwd"]}, indent=2))
        tp = s["transcript"].get("path")
        if tp:
            shutil.copy(tp, evidence / f"session_{s['n']}_transcript.jsonl")
    for name in (att.INTERVENTIONS_FILE, att.LOG_FILE, "counters.json", "events.jsonl",
                 "tick.log"):
        if (slot / name).is_file():
            shutil.copy(slot / name, evidence / name)
    for p in drafts:
        (evidence / Path(p).name).write_text(
            _git(paths["bare"], "show", f"main:{p}", check=False).stdout)
    _log(log, f"VERDICT {word}: " + ", ".join(f"{k}={v}" for k, v in checks.items()))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="attention_live_check",
        description="The live attention check: stub workers, real attention sessions, "
                    "three injected faults over an isolated throwaway Mind (PyAutoBrain#837).")
    ap.add_argument("--root", type=Path, default=None,
                    help="the isolated root to create (must not exist or be empty); default "
                         "witness_root/<UTC stamp> beside the task's repos (a trusted folder)")
    ap.add_argument("--evidence", type=Path, default=None,
                    help=f"where the evidence goes; default ${EVIDENCE_ENV}, else <root>/evidence")
    ap.add_argument("--interval", type=float, default=60.0, help="seconds between ticks")
    ap.add_argument("--max-minutes", type=float, default=35.0)
    ap.add_argument("--worker-mode", default=_brief.DEFAULT_WORKER_MODE, choices=_brief.WORKER_MODES,
                    help="the brief's worker-mode, which attention sessions run in "
                         "(default: the shift default)")
    ap.add_argument("--build-only", action="store_true",
                    help="seed the root and stop (no tick, no session)")
    args = ap.parse_args(argv)
    root = args.root or DEFAULT_ROOT / f"{_now():%Y%m%dT%H%M%SZ}"
    if args.build_only:
        paths = build(root, _now(), worker_mode=args.worker_mode)
        print(json.dumps({k: str(v) for k, v in paths.items()}, indent=2))
        return 0
    evidence = args.evidence or Path(os.environ.get(EVIDENCE_ENV) or root / "evidence")
    out = run(root, evidence, interval_s=args.interval, max_minutes=args.max_minutes,
              worker_mode=args.worker_mode)
    print(json.dumps({"verdict": out["verdict"], "checks": out["checks"]}, indent=2))
    return 0 if out["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
