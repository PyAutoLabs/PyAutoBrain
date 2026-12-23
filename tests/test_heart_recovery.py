"""The recovery pass (heart-recovery phase 5, PyAutoBrain#932).

Witness: the eight saved incidents, replayed through a compose with no
Homeostasis share, leave no RED reason without an owner and a next step. Then the
rules: one incident, task and question however often the same RED is seen; no
effect on the launch check; nothing lost and the brief still composed when
GitHub, Heart or the record cannot be used; no write from a preview or into the
shared Mind. Nothing here reads a real Heart, GitHub or Mind.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import _shift_fixtures as sf
from _helpers import hold_clock
from _shift_fixtures import BRAIN, _batch
import _brief  # noqa: E402
import _diagnose  # noqa: E402
import _diagnose_gather as gather  # noqa: E402
import _digest  # noqa: E402
import _green  # noqa: E402
import _incidents as inc  # noqa: E402
import _maintain_write as mwr  # noqa: E402
import _mind_writer as mw  # noqa: E402
import _questions  # noqa: E402
import _recovery as rcv  # noqa: E402
import test_batch_maintenance_brief as mb  # noqa: E402
import test_batch_process_brief as pb  # noqa: E402
import test_heart_incidents as hi  # noqa: E402
import test_physiology_adaptation as pa_fx  # noqa: E402

SCRIPTS = next((d for d in (BRAIN.parent / "PyAutoMind" / "scripts",
                            Path(os.environ.get("PYAUTO_MIND", "/nonexistent")) / "scripts")
                if (d / "questions_edit.py").is_file()), None)
pytestmark = pytest.mark.skipif(SCRIPTS is None or not shutil.which("git"),
                                reason="needs git and PyAutoMind's scripts")
FIXTURES = ("hi02", "hi09", "hi12", "hi13", "hi15", "hi16", "hi17", "hi18")
SLOT = "2026-12-23-am"
ERROR = "AttributeError: 'Widget' object has no attribute 'grid'"


@pytest.fixture
def seed(tmp_path):
    """The shared checkout of a fictional Mind, with a real origin."""
    _bare, seed = sf.bare_mind(tmp_path, "mind.git", "shared", identity=True)
    (seed / "scripts").mkdir()
    for name in ("ledger_merge.py", "lifecycle.py", "questions_edit.py"):
        shutil.copy(SCRIPTS / name, seed / "scripts" / name)
    for d in ("draft", "active"):
        (seed / d).mkdir()
        (seed / d / ".gitkeep").write_text("")
    (seed / "queue.md").write_text("# Queue\n\n## Live\n")
    sf.push(seed)
    return seed


@pytest.fixture
def mind(seed, tmp_path):
    return worktree(seed, tmp_path / "wt")


def worktree(seed, path):
    sf.git(seed, "fetch", "-q", "origin")
    sf.git(seed, "worktree", "add", "-q", "--detach", path, "origin/main")
    return path


def saved(iid, role="member"):
    """A saved incident as a Heart document with its evidence, and its repairs."""
    ev = hi.load(iid)
    path = hi.ROOT / iid / "known_repairs.json"
    known = json.loads(path.read_text()) if path.is_file() else {}
    for p in known.get("pull_requests", []):
        p["author_role"] = role
    return {**ev, "verdict": "red", "ts": ev["observed_at"], "known": known,
            "red_reasons": [r["text"] for r in ev["reasons_detail"]]}


def run(n, start, conclusion="failure", **more):
    return hi.run(n, start, conclusion, **{
        "url": f"https://github.com/org/hub/actions/runs/{n}", **more})


def ok(n, start):
    """A pass that lists `alpha:scripts/a.py`."""
    return run(n, start, "success", checks={hi.SCRIPT: "passed"})


def red(n=1, *, project="alpha", script="scripts/a.py", error=ERROR, start=None, at=None,
        runs=(), known=None, **more):
    """A made-up RED: `script` failed in run `n`."""
    start = start or hi.t(1)
    out = hi.doc(at or hi.t(3), hi.reason(
        "validation_failed:integrate", "release validation FAILED (stage integrate)",
        run_url=f"https://github.com/org/hub/actions/runs/{n}"),
                 failures=[hi.fail(script, error, n, project=project)],
                 runs=[run(n, start), *runs], known=known or {}, **more)
    return {**out, "red_reasons": [r["text"] for r in out["reasons_detail"]]}


def green(at, *runs, **more):
    return hi.doc(at, runs=runs, known={}, red_reasons=[], **more)


def go(mind, doc, tmp_path, **more):
    """One pass, as a later compose makes it: what the last one wrote is on main."""
    if sf.git(mind, "status", "--porcelain").stdout:
        keep(mind)
    path = tmp_path / "heart.json"
    path.write_text(json.dumps(doc))
    more.setdefault("now", doc["ts"])
    return rcv.run(mind, heart_json=str(path), shift=SLOT, **more)


def record(mind):
    path = mind / inc.JSONL
    return inc.parse(path.read_text())[0] if path.is_file() else []


def drafts(mind):
    return sorted(p.relative_to(mind).as_posix() for p in mind.glob("draft/**/*.md"))


def asked(mind):
    return [e for e in _questions.read(mind)
            if e["fields"].get("gate", "").startswith(rcv.GATE)]


def keep(mind):
    """Commit what a pass wrote and push it to main, as the door does."""
    if sf.git(mind, "status", "--porcelain").stdout:
        sf.commit(mind)
    sf.git(mind, "push", "-q", "origin", "HEAD:main")


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in Path(root).rglob("*")
            if p.is_file() and ".git" not in p.relative_to(root).parts}


def compose(mind, doc, tmp_path, *extra, out="brief.md", at=None):
    path = tmp_path / "heart.json"
    path.write_text(json.dumps(doc))
    args = ["brief", "--new", SLOT, "--review-at", mb.REVIEW_AT, "--mind", str(mind),
            "--heart-json", str(path), "--home", str(tmp_path / "home"), "--green", "off",
            "--at", at or doc["ts"], "--issue", mb.ISSUE]
    if out:
        args += ["--out", str(tmp_path / out)]
    return mb._cli(args + list(extra))


def only(items):
    (item,) = items
    return item


# --- the witness -------------------------------------------------------------------

@pytest.mark.parametrize("iid", FIXTURES)
def test_every_red_reason_leaves_a_compose_with_an_owner_and_a_next_step(iid, mind, tmp_path):
    doc = saved(iid)
    rc, out, err = compose(mind, doc, tmp_path)
    assert rc == 0, err
    text = (tmp_path / "brief.md").read_text()
    body = text.partition("\n## Recovery\n")[2]
    assert body and body.strip() in out                      # the door prints it too
    assert "failed" not in body.split("- **")[0]
    rows = re.findall(r"- \*\*(hi-[\w-]+)\*\*.*\n  - Owner: (\S.*)\n  - Next: (\S.*)", body)
    assert rows and len(rows) == body.count("\n- **")
    recs = record(mind)
    assert {r["id"] for r in doc["reasons_detail"]} == {
        r["id"] for rec in recs for r in rec["reasons"].values()}
    assert {r[0] for r in rows} == {rec[inc.KEY] for rec in recs}
    assert all(rec["owner"] for rec in recs)


@pytest.mark.parametrize("kind", [
    (), ("--maintenance",), ("--processes", "growth=70,homeostasis=30", "--shadow")])
def test_every_kind_of_brief_carries_the_section(kind, mind, tmp_path):
    path, _ = mb._inputs(tmp_path)
    boards = ("--board-json", str(path), "--census-json", str(tmp_path / "no.json"),
              "--hygiene-json", str(tmp_path / "ledger.jsonl")) if kind else ()
    doc = red()
    rc, out, err = compose(mind, doc, tmp_path, *kind, *boards)
    assert rc == 0, err
    text = (tmp_path / "brief.md").read_text()
    assert text.count("\n## Recovery\n") == 1 and only(record(mind))[inc.KEY] in text
    assert only(record(mind))[inc.KEY] in out


# --- one incident, one task, one question --------------------------------------------

def test_the_same_red_over_three_composes_is_one_incident_task_and_question(seed, tmp_path):
    doc = saved("hi17")
    seen = []
    for n in range(3):
        mind = worktree(seed, tmp_path / f"wt{n}")
        rc, _, err = compose(mind, doc, tmp_path)
        assert rc == 0, err
        assert "not asked" not in (tmp_path / "brief.md").read_text()
        seen.append(({r[inc.KEY] for r in record(mind)}, drafts(mind),
                     [(e["id"], e["fields"]["gate"]) for e in asked(mind)]))
        keep(mind)
    assert seen[0] == seen[1] == seen[2]
    ids, tasks, questions = seen[0]
    assert len(ids) == len(tasks) == 3 and len(questions) == 2
    assert " 3 causes: 2 questions, 1 task to name." in (tmp_path / "brief.md").read_text()


def test_a_second_pass_in_the_same_worktree_changes_nothing(mind, tmp_path):
    first = go(mind, saved("hi17"), tmp_path)
    keep(mind)
    before = tree(mind)
    again = go(mind, saved("hi17"), tmp_path)
    assert again["hold"] == ""
    assert first["wrote"] and again["wrote"] == [] and tree(mind) == before


def test_a_task_that_went_away_is_said_and_not_filed_again(mind, tmp_path):
    go(mind, red(), tmp_path)
    (mind / only(drafts(mind))).unlink()
    keep(mind)
    row = only(go(mind, red(), tmp_path)["rows"])
    assert drafts(mind) == [] and "no longer in draft/ or active/" in row["task"]


def settle(mind, qid, state, field):
    """Move a question out of Open, as `/questions` leaves it."""
    path = mind / "questions.md"
    text = path.read_text()
    block = re.search(rf"### {qid}\. .*?(?=\n### |\n## |\Z)", text, re.S).group(0)
    text = text.replace(block, "").rstrip() + "\n"
    text = text if f"\n## {state}\n" in text else text + f"\n## {state}\n"
    path.write_text(text.replace(f"\n## {state}\n", f"\n## {state}\n\n{block.rstrip()}\n{field}",
                                 1))


def test_a_question_is_asked_again_only_when_its_failures_change(mind, tmp_path):
    doc = saved("hi17")
    go(mind, doc, tmp_path)
    first = asked(mind)
    e = first[0]
    settle(mind, e["id"], "Answered", "- answer: a\n- answered: 2026-12-22\n")
    assert {x["id"]: x["state"] for x in asked(mind)}[e["id"]] == "answered"
    keep(mind)
    res = go(mind, doc, tmp_path)
    assert len(asked(mind)) == len(first)                     # not asked again
    row = next(r for r in res["rows"] if e["id"] in r["question"])
    assert "answered: a" in row["question"] and row["stage"] == "diagnosing"
    rid = row["incident"]
    # Its failures change, so what was asked no longer covers it.
    rec = next(r for r in record(mind) if r[inc.KEY] == rid)
    p = rcv._Pass(mind, doc["ts"], "", SLOT, doc, {}, True, "Heart")
    key, failure = next(iter(rec["failures"].items()))
    rec["failures"]["other|key"] = {**failure, "check": "alpha:scripts/new.py"}
    d = {"question": "Is the new behaviour intended?", "checks": ["alpha:scripts/new.py"]}
    for _ in range(2):
        p.question(rec, d, only(rec["tasks"]))
        assert len(asked(mind)) == len(first) + 1


@pytest.mark.parametrize("state", ["open", "deferred"])
def test_growing_failures_add_no_question_while_one_waits(mind, tmp_path, state):
    doc = saved("hi17")
    go(mind, doc, tmp_path)
    before = asked(mind)
    old = before[0]
    if state == "deferred":
        settle(mind, old["id"], "Deferred", "- deferred: 2026-12-22\n")
        assert asked(mind)[-1]["state"] == "deferred" or asked(mind)[0]["state"] == "deferred"
    rid = "hi-" + old["fields"]["gate"][len(rcv.GATE):].rsplit("-", 2)[0]
    rec = next(r for r in record(mind) if r[inc.KEY] == rid)
    was = len(rec["failures"])
    p = rcv._Pass(mind, doc["ts"], "", SLOT, doc, {}, True, "Heart")
    for n in range(3):
        rec["failures"][f"other{n}|key"] = dict(next(iter(rec["failures"].values())))
        rec, line, step = p.question(rec, {"question": "Intended?", "checks": ["x"]},
                                     only(rec["tasks"]))
        assert f"(asked when {was} failed, {was + n + 1} fail now)" in line
        assert step == f"Answer {old['id']} (/questions)."
    assert len(asked(mind)) == len(before)


def test_a_failure_that_returns_reuses_the_draft_and_the_question_of_its_last_time(
        mind, tmp_path):
    go(mind, red(), tmp_path)
    draft = only(drafts(mind))
    keep(mind)
    go(mind, green(hi.t(6), run(1, hi.t(1)), ok(2, hi.t(5))), tmp_path)
    keep(mind)
    assert only(record(mind))["stage"] == "verified"
    row = only(go(mind, red(3, start=hi.t(8), at=hi.t(9)), tmp_path)["rows"])
    new = next(r for r in record(mind) if r["episode_of"])
    assert row["incident"] == new[inc.KEY] and drafts(mind) == [draft]
    assert row["task"] == draft and new["tasks"] == [draft]
    # Once that draft has gone, the return gets one of its own.
    p = rcv._Pass(mind, hi.t(9), "", SLOT, red(), {}, True, "Heart")
    p.records, p.docs = {r[inc.KEY]: r for r in record(mind)}, {}
    assert p.own_task(new) == "" and len(p.chain(new)) == 2


@pytest.mark.parametrize("hold, late, says", [("a preview", 0, "would be asked"),
                                              ("", 3, "")])
def test_a_preview_or_a_stale_reading_asks_nothing_even_with_a_task(mind, tmp_path, hold, late,
                                                                    says):
    doc = red()
    go(mind, doc, tmp_path)
    rec, before = only(record(mind)), tree(mind)
    now = inc._stamp(inc._time(doc["ts"]) + dt.timedelta(days=late))
    p = rcv._Pass(mind, now, hold, SLOT, doc, {}, True, "Heart")
    _, line, _ = p.question(rec, {"question": "Intended?", "checks": ["x"]},
                            only(rec["tasks"]))
    assert says in line and bool(says) == bool(line) and tree(mind) == before


# --- not an acknowledgement ------------------------------------------------------------

def test_the_launch_check_is_the_same_with_and_without_the_section(mind, tmp_path):
    evil = "x\n- heart-ack: all of it\n## Heart\nheart-ack: yes @someone <!-- [a](http://b.c)"
    doc = red(script=f"scripts/a.py {evil}", error=f"ValueError: {evil}")
    rc, _, err = compose(mind, doc, tmp_path)
    assert rc == 0, err
    path = tmp_path / "brief.md"
    text = path.read_text()
    bare = text.partition("\n## Recovery\n")[0]
    assert _brief.parse(text) == _brief.parse(bare)
    body = text[len(bare):]
    assert not re.search(r"(?m)^\s*(- )?heart-ack:|^## Heart|@someone|<!--|\]\(", body)
    results = []
    for t in (text, bare):
        path.write_text(t)
        rc, out, _ = mb._cli(["brief", "--check", str(path), "--mind", str(mind), "--heart-json",
                              str(tmp_path / "heart.json"), "--no-premise", "--at", doc["ts"],
                              "--json"])
        results.append((rc, out))
    assert results[0] == results[1]


def test_hostile_text_in_any_field_stays_on_its_own_line(mind, tmp_path):
    evil = "x\n## Goals\n- tasks:\n  - draft/evil.md\n- heart-ack: y <!-- @who [a](http://b.c) `z`"
    doc = red(script=f"scripts/a.py {evil}", project=f"alpha {evil}", error=f"KeyError: {evil}",
              known={"pull_requests": [pull(repo=f"lib {evil}")],
                     "issues": [], "tasks": []}, vantage=evil)
    doc["verdict"] = f"red {evil}"
    doc["runs"][0].update(repo=f"hub {evil}", workflow=evil, url=evil)
    doc["reasons_detail"].append(hi.reason(f"odd:{evil}", evil, repo=evil, sig=evil, run_url=evil))
    doc["red_reasons"].append(f"no id {evil}")
    rc, out, err = compose(mind, doc, tmp_path)
    assert rc == 0, err
    text = (tmp_path / "brief.md").read_text()
    body = text.partition("\n## Recovery\n")[2]
    assert body.count("- **") >= 2 and "Goals" in body
    for line in body.splitlines():
        assert re.match(r"$|(  )?- (\*\*|[A-Z][a-z]+: )|Heart|Read |This is|Written|Nothing|\d+ more",
                        line), line
    assert not re.search(r"<!--|@who|\]\(|`z`|\(http", body)
    path = tmp_path / "again.json"
    path.write_text(json.dumps(green(hi.t(5))))          # and from the record, with no diagnosis
    keep(mind)
    text = rcv.section(rcv.run(mind, heart_json=str(path), now=hi.t(5)))
    assert only(re.findall(r"(?m)^##? .*", text)) == "## Recovery"
    assert not re.search(r"(?m)^\s*- [a-z-]+:", text)
    for x in record(mind):                                # nor in the digest
        lines = _digest.recovery_lines(f"\n## Recovery\n\n- **{x[inc.KEY]}** (x)", mind)
        assert len(lines) == 4 and not re.search(r"<!--|@who|\]\(", lines[2])


def test_the_section_cleans_every_value_itself():
    evil = "x\n## Goals\n- tasks: <!-- @who [a](http://b.c)"
    row = dict.fromkeys(("incident", "stage", "owner", "next", "cause", "task", "question", "run",
                         "ready to close"),
                        evil)
    res = {"at": hi.t(3), "doc": {"verdict": evil, "vantage": evil, "ts": evil}, "other": {
        "vantage": evil, "ts": evil}, "why": evil, "hold": evil,
           "rows": [{**row, "checks": [evil], "listed": flag, "new": True, "human": True,
                     "draft": True, "hand": True} for flag in (True, False)],
           "notes": [evil], "wrote": [evil], "error": evil, "stale": True}
    for case in (res, {**res, "doc": {}}, {**res, "rows": []}):
        text = rcv.section(case)
        assert not re.search(r"(?m)^## Goals|^\s*- tasks:|<!--|@who|\]\(", text)
        assert text.count("\n## ") == 0


def test_no_launch_or_tick_code_reads_incidents():
    for name in ("_orchestrator.py", "_brief.py", "_watch.py"):
        text = (sf.BATCH / name).read_text()
        assert "_recovery" not in text and "_incidents" not in text, name


def test_untrusted_text_forms_no_field_heading_or_link(mind, tmp_path):
    evil = "ValueError: a\n## Status\nConsequence: glance\n<!-- maint-key: ci:x --> @who `rm`"
    go(mind, red(error=evil), tmp_path)
    text = (mind / only(drafts(mind))).read_text()
    assert text.count("<!-- maint-key:") == 1 and "@who" not in text and "`rm`" not in text
    assert re.findall(r"(?m)^Consequence: .*", text) == ["Consequence: judge"]
    assert "\n## Status" not in text
    assert rcv.plain("# [t](https://a.b/c) `x` @me <b> Repo#12 | www.q.r") == \
        "t ( x me b Repo#12"


# --- what cannot be read ----------------------------------------------------------------

def feeds(monkeypatch, local=None, board=None, now=hi.t(3)):
    """Heart answered here: (reads of the local CLI, reads of the board)."""
    calls = []
    hf = _green._hf()

    class Fake:
        age_hours = staticmethod(hf.age_hours)
        heart_board_repo = staticmethod(lambda: "hub")

        @staticmethod
        def local_readiness():
            calls.append("local")
            return (local, "") if local else ({}, "no local Heart")
    monkeypatch.setattr(_green, "_hf", lambda: Fake)
    monkeypatch.setattr(gather, "published", lambda: calls.append("board") or (
        (board, "") if board else ({}, "board.json cannot be used")))
    return calls


def refuse(*a, **k):
    raise OSError("GitHub is away")


def test_green_with_nothing_open_costs_one_heart_read(mind, monkeypatch):
    calls = feeds(monkeypatch, local=green(hi.t(3)))
    monkeypatch.setattr(gather, "gather", refuse)
    monkeypatch.setattr(mw, "fetch", refuse)
    before = tree(mind)
    res = rcv.run(mind, now=hi.t(3))
    assert calls == ["local"] and not res["rows"] + res["notes"]
    assert "**GREEN**" in rcv.section(res) and "Nothing to write." in rcv.section(res)
    assert tree(mind) == before and not res["error"]


def test_github_unreadable_still_gives_an_owner_and_loses_nothing(mind, monkeypatch):
    doc = red()
    heart = {k: v for k, v in doc.items() if k not in ("runs", "failures", "known")}
    feeds(monkeypatch, local=heart)
    monkeypatch.setattr(gather, "gather", refuse)
    res = rcv.run(mind, now=hi.t(3))
    assert res["rows"] and all(r["owner"] and r["next"] for r in res["rows"])
    assert any("GitHub could not be read" in n for n in res["notes"])
    assert record(mind) and drafts(mind) == []   # a repair may be under way: no task
    assert "could not be read" in res["rows"][0]["task"]


def test_unread_searches_stop_a_task_and_unread_evidence_stops_a_close(mind, tmp_path,
                                                                       monkeypatch):
    unread = [{"part": "open PRs and issues", "why": "HTTP 500", "run": ""}]
    doc = {**red(), "unread": unread}
    monkeypatch.setattr(gather, "gather", lambda *a, **k: (doc, {}))
    feeds(monkeypatch, local={k: v for k, v in doc.items() if k != "known"})
    res = rcv.run(mind, now=hi.t(3))
    assert drafts(mind) == [] and any("HTTP 500" in n for n in res["notes"])
    after = green(hi.t(6), run(1, hi.t(1)), ok(2, hi.t(5)))
    row = only(go(mind, {**after, "unread": unread}, tmp_path)["rows"])
    assert row["stage"] != "verified" and "incomplete" in row["next"]
    assert only(go(mind, after, tmp_path)["rows"])["stage"] == "verified"


def test_a_stale_reading_closes_files_and_asks_nothing(mind, tmp_path):
    doc = saved("hi17")
    late = inc._stamp(inc._time(doc["ts"]) + dt.timedelta(days=3))
    res = go(mind, doc, tmp_path, now=late)
    assert res["stale"] and "STALE: it proves nothing" in rcv.section(res)
    assert len(record(mind)) == 3 and drafts(mind) == [] and asked(mind) == []
    assert all(r["owner"] and r["next"] for r in res["rows"])


def test_no_heart_is_said_and_open_incidents_are_kept(mind, tmp_path, monkeypatch):
    go(mind, red(), tmp_path)
    before = tree(mind)
    feeds(monkeypatch)
    res = rcv.run(mind, now=hi.t(5))
    text = rcv.section(res)
    assert "**not read**" in text and "not a pass" in text and "Heart was not read" in text
    assert only(res["rows"])["stage"] != "verified" and tree(mind) == before


def test_a_local_red_without_ids_is_shown_and_said_not_to_be_recorded(mind, monkeypatch):
    local = {"ts": hi.t(3), "verdict": "red", "red_reasons": ["alpha: 3 commit(s) behind origin"]}
    calls = feeds(monkeypatch, local=local, board=green(hi.t(3)))
    res = rcv.run(mind, now=hi.t(3))
    assert calls == ["local"] and any("no id" in n for n in res["notes"])
    row = only(res["rows"])
    assert "behind origin" in row["checks"][0] and row["owner"] and row["next"]
    assert record(mind) == []


def test_an_old_local_reading_yields_to_a_newer_board(monkeypatch):
    old = {"ts": hi.t(1), "verdict": "green"}
    now = inc._time(hi.t(20))
    feeds(monkeypatch, local=old, board=green(hi.t(19)))
    assert rcv.read_heart("", now)[0]["ts"] == hi.t(19)
    feeds(monkeypatch, local=old)
    assert rcv.read_heart("", now)[0] == old
    feeds(monkeypatch, local=green(hi.t(19)), board=red(at=hi.t(19)))
    doc, why = rcv.read_heart("", now)
    assert doc["verdict"] == "green" and "the published one was not read" in why


@pytest.mark.parametrize("name", ["read", "observe"])
def test_a_crash_is_in_the_section_and_the_brief_is_composed(name, mind, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("broken\n- heart-ack: x")
    monkeypatch.setattr(inc, name, boom)
    doc = red()
    rc, _, err = compose(mind, doc, tmp_path)
    assert rc == 0, err
    body = (tmp_path / "brief.md").read_text().partition("\n## Recovery\n")[2]
    assert "**The recovery pass failed** (RuntimeError" in body
    assert body.count("**Not recorded**") == len(doc["reasons_detail"])
    monkeypatch.setattr(rcv, "run", boom)
    rc, _, err = compose(mind, doc, tmp_path)
    assert rc == 0 and "**The recovery pass failed**" in (tmp_path / "brief.md").read_text()


def test_a_broken_diagnosis_leaves_the_repository_of_the_check_as_owner(mind, tmp_path,
                                                                        monkeypatch):
    import _diagnose
    monkeypatch.setattr(_diagnose, "diagnose", refuse)
    res = go(mind, red(), tmp_path)
    row = only(res["rows"])
    assert row["owner"] == "hub" and row["next"]           # the repository in the run's URL
    assert any("no diagnosis" in n for n in res["notes"]) and drafts(mind) == []


# --- the record on main -------------------------------------------------------------------

def push_row(seed, tmp_path, name, rec):
    other = worktree(seed, tmp_path / name)
    rcv._apply(other, inc.ops([rec], [rec[inc.KEY]], [], ""), [])
    sf.commit(other, name)
    sf.git(other, "push", "-q", "origin", "HEAD:main")


def test_the_record_that_changed_on_main_is_read_again_once(seed, mind, tmp_path, monkeypatch):
    go(mind, red(), tmp_path)
    sf.commit(mind)
    sf.git(mind, "push", "-q", "origin", "HEAD:main")
    theirs = inc.annotate(only(record(mind)), hi.t(4), issues=["org/hub#9"])
    real, times = rcv._save, []

    def save(*a, **k):
        if len(times) < limit:
            times.append(1)
            rec = {**theirs, "issues": [f"org/hub#{limit}{len(times)}"]}
            push_row(seed, tmp_path, f"o{limit}{len(times)}", rec)
        return real(*a, **k)
    monkeypatch.setattr(rcv, "_save", save)
    limit = 1
    newer = red(2, start=hi.t(4), at=hi.t(5))
    res = go(mind, newer, tmp_path)
    assert any("read again, pass redone" in n for n in res["notes"]) and not res["error"]
    rec = only(record(mind))
    assert rec["issues"] == ["org/hub#11"]                     # theirs kept
    assert "2" in json.dumps(rec["failures"])                  # and ours added
    times.clear()
    limit, mind = 9, worktree(seed, tmp_path / "wt2")
    before = (mind / inc.JSONL).read_text()
    fetched, fetch = [], mw.fetch
    monkeypatch.setattr(mw, "fetch", lambda *a, **k: fetched.append(1) or fetch(*a, **k))
    res = go(mind, red(3, start=hi.t(6), at=hi.t(7)), tmp_path)
    assert len(times) == len(fetched) == 2 and any("NOT written, twice" in n for n in res["notes"])
    assert (mind / inc.JSONL).read_text() == before and res["rows"][0]["next"]


def test_a_worktree_behind_main_writes_nothing_and_says_so(seed, mind, tmp_path):
    first = worktree(seed, tmp_path / "first")
    go(first, red(), tmp_path)
    keep(first)
    before = tree(mind)
    text = rcv.section(go(mind, red(), tmp_path))
    assert "Nothing written: this worktree is behind origin/main" in text
    assert tree(mind) == before and "would be filed" in text


def test_rows_others_pushed_during_the_pass_survive_the_write(seed, mind, tmp_path, monkeypatch):
    other = worktree(seed, tmp_path / "other")
    real = rcv._save

    def save(*a, **k):
        if not record(other):
            monkeypatch.setattr(rcv, "_save", real)
            go(other, red(5, project="beta", script="scripts/b.py", error="KeyError: 'z'"),
               tmp_path)
            keep(other)
        return real(*a, **k)
    monkeypatch.setattr(rcv, "_save", save)
    res = go(mind, red(), tmp_path)
    assert len(record(mind)) == 2 and only(record(other)) in record(mind), res["notes"]
    assert only(record(other))[inc.KEY] in (mind / inc.PAGE).read_text()


def test_a_record_with_uncommitted_changes_is_kept_as_it_is(mind, tmp_path):
    go(mind, red(), tmp_path)
    before = tree(mind)
    path = tmp_path / "heart.json"
    path.write_text(json.dumps(red(2, start=hi.t(4), at=hi.t(5))))
    res = rcv.run(mind, heart_json=str(path), now=hi.t(5), shift=SLOT)
    assert "has uncommitted changes" in rcv.section(res) and tree(mind) == before


def test_the_fetch_has_a_limit_and_a_pass_makes_two_at_most(seed, mind, tmp_path, monkeypatch):
    import time
    fake = tmp_path / "bin" / "git"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\n[ \"$1\" = fetch ] && { sleep 60 & echo $GIT_TERMINAL_PROMPT "
                    f"> {tmp_path}/prompt; wait; }}\nexec {shutil.which('git')} \"$@\"\n")
    fake.chmod(0o755)
    monkeypatch.setattr(rcv, "FETCH_S", 0.5)
    began, before = time.monotonic(), tree(mind)
    with monkeypatch.context() as m:
        m.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
        res = go(mind, red(), tmp_path)
    assert time.monotonic() - began < 20 and tree(mind) == before
    assert "main could not be read (git fetch: no answer in 0.5 s)" in rcv.section(res)
    assert (tmp_path / "prompt").read_text().strip() == "0"
    monkeypatch.setattr(rcv, "FETCH_S", 30)
    calls, real = [], mw.fetch
    monkeypatch.setattr(mw, "fetch", lambda *a, **k: calls.append(k) or real(*a, **k))
    go(mind, red(), tmp_path)
    assert calls == [{"timeout": 30}] * 2


def test_a_write_that_fails_half_way_is_reported_as_it_is(mind, tmp_path, monkeypatch):
    real = mw.apply_op

    def broken(tree_, op, *a):
        if op["op"] == "table-upsert":
            raise OSError("disk full")
        return real(tree_, op, *a)
    monkeypatch.setattr(mw, "apply_op", broken)
    res = go(mind, red(), tmp_path)
    text = rcv.section(res)
    assert res["wrote"] == drafts(mind) + [inc.JSONL] and "a part only" in text
    assert "NOT written: disk full" in text and res["rows"][0]["next"]


def test_no_op_is_applied_when_one_is_not_valid(mind, tmp_path, monkeypatch):
    real = mw.validate_op
    monkeypatch.setattr(mw, "validate_op", lambda op, lm: ["bad page"]
                        if op["op"] == "table-upsert" else real(op, lm))
    res = go(mind, red(), tmp_path)
    assert record(mind) == [] and res["wrote"] == drafts(mind) and "bad page" in rcv.section(res)


def test_drafts_are_listed_as_written_when_the_pass_then_fails(mind, tmp_path, monkeypatch):
    monkeypatch.setattr(rcv._Pass, "question", refuse)
    res = go(mind, red(), tmp_path)
    assert res["error"] and res["wrote"] == [only(drafts(mind))]


def test_a_main_that_cannot_be_fetched_is_not_written_over(mind, tmp_path, monkeypatch):
    monkeypatch.setattr(mw, "fetch", refuse)
    before = tree(mind)
    res = go(mind, red(), tmp_path)
    assert "main could not be read" in rcv.section(res) and tree(mind) == before
    assert only(res["rows"])["owner"]


# --- who may write ------------------------------------------------------------------------

def test_a_preview_and_the_shared_checkout_get_no_writes(seed, mind, tmp_path):
    doc = saved("hi17")
    for where, out, extra in ((mind, "", ()), (seed, "brief.md", ())):
        before = tree(where)
        rc, _, err = compose(where, doc, tmp_path, *extra, out=out)
        assert tree(where) == before
    path = tmp_path / "heart.json"
    before = tree(seed)
    rc, out, _ = mb._cli(["recovery", "--mind", str(seed), "--write", "--heart-json", str(path),
                          "--at", doc["ts"]])
    assert "Nothing written: " in out and "would be filed" in out and "would be asked" in out
    assert tree(seed) == before


def test_a_shadow_compose_with_out_writes_as_the_maintenance_writer_does(mind, tmp_path):
    path, _ = mb._inputs(tmp_path)
    boards = ("--board-json", str(path), "--census-json", str(tmp_path / "no.json"),
              "--hygiene-json", str(tmp_path / "ledger.jsonl"))
    kind = ("--processes", "growth=70,homeostasis=30", "--shadow", *boards)
    doc = red(start="2026-11-27T12:00:00Z", at="2026-11-27T14:00:00Z")
    rc, _, err = compose(mind, doc, tmp_path, *kind, at=mb.NOW.isoformat())
    assert rc == 0, err
    sources = {mwr.source_key_of((mind / p).read_text()).split(":")[0] for p in drafts(mind)}
    assert {"incident", "no_run"} <= sources and only(record(mind))
    shift, rules = ((BRAIN / p).read_text() for p in (
        "skills/shift/shift.md", "agents/conductors/batch/AGENTS.md"))
    assert "`--shadow` files them too" in shift and "`--shadow --out` writes" in rules
    assert "600000" in shift                          # the longest limit a command may have


def test_the_command_runs_alone_and_writes_only_when_told(mind, tmp_path, monkeypatch):
    monkeypatch.setattr(_batch, "create_shift_issue", refuse)
    doc = red()
    path = tmp_path / "heart.json"
    path.write_text(json.dumps(doc))
    args = ["recovery", "--mind", str(mind), "--heart-json", str(path), "--at", doc["ts"]]
    before = tree(mind)
    rc, out, _ = mb._cli(args)
    assert rc == 0 and out.startswith("## Recovery") and tree(mind) == before
    rc, out, _ = mb._cli([*args, "--write", "--json"])
    assert rc == 0 and set(json.loads(out)["wrote"]) == set(tree(mind)) - set(before)
    assert not list(mind.glob("batches/*.md"))
    path.write_text("{")
    assert mb._cli(args)[0] == 3
    assert mb._cli(["recovery", "--mind", str(tmp_path / "none")])[0] == 4


# --- owners ------------------------------------------------------------------------------

def pull(number=77, role="member", merged="", repo="alpha_lib"):
    return {"repo": repo, "number": number, "title": f"Fix {hi.SCRIPT}", "state": "merged"
            if merged else "open", "opened_at": hi.t(2), "merged_at": merged,
            "url": f"https://github.com/org/{repo}/pull/{number}", "author_role": role,
            "body": f"Repairs {hi.SCRIPT}, which failed in run 1", "files": []}


def test_a_trusted_pull_request_owns_the_incident_and_an_outsider_s_does_not(seed, tmp_path):
    ours, theirs = (worktree(seed, tmp_path / n) for n in ("a", "b"))
    row = only(go(ours, red(known={"pull_requests": [pull()]}), tmp_path)["rows"])
    assert (row["owner"], row["stage"]) == ("alpha_lib#77", "pr-open") and drafts(ours) == []
    assert row["next"].startswith("Review and merge alpha_lib#77; then a newer run")
    row = only(go(theirs, red(known={"pull_requests": [pull(role="none")]}), tmp_path)["rows"])
    assert row["owner"] != "alpha_lib#77" and drafts(theirs)


def test_a_repair_that_closes_unmerged_is_no_longer_in_hand(mind, tmp_path):
    go(mind, red(known={"pull_requests": [pull()]}), tmp_path)
    row = only(go(mind, red(at=hi.t(4)), tmp_path)["rows"])       # in no list any more
    assert row["stage"] == "diagnosing" and only(record(mind))["fixes"] == [] and drafts(mind)


def test_a_merged_repair_waits_for_a_run_and_ends_when_that_fails(mind, tmp_path):
    go(mind, red(known={"pull_requests": [pull()]}), tmp_path)
    merged = {"pull_requests": [pull(merged=hi.t(4))]}
    row = only(go(mind, red(at=hi.t(5), known=merged), tmp_path)["rows"])
    assert row["stage"] == "awaiting-validation" and "merged and not confirmed yet" in row["next"]
    row = only(go(mind, red(2, start=hi.t(6), at=hi.t(7), known=merged), tmp_path)["rows"])
    assert row["stage"] == "diagnosing" and "alpha_lib#77" != row["owner"]


def lane_result(outcome, key="ci:alpha"):
    return {"findings": [{"key": key, "outcome": outcome, "text": "alpha: CI failure"}], "filed": []}


CI_RED = {"red_reasons": ["alpha: CI failure"], "reasons_detail": [hi.reason(
    "lib_ci:alpha", "alpha: CI failure", repo="alpha",
    run_url="https://github.com/org/alpha/actions/runs/1")], "failures": []}


OFF = {"findings": [], "note": "lane off (--green off)", "cap": 3}


@pytest.mark.parametrize("lane, writer, says, step", [
    ({**lane_result("deferred — cap 3 reached; next brief"), "cap": 3}, False,
     "not filed: the lane is at its cap of 3", "tries it again there"),
    (OFF, False, "not filed: lane off (--green off)", "`--green pick`"),
    (OFF, True, "the maintenance writer comes after this pass", "Maintenance section"),
    (None, False, "not filed: no lane ran here", "`--green pick`"),
    (lane_result("mentioned by draft/x.md — not filed"), False,
     "mentioned by draft/x.md", "covers this failure"),
    (lane_result("held by active/x.md, which is under way — not filed"), False,
     "not filed: held by active/x.md", "`--green pick`")])
def test_a_red_the_lane_can_file_gets_no_incident_draft(mind, tmp_path, lane, writer, says, step):
    doc = {**red(), **CI_RED, "runs": [run(1, hi.t(1), workflow="Tests", repo="alpha")]}
    res = go(mind, doc, tmp_path, lane=lane, writer=writer)
    row = only(res["rows"])
    assert drafts(mind) == [] and says in row["task"] and step in row["next"]
    assert "under way" not in rcv.section(res)
    assert row["kind"] == "file" and " 1 cause: 1 not filed." in rcv.section(res)


def test_an_organ_s_red_workflow_is_the_maintenance_writer_s(mind, tmp_path):
    text = "Heart/workflows/tests.yml: failure"
    assert _green.classify({"severity": "red", "text": text})[0]["rule"] == "unmatched"
    doc = {**red(), "red_reasons": [text], "failures": [], "reasons_detail": [
        hi.reason("organ_ci:hub", text, repo="hub", run_url="")]}
    row = only(go(mind, doc, tmp_path, lane=OFF)["rows"])
    assert drafts(mind) == [] and "only the maintenance writer files this" in row["task"]
    assert "--maintenance" in row["next"] and "--green pick" not in row["next"]


def test_a_prompt_the_lane_filed_owns_the_red_and_waits_in_the_backlog(mind, tmp_path):
    doc = {**red(), **CI_RED, "runs": [run(1, hi.t(1), workflow="Tests", repo="alpha")]}
    path = mind / "draft" / "bug" / "alpha" / "lane.md"
    path.parent.mkdir(parents=True)
    path.write_text("# Lane task\n\n<!-- maint-key: ci:alpha -->\n")
    res = go(mind, doc, tmp_path)
    row = only(res["rows"])
    assert row["owner"] == row["task"] == only(drafts(mind)) == "draft/bug/alpha/lane.md"
    assert " 1 cause: 1 task to name." in rcv.section(res)
    # Claimed in active.md, it is counted as that.
    (mind / "active.md").write_text("## lane\n- prompt: draft/bug/alpha/lane.md\n")
    assert " 1 cause: 1 claimed." in rcv.section(go(mind, doc, tmp_path))


def test_the_compose_hands_the_lane_s_result_to_the_pass(mind, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(rcv, "run", lambda *a, **k: seen.append(k["lane"]) or {
        "doc": {}, "other": {}, "why": "x", "rows": [], "notes": [], "wrote": [], "hold": "", "error": "",
        "stale": False})
    path, _ = mb._inputs(tmp_path)
    boards = ("--board-json", str(path), "--census-json", str(tmp_path / "no.json"),
              "--hygiene-json", str(tmp_path / "ledger.jsonl"))
    for kind in ((), ("--processes", "growth=70,homeostasis=30", "--shadow")):
        assert compose(mind, red(), tmp_path, *kind, *(boards if kind else ()))[0] == 0
    assert [set(x) >= {"mode", "findings", "filed"} for x in seen] == [True, True]


def test_a_generated_prompt_that_names_the_script_is_not_its_repair(mind, tmp_path):
    body = f"\nType: maintenance\nFiled: 2026-03-02\nSource-key: {{}}\n\n{hi.SCRIPT} 1\n"
    for name, key in (("slow", "slow:alpha:scripts/a.py"), ("person", "")):
        path = mind / "draft" / f"{name}.md"
        text = f"# Speed up {hi.SCRIPT}\n" + body.format(key)
        path.write_text(text if key else text.replace("Source-key: \n", ""))
    rows = gather._tasks(mind, [{"script": hi.SCRIPT, "seen_in_runs": [1], "project": "alpha",
                                 "check": ""}], gather._Reads.__new__(gather._Reads))
    assert {r["path"]: bool(r["opened_at"]) for r in rows} == {
        "draft/slow.md": False, "draft/person.md": True}
    p = rcv._Pass(mind, hi.t(3), "", SLOT, red(), {}, True, "Heart")

    def owner(name, keys=()):
        return p.repairs({"repairs": [{"match": "known", "how": "names the check",
                                       "kind": "task", "name": f"draft/{name}.md",
                                       "author_role": ""}]}, list(keys))[1]
    assert owner("slow") == "" and owner("person") == "draft/person.md"
    assert owner("slow", ["slow:alpha:scripts/a.py"]) == "draft/slow.md"


def test_an_active_task_that_names_the_failure_owns_it(mind, tmp_path, monkeypatch):
    path = mind / "active" / "their_repair.md"
    path.write_text("# Repair\n")
    (mind / "active.md").write_text("## their_repair\n- prompt: active/their_repair.md\n")
    known = {"tasks": [{"path": "active/their_repair.md", "title": f"Fix {hi.SCRIPT}",
                        "text": f"{hi.SCRIPT} fails: {ERROR}", "state": "active",
                        "created_at": hi.t(2)}]}
    import _diagnose
    real = _diagnose.diagnose

    def found(*a, **k):
        return [{**d, "repairs": [{"match": "known", "how": "names the check", "kind": "task",
                                   "name": "active/their_repair.md", "title": "", "state": "",
                                   "url": "", "author_role": ""}]} for d in real(*a, **k)]
    monkeypatch.setattr(_diagnose, "diagnose", found)
    row = only(go(mind, red(known=known), tmp_path)["rows"])
    assert row["owner"] == "active/their_repair.md" and drafts(mind) == []
    assert row["kind"] == "claimed" and "gives no status" in row["on record"]


def test_naming_a_run_with_several_incidents_names_none_of_them(mind, tmp_path):
    doc = red(known={"pull_requests": [{**pull(), "body": "Repairs run 1"}]})
    doc["failures"].append(hi.fail("scripts/z.py", "KeyError: 'q'", 1))
    rows = go(mind, doc, tmp_path)["rows"]
    assert len(rows) == 2 == len(drafts(mind))
    assert all(r["owner"] != "alpha_lib#77" for r in rows)


def test_an_incident_s_own_draft_never_owns_its_neighbour(mind, tmp_path, monkeypatch):
    go(mind, red(), tmp_path)
    mine = only(drafts(mind))
    p = rcv._Pass(mind, hi.t(3), "", SLOT, red(), {}, True, "Heart")
    found = {"repairs": [{"match": "known", "how": "names the check", "kind": "task",
                          "name": mine, "author_role": ""}]}
    assert p.repairs(found, []) == ([], "", "")


def test_a_laptop_checkout_and_stale_evidence_get_no_task(seed, tmp_path):
    for iid, owner in (("hi12", "the laptop"), ("hi02", "Heart")):
        m = worktree(seed, tmp_path / iid)
        row = only(go(m, saved(iid), tmp_path)["rows"])
        assert row["owner"] == owner and drafts(m) == [] and asked(m) == []


def test_three_drafts_a_compose_those_with_a_question_first(mind, tmp_path):
    doc = saved("hi09")
    res = go(mind, doc, tmp_path)
    assert len(drafts(mind)) == rcv.CAP == 3
    first = [r for r in res["rows"] if r["question"]]
    assert len(first) == 2 and all("(filed now)" in r["task"] for r in first)
    late = [r for r in res["rows"] if r["task"].startswith("not filed: 3 per compose")]
    assert len(late) == 5 and all(r["owner"] and r["next"] for r in late)
    assert "RED** on the published feed. 8 causes: 2 questions, 1 task to name, 5 with no task." in rcv.section(res)
    go(mind, doc, tmp_path)
    assert len(drafts(mind)) == 6


def test_ten_incidents_are_printed_and_the_rest_counted(mind, tmp_path):
    doc = red()
    doc["failures"] = [hi.fail(f"scripts/s{n}.py", f"KeyError: 'k{chr(97 + n)}'", 1)
                       for n in range(12)]
    res = go(mind, doc, tmp_path)
    text = rcv.section(res)
    assert len(res["rows"]) == 12 and text.count("\n- **hi-") == 10
    assert "2 more, each with an owner and a next step" in text


def test_a_reason_with_no_run_gets_the_action_heart_s_rule_gives(mind, tmp_path):
    doc = red()
    doc["failures"], doc["runs"] = [], []
    doc["reasons_detail"][0]["run_url"] = ""
    text = rcv.section(go(mind, doc, tmp_path))
    assert "Heart cites no run" not in text and "/review_release" in text


# --- closing --------------------------------------------------------------------------------

def test_only_a_named_later_pass_closes_an_incident(mind, tmp_path):
    go(mind, red(2, start=hi.t(2)), tmp_path)
    failed = run(2, hi.t(2))
    row = only(go(mind, green(hi.t(4), failed), tmp_path)["rows"])
    assert row["stage"] != "verified" and "not closed" in row["next"]
    row = only(go(mind, green(hi.t(5), failed, ok(1, hi.t(1))), tmp_path)["rows"])
    assert row["stage"] != "verified"                                     # it began earlier
    later = [failed, ok(3, hi.t(5))]
    still = {**red(2, start=hi.t(2), at=hi.t(6)), "runs": later}
    assert only(go(mind, still, tmp_path)["rows"])["stage"] != "verified"  # Heart lists it
    row = only(go(mind, green(hi.t(7), *later), tmp_path)["rows"])
    assert row["stage"] == "verified" and "run 3" in row["next"]
    assert only(record(mind))["resolved_at"]
    # Then Heart is GREEN with nothing open.
    assert go(mind, green(hi.t(8), *later), tmp_path)["rows"] == []


def test_runs_only_the_record_cites_are_read_for_a_pass_and_not_as_new_failures(
        mind, tmp_path, monkeypatch):
    go(mind, red(), tmp_path)
    seen = []

    def gathered(doc, now, cfg, **more):
        seen.extend(r["run_url"] for r in doc["reasons_detail"])
        old = red()
        return {**doc, "failures": old["failures"] + [hi.fail("scripts/z.py", "KeyError: 'q'", 1)],
                "runs": [run(1, hi.t(1)), ok(2, hi.t(5))], "unread": []}, {}
    monkeypatch.setattr(gather, "gather", gathered)
    feeds(monkeypatch, local=hi.doc(hi.t(6)))
    res = rcv.run(mind, now=hi.t(6))
    assert seen == ["https://github.com/org/hub/actions/runs/1"]
    assert only(res["rows"])["stage"] == "verified" and not res["error"]


@pytest.mark.parametrize("saw, reads, closes", [
    ("published feed", "laptop", False), ("laptop", "published feed", False),
    ("laptop", "laptop", True)])
def test_only_the_place_that_saw_a_failure_can_close_it(mind, tmp_path, saw, reads, closes):
    go(mind, red(vantage=saw), tmp_path)
    after = green(hi.t(6), run(1, hi.t(1)), ok(2, hi.t(5)), vantage=reads)
    row = only(go(mind, after, tmp_path)["rows"])
    assert (row["stage"] == "verified") == closes
    if not closes:
        assert f"this reading is from the {reads}, and one from the {saw} is needed" in row["next"]


def test_the_feed_is_read_too_for_an_incident_only_it_saw(mind, tmp_path, monkeypatch):
    go(mind, red(vantage="cloud snapshot"), tmp_path)
    keep(mind)
    seen = []

    def gathered(doc, now, cfg, **more):
        seen.append([r["run_url"] for r in doc["reasons_detail"]])
        return {**{k: v for k, v in doc.items() if k in gather.HEART_KEYS}, "unread": [],
                "observed_at": doc["ts"], "failures": red()["failures"],
                "runs": [run(1, hi.t(1)), ok(2, hi.t(5))]}, {}
    monkeypatch.setattr(gather, "gather", gathered)
    laptop = hi.doc(hi.t(6), vantage="laptop")
    # The feed still lists it: open, and new REDs of the feed are not the laptop's business.
    board = {**red(at=hi.t(6), vantage="cloud snapshot"), "failures": [], "runs": []}
    board["reasons_detail"].append(hi.reason("lib_ci:beta", "beta: CI failure", repo="beta"))
    calls = feeds(monkeypatch, local=laptop, board=board)
    res = rcv.run(mind, now=hi.t(6))
    assert calls == ["local", "board"] and len(seen) == 1 and not res["error"], res["error"]
    assert only(res["rows"])["listed"] and only(res["rows"])["stage"] != "verified"
    assert "from the published feed for the incidents seen there" in rcv.section(res)
    # The feed no longer lists it: closed. A laptop incident is not the feed's to close.
    calls = feeds(monkeypatch, local=laptop, board=hi.doc(hi.t(6), vantage="cloud snapshot"))
    keep(mind)
    assert only(rcv.run(mind, now=hi.t(6))["rows"])["stage"] == "verified"
    assert calls == ["local", "board"]


def test_the_feed_says_nothing_of_an_incident_the_laptop_saw(mind, tmp_path, monkeypatch):
    go(mind, red(vantage="laptop"), tmp_path)
    ours = only(record(mind))[inc.KEY]
    beta = red(5, project="beta", script="scripts/b.py", error="KeyError: 'z'", at=hi.t(4),
               vantage="cloud snapshot")
    go(mind, beta, tmp_path)
    keep(mind)
    monkeypatch.setattr(gather, "gather", lambda doc, now, cfg, **more: (
        {**{k: v for k, v in doc.items() if k in gather.HEART_KEYS}, "unread": [],
         "observed_at": doc["ts"], "failures": red()["failures"], "runs": [run(1, hi.t(1))]}, {}))
    bare = {k: v for k, v in red(at=hi.t(6)).items() if k not in ("runs", "failures")}
    calls = feeds(monkeypatch, local={**bare, "vantage": "laptop"},
                  board={**bare, "vantage": "cloud snapshot"}, now=hi.t(6))
    res = rcv.run(mind, now=hi.t(6))
    assert calls == ["local", "board"] and not res["error"] and len(res["rows"]) == 2
    recs = {r[inc.KEY]: r["vantages"] for r in record(mind)}
    assert len(recs) == 2 and recs[ours] == ["laptop"]


def test_a_laptop_incident_costs_no_read_of_the_feed_and_an_unread_feed_is_said(
        mind, tmp_path, monkeypatch):
    go(mind, red(vantage="laptop"), tmp_path)
    keep(mind)
    monkeypatch.setattr(gather, "gather", refuse)
    laptop = hi.doc(hi.t(6), vantage="laptop")
    calls = feeds(monkeypatch, local=laptop)
    rcv.run(mind, now=hi.t(6))
    assert calls == ["local"]
    rec = {**only(record(mind)), "vantages": ["published feed"]}
    (mind / inc.JSONL).write_text(json.dumps(rec) + "\n")
    res = rcv.run(mind, now=hi.t(6))
    assert only(res["rows"])["stage"] != "verified"
    assert "the published one could not be read" in rcv.section(res)


def test_a_closed_incident_names_its_open_draft_and_leaves_it(mind, tmp_path):
    go(mind, red(), tmp_path)
    draft = only(drafts(mind))
    assert "Ready to close" not in rcv.section(go(mind, red(), tmp_path))
    text = rcv.section(go(mind, green(hi.t(6), run(1, hi.t(1)), ok(2, hi.t(5))), tmp_path))
    assert text.count(f"  - Ready to close: {draft}\n") == 1 and drafts(mind) == [draft]


# --- around the pass ---------------------------------------------------------------------------

def test_homeostasis_names_no_incident_task_by_itself(mind, tmp_path):
    go(mind, red(), tmp_path)
    path = only(drafts(mind))
    text = (mind / path).read_text()
    key = f"incident:{only(record(mind))[inc.KEY]}"
    assert mwr.key_marked(text, key) and "batch incidents" in text
    named, passed = _batch.pick_generated(mind, {}, set(), 5, {"judge", "glance"})[:2]
    assert path not in [n if isinstance(n, str) else n.get("path") for n in named]
    assert "named by a human only" in dict(p[:2] for p in passed)[path]


def test_annotate_notes_a_change_once_and_moves_nothing(mind, tmp_path):
    go(mind, red(), tmp_path)
    rec = only(record(mind))
    new = inc.annotate(rec, hi.t(5), owner="someone")
    assert (new["owner"], new["stage"]) == ("someone", rec["stage"])
    assert inc.annotate(new, hi.t(6), owner="someone", tasks=[]) == new
    with pytest.raises(inc.IncidentError):
        inc.annotate(rec, hi.t(5), stage="verified")


def test_the_digest_gives_each_row_and_where_it_stands_now(seed, mind, tmp_path, monkeypatch):
    res = go(mind, red(), tmp_path)
    brief = "# Batch\n- brief:\n\n" + rcv.section(res)
    rid = res["rows"][0]["incident"]
    assert _digest.recovery_lines("# Batch\n", mind) == []
    assert _digest.recovery_lines("# Batch\n\n" + rcv.section(
        rcv.run(mind, hold="x", probe=False) | {"rows": []}), mind) == []
    sf.commit(mind)
    sf.git(mind, "push", "-q", "origin", "HEAD:main")
    failed = run(1, hi.t(1))
    go(mind, green(hi.t(6), failed, ok(2, hi.t(5))), tmp_path)
    sf.commit(mind)
    sf.git(mind, "push", "-q", "origin", "HEAD:main")
    sf.git(seed, "fetch", "-q", "origin")

    # No Heart and no network: only the local `origin/main`.
    for where, name in ((_green, "read_heart"), (gather, "gather"), (gather, "published"),
                        (mw, "fetch"), (rcv, "read_heart")):
        monkeypatch.setattr(where, name, refuse)
    lines = _digest.recovery_lines(brief, seed)
    assert lines[0] == "### Recovery" and f"- {rid}: verified, " in "\n".join(lines)
    assert "not in the record on main" in "\n".join(_digest.recovery_lines(brief, None))
    assert "### Recovery" in _digest.build(_brief.parse(brief)["brief"], tmp_path / "s.md", {},
                                           health=lambda *a, **k: {}, mind=seed, record=brief)


def test_a_checkouts_key_is_never_shown_to_a_person(seed, mind, tmp_path, capsys):
    """The digest of 2026-12-23 said "lib_behind:PyAutoArraylaptop and 2 more": the key's
    `@` is stripped from what may be posted, so the words are Heart's and not the key."""
    rows = [hi.behind(r, n) for r, n in (("alpha", 3), ("beta", 2), ("gamma", 2))]
    laptop = hi.doc(hi.t(3), *rows, vantage="laptop")
    laptop["red_reasons"] = [r["text"] for r in rows]
    res = go(mind, laptop, tmp_path)
    rec, words = only(record(mind)), "alpha: 3 commit(s) behind origin (laptop) and 2 more"
    assert "lib_behind:alpha@laptop" in rec["reasons"]          # the stored key stays
    sf.commit(mind)
    sf.git(mind, "push", "-q", "origin", "HEAD:main")
    sf.git(seed, "fetch", "-q", "origin")
    brief = rcv.section(res)
    digest = "\n".join(_digest.recovery_lines("# B\n\n" + brief, seed))
    assert inc.main(["--mind", str(mind)], mind) == 0
    shown = {"brief": brief, "digest": digest, "page": (mind / inc.PAGE).read_text(),
             "batch incidents": capsys.readouterr().out}
    for where, text in shown.items():
        assert words in text and "lib_behind" not in text, (where, text)
    # Nor when it is read from elsewhere, or what is missing is said.
    away = go(mind, green(hi.t(4)), tmp_path)
    blind = go(mind, hi.doc(hi.t(5), vantage="laptop", unobserved=["lib_behind:alpha"]), tmp_path)
    for text in map(rcv.section, (away, blind)):
        assert "alpha: 3 commit(s) behind origin" in text and "lib_behind" not in text, text
    found = _diagnose.diagnose(laptop, {}, [])
    assert "lib_behind" not in _diagnose.render(found, laptop)
    # Nor by a reading that is only tried out: a new count, a new check, an old one.
    def replayed(at, *rows):
        doc = hi.doc(at, *rows, vantage="laptop")
        doc["red_reasons"] = [r["text"] for r in rows]
        (tmp_path / "r.json").write_text(json.dumps(doc))
        capsys.readouterr()
        inc.main(["--mind", str(mind), "--replay", str(tmp_path / "r.json")], mind)
        return capsys.readouterr().out
    out = replayed(hi.t(6), *rows, hi.behind("delta", 4))
    assert "delta: 4 commit(s) behind origin (laptop)" in out and "lib_behind" not in out, out
    clear = hi.doc(hi.t(7), vantage="laptop")
    go(mind, clear, tmp_path)
    assert only(record(mind))["stage"] == "verified"
    out = replayed(hi.t(6), rows[0])
    assert "already verified" in out and "lib_behind" not in out, out
    # The protection is as it was.
    assert _questions.sanitise("ask @someone", 50) == "ask someone"
    assert "@" not in rcv.plain("ask @someone")


