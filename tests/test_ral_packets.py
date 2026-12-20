"""RAL packets, `/go` and the shared allowance (autonomous-orchestrators phase 5).

One packet module (`agents/physiology/_ral_packet.py`, CLI `bin/ral_packet.py`)
for every process that needs RAL: a worker parks a packet
`awaiting-compute-go`, the human's `/go <packet>` comment releases it (the
tick only records it and starts the submit session), the session charges the
shared allowance under a lock and submits only through `hpc/sync act
submit`, and `finish` returns the result as the task's `Witness:`. The
watcher's one filtered scheduler read feeds the report-only RAL reflex.

Everything here is fake: a fake `act submit` (it appends an `actions.log`
line in the slot), fake GitHub, tmp repos, `example-org` names. No RAL job is
submitted and no ssh is made.
"""

from __future__ import annotations

import datetime as _dt
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import _shift_fixtures as sf
from _shift_fixtures import NOW, git
import _brief  # noqa: E402
import _digest  # noqa: E402
import _mind_writer as mw  # noqa: E402
import _orchestrator as orch  # noqa: E402
import _ral_steer  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import _attention as att  # noqa: E402
import _ral_packet as rp  # noqa: E402
import _reflexes  # noqa: E402
import process_adaptation as pa  # noqa: E402
import test_adaptation_step_executor as tse  # noqa: E402 — the 15d fixtures
import test_physiology_adaptation as tpa  # noqa: E402
from test_orchestrator_steering import FakeGitHub, LOGIN, BOT  # noqa: E402

CLI = BRAIN / "bin" / "ral_packet.py"
PRODUCER = tse.PRODUCER
ISSUE = "https://github.com/example-org/example-mind/issues/4242"
RAL_CARD = {**tpa.CARD, "compute": {"packets": 1, "partition": "ral", "cpu-hours": 8,
                                     "gpu-hours": 0}}
ALLOW = {"packets": 2, "cpu-hours": 16, "gpu-hours": 0, "partitions": ["ral"]}
BRIEF = """\
# Batch 2026-11-04 {half}
- dispatched: 2026-11-04T08:30Z
- review-at: 2026-11-04T11:30Z
- issue: {issue}
- brief:
  - goals:
    - 1. one RAL campaign step
  - review-minutes: 45
  - lanes: any local-dev ral
  - merge-cap: 2
  - token-budget: 1000
  - max-workers: 3
  - ral-allowance:
    - packets: 2
    - partition: ral
    - cpu-hours: 16
  - processes:
    - adaptation:
      - share: 100
      - campaigns:
        - hard
"""
PACKET = dict(origin="adaptation", task="insight-hard-phase1", producer=PRODUCER,
              commit="abc1234", campaign="hpc/campaign/hard.yaml", stage="pilot",
              indices="0-3", partition="ral", resources={"cpus": 4, "time": "02:00:00"},
              cpu_hours=8, rule="every pilot fit recovers the truth within 2 sigma")


def _slot(tmp_path: Path, brief_text: str | None = None) -> Path:
    slot = tmp_path / "home" / "slot"
    slot.mkdir(parents=True)
    return slot


def _released(slot: Path, **over) -> dict:
    rec, _ = rp.park(slot, **{**PACKET, **over})
    ok, ack = rp.record_go(slot, rec["id"], LOGIN, "2026-11-04T09:00:00Z")
    assert ok, ack
    return rp.read_packet(slot, rec["id"])


def _runner(calls: list):
    def run(argv, cwd=None):
        calls.append(list(argv))
        return 0, "Submitted batch job 4242\n"
    return run


# --- park --------------------------------------------------------------------------------

