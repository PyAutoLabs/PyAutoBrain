"""Replay a bounded lesson, a repeat, a contradiction and a boundary, offline."""

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import _consolidation as pilot

sys.path.pop(0)

FIXTURES = BRAIN / "tests/fixtures/consolidation"
PAGE = "PyAutoMemory/wiki/methods/concepts/moment-matching.md"
AT_LEAST_128 = {"n_quadrature": {"min": 128, "max": None}, "prior": ["Uniform"]}


def load(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def run(*documents, root=FIXTURES):
    return pilot.consolidate(root, documents)["lessons"]


def files(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def document():
    return load("lesson")


@pytest.fixture
def lesson(document):
    return document["lessons"][0]


@pytest.fixture
def seen(lesson):
    return lesson["observations"][0]


# The witness


def test_a_lesson_given_twice_and_a_contradiction_give_one_flagged_candidate():
    before = files(FIXTURES)

    found = run(load("lesson"), load("lesson"), load("repeat"), load("contradiction"))

    assert len(found) == 1
    (one,) = found
    assert one["holds_where"] == [AT_LEAST_128]
    assert one["held"] == []
    assert [e["work"] for e in one["evidence"]] == [
        f"Example/Library#{n}" for n in (101, 102, 103)
    ]
    assert one["evidence"][0]["link"] == (
        "https://github.com/Example/Mind/blob/main/complete/2026/12/scale-window.md"
    )
    assert len(one["conflicts"]) == 2
    assert one["pieces_of_work"] == 2
    assert one["action"] == "seek judgment"
    assert files(FIXTURES) == before


def test_the_command_prints_the_same_result_and_writes_nothing(tmp_path):
    root = tmp_path / "root"
    shutil.copytree(FIXTURES, root)
    before = files(root)
    script = BRAIN / "agents/physiology/_consolidation.py"
    names = [str(root / f"{n}.json") for n in ("lesson", "contradiction")]

    done = subprocess.run(
        [sys.executable, str(script), "--root", str(root), *names],
        capture_output=True, text=True, check=True,
    )

    assert json.loads(done.stdout)["lessons"] == run(load("lesson"), load("contradiction"))
    assert files(root) == before


def test_the_command_reports_a_bad_file_without_a_traceback(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    script = BRAIN / "agents/physiology/_consolidation.py"
    done = subprocess.run([sys.executable, str(script), str(bad)], capture_output=True, text=True)
    assert done.returncode == 2
    assert "missing or unknown fields" in done.stderr
    assert "Traceback" not in done.stderr


# Repeats


def test_the_same_observation_twice_is_still_seen_once():
    (one,) = run(load("lesson"), load("lesson"))
    assert len(one["evidence"]) == 1
    assert one["pieces_of_work"] == 1


def test_a_second_piece_of_work_is_a_repeat():
    (one,) = run(load("lesson"), load("repeat"))
    assert one["pieces_of_work"] == 2
    assert one["holds_where"] == [AT_LEAST_128]
    assert one["action"] == "amend"
    assert one["destination"] == PAGE


def test_two_records_of_one_pull_request_count_once(document, tmp_path):
    root = tmp_path / "root"
    shutil.copytree(FIXTURES, root)
    record = root / "PyAutoMind/complete/2026/12/scale-window-repeat.md"
    record.write_text(record.read_text().replace("pull/102", "pull/101"))
    second = load("repeat")
    second["lessons"][0]["observations"][0]["work"] = "Example/Library/pull/101"

    (one,) = run(document, second, root=root)

    assert one["held"] == []
    assert one["pieces_of_work"] == 1


def test_different_limits_are_listed_apart_and_never_joined(document, lesson, seen):
    other = copy.deepcopy(seen)
    other["limits"]["n_quadrature"] = {"min": 128, "max": 128}
    lesson["observations"].append(other)
    (one,) = run(document)
    assert one["holds_where"] == [seen["limits"], other["limits"]]


def test_versions_of_a_lesson_must_agree(document):
    second = load("repeat")
    second["lessons"][0]["claim"] = "Scale moments always match."
    with pytest.raises(ValueError, match="two versions differ in claim"):
        run(document, second)


# Boundary or contradiction


def test_failure_outside_the_limits_is_a_boundary():
    (one,) = run(load("lesson"), load("boundary"))
    assert one["conflicts"] == []
    assert [b["separated_by"] for b in one["boundaries"]] == [["n_quadrature"]]
    assert one["fails_where"][0]["n_quadrature"] == {"min": 64, "max": 64}
    assert one["action"] == "amend"


def test_an_unrecorded_condition_cannot_excuse_a_contradiction(document):
    contrary = load("contradiction")
    del contrary["lessons"][0]["observations"][0]["limits"]["prior"]
    (one,) = run(document, contrary)
    assert one["conflicts"][0]["recorded_once"] == ["prior"]
    assert one["action"] == "seek judgment"


@pytest.mark.parametrize(
    "first, second, expected",
    [
        ({"min": 128, "max": None}, {"min": None, "max": 64}, True),
        ({"min": 128, "max": None}, {"min": 128, "max": 128}, False),
        ({"min": 0, "max": 1}, {"min": 0.5, "max": 2}, False),
        (["Uniform"], ["LogUniform"], True),
        (["Uniform", "Normal"], ["uniform"], False),
        (["Uniform"], ["a Uniform prior"], False),
    ],
)
def test_apart(first, second, expected):
    assert pilot.apart("x", first, second) is expected
    assert pilot.apart("x", second, first) is expected


def test_a_range_and_a_name_cannot_be_compared():
    with pytest.raises(ValueError, match="a range and another gives names"):
        pilot.apart("x", {"min": 1, "max": 2}, ["Uniform"])


def test_a_failed_approach_is_a_lesson_too():
    (one,) = run(load("boundary"))
    assert one["holds_where"] == []
    assert one["pieces_of_work"] == 1
    assert one["action"] == "amend"


# Checks against the record


def held(document):
    (one,) = run(document)
    assert one["action"] is None and one["destination"] is None
    return " | ".join(one["held"])


def test_an_invented_quote_is_held(document, seen):
    seen["quotes"].append("It is always accurate.")
    assert "not in PyAutoMind/complete/2026/12/scale-window.md" in held(document)


def test_what_was_asked_for_is_not_what_happened(document, seen):
    seen["quotes"] = [
        "The scale moments must match the reference integral to 1e-6 at "
        "`n_quadrature` >= 32 with a Uniform prior."
    ]
    seen["limits"]["n_quadrature"]["min"] = 32
    assert "original request, not the outcome" in held(document)


def test_a_widened_limit_is_held(document, seen):
    seen["limits"]["n_quadrature"]["min"] = 64
    assert "limit n_quadrature is not in the quotes: 64" in held(document)


def test_a_name_must_be_a_whole_word(document, seen):
    seen["limits"]["prior"] = ["form"]
    assert "limit prior is not in the quotes: form" in held(document)


def test_a_lesson_without_limits_is_held(document, seen):
    seen["limits"] = {}
    assert "always true" in held(document)


def test_a_dropped_limit_is_shown_to_the_reader(document, seen):
    del seen["limits"]["n_quadrature"]
    (one,) = run(document)
    assert one["evidence"][0]["numbers_left_out"] == [128.0]


def test_the_tolerance_in_the_claim_is_not_left_out(document):
    (one,) = run(document)
    assert one["evidence"][0]["numbers_left_out"] == []


def test_numbers_inside_a_name_are_not_left_out(document, seen):
    seen["quotes"].append("U(0,20) gave 5 at 128")
    seen["limits"]["prior"] = ["U(0,20)"]
    (one,) = run(document)
    assert one["evidence"][0]["numbers_left_out"] == [5.0]


def test_a_missing_record_is_held(document, seen):
    seen["record"] = "PyAutoMind/complete/2026/12/nowhere.md"
    assert "nowhere.md is not in the local checkout" in held(document)


def test_the_work_must_be_named_in_the_record(document, seen):
    seen["work"] = "Example/Library#999"
    assert "Example/Library#999 is not in the outcome" in held(document)


def test_work_may_be_unknown(document, seen):
    seen["work"] = None
    (one,) = run(document)
    assert one["held"] == []


def test_conflicts_are_shown_even_when_held(document, seen):
    seen["quotes"].append("It is always accurate.")
    (one,) = run(document, load("contradiction"))
    assert one["held"] and one["conflicts"]


def test_numbers():
    text = "On 2026-12-19 #1882 gave 4.8e-10 at 128, -3 and 1,000 in version 1.2.3."
    assert pilot.numbers(text) == {4.8e-10, 128.0, -3.0, 1000.0}


@pytest.mark.parametrize(
    "text, expected",
    [
        ("3.7x", {3.7}), ("3.0e-4s", {3e-4}), ("16x", {16}), ("0.35s", {0.35}),
        ("U(0,100)", {0, 100}), ("U(20,100)", {20, 100}), ("(1,000 runs)", {1000}),
        ("\N{MINUS SIGN}0.5", {-0.5}), ("5-10", {5, 10}), ("phase2", set()),
        ("ran 1,000, then", {1000}), ("in -122,501, spread", {-122501}),
    ],
)
def test_numbers_keep_their_whole_value(text, expected):
    assert pilot.numbers(text) == expected


# Quotes that are cut short


@pytest.mark.parametrize(
    "quote, text, expected",
    [
        ("at >= 12", "at >= 128 nodes", False),
        ("at 3", "at 3.7 nodes", False),
        ("7 nodes", "at 3.7 nodes", False),
        ("5 nodes", "at -5 nodes", False),
        ("Uniform prior", "LogUniform prior", False),
        ("uniform prior", "log-uniform prior", False),
        ("at 128", "at 128, with", True),
        ("at 128", "at 128.", True),
        ("takes 3.", "takes 3.7x", False),
        ("at 128.", "at 128.5", False),
        ("than 1,", "than 1,000 runs", False),
        ("to 1e-", "to 1e-6", False),
        ("-6 there", "1e-6 there", False),
        (".7x", "3.7x", False),
        ("takes 3.", "takes 3. Then", True),
        ("-6 there", "at -6 there", True),
        ("125/40", "250/125/40", True),
        ("`n` >= 128", "`n` >= 128", True),
        ("12", "at 128, then 12 nodes", True),
    ],
)
def test_a_quote_ends_where_the_record_does(quote, text, expected):
    assert pilot.contains(quote, text) is expected


def test_a_number_cut_from_the_record_cannot_widen_a_limit(document, seen):
    seen["quotes"] = [
        "The scale moments match the reference integral to 1e-6 at `n_quadrature` >= 12",
        "Uniform prior",
    ]
    seen["limits"]["n_quadrature"]["min"] = 12
    assert "not in PyAutoMind" in held(document)


@pytest.mark.parametrize("text", ["log-uniform", "LogUniform", "non-uniform"])
def test_part_of_a_word_is_not_the_word(text):
    assert not pilot.named("Uniform", text)


def test_a_name_may_wrap_onto_the_next_line():
    assert pilot.named("perfect circle", "at a perfect\ncircle")


# What was asked for


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Done.\n## Original prompt\nWanted.", "Done.\n"),
        ("Done.\n### Starting prompt\nWanted.", "Done.\n"),
        ("Done.\n## Original request (human)\nWanted.", "Done.\n"),
        ("Status: draft\nWanted.", ""),
        ("Status: draft\nWanted.\n## Outcome (2026-12-10)\nDone.",
         "## Outcome (2026-12-10)\nDone."),
        ("Status: shipped\nWitness: wanted\nDone.", "Status: shipped\n\nDone."),
    ],
)
def test_outcome_of(text, expected):
    assert pilot.outcome_of(text) == expected


def test_work_named_only_in_the_request_is_not_the_source(document, seen, tmp_path):
    root = tmp_path / "root"
    shutil.copytree(FIXTURES, root)
    path = root / seen["record"]
    path.write_text(path.read_text() + "\nRelated: Example/Library#55\n")
    seen["work"] = "Example/Library#55"
    (one,) = run(document, root=root)
    assert "Example/Library#55 is not in the outcome" in one["held"][0]


def test_one_record_is_one_piece_of_work(document, lesson, seen):
    lesson["observations"].append({**copy.deepcopy(seen), "work": None})
    (one,) = run(document)
    assert len(one["evidence"]) == 2
    assert one["pieces_of_work"] == 1


def test_files_outside_the_workspace_are_not_read(tmp_path):
    (tmp_path / "secret.md").write_text("x")
    (tmp_path / "root").mkdir()
    assert pilot.read(tmp_path / "root", "../secret.md") is None


# Comparison with Memory


@pytest.mark.parametrize(
    "relation, action",
    [("related", "amend"), ("covered", "duplicate"), ("contradicts", "seek judgment")],
)
def test_relation_decides_the_action(document, lesson, relation, action):
    lesson["memory"]["relation"] = relation
    (one,) = run(document)
    assert one["action"] == action


def test_a_new_page_is_an_addition(document, lesson):
    new = "PyAutoMemory/wiki/methods/concepts/quadrature-order.md"
    lesson["memory"].update(relation="absent", page=new, quote=None)
    (one,) = run(document)
    assert (one["action"], one["destination"]) == ("add", new)


def test_a_new_page_needs_an_existing_wiki(document, lesson):
    lesson["memory"].update(
        relation="absent", quote=None, page="PyAutoMemory/wiki/cooking/concepts/soup.md"
    )
    assert "Memory has no cooking wiki" in held(document)


def test_a_project_observation_stays_in_its_record(document, lesson):
    lesson["kind"] = "project"
    (one,) = run(document)
    assert (one["action"], one["destination"]) == ("leave in its record", None)


def test_close_pages_must_be_read(document, lesson):
    lesson["memory"]["read"] = []
    assert f"close Memory pages were not read: {PAGE}" in held(document)


def test_a_new_page_must_not_exist(document, lesson):
    lesson["memory"].update(relation="absent", quote=None)
    assert f"{PAGE} exists" in held(document)


def test_a_search_that_finds_nothing_is_held(document, lesson):
    lesson["memory"]["search"] = "qqqzz"
    assert "the Memory search found no page: 'qqqzz'" in held(document)


def test_the_named_page_must_be_read_and_exist(document, lesson):
    other = "PyAutoMemory/wiki/methods/concepts/other.md"
    lesson["memory"]["page"] = other
    assert f"{other} is named but was not read" in held(document)
    lesson["memory"]["read"].append(other)
    assert f"not in the local checkout: {other}" in held(document)


def test_three_close_pages_are_asked_for(lesson, tmp_path):
    root = tmp_path / "root"
    shutil.copytree(FIXTURES, root)
    for number in range(3):
        (root / PAGE).with_name(f"page{number}.md").write_text("quadrature\n")
    assert len(pilot.closest_pages(root, lesson["memory"]["search"])) == 3


def test_logs_are_not_close_pages(lesson):
    assert pilot.closest_pages(FIXTURES, lesson["memory"]["search"]) == [PAGE]


def test_a_quote_must_be_on_the_page(document, lesson):
    lesson["memory"]["quote"] = "Always use 64 nodes."
    assert "Always use 64 nodes." in held(document)


def test_a_relation_needs_a_quote(document, lesson):
    lesson["memory"]["quote"] = None
    assert "supports 'related'" in held(document)


def test_an_unregistered_repository_has_no_link():
    with pytest.raises(ValueError, match="no GitHub home for PyAutoCortex"):
        pilot.link({}, "PyAutoCortex/projects/lens.md")


def test_memory_must_be_available(document, tmp_path):
    for name in ("PyAutoMind", "PyAutoCortex"):
        shutil.copytree(FIXTURES / name, tmp_path / name)
    with pytest.raises(ValueError, match="no PyAutoMemory checkout"):
        run(document, root=tmp_path)


# Software only


SCIENCE_PAGE = "PyAutoMemory/wiki/lensing/concepts/shear.md"


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "root"
    shutil.copytree(FIXTURES, root)
    return root


def excluded(root, document, review=None):
    """The reasons one lesson is set aside. It must not be a candidate as well."""
    found = pilot.consolidate(root, [document], review)
    assert found["lessons"] == []
    (one,) = found["out_of_scope"]
    return " | ".join(one["reasons"])


def replace_record(root, seen, text, work=None):
    """Point the observation at a new Mind record that supports it word for word."""
    seen["record"] = "PyAutoMind/complete/2026/12/made-up.md"
    seen["work"] = work
    (root / seen["record"]).write_text(f"{seen['quotes'][0]}\n\n{text}\n")


def test_a_software_lesson_is_a_candidate(document):
    found = pilot.consolidate(FIXTURES, [document], verdict())
    assert found["out_of_scope"] == []
    assert found["lessons"][0]["improves"] == "Library"
    assert found["lessons"][0]["action"] == "amend"


@pytest.mark.parametrize("path", ["projects/survey.md", "archive/tasks/survey/phase1.md"])
def test_a_science_record_is_refused_without_being_opened(root, document, seen, path, monkeypatch):
    seen["record"] = f"PyAutoCortex/{path}"
    opened = []
    read = pilot.read
    monkeypatch.setattr(pilot, "read", lambda r, name: opened.append(name) or read(r, name))
    assert f"PyAutoCortex/{path} is a science record" in excluded(root, document)
    assert opened == []


def test_one_science_record_excludes_a_lesson_with_software_evidence(root, document, lesson, seen):
    lesson["observations"].append({**copy.deepcopy(seen), "record": "PyAutoCortex/projects/a.md"})
    assert "is a science record" in excluded(root, document)


def test_a_scientific_finding_from_a_software_record_is_excluded(root, document, lesson):
    lesson["improves"] = None
    assert "improves no software" in excluded(root, document)


def test_a_science_project_is_not_software_to_improve(root, document, lesson):
    lesson["improves"] = "lens_survey"
    assert "lens_survey is a science project" in excluded(root, document, verdict())


def test_an_unknown_name_is_a_mistake_not_science(document, lesson):
    lesson["improves"] = "Nowhere"
    with pytest.raises(ValueError, match="Nowhere is not in repos.yaml"):
        run(document)


@pytest.mark.parametrize("name", ["library", "PyLibrary", "Example/Library"])
def test_software_may_be_named_as_elsewhere(document, lesson, name):
    lesson["improves"] = name
    assert run(document)[0]["held"] == []


@pytest.mark.parametrize("review", ["keep", "narrow"])
def test_the_reviewer_can_overrule_the_author_on_purpose(root, document, review):
    ruling = verdict(
        purpose="science", verdict=review, should_say="Less." if review == "narrow" else None
    )
    assert "the reviewer said its purpose is science" in excluded(root, document, ruling)


@pytest.mark.parametrize(
    "text",
    [
        "Target: lens_survey", "Target: @LENS_SURVEY", "**Target:** `lens_survey`",
        "Target: Example/lens_survey", "Target: https://github.com/Example/lens_survey.git",
        "Target: survey", "Target: unpublished",  # keys, the second without a repository
        "- pr: https://github.com/Example/lens_survey/pull/7",
        "Tracked in PyAutoMind#3.\n- pr: Example/lens_survey#7",
    ],
)
def test_a_record_naming_a_science_project_waits_for_the_reviewer(root, document, seen, text):
    replace_record(root, seen, text)
    assert "no reviewer has said the lesson is software" in excluded(root, document)
    ruling = verdict(purpose="science")
    assert "the reviewer said its purpose is science" in excluded(root, document, ruling)
    (one,) = pilot.consolidate(root, [document], verdict())["lessons"]
    assert (one["held"], one["action"]) == ([], "amend")


def test_every_piece_of_work_named_is_looked_at(root, document, seen):
    seen["work"] = "Example/Library#101 and Example/lens_survey#7"
    assert "names the science project lens_survey" in excluded(root, document)


def test_a_reviewer_cannot_clear_a_science_record(root, document, seen):
    seen["record"] = "PyAutoCortex/projects/survey.md"
    assert "is a science record" in excluded(root, document, verdict())


def test_a_benchmark_that_cortex_also_maps_is_software(root, document, lesson, seen):
    work = "Example/library_inference#9"
    replace_record(root, seen, f"Target: library_inference\n- pr: {work}", work=work)
    lesson["improves"] = "library_inference"
    (one,) = run(document, root=root)
    assert one["held"] == [] and one["action"] == "amend"


def test_a_lesson_about_our_own_tooling_is_software(document, lesson):
    lesson["improves"] = "PyAutoMind"
    assert run(document)[0]["held"] == []


def test_the_pilot_shear_result_is_no_longer_eligible(root):
    """Naming a real library cannot bring back a result about galaxies."""
    path = BRAIN / "docs/research/consolidation_batch_2026_12/lessons.json"
    old = json.loads(path.read_text(encoding="utf-8"))
    (shear,) = [x for x in old["lessons"] if x["id"].startswith("los-shear")]
    document = {"author": old["author"], "lessons": [{**shear, "improves": "Library"}]}
    assert "galaxy_sightlines.md is a science record" in excluded(root, document)


@pytest.mark.parametrize("text", [None, "survey: [", "{}"])
def test_without_the_science_map_nothing_is_judged(root, document, text):
    path = root / "PyAutoCortex/projects.yaml"
    path.unlink() if text is None else path.write_text(text)
    with pytest.raises((OSError, ValueError), match="projects.yaml"):
        run(document, root=root)


# Scientific pages in Memory are read, never changed


@pytest.fixture
def science_page(root, lesson):
    page = root / SCIENCE_PAGE
    page.parent.mkdir(parents=True)
    page.write_text("Quadrature moments matter for shear.\n")
    lesson["memory"]["read"].append(SCIENCE_PAGE)
    return page


def test_a_scientific_page_must_be_consulted_but_the_lesson_goes_elsewhere(
    root, document, lesson, science_page
):
    (one,) = run(document, root=root)
    assert (one["held"], one["destination"]) == ([], PAGE)
    lesson["memory"]["read"].remove(SCIENCE_PAGE)
    (one,) = run(document, root=root)
    assert one["held"] == [f"close Memory pages were not read: {SCIENCE_PAGE}"]


def test_a_scientific_page_is_never_amended(root, document, lesson, science_page):
    quote = "Quadrature moments matter for shear."
    lesson["memory"].update(page=SCIENCE_PAGE, quote=quote)
    (one,) = run(document, root=root)
    assert "may read but not change" in one["held"][0]
    assert (one["action"], one["destination"]) == (None, None)


def test_a_scientific_page_is_never_added(root, document, lesson, science_page):
    new = "PyAutoMemory/wiki/lensing/concepts/new.md"
    lesson["memory"].update(relation="absent", page=new, quote=None)
    (one,) = run(document, root=root)
    assert "may read but not change" in one["held"][0]


@pytest.mark.parametrize(
    "relation, action", [("covered", "duplicate"), ("contradicts", "seek judgment")]
)
def test_a_scientific_page_may_cover_or_contradict_a_lesson(
    root, document, lesson, science_page, relation, action
):
    quote = "Quadrature moments matter for shear."
    lesson["memory"].update(page=SCIENCE_PAGE, quote=quote, relation=relation)
    (one,) = run(document, root=root)
    assert (one["held"], one["action"], one["destination"]) == ([], action, None)


def test_a_lesson_memory_has_no_place_for_goes_to_the_human(document, lesson):
    lesson["memory"].update(
        search="qqqzz", read=[], relation="absent", page=None, quote=None
    )
    (one,) = run(document)
    assert (one["held"], one["action"]) == ([], "seek judgment")
    assert "found no place for it in Memory" in one["reason"]
    assert "the search found no page: 'qqqzz'" in one["reason"]
    assert one["destination"] is None


def test_a_lesson_without_a_page_has_no_quote(document, lesson):
    lesson["memory"].update(relation="absent", page=None)
    with pytest.raises(ValueError, match="text from the page"):
        run(document)


# Experiment steps


def test_a_step_result_below_the_request_is_what_happened():
    text = "# Adaptation step a\nMerged.\n## Original prompt\nWanted.\n## Step result\n12 of 22."
    assert pilot.outcome_of(text) == "# Adaptation step a\nMerged.\n## Step result\n12 of 22."


def test_other_records_cannot_use_the_step_heading():
    text = "# A task\nDone.\n## Original prompt\nWanted.\n## Step result\nWanted too."
    assert pilot.outcome_of(text) == "# A task\nDone.\n"


# The independent review


def verdict(**changes):
    entry = {
        "id": "scale-moments-quadrature-order", "purpose": "software", "verdict": "keep",
        "reason": "Measured at 128.", "should_say": None,
    }
    return {"reviewer": "synthetic reviewer", "reviews": [{**entry, **changes}]}


def test_a_lesson_says_when_nobody_reviewed_it(document):
    assert run(document)[0]["reviewed"] is False


def test_a_kept_lesson_keeps_its_action(document):
    (one,) = pilot.consolidate(FIXTURES, [document], verdict())["lessons"]
    assert one["reviewed"] is True
    assert (one["held"], one["action"]) == ([], "amend")


@pytest.mark.parametrize("word, wording", [("narrow", "At 128 only."), ("reject", None)])
def test_the_checks_cannot_overrule_the_reviewer(document, word, wording):
    review = verdict(verdict=word, should_say=wording)
    (one,) = pilot.consolidate(FIXTURES, [document], review)["lessons"]
    assert one["held"] == [f"the reviewer said {word}: Measured at 128."]
    assert (one["action"], one["destination"]) == (None, None)
    assert one["should_say"] == wording


def test_the_reviewer_cannot_be_the_author(document):
    review = {**verdict(), "reviewer": "Synthetic Author "}
    second = {**load("repeat"), "author": "second author"}
    for documents in ([document], [second, document]):
        with pytest.raises(ValueError, match="cannot review their own"):
            pilot.consolidate(FIXTURES, documents, review)


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"id": "another"}, "do not match"),
        ({"verdict": "maybe"}, "verdict must be one of"),
        ({"purpose": "both"}, "purpose must be one of"),
        ({"verdict": "narrow"}, "should_say is the new wording"),
        ({"should_say": "Something else."}, "should_say is the new wording"),
        ({"reason": ""}, "text is empty"),
    ],
)
def test_malformed_reviews_are_refused(document, changes, message):
    with pytest.raises(ValueError, match=message):
        pilot.consolidate(FIXTURES, [document], verdict(**changes))


