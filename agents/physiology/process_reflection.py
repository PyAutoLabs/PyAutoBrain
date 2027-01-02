"""Reflection (knowledge review orchestrator) behind the process contract.

A cycle takes one topic of PyAutoMemory, reads a bounded pack of it, and asks how good
our understanding is: what we claim, what the recorded evidence bears, and what is
missing. One session writes the review and another, which did not, judges it. The result
is a list of proposals. It changes no Memory page and adds nothing to a reading list. A
review opens no paper. The lookup that ends a cycle does, for what the review could not
settle. Its executor is `review`, which the registry never lets hold a merge tier.

It belongs to knowledge. It judges no software (Metacognition), draws no lesson from
finished work (Consolidation), and never opens a Cortex ledger.

One folder holds a cycle: `pack.json`, the author's `review.json`, the second reader's
`second.json`, the lookup's `lookup.json` and `lookup_second.json`, then `outcome.json` and
`report.md`. Run as a script, or as
`pyauto-brain reflection`:

    plan                        rank the topics worth a review, and say why
    collect <topic> <folder>    make the pack and the author's brief
    check <folder>              hold the review to its evidence; write the report
                                and the next session's brief, through to the lookup
    lookup <folder>             choose what the lookup asks published papers
    search, fetch <folder> ...  how the lookup's session finds and reads a paper
    record <folder> --write     remember it in the Mind
    list                        every finding and its state
    rule <id> accept|defer|decline --words ... --source ... --write
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import subprocess
import sys
from pathlib import Path
from string import Template

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from _contract import Process, brief_module  # noqa: E402
import _reflection_check as checker  # noqa: E402
import _reflection_ledger as ledger  # noqa: E402
import _reflection_lookup as lookups  # noqa: E402
import _reflection_memory as memory_reader  # noqa: E402
import _reflection_papers as papers  # noqa: E402
import _reflection_report as report  # noqa: E402

BRAIN = _HERE.parents[1]
TOPICS_KEY = "topics"
LIBRARY = "PyAutoMemory"
#: A topic nobody has touched is worth another look after this long, as the field moves.
STALE_DAYS = 365
#: For this long after a review whose findings the human accepted, its topic waits behind
#: the others.
CORRECTED_DAYS = 90
#: With this many recommendations waiting, more reviews only lengthen the queue.
BACKLOG = 12
PACK, REVIEW, SECOND, OUTCOME, REPORT = (
    "pack.json", "review.json", "second.json", "outcome.json", "report.md")
ASKED, LOOKUP, LOOKUP_SECOND = "asked.json", "lookup.json", "lookup_second.json"
BRIEFS = {"author": "author_brief.md", "reviewer": "reviewer_brief.md",
          "lookup": "lookup_brief.md", "lookup reviewer": "lookup_reviewer_brief.md"}
#: Each brief's heading in the template.
PARTS = {"author": "Author", "reviewer": "Second reader",
         "lookup": "Lookup", "lookup reviewer": "Second reader of a lookup"}


def named(brief: dict) -> list[str]:
    """The topics the brief's Reflection block names, in order."""
    block = brief_module().processes_of(brief).get("reflection") or {}
    node = (block.get("block") or {}).get(TOPICS_KEY)
    return [" ".join(child["text"].split()) for child in node["children"]] if node else []


def scope_errors(brief: dict) -> list[str]:
    """What is wrong with how the block names its topics."""
    if "reflection" not in brief_module().processes_of(brief):
        return []
    names, errors, seen = named(brief), [], set()
    if not names:
        errors.append("missing or empty: name each topic as <wiki>/<page>")
    for name in names:
        if not memory_reader.TOPIC.fullmatch(name):
            errors.append(f"{name!r} is not a topic such as lensing/mass-sheet-degeneracy")
        elif name in seen:
            errors.append(f"{name} named twice")
        seen.add(name)
    return [f"brief.processes.reflection.{TOPICS_KEY}: {error}" for error in errors]


def last_cycles(cycles: dict) -> dict:
    """{topic: its latest cycle}."""
    out = {}
    for row in sorted(cycles.values(), key=lambda r: (r["day"], r[ledger.KEY])):
        out[row["topic"]] = row
    return out


def waiting(rows: dict, memory=None) -> list[str]:
    return [i for i, row in rows.items() if ledger.state(row, memory) in ledger.WAITING]


def backlog_reason(rows: dict, memory) -> str:
    n = len(waiting(rows, memory))
    return f"{n} recommendations already wait for your ruling: rule on some first" \
        if n >= BACKLOG else ""


