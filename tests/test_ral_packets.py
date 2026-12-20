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
submitted and no ssh is made (the one contract test runs a producer's
`hpc/sync` against a stub `ssh` and a stub `sbatch`, and only when
`PYAUTO_PRODUCER_HPC_SYNC` names one).
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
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
CAMPAIGN = "hpc/campaign/hard.yaml"
CAMPAIGN_YAML = """\
campaign: hard
stages:
  pilot:
    script: batch_cpu/submit_pilot
    partition: ral
    resources: {cpus: 4, time: "02:00:00"}
  full:
    script: batch_cpu/submit_full
    partition: ral
    resources: {cpus: 4, time: "02:00:00"}
  a100:
    script: batch_gpu/submit_a100
    partition: gpu
    resources: {cpus: 4, time: "02:00:00", gres: "gpu:1"}
"""
PACKET = dict(origin="adaptation", task="insight-hard-phase1", producer=PRODUCER,
              commit="", campaign=CAMPAIGN, stage="pilot",
              indices="0-3", partition="ral", resources={"cpus": "4", "time": "02:00:00"},
              cpu_hours=8, rule="every pilot fit recovers the truth within 2 sigma")
GPU = dict(stage="a100", partition="gpu", resources={"cpus": "4", "time": "02:00:00",
                                                     "gres": "gpu:1"},
           cpu_hours=0, gpu_hours=2)


def _commit(repo: Path, msg: str) -> str:
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q",
        "-m", msg)
    return git(repo, "rev-parse", "HEAD").stdout.strip()


def _producer(root: Path) -> tuple[Path, str]:
    """A producer checkout at `root/<PRODUCER>` with the campaign YAML."""
    prod = root / PRODUCER
    if not (prod / ".git").exists():
        (prod / "hpc" / "campaign").mkdir(parents=True)
        git(prod, "init", "-q", "-b", "main")
        (prod / CAMPAIGN).write_text(CAMPAIGN_YAML)
        _commit(prod, "seed")
    return prod, git(prod, "rev-parse", "HEAD").stdout.strip()


class Env(SimpleNamespace):
    """A slot and a producer checkout: `park` and `submit` against them."""

    def park(self, **over):
        return rp.park(self.slot, root=self.prod, **{**PACKET, "commit": self.head, **over})

    def released(self, **over) -> dict:
        rec, _ = self.park(**over)
        ok, ack = rp.record_go(self.slot, rec["id"], LOGIN, "2026-11-04T09:00:00Z")
        assert ok, ack
        return rp.read_packet(self.slot, rec["id"])

    def submit(self, pid, runner=None, **kw):
        return rp.submit(self.slot, pid, runner=runner or _runner([]), root=self.prod, **kw)


def _env(tmp_path: Path, allowance: dict | None = ALLOW) -> Env:
    slot = tmp_path / "home" / "slot"
    slot.mkdir(parents=True)
    prod, head = _producer(tmp_path)
    if allowance is not False:
        rp.snapshot_allowance(slot, allowance, "test brief")
    return Env(slot=slot, prod=prod, head=head)


def _runner(calls: list):
    def run(argv, cwd=None):
        calls.append(list(argv))
        return 0, "Submitted batch job 4242\n"
    return run


# --- park --------------------------------------------------------------------------------

@pytest.mark.parametrize("partition", ["gpu", "ral,gpu", "gpu,ral"])
@pytest.mark.parametrize("gres", [None, "none", "gpu:0"])
def test_park_refuses_a_cpu_array_on_any_gpu_partition(tmp_path, partition, gres):
    """No gres, `gres: none` and `gres: gpu:0` are all CPU work (finding 3)."""
    e = _env(tmp_path)
    res = {"cpus": "4", **({"gres": gres} if gres is not None else {})}
    with pytest.raises(rp.RalPacketError, match="CPU arrays never go on gpu"):
        e.park(partition=partition, resources=res, gpu_hours=1)
    assert not (e.slot / rp.PACKETS_DIR / "insight-hard-phase1-pilot.json").exists()


def test_a_gpu_partition_needs_a_batch_gpu_script(tmp_path):
    rec = {"partition": "gpu", "resources": {"gres": "gpu:a100:2"}}
    assert not rp.cpu_on_gpu(rec["partition"], rec["resources"])
    assert not rp.cpu_on_gpu("gpu", rec["resources"], "batch_gpu/submit_a100")
    assert rp.cpu_on_gpu("gpu", rec["resources"], "batch_cpu/submit_pilot")
    assert rp.cpu_on_gpu("gpu", rec["resources"], "")
    assert not rp.gpu_gres({"gres": "gpu:0"}) and not rp.gpu_gres({"gres": "gpu:a100:0"})


