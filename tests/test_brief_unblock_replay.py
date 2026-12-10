"""The Witness of PyAutoBrain#852: `batch brief --check` replayed on the Mind
state of the 2026-12-10-pm dispatch (Mind 2a116b15).

That shift, like 2026-12-08-pm, led with a goal no draft could serve, carried
ten rulings open for up to two weeks, and had one claim holding 77 drafts, and
the launch check said none of it. Replayed here, the check warns that goal 1
has nothing this shift can do for it, and its Unblock before Go table lists
the claims `cluster-critical-curve-speed` (77 drafts) and
`multi-galaxy-hard-pixelized` (35), the claim `witt-wynne-b-norm-sky-pa` as a
/prm row naming both of its PRs (13), and the ten open rulings with their age
in days, sorted by drafts held, then age. Its verdict and return code are the
same with and without the two reports.

The fixture (`fixtures/brief_unblock_2a116b15/`) is a reduction of that Mind
commit: `goals.md`, the Open rulings of `questions.md`, `queue.md`'s live
entries, the claim lines of `active.md`, the `- ledger:` lines of `epics.md`,
the brief block of `batches/2026-12-10-pm.md`, and `drafts.json`, one row per
draft the replay needs ([path, title, header lines], and for a named task the
body lines that name paths, which its organ rule reads) — every draft a claim
holds, every queued, named or goal-repo draft, every open prompt of a queued
epic — from which this file writes minimal prompts. Repos the survey read
from a prompt's body are written as its `Repos:` header. Facts that name a repository or owner live in
`expected.json`, not here (the tenant firewall).
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path

import pytest

from _shift_fixtures import _batch, git, needs_git  # noqa: E402
import _unblock  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "brief_unblock_2a116b15"
SLOT = "2026-12-10-pm"
#: Just after the shift's dispatch (16:55Z): Q32, asked 2026-11-26, is 14 days old.
NOW = _dt.datetime(2026, 12, 10, 17, 0, tzinfo=_dt.timezone.utc)
RULINGS = {"Q32": 14, "Q33": 14, "Q34": 14, "Q36": 14, "Q38": 14,
           "Q42": 13, "Q43": 13, "Q44": 13, "Q45": 13, "Q50": 4}


@pytest.fixture(autouse=True)
def _offline(monkeypatch, tmp_path):
    """No real watcher home, and the fixed clock."""
    monkeypatch.setenv("PYAUTO_ORCHESTRATOR_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(_batch, "_now", lambda: NOW)


def _replay_mind(tmp_path: Path) -> Path:
    """The fixture as a Mind checkout whose `origin/main` is a local ref."""
    mind = tmp_path / "mind"
    for name in ("goals.md", "questions.md", "queue.md", "active.md", "epics.md"):
        (mind / name).parent.mkdir(parents=True, exist_ok=True)
        (mind / name).write_text((FIXTURE / name).read_text())
    (mind / "batches").mkdir()
    (mind / "batches" / f"{SLOT}.md").write_text((FIXTURE / "brief.md").read_text())
    for path, title, headers, *body in json.loads((FIXTURE / "drafts.json").read_text()):
        f = mind / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"# {title or Path(path).stem}\n\n{headers}\n\n"
                     f"{body[0] if body else 'Body.'}\n")
    git(tmp_path, "init", "-q", "-b", "main", str(mind))
    git(mind, "config", "user.name", "Test")
    git(mind, "config", "user.email", "test@example.invalid")
    git(mind, "add", "-A")
    git(mind, "commit", "-q", "-m", "Mind 2a116b15, reduced")
    git(mind, "update-ref", "refs/remotes/origin/main", "HEAD")
    return mind


def _check(mind: Path, capsys, *extra) -> tuple[int, str]:
    capsys.readouterr()
    rc = _batch.main(["brief", "--check", str(mind / "batches" / f"{SLOT}.md"),
                      "--mind", str(mind), "--no-premise", *extra])
    return rc, capsys.readouterr().out


@needs_git
def test_check_plan_holds_77_35_13_on_the_replayed_state(tmp_path):
    """The counts the shift's tick counters gave, confirmed through the
    check's own claim gate (`check_plan`'s holders)."""
    mind = _replay_mind(tmp_path)
    brief = _batch._brief.parse((mind / "batches" / f"{SLOT}.md").read_text())["brief"]
    d, held, note = _batch.check_plan(brief, mind)
    assert note == ""
    counts: dict[str, int] = {}
    for h in d["holders"].values():
        counts[h["slug"]] = counts.get(h["slug"], 0) + 1
    assert counts["cluster-critical-curve-speed"] == 77
    assert counts["multi-galaxy-hard-pixelized"] == 35
    assert counts["witt-wynne-b-norm-sky-pa"] == 13
    assert set(d["holders"]) <= set(held)


@needs_git
def test_witness_goal_one_warning_and_the_unblock_table(tmp_path, capsys):
    mind = _replay_mind(tmp_path)
    expected = json.loads((FIXTURE / "expected.json").read_text())
    rc, out = _check(mind, capsys, "--json")
    res = json.loads(out)
    # As on the day: refused by an organ rule on a named maintenance task.
    assert rc == 1 and res["ok"] is False

    # (a) goal 1 has no named task, no epics: or tags:, and no matching draft.
    [reach] = res["goal_reach"]   # goal 2 is the maintenance goal: skipped
    assert reach["n"] == 1 and reach["how"] == "words"
    assert reach["repos"] == [expected["goal_repo"]] and reach["words"] == ["dashboard"]
    assert reach["matched"] == [] and reach["startable"] == []
    [warn] = [w for w in res["warnings"] if w.startswith("brief.goals: goal 1")]
    assert "nothing this shift can do for it — no draft" in warn
    assert "no epics: or tags:" in warn

    # (b) the table, sorted by drafts held, then age.
    rows = res["unblock"]
    keys = [(r["drafts"], r["age_days"] if r["age_days"] is not None else -1)
            for r in rows]
    assert keys == sorted(keys, key=lambda k: (-k[0], -k[1]))
    by_ref = {r["ref"]: r for r in rows}
    assert by_ref["cluster-critical-curve-speed"]["drafts"] == 77
    assert by_ref["cluster-critical-curve-speed"]["kind"] == "claim"
    assert by_ref["multi-galaxy-hard-pixelized"]["drafts"] == 35
    prm = by_ref["witt-wynne-b-norm-sky-pa"]
    assert prm["kind"] == "prm" and prm["drafts"] == 13
    assert prm["prs"] == expected["prm_prs"]
    assert prm["action"] == expected["prm_action"]
    assert [r["ref"] for r in rows[:3]] == ["cluster-critical-curve-speed",
                                            "multi-galaxy-hard-pixelized",
                                            "witt-wynne-b-norm-sky-pa"]
    rulings = {r["ref"]: r["age_days"] for r in rows if r["kind"] == "ruling"}
    assert rulings == RULINGS
    assert all(r["action"] == f"/questions {r['ref']}" for r in rows
               if r["kind"] == "ruling")
    assert by_ref["cluster-usability"]["kind"] == "epic"
    assert rows[-1]["ref"] == "cluster-usability"

    # The text output prints the same table after the notes.
    rc_text, text = _check(mind, capsys)
    assert rc_text == rc
    lines = text.splitlines()
    head = next(i for i, ln in enumerate(lines) if "Unblock before Go" in ln)
    assert max(i for i, ln in enumerate(lines) if ln.startswith("  · ")) < head
    assert "| Blocker | Age | Drafts held | Queue entries held | Clears it |" in text
    assert "| ruling Q32: cluster_usability — unattended | 14d | 1 | 1 | /questions Q32 |" \
        in text


@needs_git
def test_witness_verdict_unchanged_by_the_reports(tmp_path, capsys, monkeypatch):
    mind = _replay_mind(tmp_path)
    rc, out = _check(mind, capsys, "--json")
    with_reports = json.loads(out)
    real = _batch.unblock_report
    monkeypatch.setattr(_batch, "unblock_report", lambda *a, **k: None)
    rc_off, out = _check(mind, capsys, "--json")
    without = json.loads(out)
    assert rc == rc_off
    assert with_reports["ok"] == without["ok"]
    assert with_reports["errors"] == without["errors"]
    assert "unblock" not in without and "goal_reach" not in without

    def boom(*a, **k):
        raise RuntimeError("synthetic failure")
    monkeypatch.setattr(_batch, "unblock_report", real)
    monkeypatch.setattr(_unblock, "unblock_rows", boom)
    rc_err, out = _check(mind, capsys, "--json")
    failed = json.loads(out)
    assert rc_err == rc and failed["ok"] == with_reports["ok"]
    assert failed["errors"] == with_reports["errors"]
    assert failed["unblock"] is None
    assert any("not computed (RuntimeError: synthetic failure)" in n
               for n in failed["notes"])
