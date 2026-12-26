"""Order a review's leads, and remember the ones nobody read.

A review rarely has time for every lead. `ranked` puts first the pairs edited
together most often, counting a joint edit for less when its commit made many
pairs. `reading` is the list a review starts with: the first few in that order and
a few picked from the rest, so that what ranks low is sampled too.

What a review leaves unread is saved in the Mind's `batches/remodelling/unread.jsonl`,
one line per reviewed range, best first. A later review with the focus `unread`
reads from it, and `left` drops any pair reviewed since. Nobody has judged these
pairs: they are not findings.

Reads files and committed Git objects. It writes nothing: `_remodelling_record.py`
does.
"""

import argparse
import json
import random
import subprocess
from collections import Counter
from pathlib import Path

import _remodelling_findings as findings
from _remodelling_findings import KEY, Refused

UNREAD_JSONL = "batches/remodelling/unread.jsonl"
VERSION = 1
FIELDS = {KEY, "version", "library", "base", "tip", "reviewer", "pairs"}
#: Leads a review starts with, and how many more are picked from the rest.
FIRST, SAMPLE = 20, 4


def ranked(report):
    """[(weight, lead)], best first. A joint edit counts 1 over the number of leads
    its commit appears in, so one sweeping commit cannot fill the top."""
    spread = Counter(e["commit"] for lead in report["leads"] for e in lead["events"])
    scored = [
        (sum(1 / spread[e["commit"]] for e in lead["events"]), lead)
        for lead in report["leads"]
    ]
    return sorted(
        scored, key=lambda s: (-round(s[0], 9), -len(s[1]["events"]), list(s[1]["paths"]))
    )


def reading(report, only=None):
    """(leads to read first, a few picked from the rest, the others), each a list of
    (rank, weight, lead). `only` limits it to some pairs. The same report and pairs
    always give the same lists."""
    order = [(n, *scored) for n, scored in enumerate(ranked(report), 1)]
    if only is not None:
        wanted = {tuple(paths) for paths in only}
        order = [item for item in order if tuple(item[2]["paths"]) in wanted]
    first, rest = order[:FIRST], order[FIRST:]
    seed = f"{report['base']}..{report['tip']} {len(order)}"
    picked = random.Random(seed).sample(range(len(rest)), min(SAMPLE, len(rest)))
    return (
        first,
        [rest[n] for n in sorted(picked)],
        [item for n, item in enumerate(rest) if n not in picked],
    )


# --- the saved list --------------------------------------------------------------


def range_id(library, base, tip):
    return f"{library} {base}..{tip}"


def validate(row):
    """Problems with one whole row, none when it may be written."""
    if not isinstance(row, dict):
        return ["not an object"]
    if row.get("version") != VERSION:
        return [f"version {row.get('version')!r} is not {VERSION}"]
    if set(row) != FIELDS:
        return [f"missing or unknown fields {sorted(set(row) ^ FIELDS)}"]
    checks = {
        "library": isinstance(row["library"], str) and row["library"],
        "base and tip": findings._commits([row["base"], row["tip"]]),
        "reviewer": isinstance(row["reviewer"], str) and row["reviewer"],
        "pairs": isinstance(row["pairs"], list) and all(map(findings._pair, row["pairs"])),
    }
    problems = [f"bad {field}" for field, ok in checks.items() if not ok]
    if not problems and row[KEY] != range_id(row["library"], row["base"], row["tip"]):
        problems.append(f"bad {KEY}")
    return problems


def load(mind, ref=None):
    return findings.load(mind, ref, UNREAD_JSONL, validate)


def op(row):
    return findings.op(row, UNREAD_JSONL, ())


