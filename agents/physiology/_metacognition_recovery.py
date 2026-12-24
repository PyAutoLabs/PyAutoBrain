"""The claim form for sampler validation: does a method recover a known answer?

`_metacognition.py` checks that the claim is about software, then uses this module
for a claim whose `kind` is `recovery`. Each case counts how many independent runs
came within a tolerance of an answer that was known beforehand.
"""

import math
import re

from _checks import fields, is_count, is_number, is_text, require

MET, NOT_MET, MISSING = "met", "not met", "missing"
#: In the order a test is proposed: without a known answer the rest is moot.
CONTROLS = (
    "truth", "tolerance", "sample", "start", "completed", "width", "setup", "trials",
)
CLAIM = {"kind", "method", "tolerance", "runs"}
TOLERANCE = {"measure", "limit", "at_least", "width", "set_before", "evidence"}
RUN = {
    "case", "truth", "start", "setup", "trials", "recovered", "left_out",
    "width_ratio", "evidence",
}
TRUTHS = ("analytic", "simulated", "reference")
STARTS = ("prior", "near truth")
SETUP = ("software", "settings")
#: The chance allowed of calling a case shown, or failed, when it is not.
CHANCE = 0.05
#: Enough for any benchmark here, and quick to sum over.
MOST_TRIALS = 100_000

TESTS = {
    "truth": {
        "measure": "Runs on a problem whose answer is known without using this method.",
        "overturns_if": "Too few runs come within the tolerance of the known answer.",
        "supports_if": "At least the set share of runs is within the tolerance.",
    },
    "tolerance": {
        "measure": "Fresh runs, judged by a tolerance a human set before they started.",
        "overturns_if": "Too few of the fresh runs are within it.",
        "supports_if": "At least the set share of the fresh runs is within it.",
    },
    "sample": {
        "measure": "Runs on the cases the claim covers but did not measure.",
        "overturns_if": "Too few runs are within the tolerance on one of them.",
        "supports_if": "At least the set share is within the tolerance on all of them.",
    },
    "start": {
        "measure": "Runs that start from the full prior.",
        "overturns_if": "Too few of them reach the known answer.",
        "supports_if": "At least the set share of them reaches it.",
    },
    "completed": {
        "measure": "The same runs with every one that was started counted.",
        "overturns_if": "Too few of all the runs are within the tolerance.",
        "supports_if": "At least the set share of all the runs is within it.",
    },
    "width": {
        "measure": "The width of the reported posterior against the right width.",
        "overturns_if": "The reported width is outside the set range.",
        "supports_if": "The reported width is inside the set range.",
    },
    "setup": {
        "measure": "The runs again, with the software and settings recorded.",
        "overturns_if": "Too few runs are within the tolerance.",
        "supports_if": "At least the set share of runs is within the tolerance.",
    },
    "trials": {
        "measure": "More independent runs, their number fixed before they start.",
        "overturns_if": "The share within the tolerance is shown to be below the set share.",
        "supports_if": "The share within the tolerance is shown to be at least the set share.",
    },
}


