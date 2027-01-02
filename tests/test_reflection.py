"""Reflection: the pack, what holds a review back, what is remembered, and the command.

The fixture is a small synthetic Memory about falling particles, with one worked review.
Its two laws for settling speed look opposed and are not: one is for smooth flow and the
other for a turbulent wake.
"""

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BRAIN / "agents" / part) for part in (
    "physiology", "conductors/batch", "faculties/sizing")]
import _brief  # noqa: E402
import _reflection_check as checker  # noqa: E402
import _reflection_ledger as ledger  # noqa: E402
import _reflection_memory as reader  # noqa: E402
import _reflection_report as report  # noqa: E402
import process_reflection as refl  # noqa: E402

FIXTURE = BRAIN / "tests/fixtures/reflection"
TOPIC = "fluids/settling-speed"
PAGE = "wiki/fluids/concepts/settling-speed.md"
HAIL = "wiki/fluids/concepts/hail-fall.md"
CORES = "wiki/fluids/concepts/mud-cores.md"
SOURCES = "wiki/fluids/sources/settling.md"


def load(name):
    return json.loads((FIXTURE / name).read_text())


@pytest.fixture(scope="module")
def memory():
    return reader.Memory(FIXTURE / "PyAutoMemory")


@pytest.fixture(scope="module")
def pack(memory):
    return reader.collect(memory, TOPIC)


@pytest.fixture
def case(memory, pack):
    """Check the worked review after a change to it."""
    def run(change=None, second=None, projects=("silt_cores",)):
        review = load("review.json")
        if change:
            change(review)
        other = load("second.json")
        if second:
            second(other)
        return checker.check(memory, pack, review, None if second is False else other, projects)
    return run


def finding(outcome, name):
    return next(f for f in outcome["findings"] if f["id"] == name)


def part(review, name):
    return next(p for p in (*review["claims"], *review["findings"]) if p["id"] == name)


# --- the pack ------------------------------------------------------------------------


def test_each_entry_is_graded_by_what_it_says_the_paper_found(pack):
    grades = {e["entry"].split(" — ")[0]: e["grade"] for e in pack["entries"]}
    assert grades == {"Example 2011": "claims", "Model 2020": "claims",
                      "Sample 1999": "title only", "Draft 2003": "unverified"}


def test_the_pack_is_bounded_says_what_it_left_out_and_never_reads_the_seed(memory):
    small = reader.collect(memory, TOPIC, {"pages": 1, "entries": 1, "mentions": 0})
    assert [p["page"] for p in small["pages"]] == [PAGE] and len(small["entries"]) == 1
    assert len(small["left_out"]["entries"]) == 3
    assert "Seedling" not in json.dumps(small) and "seed/" not in json.dumps(small)
    assert small["entries"][0]["grade"] == "claims"     # findings are kept before titles


def test_the_same_memory_gives_the_same_pack(memory, pack):
    assert reader.collect(memory, TOPIC) == pack


def test_gaps_found_by_counting_are_kept_apart_from_findings(pack, case):
    signals = " ".join(s["text"] for s in pack["signals"])
    assert "[[drag-crisis]]" in signals and "Model 2020" in signals and "Sample 1999" in signals
    text = report.markdown(case())
    assert text.index("## Understanding") < text.index("## Gaps found by counting")
    assert "Nobody has judged them" in text


@pytest.mark.parametrize("topic", [
    "fluids/nothing-here", "nowhere/settling-speed", "../secrets", "fluids/seed/imports"])
def test_a_topic_must_be_a_page_of_the_wiki(memory, topic):
    with pytest.raises(ValueError):
        reader.collect(memory, topic)


# --- a sound review ------------------------------------------------------------------


def test_the_worked_example_is_accepted_whole(case):
    outcome = case()
    assert {f["id"]: f["decision"] for f in outcome["findings"]} == {
        "f1": "recommend", "f2": "recommend", "f3": "recommend", "f4": "recommend"}
    assert not any(c["held"] for c in outcome["claims"])
    assert finding(outcome, "f1")["basis"].startswith("worked through")
    assert finding(outcome, "f2")["basis"] == "what a source entry says its paper found"
    assert finding(outcome, "f4")["basis"] == "what Memory's own records lack"


