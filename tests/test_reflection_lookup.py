"""A Reflection lookup: papers fetched by the script, answers held to their words.

No test touches the network. The two made-up papers say at which Reynolds numbers each
settling law holds, which is what the fixture's two pages leave out.
"""

import json
import re

import pytest

from test_reflection import FIXTURE, HAIL, PAGE, SOURCES, TOPIC, cycle, files, load, part, run, world  # noqa: F401
import _reflection_lookup as lookups
import _reflection_memory as reader
import _reflection_papers as papers
import _reflection_ledger as ledger
import process_reflection as refl

SMOOTH, WAKE = "arXiv:2101.00001", "arXiv:2101.00002"


def atom(*rows):
    return ("<feed xmlns='http://www.w3.org/2005/Atom'>" + "".join(
        f"<entry><id>http://arxiv.org/abs/{n}v2</id><title>{t}</title>"
        f"<published>2021-01-01</published><author><name>{a}</name></author>"
        f"<summary>{s}</summary></entry>" for n, t, a, s in rows) + "</feed>").encode()


def shelve(folder, paper, author, text, read=papers.FULL):
    papers._keep(folder, papers._name(paper) + ".json", json.dumps({
        "id": paper, "title": f"On {author}", "authors": [f"A. {author}", "B. Other"],
        "year": 2021, "abstract": "We measure settling.", "text": text, "read": read,
        "url": "https://arxiv.org/abs/" + paper.partition(":")[2]}))


@pytest.fixture
def case(world, tmp_path):  # noqa: F811
    """A reviewed cycle whose contradiction nobody could settle, with two papers fetched."""
    folder = tmp_path / "cycle"

    def unsettled(review):
        one = part(review, "f3")
        for side in one["comparison"]["sides"]:
            side.update(conditions={}, inferred=[])
        one["comparison"]["reading"] = "undetermined"
        one["recommendation"].update(action="investigate", page=None,
                                     proposal="Find where each law holds.",
                                     question="At which Reynolds numbers does each law hold?")
    cycle(world, folder, unsettled)
    run(world, "check", folder)
    run(world, "lookup", folder)
    shelve(folder, SMOOTH, "Smoothly", "The square law holds for Reynolds numbers below 0.1.")
    shelve(folder, WAKE, "Wakeman", "Above a Reynolds number of 1000 the speed grows as the square root.")
    return world, folder


def answer(finding="f3", **change):
    one = {
        "finding": finding, "answer": "answered",
        "sources": [{"paper": SMOOTH, "bears": "narrows",
                     "quote": "The square law holds for Reynolds numbers below 0.1."}],
        "sides": [
            {"conditions": {"Reynolds number": {"min": None, "max": 0.1}}, "paper": SMOOTH,
             "quote": "holds for Reynolds numbers below 0.1"},
            {"conditions": {"Reynolds number": {"min": 1000, "max": None}}, "paper": WAKE,
             "quote": "Above a Reynolds number of 1000"}],
        "looked_for": ["A paper claiming both laws at one Reynolds number: none found."],
        "infers": "The laws describe different flows.", "unknown": [],
        "recommendation": {"action": "clarify", "page": PAGE,
                           "proposal": "Say that the square law holds below a Reynolds number of 0.1."}}
    return {**one, **change}


def nothing(finding="f4"):
    return answer(finding, answer="not found", sources=[], sides=None, recommendation={
        "action": "mark-uncertain", "page": PAGE, "proposal": "Mark the sentence as unverified."})


def write(folder, *answers, verdict="keep", say=None, second=True, reviewer="judge"):
    asked = json.loads((folder / "asked.json").read_text())
    base = {k: asked[k] for k in ("topic", "fingerprint")}
    (folder / "lookup.json").write_text(json.dumps(
        {**base, "reader": "looker", "answers": list(answers), "unchecked": []}))
    if second:
        (folder / "lookup_second.json").write_text(json.dumps(
            {**base, "reviewer": reviewer, "unchecked": [], "verdicts": [
                {"finding": a["finding"], "verdict": verdict, "reason": "Read around it.",
                 "should_say": say} for a in answers]}))


def result(root, folder, name="f3"):
    run(root, "check", folder)
    found = json.loads((folder / "outcome.json").read_text())["lookup"]
    return next(a for a in found["answers"] if a["finding"] == name)