def updates(library, report, outcome, rows, focus=""):
    """The row that says what this review left unread, as a list of none or one.

    A range that is already listed only loses the pairs now read. A recheck reads a
    few chosen pairs of a long range, so what it left out was never its to read."""
    read = [finding["paths"] for finding in outcome["findings"]]
    row_id = range_id(library, report["base"], report["tip"])
    old = rows.get(row_id)
    if old:
        pairs = [paths for paths in old["pairs"] if paths not in read]
        return [] if pairs == old["pairs"] else [{**old, "pairs": pairs}]
    pairs = [list(lead["paths"]) for _, lead in ranked(report)]
    pairs = [paths for paths in pairs if paths not in read]
    if focus or not pairs:
        return []
    return [
        {
            KEY: row_id,
            "version": VERSION,
            "library": library,
            "base": report["base"],
            "tip": report["tip"],
            "reviewer": outcome["reviewer"],
            "pairs": pairs,
        }
    ]


def left(row, recorded, repo):
    """The row's pairs that no recorded review has read at its tip or later."""
    later = {}

    def since(tip):
        if tip not in later:
            later[tip] = findings.is_ancestor(repo, row["tip"], tip)
        return later[tip]

    read = {
        tuple(review["paths"])
        for finding in recorded.values()
        if finding["library"] == row["library"]
        for review in finding["reviews"]
        if since(review["tip"])
    }
    return [paths for paths in row["pairs"] if tuple(paths) not in read]


def saved(mind, library, repo, ref="origin/main"):
    """[(row, its pairs still unread)] for one library, oldest range first."""
    recorded = findings.load(mind, ref)
    out = [
        (row, left(row, recorded, repo))
        for row in load(mind, ref).values()
        if row["library"] == library
    ]
    return [(row, pairs) for row, pairs in out if pairs]


def chosen(mind, library, repo, base, tip, focus):
    """The pairs a focused review reads, or None for a review of its whole range."""
    if focus == "unread":
        row_id = range_id(library, base, tip)
        return next(
            (pairs for row, pairs in saved(mind, library, repo) if row[KEY] == row_id), []
        )
    if focus == "recheck":
        import _remodelling_handoff as handoff  # it reads the findings too

        return [one["paths"] for one in handoff.approvals(mind, library, repo, tip)["stale"]]
    return None


# --- the reading list, for the reviewer --------------------------------------------


def _shown(item):
    rank, weight, lead = item
    commits = " ".join(e["commit"][:8] for e in lead["events"])
    return (
        f"{rank:4}. {' and '.join(lead['paths'])}\n"
        f"      {len(lead['events'])} joint edits, weight {weight:.2f}: {commits}\n"
        f"      {', '.join(lead['evidence'])}"
    )


def describe(report, only=None):
    """The reading list as text. Ranks count every lead in the report."""
    first, picked, others = reading(report, only)
    out = ["Read these first, in this order:", *map(_shown, first)] if first else [
        "There are no leads to read."
    ]
    if picked:
        out += ["", "Then these, picked from the rest:", *map(_shown, picked)]
    if others:
        out += ["", f"Then, if there is time, the other {len(others)} in order:"]
        out += [f"{rank:4}. {' and '.join(lead['paths'])}" for rank, _, lead in others]
    if only is not None:
        known = {tuple(lead["paths"]) for lead in report["leads"]}
        out += [
            f"Not a lead in this report, so it cannot be assessed: {' and '.join(paths)}"
            for paths in only
            if tuple(paths) not in known
        ]
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print the order to read a report's leads in.")
    parser.add_argument("report", type=Path, help="JSON from _remodelling_discovery.py")
    parser.add_argument("--mind", type=Path, help="needed with --focus")
    parser.add_argument("--library")
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--focus", choices=findings.FOCUS, default="")
    args = parser.parse_args(argv)
    if args.focus and not (args.mind and args.library and args.repo):
        parser.error("--focus needs --mind, --library and --repo")
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        only = chosen(
            args.mind, args.library, args.repo, report["base"], report["tip"], args.focus
        ) if args.focus else None
        print(describe(report, only))
    except (OSError, KeyError, TypeError, ValueError, Refused,
            subprocess.SubprocessError) as error:
        parser.error(f"{type(error).__name__}: {error}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