def test_nothing_is_recommended_until_someone_else_has_read_it(memory, pack):
    outcome = checker.check(memory, pack, load("review.json"))
    assert {f["decision"] for f in outcome["findings"]} == {"unreviewed"}
    with pytest.raises(ledger.Refused, match="second reading"):
        ledger.updates(memory, outcome, {}, "2030-01-01")


# --- apparent contradictions -----------------------------------------------------------


def sides(review):
    return part(review, "f3")["comparison"]["sides"]


def test_two_laws_for_different_flows_are_compatible(case):
    found = finding(case(), "f3")["comparison"]["found"]
    assert found["reading"] == "compatible" and found["separated_by"] == ["Reynolds number"]
    # The reviewer supplied the regimes, and the report says so.
    assert found["not_on_the_page"] == ["Reynolds number"]
    assert "Supplied by the reviewer, not the page: Reynolds number" in report.markdown(case())


def test_calling_them_a_genuine_contradiction_is_held(case):
    def change(review):
        part(review, "f3")["comparison"]["reading"] = "genuine"
    one = finding(case(change), "f3")
    assert one["decision"] == "held" and "make it compatible" in one["held"][0]


def test_neither_of_two_compatible_passages_is_corrected(case):
    def change(review):
        part(review, "f3")["recommendation"]["action"] = "correct"
    assert any("compatible, so neither" in why for why in finding(case(change), "f3")["held"])


@pytest.mark.parametrize("first, second, reading", [
    ({"dataset": ["beads"]}, {"dataset": ["hail"]}, "compatible"),
    ({"definition": ["mean speed"]}, {"definition": ["peak speed"]}, "compatible"),
    ({"dataset": ["beads"]}, {"dataset": ["beads"]}, "genuine"),
    ({"Re": {"min": 0, "max": 5}}, {"Re": {"min": 3, "max": 9}}, "genuine"),
    ({"dataset": ["beads"]}, {}, "undetermined"),
    ({"dataset": ["beads"]}, {"dataset": ["beads"], "Re": {"min": 3, "max": None}}, "undetermined"),
    ({}, {}, "undetermined"),
])
def test_the_conditions_decide_how_two_passages_stand(first, second, reading):
    comparison = {"sides": [{"conditions": c, "inferred": []} for c in (first, second)]}
    assert checker.read_comparison(comparison)["reading"] == reading


def test_an_unsettled_disagreement_corrects_neither_side(case):
    def change(review):
        sides(review)[1].update(conditions={}, inferred=[])
        part(review, "f3")["comparison"]["reading"] = "undetermined"
        part(review, "f3")["recommendation"]["action"] = "correct"
    assert any("not settled" in why for why in finding(case(change), "f3")["held"])


# --- evidence ------------------------------------------------------------------------


def test_missing_evidence_is_never_called_wrong(case):
    def change(review):
        part(review, "f4")["kind"] = "incorrect"
        part(review, "c4")["support"] = "opposed"
    outcome = case(change)
    assert "missing evidence is 'unsupported'" in finding(outcome, "f4")["held"][0]
    claim = next(c for c in outcome["claims"] if c["id"] == "c4")
    assert "missing evidence is 'not shown'" in claim["held"][0]


@pytest.mark.parametrize("entry, quote, why", [
    ("Sample 1999 — settling and temperature", "Settling and temperature", "title and scope"),
    ("Draft 2003 — clay", "not migrated", "not checked against the paper"),
    ("Example 2011 — glass beads in oil", "Flakes, or beads large enough to leave a wake.",
     "outside what it says the paper supports"),
    ("Example 2011 — glass beads in oil", "holds at every Reynolds number", "not in the entry"),
    ("Nobody 1900 — nothing", "nothing", "no entry"),
])
def test_an_entry_shows_only_what_it_records_its_paper_found(case, entry, quote, why):
    def change(review):
        part(review, "c4").update(support="supported", evidence=[
            {"page": SOURCES, "entry": entry, "quote": quote, "bears": "supports"}])
    claim = next(c for c in case(change)["claims"] if c["id"] == "c4")
    assert any(why in held for held in claim["held"]) and claim["evidence"] == []
    assert any("not shown" in held for held in claim["held"])