# --- asking ------------------------------------------------------------------------------


def test_only_what_memory_cannot_settle_is_asked(case):
    _, folder = case
    asked = json.loads((folder / "asked.json").read_text())
    assert [f["id"] for f in asked["findings"]] == ["f3", "f4"]    # not the slip or the scope
    text = (folder / "lookup_brief.md").read_text()
    assert "$" not in text and "## " not in text


def test_a_lookup_waits_for_the_second_reading_and_can_be_pointed(world, tmp_path):  # noqa: F811
    folder = tmp_path / "one"
    cycle(world, folder)
    second = (folder / "second.json").read_text()
    (folder / "second.json").unlink()
    assert "read a second time" in run(world, "lookup", folder, code=2)
    (folder / "second.json").write_text(second)
    run(world, "lookup", folder, "--finding", "f2")
    asked = json.loads((folder / "asked.json").read_text())
    assert [f["id"] for f in asked["findings"]] == ["f2"]
    assert "no such finding" in run(world, "lookup", folder, "--finding", "f9", code=2)


def test_an_out_of_scope_finding_is_never_looked_up(world, tmp_path):  # noqa: F811
    folder = tmp_path / "one"
    cycle(world, folder, lambda r: part(r, "c4").update(about="project"))
    assert "nothing to look up" in run(world, "lookup", folder, code=2)
    assert "out of scope" in run(world, "lookup", folder, "--finding", "f4", code=2)


def test_a_cycle_goes_on_to_its_lookup_by_itself(world, tmp_path):  # noqa: F811
    folder = tmp_path / "one"
    cycle(world, folder)
    second = folder / "second.json"
    judged = second.read_text()
    second.unlink()
    run(world, "check", folder)
    assert not (folder / "asked.json").exists()
    second.write_text(judged)
    assert "lookup_brief.md" in run(world, "check", folder)
    assert [f["id"] for f in json.loads((folder / "asked.json").read_text())["findings"]] == ["f4"]
    assert "## Not looked up yet" in (folder / "report.md").read_text()
    assert "Not looked up yet: f4" in run(world, "record", folder, "--write")
    run(world, "lookup", folder, "--finding", "f2")      # a person's choice is kept
    run(world, "check", folder)
    assert [f["id"] for f in json.loads((folder / "asked.json").read_text())["findings"]] == ["f2"]


def test_what_was_looked_up_or_ruled_on_is_not_looked_up_again(case):
    root, folder = case
    write(folder, answer(), nothing())
    run(root, "record", folder, "--write")
    for name in ("lookup.json", "lookup_second.json", "asked.json"):
        (folder / name).unlink()
    run(root, "check", folder)
    outcome = json.loads((folder / "outcome.json").read_text())
    assert outcome["to_look_up"] == [] and not (folder / "asked.json").exists()
    assert "looked up on" in next(f for f in outcome["findings"] if f["id"] == "f3")["leave"]
    run(root, "lookup", folder, "--finding", "f3")       # unless a person asks


def test_a_declined_finding_is_left_alone(world, tmp_path):  # noqa: F811
    folder = tmp_path / "one"
    cycle(world, folder)
    run(world, "record", folder, "--write")
    outcome = json.loads((folder / "outcome.json").read_text())
    assert outcome["to_look_up"] == ["f4"]
    run(world, "check", folder)
    name = next(f for f in json.loads((folder / "outcome.json").read_text())["findings"]
                if f["id"] == "f4")["recorded"]
    run(world, "rule", name, "decline", "--words", "No.", "--source", "chat 2026-12-29", "--write")
    run(world, "check", folder)
    assert json.loads((folder / "outcome.json").read_text())["to_look_up"] == []


# --- answers ------------------------------------------------------------------------------


def test_papers_settle_an_apparent_contradiction(case):
    root, folder = case
    papers._keep(folder, "searches.json", json.dumps(
        [{"terms": "settling", "found": [SMOOTH, "arXiv:2101.00003"]}]))
    write(folder, answer(), nothing())
    one = result(root, folder)
    assert "not read**\n  - arXiv:2101.00003" in (folder / "report.md").read_text()
    assert one["decision"] == "recommend" and one["reading"]["reading"] == "compatible"
    assert one["reading"]["separated_by"] == ["Reynolds number"]
    text = (folder / "report.md").read_text()
    assert "Side by side: compatible" in text and "full text" in text
    assert "Not in PyAutoMemory yet. Filing it is your choice" in text


