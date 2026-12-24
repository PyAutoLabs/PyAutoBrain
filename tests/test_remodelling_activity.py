"""Remodelling's digest and feed say the same as the shift and the findings."""

import datetime as _dt
import json
import re
import sys
from pathlib import Path

import pytest

import test_physiology_allocate as pa
from _shift_fixtures import NOW
from test_remodelling_shift import LIBRARY, Shift
import _brief
import _digest
import _mind_writer
import _reviews

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "board"))
import _remodelling_activity as feed  # noqa: E402

sys.path.pop(0)
SLOT = "2026-11-04-am"
LATER = NOW + _dt.timedelta(hours=5)


def land(shift, counters=None, slot=SLOT):
    """Write what the shift's Mind writer would: its record and its findings."""
    counters = counters or shift.counters
    text = shift.brief.read_text()
    brief = _brief.parse(text)["brief"]
    text += "\n" + _digest.build(brief, shift.slot, counters, mind=shift.mind,
                                 health=lambda _u: {})
    folder = shift.mind / "batches"
    (folder / "remodelling").mkdir(parents=True, exist_ok=True)
    (folder / f"{slot}.md").write_text(text)
    ledger = folder / "remodelling" / "findings.jsonl"
    rows = ledger.read_text() if ledger.exists() else ""
    for op in shift.queued():
        if op["path"].endswith("findings.jsonl"):
            row = json.loads(json.dumps(op["row"]).replace(f"shift {shift.slot.name}",
                                                           f"shift {slot}"))
            rows = _mind_writer.jsonl_upsert(rows, op["key"], row, op["union"])
    ledger.write_text(rows)
    return text


def published(mind, now=LATER):
    return feed.feed(feed.build(mind, now), "https://example.org/")


def reviewed(tmp_path, change=None, decision="propose", **options):
    """A shift whose one review finished, after any task it had."""
    shift = Shift(tmp_path, workers=1, **options)
    for minute in (0, 3, 6):
        shift.tick(minute)
        pa._wait_exit(shift.slot)
    assert shift.spawner.reviews == shift.names
    shift.finish(change=change, decision=decision)
    shift.used = 1234
    shift.tick(9)
    return shift


@pytest.mark.parametrize("tasks", [[], ["t1"]], ids=["idle Growth", "mixed"])
def test_witness_digest_and_feed_reconcile_without_borrowing_work(tmp_path, tasks):
    shift = reviewed(tmp_path, tasks=tasks)
    text = land(shift)
    assert _digest.validate(text) == []
    out = published(shift.mind)
    (one,) = out["shifts"]
    (review,) = one["reviews"]
    counted = shift.counters["reviews"][shift.names[0]]
    assert (one["state"], one["combined"], one["problems"]) == ("completed", True, [])
    assert review["findings"] == counted["findings"] == {"preserve": 0, "defer": 0, "propose": 1}
    assert review["finding_ids"] == [f"{LIBRARY}:chain_a.py|chain_b.py"]
    # The worker's tokens stay with Growth.
    assert (review["tokens"], one["tokens"]) == (1234, 1234)
    began, ended = (_dt.datetime.fromisoformat(counted[k]) for k in ("started", "ended"))
    assert review["minutes"] == round((ended - began).total_seconds() / 60) > 0
    totals = _digest.process_totals(shift.counters, _brief.parse(text)["brief"])
    assert totals["remodelling"]["tokens"] == one["tokens"]
    assert totals["growth"]["picks"] == len(tasks)
    assert [d["id"] for d in out["decisions"]] == review["finding_ids"]
    assert out["findings"] == {"awaiting-ruling": 1}
    assert out["next_action"] == "Rule on 1 finding."
    assert out["latest"] == one and out["running"] is None
    assert "t1" not in json.dumps(out)


