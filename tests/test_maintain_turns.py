"""Finished work is not picked again, and kinds that never get a turn show
(PyAutoBrain#909). Placeholder names; the shapes are those of the 2026-12-18
shift, which started a fix merged the night before."""

from __future__ import annotations

import dataclasses as dc
import datetime as dt
import os
import subprocess

import pytest

from _shift_fixtures import _batch  # noqa: F401 — puts the batch package on sys.path
from _helpers import load_module
import _closings as L  # noqa: E402
import _maintain  # noqa: E402
import _maintain_write as W  # noqa: E402
import _turns as T  # noqa: E402

C = load_module("_homeostasis_charts_turns", "board/_homeostasis_charts.py")
NOW = dt.datetime(2026, 12, 18, 9, 0, tzinfo=dt.timezone.utc)
H, DAY = dt.timedelta(hours=1), dt.timedelta(days=1)
REF = "refs:ws_a:scripts/a.py:config/x.yaml"
CI = "ci:libalpha:Tests"


def _read(age):
    return {"ok": True, "stale": False, "partial": False, "source": "fixture", "age_hours": age}


def _f(key, source, tier="judge", **ev):
    return _maintain.Finding(key=key, source=source, repo=key.split(":")[1], paths=[],
                             summary=f"about {key}", witness="gone", tier_floor=tier,
                             lane="local-dev", evidence=ev)


def _git(mind, *args, at=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.org",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.org")
    if at:
        env.update(GIT_AUTHOR_DATE=at.isoformat(), GIT_COMMITTER_DATE=at.isoformat())
    subprocess.run(["git", "-C", str(mind), *args], check=True, capture_output=True, env=env)


@pytest.fixture
def mind(tmp_path):
    m = tmp_path / "mind"
    for d in ("draft", "active", "complete/2026/12", "batches"):
        (m / d).mkdir(parents=True)
    (m / "queue.md").write_text("# Queue\n")
    _git(m, "init", "-q")
    return m


def _close(mind, at, text, name="done.md"):
    (mind / "complete/2026/12" / name).write_text(text)
    _git(mind, "add", "-A")
    _git(mind, "commit", "-qm", "close", at=at)


def _record(key):
    return (f"Fixed.\n\n## Original prompt\n\n# X\n\nSource-key: {key}\n\n"
            f"{W.KEY_MARK.format(key)}\n")


def _file(mind, findings, reads, now=NOW, **kw):
    return W.file_findings(findings, reads, mind, cap=3, guard=False,
                           state_path=mind.parent / "m.json", now=now, **kw)


def _why(res):
    return {r["key"]: r["reason"] for r in res["skipped"]}


# --- closed since the reading -----------------------------------------------------

def test_a_fix_merged_after_the_scan_is_not_filed_again(mind):
    """18 December: the scan day began before the fix, so it still lists it."""
    _close(mind, NOW - 12 * H, _record(REF))
    ref = _f(REF, "hygiene:refs")
    res = _file(mind, [ref], {"hygiene:refs": _read(33)})
    assert not res["filed"] and "waits for a newer reading" in _why(res)[REF]
    # The next day's scan still lists it: a real recurrence, filed and marked.
    row = _file(mind, [ref], {"hygiene:refs": _read(9)}, NOW + DAY)["filed"][0]
    assert row["refiled_from"].endswith("done.md")
    assert "still there after it" in (mind / row["path"]).read_text()


def test_growth_work_that_names_the_finding_counts(mind):
    _close(mind, NOW - 2 * H, f"# A feature\n\nThis also fixes `{REF}`.\n")
    assert not _file(mind, [_f(REF, "hygiene:refs")], {"hygiene:refs": _read(20)})["filed"]
    # Naming it is weaker than carrying it: no day's margin on a board.
    no_run = _f("no_run:ws_a/s.py", "census")
    _close(mind, NOW - 2 * H, "See `no_run:ws_a/s.py`.\n", "names.md")
    assert _file(mind, [no_run], {"census": _read(1)})["filed"]
    other = _f(REF + "l", "hygiene:refs")   # a longer key is another finding
    assert _file(mind, [other], {"hygiene:refs": _read(20)})["filed"]


