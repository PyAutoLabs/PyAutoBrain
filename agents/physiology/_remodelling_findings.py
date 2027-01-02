"""Remember Remodelling findings, their reviews and the human's rulings.

One JSON line per pair of files in one library, in the Mind's
`batches/remodelling/findings.jsonl`, written with the Mind writer's
`jsonl-upsert`. `reviews` and `rulings` only grow. A finding's state is worked
out from them (`state`) and never stored, so new evidence can reopen a ruling
without losing it.

The id is the pair's paths when it was first recorded. It stays the same when a
file moves: `paths` follows the move and `former_paths` keeps the old names.

A review is rebuilt from the discovery report and the reviewer's assessment
(`judge`), and discovery is run again to check the report, so an edited report or
result cannot be recorded. Unknown is null. An
unreadable line or an unknown version stops every write.

Reads committed Git objects and the Mind file. `--write` changes that one file
and commits nothing.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import warnings
from datetime import date
from pathlib import Path

import process_adaptation as pa  # puts the batch directory on the path
from _remodelling_discovery import discover, git
from _remodelling_judgement import COSTS, judge

FINDINGS_JSONL = "batches/remodelling/findings.jsonl"
VERSION = 1
KEY = "id"
LINKS = ("former_paths", "reviews", "rulings")
FIELDS = {KEY, "version", "library", "paths", *LINKS}
REVIEW = {
    "reviewer",
    "base",
    "tip",
    "gaps",
    "paths",
    "decision",
    "held",
    "evidence",
    "judgement",
}
RULING = {"ruling", "words", "source", "day", "tip", "seen", "reopen_on"}
DECISIONS = ("preserve", "defer", "propose")
#: A review that reads only some of its range's leads: the ones an earlier review
#: left unread, or approved findings whose files changed.
FOCUS = ("unread", "recheck")
STATES = {"approve": "approved", "defer": "deferred", "decline": "declined"}
#: Which newly cited commits put a ruling back to the human. A declined finding
#: needs another correction. An approval stands until the human rules again.
REOPEN = {"approve": "never", "defer": "any-cost", "decline": "correction"}
REOPEN_KINDS = {"any-cost": COSTS, "correction": COSTS[:1], "never": ()}
_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
#: What became of approved work, in the ledgers that keep it (Digestion's and
#: Reflection's). `reversed` is a change that was later undone. This ledger keeps none:
#: `_remodelling_handoff.py status` reads it from the Mind's own prompts and records.
RESULTS = ("shipped", "abandoned", "reversed")
_PULL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")


class Refused(ValueError):
    """Nothing was recorded, and why."""


def _pair(value):
    return (
        isinstance(value, list)
        and len(value) == 2
        and all(isinstance(path, str) and path for path in value)
    )


def _commits(value):
    return isinstance(value, list) and all(
        isinstance(sha, str) and _COMMIT.fullmatch(sha) for sha in value
    )


def _review_ok(review):
    # `focus` marks a review of a few chosen pairs. The first version had none.
    if not isinstance(review, dict) or set(review) - {"focus"} != REVIEW:
        return False
    if review.get("focus", FOCUS[0]) not in FOCUS:
        return False
    evidence = review["evidence"]
    costs = evidence.get("costs") if isinstance(evidence, dict) else None
    return (
        isinstance(review["reviewer"], str)
        and (review["base"] is None or _commits([review["base"]]))
        and _commits([review["tip"]])
        and _pair(review["paths"])
        and review["decision"] in DECISIONS
        and isinstance(review["held"], list)
        and isinstance(review["gaps"], list)
        and isinstance(review["judgement"], dict)
        and isinstance(costs, dict)
        and set(costs) == set(COSTS)
        and all(map(_commits, costs.values()))
    )


def _ruling_ok(ruling):
    return (
        isinstance(ruling, dict)
        and set(ruling) - {"review"} == RULING  # the first version did not name it
        and ("review" not in ruling or isinstance(ruling["review"], str))
        and ruling["ruling"] in list(STATES)
        and isinstance(ruling["words"], str)
        and bool(ruling["words"].strip())
        and isinstance(ruling["source"], str)
        and bool(pa._SOURCE.fullmatch(ruling["source"]))
        and isinstance(ruling["day"], str)
        and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", ruling["day"]))
        and _commits([ruling["tip"]])
        and _commits(ruling["seen"])
        and ruling["reopen_on"] in list(REOPEN_KINDS)
    )


def validate(row):
    """Problems with one whole row, none when it may be written."""
    if not isinstance(row, dict):
        return ["not an object"]
    if row.get("version") != VERSION:
        return [f"version {row.get('version')!r} is not {VERSION}"]
    if set(row) != FIELDS:
        return [f"missing or unknown fields {sorted(set(row) ^ FIELDS)}"]
    checks = {
        "library": isinstance(row["library"], str)
        and re.fullmatch(r"[\w.-]+", row["library"]),
        "paths": _pair(row["paths"]),
        "former_paths": isinstance(row["former_paths"], list)
        and all(map(_pair, row["former_paths"])),
        "reviews": isinstance(row["reviews"], list)
        and row["reviews"]
        and all(map(_review_ok, row["reviews"])),
        "rulings": isinstance(row["rulings"], list)
        and all(map(_ruling_ok, row["rulings"])),
    }
    if checks["paths"] and checks["former_paths"]:
        first = [*row["former_paths"], row["paths"]][0]
        checks[KEY] = row[KEY] == finding_id(row["library"], first)
    return [f"bad {field}" for field, ok in checks.items() if not ok]


def digest(value):
    """A short name for one exact review or ruling."""
    text = json.dumps(value, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def finding_id(library, paths):
    return f"{library}:{'|'.join(paths)}"


def read(text, check=validate):
    """(rows by id, problems by line number). `check` is the ledger's own."""
    rows, problems = {}, []
    for number, line in enumerate(text.splitlines(), 1):
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            problems.append(f"line {number}: not JSON")
            continue
        found = check(row)
        if not found and row[KEY] in rows:
            found = [f"a second row for {row[KEY]}"]
        problems += [f"line {number}: {problem}" for problem in found]
        if not found:
            rows[row[KEY]] = row
    return rows, problems


