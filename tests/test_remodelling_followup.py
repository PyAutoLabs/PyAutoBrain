"""What a review leaves behind: reading order, unread leads, bugs, stale approvals
and the record of a session that no shift watched."""

import copy
import json
import subprocess
import sys

import pytest

import test_remodelling_findings as history
import test_remodelling_handoff as handing
from test_remodelling_findings import (  # noqa: F401
    ID, PAIR, commit, findings, git, own_session, pair)
from test_remodelling_shift import LIBRARY, Shift, running
import _brief
import _digest
import _orchestrator as orch
import _reviews

sys.path.insert(0, str(history.PHYSIOLOGY))
import _remodelling_bugs as bugs  # noqa: E402
import _remodelling_handoff as handoff  # noqa: E402
import _remodelling_leads as leads  # noqa: E402
import _remodelling_record as record  # noqa: E402
import process_remodelling as pr  # noqa: E402

sys.path.pop(0)
import _cloud_review as cloud  # noqa: E402

A, B = "a" * 40, "b" * 40


def lead(name, *commits):
    return {"paths": [f"{name}_a.py", f"{name}_b.py"], "evidence": ["x"],
            "events": [{"commit": sha * 40} for sha in commits]}


def report_of(*found):
    return {"base": A, "tip": B, "leads": list(found)}


# --- the reading order -----------------------------------------------------------


def test_one_sweeping_commit_cannot_fill_the_top():
    swept = [lead(f"swept{n}", "1", "2", "3") for n in range(9)]
    order = [found["paths"][0] for _, found in
             leads.ranked(report_of(*swept, lead("focused", "4", "5")))]
    assert order[0] == "focused_a.py" and order[1:] == sorted(order[1:])


def test_the_list_is_the_top_then_a_repeatable_sample_then_the_rest():
    report = report_of(*(lead(f"p{n:02}", "4", "5") for n in range(40)))
    first, picked, others = leads.reading(report)
    assert [rank for rank, _, _ in first] == list(range(1, leads.FIRST + 1))
    assert len(picked) == leads.SAMPLE and len(first + picked + others) == 40
    assert leads.reading(copy.deepcopy(report)) == (first, picked, others)
    only = [found["paths"] for _, _, found in others[:2]]
    assert [item[2]["paths"] for item in leads.reading(report, only)[0]] == only
    text = leads.describe(report, [*only, ["gone.py", "too.py"]])
    assert "Not a lead in this report, so it cannot be assessed: gone.py and too.py" in text


# --- a Mind beside a library, both with history ------------------------------------


class Follow(handing.Case):
    """An approved finding, and reviews recorded in the Mind's own ledgers."""

    def save(self):
        """Commit the findings this case holds, and move both `origin/main`s."""
        commit(self.mind, {findings.FINDINGS_JSONL: self.library.text})
        self.main()

    def edit(self, n):
        self.library.edits.append(commit(self.library.repo, pair(n)))
        self.main()
        return self.library.edits[-1]

    def check(self, change=None, focus="", tip=None):
        given = history.review(self.library.repo, self.library.base,
                               tip or self.library.edits[-1], self.library.edits[:2])
        if change:
            change(given[1])
        return record.check(self.mind, self.library.repo, LIBRARY, *given, focus=focus)

    def keep(self, made):
        record.write(self.mind, made)
        commit(self.mind, {})
        self.main()

    def lines(self):
        return pr.offers(self.mind, LIBRARY)


@pytest.fixture
def follow(tmp_path, monkeypatch):
    return Follow(tmp_path, monkeypatch)


def nothing_read(assessment):
    assessment["findings"].clear()


def test_witness_unread_leads_are_offered_before_new_commits_until_read(follow):
    base, tip = follow.library.base, follow.library.edits[-1]
    made = follow.check(nothing_read)
    (op,) = made["ops"]
    assert op["path"] == leads.UNREAD_JSONL and op["row"]["pairs"] == [PAIR]
    follow.keep(made)
    # The digest is what says the range is done.
    commit(follow.mind, {"batches/2026-12-26-am.md":
                         f"- {LIBRARY} {base[:12]}..{tip[:12]} — completed: none\n"})
    new = follow.edit(3)
    lines, notes = follow.lines()
    assert notes == []
    unread, fresh = [name for name, _ in lines]
    assert unread == f"{LIBRARY} {base[:12]}..{tip[:12]} unread"
    assert fresh == f"{LIBRARY} {tip[:12]}..{new[:12]}"
    # The range was reviewed already, and may still be named for what was left.
    why, scope = pr.scope_reason(follow.mind, pr.parse_scope(unread))
    assert (why, scope["focus"]) == ("", "unread")
    assert pr.scope_reason(follow.mind, pr.parse_scope(unread.removesuffix(" unread")))[0] \
        == "already reviewed to that tip"

    follow.keep(follow.check(focus="unread", tip=tip))
    assert leads.load(follow.mind)[f"{LIBRARY} {base}..{tip}"]["pairs"] == []
    assert [name for name, _ in follow.lines()[0]] == [fresh]
    assert pr.scope_reason(follow.mind, pr.parse_scope(unread))[0] \
        == "no unread leads are saved for that range"


