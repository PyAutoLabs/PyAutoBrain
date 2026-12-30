#!/usr/bin/env python3
"""pyauto-brain digestion areas <repo>
pyauto-brain digestion inspect <repo> <area> [--tip <commit>] [--out <evidence.json>]
pyauto-brain digestion check <evidence.json> <assessment.json> [--json]
pyauto-brain digestion record <evidence.json> <assessment.json> [--write]
pyauto-brain digestion list [<repo>]
pyauto-brain digestion rule <id> approve|defer|decline --words "<the human's words>"
    --source <comment url | "chat YYYY-MM-DD"> [--day YYYY-MM-DD]
    [--outcome simplify|deprecate|condemn|remove] [--write]
pyauto-brain digestion handoff <id>
pyauto-brain digestion result <id> shipped|abandoned|reversed <pull request url>
    [--measured "test-runtime: 95 -> 61 s (how it was measured)"] [--write]
pyauto-brain digestion measures

Digestion (software waste orchestrator): look for software waste in one bounded area,
and remember what was decided. Software only. It deletes nothing, changes no branch,
condemns nothing and files nothing.

`areas` lists where to look, never inspected first. `inspect` gathers evidence. It judges
nothing: a reviewer reads the code and its history and writes the assessment
(`agents/physiology/digestion_reviewer_template.md`). `check` holds back any
recommendation whose evidence is incomplete and prints the report. `record` remembers
it, so that the same subject is not raised again until its evidence changes.

`rule` records what the human said, in their own words, and refuses in a shift. With
`--outcome` it records a change the human chose over an open question. `handoff`
prints the Mind prompt for an approval that still stands: give it to `/intake`. `result`
records what became of the work, and `measures` says whether Digestion is helping.

Every verb also takes `--mind <path>` and `--json`. Without `--write` nothing is saved, and
with it only `batches/digestion/` in the Mind checkout changes. Commit it from there.

Exit: 0 done, 1 refused (the reason is printed), 2 usage.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

BRAIN_HOME = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN_HOME / "agents"))
sys.path.insert(0, str(BRAIN_HOME / "agents" / "physiology"))
import process_digestion as pd  # noqa: E402 — it puts the other directories on the path
import _digestion_evidence as evidence  # noqa: E402
import _digestion_findings as findings  # noqa: E402
import _digestion_report as report  # noqa: E402
from _digestion_assessment import ACT, judge  # noqa: E402
from _remodelling_findings import STATES, write  # noqa: E402


def _mind(arg):
    if arg is not None:
        return arg
    from _pyauto_root import pyauto_root
    from _repo_paths import repo_path

    return repo_path(pyauto_root(), "PyAutoMind")


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _row(mind, row_id):
    rows = findings.load(mind)
    if row_id not in rows:
        raise findings.Refused(f"no finding {row_id}")
    return rows[row_id]


def _areas(args):
    rows = pd.areas(args.mind, args.repo)
    said = [f"{r['area']}  {r['files']} files, "
            + (f"inspected {r['inspected']}, {r['changed']} files changed since"
               if r["inspected"] else "never inspected") for r in rows]
    return rows, "\n".join(said) or "no area to inspect"


def _inspect(args):
    findings.checkout(args.mind, args.repo)
    found = evidence.inspect(args.mind, args.repo, args.area, args.tip)
    found["known"] = findings.known(findings.load(args.mind), found)
    found["remodelling"] = findings.remodelling(args.mind, found)
    found["hygiene"] = evidence.hygiene(args.mind, args.repo)
    if args.out:
        args.out.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")
    return found, report.leads(found)


def _check(args):
    found = _load(args.evidence)
    repo = findings.checkout(args.mind, found["repo"])
    result = judge(repo, found, _load(args.assessment))
    return result, report.report(result)


def _record(args):
    found = _load(args.evidence)
    repo = findings.checkout(args.mind, found["repo"])
    new, cycle = findings.record(args.mind, repo, found, _load(args.assessment), args.write)
    return {"cycle": cycle, "findings": new}, _saved(len(new) + 1, args)


def _saved(count, args):
    return f"{count} row(s) " + ("written" if args.write else "to write (use --write)")


def _list(args):
    rows = [r for r in findings.load(args.mind).values() if args.repo in (None, r["repo"])]
    out = [{"id": r["id"], "state": findings.state(r), "outcome": r["reviews"][-1]["outcome"],
            "reason": r["reviews"][-1]["judgement"]["reason"]} for r in rows]
    return out, "\n".join(f"{r['state']:16} {r['outcome']:12} {r['id']}" for r in out) \
        or "nothing recorded"


def _update(args, update):
    new = [update] if update else []
    write(args.mind, findings.FINDINGS_JSONL, new, findings.validate, findings.LINKS, args.write)
    return new, _saved(len(new), args)


def _rule(args):
    row = _row(args.mind, args.id)
    new, text = _update(args, findings.ruling_update(
        row, args.ruling, args.words, args.source, args.day, outcome=args.outcome))
    left = findings.unsettled(row["reviews"][-1]) if new and "outcome" in new[0]["rulings"][0] else []
    return new, "\n".join([text, *(f"goes ahead without settling: {one}" for one in left)])


def _result(args):
    measured = dict(map(findings.measurement, args.measured))
    return _update(args, findings.result_update(
        _row(args.mind, args.id), args.result, args.source, measured))


def _handoff(args):
    row = _row(args.mind, args.id)
    text = report.handoff(args.mind, findings.checkout(args.mind, row["repo"]), row)
    return {"id": args.id, "prompt": text}, text


def _measures(args):
    out = findings.measures(findings.load(args.mind), findings.cycles(args.mind))
    return out, "\n".join(f"{key.replace('_', ' ')}: {'unknown' if value is None else value}"
                          for key, value in out.items())


def main(argv=None):
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--mind", type=Path)
    shared.add_argument("--json", action="store_true")
    parser = argparse.ArgumentParser(prog="pyauto-brain digestion", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    verbs = parser.add_subparsers(dest="verb", required=True)

    def verb(name, run, *names):
        sub = verbs.add_parser(name, parents=[shared])
        sub.set_defaults(run=run)
        for one in names:
            sub.add_argument(one)
        return sub

    verb("areas", _areas, "repo")
    look = verb("inspect", _inspect, "repo", "area")
    look.add_argument("--tip", default="origin/main")
    look.add_argument("--out", type=Path)
    for name, run in (("check", _check), ("record", _record)):
        sub = verb(name, run)
        sub.add_argument("evidence", type=Path)
        sub.add_argument("assessment", type=Path)
    save = [sub]
    verb("list", _list).add_argument("repo", nargs="?")
    rule = verb("rule", _rule, "id")
    rule.add_argument("ruling", choices=STATES)
    rule.add_argument("--words", required=True)
    rule.add_argument("--source", required=True)
    rule.add_argument("--day")
    rule.add_argument("--outcome", choices=ACT, help="the change the human chose, when the "
                      "review asked a question or recommended something else")
    verb("handoff", _handoff, "id")
    result = verb("result", _result, "id")
    result.add_argument("result", choices=findings.RESULTS)
    result.add_argument("source")
    result.add_argument("--measured", action="append", default=[])
    for sub in (*save, rule, result):
        sub.add_argument("--write", action="store_true")
    verb("measures", _measures)
    args = parser.parse_args(argv)
    try:
        args.mind = _mind(args.mind)
        data, text = args.run(args)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"digestion {args.verb}: refused — {error}", file=sys.stderr)
        return 1
    print(json.dumps(data, indent=2) if args.json else text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
