"""The Homeostasis page's graphs (board/_homeostasis_trends.py and _charts.py,
PyAutoBrain#906): only comparable days, totals that add up, no invented trend.
Names are fakes; nothing reads GitHub."""

from __future__ import annotations

import json
import random
import re
from datetime import date, datetime, timedelta, timezone

import pytest

from _helpers import load_module

T = load_module("_homeostasis_trends", "board/_homeostasis_trends.py")
C = load_module("_homeostasis_charts", "board/_homeostasis_charts.py")
H = T.history

END = date(2026, 12, 21)
REFS, CONFIG = "hygiene:refs", "hygiene:config"
KEYS = [f"refs:ws:scripts/{c}.py:config/x.yaml" for c in "abcdef"]


def obs(*keys, basis=1, state="read", unknown=(), at=""):
    return {"state": state, "why": "" if state == "read" else "the scan failed", "keys": sorted(keys),
            "basis": None if basis is None else {"rules": basis},
            "scope": {"repos": None, "unknown": [{"repo": r, "prefixes": ["refs"]} for r in unknown]},
            "carried": [], "observed_at": at, "source_at": at or None, "sha": None, "origin": "render"}


def ago(n):
    return (END - timedelta(days=n)).isoformat()


def lines(source=REFS, **by_ago):
    """d3=obs(...) is three days before the last day."""
    out = []
    for name, o in sorted(by_ago.items(), key=lambda kv: -int(kv[0][1:])):
        day = ago(int(name[1:]))
        out.append({"schema": 1, "date": day, "sources": {
            source: dict(o, observed_at=o["observed_at"] or f"{day}T18:00:00Z")}})
    return out


def daily(n, *keys):
    return lines(**{f"d{i}": obs(*keys) for i in range(n + 1)})


def fix(key, *, status="confirmed", merged=ago(2) + "T12:00:00Z", alarm=False, on=ago(1)):
    return {"keys": [key], "cause": key, "status": status, "false_alarm": alarm, "merged_at": merged,
            "confirmed_on": on, "prs": ["o/ws#1"], "tasks": [], "credit": "homeostasis", "why": "",
            "evidence": None, "source": REFS, "first_seen": ago(5)}


def results(*episodes):
    return {"episodes": list(episodes), "aside": []}


def shift(n, *, tokens=1000, deferred=(), merged=1, combined=False, review=5, state="completed"):
    day = datetime(2026, 12, 21, 14, tzinfo=timezone.utc) - timedelta(days=n)
    return {"slot": f"{day:%Y-%m-%d}-pm", "started": day, "state": state, "tokens": tokens,
            "deferred": None if deferred is None else list(deferred), "combined": combined,
            "review_actual": review, "tasks": [{"now": "merged"}] * merged}


def kind(t, name="docs", days=7):
    return next(k for k in t["views"][days]["kinds"] if k["id"] == name)


def only(monkeypatch, *sources):
    monkeypatch.setattr(T, "KINDS", tuple((s, s, (s,)) for s in sources))


def draw(t):
    out = "".join(C.analysis(t, str, lambda k: "", lambda u, x: f"<a href='{u}'>{x}</a>") + C.numbers(t))
    return out, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", out))


# ---------------------------------------------------------------- the ranges --

@pytest.mark.parametrize("n, ready", [(0, []), (6, []), (7, [7]), (29, [7]), (30, [7, 30]),
                                      (90, [7, 30, 90])])
def test_a_range_opens_only_when_history_fills_it(monkeypatch, n, ready):
    only(monkeypatch, REFS)
    t = T.build(daily(n, KEYS[0]), [], None)
    assert [r["days"] for r in t["ranges"] if r["ready"]] == ready
    assert list(t["views"]) == (ready or [7])
    page, _words = draw(t)
    assert page.count(" disabled>") == 3 - len(ready)
    off = [r for r in t["ranges"] if not r["ready"]]
    assert all(r["from"] > ago(0) for r in off)