def test_park_writes_the_packet_and_the_text_to_post(tmp_path):
    e = _env(tmp_path)
    rec, text = e.park()
    assert rec["id"] == "insight-hard-phase1-pilot" and rec["status"] == rp.AWAITING_GO
    assert rec["commit"] == e.head and rec["script"] == "batch_cpu/submit_pilot"
    assert rp.read_packet(e.slot, rec["id"])["rule"] == PACKET["rule"]
    first = text.splitlines()[0]
    assert orch._parse_command(text) is None and not first.startswith("/")
    assert "`/go insight-hard-phase1-pilot`" in text
    assert "hpc/sync act submit hpc/campaign/hard.yaml --stage pilot --indices 0-3" in text
    assert f"- digest: `{rec['digest'][:8]}`" in text
    ledger = json.loads((e.slot / rp.LEDGER_FILE).read_text())
    assert ledger["parked"] == {rec["id"]: rec["digest"]}
    assert (e.slot / rp.PACKETS_DIR / "insight-hard-phase1-pilot.md").read_text() == text
    # Pilot and full run are separate packets (separate stages), each with its own go.
    full, _ = e.park(kind="full", stage="full", indices="")
    assert full["id"] == "insight-hard-phase1-full" and full["digest"] != rec["digest"]
    with pytest.raises(rp.RalPacketError, match="already exists"):
        e.park()


def test_park_needs_a_stage_and_reads_it_from_the_campaign_yaml(tmp_path):
    e = _env(tmp_path)
    with pytest.raises(rp.RalPacketError, match="stage: missing"):
        e.park(stage="")
    with pytest.raises(rp.RalPacketError, match="has no stage `nope`"):
        e.park(stage="nope")
    with pytest.raises(rp.RalPacketError, match=r"resources disagree.*cpus \(8 here, 4 in"):
        e.park(resources={"cpus": "8", "time": "02:00:00"})
    with pytest.raises(rp.RalPacketError, match="resources disagree.*time"):
        e.park(resources={"cpus": "4"})
    with pytest.raises(rp.RalPacketError, match="not the YAML stage's `ral`"):
        e.park(partition="gpu", resources={"cpus": "4", "time": "02:00:00", "gres": "gpu:1"},
               gpu_hours=1)
    with pytest.raises(rp.RalPacketError, match="must be a path inside"):
        e.park(campaign="../elsewhere.yaml")
    with pytest.raises(rp.RalPacketError, match="not the packet's commit deadbee"):
        e.park(commit="deadbee")


def test_park_refuses_a_zero_estimate(tmp_path):
    e = _env(tmp_path)
    with pytest.raises(rp.RalPacketError, match="cpu_hours: a CPU packet needs an estimate"):
        e.park(cpu_hours=0)
    with pytest.raises(rp.RalPacketError, match="gpu_hours: a GPU packet needs an estimate"):
        e.park(**{**GPU, "gpu_hours": 0})


def test_charge_judges_a_zero_estimate_and_gpu_against_the_allowance(tmp_path):
    """The charge refuses a zero estimate itself, any gres packet when
    `gpu-hours` is 0, and a GPU packet off the allowance's partitions."""
    led = {"charged": [], "refused": []}
    gpu = {"id": "g", "partition": "gpu", "script": "batch_gpu/x",
           "resources": {"gres": "gpu:1"}, "gpu_hours": 0}
    allow = {**ALLOW, "gpu-hours": 4, "partitions": ["ral", "gpu"]}
    assert "needs an estimate above 0" in rp._over(gpu, allow, led)
    assert "grants 0 gpu-hours" in rp._over({**gpu, "gpu_hours": 1}, ALLOW, led)
    assert "not the allowance's `ral`" in rp._over(
        {**gpu, "gpu_hours": 1}, {**ALLOW, "gpu-hours": 4}, led)
    assert rp._over({**gpu, "gpu_hours": 1}, allow, led) == ""
    cpu = {"id": "c", "partition": "ral", "script": "batch_cpu/x", "resources": {},
           "cpu_hours": 0}
    assert "needs an estimate above 0" in rp._over(cpu, ALLOW, led)


def test_a_gpu_packet_needs_gpu_hours_and_the_gpu_partition_in_the_allowance(tmp_path):
    e = _env(tmp_path)
    with pytest.raises(rp.RalPacketError, match="must name the gpu partition"):
        e.park(resources={"cpus": "4", "time": "02:00:00", "gres": "gpu:1"}, gpu_hours=1)
    rec = e.released(**GPU)
    out = e.submit(rec["id"])
    assert not out["ok"] and "the allowance grants 0 gpu-hours" in out["why"]
    e2 = _env(tmp_path / "b", {**ALLOW, "gpu-hours": 4, "partitions": ["ral", "gpu"]})
    rec = e2.released(**GPU)
    assert e2.submit(rec["id"])["ok"]


# --- /go -----------------------------------------------------------------------------------

def test_go_parses_with_one_argument_only():
    assert orch._parse_command("/go insight-hard-phase1-pilot") == ("go",
                                                                    "insight-hard-phase1-pilot")
    assert orch._parse_command("/go a b") is None
    assert "go" in orch.COMMANDS and "go" not in att.ALLOWED_COMMANDS


def test_go_on_an_unknown_or_already_released_packet_does_nothing(tmp_path):
    e = _env(tmp_path)
    counters = {"commands": []}
    ack = orch._apply_command(e.slot, counters, "go", "no-such-packet", LOGIN, "t", ctx={})
    assert ack == "ignored: no packet `no-such-packet` in this shift"
    assert "packet_go" not in counters
    rec, _ = e.park()
    ack = orch._apply_command(e.slot, counters, "go", rec["id"], LOGIN, "t", ctx={})
    assert ack.startswith(f"go recorded for packet `{rec['id']}` (digest `{rec['digest'][:8]}`)")
    assert counters["packet_go"][rec["id"]] == {"by": LOGIN, "at": "t", "digest": rec["digest"]}
    again = orch._apply_command(e.slot, counters, "go", rec["id"], LOGIN, "t2", ctx={})
    assert again.startswith("ignored:") and "go-received" in again
    assert rp.read_packet(e.slot, rec["id"])["go"] == {"by": LOGIN, "at": "t",
                                                       "digest": rec["digest"]}