def test_the_same_warning_elsewhere_waits_too(mind):
    text = "UserWarning:pkgalpha.grid:No image"
    _close(mind, NOW - 2 * H, _record(f"noise:ws_a:{text}"))
    res = _file(mind, [_f(f"noise:ws_b:{text}", "noise")], {"noise": _read(1)})
    assert not res["filed"]


def test_a_failing_run_after_the_fix_is_filed_at_once(mind):
    _close(mind, NOW - 5 * H, _record(CI))

    def red(at):
        return _f(CI, "monitoring", detail={"created_at": at.isoformat()})
    reads = {"monitoring": _read(1)}
    assert not _file(mind, [red(NOW - 6 * H)], reads)["filed"]
    assert _file(mind, [red(NOW - 4 * H)], reads)["filed"]


def test_a_run_with_the_fix_that_still_fails_is_not_hidden_for_a_week(mind):
    """The run starts seconds after the merge, the record lands minutes later."""
    _close(mind, NOW, _record(CI))
    red = _f(CI, "monitoring", detail={"created_at": (NOW - H / 10).isoformat()})
    reads = {"monitoring": _read(1)}
    assert not _file(mind, [red], reads, NOW + H)["filed"]
    assert _file(mind, [red], reads, NOW + 25 * H)["filed"]


def test_a_closing_after_the_clock_and_a_moved_record_do_not_count(mind):
    ref, reads = _f(REF, "hygiene:refs"), {"hygiene:refs": _read(9)}
    _close(mind, NOW - 30 * DAY, _record(REF) + "body\n" * 40)
    _git(mind, "mv", "complete/2026/12/done.md", "complete/2026/12/moved.md")
    _git(mind, "commit", "-qm", "move", at=NOW - H)
    _close(mind, NOW + 5 * H, _record(REF), "later.md")
    assert L.recently_closed([ref], reads, mind, NOW) == {}


def test_a_board_must_be_a_day_newer_and_nothing_waits_for_ever(mind):
    _close(mind, NOW, _record("no_run:ws_a/s.py"))
    f = _f("no_run:ws_a/s.py", "census")
    _close(mind, NOW, _record(REF), "ref.md")
    old = _f(REF, "hygiene:refs")

    def at(hours):   # the board is fresh, the scan is still the one before the fix
        return _file(mind, [f, old], {"census": _read(1), "hygiene:refs": _read(hours + 1)},
                     NOW + hours * H)["filed"]
    assert at(20) == []
    assert [r["key"] for r in at(26)] == [f.key]
    assert [r["key"] for r in at(8 * 24)] == [REF]


def test_a_mind_outside_git_holds_nothing(tmp_path):
    m = tmp_path / "plain"
    (m / "complete/2026/12").mkdir(parents=True)
    (m / "complete/2026/12/x.md").write_text(_record(REF))
    assert L.recently_closed([_f(REF, "hygiene:refs")], {"hygiene:refs": _read(33)}, m, NOW) == {}


def test_a_shallow_clone_holds_nothing(mind, tmp_path):
    """Its oldest commit seems to add every record at that moment."""
    _close(mind, NOW - 30 * DAY, _record(REF))
    _close(mind, NOW - H, "x\n", "other.md")
    _git(tmp_path, "clone", "-q", "--depth", "1", f"file://{mind}", str(tmp_path / "s"))
    assert L.recent_closings(tmp_path / "s", NOW) == []
    assert [rel for _w, rel, *_ in L.recent_closings(mind, NOW)] == ["complete/2026/12/other.md"]


def test_a_brief_does_not_name_an_open_draft_that_was_fixed(mind):
    ref = _f(REF, "hygiene:refs")
    path = _file(mind, [ref], {"hygiene:refs": _read(33)})["filed"][0]["path"]
    _close(mind, NOW - 2 * H, _record(REF))
    reads = {"hygiene:refs": _read(33)}
    settled = L.recently_closed([ref], reads, mind, NOW)
    named, passed = _batch.pick_generated(mind, reads, {REF}, 3, ["judge"], settled=settled)
    assert not named and "waits for a newer reading" in dict(passed)[path]
    assert _batch.pick_generated(mind, reads, {REF}, 3, ["judge"], settled={})[0]


# --- turns ------------------------------------------------------------------------