def test_a_short_gap_at_either_end_is_allowed_but_a_long_one_is_not():
    seen = [ago(n) for n in (10, 3)]
    assert T.window(seen, ago(0), 7) == (ago(10), ago(3))
    assert T.window([ago(11), ago(0)], ago(0), 7) is None
    assert T.window([ago(8), ago(4)], ago(0), 7) is None


def test_days_without_coverage_or_a_whole_read_are_not_plotted(monkeypatch):
    only(monkeypatch, REFS)
    t = T.build(lines(d9=obs(*KEYS, basis=None), d8=obs(KEYS[0]), d5=obs(state="partial"),
                      d1=obs(KEYS[0]), d0=obs(KEYS[0])), [], None)
    assert [p["date"] for p in kind(t, REFS)["points"]] == [ago(8), ago(1), ago(0)]
    assert t["began"] == ago(8)


# ---------------------------------------------------------------- the totals --

def test_each_kind_of_movement_is_counted_once(monkeypatch):
    only(monkeypatch, REFS)
    a, b, c, d, e, _f = KEYS
    history = lines(d8=obs(a, b, c, d), d5=obs(a, b, c, d, e), d3=obs(b, c, e),
                    d1=obs(a, e), d0=obs(a, e))
    fixes = results(fix(b), fix(c, alarm=True), fix(d, merged=ago(1) + "T00:00:00Z"))
    got = T.build(history, [], fixes)["views"][7]["demand"]
    # d went away before its fix merged, so the fix does not explain it.
    assert got["moved"] == {"new": 1, "back": 1, "fixed": 1, "alarm": 1, "gone": 2,
                            "unclear": 0, "changed": 0, "doubt": 0, "broken": 0}
    assert (got["start"], got["end"]) == (4, 2)


def test_a_changed_check_is_never_new_or_gone(monkeypatch):
    only(monkeypatch, REFS)
    t = T.build(lines(d7=obs(*KEYS), d4=obs(KEYS[0], basis=2), d0=obs(KEYS[0], basis=2)), [], None)
    view = kind(t, REFS)
    assert view["breaks"] == [ago(4)] and view["verdict"] == "unclear"
    assert view["moved"]["changed"] == -5 and not view["moved"]["gone"]
    page, words = draw(t)
    assert "The check itself changed on 17 December" in words and "A check changed −5" in words
    assert "polyline" not in page.split('id="demand"')[0]


def test_a_repo_that_was_not_covered_is_unclear_not_gone(monkeypatch):
    only(monkeypatch, REFS)
    t = T.build(lines(d7=obs(*KEYS[:2]), d0=obs(unknown=["*"])), [], None)
    view = kind(t, REFS)
    assert view["moved"]["unclear"] == -2 and view["moved"]["gone"] == 0
    assert view["verdict"] == "unclear" and view["at_least"]
    assert "0 or more" in re.sub(r"\s+", " ", draw(t)[1])


def test_totals_always_add_up(monkeypatch):
    only(monkeypatch, REFS)
    rng = random.Random(906)
    for _ in range(300):
        by = {}
        for n in range(12):
            if n and rng.random() < 0.25:
                continue
            by[f"d{n}"] = obs(*rng.sample(KEYS, rng.randint(0, 6)), basis=rng.choice([1, 1, 1, 2]),
                              state=rng.choice(["read"] * 5 + ["partial"]) if n else "read",
                              unknown=rng.choice([(), (), ("*",)]))
        episodes = [fix(k, alarm=rng.random() < .3, merged=ago(rng.randint(0, 9)) + "T01:00:00Z")
                    for k in rng.sample(KEYS, 3)]
        t = T.build(lines(**by), [], results(*episodes))
        d = t["views"][7]["demand"]
        m = d["moved"]
        assert d["end"] == d["start"] + m["new"] + m["back"] - m["fixed"] - m["alarm"] \
            - m["gone"] + m["unclear"] + m["changed"]
        assert all(m[f] == sum(x[f] for x in d["days"]) for f in T.FLOWS)
        draw(t)


