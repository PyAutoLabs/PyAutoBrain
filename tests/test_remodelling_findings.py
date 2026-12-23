"""Replay findings and rulings over small offline histories."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

PHYSIOLOGY = Path(__file__).resolve().parents[1] / "agents" / "physiology"
sys.path.insert(0, str(PHYSIOLOGY))
import _remodelling_findings as findings
from _remodelling_discovery import discover

sys.path.pop(0)

PAIR = ["chain_a.py", "chain_b.py"]
ID = "PyAutoFit:chain_a.py|chain_b.py"
CHAT = "chat 2026-12-23"
UNHASHABLE = json.dumps({**dict.fromkeys(findings.RULING, ""), "ruling": []})
# Enough shared lines for Git to recognise a move with a small edit.
FILLER = "".join(f"LIMIT_{i} = {i}\n" for i in range(30))


@pytest.fixture(autouse=True)
def own_session(monkeypatch):
    for name in findings.pa.SHIFT_ENVS:
        monkeypatch.delenv(name, raising=False)


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def commit(repo, files):
    for path, code in files.items():
        file = repo / path
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text(code)
    git(repo, "add", "-A")
    identity = ("-c", "user.name=Replay", "-c", "user.email=test@example.org")
    git(repo, *identity, "commit", "-qm", "edit")
    return git(repo, "rev-parse", "HEAD")


def pair(n, names=PAIR):
    code = f"{FILLER}def convert(chain):\n    return chain.get('draws', {n})\n"
    return dict.fromkeys(names, code)


def review(repo, base, tip, costs, paths=PAIR, decision="propose", kind="correction"):
    """A discovery report and an assessment of one pair, as a reviewer gives them."""
    report = json.loads(json.dumps(discover(repo, base, tip)))
    cost = {"kind": kind, "symbols": ["convert"] * 2, "note": "Same fix twice."}
    finding = {
        "paths": paths,
        "decision": decision,
        "reason": "Both copies needed the same correction.",
        "smallest_change": "Share the conversion.",
        "prediction": "The next conversion fix edits one file.",
        "keep_current": "Two short functions are easy to read.",
        "behaviour": "unchanged",
        "confidence": "medium",
        "impact": "medium",
        "risk": "low",
        "costs": [{"commit": sha, **cost} for sha in costs],
        "callers": [{"path": "main.py", "symbol": "use", "calls": "convert"}],
        "differences": [],
        "checks": ["Compare both outputs with the baseline."],
        "investigate": [],
    }
    return report, {"reviewer": "replay", "findings": [finding]}


class History:
    """A small library and the Mind file that remembers its reviews."""

    def __init__(self, repo):
        self.repo, self.text = repo, ""
        git(repo, "init", "-q", "-b", "main")
        caller = "def use(a):\n    return convert(a)\n"
        self.base = commit(repo, {"main.py": caller, **pair(0)})
        self.edits = [commit(repo, pair(n)) for n in (1, 2)]

    @property
    def rows(self):
        rows, problems = findings.read(self.text)
        assert problems == []
        return rows

    def record(self, *given, repo=None):
        new, left_out = findings.updates(
            repo or self.repo, "PyAutoFit", *given, self.rows, "main"
        )
        self.text = findings.apply(self.text, new)
        return left_out

    def rule(self, ruling, words="Not worth it yet.", source=CHAT, **options):
        new = findings.ruling_update(self.rows[ID], ruling, words, source, **options)
        self.text = findings.apply(self.text, [new] if new else [])
        return new


@pytest.fixture
def history(tmp_path):
    return History(tmp_path)


@pytest.fixture
def recorded(history):
    first = review(history.repo, history.base, history.edits[-1], history.edits)
    assert history.record(*first) == {}
    history.first = first
    return history


def test_replaying_a_review_changes_nothing(recorded):
    before = recorded.text
    assert recorded.record(*recorded.first) == {}
    assert recorded.text == before
    assert list(recorded.rows) == [ID]
    assert findings.state(recorded.rows[ID]) == "awaiting-ruling"


def test_new_evidence_reopens_a_deferred_finding_and_keeps_its_history(recorded):
    recorded.rule("defer")
    assert findings.state(recorded.rows[ID]) == "deferred"
    recorded.record(*recorded.first)
    assert findings.state(recorded.rows[ID]) == "deferred"

    third = commit(recorded.repo, pair(3))
    recorded.record(
        *review(recorded.repo, recorded.base, third, [*recorded.edits, third])
    )
    row = recorded.rows[ID]
    assert findings.state(row) == "reopened"
    assert findings.new_evidence(row) == [third]
    assert [r["words"] for r in row["rulings"]] == ["Not worth it yet."]
    assert [r["tip"] for r in row["reviews"]] == [recorded.edits[-1], third]

    recorded.rule("decline", "Leave it.")
    row = recorded.rows[ID]
    assert findings.state(row) == "declined"
    assert [r["ruling"] for r in row["rulings"]] == ["defer", "decline"]


def test_a_second_opinion_on_known_evidence_does_not_reopen(recorded):
    recorded.rule("defer")
    report, assessment = recorded.first
    recorded.record(report, {**assessment, "reviewer": "another"})
    row = recorded.rows[ID]
    assert len(row["reviews"]) == 2
    assert findings.state(row) == "deferred"


@pytest.mark.parametrize(
    "ruling, options, kind, expected",
    [
        ("decline", {}, "coordination", "declined"),
        ("decline", {}, "correction", "reopened"),
        ("defer", {}, "coordination", "reopened"),
        ("defer", {"reopen_on": "never"}, "correction", "deferred"),
        ("approve", {}, "correction", "approved"),
    ],
)
def test_the_reconsideration_condition_decides(
    recorded, ruling, options, kind, expected
):
    recorded.rule(ruling, **options)
    third = commit(recorded.repo, pair(3))
    recorded.record(
        *review(recorded.repo, recorded.base, third, [third], kind=kind)
    )
    assert findings.state(recorded.rows[ID]) == expected


def move(history):
    (history.repo / "chain_a.py").unlink()
    moved = ["chain_b.py", "chains/first.py"]
    tip = commit(history.repo, pair(2, moved))
    return moved, tip, commit(history.repo, pair(3, moved))


def test_a_moved_file_keeps_its_finding(recorded):
    recorded.rule("defer")
    moved, _, tip = move(recorded)
    later = review(recorded.repo, recorded.base, tip, [tip], paths=moved)
    assert recorded.record(*later) == {}
    row = recorded.rows[ID]
    assert len(recorded.rows) == 1
    assert (row["paths"], row["former_paths"]) == (moved, [PAIR])
    assert findings.state(row) == "reopened"
    # Both reports replay without a duplicate, in either order.
    before = recorded.text
    assert recorded.record(*recorded.first) == recorded.record(*later) == {}
    assert recorded.text == before
    # A different review from before the move is late, not a new finding.
    report, assessment = recorded.first
    late = recorded.record(report, {**assessment, "reviewer": "late"})
    assert "stale" in late[" and ".join(PAIR)]
    assert recorded.text == before


def test_two_records_for_one_pair_are_reported_not_merged(recorded):
    moved, _, tip = move(recorded)
    other = json.loads(json.dumps(recorded.rows[ID]))
    other.update(
        id=findings.finding_id("PyAutoFit", moved), paths=moved, former_paths=[]
    )
    recorded.text = findings.apply(recorded.text, [other])
    before = recorded.text
    later = review(recorded.repo, recorded.base, tip, [tip], paths=moved)
    left_out = recorded.record(*later)
    assert "several recorded findings" in left_out[" and ".join(moved)]
    assert recorded.text == before


def test_a_new_file_with_an_old_name_is_not_the_old_finding(recorded):
    moved, _, tip = move(recorded)
    recorded.record(*review(recorded.repo, recorded.base, tip, [tip], paths=moved))
    base = commit(recorded.repo, pair(5, ["chain_a.py"]))
    edits = [commit(recorded.repo, pair(n)) for n in (6, 7)]
    before = recorded.text
    left_out = recorded.record(*review(recorded.repo, base, edits[-1], edits))
    assert "now about other files" in left_out[" and ".join(PAIR)]
    assert recorded.text == before


def test_a_review_older_than_the_last_one_is_left_out(history):
    third = commit(history.repo, pair(3))
    history.record(*review(history.repo, history.base, third, [third]))
    before = history.text
    older = review(history.repo, history.base, history.edits[-1], history.edits)
    assert "stale" in history.record(*older)[" and ".join(PAIR)]
    assert history.text == before


def test_a_review_that_cannot_be_ordered_is_left_out(recorded):
    row = json.loads(recorded.text)
    row["reviews"][-1]["tip"] = "0" * 40
    recorded.text = before = json.dumps(row) + "\n"
    names = ["other_a.py", "other_b.py"]
    base = commit(recorded.repo, pair(0, names))
    edits = [commit(recorded.repo, pair(n, names)) for n in (1, 2)]
    later = review(recorded.repo, base, edits[-1], edits, paths=names)
    assert "cannot compare" in recorded.record(*later)[" and ".join(names)]
    assert recorded.text == before


def test_only_what_is_on_main_is_recorded(recorded):
    git(recorded.repo, "checkout", "-q", "-b", "side")
    third = commit(recorded.repo, pair(3))
    side = review(recorded.repo, recorded.base, third, [third])
    with pytest.raises(findings.Refused, match="not on main"):
        recorded.record(*side)


def test_a_file_that_takes_a_moved_files_name_is_another_finding(recorded):
    recorded.rule("defer")
    moved, _, _ = move(recorded)
    other = "".join(f"def other_{i}(z):\n    return z * {i}\n" for i in range(30))

    def edit(n):
        code = f"{other}def convert(chain):\n    return chain.get('draws', {n})\n"
        return commit(recorded.repo, {**pair(n, moved), "chain_a.py": code})

    base, *edits = [edit(n) for n in (4, 5, 6)]
    left_out = recorded.record(*review(recorded.repo, base, edits[-1], edits))
    assert "now about other files" in left_out[" and ".join(PAIR)]
    assert findings.state(recorded.rows[ID]) == "deferred"
    recorded.record(*review(recorded.repo, base, edits[-1], edits, paths=moved))
    (row,) = recorded.rows.values()
    assert (row["paths"], findings.state(row)) == (moved, "reopened")


def test_a_move_then_a_rewrite_is_followed(recorded):
    moved, _, _ = move(recorded)
    for n in range(1, 5):
        lines = [f"NEW_{i} = {i * 7}" if i < n * 8 else f"LIMIT_{i} = {i}" for i in range(30)]
        lines += ["def convert(chain):", f"    return chain.get('draws', {n})", ""]
        code = "\n".join(lines)
        tip = commit(recorded.repo, dict.fromkeys(moved, code))
    assert recorded.record(
        *review(recorded.repo, recorded.base, tip, [tip], paths=moved)
    ) == {}
    assert list(recorded.rows) == [ID]


def test_a_deleted_file_adds_no_second_finding(recorded):
    (recorded.repo / "chain_a.py").unlink()
    tip = commit(recorded.repo, {"notes.txt": "gone"})
    (lead,) = discover(recorded.repo, recorded.base, tip)["leads"]
    before = recorded.text
    gone = review(recorded.repo, recorded.base, tip, [], list(lead["paths"]), "preserve")
    assert "not in the reviewed tip" in recorded.record(*gone)[" and ".join(lead["paths"])]
    assert recorded.text == before


def test_other_libraries_are_not_compared(recorded):
    before = recorded.rows[ID]
    new, left_out = findings.updates(
        recorded.repo, "PyAutoLens", *recorded.first, recorded.rows, "main"
    )
    # The same review of another library is that library's own finding.
    assert [row["id"] for row in new] == [findings.finding_id("PyAutoLens", PAIR)]
    assert left_out == {} and recorded.rows[ID] == before


def test_a_result_that_would_not_read_back_is_refused(recorded):
    with pytest.raises(findings.Refused, match="not be readable"):
        findings.apply(recorded.text, [{"id": "PyAutoFit:x|y"}])


def test_a_forged_report_is_refused(recorded):
    report, assessment = json.loads(json.dumps(recorded.first))
    report["leads"][0]["events"][0]["commit"] = "f" * 40
    assessment["findings"][0]["costs"][0]["commit"] = "f" * 40
    assessment["findings"][0]["costs"].pop()
    with pytest.raises(findings.Refused, match="does not give this report"):
        recorded.record(report, assessment)


def test_a_report_without_commits_is_refused(recorded):
    report = discover(recorded.repo, "nowhere", "nowhere")
    with pytest.raises(findings.Refused, match="no resolved base"):
        recorded.record(report, {"reviewer": "replay", "findings": []})


def test_stale_evidence_is_flagged_and_unknown_stays_unknown(recorded):
    row, repo = recorded.rows[ID], recorded.repo
    assert findings.stale(repo, row, "HEAD") is False
    commit(repo, {"unrelated.py": "x = 1\n"})
    assert findings.stale(repo, row, "HEAD") is False
    commit(repo, pair(3))
    assert findings.stale(repo, row, "HEAD") is True
    assert findings.stale(repo, row, "no-such-revision") is None
    row["reviews"][-1]["tip"] = "0" * 40
    assert findings.stale(repo, row, "HEAD") is None


def test_an_edited_claim_is_checked_against_git_again(recorded):
    report, assessment = recorded.first
    assessment["findings"][0]["costs"][0]["commit"] = recorded.base
    with pytest.raises(ValueError, match="not a joint edit"):
        recorded.record(report, assessment)


@pytest.mark.parametrize(
    "damage, message",
    [
        (lambda line: line + "{broken\n", "line 2: not JSON"),
        (lambda line: line + line, "a second row"),
        (lambda line: line.replace('"version": 1', '"version": 2'), "version 2"),
        (lambda line: line.replace('"former_paths"', '"former"'), "unknown fields"),
        (lambda line: line.replace(f'"{ID}"', '"PyAutoFit:x|y"'), "bad id"),
        (lambda line: line.replace('"propose"', '"approved"', 1), "bad reviews"),
        (lambda line: line.replace('"rulings": []', '"rulings": [{}]'), "bad rulings"),
        (
            lambda line: line.replace('"rulings": []', f'"rulings": [{UNHASHABLE}]'),
            "bad rulings",
        ),
    ],
)
def test_an_unreadable_record_stops_every_write(recorded, tmp_path, damage, message):
    mind = tmp_path / "mind"
    path = mind / findings.FINDINGS_JSONL
    path.parent.mkdir(parents=True)
    path.write_text(damage(recorded.text))
    with pytest.raises(findings.Refused, match=message):
        findings.load(mind)


@pytest.mark.parametrize(
    "ruling, words, source, options, message",
    [
        ("approve", " ", CHAT, {}, "own words"),
        ("approve", "Yes", "the human said so", {}, "comment URL"),
        ("approve", "Yes", "chat 2999-01-01", {}, "future"),
        ("approve", "Yes", CHAT, {"day": "2026-12-22"}, "not the chat's date"),
        ("maybe", "Yes", CHAT, {}, "one of"),
    ],
)
def test_a_ruling_needs_the_humans_words_and_source(
    recorded, ruling, words, source, options, message
):
    with pytest.raises(findings.Refused, match=message):
        recorded.rule(ruling, words, source, **options)


def test_a_comment_must_hold_the_ruling(recorded):
    url = "https://github.com/PyAutoLabs/PyAutoBrain/issues/946#issuecomment-1"

    def gh(argv, stdin):
        body = {"body": "Defer it.", "created_at": "2026-12-23T10:00:00Z", "html_url": url}
        return subprocess.CompletedProcess(argv, 0, json.dumps(body), "")

    with pytest.raises(findings.Refused, match="does not hold"):
        recorded.rule("defer", "Approve it.", url, gh=gh)
    with pytest.raises(findings.Refused, match="was posted on"):
        recorded.rule("defer", "Defer it.", url, gh=gh, day="1999-01-01")
    assert recorded.rule("defer", "Defer it.", url, gh=gh)
    third = commit(recorded.repo, pair(3))
    recorded.record(*review(recorded.repo, recorded.base, third, [third]))
    with pytest.raises(findings.Refused, match="already recorded"):
        recorded.rule("defer", "Defer", url, gh=gh)
    assert findings.state(recorded.rows[ID]) == "reopened"
    assert recorded.rows[ID]["rulings"][0]["day"] == "2026-12-23"


@pytest.mark.parametrize("name", findings.pa.SHIFT_ENVS)
def test_a_shift_cannot_rule(recorded, monkeypatch, name):
    monkeypatch.setenv(name, "1")
    with pytest.raises(findings.Refused, match="human's own session"):
        recorded.rule("defer")


def test_only_a_proposal_can_be_approved(history):
    history.record(
        *review(history.repo, history.base, history.edits[-1], [], decision="preserve")
    )
    assert findings.state(history.rows[ID]) == "noted"
    with pytest.raises(findings.Refused, match="does not propose"):
        history.rule("approve")


def test_repeating_a_ruling_adds_nothing(recorded):
    assert recorded.rule("defer")
    assert recorded.rule("defer") is None
    recorded.rule("approve", "Yes.")
    with pytest.raises(findings.Refused, match="already recorded"):
        recorded.rule("defer")
    assert findings.state(recorded.rows[ID]) == "approved"
    # Everything any review cited has been seen, not only the latest review.
    report, assessment = recorded.first
    assessment = json.loads(json.dumps({**assessment, "reviewer": "another"}))
    assessment["findings"][0]["costs"].pop()
    recorded.record(report, assessment)
    recorded.rule("defer", "On reflection, later.")
    assert findings.state(recorded.rows[ID]) == "deferred"


def test_the_op_is_one_the_mind_writer_accepts(recorded):
    import _mind_writer

    class Ledger:
        ENTRY_MERGED_FILES = ()
        is_ledger_path = staticmethod(lambda path: path.startswith("batches/"))

    (row,) = recorded.rows.values()
    assert _mind_writer.validate_op(findings.op(row), Ledger) == []


def test_command_line_previews_then_writes_one_file(recorded, tmp_path, capsys):
    mind = tmp_path / "mind"
    mind.mkdir()
    (mind / "repos.yaml").write_text(
        "repos:\n  PyAutoFit:\n    github: PyAutoLabs/PyAutoFit\n"
    )
    given = []
    for name, value in zip(("report", "assessment"), recorded.first):
        given.append(str(tmp_path / f"{name}.json"))
        Path(given[-1]).write_text(json.dumps(value))
    record = ["--mind", str(mind), "record", "PyAutoFit", str(recorded.repo), *given]
    path = mind / findings.FINDINGS_JSONL
    git(recorded.repo, "update-ref", "refs/remotes/origin/main", "main")
    git(recorded.repo, "remote", "add", "origin", "https://github.com/x/PyAutoLens.git")
    with pytest.raises(SystemExit):
        findings.main(record)
    assert "a clone of PyAutoLens" in capsys.readouterr().err
    git(recorded.repo, "remote", "set-url", "origin", "git@github.com:x/PyAutoFit.git")
    assert findings.main(record) == 0
    assert not path.exists()
    assert findings.main([*record, "--write"]) == 0
    assert path.read_text() == recorded.text
    rule = ["--mind", str(mind), "rule", ID, "defer", "--words", "Later.", "--source", CHAT]
    assert findings.main([*rule, "--write"]) == 0
    listing = ["--mind", str(mind), "list", "--library", "PyAutoFit"]
    capsys.readouterr()
    assert findings.main([*listing, "--repo", str(recorded.repo), "--tip", "HEAD"]) == 0
    assert capsys.readouterr().out.split() == ["deferred", ID] + (
        "files since review: unchanged".split()
    )
    record[record.index("PyAutoFit")] = "PyAutoFti"
    with pytest.raises(SystemExit):
        findings.main(record)


def test_a_second_file_with_a_moved_files_name_is_not_followed(history):
    def move_to(name, n):
        (history.repo / "chain_a.py").rename(history.repo / name)
        return commit(history.repo, {"step.txt": str(n)})

    start = history.edits[-1]
    move_to("first.py", 1)
    commit(history.repo, {"chain_a.py": "def other(z):\n    return z\n" * 9})
    end = move_to("second.py", 2)
    assert findings.renames(history.repo, start, end) == {"chain_a.py": "first.py"}
