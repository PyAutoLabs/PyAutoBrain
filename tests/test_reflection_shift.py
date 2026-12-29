"""A shift that names Reflection topics: two sessions a topic, then a lookup of what they
left open, writing nothing but their own files and the Mind's ledger."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import test_physiology_allocate as pa
from test_remodelling_shift import Agents, Spawner
import _brief
import _digest
import _orchestrator as orch
import _reflection_ledger as ledger
import _reflection_papers as papers
import _reviews
from test_reflection_lookup import SMOOTH, nothing, shelve

FIXTURE = Path(__file__).parent / "fixtures/reflection"
TOPIC = "fluids/settling-speed"
LATER = TOPIC + " second reading"
MEMORY = "PyAutoMemory"
LOOK, JUDGE = TOPIC + " lookup", TOPIC + " lookup second reading"


@pytest.fixture(autouse=True)
def online(monkeypatch):
    """arXiv can be read here. No test asks it."""
    monkeypatch.setattr(papers, "ready", lambda: None)


class Shift:
    def __init__(self, tmp_path, tasks=(), topics=(TOPIC,), share=50, **limits):
        limits = {"budget": 4_000_000, "workers": 2, "sessions": 6, **limits}
        self.mind, self.brief, self.home = pa._shift(
            tmp_path, tasks or ["none"], [], shares=(100 - share, share), **limits)
        for name in (MEMORY, "PyAutoCortex"):
            shutil.copytree(FIXTURE / name, tmp_path / name)
        shutil.copy(FIXTURE / "PyAutoMind/repos.yaml", self.mind / "repos.yaml")
        (tmp_path / "PyAutoMind").symlink_to(self.mind)
        self.memory = tmp_path / MEMORY
        head, rest = self.brief.read_text().split("    - homeostasis:\n")
        tail = rest[rest.index("  - review-minutes:"):]
        if not tasks:
            head = head.replace("      - tasks:\n" + pa._lines(["none"]) + "\n", "")
        named = "".join(f"        - {topic}\n" for topic in topics)
        self.brief.write_text(
            f"{head}    - reflection:\n      - share: {share}\n      - topics:\n{named}{tail}")
        self.agents = Agents()
        self.spawner = Spawner(self.agents)
        self.spawner.spawn_review = self.spawn
        self.used = 1000

    def spawn(self, rec, slot, lease_dir):
        self.spawner.reviews.append(rec["name"])
        self.agents.states[f"review{rec['n']}"] = "working"
        return {"agent_id": f"review{rec['n']}"}

    @property
    def slot(self):
        return orch.slot_dir(self.brief, self.home)

    @property
    def counters(self):
        return orch.read_counters(self.slot)

    def tick(self, minutes):
        return orch.tick(
            self.brief, self.mind, home=self.home, now=pa._at(minutes),
            grace_s=0, spawner=self.spawner, agents=self.agents, tokens=lambda _s: self.used)

    def folder(self, n):
        return _reviews.session_dir(self.slot, n)

    def write(self, n, name, change=None, done=True):
        """What a session leaves, with the example's pack swapped for this one's."""
        value = json.loads((FIXTURE / name).read_text())
        value["fingerprint"] = json.loads(
            (self.folder(1) / "pack.json").read_text())["fingerprint"]
        if change:
            change(value)
        (self.folder(n) / name).write_text(json.dumps(value))
        if done:
            (self.folder(n) / "done.json").write_text("{}")

    def digest(self):
        brief = _brief.parse(self.brief.read_text())["brief"]
        return _digest.review_lines(brief, self.counters, "reflection")


@pytest.fixture
def queued(monkeypatch):
    out = []
    monkeypatch.setattr(orch._mind_writer, "queue_op", lambda _dir, op: out.append(op))
    return out


def test_a_topic_is_written_then_judged_by_another_session(tmp_path, queued):
    shift = Shift(tmp_path, sessions=12)
    before = {p: p.read_bytes() for p in shift.memory.rglob("*") if p.is_file()}
    assert _brief.check(shift.brief, shift.mind)["ok"], _brief.check(shift.brief, shift.mind)
    assert shift.tick(0)["reviews"]["started"] == TOPIC
    assert shift.counters["review_holds"] == {LATER: "another review was running"}

    shift.write(1, "review.json", done=False)     # still checking its own file
    shift.tick(3)
    assert shift.counters["reviews"][TOPIC]["state"] == "running"
    (shift.folder(1) / "done.json").write_text("{}")
    out = shift.tick(6)
    assert out["reviews"]["ended"][0]["end"] == "finished"
    assert out["reviews"]["started"] == LATER and shift.spawner.stopped == ["review1"]
    assert not [op for op in queued if "reflection" in op["path"]]     # nobody has judged it

    shift.write(2, "second.json")
    shift.tick(9)
    ours = [op for op in queued if "reflection" in op["path"]]
    assert [op["path"].rsplit("/", 1)[1] for op in ours] == ["findings.jsonl"] * 4 + ["cycles.jsonl"]
    review = ours[0]["row"]["reviews"][0]
    assert review["author"] != review["reviewer"] and shift.slot.name in review["reviewer"]
    lines = shift.digest()
    assert lines[0].startswith(f"- {TOPIC} — completed: 4 recommended") and "1,000 tokens" in lines[0]
    assert sum("waiting for your ruling" in line for line in lines) == 4
    assert "rule on 4 recommendations" in lines[-1]
    assert (shift.folder(2) / "report.md").is_file()
    shift.tick(12)
    assert shift.spawner.reviews == [TOPIC, LATER, LOOK] and shift.counters["sessions"] == 3
    assert {p: p.read_bytes() for p in shift.memory.rglob("*") if p.is_file()} == before


def test_development_work_goes_first(tmp_path):
    shift = Shift(tmp_path, tasks=["t1"], workers=1)
    shift.tick(0)
    assert shift.spawner.workers == ["t1"] and shift.spawner.reviews == []
    assert "waiting" in shift.counters["review_holds"][TOPIC] \
        or "in use" in shift.counters["review_holds"][TOPIC]


@pytest.mark.parametrize("name, change, why", [
    ("review.json", lambda r: r.update(claims=[]), "refused"),
    ("review.json", lambda r: r.update(fingerprint="0"), "collect again"),
    ("second.json", lambda s: s["verdicts"].pop(), "no verdict on"),
])
def test_a_result_that_does_not_check_out_records_nothing(tmp_path, queued, name, change, why):
    shift = Shift(tmp_path)
    shift.tick(0)
    shift.write(1, "review.json", change if name == "review.json" else None)
    shift.tick(3)
    if name == "second.json":
        shift.write(2, name, change)
        shift.tick(6)
    else:
        assert shift.spawner.reviews == [TOPIC]      # no review, so nothing to judge
        assert "left no review to judge" in shift.counters["review_holds"][LATER]
    assert not [op for op in queued if "reflection" in op["path"]]
    lines = shift.digest()
    assert "no result" in lines[0] and why in lines[0]
    assert "name 1 topic again" in lines[-1]


def test_a_review_nobody_judged_is_not_a_result(tmp_path, queued):
    shift = Shift(tmp_path, sessions=2, share=50)      # its share is one session
    shift.tick(0)
    shift.write(1, "review.json")
    shift.tick(3)
    assert "its share of sessions was used" in shift.counters["review_holds"][LATER]
    assert "no second reading" in shift.digest()[0]
    assert not [op for op in queued if "reflection" in op["path"]]


def test_a_memory_that_changed_in_between_is_not_judged_as_it_was(tmp_path, queued):
    shift = Shift(tmp_path)
    shift.tick(0)
    shift.write(1, "review.json")
    shift.tick(3)
    page = shift.memory / "wiki/fluids/concepts/settling-speed.md"
    page.write_text(page.read_text() + "\nMore.\n")
    shift.write(2, "second.json")
    shift.tick(6)
    assert "collect again" in shift.digest()[0]


def test_no_session_is_spent_when_the_project_map_is_missing(tmp_path):
    shift = Shift(tmp_path)
    (tmp_path / "PyAutoCortex/projects.yaml").unlink()
    shift.tick(0)
    assert shift.spawner.reviews == [] and shift.counters["sessions"] == 0
    assert "the map of science projects could not be read" in shift.digest()[0]


def test_both_sessions_are_told_their_brief_and_denied_every_write(tmp_path):
    shift = Shift(tmp_path)
    shift.tick(0)
    shift.write(1, "review.json")
    shift.tick(3)
    records = shift.counters["reviews"]
    for name, own, other in ((TOPIC, "review.json", "second.json"),
                             (LATER, "second.json", None)):
        rec = records[name]
        argv = orch.review_command(rec, shift.brief, shift.slot / "leases", shift.slot, "auto")
        deny = json.loads(argv[argv.index("--settings") + 1])["permissions"]["deny"]
        assert {"Edit", "WebFetch", "WebSearch", "Bash(git commit:*)", "Bash(gh:*)"} <= set(deny)
        assert argv[argv.index("--name") + 1] == f"reflection:{name}"
        prompt = argv[-1]
        assert f"Write:** `{shift.folder(rec['n'])}/{own}`" in prompt
        assert f"{shift.folder(rec['n'])}/done.json" in prompt and "$" not in prompt
    # The author is not shown who will judge, nor the reader's instructions.
    assert "Second reader" not in (shift.folder(1) / "session.md").read_text()


def test_two_topics_take_turns(tmp_path):
    shift = Shift(tmp_path, topics=(TOPIC, "fluids/hail-fall"))
    shift.tick(0)
    shift.write(1, "review.json")
    shift.tick(3)
    assert shift.spawner.reviews == [TOPIC, LATER]
    shift.write(2, "second.json")
    shift.tick(6)
    assert shift.spawner.reviews == [TOPIC, LATER, "fluids/hail-fall"]


def test_the_digest_must_have_one_line_for_each_topic(tmp_path):
    shift = Shift(tmp_path, tasks=["t1"])
    brief = _brief.parse(shift.brief.read_text())["brief"]
    lines = "\n".join(_digest.process_lines(brief, shift.counters))
    record = shift.brief.read_text() + "\n" + _digest.DIGEST_HEADING + "\n" + lines + "\n"
    assert _digest.review_errors(record) == []
    dropped = record.replace(f"- {TOPIC} — not run", "- gone — not run")
    assert "Reflection's section" in _digest.review_errors(dropped)[0]


def test_an_unknown_topic_is_refused_before_the_shift(tmp_path):
    shift = Shift(tmp_path, topics=("fluids/nothing-here",))
    assert any("reflection.topics: fluids/nothing-here" in e
               for e in _brief.check(shift.brief, shift.mind)["errors"])


def test_a_dry_shift_starts_no_session(tmp_path):
    shift = Shift(tmp_path)
    shift.spawner = orch.FakeSpawner(seconds=0.05)
    shift.tick(0)
    shift.tick(3)
    assert "no result" in shift.digest()[0]


# --- the lookup ------------------------------------------------------------------------


def reviewed(shift):
    shift.tick(0)
    shift.write(1, "review.json")
    shift.tick(3)
    shift.write(2, "second.json")
    shift.tick(6)


def answered(shift, minutes=9, **change):
    """What the lookup's reader leaves: one paper that bears on f4."""
    folder = shift.folder(3)
    shelve(folder, SMOOTH, "Smoothly", "Stones settle more slowly than beads.")
    asked = json.loads((folder / "asked.json").read_text())
    one = {**nothing(), "answer": "partly", "sources": [
        {"paper": SMOOTH, "quote": "Stones settle more slowly", "bears": "narrows"}], **change}
    (folder / "lookup.json").write_text(json.dumps({
        "topic": TOPIC, "fingerprint": asked["fingerprint"], "reader": "same name",
        "answers": [one], "unchecked": []}))
    (folder / "done.json").write_text("{}")
    shift.tick(minutes)