def test_sources_without_enough_history_are_left_out_and_named(monkeypatch):
    only(monkeypatch, REFS, CONFIG)
    history = daily(8, KEYS[0])
    history[-1]["sources"][CONFIG] = obs("config:ws:config/a.yaml:b", at=ago(0) + "T18:00:00Z")
    t = T.build(history, [], None)
    demand = t["views"][7]["demand"]
    assert demand["sources"] == 1 and demand["left_out"] == [CONFIG] and demand["end"] == 1
    assert kind(t, CONFIG)["verdict"] == "early"
    words = draw(t)[1]
    assert "Too early for a trend" in words and "leaves out all or part of 1 of the 2 kinds" in words
    assert "were not read on both days" in words


def test_an_unlisted_check_is_shown_once_it_lists_something():
    quiet = lines("hygiene:brand_new", d0=obs())
    assert [k[0] for k in T.kinds_of(quiet)] == [k[0] for k in T.KINDS]
    loud = lines("hygiene:brand_new", d0=obs("brand_new:x"))
    assert T.kinds_of(loud)[-1] == ("other", "Other findings", ("hygiene:brand_new",))


def test_every_known_source_belongs_to_one_kind():
    placed = [s for _i, _t, sources in T.KINDS for s in sources]
    assert sorted(placed) == sorted(set(H.RULES) - {"hygiene"})


def test_a_trend_must_outweigh_what_is_in_doubt(monkeypatch):
    only(monkeypatch, REFS)
    a, b, c, d, e, f = KEYS
    # The list went from 2 to 5, but only one departure is proven.
    t = T.build(lines(d7=obs(a, b, unknown=["*"]), d0=obs(b, c, d, e, f)), [], None)
    assert kind(t, REFS)["verdict"] == "unclear"
    page, words = draw(t)
    assert "Unclear since 14 December: 1 went away, but 4 changes could not be compared." in words
    assert "the list shrank" not in words and "Another 4 changes could not be compared." in words
    assert "0*" in words
    t = T.build(lines(d7=obs(a), d6=obs(), d0=obs(a, b, c, d)), [], None)
    assert kind(t, REFS)["verdict"] == "worse"


def test_nothing_seen_is_not_nothing_there(monkeypatch):
    only(monkeypatch, REFS)
    blind = obs(unknown=["*"])
    words = draw(T.build(lines(d7=blind, d0=blind), [], None))[1]
    assert "None seen since 14 December, but not everything could be checked." in words
    assert "No change seen, but not everything could be checked:" in words
    assert "Some checks could not see everything, so there may be more." in words
    # Three came and went unproven in between: they cancel, but they are in doubt.
    t = T.build(lines(d7=blind, d4=obs(*KEYS[:3]), d0=blind), [], None)
    assert kind(t, REFS)["verdict"] == "unclear" and kind(t, REFS)["moved"]["unclear"] == 0
    assert "None" not in C.kind_sentence(kind(t, REFS))


def test_a_changed_check_never_reads_as_a_longer_or_shorter_list(monkeypatch):
    only(monkeypatch, REFS)
    t = T.build(lines(d7=obs(*KEYS), d4=obs(KEYS[0], basis=2), d0=obs(*KEYS[:2], basis=2)), [], None)
    words = draw(t)[1]
    assert "the list grew" not in words and "A check itself also changed" in words


def test_totals_cover_the_same_first_and_last_day(monkeypatch):
    only(monkeypatch, REFS, CONFIG)
    conf = [f"config:ws:config/a.yaml:{n}" for n in range(8)]
    history = lines(d10=obs(*KEYS[:3]), d7=obs(*KEYS[:3]), d1=obs(*KEYS[:3]), d0=obs(*KEYS[:3]))
    for line, o in zip(history, (obs(*conf), obs(conf[0]), obs(conf[0]), obs(state="unread"))):
        line["sources"][CONFIG] = dict(o, observed_at=line["date"] + "T18:00:00Z")
    t = T.build(history, [], None)
    d = t["views"][7]["demand"]
    assert (d["since"], d["until"], d["start"], d["end"], d["sources"]) == (ago(7), ago(1), 4, 4, 2)
    words = draw(t)[1]
    assert "Between 14 December and 20 December" in words and "In these checks on 20 December 4" in words