@pytest.mark.parametrize("partition", ["gpu", "ral,gpu", "gpu,ral"])
def test_park_refuses_a_cpu_array_on_any_gpu_partition(tmp_path, partition):
    slot = _slot(tmp_path)
    with pytest.raises(rp.RalPacketError, match="CPU arrays never go on gpu"):
        rp.park(slot, **{**PACKET, "partition": partition})
    assert not (slot / rp.PACKETS_DIR / "insight-hard-phase1-pilot.json").exists()


def test_park_writes_the_packet_and_the_text_to_post(tmp_path):
    slot = _slot(tmp_path)
    rec, text = rp.park(slot, **PACKET)
    assert rec["id"] == "insight-hard-phase1-pilot" and rec["status"] == rp.AWAITING_GO
    assert rp.read_packet(slot, rec["id"])["rule"] == PACKET["rule"]
    first = text.splitlines()[0]
    assert orch._parse_command(text) is None and not first.startswith("/")
    assert "`/go insight-hard-phase1-pilot`" in text
    assert "hpc/sync act submit hpc/campaign/hard.yaml --stage pilot --indices 0-3" in text
    assert (slot / rp.PACKETS_DIR / "insight-hard-phase1-pilot.md").read_text() == text
    # Pilot and full run are separate packets, each with its own go.
    full, _ = rp.park(slot, **{**PACKET, "kind": "full", "indices": ""})
    assert full["id"] == "insight-hard-phase1-full"
    with pytest.raises(rp.RalPacketError, match="already exists"):
        rp.park(slot, **PACKET)


def test_a_gpu_packet_needs_the_gpu_partition_and_gpu_hours(tmp_path):
    slot = _slot(tmp_path)
    with pytest.raises(rp.RalPacketError, match="must name the gpu partition"):
        rp.park(slot, **{**PACKET, "resources": {"gres": "gpu:1"}})
    rec = _released(slot, partition="gpu", resources={"gres": "gpu:1"}, gpu_hours=2,
                    cpu_hours=0)
    out = rp.submit(slot, rec["id"], runner=_runner([]), allowance=ALLOW, root=tmp_path)
    assert not out["ok"] and "gpu-hours 0 charged + 2 estimated > 0 allowed" in out["why"]


# --- /go -----------------------------------------------------------------------------------

def test_go_parses_with_one_argument_only():
    assert orch._parse_command("/go insight-hard-phase1-pilot") == ("go",
                                                                    "insight-hard-phase1-pilot")
    assert orch._parse_command("/go a b") is None
    assert "go" in orch.COMMANDS and "go" not in att.ALLOWED_COMMANDS


def test_go_on_an_unknown_or_already_released_packet_does_nothing(tmp_path):
    slot = _slot(tmp_path)
    counters = {"commands": []}
    ack = orch._apply_command(slot, counters, "go", "no-such-packet", LOGIN, "t", ctx={})
    assert ack == "ignored: no packet `no-such-packet` in this shift"
    assert "packet_go" not in counters
    rec, _ = rp.park(slot, **PACKET)
    ack = orch._apply_command(slot, counters, "go", rec["id"], LOGIN, "t", ctx={})
    assert ack.startswith(f"go recorded for packet `{rec['id']}`")
    again = orch._apply_command(slot, counters, "go", rec["id"], LOGIN, "t2", ctx={})
    assert again.startswith("ignored:") and "go-received" in again
    assert rp.read_packet(slot, rec["id"])["go"] == {"by": LOGIN, "at": "t"}


def test_the_status_comment_help_names_go():
    import _watch  # noqa: E402
    assert "`/go <packet>`" in _watch.COMMAND_HELP


# --- submit and the allowance ----------------------------------------------------------------