def test_conditions_that_still_do_not_separate_them_settle_nothing(case):
    root, folder = case
    one = answer()
    one["sides"][1].update(conditions={}, paper=None, quote=None)
    write(folder, one, nothing())
    assert "still do not settle" in result(root, folder)["held"][0]


@pytest.mark.parametrize("change, why", [
    (dict(sources=[{"paper": SMOOTH, "quote": "holds at every speed", "bears": "narrows"}]), "not in"),
    (dict(sources=[{"paper": "arXiv:9999.99999", "quote": "x", "bears": "narrows"}]), "not fetched"),
    (dict(infers="Stranger 1987 agrees."), "nobody fetched"),
    (dict(sources=[]), "no quotation"),
    (dict(answer="not found"), "that is 'partly'"),
    (dict(recommendation={"action": "correct", "page": PAGE, "proposal": "Delete it."}),
     "really disagree"),
])
def test_an_answer_beyond_its_papers_is_held(case, change, why):
    root, folder = case
    write(folder, answer(**change), nothing())
    one = result(root, folder)
    assert one["decision"] == "held" and any(why in held for held in one["held"])


def test_a_fetched_paper_may_be_named(case):
    root, folder = case
    write(folder, answer(infers="Wakeman 2021 gives the other range."), nothing())
    assert result(root, folder)["held"] == []


@pytest.mark.parametrize("change, message", [
    (lambda f: write(f, answer()), "no answer for"),
    (lambda f: write(f, answer(), nothing(), reviewer="Looker"), "cannot judge their own"),
    (lambda f: write(f, answer(), nothing(), verdict="narrow"), "new wording"),
    (lambda f: write(f, answer(finding="f1"), nothing()), "was not asked"),
    (lambda f: write(f, answer(), {**nothing(), "sides": answer()["sides"]}), "for a contradiction"),
])
def test_a_malformed_lookup_is_refused(case, change, message):
    root, folder = case
    change(folder)
    assert message in run(root, "check", folder, code=2)


# --- remembering ---------------------------------------------------------------------------


def test_an_answer_reaches_the_ledger_only_when_judged_and_reopens_a_declined_finding(case):
    root, folder = case
    memory = files(root / "PyAutoMemory")
    run(root, "record", folder, "--write")
    rows = ledger.load(root / "PyAutoMind")
    name = next(i for i in rows if ":contradiction:" in i)
    run(root, "rule", name, "decline", "--words", "Too vague.", "--source", "chat 2026-12-29",
        "--write")
    write(folder, answer(), nothing(), second=False)
    assert "0 rows" in run(root, "record", folder, "--write")

    write(folder, answer(), nothing(), verdict="narrow", say="Say it holds below 0.1.")
    assert "2 rows" in run(root, "record", folder, "--write")
    row = ledger.load(root / "PyAutoMind")[name]
    assert ledger.state(row) == "reopened"
    last = row["reviews"][-1]
    assert last["proposal"] == "Say it holds below 0.1." and last["cycle"].endswith("+lookup")
    assert SMOOTH in last["evidence"][0] and "full text" in last["evidence"][0]
    run(root, "record", folder, "--write")          # again changes nothing
    assert ledger.load(root / "PyAutoMind")[name] == row
    assert files(root / "PyAutoMemory") == memory


def test_a_rejected_answer_leaves_the_finding_alone(case):
    root, folder = case
    write(folder, answer(), nothing(), verdict="reject")
    run(root, "record", folder, "--write")
    rows = ledger.load(root / "PyAutoMind")
    assert all(len(row["reviews"]) == 1 for row in rows.values())
    assert "stands as it was" in (folder / "report.md").read_text()


# --- fetching --------------------------------------------------------------------------------