def test_what_an_entry_must_not_be_used_for_can_narrow_a_claim(case):
    def change(review):
        part(review, "c3")["evidence"].append({
            "page": SOURCES, "entry": "Example 2011 — glass beads in oil",
            "quote": "Flakes, or beads large enough to leave a wake.", "bears": "narrows"})
    assert not any(c["held"] for c in case(change)["claims"])


@pytest.mark.parametrize("kind, why", [
    ("outdated", "without newer evidence"), ("overgeneralised", "nothing that shows a narrower"),
])
def test_a_kind_that_needs_evidence_is_held_without_it(case, kind, why):
    def change(review):
        part(review, "f4")["kind"] = kind
    assert why in finding(case(change), "f4")["held"][0]


def test_a_quote_must_be_on_the_page(case):
    def change(review):
        part(review, "f1")["says"][0]["quote"] = "Doubling the radius halves the settling speed."
    one = finding(case(change), "f1")
    assert one["decision"] == "held" and "not in wiki/fluids" in one["held"][0]


@pytest.mark.parametrize("change", [
    lambda f: f.update(infers="Stranger 1987 showed this."),
    lambda f: f["recommendation"].update(proposal="Cite Stranger (1987) here."),
    lambda f: f["recommendation"].update(proposal="Cite arXiv:1234.56789 here."),
])
def test_a_paper_nobody_knows_is_held(case, change):
    one = finding(case(lambda review: change(part(review, "f1"))), "f1")
    assert one["decision"] == "held" and "no record of" in one["held"][0]


def test_a_paper_recalled_as_a_question_is_shown_as_an_unconfirmed_lead(case):
    def change(review):
        part(review, "f4")["recommendation"]["question"] = "Did Stranger 1987 measure this?"
    outcome = case(change)
    assert finding(outcome, "f4")["decision"] == "recommend"
    assert finding(outcome, "f4")["leads"] and "Unconfirmed lead" in report.markdown(outcome)


@pytest.mark.parametrize("paper, held", [
    ("Sample1999", False), ("Settling at intermediate Reynolds numbers", False),
    ("Stranger1987", True)])
def test_only_a_known_paper_is_recommended_for_reading(case, paper, held):
    def change(review):
        part(review, "f4")["recommendation"].update(action="read-paper", paper=paper)
    assert bool(finding(case(change), "f4")["held"]) == held


# --- whose question it is ---------------------------------------------------------------


@pytest.mark.parametrize("about, where", [("software", "Metacognition"), ("project", "project's")])
def test_software_and_project_claims_are_not_reviewed_here(case, about, where):
    def change(review):
        part(review, "c2")["about"] = about
    one = finding(case(change), "f1")
    assert one["decision"] == "out-of-scope" and where in one["out_of_scope"][0]


def test_a_project_named_in_the_quote_is_out_of_scope_whatever_the_author_says(case):
    def change(review):
        part(review, "f1")["says"] = [{
            "page": CORES, "quote": "The silt_cores project finds that its layers are 40 years old."}]
    assert "silt_cores" in finding(case(change), "f1")["out_of_scope"][0]


@pytest.mark.parametrize("page", [
    "wiki/fluids/seed/imports.md", "../PyAutoCortex/projects.yaml", "reading-queue.md"])
def test_nothing_outside_the_wiki_pages_is_quoted(case, page):
    def change(review):
        part(review, "f1")["says"][0]["page"] = page
    with pytest.raises(ValueError, match="only place this process reads"):
        case(change)


# --- budgets and form --------------------------------------------------------------------


@pytest.mark.parametrize("change, message", [
    (lambda r: r.update(claims=r["claims"] * 5), "budget"),
    (lambda r: r.update(findings=r["findings"] * 5), "budget"),
    (lambda r: r.update(opened=["a", "b", "c"]), "budget"),
    (lambda r: r.update(opened=["wiki/fluids/concepts/other.md"]), "does not offer"),
    (lambda r: r.update(fingerprint="0"), "collect again"),
    (lambda r: r.update(claims=[]), "Say first what Memory holds|not listed|no claims"),
    (lambda r: part(r, "f1").update(looked_for=[]), "overturn"),
    (lambda r: part(r, "f1").update(infers=""), "infer"),
    (lambda r: part(r, "f1").update(comparison={}), "comparison"),
    (lambda r: part(r, "f1").update(surprise=1), "surprise|fields"),
])
def test_a_malformed_review_is_refused_whole(case, change, message):
    with pytest.raises(ValueError, match=message):
        case(change)


