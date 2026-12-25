"""The sampler validation form: does a method recover a known answer? Offline."""

import copy
import json
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import _metacognition as pilot
import _metacognition_recovery as recovery

sys.path.pop(0)

FIXTURES = BRAIN / "tests/fixtures/metacognition"


def load(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture
def claim():
    return load("recovery")


@pytest.fixture
def few():
    return load("recovery_few_runs")


@pytest.fixture
def assessment():
    return load("recovery_assessment")


def but(value, path, new):
    """A copy of `value` with the field at `path` replaced."""
    out = copy.deepcopy(value)
    at = out
    for key in path[:-1]:
        at = at[key]
    at[path[-1]] = new
    return out


def test_a_well_supported_recovery_stands(claim):
    report = pilot.check(FIXTURES, claim)
    assert report["reading"] == pilot.STANDS and report["reviewed"] is False
    assert report["supported_cases"] == claim["scope"]
    assert report["open_controls"] == {} and report["proposed_test"] is None


def test_few_perfect_runs_do_not_settle_the_share(few):
    report = pilot.controls(few)
    assert report["reading"] == pilot.NARROWED
    assert report["supported_cases"] == ["narrow peak"]
    assert report["open_controls"] == {"trials": ["two peaks"]}
    assert report["contrary_cases"] == []
    why = report["cases"]["two peaks"]["controls"]["trials"]["why"]
    assert "8 of 8" in why and "29 runs" in why
    assert report["proposed_test"]["control"] == "trials"


def test_a_sampler_that_misses_too_often_counts_against_the_claim(claim):
    claim["runs"][1]["recovered"] = 40
    report = pilot.controls(claim)
    assert report["cases"]["two peaks"]["effect"] == "does not recover"
    assert report["contrary_cases"] == ["two peaks"]


@pytest.mark.parametrize(
    "path, value, control, state",
    [
        (("runs", 0, "truth"), None, "truth", "missing"),
        (("runs", 0, "truth"), {"kind": "reference", "from": " Sampler_B "}, "truth", "not met"),
        (("runs", 0, "truth"), {"kind": "reference", "from": "a long run of sampler_b"},
         "truth", "not met"),
        (("tolerance", "set_before"), None, "tolerance", "missing"),
        (("tolerance", "set_before"), False, "tolerance", "not met"),
        (("runs", 0, "start"), None, "start", "missing"),
        (("runs", 0, "start"), "near truth", "start", "not met"),
        (("runs", 0, "left_out"), None, "completed", "missing"),
        (("runs", 0, "left_out"), 3, "completed", "not met"),
        (("runs", 0, "width_ratio"), None, "width", "missing"),
        (("tolerance", "width"), None, "width", "missing"),
        (("runs", 0, "setup", "settings"), None, "setup", "missing"),
        (("runs", 0, "recovered"), None, "trials", "missing"),
    ],
)
def test_each_control(claim, path, value, control, state):
    report = pilot.controls(but(claim, path, value))
    assert report["cases"]["narrow peak"]["controls"][control]["state"] == state
    assert "narrow peak" not in report["supported_cases"]
    assert list(report["open_controls"]) == [control]
    test = report["proposed_test"]
    assert test["control"] == control and test["overturns_if"] != test["supports_if"]


@pytest.mark.parametrize("ratios", [[4.0, 5.0], [0.2, 1.8], [0.9, 1.3], [0.7, 1.0]])
def test_a_wrong_posterior_width_counts_against_the_claim(claim, ratios):
    # Covering the truth is not enough, and errors both ways do not cancel.
    claim["runs"][0]["width_ratio"] = ratios
    report = pilot.controls(claim)
    assert report["cases"]["narrow peak"]["effect"] == "wrong width"
    assert report["contrary_cases"] == ["narrow peak"] and report["open_controls"] == {}


def test_the_report_shows_the_tolerance(claim):
    assert pilot.controls(claim)["tolerance"] == claim["tolerance"]


def test_no_width_range_holds_the_experiment(few, assessment):
    few["tolerance"]["width"] = None
    assessment["cases"] = []
    assessment["experiment"]["targets"] = "width"
    result = pilot.check(FIXTURES, few, assessment)
    assert result["handoff"] is None and "posterior width" in result["held"][0]


def test_an_unmeasured_case_and_no_tolerance(claim):
    del claim["runs"][1]
    assert pilot.controls(claim)["open_controls"] == {"sample": ["two peaks"]}
    claim["tolerance"] = None
    report = pilot.controls(claim)
    assert report["cases"]["narrow peak"]["effect"] == "not judged"
    assert "human sets" in report["proposed_test"]["before_running"]


@pytest.mark.parametrize(
    "recovered, trials, share, expected",
    [
        (59, 59, 0.95, True), (58, 58, 0.95, None), (90, 100, 0.95, False),
        (0, 1, 0.99, False), (1, 1, 0.5, None), (100_000, 100_000, 0.99, True),
    ],
)
def test_when_the_runs_settle_the_share(recovered, trials, share, expected):
    assert recovery.shown(recovered, trials, share) is expected


@pytest.mark.parametrize(
    "path, value",
    [
        (("kind",), "coverage"),
        (("method",), ""),
        (("baseline",), "sampler_a"),
        (("tolerance", "at_least"), 1),
        (("tolerance", "at_least"), 0.01),
        (("tolerance", "at_least"), 0.99999),
        (("tolerance", "limit"), "0.5"),
        (("tolerance", "width"), [1.1, 1.2]),
        (("tolerance", "set_before"), "yes"),
        (("tolerance", "evidence"), "nowhere"),
        (("runs", 0, "case"), "another problem"),
        (("runs", 0, "case"), ["narrow peak"]),
        (("runs", 1, "case"), "narrow peak"),
        (("runs", 0, "truth"), {"kind": "expected", "from": "a paper"}),
        (("runs", 0, "truth"), {"kind": "analytic", "from": ""}),
        (("runs", 0, "start"), "anywhere"),
        (("runs", 0, "trials"), 0),
        (("runs", 0, "trials"), 10**9),
        (("runs", 0, "recovered"), 61),
        (("runs", 0, "recovered"), True),
        (("runs", 0, "left_out"), -1),
        (("runs", 0, "width_ratio"), 1.0),
        (("runs", 0, "width_ratio"), [1.1, 0.9]),
        (("runs", 0, "width_ratio"), [0, 1]),
        (("runs", 0, "setup"), {}),
        (("improves",), "Librarry"),
    ],
)
def test_a_malformed_claim_is_refused(claim, path, value):
    with pytest.raises(ValueError):
        pilot.check(FIXTURES, but(claim, path, value))


def test_the_judgement_becomes_a_draft_card(few, assessment):
    result = pilot.check(FIXTURES, few, assessment)
    assert result["held"] == []
    protocol = result["handoff"]["card"]["protocol"]
    assert "at most 0.5 in at least 0.9 of runs" in protocol and "0.8 to 1.25" in protocol
    assert few["decision"] in protocol


@pytest.mark.parametrize(
    "path, value, reason",
    [
        (("cases",), ["two peaks"], "does not support"),
        (("experiment", "targets"), "width", "open control"),
        (("experiment", "accuracy_limit"), 5.0, "only a human"),
    ],
)
def test_a_judgement_beyond_the_evidence_is_held(few, assessment, path, value, reason):
    result = pilot.check(FIXTURES, few, but(assessment, path, value))
    assert result["handoff"] is None
    assert any(reason in held for held in result["held"])


def test_the_controls_of_the_other_form_cannot_be_targeted(few, assessment):
    with pytest.raises(ValueError, match="targets"):
        pilot.check(FIXTURES, few, but(assessment, ("experiment", "targets"), "repeats"))


# Software only: the same sampler and the same form, used on a real galaxy.


def test_a_claim_about_a_galaxy_gets_only_its_reasons(claim):
    claim["claim"] = "sampler_b finds a black hole in this galaxy."
    science = {
        "reviewer": "independent-session",
        "purpose": "science",
        "purpose_reason": "The answer is about the galaxy.",
    }
    reviewed = pilot.check(FIXTURES, claim, science)
    unnamed = pilot.check(FIXTURES, {**claim, "improves": None, "decision": None})
    for result in (reviewed, unnamed):
        assert set(result) == {"id", "claim", "out_of_scope"} and result["out_of_scope"]