def topic_reason(memory, topic: str, last: dict, day: str) -> str:
    """Why a topic needs no review now, or ""."""
    try:
        basis = memory_reader.basis_print(memory, topic)
    except ValueError as error:
        return str(error)
    row = last.get(topic)
    if row is None or row["basis"] != basis:
        return ""
    age = _dt.date.fromisoformat(day) - _dt.date.fromisoformat(row["day"])
    if age.days >= STALE_DAYS:
        return ""
    return f"reviewed on {row['day']}, and neither the page nor its evidence has changed since"


class Reflection(Process):
    NAME = "reflection"

    def report(self, mind: Path, brief: dict) -> list[dict]:
        """Every topic the brief names, with why it cannot be reviewed."""
        from process_adaptation import organ_beside

        root = organ_beside(Path(mind), LIBRARY)
        base = {"library": LIBRARY, "repo": str(root)}
        try:
            memory = memory_reader.Memory(root)
            rows = ledger.load(mind, "origin/main")
            last = last_cycles(ledger.load_cycles(mind, "origin/main"))
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            return [{**base, "name": n, "eligible": False, "reason": str(error)}
                    for n in named(brief)]
        full, day = backlog_reason(rows, memory), ledger.today()
        out = []
        for name in named(brief):
            why = topic_reason(memory, name, last, day) or full
            out.append({**base, "name": name, "eligible": not why, "reason": why})
        return out

    def candidates(self, mind: Path, brief: dict) -> list[dict]:
        return [topic for topic in self.report(mind, brief) if topic["eligible"]]

    def admits(self, records: list[dict], brief: dict):
        """`_brief.scope`'s three answers, for topics: only those the block names."""
        names, kept, rejected = named(brief), [], []
        for record in records:
            if record["name"] not in names:
                rejected.append((record["name"], "topic not named by the brief"))
            elif not record["eligible"]:
                rejected.append((record["name"], record["reason"]))
            else:
                kept.append(record)
        return kept, rejected, names

    def digest_line(self, brief: dict, mind: Path | None = None) -> str:
        """One line per named topic, and nothing for a brief that names none."""
        if mind is None:
            return ""
        return "\n".join(f"Reflection: {t['name']} — {t['reason'] or 'can run'}"
                         for t in self.report(mind, brief))


PROCESS = Reflection()


# --- planning ----------------------------------------------------------------------


def plan(memory, rows: dict, cycles: dict, day: str) -> tuple[list[dict], dict]:
    """(topics worth a review, most useful first; {topic: why not now}).

    The order comes from counts alone: how many pages rely on the topic, how much
    evidence was filed under it that its page does not use, and whether anyone has
    reviewed it. A topic whose last review the human has just accepted comes after the
    others: what changed is most likely that correction. It says where a review could
    matter, not where the science is wrong."""
    last, ranked, rested = last_cycles(cycles), [], {}
    fixed = corrected(rows, last, day)
    for row in memory_reader.survey(memory):
        topic = row["topic"]
        why = topic_reason(memory, topic, last, day)
        if why:
            rested[topic] = why
            continue
        fresh, reach, seen = len(row["fresh"]), row["reach"], topic in last
        points = min(reach, 10) + 2 * min(fresh, 10) + (0 if seen else 5)
        because = [f"{reach} pages rely on it",
                   f"{fresh} papers with findings are filed under it and not on the page",
                   f"changed since its review on {last[topic]['day']}" + (
                       ", whose corrections you accepted" if topic in fixed else "") if seen
                   else "never reviewed"]
        ranked.append({**row, "points": points, "because": because})
    ranked.sort(key=lambda r: (r["topic"] in fixed, -r["points"], r["topic"]))
    return ranked, rested


def corrected(rows: dict, last: dict, day: str) -> set[str]:
    """The topics whose latest review gave a finding the human accepted, for
    `CORRECTED_DAYS` after that review."""
    today, out = _dt.date.fromisoformat(day), set()
    for topic, cycle in last.items():
        age = (today - _dt.date.fromisoformat(cycle["day"])).days
        if age < CORRECTED_DAYS and any(
                rows[i]["rulings"] and rows[i]["rulings"][-1]["ruling"] == "accept"
                and rows[i]["rulings"][-1]["day"] >= cycle["day"]
                for i in cycle["findings"] if i in rows):
            out.add(topic)
    return out


# --- one cycle, in one folder --------------------------------------------------------


def _read(folder: Path, name: str):
    return json.loads((folder / name).read_text(encoding="utf-8"))


def _write(folder: Path, name: str, value) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    text = value if isinstance(value, str) else json.dumps(value, indent=1, ensure_ascii=False)
    (folder / name).write_text(text.rstrip("\n") + "\n", encoding="utf-8")


