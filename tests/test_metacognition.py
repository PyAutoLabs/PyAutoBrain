"""Replay a mesh speed claim with and without its accuracy control, offline."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import _metacognition as pilot

sys.path.pop(0)

FIXTURES = BRAIN / "tests/fixtures/metacognition"


def load(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture
def matched():
    return load("mesh_matched")


@pytest.fixture
def bare():
    return load("mesh_without_accuracy")


@pytest.fixture
def assessment():
    return load("assessment")


def run_of(claim, arm, case):
    return next(r for r in claim["runs"] if (r["arm"], r["case"]) == (arm, case))


def but(value, path, new):
    """A copy of `value` with the field at `path` replaced."""
    out = copy.deepcopy(value)
    at = out
    for key in path[:-1]:
        at = at[key]
    at[path[-1]] = new
    return out


# The witness: the two claims differ only in the accuracy that was recorded.


def test_the_two_replays_differ_only_in_accuracy(matched, bare):
    for run in matched["runs"]:
        run["accuracy"] = None
    assert matched == bare


def test_missing_accuracy_is_the_only_control_flagged(bare):
    report = pilot.controls(bare)
    assert report["reading"] == pilot.NOT_SHOWN
    assert report["open_controls"] == {"accuracy": bare["scope"]}
    for case in report["cases"].values():
        assert case["effect"] == "candidate better"
        assert case["controls"]["accuracy"]["state"] == pilot.MISSING
    test = report["proposed_test"]
    assert test["control"] == "accuracy" and test["cases"] == bare["scope"]
    assert test["overturns_if"] != test["supports_if"]


def test_a_well_supported_claim_stands(matched):
    report = pilot.controls(matched)
    assert report["reading"] == pilot.STANDS
    assert report["supported_cases"] == matched["scope"]
    assert report["open_controls"] == {} and report["proposed_test"] is None


# Each control.


def test_an_unmeasured_complex_source_narrows_the_claim(matched):
    matched["runs"] = [r for r in matched["runs"] if r["case"] != "complex source"]
    report = pilot.controls(matched)
    assert report["reading"] == pilot.NARROWED
    assert report["supported_cases"] == ["simple source"]
    assert report["open_controls"] == {"sample": ["complex source"]}
    assert report["contrary_cases"] == []


def test_accuracy_outside_the_limit_is_not_met_rather_than_missing(matched):
    run_of(matched, "mesh_b", "complex source")["accuracy"] = 0.5
    found = pilot.controls(matched)["cases"]["complex source"]["controls"]["accuracy"]
    assert found["state"] == pilot.NOT_MET and "mesh_b" in found["why"]


def test_a_failed_accuracy_is_not_answered_by_measuring_it_again(matched):
    run_of(matched, "mesh_b", "complex source")["accuracy"] = 0.5
    test = pilot.controls(matched)["proposed_test"]
    assert test["cases"] == ["complex source"]
    assert "problem size" in test["measure"] and "problem_size" not in test["hold_fixed"]
    # Accuracy nobody recorded is asked for first.
    run_of(matched, "mesh_b", "simple source")["accuracy"] = None
    test = pilot.controls(matched)["proposed_test"]
    assert test["cases"] == ["simple source"] and "problem_size" in test["hold_fixed"]


def test_no_limit_asks_a_human_for_one(matched):
    matched["accuracy"] = None
    report = pilot.controls(matched)
    assert report["reading"] == pilot.NOT_SHOWN
    assert "human sets" in report["proposed_test"]["before_running"]


@pytest.mark.parametrize("value, state", [("fp32", pilot.NOT_MET), (None, pilot.MISSING)])
def test_a_setup_difference_and_a_setup_gap_are_told_apart(matched, value, state):
    run = run_of(matched, "mesh_b", "simple source")
    run["setup"] = {**run["setup"], "precision": value}
    report = pilot.controls(matched)
    found = report["cases"]["simple source"]["controls"]["setup"]
    assert found["state"] == state and "precision" in found["why"]
    assert report["reading"] == pilot.NARROWED


def test_an_intended_difference_is_allowed_and_shown(matched):
    for case in matched["scope"]:
        run = run_of(matched, "mesh_b", case)
        run["setup"] = {**run["setup"], "problem_size": "3000 source pixels"}
    assert pilot.controls(matched)["open_controls"] == {"setup": matched["scope"]}
    matched["intended"] = {"problem_size": "Each mesh uses what the limit needs."}
    report = pilot.controls(matched)
    assert report["reading"] == pilot.STANDS
    assert report["intended_differences"] == matched["intended"]


def test_an_intended_difference_nobody_recorded_is_still_missing(matched):
    matched["intended"] = {"precision": "Deliberate."}
    for run in matched["runs"]:
        run["setup"] = {**run["setup"], "precision": None}
    report = pilot.controls(matched)
    assert report["reading"] == pilot.NOT_SHOWN
    assert report["open_controls"] == {"setup": matched["scope"]}


@pytest.mark.parametrize(
    "change, state",
    [({"repeats": 1}, pilot.NOT_MET), ({"repeats": None}, pilot.MISSING),
     ({"low": None, "high": None}, pilot.MISSING)],
)
def test_timings_need_repeats_and_a_spread(matched, change, state):
    run_of(matched, "mesh_a", "simple source").update(change)
    case = pilot.controls(matched)["cases"]["simple source"]
    assert case["controls"]["repeats"]["state"] == state


def test_overlapping_and_reversed_timings_count_against_the_claim(matched):
    run_of(matched, "mesh_b", "simple source")["high"] = 100
    run_of(matched, "mesh_b", "complex source").update(low=80, median=81, high=82)
    report = pilot.controls(matched)
    assert [c["effect"] for c in report["cases"].values()] == ["not separated", "baseline better"]
    assert report["contrary_cases"] == matched["scope"]
    assert report["reading"] == pilot.NOT_SHOWN


def test_a_higher_is_better_metric_reverses_the_effect(matched):
    matched["metric"]["better"] = "higher"
    assert {c["effect"] for c in pilot.controls(matched)["cases"].values()} == {"baseline better"}


def test_accuracy_is_tested_before_the_other_open_controls(bare):
    bare["runs"] = [r for r in bare["runs"] if r["case"] == "simple source"]
    report = pilot.controls(bare)
    assert set(report["open_controls"]) == {"accuracy", "sample"}
    assert report["proposed_test"]["control"] == "accuracy"


@pytest.mark.parametrize(
    "path, value",
    [
        (("runs", 0, "arm"), "mesh_c"),
        (("runs", 0, "case"), "another source"),
        (("runs", 0, "evidence"), "nowhere"),
        (("runs", 0, "evidence"), ["timings"]),
        (("runs", 0, "median"), 0),
        (("runs", 0, "median"), float("nan")),
        (("runs", 0, "median"), 10**400),
        (("runs", 0, "low"), None),
        (("runs", 0, "high"), 1),
        (("runs", 0, "repeats"), True),
        (("runs", 0, "accuracy"), -1),
        (("runs", 0, "setup"), {}),
        (("runs", 1, "arm"), "mesh_a"),
        (("evidence", "timings"), "http://example.org/a"),
        (("accuracy", "limit"), "0.1"),
        (("accuracy", "evidence"), "nowhere"),
        (("metric", "better"), "faster"),
        (("intended",), {"weather": "sunny"}),
        (("scope",), []),
        (("candidate",), "mesh_a"),
        (("verdict",), "accepted"),
        (("improves",), None),
        (("decision",), ""),
        (("improves",), "Librarry"),
    ],
)
def test_a_malformed_claim_is_refused(matched, path, value):
    with pytest.raises(ValueError):
        pilot.check(FIXTURES, but(matched, path, value))


# The reviewer's judgement.


def test_the_judgement_becomes_a_draft_card_adaptation_accepts(bare, assessment):
    result = pilot.check(FIXTURES, bare, assessment)
    assert result["held"] == []
    draft = result["handoff"]["card"]
    assert "human decides" in result["handoff"]["status"]
    assert pilot.adaptation._card_fault(draft) == ""
    assert draft["compute"]["packets"] == 0
    assert draft["depends-on"] == sorted(bare["evidence"].values())
    assert "at most 0.1" in draft["protocol"]
    assert bare["decision"] in draft["protocol"]


def test_the_producer_cannot_review_their_own_claim(bare, assessment):
    assessment["reviewer"] = " Timing-Session "
    with pytest.raises(ValueError, match="own claim"):
        pilot.check(FIXTURES, bare, assessment)


@pytest.mark.parametrize(
    "path, value, reason",
    [
        (("cases",), ["simple source"], "does not support"),
        (("experiment", "targets"), "repeats", "open control"),
        (("experiment", "targets"), None, "open control"),
        (("experiment", "accuracy_limit"), 1.0, "only a human"),
        (("experiment", "accuracy_limit"), None, "only a human"),
        (("experiment", "card", "routes"), ["pulse", "cortex"], "not for software"),
        (("experiment", "card", "routes"), ["memory"], "no Pulse or Insight campaign"),
    ],
)
def test_a_judgement_beyond_the_evidence_is_held(bare, assessment, path, value, reason):
    result = pilot.check(FIXTURES, bare, but(assessment, path, value))
    assert result["handoff"] is None
    assert any(reason in held for held in result["held"])


def test_no_accuracy_limit_holds_the_experiment(bare, assessment):
    bare["accuracy"] = None
    assessment["experiment"]["accuracy_limit"] = None
    result = pilot.check(FIXTURES, bare, assessment)
    assert result["handoff"] is None and len(result["held"]) == 1


def test_a_reviewer_may_be_stricter_than_the_controls(matched, assessment):
    assessment["experiment"]["targets"] = None
    result = pilot.check(FIXTURES, matched, assessment)
    assert result["report"]["reading"] == pilot.STANDS
    assert assessment["cases"] == [] and result["held"] == []


@pytest.mark.parametrize(
    "path, value",
    [
        (("observations",), []),
        (("observations", 0, "evidence"), []),
        (("observations", 0, "evidence"), ["nowhere"]),
        (("checks", "priors"), ""),
        (("purpose",), "both"),
        (("purpose_reason",), ""),
        (("purpose",), "science"),
        (("cases",), ["another source"]),
        (("experiment", "supports_if"),
         "mesh_b is not faster at the first resolution where both are inside the limit."),
        (("experiment", "targets"), "luck"),
        (("experiment", "stop"), ""),
        (("experiment", "card", "protocol"), "a looser rule"),
        (("experiment", "card", "limits"), {}),
        (("verdict",), "accepted"),
    ],
)
def test_a_malformed_assessment_is_refused(bare, assessment, path, value):
    with pytest.raises(ValueError):
        pilot.check(FIXTURES, bare, but(assessment, path, value))


def test_the_recorded_jacobi_review_still_reads_as_written():
    folder = BRAIN / "docs/research/metacognition_jacobi_2026_12_24"
    claim, assessment = (
        json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("claim", "assessment")
    )
    result = pilot.check(FIXTURES, claim, assessment)
    assert result["report"]["reading"] == pilot.NARROWED
    assert len(result["report"]["supported_cases"]) == 3 and assessment["cases"] == []
    assert result["held"] == [] and result["handoff"]


# Software only. What decides is the purpose of the work.


BOUNDARY = json.loads((FIXTURES / "boundary.json").read_text(encoding="utf-8"))
SCIENCE = {
    "reviewer": "independent-session",
    "purpose": "science",
    "purpose_reason": "It says something about the lenses.",
}


@pytest.mark.parametrize("example", BOUNDARY, ids=lambda example: example["name"])
def test_the_software_boundary(matched, assessment, example):
    for name in ("claim", "improves", "decision"):
        matched[name] = example[name]
    matched["evidence"]["timings"] = example["evidence"]
    assessment["experiment"]["targets"] = None
    given = {None: [], "software": [assessment], "science": [SCIENCE]}[example["reviewer"]]
    result = pilot.check(FIXTURES, matched, *given)
    if example["out_of_scope"] is None:
        assert "out_of_scope" not in result
        assert ("reviewed" in result) == (example["reviewer"] is None)
        assert result.get("report", result)["reading"] == pilot.STANDS
    else:
        # The evidence is well controlled, and it still gets no reading, test or card.
        assert set(result) == {"id", "claim", "out_of_scope"}
        assert any(example["out_of_scope"] in reason for reason in result["out_of_scope"])


def test_a_reviewer_who_finds_science_judges_nothing_else(matched, assessment):
    with pytest.raises(ValueError, match="unknown fields"):
        pilot.check(FIXTURES, matched, {**assessment, "purpose": "science"})


@pytest.mark.parametrize(
    "link, project",
    [
        ("https://github.com/Example/lens_survey/blob/main/a.json", "lens_survey"),
        ("https://github.com/Example/lens_survey.git", "lens_survey"),
        ("https://api.github.com/repos/Example/lens_survey/contents/a", "lens_survey"),
        ("https://results.example.org/survey/run_5/", "survey"),
        ("Example/lens_survey/a.json", "lens_survey"),
        ("https://media.githubusercontent.com/media/Example/PyAutoCortex/main/a", "PyAutoCortex"),
        ("organs/PyAutoCortex/projects/survey.md", "PyAutoCortex"),
        ("Library/examples/survey/a.json", None),
        ("survey/Library/a.json", None),
        ("https://github.com/Example/library_inference/blob/main/survey/a", None),
        ("https://example.org/elsewhere", None),
    ],
)
def test_the_science_project_behind_a_link(link, project):
    repos = pilot.registry(FIXTURES)
    ours = {pilot.plain(name) for name in repos}
    assert pilot.project_of(link, ours, pilot.science_names(FIXTURES, repos)) == project


def test_a_typing_mistake_does_not_hide_a_scope_reason(matched):
    matched["improves"] = "Librarry"
    result = pilot.check(FIXTURES, matched, SCIENCE)
    assert len(result["out_of_scope"]) == 1


def test_an_unknown_route_is_explained_by_the_card_check(bare, assessment):
    assessment["experiment"]["card"]["routes"] = ["pluse"]
    with pytest.raises(ValueError, match="card routes"):
        pilot.check(FIXTURES, bare, assessment)


def test_the_recorded_jacobi_evidence_is_software_in_the_real_maps():
    if not all((BRAIN.parent / name).is_file() for name in (
        "PyAutoMind/repos.yaml", "PyAutoCortex/projects.yaml")):
        pytest.skip("needs the PyAutoMind and PyAutoCortex checkouts")
    claim = json.loads(
        (BRAIN / "docs/research/metacognition_jacobi_2026_12_24/claim.json").read_text()
    )
    assert "out_of_scope" not in pilot.check(BRAIN.parent, claim)


# The command line.


def test_the_command_repeats_and_leaves_its_inputs_alone(tmp_path):
    for name in ("mesh_without_accuracy", "assessment"):
        (tmp_path / f"{name}.json").write_bytes((FIXTURES / f"{name}.json").read_bytes())
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    command = [sys.executable, str(BRAIN / "agents/physiology/_metacognition.py"), "--root", str(FIXTURES),
               *map(str, sorted(before, reverse=True))]
    first, second = (subprocess.check_output(command, cwd=tmp_path) for _ in range(2))
    assert first == second and json.loads(first)["handoff"]
    assert {p: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_the_command_explains_a_bad_file(tmp_path):
    path = tmp_path / "claim.json"
    path.write_text("{}")
    done = subprocess.run(
        [sys.executable, str(BRAIN / "agents/physiology/_metacognition.py"), str(path)],
        capture_output=True, text=True, check=False,
    )
    assert done.returncode == 2 and "missing or unknown fields" in done.stderr
