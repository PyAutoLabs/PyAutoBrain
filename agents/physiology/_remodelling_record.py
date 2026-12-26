"""Check one finished review and say everything the Mind should remember of it.

One review touches three ledgers: its findings, the bugs it noticed and the leads
it left unread. The watcher, `_remodelling_findings.py record` and a cloud shift's
record all come through `check`, so they keep the same things.
"""

import _remodelling_bugs as bugs
import _remodelling_findings as findings
import _remodelling_leads as leads

#: ledger: (its row check, the list fields that only grow)
LEDGERS = {
    findings.FINDINGS_JSONL: (findings.validate, findings.LINKS),
    bugs.BUGS_JSONL: (bugs.validate, bugs.LINKS),
    leads.UNREAD_JSONL: (leads.validate, ()),
}


def check(mind, repo, library, report, assessment, focus="", ref=None):
    """{ops, left_out, lost_bugs, outcome, bugs, open_bugs} for one review, or a refusal.

    `left_out` and `lost_bugs` say why a finding or a bug was not kept. `bugs` are this review's own that are open, `open_bugs` the library's others."""
    rows = findings.load(mind, ref)
    new, left_out = findings.updates(repo, library, report, assessment, rows, focus=focus)
    outcome = findings.judge(repo, report, assessment)
    known = bugs.load(mind, ref)
    noticed, lost = bugs.updates(repo, library, outcome, known)
    unread = leads.updates(library, report, outcome, leads.load(mind, ref), focus)
    ops = [
        *map(findings.op, new),
        *map(bugs.op, noticed),
        *map(leads.op, unread),
    ]
    after = {**known, **{row[findings.KEY]: row for row in noticed}}
    mine = {bugs.bug_id(library, bug["file"], bug["symptom"]) for bug in outcome["bugs"]}
    still = [row for row in after.values() if row["library"] == library and bugs.is_open(row)]
    return {
        "ops": ops,
        "left_out": left_out,
        "lost_bugs": lost,
        "outcome": outcome,
        "bugs": [row for row in still if row[findings.KEY] in mine],
        "open_bugs": [row for row in still if row[findings.KEY] not in mine],
    }


def write(mind, made, save=True):
    """Put the ops in this Mind checkout, all or none: every ledger is checked
    before the first is written."""
    for keep in (False, True) if save else (False,):
        for ledger, (valid, union) in LEDGERS.items():
            rows = [op["row"] for op in made["ops"] if op["path"] == ledger]
            findings.write(mind, ledger, rows, valid, union, save=keep)