def judged(shift, verdict="keep", minutes=12):
    folder = shift.folder(4)
    asked = json.loads((folder / "asked.json").read_text())
    (folder / "lookup_second.json").write_text(json.dumps({
        "topic": TOPIC, "fingerprint": asked["fingerprint"], "reviewer": "same name",
        "verdicts": [{"finding": "f4", "verdict": verdict, "reason": "Read it.",
                      "should_say": None}], "unchecked": []}))
    (folder / "done.json").write_text("{}")
    shift.tick(minutes)


def test_what_a_review_leaves_open_is_looked_up_and_judged(tmp_path, queued):
    shift = Shift(tmp_path, sessions=12)
    reviewed(shift)
    assert [f["id"] for f in json.loads((shift.folder(3) / "asked.json").read_text())["findings"]] \
        == ["f4"]
    recorded = len(queued)
    answered(shift)
    assert len(queued) == recorded and shift.spawner.reviews[-1] == JUDGE   # nobody has judged it
    assert not (shift.folder(4) / "done.json").exists()
    assert (shift.folder(4) / "papers/arXiv_2101.00001.json").is_file()
    judged(shift)
    added = [op["row"] for op in queued[recorded:] if "findings" in op["path"]]
    looked = [r for row in added for r in row["reviews"] if r["cycle"].endswith("+lookup")]
    assert len(looked) == 1 and SMOOTH in looked[0]["evidence"][0]
    assert looked[0]["author"].endswith("lookup session") and shift.slot.name in looked[0]["reviewer"]
    lines = shift.digest()
    assert "looked up in published papers (partly)" in "\n".join(lines)
    assert "it read 1 paper that PyAutoMemory does not have" in "\n".join(lines)
    assert "rule on 4 recommendations" in lines[-1]        # answered ones are not counted twice
    assert lines[0].count("tokens") == 4
    assert "What published papers say" in (shift.folder(4) / "report.md").read_text()
    shift.tick(15)
    assert len(shift.spawner.reviews) == 4