def _rec(slot, named, put_off):
    return {"slot": slot, "named": named, "put_off": put_off}


KEYS = {"n": "no_run:a/1.py", "d": "deps:a:p:x", "w": "noise:a:W:m:t"}
SHIFTS = [_rec(f"s{i}", [KEYS["n"]], [KEYS["d"], KEYS["w"], "no_run:a/2.py"]) for i in range(3)]


def test_waiting_counts_the_shifts_since_a_kinds_last_turn():
    w = T.waits([*SHIFTS, _rec("s3", [KEYS["d"]], [KEYS["n"]])])
    assert (w["deps"]["waited"], w["deps"]["turns"], w["deps"]["last"]) == (0, 1, "s3")
    assert (w["no_run"]["waited"], w["no_run"]["turns"]) == (1, 3)
    assert (w["noise"]["waited"], w["noise"]["last"], w["noise"]["waiting"]) == (3, "", None)   # a gap is no turn
    assert T.waits(SHIFTS)["noise"]["waited"] == 3


def test_the_fairer_order_takes_the_longest_wait_first_one_kind_at_a_time():
    pool = ["no_run:a/1.py", "no_run:a/2.py", KEYS["d"], KEYS["w"], "noise:b:W:m:t"]
    assert T.fairer(pool, {"noise": 5, "deps": 2}, 3) == [KEYS["w"], KEYS["d"], "no_run:a/1.py"]
    assert T.fairer(pool, {"noise": 5}, 9) == [KEYS["w"], "no_run:a/1.py", KEYS["d"],
                                               "no_run:a/2.py"]   # one per cause
    assert T.fairer(pool, {}, 0) == [] and T.fairer([], {}, 3) == []


def test_replaying_the_fairer_order_gives_every_kind_a_turn():
    assert T.replay(SHIFTS) == {"no_run": 1, "deps": 1, "noise": 1}


def test_prevention_lists_what_returns_or_spreads_and_nothing_else():
    wide = [f"noise:r{i}:W:m:t" for i in range(4)]
    got = T.prevention([*wide, "noise:r1:W:m:u", CI, REF], {CI: ["a.md", "b.md"], REF: ["a.md"]})
    assert [(r["key"], r["repos"], r["returned"]) for r in got] == [(CI, 1, 2), (wide[0], 4, 0)]


BRIEF = """# Batch s

- dispatched: 2026-12-18T09:00Z
- review-at: 2026-12-18T12:00Z
- brief:
{shadow}  - maintenance:
    - cap: judge 3

## Maintenance

### Skipped by the writer ({n})

- deps:a:p:x (hygiene:deps): deferred — judge cap 3 reached; next run
- ci:a:Release (monitoring): human-only: a release-execution workflow

### Named (2, cap glance 5, judge 3, tiers glance, judge)

- draft/x.md [glance, Unattended ready] refs:a:b:c — Witness: gone
- draft/y.md [judge, Unattended ready] no_run:a/1.py — Witness: gone — really

### Passed over (2)

- draft/z.md: over the judge cap (3): noise:a:W:m:t (x): y
- draft/q.md: over the judge cap (3)

## Digest
"""


def test_a_record_reads_back_and_a_cut_or_practice_one_is_left_out():
    rec = T.read_record("s", BRIEF.format(n=2, shadow=""))
    assert rec == {"slot": "s", "named": ["no_run:a/1.py"],
                   "put_off": ["deps:a:p:x", "noise:a:W:m:t (x): y"]}
    assert T.read_record("s", BRIEF.format(n=3, shadow="")) is None
    assert T.read_record("s", BRIEF.format(n=2, shadow="  - shadow: yes\n")) is None
    assert T.read_record("s", "# Batch\n") is None


def test_the_record_says_the_shadow_order_is_not_used():
    text = "\n".join(T.section(T.table(SHIFTS), 3, [KEYS["n"]], [KEYS["w"], KEYS["n"]], []))
    assert "### Shadow order (2, not used)" in text and f"- {KEYS['n']} (named)" in text
    assert "Old version limits (deps): 1 problem(s) put off, passed over in 3 shift(s) since its last turn; it never" in text
    assert "### Prevention candidates (0)" in text and "nothing is filed" in text
    late = "\n".join(T.section(T.table([*SHIFTS, _rec("s3", [], [])]), 4, [], [], [], True))
    assert "none put off this shift (cleared, not read, or waiting for another reason), passed over in 3" in late
    assert "there may be more" in late and "- none\n- not every" not in late


