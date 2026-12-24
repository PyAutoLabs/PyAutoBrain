"""Check a performance claim's controls and an independent reviewer's judgement.

The reviewer judges. This script says which controls the evidence meets, holds
a judgement that goes beyond them and drafts one experiment for a human to read.
It opens no link, runs no experiment and files nothing.
"""

import argparse
import json
from pathlib import Path

import process_adaptation as adaptation

MET, NOT_MET, MISSING = "met", "not met", "missing"
#: In the order a test is proposed: a fast wrong answer makes the rest moot.
CONTROLS = ("accuracy", "sample", "setup", "repeats")
SETUP = ("hardware", "precision", "software", "problem_size", "timing")
CLAIM = {
    "id", "claim", "producer", "evidence", "baseline", "candidate",
    "metric", "scope", "accuracy", "intended", "runs",
}
RUN = {"arm", "case", "setup", "low", "median", "high", "repeats", "accuracy", "evidence"}
STANDS, NARROWED, NOT_SHOWN = "stands", "narrowed", "not shown"

ASSESSMENT = {
    "reviewer", "observations", "assumptions", "checks", "conclusion",
    "cases", "uncertainties", "experiment",
}
CHECKS = {"convergence", "sample", "priors", "tests"}
EXPERIMENT_TEXT = (
    "hypothesis", "change", "measure", "overturns_if", "supports_if", "stop",
)
EXPERIMENT = {*EXPERIMENT_TEXT, "hold_fixed", "targets", "accuracy_limit", "card"}
#: What the reviewer supplies of the card. The script writes the rest.
CARD = {"compute", "proposer", "routes", "limits", "runs", "dataset"}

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


def require(condition, message):
    if not condition:
        raise ValueError(message)


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def is_number(value, low=0.0):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and low <= value <= 1e300
    )


def texts(value, label, empty=False):
    require(
        isinstance(value, list) and (value or empty) and all(map(is_text, value)),
        f"{label} must be a list of nonempty text",
    )


def fields(value, expected, label):
    require(isinstance(value, dict), f"{label}: expected an object")
    require(
        set(value) == set(expected),
        f"{label}: missing or unknown fields {sorted(set(value) ^ set(expected))}",
    )


def validate_claim(claim):
    """Refuse a malformed claim. Evidence nobody recorded is null, not left out."""
    fields(claim, CLAIM, "claim")
    for name in ("id", "claim", "producer", "baseline", "candidate"):
        require(is_text(claim[name]), f"claim: {name} is empty")
    require(claim["baseline"] != claim["candidate"], "claim: the two arms are the same")
    evidence = claim["evidence"]
    require(
        isinstance(evidence, dict)
        and evidence
        and all(map(adaptation.link_ok, evidence.values())),
        "claim: evidence must map names to https URLs or repo paths",
    )
    fields(claim["metric"], ("name", "unit", "better"), "metric")
    require(
        is_text(claim["metric"]["name"]) and is_text(claim["metric"]["unit"]),
        "metric: name and unit are required",
    )
    require(claim["metric"]["better"] in ("lower", "higher"), "metric: better is lower or higher")
    texts(claim["scope"], "scope")
    require(len(set(claim["scope"])) == len(claim["scope"]), "scope: a case is repeated")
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


def review(claim):
    """Check each case in the scope, then say how much of the claim is left."""
    validate_claim(claim)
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
    open_controls = {
        name: affected
        for name in CONTROLS
        if (affected := [
            case for case, found in cases.items()
            if found["controls"].get(name, {"state": MET})["state"] != MET
        ])
    }
    controlled = [
        case for case, found in cases.items()
        if all(c["state"] == MET for c in found["controls"].values())
    ]
    supported = [c for c in controlled if cases[c]["effect"] == "candidate better"]
    if len(supported) == len(cases):
        reading = STANDS
    else:
        reading = NARROWED if supported else NOT_SHOWN
    return {
        "id": claim["id"],
        "claim": claim["claim"],
        "reading": reading,
        "supported_cases": supported,
        # Measured properly, and the candidate was not ahead.
        "contrary_cases": [c for c in controlled if c not in supported],
        "open_controls": open_controls,
        "intended_differences": claim["intended"],
        "cases": cases,
        "proposed_test": proposed_test(claim, open_controls, cases),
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
    fields(assessment, ASSESSMENT, "assessment")
    require(is_text(assessment["reviewer"]), "assessment: reviewer is empty")
    require(
        assessment["reviewer"].strip().casefold() != claim["producer"].strip().casefold(),
        "assessment: the producer cannot review their own claim",
    )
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
        experiment["targets"] is None or experiment["targets"] in CONTROLS,
        f"experiment: targets must be null or one of {CONTROLS}",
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
    limit = claim["accuracy"]["limit"] if claim["accuracy"] else None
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
        (limit is None, "no accuracy limit: a human sets one before an experiment"),
    )
    return [reason for failed, reason in checks if failed]


def card(claim, experiment):
    """The reviewer's experiment as an Adaptation card."""
    accuracy = claim["accuracy"]
    return {
        "hypothesis": experiment["hypothesis"],
        "protocol": (
            f"Change: {experiment['change']} Measure: {experiment['measure']} "
            f"Hold fixed: {', '.join(experiment['hold_fixed'])}. "
            f"Accuracy limit, unchanged: {accuracy['measure']} at most {accuracy['limit']}. "
            f"Overturned if: {experiment['overturns_if']} "
            f"Supported if: {experiment['supports_if']}"
        ),
        "stop": experiment["stop"],
        **experiment["card"],
        "depends-on": sorted(set(claim["evidence"].values())),
    }


def assess(claim, assessment):
    """The control report, the reviewer's judgement and, unless held, a draft card."""
    report = review(claim)
    validate_assessment(claim, assessment)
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
    args = parser.parse_args()
    try:
        loaded = [
            json.loads(path.read_text(encoding="utf-8"))
            for path in (args.claim, args.assessment)
            if path
        ]
        outcome = assess(*loaded) if args.assessment else review(*loaded)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(outcome, indent=2))
