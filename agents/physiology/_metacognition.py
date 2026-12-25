"""Check a software claim's controls and an independent reviewer's judgement.

Metacognition belongs to the software domain. It challenges the evidence behind
our software and methods. A claim whose purpose is scientific knowledge gets the
reasons it was set aside, and no reading, test or card.

The reviewer judges. This script says which controls the evidence meets, holds
a judgement that goes beyond them and drafts one experiment for a human to read.
It opens no link, runs no experiment and files nothing.
"""

import argparse
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

import _metacognition_recovery as recovery
import process_adaptation as adaptation
from _checks import fields, is_number, is_text, require, texts
from _science_projects import plain, registry, science_names

BRAIN = Path(__file__).resolve().parents[2]

MET, NOT_MET, MISSING = "met", "not met", "missing"
#: In the order a test is proposed: a fast wrong answer makes the rest moot.
CONTROLS = ("accuracy", "sample", "setup", "repeats")
SETUP = ("hardware", "precision", "software", "problem_size", "timing")
COMMON = {"id", "claim", "improves", "decision", "producer", "evidence", "scope"}
#: A comparison of two methods on one metric. A claim whose `kind` is "recovery"
#: says that one method recovers a known answer, and has its own form.
CLAIM = {
    *COMMON, "baseline", "candidate", "metric", "accuracy", "intended", "runs",
}
RUN = {"arm", "case", "setup", "low", "median", "high", "repeats", "accuracy", "evidence"}
STANDS, NARROWED, NOT_SHOWN = "stands", "narrowed", "not shown"

PURPOSES = ("software", "science")
SCOPE = {"reviewer", "purpose", "purpose_reason"}
#: A reviewer who finds the purpose is science writes SCOPE and stops there.
ASSESSMENT = {
    *SCOPE, "observations", "assumptions", "checks", "conclusion",
    "cases", "uncertainties", "experiment",
}
CHECKS = {"convergence", "sample", "priors", "tests"}
EXPERIMENT_TEXT = (
    "hypothesis", "change", "measure", "overturns_if", "supports_if", "stop",
)
EXPERIMENT = {*EXPERIMENT_TEXT, "hold_fixed", "targets", "accuracy_limit", "card"}
#: What the reviewer supplies of the card. The script writes the rest.
CARD = {"compute", "proposer", "routes", "limits", "runs", "dataset"}
#: Where a software experiment runs.
CAMPAIGNS = {"pulse", "insight"}
CORTEX = plain("PyAutoCortex")

TESTS = {
    "accuracy": {
        "measure": "The accuracy of both arms on the same measure, with the speed.",
        "overturns_if": "Either arm is outside the limit, or the candidate is not faster.",
        "supports_if": "Both arms are inside the limit and the candidate is still faster.",
    },
    "sample": {
        "measure": "Both arms on the cases the claim covers but did not measure.",
        "overturns_if": "The candidate is not faster on one of them.",
        "supports_if": "The candidate is faster on all of them.",
    },
    "setup": {
        "measure": "Both arms again with one setup.",
        "overturns_if": "The advantage disappears once the setup is the same.",
        "supports_if": "The candidate is still faster.",
    },
    "repeats": {
        "measure": "Both arms with repeated timings and their spread.",
        "overturns_if": "The spreads overlap, or the candidate is not faster.",
        "supports_if": "The spreads are separate and the candidate is faster.",
    },
}
#: Accuracy was measured and failed, so measuring it again would settle nothing.
OUTSIDE_LIMIT = {
    "measure": "Both arms again, each at a problem size that brings it inside the limit.",
    "overturns_if": "Either arm cannot reach the limit, or the candidate is not faster there.",
    "supports_if": "Both arms are inside the limit and the candidate is still faster.",
}


def is_recovery(claim):
    return isinstance(claim, dict) and claim.get("kind") == "recovery"