# --- the page ---------------------------------------------------------------------

def test_the_page_says_who_waits_in_plain_words():
    t = {"shifts": 3, "kinds": T.table(SHIFTS)}
    out = C._turns(t)
    assert "Old version limits and Warnings in tests waited longest" in out
    assert "Shifts do not use that order" in out
    assert "could not be read" in C._turns(None)
    gap = C._turns({"shifts": 4, "kinds": T.table([*SHIFTS, _rec("s3", [], [])])})
    assert "waiting for another reason" in gap and "No kind of problem" not in gap and "<td>–</td>" in gap
    assert "No shift has recorded" in C._turns({"shifts": 0, "kinds": []})
    assert "Shifts now choose this way" in C._turns({**t, "in_use": True})


# --- the order in use (PyAutoBrain#915) -------------------------------------------

RED = {"severity": "red"}


def _order(waited=None, urgent=()):
    return {"waited": waited or {}, "urgent": set(urgent)}


def _filed(mind, findings, order, cap=3):
    res = W.file_findings(findings, {s: _read(1) for s in {f.source for f in findings}}, mind,
                          cap=cap, guard=False, state_path=mind.parent / "m.json", now=NOW,
                          settled={}, order=order)
    return [r["key"] for r in res["filed"]], res


def _many():
    return [_f("no_run:ws_a/1.py", "census"), _f("no_run:ws_a/2.py", "census"),
            _f(CI, "monitoring", **RED), _f("deps:liba:p:x", "hygiene:deps"),
            _f("deps:liba:p:y", "hygiene:deps"), _f("tokens:liba:A.md:n", "hygiene:tokens")]


def test_the_breakage_goes_first_then_the_longest_wait(mind):
    order = _order({"tokens": 2, "deps": 6}, [CI])
    got, _ = _filed(mind, _many(), order, 4)
    assert got == [CI, "deps:liba:p:x", "tokens:liba:A.md:n", "no_run:ws_a/1.py"]


def test_no_order_files_as_before(mind):
    got, _ = _filed(mind, _many(), None, 9)
    assert got == [f.key for f in W.rank(_many())]


def test_a_refused_task_leaves_its_kind_the_turn(mind, monkeypatch):
    real = W.classify
    monkeypatch.setattr(W, "classify", lambda f, *a: (
        {"refusal": "no"} if f.key == "deps:liba:p:x" else real(f, *a)))
    got, res = _filed(mind, _many(), _order({"deps": 6}), 1)
    assert got == ["deps:liba:p:y"] and _why(res)["deps:liba:p:x"] == "no"


def test_glance_keeps_its_order_and_both_caps_hold(mind):
    fs = [_f("docs:liba:a", "hygiene:docs", "glance"), _f("refs:liba:b", "hygiene:refs", "glance"),
          *_many()]
    order = _order({"refs": 9, "deps": 6})
    got, _ = _filed(mind, fs, order, {"glance": 1, "judge": 2})
    plain = [f.key for f in W.rank(fs) if f.tier_floor == "glance"]
    assert got[0] == plain[0] and len(got) == 3 and got[1] == "deps:liba:p:x"


def test_an_urgent_breakage_takes_one_slot_only():
    rest = [["no_run:a/1.py"], ["ci:a:T"], ["ci:b:T"], ["deps:a:p:x"]]
    order = _order({"deps": 3}, ["ci:a:T", "ci:b:T"])
    assert T.next_turn(rest, order, {}) == 1
    assert T.next_turn([rest[0], *rest[2:]], order, {"ci": 1}) == 2


def test_a_covered_breakage_does_not_hold_the_slot_through_its_draft():
    rest = [["deps:b:p:x", "ci:a:T"], ["tokens:a:F:n"]]
    order = _order({"tokens": 3}, ["ci:a:T"])
    assert T.next_turn(rest, order, {}) == 0
    assert T.next_turn(rest, {**order, "recent": {"deps:b:p:x"}}, {}) == 1