def test_a_return_first_seen_on_a_partial_day_still_came_back(monkeypatch):
    only(monkeypatch, REFS)
    a = KEYS[0]
    t = T.build(lines(d8=obs(a), d6=obs(), d3=obs(a, state="partial"), d0=obs(a)), [], None)
    moved = kind(t, REFS)["moved"]
    assert (moved["back"], moved["new"], moved["gone"]) == (1, 0, 1)


@pytest.mark.parametrize("merged, scan, what", [
    ("T12:00:00Z", "T05:00:00Z", "gone"), ("T04:00:00Z", "T05:00:00Z", "fixed")])
def test_a_fix_counts_only_if_the_scan_came_after_it(monkeypatch, merged, scan, what):
    only(monkeypatch, "monitoring")
    a = KEYS[0]
    after = dict(obs(), source_at=ago(0) + scan, observed_at=ago(0) + "T22:00:00Z")
    t = T.build(lines("monitoring", d7=obs(a), d0=after), [], results(fix(a, merged=ago(0) + merged)))
    assert kind(t, "monitoring")["moved"][what] == 1


@pytest.mark.parametrize("read, what", [("T22:48:00Z", "fixed"), ("T08:20:00Z", "gone"), ("", "gone")])
def test_a_same_day_hygiene_fix_counts_by_the_time_of_the_render(monkeypatch, read, what):
    only(monkeypatch, REFS)
    a = KEYS[0]
    after = dict(obs(), source_at=ago(3) + "T23:59:34Z", observed_at=ago(2) + read)
    t = T.build(lines(d7=obs(a), d2=after, d0=obs()), [],
                results(fix(a, merged=ago(2) + "T13:18:00Z")))
    assert kind(t, REFS)["moved"][what] == 1
    assert ("None of those" in draw(t)[1]) == (what == "gone")


def test_the_opening_date_of_a_range_allows_for_later_gaps(monkeypatch):
    only(monkeypatch, REFS)
    t = T.build(lines(d40=obs(), d10=obs(), d0=obs()), [], None)
    assert next(r["from"] for r in t["ranges"] if r["days"] == 30) == "2027-01-10"
    # Nine days old and unread today: tomorrow's reading would open the week.
    t = T.build(lines(d9=obs(), d0=obs(state="unread")), [], None)
    assert [r["from"] for r in t["ranges"]][:2] == ["2026-12-22", "2027-01-11"]


# ----------------------------------------------------------------- the words --

@pytest.mark.parametrize("was, now, text", [
    (KEYS[:3], KEYS[:1], "Fewer since 14 December: 2 went away."),
    (KEYS[:1], KEYS[:3], "More since 14 December: 2 new."),
    (KEYS[:1], KEYS[1:2], "No net change since 14 December: 1 new and 1 went away."),
    (KEYS[:1], KEYS[:1], "No change since 14 December."),
    ([], [], "None since 14 December.")])
def test_each_trend_has_one_plain_sentence(monkeypatch, was, now, text):
    only(monkeypatch, REFS)
    assert text in draw(T.build(lines(d7=obs(*was), d0=obs(*now)), [], None))[1]


def test_a_check_not_read_today_says_so_and_shows_no_number(monkeypatch):
    only(monkeypatch, REFS)
    t = T.build(lines(d8=obs(*KEYS), d1=obs(*KEYS), d0=obs(state="unread")), [], None)
    assert kind(t, REFS)["now"] is None and kind(t, REFS)["verdict"] == "unread"
    words = draw(t)[1]
    assert "Not known today: it could not be read." in words
    assert "Some checks were not read today" in words


def test_unread_fix_results_are_not_reported_as_no_fixes(monkeypatch):
    only(monkeypatch, REFS)
    t = T.build(lines(d7=obs(KEYS[0]), d0=obs()), [], {"error": "boom"})
    assert t["achievements"] is None
    words = draw(t)[1]
    assert "Whether fixes explain it could not be read" in words
    assert "the results of past fixes could not be read" in words


