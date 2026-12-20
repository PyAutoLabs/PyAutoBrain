#!/usr/bin/env python3
"""pyauto-brain ral-packet park|submit|finish|status — the one RAL packet path (phase 5).

    ral_packet.py park --origin adaptation --task <step> --producer <repo> --commit <sha>
                       --campaign <campaign.yaml> --stage S [--indices SPEC]
                       --partition ral [--cpus N --mem M --time T --array A
                       --throttle N --gres G] --cpu-hours H | --gpu-hours H
                       --rule "<pass/fail rule>" [--kind pilot|full]
                       [--row <active.md slug>] [--prompt active/<x>.md] [--id <packet id>]
    ral_packet.py submit <packet>      # the submit session, after the human's /go
    ral_packet.py finish <packet> --result "<what the run showed>" [--mind <path>]
                         [--force] [--dry-run]
    ral_packet.py status [--json]

`park` writes the packet `awaiting-compute-go` into the shift slot and prints
the text to post on the shift issue (also written beside it as `<id>.md`).
One packet is one `--stage` of the campaign YAML; the producer checkout's
HEAD must be `--commit`, and the partition and resources must equal the
YAML stage's. It refuses a CPU array on `gpu`, `ral,gpu` or `gpu,ral`, and
an estimate of 0. `submit` runs only for a packet the human released with
`/go <packet>` on the shift issue (the watcher records it, with the digest);
it refuses a packet or YAML changed since park, or a moved producer HEAD,
charges the allowance the watcher snapshotted from the shift brief first and
refuses an over-allowance packet before anything runs, then runs the
producer's `hpc/sync act submit` and nothing else. `finish` needs the latest
scheduler read to show every job COMPLETED (or `--force`, recorded); it
records the result as the task's `Witness:`, moves its step row to its ship
step through the shift's ledger and, for an Adaptation step, resumes the
campaign (no-PR path). Re-run on a finished Adaptation packet, it only
redoes the resume. `--dry-run` writes nothing.

There is no `go` verb here: a packet is released only by the human's `/go`
comment. Under `PYAUTO_ORCHESTRATOR_FAKE` the submit only appends a fake
`actions.log` line in the slot. The slot is `--slot`, else the parent of
`$PYAUTO_SHIFT_LEDGER_DIR` (set for every shift session).

Exit: 0 done; 1 refused (the reason is printed); 2 usage.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

BRAIN_HOME = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN_HOME / "agents"))
sys.path.insert(0, str(BRAIN_HOME / "agents" / "physiology"))
sys.path.insert(0, str(BRAIN_HOME / "agents" / "conductors" / "batch"))
import _ral_packet as rp  # noqa: E402


def _slot(arg: Path | None) -> Path | None:
    if arg is not None:
        return arg
    ledger = os.environ.get("PYAUTO_SHIFT_LEDGER_DIR", "").strip()
    return Path(ledger).parent if ledger else None


def _mind(arg: Path | None) -> Path | None:
    if arg is not None:
        return arg
    try:
        from _pyauto_root import pyauto_root  # noqa: E402
        from _repo_paths import repo_path  # noqa: E402
        return repo_path(pyauto_root(), "PyAutoMind")
    except Exception:  # noqa: BLE001
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pyauto-brain ral-packet", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--slot", type=Path, default=None)
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("park", help="park one packet awaiting the human's /go")
    for key in ("origin", "task", "producer", "commit", "campaign", "stage", "partition",
                "rule"):
        p.add_argument(f"--{key}", required=True)
    for key in ("indices", "row", "prompt", "id", "cpus", "mem", "time", "array", "throttle",
                "gres"):
        p.add_argument(f"--{key}", default="")
    p.add_argument("--kind", default="pilot", choices=rp.KINDS)
    p.add_argument("--ship-step", default=rp.SHIP_STEP)
    p.add_argument("--cpu-hours", default="0")
    p.add_argument("--gpu-hours", default="0")
    s = sub.add_parser("submit", help="submit a released packet (the submit session)")
    s.add_argument("packet")
    f = sub.add_parser("finish", help="return a submitted packet's result")
    f.add_argument("packet")
    f.add_argument("--result", required=True)
    f.add_argument("--mind", type=Path, default=None)
    f.add_argument("--body-dir", type=Path, default=None)
    f.add_argument("--dry-run", action="store_true")
    f.add_argument("--force", action="store_true",
                   help="finish without a scheduler read showing every job COMPLETED "
                        "(recorded on the packet)")
    st = sub.add_parser("status", help="the slot's packets and ledger")
    st.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    slot = _slot(a.slot)
    if slot is None:
        print("ral-packet: no slot (--slot, or $PYAUTO_SHIFT_LEDGER_DIR in a shift session)",
              file=sys.stderr)
        return 2
    try:
        if a.verb == "park":
            res = {k: getattr(a, k) for k in ("cpus", "mem", "time", "array", "throttle",
                                               "gres") if getattr(a, k)}
            rec, text = rp.park(slot, origin=a.origin, task=a.task, producer=a.producer,
                                commit=a.commit, campaign=a.campaign, partition=a.partition,
                                rule=a.rule, kind=a.kind, stage=a.stage, indices=a.indices,
                                resources=res, cpu_hours=a.cpu_hours, gpu_hours=a.gpu_hours,
                                row=a.row, prompt=a.prompt, ship_step=a.ship_step,
                                packet_id=a.id)
            print(f"parked {rec['id']} ({rp.AWAITING_GO}); post "
                  f"{rp.packet_path(slot, rec['id']).with_suffix('.md')} on the shift issue")
            print(text, end="")
            return 0
        if a.verb == "submit":
            out = rp.submit(slot, a.packet)
            print(f"ral-packet submit {a.packet}: " + ("ok, jobs " + ", ".join(out["jobs"])
                                                       if out["ok"] else f"refused — {out['why']}"))
            return 0 if out["ok"] else 1
        if a.verb == "finish":
            out = rp.finish(slot, a.packet, a.result, mind=_mind(a.mind),
                            body_dir=a.body_dir, dry_run=a.dry_run, force=a.force,
                            by=os.environ.get("USER", ""))
            print(f"ral-packet finish {a.packet}: " + ("ok" if out["ok"] else
                                                       f"refused — {out['why']}"))
            r = out.get("resume")
            if r:
                print(f"  resume {r['step']}: " + ("ok" if r["ok"] else f"refused — {r['why']}"))
                if r.get("close"):
                    print(f"  close: {r['close']}")
            return 0 if out["ok"] else 1
        s = rp.summary(slot)
        if a.json:
            print(json.dumps(s, indent=2, default=str))
        else:
            print("\n".join(rp.digest_lines(slot)[2:]) or "ral-packet: no packets")
        return 0
    except rp.RalPacketError as e:
        print(f"ral-packet: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