def test_a_breakage_that_stays_red_does_not_starve_the_rest(mind, monkeypatch):
    past, got = [], []
    monkeypatch.setattr(T, "read_records", lambda _m: list(past))
    red = ["ci:a:T", "ci:b:T"]
    pool = [*red, "deps:a:p:x", "tokens:a:F:n"]
    for i in range(10):
        order = T.policy(mind, "", [_f(k, "monitoring", **RED) for k in red])
        rest = [[k] for k in pool]
        key = rest[T.next_turn(rest, order, {})][0]
        got.append(T.kind(key))
        past.append({"slot": str(i), "named": [key], "put_off": [k for k in pool if k != key]})
    assert got[:2] == ["ci", "ci"] and got.count("deps") >= 2 and got.count("tokens") >= 2


def _records(mind, *recs):
    for i, r in enumerate(recs):
        (mind / "batches" / f"2026-12-1{i}-pm.md").write_text("x")
    return lambda slot, text: {**recs[int(slot[9])], "slot": slot}


def test_the_policy_reads_past_shifts_and_skips_a_breakage_taken_lately(mind, monkeypatch):
    past = [_rec("a", ["no_run:a/1.py"], ["deps:a:p:x"]), _rec("b", [CI], ["deps:a:p:x"])]
    monkeypatch.setattr(T, "read_record", _records(mind, *past))
    red = [_f(CI, "monitoring", **RED), _f("ci:libb:T", "monitoring", **RED),
           _f("ci:libc:T", "monitoring"), _f("timing:unit:x", "timing", **RED),
           dc.replace(_f("ci:libd:T", "monitoring", **RED), stale=True)]
    got = T.policy(mind, "2026-12-18-am", red)
    assert got["waited"]["deps"] == 2 and got["urgent"] == {"ci:libb:T"}
    assert T.policy(mind, "2026-12-11-pm", red)["urgent"] == {CI, "ci:libb:T"}


def test_the_setting_turns_it_off_and_a_fault_falls_back(mind, monkeypatch, tmp_path, capsys):
    assert T.setting() == T.LONGEST
    for text in ("judge: fixed\n", "", "judge: other\n", ": ["):
        (tmp_path / "o.yaml").write_text(text)
        assert T.setting(tmp_path / "o.yaml") == T.FIXED
    assert T.setting(tmp_path / "none.yaml") == T.FIXED

    def boom(_m):
        raise OSError
    monkeypatch.setattr(T, "read_records", boom)
    assert T.policy(mind, "", []) is None and "fixed order is used" in capsys.readouterr().err
    monkeypatch.setattr(T, "setting", lambda: T.FIXED)
    assert T.policy(mind, "", []) is None


def _draft(mind, key, source):
    p = mind / "draft" / "maintenance" / (key.replace(":", "_").replace("/", "_") + ".md")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"# x\n\nType: maintenance\nRepos:\n- liba\nConsequence: judge\nUnattended: ready\n"
                 f"Difficulty: small\nPriority: normal\nWitness: gone\nSource: {source}\n"
                 f"Source-key: {key}\n\nbody\n")


def test_picking_follows_the_same_order(mind, monkeypatch):
    keys = {"no_run:ws_a/1.py": "census", CI: "monitoring", "deps:liba:p:x": "hygiene:deps",
            "deps:liba:p:y": "hygiene:deps", "tokens:liba:A.md:n": "hygiene:tokens"}
    for k, s in keys.items():
        _draft(mind, k, s)
    monkeypatch.setattr(W, "source_of", lambda text: keys[W.source_keys_of(text)[0]])
    reads = {s: _read(1) for s in keys.values()}

    def pick(turns, cap=3):
        named, passed = _batch.pick_generated(mind, reads, set(keys), cap, ["glance", "judge"],
                                              turns=turns)
        assert len(named) + len(passed) == len(keys)
        return [r["key"] for r in named]
    assert pick(_order({"tokens": 1, "deps": 6}, [CI])) == [CI, "deps:liba:p:x", "tokens:liba:A.md:n"]
    assert pick(_order({"deps": 6}), 1) == ["deps:liba:p:x"]
    assert pick(None)[0] == "no_run:ws_a/1.py"