def test_go_refuses_a_packet_whose_digest_was_edited_after_park(tmp_path):
    e = _env(tmp_path)
    rec, _ = e.park()
    path = rp.packet_path(e.slot, rec["id"])
    path.write_text(json.dumps({**rec, "digest": "0" * 64}))
    ok, ack = rp.record_go(e.slot, rec["id"], LOGIN, "t")
    assert not ok and "changed after park" in ack
    assert rp.read_packet(e.slot, rec["id"])["status"] == rp.AWAITING_GO


def test_a_go_from_a_login_that_is_not_the_configured_one_is_ignored(tmp_path, monkeypatch):
    import test_orchestrator_dispatch as d  # noqa: E402
    import test_orchestrator_steering as st  # noqa: E402
    mind, brief, home, slot = st._shift(tmp_path, monkeypatch)
    claude, gh = d.FakeClaude(), FakeGitHub()
    st._tick(brief, mind, home, 0, claude, gh)
    prod, head = _producer(tmp_path)
    rec, _ = rp.park(slot, root=prod, **{**PACKET, "commit": head})
    gh.add("someone-else", f"/go {rec['id']}", 1)
    gh.add(BOT, f"/go {rec['id']}", 1)
    r = st._tick(brief, mind, home, 3, claude, gh)
    assert "commands" not in r
    assert rp.read_packet(slot, rec["id"])["status"] == rp.AWAITING_GO
    assert "packet_go" not in orch.read_counters(slot)


def test_the_status_comment_help_names_go():
    import _watch  # noqa: E402
    assert "`/go <packet>`" in _watch.COMMAND_HELP


# --- submit and the allowance ----------------------------------------------------------------

def test_submit_runs_only_for_a_released_packet_and_charges_first(tmp_path):
    e = _env(tmp_path)
    rec, _ = e.park()
    calls = []
    out = e.submit(rec["id"], _runner(calls))
    assert not out["ok"] and "only a packet the human released" in out["why"] and calls == []
    rp.record_go(e.slot, rec["id"], LOGIN, "t")
    out = e.submit(rec["id"], _runner(calls))
    assert out["ok"] and out["jobs"] == ["4242"]
    assert calls == [[str(e.prod / "hpc" / "sync"), "act", "submit", CAMPAIGN,
                      "--stage", "pilot", "--indices", "0-3"]]
    ledger = json.loads((e.slot / rp.LEDGER_FILE).read_text())
    assert ledger["sent"] == 1 and ledger["charged"][0]["jobs"] == ["4242"]
    assert rp.read_packet(e.slot, rec["id"])["status"] == rp.SUBMITTED
    # A second submit of the same packet does nothing.
    again = e.submit(rec["id"], _runner(calls))
    assert not again["ok"] and len(calls) == 1


def test_a_brief_without_a_ral_allowance_refuses_every_packet(tmp_path):
    e = _env(tmp_path, None)
    rec = e.released()
    calls = []
    out = e.submit(rec["id"], _runner(calls))
    assert not out["ok"] and "grants no `ral` lane" in out["why"] and calls == []
    assert rp.read_packet(e.slot, rec["id"])["status"] == rp.REFUSED


def test_no_allowance_snapshot_refuses(tmp_path):
    e = _env(tmp_path, False)
    rec = e.released()
    out = e.submit(rec["id"])
    assert not out["ok"] and "no allowance snapshot" in out["why"]


def test_the_allowance_snapshot_is_taken_once(tmp_path):
    e = _env(tmp_path)
    assert not rp.snapshot_allowance(e.slot, {**ALLOW, "cpu-hours": 9999}, "a worker")
    ledger = json.loads((e.slot / rp.LEDGER_FILE).read_text())
    assert ledger["allowance"]["cpu-hours"] == 16 and ledger["allowance_from"] == "test brief"


def test_the_allowance_is_the_shift_briefs_never_a_brief_a_packet_names(tmp_path, monkeypatch):
    """Finding 1, through the real route: the tick's snapshot of the shift
    brief, then `FakeSpawner.spawn_packet` running the packet CLI in a
    subprocess. A packet naming a generous brief of its own is still judged
    against the shift's 16 cpu-hours."""
    monkeypatch.setenv("PYAUTO_ROOT", str(tmp_path))
    e = _env(tmp_path, False)
    brief = _brief.parse(BRIEF.format(half="am", issue=ISSUE))["brief"]
    assert _ral_steer.snapshot_allowance(e.slot, brief, NOW)
    generous = tmp_path / "generous.md"
    generous.write_text(BRIEF.format(half="am", issue=ISSUE).replace("cpu-hours: 16",
                                                                     "cpu-hours: 9999"))
    rec = e.released(cpu_hours=20)
    path = rp.packet_path(e.slot, rec["id"])
    path.write_text(json.dumps({**rec, "brief": str(generous)}))
    got = orch.FakeSpawner().spawn_packet(rec["id"], e.slot)
    assert got["exit"] == 1
    after = rp.read_packet(e.slot, rec["id"])
    assert after["status"] == rp.REFUSED and "20 estimated > 16 allowed" in after["refusal"]
    assert not (e.slot / rp.FAKE_HPC_DIR).exists()


