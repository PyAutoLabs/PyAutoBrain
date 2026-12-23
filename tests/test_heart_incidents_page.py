"""Heart incidents on the Homeostasis page (heart-recovery phase 6, PyAutoBrain#933).

The page says only what the incident record and Heart's published reading show. The
record's rows are made by `_incidents` itself, on made-up projects. The 19 December
witness is replayed through the recovery pass in `test_heart_recovery.py`.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "board"))
import _homeostasis_activity as A  # noqa: E402
import _theme  # noqa: E402
import _heart_incidents as H  # noqa: E402
import test_heart_incidents as hi  # noqa: E402
from _shift_fixtures import _batch  # noqa: E402,F401
import _incidents as inc  # noqa: E402

RUN = "https://github.com/org/hub/actions/runs/{}"
BOARDS = {"brain": "https://o.github.io/PyAutoBrain/"}
NOW = hi.t(12)


def reason(n=1, **more):
    return hi.reason("validation_failed:integrate", "release validation FAILED (stage integrate)",
                     **{"run_url": RUN.format(n), "first_seen": hi.t(2), "first_seen_exact": True,
                        **more})


def ci(repo="beta", **more):
    return hi.reason(f"lib_ci:{repo}", f"{repo}: CI failure", repo=repo, workflow="Tests",
                     run_url=f"https://github.com/org/{repo}/actions/runs/9", **more)


def heart(*reasons, at=hi.t(11), verdict="", **more):
    return {"verdict": verdict or ("red" if reasons else "green"), "ts": at,
            "vantage": "cloud snapshot", "reasons_detail": list(reasons), "unobserved": [], **more}


def incident(n=1, script="scripts/a.py", *, why=None, **more):
    """An incident as the pass records one: opened, and looked at once."""
    run = hi.run(n, hi.t(1), url=RUN.format(n))
    doc = hi.doc(hi.t(3), why or reason(n), failures=[hi.fail(script, hi.ATTR, n)], runs=[run],
                 **more)
    return inc.move(hi.only(hi.see([], doc)["records"]), "diagnosing", hi.t(3), "first look")


def told(rec, step="Read the failing run.", kind="start", task="", at=hi.t(11), **more):
    """`rec` with the next step as the recovery pass stores it."""
    return {**rec, "next": {"step": step, "kind": kind, "task": task, "at": at, "claim": "",
                            "human": kind not in ("claimed", "picked"), "repair": "", **more}}


def fixed(rec, merged=hi.t(6), number=7):
    fix = {"repo": "alpha", "number": number, "merged_at": merged, "merge_commit": "abcdef1234567"}
    rec = inc.record_fixes(rec, [fix], hi.t(7), f"alpha#{number}")
    return inc.move(rec, "awaiting-validation" if merged else "pr-open", hi.t(7), "its repair")


def over(rec):
    good = hi.ok(2, hi.t(8), contains_fixes=True, url=RUN.format(2))
    return inc.move(rec, "verified", hi.t(10), "passed in run 2", runs=[good])


def mind(tmp_path, *records, text=None):
    folder = tmp_path / "PyAutoMind" / "batches"
    (folder / "incidents").mkdir(parents=True, exist_ok=True)
    if records or text is not None:
        (folder / "incidents" / "incidents.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in records) + (text or ""))
    return folder.parent


def see(home, doc, now=NOW):
    return H.collect(home, doc, inc._time(now), "org")


def words(markup):
    return " ".join(re.sub(r"<[^>]+>", " ", markup).replace("&#x27;", "'").split())


def answers(data):
    """{question: its lines as text}."""
    return {a["question"]: " | ".join(f"{x['lead']}: {x['text']}" for x in a["lines"])
            for a in data["answers"]}


def draw(data, tmp_path, now=NOW):
    whole = {**A.collect(tmp_path / "PyAutoMind", lambda e: None, inc._time(now)), "incidents": data}
    A.write(whole, tmp_path / "_site", _theme, org="org", repo="PyAutoBrain", boards=BOARDS,
            address="PyAutoBrain/homeostasis/")
    page = tmp_path / "_site" / "homeostasis"
    return ((page / "index.html").read_text(), (page / H.PAGE).read_text(),
            json.loads((page / "activity.json").read_text()))


# --- the five questions ------------------------------------------------------------------

def test_the_questions_come_in_order_and_each_is_answered(tmp_path):
    data = see(mind(tmp_path, incident()), heart(reason(), ci()))
    assert tuple(a["question"] for a in data["answers"]) == H.QUESTIONS
    said = answers(data)
    assert "a.py in alpha. Cause not known yet." in said[H.QUESTIONS[0]]
    assert "beta: CI failure: Unowned" in said[H.QUESTIONS[0]]
    assert "Not yet." in said[H.QUESTIONS[1]] and "Nobody yet. Run /shift --recovery" in said[H.QUESTIONS[1]]
    assert "Run /shift --recovery" in said[H.QUESTIONS[3]]
    assert "hub/Integrate must finish and list alpha:scripts/a.py as passed" in said[H.QUESTIONS[4]]
    index, _, feed = draw(data, tmp_path)
    at = [index.index(q) for q in H.QUESTIONS]
    assert at == sorted(at) and index.index('id="heart-incidents"') < index.index('id="history"')
    assert "https://github.com/org/beta/actions/runs/9" in index
    assert feed["heart_incidents"] == data and feed["schema_version"] == 1


def test_no_reason_is_unowned_when_an_incident_has_it_and_one_is_when_none_has(tmp_path):
    home = mind(tmp_path, incident())
    owned, bare = see(home, heart(reason(), ci()))["reasons"]
    assert (owned["owner"], bare["owner"]) == ("owned", "unowned")


def test_the_same_words_over_a_newer_run_are_not_called_owned(tmp_path):
    data = see(mind(tmp_path, incident()), heart(reason(5)))
    assert data["reasons"][0]["owner"] == "unread run"
    assert "a newer run that no recovery pass has read" in answers(data)[H.QUESTIONS[0]]
    assert "/shift --recovery" in answers(data)[H.QUESTIONS[3]]


def test_a_run_by_its_api_address_is_that_run(tmp_path):
    """Heart gives the CI of a repository by the API address of its run."""
    api = "https://api.github.com/repos/org/hub/actions/runs/{}"
    rec = incident(why=reason(run_url=api.format(1)))
    row = see(mind(tmp_path, rec), heart(reason(run_url=api.format(1))))["reasons"][0]
    assert (row["owner"], row["run"]) == ("owned", RUN.format(1))
    row = see(mind(tmp_path, rec), heart(reason(run_url=api.format(5))))["reasons"][0]
    assert row["owner"] == "unread run" and "a newer run" in row["words"]
    row = see(mind(tmp_path, rec), heart(reason(run_url="https://evil.example/1")))["reasons"][0]
    assert row["owner"] == "unread run" and "cannot use" in row["words"]


def test_an_odd_row_costs_only_itself(tmp_path):
    odd = incident(3, "scripts/b.py", why=reason(3))
    odd["history"].append({"at": hi.t(4), "event": "fixes", "fixes": 5})
    data = see(mind(tmp_path, told(incident()), odd), heart(reason(), ci()))
    assert data["status"] == "read" and [i["title"] for i in data["incidents"]] == ["a.py in alpha"]
    assert data["record"]["status"] == "partial"
    assert "One incident on record could not be shown" in answers(data)[H.QUESTIONS[1]]
    assert [r["owner"] for r in data["reasons"]] == ["owned", "unknown"]


def test_a_laptop_only_red_is_said_to_be_one(tmp_path):
    behind = hi.behind()
    data = see(mind(tmp_path), heart(behind))
    assert "a checkout on the laptop, and not about the code on main" in answers(data)[H.QUESTIONS[0]]
    rec = hi.only(hi.see([], hi.doc(hi.t(3), behind, vantage="laptop"))["records"])
    data = see(mind(tmp_path, rec), heart())
    assert "Seen on the laptop only" in answers(data)[H.QUESTIONS[0]]


def test_who_has_it_follows_the_record(tmp_path):
    home = mind(tmp_path)
    for path in ("active/fix_a.md", "draft/x.md"):
        (home / path).parent.mkdir()
        (home / path).write_text("# Fix a\n")
    (home / "active.md").write_text("## fix_a\n- prompt: active/fix_a.md\n")

    def who(rec):
        return see(mind(tmp_path, rec), heart(reason()))["incidents"][0]
    waiting = who(fixed(incident(), merged=None))
    assert waiting["who"].startswith("The repair alpha#7 was open when last checked")
    begun = who(told(incident(), "Its task is under way.", "claimed", "active/fix_a.md"))
    assert begun["who"] == "Yes. Its task is under way." and begun["needs_you"] is False
    assert begun["tasks"][0]["url"].endswith("/blob/main/active/fix_a.md")
    assert who(told(incident(), kind="name", task="draft/x.md"))["who"].startswith("Not yet.")


# --- the next step is the pass's own (review items 1 and 2) ----------------------------------

def test_a_merged_repair_that_did_not_hold_is_not_done(tmp_path):
    rec = inc.move(fixed(incident()), "diagnosing", hi.t(9), "it still fails")
    data = see(mind(tmp_path, told(rec, repair="The repair alpha#7 did not hold.")), heart(reason()))
    said = answers(data)
    assert "The repair alpha#7 did not hold. Not yet." in said[H.QUESTIONS[1]]
    # Without the pass's word for it, the page does not claim it.
    said = answers(see(mind(tmp_path, told(rec)), heart(reason())))
    assert "alpha#7 is merged, and no run has confirmed it." in said[H.QUESTIONS[1]]
    assert "did not hold" not in said[H.QUESTIONS[1]]


def test_what_waits_is_what_the_pass_said_with_its_time(tmp_path):
    def waits(rec):
        return see(mind(tmp_path, rec), heart(reason()))["incidents"][0]
    dated = "As of the pass on 2 Mar 2026, 11:00 UTC: "
    assert waits(told(incident(), "Fix the red CI."))["waits"] == dated + "Fix the red CI."
    asked = inc.move(incident(), "awaiting-human", hi.t(4), "asked", question="Q3: Intended?")
    assert waits(told(asked, "Answer Q3 (/questions)."))["waits"] == \
        dated + "Answer Q3 (/questions). Q3: Intended?"
    for old in (incident(), {**incident(), "next": "x"}, {**incident(), "next": {"step": "x"}},
                told(incident(), step=""), fixed(incident()), told(incident(), at="")):
        row = waits(old)
        assert row["waits"] == "The next step is not on record. Run /shift --recovery in a chat."
        assert row["needs_you"] is True
    # Neither a missing flag nor a kind that this version does not know frees the human.
    for odd in ({"human": None}, {"kind": "new"}, {"kind": None}):
        assert waits(told(incident(), **{"kind": "picked", **odd}))["needs_you"] is True


@pytest.mark.parametrize("kind, task, claim, active, why", [
    ("claimed", "active/gone.md", "", "## gone\n", "its task is no longer at active/gone.md"),
    ("claimed", "active/fix_a.md", "", "", "active.md no longer claims its task"),
    ("claimed", "", "alpha#5", "/alpha/issues/55\n", "active.md no longer claims its task"),
    ("name", "active/fix_a.md", "", "## fix_a\n", "active.md claims its task now"),
    ("claimed", "active/fix_a.md", "", "## fix_a\n", ""),
    ("claimed", "", "alpha#5", "/alpha/issues/5\n", "")])
def test_a_step_whose_task_moved_is_out_of_date(tmp_path, kind, task, claim, active, why):
    rec = told(incident(), "Its task is under way.", kind, task, claim=claim)
    home = mind(tmp_path, rec)
    (home / "active").mkdir()
    (home / "active" / "fix_a.md").write_text("# Fix a\n")
    (home / "active.md").write_text(active)
    row = see(home, heart(reason()))["incidents"][0]
    assert row["needs_you"] is bool(why)
    if why:
        assert f"is out of date: {why}. Run /shift --recovery in a chat." in row["waits"]
        assert "under way" not in row["who"] + row["waits"]


def test_a_day_old_pass_no_longer_says_that_someone_else_acts(tmp_path):
    def row(kind, now, doc):
        rec = told(incident(), "x", kind, claim="")
        return see(mind(tmp_path, rec), doc, now)["incidents"][0]
    late = hi.t(12, day=3)
    live = heart(reason(), at=hi.t(11, day=3))
    assert row("picked", hi.t(12), heart(reason()))["needs_you"] is False
    old = row("picked", late, live)
    assert old["needs_you"] is True and "over 24 h ago, and Heart is not GREEN" in old["waits"]
    assert row("picked", late, None)["needs_you"] is True           # Heart unknown is not GREEN
    assert row("picked", late, heart(at=hi.t(11, day=3)))["needs_you"] is False
    assert "As of the pass on 2 Mar" in row("start", late, live)["waits"]


# --- awaiting validation -------------------------------------------------------------------

def test_a_merged_fix_waits_for_a_named_run(tmp_path):
    rec = fixed(incident())
    inc._log(rec, hi.t(9), "still open", why="run 2 has not finished")
    data = see(mind(tmp_path, rec), heart(reason()))
    said = answers(data)
    assert "is merged, and no run has confirmed it" in said[H.QUESTIONS[1]]
    assert "must contain alpha#7 (commit abcdef1234)" in said[H.QUESTIONS[4]]
    assert "Still open because run 2 has not finished." in said[H.QUESTIONS[4]]
    assert "<code>" not in H.section(data)                          # no one command starts it
    assert data["last_recovery"]["incident"] is None


def test_a_unit_test_cannot_be_confirmed_and_the_page_says_so(tmp_path):
    unit = incident(script="tests/test_x.py::test_y")
    said = answers(see(mind(tmp_path, unit), heart(reason())))[H.QUESTIONS[4]]
    assert "cannot be confirmed until library CI publishes which tests passed" in said
    said = answers(see(mind(tmp_path, incident()), heart(reason())))[H.QUESTIONS[4]]
    assert "library CI publishes" not in said


# --- verdict and record disagree -------------------------------------------------------------

def test_green_with_an_open_incident_and_red_with_all_closed_are_both_said(tmp_path):
    data = see(mind(tmp_path, fixed(incident())), heart())
    assert data["headline"] == "Heart is GREEN" and "One incident is open." in data["detail"]
    assert "It is not: Heart says GREEN" in answers(data)[H.QUESTIONS[0]]
    data = see(mind(tmp_path, over(fixed(incident()))), heart(reason()))
    assert data["headline"] == "Heart is RED" and "No incident is open." in data["detail"]
    assert data["reasons"][0]["owner"] == "unowned"
    assert "a closed incident (a.py in alpha) dealt with" in answers(data)[H.QUESTIONS[0]]


def test_nothing_open_shows_the_last_recovery_with_its_cause_fix_and_time(tmp_path):
    rec = fixed(incident())
    rec = inc.annotate(rec, hi.t(7), cause={"text": "a renamed method", "status": "established"})
    data = see(mind(tmp_path, over(rec)), heart())
    assert data["answers"] == [] and data["open"] == []
    text = data["last_recovery"]["words"]
    assert "Cause (established): a renamed method. Fixed by alpha#7." in text
    assert "about 6 h (approximate)" in text                      # opened 03:00, passed 08:30
    rec["first_seen"] = {"at": hi.t(2), "exact": True}
    assert "6 h (measured)" in see(mind(tmp_path, over(rec)), heart())["last_recovery"]["words"]
    rec["first_seen"]["exact"] = False
    assert "(approximate)" in see(mind(tmp_path, over(rec)), heart())["last_recovery"]["words"]
    index, *_ = draw(data, tmp_path)
    assert "The last recovery." in index and "Why is Heart RED?" not in index


def test_a_retired_incident_is_no_recovery(tmp_path):
    rec = inc.move(incident(), "retired", hi.t(9), "the script is gone", retired_by="Ada")
    assert see(mind(tmp_path, rec), heart())["last_recovery"]["incident"] is None


# --- unknown is never healthy ------------------------------------------------------------------

@pytest.mark.parametrize("doc, says", [
    (None, "published board could not be read"), ({"ts": hi.t(11)}, "gives no verdict"),
    ({"verdict": "green"}, "has no time"), (["x"], "could not be read"),
    (heart(verdict="splendid"), "gives no verdict")])
def test_a_heart_that_cannot_be_read_is_unknown(tmp_path, doc, says):
    data = see(mind(tmp_path), doc)
    assert data["headline"] == "Heart's verdict is unknown" and says in data["detail"]
    assert data["heart"]["verdict"] == "" and "GREEN" not in H.section(data)


@pytest.mark.parametrize("at", [hi.t(5), hi.t(13)])
def test_a_reading_that_is_old_or_from_the_future_is_out_of_date(tmp_path, at):
    data = see(mind(tmp_path), heart(at=at))
    assert data["heart"]["status"] == "stale"
    assert data["headline"] == "Heart last said GREEN, and that is out of date"
    data = see(mind(tmp_path), heart(ci(), at=at))
    assert data["impact"]["words"].startswith("Unknown")


def test_no_record_an_unreadable_one_and_no_mind_are_told_apart(tmp_path):
    data = see(mind(tmp_path), heart())
    assert "no incident has been recorded yet" in data["last_recovery"]["words"]
    assert data["reasons"] == [] and data["record"]["status"] == "none"
    empty = see(mind(tmp_path, text=""), heart(reason()))
    assert empty["record"]["status"] == "unknown" and "it is empty" in empty["detail"]
    assert "No incident is open" not in empty["detail"]
    broken = see(mind(tmp_path, text="{nonsense\n"), heart(reason()))
    assert broken["reasons"][0]["owner"] == "unknown"
    assert "Whether an incident is open is unknown" in broken["detail"]
    assert "Not all known: 1 row of the incident record" in answers(broken)[H.QUESTIONS[3]]
    assert "No incident is open" not in H.section(broken)
    partial = see(mind(tmp_path, over(fixed(incident())), text="{nonsense\n"), heart())
    assert "unknown" in partial["detail"] and partial["record"]["status"] == "partial"
    gone = see(tmp_path / "nowhere", heart())
    assert "PyAutoMind was not there" in gone["detail"] and "No incident" not in gone["detail"]


def test_a_fault_costs_the_section_and_not_the_page(tmp_path, monkeypatch):
    monkeypatch.setattr(H._Read, "heart", lambda self: 1 / 0)
    data = see(mind(tmp_path, incident()), heart(reason()))
    assert data["status"] == "unknown" and "unknown" in H.section(data)
    monkeypatch.setattr(H, "section", lambda data: 1 / 0)
    monkeypatch.setattr(H, "render_page", lambda *a: 1 / 0)
    index, timeline, _ = draw(data, tmp_path)
    assert "Unknown: they could not be drawn" in index and 'id="history"' in index
    assert "Unknown" in timeline


def test_the_section_stands_when_the_shift_records_cannot_be_read(tmp_path):
    data = see(mind(tmp_path, incident()), heart(reason()))
    A.write({"generated": inc._time(NOW), "error": "OSError", "incidents": data}, tmp_path / "s",
            _theme, org="org", repo="PyAutoBrain", boards=BOARDS, address="x/homeostasis/")
    folder = tmp_path / "s" / "homeostasis"
    assert "Why is Heart RED?" in (folder / "index.html").read_text()
    assert (folder / H.PAGE).is_file()
    assert json.loads((folder / "activity.json").read_text())["heart_incidents"]["open"]


# --- since, and impact ---------------------------------------------------------------------------

def test_since_says_measured_only_when_heart_does(tmp_path):
    assert "since 2 Mar 2026, 02:00 UTC, 9 h (measured)" in see(
        mind(tmp_path), heart(reason()))["detail"]
    assert "about 9 h (approximate)" in see(
        mind(tmp_path), heart(reason(first_seen_exact=False)))["detail"]
    # One reason whose start is not known: the oldest that is known is no longer sure.
    assert "(approximate)" in see(mind(tmp_path), heart(reason(), ci()))["detail"]
    assert "does not say since when" in see(mind(tmp_path), heart(ci()))["detail"]


def test_impact_is_the_ship_gate_s_rule_and_no_wider(tmp_path):
    def space(repo):
        return {**ci(repo), "id": f"ws_ci:{repo}:Smoke", "key": "ws_ci",
                "text": f"{repo}: Smoke failure on main"}

    def said(*reasons, **more):
        return see(mind(tmp_path), heart(*reasons, **more))["impact"]
    both = said(reason(), ci("beta"), ci("gamma"))
    assert both["red_main_ci"] == ["beta", "gamma"]
    assert "blocks shipping a change to beta and gamma, or to a library that they are built on. " \
           "Other repositories are not blocked by this." in both["words"]
    # Heart's graph holds libraries only, so nothing answers for a workspace but itself.
    alone = said(space("beta_ws"))
    assert "blocks only a change to that workspace: beta_ws." in alone["words"]
    assert "built on" not in alone["words"]
    mixed = said(ci("beta"), space("beta_ws"))["words"]
    assert "a change to beta, or to a library that it is built on. RED CI in a workspace" in mixed
    assert "blocks shipping in none of them" in said(reason())["words"]
    for words_ in (both["words"], alone["words"], said(reason())["words"]):
        assert "leaves out CI in organ, developer and other repositories" in words_
        assert "except in those that Heart does not watch" in words_    # `gate_deferred`
    assert said(hi.behind("beta"))["red_main_ci"] == []             # a repository, but not its CI
    old = {"reasons_detail": None, "verdict": "red"}               # an older feed, without ids
    assert "a library that it is built on" in said(
        **old, red_reasons=["beta: CI failure"])["words"]
    assert "only a change to that workspace: beta" in said(
        **old, red_reasons=["beta: Smoke failure on main"])["words"]
    unsure = said(reason(), unobserved=["lib_ci:delta", "lib_dirty:beta"])
    assert unsure["unknown_main_ci"] == ["delta"] and "does not cover the main CI of delta" in \
        unsure["words"]
    assert said()["words"] == ""


def test_red_without_a_reason_is_unknown_and_not_silent(tmp_path):
    data = see(mind(tmp_path), heart(verdict="red"))
    said = answers(data)
    assert tuple(said) == H.QUESTIONS and all("Unknown: Heart gives no reason" in x
                                              for x in said.values())
    assert data["impact"]["words"].startswith("Unknown: Heart gives no reason")
    assert "/shift --recovery" in said[H.QUESTIONS[3]]


# --- the timeline page, and hostile text -----------------------------------------------------------

def test_the_timeline_tells_every_incident_from_detection_to_its_end(tmp_path):
    done, live = over(fixed(incident())), incident(3, "scripts/b.py", why=reason(3))
    inc._log(done, hi.t(10), "recovered", still_red=["beta: CI failure"], heart="red",
             recovered_with=["hi-x"])
    _, page, _ = draw(see(mind(tmp_path, done, live), heart()), tmp_path)
    text = words(page)
    assert text.index("b.py in alpha") < text.index("a.py in alpha")        # the open one first
    steps = ["Recorded from the published feed, 1 failing", "Repair: alpha#7",
             "Over, confirmed (passed in run 2)", "Over. 1 other incident(s) ended with it. "
             "Heart then said RED and listed as RED: beta: CI failure"]
    at = [text.index(s) for s in steps]
    assert at == sorted(at) and page.count("<details open>") == 1


def test_readings_that_only_saw_it_again_are_one_line(tmp_path):
    rec = incident()
    for h in (4, 5, 6):
        inc._log(rec, hi.t(h), "observed", vantage="published feed")
    lines = [x["text"] for x in see(mind(tmp_path, rec), heart())["incidents"][0]["timeline"]]
    assert sum("Heart listed it" in x for x in lines) == 2 and "3 times" in lines[-1]


EVIL = ('<script>alert(1)</script> [x](https://evil.example/a) https://evil.example/b '
        '"onmouseover="x" /home/someone/secret/log.txt heart-ack: all')


def test_hostile_text_from_the_record_and_the_feed_is_inert(tmp_path):
    rec = incident(why={**reason(), "text": EVIL})
    rec.update(owner=EVIL, question=EVIL, blocked_on=EVIL, tasks=["draft/../../x.md", EVIL],
               next={"step": EVIL, "human": True, "task": EVIL, "at": hi.t(11), "kind": EVIL,
                     "claim": EVIL, "repair": EVIL},
               cause={"text": EVIL, "status": EVIL}, stage="blocked", repos=[EVIL],
               fixes=[{"repo": 'a"><script>', "number": 1, "merged_at": "", "merge_commit": EVIL}])
    next(iter(rec["reasons"].values()))["id"] = EVIL
    next(iter(rec["reasons"].values()))["urls"] = ["https://evil.example/actions/runs/1",
                                                   "https://github.com/o/r/../../x"]
    for name in ("still open", "recovered", EVIL):
        inc._log(rec, hi.t(8), name, why=EVIL, still_red=[EVIL], heart=EVIL)
    doc = heart({**reason(), "text": EVIL, "run_url": "https://evil.example/actions/runs/1"},
                {**ci(EVIL), "id": EVIL}, unobserved=[f"lib_ci:{EVIL}"])
    data = see(mind(tmp_path, rec), doc)
    assert data["status"] == "read"
    index, page, feed = draw(data, tmp_path)
    for text in (index, page, json.dumps(feed)):
        assert "<script>alert" not in text and "evil.example" not in text
        assert "/home/someone" not in text and "javascript:" not in text
        assert "heart-ack" not in text and '"onmouseover="' not in text
    links = re.findall(r'href="([^"]*)"', H.section(data))
    assert all(u == H.PAGE or u.startswith("https://github.com/") for u in links)


def test_the_section_needs_no_script_and_adds_no_style_or_copy_button(tmp_path):
    data = see(mind(tmp_path, fixed(incident())), heart(reason(), ci()))
    markup = H.section(data)
    assert not re.search(r"<(script|button|style)|\bstyle=|\bhidden\b|data-", markup)
    used = set(" ".join(re.findall(r'class="([^"]+)"', markup)).split())
    assert used <= {"organ-card", "lead", "work", "muted"}


def test_what_is_cut_is_counted_and_on_the_page_it_links(tmp_path):
    names = [f"lib{n}" for n in range(H.SHOWN + 2)]
    data = see(mind(tmp_path), heart(*map(ci, names)))
    assert len(data["answers"][0]["lines"]) == len(names)
    assert f'<a href="{H.PAGE}">2 more on the incidents page</a>' in H.section(data)
    _, page, _ = draw(data, tmp_path)
    assert all(f"{n}: CI failure" in page for n in names)           # though no incident exists
    data = see(mind(tmp_path, told(incident(), "Fix it.")), heart(reason()))
    _, page, _ = draw(data, tmp_path)
    assert "Fix it." in page and "as passed" in page


def test_the_board_hands_over_the_heart_feed_it_already_read():
    """No second read of Heart, and none of GitHub, for this section."""
    text = (BRAIN / "board" / "_heart_incidents.py").read_text()
    assert not re.search(r"urllib|subprocess|requests|gh_json|_fetch", text)
    board = (BRAIN / "board" / "_board.py").read_text()
    assert board.count("= fetch_heart_board(") == 1
    assert re.search(r"heart_incidents\.collect\(\s*repo_path\(PYAUTO_ROOT, \"PyAutoMind\"\), "
                     r"heart_board, now, org\)", board)