def test_a_pair_reviewed_later_is_no_longer_unread(follow):
    follow.keep(follow.check(nothing_read))
    (row,) = leads.load(follow.mind).values()
    tip = follow.edit(3)
    assert leads.left(row, {}, follow.library.repo) == [PAIR]
    made = follow.check()
    rows = {op["row"]["id"]: op["row"] for op in made["ops"]
            if op["path"] == findings.FINDINGS_JSONL}
    assert rows[ID]["reviews"][0]["tip"] == tip
    assert leads.left(row, rows, follow.library.repo) == []
    # A review of older code says nothing about the pair as it is now.
    rows[ID]["reviews"][0]["tip"] = follow.library.edits[0]
    assert leads.left(row, rows, follow.library.repo) == [PAIR]


# --- approvals whose files changed ---------------------------------------------------


def test_witness_a_changed_approval_is_offered_then_waits_for_a_ruling(follow):
    follow.save()
    old = follow.library.edits[-1]
    assert not any("recheck" in name for name, _ in follow.lines()[0])
    tip = follow.edit(3)
    (name, covers), *others = follow.lines()[0]
    assert name == f"{LIBRARY} {follow.library.base[:12]}..{tip[:12]} recheck"
    assert "chain_a.py and chain_b.py" in covers
    assert others[0][0] == f"{LIBRARY} {old[:12]}..{tip[:12]}"
    assert pr.scope_reason(follow.mind, pr.parse_scope(name))[0] == ""

    made = follow.check(focus="recheck")
    follow.keep(made)
    assert [op["path"] for op in made["ops"]] == [findings.FINDINGS_JSONL]
    row = findings.load(follow.mind)[ID]
    assert row["reviews"][-1]["focus"] == "recheck" and findings.state(row) == "approved"
    # It read one pair, so the commits up to its tip are still to be reviewed.
    lines, notes = follow.lines()
    assert [n for n, _ in lines] == [f"{LIBRARY} {old[:12]}..{tip[:12]}"]
    assert notes == [f"reviewed again since you approved it, so rule on it again: {ID}"]
    assert pr.scope_reason(follow.mind, pr.parse_scope(name))[0] \
        == "no approved finding has changed files at that tip"


def test_an_approval_that_needs_no_review_is_left_alone(follow):
    path = follow.file()
    follow.save()
    follow.edit(3)
    assert len(handoff.approvals(follow.mind, LIBRARY, follow.library.repo)["stale"]) == 1
    # Its own work changes its files.
    follow.move(path, "active/simplify.md")
    follow.main()
    empty = {"stale": [], "rule": [], "stuck": {}}
    assert handoff.approvals(follow.mind, LIBRARY, follow.library.repo) == empty


def test_a_changed_approval_follows_a_move_and_names_a_deleted_file(follow):
    follow.save()
    repo = follow.library.repo
    (repo / "moved.py").write_text((repo / PAIR[1]).read_text())
    (repo / PAIR[1]).unlink()
    commit(repo, {})
    follow.main()
    (one,) = handoff.approvals(follow.mind, LIBRARY, repo)["stale"]
    assert one["paths"] == [PAIR[0], "moved.py"]
    (repo / "moved.py").unlink()
    commit(repo, {})
    follow.main()
    found = handoff.approvals(follow.mind, LIBRARY, repo)
    assert found["stale"] == [] and "moved.py is gone" in found["stuck"][ID]


# --- bugs ------------------------------------------------------------------------


def noticed(symptom="Drops the last draw.", evidence="read", file="main.py"):
    return {"file": file, "symptom": symptom, "evidence": evidence}


def with_bugs(*found):
    return lambda assessment: assessment.update(bugs=list(found))