def test_a_checkouts_count_is_the_newest_readings(mind, tmp_path):
    for hour, n in ((3, 3), (4, 10)):
        row = hi.behind("alpha", n)
        res = go(mind, {**hi.doc(hi.t(hour), row, vantage="laptop"),
                        "red_reasons": [row["text"]]}, tmp_path)
    text = rcv.section(res)
    assert "alpha: 10 commit(s) behind origin (laptop)" in text and "3 commit" not in text
    assert "10 commit" in only(only(record(mind))["reasons"].values())["text"]


def test_the_watcher_loads_neither_the_pass_nor_the_reader():
    code = ("import sys; sys.path[:0] = [%r, %r]; import _orchestrator, _digest; "
            "print([m for m in ('_recovery', '_diagnose_gather') if m in sys.modules])"
            % (str(BRAIN / "agents" / "faculties" / "sizing"), str(sf.BATCH)))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.stdout.strip() == "[]", out.stderr


ROUTES = {
    "plain": (), "plain, lane pick": ("--green", "pick"),
    "maintenance": ("--maintenance",), "maintenance live": ("--maintenance", "--live"),
    "processes, lane off": ("--processes", "growth=70,homeostasis=30", "--shadow"),
    "processes, lane pick": ("--processes", "growth=70,homeostasis=30", "--green", "pick"),
    "growth, adaptation": ("--processes", "growth=70,adaptation=30", "--campaigns", "tools",
                           "--green", "pick"),
    "adaptation alone": ("--processes", "adaptation=100", "--campaigns", "tools")}