def test_submit_runs_only_for_a_released_packet_and_charges_first(tmp_path):
    slot = _slot(tmp_path)
    rec, _ = rp.park(slot, **PACKET)
    calls = []
    out = rp.submit(slot, rec["id"], runner=_runner(calls), allowance=ALLOW, root=tmp_path)
    assert not out["ok"] and "only a packet the human released" in out["why"] and calls == []
    rp.record_go(slot, rec["id"], LOGIN, "t")
    out = rp.submit(slot, rec["id"], runner=_runner(calls), allowance=ALLOW, root=tmp_path)
    assert out["ok"] and out["jobs"] == ["4242"]
    assert calls == [[str(tmp_path / "hpc" / "sync"), "act", "submit", "hpc/campaign/hard.yaml",
                      "--stage", "pilot", "--indices", "0-3"]]
    ledger = json.loads((slot / rp.LEDGER_FILE).read_text())
    assert ledger["sent"] == 1 and ledger["charged"][0]["jobs"] == ["4242"]
    assert rp.read_packet(slot, rec["id"])["status"] == rp.SUBMITTED
    # A second submit of the same packet does nothing.
    again = rp.submit(slot, rec["id"], runner=_runner(calls), allowance=ALLOW, root=tmp_path)
    assert not again["ok"] and len(calls) == 1


def test_a_brief_without_a_ral_allowance_refuses_every_packet(tmp_path):
    slot = _slot(tmp_path)
    rec = _released(slot)
    calls = []
    out = rp.submit(slot, rec["id"], runner=_runner(calls), allowance=None, root=tmp_path)
    assert not out["ok"] and "grants no `ral` lane" in out["why"] and calls == []
    assert rp.read_packet(slot, rec["id"])["status"] == rp.REFUSED


def test_allowance_reads_the_brief_and_gpu_hours_defaults_to_zero():
    brief = _brief.parse(BRIEF.format(half="am", issue=ISSUE))["brief"]
    assert rp.allowance_of(brief) == {"packets": 2, "cpu-hours": 16, "gpu-hours": 0,
                                      "partitions": ["ral"]}
    no_ral = _brief.parse(BRIEF.format(half="am", issue=ISSUE).replace(
        "any local-dev ral", "any local-dev"))["brief"]
    assert rp.allowance_of(no_ral) is None


def test_an_unreadable_ledger_refuses_fail_closed(tmp_path):
    slot = _slot(tmp_path)
    rec = _released(slot)
    (slot / rp.LEDGER_FILE).write_text("{not json")
    calls = []
    with pytest.raises(rp.RalPacketError, match="unreadable"):
        rp.submit(slot, rec["id"], runner=_runner(calls), allowance=ALLOW, root=tmp_path)
    assert calls == []


_DRAW = """
import json, sys
sys.path.insert(0, sys.argv[1])
import _ral_packet as rp
slot, origin = sys.argv[2], sys.argv[3]
won = 0
for i in range(8):
    rec = {"id": f"{origin}-{i}", "origin": origin, "partition": "ral",
           "resources": {"cpus": 1}, "cpu_hours": 3, "gpu_hours": 0}
    won += rp.charge(slot, rec, {"packets": 100, "cpu-hours": 20, "gpu-hours": 0,
                                 "partitions": ["ral"]})["ok"]
print(won)
"""


def test_two_processes_on_one_ledger_cannot_exceed_the_allowance(tmp_path):
    """Adaptation and a Metabolism stand-in, in separate OS processes, race
    on one ledger: 20 cpu-hours admit at most six 3-hour packets between them."""
    slot = _slot(tmp_path)
    phys = str(BRAIN / "agents" / "physiology")
    procs = [subprocess.Popen([sys.executable, "-c", _DRAW, phys, str(slot), origin],
                              stdout=subprocess.PIPE, text=True)
             for origin in ("adaptation", "metabolism")]
    won = [int(p.communicate(timeout=60)[0]) for p in procs]
    assert all(p.returncode == 0 for p in procs)
    ledger = json.loads((slot / rp.LEDGER_FILE).read_text())
    assert sum(won) == len(ledger["charged"]) == 6
    assert sum(c["cpu_hours"] for c in ledger["charged"]) <= 20
    assert len(ledger["refused"]) == 10
    assert {c["origin"] for c in ledger["charged"]} <= {"adaptation", "metabolism"}