def test_a_lookup_adds_to_a_finding_this_mind_checkout_has_not_pulled(tmp_path, queued,
                                                                     monkeypatch):
    shift = Shift(tmp_path, sessions=12)
    reviewed(shift)
    pushed = {op["row"]["id"]: op["row"] for op in queued if "findings" in op["path"]}
    monkeypatch.setattr(ledger, "load", lambda _mind, ref=None: pushed)     # origin/main alone
    recorded = len(queued)
    answered(shift)
    judged(shift)
    assert "error" not in shift.counters["reviews"][JUDGE]
    (op,) = queued[recorded:]
    old = pushed[op["row"]["id"]]
    assert op["row"]["reviews"][0]["cycle"] == old["reviews"][0]["cycle"] + "+lookup"
    text = orch._mind_writer.jsonl_upsert(json.dumps(old) + "\n", "id", op["row"], op["union"])
    assert len(json.loads(text)["reviews"]) == 2


def test_every_named_topic_is_reviewed_before_any_lookup(tmp_path, queued):
    shift = Shift(tmp_path, topics=(TOPIC, "fluids/hail-fall"), sessions=12)
    reviewed(shift)
    assert shift.spawner.reviews == [TOPIC, LATER, "fluids/hail-fall"]
    shift.tick(60)                                   # that one runs out of time
    shift.tick(63)
    assert shift.spawner.reviews[-1] == LOOK


