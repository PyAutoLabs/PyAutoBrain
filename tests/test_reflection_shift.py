"""A shift that names Reflection topics: two sessions a topic, in order, writing nothing
but their own files and the Mind's ledger."""

import json
import shutil
from pathlib import Path

import pytest

import test_physiology_allocate as pa
from test_remodelling_shift import Agents, Spawner
import _brief
import _digest
import _orchestrator as orch
import _reviews

FIXTURE = Path(__file__).parent / "fixtures/reflection"
TOPIC = "fluids/settling-speed"
LATER = TOPIC + " second reading"
MEMORY = "PyAutoMemory"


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
    shift = Shift(tmp_path)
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
    assert shift.spawner.reviews == [TOPIC, LATER] and shift.counters["sessions"] == 2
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