def test_every_lesson_needs_one_review(document):
    review = verdict()
    with pytest.raises(ValueError, match="do not match"):
        pilot.consolidate(FIXTURES, [document], {**review, "reviews": []})
    with pytest.raises(ValueError, match="reviewed twice"):
        pilot.consolidate(FIXTURES, [document], {**review, "reviews": review["reviews"] * 2})


# Malformed files


@pytest.mark.parametrize(
    "path, value, message",
    [
        (("claim",), " ", "claim is empty"),
        (("kind",), "maybe", "kind must be one of"),
        (("improves",), " ", "improves names a repository"),
        (("memory", "page"), None, "null when Memory has no place"),
        (("observations",), [], "no observations"),
        (("observations", 0, "outcome"), "mostly", "outcome must be one of"),
        (("observations", 0, "quotes"), [], "quotes must be a list"),
        (("observations", 0, "work"), "a pull request", "work names an issue"),
        (("observations", 0, "record"), "PyAutoMind/draft/a.md", "record must be"),
        (("observations", 0, "record"), "PyAutoMind/complete/2026/12/../a.md", "record must be"),
        (("observations", 0, "record"), "PyAutoMind/complete/archive/a.md", "record must be"),
        (("observations", 0, "record"), "PyAutoMind/complete/2026/12/./a.md", "record must be"),
        (("observations", 0, "limits", "n_quadrature"), {"min": 2, "max": 1}, "in order"),
        (("observations", 0, "limits", "n_quadrature"), {"min": None, "max": None}, "in order"),
        (("observations", 0, "limits", "n_quadrature"), {"min": True, "max": None}, "in order"),
        (("observations", 0, "limits", "n_quadrature"), 128, "must be a list"),
        (("memory", "relation"), ["related"], "relation must be one of"),
        (("memory", "page"), "PyAutoMemory/wiki/methods/seed/a.md", "page must be"),
        (("memory", "page"), "PyAutoMemory/wiki/methods/log.md", "page must be"),
    ],
)
def test_malformed_lessons_are_refused(document, lesson, path, value, message):
    place = lesson
    for step in path[:-1]:
        place = place[step]
    place[path[-1]] = value
    with pytest.raises(ValueError, match=message):
        run(document)


def test_unknown_fields_are_refused(document, lesson):
    lesson["verdict"] = "true"
    with pytest.raises(ValueError, match="verdict"):
        run(document)