def validate_claim(claim):
    """Refuse a malformed claim. Evidence nobody recorded is null, not left out."""
    recovers = is_recovery(claim)
    fields(claim, COMMON | recovery.CLAIM if recovers else CLAIM, "claim")
    for name in ("id", "claim", "producer"):
        require(is_text(claim[name]), f"claim: {name} is empty")
    require(
        (claim["improves"], claim["decision"]) == (None, None)
        or (is_text(claim["improves"]) and is_text(claim["decision"])),
        "claim: improves names a repository and decision the software decision at stake, "
        "or both are null when there is none",
    )
    evidence = claim["evidence"]
    require(
        isinstance(evidence, dict)
        and evidence
        and all(map(adaptation.link_ok, evidence.values())),
        "claim: evidence must map names to https URLs or repo paths",
    )
    texts(claim["scope"], "scope")
    require(len(set(claim["scope"])) == len(claim["scope"]), "scope: a case is repeated")
    if recovers:
        recovery.validate(claim)
    else:
        validate_comparison(claim)


def validate_comparison(claim):
    evidence = claim["evidence"]
    for name in ("baseline", "candidate"):
        require(is_text(claim[name]), f"claim: {name} is empty")
    require(claim["baseline"] != claim["candidate"], "claim: the two arms are the same")
    fields(claim["metric"], ("name", "unit", "better"), "metric")
    require(
        is_text(claim["metric"]["name"]) and is_text(claim["metric"]["unit"]),
        "metric: name and unit are required",
    )
    require(claim["metric"]["better"] in ("lower", "higher"), "metric: better is lower or higher")
    if claim["accuracy"] is not None:
        fields(claim["accuracy"], ("measure", "limit", "evidence"), "accuracy")
        require(is_text(claim["accuracy"]["measure"]), "accuracy: measure is empty")
        require(is_number(claim["accuracy"]["limit"]), "accuracy: limit must be a number >= 0")
        require(
            is_text(claim["accuracy"]["evidence"]) and claim["accuracy"]["evidence"] in evidence,
            "accuracy: unknown evidence",
        )
    require(
        isinstance(claim["intended"], dict)
        and set(claim["intended"]) <= set(SETUP)
        and all(map(is_text, claim["intended"].values())),
        f"intended must give a reason for each deliberate difference in {SETUP}",
    )
    require(isinstance(claim["runs"], list), "runs must be a list")
    seen = set()
    for number, run in enumerate(claim["runs"], 1):
        label = f"run {number}"
        fields(run, RUN, label)
        require(
            run["arm"] in (claim["baseline"], claim["candidate"]),
            f"{label}: arm is neither the baseline nor the candidate",
        )
        require(run["case"] in claim["scope"], f"{label}: case is not in the scope")
        require((run["arm"], run["case"]) not in seen, f"{label}: repeats an earlier run")
        seen.add((run["arm"], run["case"]))
        require(
            is_text(run["evidence"]) and run["evidence"] in evidence,
            f"{label}: unknown evidence",
        )
        fields(run["setup"], SETUP, f"{label} setup")
        require(
            all(value is None or is_text(value) for value in run["setup"].values()),
            f"{label}: a setup value is text, or null when it was not recorded",
        )
        require(
            is_number(run["median"]) and run["median"] > 0,
            f"{label}: median must be a number above 0",
        )
        spread = (run["low"], run["high"])
        require(
            spread == (None, None)
            or (all(map(is_number, spread)) and run["low"] <= run["median"] <= run["high"]),
            f"{label}: low and high must surround the median, or both be null",
        )
        repeats = run["repeats"]
        require(
            repeats is None
            or (isinstance(repeats, int) and not isinstance(repeats, bool) and repeats >= 1),
            f"{label}: repeats must be a whole number, or null",
        )
        require(
            run["accuracy"] is None or is_number(run["accuracy"]),
            f"{label}: accuracy must be a number >= 0, or null",
        )


def project_of(link, ours, science):
    """The Cortex or science project an evidence link points into, or None.

    Links come in many forms, so this looks for a known name in the path. The first
    one counts: a folder called survey inside our own repository is still ours.
    """
    parts = [part.removesuffix(".git") for part in unquote(urlsplit(link).path).split("/")]
    names = [plain(part) for part in parts]
    if CORTEX in names:
        return "PyAutoCortex"
    for number, name in enumerate(names):
        # A folder can share a project's name, as in survey/Library.
        if name in ours or (name in science and names[number + 1 : number + 2]
                            and names[number + 1] in ours):
            return None
        if name in science:
            return parts[number]
    return None