def test_the_digest_shows_what_was_kept_what_is_blocked_and_what_to_do(tmp_path):
    shift = reviewed(tmp_path)
    counters = shift.counters
    rec = counters["reviews"][shift.names[0]]
    pairs = [f"a{n}.py and b{n}.py" for n in range(7)]
    rec.update(findings={"propose": 1, "defer": 1, "preserve": 7}, gaps=1,
               pairs={"propose": ["p.py and q.py"], "defer": ["c.py and d.py"],
                      "preserve": pairs},
               held={"c.py and d.py": ["no verified caller"]}, missing=["abc: diff unavailable"])
    lines = _digest.review_lines(_brief.parse(shift.brief.read_text())["brief"], counters)
    assert lines[1:] == [
        "  - waiting for your ruling: p.py and q.py",
        "  - deferred: c.py and d.py — proposal held: no verified caller",
        "  - left alone: " + "; ".join(pairs[:5]) + "; and 2 more",
        "  - missing evidence: abc: diff unavailable",
        "- next: rule on 1 proposal (`_remodelling_findings.py list` gives each id, "
        "`rule` records your words)"]
    rec.update(findings={"propose": 0, "defer": 0, "preserve": 0}, pairs={
        "propose": [], "defer": [], "preserve": []}, missing=[])
    lines = _digest.review_lines(_brief.parse(shift.brief.read_text())["brief"], counters)
    assert lines[1:] == ["- next: nothing for you to do"]


def test_a_proposal_the_ledger_refused_is_not_offered_for_a_ruling(tmp_path):
    shift = reviewed(tmp_path)
    counters = shift.counters
    rec = counters["reviews"][shift.names[0]]
    rec["left_out"] = {"chain_a.py and chain_b.py": "already recorded"}
    brief = _brief.parse(shift.brief.read_text())["brief"]
    lines = _digest.review_lines(brief, counters)
    assert lines[1] == "  - not recorded: chain_a.py and chain_b.py: already recorded"
    assert lines[-1] == "- next: nothing for you to do"
    assert _reviews.read_lines("\n".join(lines))[0]["not_recorded"] == 1


def test_an_empty_history_and_an_unreadable_one_differ(tmp_path):
    mind = tmp_path / "mind"
    assert feed.feed(feed.collect(mind), "")["status"] == "unread"
    (mind / "batches").mkdir(parents=True)
    out = feed.feed(feed.collect(mind, LATER), "")
    assert (out["status"], out["shifts"], out["decisions"], out["latest"]) == ("read", [], [], None)
    assert out["next_action"] == "Nothing for you to do."
    (mind / "batches" / "remodelling").mkdir()
    (mind / "batches" / "remodelling" / "findings.jsonl").write_text("{broken\n")
    out = feed.feed(feed.collect(mind, LATER), "")
    assert (out["status"], out["decisions"], out["findings"]) == ("unread", None, None)


def test_a_shift_with_no_digest_is_running_then_stale_then_unfinished(tmp_path):
    shift = Shift(tmp_path)
    folder = shift.mind / "batches"
    folder.mkdir()
    text = shift.brief.read_text().replace(
        "- review-at:", "- live: LIVE (as of 2026-11-04T09:00Z) — 1 running\n- review-at:")
    (folder / f"{SLOT}.md").write_text(text)
    for hours, state, live in ((0.5, "running", True), (2.4, "unconfirmed", True),
                               (30, "unfinished", False)):
        out = published(shift.mind, NOW + _dt.timedelta(hours=hours))
        (one,) = out["shifts"]
        assert (one["state"], bool(out["running"])) == (state, live)
        assert [r["status"] for r in one["reviews"]] == ["planned"]
        assert one["tokens"] is None and one["ended"] is None and out["latest"] is None and one["problems"] == []


def test_an_interrupted_review_reports_no_result_and_no_findings(tmp_path):
    shift = Shift(tmp_path)
    shift.tick(0)
    shift.agents.states["review1"] = "failed"
    shift.tick(3)
    text = land(shift)
    assert _digest.validate(text) == []
    (one,) = published(shift.mind)["shifts"]
    (review,) = one["reviews"]
    assert review["status"] == "no result" and review["findings"] is None
    assert "no assessment" in review["reason"] and one["problems"] == []
    assert "- next: name 1 review again" in text