def test_a_packet_edited_after_park_is_refused_at_submit(tmp_path):
    e = _env(tmp_path)
    rec = e.released()
    path = rp.packet_path(e.slot, rec["id"])
    path.write_text(json.dumps({**rec, "indices": "0-99"}))
    calls = []
    out = e.submit(rec["id"], _runner(calls))
    assert not out["ok"] and "changed after park" in out["why"] and calls == []
    assert rp.read_packet(e.slot, rec["id"])["status"] == rp.REFUSED


def test_a_campaign_yaml_edited_after_park_is_refused_at_submit(tmp_path):
    e = _env(tmp_path)
    rec = e.released()
    (e.prod / CAMPAIGN).write_text(CAMPAIGN_YAML.replace("submit_pilot", "submit_other"))
    calls = []
    out = e.submit(rec["id"], _runner(calls))
    assert not out["ok"] and calls == []
    assert "script changed" in out["why"] or "changed after park" in out["why"]
    # A YAML change that keeps the stage's fields still changes the digest.
    e2 = _env(tmp_path / "b")
    rec = e2.released()
    (e2.prod / CAMPAIGN).write_text(CAMPAIGN_YAML + "# edited\n")
    out = e2.submit(rec["id"], _runner(calls))
    assert not out["ok"] and "changed after park" in out["why"] and calls == []


def test_a_producer_head_that_moved_after_park_is_refused_at_submit(tmp_path):
    e = _env(tmp_path)
    rec = e.released()
    (e.prod / "README.md").write_text("moved\n")
    _commit(e.prod, "move")
    calls = []
    out = e.submit(rec["id"], _runner(calls))
    assert not out["ok"] and "not the packet's commit" in out["why"] and calls == []


def test_submit_refuses_a_digest_the_watcher_did_not_record(tmp_path):
    e = _env(tmp_path)
    rec = e.released()
    (e.slot / rp.COUNTERS_FILE).write_text(json.dumps(
        {"packet_go": {rec["id"]: {"digest": "f" * 64}}}))
    out = e.submit(rec["id"])
    assert not out["ok"] and "recorded by the watcher" in out["why"]


def test_an_unreadable_ledger_refuses_fail_closed(tmp_path):
    e = _env(tmp_path)
    rec = e.released()
    (e.slot / rp.LEDGER_FILE).write_text("{not json")
    calls = []
    with pytest.raises(rp.RalPacketError, match="unreadable"):
        e.submit(rec["id"], _runner(calls))
    assert calls == []


def test_allowance_reads_the_brief_and_gpu_hours_defaults_to_zero():
    brief = _brief.parse(BRIEF.format(half="am", issue=ISSUE))["brief"]
    assert rp.allowance_of(brief) == {"packets": 2, "cpu-hours": 16, "gpu-hours": 0,
                                      "partitions": ["ral"]}
    no_ral = _brief.parse(BRIEF.format(half="am", issue=ISSUE).replace(
        "any local-dev ral", "any local-dev"))["brief"]
    assert rp.allowance_of(no_ral) is None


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
    slot = tmp_path / "slot"
    slot.mkdir()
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


# --- a failed submit keeps its jobs ------------------------------------------------------------

def test_a_failed_submit_keeps_the_job_ids_it_printed(tmp_path):
    e = _env(tmp_path)
    rec = e.released()
    out = e.submit(rec["id"], lambda argv, cwd: (
        3, "Submitted batch job 4242\nSubmitted batch job 4243\nERROR: the action ran (exit 0) "
           "but this line could not be appended\n"))
    assert not out["ok"] and out["jobs"] == ["4242", "4243"] and "exited 3" in out["why"]
    after = rp.read_packet(e.slot, rec["id"])
    assert after["status"] == rp.FAILED and after["jobs"] == ["4242", "4243"]
    ledger = json.loads((e.slot / rp.LEDGER_FILE).read_text())
    assert ledger["charged"][0]["jobs"] == ["4242", "4243"] and ledger["sent"] == 1
    lines = rp.digest_lines(e.slot)
    assert any(x.startswith(f"- `{rec['id']}`: FAILED, jobs 4242, 4243 — ") and
               "could not be appended" in x for x in lines), lines
    # The scheduler read still follows a failed packet's jobs.
    calls = []
    os.environ.pop("PYAUTO_RAL_PROBE", None)
    try:
        os.environ["PYAUTO_RAL_SSH_HOST"] = "example-ral"
        _ral_steer.ral_jobs_read(e.slot, {}, NOW, tmp_path, run=lambda argv, **kw: (
            calls.append(argv), SimpleNamespace(returncode=0, stdout="", stderr=""))[1])
    finally:
        os.environ["PYAUTO_RAL_PROBE"] = "off"
        os.environ.pop("PYAUTO_RAL_SSH_HOST", None)
    assert calls and "4242,4243" in calls[0]