def test_a_paper_is_fetched_once_and_its_text_kept(tmp_path, monkeypatch):
    asked = []

    def fetch(url):
        asked.append(url)
        return atom(("2101.00001", "Beads", "A. Smoothly", "Short.")) if "api/query" in url else b"%PDF"
    monkeypatch.setattr(papers, "words_of", lambda _pdf: "Beads settle. " * 300)
    for name in ("2101.00001", "arXiv:2101.00001v3", "https://arxiv.org/pdf/2101.00001v2.pdf"):
        got = papers.obtain(tmp_path, name, fetch, lambda _s: None)
        assert got["id"] == SMOOTH and got["read"] == papers.FULL
    assert len(asked) == 2 and asked[1].endswith("/pdf/2101.00001v2")
    assert got["url"].endswith("/abs/2101.00001v2")
    assert "Beads settle." in (tmp_path / "papers/arXiv_2101.00001.txt").read_text()


def test_a_doi_gives_an_abstract_and_says_so(tmp_path):
    def fetch(url):
        if "crossref" in url:
            return json.dumps({"message": {
                "title": ["Old beads"], "issued": {"date-parts": [[1931, 1]]},
                "author": [{"given": "A.", "family": "Oldfield"}]}}).encode()
        assert "openalex" in url
        return json.dumps({"abstract_inverted_index": {"Beads": [0], "fall.": [1]}}).encode()
    got = papers.obtain(tmp_path, "https://doi.org/10.1000/Old", fetch)
    assert (got["id"], got["abstract"], got["read"]) == ("doi:10.1000/old", "Beads fall.", papers.ABSTRACT)
    assert papers.citation(got).startswith("Oldfield 1931, Old beads")
    got["authors"] = ["Bead Collaboration", ":", "A. Oldfield"]
    assert papers.citation(got).startswith("Bead Collaboration et al. 1931")


def test_budgets_and_private_names_are_kept(tmp_path):
    def fetch(_url):
        return atom(("2101.00001", "Beads", "A. Smoothly", "Short."))
    with pytest.raises(ValueError, match="our own projects"):
        papers.search(tmp_path, "silt_cores layers", ["silt_cores"], fetch=fetch)
    for _ in range(papers.BUDGET["searches"]):
        assert papers.search(tmp_path, "settling beads", [], fetch=fetch, sleep=lambda _s: None)
    with pytest.raises(ValueError, match="searches are used"):
        papers.search(tmp_path, "settling beads", [], fetch=fetch)
    for n in range(papers.BUDGET["papers"]):
        shelve(tmp_path, f"arXiv:2101.1000{n}", "Smoothly", "x")
    with pytest.raises(ValueError, match="papers are used"):
        papers.obtain(tmp_path, "2101.00009", fetch)


def test_only_public_paper_records_are_ever_asked():
    for url in ("https://example.org/paper.pdf", "file:///etc/passwd", "https://arxiv.org.evil.net/x"):
        with pytest.raises(ValueError, match="not a place"):
            papers.get(url)
    assert not re.search(r"pyauto|lens|@", papers.CLIENT, re.I)


def test_a_lookup_does_not_start_where_nothing_can_be_read(monkeypatch):
    monkeypatch.setattr(papers.shutil, "which", lambda _name: None)
    with pytest.raises(ValueError, match="pdftotext"):
        papers.ready()
    monkeypatch.setattr(papers.shutil, "which", lambda _name: "/usr/bin/pdftotext")
    monkeypatch.setattr(papers, "get", lambda *a, **k: b"<html>blocked")
    with pytest.raises(OSError, match="not an answer"):
        papers.ready()


def test_words_split_across_lines_are_joined(monkeypatch):
    class Done:
        returncode, stdout = 0, "a hierar-\nchical ﬁt, 0.7-\n0.9".encode()
    monkeypatch.setattr(papers.subprocess, "run", lambda *a, **k: Done)
    assert papers.words_of(b"") == "a hierarchical fit, 0.7-\n0.9"


def test_the_real_ids_of_a_named_paper_are_offered():
    memory = reader.Memory(FIXTURE / "PyAutoMemory")
    memory.papers["Sample1999"]["text"] = "\neprint = {astro-ph/9901001},"
    outcome = refl.checker.check(memory, reader.collect(memory, TOPIC), load("review.json"),
                                 load("second.json"))
    asked = lookups.asked(memory, outcome)
    assert {f["id"]: f["papers_we_name"] for f in asked["findings"]}["f4"] == {
        "Sample1999": "arXiv:astro-ph/9901001"}
