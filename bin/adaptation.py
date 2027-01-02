#!/usr/bin/env python3
"""pyauto-brain adaptation resume <step> [--dry-run] [--json] [--mind <path>] [--body-dir <dir>]
pyauto-brain adaptation status [--json] [--mind <path>]
pyauto-brain adaptation propose <step> --worktree <board checkout> --title "..."
    --evidence <url|repo path> [--evidence ...] --reasoning-file <f> [--slug <row slug>]
    [--proposal-id <id>] [--session "..."] [--json] [--mind <path>]
pyauto-brain adaptation rule <step> --ruling "<the human's words>"
    --source <comment url | "chat YYYY-MM-DD"> --status <campaign status>
    --worktree <board checkout> [--other-worktree <other board checkout>]
    [--day YYYY-MM-DD] [--title "..."] [--ops-out <file>] [--json] [--mind <path>]
pyauto-brain adaptation withdraw <step> [--day YYYY-MM-DD] [--body-dir <dir>]
    [--ops-out <file>] [--json] [--mind <path>]
pyauto-brain adaptation experiments [--check] [--json] [--mind <path>]
pyauto-brain adaptation experiments --backfill <slot dir> [--report <file>] [--out <file>]
    [--mind <path>]
pyauto-brain adaptation record <suggestion id> --outcome yes|no|unclear --finding "..."
    --evidence <url|repo path> [--evidence ...] [--machine "..."] [--tokens N]
    [--started <UTC stamp>] [--finished <UTC stamp>] [--slot <name>] [--replace]
    [--programme pulse|insight --question "..." [--area <area>]] [--dry-run] [--mind <path>]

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

`propose` (phase 15e, the campaign step worker, when merged results meet the
card's `stop:`) writes the unindexed `proposals/<id>.md` in the board
worktree and sets the campaign to `awaiting-ruling`; the board organ's own
validators then check the tree (`campaigns.load` on `campaigns.yaml`,
`decisions.proposals` and `decisions.load`; a refusal restores both files).
It opens the proposal PR and queues the Mind step row parked at
`awaiting-ruling`. It never writes a decision. A re-run after a failed PR
reuses the files and finds the open PR by its branch. Merging the proposal
PR at /prm means the human read it, not ruled (`resume` refuses).

`rule` records the human's ruling in their own words. It runs only in the
human's own session: a shift session (`PYAUTO_SHIFT_WORKER` or
`PYAUTO_SHIFT_LEDGER_DIR` set) refuses, and so does the shift worker guard.
`--source` is the ruling's GitHub comment URL, which is fetched (`gh api`)
and must hold `--ruling` verbatim, or `chat YYYY-MM-DD` (never a future
date). The verdict is dated the day the human ruled: `--day`, else the
chat's date, else the day the comment was posted. `--status` is required:
the campaign status the ruling sets (active, or a park such as complete),
shown beside the ruling in the verdict PR body. It writes
`decisions/<id>.md` (`Kind: verdict`, `## Ruling`), its index entry, a
cross-link on the other board when the card routes to both, the verdict
PR(s), and the Mind op that moves the row to `awaiting-merge`. It refuses an
empty ruling and a missing source. It never writes to the Cortex. A
re-run after a failed PR reuses the files and finds the open PR by branch.
/prm's close-out then runs `resume` on the verdict PR.

`withdraw` (the human, after closing a proposal or verdict PR unmerged)
returns the row to where it was: a withdrawn proposal closes the row (the
`lifecycle.py close` line), so the campaign is eligible again; a withdrawn
verdict puts the row back at `awaiting-ruling` and clears the ruling on the
step's experiment row. The board needs no change: a
closed-unmerged PR never reached its main.

`experiments` lists the Mind's record of every experiment
(`batches/experiments/experiments.jsonl`); `--check` validates it. `--backfill`
prints the rows a past shift's slot directory gives, reading the slot only, and
upserts them into `--out` when given. `--report` supplies the worker's report
fields for a shift that ran before workers wrote one. Running it again over
the same file writes nothing.

`record` (a session outside a shift, once its results PR is open) adds one
finished experiment to that file, so `suggest` does not offer an answered
question again. A question that was not on the list needs a new id,
`--programme` and `--question`. A second outcome for the same id and slot is
refused without `--replace`; the same one again changes nothing, and a row with
the human's ruling is never replaced. It writes to the
Mind checkout only: commit and push it from there. In a shift the close writes
the row, so its worker never runs this.

`suggest` ranks what Adaptation could try next from the committed Pulse and
Insight records: speeding up a likelihood, checking one, explaining a failed
gradient, trying a sampler. Each has a question, value, cost and reasons.
`--minutes` says what a session that long can finish, `--all` adds what was held
back and why, and `--show <id>` prints one suggestion in full. It runs nothing
and writes nothing (`agents/physiology/_suggest.py`). In a shift, naming
`pulse:self-directed` or `insight:self-directed` under `campaigns:` lets
Adaptation take the top suggestion when no planned task is ready.

Who applies the Mind op: `propose` queues it in the shift's ledger (the
watcher lands it). `rule` and `withdraw` print it (or write it to
`--ops-out`); the human's session that ran them applies it through a
temporary Mind worktree on origin/main and pushes it with
`prompt_sync_push`, as `resume`'s close line is run.
Under `PYAUTO_ORCHESTRATOR_FAKE` git and gh commands are recorded, not run.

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
import _experiments  # noqa: E402
import _suggest  # noqa: E402
import process_adaptation as pa  # noqa: E402


def _mind(arg: Path | None) -> Path:
    if arg is not None:
        return arg
    from _pyauto_root import pyauto_root  # noqa: E402
    from _repo_paths import repo_path  # noqa: E402
    return repo_path(pyauto_root(), "PyAutoMind")


def _backfill(slot: Path, mind: Path, report: Path | None, out: Path | None) -> int:
    """Print (and with `out`, upsert there) the rows of one past shift."""
    import _brief  # noqa: E402 — process_adaptation put the batch directory on the path
    import _mind_writer  # noqa: E402
    slot = slot.resolve()
    try:
        brief = _brief.parse((slot / f"{slot.name}.md").read_text(encoding="utf-8"))["brief"]
        counters = json.loads((slot / "counters.json").read_text(encoding="utf-8"))
        text = out.read_text(encoding="utf-8") if out and out.exists() else ""
        dropped: list[str] = []
        rows = _experiments.updates(
            _experiments.rows(slot, mind, brief or {}, counters, report, dropped),
            _experiments.by_id(text), dropped)
    except (OSError, ValueError) as e:
        print(f"adaptation experiments: refused — {e}")
        return 1
    for row in rows:
        print(json.dumps(row, sort_keys=True))
        text = _mind_writer.jsonl_upsert(text, _experiments.KEY, row)
    for why in dropped:
        print(f"adaptation experiments: left out — {why}", file=sys.stderr)
    if not rows:
        print("adaptation experiments: nothing to write")
    elif out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    return 1 if dropped else 0


def _experiments_verb(args, mind: Path) -> int:
    if args.backfill:
        return _backfill(args.backfill, mind, args.report, args.out)
    rows, errs = _experiments.read(_experiments.mind_text(mind))
    rows = _experiments.current(rows)
    if args.json:
        print(json.dumps(rows, indent=2))
    elif not rows:
        print("adaptation: no experiments recorded")
    for r in [] if args.json else rows:
        said = r.get("reason") if r.get("kind") == _experiments.NOTHING_RAN else (
            f"{r.get('state')}; proposed {r.get('proposed_outcome') or 'nothing'}; "
            + ("ruled" if r.get("ruling") else "no ruling"))
        print(f"{r.get('id')}  {said}")
    if args.check:
        for e in errs:
            print(f"adaptation experiments: {e}", file=sys.stderr)
        return 1 if errs else 0
    return 0


def _record_verb(args, mind: Path) -> int:
    import _mind_writer  # noqa: E402 — process_adaptation put the batch directory on the path

    def refuse(why: str) -> int:
        print(f"adaptation record: refused — {why}", file=sys.stderr)
        return 1

    path = mind / _experiments.EXPERIMENTS_JSONL
    if not path.is_file():
        return refuse(f"no {_experiments.EXPERIMENTS_JSONL} in {mind}")
    programme, question, area = args.programme, args.question, args.area
    if not (programme and question):
        known = next((s for s in _suggest.suggest(mind) if args.id in (
            s["id"], pa.step_id(s["programme"], pa.SELF_DIRECTED, s["id"]))), None)
        if known is None:
            return refuse(f"{args.id} is not a suggestion: give --programme and --question")
        if programme not in (None, known["programme"]):
            return refuse(f"{args.id} belongs to {known['programme']}")
        programme, question = known["programme"], question or known["question"]
        area = area or _suggest.AREA[known["kind"]]
    try:
        row = _experiments.solo_row(
            programme, args.id, question, outcome=args.outcome, finding=args.finding,
            evidence=args.evidence, area=area, machine=args.machine, tokens=args.tokens,
            started=args.started, finished=args.finished, slot=args.slot)
    except ValueError as e:
        return refuse(str(e))
    text = _experiments.mind_text(mind)
    # A row recorded with the prefix twice is the same experiment, and keeps its id.
    known = _experiments.by_id(text)
    old = known.get(row["id"]) or next(
        (r for r in known.values()
         if r.get("slot") == row["slot"] and _suggest._step(r) == row["step"]), None)
    if old:
        row.update(id=old["id"], step=old["step"])
        if old.get("ruling"):
            return refuse(f"{row['id']} has the human's ruling")
        same = all(old.get(k) == row[k] for k in ("proposed_outcome", "finding", "evidence"))
        if same and not args.replace:
            print(f"adaptation record: {row['id']} is already recorded")
            return 0
        if not args.replace:
            return refuse(f"{row['id']} already says {old.get('proposed_outcome') or 'nothing'}: "
                          "--replace to correct it, --slot to add another run")
    print(json.dumps(row, sort_keys=True))
    if not args.dry_run:
        path.write_text(_mind_writer.jsonl_upsert(text, _experiments.KEY, row), encoding="utf-8")
        print(f"adaptation record: written to {path}; commit and push it", file=sys.stderr)
    return 0


def _suggest_verb(args, mind: Path) -> int:
    at = pa.board_roots(mind)
    missing = [pa.BOARDS[o] for o, root in at.items()
               if not (root / "snapshots" / "lens.json").is_file()]
    if missing:
        print(f"adaptation suggest: refused — no records for {' and '.join(missing)}: clone "
              "it beside PyAutoMind", file=sys.stderr)
        return 1
    found = _suggest.suggest(mind, at)
    if args.show:
        one = next((s for s in found if s["id"] == args.show), None)
        if one is None:
            print(f"adaptation suggest: refused — no suggestion {args.show}", file=sys.stderr)
            return 1
        print(json.dumps(one, indent=2) if args.json else _suggest.handoff(one), end="")
        return 0
    found = [s for s in found if args.programme in (None, s["programme"])]
    rows = _experiments.current(_experiments.read(_experiments.mind_text(mind))[0])
    settled = _suggest.stopping(rows)
    open_, held = [s for s in found if not s["held"]], [s for s in found if s["held"]]
    chosen = needed = tokens = None
    if args.minutes:
        chosen, needed = _suggest.plan(found, args.minutes)
        tokens = _suggest.tokens_for(rows, args.minutes)
    if args.json:
        print(json.dumps({"suggestions": open_ + (held if args.all else []), "held": len(held),
                          "stop_repeating": settled,
                          "session": None if chosen is None else {
                              "minutes": args.minutes, "ids": [s["id"] for s in chosen],
                              "run_minutes": needed,
                              "tokens": tokens and tokens[0]}}, indent=2))
        return 0
    if chosen is not None:
        print(f"In {args.minutes:g} minutes: {len(chosen)} experiment(s), about {needed:g} "
              f"minutes of runs, allowing {_suggest.WORK_MINUTES} minutes each to read, "
              "change code, check and open the PR (a guess).")
        print("Outside a shift, record each one when its PR is open: `adaptation record <id>`.")
        print(f"Tokens: about {tokens[0]:,.0f}, from {tokens[1]} past experiment(s)." if tokens
              else "Tokens: no past experiment recorded both its tokens and its time.")
    listed = open_ if chosen is None or args.all else chosen
    for n, s in enumerate(listed if args.all or chosen is not None else listed[:args.top], 1):
        print(_suggest.line(s, n))
    if not listed:
        print("adaptation: nothing to suggest")
    if args.all:
        print("\nHeld back:")
        for s in held:
            print(_suggest.line(s))
    else:
        print(f"\n{len(open_)} open, {len(held)} held back (`--all` lists them with why).")
    for r in settled:
        print(f"Stop repeating {r['step']}: {r['why']}.")
    return 0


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
    p = sub.add_parser("propose", help="draft a verdict proposal when the card's stop is met")
    p.add_argument("step")
    p.add_argument("--worktree", type=Path, required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--evidence", action="append", default=[])
    p.add_argument("--reasoning-file", type=Path, required=True)
    p.add_argument("--slug", default=None)
    p.add_argument("--proposal-id", default=None)
    p.add_argument("--session", default="")
    p.add_argument("--json", action="store_true")
    p.add_argument("--mind", type=Path, default=None)
    u = sub.add_parser("rule", help="record the human's ruling on a proposal")
    u.add_argument("step")
    u.add_argument("--ruling", default="")
    u.add_argument("--source", default="")
    u.add_argument("--worktree", type=Path, required=True)
    u.add_argument("--other-worktree", type=Path, default=None)
    u.add_argument("--status", required=True, choices=sorted(pa.RULING_STATUSES))
    u.add_argument("--day", default=None)
    u.add_argument("--title", default=None)
    u.add_argument("--ops-out", type=Path, default=None)
    u.add_argument("--json", action="store_true")
    u.add_argument("--mind", type=Path, default=None)
    w = sub.add_parser("withdraw", help="withdraw a proposal or verdict whose PR was closed "
                       "unmerged")
    w.add_argument("step")
    w.add_argument("--day", default=None)
    w.add_argument("--body-dir", type=Path, default=None)
    w.add_argument("--ops-out", type=Path, default=None)
    w.add_argument("--json", action="store_true")
    w.add_argument("--mind", type=Path, default=None)
    e = sub.add_parser("experiments", help="list, check or backfill the experiment record")
    e.add_argument("--check", action="store_true")
    e.add_argument("--backfill", type=Path, default=None, metavar="SLOT_DIR")
    e.add_argument("--report", type=Path, default=None)
    e.add_argument("--out", type=Path, default=None)
    e.add_argument("--json", action="store_true")
    e.add_argument("--mind", type=Path, default=None)
    g = sub.add_parser("suggest", help="rank what to try next, with reasons (read-only)")
    g.add_argument("--show", default=None, metavar="ID")
    g.add_argument("--minutes", type=float, default=None)
    g.add_argument("--programme", choices=sorted(pa.BOARDS), default=None)
    g.add_argument("--top", type=int, default=10)
    g.add_argument("--all", action="store_true")
    g.add_argument("--json", action="store_true")
    g.add_argument("--mind", type=Path, default=None)
    c = sub.add_parser("record", help="record an experiment a session ran outside a shift")
    c.add_argument("id", metavar="SUGGESTION_ID")
    c.add_argument("--outcome", required=True, choices=_experiments.OUTCOMES)
    c.add_argument("--finding", required=True)
    c.add_argument("--evidence", action="append", required=True)
    c.add_argument("--programme", choices=sorted(pa.BOARDS), default=None)
    c.add_argument("--question", default=None)
    c.add_argument("--area", default=None)
    c.add_argument("--machine", default=None)
    c.add_argument("--tokens", type=int, default=None)
    c.add_argument("--started", default=None)
    c.add_argument("--finished", default=None)
    c.add_argument("--slot", default=None)
    c.add_argument("--replace", action="store_true")
    c.add_argument("--dry-run", action="store_true")
    c.add_argument("--mind", type=Path, default=None)
    args = ap.parse_args(argv)
    if args.verb == "experiments" and (args.report or args.out) and not args.backfill:
        ap.error("--report and --out go with --backfill")
    mind = _mind(args.mind)
    if args.verb == "record":
        return _record_verb(args, mind)
    if args.verb == "suggest":
        return _suggest_verb(args, mind)
    if args.verb in ("propose", "rule"):
        if args.verb == "propose":
            try:
                reasoning = args.reasoning_file.read_text(encoding="utf-8")
            except OSError as e:
                print(f"adaptation propose: refused — cannot read --reasoning-file: {e}")
                return 1
            res = pa.propose(args.step, mind, worktree=args.worktree, title=args.title,
                             evidence=args.evidence, reasoning=reasoning, slug=args.slug,
                             proposal_id=args.proposal_id, session=args.session)
        else:
            res = pa.rule(args.step, args.ruling, args.source, mind=mind,
                          worktree=args.worktree, other_worktree=args.other_worktree,
                          status=args.status, title=args.title,
                          day=args.day)
        if res["ops"] and not res["queued"] and getattr(args, "ops_out", None):
            args.ops_out.write_text(json.dumps(res["ops"], indent=2), encoding="utf-8")
        if args.json:
            print(json.dumps(res, indent=2))
            return 0 if res["ok"] else 1
        print(f"adaptation {args.verb} {res['step']}: " + ("ok" if res["ok"] else "refused")
              + (f" — {res['why']}" if res["why"] else ""))
        for pr in ([res["pr"]] if res.get("pr") else res.get("prs") or []):
            print(f"  PR: {pr}")
        if res.get("experiment"):
            print(f"  {res['experiment']}")
        if res["ops"] and not res["queued"]:
            print("  Mind ops — apply them from this session through a temporary Mind "
                  "worktree on origin/main, then prompt_sync_push:")
            print(json.dumps(res["ops"], indent=2))
        return 0 if res["ok"] else 1
    if args.verb == "withdraw":
        res = pa.withdraw(args.step, mind, day=args.day, body_dir=args.body_dir)
        if res["ops"] and args.ops_out:
            args.ops_out.write_text(json.dumps(res["ops"], indent=2), encoding="utf-8")
        if args.json:
            print(json.dumps(res, indent=2))
            return 0 if res["ok"] else 1
        print(f"adaptation withdraw {res['step']}: " + ("ok" if res["ok"] else "refused")
              + (f" — {res['why']}" if res["why"] else ""))
        if res.get("experiment"):
            print(f"  {res['experiment']}")
        if res["close"]:
            print(f"  close-out (run from a Mind worktree on origin/main): {res['close']}")
        if res["ops"]:
            print("  Mind ops — apply them from this session through a temporary Mind "
                  "worktree on origin/main, then prompt_sync_push:")
            print(json.dumps(res["ops"], indent=2))
        return 0 if res["ok"] else 1
    if args.verb == "experiments":
        return _experiments_verb(args, mind)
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