def test_exit_zero_with_no_job_id_is_a_failed_submit(tmp_path):
    e = _env(tmp_path)
    rec = e.released()
    out = e.submit(rec["id"], lambda argv, cwd: (0, "nothing useful\n"))
    assert not out["ok"] and "printed no job id" in out["why"]
    assert rp.read_packet(e.slot, rec["id"])["status"] == rp.FAILED
    assert json.loads((e.slot / rp.LEDGER_FILE).read_text()).get("sent", 0) == 0


def test_a_timed_out_submit_keeps_what_sbatch_printed(monkeypatch):
    def run(*a, **kw):
        raise subprocess.TimeoutExpired(a[0], 600, output=b"Submitted batch job 77\n")
    monkeypatch.setattr(rp.subprocess, "run", run)
    code, text = rp.real_runner(["hpc/sync"])
    assert code == 124 and rp._JOB_RE.findall(text) == ["77"]


# --- dead submit sessions ----------------------------------------------------------------------

class _Spawner:
    def __init__(self):
        self.calls = []

    def spawn_packet(self, pid, slot):
        self.calls.append(pid)
        return {"pid": 0, "agent_id": f"a{len(self.calls)}"}


def test_a_dead_submit_session_is_relaunched_then_the_packet_fails(tmp_path):
    e = _env(tmp_path)
    rec = e.released()
    counters, sp = {}, _Spawner()
    alive = {"v": False}

    def ended(r):
        return not alive["v"]

    assert len(_ral_steer.packet_sessions(e.slot, counters, sp, NOW, ended=ended)) == 1
    alive["v"] = True
    assert _ral_steer.packet_sessions(e.slot, counters, sp, NOW, ended=ended) == []
    assert _ral_steer.packet_sessions(e.slot, counters, sp, NOW, ended=lambda r: None) == []
    alive["v"] = False
    for _ in range(2):
        assert len(_ral_steer.packet_sessions(e.slot, counters, sp, NOW, ended=ended)) == 1
    assert len(sp.calls) == _ral_steer.SESSION_TRIES
    (e.slot / rp.PACKETS_DIR / f"{rec['id']}.submit.json").write_text(
        json.dumps({"packet": rec["id"], "exit": 2, "output": "usage: boom"}))
    assert rp.digest_lines(e.slot)[2].endswith("(submit session exit 2: usage: boom)")
    _ral_steer.packet_sessions(e.slot, counters, sp, NOW, ended=ended)
    after = rp.read_packet(e.slot, rec["id"])
    assert after["status"] == rp.FAILED and "in 3 tries" in after["error"]
    assert counters["packet_sessions"][rec["id"]]["state"] == "gave-up"
    assert _ral_steer.waiting(e.slot) == []


def test_a_session_that_died_mid_submit_fails_the_packet_without_a_retry(tmp_path):
    e = _env(tmp_path)
    rec = e.released()
    counters, sp = {}, _Spawner()
    _ral_steer.packet_sessions(e.slot, counters, sp, NOW, ended=lambda r: False)
    with rp._locked(e.slot):
        r = rp.read_packet(e.slot, rec["id"])
        rp._set_status(r, rp.SUBMITTING, "t")
        rp._atomic_write(rp.packet_path(e.slot, rec["id"]), r)
    _ral_steer.packet_sessions(e.slot, counters, sp, NOW, ended=lambda r: True)
    after = rp.read_packet(e.slot, rec["id"])
    assert after["status"] == rp.FAILED and "mid-submit" in after["error"]
    assert len(sp.calls) == 1


def test_the_orchestrator_judges_a_packet_session_like_a_closeout():
    class A:
        def known(self):
            return True

        def state(self, aid):
            return {"live": "working", "gone": "done"}.get(aid)
    assert orch._packet_session_ended(A(), {"agent_id": "live"}) is False
    assert orch._packet_session_ended(A(), {"agent_id": "gone"}) is True
    assert orch._packet_session_ended(None, {"agent_id": "live"}) is None
    assert orch._packet_session_ended(A(), {"pid": 0}) is True


# --- finish ------------------------------------------------------------------------------------

def _out(e: Env, jobs=("4242",)) -> dict:
    rec = e.released()
    out = e.submit(rec["id"], lambda argv, cwd: (0, "".join(f"Submitted batch job {j}\n"
                                                            for j in jobs)))
    assert out["ok"], out
    return rp.read_packet(e.slot, rec["id"])


def _read(slot, rows):
    (slot / rp.JOBS_FILE).write_text(json.dumps({"read_at": "2026-11-04T10:00:00Z",
                                                 "jobs": rows}))