def validate(claim):
    """Refuse a malformed claim. Evidence nobody recorded is null, not left out."""
    require(is_text(claim["method"]), "claim: method is empty")
    rule = claim["tolerance"]
    if rule is not None:
        fields(rule, TOLERANCE, "tolerance")
        require(is_text(rule["measure"]), "tolerance: measure is empty")
        require(is_number(rule["limit"]), "tolerance: limit must be a number >= 0")
        require(
            is_number(rule["at_least"])
            and 0.5 <= rule["at_least"] < 1
            and runs_needed(rule["at_least"]) <= MOST_TRIALS,
            "tolerance: at_least is a share of runs from 0.5 to just below 1. No number of "
            "runs shows that a method always works",
        )
        width = rule["width"]
        require(
            width is None
            or (isinstance(width, list) and len(width) == 2 and all(map(is_number, width))
                and 0 < width[0] <= 1 <= width[1]),
            "tolerance: width is a range around 1, such as [0.8, 1.25], or null",
        )
        require(
            rule["set_before"] is None or isinstance(rule["set_before"], bool),
            "tolerance: set_before is true, false or null",
        )
        require(
            is_text(rule["evidence"]) and rule["evidence"] in claim["evidence"],
            "tolerance: unknown evidence",
        )
    require(isinstance(claim["runs"], list), "runs must be a list")
    seen = set()
    for number, run in enumerate(claim["runs"], 1):
        label = f"run {number}"
        fields(run, RUN, label)
        require(
            is_text(run["case"]) and run["case"] in claim["scope"],
            f"{label}: case is not in the scope",
        )
        require(run["case"] not in seen, f"{label}: repeats an earlier case")
        seen.add(run["case"])
        require(
            is_text(run["evidence"]) and run["evidence"] in claim["evidence"],
            f"{label}: unknown evidence",
        )
        truth = run["truth"]
        if truth is not None:
            fields(truth, ("kind", "from"), f"{label} truth")
            require(truth["kind"] in TRUTHS, f"{label}: truth kind must be one of {TRUTHS}")
            require(is_text(truth["from"]), f"{label}: say where the known answer comes from")
        require(
            run["start"] is None or run["start"] in STARTS,
            f"{label}: start must be one of {STARTS}, or null",
        )
        fields(run["setup"], SETUP, f"{label} setup")
        require(
            all(value is None or is_text(value) for value in run["setup"].values()),
            f"{label}: a setup value is text, or null when it was not recorded",
        )
        require(
            is_count(run["trials"]) and run["trials"] <= MOST_TRIALS,
            f"{label}: trials must be a whole number from 1 to {MOST_TRIALS}",
        )
        require(
            run["recovered"] is None
            or (is_count(run["recovered"], 0) and run["recovered"] <= run["trials"]),
            f"{label}: recovered is a whole number up to trials, or null",
        )
        require(
            run["left_out"] is None or is_count(run["left_out"], 0),
            f"{label}: left_out must be a whole number, or null",
        )
        require(
            run["width_ratio"] is None
            or (isinstance(run["width_ratio"], list) and len(run["width_ratio"]) == 2
                and all(map(is_number, run["width_ratio"]))
                and 0 < run["width_ratio"][0] <= run["width_ratio"][1]),
            f"{label}: width_ratio is the lowest and highest ratio over the runs and "
            "parameters, or null",
        )


def chance(count, trials, share):
    """How likely exactly `count` successes are if each has probability `share`."""
    ways = math.lgamma(trials + 1) - math.lgamma(count + 1) - math.lgamma(trials - count + 1)
    return math.exp(ways + count * math.log(share) + (trials - count) * math.log1p(-share))


def runs_needed(share):
    """How many runs without a failure settle that `share` is reached."""
    return math.ceil(math.log(CHANCE) / math.log(share))


def shown(recovered, trials, share):
    """True or False when the runs settle whether `share` is reached, else None."""
    if math.fsum(chance(n, trials, share) for n in range(recovered, trials + 1)) <= CHANCE:
        return True
    if math.fsum(chance(n, trials, share) for n in range(recovered + 1)) <= CHANCE:
        return False
    return None


def truth_control(claim, run):
    if run["truth"] is None:
        return MISSING, "no known answer"
    source = run["truth"]["from"].strip()
    method = rf"(?<![\w-]){re.escape(claim['method'].strip())}(?![\w-])"
    if run["truth"]["kind"] == "reference" and re.search(method, source, re.I):
        return NOT_MET, f"the reference comes from the method itself: {source}"
    return MET, f"{run['truth']['kind']}: {source}"


def tolerance_control(rule):
    if rule is None:
        return MISSING, "no tolerance was set"
    if rule["set_before"] is None:
        return MISSING, "not recorded whether the tolerance was set before the runs"
    if not rule["set_before"]:
        return NOT_MET, "the tolerance was set after the runs"
    return MET, "set before the runs"