def test_missing_and_repeated_lines_are_refused_and_published_as_problems(tmp_path):
    shift = reviewed(tmp_path)
    text = land(shift)
    line = next(x for x in text.splitlines() if x.startswith(f"- {shift.names[0]} — "))
    record = shift.mind / "batches" / f"{SLOT}.md"
    for broken in (text.replace(line, ""), text.replace(line, f"{line}\n{line}")):
        assert any("expected one" in e for e in _digest.validate(broken))
        record.write_text(broken)
        (one,) = published(shift.mind)["shifts"]
        assert one["reviews"][0]["status"] == "unclear"
        assert "no single line" in one["problems"][0] and len(one["problems"]) == 1
        assert one["tokens"] is None
    # A line filed under another process does not count as Remodelling's.
    moved = text.replace(line, "").replace("### Process: Growth (dev orchestrator) — share 50%",
                                           "### Process: Growth (dev orchestrator) — share 50%\n"
                                           + line)
    assert moved.count(line) == 1
    assert any("0 line(s) in Remodelling's section and 1 in all" in e
               for e in _digest.validate(moved))


def test_a_count_that_does_not_match_the_ledger_is_a_problem(tmp_path):
    shift = reviewed(tmp_path)
    text = land(shift)
    record = shift.mind / "batches" / f"{SLOT}.md"
    record.write_text(text.replace("1 proposed", "2 proposed"))
    (one,) = published(shift.mind)["shifts"]
    assert "says 2 finding(s) were recorded and the ledger holds 1" in one["problems"][0]
    record.write_text(re.sub(r"(Remodelling.*?- tokens: )1234", r"\g<1>99", text, flags=re.S))
    (one,) = published(shift.mind)["shifts"]
    assert "used 1234 tokens and its section says 99" in one["problems"][0]
    record.write_text(re.sub(r"(Remodelling.*?- merges: )0", r"\g<1>1", text, flags=re.S))
    (one,) = published(shift.mind)["shifts"]
    assert one["problems"] == ["a merge is counted for a process that never merges"]
    record.write_text(re.sub(r"— completed: .*", "— no result: finished; lost (1,234 tokens, 9 min)",
                             text))
    (one,) = published(shift.mind)["shifts"]
    assert "findings from a review with no result" in one["problems"][0]
    record.write_text(text.replace("(1,234 tokens", "(tokens unknown"))
    (one,) = published(shift.mind)["shifts"]
    assert one["tokens"] is None and one["reviews"][0]["tokens"] is None
    record.write_text(text.replace(" — completed: ", " — no result: in `/root/x`; "))
    (one,) = published(shift.mind)["shifts"]
    assert "(local path)" in one["reviews"][0]["reason"]
    # Another shift's findings are never this one's.
    (shift.mind / "batches" / "2026-11-05-am.md").write_text(text)
    (other,) = [s for s in published(shift.mind)["shifts"] if s["slot"] != SLOT]
    assert other["reviews"][0]["finding_ids"] == [] and other["problems"]


def test_one_bad_record_never_hides_the_rest(tmp_path, monkeypatch):
    shift = reviewed(tmp_path)
    land(shift)
    (shift.mind / "batches" / "2026-11-01-am.md").write_bytes(b"\xff\xfe")
    out = published(shift.mind)
    assert out["unread_records"] == ["2026-11-01-am"] and len(out["shifts"]) == 1


def test_free_text_cannot_break_the_record_or_name_local_paths(tmp_path):
    shift = Shift(tmp_path)
    shift.tick(0)
    counters = shift.counters
    name = shift.names[0]
    counters["reviews"][name].update(
        state="ended", end="finished", ended=counters["reviews"][name]["started"],
        error="failed in /root/x/y.py,\n## Digest\n<script>`a`|b file:///home/me/z C:\\me\\q")
    text = land(shift, counters)
    assert text.count("\n## Digest") == 1 and _digest.validate(text) == []
    out = json.dumps(published(shift.mind))
    for bad in ("/root", "/home", "C:", "<script", "`"):
        assert bad not in out and bad not in _digest.review_lines(
            _brief.parse(text)["brief"], counters)[0]
    assert "(local path)" in out