def load(mind, ref=None, ledger=FINDINGS_JSONL, check=validate):
    """The recorded rows, in the working tree or at `ref` when the Mind is a Git
    checkout that has it. Refuses when any line cannot be read."""
    path = Path(mind) / ledger
    try:
        if ref and _exists(mind, ref, ledger):
            text = git(mind, "show", f"{ref}:{ledger}").decode("utf-8")
        else:
            text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise Refused(f"{path}: {error}") from error
    rows, problems = read(text, check)
    if problems:
        raise Refused(f"{path} has unreadable records: " + "; ".join(problems))
    return rows


# --- what a row says -----------------------------------------------------------


def cited(row, kinds=COSTS):
    """Every cost commit the row's reviews cite, oldest review first."""
    return list(
        dict.fromkeys(
            sha
            for review in row["reviews"]
            for kind in kinds
            for sha in review["evidence"]["costs"][kind]
        )
    )


def new_evidence(row):
    """Commits cited since the last ruling that put it back to the human."""
    if not row["rulings"]:
        return []
    last = row["rulings"][-1]
    kinds = REOPEN_KINDS[last["reopen_on"]]
    return [sha for sha in cited(row, kinds) if sha not in last["seen"]]


def state(row):
    """`awaiting-ruling`, `approved`, `deferred`, `declined`, `reopened`, or
    `noted` for a finding that proposes nothing and has no ruling."""
    if new_evidence(row):
        return "reopened"
    if row["rulings"]:
        return STATES[row["rulings"][-1]["ruling"]]
    latest = row["reviews"][-1]["decision"]
    return "awaiting-ruling" if latest == "propose" else "noted"


def reviewed_since_approval(row):
    """Whether the standing approval answered an earlier review than the latest, so
    that nothing can act on it until the human rules again."""
    return state(row) == "approved" and row["rulings"][-1].get("review") != digest(
        row["reviews"][-1]
    )


def is_ancestor(repo, old, new):
    """Whether `old` is `new` or behind it. None when Git cannot say."""
    try:
        git(repo, "merge-base", "--is-ancestor", old, new)
    except subprocess.CalledProcessError as error:
        return False if error.returncode == 1 else None
    except (OSError, subprocess.SubprocessError):
        return None
    return True


