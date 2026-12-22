"""The recovery pass (heart-recovery phase 5, PyAutoBrain#932).

Witness: the eight saved incidents, replayed through a compose with no
Homeostasis share, leave no RED reason without an owner and a next step. Then the
rules: one incident, task and question however often the same RED is seen; no
effect on the launch check; nothing lost and the brief still composed when
GitHub, Heart or the record cannot be used; no write from a preview or into the
shared Mind. Nothing here reads a real Heart, GitHub or Mind.
"""

from __future__ import annotations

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
from _shift_fixtures import BRAIN, _batch
import _brief  # noqa: E402
import _diagnose_gather as gather  # noqa: E402
import _digest  # noqa: E402
import _green  # noqa: E402
import _incidents as inc  # noqa: E402
import _maintain_write as mwr  # noqa: E402
import _mind_writer as mw  # noqa: E402
import _questions  # noqa: E402
import _recovery as rcv  # noqa: E402
import test_batch_maintenance_brief as mb  # noqa: E402
import test_heart_incidents as hi  # noqa: E402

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
    rows = rcv._ROW.findall(body)
    assert rows and all(owner.strip() and step.strip() for *_, owner, step in rows)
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
        if sf.git(mind, "status", "--porcelain").stdout:
            sf.commit(mind)
            sf.git(mind, "push", "-q", "origin", "HEAD:main")
    assert seen[0] == seen[1] == seen[2]
    ids, tasks, questions = seen[0]
    assert len(ids) == len(tasks) == 3 and len(questions) == 2


def test_a_second_pass_in_the_same_worktree_changes_nothing(mind, tmp_path):
    first = go(mind, saved("hi17"), tmp_path)
    before = tree(mind)
    again = go(mind, saved("hi17"), tmp_path)
    assert first["wrote"] and again["wrote"] == [] and tree(mind) == before


def test_a_task_that_went_away_is_said_and_not_filed_again(mind, tmp_path):
    go(mind, red(), tmp_path)
    (mind / only(drafts(mind))).unlink()
    row = only(go(mind, red(), tmp_path)["rows"])
    assert drafts(mind) == [] and "no longer in draft/ or active/" in row["task"]


def test_a_question_is_asked_again_only_when_its_failures_change(mind, tmp_path):
    doc = saved("hi17")
    go(mind, doc, tmp_path)
    first = asked(mind)
    e = first[0]
    text = (mind / "questions.md").read_text()
    # Answered, as `/questions` leaves it: out of Open, with the human's words.
    block = re.search(rf"### {e['id']}\. .*?(?=\n### |\Z)", text, re.S).group(0)
    text = text.replace(block, "").rstrip() + "\n"
    text = text if "\n## Answered" in text else text + "\n## Answered\n"
    head, _, tail = text.partition("\n## Answered\n")
    (mind / "questions.md").write_text(
        f"{head}\n## Answered\n\n{block.rstrip()}\n- answer: a\n- answered: 2026-12-22\n{tail}")
    assert {x["id"]: x["state"] for x in asked(mind)}[e["id"]] == "answered"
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
    rcv._question(p, rec, d, only(rec["tasks"]))
    assert len(asked(mind)) == len(first) + 1


def test_a_changed_question_names_the_open_one_it_replaces(mind, tmp_path):
    doc = saved("hi17")
    go(mind, doc, tmp_path)
    old = asked(mind)[0]
    rid = "hi-" + old["fields"]["gate"][len(rcv.GATE):].rsplit("-", 1)[0]
    rec = next(r for r in record(mind) if r[inc.KEY] == rid)
    rec["failures"]["other|key"] = dict(next(iter(rec["failures"].values())))
    p = rcv._Pass(mind, doc["ts"], "", SLOT, doc, {}, True, "Heart")
    _, line, _ = rcv._question(p, rec, {"question": "Intended?", "checks": ["x"]},
                               only(rec["tasks"]))
    assert f"(Replaces {old['id']}.)" in line


@pytest.mark.parametrize("hold, late, says", [("a preview", 0, "would be asked"),
                                              ("", 3, "")])