# --- the scheduler read and the RAL reflex -----------------------------------------------------

SACCT = ("4242|RUNNING|gpu|billing=8,cpu=8,mem=32G,node=1|01:30:00|8\n"
         "4243|FAILED|ral|billing=4,cpu=4,mem=16G,node=1|00:10:00|4\n")


def _submitted(slot: Path, jobs=("4242", "4243")) -> None:
    rec = _released(slot)
    out = rp.submit(slot, rec["id"], allowance=ALLOW, root=slot,
                    runner=lambda argv, cwd: (0, "".join(f"Submitted batch job {j}\n"
                                                         for j in jobs)))
    assert out["ok"], out


def test_the_scheduler_read_is_filtered_bounded_and_read_only(tmp_path, monkeypatch):
    monkeypatch.delenv("PYAUTO_RAL_PROBE", raising=False)
    monkeypatch.setenv("PYAUTO_RAL_SSH_HOST", "example-ral")
    slot = _slot(tmp_path)
    counters: dict = {}
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout=SACCT, stderr="")

    # No submitted packet: no call.
    assert _ral_steer.ral_jobs_read(slot, counters, NOW, tmp_path, run=run) is None
    _submitted(slot)
    out = _ral_steer.ral_jobs_read(slot, counters, NOW, tmp_path, run=run)
    [argv] = calls
    assert argv[:6] == ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "example-ral"]
    assert argv[6:] == ["sacct", "-n", "-P", "-X", "-j", "4242,4243",
                        f"--format={_ral_steer.SACCT_FORMAT}"]
    assert not {"scancel", "sbatch", "hold", "release", "requeue", "update"} & set(argv)
    assert [j["job"] for j in out["jobs"]] == ["4242", "4243"]
    assert json.loads((slot / rp.JOBS_FILE).read_text())["jobs"][0]["hours"] == 1.5
    # At most one read every 15 minutes.
    assert _ral_steer.ral_jobs_read(slot, counters, NOW + _dt.timedelta(minutes=14),
                                    tmp_path, run=run) is None
    assert _ral_steer.ral_jobs_read(slot, counters, NOW + _dt.timedelta(minutes=15),
                                    tmp_path, run=run) is not None
    assert len(calls) == 2
    # Off under the suite's probe switch.
    monkeypatch.setenv("PYAUTO_RAL_PROBE", "off")
    assert _ral_steer.ral_jobs_read(slot, {}, NOW, tmp_path, run=run) is None
    assert len(calls) == 2


def test_the_ral_reflex_reports_a_cpu_array_on_gpu_a_failure_and_burn(tmp_path):
    slot = _slot(tmp_path)
    _submitted(slot)
    (slot / rp.JOBS_FILE).write_text(json.dumps({
        "read_at": "2026-11-04T09:30:00Z", "jobs": _ral_steer.parse_sacct(SACCT)}))
    found = _reflexes.tick_anomalies({"action": "ticked"}, {}, {}, {}, NOW, slot=slot)
    subjects = {a["subject"] for a in found if a["reflex"] == "ral-breach"}
    assert {"cpu-on-gpu:4242", "failed:4243", "burn:insight-hard-phase1-pilot:cpu"} <= subjects
    line = next(a["line"] for a in found if a["subject"] == "cpu-on-gpu:4242")
    assert "CPU work (no gres) on partition `gpu`" in line and line.endswith("Report only.")
    # A gres job on gpu is not a breach.
    (slot / rp.JOBS_FILE).write_text(json.dumps({"read_at": "2026-11-04T09:30:00Z", "jobs": [
        {"job": "4242", "state": "RUNNING", "partition": "gpu",
         "tres": "cpu=8,gres/gpu=1", "hours": 0.1, "cpus": 8, "gpus": 1}]}))
    assert not [a for a in _reflexes._ral_breach(slot) if a["subject"].startswith("cpu-on")]
    assert "ral-breach" in att.NEVER_ATTENDED and "ral-breach" not in att.ATTENTION_REFLEXES