def scope_faults(repos, science, claim, assessment=None):
    """Why a claim is not about software.

    The Cortex never counts as evidence. A run in a science project may still
    test our software, but only an independent reviewer can say so.
    """
    purpose = assessment["purpose"] if assessment else None
    ours = {plain(str(repo)) for repo in repos}
    faults = []
    improves = claim["improves"] and plain(claim["improves"].rpartition("/")[2])
    if improves is None:
        faults.append("the claim names no software decision")
    elif improves in science:
        faults.append(f"{claim['improves']} is a science project, not software")
    for label, link in claim["evidence"].items():
        project = project_of(link, ours, science)
        if project == "PyAutoCortex":
            faults.append(f"evidence {label} is in PyAutoCortex, which records science")
        elif project and purpose != "software":
            faults.append(
                f"evidence {label} is in the science project {project}, "
                "and no reviewer has said the claim is software"
            )
    if purpose == "science":
        faults.append(f"the reviewer said its purpose is science: {assessment['purpose_reason']}")
    # Perhaps a typing mistake, which says nothing about scope.
    require(
        faults or improves in ours, f"claim: {claim['improves']} is not in repos.yaml"
    )
    return faults


def accuracy_control(claim, pair):
    if claim["accuracy"] is None:
        return MISSING, "no accuracy limit was set"
    absent = [run["arm"] for run in pair if run["accuracy"] is None]
    if absent:
        return MISSING, f"no accuracy recorded for {', '.join(absent)}"
    limit = claim["accuracy"]["limit"]
    outside = [run["arm"] for run in pair if run["accuracy"] > limit]
    if outside:
        return NOT_MET, f"{', '.join(outside)} outside the limit of {limit}"
    return MET, f"both arms within {limit}"


def setup_control(claim, pair):
    compared = [name for name in SETUP if name not in claim["intended"]]
    first, second = (run["setup"] for run in pair)
    # A known difference is a stronger statement than a gap, so it goes first.
    differ = [n for n in compared if None not in (first[n], second[n]) and first[n] != second[n]]
    if differ:
        return NOT_MET, f"different {', '.join(differ)}"
    # An intended difference still has to be recorded.
    absent = [n for n in SETUP if None in (first[n], second[n])]
    if absent:
        return MISSING, f"not recorded: {', '.join(absent)}"
    return MET, "same setup apart from the intended differences"


def repeats_control(pair):
    absent = [r["arm"] for r in pair if r["repeats"] is None or r["low"] is None]
    if absent:
        return MISSING, f"no repeats or spread recorded for {', '.join(absent)}"
    single = [r["arm"] for r in pair if r["repeats"] < 2]
    if single:
        return NOT_MET, f"measured once: {', '.join(single)}"
    return MET, "repeated, with a spread"


def effect(claim, pair):
    """Which arm is ahead. Without both spreads, only the medians are compared."""
    baseline, candidate = pair
    if None in (baseline["low"], candidate["low"]):
        below, above = (candidate["median"] < baseline["median"],
                        candidate["median"] > baseline["median"])
    else:
        below, above = candidate["high"] < baseline["low"], candidate["low"] > baseline["high"]
    if not below and not above:
        return "not separated"
    lower_wins = claim["metric"]["better"] == "lower"
    return "candidate better" if below == lower_wins else "baseline better"


def controls_of(claim):
    return recovery.CONTROLS if is_recovery(claim) else CONTROLS


def limit_of(claim):
    """The limit a human set, or None. An experiment may not change it."""
    rule = claim["tolerance"] if is_recovery(claim) else claim["accuracy"]
    return rule["limit"] if rule else None


def compared_cases(claim):
    """The effect and the state of each control, for each case the claim covers."""
    runs = {(run["arm"], run["case"]): run for run in claim["runs"]}
    cases = {}
    for case in claim["scope"]:
        pair = [runs.get((claim[side], case)) for side in ("baseline", "candidate")]
        absent = [claim[s] for s, run in zip(("baseline", "candidate"), pair) if run is None]
        if absent:
            cases[case] = {
                "effect": "not measured",
                "medians": None,
                "controls": {"sample": {
                    "state": MISSING, "why": f"no run of {', '.join(absent)}"}},
            }
            continue
        states = {
            "accuracy": accuracy_control(claim, pair),
            "sample": (MET, "both arms measured"),
            "setup": setup_control(claim, pair),
            "repeats": repeats_control(pair),
        }
        cases[case] = {
            "effect": effect(claim, pair),
            "medians": [run["median"] for run in pair],
            "controls": {n: {"state": s, "why": why} for n, (s, why) in states.items()},
        }
    return cases


