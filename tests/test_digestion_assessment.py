"""Digestion's gate: a recommendation stands only on complete evidence."""

import copy

import pytest

import digestion_workspace as ws
from digestion_workspace import assessment, finding, git, inspect, named

import _digestion_assessment as gate


@pytest.fixture(scope="module")
def space(tmp_path_factory):
    return ws.build(tmp_path_factory.mktemp("gate"), absent=False)


@pytest.fixture(scope="module")
def report(space):
    return inspect(space)


@pytest.fixture(scope="module")
def origin(space):
    return git(space["library"], "rev-list", "--max-parents=0", "HEAD")


def judged(space, report, *findings):
    return gate.judge(space["library"], report, assessment(*findings))["findings"]


def test_a_complete_case_for_private_code_stands(space, report, origin):
    helper, user = named(report, "::_helper"), named(report, "::tested_only")
    report = copy.deepcopy(report)
    # Its only user is deprecated already, so the user may go too.
    named(report, "::tested_only")["deprecated"] = True
    out = judged(space, report, finding(helper, origin), finding(user, origin))
    assert [one["outcome"] for one in out] == ["remove", "remove"]
    assert all(one["held"] == [] and one["origin"] == [origin] for one in out)
    assert "a PR you merge" in out[0]["route"]


def test_a_removal_falls_with_the_code_that_uses_it(space, report, origin):
    helper, user = named(report, "::_helper"), named(report, "::tested_only")
    (alone,) = judged(space, report, finding(helper, origin))
    assert "its users are staying" in alone["held"][0]
    # The user is public, so its removal is held, and the helper is held with it.
    out = judged(space, report, finding(helper, origin), finding(user, origin))
    assert {one["outcome"] for one in out} == {"investigate"}


@pytest.mark.parametrize("change, why", [
    ({"answers": {}}, "cautions not answered: other-import-name"),
    ({"origin": []}, "not traced to a commit"),
    ({"checks": []}, "no check named"),
    ({"risk": "high"}, "high risk"),
    ({"confidence": "low"}, "low confidence"),
    ({"confidence": "medium"}, "needs high confidence"),
    ({"unknowns": ["Who installs it?"]}, "open unknowns: Who installs it?"),
])
def test_an_incomplete_removal_becomes_a_question(space, report, origin, change, why):
    lead = named(report, "dependencies.Spare-Dep")
    (whole,) = judged(space, report, finding(lead, origin))
    assert whole["outcome"] == "remove"
    (one,) = judged(space, report, finding(lead, origin, **change))
    assert one["outcome"] == "investigate" and any(why in held for held in one["held"])
    assert one["judgement"]["outcome"] == "remove"  # what the reviewer said is kept


@pytest.mark.parametrize("change, why", [
    ({"gaps": ["shallow history"]}, "the evidence has gaps"),
    ({"not_searched": ["elsewhere"]}, "1 repositories were not searched"),
])
def test_missing_evidence_holds_a_removal(space, report, origin, change, why):
    lead = named(report, "dependencies.Spare-Dep")
    (one,) = judged(space, {**report, **change}, finding(lead, origin))
    assert why in one["held"][0]


def test_a_public_name_is_deprecated_first(space, report, origin):
    lead = named(report, "::nobody")
    (one,) = judged(space, report, finding(lead, origin))
    assert one["held"] == ["a public name is deprecated before it is removed"]
    (one,) = judged(space, {**report, "not_searched": ["elsewhere"]},
                    finding(lead, origin, "deprecate", confidence="medium"))
    assert one["outcome"] == "deprecate"  # it keeps working, so an unseen user is told


def test_a_copy_remodelling_has_is_left_to_it(space, report, origin):
    (copied,) = [one for one in report["leads"] if one["kind"] == "copy"]
    report = {**report, "remodelling": {copied["id"]: "library:a|b (approved)"}}
    (one,) = judged(space, report, finding(copied, origin, "simplify"))
    assert "Remodelling already has this pair" in one["held"][0]


def test_keeping_everything_is_a_result(space, report):
    lead = named(report, "::by_name")
    out = gate.judge(space["library"], report, assessment(
        finding(lead, "", "retain", origin=[], checks=[], smallest_change="", effects=[],
                answers={"named-in-string": "scripts/run.py passes it to run()."})))
    assert out["recommendations"] == 0 and out["findings"][0]["outcome"] == "retain"
    assert lead["id"] not in out["unassessed"] and out["unassessed"]


@pytest.mark.parametrize("change, message", [
    ({"subject": "library:library/core.py::invented"}, "is not a lead"),
    ({"outcome": "delete"}, "outcome must be one of"),
    ({"smallest_change": ""}, "smallest_change is empty"),
    ({"keep_case": " "}, "keep_case is empty"),
    ({"effects": [{"kind": "lines-deleted", "claim": "400"}]}, "one of"),
    ({"answers": {"looks-fine": "yes"}}, "unknown cautions"),
    ({"answers": {"public-name": ""}}, "must give text"),
    ({"origin": ["0" * 40]}, "not a commit behind the tip"),
])
def test_an_invalid_assessment_is_refused(space, report, origin, change, message):
    with pytest.raises(ValueError, match=message):
        judged(space, report, finding(named(report, "::nobody"), origin, **change))


def test_an_origin_may_be_under_an_older_file_name(tmp_path):
    space = ws.build(tmp_path, absent=False)
    text = "def shown():\n    return 1\n\n__main__ = shown()\n"
    first = ws.commit(space["library"], {"tools/old_name.sh": "#!/bin/sh\n" + text})
    ws.commit(space["library"], {"tools/old_name.sh": None, "tools/new.sh": "#!/bin/sh\n" + text})
    report = inspect(space, "tools")
    (one,) = judged(space, report, finding(named(report, "tools/new.sh"), first, "retain"))
    assert one["origin"] == [first]


def test_an_origin_must_be_about_the_subject(space, report):
    empty = git(space["library"], "rev-parse", "HEAD")  # changes nothing
    with pytest.raises(ValueError, match="does not touch nobody"):
        judged(space, report, finding(named(report, "::nobody"), empty))
    lead = named(report, "::nobody")
    with pytest.raises(ValueError, match="assessed twice"):
        judged(space, report, *[finding(lead, "", "retain", origin=[])] * 2)