def test_an_edited_pack_is_refused(memory, pack):
    edited = copy.deepcopy(pack)
    edited["entries"][0]["claims"].append("Something the paper never said.")
    with pytest.raises(ValueError, match="collect again"):
        checker.check(memory, edited, load("review.json"))


# --- the second reader --------------------------------------------------------------------


@pytest.mark.parametrize("change, message", [
    (lambda s: s.update(reviewer="Example Author"), "cannot judge their own"),
    (lambda s: s["verdicts"].pop(), "no verdict on"),
    (lambda s: part_of(s, "f1").update(reworked=None), "work it through yourself"),
    (lambda s: part_of(s, "f2").update(should_say=None), "new wording"),
    (lambda s: s["verdicts"].append(dict(s["verdicts"][0])), "judged twice"),
])
def test_a_second_reading_must_be_independent_and_whole(case, change, message):
    with pytest.raises(ValueError, match=message):
        case(second=change)


def part_of(second, name):
    return next(v for v in second["verdicts"] if v["id"] == name)


def test_the_second_reader_can_reject_or_reword(case, memory):
    outcome = case(second=lambda s: part_of(s, "f4").update(verdict="reject"))
    assert finding(outcome, "f4")["decision"] == "rejected"
    (row,) = [o["row"] for o in ledger.updates(memory, outcome, {}, "2030-01-01")[0]
              if o["row"].get("kind") == "overgeneralised"]
    assert row["reviews"][0]["proposal"].startswith("Limit the law to smooth spheres. Flakes")


# --- memory of what was found -------------------------------------------------------------


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "world"
    shutil.copytree(FIXTURE, root)
    return root


def run(root, *args, code=0):
    done = subprocess.run(
        [sys.executable, str(BRAIN / "agents/physiology/process_reflection.py"),
         "--root", str(root), *map(str, args)], capture_output=True, text=True, timeout=60)
    assert done.returncode == code, done.stderr
    return done.stdout + done.stderr


def cycle(root, folder, change=None, second=None):
    run(root, "collect", TOPIC, folder)
    review, other = load("review.json"), load("second.json")
    for one in (review, other):
        one["fingerprint"] = json.loads((folder / "pack.json").read_text())["fingerprint"]
    if change:
        change(review)
    if second:
        second(other)
    (folder / "review.json").write_text(json.dumps(review))
    (folder / "second.json").write_text(json.dumps(other))


