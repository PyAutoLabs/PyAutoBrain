"""Pick finished work that may hold a lesson worth keeping.

It ranks completed Mind records and Cortex project logs by wording that often
marks a lesson, such as a cause, a limit or a failed attempt. The ranking says
where to look. It does not say that a lesson is there. It writes nothing.
"""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import yaml

from _consolidation import BRAIN, WORK, outcome_of

SIGNS = {
    "cause": r"\b(because|caused by|root cause|due to|comes? from|the reason)\b",
    "limit": r">=|<=|≥|≤|\b(at least|at most|only (when|if|for|at|above|below|with)|outside)\b",
    "failure": r"\b(fail(s|ed|ure)?|wrong|worse|diverge[sd]?|rejected|no gain|did not|does not)\b",
    "comparison": r"\b(against|instead of|rather than|than|versus|vs)\b",
    "measurement": r"±|\b\d+(\.\d+)?e-?\d+\b|\b\d+(\.\d+)? ?(%|x\b)",
    "trap": r"\b(traps?|pitfalls?|beware|never|misleading|silent(ly)?|looks like)\b",
}
SIGNS = {name: re.compile(pattern, re.I) for name, pattern in SIGNS.items()}
TARGET = re.compile(r"^Target:\s*[`@]*([\w.-]+)", re.M)
LOG_LINE = re.compile(r"^- (\d{4}-\d{2}-\d{2}) ")
#: So that one busy repository cannot fill a batch.
PER_SUBJECT = 2


def plain(name):
    """One name for a repository and its package, so PyAutoFit matches autofit."""
    return name.casefold().removeprefix("py")


def tooling(root):
    """The repositories that run PyAutoLabs. Memory does not keep their history."""
    known = yaml.safe_load((root / "PyAutoMind/repos.yaml").read_text(encoding="utf-8"))
    return {
        plain(name) for name, repo in known["repos"].items()
        if repo.get("category") == "organ"
    }


def records(root, since, read_to=None):
    """Each record's path, subject, outcome and, for a log, its newest entry's date.

    `read_to` maps a log to the date an earlier batch reached, since logs grow.
    """
    mind = root / "PyAutoMind"
    for path in sorted(mind.glob("complete/[0-9]*/[0-9]*/*.md")):
        if "-".join(path.parts[-3:-1]) < since:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        outcome = outcome_of(text)
        target, work = TARGET.search(text), WORK.search(outcome)
        subject = target or work
        yield (
            path.relative_to(root).as_posix(),
            plain(subject.group(1)) if subject else "unknown",
            outcome,
            None,
        )
    for path in sorted(root.glob("PyAutoCortex/projects/*.md")):
        if path.name == "AGENTS.md":
            continue
        name = path.relative_to(root).as_posix()
        reached = (read_to or {}).get(name) or ""
        recent, newest, keep = [], "", False
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            entry = LOG_LINE.match(line)
            if entry:
                keep = entry.group(1) >= since and entry.group(1) > reached
                newest = max(newest, entry.group(1)) if keep else newest
            elif not line.startswith(" "):
                keep = False
            if keep:
                recent.append(line)
        if recent:
            yield name, path.stem, "\n".join(recent), newest


def find(root, since, limit=10, done=None):
    """The records to read first, with the wording that put them there.

    `done` maps each record already read to its `read_to`, or to "".
    """
    done = done or {}
    skip = tooling(root)
    counts, ranked = Counter(), []
    for path, subject, outcome, newest in records(root, since, done):
        # A log has been read only up to a date, which `records` applies.
        if path in done and not done[path]:
            counts["already read"] += 1
        elif subject in skip:
            counts["about our own tooling"] += 1
        else:
            counts["considered"] += 1
            hits = {n: len(p.findall(outcome)) for n, p in SIGNS.items()}
            signs = [name for name, number in hits.items() if number]
            # Kinds of sign first, so a long record cannot win on length alone.
            ranked.append((-len(signs), -sum(hits.values()), path, subject, signs, newest))
    chosen, used = [], Counter()
    for _, _, path, subject, signs, newest in sorted(ranked, key=lambda r: r[:3]):
        if len(chosen) == limit:
            break
        if signs and used[subject] < PER_SUBJECT:
            used[subject] += 1
            chosen.append({"record": path, "subject": subject, "signs": signs})
            if newest:
                chosen[-1]["read_to"] = newest
    return {"since": since, "counts": dict(counts), "records": chosen}


def month(text):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", text):
        raise argparse.ArgumentTypeError("give a month as YYYY-MM")
    return text


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", type=month, required=True, help="first month, YYYY-MM")
    parser.add_argument("--limit", type=int, default=10, help="most records to list")
    parser.add_argument(
        "--done", type=Path, nargs="*", default=[],
        help="earlier output of this script. Its records are skipped, and its logs resumed",
    )
    parser.add_argument("--root", type=Path, default=BRAIN.parent)
    args = parser.parse_args()
    try:
        done = {}
        for path in args.done:
            for entry in json.loads(path.read_text(encoding="utf-8"))["records"]:
                # The latest date wins, whatever order the files come in.
                known = done.get(entry["record"], "")
                done[entry["record"]] = max(known, entry.get("read_to", ""))
        outcome = find(args.root, args.since, args.limit, done)
    except (
        OSError, ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError,
    ) as error:
        parser.error(f"{type(error).__name__}: {error}")
    print(json.dumps(outcome, indent=2))