def controls(claim):
    """Check each case the claim covers, then say how much of it is left."""
    recovers = is_recovery(claim)
    cases = recovery.cases(claim) if recovers else compared_cases(claim)
    open_controls = {
        name: affected
        for name in controls_of(claim)
        if (affected := [
            case for case, found in cases.items()
            if found["controls"].get(name, {"state": MET})["state"] != MET
        ])
    }
    controlled = [
        case for case, found in cases.items()
        if all(c["state"] == MET for c in found["controls"].values())
    ]
    ahead = "recovers" if recovers else "candidate better"
    supported = [c for c in controlled if cases[c]["effect"] == ahead]
    if len(supported) == len(cases):
        reading = STANDS
    else:
        reading = NARROWED if supported else NOT_SHOWN
    return {
        "id": claim["id"],
        "claim": claim["claim"],
        "decision": claim["decision"],
        **({"tolerance": claim["tolerance"]} if recovers else {}),
        "reading": reading,
        "supported_cases": supported,
        # Measured properly, and the method claimed for was not ahead or did not recover.
        "contrary_cases": [c for c in controlled if c not in supported],
        "open_controls": open_controls,
        "intended_differences": {} if recovers else claim["intended"],
        "cases": cases,
        "proposed_test": (
            recovery.proposed_test(claim, open_controls)
            if recovers else proposed_test(claim, open_controls, cases)
        ),
    }


def proposed_test(claim, open_controls, found):
    """A test for the first open control. Never supplies a limit of its own."""
    if not open_controls:
        return None
    control, cases = next(iter(open_controls.items()))
    text, free = TESTS[control], set(claim["intended"])
    if control == "accuracy":
        unknown = [c for c in cases if found[c]["controls"][control]["state"] == MISSING]
        if unknown:
            cases = unknown
        else:
            text, free = OUTSIDE_LIMIT, free | {"problem_size"}
    test = {
        "control": control,
        "cases": cases,
        "hold_fixed": [name for name in SETUP if name not in free],
        **text,
    }
    if claim["accuracy"] is None:
        test["before_running"] = "A human sets the accuracy measure and limit."
    return test


def validate_assessment(claim, assessment):
    science = isinstance(assessment, dict) and assessment.get("purpose") == "science"
    fields(assessment, SCOPE if science else ASSESSMENT, "assessment")
    require(is_text(assessment["reviewer"]), "assessment: reviewer is empty")
    require(
        assessment["reviewer"].strip().casefold() != claim["producer"].strip().casefold(),
        "assessment: the producer cannot review their own claim",
    )
    require(
        assessment["purpose"] in PURPOSES, f"assessment: purpose must be one of {PURPOSES}"
    )
    require(is_text(assessment["purpose_reason"]), "assessment: purpose_reason is empty")
    if science:
        return
    require(
        isinstance(assessment["observations"], list) and assessment["observations"],
        "assessment: no observations",
    )
    for number, seen in enumerate(assessment["observations"], 1):
        label = f"observation {number}"
        fields(seen, ("text", "evidence"), label)
        require(is_text(seen["text"]), f"{label}: text is empty")
        texts(seen["evidence"], f"{label}: evidence")
        unknown = sorted(set(seen["evidence"]) - set(claim["evidence"]))
        require(not unknown, f"{label}: unknown evidence {unknown}")
    texts(assessment["assumptions"], "assumptions", empty=True)
    texts(assessment["uncertainties"], "uncertainties", empty=True)
    fields(assessment["checks"], CHECKS, "checks")
    require(
        all(map(is_text, assessment["checks"].values())),
        "checks: say what was found, or why a check does not apply",
    )
    require(is_text(assessment["conclusion"]), "assessment: conclusion is empty")
    texts(assessment["cases"], "cases", empty=True)
    require(set(assessment["cases"]) <= set(claim["scope"]), "cases: not in the scope")
    experiment = assessment["experiment"]
    fields(experiment, EXPERIMENT, "experiment")
    for name in EXPERIMENT_TEXT:
        require(is_text(experiment[name]), f"experiment: {name} is empty")
    texts(experiment["hold_fixed"], "experiment: hold_fixed")
    require(
        experiment["overturns_if"].strip() != experiment["supports_if"].strip(),
        "experiment: the same result cannot overturn and support the claim",
    )
    require(
        experiment["targets"] is None or experiment["targets"] in controls_of(claim),
        f"experiment: targets must be null or one of {controls_of(claim)}",
    )
    require(
        experiment["accuracy_limit"] is None or is_number(experiment["accuracy_limit"]),
        "experiment: accuracy_limit must be a number >= 0, or null",
    )
    require(
        isinstance(experiment["card"], dict) and set(experiment["card"]) <= CARD,
        f"experiment: card may hold only {sorted(CARD)}",
    )