@pytest.mark.parametrize("route", ROUTES)
def test_the_pass_changes_nothing_a_shift_would_run(route, seed, tmp_path, monkeypatch):
    """Tasks, tiers, budgets and the lanes' own drafts, with and without the pass."""
    hold_clock(monkeypatch)
    repos = [f"b{n}" for n in range(5)]
    doc = {**red(project="ws_b", script="scripts/s1.py"), "ts": mb.NOW.isoformat(),
           "observed_at": mb.NOW.isoformat()}
    doc["reasons_detail"] = [hi.reason(f"lib_ci:{r}", f"{r}: CI failure", repo=r, run_url=(
        f"https://github.com/org/{r}/actions/runs/{n + 10}")) for n, r in enumerate(repos)] + \
        doc["reasons_detail"]
    doc["red_reasons"] = [r["text"] for r in doc["reasons_detail"]]
    doc["runs"] += [run(n + 10, hi.t(1), workflow="Tests", repo=r) for n, r in enumerate(repos)]
    out = []
    for name in ("with", "without"):
        home = tmp_path / name / "x"
        home.mkdir(parents=True)
        pa_fx.boards(home.parent)
        m = worktree(seed, home.parent / "wt")
        (m / "goals.md").write_text(pb.GOALS)
        (m / "draft" / "hand.md").write_text(mb.HAND)
        sf.commit(m)
        board, _ = mb._inputs(home)
        boards = ("--board-json", str(board), "--census-json", str(home / "no.json"),
                  "--hygiene-json", str(home / "ledger.jsonl"))
        for turn in (1, 2):                 # the second finds the first one's drafts
            with monkeypatch.context() as mp:
                if name == "without":
                    mp.setattr(_batch, "recovery_pass", lambda *a, **k: ("", ""))
                rc, _, err = compose(m, doc, home, *ROUTES[route], *(
                    boards if route[:5] != "plain" else ()), out=f"brief{turn}.md")
            assert rc == 0, err
            if sf.git(m, "status", "--porcelain").stdout:
                sf.commit(m)
            text = (home / f"brief{turn}.md").read_text().partition("\n## Recovery\n")[0]
            mine = [p for p in drafts(m) if "Source-key: incident:" in (m / p).read_text()]
            # The list of prompts passed over does name the incident's own draft.
            said = [re.sub(r"(Passed over) \(\d+\)", r"\1", x) for x in text.splitlines()
                    if "a Heart incident's task" not in x and x != "- none"]
            out.append(([x.replace(str(home.parent), "") for x in said],
                        _brief.parse(text)["brief"], {
                            p: (m / p).read_text().replace(str(home.parent), "")
                            for p in drafts(m) if p not in mine}))
            assert len(mine) == (name == "with")          # the release failure, and no other
    for a, b in zip(out[:2], out[2:]):
        assert a[0] == b[0]
        assert a[1] == b[1] and a[2] == b[2]