def test_finish_needs_every_job_completed_or_force(tmp_path, monkeypatch):
    e = _env(tmp_path)
    rec = _out(e, ("4242",))
    rec_meta = {**rec, "origin": "metabolism"}
    rp.packet_path(e.slot, rec["id"]).write_text(json.dumps(rec_meta))
    out = rp.finish(e.slot, rec["id"], "ok")
    assert not out["ok"] and "no scheduler read" in out["why"] and "--force" in out["why"]
    _read(e.slot, [{"job": "4242_0", "state": "COMPLETED"}, {"job": "4242_1", "state": "RUNNING"}])
    out = rp.finish(e.slot, rec["id"], "ok")
    assert not out["ok"] and "4242_1 is RUNNING" in out["why"]
    # --dry-run writes nothing.
    before = rp.packet_path(e.slot, rec["id"]).read_text()
    out = rp.finish(e.slot, rec["id"], "ok", dry_run=True, force=True)
    assert out["ok"] and rp.packet_path(e.slot, rec["id"]).read_text() == before
    assert not (e.slot / mw.LEDGER_DIR).exists()
    out = rp.finish(e.slot, rec["id"], "ok", force=True, by="example-human")
    after = rp.read_packet(e.slot, rec["id"])
    assert out["ok"] and after["status"] == rp.FINISHED
    assert after["forced"]["by"] == "example-human" and "RUNNING" in after["forced"]["why"]
    # A finished non-Adaptation packet has nothing to redo.
    again = rp.finish(e.slot, rec["id"], "ok")
    assert not again["ok"] and "nothing to redo" in again["why"]


def test_finish_reruns_only_the_resume_and_never_ok_without_a_mind(tmp_path, monkeypatch):
    e = _env(tmp_path)
    rec = _out(e)
    _read(e.slot, [{"job": "4242", "state": "COMPLETED"}])
    out = rp.finish(e.slot, rec["id"], "ok", mind=None)
    assert not out["ok"] and "--mind" in out["why"]
    calls = []

    def resume(step, mind, packet, **kw):
        calls.append((packet["status"], kw["dry_run"]))
        return {"ok": len(calls) > 1, "why": "dispatch failed", "step": step}
    monkeypatch.setattr(pa, "resume_packet", resume)
    out = rp.finish(e.slot, rec["id"], "ok", mind=tmp_path)
    assert not out["ok"] and "re-run `finish`" in out["why"]
    assert rp.read_packet(e.slot, rec["id"])["status"] == rp.FINISHED
    ops = len(list((e.slot / mw.LEDGER_DIR).glob("*")))
    out = rp.finish(e.slot, rec["id"], "", mind=tmp_path)
    assert out["ok"] and out["rerun"] and calls == [("finished", False), ("finished", False)]
    assert len(list((e.slot / mw.LEDGER_DIR).glob("*"))) == ops   # no second Witness/row op


# --- the scheduler read and the RAL reflex -----------------------------------------------------

SACCT = ("4242|RUNNING|gpu|billing=8,cpu=8,mem=32G,node=1|01:30:00|8|cpu=8,mem=32G,node=1\n"
         "4243|FAILED|ral|billing=4,cpu=4,mem=16G,node=1|00:10:00|4|cpu=4,mem=16G\n")


def _submitted(e: Env, jobs=("4242", "4243")) -> None:
    rec = e.released()
    out = e.submit(rec["id"], lambda argv, cwd: (0, "".join(f"Submitted batch job {j}\n"
                                                            for j in jobs)))
    assert out["ok"], out


def test_the_scheduler_read_is_filtered_bounded_and_read_only(tmp_path, monkeypatch):
    monkeypatch.delenv("PYAUTO_RAL_PROBE", raising=False)
    monkeypatch.setenv("PYAUTO_RAL_SSH_HOST", "example-ral")
    e = _env(tmp_path)
    counters: dict = {}
    calls, persisted = [], []

    def run(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout=SACCT, stderr="")

    def persist():
        persisted.append(dict(counters))

    # No submitted packet: no call.
    assert _ral_steer.ral_jobs_read(e.slot, counters, NOW, tmp_path, run=run) is None
    _submitted(e)
    # A malformed packet file never breaks the read.
    (e.slot / rp.PACKETS_DIR / "junk.json").write_text(json.dumps({"parked_at": 5}))
    (e.slot / rp.PACKETS_DIR / "other.json").write_text(json.dumps({"id": "x", "parked_at": 7}))
    out = _ral_steer.ral_jobs_read(e.slot, counters, NOW, tmp_path, run=run, persist=persist)
    [argv] = calls
    assert persisted and persisted[0]["ral_jobs_read_at"]   # the claim, saved before the ssh
    assert argv[:6] == ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "example-ral"]
    assert argv[6:] == ["sacct", "-n", "-P", "-X", "-j", "4242,4243",
                        f"--format={_ral_steer.SACCT_FORMAT}"]
    assert "ReqTRES" in _ral_steer.SACCT_FORMAT
    assert not {"scancel", "sbatch", "hold", "release", "requeue", "update"} & set(argv)
    assert [j["job"] for j in out["jobs"]] == ["4242", "4243"]
    assert json.loads((e.slot / rp.JOBS_FILE).read_text())["jobs"][0]["hours"] == 1.5
    # At most one read every 15 minutes.
    assert _ral_steer.ral_jobs_read(e.slot, counters, NOW + _dt.timedelta(minutes=14),
                                    tmp_path, run=run) is None
    assert _ral_steer.ral_jobs_read(e.slot, counters, NOW + _dt.timedelta(minutes=15),
                                    tmp_path, run=run) is not None
    assert len(calls) == 2
    # Off under the suite's probe switch.
    monkeypatch.setenv("PYAUTO_RAL_PROBE", "off")
    assert _ral_steer.ral_jobs_read(e.slot, {}, NOW, tmp_path, run=run) is None
    assert len(calls) == 2


