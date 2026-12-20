#!/usr/bin/env python3
"""pyauto-brain adaptation resume <step> [--dry-run] [--json] [--mind <path>] [--body-dir <dir>]
pyauto-brain adaptation status [--json] [--mind <path>]

Adaptation (experiment orchestrator)'s campaign steps at the human's /prm
(phase 15d). A shift's campaign step worker ends at a results PR and a Mind
`active.md` step row (`- adaptation-step: <organ>/<campaign>/<task>`,
`status: awaiting-merge`), which parks the campaign.

`resume` runs in `/prm`'s close-out, after the human merged the results PR,
never in the watcher: it reads the PR's merge state (`gh pr view --json
state,mergedAt,mergedBy,mergeCommit`; open, closed-unmerged or unreadable
refuse), dispatches the board's refresh (`pulse-refresh` or
`insight-refresh`), writes the completion body and prints the
`lifecycle.py close` line that removes the row, so the campaign is eligible
again. `--dry-run` dispatches and writes nothing. `<step>` is the step id
(`<organ>-<campaign>-<task>`) or the row slug.

`status` lists the open step rows. Read-only.

Exit: 0 done (or listed); 1 refused (the reason is printed); 2 usage.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BRAIN_HOME = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN_HOME / "agents"))
sys.path.insert(0, str(BRAIN_HOME / "agents" / "physiology"))
import process_adaptation as pa  # noqa: E402


def _mind(arg: Path | None) -> Path:
    if arg is not None:
        return arg
    from _pyauto_root import pyauto_root  # noqa: E402
    from _repo_paths import repo_path  # noqa: E402
    return repo_path(pyauto_root(), "PyAutoMind")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pyauto-brain adaptation", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="verb", required=True)
    r = sub.add_parser("resume", help="resume one parked step after its PR merged")
    r.add_argument("step")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--json", action="store_true")
    r.add_argument("--mind", type=Path, default=None)
    r.add_argument("--body-dir", type=Path, default=None)
    s = sub.add_parser("status", help="list the open step rows")
    s.add_argument("--json", action="store_true")
    s.add_argument("--mind", type=Path, default=None)
    args = ap.parse_args(argv)
    mind = _mind(args.mind)
    if args.verb == "status":
        rows = pa.status(mind)
        if args.json:
            print(json.dumps(rows, indent=2))
        elif not rows:
            print("adaptation: no open step rows")
        for row in [] if args.json else rows:
            pr = row["prs"][0] if row["prs"] else "no results PR"
            print(f"{row['slug']}  {row['step']}  {row['status'] or '?'}  {pr}")
        return 0
    res = pa.resume(args.step, mind, dry_run=args.dry_run, body_dir=args.body_dir)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"adaptation resume {res['step']}: " + ("ok" if res["ok"] else "refused")
              + (f" — {res['why']}" if res["why"] else ""))
        if res["dispatch"]:
            d = res["dispatch"]
            print(f"  refresh: {d['event']} → {d['repo'] or '?'} "
                  + ("(sent)" if d["sent"] else "(not sent)"))
        if res["close"]:
            print(f"  close-out (run from the Mind checkout): {res['close']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