def holds(claim, report, assessment):
    """Reasons the judgement cannot go to Adaptation as written."""
    beyond = [c for c in assessment["cases"] if c not in report["supported_cases"]]
    experiment, still_open = assessment["experiment"], report["open_controls"]
    limit = limit_of(claim)
    routes = experiment["card"].get("routes")
    # A malformed list or an unknown route is for the card check to explain.
    known = isinstance(routes, list) and all(
        is_text(route) and route in adaptation.ROUTES for route in routes
    )
    routes = set(routes) if known else set()
    checks = (
        (beyond, f"accepts cases the evidence does not support: {', '.join(beyond)}"),
        (
            still_open and experiment["targets"] not in still_open,
            f"the experiment does not test an open control: {', '.join(still_open)}",
        ),
        (
            experiment["accuracy_limit"] != limit,
            "the experiment changes the accuracy limit, which only a human may do",
        ),
        (
            routes and not routes & CAMPAIGNS,
            "the experiment belongs to no Pulse or Insight campaign",
        ),
        (
            is_recovery(claim) and claim["tolerance"] and claim["tolerance"]["width"] is None,
            "no range for the posterior width: a human sets one before an experiment",
        ),
        (limit is None, "no accuracy limit: a human sets one before an experiment"),
    )
    return [reason for failed, reason in checks if failed]


def card(claim, experiment):
    """The reviewer's experiment as an Adaptation card."""
    if is_recovery(claim):
        limit = recovery.rule_text(claim["tolerance"])
    else:
        accuracy = claim["accuracy"]
        limit = f"Accuracy limit, unchanged: {accuracy['measure']} at most {accuracy['limit']}."
    return {
        "hypothesis": experiment["hypothesis"],
        "protocol": (
            f"Software decision at stake: {claim['decision'].strip().rstrip('.')}. "
            f"Change: {experiment['change']} Measure: {experiment['measure']} "
            f"Hold fixed: {', '.join(experiment['hold_fixed'])}. "
            f"{limit} "
            f"Overturned if: {experiment['overturns_if']} "
            f"Supported if: {experiment['supports_if']}"
        ),
        "stop": experiment["stop"],
        **experiment["card"],
        "depends-on": sorted(set(claim["evidence"].values())),
    }


def check(root, claim, assessment=None):
    """The control report and, with an assessment, the judgement and a draft card.

    A claim about science gets the reasons and nothing else.
    """
    validate_claim(claim)
    if assessment is not None:
        validate_assessment(claim, assessment)
    repos = registry(root)
    outside = scope_faults(repos, science_names(root, repos), claim, assessment)
    if outside:
        return {"id": claim["id"], "claim": claim["claim"], "out_of_scope": outside}
    report = controls(claim)
    if assessment is None:
        # Nobody has judged the purpose, so the reading settles nothing yet.
        return {**report, "reviewed": False}
    held = holds(claim, report, assessment)
    draft = None
    if not held:
        draft = card(claim, assessment["experiment"])
        fault = adaptation._card_fault(draft)
        require(not fault, f"experiment: {fault}")
    return {
        "report": report,
        "judgement": assessment,
        "held": held,
        "handoff": draft and {
            "status": "draft: a human decides whether to file it with Adaptation",
            "card": draft,
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("claim", type=Path, help="JSON describing the claim and its evidence")
    parser.add_argument("assessment", type=Path, nargs="?", help="JSON written by the reviewer")
    parser.add_argument(
        "--root", type=Path, default=BRAIN.parent,
        help="folder holding the PyAutoMind and PyAutoCortex checkouts. Only repos.yaml and "
        "projects.yaml are read, to recognise science projects",
    )
    args = parser.parse_args()
    try:
        loaded = [
            json.loads(path.read_text(encoding="utf-8"))
            for path in (args.claim, args.assessment)
            if path
        ]
        outcome = check(args.root, *loaded)
    except (OSError, ValueError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(outcome, indent=2))
