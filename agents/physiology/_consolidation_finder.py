"""Pick finished software work that may hold a lesson worth keeping.

It ranks completed Mind records by wording that often marks a lesson, such as a
cause, a limit or a failed attempt. The ranking says where to look. It does not
say that a lesson is there. It leaves out records about science projects, never
opens a Cortex ledger and writes nothing.
"""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from _consolidation import (
    BRAIN, TARGET, WORK, outcome_of, plain, registry, science_repos, science_subject,
)

SIGNS = {
    "cause": r"\b(because|caused by|root cause|due to|comes? from|the reason)\b",
    "limit": r">=|<=|≥|≤|\b(at least|at most|only (when|if|for|at|above|below|with)|outside)\b",
    "failure": r"\b(fail(s|ed|ure)?|wrong|worse|diverge[sd]?|rejected|no gain|did not|does not)\b",
    "comparison": r"\b(against|instead of|rather than|than|versus|vs)\b",
    "measurement": r"±|\b\d+(\.\d+)?e-?\d+\b|\b\d+(\.\d+)? ?(%|x\b)",
    "trap": r"\b(traps?|pitfalls?|beware|never|misleading|silent(ly)?|looks like)\b",
}
SIGNS = {name: re.compile(pattern, re.I) for name, pattern in SIGNS.items()}
#: So that one busy repository cannot fill a batch.
PER_SUBJECT = 2
#: Work on the organs shares one place in that limit, however many organs there are.
OWN_TOOLING = "our own tooling"


def records(root, since):
    """Each record's path, subject and outcome. A science record has no outcome."""
    repos = registry(root)
    science = science_repos(root, repos)
    organs = {plain(name) for name, repo in repos.items() if repo.get("category") == "organ"}
    for path in sorted((root / "PyAutoMind").glob("complete/[0-9]*/[0-9]*/*.md")):
        if "-".join(path.parts[-3:-1]) < since:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        name = path.relative_to(root).as_posix()
        about = science_subject(text, repos, science)
        if about:
            yield name, about, None
            continue
        outcome = outcome_of(text)
        found = TARGET.search(text) or WORK.search(outcome)
        subject = plain(found.group(1)) if found else "unknown"
        yield name, OWN_TOOLING if subject in organs else subject, outcome


def find(root, since, limit=10, done=()):
    """The records to read first, with the wording that put them there."""
    counts, ranked = Counter(), []
    for path, subject, outcome in records(root, since):
        if outcome is None:
            counts["about a science project"] += 1
        elif path in done:
            counts["already read"] += 1
        else:
            counts["considered"] += 1
            hits = {n: len(p.findall(outcome)) for n, p in SIGNS.items()}
            signs = [name for name, number in hits.items() if number]
            # Kinds of sign first, so a long record cannot win on length alone.
            ranked.append((-len(signs), -sum(hits.values()), path, subject, signs))
    chosen, used = [], Counter()
    for _, _, path, subject, signs in sorted(ranked, key=lambda r: r[:3]):
        if len(chosen) == limit:
            break
        if signs and used[subject] < PER_SUBJECT:
            used[subject] += 1
            chosen.append({"record": path, "subject": subject, "signs": signs})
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
        help="earlier output of this script. Its records are skipped",
    )
    parser.add_argument("--root", type=Path, default=BRAIN.parent)
    args = parser.parse_args()
    try:
        done = {
            entry["record"]
            for path in args.done
            for entry in json.loads(path.read_text(encoding="utf-8"))["records"]
        }
        outcome = find(args.root, args.since, args.limit, done)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(f"{type(error).__name__}: {error}")
    print(json.dumps(outcome, indent=2))