def files(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_the_command_runs_a_cycle_and_changes_nothing_but_the_minds_ledger(world, tmp_path):
    before = files(world)
    folder = tmp_path / "cycle"
    cycle(world, folder)
    assert "recommend    f1" in run(world, "check", folder)
    assert "to write" in run(world, "record", folder)
    assert files(world) == before
    run(world, "record", folder, "--tokens", 1000, "--write")
    changed = {str(p) for p, text in files(world).items() if before.get(p) != text}
    assert changed == {f"PyAutoMind/{ledger.FINDINGS_JSONL}", f"PyAutoMind/{ledger.CYCLES_JSONL}"}
    assert run(world, "list").count("awaiting-ruling") == 4
    assert "already holds a review" in run(world, "collect", TOPIC, folder, code=2)


def rows_of(root):
    return ledger.load(root / "PyAutoMind")


def test_a_ruling_settles_a_finding_until_there_is_new_evidence(world, tmp_path):
    first = tmp_path / "one"
    cycle(world, first)
    run(world, "record", first, "--write")
    (name,) = [i for i in rows_of(world) if ":unsupported:" in i]
    run(world, "rule", name, "decline", "--words", "Not worth it.",
        "--source", "chat 2026-12-29", "--write")
    assert "declined" in run(world, "list")

    again = tmp_path / "two"
    cycle(world, again)
    earlier = json.loads((again / "pack.json").read_text())["earlier"]
    assert {e["state"] for e in earlier["findings"]} == {"awaiting-ruling", "declined"}
    assert earlier["missed_last_time"]
    out = run(world, "check", again)
    assert "you declined it on 2026-12-29, and nothing new is cited" in out
    assert out.count("already waiting for your ruling") == 3
    assert "**0 recommendations for you to rule on**" in (again / "report.md").read_text()

    # The same finding, now with a source entry behind it, goes back to the human.
    third = tmp_path / "three"

    def narrower(review):
        one = part(review, "f4")
        one["kind"], one["evidence"] = "unsupported", [{
            "page": SOURCES, "entry": "Example 2011 — glass beads in oil",
            "quote": "Flakes, or beads large enough to leave a wake.", "bears": "narrows"}]
    cycle(world, third, narrower)
    assert "you declined it" not in run(world, "check", third)
    run(world, "record", third, "--write")
    assert "reopened" in run(world, "list")


def test_a_corrected_page_closes_its_finding_and_puts_the_topic_back_in_the_plan(world, tmp_path):
    folder = tmp_path / "one"
    cycle(world, folder)
    run(world, "record", folder, "--write")
    plan = json.loads(run(world, "plan", "--json"))
    assert TOPIC in plan["rested"] and TOPIC not in [t["topic"] for t in plan["topics"]]
    page = world / "PyAutoMemory" / PAGE
    page.write_text(page.read_text().replace(
        "radius doubles the settling speed", "radius makes the settling speed four times larger"))
    assert run(world, "list").count("changed ") == 1
    plan = json.loads(run(world, "plan", "--json"))
    assert TOPIC in [t["topic"] for t in plan["topics"]]


def test_a_result_is_what_github_says_and_a_later_review_can_reopen_it(world, tmp_path):
    import datetime as dt
    import types

    cycle(world, tmp_path / "one")
    run(world, "record", str(tmp_path / "one"), "--write")
    row = next(r for r in rows_of(world).values() if r["reviews"][-1]["decision"] == "recommend")
    url = "https://github.com/acme/memory/pull/7"

    def says(merged, day=ledger.today()):
        pull = {"state": "closed", "merged": merged, "closed_at": f"{day}T12:00:00Z"}
        return lambda args: types.SimpleNamespace(returncode=0, stdout=json.dumps(pull))

    with pytest.raises(ledger.Refused, match="not accepted"):
        ledger.result_op(row, "shipped", url, says(True))
    run(world, "rule", row["id"], "accept", "--words", "Yes.", "--source",
        f"chat {ledger.today()}", "--write")
    row = rows_of(world)[row["id"]]
    for result, merged, why in (("shipped", False, "merged"), ("abandoned", True, "unmerged"),
                                ("reversed", True, "only shipped work")):
        with pytest.raises(ledger.Refused, match=why):
            ledger.result_op(row, result, url, says(merged))
    with pytest.raises(ledger.Refused, match="before the ruling"):
        ledger.result_op(row, "shipped", url, says(True, "2025-01-01"))
    ledger.write(world / "PyAutoMind", [ledger.result_op(row, "shipped", url, says(True))])
    done = rows_of(world)[row["id"]]
    assert done["results"][0]["day"] == ledger.today() and ledger.state(done) == "shipped"
    other = url.replace("/7", "/8")
    with pytest.raises(ledger.Refused, match="not abandoned"):
        ledger.result_op(done, "abandoned", other, says(False))
    with pytest.raises(ledger.Refused, match="shipped it"):
        ledger.result_op(done, "reversed", url, says(True))
    assert ledger.result_op(done, "reversed", other, says(True))
    eve = (dt.date.fromisoformat(ledger.today()) - dt.timedelta(days=1)).isoformat()
    assert ledger.result_op(row, "shipped", url, says(True, eve))   # BST and UTC
    with pytest.raises(ledger.Refused, match="before the work shipped"):
        ledger.result_op(done, "reversed", other, says(True, eve))
    assert ledger.result_op(done, "shipped", url, says(True)) is None
    # A review made since still finds the page wrong. One made before the merge does not count.
    for day, state in (("2099-01-09", "reopened"), ("2026-12-30", "shipped")):
        later = {**done["reviews"][-1], "cycle": "later", "day": day}
        again = {**done, "reviews": [*done["reviews"], later]}
        assert ledger.validate(again) == [] and ledger.state(again) == state
    # The human's next word is never hidden by what became of the last one.
    for ruling, state in (("accept", "accepted"), ("decline", "declined")):
        new = {**done["rulings"][-1], "ruling": ruling, "words": "Something else."}
        since = {**done, "rulings": [*done["rulings"], new]}
        assert ledger.state(since) == state
        with pytest.raises(ledger.Refused):   # what shipped was the acceptance before it
            ledger.result_op(since, "reversed", other, says(True))
    assert ledger._more(done, done["reviews"][0])["results"] == []
    assert ledger.state({**done, "rulings": []})   # an odd row is read, never a crash
    del done["results"]   # a row from before results were kept
    assert ledger.validate(done) == [] and ledger.state(done) == "accepted"


def test_a_topic_just_corrected_waits_behind_the_others():
    """On 2027-01-01 the top two suggestions were the two topics corrected the day before."""
    last = {"a/x": {"day": "2026-12-30", "findings": {"f": "recommend"}},
            "a/y": {"day": "2026-12-30", "findings": {"g": "recommend"}}}
    rule = lambda what: {"rulings": [{"ruling": what, "day": "2026-12-31"}]}  # noqa: E731
    rows = {"f": rule("accept"), "g": rule("decline")}
    assert refl.corrected(rows, last, "2027-01-01") == {"a/x"}
    assert refl.corrected(rows, last, "2027-05-01") == set()


def test_a_topic_comes_back_after_a_year_and_a_full_queue_stops_new_reviews(world, tmp_path):
    folder = tmp_path / "one"
    cycle(world, folder)
    run(world, "record", folder, "--write")
    memory = reader.Memory(world / "PyAutoMemory")
    last = refl.last_cycles(ledger.load_cycles(world / "PyAutoMind"))
    day = last[TOPIC]["day"]
    assert "has changed since" in refl.topic_reason(memory, TOPIC, last, day)
    later = f"{int(day[:4]) + 2}{day[4:]}".replace("-02-29", "-03-01")
    assert refl.topic_reason(memory, TOPIC, last, later) == ""
    rows = rows_of(world)
    assert refl.backlog_reason(rows, memory) == ""
    one = next(iter(rows.values()))
    many = {str(n): one for n in range(refl.BACKLOG)}
    assert "rule on some first" in refl.backlog_reason(many, memory)


def test_a_damaged_ledger_stops_the_command(world, tmp_path):
    folder = tmp_path / "one"
    cycle(world, folder)
    run(world, "record", folder, "--write")
    path = world / "PyAutoMind" / ledger.FINDINGS_JSONL
    path.write_text(path.read_text() + "{broken\n")
    run(world, "list", code=2)
    run(world, "record", folder, "--write", code=2)


# --- the process -----------------------------------------------------------------------


def brief(block):
    return _brief.parse(
        "# Batch\n- brief:\n  - processes:\n    - reflection:\n      - share: 100\n" + block)["brief"]


@pytest.mark.parametrize("block, message", [
    ("      - topics:\n        - fluids/settling-speed\n", ""),
    ("", "missing or empty"),
    ("      - topics:\n        - everything\n", "is not a topic"),
    ("      - topics:\n        - fluids/a\n        - fluids/a\n", "named twice"),
    ("      - topics:\n        - fluids/a\n      - tasks:\n        - x\n", "not Mind tasks"),
    ("      - topics:\n        - fluids/a\n      - reviews:\n        - x\n",
     "only a Remodelling block names reviews"),
])
def test_a_brief_names_its_topics_and_nothing_else(block, message):
    errors = " ".join(_brief.processes_errors(brief(block)))
    assert message in errors if message else not errors


def test_the_process_can_never_merge():
    entry = refl.PROCESS.entry()
    assert entry["executor"] == "review" and not entry["merge_tiers"]


def test_the_briefs_are_filled_in_and_name_no_expected_finding(tmp_path):
    for role in ("author", "reviewer"):
        text = refl.brief_for(role, tmp_path, TOPIC)
        assert "$" not in text and TOPIC in text
    assert "## Second reader" not in refl.brief_for("author", tmp_path, TOPIC)


def test_the_worked_example_stays_current(memory, pack):
    """The briefs point at these files, so they must stay current."""
    assert load("review.json")["fingerprint"] == pack["fingerprint"] \
        == load("second.json")["fingerprint"]