def test_witness_a_bug_is_listed_until_it_is_filed_or_dropped(follow, capsys):
    made = follow.check(with_bugs(noticed(), noticed("Reads x twice.", "reproduced"),
                                  noticed(file="gone.py")))
    assert made["lost_bugs"] == {"gone.py": "that file is not in the reviewed tip"}
    assert len(made["bugs"]) == 2 and made["open_bugs"] == []
    follow.keep(made)
    first, second = bugs.load(follow.mind)
    # A later review of the library is told of both, and adds neither twice.
    again = follow.check(with_bugs(noticed()))
    assert bugs.BUGS_JSONL not in [op["path"] for op in again["ops"]]
    assert [row["id"] for row in again["open_bugs"]] == [second]

    command = ["--mind", str(follow.mind)]
    prompt = "draft/bug/library_a/drops_a_draw.md"
    with pytest.raises(SystemExit):
        bugs.main([*command, "filed", first, prompt, "--write"])
    assert "is not in this Mind" in capsys.readouterr().err
    commit(follow.mind, {prompt: "# Drops a draw\n"})
    assert bugs.main([*command, "filed", first, prompt, "--write"]) == 0
    assert bugs.main([*command, "dropped", second, "--reason", "It is meant to.", "--write"]) == 0
    assert not any(map(bugs.is_open, bugs.load(follow.mind).values()))
    follow.keep({"ops": []})
    assert follow.check(with_bugs(noticed()))["open_bugs"] == []


def test_running_a_bug_later_strengthens_the_same_entry(follow):
    follow.keep(follow.check(with_bugs(noticed())))
    follow.keep(follow.check(with_bugs(noticed(evidence="reproduced"))))
    (row,) = bugs.load(follow.mind).values()
    assert row["evidence"] == "reproduced"


def test_a_shift_cannot_close_a_bug(follow, monkeypatch):
    follow.keep(follow.check(with_bugs(noticed())))
    (row,) = bugs.load(follow.mind).values()
    monkeypatch.setenv(findings.pa.SHIFT_ENVS[0], "x")
    with pytest.raises(findings.Refused, match="human's own session"):
        bugs.settle(follow.mind, row, "dropped", "no")


@pytest.mark.parametrize("bad", [
    "text", [{"file": "main.py"}], [noticed("  ")], [noticed(evidence="sure")]])
def test_a_malformed_bug_refuses_the_assessment(follow, bad):
    with pytest.raises(ValueError, match="bug"):
        follow.check(lambda assessment: assessment.update(bugs=bad))


@pytest.mark.parametrize("module, name", [(bugs, "bugs"), (leads, "unread")])
def test_an_unreadable_ledger_stops_every_write(follow, module, name):
    commit(follow.mind, {f"batches/remodelling/{name}.jsonl": '{"version": 1}\n'})
    follow.main()
    with pytest.raises(findings.Refused, match="unreadable records"):
        follow.check()


# --- in a shift ------------------------------------------------------------------


def test_the_digest_names_new_and_older_bugs(tmp_path):
    shift = running(tmp_path)
    old = {"id": bugs.bug_id(LIBRARY, "main.py", "Old one."), "version": 1, "library": LIBRARY,
           **noticed("Old one."), "reviewer": "x", "base": A, "tip": B, "outcomes": []}
    ledger = shift.mind / bugs.BUGS_JSONL
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(json.dumps(old) + "\n")
    shift.finish(change=lambda _report, assessment: assessment.update(
        bugs=[noticed("Drops <b>one</b> of /home/me/x.py.", "reproduced"),
              noticed(file="gone.py")]))
    shift.tick(3)
    lines = shift.digest()
    assert "  - bug (reproduced): main.py: Drops bone/b of (local path)" in lines
    assert "  - bug still open (read): main.py: Old one." in lines
    assert "  - bug not recorded: gone.py: that file is not in the reviewed tip" in lines
    assert "file or drop 2 bugs" in lines[-1]
    (read,) = _reviews.read_lines("\n".join(lines))
    assert read["not_recorded"] == 0
    assert sorted(op["path"].rpartition("/")[2] for op in shift.queued()
                  if "remodelling" in op.get("path", "")) == ["bugs.jsonl", "findings.jsonl"]