# --- the worker template and the real submit session ---------------------------------------

def test_the_worker_template_parks_a_packet_and_never_submits(tmp_path):
    text = orch.CAMPAIGN_WORKER_TEMPLATE.read_text()
    assert "packet deferred to phase 5" not in text
    assert "{ral_packet} park --origin adaptation" in text
    assert "`- status: awaiting-compute-go` then `- packet: <packet id>`" in text
    assert "never submit compute" in text


def test_the_real_submit_session_runs_only_the_packet_cli(tmp_path):
    seen = []

    def run(argv, **kw):
        seen.append(argv)
        return SimpleNamespace(returncode=0, stdout="backgrounded · c0ffee00\n", stderr="")

    sp = orch.RealSpawner(tmp_path / "brief.md", "auto", run=run)
    slot = _slot(tmp_path)
    got = sp.spawn_packet("insight-hard-phase1-pilot", slot)
    assert got["agent_id"] == "c0ffee00"
    argv = next(a for a in seen if "--bg" in a)
    assert "ral-packet:insight-hard-phase1-pilot" in argv
    prompt = argv[-1]
    assert f"--slot {slot} submit insight-hard-phase1-pilot" in prompt
    assert "Never run `sbatch`" in prompt and "Never hold, cancel or" in prompt


# --- the end-to-end witness: a fake shift ---------------------------------------------------

ROW = """\
## {slug}
- adaptation-step: insight/hard/phase1
- issued: 2026-11-04
- session: shift worker shift (fake)
- status: awaiting-compute-go
- packet: {packet}
- prompt: active/{slug}.md
"""


class RalStepSpawner:
    """A campaign step worker stub for a RAL step: it parks the packet
    through `bin/ral_packet.py park` (with the shift session's env), queues
    the step prompt and row through the ledger and writes `.done`. Submit
    sessions are the dry shift's (`FakeSpawner.spawn_packet`)."""

    def __init__(self, mind: Path, brief: Path):
        self.mind, self.brief = mind, brief
        self.calls, self.closeouts, self.packets = [], [], []

    def spawn(self, task, prompt_path, lease_dir, campaign=None, **_kw):
        self.calls.append((task, campaign))
        slug = campaign["slug"]
        env = {**dict(__import__("os").environ),
               "PYAUTO_SHIFT_LEDGER_DIR": str(Path(lease_dir).parent / mw.LEDGER_DIR)}
        res = subprocess.run(
            [sys.executable, str(CLI), "park", "--origin", "adaptation", "--task", task,
             "--producer", PRODUCER, "--commit", "abc1234", "--campaign",
             "hpc/campaign/hard.yaml", "--stage", "pilot", "--indices", "0-3",
             "--partition", "ral", "--cpus", "4", "--time", "02:00:00", "--cpu-hours", "8",
             "--rule", "every pilot fit recovers the truth", "--row", slug,
             "--prompt", f"active/{slug}.md", "--brief", str(self.brief)],
            capture_output=True, text=True, env=env)
        assert res.returncode == 0, res.stderr
        packet = f"{task}-pilot"
        self.packets.append(packet)
        ledger = Path(lease_dir).parent / mw.LEDGER_DIR
        lm = mw._ledger_merge(self.mind)
        for op in ({"op": "write", "path": f"active/{slug}.md", "task": task,
                    "text": f"# Adaptation step {task}\n\nType: experiment\n"
                            f"Target: {PRODUCER}\nConsequence: judge\n"
                            "Witness: pending — RAL packet\n\nRAL packet\n"},
                   {"op": "append", "path": "active.md", "task": task,
                    "text": "\n" + ROW.format(slug=slug, packet=packet)}):
            assert mw.validate_op(op, lm) == [], op
            mw.queue_op(ledger, op)
        Path(lease_dir, f"{task}.proof.md").write_text(f"#### {task} — RAL packet {packet}\n")
        Path(lease_dir, f"{task}.done").write_text(f"RAL packet {packet} awaiting-compute-go\n")
        return {"pid": 0, "session_id": None, "worktree": None}

    def spawn_packet(self, packet_id, slot):
        return orch.FakeSpawner().spawn_packet(packet_id, slot)

    def spawn_closeout(self, task, pr_url, prompt_path, lease_dir, **_kw):
        self.closeouts.append((task, pr_url))
        return {"pid": 0, "agent_id": "c0ffee00"}

    def pr_state(self, url):
        return None

    def pr_files(self, url):
        return None