def start_control(run):
    if run["start"] is None:
        return MISSING, "not recorded where the runs started"
    if run["start"] != "prior":
        return NOT_MET, "the runs started near the truth"
    return MET, "the runs started from the prior"


def completed_control(run):
    if run["left_out"] is None:
        return MISSING, "not recorded whether any run was left out"
    if run["left_out"]:
        return NOT_MET, f"{run['left_out']} runs were started but left out"
    return MET, "every run that was started is counted"


def width_control(rule, run):
    if rule is None or rule["width"] is None:
        return MISSING, "no range was set for the posterior width"
    if run["width_ratio"] is None:
        return MISSING, "the posterior width was not compared with the right one"
    low, high = run["width_ratio"]
    return MET, f"measured: {low} to {high} times the right width"


def wrong_width(rule, run):
    """Whether a measured width is outside the range. That is a result, not a gap."""
    if None in (rule["width"], run["width_ratio"]):
        return False
    return run["width_ratio"][0] < rule["width"][0] or run["width_ratio"][1] > rule["width"][1]


def setup_control(run):
    absent = [name for name in SETUP if run["setup"][name] is None]
    if absent:
        return MISSING, f"not recorded: {', '.join(absent)}"
    return MET, "software and settings recorded"


def trials_control(rule, run):
    if rule is None or run["recovered"] is None:
        return MISSING, "not recorded how many runs were within a tolerance"
    seen, share = f"{run['recovered']} of {run['trials']}", rule["at_least"]
    if shown(run["recovered"], run["trials"], share) is None:
        return NOT_MET, (
            f"{seen} does not settle a share of {share}: {runs_needed(share)} runs without a failure would"
        )
    return MET, f"{seen} settles a share of {share}"


def effect(rule, run):
    if rule is None or run["recovered"] is None:
        return "not judged"
    if wrong_width(rule, run):
        return "wrong width"
    found = shown(run["recovered"], run["trials"], rule["at_least"])
    return {True: "recovers", False: "does not recover", None: "not settled"}[found]


def cases(claim):
    """The effect and the state of each control, for each case the claim covers."""
    runs = {run["case"]: run for run in claim["runs"]}
    found = {}
    for case in claim["scope"]:
        run, rule = runs.get(case), claim["tolerance"]
        if run is None:
            found[case] = {
                "effect": "not measured",
                "runs": None,
                "controls": {"sample": {"state": MISSING, "why": f"no run of {claim['method']}"}},
            }
            continue
        states = {
            "truth": truth_control(claim, run),
            "tolerance": tolerance_control(rule),
            "sample": (MET, "measured"),
            "start": start_control(run),
            "completed": completed_control(run),
            "width": width_control(rule, run),
            "setup": setup_control(run),
            "trials": trials_control(rule, run),
        }
        found[case] = {
            "effect": effect(rule, run),
            "runs": [run["recovered"], run["trials"]],
            "controls": {name: {"state": s, "why": why} for name, (s, why) in states.items()},
        }
    return found


def proposed_test(claim, open_controls):
    """A test for the first open control. Never supplies a tolerance of its own."""
    if not open_controls:
        return None
    control, affected = next(iter(open_controls.items()))
    test = {"control": control, "cases": affected, "hold_fixed": list(SETUP), **TESTS[control]}
    if claim["tolerance"] is None:
        test["before_running"] = "A human sets the tolerance, the share of runs and the width."
    elif claim["tolerance"]["width"] is None:
        test["before_running"] = "A human sets the range for the posterior width."
    return test


def rule_text(rule):
    """The tolerance as an experiment card states it."""
    text = (
        f"Tolerance, unchanged: {rule['measure']} at most {rule['limit']} "
        f"in at least {rule['at_least']} of runs"
    )
    if rule["width"]:
        low, high = rule["width"]
        text += f", with every posterior {low} to {high} times the right width"
    return text + "."