# ------------------------------------------------------------ waiting, shifts --

def test_what_waits_is_only_what_is_still_listed(monkeypatch):
    only(monkeypatch, REFS)
    a, b, c, *_ = KEYS
    shifts = [shift(1, deferred=[a, b, c]), shift(2, deferred=[a, b]), shift(3, deferred=None),
              shift(4, deferred=[a, c], state="unfinished")]
    w = T.build(lines(d9=obs(a, c), d8=obs(c), d0=obs(a, c)), shifts, None)["waiting"]
    assert w["lists"] == 2 and [(r["key"], r["times"]) for r in w["put_off"]] == [(a, 2)]
    assert [(r["key"], r["days"], r["at_least"]) for r in w["oldest"]] == [(c, 9, True), (a, 0, True)]
    assert [r["key"] for r in w["returned"]] == [a]


def test_waiting_never_gives_an_all_clear_it_cannot_support(monkeypatch):
    only(monkeypatch, REFS)
    words = draw(T.build(lines(d0=obs(state="unread")), [], None))[1]
    assert "Nothing is waiting" not in words and "Not known today. Some checks were not read" in words
    words = draw(T.build(lines(d0=obs(KEYS[0], unknown=["*"])), [shift(1, deferred=KEYS)], None))[1]
    assert "At least 1 finding listed now, from at least 1 separate problem." in words
    assert "Not known: fewer than two shifts recorded what they put off." in words


def test_one_message_put_off_for_two_repos_counts_as_one_problem(monkeypatch):
    only(monkeypatch, "noise")
    a, b = "noise:lib:w:a warning", "noise:ws:w:a warning"
    w = T.build(lines("noise", d0=obs(a, b)), [shift(1, deferred=[a]), shift(2, deferred=[b])],
                None)["waiting"]
    assert [(r["times"], r["findings"]) for r in w["put_off"]] == [(2, 2)]


def test_one_message_in_many_repos_waits_once(monkeypatch):
    only(monkeypatch, "noise")
    keys = [f"noise:{r}:w:a warning" for r in ("lib", "ws", "tool")]
    t = T.build(lines("noise", d0=obs(*keys)), [], None)
    assert (t["waiting"]["findings"], t["waiting"]["problems"]) == (3, 1)
    assert t["waiting"]["oldest"][0]["findings"] == 3


def test_shift_costs_keep_gaps_and_review_time_apart(monkeypatch):
    only(monkeypatch, REFS)
    shifts = [shift(1, tokens=None, combined=True, review=40), shift(2, tokens=300, review=5),
              shift(3, tokens=100, deferred=None), shift(4, state="practice")]
    t = T.build(daily(0), shifts, None)
    assert [r["tokens"] for r in t["shifts"]] == [100, 300, None]
    assert [r["review_minutes"] for r in t["shifts"]] == [5, 5, None]
    page, words = draw(t)
    assert "The last shift did not record it." in words
    assert "recorded for 2 maintenance-only shifts: 5 min and 5 min" in words
    assert page.count("not recorded") == 2


def test_achievements_are_confirmed_fixes_newest_first(monkeypatch):
    only(monkeypatch, REFS)
    a, b, c, d, *_ = KEYS
    t = T.build(daily(0), [], results(fix(a, on=ago(5)), fix(b, on=ago(1)), fix(c, status="still"),
                                      fix(d, alarm=True)))
    assert [r["key"] for r in t["achievements"]] == [b, a]


# ---------------------------------------------------------------- the drawing --

def test_a_line_stops_at_a_missing_day(monkeypatch):
    only(monkeypatch, REFS)
    t = T.build(lines(**{f"d{n}": obs(KEYS[0]) for n in (7, 6, 5, 2, 1, 0)}), [], None)
    view = kind(t, REFS)
    chart = C.line(view["points"], view["breaks"], t["today"], "x")
    assert chart.count("<polyline") == 2 and chart.count('class="hit"') == 6