@sf.needs_ledger_merge
def test_witness_a_packet_parks_goes_submits_finishes_and_resumes(tmp_path, monkeypatch):
    """The phase 5 Witness, as a fake shift: a RAL campaign step parks its
    packet; the human's `/go` comment releases it; the submit session's fake
    `act submit` lands in `actions.log` and the allowance is charged; the
    row moves to `awaiting-ral-witness`; `finish` returns the result as the
    task's `Witness:`, moves the row to its ship step and resumes the
    campaign (no-PR path); an over-allowance packet is refused before any
    submit and digested. No RAL job is submitted."""
    monkeypatch.setenv(orch.FAKE_ENV, "1")
    monkeypatch.setenv(orch.MENTION_ENV, LOGIN)
    bare, canon = sf.ledger_mind(tmp_path, monkeypatch)
    (canon / "repos.yaml").write_text(tse.REPOS_YAML)
    (canon / "active.md").write_text("# Active\n")
    (canon / "queue.md").write_text("# Queue\n")
    sf.push(canon)
    tpa._board(tmp_path / "PyAutoPulse", [tpa._camp("tools")], [], {})
    tpa._board(tmp_path / "PyAutoInsight", [tpa._camp("hard")], [tpa._task("phase1", "hard")],
               {"phase1": "```yaml\n" + yaml.safe_dump({"card": RAL_CARD}) + "```\n\n"
                          f"Target: {PRODUCER}\n\n# Phase 1\n\nNeeds RAL.\n"})
    brief = tmp_path / "shift.md"
    brief.write_text(BRIEF.format(half="am", issue=ISSUE))
    home = tmp_path / "home"
    sp = RalStepSpawner(canon, brief)
    gh = FakeGitHub()

    def tick(minutes, b=brief):
        gh.now = NOW + _dt.timedelta(minutes=minutes)
        return orch.tick(b, canon, home=home, now=gh.now, spawner=sp, agents=tse._Agents(),
                         health=lambda u: "HEALTHY", tokens=lambda sid: 0, github=gh,
                         whoami=lambda: BOT, pr_state=lambda u: None,
                         poster=lambda i, b: {"posted": False, "retry": False, "error": "x"})

    # 1. The step is picked and parks its packet; nothing is submitted.
    r = tick(0)
    assert [s["task"] for s in r["spawned"]] == ["insight-hard-phase1"], r
    slot = orch.slot_dir(brief, home)
    [pid] = sp.packets
    assert rp.read_packet(slot, pid)["status"] == rp.AWAITING_GO
    assert not (slot / rp.FAKE_HPC_DIR).exists()

    # 2. Reaped; the row lands on Mind origin/main parked on the packet.
    tick(1)
    active = git(canon, "show", "origin/main:active.md").stdout
    assert f"- status: awaiting-compute-go\n- packet: {pid}\n" in active
    # (The watcher's checkout is never pulled mid-shift; a /prm session's
    # fresh clone of Mind sees the row.)
    prm = sf.clone(bare, tmp_path / "prm" / "PyAutoMind")
    [row] = pa.status(prm)
    assert row["packet"] == pid and "waits for the human's /go" in pa.step_row_reason(row)

    # 3. The human's /go: the tick records it and starts the submit session,
    #    whose fake `act submit` is logged and charged.
    gh.add(LOGIN, f"/go {pid}", minutes=2)
    # A second packet (a bigger draw) parks meanwhile: waiting on its /go,
    # it keeps the shift open.
    big, _ = rp.park(slot, **{**PACKET, "task": "pulse-tools-measure", "cpu_hours": 10,
                              "brief": str(brief)})
    r = tick(3)
    assert r["commands"][0]["ack"].startswith(f"go recorded for packet `{pid}`")
    assert [s["packet"] for s in r["packet_sessions"]] == [pid]
    rec = rp.read_packet(slot, pid)
    assert rec["status"] == rp.SUBMITTED and rec["jobs"] == ["9000000"]
    [log] = (slot / rp.FAKE_HPC_DIR / "campaign" / "hard" / "actions.log").read_text().splitlines()
    line = json.loads(log)
    assert line["action"] == "submit" and line["args"] == [
        "hpc/campaign/hard.yaml", "--stage", "pilot", "--indices", "0-3"] and line["exit"] == 0
    ledger = json.loads((slot / rp.LEDGER_FILE).read_text())
    assert rp.used(ledger) == {"packets": 1, "cpu-hours": 8.0, "gpu-hours": 0.0}
    assert ledger["sent"] == 1
    tick(4)   # the row move is committed by the one Mind writer
    active = git(canon, "show", "origin/main:active.md").stdout
    assert f"- status: awaiting-ral-witness\n- packet: {pid}\n" in active

    # 4. An over-allowance packet: refused before any submit, and digested.
    gh.add(LOGIN, f"/go {big['id']}", minutes=5)
    tick(6)
    assert rp.read_packet(slot, big["id"])["status"] == rp.REFUSED
    assert len((slot / rp.FAKE_HPC_DIR / "campaign" / "hard" / "actions.log").read_text()
               .splitlines()) == 1
    lines = _digest.ral_packet_lines(slot)
    assert any(x.startswith(f"- `{big['id']}` refused before any submit: cpu-hours 8 charged "
                            "+ 10 estimated > 16 allowed") for x in lines), lines
    digest = _digest.build(_brief.parse(brief.read_text())["brief"], slot,
                           orch.read_counters(slot), mind=canon, health=lambda u: "HEALTHY")
    assert "- packets-sent: 1" in digest and "### RAL packets" in digest

    # 5. The result comes back: Witness, ship step, and the campaign resumes.
    git(prm, "pull", "-q", "--ff-only", "origin", "main")
    fgh = tse.FakeGh()
    out = rp.finish(slot, pid, "pilot passed: 4 of 4 fits within 2 sigma", mind=prm,
                    gh=fgh, body_dir=tmp_path / "bodies")
    assert out["ok"], out
    res = out["resume"]
    assert res["ok"], res
    [(argv, stdin)] = fgh.calls          # one dispatch, no PR read
    assert argv[3] == "repos/example-org/PyAutoInsight/dispatches"
    assert json.loads(stdin)["client_payload"]["packet"] == pid
    assert res["close"].startswith("python3 scripts/lifecycle.py close insight-hard-phase1-")
    assert "--pr" not in res["close"]
    tick(7)
    active = git(canon, "show", "origin/main:active.md").stdout
    assert f"- status: {rp.SHIP_STEP}\n- packet: {pid}\n" in active
    slug = row["slug"]
    prompt = git(canon, "show", f"origin/main:active/{slug}.md").stdout
    assert f"Witness: pilot passed: 4 of 4 fits within 2 sigma (RAL packet {pid})" in prompt

    # 6. No real scheduler call anywhere: the only act was the fake log line.
    assert not (slot / rp.JOBS_FILE).exists()