def brief_for(role: str, folder: Path, topic: str, question: str = "", budget=None,
              memory_root: Path | None = None, own: Path | None = None) -> str:
    """The brief one session gets. `own` is where the second reader writes, when that is
    not the cycle's folder."""
    text = (_HERE / "reflection_brief_template.md").read_text(encoding="utf-8")
    part = text.split(f"\n## {PARTS[role]}\n", 1)[1].split("\n## ", 1)[0]
    budget = {**memory_reader.BUDGET, **(budget or {})}
    return Template(part.strip()).substitute(
        topic=topic, folder=folder, own=own or folder, memory=memory_root or "PyAutoMemory",
        question=question or "none: judge the topic as a whole",
        script=Path(__file__).resolve(),
        example=BRAIN / "tests/fixtures/reflection",
        kinds="\n".join(f"  - `{k}`: {v}" for k, v in checker.KINDS.items()),
        actions=", ".join(f"`{a}`" for a in checker.ACTIONS),
        lookup_actions=", ".join(f"`{a}`" for a, kind in checker.ACTIONS.items()
                                 if kind != checker.READ),
        **{f"max_{k}": v for k, v in papers.BUDGET.items()},
        **{f"max_{k}": v for k, v in budget.items()}) + "\n"


def collect(memory, topic: str, folder: Path, rows: dict, cycles: dict, question="",
            budget=None) -> dict:
    """Make a cycle's pack, with what earlier cycles said, and its author's brief."""
    pack = memory_reader.collect(memory, topic, budget, question)
    last = last_cycles(cycles).get(topic)
    earlier = {
        "findings": ledger.about(memory, rows, topic),
        "missed_last_time": last["missed"] if last else [],
        "unchecked_last_time": last["unchecked"] if last else [],
    }
    _write(folder, PACK, {**pack, "earlier": earlier})
    _write(folder, BRIEFS["author"], brief_for(
        "author", folder, topic, question, pack["budget"], memory.root))
    return pack


def judge(memory, folder: Path, rows: dict, projects=(), second: Path | None = None,
          names: tuple[str, ...] | None = None, looked_second: Path | None = None) -> dict:
    """The outcome of one cycle's folder. `second` and `looked_second` are the second
    readers' files when they are elsewhere. `names` replaces the four sessions' own names,
    in the order they run, as a shift does."""
    pack = _read(folder, PACK)
    pack.pop("earlier", None)
    review = _read(folder, REVIEW)
    path = second or folder / SECOND
    other = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    if names:
        review = {**review, "author": names[0]}
        other = other and {**other, "reviewer": names[1]}
    outcome = ledger.compare(
        checker.check(memory, pack, review, other, projects), rows, memory)
    answers = lookups.read(folder, LOOKUP)
    if answers is None:
        outcome["to_look_up"] = [f["id"] for f in lookups.open_findings(outcome)] \
            if outcome["reviewer"] else []
        return outcome
    judged = _read(looked_second.parent, looked_second.name) if looked_second \
        else lookups.read(folder, LOOKUP_SECOND)
    if names:
        answers = {**answers, "reader": names[2]}
        judged = judged and {**judged, "reviewer": names[3]}
    outcome["lookup"] = lookups.check(
        memory, folder, outcome, _read(folder, ASKED), answers, judged)
    return outcome


def ask(memory, folder: Path, outcome: dict, chosen=()) -> dict:
    """Write what a lookup is asked and its reader's brief, in the cycle's folder."""
    question = lookups.asked(memory, outcome, chosen)
    _write(folder, ASKED, question)
    _write(folder, BRIEFS["lookup"], brief_for(
        "lookup", folder, outcome["topic"], memory_root=memory.root))
    return question


def project_names(root: Path) -> list[str]:
    """What the Cortex's map calls its science projects. A one-word name such as
    `euclid` is also ordinary science, so only names with an underscore are matched."""
    from _science_projects import registry, science_names

    return sorted(n for n in science_names(root, registry(root)) if "_" in n)


