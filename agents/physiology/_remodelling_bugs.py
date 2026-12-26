"""Remember the bugs a Remodelling review noticed until someone deals with them.

A review looks for repeated maintenance work, and reads enough code to notice
faults on the way. Each goes in the assessment's `bugs`, then here: one JSON line
in the Mind's `batches/remodelling/bugs.jsonl`. It stays open, and every digest of
its library names it, until a person says which prompt it was filed as or why it
was dropped. `outcomes` only grows.

It files no prompt itself: Intake does. `--write` changes that one file and commits
nothing.
"""

import argparse
import re
import subprocess
from datetime import date, datetime, timezone
from pathlib import Path

import _remodelling_findings as findings
from _remodelling_findings import KEY, Refused
from _remodelling_judgement import EVIDENCE

BUGS_JSONL = "batches/remodelling/bugs.jsonl"
VERSION = 1
LINKS = ("outcomes",)
FIELDS = {
    KEY, "version", "library", "file", "symptom", "evidence", "reviewer", "base", "tip", *LINKS
}
OUTCOMES = ("filed", "dropped")


def _is_text(value):
    return isinstance(value, str) and bool(value.strip())


def _outcome_ok(value):
    return (
        isinstance(value, dict)
        and set(value) == {"outcome", "detail", "day"}
        and value["outcome"] in OUTCOMES
        and _is_text(value["detail"])
        and isinstance(value["day"], str)
        and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value["day"]))
    )


def bug_id(library, file, symptom):
    return f"{library}:{file}:{findings.digest(symptom)}"


def validate(row):
    """Problems with one whole row, none when it may be written."""
    if not isinstance(row, dict):
        return ["not an object"]
    if row.get("version") != VERSION:
        return [f"version {row.get('version')!r} is not {VERSION}"]
    if set(row) != FIELDS:
        return [f"missing or unknown fields {sorted(set(row) ^ FIELDS)}"]
    checks = {field: _is_text(row[field]) for field in ("library", "file", "symptom", "reviewer")}
    checks.update(
        evidence=row["evidence"] in list(EVIDENCE),
        base=row["base"] is None or findings._commits([row["base"]]),
        tip=findings._commits([row["tip"]]),
        outcomes=isinstance(row["outcomes"], list) and all(map(_outcome_ok, row["outcomes"])),
    )
    problems = [f"bad {field}" for field, ok in checks.items() if not ok]
    if not problems and row[KEY] != bug_id(row["library"], row["file"], row["symptom"]):
        problems.append(f"bad {KEY}")
    return problems


def load(mind, ref=None):
    return findings.load(mind, ref, BUGS_JSONL, validate)


def op(row):
    return findings.op(row, BUGS_JSONL, LINKS)


def is_open(row):
    return not row["outcomes"]


def updates(repo, library, outcome, rows):
    """(upsert rows for a review's bugs, {file: why its bug was left out}). One already
    recorded in the same words is not added again, whatever became of it."""
    out, left_out = {}, {}
    for bug in outcome["bugs"]:
        row_id = bug_id(library, bug["file"], bug["symptom"])
        old = rows.get(row_id) or out.get(row_id)
        if not findings._exists(repo, outcome["tip"], bug["file"]):
            left_out[bug["file"]] = "that file is not in the reviewed tip"
        elif old is None:
            seen = {key: outcome[key] for key in ("reviewer", "base", "tip")}
            out[row_id] = {
                KEY: row_id, "version": VERSION, "library": library, **bug, **seen, "outcomes": []
            }
        elif (old["evidence"], bug["evidence"]) == EVIDENCE:  # now it was run as well
            out[row_id] = {**old, "evidence": bug["evidence"]}
    return list(out.values()), left_out


def settle(mind, row, outcome, detail, day=None):
    """The upsert row that closes a bug: the prompt it was filed as, or the reason
    it was dropped."""
    if findings.pa.shift_session():
        raise Refused("a bug is closed only from the human's own session")
    detail = " ".join((detail or "").split())
    if not detail:
        raise Refused("say which prompt it was filed as, or why it was dropped")
    if outcome == "filed":
        path = Path(detail)
        if path.is_absolute() or ".." in path.parts or path.suffix != ".md" \
                or path.parts[0] not in ("draft", "active", "complete"):
            raise Refused(f"{detail} is not a prompt's path in the Mind")
        if not (Path(mind) / path).is_file() \
                and not findings._exists(mind, "origin/main", detail):
            raise Refused(f"{detail} is not in this Mind")
    day = day or datetime.now(timezone.utc).date().isoformat()
    try:
        date.fromisoformat(day)
    except ValueError as error:
        raise Refused(f"{day} is not a date") from error
    return {KEY: row[KEY], "outcomes": [{"outcome": outcome, "detail": detail, "day": day}]}


def describe(row):
    last = row["outcomes"][-1] if row["outcomes"] else None
    said = f"{last['outcome']} {last['day']}: {last['detail']}" if last else "open"
    return f"{row[KEY]}\n  {row['evidence']}: {row['symptom']}\n  {said}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--mind", type=Path, required=True)
    verbs = parser.add_subparsers(dest="verb", required=True)
    show = verbs.add_parser("list", help="show the open bugs")
    show.add_argument("--library")
    show.add_argument("--all", action="store_true", help="and the closed ones")
    filed = verbs.add_parser("filed", help="say which prompt a bug was filed as")
    filed.add_argument("id")
    filed.add_argument("detail", metavar="prompt", help="its path in the Mind")
    dropped = verbs.add_parser("dropped", help="say why a bug will not be filed")
    dropped.add_argument("id")
    dropped.add_argument("--reason", dest="detail", required=True)
    for verb in (filed, dropped):
        verb.add_argument("--write", action="store_true", help="update the Mind file")
    args = parser.parse_args(argv)
    try:
        rows = load(args.mind)
        if args.verb == "list":
            for row in rows.values():
                if args.library in (None, row["library"]) and (args.all or is_open(row)):
                    print(describe(row))
            return 0
        if args.id not in rows:
            raise Refused(f"no bug {args.id}")
        new = settle(args.mind, rows[args.id], args.verb, args.detail)
        findings.write(args.mind, BUGS_JSONL, [new], validate, LINKS, save=args.write)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print("written" if args.write else "checked, not written (use --write)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