def test_a_failing_scheduler_read_never_raises_into_the_tick(tmp_path, monkeypatch):
    import test_orchestrator_dispatch as d  # noqa: E402
    import test_orchestrator_steering as st  # noqa: E402
    mind, brief, home, slot = st._shift(tmp_path, monkeypatch)

    def boom(*a, **kw):
        raise RuntimeError("ssh exploded")
    monkeypatch.setattr(_ral_steer, "ral_jobs_read", boom)
    r = st._tick(brief, mind, home, 0, d.FakeClaude(), FakeGitHub())
    assert r["action"] == "ticked"
    assert "ssh exploded" in orch.read_counters(slot)["ral_jobs_read_error"]


def test_the_ral_reflex_reports_a_cpu_array_on_gpu_a_failure_and_burn(tmp_path):
    e = _env(tmp_path)
    slot = e.slot
    _submitted(e)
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


def test_a_pending_gpu_job_is_not_a_cpu_on_gpu_breach(tmp_path):
    """Finding 8: AllocTRES is empty while PENDING; ReqTRES (or the ledger's
    gres) decides, and a PENDING row with neither is skipped."""
    e = _env(tmp_path, {**ALLOW, "gpu-hours": 8, "partitions": ["ral", "gpu"]})
    rec = e.released(**GPU)
    assert e.submit(rec["id"], lambda argv, cwd: (0, "Submitted batch job 5000\n"))["ok"]
    rows = _ral_steer.parse_sacct(
        "5000|PENDING|gpu||00:00:00|0|billing=4,cpu=4,gres/gpu=1,mem=16G,node=1\n"
        "5001|PENDING|gpu||00:00:00|0|billing=4,cpu=4,mem=16G,node=1\n"
        "5002|PENDING|gpu||00:00:00|0\n"
        "5003|PENDING|gpu||00:00:00|0\n")
    assert rows[0]["req_tres"].endswith("node=1") and rows[2]["req_tres"] == ""
    led = json.loads((e.slot / rp.LEDGER_FILE).read_text())
    led["charged"][0]["jobs"] = ["5000", "5002"]
    (e.slot / rp.LEDGER_FILE).write_text(json.dumps(led))
    (e.slot / rp.JOBS_FILE).write_text(json.dumps({"read_at": "2026-11-04T09:30:00Z",
                                                   "jobs": rows}))
    flagged = {a["subject"] for a in _reflexes._ral_breach(e.slot)
               if a["subject"].startswith("cpu-on")}
    # 5000: ReqTRES asks a GPU; 5002: no ReqTRES, its packet's gres is gpu:1;
    # 5003: no ReqTRES and no packet, skipped; 5001 asked no GPU.
    assert flagged == {"cpu-on-gpu:5001"}


# --- the worker template and the real submit session ---------------------------------------

def test_the_worker_template_parks_a_packet_and_never_submits(tmp_path):
    text = orch.CAMPAIGN_WORKER_TEMPLATE.read_text()
    assert "packet deferred to phase 5" not in text
    assert "{ral_packet} park --origin adaptation" in text
    assert "--stage S" in text and "--brief" not in text
    assert "`- status: awaiting-compute-go` then `- packet: <packet id>`" in text
    assert "never submit compute" in text


def test_the_real_submit_session_runs_only_the_packet_cli(tmp_path):
    seen = []

    def run(argv, **kw):
        seen.append((argv, kw.get("env") or {}))
        return SimpleNamespace(returncode=0, stdout="backgrounded · c0ffee00\n", stderr="")

    sp = orch.RealSpawner(tmp_path / "brief.md", "auto", run=run)
    slot = tmp_path / "home" / "slot"
    slot.mkdir(parents=True)
    got = sp.spawn_packet("insight-hard-phase1-pilot", slot)
    assert got["agent_id"] == "c0ffee00"
    argv, env = next((a, e) for a, e in seen if "--bg" in a)
    assert "ral-packet:insight-hard-phase1-pilot" in argv
    settings = json.loads(argv[argv.index("--settings") + 1])
    assert settings["env"][_ral_steer.SUBMIT_SESSION_ENV] == "insight-hard-phase1-pilot"
    assert settings["env"]["PYAUTO_SHIFT_WORKER"] == "1"
    prompt = argv[-1]
    assert f"--slot {slot} submit insight-hard-phase1-pilot" in prompt
    assert "Never run `sbatch`" in prompt and "Never hold, cancel or" in prompt


# --- the Brain-to-producer contract ----------------------------------------------------------

_SSH = """#!/usr/bin/env bash
# A stub ssh: runs the remote command (the last argument) here, never on a host.
exec bash -c "${@: -1}"
"""
_SBATCH = """#!/usr/bin/env bash
# A stub sbatch: submits nothing, prints the line real sbatch prints.
n=$(cat "$STUB_SBATCH_COUNT" 2>/dev/null || echo 4100)
n=$((n + 1)); echo "$n" > "$STUB_SBATCH_COUNT"
echo "Submitted batch job $n"
"""


@pytest.mark.skipif(not os.environ.get("PYAUTO_PRODUCER_HPC_SYNC"),
                    reason="set PYAUTO_PRODUCER_HPC_SYNC to a producer's hpc/sync")