def test_a_preview_or_a_stale_reading_asks_nothing_even_with_a_task(mind, tmp_path, hold, late,
                                                                    says):
    doc = red()
    go(mind, doc, tmp_path)
    rec, before = only(record(mind)), tree(mind)
    now = inc._stamp(inc._time(doc["ts"]) + dt.timedelta(days=late))
    p = rcv._Pass(mind, now, hold, SLOT, doc, {}, True, "Heart")
    _, line, _ = rcv._question(p, rec, {"question": "Intended?", "checks": ["x"]},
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
    assert calls == ["local"] and not res["rows"] + res["loose"] + res["notes"]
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


def test_a_local_red_without_ids_is_shown_beside_the_board(mind, monkeypatch):
    local = {"ts": hi.t(3), "verdict": "red", "red_reasons": ["alpha: 3 commit(s) behind origin"]}
    calls = feeds(monkeypatch, local=local, board=green(hi.t(3)))
    res = rcv.run(mind, now=hi.t(3))
    assert calls == ["local", "board"]
    row = only(res["loose"])
    assert "behind origin" in row["reason"] and row["owner"] and row["next"]
    assert record(mind) == []


def test_an_old_local_reading_yields_to_a_newer_board(monkeypatch):
    old = {"ts": hi.t(1), "verdict": "green"}
    now = inc._time(hi.t(20))
    feeds(monkeypatch, local=old, board=green(hi.t(19)))
    assert [d["ts"] for d in rcv.read_heart("", now)[0]] == [hi.t(19)]
    feeds(monkeypatch, local=old)
    assert rcv.read_heart("", now)[0] == [old]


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
    assert body.count("**No incident**") == len(doc["reasons_detail"])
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
    for op in inc.ops([rec], [rec[inc.KEY]], [], ""):
        rcv._apply(other, op)
    sf.commit(other, name)
    sf.git(other, "push", "-q", "origin", "HEAD:main")


def test_the_record_that_changed_on_main_is_read_again_once(seed, mind, tmp_path, monkeypatch):
    go(mind, red(), tmp_path)
    sf.commit(mind)
    sf.git(mind, "push", "-q", "origin", "HEAD:main")
    theirs = inc.annotate(only(record(mind)), hi.t(4), issues=["org/hub#9"])
    real, times = rcv._save, []

    def save(*a):
        if len(times) < limit:
            times.append(1)
            rec = {**theirs, "issues": [f"org/hub#{limit}{len(times)}"]}
            push_row(seed, tmp_path, f"o{limit}{len(times)}", rec)
        return real(*a)
    monkeypatch.setattr(rcv, "_save", save)
    limit = 1
    newer = red(2, start=hi.t(4), at=hi.t(5))
    res = go(mind, newer, tmp_path)
    assert any("read again, pass redone" in n for n in res["notes"]) and not res["error"]
    rec = only(record(mind))
    assert rec["issues"] == ["org/hub#11"]                     # theirs kept
    assert "2" in json.dumps(rec["failures"])                  # and ours added
    times.clear()
    limit = 9
    before = (mind / inc.JSONL).read_text()
    res = go(mind, red(3, start=hi.t(6), at=hi.t(7)), tmp_path)
    assert len(times) == 2 and any("NOT written, twice" in n for n in res["notes"])
    assert (mind / inc.JSONL).read_text() == before and res["rows"][0]["next"]


def test_rows_others_pushed_survive_a_write_from_an_older_worktree(seed, mind, tmp_path):
    first = worktree(seed, tmp_path / "first")
    go(first, red(5, project="beta", script="scripts/b.py", error="KeyError: 'z'"), tmp_path)
    theirs = only(record(first))[inc.KEY]
    sf.commit(first)
    sf.git(first, "push", "-q", "origin", "HEAD:main")
    go(mind, red(), tmp_path)
    assert theirs in {r[inc.KEY] for r in record(mind)} and len(record(mind)) == 2
    assert theirs in (mind / inc.PAGE).read_text()


def test_a_main_that_cannot_be_fetched_is_not_written_over(mind, tmp_path, monkeypatch):
    monkeypatch.setattr(mw, "fetch", refuse)
    before = tree(mind)
    res = go(mind, red(), tmp_path)
    assert "record on main could not be read" in rcv.section(res) and tree(mind) == before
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
    assert "alpha_lib#77" in row["other"] and row["owner"] != "alpha_lib#77" and drafts(theirs)


def test_a_repair_in_hand_ends_when_it_closes_unmerged_or_does_not_work(seed, tmp_path):
    a, b = (worktree(seed, tmp_path / n) for n in ("a", "b"))
    for m in (a, b):
        go(m, red(known={"pull_requests": [pull()]}), tmp_path)
    row = only(go(a, red(at=hi.t(4)), tmp_path)["rows"])       # in no list any more
    assert row["stage"] == "diagnosing" and only(record(a))["fixes"] == [] and drafts(a)
    merged = {"pull_requests": [pull(merged=hi.t(4))]}
    row = only(go(b, red(at=hi.t(5), known=merged), tmp_path)["rows"])
    assert row["stage"] == "awaiting-validation" and "Nothing re-runs by itself" in row["next"]
    row = only(go(b, red(2, start=hi.t(6), at=hi.t(7), known=merged), tmp_path)["rows"])
    assert row["stage"] == "diagnosing" and "alpha_lib#77" != row["owner"]


def test_a_failure_the_keep_green_lane_files_is_left_to_it(mind, tmp_path):
    doc = saved("hi13")
    row = only(go(mind, doc, tmp_path)["rows"])
    assert row["owner"] == "the keep-Heart-green lane" and drafts(mind) == []
    key = re.search(r"key `(.+?)`", row["task"]).group(1)
    path = mind / "draft" / "bug" / "alpha" / "lane.md"
    path.parent.mkdir(parents=True)
    path.write_text(f"# Lane task\n\n<!-- maint-key: {key} -->\n")
    row = only(go(mind, doc, tmp_path)["rows"])
    assert row["owner"] == "draft/bug/alpha/lane.md" and only(drafts(mind)) == row["owner"]


def test_an_active_task_that_names_the_failure_owns_it(mind, tmp_path, monkeypatch):
    path = mind / "active" / "their_repair.md"
    path.write_text("# Repair\n")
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
    assert "under way" in row["next"]


def test_naming_a_run_with_several_incidents_names_none_of_them(mind, tmp_path):
    doc = red(known={"pull_requests": [{**pull(), "body": "Repairs run 1"}]})
    doc["failures"].append(hi.fail("scripts/z.py", "KeyError: 'q'", 1))
    rows = go(mind, doc, tmp_path)["rows"]
    assert len(rows) == 2 == len(drafts(mind))
    assert all(r["owner"] != "alpha_lib#77" and "alpha_lib#77" in r["other"] for r in rows)


def test_an_incident_s_own_draft_never_owns_its_neighbour(mind, tmp_path, monkeypatch):
    go(mind, red(), tmp_path)
    mine = only(drafts(mind))
    p = rcv._Pass(mind, hi.t(3), "", SLOT, red(), {}, True, "Heart")
    found = {"repairs": [{"match": "known", "how": "names the check", "kind": "task",
                          "name": mine, "author_role": ""}]}
    assert p.repairs(found) == ([], "", [])


def test_a_laptop_checkout_and_stale_evidence_get_no_task(seed, tmp_path):
    for iid, owner in (("hi12", "the laptop"), ("hi02", "Heart")):
        m = worktree(seed, tmp_path / iid)
        row = only(go(m, saved(iid), tmp_path)["rows"])
        assert row["owner"] == owner and drafts(m) == [] and asked(m) == []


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
    assert rcv.digest_lines("# Batch\n", mind) == []
    assert rcv.digest_lines("# Batch\n\n" + rcv.section(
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
    lines = rcv.digest_lines(brief, seed)
    assert lines[0] == "### Recovery" and f"- {rid}: verified." in "\n".join(lines)
    assert "could not be read" in "\n".join(rcv.digest_lines(brief, None)) or \
        res["rows"][0]["stage"] in "\n".join(rcv.digest_lines(brief, None))
    assert "### Recovery" in _digest.build(_brief.parse(brief)["brief"], tmp_path / "s.md", {},
                                           health=lambda *a, **k: {}, mind=seed, record=brief)


def test_the_watcher_loads_neither_the_pass_nor_the_reader():
    code = ("import sys; sys.path[:0] = [%r, %r]; import _orchestrator, _digest; "
            "print([m for m in ('_recovery', '_diagnose_gather') if m in sys.modules])"
            % (str(BRAIN / "agents" / "faculties" / "sizing"), str(sf.BATCH)))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.stdout.strip() == "[]", out.stderr
