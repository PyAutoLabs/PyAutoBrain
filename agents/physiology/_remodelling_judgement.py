"""Check a reviewer's assessment against discovery evidence and rank proposals.

The reviewer judges. This script verifies what it can, holds proposals whose
evidence is incomplete and never promotes a finding. It files and edits nothing.
"""

import argparse
import ast
import json
import re
import subprocess
from pathlib import Path

from _remodelling_discovery import git, is_test, symbols

LEVELS = ("low", "medium", "high")
CHOICES = {
    "decision": ("preserve", "defer", "propose"),
    "behaviour": ("unchanged", "unknown", "changes"),
    "confidence": LEVELS,
    "impact": LEVELS,
    "risk": LEVELS,
}
COSTS = ("correction", "coordination")
TEXT = ("reason", "keep_current", "smallest_change", "prediction")
ALWAYS = TEXT[:2]  # the others may be blank unless a change is proposed
NOTES = ("differences", "checks", "investigate")
#: How a reviewer knows about a bug: from the code alone, or by running it.
EVIDENCE = ("read", "reproduced")
LISTS = ("costs", "callers", *NOTES)
MAX_PROPOSALS = 5


def require(condition, message):
    if not condition:
        raise ValueError(message)


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def validate_report(report):
    require(
        isinstance(report, dict)
        and isinstance(report.get("leads"), list)
        and isinstance(report.get("gaps"), list)
        and "test_pairs_excluded" in report,
        "the report is not from the current discovery script: run discovery again",
    )
    # The tip reaches Git, so accept nothing but a resolved commit ID.
    require(
        not report["leads"]
        or re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", str(report.get("tip"))),
        "the report has no resolved tip commit",
    )


def validate(finding, label):
    """Reject an incomplete form. An empty list is an answer, a missing one is not."""
    expected = {"paths", *CHOICES, *TEXT, *LISTS}
    require(isinstance(finding, dict), f"{label}: expected an object")
    require(
        set(finding) == expected,
        f"{label}: missing or unknown fields {sorted(set(finding) ^ expected)}",
    )
    require(
        isinstance(finding["paths"], list)
        and len(finding["paths"]) == 2
        and all(map(is_text, finding["paths"])),
        f"{label}: paths must be two file paths",
    )
    for field, options in CHOICES.items():
        require(finding[field] in options, f"{label}: {field} must be one of {options}")
    for field in TEXT:
        needed = field in ALWAYS or finding["decision"] == "propose"
        require(
            is_text(finding[field]) or (not needed and finding[field] == ""),
            f"{label}: {field} is empty",
        )
    for field in LISTS:
        require(isinstance(finding[field], list), f"{label}: {field} must be a list")
    for field in NOTES:
        require(all(map(is_text, finding[field])), f"{label}: {field} has a blank entry")


def verified_costs(finding, lead, label):
    """Match each cost to a joint edit of the stated symbol on both sides."""
    found = {kind: [] for kind in COSTS}
    for cost in finding["costs"]:
        require(
            isinstance(cost, dict) and set(cost) == {"commit", "kind", "symbols", "note"},
            f"{label}: a cost needs commit, kind, symbols and note",
        )
        sha = str(cost["commit"])
        require(is_text(cost["note"]), f"{label}: the cost in {sha} has no note")
        require(cost["kind"] in COSTS, f"{label}: cost kind must be one of {COSTS}")
        events = [e for e in lead["events"] if e["commit"].startswith(sha)]
        require(
            len(sha) >= 7 and len(events) == 1,
            f"{label}: commit {sha} is not a joint edit of this pair",
        )
        (event,) = events
        require(
            all(event["commit"] not in seen for seen in found.values()),
            f"{label}: commit {sha} is cited twice",
        )
        sides = [edit["symbols"] for edit in event["edits"].values()]
        named = cost["symbols"]
        require(
            isinstance(named, list)
            and len(named) == 2
            and all(name in side for name, side in zip(named, sides)),
            f"{label}: {named} were not both edited in {sha}",
        )
        found[cost["kind"]].append(event["commit"])
    return found


def caller_exists(repo, tip, caller):
    """Look for the name, called or passed on. Types are not resolved."""
    try:
        module = ast.parse(git(repo, "show", f"{tip}:{caller['path']}"))
    except (OSError, subprocess.SubprocessError, SyntaxError, ValueError):
        return False
    function = dict(symbols(module)).get(caller["symbol"])
    return function is not None and any(
        caller["calls"] in (getattr(node, "id", None), getattr(node, "attr", None))
        for node in ast.walk(function)
        if isinstance(node, (ast.Name, ast.Attribute))
    )