def test_a_follow_up_review_runs_in_a_shift_and_reads_back(tmp_path):
    shift = Shift(tmp_path)
    base, tip = shift.library.base, shift.library.edits[-1]
    row = {"id": f"{LIBRARY} {base}..{tip}", "version": 1, "library": LIBRARY, "base": base,
           "tip": tip, "reviewer": "x", "pairs": [PAIR]}
    ledger = shift.mind / leads.UNREAD_JSONL
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(json.dumps(row) + "\n")
    name = f"{shift.names[0]} unread"
    shift.brief.write_text(shift.brief.read_text().replace(shift.names[0], name))
    assert _brief.check(shift.brief, shift.mind)["ok"]
    assert shift.tick(0)["reviews"]["started"] == name
    rec = shift.counters["reviews"][name]
    prompt = orch.review_prompt(rec, shift.brief, shift.slot)
    assert "continues an earlier one" in prompt
    # The command it is given works, and lists the pair.
    shift.finish()
    command = next(part for part in prompt.split("`") if "_remodelling_leads.py" in part)
    out = subprocess.run(command.split(), capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "1. chain_a.py and chain_b.py" in out.stdout
    shift.tick(3)
    (read,) = _reviews.read_lines("\n".join(shift.digest()))
    assert (read["name"], read["status"]) == (name, "completed")
    (op,) = [op for op in shift.queued() if op.get("path") == leads.UNREAD_JSONL]
    assert op["row"]["pairs"] == []


# --- a session no shift watched ----------------------------------------------------


@pytest.fixture
def session(tmp_path):
    """A shift's Mind and library, with one review's files in a folder of their own."""
    shift = Shift(tmp_path)
    folder = tmp_path / "out"
    folder.mkdir()
    given = history.review(shift.library.repo, shift.library.base, shift.library.edits[-1],
                           shift.library.edits[:2])
    given[1]["bugs"] = [noticed()]
    for name, value in zip(("report.json", "assessment.json"), given):
        (folder / name).write_text(json.dumps(value))
    command = ["--mind", str(shift.mind), "--slot", "2026-12-26-am",
               "--started", "2026-12-26T11:54Z", "--ended", "2026-12-26T12:14Z",
               "--review", shift.names[0], str(folder)]
    return shift, folder, command


def test_witness_a_cloud_review_leaves_what_a_shift_would(session, capsys):
    import test_remodelling_activity as activity
    shift, _folder, command = session
    path = shift.mind / "batches" / "2026-12-26-am.md"
    assert cloud.main(command) == 0 and not path.exists()
    assert "2 ledger row(s) and one record to write" in capsys.readouterr().out
    assert cloud.main([*command, "--write"]) == 0
    text = path.read_text()
    assert _digest.validate(text) == [] and "completed: 1 proposed" in text
    assert "- tokens: unknown of ?" in text
    (row,) = findings.load(shift.mind).values()
    assert row["reviews"][0]["reviewer"] == "shift 2026-12-26-am"
    out = activity.published(shift.mind)
    (one,) = out["shifts"]
    assert (one["state"], one["problems"], one["tokens"]) == ("completed", [], None)
    assert one["reviews"][0]["finding_ids"] == [ID]
    assert (out["bugs_open"], out["leads_unread"]) == (1, 0)
    # The next plan knows the range is done.
    assert shift.library.edits[-1][:12] in pr.reviewed(shift.mind, LIBRARY)


@pytest.mark.parametrize("change, why", [
    ({"--slot": "today"}, "is not a slot"),
    ({"--ended": "2026-12-26T11:00Z"}, "ended before it started"),
    ({"--started": "2026-12-26T11:54"}, "no time zone"),
])
def test_a_cloud_record_with_a_fault_is_refused(session, capsys, change, why):
    _shift, _folder, command = session
    for flag, value in change.items():
        command[command.index(flag) + 1] = value
    with pytest.raises(SystemExit):
        cloud.main([*command, "--write"])
    assert why in capsys.readouterr().err


def test_a_refused_cloud_review_writes_nothing(session, capsys):
    shift, folder, command = session
    (folder / "assessment.json").write_text("{}")
    with pytest.raises(SystemExit):
        cloud.main([*command, "--write"])
    assert "its result was refused" in capsys.readouterr().err
    assert not list((shift.mind / "batches").glob("*.md"))
    assert not (shift.mind / findings.FINDINGS_JSONL).exists()


def test_a_cloud_record_never_replaces_a_shifts(session, capsys):
    shift, _folder, command = session
    path = shift.mind / "batches" / "2026-12-26-am.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text("a shift\n")
    with pytest.raises(SystemExit):
        cloud.main([*command, "--write"])
    assert "another shift's record" in capsys.readouterr().err
    assert path.read_text() == "a shift\n"


def test_the_feed_asks_for_a_ruling_on_a_finding_reviewed_again(follow):
    import test_remodelling_activity as activity
    follow.save()
    assert activity.published(follow.mind)["decisions"] == []
    follow.edit(3)
    follow.keep(follow.check(focus="recheck"))
    out = activity.published(follow.mind)
    assert [(d["id"], d["state"]) for d in out["decisions"]] == [(ID, "reviewed-again")]
    assert out["next_action"] == "Rule on 1 finding."