# --- the command ---------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pyauto-brain reflection", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=BRAIN.parent,
                        help="folder holding the PyAutoMemory, PyAutoMind and PyAutoCortex "
                        "checkouts. Of the Cortex, only projects.yaml is read")
    parser.add_argument("--memory", type=Path, help="another PyAutoMemory checkout")
    parser.add_argument("--mind", type=Path, help="another PyAutoMind checkout")
    verbs = parser.add_subparsers(dest="verb", required=True)
    p = verbs.add_parser("plan", help="rank the topics worth a review")
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--json", action="store_true")
    p = verbs.add_parser("collect", help="make one topic's pack and the author's brief")
    p.add_argument("topic", help="<wiki>/<page>, such as lensing/mass-sheet-degeneracy")
    p.add_argument("folder", type=Path)
    p.add_argument("--question", default="", help="what you want to know about it")
    for name, size in memory_reader.BUDGET.items():
        p.add_argument(f"--{name}", type=int, default=size, help=f"default {size}")
    p = verbs.add_parser("check", help="hold a review to its evidence and write the report")
    p.add_argument("folder", type=Path)
    p.add_argument("--second", type=Path, help="the second reader's file, when it is in "
                   "another folder. The outcome and report are then written beside it")
    p = verbs.add_parser("lookup", help="choose what the lookup asks published papers. "
                        "`check` prepares one for the open findings by itself")
    p.add_argument("folder", type=Path)
    p.add_argument("--finding", action="append", default=[], metavar="ID",
                   help="such as f2. Without it, the open ones")
    p = verbs.add_parser("search", help="find papers on arXiv, for a lookup")
    p.add_argument("folder", type=Path)
    p.add_argument("terms", help="scientific words, all of which must match")
    p = verbs.add_parser("fetch", help="fetch one paper into the folder, for a lookup")
    p.add_argument("folder", type=Path)
    p.add_argument("paper", help="an arXiv id (full text) or a DOI (its abstract)")
    p = verbs.add_parser("record", help="remember a checked review in the Mind")
    p.add_argument("folder", type=Path)
    p.add_argument("--tokens", type=int, help="what the sessions used, if known")
    p.add_argument("--minutes", type=int)
    r = verbs.add_parser("rule", help="record the human's ruling, in their words")
    r.add_argument("id")
    r.add_argument("ruling", choices=ledger.RULINGS)
    r.add_argument("--words", required=True)
    r.add_argument("--source", required=True, help="a comment URL, or `chat YYYY-MM-DD`")
    r.add_argument("--day")
    done = verbs.add_parser("result", help="record what became of an accepted finding")
    done.add_argument("id")
    done.add_argument("result", choices=ledger.RESULTS)
    done.add_argument("source", help="the pull request's URL. GitHub is asked what became of it")
    for one in (p, r, done):
        one.add_argument("--write", action="store_true", help="update the Mind's files")
    verbs.add_parser("list", help="every finding and its state")
    return parser


def _plan(args, memory, rows, cycles) -> None:
    ranked, rested = plan(memory, rows, cycles, ledger.today())
    full = backlog_reason(rows, memory)
    if args.json:
        print(json.dumps({"hold": full, "topics": ranked[: args.limit], "rested": rested},
                         indent=1, ensure_ascii=False))
        return
    if full:
        print(f"# {full}")
    for row in ranked[: args.limit]:
        print(f"- {row['topic']}\n  # {'; '.join(row['because'])}")
    print(f"# {len(ranked)} topics could be reviewed; {len(rested)} have not changed since "
          "their last review")


def publish(folder: Path, outcome: dict) -> None:
    """Write the outcome for a program and the report for a person."""
    _write(folder, OUTCOME, outcome)
    _write(folder, REPORT, report.markdown(outcome))


def _check(args, memory, rows) -> tuple[dict, Path]:
    second = getattr(args, "second", None)
    if second and not second.is_file():
        raise ledger.Refused(f"no file {second}")
    outcome = judge(memory, args.folder, rows, project_names(args.root), second)
    folder = second.parent if second else args.folder
    publish(folder, outcome)
    return outcome, folder


def _say_asked(folder: Path, question: dict) -> None:
    print("Asking published papers about " + ", ".join(f["id"] for f in question["findings"])
          + f"\nNext: give {folder / BRIEFS['lookup']} to a fresh session that can use the web")


def _ask(args, memory, rows) -> None:
    """Prepare a lookup of the findings a person chose, once two sessions reviewed them."""
    if (args.folder / LOOKUP).exists():
        raise ledger.Refused(f"{args.folder} already holds a lookup: use a copy of the folder")
    outcome = judge(memory, args.folder, rows, project_names(args.root))
    if not outcome["reviewer"]:
        raise ledger.Refused("have the review read a second time first")
    _say_asked(args.folder, ask(memory, args.folder, outcome, args.finding))


