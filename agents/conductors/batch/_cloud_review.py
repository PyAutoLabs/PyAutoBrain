"""Record Remodelling reviews that ran in a session of their own, with no watcher.

A cloud session can review libraries a person names. Nothing watches it, so nothing
writes its digest, and later plans and the activity feed never hear of it. Run this
once at its end. It checks each review as the watcher does, then writes the same
things: the findings, the bugs, the leads left unread, and a batch record with the
usual digest.

    python3 agents/conductors/batch/_cloud_review.py --mind ../PyAutoMind \\
        --slot 2026-12-26-am --started 2026-12-26T11:54Z --ended 2026-12-26T12:14Z \\
        --review "<library> d7cf9d49fbbd..a7f2aa9885bd" out/<library> --write

Each folder holds that review's `report.json` and `assessment.json`. If any review
is refused nothing is written, so it can be put right and run again. Without
`--write` it prints the record. It commits nothing. What each review cost is not
known here, and the digest says so.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import re
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

_AGENTS = Path(__file__).resolve().parents[2]
for _folder in (_AGENTS / "faculties" / "sizing", _AGENTS, Path(__file__).resolve().parent):
    if str(_folder) not in sys.path:
        sys.path.append(str(_folder))

import _brief  # noqa: E402
import _digest  # noqa: E402
import _orchestrator as orch  # noqa: E402
import _reviews  # noqa: E402
import process_remodelling as pr  # noqa: E402

_SLOT = re.compile(r"(\d{4}-\d{2}-\d{2})-(am|pm)")


class Refused(ValueError):
    """Nothing was recorded, and why."""


def _time(text: str) -> _dt.datetime:
    try:
        when = _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise Refused(f"{text!r} is not a time such as 2026-12-26T11:54Z") from error
    if when.tzinfo is None:
        raise Refused(f"{text!r} has no time zone: end it with Z for UTC")
    return when.astimezone(_dt.timezone.utc)


def brief_text(slot: str, names: list[str], started: _dt.datetime, ended: _dt.datetime) -> str:
    """The record's header and brief, as a shift that only reviews would have."""
    day, half = _SLOT.fullmatch(slot).groups()
    stamp = "%Y-%m-%dT%H:%MZ"
    return "\n".join([
        f"# Batch {day} {half} (cloud reviews)",
        f"- dispatched: {started.strftime(stamp)}",
        f"- review-at: {ended.strftime(stamp)}",
        "- brief:",
        "  - goals:",
        "    - 1. Remodelling reviews, in a session of their own with no watcher",
        "  - processes:",
        f"    - {pr.PROCESS.NAME}:",
        "      - share: 100",
        f"      - {pr.REVIEWS_KEY}:",
        *(f"        - {name}" for name in names),
        "",
    ])


def make(mind: Path, slot: str, started: str, ended: str,
         reviews: list[tuple[str, Path]]) -> tuple[str, dict]:
    """(the batch record's text, {ops}) for reviews that all check out."""
    import _remodelling_record

    if not _SLOT.fullmatch(slot):
        raise Refused(f"{slot!r} is not a slot such as 2026-12-26-am")
    record = f"batches/{slot}.md"
    import _remodelling_findings as findings
    if (mind / record).exists() or findings._exists(mind, "origin/main", record):
        raise Refused(f"{record} is another shift's record: use a free slot")
    began, over = _time(started), _time(ended)
    if over <= began:
        raise Refused("it ended before it started")
    names = [" ".join(name.split()) for name, _ in reviews]
    text = brief_text(slot, names, began, over)
    brief = _brief.parse(text)["brief"]
    faults = pr.scope_errors(brief)
    if faults:
        raise Refused("; ".join(faults))
    ops, done, usage = [], {}, {}
    for n, (review, (_, folder)) in enumerate(zip(pr.PROCESS.report(mind, brief), reviews), 1):
        if review["reason"]:
            raise Refused(f"{review['name']}: {review['reason']}")
        rec = {**{k: review[k] for k in ("name", "library", "base", "tip", "repo", "focus")},
               "n": n, "key": f"review:{review['name']}", "state": "ended", "end": "finished"}
        ops += _reviews.settle(Path(folder), mind, rec, f"shift {slot}")
        if rec.get("error"):
            raise Refused(f"{review['name']}: {rec['error']}")
        done[review["name"]] = rec
        usage[f"review-{n}"] = {"kind": "review", "task": rec["key"], "total": None,
                                "process": pr.PROCESS.NAME, "final": True}
    with tempfile.TemporaryDirectory() as home:
        empty = Path(home) / slot
        counters = {**orch.read_counters(empty), "reviews": done, "usage": usage,
                    "sessions": 1}
        text += "\n" + _digest.build(brief, empty, counters, mind=mind, health=lambda _url: {})
    faults = _digest.validate(text)
    if faults:
        raise Refused("; ".join(faults))
    made = {"ops": ops}
    _remodelling_record.write(mind, made, save=False)
    return text.rstrip("\n") + "\n", made


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--mind", type=Path, required=True)
    parser.add_argument("--slot", required=True, help="a free one, such as 2026-12-26-am")
    parser.add_argument("--started", required=True, help="such as 2026-12-26T11:54Z")
    parser.add_argument("--ended", required=True)
    parser.add_argument("--review", nargs=2, action="append", required=True,
                        metavar=("NAME", "FOLDER"), help="as the planner printed it")
    parser.add_argument("--write", action="store_true", help="write it into the Mind")
    args = parser.parse_args(argv)
    warnings.simplefilter("ignore", SyntaxWarning)
    import _remodelling_record
    try:
        text, made = make(args.mind, args.slot, args.started, args.ended, args.review)
        if not args.write:
            print(text)
            print(f"{len(made['ops'])} ledger row(s) and one record to write (use --write)")
            return 0
        _remodelling_record.write(args.mind, made)
        path = args.mind / "batches" / f"{args.slot}.md"
        path.write_text(text, encoding="utf-8")
    except (OSError, ValueError, subprocess.SubprocessError, _brief.BriefError) as error:
        parser.error(str(error))
    print(f"wrote {path} and {len(made['ops'])} ledger row(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