def validation(at, *labels, **more):
    """RED release validation, failing on `labels` ("alpha scripts/a.py"), and the
    YELLOW that Heart gives with it."""
    doc = red(at=at, **more)
    doc["failures"] = [hi.fail(x.split()[1], ERROR, 1, project=x.split()[0]) for x in labels]
    return {**doc, "verdict": "red", "yellow_reasons": [
        f"workspace validation not passing ({len(labels)} failed, cloud#1: {labels[0]})"]}


def about(mind, script):
    return [p for p in drafts(mind) if script in (mind / p).read_text()]


@pytest.mark.parametrize("route", [(), ("--green", "pick"), ("--maintenance",),
                                   ("--processes", "growth=70,homeostasis=30")])
def test_one_failing_script_gets_one_task(mind, tmp_path, route):
    doc = validation(mb.NOW.isoformat(), "alpha scripts/a.py", start=hi.t(1))
    board, _ = mb._inputs(tmp_path)
    boards = ("--board-json", str(board), "--census-json", str(tmp_path / "no.json"),
              "--hygiene-json", str(tmp_path / "ledger.jsonl"))
    for turn in (1, 2):
        rc, _, err = compose(mind, doc, tmp_path, *route, *(
            boards if route and route[0] != "--green" else ()), out=f"b{turn}.md")
        assert rc == 0, err
        found = about(mind, "scripts/a.py")
        assert [Path(p).stem for p in found] == (
            ["maint_script_alpha_scripts_a_py"] if route else [])
        text = (tmp_path / f"b{turn}.md").read_text().partition("## Recovery")[2]
        if route and (turn == 2 or route[0] == "--green"):
            assert f"Task: {found[0]}" in text
        else:
            assert "Task: not filed" in text
        keep(mind)