@pytest.mark.parametrize("text", [
    "/workspace/jane/x", "/cosma5/data/jane/x.py", "-I/home/jane/x", "//home/jane/x",
    "vscode:///home/jane/x", "/home/jane doe/x", "/ho`me/jane/x", "~/jane/x",
    "C:\\jane\\x", "@jane"])
def test_nothing_that_names_a_person_or_their_machine_is_published(text):
    out = _reviews.plain(f"no checkout at {text}, so it stopped")
    assert ("jane" not in out or out.count("@") == 0 and text == "@jane") and "doe" not in out
    assert out.startswith("no checkout at ") and out.endswith(", so it stopped")


def test_repository_paths_and_web_links_stay_readable():
    text = "a/home/b.py and src/var/c.py, NumPy/JAX, 1 / 2, https://example.org/home/x/y"
    assert _reviews.plain(text) == text


def test_a_record_the_check_would_refuse_publishes_none_of_its_names(tmp_path):
    shift = reviewed(tmp_path)
    text = land(shift).replace(shift.names[0], "/home/jane/secret <script>x</script>")
    (shift.mind / "batches" / f"{SLOT}.md").write_text(text)
    out = json.dumps(published(shift.mind))
    assert "jane" not in out and "<script" not in out and "a name `brief --check` refuses" in out


def test_a_review_that_ended_under_earlier_code_is_still_reported(tmp_path):
    shift = reviewed(tmp_path)
    counters = shift.counters
    rec = counters["reviews"][shift.names[0]]
    for key in ("pairs", "held", "missing"):
        del rec[key]
    rec["proposals"] = ["chain_a.py and chain_b.py"]
    text = land(shift, counters)
    assert _digest.validate(text) == []
    assert "  - waiting for your ruling: chain_a.py and chain_b.py" in text
    del rec["left_out"]
    assert "could not be listed: KeyError" in land(shift, counters)


def test_a_shift_that_runs_only_reviews_reconciles(tmp_path):
    shift = Shift(tmp_path)
    text = shift.brief.read_text()
    text = re.sub(r"    - growth:\n.*?(?=    - remodelling:)", "", text, flags=re.S)
    shift.brief.write_text(text.replace("- share: 50", "- share: 100"))
    assert _brief.check(shift.brief, shift.mind)["ok"]
    shift.tick(0)
    shift.finish()
    shift.tick(3)
    text = land(shift)
    assert _digest.REVIEWS_SECTION in text and _digest.validate(text) == []
    (one,) = published(shift.mind)["shifts"]
    assert not one["combined"] and one["problems"] == [] and one["tokens"] == 1000


def test_the_board_writes_the_feed_and_never_stops_for_it(tmp_path):
    shift = reviewed(tmp_path)
    land(shift)
    where = {"org": "example-org", "address": "Brain/remodelling/"}
    out = tmp_path / "out"
    assert "1 shift(s)" in feed.publish(feed.collect(shift.mind, LATER), out, **where)
    data = json.loads((out / "remodelling" / "activity.json").read_text())
    assert (data["schema_version"], data["process"]) == (1, "remodelling")
    assert data["shifts"][0]["links"]["record"].endswith(f"batches/{SLOT}.md")
    assert "unread" in feed.publish({"generated": LATER, "shifts": [{}], "unread": [],
                                     "findings": []}, out, **where)
    assert json.loads((out / "remodelling" / "activity.json").read_text())["status"] == "unread"
    assert feed.publish({"generated": LATER, "error": "X"}, out, org="o",
                        address="../../etc").startswith("no Remodelling feed")


def test_a_practice_shift_is_never_the_latest(tmp_path):
    shift = Shift(tmp_path)
    folder = shift.mind / "batches"
    folder.mkdir()
    text = shift.brief.read_text().replace("- brief:\n", "- brief:\n  - shadow: yes\n")
    (folder / f"{SLOT}.md").write_text(text + "\n## Digest\n")
    (folder / "2026-11-04-pm.md").write_text(text)
    out = published(shift.mind)
    assert [s["state"] for s in out["shifts"]] == ["practice", "practice"]
    assert out["latest"] is None and out["running"] is None