def check_callers(finding, repo, tip, label):
    """Tie each caller to a routine whose cost was cited."""
    costly = {
        name.removesuffix(".__init__").split(".")[-1]
        for cost in finding["costs"]
        for name in cost["symbols"]
    }
    result = {"verified": [], "unverified": []}
    for caller in finding["callers"]:
        require(
            isinstance(caller, dict)
            and set(caller) == {"path", "symbol", "calls"}
            and all(isinstance(value, str) for value in caller.values()),
            f"{label}: a caller needs path, symbol and calls",
        )
        found = (
            caller["calls"] in costly
            and not is_test(caller["path"])
            and caller_exists(repo, tip, caller)
        )
        result["verified" if found else "unverified"].append(caller)
    return result


def holds(finding, costs, callers, gaps):
    """Reasons a proposal cannot stand on the evidence supplied."""
    checks = (
        (gaps, "discovery evidence is incomplete"),
        (not any(costs.values()), "no demonstrated cost"),
        (not finding["callers"], "no caller stated"),
        (callers["unverified"], "a stated caller could not be verified"),
        (not finding["checks"], "no equivalence checks named"),
        (
            finding["behaviour"] != "unchanged",
            "behaviour may change: investigate independently",
        ),
        (finding["risk"] == "high", "high risk: needs independent scientific review"),
    )
    return [reason for failed, reason in checks if failed]


def merit(result):
    """Compare in this order. There is no combined score."""
    costs, judged = result["evidence"]["costs"], result["judgement"]
    return (
        len(costs["correction"]),
        len(costs["coordination"]),
        LEVELS.index(judged["confidence"]),
        LEVELS.index(judged["impact"]),
        -LEVELS.index(judged["risk"]),
    )


def validate_bugs(bugs):
    """Problems a reviewer noticed that no refactor covers. One entry each."""
    require(isinstance(bugs, list), "bugs must be a list")
    for number, bug in enumerate(bugs, 1):
        require(
            isinstance(bug, dict) and set(bug) == {"file", "symptom", "evidence"},
            f"bug {number}: needs file, symptom and evidence",
        )
        require(
            is_text(bug["file"]) and is_text(bug["symptom"]),
            f"bug {number}: file or symptom is empty",
        )
        require(
            bug["evidence"] in EVIDENCE,
            f"bug {number}: evidence must be one of {EVIDENCE}",
        )
    return bugs


def judge(repo, report, assessment):
    validate_report(report)
    require(
        isinstance(assessment, dict)
        and set(assessment) - {"bugs"} == {"reviewer", "findings"}
        and isinstance(assessment["reviewer"], str)
        and assessment["reviewer"].strip()
        and isinstance(assessment["findings"], list),
        "assessment needs a reviewer and a list of findings",
    )
    bugs = validate_bugs(assessment.get("bugs", []))
    leads = {tuple(lead["paths"]): lead for lead in report["leads"]}
    results = []
    for number, finding in enumerate(assessment["findings"], 1):
        label = f"finding {number}"
        validate(finding, label)
        paths = tuple(finding["paths"])
        require(paths in leads, f"{label}: {paths} is not an unassessed lead")
        lead = leads.pop(paths)
        costs = verified_costs(finding, lead, label)
        callers = check_callers(finding, repo, report["tip"], label)
        held = []
        if finding["decision"] == "propose":
            held = holds(finding, costs, callers, report["gaps"])
        results.append(
            {
                "paths": list(paths),
                "decision": "defer" if held else finding["decision"],
                "held": held,
                "rank": None,
                "evidence": {
                    "joint_edits": len(lead["events"]),
                    "signals": lead["evidence"],
                    "costs": costs,
                    "callers": callers,
                    "tests": sorted({t for e in lead["events"] for t in e["tests"]}),
                },
                "judgement": {k: v for k, v in finding.items() if k != "paths"},
            }
        )
    proposed = [r for r in results if r["decision"] == "propose"]
    for result in proposed:
        result["rank"] = 1 + sum(merit(other) > merit(result) for other in proposed)
    # Decide before changing any, so a tied group is kept or deferred together.
    beyond = [
        result
        for result in proposed
        if sum(merit(other) >= merit(result) for other in proposed) > MAX_PROPOSALS
    ]
    for result in beyond:
        result.update(decision="defer", rank=None)
        result["held"].append(f"outside the first {MAX_PROPOSALS}, counting ties")
    order = ("propose", "defer", "preserve")
    results.sort(
        key=lambda r: (order.index(r["decision"]), r["rank"] or 0, r["paths"])
    )
    return {
        "reviewer": assessment["reviewer"],
        "base": report.get("base"),
        "tip": report.get("tip"),
        "gaps": report["gaps"],
        "proposals": sum(r["decision"] == "propose" for r in results),
        "findings": results,
        "bugs": bugs,
        "unassessed": sorted(list(paths) for paths in leads),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("report", type=Path, help="JSON from _remodelling_discovery.py")
    parser.add_argument("assessment", type=Path, help="JSON written by the reviewer")
    args = parser.parse_args()
    try:
        outcome = judge(
            args.repo,
            json.loads(args.report.read_text(encoding="utf-8")),
            json.loads(args.assessment.read_text(encoding="utf-8")),
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(outcome, indent=2))