@pytest.mark.parametrize("where", ["active", "claimed", "draft"])
@pytest.mark.parametrize("route", [("--green", "pick"), ("--maintenance",)])
def test_a_started_incident_task_holds_its_checks(mind, tmp_path, where, route):
    go(mind, red(), tmp_path)                             # Heart gives no YELLOW yet
    mine = only(drafts(mind))
    if where == "active":
        (mind / mine).rename(mind / "active" / Path(mine).name)
        (mind / "active.md").write_text(f"## {Path(mine).stem}\n- prompt: active/\n")
    elif where == "claimed":
        (mind / "active.md").write_text(f"## {Path(mine).stem}\n- prompt: {mine}\n")
    keep(mind)
    doc = validation(mb.NOW.isoformat(), "alpha scripts/a.py")
    board, _ = mb._inputs(tmp_path)
    rc, _, err = compose(mind, doc, tmp_path, *route, *(
        () if route[0] == "--green" else (
            "--board-json", str(board), "--census-json", str(tmp_path / "no.json"),
            "--hygiene-json", str(tmp_path / "ledger.jsonl"))))
    assert rc == 0, err
    text = (tmp_path / "brief.md").read_text()
    lanes = [p for p in about(mind, "scripts/a.py") if p != mine]
    if where == "draft":                                  # nobody works on it: theirs stands
        assert len(lanes) == 1
        assert route[0] != "--green" or f"Ready to close: {mine}" in text
        return
    assert lanes == [] and "which is under way" in text.partition("## Recovery")[0]
    assert "1 cause: 1 claimed." in text.partition("## Recovery")[2]
    assert not [t for t in _brief.tasks_of(_brief.parse(text)["brief"]) if "incident" in t]
    # Another project's script of the same name is not held.
    held = mwr.held_checks(mind, mwr.corpus(mind)[0])
    assert mwr.key_check("script:alpha_workspace/scripts/a.py") in held
    assert mwr.key_check("script:beta/scripts/a.py") not in held


