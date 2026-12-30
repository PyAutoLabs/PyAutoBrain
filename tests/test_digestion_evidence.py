"""Digestion's evidence: what it raises as a question, and what it must leave alone."""

import json

import pytest

import digestion_workspace as ws
from digestion_workspace import commit, git, inspect, named


@pytest.fixture(scope="module")
def space(tmp_path_factory):
    return ws.build(tmp_path_factory.mktemp("evidence"))


@pytest.fixture(scope="module")
def report(space):
    return inspect(space)


@pytest.mark.parametrize("name, signal", [
    ("::nobody", "no-mention"),
    ("::exported_only", "exported-only"),
    ("::tested_only", "tests-only"),
    ("::_helper", "used-by-leads"),
    ("::by_name", "named-only"),
    ("::in_config", "named-only"),
    ("::quiet", "no-mention"),
    ("::spare_key", "no-mention"),
    ("dependencies.Spare-Dep", "no-mention"),
    ("::old_reader#note", "says-stale"),
])
def test_thin_use_is_raised_with_its_signal(report, name, signal):
    assert named(report, name)["signal"] == signal


@pytest.mark.parametrize("name", [
    "::used_by_consumer",  # only another repository calls it
    "::used_here", "::old_reader", "::save", "::run", "::used_key", "dependencies.used-dep",
    "::Pickler"])
def test_what_is_used_is_not_raised(report, name):
    assert not [one["id"] for one in report["leads"] if one["id"].endswith(name)]


@pytest.mark.parametrize("name, caution", [
    ("::nobody", "public-name"),
    ("::by_name", "named-in-string"),      # getattr(library.core, "by_name")
    ("::in_config", "named-in-config"),    # a consumer's configuration runs it
    ("::Pickler.persistent_id", "hook"),   # pickle calls it
    ("::quiet", "dynamic-module"),
    ("::spare_key", "built-key"),
    ("dependencies.Spare-Dep", "other-import-name"),
    ("::tested_only", "tested"),
    ("::old_reader#note", "still-needed"),
])
def test_ways_it_could_still_be_used_are_named(report, name, caution):
    """The usual false positives. The search cannot rule these out, so the reviewer must."""
    assert caution in named(report, name)["cautions"]


def test_a_private_helper_is_not_called_public(report):
    helper = named(report, "::_helper")
    assert "public-name" not in helper["cautions"]
    assert helper["used_by"] == [named(report, "::tested_only")["id"]]


def test_a_copy_is_one_lead_with_both_places(report):
    (copy,) = [one for one in report["leads"] if one["kind"] == "copy"]
    assert [place[1] for place in copy["places"]] == ["first", "second"]


def test_the_report_says_what_it_did_not_search(report):
    assert report["not_searched"] == ["elsewhere"]
    assert set(report["searched"]) == {"library", "consumer"}
    assert report["gaps"] == []


def test_the_same_commits_give_the_same_evidence(space, report):
    again = inspect(space, tip=report["tip"], at=report["searched"])
    assert ws.evidence.same(json.loads(json.dumps(report)), again)


def test_limits_and_unread_files_are_said(tmp_path):
    space = ws.build(tmp_path)
    commit(space["library"], {"library/broken.py": "def (:\n"})
    small = inspect(space, limits={"files": 3, "leads": 2})
    assert "over the limit of 3" in small["gaps"][0] and len(small["leads"]) == 2
    assert small["not_listed"]
    assert ["library/broken.py", "cannot be parsed"] in inspect(space)["skipped"]
    with pytest.raises(ValueError, match="no tracked file"):
        inspect(space, "nowhere")


def test_a_shallow_clone_is_a_gap(tmp_path):
    space = ws.build(tmp_path / "full")
    clone = tmp_path / "shallow" / "library"
    clone.parent.mkdir()
    git(tmp_path, "clone", "-q", "--depth", "1", space["library"].as_uri(), clone)
    (tmp_path / "shallow" / "PyAutoMind").symlink_to(space["mind"])
    found = ws.evidence.inspect(tmp_path / "shallow" / "PyAutoMind", "library", "library")
    assert "shallow history" in found["gaps"][0]


def test_new_and_open_work_are_cautions(tmp_path):
    space = ws.build(tmp_path)
    mind = space["mind"]
    manifest = (mind / "repos.yaml").read_text() + "  PyAutoMind:\n    github: example-org/PyAutoMind\n"
    commit(mind, {"repos.yaml": manifest, "draft/feature/plan.md": "Phase 2 calls `nobody`.\n"})
    commit(space["library"], {"library/fresh.py": "def fresh():\n    return 1\n"}, day="2026-06-02")
    found = inspect(space)
    assert "open-in-mind" in named(found, "::nobody")["cautions"]
    assert named(found, "::nobody")["mind"]["open"] == ["draft/feature/plan.md"]
    assert "recent" in named(found, "::fresh")["cautions"]


def test_hygiene_is_quoted_and_unread_is_null(space):
    said = ws.evidence.hygiene(space["mind"], "library")
    assert set(said) == {"branches_and_stashes", "artifacts"}
    # The workspace has no Hygiene configuration to read, or no finding: never a guess.
    assert all(found is None or found == [] for found in said.values())


def test_a_test_helper_is_used_by_tests(tmp_path):
    space = ws.build(tmp_path, absent=False)
    code = "class UsedMock:\n    pass\n\nclass SpareMock:\n    pass\n"
    ws.commit(space["library"], {
        "library/mock/shapes.py": code,
        "library/mockery.py": code.replace("Mock", "Case"),
        "test_library/test_shapes.py": "from library.mock.shapes import UsedMock\n"
                                       "from library.mockery import UsedCase\n\nUsedMock(), UsedCase()\n"})
    found = {one["name"]: one["signal"] for one in inspect(space)["leads"]}
    assert "UsedMock" not in found and found["SpareMock"] == "no-mention"
    assert found["UsedCase"] == "tests-only"  # not a helper by its place