def stale(repo, row, tip):
    """Whether either file changed since the last review. None when unknown."""
    reviewed = row["reviews"][-1]["tip"]
    if not is_ancestor(repo, reviewed, tip):
        return None
    try:
        names = git(
            repo, "diff", "--name-only", "--no-renames", reviewed, tip, "--", *row["paths"]
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return bool(names)


# --- recording a review --------------------------------------------------------


def renames(repo, old, new):
    """{path at `old`: path at `new`} for files moved between two commits.

    Followed commit by commit, as discovery does, so a new file that takes a moved
    file's name is not mistaken for it.
    """
    log = ("log", "--reverse", "--topo-order", "--no-merges", "--format=")
    find = ("--name-status", "-z", "-M", "-l100", "--diff-filter=R")
    fields = git(repo, *log, *find, f"{old}..{new}").decode("utf-8", "surrogateescape")
    parts = [part for part in fields.split("\0") if part.strip()]
    now = {}
    for source, target in zip(parts[1::3], parts[2::3]):
        first = next((path for path, at in now.items() if at == source), None)
        if first is not None:
            now[first] = target
        elif source not in now:
            now[source] = target
    return now


def _compare(repo, reviewed, tip):
    """(whether `tip` follows `reviewed`, renames from the older to the newer).

    (None, {}) when Git cannot order them: missing history or a diverged branch.
    """
    if is_ancestor(repo, reviewed, tip):
        return True, renames(repo, reviewed, tip)
    if is_ancestor(repo, tip, reviewed):
        return False, renames(repo, tip, reviewed)
    return None, {}


def _same_pair(row, paths, follows, moved):
    """Whether the row is about `paths`, following moves in either direction."""
    old, new = (row["paths"], paths) if follows else (paths, row["paths"])
    return sorted(moved.get(path, path) for path in old) == new


def _review(outcome, finding, focus=""):
    return {
        **({"focus": focus} if focus else {}),
        **{key: outcome[key] for key in ("reviewer", "base", "tip", "gaps")},
        **{
            key: finding[key]
            for key in ("paths", "decision", "held", "evidence", "judgement")
        },
    }


def check_report(repo, report, main):
    """Refuse a report whose tip is not on `main` or that discovery, run again on
    this clone, does not give."""
    base, tip, limits = (report.get(key) for key in ("base", "tip", "limits"))
    if not _commits([base, tip]) or not isinstance(limits, dict):
        raise Refused("the report has no resolved base and tip")
    on_main = is_ancestor(repo, tip, main)
    if on_main is None:
        raise Refused(f"cannot tell whether {tip[:12]} is on {main}: fetch full history")
    if not on_main:
        raise Refused(f"{tip[:12]} is not on {main}: review only what is on it")
    options = {{"bytes_per_blob": "size"}.get(key, key): n for key, n in limits.items()}
    try:
        again = json.loads(json.dumps(discover(repo, base, tip, **options)))
    except TypeError as error:
        raise Refused("the report has unknown limits") from error
    if again != json.loads(json.dumps(report)):
        raise Refused("discovery on this clone does not give this report: run it again")


def _exists(repo, tip, path):
    try:
        git(repo, "cat-file", "-e", f"{tip}:{path}")
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def updates(repo, library, report, assessment, rows, main="origin/main", focus=""):
    """(upsert rows that record this review, {pair: why it was left out})."""
    outcome = judge(repo, report, assessment)
    check_report(repo, report, main)
    rows = [row for row in rows.values() if row["library"] == library]
    order = {
        tip: _compare(repo, tip, outcome["tip"])
        for tip in {row["reviews"][-1]["tip"] for row in rows}
    }
    out, left_out = [], {}
    for finding in outcome["findings"]:
        paths, review = finding["paths"], _review(outcome, finding, focus)
        if any(review in row["reviews"] for row in rows):
            continue
        name = " and ".join(paths)
        gone = [path for path in paths if not _exists(repo, outcome["tip"], path)]
        if gone:
            left_out[name] = f"not in the reviewed tip: {', '.join(gone)}"
            continue
        found = [
            row
            for row in rows
            if _same_pair(row, paths, *order[row["reviews"][-1]["tip"]])
        ]
        if len(found) > 1:
            left_out[name] = "matches several recorded findings: " + ", ".join(
                row[KEY] for row in found
            )
            continue
        # A finding recorded under an earlier name could be this one, so an
        # unknown order refuses a new row as well as an addition to an old one.
        compared = [order[row["reviews"][-1]["tip"]][0] for row in found or rows]
        if None in compared:
            left_out[name] = (
                "cannot compare with an earlier review: use a clone with full "
                "history"
            )
            continue
        if not found:
            new_id = finding_id(library, paths)
            if any(row[KEY] == new_id for row in rows):
                left_out[name] = f"{new_id} is now about other files"
                continue
            out.append(
                {
                    KEY: new_id,
                    "version": VERSION,
                    "library": library,
                    "paths": paths,
                    "former_paths": [],
                    "reviews": [review],
                    "rulings": [],
                }
            )
            continue
        (old,) = found
        if not compared[0]:
            left_out[name] = "stale: a later review of this finding is recorded"
        else:
            new = {KEY: old[KEY], "reviews": [review]}
            if paths != old["paths"]:
                new.update(paths=paths, former_paths=[old["paths"]])
            out.append(new)
    return out, left_out


# --- recording a ruling --------------------------------------------------------


def statement(words, source, day=None, gh=None):
    """(the day, whether it was said in chat) of the human's own words, checked at
    their source. Refuses in a shift: only the human's own session records a ruling."""
    if pa.shift_session():
        raise Refused("a ruling is recorded only from the human's own session")
    if not (words or "").strip():
        raise Refused("the ruling is empty: record the human's own words")
    match = pa._SOURCE.fullmatch((source or "").strip())
    if not match:
        raise Refused("the source must be a GitHub comment URL or `chat YYYY-MM-DD`")
    if match["chat"]:
        if day not in (None, match["chat"]):
            raise Refused(f"the day {day} is not the chat's date")
        day = match["chat"]
    else:
        comment, why = pa.read_comment(gh or pa._gh_run, source)
        if why:
            raise Refused(why)
        if pa._norm(words) not in pa._norm(comment["body"]):
            raise Refused("the comment does not hold those words")
        day = day or comment["day"]
    fault = pa._day_fault(day)
    if fault:
        raise Refused(f"the ruling's day {fault}")
    if not match["chat"]:
        apart = date.fromisoformat(day) - date.fromisoformat(comment["day"])
        if abs(apart.days) > 1:
            raise Refused(f"the comment was posted on {comment['day']}, not {day}")
    return day, bool(match["chat"])


def refuse_repeat(row, new, chat):
    """One statement rules once. Replayed after new evidence or another ruling, it
    would answer something the human had not seen when they made it."""
    for old in row["rulings"]:
        if old["source"] == new["source"] and (
            not chat or pa._norm(old["words"]) == pa._norm(new["words"])
        ):
            raise Refused("that statement is already recorded: a new ruling needs new words")


def closed_pull(source, merged, gh=None):
    """The day GitHub says this pull request was merged, or closed without being merged."""
    match = _PULL.fullmatch(source)
    if not match:
        raise Refused("the source must be the pull request's URL")
    try:
        done = (gh or pa._gh_run)(["api", f"repos/{match[1]}/pulls/{match[2]}"])
        pull = json.loads(done.stdout) if done.returncode == 0 else {}
    except (OSError, ValueError, subprocess.SubprocessError):
        pull = {}
    if pull.get("state") != "closed" or pull.get("merged") is not merged:
        raise Refused(f"GitHub does not say that {source} was "
                      + ("merged" if merged else "closed unmerged"))
    return pull["closed_at"][:10]


def ruling_update(row, ruling, words, source, day=None, reopen_on=None, gh=None):
    """The upsert row that adds the human's ruling, in their own words."""
    if ruling not in STATES:
        raise Refused(f"the ruling must be one of {', '.join(STATES)}")
    day, chat = statement(words, source, day, gh)
    latest = row["reviews"][-1]
    if ruling == "approve" and latest["decision"] != "propose":
        raise Refused("the latest review does not propose a change to approve")
    new = {
        "ruling": ruling,
        "words": words.strip(),
        "source": source.strip(),
        "day": day,
        "tip": latest["tip"],
        "seen": cited(row),
        "reopen_on": reopen_on or REOPEN[ruling],
        "review": digest(latest),
    }
    if new["reopen_on"] not in REOPEN_KINDS:
        raise Refused(f"reopen on one of {', '.join(REOPEN_KINDS)}")
    if new in row["rulings"][-1:]:
        return None
    refuse_repeat(row, new, chat)
    return {KEY: row[KEY], "rulings": [new]}


# --- writing -------------------------------------------------------------------


def op(row, ledger=FINDINGS_JSONL, union=LINKS):
    """The Mind writer's op for one upsert row."""
    return {
        "op": "jsonl-upsert",
        "path": ledger,
        "key": KEY,
        "row": row,
        "union": list(union),
    }


def apply(text, new_rows, check=validate, union=LINKS):
    """`text` with the upserts applied. Refuses to produce an unreadable file."""
    import _mind_writer  # `process_adaptation` put its directory on the path

    for row in new_rows:
        text = _mind_writer.jsonl_upsert(text, KEY, row, union)
    problems = read(text, check)[1]
    if problems:
        raise Refused("the result would not be readable: " + "; ".join(problems))
    return text


def write(mind, ledger, new_rows, check=validate, union=LINKS, save=True):
    """Apply the upserts to one ledger of this Mind checkout. Without `save`, only
    check that they would leave it readable."""
    path = Path(mind) / ledger
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    result = apply(text, new_rows, check, union)
    if save and new_rows:
        path.parent.mkdir(parents=True, exist_ok=True)
        fresh = path.with_suffix(".tmp")
        fresh.write_text(result, encoding="utf-8")
        os.replace(fresh, path)


def _library(mind, name, repo):
    """`name`, when the Mind knows it and `repo` is a clone of it."""
    from _repo_paths import manifest_field

    known = manifest_field((mind / "repos.yaml").read_text(encoding="utf-8"), "github")
    if name not in known:
        raise Refused(f"{name} is not in the Mind's repos.yaml")
    url = git(repo, "remote", "get-url", "origin").decode().strip()
    cloned = re.split(r"[/:]", url.rstrip("/"))[-1].removesuffix(".git")
    if cloned.lower() != known[name].rsplit("/")[-1].lower():
        raise Refused(f"{repo} is a clone of {cloned}, not {name}")
    return name


def _load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _describe(row, repo, tip):
    lines = [f"{state(row):16} {row[KEY]}"]
    fresh = new_evidence(row)
    if fresh:
        lines.append("  new evidence: " + ", ".join(sha[:8] for sha in fresh))
    if repo:
        changed = {True: "changed", False: "unchanged", None: "unknown"}
        lines.append(f"  files since review: {changed[stale(repo, row, tip)]}")
    if reviewed_since_approval(row):
        lines.append("  reviewed again since you approved it: it needs a new ruling")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--mind", type=Path, required=True)
    verbs = parser.add_subparsers(dest="verb", required=True)
    record = verbs.add_parser("record", help="record a reviewed assessment")
    record.add_argument("library", help="the library's name in the Mind's repos.yaml")
    record.add_argument("repo", type=Path)
    record.add_argument("report", type=Path)
    record.add_argument("assessment", type=Path)
    record.add_argument("--focus", choices=FOCUS, default="", help="as the plan named it")
    rule = verbs.add_parser("rule", help="record the human's ruling")
    rule.add_argument("id")
    rule.add_argument("ruling", choices=STATES)
    rule.add_argument("--words", required=True)
    rule.add_argument("--source", required=True)
    rule.add_argument("--day")
    rule.add_argument("--reopen-on", choices=REOPEN_KINDS)
    for verb in (record, rule):
        verb.add_argument("--write", action="store_true", help="update the Mind file")
    show = verbs.add_parser("list", help="show each finding and its state")
    show.add_argument("--repo", type=Path, help="also say whether the files changed")
    show.add_argument("--library", help="only this library; required with --repo")
    show.add_argument("--tip", default="origin/main")
    args = parser.parse_args(argv)
    # Old source files can warn when parsed. That says nothing about the review.
    warnings.simplefilter("ignore", SyntaxWarning)
    if args.verb == "list" and args.repo and not args.library:
        parser.error("--repo needs --library")
    left_out = {}
    try:
        rows = load(args.mind)
        if args.verb == "list":
            for row in rows.values():
                if args.library in (None, row["library"]):
                    print(_describe(row, args.repo, args.tip))
            return 0
        if args.verb == "record":
            here = str(Path(__file__).resolve().parent)
            if here not in sys.path:
                sys.path.append(here)
            import _remodelling_record  # here, as it reads this module

            made = _remodelling_record.check(
                args.mind,
                args.repo,
                _library(args.mind, args.library, args.repo),
                _load_json(args.report),
                _load_json(args.assessment),
                focus=args.focus,
            )
            _remodelling_record.write(args.mind, made, save=args.write)
            new = made["ops"]
            left_out = {**made["left_out"], **{f"bug in {f}": w for f, w in made["lost_bugs"].items()}}
        else:
            if args.id not in rows:
                raise Refused(f"no finding {args.id}")
            update = ruling_update(
                rows[args.id], args.ruling, args.words, args.source, args.day, args.reopen_on
            )
            new = [update] if update else []
            write(args.mind, FINDINGS_JSONL, new, save=args.write)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    for name, why in left_out.items():
        print(f"left out: {name}: {why}")
    print(f"{len(new)} row(s) " + ("written" if args.write else "to write (use --write)"))
    return 1 if left_out else 0


if __name__ == "__main__":
    raise SystemExit(main())