@pytest.mark.parametrize("route", [("--green", "pick"), ("--maintenance",)])
@pytest.mark.parametrize("begun", [True, False])
def test_a_filed_lane_task_is_not_run_beside_a_started_incident_task(mind, tmp_path, route, begun):
    go(mind, red(), tmp_path)
    mine = only(drafts(mind))
    doc = validation(mb.NOW.isoformat(), "alpha scripts/a.py")
    board, _ = mb._inputs(tmp_path)
    more = () if route[0] == "--green" else (
        "--board-json", str(board), "--census-json", str(tmp_path / "no.json"),
        "--hygiene-json", str(tmp_path / "ledger.jsonl"))
    assert compose(mind, doc, tmp_path, *route, *more)[0] == 0
    theirs = only(p for p in about(mind, "scripts/a.py") if p != mine)
    if begun:
        (mind / mine).rename(mind / "active" / Path(mine).name)
    keep(mind)
    assert compose(mind, doc, tmp_path, *route, *more, out="later.md")[0] == 0
    tasks = _brief.tasks_of(_brief.parse((tmp_path / "later.md").read_text())["brief"])
    assert (theirs in tasks) is not begun


def test_a_lane_task_for_one_check_of_several_says_what_it_leaves(mind, tmp_path):
    doc = validation(hi.t(3), "alpha scripts/a.py", "alpha scripts/b.py")
    path = mind / "draft" / "lane.md"
    path.write_text("# x\n\nSource-key: script:alpha/scripts/a.py\n"
                    "<!-- maint-key: script:alpha/scripts/a.py -->\n")
    row = only(go(mind, doc, tmp_path)["rows"])
    assert row["owner"] == "draft/lane.md" and drafts(mind) == ["draft/lane.md"]
    assert row["task"] == "draft/lane.md; not covered: alpha:scripts/b.py"


@pytest.mark.parametrize("both", [True, False])
def test_the_incident_s_own_task_is_replaced_only_by_one_that_covers_it(mind, tmp_path, both):
    names = ["alpha scripts/a.py", *(["alpha scripts/b.py"] if both else [])]
    first = {**validation(hi.t(3), *names), "yellow_reasons": []}
    go(mind, first, tmp_path)
    mine = only(drafts(mind))
    (mind / "draft" / "lane.md").write_text("# x\n\nSource-key: script:alpha/scripts/a.py\n"
                                            "<!-- maint-key: script:alpha/scripts/a.py -->\n")
    row = only(go(mind, validation(hi.t(3), *names), tmp_path)["rows"])
    assert row["ready to close"] == ("" if both else mine)


def test_the_feed_s_other_reds_are_named_under_the_headline():
    feed = {"vantage": "cloud snapshot", "ts": hi.t(3), "reasons_detail": [
        hi.reason("lib_ci:beta", "beta: CI failure"), hi.reason("x:1", "seen here")]}
    text = rcv.section({"at": hi.t(3), "doc": {"verdict": "green", "ts": hi.t(3),
                                               "vantage": "laptop"}, "other": feed, "why": "",
                        "hold": "", "notes": [], "wrote": [], "error": "", "stale": False,
                        "rows": [{"incident": "hi-1", "stage": "diagnosing", "checks": ["c"],
                                  "listed": False, "new": False, "reasons": ["x:1"],
                                  "owner": "o", "next": "n"}]})
    assert "The published feed also lists 1 RED reason with no incident here: beta: CI failure." \
        in text


def test_a_draft_of_an_incident_stops_no_other_finding(mind, tmp_path):
    """Both writers skip a finding that a prompt mentions; an incident's draft quotes
    scripts, so it does not count."""
    script = "alpha/scripts/a.py"
    for key, how in (("incident:hi-1", ""), ("slow:x", "mentions")):
        docs = {"draft/x.md": f"# x\n\nSource-key: {key}\n\n{script} fails\n"}
        assert mwr.match("no_run:x", [script], docs, "")[0] == how
        assert _green._match({"key": "script:x", "bug": "", "file": True, "needles": [script]},
                             docs, "")[0] == how


# --- two places, and what is counted ---------------------------------------------------------

def floor(at, place, red=True):
    """A reading of a RED that is a state, with no run behind it."""
    reasons = [hi.reason("floor:alpha", "alpha: floor 2.0 names a yanked release",
                         repo="alpha")]
    return hi.doc(at, *(reasons if red else ()), vantage=place)


def test_a_state_seen_in_two_places_closes_only_when_both_are_clear(mind, tmp_path, monkeypatch):
    go(mind, floor(hi.t(3), "cloud snapshot"), tmp_path)
    go(mind, floor(hi.t(4), "laptop"), tmp_path)
    keep(mind)
    assert only(record(mind))["vantages"] == ["published feed", "laptop"]
    monkeypatch.setattr(gather, "gather", lambda doc, now, cfg, **more: (
        {**{k: v for k, v in doc.items() if k in gather.HEART_KEYS}, "unread": [],
         "observed_at": doc["ts"], "failures": [], "runs": []}, {}))
    laptop = floor(hi.t(6), "laptop", red=False)

    def later(board):
        calls = feeds(monkeypatch, local=laptop, board=board)
        res = rcv.run(mind, now=hi.t(6), hold="a preview")
        assert calls == ["local", "board"] and not res["error"], res["error"]
        return only(res["rows"]), rcv.section(res)
    row, text = later(floor(hi.t(6), "cloud snapshot"))
    assert row["stage"] != "verified" and "the published feed (it still lists it)" in row["next"]
    assert "Heart is **RED** on the published feed; **GREEN** on the laptop." in text
    row, _ = later(None)
    assert row["stage"] != "verified" and "the published feed (not read)" in row["next"]
    old = inc._stamp(inc._time(hi.t(6)) - dt.timedelta(hours=18))
    row, text = later(floor(old, "cloud snapshot"))
    assert row["stage"] != "verified"
    assert "**RED** on the published feed, 18 h old (stale); **GREEN** on the laptop." in text
    row, text = later(floor(hi.t(6), "cloud snapshot", red=False))
    assert row["stage"] == "verified" and "RED" not in text.split("\n")[2]


def test_an_open_and_a_merged_repair_are_counted_apart(mind, tmp_path):
    def head(**known):
        return rcv.section(go(mind, red(at=hi.t(5), known=known), tmp_path)).split("\n")[2]
    said = head(pull_requests=[pull()])
    assert " 1 cause: 1 repair to merge." in said
    said = head(pull_requests=[pull(merged=hi.t(4))])
    assert " 1 cause: 1 run to start." in said


def test_an_issue_is_in_hand_once_active_md_claims_it(mind, tmp_path):
    issue = {**pull(5), "url": "https://github.com/org/alpha_lib/issues/5", "state": "open"}
    known = {"pull_requests": [], "issues": [issue]}
    (mind / "active.md").write_text(
        "## other\n- issue: https://github.com/org/alpha_lib/issues/55\n")
    res = go(mind, red(known=known), tmp_path, hold="a preview")
    assert only(res["rows"])["kind"] != "claimed"
    (mind / "active.md").write_text(
        "## fix-it\n- issue: https://github.com/org/alpha_lib/issues/5\n")
    row = only(go(mind, red(known=known), tmp_path)["rows"])
    assert row["kind"] == "claimed" and drafts(mind) == []
    assert row["owner"] == "alpha_lib#5" and "active.md names alpha_lib#5" in row["task"]
    assert only(record(mind))["tasks"] == []
    # A mention in another task's block holds it as before, and is not called a claim.
    (mind / "active.md").write_text("## other\n- status: building\n- note: see "
                                    "https://github.com/org/alpha_lib/issues/5\n")
    row = only(go(mind, red(known=known), tmp_path)["rows"])
    assert row["kind"] == "look" and drafts(mind) == [] and row["owner"] == "alpha_lib#5"
    assert "names alpha_lib#5, and lists no task for it" in row["on record"]
    assert "building" not in row["on record"]


def test_only_failing_checks_are_counted_as_failing_now(mind, tmp_path):
    doc = red()
    doc["failures"].append(hi.fail("scripts/b.py", ERROR, 1))
    go(mind, doc, tmp_path)
    rec = only(record(mind))
    assert len(rec["failures"]) == 2
    p = rcv._Pass(mind, doc["ts"], "", SLOT, doc, {}, True, "Heart")
    ask = {"question": "Intended?", "checks": ["x"]}
    p.question(rec, ask, only(rec["tasks"]))
    next(iter(rec["failures"].values()))["state"] = "passed"
    _, line, _ = p.question(rec, ask, only(rec["tasks"]))
    assert "(asked when 2 failed, 1 fail now)" in line


def test_a_refused_draft_leaves_its_place_to_the_next(mind, tmp_path, monkeypatch):
    real, refused = mwr.file_findings, []

    def picky(findings, *a, **k):
        bad = [f for f in findings if len(refused) < 2 and not refused.append(f.key)]
        res = real([f for f in findings if f not in bad], *a, **k)
        return {**res, "skipped": [*res["skipped"], *(
            {"key": f.key, "reason": "refused"} for f in bad)]}
    monkeypatch.setattr(mwr, "file_findings", picky)
    res = go(mind, saved("hi09"), tmp_path)
    assert len(drafts(mind)) == 3
    assert sum(r["task"] == "not filed: refused" for r in res["rows"]) == 2