def _say_lookup(folder: Path, outcome: dict, memory) -> None:
    """The state of a cycle's lookup, and the brief for whoever is next."""
    found = outcome.get("lookup")
    if not found:
        before = lookups.read(folder, ASKED) or {}
        chosen = before.get("fingerprint") == outcome["fingerprint"] and before.get("chosen")
        if chosen or outcome["to_look_up"]:
            _say_asked(folder, ask(memory, folder, outcome, chosen or ()))
        return
    for one in found["answers"]:
        print(f"{one['decision']:12} lookup {one['finding']}: {one['answer']}")
        for why in one["held"]:
            print(f"  {why}")
    if found["reviewer"] is None:
        _write(folder, BRIEFS["lookup reviewer"], brief_for(
            "lookup reviewer", folder, outcome["topic"], memory_root=memory.root))
        print(f"Next: give {folder / BRIEFS['lookup reviewer']} to another fresh session")


def main(argv=None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    mind = args.mind or args.root / "PyAutoMind"
    try:
        memory = memory_reader.Memory(args.memory or args.root / LIBRARY)
        rows = ledger.load(mind)
        if args.verb == "plan":
            _plan(args, memory, rows, ledger.load_cycles(mind))
        elif args.verb == "collect":
            if (args.folder / REVIEW).exists():
                raise ledger.Refused(f"{args.folder} already holds a review: use a new folder")
            pack = collect(memory, args.topic, args.folder, rows, ledger.load_cycles(mind),
                           args.question, {k: getattr(args, k) for k in memory_reader.BUDGET})
            print(f"{args.folder / PACK}: {len(pack['pages'])} pages, {len(pack['entries'])} "
                  f"source entries, {len(pack['mentions'])} passages elsewhere\n"
                  f"Next: give {args.folder / BRIEFS['author']} to a fresh session")
        elif args.verb == "check":
            outcome, folder = _check(args, memory, rows)
            for one in outcome["findings"]:
                print(f"{one['decision']:12} {one['id']}: {one['recommendation']['action']}")
                for why in (*one["held"], *one["out_of_scope"], *filter(None, [one["repeat"]])):
                    print(f"  {why}")
            for claim in outcome["claims"]:
                for why in claim["held"]:
                    print(f"held         {claim['id']}: {why}")
            print(f"Report: {folder / REPORT}")
            if outcome["reviewer"] is None:
                _write(args.folder, BRIEFS["reviewer"], brief_for(
                    "reviewer", args.folder, outcome["topic"], outcome["question"],
                    memory_root=memory.root))
                print(f"Next: give {args.folder / BRIEFS['reviewer']} to another fresh session")
            if not args.second:
                _say_lookup(args.folder, outcome, memory)
        elif args.verb == "lookup":
            _ask(args, memory, rows)
        elif args.verb == "search":
            _read(args.folder, ASKED)
            found = papers.search(args.folder, args.terms, project_names(args.root))
            if not found:
                print("nothing matched every word: try fewer")
            for one in found:
                print(f"{one['id']}  {one['year']}  {papers.citation(one)}\n"
                      f"  {one['abstract'][:300]}")
        elif args.verb == "fetch":
            _read(args.folder, ASKED)
            got = papers.obtain(args.folder, args.paper)
            print(f"{papers.citation(got)}: {got['read']}\n"
                  f"{papers.shelf(args.folder) / (papers._name(got['id']) + '.txt')}")
        elif args.verb == "record":
            outcome, _ = _check(args, memory, rows)
            if outcome.get("to_look_up"):
                print("Not looked up yet: " + ", ".join(outcome["to_look_up"])
                      + ". Record again afterwards to add what the papers say")
            cost = {"tokens": args.tokens, "minutes": args.minutes} \
                if args.tokens or args.minutes else None
            ops, cycle = ledger.updates(memory, outcome, rows, ledger.today(), cost)
            ledger.write(mind, ops, save=args.write)
            print(f"{cycle}: {len(ops)} rows "
                  + ("written" if args.write else "to write (use --write)"))
        elif args.verb == "rule":
            if args.id not in rows:
                raise ledger.Refused(f"no finding {args.id}")
            op = ledger.ruling_op(rows[args.id], args.ruling, args.words, args.source, args.day)
            ledger.write(mind, [op] if op else [], save=args.write)
            print("nothing new" if op is None else
                  "ruling written" if args.write else "a ruling to write (use --write)")
        elif args.verb == "result":
            if args.id not in rows:
                raise ledger.Refused(f"no finding {args.id}")
            op = ledger.result_op(rows[args.id], args.result, args.source)
            ledger.write(mind, [op] if op else [], save=args.write)
            print("nothing new" if op is None else
                  "result written" if args.write else "a result to write (use --write)")
        else:
            for key, row in rows.items():
                latest = row["reviews"][-1]
                print(f"{ledger.state(row, memory):16} {key}\n"
                      f"  {latest['action']}: {latest['proposal']}")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