def test_contract_submit_argv_and_job_ids_against_a_producer_hpc_sync(tmp_path, monkeypatch):
    """Brain's `submit_argv` and job-id parsing against a real producer
    `hpc/sync`, copied into a tmp producer, with a stub `ssh` (runs the
    remote command locally) and a stub `sbatch` (prints a made-up job id)."""
    sync = Path(os.environ["PYAUTO_PRODUCER_HPC_SYNC"])
    e = _env(tmp_path)
    shutil.copy(sync, e.prod / "hpc" / "sync")
    (e.prod / "hpc" / "sync").chmod(0o755)
    for d in ("batch_cpu", "batch_gpu"):
        (e.prod / "hpc" / d).mkdir()
        (e.prod / "hpc" / d / "submit_pilot").write_text("#!/bin/bash\n")
    head = _commit(e.prod, "the sync under test")
    e.head = head
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, text in (("ssh", _SSH), ("sbatch", _SBATCH)):
        (stubs / name).write_text(text)
        (stubs / name).chmod(0o755)
    remote = tmp_path / "remote"
    (remote / "fakeproj" / "hpc" / "batch_cpu").mkdir(parents=True)
    monkeypatch.setenv("PATH", f"{stubs}:{os.environ['PATH']}")
    monkeypatch.setenv("HPC_HOST", "example-ral")
    monkeypatch.setenv("HPC_BASE", str(remote))
    monkeypatch.setenv("PROJECT_NAME", "fakeproj")
    monkeypatch.setenv("STUB_SBATCH_COUNT", str(tmp_path / "sbatch_count"))
    monkeypatch.delenv(rp.FAKE_ENV, raising=False)
    rec = e.released()
    out = rp.submit(e.slot, rec["id"], runner=rp.real_runner, root=e.prod)
    assert out["ok"], out
    assert out["jobs"] == ["4101"]
    [line] = (remote / "fakeproj" / "campaign" / "hard" / "actions.log").read_text().splitlines()
    logged = json.loads(line)
    assert logged["action"] == "submit" and logged["exit"] == 0
    assert logged["args"] == ["--stage=pilot", "--indices=0-3"]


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

    def __init__(self, mind: Path, brief: Path, head: str):
        self.mind, self.brief, self.head = mind, brief, head
        self.calls, self.closeouts, self.packets = [], [], []

    def spawn(self, task, prompt_path, lease_dir, campaign=None, **_kw):
        self.calls.append((task, campaign))
        slug = campaign["slug"]
        env = {**dict(__import__("os").environ),
               "PYAUTO_SHIFT_LEDGER_DIR": str(Path(lease_dir).parent / mw.LEDGER_DIR)}
        res = subprocess.run(
            [sys.executable, str(CLI), "park", "--origin", "adaptation", "--task", task,
             "--producer", PRODUCER, "--commit", self.head[:12], "--campaign",
             CAMPAIGN, "--stage", "pilot", "--indices", "0-3",
             "--partition", "ral", "--cpus", "4", "--time", "02:00:00", "--cpu-hours", "8",
             "--rule", "every pilot fit recovers the truth", "--row", slug,
             "--prompt", f"active/{slug}.md"],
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
    monkeypatch.setenv("PYAUTO_ROOT", str(tmp_path))   # the producer checkout's root
    prod, head = _producer(tmp_path)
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
    sp = RalStepSpawner(canon, brief, head)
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
    big, _ = rp.park(slot, root=prod, **{**PACKET, "commit": head,
                                         "task": "pulse-tools-measure", "cpu_hours": 10})
    r = tick(3)
    assert r["commands"][0]["ack"].startswith(f"go recorded for packet `{pid}`")
    assert [s["packet"] for s in r["packet_sessions"]] == [pid]
    rec = rp.read_packet(slot, pid)
    assert rec["status"] == rp.SUBMITTED and rec["jobs"] == ["9000000"]
    [log] = (slot / rp.FAKE_HPC_DIR / "campaign" / "hard" / "actions.log").read_text().splitlines()
    line = json.loads(log)
    assert line["action"] == "submit" and line["args"] == [
        CAMPAIGN, "--stage", "pilot", "--indices", "0-3"] and line["exit"] == 0
    # The go bound the parked digest, and the watcher kept it.
    assert orch.read_counters(slot)["packet_go"][pid]["digest"] == rec["digest"]
    assert f"(digest `{rec['digest'][:8]}`)" in r["commands"][0]["ack"]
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

    # 5. The result comes back once the scheduler read shows the job
    #    COMPLETED (here a stand-in read): Witness, ship step, and the
    #    campaign resumes.
    git(prm, "pull", "-q", "--ff-only", "origin", "main")
    fake_read = {"read_at": "2026-11-04T10:00:00Z", "host": "", "error": "",
                 "jobs": [{"job": "9000000", "state": "COMPLETED"}]}
    (slot / rp.JOBS_FILE).write_text(json.dumps(fake_read))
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

    # 6. No real scheduler call anywhere: the only act was the fake log line,
    #    and the jobs file is still the test's stand-in.
    assert json.loads((slot / rp.JOBS_FILE).read_text()) == fake_read