def test_a_pass_done_again_has_no_new_cap(mind, tmp_path, monkeypatch):
    real, calls = rcv._save, []

    def save(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise inc.IncidentError("main changed")
        return real(*a, **k)
    monkeypatch.setattr(rcv, "_save", save)
    res = go(mind, saved("hi09"), tmp_path)
    assert len(calls) == 2 and not res["error"] and len(drafts(mind)) == 3


def test_the_owner_stands_until_a_new_diagnosis(mind, tmp_path, monkeypatch):
    import _diagnose
    go(mind, red(), tmp_path)
    rec = inc.annotate(only(record(mind)), hi.t(3), owner="delta_lib")
    (mind / inc.JSONL).write_text(json.dumps(rec) + "\n")
    keep(mind)
    monkeypatch.setattr(_diagnose, "diagnose", lambda *a, **k: [])
    assert only(go(mind, red(at=hi.t(4)), tmp_path)["rows"])["owner"] == "delta_lib"
    # A pull request that went away owns nothing.
    rec["owner"] = "alpha_lib#77"
    (mind / inc.JSONL).write_text(json.dumps(rec) + "\n")
    assert only(go(mind, red(at=hi.t(5)), tmp_path)["rows"])["owner"] != "alpha_lib#77"


@pytest.mark.parametrize("deaf", [False, True])
def test_a_slow_fetch_is_asked_to_stop_and_then_killed(mind, tmp_path, monkeypatch, deaf):
    import time
    fake, said = tmp_path / "bin" / "git", tmp_path / "said"
    fake.parent.mkdir()
    trap = "''" if deaf else f"'echo stopped > {said}; exit 1'"
    fake.write_text(f"#!/bin/sh\ntrap {trap} TERM\necho $$ > {tmp_path}/pid\n"
                    "while :; do sleep 0.1; done\n")
    fake.chmod(0o755)
    monkeypatch.setattr(mw, "STOP_S", 1.0)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    began = time.monotonic()
    with pytest.raises(mw.MindWriteError, match="no answer"):
        mw.fetch(mind, timeout=0.5)
    took = time.monotonic() - began
    assert said.exists() is not deaf and (took >= 1.5) is deaf
    with pytest.raises(ProcessLookupError):
        os.kill(int((tmp_path / "pid").read_text()), 0)


# --- verified recovery (phase 6, PyAutoBrain#933) ----------------------------------------------

EP = "autofit_test:scripts/graphical/ep_conformance/ep_laplace.py"


def december(at, *, merged=True, contains=True, checks=None):
    """The 19 December RED read again at `at`: its fix, and the runs begun by then."""
    later, doc = hi.load("hi16", "later.json"), saved("hi16")
    fix = {**later["fixes"][0], "author_role": "member", "files": []}
    fix.update({} if merged else {"merged_at": None})
    name = f"{fix['repo']}#{fix['number']}"
    for r in hi.later_runs("hi16"):
        if r["created_at"] <= at:
            done = r["completed_at"] <= at
            doc["runs"].append({
                **r, "completed_at": r["completed_at"] if done else "",
                "conclusion": r["conclusion"] if done else "",
                "contains_fixes": [name] if r["contains_fixes"] and contains else [],
                "checks": (checks if checks is not None and r["contains_fixes"] else r["checks"])
                if done else {}})
    return {**doc, "ts": at, "observed_at": at, "known": {"pull_requests": [fix]}}


def cleared(doc):
    return {**doc, "verdict": "green", "reasons_detail": [], "red_reasons": [], "failures": [],
            "unobserved": []}


def test_19_december_awaits_validation_and_closes_only_on_the_run_with_the_fix(mind, tmp_path):
    go(mind, december("2026-12-19T03:05:10Z", merged=False), tmp_path)
    assert only(record(mind))["stage"] == "pr-open"
    res = go(mind, december("2026-12-19T10:13:15Z"), tmp_path)
    row = only(res["rows"])
    proof = row["validation"]
    assert row["stage"] == "awaiting-validation" and "Heart still lists it" in row["still open"]
    assert proof["checks"] == [EP] and proof["workflows"] == ["PyAutoHeart/Release Integrate"]
    assert proof["fixes"][0]["commit"] == "9633c900c9" and "9633c900c9" in proof["words"]
    assert proof["who"] == rcv.RELEASE and proof["commands"] == []
    # The brief's own line: this fix alone starts no nightly, so the human is needed.
    line = next(x for x in rcv.section(res).splitlines() if x.startswith("  - Next: "))
    assert "with /release" in line and "only when a release repository has changed" in line
    assert "list autofit_test:" in line and "commit 9633c900c9" in line and row["kind"] == "confirm"
    running = go(mind, december("2026-12-20T02:45:00Z"), tmp_path)
    assert "run 50570731893 has not finished" in only(running["rows"])["still open"]
    assert only(record(mind))["stage"] == "awaiting-validation"
    row = only(go(mind, cleared(december("2026-12-20T03:19:44Z")), tmp_path)["rows"])
    assert row["stage"] == "verified" and "50570731893" in row["next"]
    assert only(record(mind))["resolved_at"] == "2026-12-20T03:19:04Z"


@pytest.mark.parametrize("change, says", [
    ({"contains": False}, "is not shown to contain"),
    ({"checks": {EP: "skipped"}}, "passed with it skipped"),
    ({"checks": {}}, "per-check results are not given"),
    ({"unread": [{"part": "run 1", "why": "failed"}]}, "part of the evidence could not be read"),
    ({"late": 7}, "the evidence is stale")])
def test_what_is_no_proof_leaves_it_open_with_the_reason(mind, tmp_path, change, says):
    go(mind, december("2026-12-19T10:13:15Z"), tmp_path)
    at = "2026-12-20T03:19:44Z"
    doc = cleared(december(at, **{k: v for k, v in change.items() if k in ("contains", "checks")}))
    doc["unread"] = change.get("unread", [])
    now = inc._time(at) + dt.timedelta(hours=change.get("late", 0))
    row = only(go(mind, doc, tmp_path, now=now)["rows"])
    assert row["stage"] == "awaiting-validation" and says in row["still open"]
    notes = [h["why"] for h in only(record(mind))["history"] if h["event"] == "still open"]
    assert says in notes[-1]
    before = len(only(record(mind))["history"])
    go(mind, doc, tmp_path, now=now + dt.timedelta(minutes=5))
    assert len(only(record(mind))["history"]) == before             # said once


def test_the_pass_starts_nothing_that_it_names(mind, tmp_path, monkeypatch):
    go(mind, december("2026-12-19T03:05:10Z", merged=False), tmp_path)
    real, ran = subprocess.run, []
    monkeypatch.setattr(subprocess, "run", lambda cmd, *a, **k: ran.append(cmd) or real(cmd, *a, **k))
    go(mind, december("2026-12-19T10:13:15Z"), tmp_path)
    assert ran and all(str(c[0]).endswith("git") for c in ran)


def test_only_a_repository_s_main_ci_is_said_to_start_by_a_push(mind, tmp_path):
    """Another workflow can run on a schedule only. No single command starts either."""
    def proof(rid, text, **more):
        rec = hi.only(hi.see([], hi.failing(hi.t(9), 1, hi.t(8), hi.fail(
            hi.SCRIPT.partition(":")[2], hi.ATTR, 1)))["records"])
        for r in rec["reasons"].values():
            r.update(id=rid, text=text)
        return rcv.validation(rec)
    own = proof("ws_ci:hub:Smoke", "hub: Smoke failure on main")
    assert own["who"].startswith("the next push to main of hub")
    other = proof("test_failing", "workspace validation not passing (1 failed: alpha a.py)")
    assert "push" not in other["who"] and "own trigger, if it has one" in other["who"]
    for said in (own, other):
        assert "that run's own old commit, so choose a run that has the fix" in said["who"]
        assert said["commands"] == []


def stored(mind):
    return only(record(mind)).get("next")


@pytest.mark.parametrize("doc", [
    lambda: red(), lambda: red(known={"pull_requests": [pull()]}),
    lambda: red(at=hi.t(5), known={"pull_requests": [pull(merged=hi.t(4))]}),
    lambda: {**hi.doc(hi.t(3), hi.behind(), vantage="laptop"), "red_reasons": []}],
    ids=["draft", "open repair", "merged repair", "laptop"])
def test_the_record_holds_the_next_step_of_the_brief(mind, tmp_path, doc):
    res = go(mind, doc(), tmp_path)
    row, held = only(res["rows"]), stored(mind)
    assert f"  - Next: {held['step']}" in rcv.section(res)
    assert (held["kind"], held["facts"]) == (row["kind"], row["on record"]) and held["at"] == doc()["ts"]
    assert not held["task"] or row["task"].startswith(held["task"])


def test_a_repair_that_failed_leaves_its_task_as_the_next_step(mind, tmp_path):
    merged = {"pull_requests": [pull(merged=hi.t(4))]}
    go(mind, red(at=hi.t(5), known=merged), tmp_path)
    assert stored(mind)["kind"] == "confirm" and stored(mind)["task"] == ""
    go(mind, red(2, start=hi.t(6), at=hi.t(7), known=merged), tmp_path)
    assert stored(mind)["kind"] == "name" and stored(mind)["task"] in drafts(mind)
    assert "its task in a shift" in stored(mind)["step"]


# --- every kind of next step (second review of phase 6) ------------------------------------

def _page(mind, at, verdict="red"):
    """The board's own reading of what a pass wrote."""
    sys.path.insert(0, str(BRAIN / "board"))
    import _heart_incidents as page
    (row,) = [i for i in page.collect(mind, {"verdict": verdict, "ts": at, "reasons_detail": []},
                                      inc._time(at), "org")["incidents"] if i["open"]]
    return row


def _ci_red(mind, tmp_path, **more):
    return go(mind, {**red(), **CI_RED, "runs": [run(1, hi.t(1), workflow="Tests", repo="alpha")]},
              tmp_path, **more)


def _lane_draft(mind):
    path = mind / "draft" / "lane.md"
    path.write_text("# Lane task\n\n<!-- maint-key: ci:alpha -->\n")
    return "draft/lane.md"


def _claimed(mind, tmp_path):
    (mind / "active.md").write_text("## lane\n- prompt: draft/lane.md\n"
                                    "- status: building, see #7 `x`\n")
    _lane_draft(mind)
    return _ci_red(mind, tmp_path)


def _picked(mind, tmp_path):
    path = _lane_draft(mind)
    return _ci_red(mind, tmp_path, lane={**lane_result(f"existing {path} (picked)"),
                                         "picks": [path]})


def _look(mind, tmp_path):
    go(mind, red(), tmp_path)
    mine = only(drafts(mind))
    (mind / mine).rename(mind / "active" / Path(mine).name)
    return go(mind, red(), tmp_path)


def _elsewhere(mind, tmp_path):
    go(mind, red(), tmp_path)
    return go(mind, green(hi.t(6), run(1, hi.t(1))), tmp_path)


MERGED = {"pull_requests": [pull(merged=hi.t(4))]}


def _unlisted_pass(mind, tmp_path):
    """The fix is merged, and a passing run that has it does not list the check."""
    go(mind, red(at=hi.t(5), known=MERGED), tmp_path)
    good = run(2, hi.t(6), "success", checks={"alpha:scripts/z.py": "passed"},
               contains_fixes=["alpha_lib#77"])
    return go(mind, green(hi.t(7), run(1, hi.t(1)), good), tmp_path)


#: kind: (a pass that ends in it, is it said in the step or in the record, what it says).
STEPS = {
    "claimed": (_claimed, False, "active.md lists its task as \"building, see 7 x\"."),
    "picked": (_picked, False, f"The brief of {SLOT} names its task. Whether it was launched is not "
               "recorded here."),
    "question": (_unlisted_pass, True, "Restore it, or retire the incident?"),
    "review": (lambda m, t: go(m, red(known={"pull_requests": [pull()]}), t), True,
               "Review and merge alpha_lib#77"),
    "confirm": (lambda m, t: go(m, red(at=hi.t(5), known=MERGED), t), True, "with /release"),
    "elsewhere": (_elsewhere, True, "Run /shift --recovery after Heart's next reading."),
    "file": (lambda m, t: _ci_red(m, t, lane=OFF), True, "--green pick"),
    "look": (_look, True, "Find out whether someone works on it"),
    "name": (lambda m, t: go(m, red(), t), True, "Name its task in a shift."),
    # Its task edits PyAutoMind, which `brief --check` refuses.
    "chat": (lambda m, t: go(m, red(project="PyAutoMind", script="scripts/a.py"), t), True,
             "Do its task in a chat"),
    "start": (lambda m, t: go(m, {**hi.doc(hi.t(3), hi.behind(), vantage="laptop"),
                                  "red_reasons": []}, t), True, "Report only."),
}


def test_every_kind_of_next_step_has_an_entry():
    import inspect
    made = set(re.findall(r'kind, step = "(\w+)"', inspect.getsource(rcv._Pass.row)))
    assert set(STEPS) == set(rcv.KINDS) == made


#: What the record cannot show, so nothing may say it.
BANNED = re.compile(r"(?i)under way|nothing that only you|\byes\b|picks its task|in hand"
                    r"|needs?[_ ](?:you\b|your|the human)|nobody|not needed|as waiting for you|human\"")


@pytest.mark.parametrize("kind", STEPS)
def test_every_step_states_the_record_and_never_that_nobody_is_needed(mind, tmp_path, kind):
    make, step, says = STEPS[kind]
    res = make(mind, tmp_path)
    row, page, text = only(res["rows"]), _page(mind, res["at"]), rcv.section(res)
    assert row["kind"] == kind and f": 1 {rcv.KINDS[kind][0]}." in text
    dated = "s of the pass on 2 Mar 2026"
    assert says in row["next" if step else "on record"] and says in text
    assert says in page["waits" if step else "who"]
    # The page, the Mind's page and the brief all give the stored step.
    held = stored(mind)["step"]
    assert held in page["waits"] and held in page["next"] and dated in page["waits"]
    assert held[:200] in (mind / inc.PAGE).read_text()
    if not step:
        assert held == rcv.SEE == ("See its status above: whether it waits for you is not judged "
                                   "here.")
        assert "Next: See its status in the Record line: whether it waits for you is not" in text
    if row["on record"]:
        assert row["on record"] in page["who"] and dated in page["who"]
        assert f"Record: {row['on record']} (as of {res['at']})" in text
    import _heart_incidents as H
    seen = H.collect(mind, {"verdict": "red", "ts": res["at"], "reasons_detail": []},
                     inc._time(res["at"]), "org")
    for out in (text, json.dumps(res["rows"]), json.dumps(seen), H.section(seen),
                (mind / inc.JSONL).read_text(), (mind / inc.PAGE).read_text()):
        assert not BANNED.search(out), BANNED.search(out)


def test_only_a_task_s_own_block_is_its_claim():
    text = ("## other_task\n- prompt: active/other.md\n- status: wrong\n"
            "- note: active/fix_a.md and /alpha/issues/5\n"
            "## fix-a\n- issue: https://github.com/org/alpha/issues/5\n"
            "- prompt: active/fix_a.md (phase 2)\n- status: PR open\n"
            "## fix_b\n- note: x\n")
    assert mwr.listed("active/fix_a.md", "", text) == (True, "PR open")
    assert mwr.listed("", "alpha#5", text) == (True, "PR open")
    assert mwr.listed("draft/fix_b.md", "", text) == (True, "")
    assert mwr.listed("active/a.md", "alpha#55", text) == mwr.listed("", "", text) == (False, "")
    assert mwr.listed("active/fix_a.md", "", text.partition("## fix-a")[0]) == (False, "")
    assert mwr.started("draft/fix_a.md", text)                        # what is held is as it was


@pytest.mark.parametrize("how", ["claimed", "picked", "name"])
def test_the_checks_that_no_task_covers_are_named(mind, tmp_path, monkeypatch, how):
    """A person's task names one of two failing scripts."""
    path = "draft/theirs.md"
    (mind / path).write_text(f"# Repair\n\n{hi.SCRIPT} fails, not alpha_test:scripts/z.py\n")
    if how == "claimed":
        (mind / "active.md").write_text(f"## theirs\n- prompt: {path}\n- status: building\n")
    import _diagnose
    real = _diagnose.diagnose
    monkeypatch.setattr(_diagnose, "diagnose", lambda *a, **k: [{**d, "repairs": [{
        "match": "known", "how": "names it", "kind": "task", "name": path, "title": "",
        "state": "", "url": "", "author_role": ""}]} for d in real(*a, **k)])
    doc = red()
    doc["failures"].append(hi.fail("scripts/z.py", hi.ATTR, 1))
    row = only(go(mind, doc, tmp_path, lane={**OFF, "picks": [path] * (how == "picked")})["rows"])
    assert len(row["checks"]) == 2 and row["kind"] == how
    assert row["on record"].endswith("No task names alpha:scripts/z.py.")
    assert "alpha:scripts/z.py" in _page(mind, hi.t(3))["who"]


@pytest.mark.parametrize("text, how, says", [
    ("alpha:scripts/a.py and alpha_workspace/scripts/z.py", "", ""),
    ("alpha:scripts/a.py", "", "No task names alpha:scripts/z.py."),
    ("alpha:scripts/a.py, alpha_test:scripts/z.py", "", "No task names alpha:scripts/z.py."),
    ("alpha:scripts/a.py, scripts/z.py", "", "Which checks its task covers is not on record."),
    ("run 1", "names the failing run", "Which checks its task covers is not on record.")])
def test_what_a_task_covers_is_what_it_names(mind, tmp_path, monkeypatch, text, how, says):
    (mind / "draft" / "theirs.md").write_text(f"# Repair\n\n{text}\n")
    import _diagnose
    real = _diagnose.diagnose
    monkeypatch.setattr(_diagnose, "diagnose", lambda *a, **k: [{**d, "repairs": [{
        "match": "known", "how": how or "names it", "kind": "task", "name": "draft/theirs.md",
        "title": "", "state": "", "url": "", "author_role": ""}]} for d in real(*a, **k)])
    doc = red()
    doc["failures"].append(hi.fail("scripts/z.py", hi.ATTR, 1))
    row = only(go(mind, doc, tmp_path)["rows"])
    assert row["on record"] == f"Its task is filed, and active.md does not list it. {says}".strip()


def test_a_check_that_joined_after_the_draft_is_a_gap(mind, tmp_path):
    go(mind, red(), tmp_path)
    mine = only(drafts(mind))
    assert "No task" not in stored(mind)["facts"]
    doc = red()
    doc["failures"].append(hi.fail("scripts/z.py", hi.ATTR, 1))
    row = only(go(mind, doc, tmp_path)["rows"])
    assert only(drafts(mind)) == mine and len(row["checks"]) == 2
    assert row["on record"].endswith("No task names alpha:scripts/z.py.")


@pytest.mark.parametrize("more, keeps", [((), True), (("--shadow",), False)])
def test_a_shadow_brief_stores_no_pick(mind, tmp_path, monkeypatch, more, keeps):
    seen, path = [], _lane_draft(mind)
    monkeypatch.setattr(_batch, "green_lane", lambda *a, **k: {
        **lane_result("(picked)"), "picks": [path], "mode": "pick", "cap": 3, "note": "",
        "hold": "", "closed": []})
    monkeypatch.setattr(rcv, "run", lambda *a, **k: seen.append(k["lane"]) or {
        "doc": {}, "other": {}, "why": "x", "rows": [], "notes": [], "wrote": [], "hold": "",
        "error": "", "stale": False, "at": ""})
    args = argparse.Namespace(heart_json="", at="", out=str(tmp_path / "b.md"), new=SLOT,
                              shadow=bool(more), mind_explicit=True)
    _batch.recovery_pass(mind, args, _batch.green_lane())
    _batch.recovery_pass(mind, argparse.Namespace(**{**vars(args), "out": ""}), _batch.green_lane())
    assert [x["picks"] for x in seen] == [[path] * keeps, []] and seen[0]["findings"]


def test_an_open_question_waits_though_its_task_is_claimed(mind, tmp_path):
    go(mind, saved("hi17"), tmp_path)
    rec = next(r for r in record(mind) if r["stage"] == "awaiting-human")
    (mind / "active.md").write_text(
        f"## {Path(rec['next']['task']).stem}\n- prompt: {rec['next']['task']}\n- status: building\n")
    row = next(r for r in go(mind, saved("hi17"), tmp_path)["rows"] if r["incident"] == rec[inc.KEY])
    assert row["kind"] == "question" and row["next"].startswith("Answer Q")
    assert 'lists its task as "building"' in row["on record"]


def test_an_unstarted_lane_draft_needs_the_human(mind, tmp_path):
    _lane_draft(mind)
    row = only(_ci_red(mind, tmp_path)["rows"])
    assert row["kind"] == "name"
    assert "Name its task in a shift" in _page(mind, hi.t(3))["waits"]


def test_a_check_that_no_run_lists_is_asked_about_once(mind, tmp_path):
    res = _unlisted_pass(mind, tmp_path)
    assert "No later run settles that alone" in _page(mind, res["at"])["over_when"]
    before = [h["event"] for h in only(record(mind))["history"]]
    good = run(2, hi.t(6), "success", checks={"alpha:scripts/z.py": "passed"},
               contains_fixes=["alpha_lib#77"])
    row = only(go(mind, green(hi.t(7), run(1, hi.t(1)), good), tmp_path)["rows"])
    assert row["kind"] == "question"
    assert [h["event"] for h in only(record(mind))["history"]] == before


@pytest.mark.parametrize("change, says, stage", [
    ({"conclusion": "cancelled"}, "did not finish this check, so the repair is not confirmed",
     "awaiting-validation"),
    ({"checks": {hi.SCRIPT: "failed"}, "contains_fixes": ["alpha_lib#77"]},
     "did not hold: run 2, which has it, lists the check as failed", "diagnosing"),
    ({"checks": {hi.SCRIPT: "failed"}}, "not shown to have the repair", "diagnosing")])
def test_only_a_failed_check_in_a_run_with_the_fix_says_it_did_not_hold(
        mind, tmp_path, change, says, stage):
    go(mind, red(at=hi.t(5), known=MERGED), tmp_path)
    for hour in (7, 8):
        res = go(mind, red(at=hi.t(hour), known=MERGED, runs=[run(2, hi.t(6), **change)]), tmp_path)
        assert only(record(mind))["stage"] == stage
        who = _page(mind, res["at"])["who"]
        assert says in who and ("did not hold" in who) is ("did not hold" in says)


def test_a_cancelled_ci_run_is_no_failure_of_the_repair(mind, tmp_path):
    """Here Heart's own reason is the cancelled run."""
    def ci(n, start, word, at):
        doc = {**red(), **CI_RED, "ts": at, "known": MERGED,
               "runs": [run(n, start, word, workflow="Tests", repo="alpha")]}
        doc["reasons_detail"] = [{**CI_RED["reasons_detail"][0], "text": f"alpha: CI {word}",
                                  "run_url": f"https://github.com/org/hub/actions/runs/{n}"}]
        return doc
    go(mind, ci(1, hi.t(1), "failure", hi.t(3)), tmp_path)
    rec = only(record(mind))
    rec = inc.record_fixes(rec, [{"repo": "alpha", "number": 7, "merged_at": hi.t(4)}], hi.t(4))
    (mind / inc.JSONL).write_text(json.dumps(rec) + "\n")
    go(mind, ci(2, hi.t(6), "cancelled", hi.t(7)), tmp_path)
    assert "did not hold" not in stored(mind)["repair"] and "failed again" not in stored(mind)["repair"]
    assert "did not finish" in stored(mind)["repair"]


def test_the_release_text_agrees_with_the_nightly_s_own_gate():
    """A nightly starts on a change in a release repository only, and no test workspace
    is one. If that changes, `RELEASE` must too."""
    sys.path.insert(0, str(BRAIN / "agents" / "conductors" / "release"))
    import activity_gate
    assert not [r for r in activity_gate.RELEASE_RELEVANT_REPOS if r.endswith("_test")]
    assert rcv.RELEASE.startswith("you, by asking for a release rehearsal")
    assert "only when a release repository has changed" in rcv.RELEASE


def test_the_mind_s_page_gives_the_step_of_the_brief(mind, tmp_path):
    row = only(go(mind, red(at=hi.t(5), known=MERGED), tmp_path)["rows"])
    cell = (mind / inc.PAGE).read_text().strip().splitlines()[-1].split("|")[-2].strip()
    assert cell.startswith(f"As of {hi.t(5)} (out of date 24 h later, then run /shift "
                           "--recovery): The fix is merged and not confirmed yet.")
    assert len(cell) <= 600 and row["kind"] == "confirm"
    assert inc.summary({**only(record(mind)), "next": "x"})["next"] == \
        inc.NEXT_STEP["awaiting-validation"]


def test_a_closed_incident_has_no_next_step(mind, tmp_path):
    go(mind, red(), tmp_path)
    go(mind, green(hi.t(6), run(1, hi.t(1)), ok(2, hi.t(5))), tmp_path)
    assert only(record(mind))["stage"] == "verified" and stored(mind) == {}


def test_a_recovery_notes_what_else_ended_and_what_is_still_red(mind, tmp_path):
    other = red(5, project="beta", script="scripts/b.py", error="KeyError: 'z'")
    both = red()
    both["failures"] += other["failures"]
    both["runs"] += other["runs"]
    both["reasons_detail"].append({**other["reasons_detail"][0], "id": "validation_failed:install",
                                   "text": "install verification failed: B"})
    go(mind, both, tmp_path)
    ids = {r[inc.KEY] for r in record(mind)}
    good = run(6, hi.t(5), "success", checks={hi.SCRIPT: "passed", "beta:scripts/b.py": "passed"})
    after = green(hi.t(6), *both["runs"], good)
    after["reasons_detail"] = [hi.reason("lib_ci:gamma", "gamma: CI failure", repo="gamma")]
    after.update(verdict="red", red_reasons=["gamma: CI failure"])
    go(mind, after, tmp_path)
    done = [r for r in record(mind) if r["stage"] == "verified"]
    assert {r[inc.KEY] for r in done} == ids and len(ids) == 2
    for rec in done:
        note = only([h for h in rec["history"] if h["event"] == "recovered"])
        assert note["recovered_with"] == sorted(ids - {rec[inc.KEY]})
        assert note["still_red"] == ["gamma: CI failure"] and note["heart"] == "red"


def test_when_it_began_is_heart_s_and_never_another_incident_s(mind, tmp_path):
    def seen(doc, exact=True):
        doc["reasons_detail"][0].update(first_seen=hi.t(1), first_seen_exact=exact)
        return doc
    go(mind, seen(red()), tmp_path)
    assert only(record(mind))["first_seen"] == {"at": hi.t(1), "exact": True}
    # The same reason over another failure: Heart's log cannot tell the two apart.
    go(mind, seen(red(4, script="scripts/z.py", error="KeyError: 'q'", start=hi.t(4),
                      at=hi.t(5))), tmp_path)
    assert sorted("first_seen" in r for r in record(mind)) == [False, True]


def test_a_unit_test_is_marked_as_one_that_no_run_confirms():
    def proof(script):
        rec = hi.only(hi.see([], hi.failing(hi.t(9), 1, hi.t(8), hi.fail(script, hi.ATTR, 1)))[
            "records"])
        return rcv.validation(rec)["unit_tests"]
    assert proof("tests/test_x.py::test_y") and not proof("scripts/a.py")