def test_a_rejected_answer_is_not_recorded(tmp_path, queued):
    shift = Shift(tmp_path, sessions=12)
    reviewed(shift)
    answered(shift)
    judged(shift, "reject")
    assert not [op for op in queued if any(
        r["cycle"].endswith("+lookup") for r in op["row"].get("reviews", []))]
    assert "the finding stands as it was (f4)" in "\n".join(shift.digest())


def test_no_session_is_spent_when_papers_cannot_be_read(tmp_path, queued, monkeypatch):
    def offline():
        raise OSError("arXiv cannot be reached from here")
    monkeypatch.setattr(papers, "ready", offline)
    shift = Shift(tmp_path, sessions=12)
    reviewed(shift)
    assert shift.spawner.reviews == [TOPIC, LATER] and shift.counters["sessions"] == 2
    text = "\n".join(shift.digest())
    assert "completed: 4 recommended" in text       # the review itself still counts
    assert "not looked up: f4: arXiv cannot be reached" in text


def test_only_the_lookup_may_search_and_each_search_is_passed_first(tmp_path, queued):
    shift = Shift(tmp_path, sessions=12)
    reviewed(shift)
    answered(shift)
    settings = {}
    for name, rec in shift.counters["reviews"].items():
        argv = orch.review_command(rec, shift.brief, shift.slot / "leases", shift.slot, "auto")
        settings[name] = json.loads(argv[argv.index("--settings") + 1])
        deny = set(settings[name]["permissions"]["deny"])
        assert {"WebFetch", "Edit", "Bash(curl:*)", "Bash(gh:*)", "Agent"} <= deny
        assert ("WebSearch" in deny) == (name != LOOK) == ("hooks" not in settings[name])
        assert "$" not in argv[-1] and f"{shift.folder(rec['n'])}/done.json" in argv[-1]
    (hook,) = settings[LOOK]["hooks"]["PreToolUse"]
    assert hook["matcher"] == "WebSearch"
    command = hook["hooks"][0]["command"]

    def search(query, command=command):
        call = query if isinstance(query, bytes) else json.dumps(
            {"tool_name": "WebSearch", "tool_input": {"query": query}}).encode()
        return subprocess.run(command, shell=True, input=call, capture_output=True, timeout=60)
    assert search("settling speed of beads, 5 km/s/Mpc").returncode == 0
    for bad in ("silt_cores settling", "settling PyAutoThing", "beads in /home/me/x",
                "a@b.org beads", "", b"not json", b"{}"):
        done = search(bad)
        assert done.returncode == 2 and b"not sent" in done.stderr
    assert search("beads", command.replace("_reflection_guard", "_gone")).returncode == 2
    (tmp_path / "PyAutoCortex/projects.yaml").rename(tmp_path / "hidden")
    assert search("beads").returncode == 2               # cannot tell what is ours
    (tmp_path / "hidden").rename(tmp_path / "PyAutoCortex/projects.yaml")
    sent = papers.searches(shift.folder(3), "web.json")
    assert sent == ["settling speed of beads, 5 km/s/Mpc"]
    papers._keep(shift.folder(3), "web.json", json.dumps(sent * papers.BUDGET["web"]))
    assert search("beads").returncode == 2
    assert len(papers.held(shift.folder(3))) == 1        # the log is not a paper


def test_a_lookup_starts_only_with_room_for_its_judge(tmp_path, queued):
    shift = Shift(tmp_path, sessions=6, share=50)      # three sessions, two of them used
    reviewed(shift)
    assert shift.spawner.reviews == [TOPIC, LATER]
    assert "no room for the session that judges it" in "\n".join(shift.digest())