@pytest.mark.parametrize("value, top", [(0, 1), (1, 1), (3, 3), (7, 8), (11, 12), (13, 15), (19, 20),
                                        (178, 200), (931933, 1000000)])
def test_axis_tops_are_round_and_never_too_low(value, top):
    assert C.nice(value) == top


def test_bars_stay_inside_the_graph():
    for value in range(1, 400):
        assert C.nice(value) >= value
    day = dict.fromkeys(T.FLOWS, 0)
    chart = C.updown([{"date": ago(3), **day, "new": 11, "back": 3, "fixed": 2, "gone": 9}],
                     ago(7), ago(0))
    for y, h in re.findall(r'class="fill-\w+" x="[\d.]+" y="([\d.]+)" width="[\d.]+" height="([\d.]+)"', chart):
        assert C.TOP - .1 <= float(y) and float(y) + float(h) <= 176.6


def test_ids_are_unique_and_nothing_is_folded_or_unescaped(monkeypatch):
    only(monkeypatch, "noise")
    bad = "noise:ws:w:<script>alert('x')</script>"
    t = T.build(lines("noise", **{f"d{n}": obs(bad) for n in range(31)}), [shift(1, deferred=[bad]),
                                                                       shift(2, deferred=[bad])],
                results(fix(bad)))
    page, _words = draw(t)
    ids = re.findall(r' id="([^"]+)"', page)
    assert len(ids) == len(set(ids)) and "<details" not in page and "<script" not in page
    assert page.count('data-view="7"') == page.count('data-view="30" hidden') == 3


def test_a_fault_is_worded_and_never_raised(tmp_path):
    assert set(T.collect(tmp_path / "none.jsonl", {})) == {"error"}
    assert "could not be read at this refresh" in draw({"error": "boom"})[1]
    assert C.analysis(None, str, str, str) == C.numbers(None) == []


def test_the_page_carries_the_graphs_and_publishes_their_numbers(tmp_path, monkeypatch):
    import _homeostasis_activity as A
    import _theme
    only(monkeypatch, REFS)
    (tmp_path / "Mind" / "batches").mkdir(parents=True)
    data = A.collect(tmp_path / "Mind", lambda e: None, datetime(2026, 12, 21, 18, tzinfo=timezone.utc))
    data["trends"] = T.build(daily(8, KEYS[0]), [], results())
    A.write(data, tmp_path / "out", _theme, org="o", repo="B", boards={}, address="B/homeostasis/")
    folder = tmp_path / "out" / "homeostasis"
    page = (folder / "index.html").read_text()
    at = [page.index(f'id="{i}"') for i in ("decisions", "trends", "demand", "waiting", "cost",
                                            "achieved", "history", "numbers")]
    assert at == sorted(at)
    assert json.loads((folder / "trends.json").read_text())["today"] == ago(0)


def test_a_fault_in_the_graphs_leaves_the_rest_of_the_page(tmp_path, monkeypatch):
    import _homeostasis_activity as A
    import _homeostasis_charts as charts
    import _theme
    (tmp_path / "Mind" / "batches").mkdir(parents=True)
    data = A.collect(tmp_path / "Mind", lambda e: None, datetime(2026, 12, 21, 18, tzinfo=timezone.utc))
    data["trends"] = T.build(daily(8, KEYS[0]), [], results())
    monkeypatch.setattr(charts, "_cost", lambda t: 1 / 0)
    A.write(data, tmp_path / "out", _theme, org="o", repo="B", boards={}, address="B/homeostasis/")
    page = (tmp_path / "out" / "homeostasis" / "index.html").read_text()
    assert "could not be read at this refresh" in page and 'id="history"' in page


def test_period_buttons_wait_for_the_script(monkeypatch):
    only(monkeypatch, REFS)
    page = draw(T.build(daily(8), [], None))[0]
    assert 'aria-label="Period shown" hidden>' in page and "p.hidden=false" in C.JS


def test_the_board_reads_trends_last():
    text = (H.BRAIN_HOME / "board" / "_board.py").read_text()
    assert text.index("recovery.collect(") < text.index("trends.collect(") < text.index("    return data\n\n\n")
